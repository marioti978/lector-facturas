"""Un PDF con varias facturas (`separar`): se nota, va siempre a revisión y se separa en uno por factura sin tocar el original."""
import shutil
import subprocess

import pytest

from facturas import separar as S
from facturas.bandeja import Bandeja
from facturas.ejemplo import factura as _factura
from facturas.lectora import tanda
from facturas.pantalla import servidor
from facturas.texto import leer_texto, paginas
from tests.test_pantalla import BUENA, b, pedir  # noqa: F401

YO = "00000001R"
CORREO = """Papelería Inventada SL     NIF B00000018
                                        Factura: {n}      Fecha: {f}
Cliente: Bar de Ejemplo    NIF 00000001R
Folios                                                    {base}
                      Base {base}   IVA 21 %   {cuota}
                                          TOTAL   {total} €
"""


def correo(n, f="03/02/2026", base="100,00", cuota="21,00", total="121,00"):
    return CORREO.format(n=n, f=f, base=base, cuota=cuota, total=total)


OTRA = """Taller Ficticio SL
CIF B00000026
Factura núm. 2026/31                      11/03/2026
Cambio de aceite  50,00     IVA 21 % 10,50     Total factura 60,50
"""


@pytest.mark.parametrize("hojas, empiezan", [
    ([correo("F-101"), OTRA], (1, 2)),  # dos proveedores
    ([correo("F-101"), correo("F-102", base="80,00", cuota="16,80", total="96,80")], (1, 2)),  # las del mes del mismo
    ([correo("F-101"), correo("F-101")], (1,)),  # la misma, con la cabecera repetida en cada hoja
    ([correo("F-101"), "Suma y sigue  40,00\nGrapas 3,00\n", correo("F-102", base="80,00", cuota="16,80", total="96,80")], (1, 3)),
    ([correo("F-101"), "Rectifica la factura F-088 del mes pasado.\nGracias por su confianza."], (1,)),  # nombra otra, sin cuentas
    ([correo("F-101") + "Página 1 de 2", correo("F-102") + "Página 2 de 2"], (1,)),  # dice que es la segunda hoja de la misma
    ([correo("F-101") + "Página 1 de 1", OTRA + "Página 1 de 1"], (1, 2)),
    ([correo("F-101"), "Condiciones de venta. Página 1 de 2", "Más condiciones. Página 2 de 2"], (1,)),
    (["Nº FACTURA     FECHA\nA/0012     05/01/2026\nTotal 121,00  Base 100,00  IVA 21,00", "Nº FACTURA     FECHA\nA/0013     06/01/2026\nTotal 60,50  Base 50,00  IVA 10,50"], (1, 2)),
    (["Núm. factura:                    A00012\nTotal 121,00  Base 100,00  IVA 21,00", "Núm. factura:                    A00013\nTotal 60,50  Base 50,00  IVA 10,50"], (1, 2)),  # lejos de su etiqueta
    ([correo("F-101"), "", OTRA], (1, 3)),  # una hoja en blanco en medio
    ([correo("F-101")], (1,)),
    ([""], (1,)),
])
def test_donde_empieza_cada_factura(hojas, empiezan):
    assert S.empiezan("".join(h + "\f" for h in hojas), YO, "") == empiezan


def test_del_mismo_proveedor_sin_la_palabra_factura():
    """Sin etiqueta que diga cuál es su número: se nota porque el renglón donde está el de la leída se repite con otras cifras."""
    hojas = "ALB 26001234 REPARTO\nPan 10,00\f", "ALB 26001240 REPARTO\nPan 12,00\f"
    assert S.empiezan("".join(hojas), YO, "26001234") == (1, 2) == S.empiezan("".join(hojas), YO, "26001240")
    assert S.empiezan(hojas[0] * 2, YO, "26001234") == (1,)
    assert S.empiezan("".join(hojas), YO, "") == (1,)  # sin número leído, nada que comparar


