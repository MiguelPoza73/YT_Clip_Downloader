"""Poner al día yt-dlp desde la página. Hace lo mismo que actualizar.bat."""
import re
import subprocess
import sys
from contextlib import contextmanager, suppress
from importlib.metadata import version
from pathlib import Path

import pywintypes
import requests
import win32con
import win32file

from clips.reglas import ErrorUsuario

ENTORNO = Path(sys.prefix)
ESPERA = 20  # segundos


def _numeros(texto: str) -> list[int]:
    return [int(n) for n in re.findall(r"\d+", texto)]  # 2026.12.06 y 2026.12.6 son la misma


def _python(*argumentos: str) -> bool:
    """Ejecuta el Python del entorno, sin ventana; indica si ha ido bien."""
    return subprocess.run([str(ENTORNO / "Scripts" / "python.exe"), *argumentos],
                          stdin=subprocess.DEVNULL, capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0


@contextmanager
def _cerrojo():
    """El archivo que usan los .bat: nunca trabajan dos a la vez."""
    try:
        archivo = win32file.CreateFile(
            str(ENTORNO.parent / ".venv.lock"), win32con.GENERIC_WRITE, 0, None,
            win32con.CREATE_ALWAYS, win32con.FILE_FLAG_DELETE_ON_CLOSE, None)
    except pywintypes.error:
        raise ErrorUsuario("Ya se está actualizando o preparando el programa. "
                           "Espera a que termine.") from None
    try:
        yield
    finally:
        archivo.Close()


def actualizar() -> str:
    """Instala la última versión de yt-dlp y devuelve el texto para quien usa la página."""
    try:
        respuesta = requests.get("https://pypi.org/pypi/yt-dlp/json", timeout=ESPERA)
        respuesta.raise_for_status()
        ultima = respuesta.json()["info"]["version"]
    except requests.RequestException:
        raise ErrorUsuario("No se ha podido buscar la actualización. "
                           "Revisa tu conexión a internet.") from None
    if _numeros(version("yt-dlp")) >= _numeros(ultima):
        return "Ya tienes la última versión."
    hecho, a_medias = ENTORNO / "instalado.txt", ENTORNO / "actualizando.txt"
    with _cerrojo():
        # Sin instalado.txt, si esto se corta a medias, iniciar.bat lo instala todo de nuevo.
        with suppress(FileNotFoundError):
            hecho.replace(a_medias)
        bien = _python("-m", "pip", "install", "-q", "--disable-pip-version-check", "-U",
                       "yt-dlp[default]")
        if not bien and not _python("-c", "import yt_dlp.extractor.extractors, yt_dlp_ejs"):
            raise ErrorUsuario("La actualización ha fallado a medias. Cierra el programa y abre "
                               "iniciar.bat, en su carpeta, para repararlo.")
        with suppress(FileNotFoundError):
            a_medias.replace(hecho)
    if not bien:
        raise ErrorUsuario("No se ha podido actualizar; la versión que tenías sigue funcionando.")
    return "Actualizado. Cierra el programa y vuelve a abrirlo para usar la versión nueva."
