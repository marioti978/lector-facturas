"""La hoja de cálculo que lleva cada uno (`hoja_propia`): facturas anuladas y borradores entre las buenas, ingresos y gastos juntos, totales como una línea más, una hoja para cada trimestre…
Lo que no entra se dice. Todo inventado."""
import io

import openpyxl
import pytest

from facturas import del_libro, importar, venir
from facturas.hoja_propia import Notas

VENTAS = ["Fecha", "Nº factura", "Cliente", "NIF", "Base imponible", "Tipo IVA", "Cuota IVA", "Total"]
UNO, DOS, TRES = ([f"{dia}/2026", numero, quien, nif, base, 21, cuota, base + cuota] for dia, numero, quien, nif, base, cuota in (
    ("10/01", "F-1", "Uno SL", "B00000018", 100, 21), ("12/04", "F-2", "Dos SA", "A11111119", 300, 63), ("20/04", "F-3", "Uno SL", "B00000018", 50, 10.5)))


def excel(*hojas):
    """Un Excel con esas hojas: [(nombre, filas)]."""
    w = openpyxl.Workbook()
    w.remove(w.active)
    for nombre, filas in hojas:
        h = w.create_sheet(nombre)
        for x in filas:
            h.append(x)
    f = io.BytesIO()
    w.save(f)
    return f.getvalue()


def leidas(crudo, como=importar.leer_libro):
    """([(número, base)] de las ventas de un Excel, sus notas)."""
    hojas = importar.hojas(crudo, notas := Notas())
    por = como(hojas, notas)[0]
    return [(x["numero"], x["base"]) for k in sorted(por) for x in por[k]], notas


# --- lo que no es una factura ---

def test_lo_anulado_y_los_borradores_no_son_ventas():
    """Contaban como ventas, y el 303 salía con 1.470 € de más; ni una factura que se llama «BORRADOR-3» se avisaba."""
    filas = [[*VENTAS, "Estado"]] + [[*x, estado] for x, estado in ((UNO, "Pagada"), (DOS, "Anulada"), (TRES, "Pendiente"))] + [
        ["21/04/2026", "BORRADOR-3", "Dos SA", "", 9, 21, 1.89, 10.89, ""], ["22/04/2026", "F-4", "Dos SA", "", 7, 21, 1.47, 8.47, "Vencida"], ["23/04/2026", "F-5", "Dos SA", "", 8, 21, 1.68, 9.68, "Factura proforma"]]
    ventas, notas = leidas(excel(("Ventas", filas)))
    assert ventas == [("F-1", "100,00"), ("F-3", "50,00"), ("F-4", "7,00")]
    assert notas.no_cuentan("v.xlsx") == ["3 líneas de «v.xlsx» no son facturas que cuenten, y no se traen: fila 3 (12/04/2026, F-2, Dos SA, 300,00 €), anulada; fila 5 (21/04/2026, BORRADOR-3, Dos SA, "
                                          "9,00 €), no es una factura; fila 7 (23/04/2026, F-5, Dos SA, 8,00 €), factura proforma."]
    # también si lo dice la columna de la clase de documento, o una que se llama «Anulada»
    for titulo, dice in (("Tipo", ["Factura", "Presupuesto", "Factura"]), ("Anulada", ["No", "Sí", ""])):
        assert leidas(excel(("Ventas", [[*VENTAS, titulo]] + [[*x, y] for x, y in zip((UNO, DOS, TRES), dice)])))[0] == [("F-1", "100,00"), ("F-3", "50,00")]


@pytest.mark.parametrize("ultima,fuera,se_dice", [
    (["30/04/2026", None, "Total hasta abril", None, 450, None, 94.5, 544.5], True, True), ([None, None, None, None, 450, None, 94.5, 544.5], True, True), (["30/04/2026", None, None, None, 450, None, 94.5, 544.5], True, True),
    ([None, None, "TOTAL", None, 450, None, 94.5, 544.5], True, False), (["30/04/2026", None, None, None, 460, 21, 96.6, 556.6], False, False), (["30/04/2026", "F-9", "Tres SL", None, 450, 21, 94.5, 544.5], False, False)])
