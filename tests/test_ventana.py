import socket
import sys
import types
from contextlib import closing

import pytest

from clips import __main__ as arranque
from clips import trabajos, ventana
from clips.trabajos import Cola


class _Aviso:
    def __init__(self):
        self.funciones = []

    def __iadd__(self, funcion):
        self.funciones.append(funcion)
        return self


@pytest.fixture
def abrir(monkeypatch, tmp_path):
    """Ejecuta `main` con una ventana de mentira."""
    hechos = types.SimpleNamespace(creadas=[], mensajes=[], navegador=[], cerradas=[],
                                   cierre=_Aviso(), respuesta=6)

    def crear(titulo, direccion, **_):
        hechos.creadas.append(direccion)
        return types.SimpleNamespace(events=types.SimpleNamespace(closing=hechos.cierre))

    def iniciar(icon):
        assert ventana.ICONO.is_file() and icon == str(ventana.ICONO)

    def mensaje(texto, estilo):
        hechos.mensajes.append(texto)
        return hechos.respuesta

    monkeypatch.setitem(sys.modules, "webview",
                        types.SimpleNamespace(create_window=crear, start=iniciar))
    monkeypatch.setitem(sys.modules, "waitress",
                        types.SimpleNamespace(serve=lambda app, sockets, threads: sockets[0].close()))
    monkeypatch.setattr(ventana, "_mensaje", mensaje)
    monkeypatch.setattr(ventana.webbrowser, "open", hechos.navegador.append)
    monkeypatch.setattr(trabajos, "carpeta_destino", lambda: tmp_path)
    monkeypatch.setattr(Cola, "cerrar", lambda cola: hechos.cerradas.append(cola))
    return hechos


def test_abre_la_ventana_y_cierra_la_cola(abrir):
    with closing(socket.create_server(("127.0.0.1", 0))) as libre:
        puerto = libre.getsockname()[1]
    assert ventana.main(puerto) == 0
    assert abrir.creadas == [f"http://localhost:{puerto}"]
    assert len(abrir.cerradas) == 1 and not abrir.navegador and not abrir.mensajes


@pytest.mark.parametrize("hay_ventana, navegador", [(True, []), (False, ["http://localhost:1"])])
def test_ya_abierta(abrir, monkeypatch, hay_ventana, navegador):
    monkeypatch.setattr(arranque, "ocupar_puerto", lambda puerto: None)
    monkeypatch.setattr(ventana, "_mostrar_abierta", lambda: hay_ventana)
    assert ventana.main(1) == 0
    assert (abrir.creadas, abrir.navegador) == ([], navegador)


def test_puerto_ocupado(abrir, monkeypatch):
    def ocupar(puerto):
        raise arranque.PuertoOcupado("ocupado por otro")

    monkeypatch.setattr(arranque, "ocupar_puerto", ocupar)
    assert ventana.main(1) == 1
    assert abrir.mensajes == ["ocupado por otro"] and not abrir.creadas


@pytest.mark.parametrize("ocupada, respuesta, cierra, preguntas", [
    (False, 7, True, 0), (True, 6, True, 1), (True, 7, False, 1)])
def test_pregunta_antes_de_perder_clips(abrir, ocupada, respuesta, cierra, preguntas):
    abrir.respuesta = respuesta
    cola = types.SimpleNamespace(ocupada=lambda: ocupada)
    assert ventana._puede_cerrar(cola) is cierra
    assert len(abrir.mensajes) == preguntas


def test_si_falta_algo_por_instalar_lo_dice(abrir, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "webview", None)  # como si no estuviera
    monkeypatch.setattr(ventana.ctypes.windll.shell32,
                        "SetCurrentProcessExplicitAppUserModelID", lambda _: 0)
    assert ventana._arrancar() == 1
    assert "iniciar.bat" in abrir.mensajes[0]


def test_acceso_directo(tmp_path):
    import pythoncom
    from win32com.propsys import propsys, pscon
    from win32com.shell import shell

    from clips import accesos

    ruta = accesos.crear(tmp_path)
    assert accesos.crear(tmp_path) == ruta and len(list(tmp_path.iterdir())) == 1
    enlace = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
                                        pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    enlace.QueryInterface(pythoncom.IID_IPersistFile).Load(str(ruta))
    assert enlace.GetPath(0)[0].lower().endswith(r"scripts\pythonw.exe")
    assert enlace.GetArguments() == "-m clips.ventana"
    assert enlace.GetWorkingDirectory() == str(ventana.PROYECTO)
    propiedades = enlace.QueryInterface(propsys.IID_IPropertyStore)
    assert propiedades.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() == ventana.APLICACION
