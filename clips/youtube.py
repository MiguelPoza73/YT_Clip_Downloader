"""Consultar vídeos de YouTube y de TikTok, elegir formatos y traducir errores.

Nunca descarga el vídeo: solo pide sus datos y direcciones.
"""
from dataclasses import dataclass

import yt_dlp
from yt_dlp.utils import YoutubeDLError

from clips import herramientas
from clips.reglas import ErrorUsuario, es_tiktok, id_de_enlace

# yt-dlp marca con "-sr" la imagen que YouTube amplía con IA: no es la calidad del original.
_IMAGEN = "[dynamic_range=SDR][format_id!*=-sr]"
FORMATO_CLIP = f"bv*{_IMAGEN}+ba/b{_IMAGEN}/bv*{_IMAGEN}"
# En TikTok la imagen y el sonido van juntos. "download" lleva marca de agua, el formato suelto
# de audio es solo la música y "bytevc2" es un códec propio que ffmpeg no lee.
FORMATO_TIKTOK = "b[dynamic_range=SDR][format_id!=download][vcodec!=bytevc2]"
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
    (("ip address is blocked",),
     "YouTube no deja ver este vídeo desde tu conexión."),
    (("requiring login", "log in for access"),
     "YouTube obliga a iniciar sesión para ver este vídeo."),
    (("video unavailable", "video not available"), "Este vídeo no está disponible."),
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


def sitio(id: str) -> str:
    return "TikTok" if es_tiktok(id) else "YouTube"


def _preguntar(url: str, formato: str | None = None, **mas) -> dict:
    """Lo que dice yt-dlp de una dirección, sin descargar nada."""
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
            info = ydl.extract_info(url, download=False, **mas)
            if info.get("extractor") == "TikTok":
                # TikTok solo sirve el vídeo si se le devuelve la cookie anónima que acaba de
                # dar con la página. No es de ninguna cuenta ni se guarda.
                for f in (info, *info["formats"]):
                    if cookie := ydl.cookiejar.get_cookie_header(f["url"]):
                        f["http_headers"] = {**(f.get("http_headers") or {}), "Cookie": cookie}
            return info
    except YoutubeDLError:
        raise
    except Exception as e:  # yt-dlp se ha topado con algo que no esperaba
        raise YoutubeDLError(str(e)) from e


def _extraer(id: str, formato: str) -> dict:
    """Datos del vídeo según yt-dlp, con los formatos ya elegidos."""
    return _preguntar(f"https://www.tiktok.com/@_/video/{id}" if es_tiktok(id)
                      else f"https://www.youtube.com/watch?v={id}", formato)


def id_de_enlace_corto(enlace: str) -> str:
    """Pregunta a TikTok a qué vídeo lleva un enlace de Compartir."""
    try:
        destino = _preguntar(enlace, process=False)["url"]
    except yt_dlp.utils.UnsupportedError:
        destino = ""  # lleva a algo que no es un vídeo
    return id_de_enlace(destino)


def _consultar_clip(id: str) -> dict:
    info = _extraer(id, FORMATO_TIKTOK if es_tiktok(id) else FORMATO_CLIP)
    if info.get("is_live"):
        raise ErrorUsuario("Este vídeo está en directo. Podrás sacar clips cuando termine.")
    if info.get("live_status") == "post_live":
        raise ErrorUsuario("YouTube todavía está procesando este directo. "
                           "Vuelve a intentarlo más tarde.")
    # ffmpeg no puede saltar dentro de otros protocolos, como http_dash_segments
    for f in info.get("requested_formats") or [info]:
        protocolo = f["protocol"]
        if protocolo not in ("http", "https") and not protocolo.startswith("m3u8"):
            raise ErrorUsuario("Este vídeo no se ofrece en un formato que permita "
                               "sacar clips. Vuelve a intentarlo más tarde.")
    return info


def _calidad(info: dict) -> dict:
    return {"alto": min(info["width"], info["height"]),
            "fps": round(info["fps"]) if info.get("fps") else None}


# De dónde leer la vista previa de los últimos vídeos de TikTok consultados
_previas: dict[str, Fuente] = {}
_MAXIMO_PREVIAS = 10


def _guardar_previa(id: str, info: dict) -> None:
    """Se queda con la versión más ligera que cualquier navegador sabe mostrar."""
    legibles = [f for f in info["formats"]
                if f.get("vcodec") == "h264" and f.get("acodec") != "none"
                and f.get("height") and f["format_id"] != "download"]
    _previas.pop(id, None)
    if legibles:
        f = min(legibles, key=lambda f: f["height"])
        _previas[id] = Fuente(f["url"], dict(f.get("http_headers") or {}))
        while len(_previas) > _MAXIMO_PREVIAS:
            del _previas[next(iter(_previas))]


def previa(id: str) -> Fuente | None:
    return _previas.get(id)


def consultar(id: str) -> Video:
    info = _consultar_clip(id)
    if es_tiktok(id):
        _guardar_previa(id, info)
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


def traducir_error(e: Exception, sitio: str = "YouTube") -> str:
    """Mensaje en español claro para enseñar en la página; `sitio`, de dónde es el vídeo."""
    if isinstance(e, ErrorUsuario):
        return str(e)
    texto = str(e).lower()
    for fragmentos, mensaje in _ERRORES:
        if any(f in texto for f in fragmentos):
            return mensaje.replace("YouTube", sitio)
    if not isinstance(e, YoutubeDLError):
        return "Ha ocurrido un error interno. Vuelve a intentarlo."
    return f"No se ha podido completar la operación. {_ACTUALIZAR}"
