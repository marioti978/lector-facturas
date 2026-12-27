"""Provisiones de fondos y suplidos: apuntarlos, llevarlos a la factura del cliente, el libro, el banco, la contabilidad y dónde se ven."""
import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from facturas import cobros, copias, fondos, impagos, juntar, partidas
from facturas import electronica
from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.cuentas import guardar, preparar
from facturas.emitir import Emision, NoSePuede
from facturas.presupuestos import Presupuestos
from test_repaso_datos import Pantalla

HOY = date(2026, 11, 2)
OBRAS = {"nombre": "Obras Inventadas del Norte SL", "nif": "B00000018", "direccion": "Calle Ficticia, 2, 28001 Madrid"}
COLEGIO = {"nombre": "Colegio Imaginario SA", "nif": "A00000018", "direccion": "Plaza Falsa, 1, 28001 Madrid"}
NOTARIO, CAB = {"tercero": "Notaría Inventada", "nif_tercero": "00000023T"}, "Fecha;Concepto;Importe\n"
RAIZ = Path(__file__).parent.parent


def abre(carpeta, nombre="Abogada Inventada García"):
    carpeta.mkdir(exist_ok=True)
    x = Bandeja(carpeta)
    x.negocio = {"nombre": nombre, "nif": "00000001R"}
    Emision(x).ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    return x


@pytest.fixture
def b(tmp_path):
    return abre(tmp_path / "negocio")


@pytest.fixture
def pantalla(b):
    p = Pantalla(b)
    yield p
    p.s.shutdown()
    p.s.server_close()


def suplido(b, fecha, importe, cliente=OBRAS, medio="banco", **mas):
    return fondos.apuntar(b, {"clase": "suplido", "fecha": fecha, "importe": str(importe), "nombre": cliente["nombre"], "nif": cliente["nif"], "medio": medio,
                              "concepto": "Escritura", **NOTARIO, **mas}, HOY)


def provision(b, fecha, importe, cliente=OBRAS, medio="banco", **mas):
    return fondos.apuntar(b, {"clase": "provision", "fecha": fecha, "importe": str(importe), "nombre": cliente["nombre"], "nif": cliente["nif"], "medio": medio, **mas}, HOY)


def emitir(b, base=1000, cliente=OBRAS, hoy=HOY, tipo=21, **mas):
    return Emision(b).emitir({"tipo": "F1", "cliente": cliente, "lineas": [{"concepto": "Honorarios", "precio": base, "tipo": tipo}], **mas}, hoy)


def quedan(b):
    return {x["id"]: x["queda"] for x in fondos.pendiente(b)}


def extracto(b, *filas):
    return Banco(b).meter("banco.csv", (CAB + "".join(f"{f};{t};{n}\n" for f, t, n in filas)).encode())


def movimientos(b):
    return {m["texto"]: m for m in Banco(b).ver()["movimientos"]}


# ------------------------------------------------------------ la factura
def test_van_en_la_factura_sin_tocar_su_total(b):
    """1.000 € más IVA, con el 15 % de retención, 286,90 € de suplidos y una provisión de 600 €: 1.210 − 150 + 286,90 − 600 = 746,90 €."""
    p, s, t = provision(b, "2026-03-02", 600), suplido(b, "2026-03-10", "250,50"), suplido(b, "2026-03-20", "36,40", medio="efectivo")
    suplido(b, "2026-03-20", 80, COLEGIO)  # de otro cliente
    f = emitir(b, retencion=15, fondos="todos")
    assert (f["total"], f["cuota"], f["a_pagar"]) == (1210, 210, 746.9)
    assert [x["id"] for x in f["fondos"]["suplidos"]] == [s, t] and f["fondos"]["provisiones"] == [{"id": p, "fecha": "2026-03-02", "importe": 600}]
    e = Emision(b)
    with b._db() as db:
        xml = db.execute("SELECT xml FROM registros").fetchone()["xml"]
    assert ":ImporteTotal>1210.00<" in xml and "286.9" not in xml  # al registro no va nada de esto
    ingreso = e.ingresos(2026)
    assert [(x["base"], x["cuota"]) for x in ingreso] == [(1000, 210)]
    m = preparar(b, 2026, 4)["modelos"][3]
    assert (m[0]["07"], m[0]["09"], m[1]["01"], m[1]["02"]) == (1000, 210, 1000, 100)  # ni ingreso ni gasto: el 02 es solo el 10 % de difícil justificación
    assert [(x["total"], x["falta"]) for x in cobros.ver(b, HOY)] == [(746.9, 746.9)]
    if shutil.which("pdftotext"):
        dicho = subprocess.run(["pdftotext", "-layout", "-", "-"], input=e.pdf(f["numserie"]), capture_output=True, check=True).stdout.decode()
        assert re.search(r"A PAGAR\s+746,90", dicho) and re.search(r"TOTAL\s+1\.210,00", dicho) and "Escritura" in dicho and "Notaría Inventada" in dicho


