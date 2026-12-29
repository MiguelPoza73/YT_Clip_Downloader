"""Arranque: `python -m clips`."""
import ctypes
import http.client
import json
import socket
import sys
import webbrowser
from ctypes import wintypes

import waitress

from clips.servidor import crear_app
from clips.trabajos import Cola, carpeta_destino

PUERTO = 8756
ESPERA_PING = 5  # segundos


def _reservar(puerto: int) -> socket.socket | None:
    """Ocupa el puerto, solo para este PC; `None` si ya lo tiene otro."""
    zocalo = socket.socket()
    try:
        # Sin esto, Windows permite que dos programas compartan un puerto.
        zocalo.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        zocalo.bind(("127.0.0.1", puerto))
        zocalo.listen()
    except OSError:
        zocalo.close()
        return None
    return zocalo


def _ya_abierta(puerto: int) -> bool:
    """Indica si quien ocupa el puerto es esta aplicación; `OSError` si no contesta."""
    conexion = http.client.HTTPConnection("127.0.0.1", puerto, timeout=ESPERA_PING)
    try:
        conexion.request("GET", "/api/ping")
        return json.loads(conexion.getresponse().read()) == {"app": "clips-youtube"}
    except OSError:
        raise
    except (http.client.HTTPException, ValueError):
        return False
    finally:
        conexion.close()


def _al_cerrar_ventana(cola: Cola):
    """Cierra la cola si se cierra la ventana; hay que conservar lo que devuelve."""
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
    def atender(evento):
        if evento != 0:  # el 0 es Ctrl+C, que ya llega como KeyboardInterrupt
            cola.cerrar()
        return False  # que Windows siga con el cierre

    ctypes.windll.kernel32.SetConsoleCtrlHandler(atender, True)
    return atender


def main(puerto: int = PUERTO) -> int:
    direccion = f"http://localhost:{puerto}"
    # Antes que la cola, que al crearse borra los clips a medias: podrían ser de otra
    # ventana de esta aplicación.
    zocalo = _reservar(puerto)
    if zocalo is None:
        try:
            abierta = _ya_abierta(puerto)
        except OSError:
            print(f"El puerto {puerto} está ocupado y no responde. "
                  "Espera un momento y vuelve a intentarlo.")
            return 1
        if abierta:
            webbrowser.open(direccion)
            return 0
        print(f"El puerto {puerto} está ocupado por otro programa. "
              "Ciérralo y vuelve a abrir Clips de YouTube.")
        return 1
    cola = Cola(carpeta_destino())
    _aviso = _al_cerrar_ventana(cola)
    print(f"Clips de YouTube está abierto en {direccion}\nPara apagarlo, cierra esta ventana.")
    webbrowser.open(direccion)
    try:
        waitress.serve(crear_app(cola, puerto), sockets=[zocalo], threads=8)
    finally:
        cola.cerrar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
