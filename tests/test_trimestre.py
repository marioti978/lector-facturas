from datetime import date

import openpyxl
import pytest

from facturas.apuntes import de_facturas, leer, limpiar
from facturas.bandeja import Bandeja
from facturas.cuentas import Viejo, año_por_defecto, deshacer_presentado, guardar, por_defecto, presentar, ver
from facturas.ejemplo import crear as ejemplo
from facturas.empezar import vacia
from facturas.libros import avisos, libros
from facturas.trimestre import calcular

NEGOCIO = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
DATOS = {"epigrafe": "6732", "pendiente": 0, "beneficio_anterior": 20000}


def venta(t, base, tipo=10, **k):
    cuota = round(base * tipo / 100, 2)
    return {"t": t, "fecha": f"2026-{3 * t - 2:02d}-15", "numero": f"V{t}-{base}", "hasta": "", "nif": "", "nombre": "", "base": base, "tipo": tipo,
            "cuota": cuota, "ingreso": base, "retencion": 0, "de": "prueba"} | k


def factura(i, dia, iva, nif="B00000018", numero=None, **k):
    d = {"emisor": "Inventada SL", "nif_emisor": nif, "numero_factura": numero or f"N-{i}", "fecha": dia, "recargo": 0, "retencion": 0,
         "iva": [{"tipo": t, "base": b, "cuota": round(b * t / 100, 2)} for t, b in iva]}
    d["total"] = round(sum(l["base"] + l["cuota"] for l in d["iva"]), 2)
    return {"id": i, "fichero": f"{i}.pdf", "estado": "aprobada", "datos": d | k}


def gastos(*f, tratos=None, cerrados=None):
    return de_facturas(f, tratos or {}, 2026, cerrados or {})


def test_303_cada_cosa_en_su_casilla():
    g = gastos(factura("normal", "2026-01-05", [(10, 100), (21, 200)]), factura("abono", "2026-01-06", [(10, -20)]),
               factura("ue", "2026-01-07", [(0, 50)], nif="IE1234567FA"), factura("horno", "2026-01-08", [(21, 4000)], nif="B00000026"),
               factura("coche", "2026-01-09", [(21, 100)], nif="B00000034"), factura("exenta", "2026-01-10", [(0, 80)]),
               factura("otro trimestre", "2026-04-01", [(21, 999)]),
               tratos={("B00000026", ""): {"concepto": "INV", "iva": 100, "gasto": 100}, ("B00000034", ""): {"concepto": "G13", "iva": 50, "gasto": 0}})
    iva, irpf = calcular(2026, 1, [venta(1, 5000), venta(1, -10), venta(1, 40, 0)], g)[0]
    assert {k: iva[k] for k in ("04", "06", "14", "15", "10", "11", "28", "29", "30", "31", "36", "37", "40", "41")} == {
        "04": 5000, "06": 500, "14": -10, "15": -1, "10": 50, "11": 10.5, "28": 400, "29": 62.5, "30": 4000, "31": 840, "36": 50, "37": 10.5, "40": -20, "41": -2}
    assert iva["46"] == round(500 - 1 + 10.5 - 62.5 - 840 - 10.5 + 2, 2) == iva["71"]
    # ni el horno (se amortiza) ni el coche (0 %) son gasto del trimestre; lo exento sí
    assert irpf["01"] == 5030 and round(irpf["02"] - irpf["dificil"], 2) == 100 + 200 - 20 + 50 + 80
    assert [x["de"] for x, _ in iva.lineas["31"]] == ["horno.pdf"]


def test_lo_que_no_llega_a_3005_no_es_bien_de_inversion_para_el_iva():
    """Art. 108.Dos.5.º de la Ley del IVA (500.000 pesetas): se amortiza igual, pero su IVA va con las compras corrientes en el 303, el 390 y
    los libros. Antes iba en las casillas 30 y 31 (y en 50, 51, 613 y 614 del 390), y lo presentado de verdad no lo lleva ahí."""
    from facturas.anual import modelo_390
    from facturas.libros import recibida

    inv = {("B00000026", ""): {"concepto": "INV", "iva": 100, "gasto": 100}, ("IE1234567FA", ""): {"concepto": "INV", "iva": 100, "gasto": 100}}
    g = gastos(factura("horno", "2026-01-08", [(21, 3005.06)], nif="B00000026"), factura("batidora", "2026-01-09", [(21, 3005.05)], nif="B00000026"),
               # una factura con dos tipos cuenta entera, y lo comprado en otro país de la UE, igual
               factura("dos tipos", "2026-01-10", [(21, 3000), (10, 50)], nif="B00000026"), factura("ue poco", "2026-01-11", [(0, 900)], nif="IE1234567FA"),
               factura("ue mucho", "2026-01-12", [(0, 9000)], nif="IE1234567FA"), tratos=inv)
    iva, irpf = calcular(2026, 1, [], g)[0]
    assert {k: iva.get(k) for k in ("28", "29", "30", "31", "36", "37", "38", "39")} == {
        "28": 3005.05, "29": 631.06, "30": round(3005.06 + 3050, 2), "31": round(631.06 + 630 + 5, 2), "36": 900, "37": 189, "38": 9000, "39": 1890}
    assert irpf["02"] == 0 and all(x["inversion"] and not x["gasto"] for x in g)  # ninguno es gasto de golpe: se amortizan todos
    m = modelo_390(2026, [], g)
    assert {k: m.get(k) for k in ("48", "50", "605", "613", "56", "58", "597")} == {
        "48": 3005.05, "50": round(3005.06 + 3050, 2), "605": 3005.05, "613": round(3005.06 + 3000, 2), "56": 900, "58": 9000, "597": None}
    assert [recibida(x, 2026, "", 1)["inversion"] for x in g] == ["S", "N", "S", "S", "N", "S"]


@pytest.mark.parametrize("iva, parte, deducible, gasto", [
    (100, 100, 21, 100), (0, 100, 0, 121),  # un tique sin el NIF: su IVA no se deduce, pero se ha pagado
    (50, 100, 10.5, 110.5), (50, 50, 10.5, 50), (0, 50, 0, 60.5), (100, 50, 21, 50), (0, 0, 0, 0)])
