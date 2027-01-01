"""Crea los accesos directos del escritorio y del menú Inicio: `python -m clips.accesos`."""
import sys
from pathlib import Path

import pythoncom
from win32com.propsys import propsys, pscon
from win32com.shell import shell, shellcon

from clips.ventana import APLICACION, ICONO, PROYECTO, TITULO


def crear(carpeta: Path) -> Path:
    """Acceso directo que abre la ventana; si ya existe, lo pone al día."""
    enlace = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
                                        pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    enlace.SetPath(str(Path(sys.prefix) / "Scripts" / "pythonw.exe"))
    enlace.SetArguments("-m clips.ventana")
    enlace.SetWorkingDirectory(str(PROYECTO))
    enlace.SetIconLocation(str(ICONO), 0)
    enlace.SetDescription("Saca clips de vídeos de YouTube y TikTok")
    propiedades = enlace.QueryInterface(propsys.IID_IPropertyStore)
    propiedades.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APLICACION))
    propiedades.Commit()
    ruta = carpeta / f"{TITULO}.lnk"
    enlace.QueryInterface(pythoncom.IID_IPersistFile).Save(str(ruta), 0)
    return ruta


def main() -> None:
    for carpeta in (shellcon.CSIDL_DESKTOPDIRECTORY, shellcon.CSIDL_PROGRAMS):
        crear(Path(shell.SHGetFolderPath(0, carpeta, None, 0)))


if __name__ == "__main__":
    main()
