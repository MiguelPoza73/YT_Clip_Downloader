import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise

import pytest

from clips import corte
from clips.corte import PARCIALES, Cancelado, cortar, orden_ffmpeg
from clips.herramientas import ffmpeg
from clips.reglas import ErrorUsuario
from clips.youtube import Fuente, traducir_error

TROZO = 16 * 1024


def _ffmpeg(*args) -> str:
    """Ejecuta ffmpeg y devuelve lo que escribe en stderr."""
    return subprocess.run([str(ffmpeg()), "-hide_banner", "-nostdin", *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace").stderr


def _crear(ruta, *args):
    # Con barras normales, ffmpeg deja el segmento inicial de fmp4 junto a su lista.
    _ffmpeg(*args, ruta.as_posix())
    assert ruta.stat().st_size > 0
    return ruta


def _paquetes(archivo) -> str:
    """Una línea por paquete: pista, dts, pts, duración, tamaño, ..."""
    return subprocess.run([str(ffmpeg()), "-loglevel", "error", "-i", str(archivo),
                           "-c", "copy", "-f", "framecrc", "-"],
                          capture_output=True, text=True).stdout


def _duracion(texto: str) -> float:
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", texto).groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


def _psnr(clip, muestra, segundo: float) -> float:
    """Parecido entre el primer fotograma del clip y el de la muestra en `segundo`."""
    salida = _ffmpeg("-i", clip, "-ss", segundo, "-i", muestra,
                     "-lavfi", "[0:v][1:v]psnr", "-frames:v", 1, "-f", "null", "-")
    valor = re.search(r"PSNR.* average:(\S+)", salida).group(1)
    return float(valor)


class Servidor:
    """Servidor local que atiende Range, como YouTube, y simula averías de red."""

    def __init__(self, carpeta):
        self.peticiones = []  # (archivo, primer byte, cabeceras)
        self.pausa = 0  # segundos entre trozos
        self.cortes = 0  # cuántas respuestas se cortan a la mitad
        self.topes = {}  # archivo: byte del que nunca se pasa
        self.atascar = False  # al llegar al tope, callar en vez de cerrar
        self.servidos = 0  # bytes de archivo enviados
        self.fallos = {}  # archivo: código HTTP con el que se responde
        self.una_vez = {}  # archivo: código HTTP solo para la primera petición
        self.saltos = {}  # archivo: código HTTP para todo lo que no empiece en 0
        self.cerrando = threading.Event()
        padre = self

        class Manejador(BaseHTTPRequestHandler):
            def do_GET(self):
                nombre = self.path.strip("/")
                archivo = carpeta / nombre
                if not archivo.exists():
                    self.send_error(403)
                    return
                if nombre in padre.fallos:
                    self.send_error(padre.fallos[nombre])
                    return
                if nombre in padre.una_vez:
                    self.send_error(padre.una_vez.pop(nombre))
                    return
                datos = archivo.read_bytes()
                rango = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
                inicio = int(rango[1]) if rango else 0
                fin = int(rango[2]) + 1 if rango and rango[2] else len(datos)
                padre.peticiones.append((nombre, inicio, dict(self.headers)))
                if inicio and nombre in padre.saltos:
                    self.send_error(padre.saltos[nombre])
                    return
                self.send_response(206 if rango else 200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(fin - inicio))
                if rango:
                    self.send_header("Content-Range", f"bytes {inicio}-{fin - 1}/{len(datos)}")
                self.end_headers()
                tope = padre.topes.get(nombre, fin)
                if padre.cortes:
                    padre.cortes -= 1
                    tope = (inicio + fin) // 2
                try:
                    for i in range(inicio, min(fin, tope), TROZO):
                        padre.servidos += self.wfile.write(datos[i:min(i + TROZO, fin, tope)])
                        time.sleep(padre.pausa)
                except ConnectionError:
                    return  # ffmpeg ya tiene lo que quería
                if tope < fin and padre.atascar:
                    padre.cerrando.wait()

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def fuente(self, archivo, **cabeceras) -> Fuente:
        return Fuente(f"http://127.0.0.1:{self.http.server_port}/{archivo.name}", cabeceras)

    def cerrar(self):
        self.cerrando.set()
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture(scope="session")
def carpeta(tmp_path_factory):
    return tmp_path_factory.mktemp("muestras")


@pytest.fixture(scope="session")
def muestra(carpeta):
    """10 s con imagen y tono; fotogramas clave en 0 y 5."""
    return _crear(carpeta / "muestra.mp4",
                  "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=10",
                  "-f", "lavfi", "-i", "sine=duration=10",
                  "-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-pix_fmt", "yuv420p",
                  "-g", "150", "-keyint_min", "150", "-sc_threshold", "0",
                  "-c:a", "aac", "-movflags", "+faststart")


@pytest.fixture(scope="session")
def muestra_muda(carpeta, muestra):
    return _crear(carpeta / "muda.mp4", "-i", muestra, "-an", "-c", "copy",
                  "-movflags", "+faststart")


@pytest.fixture(scope="session")
def audio_51(carpeta):
    """10 s en 5.1: silencio hasta el segundo 5 y tono después."""
    return _crear(carpeta / "audio.m4a",
                  "-f", "lavfi", "-i", "aevalsrc='if(gte(t,5),0.5*sin(2764*t),0)':d=10:s=48000",
                  "-af", "pan=5.1|c0=c0|c1=c0|c2=c0|c3=c0|c4=c0|c5=c0",
                  "-c:a", "aac", "-b:a", "384k", "-movflags", "+faststart")


VIDEO_HLS = ["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=12"]
AUDIO_HLS = ["-f", "lavfi", "-i", "sine=duration=12"]


@pytest.fixture(scope="session")
def webm(carpeta, muestra_muda):
    """Vídeo VP9, audio Opus y los dos juntos, 10 s y con el índice al principio."""
    opciones = ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "2M",
                "-g", "60", "-c:a", "libopus", "-b:a", "256k", "-ac", "2",
                "-cluster_time_limit", "1000", "-cues_to_front", "1"]
    tono = ["-f", "lavfi", "-i", "sine=duration=10"]
    todo = _crear(carpeta / "todo.webm", "-i", muestra_muda, *tono, *opciones)
    copia = ["-c", "copy", "-cluster_time_limit", "1000", "-cues_to_front", "1"]
    return {"todo": todo,
            "video": _crear(carpeta / "video.webm", "-i", todo, "-an", *copia),
            "audio": _crear(carpeta / "audio.webm", "-i", todo, "-vn", *copia)}


def _crear_hls(carpeta, nombre, tipo, *entradas):
    """Lista HLS con segmentos de 2 s; `tipo` es mpegts o fmp4."""
    ext = "ts" if tipo == "mpegts" else "m4s"
    return _crear(carpeta / f"{nombre}.m3u8", *entradas,
                  "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                  "-force_key_frames", "expr:gte(t,n_forced*2)", "-c:a", "aac",
                  "-hls_time", "2", "-hls_list_size", "0", "-hls_segment_type", tipo,
                  "-hls_fmp4_init_filename", f"{nombre}-inicial.mp4",
                  "-hls_segment_filename", (carpeta / f"{nombre}-%d.{ext}").as_posix())


@pytest.fixture(scope="session")
def listas(carpeta):
    """(contenido, tipo): (lista, segmento de 6 a 8 s)"""
    resultado = {}
    for tipo, ext in (("mpegts", "ts"), ("fmp4", "m4s")):
        for contenido, entradas in (("todo", VIDEO_HLS + AUDIO_HLS), ("video", VIDEO_HLS),
                                    ("audio", AUDIO_HLS)):
            nombre = f"{contenido}-{tipo}"
            resultado[contenido, tipo] = (_crear_hls(carpeta, nombre, tipo, *entradas),
                                          carpeta / f"{nombre}-3.{ext}")
    return resultado


@pytest.fixture
def servidor(carpeta):
    s = Servidor(carpeta)
    yield s
    s.cerrar()


@pytest.fixture
def red_impaciente(monkeypatch):
    """Esperas cortas para que las averías se prueben en segundos."""
    monkeypatch.setattr(corte, "ESPERA_RED", 0.5)
    monkeypatch.setattr(corte, "PAUSA_REINTENTO", 0)


def _callar(_):
    pass


def _sin_restos(destino):
    return not destino.exists() and list((destino.parent / PARCIALES).iterdir()) == []


# --- orden ---

def test_orden_con_audio_aparte(tmp_path):
    orden = orden_ffmpeg(Fuente("https://v", {"A": "1", "B": "2"}), Fuente("https://a", {"C": "3"}),
                         80, 125, tmp_path / "x.mp4")
    primera, segunda = [i for i, o in enumerate(orden) if o == "-i"]
    video, audio, salida = orden[:primera], orden[primera + 2:segunda], orden[segunda + 2:]
    assert (orden[primera + 1], orden[segunda + 1]) == ("https://v", "https://a")
    for entrada, cabeceras in ((video, "A: 1\r\nB: 2"), (audio, "C: 3")):
        assert entrada[entrada.index("-ss") + 1] == "80"
        assert entrada[entrada.index("-headers") + 1] == cabeceras
        assert "-t" not in entrada and "-seg_max_retry" not in entrada
    assert salida[salida.index("-t") + 1] == "45"
    assert [salida[i + 1] for i, o in enumerate(salida) if o == "-map"] == ["0:v:0", "1:a:0"]
    texto = " ".join(salida)
    for opcion in ("-c:v libx264", "-crf 16", "-preset ultrafast", "-pix_fmt yuv420p",
                   "-c:a aac", "-b:a 256k"):
        assert opcion in texto
    assert orden[-1] == str(tmp_path / "x.mp4")


def test_orden_con_hls_reintenta_los_segmentos(tmp_path):
    orden = orden_ffmpeg(Fuente("https://v/lista.m3u8", {"A": "1"}), Fuente("https://a", {}),
                         0, 5, tmp_path / "x.mp4")
    assert orden.count("-seg_max_retry") == 1
    assert orden.index("-seg_max_retry") < orden.index("-i")
    assert orden[orden.index("-headers") + 1] == "A: 1\r\n"


def test_orden_sin_audio_aparte_usa_el_del_video_si_lo_hay(tmp_path):
    orden = orden_ffmpeg(Fuente("https://v", {}), None, 0, 5, tmp_path / "x.mp4")
    assert orden.count("-i") == 1
    assert [orden[i + 1] for i, o in enumerate(orden) if o == "-map"] == ["0:v:0", "0:a:0?"]


# --- clip bueno ---

def test_corte_exacto(servidor, muestra, tmp_path):
    destino = tmp_path / "Clip [0.03-0.07].mp4"
    cortar(servidor.fuente(muestra), None, 3, 7, destino, _callar)
    datos = _ffmpeg("-i", destino)
    assert _duracion(datos) == pytest.approx(4.0, abs=0.1)
    assert "640x360" in datos and "30 fps" in datos
    assert "Video: h264" in datos and "yuv420p" in datos and "Audio: aac" in datos
    assert list((tmp_path / PARCIALES).iterdir()) == []


def test_primer_fotograma_correcto(servidor, muestra, tmp_path):
    destino = tmp_path / "clip.mp4"
    cortar(servidor.fuente(muestra), None, 3, 7, destino, _callar)
    parecido = _psnr(destino, muestra, 3)
    assert parecido > 35
    # El fotograma siguiente se parece menos: la medida distingue un solo fotograma.
    assert _psnr(destino, muestra, 3 + 1 / 30) < parecido - 3


def test_salta_al_tramo_sin_leer_lo_anterior(servidor, muestra_muda, tmp_path):
    servidor.pausa = 0.002  # sin pausa, el servidor llena la conexión antes del salto
    destino = tmp_path / "clip.mp4"
    cortar(servidor.fuente(muestra_muda), None, 7, 9, destino, _callar)
    assert _duracion(_ffmpeg("-i", destino)) == pytest.approx(2.0, abs=0.1)
    assert _psnr(destino, muestra_muda, 7) > 35
    # El fotograma clave anterior está en el segundo 5, a mitad del archivo.
    tamano = muestra_muda.stat().st_size
    assert max(p[1] for p in servidor.peticiones) > tamano * 0.3
    # El tramo leído es de 5 a 9 s; el resto es el índice y lo que ya iba de camino.
    assert servidor.servidos < tamano * 0.75


def test_audio_aparte_sincronizado_y_con_sus_canales(servidor, muestra, audio_51, tmp_path):
    destino = tmp_path / "clip.mp4"
    # `muestra` ya lleva un tono continuo: si se usara ese audio, no habría silencio.
    cortar(servidor.fuente(muestra), servidor.fuente(audio_51), 3, 7, destino, _callar)
    datos = _ffmpeg("-i", destino)
    assert _duracion(datos) == pytest.approx(4.0, abs=0.1)
    assert datos.count("Audio:") == 1 and "5.1" in datos
    silencio = _ffmpeg("-i", destino, "-af", "silencedetect=noise=-40dB:d=0.5",
                       "-f", "null", "-")
    # El tono empieza en el segundo 5 de la fuente: 2 s después del inicio del clip.
    assert float(re.search(r"silence_end: ([\d.]+)", silencio)[1]) == pytest.approx(2.0, abs=0.05)


def test_sin_audio(servidor, muestra_muda, tmp_path):
    destino = tmp_path / "clip.mp4"
    cortar(servidor.fuente(muestra_muda), None, 3, 7, destino, _callar)
    datos = _ffmpeg("-i", destino)
    assert "Video: h264" in datos and "Audio:" not in datos


def test_envia_las_cabeceras_de_cada_fuente(servidor, muestra_muda, audio_51, tmp_path):
    cortar(servidor.fuente(muestra_muda, **{"User-Agent": "del-video"}),
           servidor.fuente(audio_51, **{"User-Agent": "del-audio"}),
           0, 1, tmp_path / "clip.mp4", _callar)
    agentes = {(nombre, cabeceras["User-Agent"]) for nombre, _, cabeceras in servidor.peticiones}
    assert agentes == {("muda.mp4", "del-video"), ("audio.m4a", "del-audio")}


def test_fuente_que_no_es_http(muestra, tmp_path):
    destino = tmp_path / "clip.mp4"
    cortar(Fuente(str(muestra), {"User-Agent": "x"}), None, 3, 4, destino, _callar)
    assert _duracion(_ffmpeg("-i", destino)) == pytest.approx(1.0, abs=0.1)


@pytest.mark.parametrize("tipo", ["mpegts", "fmp4"])
def test_hls_intacto(servidor, listas, tmp_path, tipo):
    destino = tmp_path / "clip.mp4"
    cortar(servidor.fuente(listas["todo", tipo][0]), None, 5, 9, destino, _callar)
    datos = _ffmpeg("-i", destino)
    assert _duracion(datos) == pytest.approx(4.0, abs=0.1)
    assert "Video: h264" in datos and "Audio: aac" in datos


@pytest.mark.parametrize("tipo", ["mpegts", "fmp4"])
def test_audio_hls_intacto(servidor, listas, muestra_muda, tmp_path, tipo):
    destino = tmp_path / "clip.mp4"
    cortar(servidor.fuente(muestra_muda), servidor.fuente(listas["audio", tipo][0]),
           5, 9, destino, _callar)
    assert "Audio: aac" in _ffmpeg("-i", destino)


@pytest.mark.parametrize("inicio, fin", [(3, 6), (7, 10)])  # en medio y hasta el final
def test_webm_intacto(servidor, webm, tmp_path, inicio, fin):
    destino = tmp_path / "clip.mp4"
    cortar(servidor.fuente(webm["video"]), servidor.fuente(webm["audio"]),
           inicio, fin, destino, _callar)
    datos = _ffmpeg("-i", destino)
    assert _duracion(datos) == pytest.approx(3.0, abs=0.1)
    assert "Video: h264" in datos and "Audio: aac" in datos


@pytest.fixture(scope="session")
def quieto(carpeta, muestra_muda):
    """Vídeo cuya imagen no cambia entre los segundos 3 y 6."""
    return _crear(carpeta / "quieto.mp4", "-i", muestra_muda,
                  "-vf", "select='not(between(t,3.01,6))'", "-fps_mode", "vfr")


@pytest.mark.parametrize("inicio, fin, con_audio", [
    (2, 5, True), (3, 5, True), (4, 8, False),
])
def test_imagen_quieta(quieto, audio_51, tmp_path, inicio, fin, con_audio):
    audio = Fuente(str(audio_51), {}) if con_audio else None
    cortar(Fuente(str(quieto), {}), audio, inicio, fin, tmp_path / "clip.mp4", _callar)
    assert "Video: h264" in _ffmpeg("-i", tmp_path / "clip.mp4")


def test_audio_directo_que_acaba_antes_es_del_video(carpeta, muestra_muda, audio_51, tmp_path):
    corto = _crear(carpeta / "corto.m4a", "-i", audio_51, "-t", "6", "-c", "copy")
    cortar(Fuente(str(muestra_muda), {}), Fuente(str(corto), {}), 3, 9,
           tmp_path / "clip.mp4", _callar)
    assert (tmp_path / "clip.mp4").exists()


def test_pocos_fotogramas_por_segundo_en_hls(carpeta, tmp_path):
    lento = _crear_hls(carpeta, "lento", "mpegts", *VIDEO_HLS, "-r", "1", "-bf", "0")
    cortar(Fuente(str(lento), {}), None, 3, 9, tmp_path / "clip.mp4", _callar)
    assert (tmp_path / "clip.mp4").exists()


def test_progreso(servidor, muestra, tmp_path, monkeypatch):
    """También comprueba que no se para un clip lento que sigue avanzando."""
    monkeypatch.setattr(corte, "ESPERA_AVANCE", 1.5)
    servidor.pausa = 0.02
    valores = []
    antes = time.monotonic()
    cortar(servidor.fuente(muestra), None, 0, 9, tmp_path / "clip.mp4", valores.append)
    assert time.monotonic() - antes > 2  # más que el límite
    assert valores == sorted(set(valores))
    assert 0 < valores[0] < 1 and valores[-1] == 1.0


# --- fallos ---

def test_fallo_no_deja_restos(servidor, carpeta, tmp_path):
    destino = tmp_path / "clip.mp4"
    with pytest.raises(RuntimeError, match="403") as error:
        cortar(servidor.fuente(carpeta / "no-existe.mp4"), None, 3, 7, destino, _callar)
    assert _sin_restos(destino)
    # Las direcciones de YouTube van firmadas: no deben acabar en ningún registro.
    assert "127.0.0.1" not in str(error.value)
    assert "rechazado" in traducir_error(error.value)


def test_rechazo_al_saltar_al_tramo(servidor, muestra_muda, tmp_path):
    servidor.saltos[muestra_muda.name] = 403
    destino = tmp_path / "clip.mp4"
    with pytest.raises(RuntimeError) as error:
        cortar(servidor.fuente(muestra_muda), None, 7, 9, destino, _callar)
    assert "rechazado" in traducir_error(error.value)
    assert _sin_restos(destino)


@pytest.mark.parametrize("cortada, inicio, parte, codigo", [
    # Desde 0 se corta a mitad de lectura; desde 7 se rechaza el salto al tramo.
    ("video", 0, 0.5, 403), ("video", 0, 0.5, 404),
    ("audio", 0, 0.7, 503),
    ("audio", 7, 0.3, 403), ("audio", 7, 0.3, 404),
    ("todo", 7, 0.3, 403),
])
def test_webm_cortado_y_rechazado(servidor, webm, muestra_muda, tmp_path,
                                  cortada, inicio, parte, codigo):
    """ffmpeg no reintenta tras un error HTTP y termina con código 0."""
    archivo = webm[cortada]
    servidor.topes[archivo.name] = int(archivo.stat().st_size * parte)
    servidor.saltos[archivo.name] = codigo
    video = servidor.fuente(muestra_muda if cortada == "audio" else archivo)
    audio = servidor.fuente(archivo) if cortada == "audio" else None
    destino = tmp_path / "clip.mp4"
    with pytest.raises((RuntimeError, ErrorUsuario)) as error:
        cortar(video, audio, inicio, 9, destino, _callar)
    assert ("rechazado" if codigo == 403 else "conexión") in traducir_error(error.value)
    assert _sin_restos(destino)


@pytest.mark.parametrize("con_hls", [False, True])
def test_mp4_cortado_entre_dos_paquetes_y_rechazado(servidor, listas, muestra_muda, tmp_path,
                                                    con_hls):
    """El error HTTP es el único aviso: ningún paquete queda a medias.

    Con el audio por HLS, un error pasajero de ese audio no debe taparlo.
    """
    audio = None
    if con_hls:
        lista, segmento = listas["audio", "fmp4"]
        servidor.una_vez[segmento.name] = 503
        audio = servidor.fuente(lista)
    paquetes = re.findall(r"^0,(?:[^,]*,){3} *(\d+)", _paquetes(muestra_muda), re.M)
    datos = muestra_muda.read_bytes()
    primero = datos.index(b"mdat") + 4  # una sola pista: van seguidos y en orden
    assert primero + sum(map(int, paquetes)) == len(datos)
    servidor.topes[muestra_muda.name] = primero + sum(map(int, paquetes[:180]))
    servidor.saltos[muestra_muda.name] = 404
    destino = tmp_path / "clip.mp4"
    with pytest.raises(ErrorUsuario, match="conexión"):
        cortar(servidor.fuente(muestra_muda), audio, 0, 9, destino, _callar)
    assert servidor.una_vez == {}
    assert _sin_restos(destino)


def test_webm_cortado_sin_error_http(webm, carpeta, tmp_path):
    datos = webm["video"].read_bytes()
    roto = carpeta / "roto.webm"
    roto.write_bytes(datos[:len(datos) // 2])
    destino = tmp_path / "clip.mp4"
    with pytest.raises(ErrorUsuario, match="conexión"):
        cortar(Fuente(str(roto), {}), None, 3, 9, destino, _callar)
    assert _sin_restos(destino)


def test_audio_aparte_sin_sonido_en_el_tramo(carpeta, muestra_muda, audio_51, tmp_path):
    """Sin ningún aviso de ffmpeg, un clip que se queda sin pista de audio es un error."""
    breve = _crear(carpeta / "breve.m4a", "-i", audio_51, "-t", "2", "-c", "copy")
    destino = tmp_path / "clip.mp4"
    with pytest.raises(ErrorUsuario, match="sonido"):
        cortar(Fuente(str(muestra_muda), {}), Fuente(str(breve), {}), 5, 6, destino, _callar)
    assert _sin_restos(destino)


def test_no_sobrescribe(servidor, muestra, tmp_path):
    destino = tmp_path / "clip.mp4"
    destino.write_bytes(b"anterior")
    with pytest.raises(FileExistsError):
        cortar(servidor.fuente(muestra), None, 3, 7, destino, _callar)
    assert destino.read_bytes() == b"anterior"
    assert servidor.peticiones == []


def test_no_sobrescribe_si_el_destino_aparece_a_mitad(servidor, muestra, tmp_path):
    destino = tmp_path / "clip.mp4"
    with pytest.raises(FileExistsError):
        cortar(servidor.fuente(muestra), None, 3, 4, destino,
               lambda _: destino.write_bytes(b"ajeno"))
    assert destino.read_bytes() == b"ajeno"
    assert list((tmp_path / PARCIALES).iterdir()) == []


@pytest.mark.parametrize("excepcion", [ValueError, KeyboardInterrupt])
def test_interrupcion_para_ffmpeg(monkeypatch, servidor, muestra, tmp_path, excepcion):
    procesos = []

    class Popen(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            procesos.append(self)

    monkeypatch.setattr(corte.subprocess, "Popen", Popen)
    servidor.pausa = 0.03
    destino = tmp_path / "clip.mp4"
    valores = []

    def avisar(valor):
        valores.append(valor)
        raise excepcion

    with pytest.raises(excepcion):
        cortar(servidor.fuente(muestra), None, 3, 7, destino, avisar)
    assert valores[0] < 1  # se interrumpió a medias, no al final
    assert len(procesos) == 1 and procesos[0].returncode not in (None, 0)
    assert _sin_restos(destino)


def test_cancelar_con_la_red_atascada(servidor, muestra_muda, tmp_path):
    """Sin avances no se llama a `avisar`: la cancelación no puede depender de él."""
    servidor.topes[muestra_muda.name] = muestra_muda.stat().st_size // 2
    servidor.atascar = True
    destino = tmp_path / "clip.mp4"
    cancelar = threading.Event()
    marcas = []

    def cancelar_atascado():
        parcial = destino.parent / PARCIALES / destino.name
        limite = time.monotonic() + 10
        while not parcial.exists() and time.monotonic() < limite:
            time.sleep(0.01)
        time.sleep(1)  # para que agote lo recibido
        marcas.append((parcial.exists(), time.monotonic()))
        cancelar.set()

    threading.Thread(target=cancelar_atascado, daemon=True).start()
    with pytest.raises(Cancelado):
        cortar(servidor.fuente(muestra_muda), None, 3, 9, destino, _callar, cancelar=cancelar)
    [(habia_parcial, momento)] = marcas
    assert habia_parcial and time.monotonic() - momento < 2
    assert _sin_restos(destino)


def test_cancelar_antes_de_empezar(servidor, muestra, tmp_path):
    cancelar = threading.Event()
    cancelar.set()
    destino = tmp_path / "clip.mp4"
    with pytest.raises(Cancelado):
        cortar(servidor.fuente(muestra), None, 3, 4, destino, _callar, cancelar=cancelar)
    assert servidor.peticiones == [] and not destino.exists()


def test_cancelar_en_el_ultimo_momento_no_guarda_el_clip(servidor, muestra, tmp_path):
    cancelar = threading.Event()
    destino = tmp_path / "clip.mp4"

    def avisar(progreso):
        if progreso == 1:
            cancelar.set()

    with pytest.raises(Cancelado):
        cortar(servidor.fuente(muestra), None, 3, 4, destino, avisar, cancelar=cancelar)
    assert _sin_restos(destino)


def test_se_recupera_de_un_corte_de_red(servidor, muestra, tmp_path):
    servidor.cortes = 1
    destino = tmp_path / "clip.mp4"
    cortar(servidor.fuente(muestra), None, 3, 9, destino, _callar)
    assert servidor.cortes == 0
    assert _duracion(_ffmpeg("-i", destino)) == pytest.approx(6.0, abs=0.1)


@pytest.mark.parametrize("cortada", ["video", "audio"])
def test_conexion_perdida_no_da_un_clip_corto(servidor, muestra_muda, audio_51, tmp_path,
                                              red_impaciente, cortada):
    archivo = {"video": muestra_muda, "audio": audio_51}[cortada]
    servidor.topes[archivo.name] = archivo.stat().st_size // 2
    destino = tmp_path / "clip.mp4"
    with pytest.raises(ErrorUsuario, match="conexión"):
        cortar(servidor.fuente(muestra_muda), servidor.fuente(audio_51), 3, 9, destino, _callar)
    assert _sin_restos(destino)


@pytest.mark.parametrize("parte", [0, 0.5])  # al abrir y a mitad de lectura
def test_red_atascada_termina(servidor, muestra_muda, tmp_path, red_impaciente, parte):
    servidor.topes[muestra_muda.name] = int(muestra_muda.stat().st_size * parte)
    servidor.atascar = True
    destino = tmp_path / "clip.mp4"
    antes = time.monotonic()
    with pytest.raises(ErrorUsuario, match="conexión"):
        cortar(servidor.fuente(muestra_muda), None, 3, 9, destino, _callar)
    assert time.monotonic() - antes < 15
    assert _sin_restos(destino)


@pytest.mark.parametrize("tipo, averia", [
    ("mpegts", "falta"), ("mpegts", "truncado"),
    ("fmp4", "falta"), ("fmp4", "truncado"), ("fmp4", "atascado"),
])
def test_hls_con_un_segmento_danado(servidor, listas, tmp_path, red_impaciente, tipo, averia):
    lista, segmento = listas["todo", tipo]
    if averia == "falta":
        servidor.fallos[segmento.name] = 404
    else:
        servidor.topes[segmento.name] = segmento.stat().st_size // 2
        servidor.atascar = averia == "atascado"
    destino = tmp_path / "clip.mp4"
    with pytest.raises(ErrorUsuario, match="conexión"):
        cortar(servidor.fuente(lista), None, 5, 9, destino, _callar)
    assert _sin_restos(destino)


def test_hls_con_un_segmento_rechazado(servidor, listas, tmp_path):
    lista, segmento = listas["todo", "mpegts"]
    servidor.fallos[segmento.name] = 403
    destino = tmp_path / "clip.mp4"
    with pytest.raises(RuntimeError) as error:
        cortar(servidor.fuente(lista), None, 5, 9, destino, _callar)
    assert "rechazado" in traducir_error(error.value)
    assert _sin_restos(destino)


@pytest.mark.parametrize("contenido, codigo", [
    ("todo", 503), ("todo", 403), ("video", 503), ("audio", 403),
])
def test_hls_se_recupera_de_un_error_http(servidor, listas, muestra_muda, webm, tmp_path,
                                          contenido, codigo):
    """Todo por HLS, o solo el vídeo o el audio y lo otro directo."""
    lista, segmento = listas[contenido, "fmp4" if contenido == "audio" else "mpegts"]
    servidor.una_vez[segmento.name] = codigo
    fuentes = {"todo": (lista, None), "video": (lista, webm["audio"]),
               "audio": (muestra_muda, lista)}[contenido]
    destino = tmp_path / "clip.mp4"
    cortar(*(f and servidor.fuente(f) for f in fuentes), 5, 9, destino, _callar)
    assert servidor.una_vez == {}
    tiempos = corte._tiempos(destino)
    # Con imagen y sonido en la misma lista, el primer fotograma cae antes del inicio.
    assert len(tiempos["video"]) >= 119
    for marcas in tiempos.values():
        assert marcas[0] < 0.1 and marcas[-1] > 3.9
        assert max(b - a for a, b in pairwise(marcas)) < 0.1


@pytest.mark.parametrize("codigo, parte", [(403, "rechazado"), (503, "conexión")])
def test_error_http_de_la_fuente_directa_junto_a_uno_pasajero_de_hls(
        servidor, listas, webm, tmp_path, codigo, parte):
    lista, segmento = listas["video", "mpegts"]
    servidor.una_vez[segmento.name] = 503
    archivo = webm["audio"]
    servidor.topes[archivo.name] = int(archivo.stat().st_size * 0.7)
    servidor.saltos[archivo.name] = codigo
    destino = tmp_path / "clip.mp4"
    with pytest.raises((RuntimeError, ErrorUsuario)) as error:
        cortar(servidor.fuente(lista), servidor.fuente(archivo), 0, 9, destino, _callar)
    assert parte in traducir_error(error.value)
    assert servidor.una_vez == {}
    assert _sin_restos(destino)


DIRECTA = "[https @ 0a] No trailing CRLF found in HTTP header. Adding it.\n"


@pytest.mark.parametrize("texto, directas, perdida", [
    ("[https @ 0b] HTTP error 503 Service Unavailable\n", 0, False),
    (DIRECTA + "[https @ 0b] HTTP error 503 Service Unavailable\n", 1, False),
    (DIRECTA + "[https @ 0a] HTTP error 503 Service Unavailable\n", 1, True),
    # Si ffmpeg cambia sus avisos y no se sabe de quién es el error, se da por perdida.
    ("[https @ 0b] HTTP error 503 Service Unavailable\n", 1, True),
    ("HTTP error 503 Service Unavailable\n", 0, True),
    (DIRECTA, 1, False),
])
def test_de_que_fuente_es_un_error_http(texto, directas, perdida):
    assert corte._directa_perdida(texto, directas) is perdida


def test_hls_con_el_segmento_inicial_rechazado_tras_el_salto(servidor, listas, tmp_path):
    """ffmpeg lo pide al abrir y otra vez al saltar; sin él no lee ningún segmento."""
    inicial = "todo-fmp4-inicial.mp4"

    class Peticiones(list):
        def append(self, peticion):
            super().append(peticion)
            if peticion[0] == inicial:
                servidor.fallos[inicial] = 403

    servidor.peticiones = Peticiones()
    destino = tmp_path / "clip.mp4"
    with pytest.raises(RuntimeError) as error:
        cortar(servidor.fuente(listas["todo", "fmp4"][0]), None, 5, 9, destino, _callar)
    assert "rechazado" in traducir_error(error.value)
    assert _sin_restos(destino)


def test_hueco_en_hls_sin_avisos_de_ffmpeg(servidor, listas, tmp_path, monkeypatch):
    """La medida de la imagen basta aunque cambien los textos de ffmpeg."""
    monkeypatch.setattr(corte, "_LECTURA_CORTADA", ())
    lista, segmento = listas["todo", "mpegts"]
    servidor.fallos[segmento.name] = 404
    destino = tmp_path / "clip.mp4"
    # También puede ser una pausa del vídeo: no se culpa solo a la conexión.
    with pytest.raises(ErrorUsuario, match="pausa"):
        cortar(servidor.fuente(lista), None, 5, 9, destino, _callar)
    assert _sin_restos(destino)


def test_sin_avance_se_para(servidor, muestra_muda, tmp_path, monkeypatch):
    """Con las esperas de red normales, ffmpeg tardaría minutos en rendirse."""
    monkeypatch.setattr(corte, "ESPERA_AVANCE", 2)
    servidor.topes[muestra_muda.name] = muestra_muda.stat().st_size // 2
    servidor.atascar = True
    destino = tmp_path / "clip.mp4"
    antes = time.monotonic()
    with pytest.raises(ErrorUsuario, match="conexión"):
        cortar(servidor.fuente(muestra_muda), None, 3, 9, destino, _callar)
    assert time.monotonic() - antes < 10
    assert _sin_restos(destino)


def test_no_poder_borrar_el_parcial_no_tapa_el_error(muestra, tmp_path, monkeypatch):
    def no_borrar(*args, **kwargs):
        raise PermissionError("en uso")

    def avisar(_):
        raise ValueError("el original")

    monkeypatch.setattr(corte.Path, "unlink", no_borrar)
    with pytest.raises(ValueError, match="el original"):
        cortar(Fuente(str(muestra), {}), None, 3, 4, tmp_path / "clip.mp4", avisar)


@pytest.mark.parametrize("tipo", ["mpegts", "fmp4"])
@pytest.mark.parametrize("averia", ["truncado", "atascado"])
def test_audio_hls_con_un_segmento_danado(servidor, listas, muestra_muda, tmp_path,
                                          red_impaciente, tipo, averia):
    lista, segmento = listas["audio", tipo]
    servidor.topes[segmento.name] = segmento.stat().st_size // 2
    servidor.atascar = averia == "atascado"
    destino = tmp_path / "clip.mp4"
    with pytest.raises(ErrorUsuario, match="conexión"):
        cortar(servidor.fuente(muestra_muda), servidor.fuente(lista), 5, 9, destino, _callar)
    assert _sin_restos(destino)


def test_audio_hls_corto_solo_vale_al_final_del_video(carpeta, muestra_muda, tmp_path):
    lista = _crear_hls(carpeta, "corto", "fmp4", "-f", "lavfi", "-i", "sine=duration=9.4")
    video, audio = Fuente(str(muestra_muda), {}), Fuente(str(lista), {})
    destino = tmp_path / "clip.mp4"
    with pytest.raises(ErrorUsuario, match="sonido"):
        cortar(video, audio, 6, 10, destino, _callar, duracion_video=11)
    assert _sin_restos(destino)
    cortar(video, audio, 6, 10, destino, _callar, duracion_video=10)
    assert destino.exists()


def test_tramo_sin_ningun_fotograma(quieto, audio_51, tmp_path):
    destino = tmp_path / "clip.mp4"
    with pytest.raises(ErrorUsuario, match="imagen"):
        cortar(Fuente(str(quieto), {}), Fuente(str(audio_51), {}), 4, 5, destino, _callar)
    assert _sin_restos(destino)


def test_rechazo_seguido_de_atasco_es_un_rechazo(servidor, listas, tmp_path, monkeypatch):
    monkeypatch.setattr(corte, "ESPERA_AVANCE", 2)
    lista, segmento = listas["todo", "mpegts"]
    servidor.fallos[segmento.name] = 403
    servidor.topes[segmento.name.replace("-3.", "-4.")] = 0
    servidor.atascar = True
    destino = tmp_path / "clip.mp4"
    with pytest.raises(RuntimeError) as error:
        cortar(servidor.fuente(lista), None, 5, 9, destino, _callar)
    assert "rechazado" in traducir_error(error.value)
    assert _sin_restos(destino)
