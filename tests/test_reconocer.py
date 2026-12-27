"""Leer una factura sin ningún modelo (`reconocer`): lo que dice su texto, y en blanco lo que no está claro."""
import json
import shutil
import sys

import pytest

from facturas import lectora, reconocer, texto
from facturas.bandeja import UNA_LECTURA, Bandeja
from facturas.comprobar import es_un_tanto, motivos
from facturas.ejemplo import pdf
from facturas.fichas import Fichas
from facturas.lectora import Lectora, tanda
from tests.test_pantalla import b, pedir  # noqa: F401

YO, MIO = "Bar de Ejemplo", "00000001R"

DOS_TIPOS = """
   Distribuciones Garrofa, S.L.                                   FACTURA
   CIF: B00000018                                                 N.º factura:     A26/000457
   Calle Mayor, 12                                                Fecha factura:   14/03/2026
   08001 Barcelona                                                Vencimiento:     13/04/2026

   Cliente: Bar de Ejemplo
   NIF: 00000001R

   Albarán 77812 de fecha 02/03/2026
   Concepto                                    Cantidad    Precio       Importe
   Aceite de oliva 5 l                               10     20,00        200,00
   Vino de mesa                                      24      5,00        120,00

   Base imponible        IVA %        Cuota
        200,00           10,00        20,00
        120,00           21,00        25,20

   Total factura                                                         365,20 €
"""

PROFESIONAL = """
Núria Bosc Terradas
NIF 00000004G
Minuta de honorarios

Factura núm. 2026/018
Girona, 5 de mayo de 2026

Para: Bar de Ejemplo (NIF 00000001R)

Asesoramiento laboral                     300,00

Base imponible                            300,00
IVA 21 %                                   63,00
Retención IRPF 15 %                       -45,00
Total a pagar                             318,00
"""

RECARGO = """
Bebidas del Ter SL     NIF B00000026
Factura: BT-1188       Fecha: 20/02/2026
Bar de Ejemplo         NIF 00000001R

Refrescos                                 100,00

Base        % IVA    Cuota IVA    % R.E.    Cuota R.E.
100,00      21,00    21,00        5,20      5,20

TOTAL FACTURA                             126,20
"""

SUPLIDO = """
Gestoría Costabona SL
CIF B00000034
Factura N.º: G-77          Fecha: 09/06/2026
Bar de Ejemplo 00000001R

Honorarios por el traspaso                 80,00
Suplidos: tasas del registro (exento)      35,40

Base imponible     80,00
IVA 21 %           16,80
Suplidos           35,40
Total             132,20
"""

ABONO = """
Distribuciones Garrofa, S.L.      CIF B00000018
FACTURA RECTIFICATIVA N.º R26/000012
Fecha: 02/04/2026
Rectifica la factura A26/000457 de fecha 14/03/2026
Cliente: Bar de Ejemplo  NIF 00000001R

Devolución de vino            -60,00
Base imponible -60,00    IVA 21 %   -12,60
Total factura  -72,60
"""


def leer(t, fichas=None):
    return reconocer.leer(t, MIO, YO, fichas)


def iva(d):
    return sorted((l["tipo"], l["base"], l["cuota"]) for l in d["iva"])


def test_lo_que_lleva_su_rotulo_y_no_lo_del_albaran_ni_lo_del_vencimiento():
    d = leer(DOS_TIPOS)
    assert d["emisor"].startswith("Distribuciones Garrofa") and d["nif_emisor"] == "B00000018"
    assert (d["numero_factura"], d["fecha"], d["total"]) == ("A26/000457", "2026-03-14", 365.2)
    assert iva(d) == [(10, 200, 20), (21, 120, 25.2)] and d["recargo"] == d["retencion"] == 0
    assert motivos(d, DOS_TIPOS, MIO, propio=YO) == []


