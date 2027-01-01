import types

import pytest
import requests

from clips import actualizar as modulo
from clips.actualizar import actualizar
from clips.reglas import ErrorUsuario


@pytest.fixture
def entorno(monkeypatch, tmp_path):
    """Entorno de mentira, con yt-dlp 2026.12.12 instalado y una versión nueva publicada."""
    e = types.SimpleNamespace(carpeta=tmp_path / ".venv", ultima="2027.1.5", ordenes=[],
                              pip=True, sirve=True)
    e.carpeta.mkdir()
    e.hecho = e.carpeta / "instalado.txt"
    e.hecho.write_text("requisitos")

    def python(*argumentos):
        e.ordenes.append(argumentos)
        if argumentos[0] == "-c":
            return e.sirve
        assert not e.hecho.exists(), "un corte a medias pasaría por bueno"
        return e.pip

    monkeypatch.setattr(modulo, "ENTORNO", e.carpeta)
    monkeypatch.setattr(modulo, "_python", python)
    monkeypatch.setattr(modulo, "version", lambda _: "2026.12.12")
    monkeypatch.setattr(modulo.requests, "get", lambda *_, **__: types.SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: {"info": {"version": e.ultima}}))
    return e


def test_actualiza(entorno):
    assert "vuelve a abrirlo" in actualizar()
    assert "yt-dlp[default]" in entorno.ordenes[0]
    assert entorno.hecho.read_text() == "requisitos"
    assert [f.name for f in entorno.carpeta.parent.iterdir()] == [".venv"]  # sin cerrojo


@pytest.mark.parametrize("ultima", ["2026.12.12", "2026.12.6"])
def test_ya_esta_al_dia(entorno, ultima):
    entorno.ultima = ultima
    assert actualizar() == "Ya tienes la última versión."
    assert not entorno.ordenes


def test_sin_conexion(entorno, monkeypatch):
    def fallar(*_, **__):
        raise requests.ConnectionError

    monkeypatch.setattr(modulo.requests, "get", fallar)
    with pytest.raises(ErrorUsuario, match="conexión"):
        actualizar()
    assert not entorno.ordenes and entorno.hecho.exists()


def test_falla_sin_estropear_nada(entorno):
    entorno.pip = False
    with pytest.raises(ErrorUsuario, match="sigue funcionando"):
        actualizar()
    assert entorno.hecho.exists()


def test_falla_a_medias(entorno):
    entorno.pip = entorno.sirve = False
    with pytest.raises(ErrorUsuario, match="iniciar.bat"):
        actualizar()
    assert not entorno.hecho.exists()  # iniciar.bat lo instalará todo


def test_dos_a_la_vez(entorno):
    with modulo._cerrojo():
        with pytest.raises(ErrorUsuario, match="Ya se está actualizando"):
            actualizar()
    assert not entorno.ordenes and entorno.hecho.exists()