def test_el_iva_que_no_se_deduce_de_un_gasto_tambien_es_gasto(iva, parte, deducible, gasto):
    """Forma parte de lo que cuesta (norma 12.ª del Plan General de Contabilidad), como ya se hacía con los bienes y con la prorrata. Antes, con «0 % de
    IVA y 100 % de gasto», ese IVA no se deducía ni contaba como gasto: el 130 y la renta salían más altos."""
    x, = gastos(factura("a", "2026-01-05", [(21, 100)]), tratos={("B00000018", ""): {"concepto": "G19", "iva": iva, "gasto": parte}})
    assert (x["deducible"], x["gasto"]) == (deducible, gasto)


def test_un_tique_sin_el_nif_del_negocio_es_gasto_entero():
    """Su IVA no se deduce diga lo que diga «Tipo de gasto», y no es una compra exenta: en el 390, su base va en la 232 (IVA soportado que no se deduce) y no en la 230. El que no lo
    lleva aparte no va en ninguna, porque no se sabe cuánta es."""
    from facturas.anual import modelo_390
    from facturas.isp import avisos as de_isp

    trato = {("B00000018", ""): {"concepto": "G03", "iva": 100, "gasto": 50}}
    f = factura("tique", "2026-01-05", [(21, 100)], tique=True), factura("sin separar", "2026-01-06", [], nif="", total=10, tique=True), factura("con su nif", "2026-01-07", [(21, 100)], nif="B00000026")
    g = gastos(*f, tratos=trato)
    assert [(x["deducible"], x["gasto"], bool(x.get("tique"))) for x in g] == [(0, 60.5, True), (0, 10, True), (21, 100, False)]
    m = modelo_390(2026, [], g)
    assert (m.get("230"), m["232"], m["49"]) == (None, 100, 21) and de_isp(1, g) == []
    # lo comprado a otro país de la UE lo declara quien compra: decir que es un tique no lo cambia
    x, = gastos(factura("ue", "2026-01-07", [(0, 50)], nif="IE1234567FA", tique=True))
    assert (x["clave"], x["cuota"], x["deducible"]) == ("09", 10.5, 10.5)


def test_en_los_libros_un_tique_no_es_una_factura_completa():
    """Iban todos como «F1», que es la que lleva el NIF de quien compra. La que no lo lleva y suma más de lo que puede una simplificada, sí: el validador de la AEAT no la admite como «F2»."""
    from facturas.libros import recibida
    from facturas.sii import recibidas

    f = (factura("tique", "2026-01-05", [(10, 20), (21, 10)], tique=True), factura("vuelta", "2026-01-06", [(21, -10)], tique=True), factura("grande", "2026-01-07", [(21, 2400), (10, 100)], tique=True),
         factura("completa", "2026-01-08", [(21, 100)]), factura("abono", "2026-01-09", [(21, -100)]))
    g = gastos(*f)
    assert [recibida(x, 2026, "", 1)["factura"] for x in g] == ["F2", "F2", "R5", "F1", "F1", "F1", "R4"] and [recibida(x, 2026, "", 1)["deducible"] for x in g] == [0, 0, 0, 0, 0, 21, -21]
    assert {r["numero"]: dict(r["contenido"])["FacturaRecibida"][0] for r in recibidas(g)[0]} == {
        "N-tique": ("TipoFactura", "F2"), "N-vuelta": ("TipoFactura", "R5"), "N-grande": ("TipoFactura", "F1"), "N-completa": ("TipoFactura", "F1"), "N-abono": ("TipoFactura", "R4")}


def test_el_iva_negativo_se_arrastra():
    m = calcular(2026, 3, [venta(2, 1000), venta(3, 5000)], gastos(factura("a", "2026-01-05", [(21, 1000)])), pendiente=30)
    assert [x["71"] for x, _ in m] == [-210, 0, 360]
    assert [x["87"] for x, _ in m] == [30, 140, 0]


def test_130_es_desde_enero_y_resta_lo_pagado():
    m = [x for _, x in calcular(2026, 4, [venta(t, 10000, retencion=100) for t in (1, 2, 3, 4)], [], beneficio_anterior=9500)]
    assert [x["dificil"] for x in m] == [500, 1000, 1500, 3000]  # en el 4.º de 2026, el 10 % con tope de 3.000
    assert m[0]["07"] == 1800 and m[0]["19"] == 1725
    assert m[1]["05"] == 1800 and m[1]["19"] == round(19000 * .2 - 1800 - 200 - 75, 2)


def test_130_negativo_se_resta_despues():
    """Un trimestre sin beneficio no devuelve, pero su rebaja (casilla 13) queda para restarla luego."""
    m = [x for _, x in calcular(2026, 3, [venta(2, 1000), venta(3, 9000)], gastos(factura("a", "2026-01-05", [(0, 500)])), beneficio_anterior=5000)]
    assert [x["19"] for x in m][:2] == [-100, -5] and m[1]["15"] == 0
    assert m[2]["15"] == 105 and m[2]["19"] == round(m[2]["07"] - 205, 2)


def test_ano_sin_reglas():
    with pytest.raises(ValueError, match="2028"):
        calcular(2028, 1, [], [])


def test_la_que_llega_tarde_va_al_trimestre_abierto():
    f = factura("a", "2026-02-01", [(21, 100)]), factura("tarde", "2026-03-20", [(21, 50)])
    g = {x["id"]: x for x in gastos(*f, cerrados={1: {"a"}})}
    assert g["a"]["t"] == 1 and not g["a"]["tarde"]
    assert g["tarde"]["t"] == 2 and g["tarde"]["tarde"] and g["tarde"]["recibida"] == "2026-04-01"


