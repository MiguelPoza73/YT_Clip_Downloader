"""Programas externos que usa la aplicación, dentro de la carpeta del proyecto."""
import os
import shutil
import threading
from pathlib import Path

import imageio_ffmpeg

FFMPEG = Path(__file__).resolve().parent.parent / "bin" / "ffmpeg.exe"
_cerrojo = threading.Lock()


def ffmpeg() -> Path:
    """Ruta de `bin/ffmpeg.exe`; la primera vez lo copia de imageio-ffmpeg."""
    with _cerrojo:
        if not FFMPEG.exists():
            FFMPEG.parent.mkdir(exist_ok=True)
            # Con nombre temporal, una copia a medias no pasa por buena.
            temporal = FFMPEG.with_name(f"ffmpeg.{os.getpid()}.tmp")
            try:
                shutil.copyfile(imageio_ffmpeg.get_ffmpeg_exe(), temporal)
                os.replace(temporal, FFMPEG)
            finally:
                temporal.unlink(missing_ok=True)
    return FFMPEG