def test_la_suma_de_las_de_encima_no_es_una_venta(ultima, fuera, se_dice):
    ventas, notas = leidas(excel(("Ventas", [VENTAS, UNO, DOS, TRES, ultima])))
    assert (len(ventas) == 3) == fuera and bool(notas.sumas) == se_dice and not notas.malas
    if se_dice:
        assert "Una línea de «v.xlsx» es la suma de las de encima, y no entra: fila 5" in notas.dichas("v.xlsx")[0][1]


def test_quien_se_llama_como_un_total():
    """«Suma Gestión Tributaria» cobra impuestos: con su fecha y sin sumar lo de encima, es un gasto. «TOTAL 1T» y «Suma y sigue», no, aunque lleven la fecha y no cuadren."""
    titulos = ["Fecha", "Nº factura", "Proveedor", "NIF", "Base", "IVA", "Concepto"]
    filas = [titulos, ["31/01/2026", None, "Cuota de autónomos", None, 300, 0, None], ["05/02/2026", None, "Suma Gestión Tributaria", None, 80, 0, "Tasa de basuras"],
             ["28/02/2026", None, "TOTAL 1T", None, 999, 0, None], ["28/02/2026", None, "Suma y sigue", None, 5, 0, None], ["28/02/2026", None, "Total de los gastos", None, 380, 0, None]]
    por, malas, sin_tipo, _ = importar.leer_gastos(importar.hojas(excel(("Gastos", filas)), notas := Notas()), notas)
    assert [(x["concepto"], x["nombre"]) for x in por[2026, 1]] == [("G45", "Cuota de autónomos"), ("G26", "Suma Gestión Tributaria")] and len(notas.sumas) == 3 and not malas and not sin_tipo


def test_un_bloque_para_cada_trimestre_con_su_total():
    """Los títulos repetidos de cada bloque salían como filas que no se entienden."""
    filas = [["LO MÍO"], ["1T"], VENTAS, UNO, [None, None, "TOTAL 1T", None, 100, None, 21, 121], [], ["2T"], VENTAS, DOS, TRES, [None, None, None, None, 350, None, 73.5, 423.5], [None, None, "AÑO", None, 450, None, 94.5, 544.5]]
    hojas = importar.hojas(excel(("Compras", filas)), notas := Notas())
    assert [(x["numero"], x["bases"]) for x in del_libro.leer(hojas, notas)["filas"]] == [("F-1", 100), ("F-2", 300), ("F-3", 50)] and not notas.malas


def test_la_caja_de_cada_dia_no_es_un_total():
    """Sus líneas no llevan ni número ni nombre, y un día puede sumar lo de los dos de antes."""
    titulos = ["Fecha", "Base", "IVA", "Total"]
    dias = [[f"{d:02d}/03/2026", b, round(b * .1, 2), round(b * 1.1, 2)] for d, b in ((2, 50), (3, 50), (4, 100))]
    assert [b for _, b in leidas(excel(("Caja", [titulos, *dias])))[0]] == ["50,00", "50,00", "100,00"]
    dias += [["05/03/2026", 40, 4, 44], ["31/03/2026", 240, 24, 264]]
    ventas, notas = leidas(excel(("Caja", [titulos, *dias])))
    assert len(ventas) == 4 and len(notas.sumas) == 1


# --- los ingresos y los gastos, juntos ---

@pytest.mark.parametrize("ingreso,gasto,signo", [("Ingreso", "Gasto", 1), ("VENTA", "COMPRA", 1), ("Factura emitida", "Factura recibida", 1), ("Ingresos", "Gastos", -1)])
def test_una_columna_dice_cuales_son_ingresos_y_cuales_gastos(ingreso, gasto, signo):
    """Solo se podía decir que toda la hoja era de ventas, o toda de compras: la otra mitad contaba al revés. Hay quien pone los gastos en negativo."""
    filas = [["Tipo", *VENTAS], [ingreso, *UNO], [gasto, *DOS[:4], *(signo * x if i != 1 else x for i, x in enumerate(DOS[4:]))], [ingreso, *TRES], [None, "25/04/2026", "R-1", "Dos SA", "", -20, 21, -4.2, -24.2]]
    crudo = excel(("2026", filas))
    ventas, notas = leidas(crudo)
    assert ventas == [("F-1", "100,00"), ("F-3", "50,00")] and bool(notas.al_reves) == (signo < 0)
    compras = del_libro.leer(importar.hojas(crudo, notas), notas)
    assert [(x["numero"], x["total"]) for x in compras["filas"]] == [("F-2", 363)]
    # la que no lo dice no entra, y se dice
    (texto, fila), = notas.no_entran("x.xlsx")
    assert "fila 5 (no dice si es un ingreso o un gasto: 25/04/2026, R-1, Dos SA, -20,00 €)" in texto and fila["de"] == "compras"


