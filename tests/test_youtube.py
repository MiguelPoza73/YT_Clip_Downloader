import pytest

from clips import youtube
from clips.reglas import ErrorUsuario
from clips.youtube import Fuente, Video, consultar, fuentes_clip, traducir_error

ID = "aqz-KE-bpKQ"


def _simular(monkeypatch, info):
    """Sustituye la consulta a YouTube y devuelve las llamadas recibidas."""
    llamadas = []
    # yt-dlp siempre informa el protocolo de cada formato elegido
    for formato_elegido in info.get("requested_formats") or [info]:
        formato_elegido.setdefault("protocol", "https")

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


@pytest.mark.parametrize("funcion", [consultar, fuentes_clip])
def test_rechaza_directo_recien_terminado(monkeypatch, funcion):
    _simular(monkeypatch, {"is_live": False, "live_status": "post_live",
                           "url": "https://v", "protocol": "http_dash_segments"})
    with pytest.raises(ErrorUsuario, match="procesando.*más tarde"):
        funcion(ID)


@pytest.mark.parametrize("info", [
    {"url": "https://v", "protocol": "http_dash_segments"},
    {"requested_formats": [{"url": "https://v", "protocol": "https"},
                           {"url": "https://a", "protocol": "http_dash_segments"}]},
])
def test_rechaza_protocolo_que_ffmpeg_no_puede_leer(monkeypatch, info):
    _simular(monkeypatch, info)
    with pytest.raises(ErrorUsuario, match="formato"):
        fuentes_clip(ID)


@pytest.mark.parametrize("protocolo", ["http", "https", "m3u8", "m3u8_native"])
def test_admite_protocolos_que_ffmpeg_lee(monkeypatch, protocolo):
    _simular(monkeypatch, {"url": "https://v", "protocol": protocolo})
    assert fuentes_clip(ID) == (Fuente("https://v", {}), None)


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
    registro = usado["opciones"].pop("logger")
    assert registro is youtube._SILENCIO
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


@pytest.mark.parametrize("crudo,parte", [
    ("Sign in to confirm you're not a bot", "robot"),
    ("HTTP Error 403: Forbidden", "rechazado"),
    ("This live event will begin in 3 days.", "todavía no ha empezado"),
    ("Premieres in 5 hours", "todavía no ha empezado"),
    ("Requested format is not available. Use --list-formats", "ninguna versión")])
def test_traducir_con_mensaje_propio(crudo, parte):
    mensaje = traducir_error(Exception(crudo))
    assert parte in mensaje
    # actualizar.bat no arregla un estreno ni la falta de formatos
    assert ("actualizar.bat" in mensaje) == (parte in ("robot", "rechazado"))


def test_yt_dlp_no_escribe_en_la_consola_y_conserva_el_error(monkeypatch, tmp_path, capsys):
    def extraer_con_avisos(ydl, url, download=True):
        ydl.to_screen("progreso")
        ydl.report_warning("aviso")
        ydl.report_error("Private video")

    monkeypatch.setattr(youtube.yt_dlp.YoutubeDL, "extract_info", extraer_con_avisos)
    monkeypatch.setattr(youtube.herramientas, "ffmpeg", lambda: tmp_path / "ffmpeg.exe")

    with pytest.raises(youtube.yt_dlp.utils.DownloadError) as error:
        youtube._extraer(ID, youtube.FORMATO_CLIP)
    assert "privado" in traducir_error(error.value)
    assert capsys.readouterr() == ("", "")


def test_traducir_respeta_los_errores_propios():
    assert traducir_error(ErrorUsuario("El fin supera la duración.")) == "El fin supera la duración."
