"""Arranque en ventana propia: `pythonw -m clips.ventana`, que es lo que abre el icono.

Solo se importa arriba lo que trae Python: si falta algo por instalar, hay que poder decirlo.
"""
import ctypes
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

TITULO = "Clips de YouTube y TikTok"
APLICACION = "Clips.Ventana"  # con el mismo en los accesos directos, Windows los agrupa
PROYECTO = Path(__file__).parents[1]
ICONO = PROYECTO / "clips" / "icono.ico"
REGISTRO = PROYECTO / "registro.txt"  # aquí no hay consola donde escribir

_PREGUNTA, _ERROR, _DELANTE = 0x04 | 0x30, 0x10, 0x10000  # MessageBox
_SI = 6


def _mensaje(texto: str, estilo: int) -> int:
    return ctypes.windll.user32.MessageBoxW(None, texto, TITULO, estilo | _DELANTE)


def _mostrar_abierta() -> bool:
    """Trae al frente la ventana que ya estaba abierta, si la hay."""
    import win32con
    import win32gui

    ventana = win32gui.FindWindow(None, TITULO)
    if not ventana:
        return False
    if win32gui.IsIconic(ventana):
        win32gui.ShowWindow(ventana, win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(ventana)
    except win32gui.error:
        pass  # Windows a veces solo deja que parpadee en la barra de tareas
    return True


def _puede_cerrar(cola) -> bool:
    return not cola.ocupada() or _mensaje(
        "Hay clips sin terminar y se perderán si cierras.\n\n¿Quieres cerrar igualmente?",
        _PREGUNTA) == _SI


def main(puerto: int | None = None) -> int:
    import waitress
    import webview

    from clips.__main__ import PUERTO, PuertoOcupado, ocupar_puerto
    from clips.servidor import crear_app
    from clips.trabajos import Cola, carpeta_destino

    puerto = puerto or PUERTO
    direccion = f"http://localhost:{puerto}"
    try:
        zocalo = ocupar_puerto(puerto)
    except PuertoOcupado as e:
        _mensaje(str(e), _ERROR)
        return 1
    if zocalo is None:
        # Si se abrió con iniciar.bat no hay ventana, pero sí página.
        if not _mostrar_abierta():
            webbrowser.open(direccion)
        return 0
    cola = Cola(carpeta_destino())
    threading.Thread(target=waitress.serve, args=(crear_app(cola, puerto),),
                     kwargs={"sockets": [zocalo], "threads": 8}, daemon=True).start()
    try:
        ventana = webview.create_window(TITULO, direccion, width=1000, height=860,
                                        min_size=(420, 520))
        ventana.events.closing += lambda: _puede_cerrar(cola)
        webview.start(icon=str(ICONO))
    finally:
        cola.cerrar()
    return 0


def _arrancar() -> int:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APLICACION)
    try:
        return main()
    except Exception:
        traceback.print_exc()
        _mensaje("No se ha podido abrir el programa.\n\nAbre iniciar.bat, en la carpeta del "
                 f"programa, para repararlo:\n{PROYECTO}", _ERROR)
        return 1


if __name__ == "__main__":
    if sys.stderr is None:  # con pythonw
        try:
            sys.stdout = sys.stderr = open(REGISTRO, "w", encoding="utf-8", buffering=1)
        except OSError:
            pass  # lo tiene otra copia abierta, o no se puede escribir
    sys.exit(_arrancar())
