import io
import json
import re
import shutil
import subprocess
from pathlib import Path

import openpyxl
import pytest

from facturas.banco import Banco, clave, emparejar, es_impuesto
from facturas.bandeja import Bandeja
from facturas.ejemplo import crear as ejemplo
from facturas.extracto import NoSeEntiende, leer
from test_pantalla import b, dos, pedir  # noqa: F401 (fixtures)
from test_pantalla import BUENA, meter
from tests.ventanas import ventanas

PAN, AGUA = "B00000018", "B00000026"


def f(i, fecha="2026-02-01", total=100, nif=PAN, nombre="Panadería Inventada SL", numero=""):
    return {"id": i, "fecha": fecha, "nif": nif, "nombre": nombre, "numero": numero or i, "total": total}


def m(i, fecha="2026-02-05", importe=-100, texto="RECIBO PANADERIA INVENTADA", decision=None):
    return {"id": i, "fecha": fecha, "texto": texto, "importe": importe, "decision": decision}


def estado(movs, facs, aparte=()):
    sale, falta = emparejar(movs, facs, aparte)
    return {i: (s["estado"], list(s.get("facturas") or s.get("opciones") or [])) for i, s in sale.items()}, falta


@pytest.mark.parametrize("texto", ["RECIBO PANADERIA INVENTADA", "PANADERIA INVEN", "ADEUDO ES12001B00000018", "B00000018001 | X", "FRA. F-20260012 GRACIAS"])
def test_pasa_solo_si_el_banco_dice_de_quien_es(texto):
    assert estado([m(1, texto=texto)], [f("a", numero="F-2026/0012")]) == ({1: ("factura", ["a"])}, {"a": 0})


@pytest.mark.parametrize("texto", ["TRANSFERENCIA", "PANADERIA OTRA", "PAN", ""])
def test_el_importe_solo_no_basta(texto):
    assert estado([m(1, texto=texto)], [f("a")])[0] == {1: ("mirar", [["a"]])}


def test_de_no_dice_quien_es():
    """«Almacén de Cuento» se reconocía por «ALMACEN DE», y el cargo de otro almacén por el mismo importe pasaba solo con su factura."""
    from facturas.banco import nombrado, palabras

    for nombre, dice, es in (("Almacén de Cuento SL", "RECIBO ALMACEN DE PINTURAS", False), ("Almacén de Cuento SL", "RECIBO ALMACEN DE CUEN", True), ("Almacén de Cuento SL", "ALMACEN CUENTO", True),
                             ("La Huerta SL", "COMPRA LA HUERTA", True), ("La Huerta SL", "BAR HUERTA", False), ("Casa de la Cerveza", "CASA DE LA CERVE", True), ("Bar y Copas SL", "BAR COPAS", True)):
        assert nombrado(nombre, palabras(dice)) == es, (nombre, dice)
    assert estado([m(1, texto="RECIBO ALMACEN DE PINTURAS")], [f("a", nombre="Almacén de Cuento SL")])[0] == {1: ("mirar", [["a"]])}


def test_no_se_propone_la_de_otro_proveedor():
    assert estado([m(1)], [f("a", total=90), f("b", nif=AGUA, nombre="Bebidas de Mentira SL")])[0] == {1: ("mirar", [])}
    # y las que son varias suyas, también con una entrada por mirar delante
    assert estado([m(2, importe=7, texto="PANADERIA INVENTADA"), m(1)], [f("a", total=90), f("c", total=10)])[0] == {2: ("cobro", []), 1: ("mirar", [["a", "c"]])}


def test_cuota_igual_cada_mes():
    facs = [f("ene", "2026-01-31"), f("feb", "2026-02-28"), f("mar", "2026-03-31")]
    movs = [m(3, "2026-04-02"), m(2, "2026-03-02"), m(1, "2026-02-02")]
    assert estado(movs, facs)[0] == {1: ("factura", ["ene"]), 2: ("factura", ["feb"]), 3: ("factura", ["mar"])}
    assert estado(movs, [facs[0], facs[2]])[0][2] == ("mirar", [])  # falta la de febrero: no se coge otra


def test_varias_en_un_cargo_y_abonos():
    facs = [f("a", total=60), f("b", total=52.5), f("c", total=-12.5), f("d", total=33)]
    assert estado([m(1)], facs)[0] == {1: ("mirar", [["a", "b", "c"]])}
    assert estado([m(1, importe=12.5)], facs)[0] == {1: ("factura", ["c"])}
    assert estado([m(1, importe=700)], facs)[0] == {1: ("cobro", [])}  # un ingreso no es un cargo: es una entrada por mirar


def test_entradas_de_dinero():
    def clase(*movs):
        sale, _ = emparejar(list(movs), [f("a")])
        return [(s["estado"], s.get("clase") or s.get("propuesta")) for s in sale.values()]
    assert clase(m(1, importe=50, texto="ON 00000-000 0000"), m(2, importe=50, texto="ABONO COMERCIA GLOBAL PAYMENTS"),
                 m(3, importe=9, texto="DEVOLUCION HACIENDA DEVOLUCIONES TRIBUTARIA"), m(4, importe=500, texto="TRASPASO PROPIO")) == [
        ("entrada", "venta"), ("entrada", "venta"), ("entrada", "hacienda"), ("entrada", "propio")]
    # la caja ingresada y lo que devuelve un proveedor se proponen; lo decidido se aprende
    assert clase(m(1, importe=900, texto="INGRESO"), m(2, importe=12, texto="PANADERIA INVENTADA DEVOL")) == [("cobro", "venta"), ("cobro", "devolucion")]
    assert clase(m(1, importe=3000, texto="CODERE GIRONA", decision={"entrada": "cliente"}), m(2, importe=2500, texto="CODERE GIRONA")) == [
        ("entrada", "cliente"), ("entrada", "cliente")]
    assert clase(m(1, importe=50, texto="ON 31658-818", decision={"mirar": True}))[0][0] == "cobro"


def test_aprende_de_lo_decidido():
    raro = "COMPRA TARJ. 1234 OBRADOR MARI"
    facs = [f("a"), f("b", "2026-03-01", 80)]
    movs = [m(1, texto=raro, decision={"facturas": {"a": 100}}), m(2, "2026-03-04", -80, "COMPRA TARJ. 9876 OBRADOR MARI")]
    assert estado(movs, facs)[0][2] == ("factura", ["b"])
    cuota = [m(1, texto="TGSS AUTONOMOS ENERO", decision={"no_lleva": True}), m(2, texto="TGSS AUTONOMOS FEBRERO", importe=-7)]
    assert estado(cuota, [])[0][2] == ("no_lleva", [])
    assert estado([*cuota, m(3, texto="TGSS AUTONOMOS", decision={"lleva": True})], [])[0][2] == ("mirar", [])
    hacienda = [m(i, texto="IMPUESTOS AEAT", decision={"no_lleva": True, "gasto": g}) for i, g in ((1, ""), (2, "impuestos"), (4, "G26"))]
    assert emparejar([hacienda[1], m(3, texto="IMPUESTOS AEAT")], [])[0][3]["gasto"] == "impuestos"
    assert estado([*hacienda[:2], m(3, texto="IMPUESTOS AEAT")], [])[0][3] == ("mirar", [])
    assert emparejar([hacienda[2], m(3, texto="IMPUESTOS AEAT")], [])[0][3]["propuesta"] == "impuestos"  # lo que se paga a Hacienda no pasa solo a gasto
    generico = [m(1, texto="TRANSFERENCIA 123", decision={"no_lleva": True}), m(2, texto="TRANSFERENCIA 456")]
    assert clave("TRANSFERENCIA 123") == "" and estado(generico, [])[0][2] == ("mirar", [])


def test_rechazada_aparte_y_factura_apartada():
    assert estado([m(1, decision={"rechazadas": ["a"]})], [f("a")])[0] == {1: ("mirar", [])}
    assert estado([m(1)], [f("a")], {"a"})[0] == {1: ("mirar", [])}
    assert estado([m(1, decision={"facturas": {"ya no está": 100}})], [f("a")])[0] == {1: ("factura", ["a"])}


CSV = "Cuenta;ES00 1111 2222 00 3333334444\n\nFecha;Fecha valor;Movimiento;Más datos;Importe;Saldo\n05/02/2026;06/02/2026;RECIBO;PANADERIA;-1.100,50;1\n05/02/26;;X;X;+20;2\nTotal;;;;3;\n"


