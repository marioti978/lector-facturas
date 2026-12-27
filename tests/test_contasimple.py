"""La «Exportación avanzada» de Contasimple (`contasimple`): con la forma de una de verdad (títulos, filas de cada factura, tantos por uno y horas), y datos
inventados. Traída a una carpeta vacía, los modelos salen como se calculan a mano desde sus facturas."""
import io
from datetime import datetime

import openpyxl
import pytest

from facturas import cuentas, importar, venir
from facturas.bandeja import Bandeja

NEGOCIO = ("Negocio Inventado", "00000012N")
DETALLE = ["INICIO SERVICIO", "FIN SERVICIO", "CONCEPTO LINEA", "B.I. UNITARIA LINEA", "CANTIDAD LINEA", "% DESCUENTO LINEA", "B.I. TOTAL LINEA", "TIPO IVA", "TOTAL IVA LINEA",
           "DESCRIPCION DETALLADA LINEA"]
QUIEN = ["NOMBRE O RAZÓN SOCIAL", "NIF", "DIRECCIÓN", "CÓDIGO POSTAL", "POBLACIÓN", "PROVINCIA", "PAÍS", "TELÉFONO"]
PAGO = ["FECHA PAGO", "IMPORTE", "MÉTODO DE PAGO", "TIPO DE MÉTODO DE PAGO", "NÚMERO CUENTA/TARJETA"]


def factura(numero, dia, quien, lineas, cuenta, ret=0, operacion="Nacional", iva=1, gasto=1, dua=None, caja="NO", pagos=()):
    """`lineas`: [(base, tipo en %)]; `ret`, en %; `iva` y `gasto`: la parte que se imputa; `pagos`: [(día, importe, medio)]."""
    return dict(numero=numero, dia=datetime.fromisoformat(dia), quien=quien, lineas=lineas, cuenta=cuenta, ret=ret, operacion=operacion, iva=iva, gasto=gasto, dua=dua, caja=caja, pagos=pagos)


def _hoja(w, titulo, facturas, ventas, detalle, puntos):
    h, tipos = w.create_sheet(titulo), sorted({t for f in facturas for _, t in f["lineas"]}, reverse=True)
    de_tipo = {t: f"TOTAL {t:g}% I.V.A." if puntos else f"TOTAL {t:g}% IVA" for t in tipos}
    titulos = (["NÚM. REG.", "TIPO LINEA", "NÚMERO", "FECHA", "FECHA VENCIMIENTO", "ESTADO"] + DETALLE * detalle + ["BASE IMPONIBLE", *de_tipo.values(), "RET. %", "TOTAL RET.", "TOTAL FACTURA"]
               + (["TIPO INGRESO", "DESC. TIPO INGRESO"] if ventas else ["% IMPUTACIÓN", "% IMPUTACION A IVA", "Número DUA/H7 (solo para facturas de importación)", "TIPO GASTO", "DESC. TIPO GASTO"])
               + ["TIPO OPERACIÓN", *QUIEN, "CRITERIO DE CAJA", *QUIEN, *(["NOTAS EN FACTURA"] if ventas else []), "NOTAS PRIVADAS", *PAGO])
    h.append([]), h.append([]), h.append(["", "", "", "", "", "", "DETALLE LINEAS FACTURA", "EMISOR", "RECEPTOR"]), h.append(titulos)

    def fila(x, f):
        suyos = [f["quien"], NEGOCIO] if not ventas else [NEGOCIO, f["quien"]]
        y, vistos = {"NÚMERO": f["numero"], "FECHA": f["dia"], "CRITERIO DE CAJA": f["caja"]} | x, {}
        sale = []
        for t in titulos:
            vistos[t] = vistos.get(t, -1) + 1
            sale.append(suyos[vistos[t]][QUIEN.index(t)] if t in QUIEN[:2] else "España" if t == "PAÍS" else y.get(t))
        h.append(sale)

    for n, f in enumerate(facturas, 1):
        base, cuotas = round(sum(b for b, _ in f["lineas"]), 2), {t: round(sum(b * q / 100 for b, q in f["lineas"] if q == t), 2) for t in tipos}
        retenido = round(base * f["ret"] / 100, 2)
        fila({"NÚM. REG.": str(n), "TIPO LINEA": "Cabecera", "ESTADO": "Pagado", "BASE IMPONIBLE": base, "RET. %": f["ret"] / 100, "TOTAL RET.": retenido, "TOTAL FACTURA": round(base + sum(cuotas.values()) - retenido, 2),
              **{de_tipo[t]: c for t, c in cuotas.items()}, "TIPO INGRESO": f["cuenta"], "TIPO GASTO": f["cuenta"], "TIPO OPERACIÓN": f["operacion"], "% IMPUTACIÓN": f["gasto"],
              "% IMPUTACION A IVA": f["iva"], "Número DUA/H7 (solo para facturas de importación)": f["dua"]}, f)
        for b, t in f["lineas"] if detalle else ():
            fila({"TIPO LINEA": "Detalle", "CONCEPTO LINEA": "Lo que sea", "B.I. UNITARIA LINEA": b, "CANTIDAD LINEA": 1, "% DESCUENTO LINEA": 0, "B.I. TOTAL LINEA": b, "TIPO IVA": t / 100,
                  "TOTAL IVA LINEA": round(b * t / 100, 2)}, f)
        for dia, importe, medio in f["pagos"]:
            fila({"TIPO LINEA": "Cobro" if ventas else "Pago", "FECHA PAGO": datetime.fromisoformat(dia), "IMPORTE": importe, "MÉTODO DE PAGO": medio, "TIPO DE MÉTODO DE PAGO": medio}, f)
    h.append(["TOTAL"] + [f"=SUM({openpyxl.utils.get_column_letter(j)}1:{openpyxl.utils.get_column_letter(j)}{h.max_row})" if t in ("BASE IMPONIBLE", "TOTAL FACTURA") else None
                          for j, t in enumerate(titulos[1:], 2)])


