import _winapi
import socket
import subprocess
import sys
import threading
import time
import winreg
from pathlib import Path

import pytest

from clips import corte, trabajos, youtube
from clips.corte import PARCIALES
from clips.reglas import ErrorUsuario
from clips.trabajos import Cola, carpeta_destino
from clips.youtube import Fuente, Fuentes, Video

VIDEO = Video(id="aqz-KE-bpKQ", titulo="Conejo", duracion=634, alto=2160, fps=60)
FUENTES = Fuentes(Fuente("https://v", {}), Fuente("https://a", {}), alto=2160, fps=60)


def _guardar(video, audio, inicio, fin, destino, avisar, **_):
    """Hace de `cortar`: guarda un clip falso."""
    avisar(0.5)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(f"{inicio}-{fin}")


@pytest.fixture
def abrir(tmp_path, monkeypatch):
    """Crea colas sin red ni ffmpeg y las cierra al acabar la prueba."""
    monkeypatch.setattr(youtube, "fuentes_clip", lambda id: FUENTES)
    colas = []

    def _abrir(cortar=_guardar):
        if cortar:
            monkeypatch.setattr(trabajos, "cortar", cortar)
        colas.append(Cola(tmp_path))
        return colas[-1]

    yield _abrir
    for cola in colas:
        cola.cerrar()


def _esperar(condicion):
    limite = time.monotonic() + 5
    while not condicion():
        assert time.monotonic() < limite, "la cola no ha avanzado"
        time.sleep(0.005)


def _terminar(cola, trabajo) -> list[dict]:
    _esperar(lambda: all(e["estado"] in ("listo", "error") for e in cola.estado(trabajo)))
    return cola.estado(trabajo)


# Carpeta de destino

def _registro(monkeypatch, valor):
    """Simula el registro de Windows; `valor` puede ser una excepción."""
    claves = []

    class Clave:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    def abrir_clave(raiz, ruta):
        claves.append((raiz, ruta))
        return Clave()

    def leer(clave, nombre):
        claves.append(nombre)
        if isinstance(valor, Exception):
            raise valor
        return valor, winreg.REG_EXPAND_SZ

    monkeypatch.setattr(winreg, "OpenKey", abrir_clave)
    monkeypatch.setattr(winreg, "QueryValueEx", leer)
    return claves


def test_carpeta_destino_del_registro(monkeypatch):
    claves = _registro(monkeypatch, r"%DISCO_PRUEBA%\Mis descargas")
    monkeypatch.setenv("DISCO_PRUEBA", "D:")
    assert carpeta_destino() == Path(r"D:\Mis descargas\Clips YouTube")
    raiz, ruta = claves[0]
    assert raiz == winreg.HKEY_CURRENT_USER and ruta.endswith("User Shell Folders")
    assert claves[1] == "{374DE290-123F-4565-9164-39C4925E467B}"


@pytest.mark.parametrize("valor", [FileNotFoundError(), "", r"%NO_DEFINIDA%\Descargas"])
def test_carpeta_destino_sin_registro_util(monkeypatch, valor):
    _registro(monkeypatch, valor)
    monkeypatch.delenv("NO_DEFINIDA", raising=False)
    monkeypatch.setenv("USERPROFILE", r"C:\Users\prueba")
    assert carpeta_destino() == Path(r"C:\Users\prueba\Downloads\Clips YouTube")


# Limpieza al arrancar

def test_limpia_parciales_al_arrancar(abrir, tmp_path):
    parciales = tmp_path / PARCIALES
    parciales.mkdir()
    (parciales / "a medias.mp4").write_text("x")
    (parciales / "otro.mp4").write_text("x")
    (tmp_path / "bueno.mp4").write_text("x")
    abrir()
    assert list(parciales.iterdir()) == []
    assert (tmp_path / "bueno.mp4").exists()


def test_un_parcial_bloqueado_no_impide_arrancar(abrir, tmp_path):
    parciales = tmp_path / PARCIALES
    parciales.mkdir()
    (parciales / "a.mp4").write_text("x")
    (parciales / "z.mp4").write_text("x")
    with open(parciales / "a.mp4"):  # Windows no deja borrar un archivo abierto
        cola = abrir()
        assert [p.name for p in parciales.iterdir()] == ["a.mp4"]
        assert _terminar(cola, cola.crear(VIDEO, [(1, 2)]))[0]["estado"] == "listo"


