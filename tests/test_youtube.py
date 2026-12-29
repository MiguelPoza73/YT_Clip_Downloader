import pytest
from yt_dlp.utils import DownloadError, YoutubeDLError

from clips import youtube
from clips.reglas import ErrorUsuario
from clips.youtube import Fuente, Fuentes, Video, consultar, fuentes_clip, traducir_error

ID = "aqz-KE-bpKQ"


def _simular(monkeypatch, info):
    """Sustituye la consulta a YouTube y devuelve las llamadas recibidas."""
    llamadas = []
    info = {"width": 1920, "height": 1080, "fps": 30, **info}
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


def test_sin_dato_de_fotogramas(monkeypatch):
    """yt-dlp da `None` cuando YouTube dice 1 fps o menos."""
    _simular(monkeypatch, {"title": "Diapositivas", "duration": 60, "url": "https://v",
                           "fps": None})
    assert consultar(ID).fps is None
    assert fuentes_clip(ID).fps is None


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
    assert fuentes_clip(ID) == Fuentes(Fuente("https://v", {}), None, alto=1080, fps=30)


def test_vertical_es_1080p(monkeypatch):
    _simular(monkeypatch, {"title": "Short", "duration": 30,
                           "width": 1080, "height": 1920, "fps": 30})
    assert consultar(ID).alto == 1080


def test_sin_audio(monkeypatch):
    _simular(monkeypatch, {"url": "https://v", "acodec": "none",
                           "http_headers": {"User-Agent": "x"}})
    assert fuentes_clip(ID) == Fuentes(Fuente("https://v", {"User-Agent": "x"}), None,
                                       alto=1080, fps=30)


def test_video_y_audio(monkeypatch):
    llamadas = _simular(monkeypatch, {"requested_formats": [
        {"url": "https://v", "http_headers": {"User-Agent": "v"}},
        {"url": "https://a", "http_headers": {"User-Agent": "a"}},
    ], "width": 3840, "height": 2160, "fps": 59.94})
    assert fuentes_clip(ID) == Fuentes(Fuente("https://v", {"User-Agent": "v"}),
                                       Fuente("https://a", {"User-Agent": "a"}),
                                       alto=2160, fps=60)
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
        "format_sort": ["res", "fps", "lang"],
        "noplaylist": True,
        "quiet": True,
        "js_runtimes": {"node": {}},
        "ffmpeg_location": str(tmp_path / "ffmpeg.exe"),
    }


# Elección de formatos, con el selector de yt-dlp y formatos inventados

def _video(id, alto, fps=30, **datos):
    return {"format_id": id, "url": f"https://{id}", "ext": "mp4", "vcodec": "avc1",
            "acodec": "none", "width": alto * 16 // 9, "height": alto, "fps": fps,
            "dynamic_range": "SDR", **datos}


def _audio(id, idioma, canales, **datos):
    return {"format_id": id, "url": f"https://{id}", "ext": "m4a", "vcodec": "none",
            "acodec": "mp4a.40.2", "language_preference": idioma, "audio_channels": canales,
            **datos}


# El orden que añade el extractor de YouTube: por sí solo, pone los canales antes del idioma.
ORDEN_YOUTUBE = ("quality", "res", "fps", "hdr:12", "source", "vcodec", "channels", "acodec",
                 "lang", "proto")


def _elegir(monkeypatch, *formatos) -> list[str]:
    def extraer(ydl, url, download=True):
        return ydl.process_ie_result({"id": ID, "title": "x", "extractor": "youtube",
                                      "formats": list(formatos),
                                      "_format_sort_fields": ORDEN_YOUTUBE}, download=False)

    monkeypatch.setattr(youtube.yt_dlp.YoutubeDL, "extract_info", extraer)
    info = youtube._extraer(ID, youtube.FORMATO_CLIP)
    return [f["format_id"] for f in info.get("requested_formats") or [info]]


def test_el_audio_original_gana_a_un_doblaje_con_mas_canales(monkeypatch):
    assert _elegir(monkeypatch, _video("v", 1080), _audio("original", 10, 2, tbr=128),
                   _audio("doblaje", -1, 6, tbr=384)) == ["v", "original"]