def test_de_la_provision_se_descuenta_hasta_lo_que_hay_que_pagar(b):
    """De 600 €, una factura de 121 gasta 121; los 479 que quedan van a la siguiente, y al final se devuelve lo que sobra."""
    vieja, nueva = provision(b, "2026-03-02", 500), provision(b, "2026-04-02", 100)
    f = emitir(b, 100, fondos="todos")
    assert f["a_pagar"] == 0 and f["fondos"] == {"provisiones": [{"id": vieja, "fecha": "2026-03-02", "importe": 121}]}
    assert quedan(b) == {vieja: 379, nueva: 100} and [x["estado"] for x in cobros.ver(b, HOY)] == ["cobrada"]
    g = emitir(b, 330, fondos=[nueva, vieja])  # 399,30: se gasta primero la más vieja, se marque como se marque
    assert [(x["id"], x["importe"]) for x in g["fondos"]["provisiones"]] == [(vieja, 379), (nueva, 20.3)] and g["a_pagar"] == 0
    with pytest.raises(NoSePuede, match="día en que se devolvió"):
        fondos.cerrar(b, nueva, "2026-12-01", "banco", HOY)  # todavía no ha llegado
    fondos.cerrar(b, nueva, "2026-10-30", "banco", HOY)
    assert quedan(b) == {} and fondos.todo(b)[1]["fin_importe"] == 79.7
    fondos.reabrir(b, nueva)
    assert quedan(b) == {nueva: 79.7}


def test_lo_que_no_puede_ir(b):
    s, otro = suplido(b, "2026-10-01", 50), suplido(b, "2026-10-01", 30, COLEGIO)
    with pytest.raises(NoSePuede, match="factura completa"):
        Emision(b).emitir({"tipo": "F2", "lineas": [{"concepto": "Consulta", "precio": 10, "tipo": 21}], "fondos": "todos"}, HOY)
    for ids in ([otro], [s, "inventado"], [s, otro]):
        with pytest.raises(NoSePuede, match="ya no está pendiente o es de otro cliente"):
            emitir(b, fondos=ids)
    assert "fondos" not in emitir(b, fondos=[]) and "fondos" not in emitir(b, fondos=None)
    f = emitir(b, fondos=[s, s])  # dos veces el mismo, una vez
    assert f["a_pagar"] == 1260 and quedan(b) == {otro: 30}
    with pytest.raises(NoSePuede, match="ya no está pendiente"):
        emitir(b, fondos=[s])


def test_dos_facturas_a_la_vez_no_se_llevan_el_mismo(b, monkeypatch):
    """Entre calcular la factura y numerarla, otra pantalla emite otra con el mismo suplido: la segunda no sale."""
    s, e = suplido(b, "2026-10-01", 50), Emision(b)
    de_verdad = Emision.calcular

    def en_medio(self, datos, hoy=None):
        f = de_verdad(self, datos, hoy)
        monkeypatch.setattr(Emision, "calcular", de_verdad)
        emitir(b, 10, fondos=[s])
        return f
    monkeypatch.setattr(Emision, "calcular", en_medio)
    with pytest.raises(NoSePuede, match="acaba de ir en otra factura"):
        emitir(b, 20, fondos=[s])
    assert [f["total"] for f in e.todas()] == [12.1]