def exportacion(emitidas=(), recibidas=(), bienes=(), gastos=(), detalle=True, puntos=False):
    w = openpyxl.Workbook()
    w.remove(w.active)
    _hoja(w, "Facturas Emitidas", list(emitidas), True, detalle, puntos)
    _hoja(w, "Facturas Recibidas", list(recibidas), False, detalle, puntos)
    _hoja(w, "Bienes Inversión", list(bienes), False, detalle, puntos)
    h = w.create_sheet("Gastos")
    h.append([]), h.append([]), h.append([""] * 8 + ["EMISOR"])
    h.append(["NÚM. REG.", "NÚMERO", "FECHA", "CONCEPTO", "IMPORTE", "% IMPUTABLE", "TIPO GASTO", "DESC. TIPO GASTO", *QUIEN, "NOTAS PRIVADAS", "MÉTODO DE PAGO", "TIPO DE MÉTODO DE PAGO", "NÚMERO DE CUENTA O TARJETA"])
    for n, (numero, dia, concepto, importe, parte, cuenta, quien) in enumerate(gastos, 1):
        h.append([str(n), numero, datetime.fromisoformat(dia), concepto, importe, parte, cuenta, f"{cuenta}. Lo que sea", *quien])
    h.append(["TOTAL", None, None, None, "=SUM(E5:E9)"])
    f = io.BytesIO()
    w.save(f)
    return f.getvalue()


HOTEL, CLIENTA, FUERA = ("Hotel Ficticio SL", "B00720029"), ("Carla Imaginaria Soler", "00072010C"), ("Meubles Imaginaires SARL", "FR05987654321")
IMPRENTA, CASERO, NUBE = ("Imprenta de Mentira SL", "B00720045"), ("Pedro Ficticio Gómez", "00071009P"), ("Software Imaginario Ltd", "IE1234567T")
COCHE, OBRA, MAQUINAS = ("Taller Ficticio SL", "B00000034"), ("Subcontrata de Cuento SL", "B00210104"), ("Máquinas de Fábula SA", "A00210122")
EMITIDAS = [factura("26-001", "2026-02-10 09:30", HOTEL, [(1000, 21), (200, 10)], "705", ret=15), factura("26-002", "2026-03-01", CLIENTA, [(300, 21)], "700"),
            factura("26-003", "2026-03-05", FUERA, [(800, 0)], "705", operacion="Intracomunitaria"), factura("R26-01", "2026-03-20", CLIENTA, [(-100, 21)], "700")]
RECIBIDAS = [factura("IM-1", "2026-01-15", IMPRENTA, [(400, 21), (50, 4)], "629"), factura("ALQ-1", "2026-02-01", CASERO, [(600, 21)], "621", ret=19),
             factura("IE-9", "2026-02-06", NUBE, [(60, 0)], "629", operacion="Intracomunitaria"), factura("T-5", "2026-03-10", COCHE, [(200, 21)], "622", iva=.5, gasto=.5),
             factura("S-3", "2026-03-12", OBRA, [(500, 0)], "607", operacion="Inversión del sujeto pasivo")]