def test_del_idioma_original_se_elige_el_mejor_audio(monkeypatch):
    assert _elegir(monkeypatch, _video("v", 1080), _audio("estereo", 10, 2, tbr=128),
                   _audio("envolvente", 10, 6, tbr=384)) == ["v", "envolvente"]


def test_no_se_elige_la_imagen_ampliada_por_ia(monkeypatch):
    # yt-dlp numera los identificadores repetidos: 399-sr-0, 399-sr-1.
    assert _elegir(monkeypatch, _video("134", 360), _video("399-sr", 1080),
                   _video("401-sr", 2160), _video("401-sr", 2160, tbr=1),
                   _audio("a", 10, 2)) == ["134", "a"]


def test_no_se_elige_la_imagen_ampliada_con_audio_incluido(monkeypatch):
    con_audio = {"acodec": "mp4a.40.2"}
    assert _elegir(monkeypatch, _video("18", 360, **con_audio),
                   _video("22-sr", 720, **con_audio)) == ["18"]


# Mensajes

@pytest.mark.parametrize("crudo,parte", [
    ("Private video", "privado"), ("Video unavailable", "no está disponible"),
    ("Sign in to confirm you're not a bot", "actualizar.bat"),
    ("Sign in to confirm your age", "iniciar sesión"),
    ("HTTP Error 403: Forbidden", "actualizar.bat"),
    ("getaddrinfo failed", "conexión"), ("No space left on device", "disco"),
    ("algo raro", "actualizar.bat")])
def test_traducir(crudo, parte):
    assert parte in traducir_error(DownloadError(crudo))


@pytest.mark.parametrize("crudo,parte", [
    ("Join this channel to get access to members-only content like this video, and other "
     "exclusive perks.", "miembros"),
    ("Video unavailable. The uploader has not made this video available in your country",
     "país"),
    ("Unable to download API page: HTTP Error 429: Too Many Requests", "dentro de un rato"),
    ("Unable to download API page: ('Connection aborted.', RemoteDisconnected('Remote end "
     "closed connection without response'))", "conexión"),
    ("Connection reset by peer", "conexión"),
    ("[WinError 10054] Se ha forzado la interrupción de una conexión existente", "conexión"),
    ("Failed to establish a new connection: [WinError 10061] No se puede establecer una "
     "conexión", "conexión"),
    ("Video unavailable. This live stream recording is not available.", "grabación")])
def test_traducir_lo_que_no_arregla_actualizar(crudo, parte):
    mensaje = traducir_error(DownloadError(crudo))
    assert parte in mensaje and "actualizar.bat" not in mensaje


def test_un_fallo_interno_no_culpa_a_youtube():
    mensaje = traducir_error(RuntimeError("ffmpeg ha fallado (código 1):\nalgo raro"))
    assert "interno" in mensaje
    assert "YouTube" not in mensaje and "actualizar.bat" not in mensaje


def test_un_fallo_inesperado_de_yt_dlp_pide_actualizar(monkeypatch):
    def extraer(ydl, url, download=True):
        raise TypeError("algo raro")

    monkeypatch.setattr(youtube.yt_dlp.YoutubeDL, "extract_info", extraer)
    with pytest.raises(YoutubeDLError) as error:
        youtube._extraer(ID, youtube.FORMATO_CLIP)
    assert "actualizar.bat" in traducir_error(error.value)
    assert isinstance(error.value.__cause__, TypeError)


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


# TikTok

TIKTOK = "7039716639834656002"


def _elegir_tiktok(monkeypatch, *formatos, cookie=None):
    vistas = []

    def extraer(ydl, url, download=True):
        vistas.append((url, download))
        if cookie:
            ydl.cookiejar.set_cookie(youtube.yt_dlp.cookies.http.cookiejar.Cookie(
                0, "tt", cookie, None, False, ".tiktok.com", True, True, "/", True, True,
                None, False, None, None, {}))
        return ydl.process_ie_result({
            "id": TIKTOK, "title": "x", "duration": 11, "extractor": "TikTok",
            "extractor_key": "TikTok", "formats": [{**f} for f in formatos]}, download=False)

    monkeypatch.setattr(youtube.yt_dlp.YoutubeDL, "extract_info", extraer)
    return vistas


