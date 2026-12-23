"""Sacar un clip exacto con ffmpeg, leyendo solo el tramo pedido."""
import os
import re
import subprocess
import threading
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

from clips.herramientas import ffmpeg
from clips.reglas import ErrorUsuario
from clips.youtube import Fuente

PARCIALES = ".parciales"  # subcarpeta del destino para los clips a medias
ESPERA_RED = 20  # segundos sin recibir nada antes de dar por caída la conexión
PAUSA_REINTENTO = 5  # ffmpeg reintenta tras 0, 1, 3... segundos, hasta este máximo

# Si la lectura se corta a medias, ffmpeg lo escribe pero termina con código 0.
_LECTURA_CORTADA = "Error during demuxing"
_SIN_CONEXION = (_LECTURA_CORTADA,
                 "Error opening input: I/O error",
                 "Error opening input: Error number -138")  # tiempo agotado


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
    """Ejecuta ffmpeg avisando del progreso; lo mata si algo interrumpe la espera."""
    errores = []
    proceso = subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, encoding="utf-8",
                               errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
    with proceso:
        # En otro hilo: si se llenara stderr sin leerlo, ffmpeg se quedaría parado.
        lector = threading.Thread(target=errores.extend, args=(proceso.stderr,), daemon=True)
        try:
            lector.start()
            ultimo = 0.0
            for linea in proceso.stdout:
                tiempo = re.fullmatch(r"out_time_us=(\d+)", linea.strip())
                progreso = int(tiempo[1]) / 1_000_000 / duracion if tiempo else 0
                if ultimo < progreso < 1:
                    ultimo = progreso
                    avisar(progreso)
            proceso.wait()
        except BaseException:
            proceso.kill()
            raise
        finally:
            lector.join()
    # Las direcciones van firmadas: fuera del mensaje.
    texto = re.sub(r"https?://\S+", "<dirección>", "".join(errores))
    # Un rechazo de YouTube (403) no es un problema de conexión; sale como aviso.
    if any(e in texto for e in _SIN_CONEXION) and "HTTP error" not in texto:
        raise ErrorUsuario("Se ha perdido la conexión con YouTube. Vuelve a intentarlo.")
    if proceso.returncode or _LECTURA_CORTADA in texto:
        final = "\n".join(texto.splitlines()[-20:])
        raise RuntimeError(f"ffmpeg ha fallado (código {proceso.returncode}):\n{final}")


def _duracion_imagen(archivo: Path) -> float:
    """Segundos de la pista de vídeo; la duración del archivo puede ser la del audio."""
    salida = subprocess.run(
        [str(ffmpeg()), "-nostdin", "-loglevel", "error", "-i", str(archivo),
         "-map", "0:v:0", "-c", "copy", "-f", "framecrc", "-"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        errors="replace", creationflags=subprocess.CREATE_NO_WINDOW).stdout
    base = re.search(r"^#tb 0: (\d+/\d+)", salida, re.M)
    # pista, dts, pts, duración, ...
    paquetes = re.findall(r"^0, *-?\d+, *(-?\d+), *(\d+),", salida, re.M)
    if not base or not paquetes:
        return 0.0
    return float(max(int(pts) + int(dura) for pts, dura in paquetes) * Fraction(base[1]))


def cortar(video: Fuente, audio: Fuente | None, inicio: int, fin: int, destino: Path,
           avisar: Callable[[float], None]) -> None:
    """Deja en `destino` el clip de `inicio` a `fin`; nunca sobrescribe.

    `avisar` recibe el progreso, de 0 a 1. Mientras se hace, el clip está en
    `PARCIALES`; si algo falla o se interrumpe, se borra.
    """
    if destino.exists():
        raise FileExistsError(f"Ya existe {destino}")
    duracion = fin - inicio
    parcial = destino.parent / PARCIALES / destino.name
    parcial.parent.mkdir(parents=True, exist_ok=True)
    try:
        _ejecutar(orden_ffmpeg(video, audio, inicio, fin, parcial), duracion, avisar)
        # YouTube redondea la duración: al final del vídeo puede faltar hasta 1 s.
        if _duracion_imagen(parcial) < duracion - min(1, duracion / 2):
            raise ErrorUsuario("El clip ha salido incompleto. Vuelve a intentarlo.")
        avisar(1.0)
        os.rename(parcial, destino)  # a diferencia de os.replace, en Windows no sobrescribe
    finally:
        parcial.unlink(missing_ok=True)