def test_detras_de_su_etiqueta_el_renglon_vale_hasta_el_numero():
    """Lo que sigue al número en su renglón no está en todas, y la serie puede cambiar de letra con el mes."""
    hojas = "Núm. factura: E26-0001234 Periodo: enero\nCuota 10,00\f", "Núm. factura: F26-0001240 Periodo: febrero de 2026 Contrato: 77\nCuota 12,00\f"
    for n in ("E26-0001234", "F26-0001240"):
        assert S.empiezan("".join(hojas), YO, n) == (1, 2)
    assert S.empiezan(hojas[0] + "Núm. factura: E26-0001234 (sigue)\nCondiciones\f", YO, "E26-0001234") == (1,)
    # si no lleva etiqueta, el renglón entero: el código de un artículo empieza igual que el número de la factura
    assert S.empiezan("26001234 REPARTO\nPan 10,00\f26001240 Barra de pan 12,00\f", YO, "26001234") == (1,)


def test_en_un_escaneo_no_bastan_unas_cifras_distintas():
    """El OCR lee «F-101» y «F-161» en las dos caras de la misma factura: solo vale lo que lleva su control, el NIF o unas cuentas que
    dan otro total."""
    otra_cara = "Papelería Inventada SL\nFactura: F-161      Fecha: 03/02/2026\nTotal albaranes   96,80\n"
    assert S.empiezan(correo("F-101") + "\f" + otra_cara, YO, "F-101") == (1, 2)
    assert S.empiezan(correo("F-101") + "\n\f\n" + otra_cara, YO, "F-101", True) == (1,)
    assert S.empiezan(correo("F-101") + "\n\f\n" + OTRA, YO, "F-101", True) == (1, 2)
    assert S.empiezan(correo("F-101") + "\n\f\n" + "Base 80,00  IVA 21 % 16,80  A pagar 96,80", YO, "F-101", True) == (1, 2)


def test_motivos():
    dos = correo("F-101") + "\f" + OTRA + "\f"
    assert S.motivo("a.pdf", dos, {}, YO, "F-101") == "parece que lleva 2 facturas y solo se ha leído una: sepáralas"
    assert S.motivo("a.pdf", correo("F-101"), {"paginas": 1}, YO, "F-101") == "" == S.motivo("a.pdf", None, {}, None, None)
    assert "un escaneo de 8 páginas" in S.motivo("a.pdf", "", {"escaneo": True, "paginas": 8})
    assert S.motivo("a.pdf", "", {"escaneo": True, "paginas": 2}) == ""  # las dos caras de una factura: lo corriente
    assert S.motivo("a.tif", "", {"escaneo": True, "paginas": 2}).startswith("tiene 2 páginas y solo se ha leído la primera")
    assert S.motivo("a.pdf", correo("F-101"), {"paginas": 2, "imagenes": [2]}).startswith("la página 2 es una imagen y no se ha leído")
    assert S.motivo("a.pdf", correo("F-101"), {"paginas": 4, "imagenes": [2, 3, 4]}).startswith("las páginas 2, 3 y 4 son imágenes y no se han leído")


def factura(f, emisor, nif, numero, base, cuota, total, escaneo=False):
    _factura(f, emisor, nif, numero, "03/02/2026", [("Género", base)], [(21, base, cuota)], total, escaneo)


@pytest.fixture
def junto(b, tmp_path_factory):  # noqa: F811
    """«junto.pdf»: dos facturas de una hoja y, entre las dos, una de dos hojas (la segunda, con la misma cabecera)."""
    d = tmp_path_factory.mktemp("sueltas")
    factura(d / "1.pdf", "Papelería Inventada SL", "B00000018", "F-101", "100,00", "21,00", "121,00")
    factura(d / "2.pdf", "Taller Ficticio SL", "B00000026", "2026/31", "50,00", "10,50", "60,50")
    factura(d / "3.pdf", "Taller Ficticio SL", "B00000026", "2026/31", "50,00", "10,50", "60,50")
    factura(d / "4.pdf", "Taller Ficticio SL", "B00000026", "2026/32", "80,00", "16,80", "96,80")
    subprocess.run(["pdfunite", *(str(d / f"{k}.pdf") for k in (1, 2, 3, 4)), str(b.carpeta / "junto.pdf")], check=True)
    return b.carpeta / "junto.pdf"