def test_si_la_factura_se_anula_vuelve_a_quedar(b):
    p, s = provision(b, "2026-10-01", 40), suplido(b, "2026-10-01", 50)
    f = emitir(b, fondos="todos")
    assert quedan(b) == {}
    for que in (lambda: fondos.quitar(b, s), lambda: fondos.cambiar(b, s, {"clase": "suplido", "fecha": "2026-10-01", "importe": "51", "nombre": OBRAS["nombre"], "nif": OBRAS["nif"],
                                                                         "concepto": "Escritura", **NOTARIO, "medio": "banco"}, HOY)):
        with pytest.raises(NoSePuede, match=f["numserie"]):
            que()
    Emision(b).anular(f["numserie"])
    assert quedan(b) == {p: 40, s: 50}
    fondos.quitar(b, p)
    assert emitir(b, fondos="todos")["a_pagar"] == 1260


def test_corregir_a_quien_se_pago_aunque_ya_vaya_en_una_factura(b):
    s = suplido(b, "2026-10-01", 50, nif_tercero="")
    emitir(b, fondos="todos")
    fondos.cambiar(b, s, {"clase": "suplido", "fecha": "01/10/2026", "importe": "50,00", "nombre": OBRAS["nombre"], "nif": "b-00000018", "concepto": "Escritura",
                          "tercero": "Notaría de verdad", "nif_tercero": "00000023T", "medio": "efectivo"}, HOY)
    x = fondos.todo(b)[0]
    assert (x["tercero"], x["nif_tercero"], x["medio"], x["queda"]) == ("Notaría de verdad", "00000023T", "efectivo", 0)


@pytest.mark.parametrize("mal, dice", [
    ({"clase": "otra"}, "si es una provisión"), ({"fecha": "2026-11-03"}, "no ha llegado"), ({"fecha": "0026-01-01"}, "no ha llegado"), ({"importe": "-5"}, "sin signo"),
    ({"importe": "cinco"}, "sin signo"), ({"importe": "9999999999999"}, "sin signo"), ({"nif": "B00000019"}, "NIF del cliente"), ({"nombre": " "}, "nombre y el NIF"),
    ({"concepto": ""}, "a quién"), ({"tercero": ""}, "a quién"), ({"nif_tercero": "123"}, "de quien lo cobró"), ({"medio": "trueque"}, "cómo se pagó")])
def test_lo_mal_escrito_se_dice(b, mal, dice):
    with pytest.raises(NoSePuede, match=dice):
        fondos.apuntar(b, {"clase": "suplido", "fecha": "2026-10-01", "importe": "5", "nombre": OBRAS["nombre"], "nif": OBRAS["nif"], "medio": "banco", "concepto": "Escritura",
                           **NOTARIO} | mal, HOY)
    assert not fondos.todo(b)


# ------------------------------------------------------------ la factura electrónica
@pytest.mark.skipif(not shutil.which("xmllint"), reason="hace falta xmllint")
def test_facturae_y_ubl_los_llevan_y_valen_contra_su_esquema(b, tmp_path):
    from test_facturae import valida as valida_facturae
    from test_spfe import valida as valida_ubl

    Emision(b).ajustes = {"plazo": "30", "iban": "ES9121000418450200051332"}
    provision(b, "2026-03-02", 600)
    suplido(b, "2026-03-10", "250,50", tercero="Registro & Cía", nif_tercero="")
    suplido(b, "2026-03-20", "36,40")
    n = emitir(b, retencion=15, fondos="todos")["numserie"]
    fe, ubl = Emision(b).facturae(n, firmar=False), Emision(b).ubl(n)
    valida_facturae(fe, tmp_path)
    valida_ubl(ubl, RAIZ / "docs/spfe/ubl-2.5/maindoc/UBL-Invoice-2.5.xsd", tmp_path)

    def valor(xml, etiqueta):
        return re.findall(rf"<(?:\w+:)?{etiqueta}(?: [^>]*)?>([^<]*)<", xml.decode())
    # InvoiceTotal − anticipos = TotalOutstandingAmount; y con los suplidos, TotalExecutableAmount (las cuentas que dice el esquema)
    assert [valor(fe, k)[-1] for k in ("InvoiceTotal", "TotalPaymentsOnAccount", "TotalOutstandingAmount", "TotalReimbursableExpenses", "TotalExecutableAmount", "InstallmentAmount")] \
        == ["1060.00", "600.00", "460.00", "286.90", "746.90", "746.90"]
    assert "Registro &amp; Cía: 250,50 €" in fe.decode()
    assert [valor(ubl, k)[0] for k in ("TaxInclusiveAmount", "PrepaidAmount", "PayableAmount")] == ["1210.00", "600.00", "746.90"]
    assert ubl.decode().count("SUPL") == 2
    for xml in (fe, ubl):
        (r,) = electronica.leer(xml)
        assert r["leido"]["total"] == 1060 and r["leido"]["iva"] == [{"tipo": 21, "base": 1000, "cuota": 210}] and not r["avisos"]


