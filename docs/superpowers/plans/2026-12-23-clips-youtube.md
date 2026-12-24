# Clips de YouTube: plan de construcción

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Página local en Windows que descarga clips exactos de hasta 1 minuto, con la máxima calidad que ofrece YouTube.

**Architecture:** Un servidor Flask, accesible solo desde el PC, sirve una página con el reproductor de YouTube. yt-dlp consulta el vídeo y da las direcciones de vídeo y audio, y ffmpeg lee solo el tramo y lo recodifica. Un único hilo procesa las descargas en orden.

**Tech Stack:** Python 3.12 o más nuevo, Flask, waitress, `yt-dlp[default]`, Node.js 22 o más nuevo (ya instalado), ffmpeg (vía `imageio-ffmpeg`), pytest; HTML, CSS y JavaScript sin librerías.

**Spec:** `docs/superpowers/specs/2026-12-23-clips-youtube-design.md`

## Global Constraints

- Clips de entre 1 y 60 segundos, ambos incluidos. El fin no supera la duración del vídeo.
- Tiempos válidos: `80`, `1:20`, `1:02:05`. Segundos enteros.
- Mayor resolución y, a igualdad, más fotogramas por segundo. Nunca se escala la imagen.
- Clips: MP4, H.264 `-crf 16 -preset ultrafast -pix_fmt yuv420p`, AAC 256k, fuente SDR.
- El vídeo completo no se descarga nunca, tampoco como solución de reserva.
- Destino: `Descargas\Clips YouTube`. Nunca se sobrescribe.
- Servidor solo en `127.0.0.1`. Textos y errores en español claro.
- Dependencias dentro de la carpeta del proyecto. No se usan los ffmpeg de otros proyectos.
- No se saltan bloqueos ni se usan cookies o proxies.

## Review Focus

1. Enlace copiado desde una lista o con `&t=90s`: carga ese vídeo e ignora lo demás (Tarea 1).
2. Título con `: ? / "`, emojis o muy largo: se guarda con un nombre válido (Tarea 1).
3. Repetir el mismo clip: crea ` (2)` y conserva el primero (Tarea 1).
4. Vídeo sin pista de audio: el clip sale sin sonido en lugar de fallar (Tareas 2 y 3).
5. Cerrar a media descarga: no queda en la carpeta un clip a medias que parezca bueno (Tareas 3 y 4).

## Archivos

| Archivo | Responsabilidad |
|---|---|
| `clips/reglas.py` | Tiempos, enlaces y nombres de archivo. Sin red |
| `clips/youtube.py` | Consultar vídeos, elegir formatos, traducir errores |
| `clips/corte.py` | Ejecutar ffmpeg para sacar un clip |
| `clips/trabajos.py` | Cola, progreso y estado |
| `clips/servidor.py` | Rutas HTTP |
| `clips/__main__.py` | Arranque |
| `clips/web/index.html`, `app.js`, `estilo.css` | Página |
| `iniciar.bat`, `actualizar.bat`, `requirements.txt`, `LEEME.md` | Uso diario |
| `tests/` | Un archivo por módulo; `tests/test_real.py` usa la red |

---

### Task 1: Base del proyecto y reglas

**Files:** Create: `requirements.txt`, `.gitignore`, `pytest.ini`, `clips/__init__.py`, `clips/reglas.py`; Test: `tests/test_reglas.py`

**Interfaces — Produces:**
- `class ErrorUsuario(Exception)`: su texto se muestra tal cual.
- `leer_tiempo(texto: str) -> int`
- `validar_tramo(inicio: int, fin: int, duracion: int) -> None`
- `id_de_enlace(enlace: str) -> str`
- `nombre_clip(titulo: str, inicio: int, fin: int) -> str` (sin extensión)
- `nombre_seguro(titulo: str) -> str`
- `ruta_libre(carpeta: Path, nombre: str, ext: str) -> Path`

- [ ] **Step 1: Preparar el entorno.** crear `.venv` con `python -m venv .venv`; instalar con `.venv\Scripts\python -m pip install -r requirements.txt pytest`. El repositorio Git ya existe. `requirements.txt`: `flask==3.*`, `waitress==3.*`, `imageio-ffmpeg==0.8.2` y `yt-dlp[default]` sin versión fija. `.gitignore`: `.venv/`, `bin/`, `__pycache__/`, `.pytest_cache/`. `pytest.ini` registra la marca `red` y la excluye por defecto (`addopts = -m "not red"`).

- [ ] **Step 2: Escribir las pruebas**

