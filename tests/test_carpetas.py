"""La carpeta del negocio sin escribir rutas (`carpetas`): proponerla, elegirla en una lista y añadir en ella facturas desde la pantalla. Y lo que en Windows
va de otra manera: aquí se finge, porque las pruebas se pasan en Linux."""
import http.client
import json
import os
import threading
import urllib.parse
from pathlib import Path

import pytest

from facturas import carpetas, conservar, instalacion, privado
from facturas.bandeja import Bandeja
from facturas.ejemplo import pdf
from facturas.lanzador import Lanzador
from facturas.lanzador import servidor as puerta
from facturas.lanzador import web as pagina_de_la_puerta
from facturas.pantalla import servidor as pantalla
from facturas.portal import NoVale
from tests.test_pantalla import b  # noqa: F401

UNO = pdf([(50, 700, 12, "Factura uno")])


@pytest.fixture
def pide():
    """Una petición a un servidor recién abierto: `pide(servidor)` da la función con que se le pide."""
    abiertos = []

    def con(s):
        abiertos.append(s)
        threading.Thread(target=s.serve_forever, daemon=True).start()

        def pedir(que, ruta, cuerpo=None, **cabeceras):
            c = http.client.HTTPConnection("127.0.0.1", s.server_port)
            c.request(que, ruta, cuerpo if cuerpo is None or isinstance(cuerpo, bytes) else json.dumps(cuerpo), {"X-Facturas": "1", **cabeceras})
            r = c.getresponse()
            return r.status, json.loads(r.read())
        return pedir
    yield con
    for s in abiertos:
        s.shutdown()
        s.server_close()


@pytest.fixture
def casa(tmp_path, monkeypatch):
    """La carpeta de una persona, con cosas."""
    c = tmp_path / "casa"
    for x in ("Documentos/Papeles", "Descargas", ".oculta", "Asiento/Bar Uno/.facturas"):
        (c / x).mkdir(parents=True)
    (c / "notas.txt").write_text("x")
    monkeypatch.setenv("HOME", str(c))
    return c


@pytest.mark.parametrize(("pegada", "es"), [
    ('  "/datos/Bar Uno" ', "/datos/Bar Uno"), ("«/datos/bar»", "/datos/bar"), ("'/datos/bar'", "/datos/bar"), ("/datos/bar", "/datos/bar"), ('"', '"'), ("", "."), (None, ".")])
def test_la_ruta_como_la_copia_windows(pegada, es):
    """«Copiar como ruta de acceso» la pone entre comillas: pegada así decía que la carpeta no existía."""
    assert carpetas.ruta(pegada) == Path(es)


@pytest.mark.parametrize(("nombre", "sale"), [
    ("Bar «El Rincón»: tapas/vinos", "Bar «El Rincón» tapas vinos"), ("  Taller S.L. ", "Taller S.L"), ("CON", "_CON"), ("com1.pdf", "_com1.pdf"), ("a" * 200, "a" * 80), ("..", ""), ("a\tb\0c", "a b c")])
def test_nombres_que_valen_tambien_en_windows(nombre, sale):
    assert carpetas.limpio(nombre) == sale


def test_elegir_una_carpeta_en_una_lista(casa):
    d = carpetas.listar()
    assert d["en"] == str(casa) and [(c["nombre"], c["negocio"]) for c in d["carpetas"]] == [("Asiento", False), ("Descargas", False), ("Documentos", False)]  # ni las ocultas ni los ficheros
    assert [s["nombre"] for s in d["sitios"]][:4] == ["Tu carpeta", "Asiento", "Documentos", "Descargas"] and d["arriba"] == str(casa.parent)
    d = carpetas.listar(str(casa / "Asiento"))
    assert [(c["nombre"], c["negocio"]) for c in d["carpetas"]] == [("Bar Uno", True)] and not d["negocio"] and carpetas.listar(casa / "Asiento" / "Bar Uno")["negocio"]
    assert carpetas.listar(str(casa / "Documentos" / "no" / "existe"))["en"] == str(casa / "Documentos")  # la propuesta aún no está creada: la más cercana