def test_la_limpieza_no_sale_de_la_carpeta(abrir, tmp_path):
    ajena = tmp_path / "ajena"
    ajena.mkdir()
    (ajena / "importante.txt").write_text("x")
    _winapi.CreateJunction(str(ajena), str(tmp_path / PARCIALES))
    abrir()
    assert (ajena / "importante.txt").exists()


# Cola

def test_un_fallo_no_para_los_demas(abrir):
    def cortar(video, audio, inicio, *resto, **opciones):
        if inicio == 20:
            raise ErrorUsuario("Motivo claro.")
        _guardar(video, audio, inicio, *resto, **opciones)

    cola = abrir(cortar)
    clips = _terminar(cola, cola.crear(VIDEO, [(10, 12), (20, 22), (30, 32)]))
    assert clips == [
        {"nombre": "Conejo [0.10-0.12].mp4", "estado": "listo", "progreso": 1.0, "error": None},
        {"nombre": "Conejo [0.20-0.22].mp4", "estado": "error", "progreso": 0.0,
         "error": "Motivo claro."},
        {"nombre": "Conejo [0.30-0.32].mp4", "estado": "listo", "progreso": 1.0, "error": None},
    ]
    assert (cola.carpeta / "Conejo [0.30-0.32].mp4").read_text() == "30-32"


def test_error_desconocido_se_traduce_y_se_registra_sin_direcciones(abrir, capsys):
    def cortar(*_, **__):
        raise RuntimeError("HTTP error 403 en https://rr1.googlevideo.com/videoplayback?sig=SECRETO "
                           "with url: /videoplayback?sig=SECRETO (código 8)")

    cola = abrir(cortar)
    [clip] = _terminar(cola, cola.crear(VIDEO, [(10, 12)]))
    assert clip["estado"] == "error"
    assert clip["error"].startswith("YouTube ha rechazado la petición.")
    consola = ""
    limite = time.monotonic() + 5
    # El estado cambia antes de que se escriba el detalle, que acaba con el mensaje.
    while "(código 8)\n" not in consola and time.monotonic() < limite:
        time.sleep(0.005)
        consola += capsys.readouterr().err
    assert "HTTP error 403" in consola and "(código 8)" in consola
    assert "SECRETO" not in consola and "googlevideo" not in consola


def test_pide_las_direcciones_justo_antes_de_cada_corte(abrir, monkeypatch):
    pasos = []

    def cortar(video, audio, inicio, fin, destino, avisar, *, duracion_video, **_):
        pasos.append(("cortar", video, audio, inicio, fin, duracion_video))

    monkeypatch.setattr(youtube, "fuentes_clip", lambda id: pasos.append(id) or FUENTES)
    cola = abrir(cortar)
    _terminar(cola, cola.crear(VIDEO, [(10, 12), (20, 23)]))
    assert pasos == [VIDEO.id, ("cortar", FUENTES.video, FUENTES.audio, 10, 12, 634),
                     VIDEO.id, ("cortar", FUENTES.video, FUENTES.audio, 20, 23, 634)]


def _ofrecer(monkeypatch, *calidades) -> list:
    """Cada consulta da la calidad siguiente; devuelve las que quedan por dar."""
    quedan = [Fuentes(Fuente(f"https://v{alto}", {}), None, alto, fps) for alto, fps in calidades]
    monkeypatch.setattr(youtube, "fuentes_clip", lambda id: quedan.pop(0))
    return quedan


@pytest.mark.parametrize("peor", [(360, 60), (2160, 30), (2160, None)])
def test_con_menos_calidad_se_vuelve_a_consultar(abrir, monkeypatch, peor):
    usadas = []

    def cortar(video, *resto, **opciones):
        usadas.append(video.url)
        _guardar(video, *resto, **opciones)

    quedan = _ofrecer(monkeypatch, peor, (2160, 60))
    cola = abrir(cortar)
    [clip] = _terminar(cola, cola.crear(VIDEO, [(10, 12)]))
    assert clip["estado"] == "listo"
    assert usadas == ["https://v2160"] and quedan == []