@pytest.mark.parametrize(("papel", "quien", "nif", "numero", "fecha", "lineas", "recargo", "retencion", "total"), [
    (PROFESIONAL, "Núria", "00000004G", "2026/018", "2026-05-05", [(21, 300, 63)], 0, 45, 318),
    (RECARGO, "Bebidas", "B00000026", "BT-1188", "2026-02-20", [(21, 100, 21)], 5.2, 0, 126.2),
    (SUPLIDO, "Gestoría", "B00000034", "G-77", "2026-06-09", [(0, 35.4, 0), (21, 80, 16.8)], 0, 0, 132.2),
    (ABONO, "Distribuciones", "B00000018", "R26/000012", "2026-04-02", [(21, -60, -12.6)], 0, 0, -72.6),
])
def test_con_retencion_con_recargo_con_suplidos_y_un_abono(papel, quien, nif, numero, fecha, lineas, recargo, retencion, total):
    d = leer(papel)
    assert d["emisor"].startswith(quien) and (d["nif_emisor"], d["numero_factura"], d["fecha"]) == (nif, numero, fecha)
    assert iva(d) == lineas and (d["recargo"], d["retencion"], d["total"]) == (recargo, retencion, total)
    assert motivos(d, papel, MIO, propio=YO) == []


@pytest.mark.parametrize(("escrita", "sale"), [
    ("Fecha: 3 de febrero de 2026", "2026-02-03"), ("Data factura: 03-02-26", "2026-02-03"), ("Fecha de emisión 3/feb/2026", "2026-02-03"), ("Girona, 3 de febrer de 2026", "2026-02-03"),
    ("Fecha: 2026-02-03", "2026-02-03"), ("Fecha de vencimiento: 03/02/2026", ""), ("Periodo del 01/01/2026 al 31/01/2026", ""), ("Fecha: 31/02/2026", ""), ("Fecha: 03/02/2099", "")])
def test_fechas_como_se_escriben(escrita, sale):
    t = f"Suministros Llobera SL  NIF B00000018\nFactura 0012\n{escrita}\nBase 100,00  IVA 21 % 21,00\nTotal 121,00"
    assert leer(t)["fecha"] == sale


@pytest.mark.parametrize(("escrito", "sale"), [
    ("Factura n.º 31 004517", "31 004517"), ("Factura Nº0012", "0012"), ("Nº de factura: N0012", "N0012"), ("Factura: 2026/45", "2026/45"), ("Albarán n.º 4517", ""), ("Pedido: 4517", ""),
    ("FACTURA\nNIF 800000026", ""), ("Factura\n08001 Barcelona", "")])
def test_numeros_como_se_escriben(escrito, sale):
    """El último: un NIF mal leído de un escaneo, debajo de «FACTURA», no es el número; un código postal, tampoco."""
    t = f"Suministros Llobera SL  NIF B00000018\n{escrito}\nFecha: 03/02/2026\nBase 100,00  IVA 21 % 21,00\nTotal 121,00"
    assert leer(t)["numero_factura"] == sale


def test_lo_que_no_esta_claro_se_queda_en_blanco():
    assert leer("") is None and leer("Hoja en blanco") is None
    sin_desglose = "Suministros Llobera SL  NIF B00000018\nFactura 0012  Fecha: 03/02/2026\nIVA incluido\nTotal 121,00"
    d = leer(sin_desglose)
    assert d["iva"] == [] and d["total"] == 121 and motivos(d, sin_desglose, MIO)  # que lleve IVA no dice cuál: lo escribe una persona
    d = leer("Bar de Ejemplo  NIF 00000001R\nFecha: 03/02/2026\nTotal 121,00")
    assert d["nif_emisor"] == "" and d["emisor"] == ""  # el negocio no es nunca quien la emite


@pytest.mark.parametrize("dice", ["Rectifica la factura A26/000457 de fecha 14/03/2026", "Factura rectificada: A26/000457    Fecha: 14/03/2026", "Abono de la factura A26/000457 del 14/03/2026",
                                  "Factura rectificada        Fecha\nA26/000457                 14/03/2026", "Pendiente de pago: fra. A26/000457 de 14/03/2026       40,00"])