def test_avisos():
    f = [factura("a", "2026-01-05", [(21, 100)], numero="X-1"), factura("b", "2026-01-09", [(21, 100)], numero="Y-9"),
         factura("c", "2026-01-30", [(21, 100)], numero="Z-9"), factura("d", "2026-01-09", [(21, 7)]) | {"estado": "revisar"}]
    textos = " | ".join(x for _, x in avisos(2026, 1, f, [venta(1, 5, numero="F1"), venta(1, 6, numero="F1")], gastos(*f), DATOS | {"epigrafe": ""}))
    f += [factura("sin dia", "", [(21, 1)]), factura("sin desglose", "2026-02-02", [], total=9)]
    textos += " | ".join(x for _, x in avisos(2026, 1, f, [], gastos(*f), DATOS))
    for t in ("sin fecha, que no están en ningún trimestre (1): sin dia.pdf", "no se deduce nada (1): sin desglose.pdf", "d.pdf", "X-1 (05/01/2026) y Y-9 (09/01/2026)", "tipo de gasto", "F1 está apuntado 2 veces", "epígrafe"):
        assert t in textos
    assert "Z-9" not in textos


INGRESO = {"fecha": "2026-04-30", "base": "1.234,50", "tipo": "10"}


def crudo(ingresos=(), otros=(), tratos=None, **datos):
    return {"ingresos": list(ingresos), "otros": list(otros), "tratos": tratos or {}, "datos": datos}


def hoja(t, c):
    x = limpiar(c)
    return x | {"ingresos": {str(t): x["ingresos"]}, "otros": {str(t): x["otros"]}}


def test_lo_escrito_a_mano():
    i, o, t, d, e = leer(hoja(2, crudo([INGRESO, {}, {**INGRESO, "base": "1.100", "cuota": "0"}], [{"fecha": "2026-06-30", "concepto": "G45", "importe": 300}],
                                       {"B00000018": {"concepto": "G01", "iva": "50"}, "B00000018|X1": {"concepto": "INV"}}, epigrafe="673.2", beneficio_anterior="9.000")), 2026)
    assert [(x["t"], x["base"], x["cuota"]) for x in i] == [(2, 1234.5, 123.45), (2, 1100, 0)] and (o[0]["concepto"], o[0]["gasto"]) == ("G45", 300)
    assert t == {("B00000018", ""): {"concepto": "G01", "iva": 50, "gasto": 100, "base": None, "uso": ""},
                 ("B00000018", "X1"): {"concepto": "INV", "iva": 100, "gasto": 100, "base": None, "uso": ""}}
    assert d == {"epigrafe": "6732", "actividad": "", "pendiente": 0, "beneficio_anterior": 9000, "devolucion": "", "recargo": False, "simplificado": False, "modulos": False, "normal": False, "md": None,
                 "exento": False, "agricola": False, "sin_303": False, "vivienda": False, "inicio": None, "primero": 1, "cese": None, "ultimo": 4,
                 "anual": False, "cifra_negocios": None, "cuota_referencia": None, "pagos_130": "", "prorrata": "", "prorrata_cambio": "",
                 "prorrata_provisional": None, "prorratas_anteriores": {}, "criterio_caja": False, "sii_motivo": "", "sii_entregas": False, "sii": None, "mensual": None, "sociedad": False, "atribucion": False, "participes": [], "patrimonial": False, "nueva_creacion": False, "capital": None, "incn_anterior": None, "bases_negativas": None, "base_202_1p": None, "base_202": None, "constitucion": None, "capitalizacion": False, "modalidad_202": "", "incremento_fp": None, "plantilla": None, "plantilla_antes": None, "capitalizacion_pendiente": None, "bonificaciones": None, "deducciones": None, "deducciones_pendientes": None, "nivelacion": False, "nivelacion_pendiente": None, "nivelacion_año": None, "discapacidad_33": None, "discapacidad_65": None, "donativos": None, "donativos_recurrentes": None, "donativos_pendientes": None, "donativos_base_pendiente": None}
    assert [(x["campo"], x["fila"], x["grave"], x["texto"]) for x in e] == [("cuota", 1, False, "no es el 10 % de la base (110,00 €)")]  # vale, pero se dice


def test_un_importe_sin_signo_escrito_en_negativo_no_cuenta_y_se_dice():
    """Las bases negativas pendientes escritas «-5.000» no se compensaban y nadie lo decía; lo que quedó a compensar del IVA escrito en
    negativo se sumaba a lo que había que pagar. Los importes que se escriben sin signo, en negativo, no cuentan y se avisa."""
    *_, d, e = leer(hoja(2, crudo([INGRESO], [], {}, pendiente="-500", forma="sociedad", bases_negativas="-5.000", capital="3.000",
                                  incremento_fp="-200", beneficio_anterior="-1.000")), 2026)
    assert sorted(x["campo"] for x in e) == ["bases_negativas", "pendiente"] and all(x["grave"] and "sin signo" in x["texto"] for x in e)
    assert (d["pendiente"], d["bases_negativas"], d["capital"]) == (0, None, 3000)
    assert (d["incremento_fp"], d["beneficio_anterior"]) == (-200, -1000)  # estos sí pueden ser negativos


@pytest.mark.parametrize("cambio, campo", [({"base": "doce"}, "base"), ({"base": ""}, "base"), ({"fecha": "2025-04-01"}, "fecha"), ({"fecha": "2026-07-01"}, "fecha"),
                                           ({"fecha": ""}, "fecha"), ({"tipo": "12"}, "tipo"), ({"tipo": ""}, "tipo"), ({"cuota": "x"}, "cuota")])
def test_lo_que_no_se_entiende_no_cuenta(cambio, campo):
    i, *_, e = leer(hoja(2, crudo([{**INGRESO, "numero": "1"} | cambio])), 2026)
    assert i == [] and [(x["campo"], x["fila"], x["grave"]) for x in e] == [(campo, 0, True)]