def test_si_la_columna_dice_lo_mismo_en_todas_dice_de_que_es_la_hoja():
    filas = [[*VENTAS, "Movimiento"], [*UNO, "Venta"], [*DOS, "Venta"]]
    (titulo, _), = importar.hojas(excel(("Hoja1", filas)))
    assert importar.de_que_es(titulo, filas) == "ingresos"
    # «Emitida» en el estado de una factura no dice eso
    (titulo, _), = importar.hojas(excel(("Hoja1", [[*VENTAS, "Estado"], [*UNO, "Emitida"], [*DOS, "Emitida"]])))
    assert titulo == "Hoja1"


# --- varias hojas ---

def test_una_hoja_para_cada_trimestre():
    """Solo se traía la primera, sin decirlo."""
    ventas, notas = leidas(excel(("Ventas 1T", [VENTAS, UNO]), ("Ventas 2T", [VENTAS, DOS, TRES]), ("Ventas 3T", [VENTAS])))
    assert ventas == [("F-1", "100,00"), ("F-2", "300,00"), ("F-3", "50,00")] and notas.leidas == ["Ventas 1T", "Ventas 2T", "Ventas 3T"]
    assert notas.dichas("v.xlsx") == [("ojo", "«v.xlsx»: Se leen las hojas Ventas 1T, Ventas 2T y Ventas 3T.")]


def test_lo_que_esta_en_dos_hojas_cuenta_una_vez():
    """El año entero en una hoja y cada trimestre en la suya; una venta repetida en otra; y la suma de cada mes, con lo que suma."""
    resumen = [["Fecha", "Nº facturas", "Base imponible", "Cuota IVA"], ["31/01/2026", 1, 100, 21], ["30/04/2026", 2, 350, 73.5]]
    ventas, notas = leidas(excel(("Ventas 2T", [VENTAS, DOS, TRES]), ("Ventas del año", [VENTAS, UNO, DOS, TRES]), ("Resumen de ventas", resumen), ("Ventas de Ana", [VENTAS, TRES, ["30/04/2026", "F-4", "Dos SA", "", 7, 21, 1.47, 8.47]])))
    assert ventas == [("F-1", "100,00"), ("F-2", "300,00"), ("F-3", "50,00"), ("F-4", "7,00")]
    assert notas.sin_leer == {"Ventas 2T": "repite lo de las otras", "Resumen de ventas": "es la suma de lo de las otras"} and notas.en_dos_hojas == {"Ventas de Ana": 1}
    # la caja de cada día, sin números, se suma a las facturas
    caja = [["Fecha", "Base imponible", "Cuota IVA"], ["10/01/2026", 40, 4], ["11/01/2026", 30, 3]]
    assert len(leidas(excel(("Ventas", [VENTAS, UNO]), ("Ventas de caja", caja)))[0]) == 3


def test_la_factura_que_en_dos_hojas_es_de_otro_importe():
    """Vale la primera y se dice: con las dos, contaba dos veces. La que solo tiene el mismo número (cada tienda empieza en el 1) es otra."""
    otra = [*DOS[:4], 999, 21, 209.79, 1208.79]
    crudo = excel(("Ventas", [VENTAS, UNO, DOS, TRES]), ("Ventas, la copia", [VENTAS, otra, ["10/05/2026", "F-1", "Tres SL", "", 7, 21, 1.47, 8.47]]))
    ventas, notas = leidas(crudo)
    assert ventas == [("F-1", "100,00"), ("F-2", "300,00"), ("F-3", "50,00"), ("F-1", "7,00")]
    dice = "Dos hojas de «x.xlsx» no dicen lo mismo de alguna factura, y se toma lo primero: Dos SA F-2: "
    assert [x for _, x in notas.dichas("x.xlsx") if "no dicen lo mismo" in x] == [dice + "300,00 € y 999,00 €."]
    crudo = excel(("Compras", [VENTAS, UNO, DOS, TRES]), ("Compras, la copia", [VENTAS, otra]))
    compras = del_libro.leer(importar.hojas(crudo), notas := Notas())
    assert [x["total"] for x in compras["filas"]] == [121, 363, 60.5] and [x for _, x in notas.dichas("x.xlsx") if "no dicen lo mismo" in x] == [dice + "363,00 € y 1.208,79 €."]