def test_lo_de_otra_factura_que_se_nombra_no_es_de_esta(dice):
    """La que rectifica un abono, o la que quedó por pagar: su número y su fecha, leídos como si fueran los de esta, pasaban solos."""
    papel = ABONO.replace("Rectifica la factura A26/000457 de fecha 14/03/2026", dice)
    fichas = Fichas()  # y aunque el de la otra sea el que tiene la forma de siempre
    for n in ("A26/000101", "A26/000388"):
        fichas.aprender({"emisor": "Distribuciones Garrofa, S.L.", "nif_emisor": "B00000018", "numero_factura": n, "fecha": "2026-01-10", "iva": [], "total": 1}, "")
    for con in (None, fichas):
        d = leer(papel, con)
        assert (d["numero_factura"], d["fecha"]) == ("R26/000012", "2026-04-02")
    assert motivos(d, papel, MIO, propio=YO) == []
    for cambia, que in (({"numero_factura": "A26/000457"}, "número"), ({"fecha": "2026-03-14"}, "fecha")):
        m = motivos({**d, **cambia}, papel, MIO, propio=YO)
        assert len(m) == 1 and que in m[0] and "mira cuál es" in m[0]


def test_lo_retenido_no_es_el_iva_aunque_cuadre():
    """222,50 (lo que se paga) y 22,25 (lo retenido) parecen una base y su IVA al 10 %, y suman el total de la factura."""
    papel = ("Marta Ruiz Olivé                  FACTURA\nN.I.F.: 60863564K\nFactura n.º: FV26-8522\nFecha: 28/08/26\nBase imponible 21 %    148,30 €\nIVA 21 %    31,14 €\n"
             "Suplidos (no sujetos)     65,31 €\nTotal factura     244,75 €\nRetención IRPF 15 %    -22,25 €\nTotal a pagar     222,50 €\n")
    d = leer(papel)
    assert (d["iva"], d["retencion"], d["total"]) == ([{"tipo": 21, "base": 148.3, "cuota": 31.14}, {"tipo": 0, "base": 65.31, "cuota": 0}], 22.25, 222.5)
    mal = {**d, "iva": [{"tipo": 10, "base": 222.5, "cuota": 22.25}], "retencion": 0, "total": 244.75}  # un modelo también puede leerlo así
    assert motivos(mal, papel, MIO, propio=YO) == ["la factura lleva una retención de 22,25 € que se ha leído como IVA"]


def test_las_columnas_sin_alinear_van_por_su_orden_y_un_tanto_por_ciento_no_es_un_total():
    papel = ("Asesoría Puigmal                        FACTURA\nNIF A00114587\nFactura n.º: 2027/05393\nFecha: 8-may-2026\nBase imponible 21 %    14,15 €\nIVA 21 %    2,97 €\n"
             "Suplidos (no sujetos)     65,18 €\nImporte bruto     % Ret.     Retención IRPF     Líquido\n82,30      15,00      2,12      80,18\n")
    d = leer(papel)
    assert (d["iva"], d["retencion"], d["total"]) == ([{"tipo": 21, "base": 14.15, "cuota": 2.97}, {"tipo": 0, "base": 65.18, "cuota": 0}], 2.12, 80.18)
    assert motivos(d, papel, MIO, propio=YO) == []
    # sin los suplidos, lo que se paga serían 15,00 €: está escrito, pero es el tanto por ciento de la retención
    assert "el total no aparece tal cual en la factura" in motivos({**d, "iva": d["iva"][:1], "total": 15.0}, papel, MIO, propio=YO)
    for v, texto_, sale in ((21, "Base 50,00  IVA 21,00 %  10,50", True), (21, "Base 100,00  IVA 21,00 %  21,00", False), (10, "Base imponible 21 %    10,00 €", False),
                            (10, "Tipo %     Base     Cuota\n10,00      10,00     1,00", False), (10, "Tipo %     Base     Cuota\n10,00      40,00     4,00", True), (12.3, "12,30 %", False)):
        assert es_un_tanto(v, texto_) is sale, texto_