@pytest.mark.skipif(os.geteuid() == 0, reason="root lo ve todo")
def test_una_carpeta_que_no_se_deja_ver(casa):
    (casa / "Descargas").chmod(0)
    try:
        with pytest.raises(ValueError, match="No se puede ver"):
            carpetas.listar(str(casa / "Descargas"))
    finally:
        (casa / "Descargas").chmod(0o700)


def test_la_puerta_propone_donde_y_deja_elegir(casa, tmp_path, pide):
    pedir = pide(puerta(Lanzador(tmp_path / "conf" / "despacho.json", abrir_pantalla=lambda b, *a: 9001), 0))
    v = pedir("GET", "/api/lanzador")[1]
    assert v["raiz"] == str(casa / "Asiento") and v["sep"] == os.sep and v["propio"] is False  # sin elegir nivel, las palabras del despacho
    assert pedir("POST", "/api/nivel", {"otros": False, "experiencia": "nunca"})[0] == 200 and pedir("GET", "/api/lanzador")[1]["propio"] is True
    codigo, d = pedir("POST", "/api/carpetas", {"en": str(casa / "Asiento")})
    assert codigo == 200 and [c["nombre"] for c in d["carpetas"]] == ["Bar Uno"]
    assert pedir("POST", "/api/carpetas", {"en": ""}, **{"X-Facturas": ""})[0] == 403  # otra web no puede mirar las carpetas de nadie
    nueva = str(casa / "Asiento" / "Peluquería")
    codigo, r = pedir("POST", "/api/abrir", {"carpeta": f'"{nueva}"', "nombre": "Peluquería", "nif": "00000020C", "nueva": True})
    assert codigo == 200 and Bandeja(nueva).negocio["nombre"] == "Peluquería"  # se crea, con lo que haga falta por encima
    codigo, r = pedir("POST", "/api/abrir", {"carpeta": "Peluquería"})
    assert codigo >= 400 and "Elegir" in r["error"]


# --- Añadir facturas ---

def test_se_queda_en_la_carpeta_con_su_nombre_y_no_se_repite(b):  # noqa: F811
    hay = {f.name for f in b.carpeta.iterdir()}
    assert carpetas.dejar(b, "luz: enero/2026.PDF", UNO) == {"fichero": "luz enero 2026.pdf", "estaba": False}
    assert carpetas.dejar(b, "otra cosa.pdf", UNO) == {"fichero": "luz enero 2026.pdf", "estaba": True}  # la misma con otro nombre
    otra = pdf([(50, 700, 12, "Otra distinta")])
    assert carpetas.dejar(b, "luz enero 2026.pdf", otra)["fichero"] == "luz enero 2026 (2).pdf"  # otra que se llama igual: no pisa a nadie
    assert {f.name for f in b.carpeta.iterdir()} - hay == {"luz enero 2026.pdf", "luz enero 2026 (2).pdf"}
    assert (b.carpeta / "luz enero 2026.pdf").read_bytes() == UNO and len(list(b.nuevas())) == 2


@pytest.mark.parametrize(("nombre", "crudo", "dice"), [
    ("extracto.csv", b"fecha;importe", "en «Banco»"), ("facturas.zip", b"PK\3\4", "sácalas antes"), ("nota.docx", b"PK\3\4", "valen los PDF"), ("vacio.pdf", b"", "está vacío"),
    ("web.pdf", b"<html>Inicia sesion</html>", "se descarg"), ("raro.xml", b"\x89PNG", "se descarg"), ("sin extension", UNO, "valen los PDF")])
def test_lo_que_no_es_una_factura_no_entra_y_dice_que_hacer(b, nombre, crudo, dice):  # noqa: F811
    hay = sorted(b.carpeta.iterdir())
    with pytest.raises(NoVale, match=dice):
        carpetas.dejar(b, nombre, crudo)
    assert sorted(b.carpeta.iterdir()) == hay


