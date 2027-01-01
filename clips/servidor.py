"""Rutas HTTP de la página.

Todo es JSON salvo la página y sus archivos, que están en `clips/web`. Los POST tienen que
llevar `Content-Type: application/json`.

GET /api/ping
    200: {"app": "clips-youtube"}

POST /api/video
    Entrada: {"enlace": "https://youtu.be/aqz-KE-bpKQ"}
    200: {"id": "aqz-KE-bpKQ", "titulo": "...", "duracion": 634, "alto": 2160, "fps": 60}
        También vale un enlace de TikTok, normal o de Compartir; su `id` es un número largo.
        `duracion` en segundos. `alto` es la dimensión menor: 2160 y 60 son "2160p60".
        `fps` es null si no se sabe.

POST /api/trabajos
    Entrada: {"id": "aqz-KE-bpKQ", "alto": 2160, "fps": 60,
              "clips": [{"inicio": "1:20", "fin": "2:05"}, ...]}
        `alto` y `fps`, los que dio /api/video y ve quien usa la página; `fps` puede ser null.
        De 1 a 20 clips; los tiempos son siempre textos: "80", "1:20" o "1:02:05".
    200: {"trabajo": "<id del trabajo>"}
        Si algún clip no es válido, no se crea ninguno.
    400: también si el vídeo se ofrece ahora con menos calidad que esa; si ofrece más, se usa.

GET /api/trabajos/<id del trabajo>
    200: [{"nombre": "Título [1.20-2.05].mp4", "estado": "descargando", "progreso": 0.42,
           "error": null}, ...]
        En el orden pedido. `estado`: "espera", "descargando", "listo" o "error".
        `progreso`: de 0 a 1; un 1 no significa guardado, eso lo dice "listo".
        `error`: texto si el estado es "error"; si no, null.
        `nombre`: provisional hasta que empieza el corte; puede acabar en " (2).mp4".
    404: el trabajo no existe, por ejemplo porque se ha reiniciado el programa.

POST /api/carpeta
    Entrada: {}
    200: {}; abre en Windows la carpeta de los clips.

GET /api/previa/<id de TikTok>
    El vídeo, para verlo en la página; admite Range. Se lee de TikTok según lo pide el
    navegador y no se guarda. 404 si antes no se ha consultado con /api/video.

POST /api/actualizar
    Entrada: {}
    200: {"mensaje": "..."}; pone al día yt-dlp, si hay una versión nueva. Puede tardar un minuto.

Los errores son siempre {"error": "texto para enseñar"}: 400 si lo pedido no es válido,
403 si la petición viene de otra página, 404 si no existe, 502 si falla YouTube o TikTok y 500 si
falla este programa o no se puede abrir la carpeta.
"""
import os
from dataclasses import asdict, replace
from types import UnionType

import requests
from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import HTTPException

from clips import youtube
from clips.actualizar import actualizar
from clips.reglas import ErrorUsuario, enlace_corto, id_de_enlace, leer_tiempo, validar_id, validar_tramo
from clips.trabajos import Cola, con_calidad, registrar
from clips.youtube import Video

MAXIMO_CLIPS = 20
ESPERA_PREVIA = 20  # segundos sin recibir nada


class _ErrorSitio(Exception):
    """Fallo al consultar YouTube o TikTok, con el texto ya traducido."""


def _preguntar(funcion, dato: str, sitio: str):
    """`funcion(dato)`, que consulta YouTube o TikTok, con sus fallos ya traducidos."""
    try:
        return funcion(dato)
    except ErrorUsuario:
        raise
    except Exception as e:
        registrar(e)
        raise _ErrorSitio(youtube.traducir_error(e, sitio)) from e


def _consultar(id: str) -> Video:
    return _preguntar(youtube.consultar, id, youtube.sitio(id))


def _campo(datos, nombre: str, tipo: type | UnionType):
    """Valor de un campo del JSON recibido, comprobando que está y es de ese tipo."""
    valor = datos.get(nombre, ...) if isinstance(datos, dict) else ...  # un null no es que falte
    if not isinstance(valor, tipo) or isinstance(valor, bool):  # para Python, True es un int
        raise ErrorUsuario(f"La petición no es válida: falta «{nombre}» o no es correcto.")
    return valor


def _error(texto: str, codigo: int):
    return jsonify(error=texto), codigo