GASTOS = [("", "2026-01-31", "Cuota de autónomos de enero", 300, 1, "642", ("TGSS", "")), ("P-1", "2026-02-15", "Seguro del local", 180, 1, "625", ("Seguros Inventados SA", "A00710111")),
          ("", "2026-03-31", "Nómina de marzo", 1200, 1, "640", ("Luis Inventado Sanz", "00000009D"))]


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path / "nueva")
    b.negocio = {"nombre": NEGOCIO[0], "nif": NEGOCIO[1]}
    return b


def traida(b, crudo):
    v = venir.Venida(b)
    v.dejar("Exportacion_contabilidad_2026-1T.xlsx", crudo)
    (x,) = v.ver()["ficheros"]
    assert x["que"] == "libro" and not x["mal"], x
    v.traer()
    return x, cuentas.preparar(b, 2026, 1)


@pytest.mark.parametrize("detalle, puntos", [(True, False), (False, True)])  # sin el detalle, el IVA de cada tipo sale de «TOTAL 21% I.V.A.»
def test_el_trimestre_sale_como_a_mano(b, detalle, puntos):
    x, p = traida(b, exportacion(EMITIDAS, RECIBIDAS, gastos=GASTOS, detalle=detalle, puntos=puntos))
    assert x["texto"] == "Libro con 4 facturas emitidas, 5 compras y 3 gastos sin factura"
    m303, m130 = p["modelos"][0]
    # vendido: 1.000 + 300 al 21 % y 200 al 10 %; el abono de 100, en la 14 y la 15; el servicio a Francia no lleva IVA y va en la 59
    assert (m303["07"], m303["09"], m303["04"], m303["06"], m303["14"], m303["15"], m303["59"]) == (1300, 273, 200, 20, -100, -21, 800)
    # de la nube irlandesa (60) y de la subcontrata (500), el IVA lo pone el negocio, a los dos lados
    assert (m303["10"], m303["11"], m303["12"], m303["13"]) == (60, 12.6, 500, 105)
    # comprado: 400 y 50, el alquiler, la mitad del IVA del taller y lo que pone él mismo
    assert m303["45"] == pytest.approx(84 + 2 + 126 + 21 + 12.6 + 105)
    assert m303["71"] == pytest.approx(252 + 20 + 117.6 - 350.6)
    # gastado: 450 + 600 + 60 + 500, la mitad de lo del taller (el otro coche no es del negocio) y los 1.680 sin factura
    assert (m130["01"], m130["02"]) == (2200, 450 + 600 + 60 + 500 + 100 + 1680)
    assert m130["06"] == 180  # lo que retuvo el hotel, de los 1.200
    assert cuentas.ret.modelo_115(1, p["gastos"])["03"] == 114


@pytest.mark.parametrize("dua", ["26ES00281130123456", None])
def test_lo_que_se_compra_para_durar_y_lo_que_se_importa(b, dua):
    lejos = factura("CH-77", "2026-02-20", ("Fabricante Lejano Ltd", ""), [(1000, 21)], "600", operacion="Importación", dua=dua)
    v = venir.Venida(b)
    v.dejar("exportacion.xlsx", exportacion(recibidas=[lejos], bienes=[factura("MQ-1", "2026-03-02", MAQUINAS, [(4000, 21)], "213")]))
    assert [x["texto"][:27] for x in v.ver()["avisos"]] == ([] if dua else ["Del IVA de la aduana (Fabri"])  # sin su número, hace falta el documento
    v.traer()
    m303, m130 = cuentas.preparar(b, 2026, 1)["modelos"][0]
    assert (m303["30"], m303["31"]) == (4000, 840)  # un bien de inversión: su gasto es la amortización
    assert (m303.get("32", 0), m303.get("33", 0)) == ((1000, 210) if dua else (0, 0))
    assert m130["02"] == 1000  # el precio, una vez


def test_en_criterio_de_caja_vienen_los_cobros(b):
    ventas = [factura("26-001", "2026-01-10", HOTEL, [(1000, 21)], "705", caja="SI", pagos=[("2026-02-15 10:00", 605, "TRANSFERENCIA"), ("2026-04-15", 605, "RECIBO BANCARIO")]),
              factura("26-002", "2026-02-10", CLIENTA, [(100, 21)], "705", caja="SI")]
    v = venir.Venida(b)
    v.dejar("exportacion.xlsx", exportacion(ventas))
    assert v.ver()["como"]["datos"]["criterio_caja"] == "si"
    v.traer()
    assert [x["cobro"] for x in b.hoja(2026)["ingresos"]["1"]] == ["15/02/2026: 605,00 transferencia; 15/04/2026 domiciliacion", "31/12/2027"]
    m = cuentas.preparar(b, 2026, 2)["modelos"]
    assert m[0][0]["09"] == m[1][0]["09"] == 105


