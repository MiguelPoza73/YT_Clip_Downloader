import pytest

from clips import herramientas


@pytest.fixture
def rutas(monkeypatch, tmp_path):
    """Un ffmpeg de origen de mentira y un destino todavía sin crear."""
    origen = tmp_path / "origen.exe"
    origen.write_bytes(b"binario")
    destino = tmp_path / "bin" / "ffmpeg.exe"
    monkeypatch.setattr(herramientas.imageio_ffmpeg, "get_ffmpeg_exe", lambda: str(origen))
    monkeypatch.setattr(herramientas, "FFMPEG", destino)
    return origen, destino


def test_copia_ffmpeg_si_falta(rutas):
    _, destino = rutas
    assert herramientas.ffmpeg() == destino
    assert destino.read_bytes() == b"binario"
    assert list(destino.parent.iterdir()) == [destino]


def test_no_vuelve_a_copiar(rutas):
    origen, destino = rutas
    herramientas.ffmpeg()
    origen.write_bytes(b"otro")
    assert herramientas.ffmpeg().read_bytes() == b"binario"


def test_copia_interrumpida_no_deja_restos(monkeypatch, rutas):
    _, destino = rutas

    def copiar_a_medias(_, hacia):
        hacia.write_bytes(b"bin")
        raise KeyboardInterrupt

    monkeypatch.setattr(herramientas.shutil, "copyfile", copiar_a_medias)
    with pytest.raises(KeyboardInterrupt):
        herramientas.ffmpeg()
    assert list(destino.parent.iterdir()) == []