```python
@pytest.mark.parametrize("t,s", [("80",80),("1:20",80),("1:02:05",3725),(" 0:05 ",5),("75:00",4500)])
def test_leer_tiempo(t, s): assert leer_tiempo(t) == s

@pytest.mark.parametrize("t", ["", "abc", "1:75", "-5", "1:2:3:4", "1:60:00", "1.5"])
def test_tiempo_invalido(t):
    with pytest.raises(ErrorUsuario): leer_tiempo(t)

@pytest.mark.parametrize("a,b", [(80,125),(0,60),(0,1),(140,200)])
def test_tramo_valido(a, b): validar_tramo(a, b, 200)

@pytest.mark.parametrize("a,b", [(0,61),(10,10),(20,10),(190,201)])
def test_tramo_invalido(a, b):
    with pytest.raises(ErrorUsuario): validar_tramo(a, b, 200)

@pytest.mark.parametrize("e", [
    "https://www.youtube.com/watch?v=aqz-KE-bpKQ&list=PL123&index=4&t=90s",
    "https://youtu.be/aqz-KE-bpKQ?si=x", "https://www.youtube.com/shorts/aqz-KE-bpKQ",
    "https://m.youtube.com/watch?v=aqz-KE-bpKQ", "youtube.com/live/aqz-KE-bpKQ"])
def test_id(e): assert id_de_enlace(e) == "aqz-KE-bpKQ"

@pytest.mark.parametrize("e", ["", "hola", "https://vimeo.com/1",
    "https://youtube.com.malo.com/watch?v=aqz-KE-bpKQ", "https://www.youtube.com/playlist?list=PL1"])
def test_enlace_invalido(e):
    with pytest.raises(ErrorUsuario): id_de_enlace(e)

def test_nombres():
    assert nombre_clip("Hola: ¿qué?", 80, 125) == "Hola ¿qué [1.20-2.05]"
    assert nombre_clip("A", 3725, 3730) == "A [1.02.05-1.02.10]"
    assert len(nombre_seguro("x" * 300)) == 100
    assert nombre_seguro("???") == "video"
    assert nombre_seguro("CON") == "_CON"
    assert nombre_seguro("fin... ") == "fin"

def test_no_sobrescribe(tmp_path):
    (tmp_path / "a.mp4").touch()
    assert ruta_libre(tmp_path, "a", "mp4").name == "a (2).mp4"
```

- [ ] **Step 3: Ejecutarlas.** `.venv\Scripts\python -m pytest tests/test_reglas.py -q`. Esperado: falla al importar.
- [ ] **Step 4: Implementar `clips/reglas.py`.** Se quitan los caracteres `<>:"/\|?*` y los de control.
- [ ] **Step 5: Ejecutarlas de nuevo.** Esperado: todas pasan.
- [ ] **Step 6: Commit** `reglas de tiempos, enlaces y nombres`

### Task 2: Consultar el vídeo y elegir formatos

**Files:** Create: `clips/youtube.py`, `clips/herramientas.py`; Test: `tests/test_youtube.py`, `tests/test_real.py`

**Interfaces:**
- Consumes: `ErrorUsuario`
- Produces:
  - `herramientas.ffmpeg() -> Path`: copia el binario de `imageio_ffmpeg.get_ffmpeg_exe()` a `bin/ffmpeg.exe` si falta.
  - `@dataclass Video(id: str, titulo: str, duracion: int, alto: int, fps: int | None)`
  - `@dataclass Fuente(url: str, cabeceras: dict[str, str])`
  - `@dataclass Fuentes(video: Fuente, audio: Fuente | None, alto: int, fps: int | None)`
  - `consultar(id: str) -> Video`
  - `fuentes_clip(id: str) -> Fuentes`: el audio es `None` si no hay o va incluido en el vídeo.
  - `traducir_error(e: Exception) -> str`
  - Constantes `FORMATO_CLIP`, `ORDEN`

Valores fijados:

```python
_IMAGEN = "[dynamic_range=SDR][format_id!*=-sr]"  # "-sr": imagen ampliada por YouTube con IA
FORMATO_CLIP = f"bv*{_IMAGEN}+ba/b{_IMAGEN}/bv*{_IMAGEN}"
ORDEN = ["res", "fps", "lang"]
# opciones comunes: noplaylist, quiet, js_runtimes={"node": {}}, ffmpeg_location=ffmpeg()
```

`alto` es la dimensión menor, para que un Short de 1080x1920 se muestre como 1080p.

- [ ] **Step 1: Pruebas sin red**, sustituyendo `youtube._extraer(id, formato) -> dict`:

```python
def test_rechaza_directo(monkeypatch):      # is_live=True -> ErrorUsuario con "directo"
def test_vertical_es_1080p(monkeypatch):    # width=1080, height=1920 -> alto == 1080
def test_sin_audio(monkeypatch):            # sin requested_formats, acodec="none" -> audio None
def test_video_y_audio(monkeypatch):        # requested_formats con 2 entradas -> ambas, con http_headers

@pytest.mark.parametrize("crudo,parte", [
    ("Private video", "privado"), ("Video unavailable", "no está disponible"),
    ("Sign in to confirm you're not a bot", "actualizar.bat"),
    ("Sign in to confirm your age", "iniciar sesión"),
    ("HTTP Error 403: Forbidden", "actualizar.bat"),
    ("getaddrinfo failed", "conexión"), ("No space left on device", "disco"),
    ("algo raro", "actualizar.bat")])
def test_traducir(crudo, parte): assert parte in traducir_error(DownloadError(crudo))
```

