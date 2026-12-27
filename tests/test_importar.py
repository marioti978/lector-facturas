from datetime import date, datetime

import openpyxl
import pytest

from facturas.bandeja import Bandeja
from facturas.cuentas import preparar
from facturas.importar import NoSeEntiende, actividades, cobro_escrito, con_retencion, cuota_de, de_que_es, hojas, importar, leer_cobros, leer_gastos, leer_libro, unir

TUGESTO = ["Orden", "Número registro", "Fecha", "Nú FRA.", "Cuenta", "NIF/CIF", "Nombre o razón social", "Ingreso computable", "Base", "% IVA",
           "Importe IVA", "Recargo Equivalencia", "% Retención", "Importe Retención", "Importe total"]


def libro(f, filas, cabecera=(TUGESTO,)):
    w = openpyxl.Workbook()
    w.active.append(["Libro registro de ventas e ingresos"])
    for c in cabecera:
        w.active.append(c)
    for x in filas:
        w.active.append(x)
    w.save(f)
    return f


def test_libro_de_tugesto(tmp_path):
    f = libro(tmp_path / "v.xlsx", [
        [1, 27, "12/01/2026", "10078197/26/0001", 70501000, "A17068842", "Codere girona SA  ", 162.89, 162.89, 21, 34.21, "-", "-", "-", 197.1],
        [2, 69, "31/01/2026", "FAC2026/3", 70501000, None, "Genérico", 9959.08, 9959.08, 10, 995.91, None, None, None, 10954.99],
        [3, 70, "02/04/2026", "FAC2026/4", 70501000, None, "Genérico", 100, 100, 10, 10, None, None, None, 110],
        [None, None, None, None, None, None, "Total", None, 10221.97, None, 1040.12]])
    por, malas = leer_libro(f)
    assert malas == [] and sorted(por) == [(2026, 1), (2026, 2)]
    assert por[2026, 1][0] | {} == {"fecha": "2026-01-12", "numero": "10078197/26/0001", "hasta": "", "nif": "A17068842", "nombre": "Codere girona SA",
                                    "base": "162,89", "tipo": "21", "cuota": "34,21", "retencion": ""}


def test_libro_de_hacienda_con_dos_filas_de_titulos(tmp_path):
    titulos = ["Fecha Expedición", "Identificación de la Factura", "", "NIF Destinatario", "Nombre Destinatario", "Base Imponible", "Tipo de IVA",
               "Cuota IVA Repercutida"]
    subtitulos = ["", "Serie", "Número", "Identificación", "", "", "", ""]
    f = libro(tmp_path / "h.xlsx", [["2026-07-03", "", "T1", "", "Ventas del día", "90,91", "10", "9,09"]], (titulos, subtitulos))
    por, _ = leer_libro(f)
    assert [(x["fecha"], x["numero"], x["base"], x["cuota"]) for x in por[2026, 3]] == [("2026-07-03", "T1", "90,91", "9,09")]
    with pytest.raises(NoSeEntiende):
        leer_libro(libro(tmp_path / "mal.xlsx", [[1, 2]], (["Cosa", "Otra"],)))


def test_importar_no_pisa_lo_escrito_ni_lo_presentado(tmp_path):
    (tmp_path / "bar").mkdir()
    b = Bandeja(tmp_path / "bar")
    f = libro(tmp_path / "v.xlsx", [[1, 1, "12/01/2026", "A1", 0, "", "", 100, 100, 21, 21], [2, 2, "12/04/2026", "A2", 0, "", "", 50, 50, 10, 5],
                                    [3, 3, "12/07/2026", "A3", 0, "", "", 10, 10, 10, 1], [4, 4, "", "", 0, "", "", 0, 7, 10, 1]])
    b.cierres = {2026: {3: {"facturas": [], "303": {}, "130": {}}}}
    hechos, saltados, malas = importar(b, f)
    assert hechos == {(2026, 1): 1, (2026, 2): 1} and list(saltados) == [(2026, 3)] and malas == [6]
    assert [(x["t"], x["base"], x["cuota"]) for x in preparar(b, 2026, 2)["ingresos"]] == [(1, 100, 21), (2, 50, 5)]
    hechos, saltados, _ = importar(b, f)
    assert hechos == {} and "ya tiene 1 ingresos" in saltados[2026, 1]
    assert importar(b, f, sustituir=True)[0] == {(2026, 1): 1, (2026, 2): 1}


GASTOS_TUGESTO = ["Orden", "Número registro", "Fecha contabilizado", "Fecha documento", "Fecha guardado", "Nú FRA.", "Cuenta", "NIF/CIF",
                  "Nombre o razón social", "Gasto computable", "Base", "% IVA", "Importe IVA", "Recargo Equivalencia", "% Retención",
                  "Importe Retención", "Importe total"]


def test_gastos_sin_factura_de_tugesto(tmp_path):
    from facturas.importar import leer_gastos

    f = libro(tmp_path / "g.xlsx", [
        [1, 49, "30/01/2026", "30/01/2026", "", None, 64201000, None, "Cuota mensual autónomo. Cuota Mario", 302.6, 302.6],
        [2, 55, "31/01/2026", "31/01/2026", "", "-", 64001001, None, "Nómina. ENERO: APELLIDOS, NOMBRE", 1323, 1323],
        [3, 56, "31/03/2026", "31/03/2026", "", None, 68100000, None, "Amortización inmovilizado", 12.5, 12.5],
        [4, 57, "02/04/2026", "02/04/2026", "", None, 60000000, None, "Algo raro", 10, 10],
        [5, 58, "03/04/2026", "03/04/2026", "", "F-1", 60000000, "B00000018", "Con factura", 50, 50, 21, 10.5]], (GASTOS_TUGESTO,))
    por, malas, sin_tipo, amortizacion = leer_gastos(f)
    assert malas == [] and sin_tipo == [6] and amortizacion == 1 and list(por) == [(2026, 1)]
    assert [(x["concepto"], x["importe"], x["fecha"]) for x in por[2026, 1]] == [("G45", "302,60", "2026-01-30"), ("G04", "1323,00", "2026-01-31")]
    (tmp_path / "bar").mkdir()
    b = Bandeja(tmp_path / "bar")
    assert importar(b, f, lista="otros")[0] == {(2026, 1): 2}
    assert sorted((x["concepto"], x["gasto"]) for x in preparar(b, 2026, 1)["gastos"]) == [("G04", 1323), ("G45", 302.6)]