def test_una_cuota_que_no_puede_ser(tmp_path):
    """Con el 0 % y una cuota escrita (en lo exento, basta con no poner el tipo), ni el trimestre ni el inicio se podían abrir: «no hay
    casilla para un IVA del 0 %», y sin la pantalla no había forma de arreglarlo. Una línea así no cuenta y se señala."""
    from facturas.cuentas import guardar, ver

    def mirar(cambio, **suyos):
        i, *_, e = leer(hoja(2, crudo([{**INGRESO, "base": "1000"} | cambio], **suyos)), 2026)
        return [x["cuota"] for x in i], [(x["campo"], x["grave"], x["texto"].split(":")[0]) for x in e]

    sin_cuota = ("cuota", True, "con el 0 % no hay cuota")
    assert mirar({"tipo": "0", "cuota": "210"}) == ([], [sin_cuota]) == mirar({"tipo": "", "cuota": "210"}, regimen_iva="exento")
    assert mirar({"cuota": "-100"}) == ([], [("cuota", True, "la base y la cuota tienen que llevar el mismo signo")])
    assert mirar({"cuota": "210"}) == ([210], [("cuota", False, "no es el 10 % de la base (100,00 €)")])  # cuenta, pero se señala
    assert mirar({"cuota": "100,3"}) == ([100.3], []) == mirar({"cuota": "100,30 €"})  # la suma de los tiques de un día
    assert all([x[:2] for x in mirar({"base": n})[1]] == [("base", True)] for n in ("9" * 13, "9" * 400))  # una tecla que se quedó pulsada
    b = Bandeja(tmp_path)
    guardar(b, 2026, 2, 0, crudo([{**INGRESO, "tipo": "0", "cuota": "210"}]))
    assert ver(b, 2026, 2)["errores"][0]["texto"].startswith("con el 0 % no hay cuota")


def test_un_porcentaje_mal_escrito_no_deduce():
    _, _, t, _, e = leer(hoja(2, crudo(tratos={"B00000018": {"concepto": "G01", "iva": "5o"}})), 2026)
    assert t["B00000018", ""]["iva"] == 0 and e[0]["campo"] == "iva"


def test_trimestre_por_defecto():
    assert [por_defecto(date(*x)) for x in ((2026, 10, 5), (2026, 11, 5), (2026, 1, 9), (2027, 1, 9), (2027, 6, 1))] == [(2026, 3), (2026, 4), (2025, 4), (2026, 4), (2027, 2)]
    # el 30 de enero de 2027 es sábado: el último día del 4.º trimestre es el lunes 1 de febrero, y ese día se abría ya el siguiente
    assert [por_defecto(date(2027, 2, d)) for d in (1, 2)] == [(2026, 4), (2027, 1)]


def test_el_año_que_se_abre(tmp_path):
    """En febrero, con el 347 y la renta del año anterior por hacer, «Año» y «Contabilidad» se abrían ya en el nuevo, que no tiene nada."""
    b = Bandeja(tmp_path / "c")
    dias = [date(2027, 1, 9), date(2027, 2, 10), date(2027, 6, 30), date(2027, 7, 1), date(2027, 12, 1)]
    assert [año_por_defecto(b, d) for d in dias] == [2026, 2027, 2027, 2027, 2027]  # sin nada del anterior (empieza este año)
    b.guardar_hoja(2026, vacia() | {"version": 1})
    assert [año_por_defecto(b, d) for d in dias] == [2026, 2026, 2026, 2027, 2027]


def test_libros_como_los_pide_hacienda(tmp_path):
    """Comprobado con el validador público: cabecera en dos filas, hojas con ese nombre y lo que no lleva factura, solo en el de IRPF."""
    nomina = {"t": 1, "fecha": "2026-01-31", "recibida": "2026-01-31", "numero": "", "nif": "", "nombre": "Nómina", "base": 900, "tipo": 0, "cuota": 0,
              "deducible": 0, "gasto": 900, "retencion": 0, "concepto": "G04", "sin_factura": True, "de": "x"}
    g = gastos(factura("a", "2026-01-05", [(10, 100), (21, 200)]), factura("b", "2026-05-05", [(10, 1)]), tratos={("B00000018", ""): {"concepto": "G01", "iva": 100, "gasto": 100}})
    iva, irpf = libros(tmp_path, NEGOCIO, 2026, 1, [venta(1, 5000)], g + [nomina], "6732")
    assert (iva.name, irpf.name) == ("202600000001RCBar de Ejemplo.xlsx", "202600000001RDBar de Ejemplo.xlsx")
    hojas = {ws.title: ws for f in (iva, irpf) for ws in openpyxl.load_workbook(f)}
    assert {k: (ws.max_row - 2, ws.max_column) for k, ws in hojas.items()} == {"EXPEDIDAS": (1, 36), "RECIBIDAS": (2, 42), "INGRESOS": (1, 36), "GASTOS": (3, 42)}
    r, n = hojas["RECIBIDAS"], hojas["GASTOS"]
    assert [r[c].value for c in ("F3", "N3", "N4", "R3", "AA3", "AB3", "AC3", "AD3")] == ["F1", "1", "1", "B00000018", 100, 10, 10, 10]
    assert r["G3"].value is None and n["G3"].value == "G01" and n["T3"].value is None
    assert [n[c].value for c in ("F5", "G5", "H5", "R5")] == ["SF", "G04", 900, None]


def test_un_ingreso_escrito_dos_veces_se_dice(tmp_path):
    """Pegar dos veces la misma hoja de Excel doblaba los ingresos y el IVA sin decir nada."""
    b = Bandeja(tmp_path)
    una = {"fecha": "2026-02-10", "numero": "A-1", "nif": "B00000018", "nombre": "Cliente", "base": "100", "tipo": "21"}
    avisos = lambda t: [a["texto"] for a in ver(b, 2026, t)["avisos"] if "«Ingresos»" in a["texto"] and ("dos veces" in a["texto"] or "distintas" in a["texto"])]  # noqa: E731
    guardar(b, 2026, 1, 0, crudo([una, {**una, "base": "50", "tipo": "10"}, {**una, "numero": "", "base": "5"}, {**una, "numero": "", "base": "5"}]))
    assert avisos(1) == []  # una factura con dos tipos de IVA; y dos ventas iguales sin número pueden ser dos
    guardar(b, 2026, 1, 1, crudo([una, una, {**una, "numero": "A-2"}]))
    (dos,) = avisos(1)
    assert dos.startswith("Esta factura está dos veces en «Ingresos», con el mismo día e importe: A-1.") and avisos(2) == []
    guardar(b, 2026, 1, 2, crudo([una]))
    guardar(b, 2026, 2, 3, crudo([{**una, "fecha": "2026-05-03", "nif": "B00000026"}]))
    assert [a[:45] for a in avisos(2)] == ["Un número lo llevan dos facturas distintas en"] == [a[:45] for a in avisos(1)] and avisos(3) == []


