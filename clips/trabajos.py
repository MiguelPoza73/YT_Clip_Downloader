"""Cola de descargas: un solo hilo saca los clips en orden."""
import os
import queue
import re
import sys
import threading
import traceback
import uuid
import winreg
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from clips import youtube
from clips.corte import PARCIALES, Cancelado, cortar
from clips.reglas import ErrorUsuario, nombre_clip, ruta_libre
from clips.youtube import Fuentes, Video

_DESCARGAS = "{374DE290-123F-4565-9164-39C4925E467B}"  # la carpeta Descargas en el registro
_ESPERA_CIERRE = 4  # segundos; al cerrar la ventana, Windows solo da 5


def carpeta_destino() -> Path:
    """`Clips YouTube` dentro de Descargas, aunque se haya movido a otro sitio."""
    descargas = Path.home() / "Downloads"
    with suppress(OSError):
        with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as clave:
            ruta = Path(os.path.expandvars(winreg.QueryValueEx(clave, _DESCARGAS)[0]))
        if ruta.is_absolute():
            descargas = ruta
    return descargas / "Clips YouTube"


def registrar(e: Exception) -> None:
    """Escribe el detalle técnico en la consola, sin las direcciones firmadas."""
    detalle = "".join(traceback.format_exception(e))
    detalle = re.sub(r"(https?://|/videoplayback|/api/manifest/)\S+", "<dirección>", detalle)
    with suppress(OSError):  # quedarse sin consola no debe parar nada
        print(detalle, end="", file=sys.stderr)


def _vaciar(parciales: Path) -> None:
    """Borra los archivos de `parciales`; los que no se dejan se quedan."""
    # Si fuera un enlace, se borrarían archivos de otra carpeta.
    if parciales.is_symlink() or parciales.is_junction():
        return
    with suppress(OSError):
        for archivo in parciales.iterdir():
            with suppress(OSError):
                archivo.unlink()


def _calidad(datos: Video | Fuentes) -> tuple[int, int]:
    """Sirve para comparar; si no se saben los fotogramas, cuentan como los mínimos."""
    return datos.alto, datos.fps or 0


def con_calidad[T: (Video, Fuentes)](consultar: Callable[[str], T], anunciado: Video) -> T:
    """Lo que da `consultar`, con al menos la calidad de `anunciado`; si no, `ErrorUsuario`."""
    for _ in range(2):  # a veces se ofrece menos en una sola consulta
        datos = consultar(anunciado.id)
        if _calidad(datos) >= _calidad(anunciado):
            return datos
    raise ErrorUsuario("Ahora mismo este vídeo se ofrece con menos calidad de la anunciada. "
                       "Vuelve a intentarlo más tarde, o carga el vídeo otra vez para ver la "
                       "calidad que hay ahora.")


class Cola:
    """Clips pedidos y su estado.

    Cada clip es `{"nombre", "estado", "progreso", "error"}`. El estado es `espera`,
    `descargando`, `listo` o `error`; el progreso va de 0 a 1; el error es un texto para
    quien usa la página, o `None`. El nombre es provisional hasta que empieza el corte.
    """

    def __init__(self, carpeta: Path):
        self.carpeta = carpeta
        self._trabajos: dict[str, list[dict]] = {}
        self._pendientes = queue.Queue()
        self._cerrojo = threading.Lock()  # protege los datos de cada clip
        self._cerrando = threading.Event()
        _vaciar(carpeta / PARCIALES)
        self._hilo = threading.Thread(target=self._trabajar, daemon=True)
        self._hilo.start()

    def crear(self, video: Video, tramos: list[tuple[int, int]]) -> str:
        """Pone en cola un clip por tramo, ya validados, y devuelve el id del trabajo."""
        clips = [{"nombre": f"{nombre_clip(video.titulo, inicio, fin)}.mp4",
                  "estado": "espera", "progreso": 0.0, "error": None}
                 for inicio, fin in tramos]
        trabajo = uuid.uuid4().hex
        self._trabajos[trabajo] = clips
        for clip, (inicio, fin) in zip(clips, tramos):
            self._pendientes.put((clip, video, inicio, fin))
        return trabajo

    def estado(self, id: str) -> list[dict]:
        """Copia del estado de cada clip; `KeyError` si el trabajo no existe."""
        with self._cerrojo:
            return [dict(clip) for clip in self._trabajos[id]]

    def ocupada(self) -> bool:
        """Indica si queda algún clip por terminar."""
        with self._cerrojo:
            return any(clip["estado"] in ("espera", "descargando")
                       for clips in list(self._trabajos.values()) for clip in clips)

    def cerrar(self) -> None:
        """Interrumpe el clip en curso, con su ffmpeg, y no empieza ninguno más."""
        self._cerrando.set()
        self._pendientes.put(None)  # despierta al hilo si no tenía nada que hacer
        self._hilo.join(_ESPERA_CIERRE)

    def _cambiar(self, clip: dict, **datos) -> None:
        with self._cerrojo:
            clip.update(datos)

    def _trabajar(self) -> None:
        while True:
            pendiente = self._pendientes.get()
            if self._cerrando.is_set():
                return
            clip, video = pendiente[:2]
            try:
                self._sacar(*pendiente)
            except Cancelado:
                return
            except Exception as e:
                self._cambiar(clip, estado="error", 
                              error=youtube.traducir_error(e, youtube.sitio(video.id)))
                registrar(e)
            else:
                self._cambiar(clip, estado="listo", progreso=1.0)

    def _sacar(self, clip: dict, video: Video, inicio: int, fin: int) -> None:
        def avisar(progreso: float) -> None:
            self._cambiar(clip, progreso=progreso)

        self._cambiar(clip, estado="descargando")
        # Las direcciones caducan: se piden ahora y no al crear el trabajo.
        fuentes = con_calidad(youtube.fuentes_clip, video)
        while True:
            destino = ruta_libre(self.carpeta, nombre_clip(video.titulo, inicio, fin), "mp4")
            self._cambiar(clip, nombre=destino.name)
            avisar(0.0)
            try:
                return cortar(fuentes.video, fuentes.audio, inicio, fin, destino, avisar,
                              duracion_video=video.duracion, cancelar=self._cerrando)
            except FileExistsError:
                # Otro programa ha ocupado el nombre mientras tanto: se prueba con otro.
                if not destino.exists():
                    raise
