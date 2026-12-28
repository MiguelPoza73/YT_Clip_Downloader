import pytest

from clips.reglas import (ErrorUsuario, enlace_corto, es_tiktok, id_de_enlace, leer_tiempo, nombre_clip,
                          nombre_seguro, ruta_libre, validar_tramo)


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

@pytest.mark.parametrize("e", [
    "https://www.tiktok.com/@cookierun_dev/video/7039716639834656002?is_from_webapp=1&lang=es",
    "tiktok.com/@a.b/video/7039716639834656002", "https://m.tiktok.com/@x/video/7039716639834656002/"])
def test_id_de_tiktok(e): assert id_de_enlace(e) == "7039716639834656002"

def test_tiktok_de_fotos():
    with pytest.raises(ErrorUsuario, match="fotos"):
        id_de_enlace("https://www.tiktok.com/@x/photo/7039716639834656002")

@pytest.mark.parametrize("e,corto", [
    ("https://vm.tiktok.com/ZTR45GpSF/", "https://vm.tiktok.com/ZTR45GpSF/"),
    (" vt.tiktok.com/ZSe4FqkKd?x=1", "https://vt.tiktok.com/ZSe4FqkKd/"),
    ("https://www.tiktok.com/t/ZTR45GpSF/", "https://vm.tiktok.com/ZTR45GpSF/"),
    ("https://vm.tiktok.com/", None), ("https://vm.tiktok.com.malo.com/ZTR45GpSF/", None),
    ("https://www.tiktok.com/@x/video/7039716639834656002", None),
    ("https://youtu.be/aqz-KE-bpKQ", None), ("", None)])
def test_enlace_corto(e, corto): assert enlace_corto(e) == corto

def test_es_tiktok():
    assert es_tiktok("7039716639834656002")
    assert not es_tiktok("12345678901")  # también puede ser un vídeo de YouTube

@pytest.mark.parametrize("e", ["", "hola", "https://vimeo.com/1",
    "https://youtube.com.malo.com/watch?v=aqz-KE-bpKQ",
    "https://tiktok.com.malo.com/@x/video/7039716639834656002", "https://www.tiktok.com/@x",
    "https://www.tiktok.com/@x/video/abc", "ftp://www.tiktok.com/@x/video/7039716639834656002", "https://www.youtube.com/playlist?list=PL1"])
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

def test_nombre_sin_caracteres_prohibidos():
    assert nombre_seguro('a<b>c:d"e/f\\g|h?i*j\x00k\nl\x1f') == "abcdefghijkl"
