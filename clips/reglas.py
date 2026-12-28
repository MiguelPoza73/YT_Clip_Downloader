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


def es_tiktok(id: str) -> bool:
    """Los identificadores de TikTok son números largos; los de YouTube, 11 caracteres."""
    return re.fullmatch(r"[0-9]{15,21}", id) is not None


def validar_id(id: str) -> str:
    """Devuelve el mismo identificador si puede ser de un vídeo de YouTube o de TikTok."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", id) and not es_tiktok(id):
        raise ErrorUsuario("Pega el enlace de un vídeo de YouTube o de TikTok.")
    return id


def _partir(enlace: str) -> tuple[str, list[str], str]:
    """Servidor, partes de la ruta y consulta de un enlace; vacíos si no es de una web."""
    texto = enlace.strip()
    if "://" not in texto:
        texto = "https://" + texto
    try:
        url = urlparse(texto)
        servidor = url.hostname or ""
    except ValueError:
        return "", [], ""
    if url.scheme not in ("http", "https"):
        return "", [], ""
    return servidor, url.path.strip("/").split("/"), url.query


def id_de_enlace(enlace: str) -> str:
    """Devuelve el identificador del vídeo e ignora el resto del enlace."""
    servidor, ruta, consulta = _partir(enlace)
    video = ""
    if servidor == "youtu.be":
        video = ruta[0]
    elif servidor in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        if ruta == ["watch"]:
            video = parse_qs(consulta).get("v", [""])[0]
        elif len(ruta) == 2 and ruta[0] in ("shorts", "live"):
            video = ruta[1]
    elif servidor in ("tiktok.com", "www.tiktok.com", "m.tiktok.com"):
        if len(ruta) == 3 and ruta[0].startswith("@"):
            if ruta[1] == "photo":
                raise ErrorUsuario("Esa publicación de TikTok es de fotos, no un vídeo.")
            if ruta[1] == "video":
                video = ruta[2]
    return validar_id(video)


def enlace_corto(enlace: str) -> str | None:
    """El enlace que da Compartir en TikTok, ya limpio; `None` si es de otro tipo.

    No lleva el identificador del vídeo: hay que preguntárselo a TikTok.
    """
    servidor, ruta, _ = _partir(enlace)
    if servidor in ("tiktok.com", "www.tiktok.com") and len(ruta) == 2 and ruta[0] == "t":
        servidor = "vm.tiktok.com"
        ruta = ruta[1:]
    if servidor in ("vm.tiktok.com", "vt.tiktok.com") and re.fullmatch(r"[A-Za-z0-9]{5,20}", ruta[0]):
        return f"https://{servidor}/{ruta[0]}/"
    return None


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
