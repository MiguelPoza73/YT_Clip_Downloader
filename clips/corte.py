"""Sacar un clip exacto con ffmpeg, leyendo solo el tramo pedido."""
import os
import re
import statistics
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

from clips.herramientas import ffmpeg
from clips.reglas import ErrorUsuario
from clips.youtube import Fuente

PARCIALES = ".parciales"  # subcarpeta del destino para los clips a medias
ESPERA_AVANCE = 90  # segundos sin avanzar el clip antes de matar ffmpeg
# Límite de cada lectura, no del total: los reintentos lo multiplican (minutos en una
# red atascada). El límite que cuenta es ESPERA_AVANCE.
ESPERA_RED = 20
PAUSA_REINTENTO = 5  # ffmpeg reintenta tras 0, 1, 3... segundos, hasta este máximo
REINTENTOS_SEGMENTO = 3  # en HLS, ffmpeg salta por defecto el segmento que falla una vez

# Segundos sin imagen o sin sonido que delatan un trozo perdido en una fuente HLS
HUECO_IMAGEN = 0.5
HUECO_SONIDO = 0.3

# Si falta un trozo de la fuente, ffmpeg lo escribe pero termina con código 0.
_LECTURA_CORTADA = ("Error during demuxing",
                    "File ended prematurely",  # WebM a medias
                    "failed too many times, skipping",  # segmento HLS que no se abre
                    "Failed to open an initialization section",  # lo mismo con el inicial
                    "corrupt input packet")  # paquete a medias (HLS o MP4)
_SIN_ABRIR = ("Error opening input: I/O error",
              "Error opening input: Error number -138")  # tiempo agotado
_ERROR_CONEXION = "Se ha perdido la conexión durante la descarga. Vuelve a intentarlo."


class Cancelado(Exception):
    """El corte se ha parado porque se pidió, no por un fallo."""


def _es_hls(fuente: Fuente) -> bool:
    return ".m3u8" in fuente.url


def _es_http(fuente: Fuente) -> bool:
    return fuente.url.startswith(("http://", "https://"))


def _entrada(fuente: Fuente, inicio: int) -> list[str]:
    opciones = []
    # ffmpeg rechaza estas opciones si la entrada no es http
    if _es_http(fuente):
        cabeceras = "\r\n".join(f"{k}: {v}" for k, v in fuente.cabeceras.items())
        if _es_hls(fuente):
            cabeceras += "\r\n"
            opciones = ["-seg_max_retry", str(REINTENTOS_SEGMENTO)]
        # En las directas falta a propósito el salto final: ffmpeg lo añade y lo avisa, y
        # así `_directa_perdida` sabe qué conexiones son suyas.
        opciones += ["-headers", cabeceras,
                     "-rw_timeout", str(ESPERA_RED * 1_000_000),
                     "-reconnect", "1",
                     "-reconnect_on_network_error", "1",
                     "-reconnect_delay_max", str(PAUSA_REINTENTO)]
    return [*opciones, "-ss", str(inicio), "-i", fuente.url]


def orden_ffmpeg(video: Fuente, audio: Fuente | None, inicio: int, fin: int,
                 salida: Path) -> list[str]:
    """Orden que recodifica el tramo; el salto es exacto y no lee lo anterior."""
    orden = [str(ffmpeg()), "-y", "-nostdin", "-nostats", "-loglevel", "warning",
             "-progress", "pipe:1", *_entrada(video, inicio)]
    if audio:
        orden += [*_entrada(audio, inicio), "-map", "0:v:0", "-map", "1:a:0"]
    else:
        orden += ["-map", "0:v:0", "-map", "0:a:0?"]  # el vídeo puede llevar audio o no
    return [*orden, "-t", str(fin - inicio),
            "-c:v", "libx264", "-crf", "16", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "256k", str(salida)]