# ------------------------------------------------------------ el libro
def test_el_libro_del_año(b, tmp_path):
    """Lo que pide el art. 6.3 de la Orden HAC/773/2019: número, naturaleza, fecha, importe, nombre y NIF de quien pagó la provisión o cobró el suplido, y el
    número de la factura; sin factura, uno propio seguido."""
    provision(b, "2026-03-02", 600, concepto="Pleito")
    provision(b, "2025-12-30", 90)  # de otro año
    p, s = provision(b, "2026-05-02", 100, COLEGIO), suplido(b, "2026-04-02", 30, COLEGIO)
    suplido(b, "2026-03-10", 200)
    n = emitir(b, 100, fondos="todos")["numserie"]
    fondos.cerrar(b, p, "2026-06-01", "banco", HOY)
    fondos.cerrar(b, s, "2026-06-02", "efectivo", HOY)
    lineas = fondos.libro(b, 2026)
    assert [(x["n"], x["naturaleza"], x["fecha"], x["importe"], x["nif"], x["factura"]) for x in lineas] == [
        (1, "Provisión de fondos", "2026-03-02", 600, "B00000018", n), (2, "Suplido", "2026-03-10", 200, "00000023T", n),
        (3, "Suplido", "2026-04-02", 30, "00000023T", "Sin factura 1/2026"), (4, "Provisión de fondos", "2026-05-02", 100, "A00000018", "Sin factura 2/2026"),
        (5, "Provisión de fondos", "2026-06-01", -100, "A00000018", "Sin factura 2/2026")]
    f = fondos.fichero(b, 2026, tmp_path)
    import openpyxl

    filas = list(openpyxl.load_workbook(f).active.values)
    assert len(filas) == 6 and filas[1][1:6] == ("Provisión de fondos", filas[1][2], 600, OBRAS["nombre"], "B00000018") and filas[2][4] == "Notaría Inventada"
    assert fondos.fichero(b, 2024, tmp_path) is None and [x["importe"] for x in fondos.libro(b, 2025)] == [90]


# ------------------------------------------------------------ el banco
def test_el_banco_los_reconoce(b):
    """El que nombra al cliente o a quien cobró, aunque tarde unos días; el que no nombra a nadie, si no puede ser otro. Dos iguales, no."""
    p, s = provision(b, "2026-10-05", 600), suplido(b, "2026-10-10", "250,50")
    uno, otro = suplido(b, "2026-10-20", 40, COLEGIO), suplido(b, "2026-10-21", 40)
    extracto(b, ("05/10/2026", "TRANSF OBRAS INVENTADAS DEL NORTE", "600,00"), ("16/10/2026", "NOTARIA INVENTADA MADRID", "-250,50"), ("20/10/2026", "TASA 1", "-40,00"),
             ("21/10/2026", "TASA 2", "-40,00"), ("22/10/2026", "TRANSF PEDRO INVENTADO", "600,00"))
    m = movimientos(b)
    assert [m[t].get("fondo") for t in ("TRANSF OBRAS INVENTADAS DEL NORTE", "NOTARIA INVENTADA MADRID", "TASA 1", "TASA 2", "TRANSF PEDRO INVENTADO")] == [p, s, None, None, None]
    assert m["TRANSF OBRAS INVENTADAS DEL NORTE"]["estado"] == "entrada" and m["NOTARIA INVENTADA MADRID"]["estado"] == "no_lleva" and m["TASA 1"]["estado"] == "mirar"
    Banco(b).no_lleva(m["TASA 1"]["id"], "suplido")  # lo dice una persona: el de ese día, y con él queda claro el otro
    m = movimientos(b)
    assert (m["TASA 1"]["fondo"], m["TASA 2"].get("fondo")) == (uno, otro) and not fondos.sin_apuntar(b)


