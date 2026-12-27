import io
import sys
import tokenize
from pathlib import Path

import pytest

from facturas import instalacion


def test_dice_lo_que_falta_y_como_instalarlo(monkeypatch):
    monkeypatch.setattr(instalacion.shutil, "which", lambda orden: None if orden in ("pdftotext", "tesseract") else "/usr/bin/" + orden)
    monkeypatch.setattr(instalacion.platform, "system", lambda: "Linux")
    monkeypatch.setattr(instalacion, "_version", lambda orden: "1.0")
    filas, falta = instalacion.comprobar()
    mal = {q: d for q, bien, d in filas if not bien}
    assert falta  # sin pdftotext no se puede trabajar
    assert "sudo apt install poppler-utils" in mal["pdftotext"] and "sin él, eso no se puede hacer" in mal["tesseract"]
    monkeypatch.setattr(instalacion.shutil, "which", lambda orden: None if orden == "tesseract" else "/usr/bin/" + orden)
    assert instalacion.comprobar()[1] is False  # lo que no es imprescindible no impide empezar


def test_mira_todas_las_bibliotecas_que_pide_el_programa():
    """Con `segno` sin instalar (una carpeta de antes de que hiciera el QR), decía que estaba todo lo imprescindible, y no se podía emitir."""
    import re

    piden = {re.match(r"[\w-]+", x)[0] for x in (Path(instalacion.__file__).parent.parent / "requirements.txt").read_text().splitlines() if x.strip()}
    assert {n for n, _ in instalacion.BIBLIOTECAS} == piden


def test_sin_los_programas_opcionales_no_se_rompe(tmp_path, monkeypatch):
    """Recién instalado, sin tesseract, ImageMagick ni pdfdetach: lo que los necesita se queda sin hacer, sin fallar."""
    import shutil as sh
    import subprocess as sp

    from facturas import ejemplo, electronica, texto
    from facturas.bandeja import Bandeja
    from facturas.emitir import Emision

    real = sp.run
    faltan = {"tesseract", "convert", "pdfdetach", "qrencode"}  # el QR ya no usa qrencode: se emite igual

    def run(args, *a, **k):
        if args[0] in faltan:
            raise FileNotFoundError(args[0])
        return real(args, *a, **k)

    monkeypatch.setattr(sp, "run", run)
    monkeypatch.setattr(sh, "which", lambda o, *a, **k: None if o in faltan else "/usr/bin/" + o)
    ejemplo.crear.de_verdad(tmp_path / "bar")  # los «escaneos» del ejemplo se quedan en PDF
    b = Bandeja(tmp_path / "bar")
    assert len(b.todas()) == 9  # las 7 en PDF (o lo que dice ser PDF) y las 2 electrónicas
    f = tmp_path / "bar" / "pan enero.pdf"
    assert electronica.dentro_del_pdf(f) is None
    assert texto.orden("tesseract", "x") == ""
    paginas = texto.imagenes(f, tmp_path)  # sin ImageMagick, las páginas las hace pdftoppm
    assert paginas and paginas[0].read_bytes().startswith(b"\x89PNG")
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1"}
    assert not any("qrencode" in x for x in e.que_falta())


def test_el_cerrojo_espera_su_turno_tambien_en_windows(tmp_path, monkeypatch):
    """En Windows `msvcrt.locking` se rinde a los diez segundos: el segundo envío a la AEAT fallaba con «Resource deadlock avoided» en
    vez de esperar, como hace `flock`. Aquí no hay Windows: se prueba con un `msvcrt` de mentira que falla como el de verdad."""
    import errno
    import types

    from facturas import privado

    f = tmp_path / "c.lock"
    privado.crear_vacio(f)
    with open(f, "r+") as uno, open(f, "r+") as otro:  # en este sistema, con flock
        assert privado.tomar(uno) and not privado.tomar(otro, esperar=False)
    with open(f, "r+") as otro:
        assert privado.tomar(otro, esperar=False)  # se soltó al cerrarlo

    intentos = []

    def locking(fd, modo, n):
        intentos.append(modo)
        if len(intentos) < 3:  # ocupado las dos primeras veces
            raise OSError(errno.EDEADLK if modo == "espera" else errno.EACCES, "ocupado")

    monkeypatch.setattr(privado, "fcntl", None)
    monkeypatch.setattr(privado, "msvcrt", types.SimpleNamespace(locking=locking, LK_LOCK="espera", LK_NBLCK="sin esperar"), raising=False)
    with open(f, "r+") as c:
        assert privado.tomar(c) and intentos == ["espera"] * 3  # insiste hasta que se lo dan
        intentos.clear()
        assert privado.tomar(c, esperar=False) is False and intentos == ["sin esperar"]  # sin esperar, lo dice a la primera

        def sin_cerrojos(fd, modo, n):
            raise OSError(errno.ENOLCK, "aquí no hay cerrojos")

        monkeypatch.setattr(privado.msvcrt, "locking", sin_cerrojos)
        with pytest.raises(OSError):
            privado.tomar(c)


