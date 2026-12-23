import pytest

from clips import youtube
from clips.reglas import ErrorUsuario
from clips.youtube import Fuente, Video, consultar, fuentes_clip, traducir_error

ID = "aqz-KE-bpKQ"


def _simular(monkeypatch, info):
    """Sustituye la consulta a YouTube y devuelve las llamadas recibidas."""
    llamadas = []

    def extraer(id, formato):
        llamadas.append((id, formato))
        return info

    monkeypatch.setattr(youtube, "_extraer", extraer)
    return llamadas


def test_consulta_devuelve_los_datos_del_formato_elegido(monkeypatch):
    llamadas = _simular(monkeypatch, {"title": "Conejo", "duration": 634,
                                      "width": 3840, "height": 2160, "fps": 59.94})
    assert consultar(ID) == Video(id=ID, titulo="Conejo", duracion=634, alto=2160, fps=60)
    assert llamadas == [(ID, youtube.FORMATO_CLIP)]


@pytest.mark.parametrize("funcion", [consultar, fuentes_clip])
def test_rechaza_directo(monkeypatch, funcion):
    _simular(monkeypatch, {"is_live": True, "title": "En vivo", "url": "https://v"})
    with pytest.raises(ErrorUsuario, match="directo"):
        funcion(ID)


def test_vertical_es_1080p(monkeypatch):
    _simular(monkeypatch, {"title": "Short", "duration": 30,
                           "width": 1080, "height": 1920, "fps": 30})
    assert consultar(ID).alto == 1080


def test_sin_audio(monkeypatch):
    _simular(monkeypatch, {"url": "https://v", "acodec": "none",
                           "http_headers": {"User-Agent": "x"}})
    assert fuentes_clip(ID) == (Fuente("https://v", {"User-Agent": "x"}), None)


def test_video_y_audio(monkeypatch):
    llamadas = _simular(monkeypatch, {"requested_formats": [
        {"url": "https://v", "http_headers": {"User-Agent": "v"}},
        {"url": "https://a", "http_headers": {"User-Agent": "a"}},
    ]})
    assert fuentes_clip(ID) == (Fuente("https://v", {"User-Agent": "v"}),
                                Fuente("https://a", {"User-Agent": "a"}))
    assert llamadas == [(ID, youtube.FORMATO_CLIP)]


def test_extraer_solo_consulta(monkeypatch, tmp_path):
    usado = {}

    class Falso:
        def __init__(self, opciones):
            usado["opciones"] = opciones

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def extract_info(self, url, download=True):
            usado.update(url=url, download=download)
            return {"id": ID}

    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", Falso)
    monkeypatch.setattr(youtube.herramientas, "ffmpeg", lambda: tmp_path / "ffmpeg.exe")

    assert youtube._extraer(ID, youtube.FORMATO_CLIP) == {"id": ID}
    assert usado["url"] == f"https://www.youtube.com/watch?v={ID}"
    assert usado["download"] is False
    assert usado["opciones"] == {
        "format": youtube.FORMATO_CLIP,
        "format_sort": ["res", "fps"],
        "noplaylist": True,
        "quiet": True,
        "js_runtimes": {"node": {}},
        "ffmpeg_location": str(tmp_path / "ffmpeg.exe"),
    }


@pytest.mark.parametrize("crudo,parte", [
    ("Private video", "privado"), ("Video unavailable", "no está disponible"),
    ("Sign in to confirm you're not a bot", "actualizar.bat"),
    ("Sign in to confirm your age", "iniciar sesión"),
    ("HTTP Error 403: Forbidden", "actualizar.bat"),
    ("getaddrinfo failed", "conexión"), ("No space left on device", "disco"),
    ("algo raro", "actualizar.bat")])
def test_traducir(crudo, parte):
    assert parte in traducir_error(Exception(crudo))


def test_traducir_respeta_los_errores_propios():
    assert traducir_error(ErrorUsuario("El fin supera la duración.")) == "El fin supera la duración."