def test_leer_csv_y_excel():
    (c,) = leer(CSV.encode("cp1252"))
    assert c == {"cuenta": "111122223333334444", "saltadas": 1, "sin_hacer": 0, "otras": {}, "movimientos": [{"fecha": "2026-02-05", "texto": "RECIBO | PANADERIA", "importe": -1100.5, "saldo": 1},
                                                                             {"fecha": "2026-02-05", "texto": "X", "importe": 20, "saldo": 2}]}
    from datetime import datetime
    w, sale = openpyxl.Workbook(), io.BytesIO()
    for fila in (["F. Operación", "Concepto", "Cargo", "Abono"], [datetime(2026, 2, 5), "a", 12.5, None], ["06/02/2026", "b", None, "1.000,00"], ["06/02/2026", "c", -3, ""]):
        w.active.append(fila)
    w.save(sale)
    assert [(x["fecha"], x["importe"]) for x in leer(sale.getvalue())[0]["movimientos"]] == [("2026-02-05", -12.5), ("2026-02-06", 1000), ("2026-02-06", -3)]


def norma43(total=10050):
    return "\n".join(["11" + "1111" + "2222" + "3333334444" + "260201" + "260228" + "2" + f"{0:014}" + "978" + "3" + "NEGOCIO",
                      "22" + "    " + "2222" + "260205" + "260206" + "02" + "017" + "1" + f"{10050:014}" + "0" * 10 + "0" * 28,
                      "2301" + "RECIBO PANADERIA".ljust(38) + "B00000018001".ljust(38),
                      "22" + "    " + "2222" + "260206" + "260206" + "02" + "017" + "2" + f"{700:014}" + "0" * 10 + "0" * 28,
                      "33" + "1111" + "2222" + "3333334444" + f"{1:05}{total:014}{1:05}{700:014}" + "1" + f"{9350:014}" + "978", "88" + "9" * 18 + "000005"]).encode()


def test_norma43():
    (c,) = leer(norma43())
    assert c["cuenta"] == "111122223333334444"
    assert c["movimientos"] == [{"fecha": "2026-02-05", "texto": "RECIBO PANADERIA B00000018001", "importe": -100.5, "saldo": -100.5},
                                {"fecha": "2026-02-06", "texto": "Ingreso", "importe": 7, "saldo": -93.5}]  # sin registro 23: su concepto común
    assert clave("Ingreso 000123") == "" == clave("Varios") and clave("Recibo domiciliado IBERINVENTADA") == "IBERINVENTADA"  # no se aprende de lo que pone el programa
    with pytest.raises(NoSeEntiende, match="incompleto"):
        leer(norma43(10051))


@pytest.mark.parametrize("crudo", [b"", b"hola", b"%PDF-1.4", b"<html><table>", b"PK\x03\x04roto", b"\xd0\xcf\x11\xe0roto", b"Fecha;Concepto;Importe\n", b"11111122223333334444\n22xx"])
def test_lo_que_no_es_un_extracto(crudo):
    with pytest.raises(NoSeEntiende):
        leer(crudo)


def test_extractos_que_se_pisan(tmp_path):
    x = Banco(Bandeja(tmp_path))
    cab, uno, otro = "Fecha;Concepto;Importe\n", "05/02/2026;CAFE;-2\n", "05/02/2026;TE;-2\n"
    assert x.meter("a.csv", (cab + uno + uno).encode())["nuevos"] == 2
    assert x.meter("b.csv", (cab + otro + uno + uno + uno).encode()) == {"nuevos": 2, "repetidos": 2, "saltadas": 0}
    assert sorted(q["texto"] for q in x._todo()[0]) == ["CAFE", "CAFE", "CAFE", "TE"]
    assert x.meter("c.csv", (cab + uno + otro).encode())["nuevos"] == 0
    # al quitar el primero, lo que el segundo también traía no se va con él (se iba, y el segundo se quedaba con dos de sus cuatro)
    x.quitar(min(e["id"] for e in x._todo()[3]))
    assert sorted(q["texto"] for q in x._todo()[0]) == ["CAFE", "CAFE", "CAFE", "TE"] and len(x._todo()[3]) == 1
    x.quitar(x._todo()[3][0]["id"])
    assert x._todo()[0] == []