def test_deshacer_lo_que_reconocio_el_programa(b):
    suplido(b, "2026-10-10", 50)
    extracto(b, ("10/10/2026", "NOTARIA INVENTADA", "-50,00"))
    m = movimientos(b)["NOTARIA INVENTADA"]
    Banco(b).deshacer(m["id"])
    assert movimientos(b)["NOTARIA INVENTADA"]["estado"] == "mirar"


def test_lo_del_banco_que_no_esta_apuntado_se_pide_y_no_se_aprende(b):
    """«Suplido» dicho en el banco no vale para los parecidos: el siguiente puede ser de otro cliente o un gasto propio. Falta decir de quién es."""
    extracto(b, ("10/10/2026", "REGISTRO MERCANTIL MADRID", "-18,30"), ("20/10/2026", "REGISTRO MERCANTIL MADRID", "-9,00"), ("21/10/2026", "TRANSF ANA", "300,00"))
    v = Banco(b).ver()["movimientos"]
    a, c, d = (next(m["id"] for m in v if m["importe"] == n) for n in (-18.3, -9, 300))
    Banco(b).no_lleva(a, "suplido")
    Banco(b).entrada(d, "provision")
    assert {m["id"]: m["estado"] for m in Banco(b).ver()["movimientos"]} == {a: "no_lleva", c: "mirar", d: "entrada"}
    assert sorted((x["movimiento"], x["clase"], x["importe"]) for x in fondos.sin_apuntar(b)) == sorted([(a, "suplido", 18.3), (d, "provision", 300)])
    avisos = [t for _, t in preparar(b, 2026, 4)["avisos"]]
    assert any("2 movimientos del banco son provisiones o suplidos que no están apuntados" in t for t in avisos)
    suplido(b, "2026-09-05", "18,30")  # lo ha dicho una persona: aunque sea de hace un mes, es ese
    provision(b, "2026-10-21", 300)
    assert not fondos.sin_apuntar(b)


def test_una_factura_o_un_cobro_mandan_sobre_el_que_no_nombra_a_nadie(b):
    """Una entrada de 121 € el día de una provisión de 121: nombra a quien debe una factura de 121, y es su cobro."""
    emitir(b, 100, COLEGIO, date(2026, 10, 1))
    provision(b, "2026-10-05", 121)
    extracto(b, ("05/10/2026", "TRANSF COLEGIO IMAGINARIO", "121,00"))
    m = movimientos(b)["TRANSF COLEGIO IMAGINARIO"]
    assert m["cobra"] == {"F2026-00001": 121} and "fondo" not in m


# ------------------------------------------------------------ la contabilidad
def saldos(b, año=2026):
    r = partidas.llevar(b, año)
    assert all(round(sum(x["debe"] - x["haber"] for x in a["apuntes"]), 2) == 0 for a in r["asientos"])
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    sale = {}
    for a in r["asientos"]:
        if a["orden"] != 10:
            for x in a["apuntes"]:
                sale[x["cuenta"][:3]] = round(sale.get(x["cuenta"][:3], 0) + x["debe"] - x["haber"], 2)
    return sale


def test_la_contabilidad(b):
    """La provisión se debe al cliente (438) y lo pagado por él lo debe el cliente (440), hasta la factura: 1.210 − 150 + 286,90 − 600 = 746,90 € en la 430, que
    se cobran. Ni la 438 ni la 440 se quedan con nada, y ni un euro va a gastos ni a ventas."""
    provision(b, "2026-10-05", 600)
    suplido(b, "2026-10-10", "250,50")
    suplido(b, "2026-10-20", "36,40", medio="efectivo")
    extracto(b, ("05/10/2026", "TRANSF OBRAS INVENTADAS DEL NORTE", "600,00"), ("10/10/2026", "NOTARIA INVENTADA", "-250,50"))
    antes = saldos(b)
    assert (antes["438"], antes["440"], antes["572"], antes["570"]) == (-600, 286.9, 349.5, -36.4)
    n = emitir(b, retencion=15, fondos="todos")["numserie"]
    s = saldos(b)
    assert (s["438"], s["440"], s["430"], s["473"], s["129"]) == (0, 0, 746.9, 150, -1000)  # la 129: el resultado, solo lo facturado
    cobros.apuntar(b, n, "2026-11-02", None, "efectivo", HOY)
    s = saldos(b)
    assert s["430"] == 0 and s["570"] == 710.5