def test_de_un_proveedor_conocido_se_sabe_cual_es_su_numero():
    """El número va suelto, sin nada que diga qué es: con las suyas de antes se reconoce por su forma."""
    t = "Talleres Montcau SA                       TM26-00451\nNIF A00000018                             03/02/2026\n\nRef. 88123\nBase 100,00  IVA 21 % 21,00\nTotal 121,00"
    assert leer(t)["numero_factura"] == ""
    fichas = Fichas()
    for n in ("TM26-00017", "TM26-00212"):
        fichas.aprender({"emisor": "Talleres Montcau SA", "nif_emisor": "A00000018", "numero_factura": n, "fecha": "2026-01-10", "iva": [], "total": 1}, "")
    assert leer(t, fichas)["numero_factura"] == "TM26-00451"


def test_un_papel_con_cientos_de_importes_no_se_atasca():
    import time

    filas = "\n".join(f"Artículo {k}      1      {k % 97 + 1},{k % 90 + 10}      {k % 97 + 1},{k % 90 + 10}" for k in range(1500))
    antes = time.time()
    leer(f"Suministros Llobera SL  NIF B00000018\nFactura 0012  Fecha: 03/02/2026\n{filas}\nBase 100,00  IVA 21 % 21,00\nTotal 121,00")
    assert time.time() - antes < 8  # en este ordenador, uno


# --- En la carpeta: lo que pasa solo y lo que no ---

def papel(numero, dia, base, nombre="Suministros Llobera SL", nif="B00000018", mas=()):
    cuota = round(base * .21, 2)

    def eur(x):
        return f"{x:.2f}".replace(".", ",")
    return pdf([(50, 780, 14, nombre), (50, 764, 10, f"NIF {nif}"), (330, 780, 14, "FACTURA"), (330, 764, 10, f"Número: {numero}"), (330, 750, 10, f"Fecha: {dia:02d}/02/2026"),
                (50, 710, 10, "Cliente: Bar de Ejemplo"), (50, 696, 10, "NIF 00000001R"), (50, 640, 10, "Material"), (450, 640, 10, eur(base)), (50, 520, 10, f"Base {eur(base)}"),
                (200, 520, 10, "IVA 21 %"), (330, 520, 10, eur(cuota)), (330, 480, 12, "TOTAL"), (430, 480, 12, f"{eur(base + cuota)} €"), *mas])


@pytest.fixture
def carpeta(tmp_path):
    c = tmp_path / "bar"
    c.mkdir()
    b = Bandeja(c)  # noqa: F811
    b.negocio = {"nombre": YO, "nif": MIO}
    return b


def poner(donde, **papeles):
    for nombre, crudo in papeles.items():
        (donde.carpeta / f"{nombre}.pdf").write_bytes(crudo)


def estado(donde):
    return {x["fichero"][:-4]: x["estado"] for x in donde.todas()}


def test_la_primera_de_cada_proveedor_la_ve_una_persona_y_las_demas_pasan_solas(carpeta):
    poner(carpeta, a=papel("L-0101", 3, 100), b=papel("L-0102", 10, 250), c=papel("7001", 11, 80, "Vinos Puigsacalm SA", "A00000018"))
    leidas = list(tanda(carpeta, list(carpeta.nuevas()), *lectora.reglas()[:3]))
    assert [(f.name, coste, fallo) for f, coste, fallo in leidas] == [("a.pdf", 0, None), ("b.pdf", 0, None), ("c.pdf", 0, None)]
    todas = {x["fichero"][:-4]: x for x in carpeta.todas()}
    assert estado(carpeta) == {"a": "revisar", "b": "revisar", "c": "revisar"} and all(x["reglas"] for x in todas.values())
    assert [m["texto"] for m in todas["a"]["motivos"]] == ["proveedor nuevo: compara los datos con el papel"]
    assert (todas["b"]["datos"]["numero_factura"], todas["b"]["datos"]["fecha"], todas["b"]["datos"]["total"]) == ("L-0102", "2026-02-10", 302.5)
    carpeta.decidir(todas["a"]["id"], "aprobada", todas["a"]["datos"])
    assert estado(carpeta) == {"a": "aprobada", "b": "sola", "c": "revisar"}  # la otra del mismo proveedor pasa; la de otro, no