def test_desde_la_pantalla(b, pide, monkeypatch):  # noqa: F811
    pedir = pide(pantalla(b, 0))

    def sube(nombre, crudo):
        return pedir("POST", "/api/ficheros", crudo, **{"X-Nombre": urllib.parse.quote(nombre)})
    codigo, r = sube("tóner nº 1.pdf", UNO)
    assert codigo == 200 and (r["fichero"], r["estaba"]) == ("tóner nº 1.pdf", False)
    assert sube("tóner nº 1.pdf", UNO)[1]["estaba"] is True
    codigo, r = sube("x.docx", b"PK\3\4")
    assert codigo == 409 and "valen los PDF" in r["error"]
    assert pedir("POST", "/api/ficheros/meter", {"ficheros": 1}) == (200, {"electronicas": 0})
    abiertas = []
    monkeypatch.setattr(carpetas, "abrir", abiertas.append)
    assert pedir("POST", "/api/carpeta/abrir", {})[0] == 200 and abiertas == [b.carpeta]
    assert pedir("POST", "/api/ficheros", UNO, **{"X-Nombre": "a.pdf", "X-Facturas": ""})[0] == 403


# --- Lo de Windows, fingido ---

def test_en_windows_se_insiste_si_el_fichero_esta_en_uso(tmp_path, monkeypatch):
    """Allí no se puede cambiar un fichero mientras otro lo lee, aunque sea un instante: una petición a la vez que otra, o el antivirus."""
    f, veces, de_verdad = tmp_path / "datos.json", [], os.replace

    def replace(a, z):
        veces.append(z)
        if len(veces) < 4:
            raise PermissionError(13, "lo está usando otro proceso")
        return de_verdad(a, z)
    monkeypatch.setattr(privado, "EN_WINDOWS", True)
    monkeypatch.setattr(privado.time, "sleep", lambda s: None)
    monkeypatch.setattr(privado.os, "replace", replace)
    privado.sustituir(f, b"{}")
    assert f.read_bytes() == b"{}" and len(veces) == 4 and [x.name for x in tmp_path.iterdir()] == ["datos.json"]
    monkeypatch.setattr(privado.os, "replace", lambda a, z: (_ for _ in ()).throw(PermissionError(13, "lo tiene abierto Excel")))
    with pytest.raises(PermissionError):  # si sigue en uso, se dice, y lo que había se queda
        privado.sustituir(f, b"[]")
    assert f.read_bytes() == b"{}" and [x.name for x in tmp_path.iterdir()] == ["datos.json"]


def test_en_windows_un_fichero_abierto_no_deja_la_carpeta_borrada_a_medias(tmp_path, monkeypatch):
    c = tmp_path / "bar"
    c.mkdir()
    (c / "luz.pdf").write_bytes(UNO)
    b = Bandeja(c)  # noqa: F811
    monkeypatch.setattr(privado, "EN_WINDOWS", True)
    monkeypatch.setattr(privado.time, "sleep", lambda s: None)
    monkeypatch.setattr(conservar, "se_puede_borrar", lambda b, hoy=None: (True, "se puede"))
    de_verdad = os.replace
    monkeypatch.setattr(privado.os, "replace", lambda a, z: (_ for _ in ()).throw(PermissionError(13, "en uso")))
    with pytest.raises(PermissionError):
        conservar.borrar(b)
    assert (c / "luz.pdf").read_bytes() == UNO
    monkeypatch.setattr(privado.os, "replace", de_verdad)
    conservar.borrar(b)
    assert list(tmp_path.iterdir()) == []


def test_en_windows_se_encuentra_tesseract_donde_lo_deja_su_instalador(tmp_path, monkeypatch):
    monkeypatch.setattr(privado, "EN_WINDOWS", True)
    (tmp_path / "Programas" / "Tesseract-OCR").mkdir(parents=True)
    (tmp_path / "Programas" / "ImageMagick-7.1.2-Q16").mkdir()
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "Programas"))
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    instalacion.al_path()
    assert os.environ["PATH"].split(os.pathsep) == ["/usr/bin", str(tmp_path / "Programas" / "Tesseract-OCR"), str(tmp_path / "Programas" / "ImageMagick-7.1.2-Q16")]


def test_las_paginas_nombran_la_orden_de_este_ordenador(monkeypatch):
    from facturas import lanzador

    assert b"python -m facturas" in pagina_de_la_puerta("ayuda.html")
    monkeypatch.setattr(lanzador, "ORDEN", "Asiento.cmd")
    ayuda = pagina_de_la_puerta("ayuda.html")
    assert b"python -m facturas" not in ayuda and b"Asiento.cmd leer" in ayuda
    assert pagina_de_la_puerta("comun.js") == (Path(lanzador.WEB) / "comun.js").read_bytes()