def leer(b, **cambios):  # noqa: F811
    """Lee lo que falta con un lector que coge siempre lo mismo, como hacía el de verdad: la primera y, del resto, nada."""
    lectura = {"leido": {**BUENA, "emisor": "Papelería Inventada SL", "nif_emisor": "B00000018", "numero_factura": "F-101", "fecha": "2026-02-03",
                         "iva": [{"tipo": 21, "base": 100, "cuota": 21}], "total": 121, **cambios}, "contraste": None, "visto": False, "coste": 0}
    list(tanda(b, list(b.nuevas()), lambda f, texto, origen: {**lectura}, ValueError, OSError))
    return {x["fichero"]: x for x in b.todas()}


def test_va_a_revision_y_se_separa(b, junto):  # noqa: F811
    antes = junto.read_bytes()
    x = leer(b)["junto.pdf"]
    assert [m["texto"] for m in x["motivos"]] == ["parece que lleva 3 facturas y solo se ha leído una: sepáralas"] and x["estado"] == "revisar"
    assert S.ver(b, x["id"]) == {"paginas": 4, "empiezan": [1, 2, 4]}
    (b.carpeta / "junto (2 de 3).pdf").write_bytes(b"%PDF de otra cosa")  # no se pisa nada de lo que hubiera
    nuevos = S.separar(b, x["id"], [2, 4])  # la primera página empieza siempre
    assert nuevos == ["junto (1 de 3).pdf", "junto (2 de 3) - 2.pdf", "junto (3 de 3).pdf"] and (b.carpeta / "junto (2 de 3).pdf").read_bytes() == b"%PDF de otra cosa"
    assert [paginas(b.carpeta / n) for n in nuevos] == [1, 2, 1] and junto.read_bytes() == antes
    for n, numero in zip(nuevos, ("F-101", "2026/31", "2026/32")):
        assert numero in leer_texto(b.carpeta / n)[0]
    x = next(y for y in b.todas() if y["id"] == x["id"])
    assert x["estado"] == "apartada" and x["separada"] == nuevos
    assert {f.name for _, f in b.nuevas()} == {*nuevos, "junto (2 de 3).pdf"}
    assert not [m for m in leer(b)["junto (1 de 3).pdf"]["motivos"] if "facturas" in m["texto"]]
    b.decidir(x["id"], "revisar")  # recuperarla no la da por buena: sigue llevando tres
    assert "sepáralas" in str(next(y for y in b.todas() if y["id"] == x["id"])["motivos"])