def test_con_menos_calidad_dos_veces_no_se_guarda(abrir, monkeypatch, tmp_path):
    quedan = _ofrecer(monkeypatch, (360, 30), (360, 30), (2160, 60))
    cola = abrir()
    clips = _terminar(cola, cola.crear(VIDEO, [(10, 12), (20, 22)]))
    assert [c["estado"] for c in clips] == ["error", "listo"]
    assert "menos calidad" in clips[0]["error"] and "más tarde" in clips[0]["error"]
    assert quedan == []
    assert [p.name for p in tmp_path.glob("*.mp4")] == ["Conejo [0.20-0.22].mp4"]


@pytest.mark.parametrize("anunciado, ofrecido", [(None, None), (None, 30), (30, 60)])
def test_con_la_misma_calidad_o_mas_no_se_repite_la_consulta(abrir, monkeypatch,
                                                             anunciado, ofrecido):
    quedan = _ofrecer(monkeypatch, (1080, ofrecido))
    video = Video(id=VIDEO.id, titulo="Conejo", duracion=634, alto=1080, fps=anunciado)
    cola = abrir()
    assert _terminar(cola, cola.crear(video, [(10, 12)]))[0]["estado"] == "listo"
    assert quedan == []


def test_un_fallo_interno_no_pide_actualizar(abrir):
    def cortar(*_, **__):
        raise ZeroDivisionError("fallo")

    cola = abrir(cortar)
    [clip] = _terminar(cola, cola.crear(VIDEO, [(10, 12)]))
    assert "interno" in clip["error"]


def test_progreso_y_listo_solo_al_guardar(abrir):
    avisado, seguir = threading.Event(), threading.Event()

    def cortar(video, audio, inicio, fin, destino, avisar, **_):
        avisar(1.0)
        avisado.set()
        assert seguir.wait(5)

    cola = abrir(cortar)
    trabajo = cola.crear(VIDEO, [(10, 12), (20, 22)])
    assert avisado.wait(5)
    primero, segundo = cola.estado(trabajo)
    assert (primero["estado"], primero["progreso"]) == ("descargando", 1.0)
    assert (segundo["estado"], segundo["progreso"]) == ("espera", 0.0)
    primero["estado"] = "cambiado"  # es una copia
    assert cola.estado(trabajo)[0]["estado"] == "descargando"
    seguir.set()
    assert [e["estado"] for e in _terminar(cola, trabajo)] == ["listo", "listo"]


def test_tramos_repetidos_no_se_pisan(abrir, tmp_path):
    cola = abrir()
    clips = _terminar(cola, cola.crear(VIDEO, [(10, 12), (10, 12)]))
    assert [c["nombre"] for c in clips] == ["Conejo [0.10-0.12].mp4", "Conejo [0.10-0.12] (2).mp4"]
    assert all((tmp_path / c["nombre"]).exists() for c in clips)


def test_nombre_ocupado_a_medio_corte(abrir, tmp_path):
    destinos = []

    def cortar(video, audio, inicio, fin, destino, avisar, **_):
        destinos.append(destino.name)
        if len(destinos) == 1:
            destino.write_text("de otro programa")
            raise FileExistsError(destino)
        destino.write_text("clip")

    cola = abrir(cortar)
    [clip] = _terminar(cola, cola.crear(VIDEO, [(10, 12)]))
    assert (clip["estado"], clip["nombre"]) == ("listo", "Conejo [0.10-0.12] (2).mp4")
    assert (tmp_path / "Conejo [0.10-0.12].mp4").read_text() == "de otro programa"
    assert (tmp_path / clip["nombre"]).read_text() == "clip"


def test_un_archivo_en_lugar_de_parciales_no_repite_sin_fin(abrir, tmp_path):
    (tmp_path / PARCIALES).write_text("x")
    cola = abrir(cortar=None)  # el de verdad: falla antes de llamar a ffmpeg
    [clip] = _terminar(cola, cola.crear(VIDEO, [(10, 12)]))
    assert clip["estado"] == "error"