def test_lo_que_no_se_sabe_de_una_hoja_lo_dicen_las_otras():
    """Con una hoja para cada mes y «IVA» en euros, en la que solo tiene una factura de 210 € al 10 %, su 21 parecía el tipo."""
    titulos = ["Fecha", "Nº factura", "Cliente", "Base", "IVA", "IRPF"]
    enero, febrero, marzo = ([f"10/{mes:02d}/2026", f"F-{mes}", "Uno SL", base, iva, irpf] for mes, base, iva, irpf in ((1, 1000, 210, 150), (2, 210, 21, 31.5), (3, 900, 189, 135)))
    por, _ = importar.leer_libro(importar.hojas(excel(*((n, [titulos, x]) for n, x in (("Ventas enero", enero), ("Ventas febrero", febrero), ("Ventas marzo", marzo))))))
    assert [(x["tipo"], x["cuota"], x["retencion"]) for x in por[2026, 1]] == [("21", "210,00", "150,00"), ("10", "21,00", "31,50"), ("21", "189,00", "135,00")]
    # y al revés: donde va el tipo, el 21 lo es también en la de 210 €
    por, _ = importar.leer_libro(importar.hojas(excel(("Ventas enero", [titulos, [*enero[:4], 21, 15]]), ("Ventas febrero", [titulos, [*febrero[:4], 21, 15]]))))
    assert [(x["tipo"], importar.cuota_de(x), x["retencion"]) for x in por[2026, 1]] == [("21", 210, "150,00"), ("21", 44.1, "31,50")]


def test_las_hojas_que_no_se_leen_se_dicen():
    ventas, notas = leidas(excel(("Facturas emitidas", [VENTAS, UNO]), ("Otras", [VENTAS, DOS]), ("Presupuestos", [VENTAS, TRES])))
    assert ventas == [("F-1", "100,00")] and notas.sin_leer == {"Otras": "no dice si es de ventas o de compras", "Presupuestos": "no es de facturas"}
    (gravedad, texto), = notas.dichas("v.xlsx")
    assert gravedad == "revisa" and texto == "«v.xlsx»: Se lee la hoja Facturas emitidas. No se lee «Presupuestos»: no es de facturas. No se lee «Otras»: no dice si es de ventas o de compras."


def test_las_columnas_que_no_se_usan_se_dicen():
    filas = [[*VENTAS, "Forma de pago", "Observaciones", "Vacía", "Concepto"], [*UNO, "Transferencia", "Cosas", None, "Un arreglo"]]
    assert leidas(excel(("Ventas", filas)))[1].dichas("v.xlsx") == [("ojo", "«v.xlsx»: No se usa: Forma de pago, Observaciones, Concepto.")]
    # del libro de un programa no: son las que son
    filas = [["Orden", "Número registro", "Fecha", "Nú FRA.", "Nombre o razón social", "Base", "% IVA", "Importe IVA", "Otra cosa"], [1, 1, "12/01/2026", "A1", "Uno SL", 100, 21, 21, "x"]]
    assert leidas(excel(("Libro registro de ventas", filas)))[1].dichas("v.xlsx") == []


# --- los gastos sin factura, por lo que ponen ---

@pytest.mark.parametrize("nombre,concepto,tipo", [
    ("Seguridad Social: cuota de autónomos", "", "G45"), ("TGSS", "Autónomos", "G45"), ("Ana Inventada", "Nómina de enero", "G04"), ("TGSS", "Seguros sociales", "G05"), ("Banco", "Comisión de mantenimiento", "G24"),
    ("Banco", "Intereses de la cuenta", "G23"), ("Aseguradora", "Seguro del local", "G20"), ("Pedro", "Alquiler del local", "G12"), ("Luz", "", "G14"), ("Eléctrica", "Recibo de la luz", "G14"), ("", "Teléfono", "G17"),
    ("Ayuntamiento", "Tasa de basuras", "G26"), ("Agencia digital", "Campaña", ""), ("Tienda", "Paraguas", ""), ("Hacienda", "Modelo 303", ""), ("Banco", "Cuota del préstamo", ""),
    ("Multas del Ayuntamiento", "Aparcamiento", "")])
