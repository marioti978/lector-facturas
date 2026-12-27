"""Ninguna biblioteca que va con el programa trae una licencia que haya que mirar antes de venderlo (GPL, LGPL, AGPL…)."""
import runpy
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "licencias.py"


def test_todas_permisivas():
    r = subprocess.run([sys.executable, str(SCRIPT), "--comprobar"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_que_se_admite():
    admitida = runpy.run_path(str(SCRIPT))["admitida"]
    assert admitida("MIT") and admitida("MIT OR Apache-2.0") and admitida("Apache-2.0 OR BSD-2-Clause") and admitida("(MIT AND BSD-3-Clause)")
    assert not admitida("GPL-3.0-or-later") and not admitida("LGPL-2.1") and not admitida("MIT AND GPL-2.0") and not admitida("?")
    assert admitida("GPL-2.0 OR MIT")  # se puede elegir la permisiva


def test_avisos(tmp_path):
    subprocess.run([sys.executable, str(SCRIPT), "--avisos", str(tmp_path / "avisos.txt")], check=True, capture_output=True)
    texto = (tmp_path / "avisos.txt").read_text()
    assert "openpyxl" in texto and "Permission is hereby granted" in texto and "(el paquete no trae" not in texto
