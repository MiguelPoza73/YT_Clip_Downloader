import json
import socket
import threading
import time
from contextlib import closing
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from flask.testing import FlaskClient

from clips import __main__ as arranque
from clips import servidor, trabajos, youtube
from clips.servidor import crear_app
from clips.trabajos import Cola
from clips.youtube import Fuente, Fuentes, Video

PUERTO = 8756
VIDEO = Video(id="aqz-KE-bpKQ", titulo="Conejo", duracion=634, alto=2160, fps=60)
CLIP = {"inicio": "0:10", "fin": "0:12"}
PEDIDO = {"id": VIDEO.id, "alto": 2160, "fps": 60}  # lo que dice la página del vídeo


class _Cliente(FlaskClient):
    """Pide las cosas a la dirección propia, si la prueba no dice otra."""

    def open(self, *args, **opciones):
        opciones.setdefault("base_url", f"http://localhost:{PUERTO}")
        return super().open(*args, **opciones)


@pytest.fixture
def cola(tmp_path, monkeypatch):
    def cortar(video, audio, inicio, fin, destino, avisar, **_):
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text("clip")

    monkeypatch.setattr(youtube, "consultar", lambda id: VIDEO)
    monkeypatch.setattr(youtube, "fuentes_clip", lambda id: Fuentes(Fuente("https://v", {}), None,
                                                                  alto=2160, fps=60))
    monkeypatch.setattr(trabajos, "cortar", cortar)
    cola = Cola(tmp_path / "Clips YouTube")
    yield cola
    cola.cerrar()


@pytest.fixture
def creados(cola, monkeypatch):
    """Trabajos que han llegado a la cola."""
    lista = []
    crear = cola.crear
    monkeypatch.setattr(cola, "crear", lambda *args: lista.append(args) or crear(*args))
    return lista


@pytest.fixture
def cliente(cola):
    app = crear_app(cola, PUERTO)
    app.test_client_class = _Cliente
    return app.test_client()


def _error(respuesta, codigo) -> str:
    assert respuesta.status_code == codigo
    assert list(respuesta.json) == ["error"]
    return respuesta.json["error"]


# Rutas

def test_pagina_y_ping(cliente):
    pagina = cliente.get("/")
    assert pagina.status_code == 200 and pagina.mimetype == "text/html"
    assert "Clips de YouTube" in pagina.text
    assert pagina.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert pagina.headers["Content-Security-Policy"] == "frame-ancestors 'none'"
    assert cliente.get("/index.html").status_code == 200
    assert cliente.get("/api/ping").json == {"app": "clips-youtube"}


@pytest.mark.parametrize("archivo, tipos", [
    ("app.js", ("text/javascript", "application/javascript")),  # depende de cada Windows
    ("estilo.css", ("text/css",)),
])
def test_archivos_de_la_pagina(cliente, archivo, tipos):
    assert f'"{archivo}"' in cliente.get("/").text
    respuesta = cliente.get(f"/{archivo}")
    assert respuesta.status_code == 200 and respuesta.mimetype in tipos


def test_solo_sirve_archivos_de_la_pagina(cliente):
    for ruta in ("/../servidor.py", "/..%2fservidor.py", "/..%5cservidor.py", "/no-existe.js"):
        _error(cliente.get(ruta), 404)


def test_flujo_completo(cliente, cola):
    respuesta = cliente.post("/api/video", json={"enlace": "https://youtu.be/aqz-KE-bpKQ?t=9"})
    assert respuesta.json == {"id": "aqz-KE-bpKQ", "titulo": "Conejo", "duracion": 634,
                              "alto": 2160, "fps": 60}
    respuesta = cliente.post("/api/trabajos", json={
        **PEDIDO, "clips": [CLIP, CLIP, {"inicio": "10:30", "fin": "634"}]})
    assert respuesta.status_code == 200 and list(respuesta.json) == ["trabajo"]
    limite = time.monotonic() + 5
    while True:
        clips = cliente.get(f"/api/trabajos/{respuesta.json['trabajo']}").json
        if all(c["estado"] == "listo" for c in clips):
            break
        assert time.monotonic() < limite, clips
        time.sleep(0.005)
    assert [c["nombre"] for c in clips] == ["Conejo [0.10-0.12].mp4", "Conejo [0.10-0.12] (2).mp4",
                                            "Conejo [10.30-10.34].mp4"]
    assert all((cola.carpeta / c["nombre"]).exists() for c in clips)