def test_las_columnas_que_se_usan_salen_siempre(tmp_path):
    """«Hasta el número» y «Retención» no caben en un portátil y casi nadie las usa: la pantalla las esconde vacías, salvo si aquí se usan."""
    b = Bandeja(tmp_path)
    linea = {"fecha": "2026-02-10", "numero": "1", "nif": "B00000018", "nombre": "Cliente", "base": "100", "tipo": "21"}
    guardar(b, 2026, 1, 0, crudo([linea]))
    assert ver(b, 2026, 2)["usadas"] == []
    guardar(b, 2026, 1, 1, crudo([{**linea, "retencion": "15"}]))
    assert ver(b, 2026, 2)["usadas"] == ["retencion"] == ver(b, 2027, 1)["usadas"]  # en otro trimestre, o el año pasado
    guardar(b, 2026, 2, 2, crudo(sii="4"))
    assert ver(b, 2026, 3)["usadas"] == ["hasta", "retencion"]  # el SII pide el último número de un resumen de tiques


def test_guardar_ver_y_cerrar(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    guardar(b, 2026, 1, 0, crudo([{"fecha": "2026-01-31", "base": "1000", "tipo": "10"}]))
    with pytest.raises(Viejo):  # otra ventana con lo de antes
        guardar(b, 2026, 1, 0, crudo())
    v = ver(b, 2026, 1)
    assert v["ingresos"][0]["base"] == "1000" and v["version"] == 1 and v["proveedores"]
    iva = {c["casilla"]: c for c in v["modelos"][0]["casillas"]}
    assert iva["06"]["importe"] == 100 and iva["29"]["lineas"][0]["id"]
    presentar(b, 2026, 1)
    assert list(b.cierres[2026]) == [1] and b.cierres[2026][1]["facturas"]
    guardar(b, 2026, 1, 1, crudo([{"fecha": "2026-01-31", "base": "2000", "tipo": "10"}, {"fecha": "", "base": "5", "tipo": "10"}]))
    textos = " ".join(a["texto"] for a in ver(b, 2026, 2)["avisos"])
    assert "Del 1.º trimestre, ya presentado, ahora no salen igual el 303 (" in textos and "líneas del 1T con algo mal escrito" in textos
    presentar(b, 2026, 2)
    with pytest.raises(ValueError):
        deshacer_presentado(b, 2026, 1)
    deshacer_presentado(b, 2026, 2)
    assert list(b.cierres[2026]) == [1]


def test_orden(tmp_path, monkeypatch, capsys):
    from facturas import __main__ as m
    ejemplo(tmp_path)
    monkeypatch.setattr("sys.argv", ["facturas", "trimestre", str(tmp_path), "1T2026", "--presentado"])
    m.main()
    assert "Marcado como presentado" in capsys.readouterr().out and len(list((tmp_path / "trimestres").iterdir())) == 3

    # con otro anterior sin marcar no sigue si no se le dice; y el 390, en el 4.º, se nombra y se marca aparte
    def orden(*args):
        monkeypatch.setattr("sys.argv", ["facturas", "trimestre", str(tmp_path), *args])
        m.main()
        return capsys.readouterr().out

    b = Bandeja(tmp_path)
    with pytest.raises(SystemExit, match="El 2T y el 3T de 2026 no constan como presentados .* --con-los-de-antes"):
        orden("4T2026", "--presentado")
    assert sorted(b.cierres[2026]) == [1]
    dicho = orden("4T2026", "--presentado", "--con-los-de-antes")
    assert "390, el resumen del IVA del año: " in dicho and "El 390 queda por marcar" in dicho and sorted(b.cierres[2026]) == [1, 2, 3, 4] and not b.otros_presentados
    assert "Marcado también el 390" in orden("4T2026", "--presentado", "--con-390") and list(b.otros_presentados[2026]) == ["390"]  # y después, él solo
    with pytest.raises(SystemExit, match="ya estaba marcado"):
        orden("4T2026", "--presentado", "--con-390")
    b.otros_presentados = {}
    deshacer_presentado(b, 2026, 4)
    assert "queda por marcar" not in orden("4T2026", "--presentado", "--con-390") and list(b.otros_presentados[2026]) == ["390"]
    b.cierres, b.otros_presentados = {2026: {4: b.cierres[2026][4]}}, {}  # con el 4.º marcado y otros de antes sin marcar, solo el 390: los demás no se han nombrado
    assert "Marcado también el 390" in orden("4T2026", "--presentado", "--con-390") and list(b.cierres[2026]) == [4] and list(b.otros_presentados[2026]) == ["390"]


def test_recibo_de_prestamo_avisa_de_los_intereses():
    f = factura("prestamo", "2026-01-05", [], nif="A11111119")
    f["datos"] |= {"emisor": "Banco Inventado SA", "total": 500}
    f["fichero"] = "2026-01-05_Banco-Inventado_cuota-prestamo.pdf"
    seguro = factura("seguro", "2026-01-06", [], nif="A11111119")
    seguro["datos"] |= {"emisor": "Banco Inventado SA", "total": 90}
    seguro["fichero"] = "2026-01-06_Banco-Inventado_SEGURO-NEGOCIO.pdf"
    g = gastos(f, seguro)
    a = [x for _, x in avisos(2026, 1, [f, seguro], [venta(1, 100)], g, DATOS)]
    assert any("intereses" in x and "cuota-prestamo" in x for x in a)
    assert any("sin desglose de IVA" in x and "SEGURO" in x and "prestamo" not in x for x in a)


def test_solo_una_parte_de_la_factura():
    """Telefónica: la factura trae la fibra del bar y móviles de casa; solo cuenta la base de la fibra, con su IVA."""
    _, _, t, _, e = leer(hoja(2, crudo(tratos={"B00000018": {"concepto": "G16", "base": "31,40"}, "B00000026": {"base": "-3"}})), 2026)
    assert t["B00000018", ""]["base"] == 31.40 and t["B00000026", ""]["base"] == 0 and [x["campo"] for x in e] == ["base"]
    g = gastos(factura("marzo", "2026-03-01", [(21, 43.80)]), factura("mayo", "2026-05-01", [(21, 44.26)]), factura("poca", "2026-06-01", [(21, 20)]),
               tratos={("B00000018", ""): {**t["B00000018", ""], "iva": 100, "gasto": 100}})
    assert [(x["base"], x["cuota"], x["deducible"], x["gasto"]) for x in g] == [(31.40, 6.59, 6.59, 31.40)] * 2 + [(20, 4.2, 4.2, 20)]


def test_solo_una_parte_por_su_nombre(tmp_path):
    """Una aseguradora: un recibo con varios seguros y solo uno del bar. Lo que vale cambia de un año a otro: se busca en cada recibo."""
    from facturas.apuntes import parte_de

    texto = ("NÚMERO CONTRACTE  IMPORT TOTAL\n9690  350,31 EUR\n\nSEGUROS INVENTADOS NEGOCIO\nBéns  Prima neta  56,64\n  IMPORT TOTAL  58,85\n\n"
             "PROTECCIÓ AUTÒNOMS VIDA\n  IMPORT TOTAL  134,18\n")
    assert parte_de(texto, "seguros  inventados negocio") == 58.85 and parte_de(texto, "Otra Aseguradora") is None
    _, _, t, _, e = leer(hoja(2, crudo(tratos={"A11111119": {"concepto": "G20", "base": "SEGUROS INVENTADOS NEGOCIO"}})), 2026)
    assert t["A11111119", ""]["base"] == "SEGUROS INVENTADOS NEGOCIO" and e == []
    seguro = lambda i, dia: factura(i, dia, [(0, 350.31)], nif="A11111119")
    g = gastos(seguro("enero", "2026-01-31"), seguro("perdido", "2026-02-28"), tratos=t)
    assert [(x["base"], x["gasto"]) for x in gastos(seguro("enero", "2026-01-31"), tratos=t)] == [(0, 0)]  # sin el texto, nada
    g = de_facturas([seguro("enero", "2026-01-31"), seguro("perdido", "2026-02-28")], t, 2026, {}, {"enero": 58.85, "perdido": None})
    assert [(x["base"], x["gasto"]) for x in g] == [(58.85, 58.85), (0, 0)]


def test_303_ventas_sin_iva_segun_su_causa():
    ventas = [venta(1, 1000), venta(1, 80, 0, causa="E2", numero="F1"), venta(1, 20, 0, causa="E4", numero="F2"),
              venta(1, 300, 0, causa="E5", nif="FR11123456782", pais="FR", numero="F3"),
              venta(1, 50, 0, causa="N2", nif="DE123456789", pais="DE", numero="F4"), venta(1, 70, 0, causa="N2", nif="US1", pais="US", numero="F5"),
              venta(1, 15, 0, causa="E1", numero="F6"), venta(1, 25, 0, causa="N1", numero="F7"), venta(1, -5, 0, causa="E2", numero="F8"),
              venta(2, 999, 0, causa="E2", numero="F9")]
    iva = calcular(2026, 1, ventas, [])[0][0]
    assert (iva["59"], iva["60"], iva["120"]) == (350, 95, 70)
    assert iva["71"] == iva["27"] == 100  # lo que no lleva IVA no cambia el resultado
    assert [x["numero"] for x, _ in iva.lineas["60"]] == ["F1", "F2", "F8"]
    a = avisos(2026, 1, [], ventas, [], DATOS)
    assert ("ojo", "Ventas exentas o no sujetas que no van en ninguna casilla del 303 (no cambian el resultado): F6, F7.") in a


def test_la_retencion_de_una_rectificativa_resta():
    """Un abono a un cliente que retiene devuelve también la retención: en el 130 resta de lo retenido, aunque se escriba en positivo."""
    for escrita in ("-30", "30"):
        i, *_ = leer(hoja(4, crudo([{"fecha": "2026-12-20", "numero": "R1", "base": "-200", "tipo": "21", "retencion": escrita}])), 2026)
        assert i[0]["retencion"] == -30
    f = factura("abono", "2026-12-20", [], retencion=15, total=-85)
    assert gastos(f)[0]["retencion"] == -15 and gastos(f)[0]["base"] == -100


def test_tipo_de_actividad_de_los_libros(tmp_path):
    """Código y tipo de actividad de los libros (nota 16 del diseño de la AEAT), de su tabla de epígrafes: un abogado es A05, un bar A03."""
    from facturas.libros import actividad

    assert actividad("731") == ("A05", None) and actividad("6732") == ("A03", None)
    codigo, aviso = actividad("011")  # ganadería, biólogos o directores de cine: hay que elegir
    assert codigo == "A03" and aviso[0] == "antes" and actividad("011", "A05") == ("A05", None)
    assert actividad("9999")[1][0] == "revisa" and actividad("731", "A03")[1][0] == "ojo"
    iva, irpf = libros(tmp_path, NEGOCIO, 2026, 1, [venta(1, 5000)], [], "731", "A05")
    for f in (iva, irpf):
        h = openpyxl.load_workbook(f).worksheets[0]
        assert (h["C3"].value, h["D3"].value, h["E3"].value) == ("A", "05", "731")


def test_de_donde_sale_cada_casilla_calculada():
    """Las casillas que salen de otras dicen la cuenta, con sus cifras; las de facturas no (se ven sus líneas)."""
    from facturas.libros import como

    (iva, irpf), = calcular(2026, 1, [venta(1, 1000, 21)], gastos(factura("a", "2026-01-05", [(21, 100)])), beneficio_anterior=20000)
    assert como("303", "46", iva) == "27 (210,00) − 45 (21,00)"
    assert como("303", "27", iva) == "Suma del IVA cobrado y del que declaras tú: 09 (210,00)"
    assert como("130", "03", irpf) == "01 (1.000,00) − 02 (145,00)" and "20 %" in como("130", "04", irpf)
    assert como("303", "09", iva) is None


def test_la_dificil_justificacion_dice_su_cuenta():
    from facturas.libros import como

    m = [x for _, x in calcular(2026, 4, [venta(t, 20000) for t in (1, 2, 3, 4)], [])]
    assert como("130", "dificil", m[0]) == "El 5 % del beneficio antes de ellos (01 menos los demás gastos: 20.000,00)"
    assert como("130", "dificil", m[3]).endswith("con el tope de 3.000,00 € al año")  # 10 % de 80.000 pasa del tope del 4T de 2026


def test_el_iva_a_compensar_del_año_anterior_no_se_olvida(tmp_path):
    """El año acaba con IVA a compensar y sus cuatro 303 están presentados: en blanco, el año siguiente lo toma de ahí (y lo dice); si
    se ha escrito otra cosa, se avisa antes de presentar el primer 303, que pagaría de más o de menos."""
    from facturas.cuentas import preparar

    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    presentar(b, 2026, 4)
    ultimo = b.cierres[2026][4]["303"]
    queda = round(ultimo["87"] + max(0, -ultimo["46"]), 2)
    assert queda > 0
    en_letra = f"{queda:,.2f} €".replace(",", "#").replace(".", ",").replace("#", ".")

    def avisos():
        return [(g, x) for g, x in preparar(b, 2027, 1)["avisos"] if "a compensar que venía" in x]

    (g, x), = avisos()
    p = preparar(b, 2027, 1)
    assert g == "ojo" and en_letra in x and p["modelos"][0][0]["110"] == queda and p["solos"]["pendiente"] == queda
    assert not [x for _, x in preparar(b, 2027, 2)["avisos"] if "a compensar que venía" in x]  # se dice una vez: en el primero sin presentar
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"datos": h["datos"] | {"pendiente": str(queda).replace(".", ",")}})
    assert not avisos() and "pendiente" not in preparar(b, 2027, 1)["solos"]
    for escrito in ("5000", "0"):  # más de lo que quedó, o nada, que solo vale si se pidió la devolución de todo
        h = b.hoja(2027)
        b.guardar_hoja(2027, h | {"datos": h["datos"] | {"pendiente": escrito}})
        (g, x), = avisos()
        assert g == "antes" and en_letra in x and f"hay {int(escrito):,}".replace(",", ".") + ",00 €" in x
        assert preparar(b, 2027, 1)["modelos"][0][0]["110"] == float(escrito)  # lo escrito manda
    assert not [x for _, x in preparar(b, 2026, 4)["avisos"] if "venía del año anterior" in x]  # 2025 no está aquí: nada que comparar


