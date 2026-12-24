"""Consultar vídeos de YouTube, elegir formatos y traducir errores.

Nunca descarga el vídeo: solo pide sus datos y direcciones.
"""
from dataclasses import dataclass

import yt_dlp
from yt_dlp.utils import YoutubeDLError

from clips import herramientas
from clips.reglas import ErrorUsuario

# yt-dlp marca con "-sr" la imagen que YouTube amplía con IA: no es la calidad del original.
_IMAGEN = "[dynamic_range=SDR][format_id!*=-sr]"
FORMATO_CLIP = f"bv*{_IMAGEN}+ba/b{_IMAGEN}/bv*{_IMAGEN}"
ORDEN = ["res", "fps", "lang"]  # con "lang", un doblaje con más canales no gana al original

_ACTUALIZAR = "Ejecuta actualizar.bat y vuelve a intentarlo."
# (fragmentos del error de yt-dlp en minúsculas, mensaje); gana el primero que coincida
_ERRORES = [
    (("will begin", "premieres in"),
     "Este estreno o directo todavía no ha empezado. "
     "Vuelve a intentarlo cuando haya terminado."),
    (("requested format is not available",),
     "No hay ninguna versión de este vídeo que sirva para sacar clips."),
    (("private video",), "Este vídeo es privado."),
    (("join this channel",), "Este vídeo es solo para miembros del canal."),
    (("confirm your age",),
     "Este vídeo tiene restricción de edad y YouTube obliga a iniciar sesión para verlo."),
    (("not made this video available in your country",),
     "Este vídeo no está disponible en tu país."),
    (("this live stream recording is not available",),
     "La grabación de este directo no está disponible."),
    (("video unavailable",), "Este vídeo no está disponible."),
    (("getaddrinfo", "failed to resolve", "timed out", "connection aborted",
      "connection reset", "10054", "10061"),
     "No se ha podido conectar con YouTube. Revisa tu conexión a internet."),
    (("no space left",), "No queda espacio en el disco."),
    (("sign in to confirm",),
     f"YouTube ha pedido comprobar que no eres un robot. {_ACTUALIZAR}"),
    (("http error 429",),
     "YouTube ha recibido demasiadas peticiones seguidas. Vuelve a intentarlo dentro de un rato."),
    (("http error 403",), f"YouTube ha rechazado la petición. {_ACTUALIZAR}"),
]


class _Silencio:
    """Registro que calla a yt-dlp; los errores siguen llegando como excepción."""

    def debug(self, mensaje):
        pass

    warning = error = debug


_SILENCIO = _Silencio()


@dataclass
class Video:
    id: str
    titulo: str
    duracion: int
    alto: int  # dimensión menor: un Short de 1080x1920 es 1080p
    fps: int | None  # `None` si YouTube no lo dice o es de 1 o menos


@dataclass
class Fuente:
    url: str
    cabeceras: dict[str, str]


@dataclass
class Fuentes:
    """De dónde leer un clip, con la calidad que ofrece YouTube al pedirlo."""
    video: Fuente
    audio: Fuente | None  # `None` si no hay o ya va en el vídeo
    alto: int
    fps: int | None


def _extraer(id: str, formato: str) -> dict:
    """Datos del vídeo según yt-dlp, con los formatos ya elegidos."""
    opciones = {
        "format": formato,
        "format_sort": ORDEN,
        "noplaylist": True,
        "quiet": True,
        "logger": _SILENCIO,
        "js_runtimes": {"node": {}},
        "ffmpeg_location": str(herramientas.ffmpeg()),
    }
    try:
        with yt_dlp.YoutubeDL(opciones) as ydl:
            return ydl.extract_info(f"https://www.youtube.com/watch?v={id}", download=False)
    except YoutubeDLError:
        raise
    except Exception as e:  # yt-dlp se ha topado con algo que no esperaba
        raise YoutubeDLError(str(e)) from e


def _consultar_clip(id: str) -> dict:
    info = _extraer(id, FORMATO_CLIP)
    if info.get("is_live"):
        raise ErrorUsuario("Este vídeo está en directo. Podrás sacar clips cuando termine.")
    if info.get("live_status") == "post_live":
        raise ErrorUsuario("YouTube todavía está procesando este directo. "
                           "Vuelve a intentarlo más tarde.")
    # ffmpeg no puede saltar dentro de otros protocolos, como http_dash_segments
    for f in info.get("requested_formats") or [info]:
        protocolo = f["protocol"]
        if protocolo not in ("http", "https") and not protocolo.startswith("m3u8"):
            raise ErrorUsuario("YouTube no ofrece este vídeo en un formato que permita "
                               "sacar clips. Vuelve a intentarlo más tarde.")
    return info


def _calidad(info: dict) -> dict:
    return {"alto": min(info["width"], info["height"]),
            "fps": round(info["fps"]) if info.get("fps") else None}


def consultar(id: str) -> Video:
    info = _consultar_clip(id)
    return Video(
        id=id,
        titulo=info["title"],
        duracion=int(info["duration"]),
        **_calidad(info),
    )


def fuentes_clip(id: str) -> Fuentes:
    info = _consultar_clip(id)
    formatos = info.get("requested_formats") or [info]
    fuentes = [Fuente(f["url"], dict(f.get("http_headers") or {})) for f in formatos]
    return Fuentes(fuentes[0], fuentes[1] if len(fuentes) > 1 else None, **_calidad(info))


def traducir_error(e: Exception) -> str:
    """Mensaje en español claro para enseñar en la página."""
    if isinstance(e, ErrorUsuario):
        return str(e)
    texto = str(e).lower()
    for fragmentos, mensaje in _ERRORES:
        if any(f in texto for f in fragmentos):
            return mensaje
    if not isinstance(e, YoutubeDLError):
        return "Ha ocurrido un error interno. Vuelve a intentarlo."
    return f"No se ha podido completar la operación. {_ACTUALIZAR}"