def test_con_un_modelo_solo_le_llega_lo_que_no_se_lee_bien_sin_el(carpeta):
    """La API se paga por factura y Ollama tarda: la de un proveedor conocido que se lee entera no se les manda."""
    poner(carpeta, a=papel("L-0101", 3, 100))
    list(tanda(carpeta, list(carpeta.nuevas()), *lectora.reglas()[:3]))
    a = carpeta.todas()[0]
    carpeta.decidir(a["id"], "aprobada", a["datos"])
    poner(carpeta, b=papel("L-0102", 10, 250), c=papel("7001", 11, 80, "Vinos Puigsacalm SA", "A00000018"), d=papel("L-0103", 12, 60, mas=[(50, 440, 10, "IVA incluido")]).replace(b"IVA 21 %", b"        ").replace(b"12,60", b"     "))
    pedidas = []

    def modelo(f, t, origen):
        pedidas.append(f.name)
        return {"leido": reconocer.leer(t, MIO, YO), "contraste": None, "visto": True, "coste": 0.01}
    assert sum(coste for _, coste, _ in tanda(carpeta, list(carpeta.nuevas()), modelo, ValueError, OSError)) == 0.02
    assert pedidas == ["c.pdf", "d.pdf"]  # la de otro proveedor y la que no cuadra
    assert estado(carpeta)["b"] == "sola" and [x["fichero"] for x in carpeta.todas() if x.get("reglas")] == ["a.pdf", "b.pdf"]


def test_la_repetida_no_pasa_sola_y_se_puede_volver_a_leer_con_un_modelo(carpeta):
    poner(carpeta, a=papel("L-0101", 3, 100))
    list(tanda(carpeta, list(carpeta.nuevas()), *lectora.reglas()[:3]))
    a = carpeta.todas()[0]
    carpeta.decidir(a["id"], "aprobada", a["datos"])
    poner(carpeta, b=papel("L-0101", 3, 100, mas=[(50, 60, 8, "Copia")]), c=papel("7001", 11, 80, "Vinos Puigsacalm SA", "A00000018"))
    list(tanda(carpeta, list(carpeta.nuevas()), *lectora.reglas()[:3]))
    assert estado(carpeta) == {"a": "aprobada", "b": "revisar", "c": "revisar"}
    assert carpeta.releer() == 0 and carpeta.releer(reglas=True) == 2  # solo las que nadie ha decidido
    assert estado(carpeta) == {"a": "aprobada"} and [f.name for _, f in carpeta.nuevas()] == ["b.pdf", "c.pdf"]


def test_un_escaneo_no_pasa_nunca_solo_y_sin_tesseract_se_dice(carpeta, monkeypatch):
    poner(carpeta, a=papel("L-0101", 3, 100))
    list(tanda(carpeta, list(carpeta.nuevas()), *lectora.reglas()[:3]))
    a = carpeta.todas()[0]
    carpeta.decidir(a["id"], "aprobada", a["datos"])
    dice = texto.capa(carpeta.carpeta / "a.pdf").replace("L-0101", "L-0102").replace("03/02/2026", "10/02/2026")
    poner(carpeta, b=pdf([(50, 700, 12, "x")]))
    monkeypatch.setattr(texto, "leer_texto", lambda f: (dice, "escaneo"))
    list(tanda(carpeta, list(carpeta.nuevas()), *lectora.reglas()[:3]))
    x = next(x for x in carpeta.todas() if x["fichero"] == "b.pdf")
    assert x["estado"] == "revisar" and [m["texto"] for m in x["motivos"]] == [UNA_LECTURA] and x["datos"]["numero_factura"] == "L-0102"
    poner(carpeta, c=pdf([(50, 700, 12, "y")]))
    monkeypatch.setattr(texto, "leer_texto", lambda f: ("", "escaneo"))
    monkeypatch.setattr(texto, "hay_ocr", lambda: False)
    l = Lectora(carpeta)
    l.empezar("reglas")
    l.esperar(20)
    x = next(x for x in carpeta.todas() if x["fichero"] == "c.pdf")
    assert x["sin_ocr"] and x["reglas"] and [m["texto"] for m in x["motivos"]] == ["no se pudo leer"] and l.ver()["ocr"] is False
    assert l.ver()["dicho"] == "Leída una factura: hay que mirarla."