def test_el_iva_a_compensar_de_un_año_sin_marcar_como_presentado_se_dice(tmp_path):
    """Hecho aquí el 4.º trimestre y presentado, pero sin marcarlo: el año siguiente empezaba sin restar nada y sin decirlo."""
    from facturas import niveles
    from facturas.cuentas import preparar

    ejemplo(tmp_path)
    b = Bandeja(tmp_path)

    def avisos(t=1):
        return [(g, x) for g, x in preparar(b, 2027, t)["avisos"] if "no consta como presentado" in x]

    assert not avisos()  # de 2026 no hay nada escrito: puede que se llevara en otro sitio
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"epigrafe": "673.2"}, "version": 1})
    ultimo = preparar(b, 2026, 4)["modelos"][3][0]
    queda = f"{ultimo['87'] - ultimo['71']:,.2f} €".replace(",", "#").replace(".", ",").replace("#", ".")
    (g, x), = avisos()
    assert g == "antes" and queda in x and queda in niveles.aviso(x) and preparar(b, 2027, 1)["modelos"][0][0]["110"] == 0
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"datos": h["datos"] | {"pendiente": "0"}, "version": 1})
    assert not avisos()  # escrito, manda
    b.guardar_hoja(2027, b.hoja(2027) | {"datos": {}})
    presentar(b, 2026, 4)
    assert not avisos() and preparar(b, 2027, 1)["modelos"][0][0]["110"] > 0