def _directa_perdida(texto: str, directas: int) -> bool:
    """Indica si algún error HTTP de los avisos de ffmpeg es de una fuente directa.

    Con esas, ffmpeg no reintenta: da la fuente por terminada. En HLS repite el segmento y,
    si no lo consigue, deja otro aviso. `directas` es cuántas fuentes directas hay; si no
    se reconocen todas, cualquier error cuenta como suyo.
    """
    conexion = r"^\[https? @ \w+\]"
    suyas = set(re.findall(rf"({conexion}) No trailing CRLF", texto, re.M))
    for linea in texto.splitlines():
        if "HTTP error" in linea:
            origen = re.match(conexion, linea)
            if len(suyas) != directas or not origen or origen[0] in suyas:
                return True
    return False


def _ejecutar(orden: list[str], directas: int, duracion: int,
              avisar: Callable[[float], None], cancelar: threading.Event) -> None:
    """Ejecuta ffmpeg avisando del progreso; `directas`, como en `_directa_perdida`.

    Lo mata si algo interrumpe la espera, si el clip deja de avanzar o si se activa
    `cancelar`, aunque ffmpeg esté atascado.
    """
    errores = []
    avance = time.monotonic()
    terminado, atascado = threading.Event(), threading.Event()

    def vigilar():
        while not terminado.wait(0.5):
            if cancelar.is_set():
                proceso.kill()
                return
            if time.monotonic() - avance > ESPERA_AVANCE:
                atascado.set()
                proceso.kill()
                return

    proceso = subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, encoding="utf-8",
                               errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
    with proceso:
        # En otro hilo: si se llenara stderr sin leerlo, ffmpeg se quedaría parado.
        lector = threading.Thread(target=errores.extend, args=(proceso.stderr,), daemon=True)
        vigilante = threading.Thread(target=vigilar, daemon=True)
        try:
            lector.start()
            vigilante.start()
            ultimo = 0.0
            for linea in proceso.stdout:
                tiempo = re.fullmatch(r"out_time_us=(\d+)", linea.strip())
                progreso = int(tiempo[1]) / 1_000_000 / duracion if tiempo else 0
                if progreso > ultimo:
                    ultimo = progreso
                    avance = time.monotonic()
                    if progreso < 1:
                        avisar(progreso)
            proceso.wait()
        except BaseException:
            proceso.kill()
            raise
        finally:
            terminado.set()
            lector.join()
    if cancelar.is_set():
        raise Cancelado
    # Las direcciones van firmadas: fuera del mensaje.
    texto = re.sub(r"https?://\S+", "<dirección>", "".join(errores))
    cortada = (any(e in texto for e in _LECTURA_CORTADA) or _directa_perdida(texto, directas)
               or atascado.is_set() and proceso.returncode != 0)
    # Un rechazo del sitio (403) no es un problema de conexión.
    rechazos = [linea for linea in texto.splitlines() if "HTTP error 403" in linea]
    if not rechazos and (cortada or any(e in texto for e in _SIN_ABRIR)):
        raise ErrorUsuario(_ERROR_CONEXION)
    if proceso.returncode or cortada:
        # El rechazo va aparte: los avisos posteriores podrían dejarlo fuera del final.
        final = "\n".join(rechazos[:1] + texto.splitlines()[-20:])
        raise RuntimeError(f"ffmpeg ha fallado (código {proceso.returncode}):\n{final}")


