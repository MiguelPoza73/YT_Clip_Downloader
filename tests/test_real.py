"""Pruebas que consultan YouTube de verdad: pytest -m red"""
import pytest

from clips.youtube import consultar

pytestmark = pytest.mark.red


def test_consulta_real():
    # Big Buck Bunny, de licencia libre
    v = consultar("aqz-KE-bpKQ")
    assert v.alto == 2160 and v.fps == 60 and 600 < v.duracion < 660