def test_el_iva_que_no_es_de_aqui_no_se_deduce_solo():
    """Un hotel en Francia (su IVA, con su número de IVA) o una factura canaria con IGIC pasaban solos, el 303 deducía la cuota como IVA
    español y «Año» dejaba de abrirse. Ahora van a revisión; la de otro país, aprobada, no deduce nada y todo lo pagado es gasto; la del
    tipo raro se avisa en el trimestre hasta que se corrija."""
    from facturas.comprobar import IVA_DE_FUERA, cuentas

    hotel = factura("hotel", "2026-02-10", [(20, 500)], nif="FR12345678901")
    igic = factura("canarias", "2026-02-11", [(7, 1000)])
    vieja = factura("luz", "2024-11-11", [(5, 100)])
    ue = factura("ue", "2026-02-12", [(0, 50)], nif="IE1234567FA")
    assert cuentas(hotel["datos"]) == [IVA_DE_FUERA]
    assert cuentas(igic["datos"]) == ["el 7 % no es un tipo de IVA de aquí: ¿IGIC, IVA de otro país o mal leído?"]
    assert cuentas(vieja["datos"]) == [] and cuentas(vieja["datos"] | {"fecha": "2026-01-11"}) != []  # el 5 % valió hasta 2024
    assert cuentas(ue["datos"]) == [] and cuentas(factura("normal", "2026-01-05", [(10, 100), (21, 200), (4, 5)])["datos"]) == []
    g = gastos(hotel, igic, ue, tratos={("FR12345678901", ""): {"concepto": "G16", "iva": 100, "gasto": 100}})
    h, = [x for x in g if x["id"] == "hotel"]
    assert (h["base"], h["tipo"], h["cuota"], h["deducible"], h["gasto"], h["clave"], h["ajeno"]) == (600, 0, 0, 0, 600, "", True)
    c, = [x for x in g if x["id"] == "canarias"]
    assert c["raro"] and c["deducible"] == 70  # sigue como está, pero se avisa: es la persona quien dice qué es
    assert not any(x.get("raro") or x.get("ajeno") for x in g if x["id"] == "ue")
    m303 = calcular(2026, 1, [], g, 0, None)[0][0]
    assert m303["29"] == 70 + 0  # del hotel, nada; la intracomunitaria, en sus casillas
    a = avisos(2026, 1, [hotel, igic, ue], [], g, DATOS)
    assert [x for x in a if "tipo de IVA que no es de aquí" in x[1]] == [("antes", next(x[1] for x in a if "canarias.pdf" in x[1]))]
    assert [nivel for nivel, x in a if "con su IVA" in x and "hotel.pdf" in x] == ["ojo"]