def _tiktok(id, ancho, **datos):
    return {"format_id": id, "url": f"https://v.tiktok.com/{id}", "ext": "mp4",
            "vcodec": "h265", "acodec": "aac", "width": ancho,
            "height": ancho * 16 // 9 if ancho else None,
            "http_headers": {"Referer": "r"}, **datos}


def test_tiktok_elige_la_mejor_imagen_sin_marca_de_agua(monkeypatch):
    vistas = _elegir_tiktok(
        monkeypatch,
        _tiktok("audio", None, vcodec="none"), _tiktok("play", 576, vcodec="h264"),
        _tiktok("bueno", 1080), _tiktok("ilegible", 1440, vcodec="bytevc2"),
        _tiktok("download", 2160), cookie="anonima")
    assert consultar(TIKTOK) == Video(id=TIKTOK, titulo="x", duracion=11, alto=1080, fps=None)
    fuentes = fuentes_clip(TIKTOK)
    assert fuentes.video.url == "https://v.tiktok.com/bueno" and fuentes.audio is None
    assert fuentes.video.cabeceras["Referer"] == "r"
    assert fuentes.video.cabeceras["Cookie"] == "tt=anonima"
    assert vistas == [(f"https://www.tiktok.com/@_/video/{TIKTOK}", False)] * 2


def test_tiktok_guarda_la_version_ligera_para_la_vista_previa(monkeypatch):
    monkeypatch.setattr(youtube, "_previas", {})
    _elegir_tiktok(monkeypatch, _tiktok("audio", None, vcodec="none"),
                   _tiktok("ligero", 576, vcodec="h264"), _tiktok("medio", 720, vcodec="h264"),
                   _tiktok("bueno", 1080), cookie="anonima")
    assert youtube.previa(TIKTOK) is None
    consultar(TIKTOK)
    assert youtube.previa(TIKTOK).url == "https://v.tiktok.com/ligero"
    assert youtube.previa(TIKTOK).cabeceras["Cookie"] == "tt=anonima"


def test_solo_se_recuerdan_las_ultimas_vistas_previas(monkeypatch):
    monkeypatch.setattr(youtube, "_previas", {})
    formato = {"format_id": "p", "url": "u", "vcodec": "h264", "acodec": "aac", "height": 9}
    for n in range(12):
        youtube._guardar_previa(str(n), {"formats": [formato]})
    assert list(youtube._previas) == [str(n) for n in range(2, 12)]


def test_tiktok_solo_con_marca_de_agua(monkeypatch):
    _elegir_tiktok(monkeypatch, _tiktok("download", 1080))
    with pytest.raises(YoutubeDLError) as error:
        consultar(TIKTOK)
    assert "ninguna versión" in traducir_error(error.value)


def test_enlace_corto_de_tiktok(monkeypatch):
    monkeypatch.setattr(youtube, "_preguntar", lambda url, **_: {
        "url": f"https://www.tiktok.com/@x/video/{TIKTOK}?share=1"})
    assert youtube.id_de_enlace_corto("https://vm.tiktok.com/ZTR45GpSF/") == TIKTOK


def test_enlace_corto_que_no_lleva_a_un_video(monkeypatch):
    def preguntar(url, **_):
        raise youtube.yt_dlp.utils.UnsupportedError("https://www.tiktok.com/")

    monkeypatch.setattr(youtube, "_preguntar", preguntar)
    with pytest.raises(ErrorUsuario, match="Pega el enlace"):
        youtube.id_de_enlace_corto("https://vm.tiktok.com/ZTR45GpSF/")


@pytest.mark.parametrize("crudo,parte", [
    ("Your IP address is blocked from accessing this post", "TikTok no deja ver"),
    ("TikTok is requiring login for access to this content", "TikTok obliga a iniciar sesión"),
    ("This post may not be comfortable for some audiences. Log in for access",
     "TikTok obliga a iniciar sesión"),
    ("Video not available, status code 10204", "no está disponible"),
    ("HTTP Error 403: Forbidden", "TikTok ha rechazado")])
def test_traducir_tiktok(crudo, parte):
    mensaje = traducir_error(DownloadError(crudo), youtube.sitio(TIKTOK))
    assert parte in mensaje and "YouTube" not in mensaje