def test_lo_que_el_total_lleva_de_mas(b, monkeypatch):
    """No tiene columna en su Excel: si es el recargo de equivalencia, va como recargo; si no, es lo que el proveedor ha pagado por el negocio (una tasa)."""
    import io as entrada

    w = openpyxl.load_workbook(entrada.BytesIO(exportacion(recibidas=[factura("H-1", "2026-01-15", IMPRENTA, [(100, 21), (50, 10)], "600"), factura("H-2", "2026-01-16", COCHE, [(100, 21)], "622")])))
    h = w["Facturas Recibidas"]
    j = next(c.column for c in h[4] if c.value == "TOTAL FACTURA")
    h.cell(5, j).value, h.cell(8, j).value = round(121 + 55 + 5.2 + .7, 2), 121 + 30
    f = entrada.BytesIO()
    w.save(f)
    v = venir.Venida(b)
    v.dejar("exportacion.xlsx", f.getvalue())
    v.traer()
    por = {x["datos"]["numero_factura"]: x["datos"] for x in b.todas()}
    assert (por["H-1"]["recargo"], por["H-1"]["total"]) == (5.9, 181.9)
    assert por["H-2"]["total"] == 151 and {l["tipo"]: l["base"] for l in por["H-2"]["iva"]} == {21: 100, 0: 30}


def test_sus_manias(b):
    """«Clientes varios» lleva un NIF que no es de nadie; sin «% IMPUTACION A IVA» vale la del gasto; y sus otras hojas (presupuestos, clientes) no son ventas."""
    f = io.BytesIO(exportacion([factura("T-1", "2026-01-15", ("Clientes varios", "00000000X"), [(100, 21)], "700")], [factura("G-1", "2026-01-20", COCHE, [(100, 21)], "624", iva=None, gasto=.5)]))
    w = openpyxl.load_workbook(f)
    h = w.create_sheet("Presupuestos", 0)
    for fila in ([], [], [], ["NÚM. REG.", "NÚMERO", "FECHA", "BASE IMPONIBLE", "NIF"], ["1", "P-1", datetime(2026, 1, 5), 9999, "B00720029"]):
        h.append(fila)
    f = io.BytesIO()
    w.save(f)
    v = venir.Venida(b)
    v.dejar("exportacion.xlsx", f.getvalue())
    v.traer()
    (venta,) = b.hoja(2026)["ingresos"]["1"]
    assert (venta["nif"], venta["nombre"], venta["base"]) == ("", "Clientes varios", "100,00")
    m303, m130 = cuentas.preparar(b, 2026, 1)["modelos"][0]
    assert m303["45"] == 10.5 and m130["02"] - m130["dificil"] == 50