def test_trabajo_desconocido(abrir):
    with pytest.raises(KeyError):
        abrir().estado("no-existe")


def test_cerrar_mata_un_ffmpeg_atascado_y_no_empieza_otro(abrir, tmp_path, monkeypatch):
    procesos = []

    class Popen(subprocess.Popen):
        def __init__(self, *args, **opciones):
            super().__init__(*args, **opciones)
            procesos.append(self)

    monkeypatch.setattr(corte.subprocess, "Popen", Popen)
    with socket.create_server(("127.0.0.1", 0)) as mudo:  # acepta conexiones y no contesta
        fuente = Fuente(f"http://127.0.0.1:{mudo.getsockname()[1]}/v", {})
        monkeypatch.setattr(youtube, "fuentes_clip", lambda id: Fuentes(fuente, None, alto=2160, fps=60))
        cola = abrir(cortar=None)
        trabajo = cola.crear(VIDEO, [(10, 12), (20, 22)])
        mudo.settimeout(10)
        conexion, _ = mudo.accept()  # ffmpeg ya está esperando la respuesta
        with conexion:
            [proceso] = procesos
            assert proceso.poll() is None
            inicio = time.monotonic()
            cola.cerrar()
            assert time.monotonic() - inicio < 2
            assert proceso.poll() is not None
    assert len(procesos) == 1
    assert [c["error"] for c in cola.estado(trabajo)] == [None, None]
    assert list((tmp_path / PARCIALES).iterdir()) == []
    assert list(tmp_path.glob("*.mp4")) == []


def test_cerrar_mientras_se_piden_las_direcciones_no_empieza_el_corte(abrir, monkeypatch):
    pidiendo, seguir = threading.Event(), threading.Event()

    def fuentes(id):
        pidiendo.set()
        assert seguir.wait(5)
        return FUENTES

    monkeypatch.setattr(youtube, "fuentes_clip", fuentes)
    cortes = []
    monkeypatch.setattr(corte, "_ejecutar", lambda *args: cortes.append(args))
    cola = abrir(cortar=None)
    trabajo = cola.crear(VIDEO, [(10, 12)])
    assert pidiendo.wait(5)
    threading.Timer(0.1, seguir.set).start()
    cola.cerrar()
    assert cortes == []
    assert cola.estado(trabajo)[0]["error"] is None


def test_una_consola_averiada_no_para_la_cola(abrir, monkeypatch):
    class Averiada:
        def write(self, _):
            raise OSError("sin consola")

        def flush(self):
            raise OSError("sin consola")

    def cortar(video, audio, inicio, *resto, **opciones):
        if inicio == 10:
            raise RuntimeError("fallo")
        _guardar(video, audio, inicio, *resto, **opciones)

    monkeypatch.setattr(sys, "stderr", Averiada())
    cola = abrir(cortar)
    clips = _terminar(cola, cola.crear(VIDEO, [(10, 12), (20, 22)]))
    assert [c["estado"] for c in clips] == ["error", "listo"]


def test_el_error_se_ve_aunque_falle_el_registro(abrir, monkeypatch):
    vistos = []

    def cortar(*_, **__):
        raise RuntimeError("fallo")

    monkeypatch.setattr(trabajos, "registrar",
                        lambda e: vistos.append(cola.estado(trabajo[0])[0]["estado"]))
    cola = abrir(cortar)
    trabajo = []
    with cola._cerrojo:  # el hilo no avanza hasta que se conoce el id del trabajo
        trabajo.append(cola.crear(VIDEO, [(10, 12)]))
    _esperar(lambda: vistos)
    assert vistos == ["error"]


def test_ocupada(tmp_path, monkeypatch):
    cola = Cola(tmp_path)
    try:
        assert not cola.ocupada()
        for estados, ocupada in [(["listo", "error"], False), (["listo", "espera"], True),
                                 (["descargando"], True)]:
            cola._trabajos["x"] = [{"estado": estado} for estado in estados]
            assert cola.ocupada() is ocupada
    finally:
        cola.cerrar()