def test_el_iva_de_aqui_con_el_nif_de_otro_pais_si_se_deduce():
    """Una tienda de Luxemburgo que vende aquí cobra el 21 % con su NIF español, y su factura lleva los dos números. Leída (o traída del libro de otro
    programa) con el de Luxemburgo, se tomaba por IVA de allí, donde no hay ningún 21 %, y no se deducía. Lo que puede ser de allí, sigue igual."""
    from facturas.comprobar import cuentas, de_fuera

    tienda = factura("tienda", "2026-02-10", [(21, 100)], nif="LU12345678")
    motivo, = cuentas(tienda["datos"])
    assert motivo.startswith("el 21 % es de aquí y el NIF, de otro país (Luxemburgo): pon el NIF español")
    x, = g = gastos(tienda, tratos={("LU12345678", ""): {"concepto": "G22", "iva": 100, "gasto": 100}})
    assert (x["base"], x["cuota"], x["deducible"], x["gasto"], x["clave"], "ajeno" in x) == (100, 21, 21, 100, "", False)
    assert [n for n, a in avisos(2026, 1, [tienda], [], g, DATOS) if "el NIF de otro país" in a and "tienda.pdf" in a] == ["ojo"]
    for nif, tipo in (("LU12345678", 17), ("FR12345678901", 10), ("NL123456789B01", 21), ("DE100000008", 19)):  # el suyo, o el que puede ser de los dos
        assert de_fuera(factura("x", "2026-02-10", [(tipo, 100)], nif=nif)["datos"])


def test_el_nif_español_de_una_tienda_de_fuera_se_toma_de_la_factura():
    """Si la factura lleva los dos números, vale el de aquí sin preguntar; si no lo lleva o hay duda, se avisa sin decir que está."""
    from facturas.comprobar import iva_ajeno
    from facturas.cuadrar import arreglar

    d = factura("tienda", "2026-02-10", [(21, 100)], nif="LU12345678")["datos"]
    texto = "Tienda Inventada\nIVA LU12345678\nBase 100,00 21 % 21,00 Total 121,00\n"
    con = arreglar(d, texto + "NIF ESW0000001H\nTransportes B12345674")
    assert con["nif_emisor"] == "W0000001H" and not iva_ajeno(con)
    for otros in ("", "Transportes B12345674", "NIF W0000001H y NIF N0000002F"):  # no lo lleva, es de otro, o hay dos
        sin = arreglar(d, texto + otros)
        assert sin["nif_emisor"] == "LU12345678" and "si la factura no lo lleva" in iva_ajeno(sin)
    aleman = factura("x", "2026-02-10", [(19, 100)], nif="DE100000008")["datos"]
    assert arreglar(aleman, "NIF W0000001H")["nif_emisor"] == "DE100000008"  # es IVA de allí


def test_las_del_año_anterior_que_llegan_tarde_se_avisan_siempre(tmp_path):
    """El aviso de «facturas del año anterior que llegaron con él presentado» solo salía si en lo presentado de ese año había alguna
    recibida: quien presentó sin ninguna y recibe luego la primera no se enteraba, y la factura no entraba en ningún sitio."""
    import sys

    from facturas.cuentas import preparar
    from medicion.casos import CASOS

    sys.path.insert(0, str(CASOS))
    from comun import ubl

    b = Bandeja(tmp_path)
    b.negocio = NEGOCIO
    ingreso = {"fecha": "2026-11-15", "numero": "V1", "hasta": "", "nif": "", "nombre": "", "base": "1000", "tipo": "10", "cuota": "", "retencion": ""}
    guardar(b, 2026, 4, 0, crudo([ingreso], epigrafe="673.2"))
    presentar(b, 2026, 4)
    assert not any(c["facturas"] for c in b.cierres[2026].values())
    (tmp_path / "900 tarde.xml").write_text(ubl("Almacén de Fábula SL", "B00000018", NEGOCIO["nombre"], NEGOCIO["nif"], "AF-311", "2026-12-20",
                                                [("Género", 1000, 21)]), encoding="utf-8")
    b.meter_electronicas()
    assert [x["estado"] for x in b.todas()] == ["sola"]
    assert [g for g, x in preparar(b, 2027, 1)["avisos"] if "900 tarde.xml" in x and "llegaron con ese año ya presentado" in x] == ["ojo"]
    assert [x["t"] for x in preparar(b, 2026, 4)["tardios"]] == [5] and preparar(b, 2027, 1)["modelos"][0][0]["29"] == 210


def test_las_repetidas_de_un_grupo_van_en_una_linea():
    """Siete abonos iguales del mismo día daban veintiún avisos, de dos en dos."""
    from facturas.libros import _repetidas

    def una(n, fecha, base=100, **k):
        return {"id": f"{n}", "numero": f"A-{n}", "nombre": "Renting", "nif": "B00000018", "fecha": fecha, "t": (int(fecha[5:7]) + 2) // 3, "base": base, "cuota": base * .21} | k

    dos = _repetidas([una(1, "2026-11-21"), una(2, "2026-11-25"), una(3, "2026-12-20")], 4)
    assert dos == ["¿Repetida? Renting: A-1 (21/11/2026) y A-2 (25/11/2026), las dos de 121,00 €."]
    siete = _repetidas([una(n, "2026-11-21") for n in range(1, 8)] + [una(9, "2026-11-21", 50), una(10, "2026-11-21", nif="B00000026")], 4)
    assert siete == ["¿Repetidas? Renting: 7 facturas de 121,00 € cada una, todas del 21/11/2026 (A-1, A-2, A-3, A-4, A-5, A-6, A-7)."]
    # entre dos trimestres, en los dos; y las de otro trimestre, no
    seguidas = [una(1, "2026-09-26"), una(2, "2026-09-30"), una(3, "2026-10-05")]
    assert _repetidas(seguidas, 3) == _repetidas(seguidas, 4) == ["¿Repetidas? Renting: 3 facturas de 121,00 € cada una, entre el 26/09/2026 y el 05/10/2026 (A-1, A-2, A-3)."]
    assert not _repetidas(seguidas, 1)