def test_enlace_corto_de_tiktok(cliente, creados, monkeypatch):
    id = "7039716639834656002"
    monkeypatch.setattr(youtube, "id_de_enlace_corto", lambda enlace: id)
    monkeypatch.setattr(youtube, "consultar", lambda id: replace(VIDEO, id=id, fps=None))
    respuesta = cliente.post("/api/video", json={"enlace": "https://vm.tiktok.com/ZTR45GpSF/"})
    assert respuesta.json["id"] == id
    pedido = {"id": id, "alto": 2160, "fps": None, "clips": [CLIP]}
    assert cliente.post("/api/trabajos", json=pedido).status_code == 200
    assert creados[0][0].id == id


@pytest.fixture
def origen(monkeypatch):
    """Servidor que hace de TikTok: exige la cookie y atiende Range."""
    class Atender(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers["Cookie"] != "tt=1":
                self.send_error(403)
                return
            datos, tramo = b"0123456789", self.headers["Range"]
            self.send_response(206 if tramo else 200)
            if tramo:
                datos = datos[4:]
                self.send_header("Content-Range", "bytes 4-9/10")
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Set-Cookie", "secreta=1")
            self.end_headers()
            self.wfile.write(datos)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Atender) as web:
        threading.Thread(target=web.serve_forever, args=(0.01,), daemon=True).start()
        yield f"http://127.0.0.1:{web.server_port}/v"
        web.shutdown()


def test_vista_previa(cliente, monkeypatch, origen):
    monkeypatch.setattr(youtube, "previa", lambda id: Fuente(origen, {"Cookie": "tt=1"}))
    entera = cliente.get("/api/previa/7039716639834656002")
    assert (entera.status_code, entera.data, entera.mimetype) == (200, b"0123456789", "video/mp4")
    assert "Set-Cookie" not in entera.headers
    trozo = cliente.get("/api/previa/7039716639834656002", headers={"Range": "bytes=4-"})
    assert (trozo.status_code, trozo.data) == (206, b"456789")
    assert trozo.headers["Content-Range"] == "bytes 4-9/10"


def test_vista_previa_rechazada_o_sin_consultar(cliente, monkeypatch, origen):
    monkeypatch.setattr(youtube, "previa", lambda id: Fuente(origen, {}))
    _error(cliente.get("/api/previa/7039716639834656002"), 502)
    monkeypatch.setattr(youtube, "previa", lambda id: None)
    _error(cliente.get("/api/previa/7039716639834656002"), 404)


def test_fallo_de_tiktok_no_culpa_a_youtube(cliente, monkeypatch, capsys):
    def fallar(_):
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(youtube, "id_de_enlace_corto", fallar)
    mensaje = _error(cliente.post("/api/video", json={"enlace": "vm.tiktok.com/ZTR45GpSF"}), 502)
    assert "TikTok ha rechazado" in mensaje


def test_trabajo_desconocido(cliente):
    assert "trabajo" in _error(cliente.get("/api/trabajos/nada"), 404)


@pytest.mark.parametrize("cuerpo", [{}, {"ruta": "C:\\Windows"}])
def test_abrir_carpeta_solo_abre_la_de_destino(cliente, cola, monkeypatch, cuerpo):
    abiertas = []
    monkeypatch.setattr(servidor.os, "startfile", abiertas.append)
    assert not cola.carpeta.exists()
    respuesta = cliente.post("/api/carpeta", json=cuerpo)
    assert respuesta.status_code == 200 and respuesta.json == {}
    assert abiertas == [cola.carpeta] and cola.carpeta.is_dir()