def test_su_libro_en_el_formato_de_hacienda(b, tmp_path):
    """El que saca en «Exportación de libros de registro», con todo unificado: a su serie la llama «Facturas normales», que no es parte del número, y los gastos
    pueden llevar códigos de un diseño anterior."""
    w = openpyxl.Workbook()
    e = w.active
    e.title = "EXPEDIDAS_INGRESOS"
    e.append(["Autoliquidación", None, "Actividad", None, None, "Tipo de\nFactura", "Concepto de\nIngreso", "Ingreso\nComputable", "Fecha\nExpedición", "Fecha\nOperación", "Identificación de la Factura", None,
              None, "NIF Destinatario", None, None, "Nombre\nDestinatario", "Clave de\nOperación", "Calificación de la\nOperación", "Operación\nExenta", "Total\nFactura", "Base Imponible", "Tipo\nde IVA",
              "Cuota IVA\nRepercutida"])
    e.append(["Ejercicio", "Periodo", "Código", "Tipo", "Grupo o Epígrafe del IAE", None, None, None, None, None, "Serie", "Número", "Número-Final", "Tipo", "Código País", "Identificación"])
    e.append([2026, "1T", "A", "05", "763", "F1", "I01", 1000, datetime(2026, 1, 15), None, "Facturas normales", "26-001", None, None, None, HOTEL[1], HOTEL[0], "01", "S1", None, 1210, 1000, 21, 210])
    r = w.create_sheet("RECIBIDAS_GASTOS")
    r.append(["Autoliquidación", None, "Actividad", None, None, "Tipo de Factura", "Concepto de\nGasto", "Gasto Deducible", "Fecha\nExpedición", "Fecha\nOperación", "Identificación Factura del Expedidor", None,
              "Fecha\nRecepción", "Número\nRecepción", "Número\nRecepción Final", "NIF Expedidor", None, None, "Nombre\nExpedidor", "Clave de\nOperación", "Bien de\nInversión", "Inversión del\nSujeto Pasivo",
              "Deducible en Periodo\nPosterior", "Periodo Deducción", None, "Total\nFactura", "Base\nImponible", "Tipo\nde IVA", "Cuota IVA\nSoportado", "Cuota\nDeducible"])
    r.append(["Ejercicio", "Periodo", "Código", "Tipo", "Grupo o Epígrafe del IAE", None, None, None, None, None, "(Serie-Número)", "Número-Final", None, None, None, "Tipo", "Código País", "Identificación", None, None,
              None, None, None, "Ejercicio", "Periodo"])
    r.append([2026, "1T", "A", "05", "763", "F1", "GX5", 100, datetime(2026, 2, 3), None, "IM-1", None, datetime(2026, 2, 3), 1, None, "04", "ES", IMPRENTA[1], IMPRENTA[0], "01", "N", "N", "N", None, None, 121, 100, 21, 21, 21])
    r.append([2026, "1T", "A", "05", "763", "SF", "GX2", 300, datetime(2026, 2, 28), None, None, None, datetime(2026, 2, 28), 2, None, "04", "ES", "Q2827003A", "Cuota de autónomos", "01", "N", "N", "N", None, None, 300, 300, 0, 0, 0])
    w.save(tmp_path / "202600000012NTNEGOCIO.xlsx")
    v = venir.Venida(b)
    v.dejar("202600000012NTNEGOCIO.xlsx", (tmp_path / "202600000012NTNEGOCIO.xlsx").read_bytes())
    assert v.ver()["ficheros"][0]["texto"] == "Libro con 1 factura emitida, 1 compra y 1 gasto sin factura"
    v.traer()
    h = b.hoja(2026)
    assert h["ingresos"]["1"][0]["numero"] == "26-001" and h["datos"]["epigrafe"] == "763"
    assert h["tratos"][IMPRENTA[1]]["concepto"] == "G22"
    assert [(x["concepto"], x["importe"]) for x in h["otros"]["1"]] == [("G45", "300,00")]


def libro_antiguo(titulo, filas, compras=True):
    """Como la captura de su ayuda: el nombre del libro y del negocio encima, y debajo un cuadro con el total de cada tipo."""
    cabecera = ["NÚM. REG.", "NÚMERO", "FECHA", "%\nIMPUTACIÓN", "BASE IMPONIBLE\nIMPUTABLE", "TIPO IMPUESTO", "IMPUESTO\nIMPUTABLE", "TIPO OPERACIÓN"] + ["CRITERIO\nDE CAJA"] * compras
    return [[f"Libro de {titulo}"], ["Empresa: Negocio Inventado", None, None, None, "Generado en fecha: 02/04/2026"], ["NIF: 00000012N", None, None, None, "Trimestre: 2026-1T"], [], [],
            [None] * len(cabecera) + ["EMISOR" if compras else "RECEPTOR"], [*cabecera, "NOMBRE O RAZÓN SOCIAL", "NIF"],
            *([str(n), numero, dia, parte, base, tipo, cuota, operacion, *(["NO"] * compras), *quien] for n, (numero, dia, parte, base, tipo, cuota, operacion, quien) in enumerate(filas, 1)),
            [], [None] * 4 + ["TOTAL"], [None] * 4 + ["BASE IMPONIBLE\nIMPUTABLE", "TIPO IMPUESTO", "IMPUESTO\nIMPUTABLE"], [None] * 4 + ["9.999,00 €", "21% I.V.A.", "2.099,79 €"], []]


