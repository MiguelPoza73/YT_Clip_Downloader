import _winapi
import threading
import time
import winreg
from pathlib import Path

import pytest

from clips import trabajos, youtube
from clips.corte import PARCIALES
from clips.reglas import ErrorUsuario
from clips.trabajos import Cola, carpeta_destino
from clips.youtube import Fuente, Video

VIDEO = Video(id="aqz-KE-bpKQ", titulo="Conejo", duracion=634, alto=2160, fps=60)
FUENTES = (Fuente("https://v", {}), Fuente("https://a", {}))


def _guardar(video, audio, inicio, fin, destino, avisar, *, duracion_video=None):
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
    consola = capsys.readouterr().err
    assert "HTTP error 403" in consola and "(código 8)" in consola
    assert "SECRETO" not in consola and "googlevideo" not in consola


def test_pide_las_direcciones_justo_antes_de_cada_corte(abrir, monkeypatch):
    pasos = []

    def cortar(video, audio, inicio, fin, destino, avisar, *, duracion_video=None):
        pasos.append(("cortar", video, audio, inicio, fin, duracion_video))

    monkeypatch.setattr(youtube, "fuentes_clip", lambda id: pasos.append(id) or FUENTES)
    cola = abrir(cortar)
    _terminar(cola, cola.crear(VIDEO, [(10, 12), (20, 23)]))
    assert pasos == [VIDEO.id, ("cortar", *FUENTES, 10, 12, 634),
                     VIDEO.id, ("cortar", *FUENTES, 20, 23, 634)]


def test_progreso_y_listo_solo_al_guardar(abrir):
    avisado, seguir = threading.Event(), threading.Event()

    def cortar(video, audio, inicio, fin, destino, avisar, *, duracion_video=None):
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

    def cortar(video, audio, inicio, fin, destino, avisar, *, duracion_video=None):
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


def test_cerrar_interrumpe_el_corte_y_no_empieza_otro(abrir):
    cortes, interrumpido = [], threading.Event()

    def cortar(video, audio, inicio, fin, destino, avisar, *, duracion_video=None):
        cortes.append(inicio)
        try:
            while True:
                avisar(0.1)
                time.sleep(0.005)
        finally:
            interrumpido.set()

    cola = abrir(cortar)
    cola.crear(VIDEO, [(10, 12), (20, 22)])
    _esperar(lambda: cortes)
    cola.cerrar()
    assert interrumpido.is_set()
    assert cortes == [10]
