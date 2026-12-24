"""Pruebas que consultan YouTube de verdad: pytest -m red"""
import re
import subprocess

import pytest

from clips.corte import cortar
from clips.herramientas import ffmpeg
from clips.youtube import consultar, fuentes_clip

pytestmark = pytest.mark.red

ID = "aqz-KE-bpKQ"  # Big Buck Bunny, de licencia libre


def test_consulta_real():
    v = consultar(ID)
    assert v.alto == 2160 and v.fps == 60 and 600 < v.duracion < 660


def test_clip_real(tmp_path):
    destino = tmp_path / "clip.mp4"
    try:
        fuentes = fuentes_clip(ID)
        cortar(fuentes.video, fuentes.audio, 80, 85, destino, lambda _: None)
        datos = subprocess.run([str(ffmpeg()), "-hide_banner", "-i", str(destino)],
                               capture_output=True, text=True, encoding="utf-8").stderr
        print(f"{destino.stat().st_size} bytes\n{datos}")
    finally:
        destino.unlink(missing_ok=True)  # pytest conserva tmp_path
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", datos).groups()
    assert int(h) * 3600 + int(m) * 60 + float(s) == pytest.approx(5.0, abs=0.1)
    assert "3840x2160" in datos and "60 fps" in datos
    assert "Video: h264" in datos and "Audio: aac" in datos