def test_lo_que_venia_del_año_anterior_abre_la_contabilidad(b):
    """Una provisión de 2025 que se gasta en 2026 está en la apertura; lo que se cerró en 2025, no."""
    provision(b, "2025-11-05", 600)
    suplido(b, "2025-12-10", 100)
    fondos.cerrar(b, suplido(b, "2025-12-11", 30), "2025-12-20", "banco", HOY)
    abre_con = {x["cuenta"][:3]: (x["debe"], x["haber"]) for x in partidas.llevar(b, 2026)["asientos"][0]["apuntes"]}
    assert abre_con["438"] == (0, 600) and abre_con["440"] == (100, 0)
    emitir(b, fondos="todos")
    s = saldos(b)
    assert (s["438"], s["440"], s["430"]) == (0, 0, 710)


def test_devolver_y_cobrar_sin_factura(b):
    """Lo que se devuelve de una provisión y el suplido que se cobra con un recibo cierran sus cuentas."""
    p, s = provision(b, "2026-10-05", 600), suplido(b, "2026-10-10", 50)
    fondos.cerrar(b, p, "2026-10-20", "banco", HOY)
    fondos.cerrar(b, s, "2026-10-21", "efectivo", HOY)
    extracto(b, ("05/10/2026", "TRANSF OBRAS INVENTADAS DEL NORTE", "600,00"), ("10/10/2026", "NOTARIA INVENTADA", "-50,00"), ("20/10/2026", "TRANSF A OBRAS INVENTADAS DEL NORTE", "-600,00"))
    assert [m.get("fondo") for m in Banco(b).ver()["movimientos"]] == [p, s, p]
    assert {k: v for k, v in saldos(b).items() if v} == {"572": -50, "570": 50}


# ------------------------------------------------------------ criterio de caja y lo que no se cobra
def en_caja(b, **caja):
    """El año 2026 en criterio de caja, con lo escrito en «Cobros y pagos»: {número de la factura: texto}."""
    guardar(b, 2026, 1, b.hoja(2026)["version"], {"datos": {"criterio_caja": "si"}, "ingresos": [], "otros": [], "tratos": {}, "caja": {f"emitida:{n}": t for n, t in caja.items()}})


def test_en_caja_una_factura_en_parte_sin_iva_se_cobra_entera(b):
    """1.000 € al 21 % y 500 exentos: 1.710 €. Con la mitad cobrada en el 2T, la mitad del IVA; antes, los 855 € se comparaban solo con lo que lleva IVA (1.210) y
    salía el 71 %."""
    n = Emision(b).emitir({"tipo": "F1", "cliente": OBRAS, "lineas": [{"concepto": "Asesoría", "precio": 1000, "tipo": 21}, {"concepto": "Clases", "precio": 500, "tipo": 0, "causa": "E1"}]},
                          date(2026, 4, 1))["numserie"]
    en_caja(b, **{n: "10/05/2026: 855; 10/08/2026"})
    m = preparar(b, 2026, 4)["modelos"]
    assert [(m[q][0].get("07", 0), m[q][0].get("09", 0)) for q in range(4)] == [(0, 0), (500, 105), (500, 105), (0, 0)]


def test_en_caja_la_provision_paga_primero_los_suplidos(b):
    """1.210 € de factura, 200 de suplido y 500 de provisión: el día de la factura la provisión paga el suplido y 300 € de precio; quedan 910 €, todos de precio,
    que se cobran a medias. El IVA: 210 × 300/1.210 = 52,07 en el 2T, y la mitad de lo demás en cada uno de los otros dos."""
    suplido(b, "2026-04-01", 200)
    provision(b, "2026-04-01", 500)
    n = emitir(b, hoy=date(2026, 4, 2), fondos="todos")["numserie"]
    en_caja(b, **{n: "10/07/2026: 455; 10/10/2026"})
    m = preparar(b, 2026, 4)["modelos"]
    assert [m[q][0].get("07", 0) for q in range(4)] == [0, 247.93, 376.04, 376.03] and round(sum(m[q][0].get("09", 0) for q in range(4)), 2) == 210