- [ ] **Step 2: Ejecutarlas.** Esperado: fallan. **Step 3: Implementar.** **Step 4: Ejecutarlas.** Esperado: pasan.
- [ ] **Step 5: Prueba real** (marca `red`), con Big Buck Bunny, de licencia libre:

```python
def test_consulta_real():
    v = consultar("aqz-KE-bpKQ")
    assert v.alto == 2160 and v.fps == 60 and 600 < v.duracion < 660
```

Run: `.venv\Scripts\python -m pytest tests/test_real.py -m red -q`. Esperado: pasa.
- [ ] **Step 6: Commit** `consulta de vídeos y formatos`

### Task 3: Sacar el clip

Esta tarea confirma el mayor riesgo técnico: que ffmpeg pueda leer solo el tramo desde YouTube. Si la prueba real falla por eso, parar e informar (BLOCKED). Descargar el vídeo completo está descartado por el usuario.

**Files:** Create: `clips/corte.py`; Test: `tests/test_corte.py`, `tests/test_real.py`

**Interfaces:**
- Consumes: `Fuente`, `ffmpeg()`, `fuentes_clip`
- Produces:
  - `orden_ffmpeg(video: Fuente, audio: Fuente | None, inicio: int, fin: int, salida: Path) -> list[str]`
  - `cortar(video, audio, inicio, fin, destino: Path, avisar: Callable[[float], None]) -> None` (progreso de 0 a 1)

`cortar` escribe en `<carpeta de destino>/.parciales` y mueve el archivo con `os.rename` al terminar bien, que en Windows no sobrescribe; si falla, borra su parcial. En `orden_ffmpeg`, `-ss` y `-headers` van antes de cada `-i`, y `-t` en la salida. El progreso sale de `-progress pipe:1`; stderr se lee sin bloquear y su final va en la excepción.

- [ ] **Step 1: Pruebas sin red.** Un vídeo de muestra se genera con ffmpeg (`testsrc2`, 640x360, 30 fps, 10 s, tono de audio, fotogramas clave cada 5 s) y se sirve con `http.server` local. Los datos se miden leyendo la salida de `ffmpeg -i`.

```python
def test_corte_exacto(muestra, tmp_path):
    # 3 a 7 s, fuera de fotograma clave: duración 4.0 ± 0.1, 640x360, h264, aac
def test_primer_fotograma_correcto(muestra, tmp_path):
    # el primer fotograma del clip se parece al del segundo 3 de la muestra (PSNR > 35)
def test_sin_audio(muestra_muda, tmp_path):  # el clip existe y no tiene pista de audio
def test_progreso(muestra, tmp_path):        # valores crecientes; el último es 1.0
def test_fallo_no_deja_restos(tmp_path):     # URL inexistente: excepción, sin destino ni parciales
```

- [ ] **Step 2: Ejecutarlas.** Esperado: fallan. **Step 3: Implementar.** **Step 4: Ejecutarlas.** Esperado: pasan.
- [ ] **Step 5: Pruebas reales** (`red`): clip de `aqz-KE-bpKQ` del 1:20 al 1:25, que debe medir 5.0 ± 0.1 s, 3840x2160 y 60 fps, y tener audio.
- [ ] **Step 6: Commit** `corte exacto del clip`

### Task 4: Cola de trabajos y servidor

**Files:** Create: `clips/trabajos.py`, `clips/servidor.py`, `clips/__main__.py`; Test: `tests/test_trabajos.py`, `tests/test_servidor.py`

**Interfaces:**
- Consumes: todo lo anterior
- Produces:
  - `carpeta_destino() -> Path`: carpeta Descargas real, leída del registro (`{374DE290-123F-4565-9164-39C4925E467B}`), o `~/Downloads`; más `Clips YouTube`.
  - `class Cola(carpeta: Path)`: `crear(video: Video, tramos: list[tuple[int,int]]) -> str`; `estado(id: str) -> list[dict]`. Al crearse vacía `.parciales`.
  - Cada elemento: `{"nombre", "estado", "progreso", "error"}`, con estado `espera`, `descargando`, `listo` o `error`.
  - `crear_app(cola: Cola, puerto: int) -> Flask`