def crear_app(cola: Cola, puerto: int) -> Flask:
    app = Flask(__name__, static_folder="web", static_url_path="")
    servidores = {f"localhost:{puerto}", f"127.0.0.1:{puerto}"}
    origenes = {f"http://{servidor}" for servidor in servidores}

    @app.before_request
    def rechazar_ajenas():
        """Impide que otras páginas abiertas en el navegador usen este servidor."""
        if (request.headers.get("Host") not in servidores
                or request.headers.get("Origin", f"http://localhost:{puerto}") not in origenes
                or request.method == "POST" and not request.is_json):
            return _error("Petición rechazada: no viene de la página de Clips de YouTube.", 403)

    @app.after_request
    def poner_cabeceras(respuesta):
        # Los reproductores necesitan saber desde qué página se usa.
        respuesta.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # Ninguna otra página puede mostrar esta dentro de un marco.
        respuesta.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        respuesta.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        return respuesta

    @app.errorhandler(Exception)
    def responder_error(e):
        if isinstance(e, ErrorUsuario):
            return _error(str(e), 400)
        if isinstance(e, HTTPException):
            return _error("No existe." if e.code == 404 else "La petición no es válida.", e.code)
        if isinstance(e, _ErrorSitio):
            return _error(str(e), 502)
        registrar(e)
        return _error("Ha ocurrido un error interno. Vuelve a intentarlo.", 500)

    @app.get("/")
    def pagina():
        return app.send_static_file("index.html")

    @app.get("/api/ping")
    def ping():
        return {"app": "clips-youtube"}

    @app.post("/api/video")
    def video():
        enlace = _campo(request.get_json(), "enlace", str)
        corto = enlace_corto(enlace)
        id = (_preguntar(youtube.id_de_enlace_corto, corto, "TikTok") if corto
              else id_de_enlace(enlace))
        return asdict(_consultar(id))

    @app.get("/api/previa/<id>")
    def ver_previa(id):
        fuente = youtube.previa(id)
        if not fuente:
            return _error("Carga el vídeo otra vez para verlo.", 404)
        cabeceras = dict(fuente.cabeceras)
        if "Range" in request.headers:
            cabeceras["Range"] = request.headers["Range"]
        try:
            origen = requests.get(fuente.url, headers=cabeceras, stream=True, timeout=ESPERA_PREVIA)
        except requests.RequestException as e:
            registrar(e)
            return _error("No se ha podido cargar la vista previa.", 502)
        if origen.status_code not in (200, 206):
            origen.close()
            return _error("No se ha podido cargar la vista previa.", 502)
        respuesta = Response(origen.iter_content(64 * 1024), origen.status_code, {
            nombre: origen.headers[nombre]
            for nombre in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")
            if nombre in origen.headers})
        respuesta.call_on_close(origen.close)
        return respuesta

    @app.post("/api/trabajos")
    def crear_trabajo():
        datos = request.get_json()
        id = validar_id(_campo(datos, "id", str))
        alto, fps = _campo(datos, "alto", int), _campo(datos, "fps", int | None)
        clips = _campo(datos, "clips", list)
        if not 1 <= len(clips) <= MAXIMO_CLIPS:
            raise ErrorUsuario(f"Pide entre 1 y {MAXIMO_CLIPS} clips.")
        tramos = [(leer_tiempo(_campo(clip, "inicio", str)), leer_tiempo(_campo(clip, "fin", str)))
                  for clip in clips]
        # El título y la duración los dice el sitio, no la página.
        anunciado = Video(id, titulo="", duracion=0, alto=alto, fps=fps)
        video = replace(con_calidad(_consultar, anunciado), alto=alto, fps=fps)
        for inicio, fin in tramos:
            validar_tramo(inicio, fin, video.duracion)
        return {"trabajo": cola.crear(video, tramos)}

    @app.get("/api/trabajos/<id>")
    def ver_trabajo(id):
        try:
            return cola.estado(id)
        except KeyError:
            return _error("Ese trabajo ya no existe. Vuelve a pedir los clips.", 404)

    @app.post("/api/actualizar")
    def poner_al_dia():
        return {"mensaje": actualizar()}

    @app.post("/api/carpeta")
    def abrir_carpeta():
        try:
            cola.carpeta.mkdir(parents=True, exist_ok=True)
            os.startfile(cola.carpeta)
        except OSError as e:
            registrar(e)
            return _error("No se ha podido abrir la carpeta de los clips.", 500)
        return {}

    return app