def test_el_iva_que_se_recupera_no_es_el_que_ya_pago_la_provision(b):
    """La provisión pagó 300 € de los 1.210; de lo que no se cobra se recupera el IVA de los otros 910: 210 × 910/1.210 = 157,93."""
    suplido(b, "2026-01-02", 200)
    provision(b, "2026-01-02", 500)
    n = emitir(b, hoy=date(2026, 1, 15), fondos="todos")["numserie"]
    assert impagos.ver(b, HOY)[n]["iva"] == 157.93
    r = impagos.recuperar(b, n, reclamada=True, libre=True, hoy=HOY)
    assert r["total"] == -157.93


# ------------------------------------------------------------ presupuestos, las que se repiten, copias y carpetas juntas
def test_presupuesto_y_las_que_se_repiten(b):
    pr, lineas = Presupuestos(b), [{"concepto": "Igualas", "precio": 100, "tipo": 21}]
    s = suplido(b, "2026-10-01", 50)
    n = pr.crear({"tipo": "F1", "cliente": OBRAS, "lineas": lineas, "fondos": [s]}, None, HOY)
    assert pr.todos(HOY)[0]["total"] == 121 and "fondos" not in pr.todos(HOY)[0]["datos"]  # un presupuesto no los lleva: se dicen al facturarlo
    pr.poner_recurrente("Iguala", {"tipo": "F1", "cliente": OBRAS, "lineas": lineas, "fondos": "todos"}, "mensual", "2026-09-01", "", True, True, None)
    assert [(x["periodo"], x.get("a_pagar")) for x in pr.por_emitir(HOY)] == [("2026-09", 171), ("2026-10", None), ("2026-11", None)]  # en la primera
    assert pr.facturar(n, "", HOY, con_fondos=True)["a_pagar"] == 171
    assert [x.get("a_pagar") for x in pr.por_emitir(HOY)] == [None] * 3 and not quedan(b)


def test_volver_a_una_copia_no_los_toca_y_juntar_los_lleva(b, tmp_path):
    s = suplido(b, "2026-10-01", 50)
    copia = copias.hacer(b, "prueba")
    provision(b, "2026-10-02", 70, COLEGIO)
    emitir(b, fondos=[s])
    copias.volver(b, copia.name if hasattr(copia, "name") else copia)
    assert len(fondos.todo(b)) == 2 and quedan(b) == {fondos.todo(b)[1]["id"]: 70}  # el suplido sigue en su factura, que no se borra
    otra = abre(tmp_path / "otra")
    suplido(otra, "2026-09-01", 20, COLEGIO)
    juntar.juntar(tmp_path / "junta", [b.carpeta, otra.carpeta])
    junta = Bandeja(tmp_path / "junta")
    assert [(x["fecha"], x["importe"], x["queda"]) for x in fondos.todo(junta)] == [("2026-09-01", 20, 20), ("2026-10-01", 50, 0), ("2026-10-02", 70, 70)]


# ------------------------------------------------------------ avisos y pantallas
def test_avisos_del_trimestre(b):
    suplido(b, "2026-07-01", 80, COLEGIO, tercero="Imprenta Inventada", nif_tercero="B00000018")
    suplido(b, "2026-10-01", 50, nif_tercero="")
    d = {"emisor": "Imprenta Inventada", "nif_emisor": "B00000018", "numero_factura": "77", "fecha": "2026-07-02", "iva": [{"tipo": 21, "base": 66.12, "cuota": 13.88}], "recargo": 0,
         "retencion": 0, "total": 80}
    b.guardar("a", "imprenta.pdf", "", {"leido": d, "visto": True, "coste": 0})
    b.decidir("a", "aprobada", d)
    t3, t4 = ([x for x in preparar(b, 2026, t)["avisos"] if "suplido" in x[1] or "por clientes" in x[1]] for t in (3, 4))
    assert [g for g, _ in t3] == ["revisa"] and "está también entre tus gastos, con la factura 77" in t3[0][1]
    assert len(t4) == 1 and "le falta el NIF de quien cobró (Notaría Inventada)" in t4[0][1]
    viejos = fondos.avisos(b, 2026, 1, [], True, date(2026, 12, 1))
    assert len(viejos) == 1 and "Has pagado 80,00 € por clientes hace más de tres meses y no está" in viejos[0][1] and not fondos.avisos(b, 2026, 1, [], False, date(2026, 12, 1))


