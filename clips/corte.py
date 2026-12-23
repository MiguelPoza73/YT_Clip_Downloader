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

MARGEN = 0.15  # segundos que pueden faltar al final del clip
HUECO_HLS = 1  # segundos sin imagen que delatan un segmento perdido

# Si falta un trozo de la fuente, ffmpeg lo escribe pero termina con código 0.
_LECTURA_CORTADA = ("Error during demuxing",
                    "failed too many times, skipping",  # segmento HLS que no se abre
                    "corrupt input packet")  # segmento HLS a medias
_SIN_ABRIR = ("Error opening input: I/O error",
              "Error opening input: Error number -138")  # tiempo agotado
_ERROR_CONEXION = "Se ha perdido la conexión con YouTube. Vuelve a intentarlo."


def _entrada(fuente: Fuente, inicio: int) -> list[str]:
    opciones = []
    # ffmpeg rechaza estas opciones si la entrada no es http
    if fuente.url.startswith(("http://", "https://")):
        cabeceras = "".join(f"{k}: {v}\r\n" for k, v in fuente.cabeceras.items())
        opciones = ["-headers", cabeceras,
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


def _ejecutar(orden: list[str], duracion: int, avisar: Callable[[float], None]) -> None:
    """Ejecuta ffmpeg avisando del progreso.

    Lo mata si algo interrumpe la espera o si el clip deja de avanzar.
    """
    errores = []
    avance = time.monotonic()
    terminado, atascado = threading.Event(), threading.Event()

    def vigilar():
        while not terminado.wait(0.5):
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
    if atascado.is_set() and proceso.returncode:
        raise ErrorUsuario(_ERROR_CONEXION)
    # Las direcciones van firmadas: fuera del mensaje.
    texto = re.sub(r"https?://\S+", "<dirección>", "".join(errores))
    cortada = any(e in texto for e in _LECTURA_CORTADA)
    # Un rechazo de YouTube (403) no es un problema de conexión.
    rechazos = [linea for linea in texto.splitlines() if "HTTP error 403" in linea]
    if not rechazos and (cortada or any(e in texto for e in _SIN_ABRIR)):
        raise ErrorUsuario(_ERROR_CONEXION)
    if proceso.returncode or cortada:
        # El rechazo va aparte: los avisos posteriores podrían dejarlo fuera del final.
        final = "\n".join(rechazos[:1] + texto.splitlines()[-20:])
        raise RuntimeError(f"ffmpeg ha fallado (código {proceso.returncode}):\n{final}")


def _medir_imagen(archivo: Path) -> tuple[float, list[float]]:
    """Segundo en que acaba la imagen y tiempos entre fotogramas seguidos.

    No basta la duración del archivo: puede ser la del audio.
    """
    salida = subprocess.run(
        [str(ffmpeg()), "-nostdin", "-loglevel", "error", "-i", str(archivo),
         "-map", "0:v:0", "-c", "copy", "-f", "framecrc", "-"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        errors="replace", creationflags=subprocess.CREATE_NO_WINDOW).stdout
    base = re.search(r"^#tb 0: (\d+/\d+)", salida, re.M)
    # pista, dts, pts, duración, ...
    paquetes = re.findall(r"^0, *-?\d+, *(-?\d+), *(\d+),", salida, re.M)
    if not base or not paquetes:
        return 0.0, [0.0]
    base = Fraction(base[1])
    final = float(max(int(pts) + int(dura) for pts, dura in paquetes) * base)
    # Desde 0: también cuenta lo que falte antes del primer fotograma.
    tiempos = [0, *sorted(int(pts) for pts, _ in paquetes)]
    return final, [float((b - a) * base) for a, b in pairwise(tiempos)]


def _comprobar_imagen(archivo: Path, duracion: int, al_final: bool, hls: bool) -> None:
    """Lanza `ErrorUsuario` si al clip le falta imagen."""
    final, esperas = _medir_imagen(archivo)
    mayor = max(esperas)
    # Con pocos fotogramas por segundo, o irregulares, el último puede quedar lejos del fin.
    margen = MARGEN + mayor
    if al_final:
        # YouTube redondea la duración: puede faltar hasta 1 s.
        margen = max(margen, min(1, duracion / 2))
    # Solo en HLS se pierden trozos intermedios sin error; en lo demás, una pausa larga
    # es del propio vídeo.
    hueco = hls and mayor > HUECO_HLS and mayor > 5 * statistics.median(esperas)
    if final < duracion - margen or hueco:
        raise ErrorUsuario("El clip ha salido incompleto. Vuelve a intentarlo.")


def cortar(video: Fuente, audio: Fuente | None, inicio: int, fin: int, destino: Path,
           avisar: Callable[[float], None], *, duracion_video: int | None = None) -> None:
    """Deja en `destino` el clip de `inicio` a `fin`; nunca sobrescribe.

    `avisar` recibe el progreso, de 0 a 1. El 1 no significa que el clip esté guardado:
    solo lo está cuando esta función termina sin excepción.
    Mientras se hace, el clip está en `PARCIALES`; si algo falla o se interrumpe, se borra.
    Con `duracion_video` se admite que falte hasta 1 s si el clip llega al final del vídeo.
    """
    if destino.exists():
        raise FileExistsError(f"Ya existe {destino}")
    duracion = fin - inicio
    parcial = destino.parent / PARCIALES / destino.name
    parcial.parent.mkdir(parents=True, exist_ok=True)
    try:
        _ejecutar(orden_ffmpeg(video, audio, inicio, fin, parcial), duracion, avisar)
        _comprobar_imagen(parcial, duracion,
                          al_final=duracion_video is not None and fin >= duracion_video,
                          hls=any(f and ".m3u8" in f.url for f in (video, audio)))
        avisar(1.0)
        os.rename(parcial, destino)  # a diferencia de os.replace, en Windows no sobrescribe
    finally:
        # Si no se puede borrar, no debe tapar el error original; se limpia al arrancar.
        with suppress(OSError):
            parcial.unlink(missing_ok=True)