| Ruta | Entrada | Respuesta |
|---|---|---|
| `GET /` | | página |
| `GET /api/ping` | | `{"app": "clips-youtube"}` |
| `POST /api/video` | `{"enlace"}` | campos de `Video` |
| `POST /api/trabajos` | `{"id", "alto", "fps", "clips": [{"inicio": "1:20", "fin": "2:05"}]}`; `alto` y `fps`, los anunciados | `{"trabajo"}` |
| `GET /api/trabajos/<id>` | | lista de elementos |
| `POST /api/carpeta` | | abre la carpeta |

Los errores de usuario devuelven 400 con `{"error": texto}`. Si algún tramo no es válido, no se descarga ninguno. El servidor vuelve a consultar el vídeo para conocer la duración, sin fiarse de la página. Se rechaza con 403 cualquier `Host` u `Origin` distinto de `localhost:<puerto>` o `127.0.0.1:<puerto>`, y todo POST que no sea JSON.

- [ ] **Step 1: Pruebas**

```python
def test_un_fallo_no_para_los_demas(...)   # 3 clips, falla el 2.º: listo, error, listo
def test_limpia_parciales_al_arrancar(...)
def test_tramo_largo_no_crea_trabajo(...)  # 0:00-1:01 -> 400 y la cola sigue vacía
def test_host_ajeno(...)                   # Host: malo.com -> 403
def test_origen_ajeno(...)                 # Origin: https://malo.com -> 403
def test_flujo_completo(...)               # video -> trabajos -> estado "listo", con youtube y corte simulados
def test_trabajo_desconocido(...)          # 404
```

- [ ] **Step 2: Ejecutarlas.** Esperado: fallan. **Step 3: Implementar.** `__main__` usa el puerto 8756, abre `http://localhost:8756` y, si `/api/ping` ya responde, solo abre el navegador. Si otro programa ocupa el puerto, lo dice y termina. **Step 4: Ejecutarlas.** Esperado: pasan.
- [ ] **Step 5: Commit** `cola de descargas y servidor local`

### Task 5: Página

**Files:** Create: `clips/web/index.html`, `clips/web/app.js`, `clips/web/estilo.css`

**Interfaces — Consumes:** las rutas de la Tarea 4.

Comportamiento:
- Distribución como en el dibujo de la spec. Reproductor con la IFrame API de YouTube.
- Cada fila tiene Inicio, Fin, un botón junto a cada campo para tomar el momento actual, duración, ▶ y ✕. ▶ va al inicio y se pausa al llegar al fin.
- Un tramo no válido se marca con su motivo y desactiva "Descargar clips".
- Errores 101, 150 y 153 del reproductor: "Este vídeo no permite vista previa. Puedes escribir los tiempos igualmente."
- Consulta el estado cada segundo mientras haya trabajo. Al terminar, muestra "Abrir carpeta".
- Los textos externos se insertan con `textContent`, nunca con `innerHTML`.

- [ ] **Step 1: Implementar la página.**
- [ ] **Step 2: Comprobar en el navegador integrado** con `aqz-KE-bpKQ`: carga y muestra 2160p60; ▶ en 1:20-1:25 se detiene en 1:25; 0:00-1:01 desactiva la descarga con un motivo; dos clips se descargan y aparecen en la carpeta; "Abrir carpeta" funciona; a 375 px de ancho no se desborda; la consola no muestra errores propios.
- [ ] **Step 3: Commit** `página con vista previa`

### Task 6: Uso con doble clic y comprobación final

**Files:** Create: `iniciar.bat`, `actualizar.bat`, `LEEME.md`

- [ ] **Step 1: Crear los `.bat`.** Ambos empiezan con `cd /d "%~dp0"` y dejan la ventana abierta si hay un error. `iniciar.bat` crea `.venv` e instala `requirements.txt` si falta, y ejecuta `.venv\Scripts\python -m clips`. `actualizar.bat` ejecuta `.venv\Scripts\python -m pip install -U "yt-dlp[default]"`. Si falta Python 3.12 o Node 22, o son más antiguos, dicen cuál. Si `.venv` no existe y la ruta del proyecto supera 120 caracteres, `iniciar.bat` pide mover la carpeta a una ruta más corta y termina sin instalar nada.
- [ ] **Step 2: Escribir `LEEME.md`**: abrir, cerrar, dónde quedan los archivos, qué hacer si YouTube falla y uso con vídeos propios o con permiso. Máximo una página.
- [ ] **Step 3: Comprobar desde cero**: copiar el proyecto sin `.venv` ni `bin` a una carpeta temporal de ruta corta con espacios en el nombre, ejecutar `iniciar.bat`, descargar un clip y ejecutar `actualizar.bat`. Una segunda ejecución de `iniciar.bat` abre la página sin error.
- [ ] **Step 4: Ejecutar todo**: `pytest -q` y `pytest -m red -q`. Esperado: todo pasa.
- [ ] **Step 5: Commit** `arranque con doble clic e instrucciones`