def _tiempos(archivo: Path) -> dict[str, list[float]]:
    """Segundo de cada paquete de las pistas `video` y `audio`, en orden."""
    salida = subprocess.run(
        [str(ffmpeg()), "-nostdin", "-loglevel", "error", "-i", str(archivo),
         "-map", "0", "-c", "copy", "-f", "framecrc", "-"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        errors="replace", creationflags=subprocess.CREATE_NO_WINDOW).stdout
    bases = dict(re.findall(r"^#tb (\d+): (\d+/\d+)", salida, re.M))
    tiempos = {}
    for pista, tipo in re.findall(r"^#media_type (\d+): (\w+)", salida, re.M):
        # pista, dts, pts, ...
        marcas = re.findall(rf"^{pista}, *-?\d+, *(-?\d+),", salida, re.M)
        tiempos[tipo] = sorted(float(int(pts) * Fraction(bases[pista])) for pts in marcas)
    return tiempos


def _comprobar(archivo: Path, video: Fuente, audio: Fuente | None, duracion: int,
               al_final: bool) -> None:
    """Lanza `ErrorUsuario` si al clip le falta una pista o un trozo de una fuente HLS.

    Los huecos solo se miran en HLS, donde ffmpeg puede perder un trozo sin avisar. En las
    fuentes directas, los cortes conocidos dejan un aviso que ya trata `_ejecutar`, y un
    vídeo normal puede tener la imagen quieta o el sonido más corto.
    """
    tiempos = _tiempos(archivo)
    if not tiempos.get("video"):
        raise ErrorUsuario("No hay ninguna imagen nueva en ese tramo. Prueba con otros tiempos.")
    # YouTube redondea la duración: al final del vídeo puede faltar hasta 1 s.
    fin = duracion - min(1, duracion / 2) if al_final else duracion

    def esperas(tipo: str) -> list[float]:
        """Tiempos entre paquetes seguidos, contando el inicio y el fin del clip."""
        marcas = tiempos.get(tipo, [])
        return [b - a for a, b in pairwise(sorted([0, *marcas, fin]))]

    falta = bool(audio) and not tiempos.get("audio")
    if _es_hls(video):
        # Con pocos fotogramas por segundo, las esperas largas son normales.
        imagen = esperas("video")
        falta = falta or max(imagen) > max(HUECO_IMAGEN, 5 * statistics.median(imagen))
    if _es_hls(audio or video) and (audio or "audio" in tiempos):
        falta = falta or max(esperas("audio")) > HUECO_SONIDO
    if falta:
        raise ErrorUsuario(
            "Al clip le falta un trozo de imagen o de sonido. Puede ser un fallo de conexión "
            "o una pausa del propio vídeo. Vuelve a intentarlo y, si se repite, prueba con "
            "otros tiempos.")


def cortar(video: Fuente, audio: Fuente | None, inicio: int, fin: int, destino: Path,
           avisar: Callable[[float], None], *, duracion_video: int | None = None,
           cancelar: threading.Event | None = None) -> None:
    """Deja en `destino` el clip de `inicio` a `fin`; nunca sobrescribe.

    `avisar` recibe el progreso, de 0 a 1. El 1 no significa que el clip esté guardado:
    solo lo está cuando esta función termina sin excepción.
    Mientras se hace, el clip está en `PARCIALES`; si algo falla o se interrumpe, se borra.
    Con `duracion_video` se admite que a una fuente HLS le falte hasta 1 s si el clip llega
    al final del vídeo.
    Si se activa `cancelar`, para ffmpeg en menos de un segundo y lanza `Cancelado`.
    """
    cancelar = cancelar or threading.Event()
    if cancelar.is_set():
        raise Cancelado
    if destino.exists():
        raise FileExistsError(f"Ya existe {destino}")
    duracion = fin - inicio
    parcial = destino.parent / PARCIALES / destino.name
    parcial.parent.mkdir(parents=True, exist_ok=True)
    try:
        directas = sum(_es_http(f) and not _es_hls(f) for f in (video, audio) if f)
        _ejecutar(orden_ffmpeg(video, audio, inicio, fin, parcial), directas, duracion,
                  avisar, cancelar)
        _comprobar(parcial, video, audio, duracion,
                   al_final=duracion_video is not None and fin >= duracion_video)
        avisar(1.0)
        if cancelar.is_set():
            raise Cancelado
        os.rename(parcial, destino)  # a diferencia de os.replace, en Windows no sobrescribe
    finally:
        # Si no se puede borrar, no debe tapar el error original; se limpia al arrancar.
        with suppress(OSError):
            parcial.unlink(missing_ok=True)