def test_carpeta_que_no_se_puede_abrir(cliente, monkeypatch):
    def fallar(ruta):
        raise OSError("detalle interno")

    monkeypatch.setattr(servidor.os, "startfile", fallar)
    assert "carpeta" in _error(cliente.post("/api/carpeta", json={}), 500)


# Calidad anunciada

def _ofrecer(monkeypatch, *calidades) -> list:
    """Cada consulta da la calidad siguiente; devuelve las que quedan por dar."""
    quedan = [replace(VIDEO, alto=alto, fps=fps) for alto, fps in calidades]
    monkeypatch.setattr(youtube, "consultar", lambda id: quedan.pop(0))
    return quedan


@pytest.mark.parametrize("anunciada, ofrecidas", [
    ((2160, 60), [(1080, 60), (2160, 60)]),  # peor y luego bien
    ((1080, 60), [(2160, 60)]),  # mejor
    ((1080, None), [(1080, None)]),
    ((1080, None), [(1080, 30)]),
    ((1080, 30), [(1080, None), (1080, 30)]),
])
def test_se_pide_con_la_calidad_anunciada(cliente, creados, monkeypatch, anunciada, ofrecidas):
    quedan = _ofrecer(monkeypatch, *ofrecidas)
    alto, fps = anunciada
    respuesta = cliente.post("/api/trabajos", json={
        "id": VIDEO.id, "alto": alto, "fps": fps, "clips": [CLIP]})
    assert respuesta.status_code == 200
    # La cola compara con lo anunciado, no con lo que se acaba de consultar.
    assert creados == [(replace(VIDEO, alto=alto, fps=fps), [(10, 12)])]
    assert quedan == []


def test_con_menos_calidad_dos_veces_no_se_crea(cliente, creados, monkeypatch):
    quedan = _ofrecer(monkeypatch, (1080, 60), (1080, 60), (2160, 60))
    respuesta = cliente.post("/api/trabajos", json={**PEDIDO, "clips": [CLIP]})
    mensaje = _error(respuesta, 400)
    assert "menos calidad" in mensaje and "carga el vídeo otra vez" in mensaje
    assert creados == [] and len(quedan) == 1


# Datos no válidos

def test_tramo_largo_no_crea_trabajo(cliente, creados):
    respuesta = cliente.post("/api/trabajos", json={
        **PEDIDO, "clips": [CLIP, {"inicio": "0:00", "fin": "1:01"}]})
    assert "60 segundos" in _error(respuesta, 400)
    assert creados == []


def test_la_duracion_es_la_de_youtube(cliente, creados):
    respuesta = cliente.post("/api/trabajos", json={
        **PEDIDO, "duracion": 9999, "clips": [{"inicio": "10:30", "fin": "10:35"}]})
    assert "duración del vídeo" in _error(respuesta, 400)
    assert creados == []


@pytest.mark.parametrize("cuerpo", [
    [], None, "texto", {}, PEDIDO, {"alto": 2160, "fps": 60, "clips": [CLIP]},
    {**PEDIDO, "id": 5, "clips": [CLIP]}, {**PEDIDO, "id": "malo", "clips": [CLIP]},
    {**PEDIDO, "clips": []}, {**PEDIDO, "clips": CLIP}, {**PEDIDO, "clips": ["0:10"]},
    {**PEDIDO, "clips": [{"inicio": "0:10"}]},
    {**PEDIDO, "clips": [{"inicio": 10, "fin": 12}]},
    {**PEDIDO, "clips": [{"inicio": "a", "fin": "b"}]},
    {**PEDIDO, "clips": [CLIP] * 21},
    {"id": VIDEO.id, "fps": 60, "clips": [CLIP]}, {"id": VIDEO.id, "alto": 2160, "clips": [CLIP]},
    {**PEDIDO, "alto": None, "clips": [CLIP]}, {**PEDIDO, "alto": "2160", "clips": [CLIP]},
    {**PEDIDO, "alto": True, "clips": [CLIP]}, {**PEDIDO, "fps": "60", "clips": [CLIP]},
    {**PEDIDO, "fps": False, "clips": [CLIP]},
])
def test_trabajo_mal_pedido(cliente, creados, cuerpo):
    respuesta = cliente.post("/api/trabajos", data=json.dumps(cuerpo),
                             content_type="application/json")
    assert _error(respuesta, 400)
    assert creados == []