def test_con_el_sistema_en_otra_codificacion_se_lee_igual(tmp_path):
    """En un Windows en español (cp1252), instalado a mano y sin «-X utf8», «Peña» se leía «PeÃ±a» y con una «Á» no se abría la carpeta."""
    import os
    import subprocess

    from facturas.bandeja import Bandeja
    from facturas.despacho import Despacho

    (tmp_path / "cliente").mkdir()
    Bandeja(tmp_path / "cliente").negocio = {"nombre": "Álvaro Peña Ibáñez", "nif": "00000001R"}
    Despacho(tmp_path / "despacho.json").alta("alvaro", tmp_path / "cliente")
    r = subprocess.run([sys.executable, "-m", "facturas", "despacho", "ver"], cwd=Path(__file__).parent.parent, capture_output=True, timeout=60,
                       env={k: v for k, v in os.environ.items() if not k.startswith("LC_") and k != "LANG"} | {
                           "LC_ALL": "POSIX", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "FACTURAS_DESPACHO": str(tmp_path / "despacho.json")})
    assert r.returncode == 0 and "Álvaro Peña Ibáñez" in r.stdout.decode("utf-8"), r.stderr.decode("utf-8", "replace")[-500:]


def _no_vale_en_311(codigo):
    """Las líneas de `codigo` con una f-string que Python 3.11 no entiende: dentro de «{…}», las mismas comillas, una barra invertida, un comentario o,
    si no lleva comillas triples, un salto de línea."""
    malas, abiertas = set(), []  # las comillas de cada f-string abierta, de fuera a dentro
    for t in tokenize.generate_tokens(io.StringIO(codigo).readline):
        que = tokenize.tok_name[t.type]
        if que == "FSTRING_END":
            abiertas.pop()
            continue
        fuera = abiertas[:-1] if que == "FSTRING_MIDDLE" else abiertas  # el texto de una f-string es suyo; lo demás está en un hueco
        if fuera and (que == "COMMENT" or "\\" in t.string or any(c in t.string or que == "NL" and len(c) == 1 for c in fuera)):
            malas.add(t.start[0])
        if que == "FSTRING_START":
            abiertas.append(t.string.lstrip("rRfFbBuU"))
    return sorted(malas)


@pytest.mark.skipif(sys.version_info < (3, 12), reason="en 3.11 no hace falta mirarlo: no compila")
def test_el_codigo_vale_en_python_311():
    """Con Python 3.14 no se nota, y con 3.11 el programa no se abría: ya ha pasado varias veces, y solo se veía pasando las pruebas con él."""
    assert _no_vale_en_311("""a = f"{x['a']} {'b'}"\nb = f'{x["a"]:.2f}'\nc = f"\\n{x}"\n""") == []
    assert _no_vale_en_311("""a = f"{x["a"]}"\nb = f"{'\\n'.join(x)}"\nc = f"{f'{x["a"]}'}"\nd = f"{'a"b'}"\ne = f"{\nx}"\n""") == [1, 2, 3, 4, 5]
    raiz = Path(__file__).resolve().parents[1]
    suyos = [r for d in ("facturas", "medicion", "scripts", "tests") for r in sorted((raiz / d).rglob("*.py"))]
    assert len(suyos) > 100 and [f"{r.relative_to(raiz)}:{n}" for r in suyos for n in _no_vale_en_311(r.read_text(encoding="utf-8"))] == []