def test_un_gasto_corriente_se_reconoce_por_lo_que_pone(nombre, concepto, tipo):
    """«Seguridad Social: cuota de autónomos» no decía de qué era, porque no llevaba la cuenta 642."""
    filas = [["Fecha", "Nº factura", "Proveedor", "NIF", "Base", "IVA", "Concepto"], ["31/01/2026", None, nombre, None, 300, 0, concepto]]
    por, malas, sin_tipo, _ = importar.leer_gastos(importar.hojas(excel(("Gastos", filas)), notas := Notas()), notas)
    assert [x["concepto"] for xs in por.values() for x in xs] == ([tipo] if tipo else []) and sin_tipo == ([] if tipo else [2]) and not malas
    if not tipo:
        (texto, fila), = notas.no_entran("g.xlsx")
        assert "31/01/2026" in texto and "300,00 €" in texto and fila["dia"] == "2026-01-31"
        assert {"Hacienda": "porque es el pago del 303, que no es un gasto", "Banco": "solo son gasto los intereses",
                "Multas del Ayuntamiento": "es una multa o una sanción, que no se deduce"}.get(nombre, "no dice de qué es") in texto


def test_la_compra_a_la_que_le_falta_el_numero_se_dice():
    """Como gasto sin factura, su IVA se perdía."""
    filas = [["Fecha", "Nº factura", "Proveedor", "NIF", "Base", "% IVA", "IVA"], ["31/01/2026", None, "Alquiler del local", "00000023T", 600, 21, 126]]
    por, _, sin_tipo, _ = importar.leer_gastos(importar.hojas(excel(("Gastos", filas)), notas := Notas()), notas)
    assert not por and sin_tipo == [2] and "porque lleva IVA y no pone el número de la factura" in notas.no_entran("g.xlsx")[0][0]


GASTOS = ["Fecha", "Proveedor", "Concepto", "Base", "IVA %", "Total"]


def _traido(*hojas):
    """Lo que trae ese Excel en «Venir de otro programa»: ([(cliente, base)] de las ventas, [(tipo, importe)] de los gastos sin factura, cuántas compras, sus notas)."""
    t = venir.mirar("x.xlsx", excel(*hojas))["trae"]
    return ([(x["nombre"], x["base"]) for xs in t["ingresos"].values() for x in xs], [(x["concepto"], x["importe"]) for xs in t["otros"].values() for x in xs],
            len((t["compras"] or {"filas": ()})["filas"]), t["notas"])


@pytest.mark.parametrize("ventas,dice", [
    ([["Mes", "Lo cobrado"], ["octubre", 1000]], "parece de ventas y no tiene los títulos de un libro (la fecha, el número, la base…)"),
    ([["FACTURAS EMITIDAS"], ["No hay facturas en este periodo"]], "parece de ventas y no tiene los títulos de un libro (la fecha, el número, la base…)"),
    ([["Fecha", "Nº factura", "Cliente", "Total"], ["10/01/2026", "F-1", "Uno SL", 121]], "parece de ventas y le falta una columna con la base, que es el importe sin IVA")])
def test_las_compras_no_entran_como_ventas(ventas, dice):
    """Si la hoja de ventas no se entendía o estaba vacía, se tomaba la de compras: entraban de las dos maneras, y se declaraba como cobrado lo que se había pagado."""
    suyas, otros, compras, notas = _traido(("Ventas", ventas), ("Compras", [VENTAS, UNO, DOS]))
    assert (suyas, otros, compras) == ([], [], 2)
    assert notas.dichas("x.xlsx") == [("revisa", f"«x.xlsx»: Se lee la hoja Compras. No se lee «Ventas»: {dice}.")]