def test_admite_veinte_clips(cliente, creados):
    respuesta = cliente.post("/api/trabajos", json={**PEDIDO, "clips": [CLIP] * 20})
    assert respuesta.status_code == 200
    assert creados == [(VIDEO, [(10, 12)] * 20)]


@pytest.mark.parametrize("cuerpo", [[], {}, {"enlace": 5}, {"enlace": "https://vimeo.com/1"}])
def test_enlace_mal_pedido(cliente, cuerpo):
    assert _error(cliente.post("/api/video", json=cuerpo), 400)


def test_json_roto(cliente):
    respuesta = cliente.post("/api/video", data="{", content_type="application/json")
    assert _error(respuesta, 400)


@pytest.mark.parametrize("ruta, cuerpo", [
    ("/api/video", {"enlace": "youtu.be/aqz-KE-bpKQ"}),
    ("/api/trabajos", {**PEDIDO, "clips": [CLIP]}),
])
def test_fallo_de_youtube(cliente, creados, monkeypatch, capsys, ruta, cuerpo):
    def fallar(id):
        raise RuntimeError("Private video. https://rr1.googlevideo.com/x?sig=SECRETO")

    monkeypatch.setattr(youtube, "consultar", fallar)
    assert _error(cliente.post(ruta, json=cuerpo), 502) == "Este vídeo es privado."
    assert creados == []
    consola = capsys.readouterr().err
    assert "Private video" in consola and "SECRETO" not in consola


@pytest.mark.parametrize("fallo", [RuntimeError("Private video"), OSError("timed out")])
def test_error_interno(cliente, cola, monkeypatch, capsys, fallo):
    def fallar(*_):
        raise fallo

    monkeypatch.setattr(cola, "crear", fallar)
    respuesta = cliente.post("/api/trabajos", json={**PEDIDO, "clips": [CLIP]})
    assert _error(respuesta, 500) == "Ha ocurrido un error interno. Vuelve a intentarlo."
    assert str(fallo) in capsys.readouterr().err


# Peticiones ajenas

RUTAS = [("GET", "/"), ("GET", "/index.html"), ("GET", "/api/ping"), ("GET", "/api/trabajos/x"),
         ("GET", "/no-existe"), ("POST", "/api/video"), ("POST", "/api/trabajos"),
         ("POST", "/api/carpeta")]


@pytest.fixture
def sin_abrir(monkeypatch):
    def abrir(ruta):
        pytest.fail("ha abierto la carpeta")

    monkeypatch.setattr(servidor.os, "startfile", abrir)


@pytest.mark.parametrize("metodo, ruta", RUTAS)
@pytest.mark.parametrize("host", ["malo.com", f"malo.com:{PUERTO}", "localhost", "localhost:80",
                                  f"localhost.malo.com:{PUERTO}", ""])
def test_host_ajeno(cliente, sin_abrir, metodo, ruta, host):
    _error(cliente.open(ruta, method=metodo, json={}, headers={"Host": host}), 403)


@pytest.mark.parametrize("metodo, ruta", RUTAS)
@pytest.mark.parametrize("origen", ["https://malo.com", "null", "", "http://localhost:80",
                                    f"https://localhost:{PUERTO}"])
def test_origen_ajeno(cliente, sin_abrir, metodo, ruta, origen):
    _error(cliente.open(ruta, method=metodo, json={}, headers={"Origin": origen}), 403)


@pytest.mark.parametrize("nombre", ["localhost", "127.0.0.1"])
def test_host_y_origen_propios(cliente, nombre):
    servidor_propio = f"{nombre}:{PUERTO}"
    respuesta = cliente.post("/api/video", json={"enlace": "youtu.be/aqz-KE-bpKQ"},
                             headers={"Host": servidor_propio,
                                      "Origin": f"http://{servidor_propio}"})
    assert respuesta.status_code == 200