def test_desde_la_pantalla_y_desde_la_terminal_sin_instalar_nada(b, pedir, monkeypatch, capsys):  # noqa: F811
    from facturas import __main__

    monkeypatch.setattr(lectora, "_ollama", lambda *a, **k: (_ for _ in ()).throw(OSError("no contesta")))
    (b.carpeta / "uno.pdf").write_bytes(papel("L-0101", 3, 100))
    codigo, r = pedir("POST", "/api/leer", {"como": "reglas"})
    assert codigo == 200 and r["total"] == 1
    for _ in range(200):
        if not (r := pedir("GET", "/api/leer")[1])["leyendo"]:
            break
        __import__("time").sleep(.05)
    assert r["dicho"] == "Leída una factura: hay que mirarla." and r["sin_leer"] == 0 and not r["error"]
    x = next(x for x in pedir("GET", "/api/facturas")[1]["facturas"] if x["fichero"] == "uno.pdf")
    assert x["reglas"] and x["datos"]["total"] == 121
    pedir("POST", "/api/aprobar", {"id": x["id"], "datos": x["datos"]})
    for n, dia in ((2, 10), (3, 17)):
        (b.carpeta / f"otra{n}.pdf").write_bytes(papel(f"L-010{n}", dia, 100 + n))
    monkeypatch.setattr(sys, "argv", ["facturas", "leer", str(b.carpeta), "--sin-modelo"])
    __main__.main()
    assert "Leídas 2 facturas nuevas; sin coste, en este ordenador" in capsys.readouterr().out
    assert {x["fichero"]: x["estado"] for x in b.todas() if x["fichero"].startswith("otra")} == {"otra2.pdf": "sola", "otra3.pdf": "sola"}
    monkeypatch.setattr(sys, "argv", ["facturas", "leer", str(b.carpeta)])
    with pytest.raises(SystemExit, match="--sin-modelo"):
        __main__.main()


def test_las_fotos_se_ven_y_se_leen_sin_imagemagick(carpeta, monkeypatch):
    """En Windows el instalador no lo lleva: una foto del móvil no se podía ni ver ni leer."""
    monkeypatch.setattr(texto, "IMAGEMAGICK", "no-esta-en-ningun-sitio")
    jpg, heic = b"\xff\xd8\xff\xe0" + b"0" * 200, b"\0\0\0\x18ftypheic" + b"0" * 200
    (carpeta.carpeta / "foto.jpg").write_bytes(jpg)
    (carpeta.carpeta / "iphone.heic").write_bytes(heic)
    (carpeta.carpeta / "web.pdf").write_bytes(b"<html>nada</html>")
    ids = {f.name: i for i, f in carpeta.nuevas()}
    for i, f in list(carpeta.nuevas()):
        carpeta.guardar(i, f, "", lectora.SIN_LEER)
    hojas = carpeta.paginas(ids["foto.jpg"])
    assert [h.suffix for h in hojas] == [".jpg"] and hojas[0].read_bytes() == jpg and texto.IMAGEN[hojas[0].suffix] == "image/jpeg"
    assert carpeta.paginas(ids["iphone.heic"]) == [] == carpeta.paginas(ids["web.pdf"])
    assert "ImageMagick" in texto.no_se_ve(carpeta.carpeta / "iphone.heic") and "página web" in texto.no_se_ve(carpeta.carpeta / "web.pdf")


@pytest.mark.skipif(not (shutil.which("tesseract") and shutil.which("convert")), reason="hace falta el OCR")
def test_un_escaneo_de_verdad_llega_escrito_para_compararlo(tmp_path):
    from facturas import ejemplo

    c = tmp_path / "c"
    ejemplo.crear.__wrapped__(c) if hasattr(ejemplo.crear, "__wrapped__") else ejemplo.crear(c)
    t, origen = texto.leer_texto(c / "bebidas 1.pdf")
    d = reconocer.leer(t, MIO, YO)
    assert origen == "escaneo" and (d["nif_emisor"], d["fecha"], d["total"]) == ("B00000026", "2026-02-03", 171.05) and iva(d) == [(10, 155.5, 15.55)]
    assert json.dumps(d) and "00145" in d["numero_factura"]