def test_ni_las_ventas_como_gastos():
    """Y al revés: la venta sin número de «Alquiler de sillas» entraba también como un alquiler pagado."""
    ventas = [VENTAS, UNO, ["15/01/2026", None, "Alquiler de sillas", None, 80, 0, 0, 80]]
    suyas, otros, compras, notas = _traido(("Ventas", ventas), ("Gastos", [["Mes", "Lo gastado"], ["enero", 500]]))
    assert (suyas, otros, compras) == ([("Uno SL", "100,00"), ("Alquiler de sillas", "80,00")], [], 0) and notas.dichas("x.xlsx")[0][0] == "revisa"
    # la que no dice de qué es, en un libro que tiene de las dos, no se toma por ninguna
    suyas, otros, compras, notas = _traido(("Ventas", ventas), ("Gastos", [["Mes", "Lo gastado"], ["enero", 500]]), ("Hoja3", [VENTAS, DOS]))
    assert (len(suyas), otros, compras) == (2, [], 0) and "No se lee «Hoja3»: no dice si es de ventas o de compras." in notas.dichas("x.xlsx")[0][1]


def test_los_gastos_de_la_hoja_que_no_lleva_el_numero_de_la_factura():
    """Quien apunta sus gastos en un Excel casi nunca pone el número: la hoja entera se quedaba fuera, también la cuota de autónomos. Lo que lleva IVA se dice, que sin su número no entra."""
    filas = [GASTOS, ["31/01/2026", "Seguridad Social", "Autónomos enero", 320, "", 320], ["28/02/2026", "Seguridad Social", "Autónomos febrero", 320, "", 320],
             ["03/02/2026", "Papelería de Cuento SL", "Papel y tinta", 50, "21%", 60.5], ["01/03/2026", "Telefonía Fingida SA", "Móvil", 20, "21%", 24.2]]
    suyas, otros, compras, notas = _traido(("Ventas", [VENTAS, UNO]), ("Gastos", filas))
    assert (suyas, otros, compras) == ([("Uno SL", "100,00")], [("G45", "320,00"), ("G45", "320,00")], 0)
    assert [x for x, _ in notas.no_entran("x.xlsx")] == [
        "2 líneas de «x.xlsx» no se traen, porque cada una lleva IVA y no pone el número de la factura: fila 4 de «Gastos» (03/02/2026, Papelería de Cuento SL, 50,00 €); "
        "fila 5 de «Gastos» (01/03/2026, Telefonía Fingida SA, 20,00 €). Añade esas facturas en «Facturas», o pon en el libro el número de cada una (y el NIF de quien la hace, si falta) y vuelve a traerlo."]
    assert {fila["de"] for _, fila in notas.no_entran("x.xlsx")} == {"compras"}  # con su enlace a añadirlas: en «Gastos sin factura» se perdía su IVA


def test_a_la_que_solo_le_falta_la_base_se_dice():
    """Con el total escrito y la base en blanco, la línea se perdía sin decirlo. La de 0 € no es nada."""
    filas = [VENTAS, UNO, ["12/04/2026", "F-2", "Dos SA", "A11111119", None, 21, None, 363], ["13/04/2026", "F-3", "Dos SA", "A11111119", 0, 21, 0, 0]]
    ventas, notas = leidas(excel(("Ventas", filas)))
    assert ventas == [("F-1", "100,00")] and [x for x, _ in notas.no_entran("v.xlsx")] == ["Una línea de «v.xlsx» no se entiende, y no se trae: fila 3 (12/04/2026, F-2, Dos SA), le falta la base."]
    compras = del_libro.leer(importar.hojas(excel(("Compras", filas)), notas := Notas()), notas)
    assert len(compras["filas"]) == 1 and len(notas.no_entran("c.xlsx")) == 1
    filas[2][1] = None
    importar.leer_gastos(importar.hojas(excel(("Compras", filas)), notas := Notas()), notas)
    assert [x for x, _ in notas.no_entran("c.xlsx")] == ["Una línea de «c.xlsx» no se entiende, y no se trae: fila 3 (12/04/2026, Dos SA), le falta la base."]


def test_los_numeros_de_un_excel_antiguo():
    """En un .xls todos los números llevan decimales: la factura 3 quedaba como «3.0»."""
    por, _ = importar.leer_libro([("Ventas", [["Fecha", "Número", "Cliente", "Base", "IVA %"], ["12/01/2026", 3.0, "Uno SL", 100.0, 21.0], ["13/01/2026", "-", "Dos SA", 10.0, 21.0]])])
    assert [x["numero"] for x in por[2026, 1]] == ["3", ""]