@pytest.mark.parametrize("ruta", ["/api/video", "/api/trabajos", "/api/carpeta"])
@pytest.mark.parametrize("tipo", ["text/plain", "application/x-www-form-urlencoded", None])
def test_post_que_no_es_json(cliente, sin_abrir, ruta, tipo):
    _error(cliente.post(ruta, data="{}", content_type=tipo), 403)


# Arranque

class _Sitio(BaseHTTPRequestHandler):
    """Otro programa que ocupa el puerto."""
    respuesta = b""

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.respuesta)

    def log_message(self, *_):
        pass


@pytest.fixture
def arrancar(monkeypatch, tmp_path):
    """Ejecuta `main` sin abrir el navegador ni quedarse sirviendo."""
    hechos = {"abiertas": [], "servidos": []}

    def servir(app, sockets, threads):
        hechos["servidos"].append(sockets[0].getsockname())
        sockets[0].close()

    monkeypatch.setattr(arranque.webbrowser, "open", hechos["abiertas"].append)
    monkeypatch.setattr(arranque.waitress, "serve", servir)
    monkeypatch.setattr(arranque, "carpeta_destino", lambda: tmp_path)
    # Quedaría puesto en la consola desde la que se ejecutan las pruebas.
    monkeypatch.setattr(arranque, "_al_cerrar_ventana", lambda cola: None)
    (tmp_path / trabajos.PARCIALES).mkdir()
    parcial = tmp_path / trabajos.PARCIALES / "a medias.mp4"
    parcial.write_text("x")

    def _arrancar(puerto):
        codigo = arranque.main(puerto)
        return codigo, hechos["abiertas"], hechos["servidos"], parcial.exists()

    return _arrancar


@pytest.fixture
def ocupar():
    """Ocupa un puerto con un programa que contesta siempre lo mismo."""
    with ThreadingHTTPServer(("127.0.0.1", 0), type("Sitio", (_Sitio,), {})) as sitio:
        def _ocupar(respuesta):
            sitio.RequestHandlerClass.respuesta = respuesta
            threading.Thread(target=sitio.serve_forever, args=(0.01,), daemon=True).start()
            return sitio.server_port

        yield _ocupar
        sitio.shutdown()


def test_arranque_normal(arrancar):
    with closing(socket.create_server(("127.0.0.1", 0))) as libre:
        puerto = libre.getsockname()[1]
    codigo, abiertas, servidos, parcial = arrancar(puerto)
    assert codigo == 0
    assert servidos == [("127.0.0.1", puerto)]
    assert abiertas == [f"http://localhost:{puerto}"]
    assert not parcial


def test_segundo_arranque_solo_abre_el_navegador(arrancar, ocupar):
    puerto = ocupar(b'{"app": "clips-youtube"}')
    codigo, abiertas, servidos, parcial = arrancar(puerto)
    assert (codigo, abiertas, servidos) == (0, [f"http://localhost:{puerto}"], [])
    assert parcial, "ha borrado los parciales de la que ya estaba abierta"


@pytest.mark.parametrize("respuesta", [b"hola", b"[]", b'{"app": "otra"}'])
def test_puerto_de_otro_programa(arrancar, ocupar, capsys, respuesta):
    puerto = ocupar(respuesta)
    codigo, abiertas, servidos, parcial = arrancar(puerto)
    assert (codigo, abiertas, servidos) == (1, [], [])
    assert parcial
    assert f"El puerto {puerto} está ocupado por otro programa" in capsys.readouterr().out


def test_puerto_que_no_responde(arrancar, monkeypatch, capsys):
    monkeypatch.setattr(arranque, "ESPERA_PING", 0.2)
    with socket.create_server(("127.0.0.1", 0)) as mudo:
        puerto = mudo.getsockname()[1]
        codigo, abiertas, servidos, parcial = arrancar(puerto)
    assert (codigo, abiertas, servidos) == (1, [], [])
    assert parcial
    texto = capsys.readouterr().out
    assert f"El puerto {puerto} está ocupado y no responde" in texto
    assert "otro programa" not in texto