@pytest.mark.parametrize("juntos", [False, True])
def test_sus_libros_en_el_formato_antiguo(b, juntos):
    """Los que aún se pueden sacar eligiendo «formato antiguo»: la base y el IVA que traen son lo que se deduce, y no lo de la factura. En hojas aparte o uno detrás de otro."""
    libros = [("Emitidas", libro_antiguo("Facturas Emitidas", [("26-001", "15/01/2026", "100,00%", "1.030,75 €", "21% I.V.A.", "216,46 €", "Nacional", HOTEL),
                                                               ("26-002", "20/02/2026", "100,00%", "800,00 €", "0% I.V.A.", "0,00 €", "Intracomunitaria", FUERA)], False)),
              ("Recibidas", libro_antiguo("Facturas Recibidas", [("IM-1", "16/01/2026", "100,00%", "200,00 €", "21% I.V.A.", "42,00 €", "Nacional", IMPRENTA),
                                                                 ("IM-1", "16/01/2026", "100,00%", "50,00 €", "4% I.V.A.", "2,00 €", "Nacional", IMPRENTA),
                                                                 ("T-5", "21/02/2026", "50,00%", "100,00 €", "21% I.V.A.", "21,00 €", "Nacional", COCHE),
                                                                 ("S-3", "12/03/2026", "100,00%", "500,00 €", "0% I.V.A.", "0,00 €", "Inversión del sujeto pasivo", OBRA)])),
              ("Bienes", libro_antiguo("Amortizaciones", [("MQ-1", "02/03/2026", "100,00%", "4.000,00 €", "21% I.V.A.", "840,00 €", "Nacional", MAQUINAS)]))]
    w = openpyxl.Workbook()
    w.remove(w.active)
    for titulo, filas in [("Libros", [x for _, xs in libros for x in xs])] if juntos else libros:
        h = w.create_sheet(titulo)
        for x in filas:
            h.append(x)
    f = io.BytesIO()
    w.save(f)
    x, p = traida(b, f.getvalue())
    assert x["texto"] == "Libro con 2 facturas emitidas y 4 compras"
    m303 = p["modelos"][0][0]
    assert (m303["07"], m303["09"], m303["59"]) == (1030.75, 216.46, 800)
    assert (m303["12"], m303["13"], m303["30"], m303["31"]) == (500, 105, 4000, 840)
    assert m303["45"] == 42 + 2 + 21 + 105 + 840
    taller = next(x["datos"] for x in b.todas() if x["datos"]["numero_factura"] == "T-5")
    assert (taller["total"], taller["iva"][0]["base"]) == (242, 200)  # la factura entera, de la que se deduce la mitad


def test_lo_que_no_se_entiende_de_su_formato_antiguo_se_dice(b):
    w = openpyxl.Workbook()
    for x in libro_antiguo("Facturas Recibidas", [("A-1", "16/01/2026", "100,00%", "200,00 €", "21% I.V.A.", "42,00 €", "Nacional", IMPRENTA), ("A-2", "17/01/2026", "100,00%", "10,00 €", "Otra tasa", "1,00 €", "Nacional", COCHE)]):
        w.active.append(x)
    f = io.BytesIO()
    w.save(f)
    v = venir.Venida(b)
    v.dejar("libro.xlsx", f.getvalue())
    assert [x["texto"] for x in v.ver()["avisos"] if "no se entiende" in x["texto"]] == [f"Una línea de «libro.xlsx» no se entiende, y no se trae: fila 9 (17/01/2026, A-2, {COCHE[0]}, 10,00 €)."]


def test_lo_anulado_no_cuenta(b):
    """Su «Exportación avanzada» trae el estado de cada factura, y se perdía al ponerla como un libro."""
    f = io.BytesIO(exportacion(EMITIDAS[:2], RECIBIDAS[:1]))
    w = openpyxl.load_workbook(f)
    h = w["Facturas Emitidas"]
    j = next(c.column for c in h[4] if c.value == "ESTADO")
    h.cell(next(i for i in range(5, h.max_row + 1) if h.cell(i, 3).value == "26-002"), j).value = "Anulada"
    f = io.BytesIO()
    w.save(f)
    v = venir.Venida(b)
    v.dejar("exportacion.xlsx", f.getvalue())
    assert v.ver()["ficheros"][0]["texto"] == "Libro con 1 factura emitida y 1 compra" and "26-002" in v.ver()["avisos"][0]["texto"] and "anulada" in v.ver()["avisos"][0]["texto"]


def test_un_excel_cualquiera_no_cambia():
    filas = [["Fecha", "Número", "Concepto", "Importe"], ["10/01/2026", "1", "Algo", 10]]
    assert importar.hojas([("Hoja", filas)]) == [("Hoja", filas)]
    w = openpyxl.Workbook()
    for x in filas:
        w.active.append(x)
    f = io.BytesIO()
    w.save(f)
    assert importar.hojas(f.getvalue())[0][1] == filas