def test_tipos_de_gasto_desde_el_libro_de_tugesto(tmp_path):
    import openpyxl

    from facturas.bandeja import Bandeja
    from facturas.ejemplo import crear as ejemplo
    from facturas.importar import leer_tipos, poner_tipos

    f = tmp_path / "gastos.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Libro registro compras y gastos"])
    ws.append(["Orden", "Número registro", "Fecha documento", "Nú FRA.", "Cuenta", "NIF/CIF", "Nombre o razón social", "Base", "% IVA"])
    for fila in ((1, 5, "05/01/2026", "A1", 60001000, "B00000018", "Panadería Inventada SL", 200, 4),
                 (2, 6, "06/01/2026", "A2", 62301000, "B00000018", "Panadería Inventada SL", 50, 21),
                 (3, 7, "07/01/2026", "T1", 62801005, "B00000026", "Telefonia Inventada SA", 40, 21),
                 (4, 8, "08/01/2026", "C1", 62601000, "B00000034", "Inventada Payments SL", 3, 21),
                 (5, 9, "31/01/2026", "", 64001001, None, "Nómina enero", 900, 0),
                 (6, 10, "09/01/2026", "Z9", 60001000, "B12345674", "Sin Facturas SL", 10, 10)):
        ws.append(list(fila))
    wb.save(f)
    tipos = leer_tipos(f)
    assert {k: v[1] for k, v in tipos.items()} == {"B00000018": "G01", "B00000026": "G17", "B00000034": "G24", "B12345674": "G01"}
    (tmp_path / "c").mkdir()
    ejemplo(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    hoja = b.hoja(2026)
    hoja["tratos"] = {"B00000026": {"concepto": "G13", "iva": "50", "gasto": "", "base": ""}}  # lo ya escrito no se toca
    b.guardar_hoja(2026, hoja)
    puestos, fuera = poner_tipos(b, 2026, f)
    assert [(n, t) for n, _, t in puestos] == [("B00000034", "G24"), ("B00000018", "G01")] and fuera == ["B12345674"]
    tratos = b.hoja(2026)["tratos"]
    assert tratos["B00000018"]["concepto"] == "G01" and tratos["B00000026"] == {"concepto": "G13", "iva": "50", "gasto": "", "base": ""}


def test_la_retencion_es_su_importe_y_el_tipo_un_porcentaje(tmp_path):
    """En el libro de Tugesto «% Retención» va delante de «Importe Retención»: lo retenido son los euros, no el 15 del tipo. Y una celda
    con formato de porcentaje guarda 0,21 por «21 %»."""
    f = libro(tmp_path / "v.xlsx", [
        [1, 27, "12/01/2026", "F1", 70501000, "A17068842", "Cliente SA", 1000, 1000, 21, 210, "-", 15, 150, 1060],
        [2, 28, "13/01/2026", "F2", 70501000, "A17068842", "Cliente SA", 2000, 2000, 0.21, 420, "-", "15%", "300,00", 2120]])
    por, malas = leer_libro(f)
    assert malas == [] and [(x["tipo"], x["cuota"], x["retencion"]) for x in por[2026, 1]] == [("21", "210,00", "150,00"), ("21", "420,00", "300,00")]


# --- lo que hace falta para venir de otro programa (`venir`) ---

DE_VENTAS = ["Fecha", "Serie", "Número", "NIF", "Cliente", "Base imponible", "% IVA", "Cuota IVA"]


def test_el_mismo_libro_en_excel_en_csv_o_en_una_pagina_web(tmp_path):
    """Cada programa saca sus libros a su manera, y algunos llaman «.xls» a una página web."""
    filas = [["12/01/2026", "FA", "7", "B00000018", "Bar de Cuento SL", "1.000,50", "21", "210,11"], ["13/01/2026", "2026/", "8", "", "Contado", "100,00", "10", "10,00"]]
    en_csv = "\n".join(";".join(f'"{c}"' if "," in c else c for c in x) for x in (DE_VENTAS, *filas)).encode("latin-1")
    pagina = ("<html><body><table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in x) + "</tr>" for x in (DE_VENTAS, *filas)) + "</table></body></html>").encode()
    de = [leer_libro(x)[0][2026, 1] for x in (libro(tmp_path / "v.xlsx", filas, (DE_VENTAS,)), en_csv, pagina)]
    assert de[0] == de[1] == de[2] and [(x["numero"], x["base"], x["cuota"], x["tipo"]) for x in de[0]] == [("FA-7", "1000,50", "210,11", "21"), ("2026/8", "100,00", "10,00", "10")]
    for malo, dice in ((b"PK\x03\x04 roto", "no se puede abrir ese Excel"), (b"%PDF-1.7", "no es un Excel ni un CSV"), (b"\0\1\2", "no es un Excel ni un CSV")):
        with pytest.raises(NoSeEntiende, match=dice):
            hojas(malo)


def test_de_que_es_cada_hoja():
    assert de_que_es("Facturas recibidas", []) == "gastos" and de_que_es("Hoja1", [["Fecha", "Nombre Destinatario"]]) == "ingresos" and de_que_es("Hoja1", [["Fecha", "Base"]]) == ""
    assert de_que_es("Ventas y gastos", []) == ""  # las dos cosas: no lo dice


def test_el_libro_del_iva_y_el_de_ingresos_se_completan(tmp_path):
    """El del IVA dice por qué algo no lleva IVA; el de ingresos, lo que se retuvo y lo que no es una venta."""
    del_iva = leer_libro(libro(tmp_path / "iva.xlsx", [["2026-04-10", "", "F-1", "B00000018", "Colegio SL", 1000, 21, 210, None, None], ["2026-04-11", "", "F-2", "FR11123456782", "Muebles SARL", 500, 0, 0, None, "E5"],
                                                       ["2026-04-12", "", "F-3", "B00000026", "Obra SL", 100, 21, 21, None, None], ["2026-04-12", "", "F-3", "B00000026", "Obra SL", 200, 10, 20, None, None]],
                               (["Fecha Expedición", "Serie", "Número", "NIF", "Nombre", "Base Imponible", "Tipo de IVA", "Cuota IVA", "Importe Retenido", "Operación Exenta"],)))[0]
    del_irpf = leer_libro(libro(tmp_path / "irpf.xlsx", [["2026-04-10", "", "F-1", "", "", 1000, 21, 210, 150], ["2026-04-11", "", "F-2", "", "", 500, 0, 0, 0], ["2026-04-12", "", "F-3", "", "", 300, 0, 0, 45],
                                                         ["2026-04-20", "", "S-1", "", "Ayuntamiento", 800, 0, 0, 0]],
                                (["Fecha Expedición", "Serie", "Número", "NIF", "Nombre", "Base Imponible", "Tipo de IVA", "Cuota IVA", "Importe Retenido"],)))[0]
    for a, z in ((del_iva, del_irpf), (del_irpf, del_iva)):
        x = {(y["numero"], y["base"]): y for y in unir(a, z)[2026, 2]}
        assert x["F-1", "1000,00"]["retencion"] == "150,00" and x["F-1", "1000,00"]["nif"] == "B00000018" and x["F-2", "500,00"].get("causa") == "E5"
    # la retención que uno lleva entera y el otro por tipo de IVA no se cuenta dos veces
    x = [y for y in unir(del_iva, del_irpf)[2026, 2] if y["numero"] == "F-3"]
    assert [(y["base"], y["retencion"]) for y in x] == [("100,00", "45,00"), ("200,00", "")] and len(unir(del_iva, del_irpf)[2026, 2]) == 5
    assert del_iva[2026, 2][0]["retencion"] == ""  # lo leído no cambia


def test_lo_que_dice_el_libro_de_por_que_no_lleva_iva(tmp_path):
    """La ventanilla única (clave 17) y la rectificativa que solo recupera el IVA (R3) son cada una lo suyo, no una venta exenta ni un abono."""
    f = libro(tmp_path / "iva.xlsx", [["2026-04-10", "V-1", "F1", "17", "N2", 300, 0, 0], ["2026-04-11", "R-1", "R3", "01", "S1", -400, 21, -84], ["2026-04-12", "R-2", "R1", "01", "S1", -10, 21, -2.1],
                                      ["2026-04-13", "N-1", "F1", "01", "N2", 50, 0, 0]],
              (["Fecha Expedición", "Número", "Tipo de Factura", "Clave de Operación", "Calificación de la Operación", "Base Imponible", "Tipo de IVA", "Cuota IVA"],))
    assert {x["numero"]: x.get("causa", "") for x in leer_libro(f)[0][2026, 2]} == {"V-1": "OSS", "R-1": "R3", "R-2": "", "N-1": "N2"}


def test_si_un_libro_dice_lo_retenido(tmp_path):
    """El del IVA de Hacienda lleva la columna, vacía siempre: no es que no se retuviera nada."""
    titulos = ["Fecha", "Número", "NIF", "Nombre", "Base imponible", "% IVA", "Cuota", "Importe retención"]
    vacia, llena = ([["10/01/2026", "A-1", "B00000018", "X", 100, 21, 21, n]] for n in ("", 15))
    assert not con_retencion([titulos, *vacia]) and con_retencion([titulos, *llena]) and not con_retencion([["Nada"], ["de", "nada"]])


def test_los_cobros_del_criterio_de_caja(tmp_path):
    """En el libro de Hacienda cada cobro va en su línea, con el total de la factura como referencia: se escriben como los escribiría una persona."""
    titulos = ["Fecha Expedición", "Identificación de la Factura", "NIF", "Nombre", "Clave de Operación", "Base Imponible", "Tipo de IVA", "Cuota IVA", "Cobro (criterio de caja)", "", ""]
    segundos = ["", "Número", "", "", "", "", "", "", "Fecha", "Importe", "Medio Utilizado"]
    f = libro(tmp_path / "caja.xlsx", [["2026-02-10", "F-1", "B00000018", "Colegio SL", "07", 1000, 21, 210, "", "", ""], ["2026-02-10", "F-1", "B00000018", "Colegio SL", "07", "", "", "", "2026-03-01", 605, "01"],
                                       ["2026-02-10", "F-1", "B00000018", "Colegio SL", "07", "", "", "", "2026-05-02", 605, "05"], ["2026-02-11", "F-2", "B00000018", "Colegio SL", "07", 100, 21, 21, "", "", ""],
                                       ["2026-02-12", "F-3", "B00000018", "Colegio SL", "01", 100, 21, 21, "", "", ""]], (titulos, segundos))
    cobros, van = leer_cobros(f, "ingresos")
    k = ("B00000018", "F1", "2026-02-10")
    assert cobros == {k: [("2026-03-01", 605, "01"), ("2026-05-02", 605, "05")]} and van == {k, ("B00000018", "F2", "2026-02-11")}
    assert cobro_escrito(cobros[k], 1210, 1210) == "01/03/2026: 605,00 transferencia; 02/05/2026 domiciliacion"
    assert cobro_escrito(cobros[k][:1], 1210, 1060, "2027-12-31") == "01/03/2026: 530,00 transferencia; 31/12/2027"  # con 150 de retención, se cobra lo demás
    assert cobro_escrito([], 1210, 1210) == ""


def test_las_actividades_que_dice_el_libro(tmp_path):
    f = libro(tmp_path / "h.xlsx", [["2026", "1T", "A", "05", "8621", "2026-01-10", "F-1", 100, 21, 21], ["2026", "1T", "A", 5.0, 862.1, "2026-01-11", "F-2", 100, 21, 21],
                                    ["2026", "1T", "A", "03", 6732.0, "2026-01-12", "F-3", 100, 10, 10], ["2026", "1T", "", "", "", "2026-01-13", "F-4", 100, 10, 10]],
              (["Ejercicio", "Periodo", "Código", "Tipo", "Grupo o Epígrafe del IAE", "Fecha Expedición", "Número", "Base Imponible", "Tipo de IVA", "Cuota IVA"],))
    assert actividades(f) == {("862.1", "A05"): 2, ("673.2", "A03"): 1}  # también si el Excel guarda el epígrafe como el número 862,1


def test_lo_que_calcula_el_programa_no_se_trae(tmp_path):
    """La amortización y lo que ajusta la prorrata al acabar el año salen solos: traídos del libro contaban dos veces."""
    f = libro(tmp_path / "g.xlsx", [["2026-12-31", "", "SF", "AJUSTE PRORRATA DEFINITIVA", 40, "G25"], ["2026-12-31", "", "SF", "Amortización horno", 100, "G31"],
                                    ["2026-12-31", "NOM-12", "SF", "Nóminas de diciembre", 1500, "G04"], ["2026-12-31", "F-9", "F1", "Proveedor", 10, "G01"]],
              (["Fecha Expedición", "Número", "Tipo de Factura", "Nombre Expedidor", "Base Imponible", "Concepto de Gasto"],))
    por, malas, sin_tipo, amortizacion = leer_gastos(f)
    assert [(x["nombre"], x["concepto"], x["importe"]) for x in por[2026, 4]] == [("Nóminas de diciembre", "G04", "1500,00")] and amortizacion == 2 and not malas and not sin_tipo


def test_el_trimestre_presentado_con_otro_programa_si_se_escribe(tmp_path):
    """Es justo lo que falta de él: antes se saltaba como los presentados aquí."""
    (tmp_path / "bar").mkdir()
    b = Bandeja(tmp_path / "bar")
    b.cierres = {2026: {1: {"facturas": [], "303": {}, "130": {}, "externo": True}, 2: {"facturas": [], "303": {}, "130": {}}}}
    f = libro(tmp_path / "v.xlsx", [[1, 1, "12/01/2026", "A1", 0, "", "", 100, 100, 21, 21], [2, 2, "12/04/2026", "A2", 0, "", "", 50, 50, 10, 5]])
    hechos, saltados, _ = importar(b, f)
    assert hechos == {(2026, 1): 1} and saltados == {(2026, 2): "ya está presentado"}


# --- los títulos que pone cada uno ---

LINEAS = [["12/01/2026", "F-1", "B00000018", "Bar SL", 100, 21, 121], ["13/01/2026", "F-2", "00000023T", "Ana", 200, 42, 242], ["14/01/2026", "F-3", "00000023T", "Ana", 50, 5, 55]]


@pytest.mark.parametrize("titulos", [
    ["Fecha", "Nº factura", "CIF/NIF", "Cliente", "Base imponible", "Cuota IVA", "Total"],
    ["F. Factura", "Nº Fra.", "C.I.F.", "Razón social", "B. Imponible", "I.V.A.", "Total Fra."],
    ["Fecha emisión", "Núm", "NIF", "Contacto", "Subtotal", "IVA", "Total"],
    ["FECHA FRA.", "N.º DE FACTURA", "N.I.F.", "NOMBRE Y APELLIDOS / RAZÓN SOCIAL", "BASE IMP.", "IMPORTE I.V.A.", "TOTAL FACTURA"],
    ["Fecha de la factura", "Número de documento", "NIF del cliente", "Nombre del cliente", "Importe sin IVA", "Importe del IVA", "Importe total"]])
def test_los_titulos_de_otros_programas(titulos):
    """«Nº factura», «CIF/NIF», «Base imp.»…: no se entendía ninguno de estos. «IVA» a secas son euros o el tipo, y lo dicen los números."""
    from facturas.del_libro import leer

    por, malas = leer_libro([("Emitidas", [["Mi negocio"], [], titulos, *LINEAS])])
    assert not malas and [(x["numero"], x["nif"], x["nombre"], x["base"], x["tipo"], x["cuota"]) for x in por[2026, 1]] == [
        ("F-1", "B00000018", "Bar SL", "100,00", "21", "21,00"), ("F-2", "00000023T", "Ana", "200,00", "21", "42,00"), ("F-3", "00000023T", "Ana", "50,00", "10", "5,00")]
    compras = leer([("Recibidas", [["Mi negocio"], [], [t.replace("cliente", "proveedor").replace("Cliente", "Proveedor") for t in titulos], *LINEAS])])
    assert [(x["nif"], x["datos"]["emisor"], x["datos"]["total"]) for x in compras["filas"]] == [("B00000018", "Bar SL", 121), ("00000023T", "Ana", 242), ("00000023T", "Ana", 55)]


def test_el_iva_a_secas_puede_ser_el_tipo():
    por = leer_libro([("Ventas", [["Fecha", "Número", "Base", "IVA", "Total"], ["12/01/2026", "1", 200, 21, 242], ["13/01/2026", "2", 100, 0.1, 110]])])[0]
    assert [(x["tipo"], x["cuota"], cuota_de(x)) for x in por[2026, 1]] == [("21", "", 42), ("10", "", 10)]  # la cuota que falta, en blanco: se calcula al leer lo escrito


# de cada venta: base, tipo, cuota, retenido
SUMAS = [(1234.56, 21, 259.26, 185.18), (480, 10, 48, 0), (100, 21, 21, 15), (-200, 21, -42, -30), (40, 10, 4, 6), (120, 0, 0, 0)]


def de_ventas(titulos, de, total=True, quien="Cliente"):
    """Una hoja con esas ventas: `de(base, tipo, cuota, retenido)` da lo que va en las columnas de `titulos`."""
    return [["Fecha", "Nº factura", quien, "NIF", "Base imponible", *titulos, *(["Total"] if total else [])]] + [
        [f"{10 + i}/01/2026", f"F-{i}", "Uno SL", "B00000018", b, *de(b, t, c, r), *([round(b + c - r, 2)] if total else [])] for i, (b, t, c, r) in enumerate(SUMAS)]


def tal_como_se_leen(filas):
    """[(base, IVA, retenido con el signo de la venta)] de una hoja leída como ventas y como compras."""
    from facturas.comprobar import retencion
    from facturas.del_libro import leer

    por, malas = leer_libro([("Ventas", filas)])
    compras = leer([("Compras", filas)])
    assert malas == [] == compras["malas"]
    n = lambda v: float((v or "0").replace(",", "."))
    ventas = [(n(x["base"]), cuota_de(x), n(x["retencion"]) * (-1 if n(x["base"]) < 0 else 1)) for x in por[2026, 1]]
    return ventas, [(sum(l["base"] for l in x["datos"]["iva"]), sum(l["cuota"] for l in x["datos"]["iva"]), retencion(x["datos"])) for x in compras["filas"]]


BIEN = [(b, c, r) for b, _, c, r in SUMAS]


@pytest.mark.parametrize("titulos,de", [
    (["% IVA", "IVA"], lambda t, c: (t, c)), (["Tipo IVA", "IVA"], lambda t, c: (t, c)), (["IVA", "% IVA"], lambda t, c: (c, t)), (["%", "IVA"], lambda t, c: (t, c)), (["Tipo", "Cuota"], lambda t, c: (t, c)),
    (["IVA %"], lambda t, c: (t,)), (["IVA"], lambda t, c: (f"{t}%",)), (["Impuestos"], lambda t, c: (f"IVA {t} %",)), (["% IVA", "Cuota IVA"], lambda t, c: (t / 100, None)), (["IVA (€)"], lambda t, c: (c,)),
    (["% IVA", "IVA"], lambda t, c: (t, 0)), (["Impuesto"], lambda t, c: (t,))])
def test_el_iva_en_euros_en_tanto_por_ciento_o_de_las_dos_maneras(titulos, de):
    """«% IVA» e «IVA» son el tipo y la cuota: la segunda se perdía, cada línea quedaba con su 21 % y cuota 0,00, y el 303 salía a cero sin decirlo."""
    ventas, compras = tal_como_se_leen(de_ventas([*titulos, "Retención"], lambda b, t, c, r: (*de(t, c), r)))
    assert ventas == compras == BIEN


@pytest.mark.parametrize("titulos,de", [
    (["IRPF"], lambda b, r: (f"{r} %",)), (["IRPF"], lambda b, r: (r,)), (["IRPF"], lambda b, r: (r / 100,)), (["IRPF", "Importe IRPF"], lambda b, r: (r, b)), (["% Retención", "Retención"], lambda b, r: (r, b)),
    (["IRPF 15%"], lambda b, r: (b,)), (["Retención (15 %)"], lambda b, r: (-b,)), (["Retención"], lambda b, r: (b,)), (["% IRPF", "IRPF"], lambda b, r: (r, None))])
def test_lo_retenido_en_euros_o_en_tanto_por_ciento(titulos, de):
    """«IRPF: 15 %» se guardaba como 15 € retenidos, y el 130 salía a más del doble."""
    tantos = {1234.56: 15, 480: 0, 100: 15, -200: 15, 40: 15, 120: 0}
    ventas, compras = tal_como_se_leen(de_ventas(["Tipo IVA", "Cuota IVA", *titulos], lambda b, t, c, r: (t, c, *de(r, tantos[b]))))
    assert ventas == compras == BIEN


@pytest.mark.parametrize("filas,iva,retenido", [
    ([(100, 21, 15, 106)], 21, 15), ([(1, .21, .15, 1.06)], .21, .15), ([(40, 4, 6, 38)], 4, 6), ([(40, 4, 0, 41.6)], 1.6, 0), ([(210, 21, 0, 254.1)], 44.1, 0), ([(210, 21, 0, 231)], 21, 0), ([(700, 21, 7, 798)], 147, 49),
    ([(50, 10.5, 7.5, 53), (100, 21, 15, 106)], 31.5, 22.5)])
def test_en_una_factura_pequeña_lo_dice_el_total(filas, iva, retenido):
    """Un 4 en «IVA», con 40 € de base, puede ser el 4 % o 4 € (el 10 %); un 7 en «IRPF», con 700 €, el 7 % o 7 € (el 1 %)."""
    leidas = leer_libro([("V", [["Fecha", "Número", "Base", "IVA", "IRPF", "Total"], *(["12/01/2026", str(i), *x] for i, x in enumerate(filas))])])[0][2026, 1]
    assert (round(sum(map(cuota_de, leidas)), 2), round(sum(float((x["retencion"] or "0").replace(",", ".")) for x in leidas), 2)) == (iva, retenido)


def test_los_titulos_en_dos_filas_con_el_tanto_y_los_euros():
    """«IVA» e «IRPF», cada uno sobre «%» y «Cuota»: la cuota del IRPF parecía otra del IVA, y lo retenido eran 15 €."""
    for cabecera, de in ((["IVA", None, "IRPF", None], lambda b, t, c, r: (t, c, 15 if r else 0, r)), (["IRPF", None, "IVA", None], lambda b, t, c, r: (15 if r else 0, r, t, c))):
        filas = de_ventas(["%", "Cuota", "%", "Cuota"], de)
        ventas, compras = tal_como_se_leen([["Factura", None, "Cliente", None, None, *cabecera, None], *filas])
        assert ventas == compras == BIEN


def test_una_sola_base_y_el_iva_de_cada_tipo_en_su_columna(tmp_path):
    """La base de cada tipo sale de su cuota, y lo que falta hasta la de la factura no llevaba IVA. Lo retenido, una vez, o en cada línea si es un tanto por ciento."""
    cabecera = ["Fecha", "Nº", "Cliente", "NIF", "Base", "IVA 21%", "IVA 10%", "IRPF", "Total"]
    filas = [["12/01/2026", "A-1", "Uno SL", "B00000018", 150, 21, 5, "15%", 153.5], ["13/01/2026", "A-2", "Uno SL", "B00000018", 1234.56, 259.26, None, None, 1493.82],
             ["14/01/2026", "A-3", "Uno SL", "B00000018", 30, 2.1, None, None, 32.1], ["15/01/2026", "A-4", "Uno SL", "B00000018", 25, None, None, None, 25], ["16/01/2026", "A-5", "Uno SL", "B00000018", 10, "?", None, None, 12.1]]
    por, malas = leer_libro(libro(tmp_path / "v.xlsx", filas, (cabecera,)))
    assert [(x["numero"], x["base"], x["tipo"], x["cuota"], x["retencion"]) for x in por[2026, 1]] == [
        ("A-1", "100,00", "21", "21,00", "15,00"), ("A-1", "50,00", "10", "5,00", "7,50"), ("A-2", "1234,56", "21", "259,26", ""), ("A-3", "10,00", "21", "2,10", ""), ("A-3", "20,00", "0", "0,00", ""),
        ("A-4", "25,00", "0", "0,00", "")] and malas == [7]
    # en euros, lo retenido es de la factura entera
    por = leer_libro(libro(tmp_path / "e.xlsx", [["12/01/2026", "A-1", "Uno SL", "B00000018", 150, 21, 5, 22.5, 153.5]], (cabecera,)))[0]
    assert [x["retencion"] for x in por[2026, 1]] == ["22,50", ""]
    # si la columna de un tipo lleva el tipo y no los euros, y si lleva lo de otro
    for celda, bien in ((21, ("21", 210)), (100, ("10", 100))):
        x, = leer_libro(libro(tmp_path / "t.xlsx", [["12/01/2026", "A-1", "Uno SL", "B00000018", 1000, celda, 0]], (["Fecha", "Nº", "Cliente", "NIF", "Base", "IVA 21%", "IRPF"],)))[0][2026, 1]
        assert (x["tipo"], cuota_de(x)) == bien


def test_una_base_de_diez_euros_no_es_un_tipo(tmp_path):
    """La primera factura, debajo de los títulos, con 10 € de base al 10 %: parecía otra fila de títulos («Base 10») y el libro no se entendía."""
    f = libro(tmp_path / "v.xlsx", [["12/01/2026", "F-1", "Uno SL", "B00000018", 10, 10, 1, 11], ["13/01/2026", "F-2", "Uno SL", "B00000018", 200, 21, 42, 242]],
              (["Fecha", "Número", "Cliente", "NIF", "Base imponible", "% IVA", "Importe IVA", "Total"],))
    assert [(x["base"], x["cuota"]) for x in leer_libro(f)[0][2026, 1]] == [("10,00", "1,00"), ("200,00", "42,00")]


def test_el_libro_que_no_dice_el_iva():
    """Si el total es la base y uno de los tipos, es ese; si no se sabe, se dice."""
    from facturas.hoja_propia import Notas

    filas = [["Fecha", "Número", "Cliente", "Base", "Total"], ["12/01/2026", "F-1", "Uno SL", 100, 121], ["13/01/2026", "F-2", "Uno SL", 50, 55], ["14/01/2026", "F-3", "Uno SL", 10, 10]]
    por = leer_libro([("V", filas)], notas := Notas())[0]
    assert [(x["tipo"], x["cuota"]) for x in por[2026, 1]] == [("21", "21,00"), ("10", "5,00"), ("0", "0,00")] and not notas.sin_iva
    filas[1][-1] = 106  # con algo más que el IVA: no se adivina
    por = leer_libro([("V", filas)], notas := Notas())[0]
    assert {x["cuota"] for x in por[2026, 1]} == {"0,00"} and notas.sin_iva == ["V"] and "no tiene ninguna columna con el IVA" in notas.dichas("v.xlsx")[0][1]


@pytest.mark.parametrize("cabecera", [
    (["Fecha", "Nº", "NIF", "Proveedor", "Base 21%", "IVA 21%", "Base 10%", "IVA 10%", "Exento", "Retención", "Base", "Total"],),
    (["Fecha", "Nº", "NIF", "Proveedor", "IVA 21%", "", "IVA 10%", "", "Exento", "Retención", "Base", "Total"], ["", "", "", "", "Base", "Cuota", "Base", "Cuota", "", "", "", ""]),
    (["Fecha", "Nº", "NIF", "Proveedor", "Base imponible al 21 %", "Cuota al 21 %", "10 % Base", "10 % Cuota", "Base exenta", "IRPF", "Base imponible", "Total"],)])
def test_una_columna_para_cada_tipo_de_iva(cabecera):
    """Así lo lleva quien lo hace en una hoja de cálculo: cada factura en una fila, con la base y la cuota de cada tipo en su columna."""
    from facturas.del_libro import leer

    filas = [["12/01/2026", "A-1", "B00000018", "Almacén", 100, 21, 50, 5, None, None, 150, 176], ["13/01/2026", "A-2", "00000023T", "Casero", 1000, 210, None, None, None, 190, 1000, 1020],
             ["14/01/2026", "A-3", "B00000026", "Mezcla", None, None, 10, 1, 5, None, 15, 16], ["", "", "", "TOTAL", 1100, 231, 60, 6, 5, 190, 1165, 1212], ["xx", "A-9", "B00000026", "Mal", 10, 2.1, 5, .5, "", "", 15, 17.6]]

    def en(*titulos):
        from facturas.importar import _por_tipos
        return [("Hoja1", _por_tipos([["Mi negocio"], *titulos, *filas]))]
    compras = leer(en(*cabecera))
    assert [([(y["tipo"], y["base"], y["cuota"]) for y in x["datos"]["iva"]], x["datos"]["retencion"], x["datos"]["total"]) for x in compras["filas"]] == [
        ([(21, 100, 21), (10, 50, 5)], 0, 176), ([(21, 1000, 210)], 190, 1020), ([(10, 10, 1), (0, 5, 0)], 0, 16)]
    assert compras["malas"] == [6 + len(cabecera)] and not compras["dos_veces"]  # la de la fecha que no se entiende, en su fila y una vez
    por, malas = leer_libro(en(*([t.replace("Proveedor", "Cliente") for t in c] for c in cabecera)))
    assert [(x["numero"], x["base"], x["tipo"], x["cuota"], x["retencion"]) for x in por[2026, 1]] == [
        ("A-1", "100,00", "21", "21,00", ""), ("A-1", "50,00", "10", "5,00", ""), ("A-2", "1000,00", "21", "210,00", "190,00"), ("A-3", "10,00", "10", "1,00", ""), ("A-3", "5,00", "0", "0,00", "")]
    assert malas == [6 + len(cabecera)]


def test_lo_vendido_cada_dia_no_lleva_numero_de_factura():
    por, malas = leer_libro([("Caja", [["Fecha", "Base", "IVA", "Total"], ["01/02/2026", 90.91, 9.09, 100], ["02/02/2026", 181.82, 18.18, 200], ["TOTAL", 272.73, 27.27, 300]])])
    assert [(x["fecha"], x["numero"], x["base"], x["tipo"], x["cuota"]) for x in por[2026, 1]] == [("2026-02-01", "", "90,91", "10", "9,09"), ("2026-02-02", "", "181,82", "10", "18,18")] and not malas


def test_un_numero_que_no_es_un_importe_no_se_trae(tmp_path):
    """Una fórmula que se va al infinito, o «VERDADERO» en la columna de la base: esa fila no se entiende, y se dice. Al traerlo, fallaba todo."""
    from facturas.del_libro import leer
    from facturas.importar import leer_libro

    filas = [["03/02/2026", "F-1", "B12345674", "Uno SL", 100, 21, 21], ["04/02/2026", "F-2", "B12345674", "Uno SL", 1e300, 21, 21], ["05/02/2026", "F-3", "B12345674", "Uno SL", True, 21, 21]]
    libro(tmp_path / "x.xlsx", filas, [["Fecha", "Número", "NIF", "Nombre", "Base imponible", "Tipo de IVA", "Cuota IVA"]])
    por, malas = leer_libro(tmp_path / "x.xlsx")[:2]
    assert [x["numero"] for xs in por.values() for x in xs] == ["F-1"] and malas == [4, 5]
    x = leer(tmp_path / "x.xlsx")
    assert [y["numero"] for y in x["filas"]] == ["F-1"] and x["malas"] == [4, 5]


def test_las_fechas_de_un_libro():
    from facturas.importar import _fecha

    for v, f in {"12/03/2026": "2026-03-12", "12/03/26": "2026-03-12", "12.3.98": "1998-03-12", "12/03/2026 0:00:00": "2026-03-12", "2026-03-12T10:15:33": "2026-03-12",
                 datetime(2026, 3, 12, 5): "2026-03-12", "31/02/2026": None, date(1, 1, 1): None, "01/01/0001": None, "": None, None: None, 45000: None,
                 # como al pegar en «Ingresos»
                 "15-ene-26": "2026-01-15", "15 de enero de 2026": "2026-01-15", "5 sept. 2026": "2026-09-05", "jueves, 15 de enero de 2026": "2026-01-15", "30-feb-26": None, "Enero": None,
                 "3 cajas de 2026": None}.items():
        assert _fecha(v) == f, v


def test_los_importes_de_un_libro():
    from facturas.importar import _importe

    for v, n in {"(200,00)": -200, "(1.234,50 €)": -1234.5, "-   €": 0, "- ": 0, "€": 0, "1.234,56\xa0€": 1234.56, "−5,00": -5, "200,00-": -200, "21 %": 21, "(ver nota)": None, "12a": None, "": 0, None: 0}.items():
        assert _importe(v) == n, v


def test_dice_que_titulos_faltan():
    from facturas.del_libro import leer

    with pytest.raises(NoSeEntiende, match="hacen falta al menos la fecha, el número de la factura y la base"):
        leer_libro([("", [["Cosa", "Otra"], [1, 2]])])
    with pytest.raises(NoSeEntiende, match="hacen falta al menos la fecha, el número de la factura, la base y el NIF"):
        leer([("", [["Fecha", "Número", "Proveedor", "Base", "Cuota"], ["12/01/2026", "1", "X", 100, 21]])])


# --- otra vez el mismo libro ---

def venta(dia, numero, base, tipo="21", cuota="", nombre="Uno SL", **k):
    from facturas.apuntes import INGRESO

    return dict.fromkeys(INGRESO, "") | {"fecha": f"2026-{dia}", "numero": numero, "nombre": nombre, "base": base, "tipo": tipo, "cuota": cuota} | k


def test_las_ventas_que_faltan_se_añaden_sin_tocar_las_escritas(tmp_path):
    """Un mes después, el mismo libro con cuatro facturas más no entraba: «ya tiene 1 ingresos escritos»."""
    from facturas.importar import escribir, lo_que_falta

    b = Bandeja(tmp_path / "bar")
    b.guardar_hoja(2026, b.hoja(2026) | {"version": 1, "ingresos": {"2": [venta("04-02", "F-4", "900"), venta("05-05", "", "100,00", nombre=""), venta("05-06", "", "70", nombre="")],
                                                                    "1": [venta("03-31", "F-3", "50", causa="", cobro="02/04/2026")]}})
    libro = {(2026, 2): [venta("04-02", "F-4", "9000,00"), venta("04-03", "F-3", "50,00"), venta("05-05", "F-5", "100,00"), venta("05-06", "", "75,00", nombre=""), venta("05-07", "F-6", "10,00"),
                         venta("05-07", "F-6", "5,00", "10"), venta("05-08", "", "30,00", nombre="")]}
    nuevas, distintas = lo_que_falta(b, libro)[2026, 2]
    assert [(x["numero"], x["base"]) for x in nuevas] == [("F-6", "10,00"), ("F-6", "5,00"), ("", "30,00")]  # la F-5 se había escrito sin su número
    assert distintas == ["Uno SL F-4: aquí 900,00 € y en el libro 9.000,00 €", "Uno SL F-3: aquí del 31/03/2026 y en el libro del 03/04/2026", "lo vendido del 06/05/2026: aquí 70,00 € y en el libro 75,00 €"]
    otras = []
    assert escribir(b, libro, distintas=otras) == ({(2026, 2): 3}, {}) and otras == distintas
    h = b.hoja(2026)["ingresos"]
    assert [(x["fecha"][5:], x["numero"], x["base"]) for x in h["2"]] == [("04-02", "F-4", "900"), ("05-05", "", "100,00"), ("05-06", "", "70"), ("05-07", "F-6", "10,00"), ("05-07", "F-6", "5,00"), ("05-08", "", "30,00")]
    assert h["1"][0]["cobro"] == "02/04/2026"
    # otra vez, nada; y con la casilla, lo del libro, menos la que está en un trimestre que ese libro no trae: quedaba en los dos
    assert escribir(b, libro) == ({}, {(2026, 2): "ya tiene 6 ingresos escritos"})
    assert escribir(b, libro, sustituir=True)[0] == {(2026, 2): 6} and [x["base"] for x in b.hoja(2026)["ingresos"]["2"]][0] == "9000,00"


def test_un_numero_que_se_repite_no_dice_de_que_venta_es(tmp_path):
    """Dos ventas del mismo libro con el mismo número en dos trimestres son dos: la segunda se daba por escrita. Ni la caja de cada día, que pone siempre «TPV», ni quien vuelve al 1 cada mes."""
    from facturas.importar import escribir, las_que_se_quitan

    b = Bandeja(tmp_path / "bar")
    libro = {(2026, 1): [venta("03-31", "TPV", "100,00", nombre=""), venta("03-30", "1", "10,00")], (2026, 2): [venta("04-30", "TPV", "200,00", nombre=""), venta("04-02", "1", "20,00", nombre="Dos SA")]}
    assert escribir(b, libro) == ({(2026, 1): 2, (2026, 2): 2}, {})
    otras = []
    mas = libro | {(2026, 2): [*libro[2026, 2], venta("05-31", "TPV", "300,00", nombre="")], (2026, 3): [venta("07-01", "1", "30,00", nombre="Tres SL")]}
    assert escribir(b, mas, distintas=otras)[0] == {(2026, 2): 1, (2026, 3): 1} and not otras
    assert escribir(b, mas, distintas=otras)[0] == {} and not otras
    # al cambiarlas por las del libro, cada una con lo suyo; la de un día que el libro no trae se quita, y se dice
    h = b.hoja(2026)
    for t, cobro in (("1", "02/04/2026"), ("2", "05/05/2026")):
        next(x for x in h["ingresos"][t] if x["numero"] == "TPV")["cobro"] = cobro
    b.guardar_hoja(2026, h)
    menos = {(2026, 1): mas[2026, 1], (2026, 2): [x for x in mas[2026, 2] if x["fecha"] != "2026-05-31"]}
    assert las_que_se_quitan(b, menos) == {(2026, 2): ["lo vendido TPV, 300,00 €"]} and escribir(b, menos, sustituir=True)[0] == {(2026, 1): 2, (2026, 2): 2}
    escribir(b, {(2026, 4): [venta("10-01", "F-9", "10,00"), venta("10-01", "F-9", "5,00", "10")]})  # una factura de dos tipos de IVA, una vez
    assert las_que_se_quitan(b, {(2026, 4): [venta("10-02", "F-10", "1,00")]}) == {(2026, 4): ["Uno SL F-9, 15,00 €"]}
    assert [(x["numero"], x["base"], x.get("cobro", "")) for t in "12" for x in b.hoja(2026)["ingresos"][t]] == [("1", "10,00", ""), ("TPV", "100,00", "02/04/2026"), ("1", "20,00", ""),
                                                                                                                  ("TPV", "200,00", "05/05/2026")]
    # con la fecha corregida a otro trimestre, y un libro que solo trae ese, no queda en los dos
    otras = []
    assert escribir(b, {(2026, 3): [venta("07-01", "1", "30,00", nombre="Tres SL")], (2026, 4): [venta("10-03", "9", "7,00")]})[0] == {(2026, 4): 1}
    assert escribir(b, {(2026, 3): [venta("09-30", "9", "7,00")]}, sustituir=True, distintas=otras)[0] == {(2026, 3): 0} and otras == ["Uno SL 9: aquí del 03/10/2026 y en el libro del 30/09/2026"]
    b.guardar_hoja(2026, b.hoja(2026) | {"ingresos": {}})
    otras = []
    # la misma factura con la fecha corregida sí es una
    assert escribir(b, {(2026, 3): [venta("07-05", "9", "7,00")]}) == ({(2026, 3): 1}, {})
    assert escribir(b, {(2026, 3): [venta("07-15", "9", "70,00")]}, distintas=otras)[0] == {} and otras == ["Uno SL 9: aquí 7,00 € y en el libro 70,00 €"]


def test_sin_numero_cada_venta_es_la_de_su_dia(tmp_path):
    """Una nueva apuntada antes que la de siempre se tomaba por ella, y la de siempre entraba dos veces."""
    from facturas.importar import escribir

    b, otras = Bandeja(tmp_path / "bar"), []
    escribir(b, {(2026, 2): [venta("05-05", "", "100,00", nombre=""), venta("05-06", "F-6", "40,00")]})
    assert escribir(b, {(2026, 2): [venta("05-05", "", "60,00", nombre=""), venta("05-05", "", "100,00", nombre=""), venta("05-06", "", "40,00")]}, distintas=otras)[0] == {(2026, 2): 1}
    assert sorted(x["base"] for x in b.hoja(2026)["ingresos"]["2"]) == ["100,00", "40,00", "60,00"] and not otras


def test_lo_que_no_dicen_igual_una_venta_y_el_libro():
    from facturas.importar import _dice_otra_cosa

    assert _dice_otra_cosa([venta("04-02", "F", "100", cuota="0,00")], [venta("04-02", "F", "100,00")]) == "aquí 0,00 € de IVA y en el libro 21,00 €"
    assert _dice_otra_cosa([venta("04-02", "F", "100", retencion="15")], [venta("04-02", "F", "100,00")]) == "aquí 15,00 € de retención y en el libro 0,00 €"
    assert _dice_otra_cosa([venta("04-02", "F", "100")], [venta("04-02", "F", "60,00"), venta("04-02", "F", "40,00", nombre="Otro")]) == ""
    # el libro del IVA no dice lo retenido
    assert _dice_otra_cosa([venta("04-02", "F", "100", retencion="15")], [venta("04-02", "F", "100,00")], retiene=False) == ""


def test_al_cambiar_las_ventas_no_se_pierde_lo_que_el_libro_no_dice(tmp_path):
    """Por qué no lleva IVA o cuándo se cobró lo escribió una persona, y su libro no lo dice."""
    from facturas.importar import escribir

    b = Bandeja(tmp_path / "bar")
    b.guardar_hoja(2026, b.hoja(2026) | {"ingresos": {"2": [venta("04-02", "F-4", "900", "0", causa="E5", nif="FR05987654321", cobro="05/05/2026", retencion="9")]}})
    assert escribir(b, {(2026, 2): [venta("04-02", "F-4", "950,00", "0", nombre="")]}, sustituir=True, retiene=False)[0] == {(2026, 2): 1}
    (x,) = b.hoja(2026)["ingresos"]["2"]
    assert [x[c] for c in ("base", "causa", "nif", "nombre", "cobro", "retencion")] == ["950,00", "E5", "FR05987654321", "Uno SL", "05/05/2026", "9"]
    escribir(b, {(2026, 2): [venta("04-02", "F-4", "950,00", "0", causa="N2", nif="B00000018")]}, sustituir=True)  # lo que dice, vale; y si dice lo retenido, que no hay
    (x,) = b.hoja(2026)["ingresos"]["2"]
    assert [x[c] for c in ("causa", "nif", "retencion")] == ["N2", "B00000018", ""]


def test_lo_emitido_con_este_programa_no_se_escribe_otra_vez(tmp_path):
    """Sus propios libros, traídos a la misma carpeta: las ventas emitidas entran solas en el trimestre, y escritas también contaban dos veces."""
    from datetime import date

    from facturas.emitir import Emision
    from facturas.importar import escribir

    b = Bandeja(tmp_path / "bar")
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    e.emitir({"tipo": "F1", "cliente": {"nombre": "Uno SL", "nif": "B00000018", "direccion": "Calle Ficticia, 2, 00000 Ninguna"},
              "lineas": [{"concepto": "Menú", "precio": 100, "tipo": 21}, {"concepto": "Agua", "precio": 10, "tipo": 10}]}, date(2026, 5, 17))
    suya = [venta("05-17", "F2026-00001", "100,00"), venta("05-17", "F2026-00001", "10,00", "10")]
    for sustituir in (False, True):
        assert escribir(b, {(2026, 2): suya}, sustituir=sustituir) == ({}, {(2026, 2): "se han emitido con este programa"})
    otras = []
    assert escribir(b, {(2026, 2): [suya[0] | {"base": "300,00"}, suya[1], venta("05-18", "V-1", "5,00")]}, distintas=otras)[0] == {(2026, 2): 1}
    assert [x["numero"] for x in b.hoja(2026)["ingresos"]["2"]] == ["V-1"] and otras == ["Uno SL F2026-00001: aquí 110,00 € y en el libro 310,00 €"]


def test_los_gastos_que_faltan_solo_si_lo_escrito_vino_del_libro(tmp_path):
    """Sin número no se sabe cuál es cuál: encima de lo escrito a mano, la misma nómina podía entrar dos veces."""
    from facturas.apuntes import OTRO
    from facturas.importar import escribir, lo_que_falta

    def gasto(dia, concepto, importe, nombre=""):
        return dict.fromkeys(OTRO, "") | {"fecha": f"2026-{dia}", "concepto": concepto, "importe": importe, "nombre": nombre}
    b = Bandeja(tmp_path / "bar")
    octubre, noviembre = gasto("10-31", "G45", "300,00"), gasto("11-30", "G45", "300,00")
    assert escribir(b, {(2026, 4): [octubre]}, "otros")[0] == {(2026, 4): 1}
    assert escribir(b, {(2026, 4): [octubre, noviembre]}, "otros") == ({(2026, 4): 1}, {}) and len(b.hoja(2026)["otros"]["4"]) == 2
    b.guardar_hoja(2026, b.hoja(2026) | {"otros": {"4": [gasto("10-30", "G04", "3000", "Las dos nóminas")]}})
    assert lo_que_falta(b, {(2026, 4): [gasto("10-31", "G04", "1500,00", "Ana")]}, "otros") == {(2026, 4): (None, [])}
    assert escribir(b, {(2026, 4): [octubre]}, "otros") == ({}, {(2026, 4): "ya tiene 1 gastos sin factura escritos"})


@pytest.mark.parametrize("total,cuota", [(0, 210), ("", 210), (1210, 210), (1000, 0)])
def test_la_cuota_a_cero_en_todas_las_filas_es_que_no_esta(total, cuota):
    """Hay programas que guardan las fórmulas sin calcular, y el Excel dice 0 en todas: el 303 salía a cero. Si el total es la base, es que de verdad no se cobró."""
    from facturas.importar import cuota_de

    por, _ = leer_libro([("Ventas", [["Fecha", "Número", "Cliente", "Base", "% IVA", "Cuota IVA", "Total"], ["12/01/2026", "1", "Uno SL", 1000, 21, 0, total], ["13/01/2026", "2", "Uno SL", 1000, 21, 0, total]])])
    assert [cuota_de(x) for x in por[2026, 1]] == [cuota, cuota]


def test_la_misma_venta_dos_veces_en_el_libro(tmp_path):
    """Dos filas iguales de la misma factura son una; con otro concepto, o con dos números de registro, no se sabe y quedan las dos."""
    from facturas.hoja_propia import Notas

    def lee(titulos, *filas):
        por, _ = leer_libro([("V", [["Fecha", "Número", "Cliente", "Base", "% IVA", *titulos], *filas])], notas := Notas())
        return len(por[2026, 1]), notas.repetidas
    fila = ["12/01/2026", "F-1", "Uno SL", 100, 21]
    assert lee([], fila, fila) == (1, ["Uno SL F-1"]) and lee([], fila, [*fila[:3], 50, 10]) == (2, [])
    assert lee(["Descripción"], [*fila, "Puerta"], [*fila, "Ventana"]) == (2, []) and lee(["Número registro"], [*fila, 1], [*fila, 2]) == (2, [])
    assert lee([], ["12/01/2026", "", "Uno SL", 100, 21], ["12/01/2026", "", "Uno SL", 100, 21]) == (2, [])  # lo vendido en el día no lleva número


def test_dos_libros_que_no_dicen_lo_mismo():
    otras = []
    unido = unir({(2026, 1): [venta("01-10", "F-1", "900,00")]}, {(2026, 1): [venta("01-10", "F-1", "9000,00"), venta("01-11", "F-2", "10,00")]}, otras)
    assert [x["base"] for x in unido[2026, 1]] == ["900,00", "10,00"] and otras == ["Uno SL F-1: 900,00 € y 9.000,00 €"]