def test_la_pantalla(b, pantalla, monkeypatch):
    apunte = {"clase": "suplido", "fecha": "2026-10-01", "importe": "50,00", "nombre": OBRAS["nombre"], "nif": OBRAS["nif"], "concepto": "Escritura", **NOTARIO, "medio": "banco"}
    c, r = pantalla.pedir("POST", "/api/emitir/fondo", {"fondo": apunte})
    (x,) = r["fondos"]["filas"]
    assert c == 200 and (x["dicho"], x["queda"]) == ("Escritura, a Notaría Inventada", 50) and [y["nif"] for y in r["clientes"]] == [OBRAS["nif"]]
    c, r = pantalla.pedir("POST", "/api/emitir/fondo", {"id": x["id"], "fondo": apunte | {"importe": "60"}})
    assert c == 200 and r["fondos"]["filas"][0]["queda"] == 60
    c, r = pantalla.pedir("POST", "/api/emitir/nueva", {"factura": {"tipo": "F1", "cliente": OBRAS, "lineas": [{"concepto": "Honorarios", "precio": "100", "tipo": "21"}], "retencion": "15",
                                                           "fondos": [x["id"]]}})
    assert c == 200 and r["facturas"][0]["a_pagar"] == 166 and r["fondos"]["filas"][0]["facturas"] == [r["hecha"]]
    assert r["clientes"] == [{"nombre": OBRAS["nombre"], "direccion": OBRAS["direccion"], "nif": OBRAS["nif"], "pais": "ES", "recargo": False, "retencion": 15, "iva": "21"}]
    for ruta, cuerpo, dice in (("fondo-quitar", {"id": x["id"]}, r["hecha"]), ("fondo-cerrar", {"id": x["id"], "fecha": "2026-10-02", "medio": "banco"}, "ya no queda nada"),
                               ("fondo-quitar", {"id": "x"}, "ya no está apuntado")):
        c, r = pantalla.pedir("POST", "/api/emitir/" + ruta, cuerpo)
        assert c == 409 and dice in r["error"], ruta
    assert pantalla.pedir("POST", "/api/emitir/fondo", {"fondo": "x"})[0] == 400


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node")
def test_la_pantalla_suma_lo_que_se_paga_como_el_servidor(b, tmp_path):
    """`conFondos` de la página, tal cual, con node: lo que enseña antes de emitir tiene que ser lo que sale en la factura."""
    from facturas import emitir as E

    web = Path(E.__file__).parent / "web"
    comun, pagina = (web / "comun.js").read_text(encoding="utf-8"), (web / "emitir.js").read_text(encoding="utf-8")
    casos, dichos = [], []
    for i, (base, retencion, suyos) in enumerate([(1000, 15, [("p", 600), ("s", 250.5), ("s", 36.4)]), (100, 0, [("p", 600)]), (100, 0, [("p", 60.33), ("p", 60.67)]), (100, 7, [("s", 0.01)]),
                                                 (33.33, 15, [("s", 10.1), ("p", 40), ("p", 40)])]):
        cliente = OBRAS | {"nif": ("B00000018", "A00000018", "00000023T", "00000001R", "00000002W")[i], "nombre": f"Cliente número {i}"}
        for k, n in suyos:
            (suplido if k == "s" else provision)(b, "2026-10-01", str(n).replace(".", ","), cliente)
        f = emitir(b, base, cliente, **({"retencion": retencion} if retencion else {}), fondos="todos")
        casos.append({"debe": round(f["total"] - (f.get("retencion") or {}).get("importe", 0), 2), "van": [{"clase": "suplido" if k == "s" else "provision", "queda": n} for k, n in suyos]})
        dichos.append([*fondos.sumas(f), f["a_pagar"]])
    guion = tmp_path / "suma.js"
    guion.write_text(re.search(r"^function redondo\(.*?^}\n", comun, re.M | re.S)[0] + re.search(r"^const centimos = .*$", comun, re.M)[0] + "\n"
                     + re.search(r"^function conFondos\(.*?^}\n", pagina, re.M | re.S)[0] + """
let van = [];
const rectifica = null, $ = () => ({ hidden: false }), marcados = () => van;
console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0, 'utf8')).map(c => { van = c.van; const x = conFondos(c.debe); return [x.suplidos, x.provision, x.pagar]; })));
""", encoding="utf-8")
    assert json.loads(subprocess.run(["node", str(guion)], input=json.dumps(casos), capture_output=True, text=True, check=True).stdout) == dichos