def test_pantalla_del_banco(b, pedir):  # noqa: F811
    uno = meter(b, "uno")
    total = f"{BUENA['total']:.2f}".replace(".", ",")
    dia = "/".join(reversed(BUENA["fecha"].split("-")))
    assert pedir("GET", "/banco")[0] == 200 and pedir("GET", "/api/banco")[1]["extractos"] == []
    assert pedir("POST", "/api/banco/extracto", {"no": "es"})[0] == 409
    x = Banco(b)
    x.meter("e.csv", f"Fecha;Concepto;Importe\n{dia};ALGO RARO;-{total}\n{dia};OTRA COSA;-5\n".encode())
    v = pedir("GET", "/api/banco")[1]
    raro = next(q for q in v["movimientos"] if q["texto"] == "ALGO RARO")
    cinco = next(q["id"] for q in v["movimientos"] if q["texto"] == "OTRA COSA")
    assert raro["opciones"] == [[uno]] and v["sin_pago"] == [uno]
    assert pedir("POST", "/api/banco/unir", {"id": cinco, "facturas": [uno]})[0] == 409
    v = pedir("POST", "/api/banco/unir", {"id": cinco, "facturas": [uno], "con_diferencia": True})[1]
    assert v["facturas"][uno]["falta"] == round(BUENA["total"] - 5, 2) and v["sin_pago"] == [uno]  # un pago a cuenta
    assert pedir("POST", "/api/banco/deshacer", {"id": cinco})[1]["facturas"][uno]["falta"] == BUENA["total"]
    assert pedir("POST", "/api/banco/unir", {"id": raro["id"], "facturas": [uno]})[1]["sin_pago"] == []
    año, mes = int(BUENA["fecha"][:4]), int(BUENA["fecha"][5:7])
    assert "sin explicar (1, " in json.dumps(pedir("GET", f"/api/trimestre/{año}/{(mes + 2) // 3}")[1]["avisos"])
    t = f"/api/trimestre/{año}/{(mes + 2) // 3}"
    gastos = lambda v: next(c["importe"] for c in v["modelos"][1]["casillas"] if c["casilla"] == "02")  # noqa: E731
    antes = gastos(pedir("GET", t)[1])
    for gasto, suma, aviso in (("nomina", 0, "Escribe el bruto"), ("prestamo", 0, "Solo son gasto los intereses"), ("", 0, ""), ("G24", 5, "")):
        assert pedir("POST", "/api/banco/no_lleva", {"id": cinco, "gasto": gasto})[0] == 200
        v = pedir("GET", t)[1]
        assert aviso in json.dumps(v["avisos"], ensure_ascii=False) and len(v["del_banco"]) == (suma > 0) and "sin explicar" not in json.dumps(v["avisos"])
        assert round(gastos(v) - antes, 2) == suma, gasto
    otro = {"fecha": BUENA["fecha"], "concepto": "G24", "nombre": "", "importe": "5"}
    v = pedir("POST", "/api/trimestre/guardar", {"año": año, "t": (mes + 2) // 3, "version": 0, "ingresos": [], "otros": [otro], "tratos": {}, "datos": {}})[1]
    assert "no cuente dos veces" in json.dumps(v["avisos"])
    pedir("POST", "/api/banco/deshacer", {"id": raro["id"]})
    for que in (uno, "proveedor:" + BUENA["nif_emisor"].replace("-", "")):
        assert pedir("POST", "/api/banco/aparte", {"que": que, "si": True})[1]["sin_pago"] == []
        assert pedir("POST", "/api/banco/aparte", {"que": que, "si": False})[1]["sin_pago"] == [uno]
    for ruta, roto in (("unir", {"id": 999, "facturas": [uno]}), ("unir", {"id": cinco, "facturas": ["x"]}), ("deshacer", {"id": 999}), ("aparte", {"que": "x", "si": True}),
                       ("no_lleva", {"id": "x", "gasto": ""}), ("no_lleva", {"id": cinco, "gasto": "G04"}), ("quitar", {"id": 999}), ("rechazar", {"id": 999, "facturas": []})):
        assert pedir("POST", "/api/banco/" + ruta, roto)[0] == 400, ruta
    assert pedir("POST", "/api/banco/no_lleva", {"id": cinco, "gasto": ""}, **{"X-Facturas": ""})[0] == 403


def apuntado(t, numero, base, cuota=0, nombre="", fecha=""):
    return {"t": t, "numero": numero, "nombre": nombre, "fecha": fecha or f"2026-{3 * t - 1:02d}-10", "base": base, "cuota": cuota}


def test_entradas_frente_a_ingresos():
    from facturas.cuentas import _entradas
    e = [{"fecha": "2026-01-02", "importe": 500, "clase": "venta"}, {"fecha": "2026-03-30", "importe": 700, "clase": "venta"},
         {"fecha": "2026-02-10", "importe": 5000, "clase": "propio"}, {"fecha": "2026-02-11", "importe": 80, "clase": ""}]
    ingresos = [apuntado(1, "Z", 1000, 100)]
    a = _entradas(e, 2026, 1, ingresos)
    assert [g for g, _ in a] == ["antes", "ojo"] and "1.200,00 €" in a[0][1] and "1.100,00 €" in a[0][1]
    assert [g for g, _ in _entradas(e, 2026, 1, [apuntado(1, "Z", 1100, 110)])] == ["ojo"]
    assert _entradas(e[1:], 2026, 1, ingresos) == []  # el extracto no cubre el trimestre entero: no se compara
    # lo cubre, aunque lo último que haya entrado sea del 20 de marzo: se ve por los pagos
    corto = [e[0], e[1] | {"fecha": "2026-03-20"}]
    assert not _entradas(corto, 2026, 1, ingresos) and "1.200,00 €" in _entradas(corto, 2026, 1, ingresos, [{"fecha": "2026-03-31"}])[0][1]


def test_el_cobro_de_una_factura_de_otro_trimestre_no_es_un_ingreso_que_falte():
    """Cobrar en octubre una factura de septiembre hacía saltar «Si falta algún ingreso, apúntalo», y quien hiciera caso la declaraba dos veces."""
    from facturas.cuentas import _entradas

    ventas = [{"fecha": "2026-10-02", "importe": 1000, "clase": "venta", "texto": "ABONO TPV"}, {"fecha": "2026-12-30", "importe": 2000, "clase": "venta", "texto": "ABONO TPV"}]
    cuarto = apuntado(4, "Z", 2500, 500)

    def avisos(cobro, *otros, antes=()):
        return [g for g, _ in _entradas([*ventas, {"fecha": "2026-10-20", "importe": 242, "clase": "cliente"} | cobro], 2026, 4, [cuarto, *otros], antes=antes)]
    # la emitida aquí: ya se sabe cuál cobra; si además entra algo más de lo suyo, sí
    suya = apuntado(3, "F2026-00001", 200, 42) | {"emitida": True}
    assert avisos({"texto": "TRF", "cobra": {"F2026-00001": 242}}, suya) == [] and avisos({"texto": "TRF"}, suya) == ["antes"]
    assert avisos({"texto": "TRF", "importe": 642, "cobra": {"F2026-00001": 242}}, suya) == ["antes"]
    # la escrita a mano, por su número o por el cliente; también la del año anterior, y con dos tipos de IVA
    mia = [apuntado(2, "2026-F001", 100, 21, "Eventos Ficticios SL"), apuntado(2, "2026-F001", 110, 11, "Eventos Ficticios SL")]
    for texto in ("TRANSF FRA 2026-F001", "TRANSFERENCIA DE EVENTOS FICTICIOS SL"):
        assert avisos({"texto": texto}, *mia) == [] == avisos({"texto": texto}, antes=mia)
    assert avisos({"texto": "TRANSFERENCIA DE OTRO"}, *mia) == ["antes"]
    # una cuota igual cada mes: la de este trimestre es de este trimestre
    de_ahora = apuntado(4, "2026-F009", 200, 42, "Eventos Ficticios SL")
    assert avisos({"texto": "TRF EVENTOS FICTICIOS", "importe": 242}, *mia, de_ahora) == []  # 3.242 entran y 3.242 hay apuntados
    # la que el programa no sabe reconocer la dice una persona, y no se aprende: la siguiente puede ser de este
    assert avisos({"clase": "cliente_antes", "texto": "TRF"}) == []
    sale, _ = emparejar([m(1, importe=50, texto="TRF CLIENTE INVENTADO", decision={"entrada": "cliente_antes"}), m(2, importe=60, texto="TRF CLIENTE INVENTADO")], [])
    assert [s["estado"] for s in sale.values()] == ["entrada", "cobro"]


def test_escrito_a_mano_y_en_el_banco():
    """Dos seguros distintos, uno a mano y otro en el banco, daban un aviso rojo que no había forma de quitar."""
    from facturas.cuentas import _del_banco

    def avisos(a_mano, del_banco, concepto="G20"):
        lineas = [[{"concepto": concepto, "gasto": n, "fecha": f"2026-{mes}-10"} for mes, n in l] for l in (a_mano, del_banco)]
        return [g for g, _ in _del_banco([], *lineas)]
    assert avisos([("10", 75)], [("11", 412.36)]) == ["ojo"] == avisos([("10", 75)], [("11", 75), ("12", 75)])
    assert avisos([("10", 75)], [("10", 75), ("11", 412.36)]) == ["antes"]  # el mismo, el mismo mes
    assert avisos([("12", 30)], [("10", 10), ("11", 10), ("12", 10)], "G24") == ["antes"]  # lo de todo el trimestre en una línea
    assert avisos([("12", 960)], [("10", 320.15), ("11", 320.15), ("12", 320.15)], "G45") == ["antes"]  # la cuota de autónomo es una sola
    assert avisos([("10", 320)], [("11", 320.15), ("12", 320.15)], "G45") == ["ojo"]  # la de octubre a mano, porque el extracto empieza en noviembre


# --- Recibos devueltos, facturas nombradas y lo que se deshace ---

LUZ = {"nif": "B00000042", "nombre": "Eléctrica Imaginaria S.A."}


def test_un_recibo_devuelto_no_paga_la_factura():
    """La luz se cobra, se devuelve y se vuelve a cobrar: el primer recibo se quedaba con la factura y el segundo, solo, con la de dos meses antes."""
    facs = [f("sep", "2026-09-15", 363, numero="L26-09", **LUZ), f("oct", "2026-10-15", 363, numero="L26-10", **LUZ), f("nov", "2026-11-15", 363, numero="L26-11", **LUZ)]
    movs = [m(0, "2026-10-01", -20, "COMPRA"), m(1, "2026-10-16", -363, "RECIBO ELECTRICA IMAGINARIA S.A. L26-10"), m(2, "2026-11-16", -363, "RECIBO ELECTRICA IMAGINARIA S.A. L26-11"),
            m(3, "2026-11-18", 363, "DEVOLUCION RECIBO ELECTRICA IMAGINARIA S.A."), m(4, "2026-11-25", -363, "RECIBO ELECTRICA IMAGINARIA S.A. L26-11")]
    sale, falta = emparejar(movs, facs)
    assert [(sale[i]["estado"], sale[i].get("gasto") or sale[i].get("clase") or list(sale[i].get("facturas", ()))) for i in (1, 2, 3, 4)] == [
        ("factura", ["oct"]), ("no_lleva", "devuelto"), ("entrada", "devolucion"), ("factura", ["nov"])]
    assert (sale[2]["con"], sale[3]["con"]) == (3, 2) and falta == {"sep": 363, "oct": 0, "nov": 0}
    # sin la devolución en el extracto, el segundo cargo nombra una factura que ya está pagada: ni se casa con otra ni se propone
    sale, _ = emparejar([x for x in movs if x["id"] != 3], facs)
    assert (sale[4]["estado"], sale[4]["opciones"], sale[4]["nombra"], sale[4]["porque"]) == ("mirar", [], ["nov"], "pagada")
    # la nombra y paga también otra: las dos juntas, y no otras que sumen lo mismo
    dos = [f("a", "2026-10-15", 60, numero="L26-10", **LUZ), f("b", "2026-11-15", 40, numero="L26-11", **LUZ), f("c", "2026-11-16", 30, **LUZ), f("d", "2026-11-17", 70, **LUZ)]
    assert emparejar([m(1, "2026-11-20", -100, "ELECTRICA IMAGINARIA FRA L26-11")], dos)[0][1]["opciones"] == [["a", "b"]]
    # lo que ha dicho una persona manda: si el primero paga la factura, la devolución se queda por mirar
    sale, _ = emparejar([movs[2] | {"decision": {"facturas": {"nov": 363}}}, movs[3]], facs)
    assert (sale[2]["estado"], sale[3]["estado"], sale[3]["propuesta"]) == ("factura", "cobro", "devolucion")
    # si la devolución no dice de quién era, el único recibo de ese importe; no una compra
    for texto, es in (("RECIBO ELECTRICA IMAGINARIA S.A. L26-11", True), ("COMPRA TARJ SUPERMERCADO", False)):
        assert ("con" in emparejar([m(1, "2026-11-16", -363, texto), m(2, "2026-11-18", 363, "DEVOLUCION RECIBO")], facs)[0][2]) is es
    # el abono de otra compra por lo mismo no es la devolución de un recibo
    sale, _ = emparejar([m(1, "2026-11-16", -363, "RECIBO ELECTRICA IMAGINARIA S.A."), m(2, "2026-11-18", 363, "ABONO ELECTRICA IMAGINARIA S.A.")], facs[2:])
    assert sale[1]["estado"] == "factura" and "con" not in sale[2]


def test_por_que_no_se_propone_la_factura_que_nombra_el_banco():
    """Al deshacer su emparejamiento decía «es de otro importe», con el mismo importe a la vista."""
    nov = f("nov", "2026-11-15", 363, numero="L26-11", **LUZ)

    def que(decision=None, importe=-363, fecha="2026-11-25", aparte=()):
        s = emparejar([m(1, fecha, importe, "RECIBO ELECTRICA IMAGINARIA S.A. L26-11", decision)], [nov], aparte)[0][1]
        return s["opciones"] if s["estado"] == "mirar" and s["opciones"] else s.get("porque")
    assert (que({"mirar": True, "rechazadas": ["nov"]}), que(aparte=("nov",)), que(importe=-100)) == ("descartada", "aparte", "importe")
    # la que nombra se propone aunque se pague tarde; no pasa sola
    assert que(fecha="2027-09-01") == [["nov"]]


def test_las_de_antes_del_extracto_no_se_casan_con_un_cargo_de_despues():
    """El alquiler de enero proponía la factura de septiembre, anterior al primer extracto: con las siguientes ya pagadas, es que se pagó antes de que empiece."""
    facs = [f(f"{n:02d}", f"2026-{n:02d}-01") for n in (9, 10, 11)]
    movs = [m(n, f"2026-{n:02d}-02") for n in (10, 11)]
    assert estado([*movs, m(12, "2026-11-20")], facs)[0][12] == ("mirar", [])
    assert estado([m(10, "2026-10-02"), m(11, "2026-10-20")], facs[:2])[0] == {10: ("factura", ["10"]), 11: ("mirar", [])}
    # cada cuenta, desde que empieza la suya: que haya otra con extractos de enero no dice nada de esta
    suyos = [x | {"cuenta": "A"} for x in (*movs, m(12, "2026-11-20"))] + [m(1, "2026-01-05", -7, "OTRA COSA") | {"cuenta": "B"}]
    assert estado(suyos, facs)[0][12] == ("mirar", [])
    # la que se paga con los extractos ya empezados, sin ninguna más nueva pagada antes, sigue casando sola
    assert estado([m(1, "2026-09-20", -5, "OTRA COSA"), m(10, "2026-10-05")], [f("ago", "2026-08-31")])[0][10] == ("factura", ["ago"])


def test_lo_aprendido_no_esconde_a_un_proveedor():
    """La luz de casa, marcada una vez como que no es un gasto, daba por resuelto el recibo del bar: nadie echaba en falta su factura ni su IVA."""
    casa, bar = m(1, "2027-01-12", -61.2, "RECIBO ELECTRICA IMAGINARIA S.A. CONTRATO 5501", {"no_lleva": True, "gasto": ""}), m(2, "2027-01-12", -402.33, "RECIBO ELECTRICA IMAGINARIA S.A. CONTRATO 7702")
    sale, _ = emparejar([casa, bar], [f("a", "2026-12-15", 363, **LUZ)])
    assert (sale[2]["estado"], sale[2]["quien"], sale[2]["propuesta"], sale[2]["como_otro"]) == ("mirar", LUZ["nombre"], "", True)
    assert emparejar([casa, bar], [])[0][2] == {"estado": "no_lleva", "persona": False, "gasto": ""}  # sin facturas suyas aquí, como siempre
    # lo que sí es un gasto sigue pasando solo, aunque el banco tenga alguna factura; y que devolvieran un recibo no dice nada del siguiente
    sale, _ = emparejar([m(1, texto="COMISION BANCO INVENTADO", decision={"no_lleva": True, "gasto": "G24"}), m(2, texto="COMISION BANCO INVENTADO")], [f("a", total=9, nombre="Banco Inventado SA")])
    assert sale[2]["gasto"] == "G24"
    assert emparejar([m(1, texto="RECIBO GIMNASIO", decision={"no_lleva": True, "gasto": "devuelto"}), m(2, texto="RECIBO GIMNASIO")], [])[0][2]["estado"] == "mirar"
    # en Norma 43 las palabras llegan partidas, y en Excel no: es lo mismo
    assert clave("COMPRA CASH DIN VENT") == clave("CASH DINVENT MADRID".replace(" MADRID", ""))


@pytest.mark.parametrize("texto, que", [
    ("IMPUESTOS AEAT MODELO 303 NRC 3032026A", "impuestos"), ("PAGO MOD.130", "impuestos"), ("TGSS. COTIZACION 005 R.E.AUTONOMOS", "G45"), ("RECIBO TGSS REGIMEN GENERAL", "seguros"),
    ("NOMINA OCTUBRE LUIS", "nomina"), ("COMISION MANTENIMIENTO", "G24"), ("RECIBO AYUNTAMIENTO IBI 2026", "G26"), ("TASA MODELO 790", "G26"), ("TRASPASO A CTA 22", "traspaso"), ("COMPRA CAFE", ""),
    ("RECIBO IMPUESTO SOBRE VEHICULOS 2026", "G26"), ("IMPUESTOS MUNICIPALES", "G26"), ("COMPRA PARKING MUNICIPAL", ""), ("RECIBO RENTING VEHICULOS", ""), ("PAGO IMPUESTOS 303", "impuestos"),
    ("MULTA AYUNTAMIENTO DE GIRONA", "multa"), ("AYTO SANCIONES TRAFICO", "multa")])
def test_lo_que_parece_un_cargo_se_propone(texto, que):
    s = emparejar([m(1, texto=texto)], [])[0][1]
    assert s["estado"] == "mirar" and s.get("propuesta", "") == que


def test_un_impuesto_nunca_se_aprende_como_gasto():
    """«IMPUESTOS» y la opción «Tasas e impuestos del negocio»: el IVA, el 130 y las retenciones pasaban a gastos del 130, los cuatro de una vez."""
    movs = [m(1, texto="IMPUESTOS AEAT MODELO 303", decision={"no_lleva": True, "gasto": "G26"}), m(2, texto="IMPUESTOS AEAT MODELO 130"), m(3, texto="IMPUESTOS AEAT TASA")]
    sale, _ = emparejar(movs, [f("a")])
    assert sale[1]["gasto"] == "G26"  # lo que dijo una persona sigue valiendo, y el trimestre lo avisa
    assert (sale[2]["estado"], sale[2]["propuesta"], sale[2]["opciones"]) == ("mirar", "impuestos", [])  # ni la factura de otro por lo mismo
    movs[0]["decision"]["gasto"] = "impuestos"
    assert emparejar(movs, [])[0][2]["gasto"] == "impuestos"
    # el modelo lo dice de varias maneras; una tasa no es uno de esos
    assert [es_impuesto(x) for x in ("IMPUESTOS AEAT MODELO 303", "PAGO MOD.130", "AEAT-111 3T", "IMPUESTOS 115", "TASA MODELO 790", "AEAT NRC 3032026A")] == ["303", "130", "111", "115", "", ""]


def test_un_traspaso_entre_dos_cuentas_se_anula():
    def cuenta(x, cual):
        return x | {"cuenta": cual}
    sale_, entra = cuenta(m(1, "2026-10-02", -3000, "TRANSFERENCIA PROPIA"), "A"), cuenta(m(2, "2026-10-05", 3000, "TRASPASO PROPIO DESDE A"), "B")
    s, _ = emparejar([sale_, entra], [])
    assert (s[1]["estado"], s[1]["gasto"], s[1]["con"], s[2]["clase"], s[2]["con"]) == ("no_lleva", "traspaso", 2, "propio", 1)
    # lo mismo si ya se había dicho que no era un gasto; no, si nadie dice que es un traspaso, si pasan más días, si es la misma cuenta o si se ha dicho otra cosa
    assert emparejar([sale_ | {"decision": {"no_lleva": True, "gasto": ""}}, entra], [])[0][1]["gasto"] == "traspaso"
    for a, b in ((sale_, entra | {"texto": "TRANSFERENCIA DE UN CLIENTE"}), (sale_, entra | {"fecha": "2026-10-09"}), (sale_, entra | {"cuenta": "A"}),
                 (sale_ | {"decision": {"no_lleva": True, "gasto": "personal"}}, entra), (sale_ | {"decision": {"mirar": True}}, entra)):
        assert "con" not in emparejar([a, b], [])[0][1], (a, b)
    # ni el recibo de un proveedor que coincide con el dinero que uno pone de lo suyo, ni lo que paga un cliente a la otra cuenta
    assert "con" not in emparejar([sale_ | {"texto": "RECIBO PANADERIA INVENTADA"}, entra], [f("a", total=9)])[0][1]
    # ni lo que ya se sabe que es otra cosa, por el banco o por otro igual: el abono del datáfono por lo mismo no contaba como venta
    s, _ = emparejar([sale_ | {"texto": "TRASPASO A LA OTRA"}, entra | {"texto": "ABONO TPV COMERCIO 1"}], [])
    assert "con" not in s[1] and s[2]["clase"] == "venta"
    s, _ = emparejar([sale_ | {"texto": "NOMINA DE LUIS"}, entra], [])
    assert (s[1]["estado"], s[1]["propuesta"]) == ("mirar", "nomina") and "con" not in s[2]
    otra = cuenta(m(3, "2026-08-02", -90, "CUOTA GIMNASIO", {"no_lleva": True, "gasto": "personal"}), "A")
    assert "con" not in emparejar([sale_ | {"texto": "CUOTA GIMNASIO"}, entra, otra], [])[0][1]
    # pero lo que dice una persona de ese mismo movimiento manda
    assert emparejar([sale_ | {"texto": "NOMINA DE LUIS", "decision": {"no_lleva": True, "gasto": "traspaso"}}, entra], [])[0][1]["con"] == 2
    suya = {"id": "F2026-00001", "fecha": "2026-10-01", "nif": "", "nombre": "Obras Inventadas SL", "falta": 3000, "marcas": []}
    s, _ = emparejar([sale_ | {"texto": "TRASPASO A LA OTRA"}, entra | {"texto": "TRF DE OBRAS INVENTADAS SL"}], [], emitidas=[suya])
    assert "con" not in s[1] and s[2]["cobra"] == {"F2026-00001": 3000}


def test_deshacer_lo_deja_por_mirar(tmp_path):
    """«Deshacer» decía «Vuelve a estar por mirar» y el cargo se casaba al momento con otra factura por lo mismo: había que deshacer dos veces."""
    ejemplo(tmp_path)
    x = Banco(Bandeja(tmp_path))
    una, otra = (g["id"] for g in sorted(({"id": i, **g} for i, g in _facturas(x, "ES2", 2).items()), key=lambda g: g["fecha"]))
    x.meter("e.csv", "Fecha;Concepto;Importe\n15/03/2026;RECIBO REFORMAS DE MENTIRA;-100,00\n".encode())
    hay = lambda: x.ver()["movimientos"][0]  # noqa: E731
    i = hay()["id"]
    assert list(hay()["facturas"]) == [otra]
    x.deshacer(i)
    assert hay()["estado"] == "mirar" and hay()["opciones"] == [[una]]  # la que queda se propone, y lo dice una persona
    x.unir(i, [una])
    x.deshacer(i)
    assert hay()["estado"] == "mirar" and not hay()["persona"]


def test_un_pago_de_menos_se_reparte(tmp_path):
    """Dos facturas y un cargo que no llega: las dos quedaban pagadas enteras, y lo que se debía desaparecía."""
    ejemplo(tmp_path)
    x = Banco(Bandeja(tmp_path))
    una, otra = (g["id"] for g in sorted(({"id": i, **g} for i, g in _facturas(x, "ES2", 2).items()), key=lambda g: g["fecha"]))
    x.meter("e.csv", "Fecha;Concepto;Importe\n20/03/2026;VARIOS;-150,00\n01/03/2026;ABONO TPV;500,00\n".encode())
    i, falta = x.ver()["movimientos"][0]["id"], lambda: [x.ver()["facturas"][k]["falta"] for k in (una, otra)]
    assert x.unir(i, [otra, una]) is False and falta() == [100, 100]
    assert x.unir(i, [otra, una], con_diferencia=True) and falta() == [0, 50]  # primero la más antigua
    assert otra in x.ver()["sin_pago"] and una not in x.ver()["sin_pago"]
    assert x.unir(i, [otra, una], con_diferencia=True, enteras=True) and falta() == [0, 0]  # un descuento
    x.no_lleva(i, "")
    x.meter("f.csv", "Fecha;Concepto;Importe\n21/03/2026;A CUENTA;-99,98\n".encode())
    j = next(k["id"] for k in x.ver()["movimientos"] if k["texto"] == "A CUENTA")
    assert x.unir(j, [una], con_diferencia=True) and falta() == [.02, 100] and x.unir(j, [una], con_diferencia=True, enteras=True) and falta() == [0, 100]


def _facturas(x, serie, cuantas):
    """Dos facturas iguales de un proveedor inventado, aprobadas en esa carpeta."""
    d = {"emisor": "Reformas de Mentira SL", "nif_emisor": "B00000059", "iva": [{"base": 82.64, "tipo": 21, "cuota": 17.36}], "recargo": 0, "retencion": 0, "total": 100.0}
    for n in range(cuantas):
        meter(x.b, f"{serie}{n}", d | {"numero_factura": f"{serie}-00{n}", "fecha": f"2026-03-0{n + 1}"})
        x.b.decidir(next(k["id"] for k in x.b.todas() if k["fichero"].startswith(f"{serie}{n}")), "aprobada", d | {"numero_factura": f"{serie}-00{n}", "fecha": f"2026-03-0{n + 1}"})
    return {k["id"]: k["datos"] for k in x.b.todas() if k["datos"]["emisor"] == d["emisor"]}


def test_el_mismo_mes_con_la_fecha_valor_no_entra_dos_veces(tmp_path):
    """El banco que unas veces da la fecha de la operación y otras la fecha valor: siete de los diecinueve movimientos del mes entraban otra vez, con su gasto."""
    x, cab = Banco(Bandeja(tmp_path)), "Cuenta;ES00 1111 2222 00 3333334444\nFecha;Concepto;Importe;Saldo\n"
    assert x.meter("a.csv", (cab + "01/10/2026;ALQUILER;-100;900\n15/10/2026;COMISION;-10;890\n16/10/2026;RECIBO LUZ;-50;840\n30/10/2026;TGSS;-40;800\n").encode())["nuevos"] == 4
    valor = cab + "01/10/2026;ALQUILER;-100;900\n16/10/2026;COMISION;-10;890\n17/10/2026;RECIBO LUZ;-50;840\n02/11/2026;TGSS;-40;800\n03/11/2026;COMISION;-10;790\n"
    assert x.meter("b.csv", valor.encode()) == {"nuevos": 1, "repetidos": 4, "saltadas": 0} and not x.huecos()
    # un recibo que se devuelve y se vuelve a cobrar deja el mismo saldo, y son dos movimientos: también si el segundo llega en el extracto siguiente
    y = Banco(Bandeja(tmp_path / "otra"))
    y.meter("a.csv", (cab + "14/11/2026;ABONO TPV;300;1000\n16/11/2026;RECIBO LUZ;-50;950\n").encode())
    assert y.meter("b.csv", (cab + "18/11/2026;DEVOLUCION RECIBO LUZ;50;1000\n19/11/2026;RECIBO LUZ;-50;950\n").encode())["nuevos"] == 2
    assert y.meter("c.csv", (cab + "17/11/2026;RECIBO LUZ;-50;950\n18/11/2026;DEVOLUCION RECIBO LUZ;50;1000\n20/11/2026;RECIBO LUZ;-50;950\n21/11/2026;CAFE;-1;949\n").encode())["nuevos"] == 1


def test_la_fecha_valor_en_un_fichero_sin_saldos(tmp_path):
    """Sin el saldo no se ve que son el mismo, pero uno de esos días que ya estaba tendría que salir en el fichero: si no sale, y hay otro igual a dos días, es él."""
    x, cab = Banco(Bandeja(tmp_path)), "Cuenta;ES00 1111 2222 00 3333334444\nFecha;Concepto;Importe\n"
    assert x.meter("a.csv", (cab + "01/10/2026;ALQUILER;-100\n15/10/2026;COMISION;-10\n16/10/2026;RECIBO LUZ;-50\n30/10/2026;TGSS;-40\n").encode())["nuevos"] == 4
    assert x.meter("b.csv", (cab + "01/10/2026;ALQUILER;-100\n16/10/2026;COMISION;-10\n19/10/2026;RECIBO LUZ;-50\n30/10/2026;TGSS;-40\n").encode()) == {"nuevos": 0, "repetidos": 4, "saltadas": 0}
    # si los dos salen en el fichero, son dos; y lo que ya estaba y no es de sus días no dice nada
    assert x.meter("c.csv", (cab + "15/10/2026;COMISION;-10\n16/10/2026;COMISION;-10\n16/10/2026;RECIBO LUZ;-50\n17/10/2026;CAFE;-1\n").encode())["nuevos"] == 2
    assert x.meter("d.csv", (cab + "31/10/2026;TGSS;-40\n05/11/2026;CAFE;-1\n").encode())["nuevos"] == 2


def test_la_fecha_valor_de_lo_que_entro_sin_saldos(tmp_path):
    """El saldo del fichero sigue al del primer extracto, pero lo suyo ya estaba, de otro que no lo traía: se daba por lo que venía a continuación, y entraba otra vez."""
    x, cab = Banco(Bandeja(tmp_path)), "Cuenta;ES00 1111 2222 00 3333334444\nFecha;Concepto;Importe{}\n"
    x.meter("a.csv", (cab.format(";Saldo") + "01/10/2026;ALQUILER;-100;900\n15/10/2026;COMISION;-10;890\n").encode())
    x.meter("b.csv", (cab.format("") + "16/10/2026;RECIBO LUZ;-50\n20/10/2026;AGUA;-7\n25/10/2026;GAS;-9\n30/10/2026;TGSS;-40\n").encode())
    valor = "19/10/2026;RECIBO LUZ;-50;840\n21/10/2026;AGUA;-7;833\n26/10/2026;GAS;-9;824\n02/11/2026;TGSS;-40;784\n"  # el primero y el último, también, aunque caigan fuera
    assert x.meter("c.csv", (cab.format(";Saldo") + valor).encode()) == {"nuevos": 0, "repetidos": 4, "saltadas": 0} and x.saldo() == (784, "2026-10-30")
    # el mes siguiente, con lo mismo a los tres días, es otro
    assert x.meter("d.csv", (cab.format(";Saldo") + "02/11/2026;TGSS;-40;744\n03/11/2026;CAFE;-1;743\n").encode())["nuevos"] == 2


def test_muchos_dias_que_faltan_tambien_se_dicen(tmp_path):
    """Con un hueco en cada mes, a la sexta vez el aviso se callaba: se tomaban por un saldo mal leído."""
    x, saldo = Banco(Bandeja(tmp_path)), 1000
    for mes in range(1, 9):
        x.meter(f"{mes}.csv", f"Cuenta;ES00 1111 2222 00 3333334444\nFecha;Concepto;Importe;Saldo\n05/0{mes}/2026;UNO;-10;{saldo - 10}\n06/0{mes}/2026;DOS;-5;{saldo - 15}\n".encode())
        saldo -= 40  # en medio salieron otros 25 €
    assert [h["importe"] for h in x.huecos()] == [-25] * 7


def test_un_solo_saldo_al_dia(tmp_path):
    """El banco que pone en todas las filas el saldo con que acaba el día: ni faltan movimientos ni el año empezó con otra cosa."""
    x, cab = Banco(Bandeja(tmp_path)), "Cuenta;ES00 1111 2222 00 3333334444\nFecha;Concepto;Importe;Saldo\n"
    x.meter("a.csv", (cab + "02/01/2026;UNO;-50;850\n02/01/2026;DOS;-100;850\n03/01/2026;TRES;-10;840\n").encode())
    assert x.huecos() == [] and x.antes_de(2026) == {"111122223333334444": 1000} and x.saldo() == (840, "2026-01-03")
    x.meter("b.csv", (cab + "10/01/2026;CUATRO;-5;805\n10/01/2026;CINCO;-5;805\n").encode())
    assert x.huecos() == [{"cuenta": "111122223333334444", "desde": "2026-01-03", "hasta": "2026-01-10", "importe": -25}]
    # el que da el de cada movimiento, aunque solo haya uno cada día, no es de esos: lo de ese día que vino después, en otro sin saldos, no estaba en el suyo
    z = Banco(Bandeja(tmp_path / "otro"))
    z.meter("a.csv", (cab + "02/01/2026;UNO;-50;850\n03/01/2026;DOS;-100;750\n").encode())
    z.meter("b.csv", b"Cuenta;ES00 1111 2222 00 3333334444\nFecha;Concepto;Importe\n03/01/2026;TRES;-5\n04/01/2026;CUATRO;-6\n")
    z.meter("c.csv", (cab + "05/01/2026;CINCO;-9;730\n").encode())
    assert z.huecos() == [] and z.antes_de(2026) == {"111122223333334444": 900}
    # y el que pone en todas el de hoy no dice nada: tampoco con pocos movimientos
    y = Banco(Bandeja(tmp_path / "hoy"))
    y.meter("a.csv", (cab + "02/01/2026;UNO;-50;850\n03/01/2026;DOS;-100;850\n04/01/2026;TRES;-10;850\n").encode())
    assert y.huecos() == [] and y.saldo() == (850, "2026-01-04")


def test_un_extracto_de_antes_que_se_leyo_mal_se_dice(tmp_path):
    """Lo que entró cuando no se miraban los saldos sigue ahí, y con tantos saltos el aviso de los días que faltan se callaba."""
    x = Banco(Bandeja(tmp_path))
    x.meter("bien.csv", "Fecha;Concepto;Importe;Saldo\n01/10/2026;ALQUILER;-100;900\n15/10/2026;COMISION;-10;890\n".encode())
    x.meter("mal.csv", ("Fecha;Concepto;Importe;Saldo\n" + "".join(f"{d:02d}/11/2026;PAGO {d};-{d};{890 - d * (d + 1) // 2}\n" for d in range(1, 12))).encode())
    assert {e["fichero"]: (e["saldo"], e["mal"]) for e in x.ver()["extractos"]} == {"bien.csv": (890, ""), "mal.csv": (824, "")}
    with x.b._db() as db:
        db.execute("UPDATE movimientos SET importe = -importe WHERE texto LIKE 'PAGO%'")
    assert {e["fichero"]: e["mal"] for e in x.ver()["extractos"]} == {"bien.csv": "", "mal.csv": "signo"}
    from facturas.resumen import ver as resumen

    assert any("1 extracto del banco que se leyó mal, con pagos como si fueran cobros" in c["dicho"] for c in resumen(x.b)["pendiente"])
    # el que alguien filtró antes de añadirlo no se leyó mal: le faltan movimientos
    with x.b._db() as db:
        db.execute("UPDATE movimientos SET importe = -importe, saldo = saldo - 7 * id * id WHERE texto LIKE 'PAGO%'")
    assert {e["fichero"]: e["mal"] for e in x.ver()["extractos"]} == {"bien.csv": "", "mal.csv": "faltan"}



# --- Los pagos a Hacienda ---

@pytest.fixture(scope="module")
def con_bar(tmp_path_factory):
    """La carpeta del bar de los casos, sin tocar: cada prueba se lleva una copia."""
    import sys

    from medicion.casos import CASOS, _modulo

    if str(CASOS) not in sys.path:
        sys.path.insert(0, str(CASOS))
    molde = tmp_path_factory.mktemp("bar") / "c"
    _modulo("bar").crear(molde)

    def dar(donde):
        import shutil

        shutil.copytree(molde, donde / "c", copy_function=shutil.copyfile)
        return Bandeja(donde / "c")
    return dar


HACIENDA = ("Fecha;Concepto;Importe\n20/10/2026;IMPUESTOS AEAT MODELO 303 NRC 1;-267,00\n20/10/2026;IMPUESTOS AEAT MODELO 130 NRC 2;-1.653,62\n20/10/2026;IMPUESTOS AEAT NRC 3;-345,00\n"
            "21/12/2026;IMPUESTOS AEAT MODELO 115 NRC 4;-570,00\n22/12/2026;IMPUESTOS AEAT MODELO 303 NRC 5;-99,99\n").encode()


def test_los_pagos_a_hacienda_se_reconocen(con_bar, tmp_path):
    """Al céntimo, lo que sale en las declaraciones del trimestre; el que se pagó tarde, si el banco dice el modelo. Y nunca van a gasto."""
    from datetime import date

    from facturas.banco import NoEsGasto
    from facturas.cuentas import preparar, presentar
    from facturas.para_decidir import ver as decidir
    from facturas.resumen import ver as resumen

    b = con_bar(tmp_path)
    x = Banco(b)
    gastos = lambda: preparar(b, 2026, 4)["modelos"][-1][1]["02"]  # noqa: E731
    antes = gastos()
    x.meter("octubre.csv", HACIENDA)
    por = {q["texto"][-1]: q for q in x.ver()["movimientos"]}
    assert {k: (q["propuesta"], (q.get("impuesto") or {}).get("que")) for k, q in por.items()} == {
        "1": ("impuestos", "303 del 3T de 2026"), "2": ("impuestos", "130 del 3T de 2026"), "3": ("impuestos", "111 del 3T de 2026"), "4": ("impuestos", "115 del 3T de 2026"), "5": ("impuestos", None)}
    assert not any(q["impuesto"]["presentado"] for q in por.values() if "impuesto" in q)
    # lo mismo en «Para decidir», y el trimestre vencido dice que se ve pagado
    hoy = date(2027, 1, 12)
    cosas = decidir(b, hoy)["cosas"]
    cosa = next(c for c in cosas if "NRC 1" in c["titulo"])
    assert "Es el pago del 303 del 3T de 2026" in cosa["propone"]["texto"] and cosa["acciones"] == [{"accion": "no_lleva", "texto": "Sí, es eso", "datos": {"gasto": "impuestos"}}]
    assert cosa["enlace"] == f"/banco#mov-{por['1']['id']}"
    assert "En el banco se ve pagado lo del 3T de 2026 (303, 130, 115 y 111)." in next(c["titulo"] for c in cosas if c.get("vencido"))
    assert [v.get("pagado", "") for v in resumen(b, hoy)["vencidos"] if v.get("entero")] == ["", "", "lo del 3T de 2026 (303, 130, 115 y 111)"]
    # decir que es una tasa no vale, ni con el modelo escrito ni si es lo que sale en el 111
    for k, dicho in (("1", "303 del 3T de 2026"), ("3", "111 del 3T de 2026"), ("5", "modelo 303")):
        with pytest.raises(NoEsGasto, match=dicho):
            x.no_lleva(por[k]["id"], "G26")
    x.no_lleva(por["1"]["id"], "impuestos")
    por = {q["texto"][-1]: q for q in x.ver()["movimientos"]}
    assert {k: q.get("gasto") for k, q in por.items()} == dict.fromkeys("1245", "impuestos") | {"3": None} and gastos() == antes  # los otros que dicen lo mismo, como ese
    assert por["1"]["impuesto"] == {"que": "303 del 3T de 2026", "año": 2026, "t": 3, "clave": "303 3T", "presentado": False}
    presentar(b, 2026, 3)
    assert next(q for q in x.ver()["movimientos"] if q["id"] == por["1"]["id"])["impuesto"]["presentado"] is True


def test_los_pagos_a_hacienda_en_la_contabilidad(con_bar, tmp_path):
    """Dicho en «Banco» que son impuestos, el que se pagó fuera de plazo y la renta seguían en la 555, con el aviso de que no eran de ninguna declaración."""
    from facturas.partidas import llevar

    b = con_bar(tmp_path)
    x = Banco(b)
    x.meter("octubre.csv", HACIENDA + "23/12/2026;IMPUESTOS AEAT MODELO 100 NRC 6;-1.200,00\n".encode())
    x.no_lleva(next(q["id"] for q in x.ver()["movimientos"] if q["texto"].endswith("1")), "impuestos")
    r = llevar(b, 2026)
    pagos = {a["concepto"].split("NRC ")[1].rstrip(")"): next(y["cuenta"] for y in a["apuntes"] if y["debe"]) for a in r["asientos"] if "NRC" in a["concepto"]}
    assert pagos == {"1": "4750", "2": "550", "3": "4751", "4": "4751", "5": "555", "6": "550"}
    assert any("Un pago de impuestos del banco está en la 555 porque no es el importe de ninguna declaración" in a for a in r["avisos"])


def test_dos_pagos_iguales_y_tarde_son_de_dos_trimestres(con_bar, tmp_path):
    """El alquiler da el mismo 115 todos los trimestres: al decir de uno que es un impuesto, los dos eran del último."""
    x = Banco(con_bar(tmp_path))
    x.meter("e.csv", "Fecha;Concepto;Importe\n21/12/2026;AEAT MODELO 115 NRC 1;-570,00\n22/12/2026;AEAT MODELO 115 NRC 2;-570,00\n".encode())
    for n in ("1", "2"):
        x.no_lleva(next(q["id"] for q in x.ver()["movimientos"] if q["texto"].endswith(n)), "impuestos")
    assert {q["impuesto"]["que"] for q in x.ver()["movimientos"]} == {"115 del 3T de 2026", "115 del 2T de 2026"}


def test_lo_que_no_dice_que_modelo_es_se_puede_apuntar_y_se_avisa(con_bar, tmp_path):
    from facturas.cuentas import preparar

    b = con_bar(tmp_path)
    x = Banco(b)
    x.meter("e.csv", "Fecha;Concepto;Importe\n21/10/2026;IMPUESTOS AEAT NRC 9;-80,00\n".encode())
    x.no_lleva(x.ver()["movimientos"][0]["id"], "G26")
    p = preparar(b, 2026, 4)
    assert [g["gasto"] for g in p["gastos"] if g.get("banco")] == [80] and any(g == "ojo" and "un pago a Hacienda cuenta como gasto del negocio (80,00 €)" in a for g, a in p["avisos"])


def test_los_ingresos_que_falten_no_impiden_el_111_ni_el_115(con_bar, tmp_path):
    from datetime import date

    from facturas.resumen import ver as resumen

    b = con_bar(tmp_path)
    impiden = lambda: {tuple(p["modelos"]): p["antes"] for p in resumen(b, date(2027, 1, 12))["plazos"] if p.get("t") == 4}  # noqa: E731
    antes = impiden()
    Banco(b).meter("e.csv", "Fecha;Concepto;Importe\n02/10/2026;ABONO TPV;10.000,00\n30/12/2026;ABONO TPV;12.000,00\n".encode())
    ahora = impiden()
    assert ahora["111", "115"] == antes["111", "115"] and ahora["303", "130"] == antes["303", "130"] + 1


def test_a_cada_negocio_lo_suyo(con_bar, tmp_path):
    """La cuota de autónomo no se propone a una sociedad, como tampoco se ofrece en la lista."""
    from datetime import date

    b = con_bar(tmp_path)
    x = Banco(b)
    x.meter("e.csv", "Fecha;Concepto;Importe\n30/10/2026;RECIBO TGSS AUTONOMOS;-320,00\n".encode())
    assert x.ver()["movimientos"][0]["propuesta"] == "G45"
    h = b.hoja(date.today().year)
    b.guardar_hoja(date.today().year, h | {"datos": h["datos"] | {"forma": "sociedad"}})
    v = x.ver()
    assert "G45" in v["fuera"] and "propuesta" not in v["movimientos"][0]


def test_lo_que_ya_se_dijo_que_era_un_gasto_sigue_y_se_avisa(con_bar, tmp_path):
    """En una carpeta de antes, lo que decidió una persona no cambia: el trimestre lo dice, y lo arregla ella."""
    from facturas.cuentas import preparar

    b = con_bar(tmp_path)
    x = Banco(b)
    x.meter("octubre.csv", HACIENDA)
    i = next(q["id"] for q in x.ver()["movimientos"] if q["texto"].endswith("1"))
    x._decidir(i, {"no_lleva": True, "gasto": "G26"})
    p = preparar(b, 2026, 4)
    assert [g["gasto"] for g in p["gastos"] if g.get("banco")] == [267]  # solo ese: los otros tres no van detrás
    aviso, = [a for g, a in p["avisos"] if g == "antes" and "a Hacienda" in a]
    assert "un pago a Hacienda es un gasto del negocio (modelo 303; 267,00 €), y no lo es" in aviso


def test_en_la_pantalla_se_dice_por_que_no_es_un_gasto(b, pedir):  # noqa: F811
    Banco(b).meter("e.csv", HACIENDA)
    v = pedir("GET", "/api/banco")[1]
    i = next(q["id"] for q in v["movimientos"] if q["texto"].endswith("1"))
    assert [g for k, _, g in v["tipos"] if k in ("G26", "nomina", "impuestos")] == ["Es un gasto del negocio", "Su gasto se escribe en «Trimestre»", "No cuenta como gasto"]
    codigo, r = pedir("POST", "/api/banco/no_lleva", {"id": i, "gasto": "G26"})
    assert codigo == 409 and r["error"].startswith("Ese cargo es el pago de un impuesto (modelo 303), y no es un gasto del negocio. Elige «Impuestos que pagas a Hacienda")
    assert pedir("POST", "/api/banco/no_lleva", {"id": i, "gasto": "impuestos"})[0] == 200


# --- El guion de la página ---

def _del_guion(tmp_path, partes, lo_demas):
    """Lo que escribe `lo_demas` con esas funciones de banco.js."""
    import facturas

    js = (Path(facturas.__file__).parent / "web/banco.js").read_text(encoding="utf-8")
    guion = tmp_path / "banco.js"
    guion.write_text("".join(re.search(p, js, re.M | re.S)[0] for p in partes) + lo_demas, encoding="utf-8")
    return json.loads(subprocess.run(["node", str(guion)], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
def test_elegir_con_el_teclado(tmp_path):
    """La primera flecha apuntaba «Cuota de autónomo». Y abierta la lista, salir con Escape apuntaba la opción por la que se iba: Chrome avisa del cambio como si se hubiera elegido."""
    dice = _del_guion(tmp_path, [r"^function alElegir\(.*?^}\n"], """
const suelto = {}, CSS = { supports: () => true }, dice = [];
globalThis.addEventListener = (que, f) => { suelto[que] = f; };
globalThis.removeEventListener = que => { delete suelto[que]; };
const hacer = async teclas => {
  let hechos = 0;
  const oye = {}, s = { value: '?', abierta: false, matches: () => s.abierta, showPicker: () => { s.abierta = true; }, addEventListener: (q, f) => { oye[q] = f; }, removeEventListener: q => { delete oye[q]; } };
  alElegir(s, () => { hechos++; });
  let parado = false;
  oye.keydown({ key: 'ArrowDown', preventDefault: () => { parado = true; } });
  s.value = 'G47';
  s.abierta = false;
  s.onchange();
  for (const [q, e] of teclas) (oye[q] || suelto[q])?.(e);
  await new Promise(r => setTimeout(r, 350));
  return [parado, hechos, s.value];
};
(async () => console.log(JSON.stringify([await hacer([['keyup', { key: 'Escape' }]]), await hacer([['click', {}], ['keyup', { key: 'Enter' }]]), await hacer([])])))();
""")
    assert dice == [[True, 0, "?"], [True, 1, "G47"], [True, 1, "G47"]]


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
def test_buscar_un_importe_sin_el_punto_de_los_miles(tmp_path):
    dice = _del_guion(tmp_path, [r"^const llano = [^\n]*\n", r"^const lleva = [^\n]*\n"], """
const f = 'Panadería Inventada SL, DI/26/011, 04/11/2026 1.320,00';
console.log(JSON.stringify(['1320', '1320,00', '1.320', 'panaderia 1320', 'DI/26/011', '1330', 'bebidas 1320'].map(x => lleva(f, llano(x)))));
""")
    assert dice == [True, True, True, True, True, False, False]


# --- dos personas con el mismo movimiento delante (`a_la_vez`) ---

DE_MARZO = """Fecha;Concepto;Importe
05/03/2026;SEGURO DEL LOCAL;-240,00
06/03/2026;TRANSFERENCIA A X;-12,00
07/03/2026;INGRESO DE ALGUIEN;300,00
08/03/2026;RECIBO EJEMPLO SL F-0012;-1.100,00""".encode()


def test_lo_que_otro_ha_dicho_de_un_movimiento_no_se_pisa(b, dos):  # noqa: F811
    """Luis decía que un cargo era el seguro y Eva, con su pantalla de antes, que no era un gasto: el seguro dejaba de contar y Luis no se enteraba."""
    pide, _, registro = dos
    una = meter(b, "uno")
    Banco(b).meter("e.csv", DE_MARZO)
    ver = lambda quien: {x["texto"].split()[0]: x for x in pide[quien]("GET", "/api/banco")[1]["movimientos"]}  # noqa: E731
    mio = lambda quien, ruta, x, visto=None, **cuerpo: pide[quien]("POST", "/api/banco/" + ruta, {"id": x["id"], "visto": x.get("marca", "") if visto is None else visto, **cuerpo})  # noqa: E731
    era = ver("eva")
    seguro, transferencia, ingreso, recibo = (era[k] for k in ("SEGURO", "TRANSFERENCIA", "INGRESO", "RECIBO"))
    assert recibo["estado"] == "factura" and "marca" not in recibo  # emparejado solo: no lo ha decidido nadie
    codigo, r = mio("luis", "no_lleva", transferencia, gasto="G20")
    ahora = next(x for x in r["movimientos"] if x["id"] == transferencia["id"])
    assert codigo == 200 and ahora["marca"] and ahora["decidio"] == "luis"
    for ruta, cuerpo in (("no_lleva", {"gasto": "nomina"}), ("deshacer", {}), ("rechazar", {"facturas": [una]}), ("unir", {"facturas": [una], "con_diferencia": True})):
        codigo, x = mio("eva", ruta, transferencia, **cuerpo)
        assert codigo == 409 and x["error"].startswith("Luis dijo que es «Seguros» hoy a la") and x["cambiado"] == transferencia["id"], ruta
        assert next(y for y in x["movimientos"] if y["id"] == transferencia["id"]) == ahora, ruta  # y va cómo está ahora
    assert mio("eva", "no_lleva", transferencia, gasto="G20")[0] == 200 and ver("eva")["TRANSFERENCIA"]["decidio"] == "luis"  # lo mismo que ya hay no estorba
    assert mio("eva", "no_lleva", ahora, gasto="nomina")[0] == 200 and ver("luis")["TRANSFERENCIA"]["decidio"] == "eva"  # sabiéndolo, sí
    # una entrada, y deshacer solo lo que hizo uno
    codigo, r = mio("luis", "entrada", ingreso, clase="cliente")
    suya = next(x for x in r["movimientos"] if x["id"] == ingreso["id"])
    assert mio("eva", "entrada", suya, clase="venta")[0] == 200
    codigo, x = mio("luis", "deshacer", suya)
    assert codigo == 409 and x["error"].startswith("Eva dijo que es «")
    # lo que el banco empareja solo no es una decisión: no estorba. Pero si uno dice qué cargo paga la factura, el otro ya no puede decir que la paga el suyo
    assert mio("luis", "unir", recibo, facturas=[una])[0] == 200
    codigo, x = mio("eva", "unir", seguro, facturas=[una], con_diferencia=True)
    assert codigo == 409 and x["error"].startswith("Esas facturas ya no suman lo mismo") and next(y for y in x["movimientos"] if y["id"] == seguro["id"])["estado"] == seguro["estado"]
    assert mio("luis", "deshacer", ver("luis")["RECIBO"])[0] == 200
    assert mio("eva", "no_lleva", recibo, gasto="compra")[1]["error"].startswith("Luis lo dejó por mirar hoy a la")
    # sin mandar lo que se tenía delante, como siempre
    assert pide["eva"]("POST", "/api/banco/no_lleva", {"id": transferencia["id"], "gasto": "G20"})[0] == 200
    assert [(x["quien"], x["accion"]) for x in registro()] == [("persona:luis", "banco_no_lleva"), ("persona:eva", "banco_no_lleva"), ("persona:eva", "banco_no_lleva"), ("persona:luis", "banco_entrada"),
                                                              ("persona:eva", "banco_entrada"), ("persona:luis", "banco_unir"), ("persona:luis", "banco_deshacer"), ("persona:eva", "banco_no_lleva")]


def test_una_carpeta_de_antes_no_tiene_quien_decidio_cada_movimiento(b):  # noqa: F811
    """Las carpetas de la versión anterior no llevan esas columnas: al abrirlas se ponen, también si dos pantallas la abren a la vez, y lo decidido entonces sigue siendo de alguien."""
    import threading

    banco = Banco(b)
    banco.meter("e.csv", DE_MARZO)
    i = next(x["id"] for x in banco.ver()["movimientos"] if x["texto"].startswith("SEGURO"))
    banco.no_lleva(i, "G20")
    with b._db() as db:
        for c in ("decidido", "decidido_por"):
            db.execute(f"ALTER TABLE movimientos DROP COLUMN {c}")
    mal = []

    def abrir():
        try:
            Banco(b).ver()
        except Exception as e:  # noqa: BLE001
            mal.append(e)

    hilos = [threading.Thread(target=abrir) for _ in range(6)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    suyo = next(x for x in Banco(b).ver()["movimientos"] if x["id"] == i)
    assert not mal and suyo["persona"] and suyo["marca"] and "decidio" not in suyo


def test_en_la_pantalla_del_banco_se_ve_lo_que_ha_dicho_el_otro(b, dos, tmp_path_factory):  # noqa: F811
    _, donde, _ = dos
    Banco(b).meter("e.csv", DE_MARZO)
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const eva = await ventana(donde.eva + '/banco'), luis = await ventana(donde.luis + '/banco'), sale = {};
      const el = v => v.eval(`d.movimientos.find(m => m.texto.startsWith('TRANSFERENCIA'))`);
      await luis.eval('apuntarSinFactura')(el(luis), 'G20');
      await luis.quieta();
      const li = () => eva.todos('#renglones > li').find(x => x.textContent.includes('TRANSFERENCIA'));
      sale.antes = eva.dice(li()).includes('No lleva factura');
      await eva.eval('apuntarSinFactura')(el(eva), 'nomina');
      await eva.quieta();
      sale.dice = eva.dice(li());
      sale.pestaña = eva.uno('#estados [aria-current=true]').textContent;
      sale.avisos = [...eva.avisos];
      eva.mundo.performance = { now: () => performance.now() * PRISA + 100000 };
      await eva.pulsa(eva.boton('Deshacer', li()));
      sale.luego = [eva.avisos.at(-1), Boolean(eva.uno('.choque'))];
      sale.quien = [{ persona: true }, { persona: true, decidio: 'eva' }, { persona: true, decidio: 'luis' }, {}].map(eva.eval('quienLoDijo'));
      return sale;""", donde=donde)
    assert r["quien"] == ["Lo ha decidido una persona", "Lo has decidido tú", "Lo ha decidido Luis", ""]  # lo primero, lo de antes de guardarse quién
    assert r["antes"] and "Luis dijo que es «Seguros» hoy a la" in r["dice"] and "No se ha guardado lo tuyo: míralo antes." in r["dice"] and "Lo ha decidido Luis" in r["dice"]
    assert r["pestaña"].startswith("No llevan factura") and r["avisos"] == [] and r["luego"] == ["Vuelve a estar por mirar.", False]
