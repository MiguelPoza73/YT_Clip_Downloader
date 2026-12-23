"""Consultar vídeos de YouTube, elegir formatos y traducir errores.

Nunca descarga el vídeo: solo pide sus datos y direcciones.
"""
from dataclasses import dataclass

import yt_dlp

from clips import herramientas
from clips.reglas import ErrorUsuario

FORMATO_CLIP = "bv*[dynamic_range=SDR]+ba/b[dynamic_range=SDR]/bv*[dynamic_range=SDR]"
ORDEN = ["res", "fps"]

_ACTUALIZAR = "Ejecuta actualizar.bat y vuelve a intentarlo."
# (fragmentos del error de yt-dlp en minúsculas, mensaje); gana el primero que coincida
_ERRORES = [
    (("private video",), "Este vídeo es privado."),
    (("confirm your age",),
     "Este vídeo tiene restricción de edad y YouTube obliga a iniciar sesión para verlo."),
    (("video unavailable",), "Este vídeo no está disponible."),
    (("getaddrinfo", "failed to resolve", "timed out"),
     "No se ha podido conectar con YouTube. Revisa tu conexión a internet."),
    (("no space left",), "No queda espacio en el disco."),
    (("sign in to confirm",),
     f"YouTube ha pedido comprobar que no eres un robot. {_ACTUALIZAR}"),
    (("http error 403",), f"YouTube ha rechazado la petición. {_ACTUALIZAR}"),
]


@dataclass
class Video:
    id: str
    titulo: str
    duracion: int
    alto: int  # dimensión menor: un Short de 1080x1920 es 1080p
    fps: int


@dataclass
class Fuente:
    url: str
    cabeceras: dict[str, str]


def _extraer(id: str, formato: str) -> dict:
    """Datos del vídeo según yt-dlp, con los formatos ya elegidos."""
    opciones = {
        "format": formato,
        "format_sort": ORDEN,
        "noplaylist": True,
        "quiet": True,
        "js_runtimes": {"node": {}},
        "ffmpeg_location": str(herramientas.ffmpeg()),
    }
    with yt_dlp.YoutubeDL(opciones) as ydl:
        return ydl.extract_info(f"https://www.youtube.com/watch?v={id}", download=False)


def _consultar_clip(id: str) -> dict:
    info = _extraer(id, FORMATO_CLIP)
    if info.get("is_live"):
        raise ErrorUsuario("Este vídeo está en directo. Podrás sacar clips cuando termine.")
    return info


def consultar(id: str) -> Video:
    info = _consultar_clip(id)
    return Video(
        id=id,
        titulo=info["title"],
        duracion=int(info["duration"]),
        alto=min(info["width"], info["height"]),
        fps=round(info["fps"]),
    )


def fuentes_clip(id: str) -> tuple[Fuente, Fuente | None]:
    """Vídeo y audio; el audio es `None` si no hay o ya va en el vídeo."""
    info = _consultar_clip(id)
    formatos = info.get("requested_formats") or [info]
    fuentes = [Fuente(f["url"], dict(f.get("http_headers") or {})) for f in formatos]
    return fuentes[0], fuentes[1] if len(fuentes) > 1 else None


def traducir_error(e: Exception) -> str:
    """Mensaje en español claro para enseñar en la página."""
    if isinstance(e, ErrorUsuario):
        return str(e)
    texto = str(e).lower()
    for fragmentos, mensaje in _ERRORES:
        if any(f in texto for f in fragmentos):
            return mensaje
    return f"No se ha podido completar la operación. {_ACTUALIZAR}"