def test_entero_o_nada(b, junto, monkeypatch):  # noqa: F811
    i = leer(b)["junto.pdf"]["id"]
    for mal in ([], [1], [1, 5], [0, 2]):
        with pytest.raises(S.NoSePuede, match="Marca en qué páginas"):
            S.separar(b, i, mal)
    monkeypatch.setattr(b, "decidir", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        S.separar(b, i, [2])
    monkeypatch.undo()
    monkeypatch.setattr(S, "orden", lambda *a: "")  # un PDF protegido, o sin poppler: no sale ninguna página
    with pytest.raises(S.NoSePuede, match="protegido"):
        S.separar(b, i, [2])
    assert sorted(f.name for f in b.carpeta.iterdir() if not f.name.startswith(".")) == ["junto.pdf"]
    assert next(x for x in b.todas() if x["id"] == i)["estado"] == "revisar" and not list(b.datos.glob("tmp*"))


def test_lo_que_no_se_separa(b):  # noqa: F811
    factura(b.carpeta / "una.pdf", "Papelería Inventada SL", "B00000018", "F-101", "100,00", "21,00", "121,00")
    (b.carpeta / "foto.png").write_bytes(b"\x89PNG\r\n")
    for x in leer(b).values():
        with pytest.raises(S.NoSePuede):
            S.ver(b, x["id"])
    (b.carpeta / "una.pdf").unlink()
    with pytest.raises(S.NoSePuede, match="No se encuentra"):
        S.ver(b, next(x["id"] for x in b.todas() if x["fichero"] == "una.pdf"))


@pytest.mark.skipif(not (shutil.which("tesseract") and shutil.which("convert")), reason="hace falta el OCR")
def test_un_monton_escaneado(b, tmp_path_factory):  # noqa: F811
    """Tres papeles por el escáner en un solo PDF: antes pasaba por la primera, y de las otras dos no se sabía nada."""
    d = tmp_path_factory.mktemp("escaneadas")
    for k, (quien, nif) in enumerate((("Papelería Inventada SL", "B00000018"), ("Taller Ficticio SL", "B00000026"), ("Hielo Ficticio SL", "B00000034")), 1):
        factura(d / f"{k}.pdf", quien, nif, f"F-10{k}", "100,00", "21,00", "121,00", escaneo=True)
    # la primera, por las dos caras; y dos más, que el lector ya no mira
    subprocess.run(["pdfunite", *(str(d / f"{k}.pdf") for k in (1, 1, 2, 3, 3)), str(b.carpeta / "escaner.pdf")], check=True)
    x = leer(b)["escaner.pdf"]
    assert "más de una factura" in x["motivos"][0]["texto"] and x["estado"] == "revisar"
    assert S.ver(b, x["id"]) == {"paginas": 5, "empiezan": [1, 3, 4, 5]}
    assert [paginas(b.carpeta / n) for n in S.separar(b, x["id"], [3, 4])] == [2, 1, 2]


def test_por_la_pantalla(b, junto, pedir):  # noqa: F811
    i = leer(b)["junto.pdf"]["id"]
    assert pedir("GET", f"/api/paginas/{i}")[1]["separable"] is True
    assert pedir("GET", f"/api/separar/{i}") == (200, {"paginas": 4, "empiezan": [1, 2, 4]})
    assert all(pedir("GET", f"/api/separar/{i}/{n}")[1].startswith(b"\x89PNG") for n in (1, 4))
    assert [pedir("GET", ruta)[0] for ruta in (f"/api/separar/{i}/0", f"/api/separar/{i}/5", "/api/separar/" + "0" * 24)] == [404, 404, 404]
    assert pedir("POST", "/api/separar", {"id": i, "empiezan": [1]})[0] == 409
    assert pedir("POST", "/api/separar", {"id": i, "empiezan": "x"})[0] == 400
    assert pedir("POST", "/api/separar", {"id": i, "empiezan": [1, 2, 4]}) == (200, {"ficheros": [f"junto ({k} de 3).pdf" for k in (1, 2, 3)]})
    assert pedir("GET", "/api/leer")[1]["sin_leer"] == 3


def test_las_paginas_las_prepara_una_sola_peticion(b, junto, monkeypatch):  # noqa: F811
    """El navegador pide las miniaturas de seis en seis, y cada petición las hacía todas: un escaneo de 40 páginas, seis veces a la vez."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    i, veces, de_verdad, a_la_vez = leer(b)["junto.pdf"]["id"], [], S.imagenes, threading.Barrier(4)

    def despacio(*a, bien=True):
        veces.append(1)
        time.sleep(.4)
        return de_verdad(*a) if bien else []

    def pide(n):
        a_la_vez.wait()
        try:
            return S.miniatura(b, i, n).name
        except KeyError:
            return None

    with ThreadPoolExecutor(4) as hilos:
        monkeypatch.setattr(S, "imagenes", lambda *a: despacio(*a, bien=False))
        assert list(hilos.map(pide, (1, 2, 3, 4))) == [None] * 4 and len(veces) == 1  # si no se puede, no se intenta una vez por página
        monkeypatch.setattr(S, "imagenes", despacio)
        assert list(hilos.map(pide, (1, 2, 3, 4))) == [f"p-{n}.png" for n in (1, 2, 3, 4)] and len(veces) == 2  # y luego se puede volver a probar


def test_quien_solo_consulta_no_separa(b, junto):  # noqa: F811
    import http.client
    import json
    import threading

    i = leer(b)["junto.pdf"]["id"]
    s = servidor(Bandeja(b.carpeta), 0, persona="ana", solo_ver=True)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("POST", "/api/separar", json.dumps({"id": i, "empiezan": [1, 2]}), {"X-Facturas": "1"})
        assert c.getresponse().status == 403 and not (b.carpeta / "junto (1 de 2).pdf").exists()
    finally:
        s.shutdown()
        s.server_close()
