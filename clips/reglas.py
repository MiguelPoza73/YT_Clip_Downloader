"""Reglas de tiempos, enlaces y nombres de archivo. Sin red."""
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DURACION_MAXIMA = 60
LARGO_MAXIMO_NOMBRE = 100
NOMBRES_RESERVADOS = {"CON", "PRN", "AUX", "NUL",
                      *(f"COM{n}" for n in range(1, 10)),
                      *(f"LPT{n}" for n in range(1, 10))}


class ErrorUsuario(Exception):
    """Error cuyo texto se muestra tal cual a quien usa la página."""


def leer_tiempo(texto: str) -> int:
    """Convierte `80`, `1:20` o `1:02:05` en segundos."""
    partes = texto.strip().split(":")
    if (len(partes) > 3
            or not all(re.fullmatch(r"[0-9]{1,6}", p) for p in partes)
            or any(int(p) > 59 for p in partes[1:])):
        raise ErrorUsuario("Tiempo no válido. Escríbelo como 80, 1:20 o 1:02:05.")
    segundos = 0
    for parte in partes:
        segundos = segundos * 60 + int(parte)
    return segundos


def validar_tramo(inicio: int, fin: int, duracion: int) -> None:
    """Comprueba que el tramo se puede sacar de un vídeo de `duracion` segundos."""
    if inicio < 0 or fin <= inicio:
        raise ErrorUsuario("El fin tiene que ser posterior al inicio.")
    if fin - inicio > DURACION_MAXIMA:
        raise ErrorUsuario(f"El clip no puede durar más de {DURACION_MAXIMA} segundos.")
    if fin > duracion:
        raise ErrorUsuario("El fin supera la duración del vídeo.")


def id_de_enlace(enlace: str) -> str:
    """Devuelve el identificador del vídeo e ignora el resto del enlace."""
    error = ErrorUsuario("Pega el enlace de un vídeo de YouTube.")
    texto = enlace.strip()
    if "://" not in texto:
        texto = "https://" + texto
    try:
        url = urlparse(texto)
        servidor = url.hostname
    except ValueError:
        raise error from None
    ruta = url.path.strip("/").split("/")
    video = ""
    if url.scheme in ("http", "https"):
        if servidor == "youtu.be":
            video = ruta[0]
        elif servidor in ("youtube.com", "www.youtube.com", "m.youtube.com"):
            if ruta == ["watch"]:
                video = parse_qs(url.query).get("v", [""])[0]
            elif len(ruta) == 2 and ruta[0] in ("shorts", "live"):
                video = ruta[1]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        raise error
    return video


def nombre_seguro(titulo: str) -> str:
    """Convierte un título en un nombre de archivo válido en Windows."""
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]', "", titulo).strip()
    # Windows no admite puntos ni espacios al final, tampoco tras recortar.
    nombre = nombre[:LARGO_MAXIMO_NOMBRE].rstrip(". ")
    if not nombre:
        return "video"
    # `CON.txt` está tan reservado como `CON`.
    if nombre.split(".")[0].rstrip().upper() in NOMBRES_RESERVADOS:
        nombre = ("_" + nombre)[:LARGO_MAXIMO_NOMBRE].rstrip(". ")
    return nombre


def _marca(segundos: int) -> str:
    """Tiempo para un nombre de archivo: `1.20` o `1.02.05`."""
    minutos, s = divmod(segundos, 60)
    horas, m = divmod(minutos, 60)
    return f"{horas}.{m:02}.{s:02}" if horas else f"{m}.{s:02}"


def nombre_clip(titulo: str, inicio: int, fin: int) -> str:
    """Nombre del clip, sin extensión."""
    return f"{nombre_seguro(titulo)} [{_marca(inicio)}-{_marca(fin)}]"


def ruta_libre(carpeta: Path, nombre: str, ext: str) -> Path:
    """Primera ruta que no existe: `nombre.ext`, `nombre (2).ext`, etc."""
    ruta = carpeta / f"{nombre}.{ext}"
    n = 2
    while ruta.exists():
        ruta = carpeta / f"{nombre} ({n}).{ext}"
        n += 1
    return ruta
