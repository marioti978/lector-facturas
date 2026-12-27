"""Criterio de caja: cobros escritos, partes de cada factura, contabilidad y fichero del 303; y quien compra a un proveedor acogido. El año
entero, calculado a mano, está en tests/casos/caja."""

import shutil
import sys

import pytest

from facturas import caja as C
from facturas import ficheros_aeat as F
from facturas import partidas
from facturas.bandeja import Bandeja
from facturas.cuentas import guardar, preparar
from medicion.casos import CASOS, _modulo

sys.path.insert(0, str(CASOS))


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("caja")
    _modulo("caja").crear(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    return Bandeja(shutil.copytree(molde, tmp_path / "caja"))


def test_leer_cobros():
    assert C.leer_cobros("2026-05-10", 1210) == [("2026-05-10", 1210, "04")]
    assert C.leer_cobros("10/05/2026: 500 transferencia; 2026-07-01 cheque", 1210) == [("2026-05-10", 500, "01"), ("2026-07-01", 710, "02")]
    assert C.leer_cobros("2026-05-10: 100", -242) == [("2026-05-10", -100, "04")]  # una rectificativa: se devuelve
    assert C.leer_cobros("2026-05-10 domiciliación", 50) == [("2026-05-10", 50, "05")]
    assert C.leer_cobros("10-05-2026: 20; 1.7.2026", 50) == [("2026-05-10", 20, "04"), ("2026-07-01", 30, "04")]  # como en las demás pantallas
    assert C.leer_cobros("sin cobrar", 100) == C.leer_cobros("No pagada", 100) == [] and C.leer_cobros("10/05/2026: 20; sin cobrar", 50) == [("2026-05-10", 20, "04")]
    # el concurso se lleva lo que faltaba ese día; lo que se cobra después sigue siendo un cobro
    assert C.leer_cobros("10/05/2026: 20; 15/06/2026 concurso; 01/07/2026: 5", 50) == [("2026-05-10", 20, "04"), ("2026-07-01", 5, "04"), ("2026-06-15", 30, "03")]
    for mal in ("sin cobrar; 10/05/2026", "10/05/2026; sin cobrar", "10/05/2026: 5 concurso", "mañana", "2026-02-30", "30/02/2026", "10/05/26", "2026-05-10; 2026-06-10: 5", "2026-05-10: mucho", "2026-05-10: 5 bizum"):
        with pytest.raises(ValueError):
            C.leer_cobros(mal, 100)


def test_fracciones_y_vencimiento():
    assert C.fracciones(
        [("2026-04-15", 50), ("2026-07-15", 50)], 100, "2027-12-31"
    ) == [("2026-04-15", 0.5), ("2026-07-15", 1.0)]
    assert C.fracciones([("2026-04-15", 30)], 100, "2027-12-31") == [
        ("2026-04-15", 0.3),
        ("2027-12-31", 1.0),
    ]
    assert C.fracciones([("2028-01-10", 100)], 100, "2027-12-31") == [
        ("2027-12-31", 1.0)
    ]  # cobrado tarde: ya se devengó


def test_contabilidad_cuadra(b):
    r = partidas.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), [
        c for c in r["comprobaciones"] if not c["cuadra"]
    ]
    saldo = {}
    for a in r["asientos"]:
        if a["orden"] != 10:
            for x in a["apuntes"]:
                saldo[x["cuenta"]] = round(
                    saldo.get(x["cuenta"], 0) + x["debe"] - x["haber"], 2
                )
    # sin cobrar a fin de año: el IVA de la 2026-027 (1.680); sin pagar: el de las herramientas (210)
    assert saldo["4779"] == -1680 and saldo["4729"] == 210


def test_130_por_las_facturas(b):
    irpf = preparar(b, 2026, 4)["modelos"][3][1]
    assert irpf["01"] == 23000  # las ventas de 2026, se cobren o no


def test_fichero_303(b):
    d = F.diseño("303", 2026)
    iva = preparar(b, 2026, 1)["modelos"][0][0]
    p = preparar(b, 2026, 1)
    paginas = F.m303(
        d, 2026, 1, "00000012N", "FONTANERO INVENTADO", iva, {}, caja=p["caja"]
    )
    assert (
        paginas[0][112] == "1" and paginas[0][113] == "2"
    )  # acogido; no compra a otros acogidos
    p03 = paginas[-2]
    assert (
        p03[113:130] == "00000000001000000" and p03[147:164] == "00000000000200000"
    )  # casillas 62 y 74


def test_quien_compra_a_un_proveedor_acogido(tmp_path):
    from comun import Caso

    c = Caso(tmp_path / "bar", "Bar Inventado", "00000013J", 2026)
    c.ingreso("2026-01-31", "T-1", "", "Ventas de enero", 1000, 10)
    c.recibida(
        "Bodegas de Fábula SL",
        "B00013018",
        "BF-1",
        "2026-01-10",
        [("Vino. Régimen especial del criterio de caja", 500, 21)],
    )
    c.recibida(
        "Panadería Ficticia SL", "B00013026", "PF-1", "2026-01-12", [("Pan", 100, 4)]
    )
    c.trato("B00013018", "G01")
    c.trato("B00013026", "G01")
    c.terminar()
    p = preparar(c.b, 2026, 1)
    iva = p["modelos"][0][0]
    assert (
        iva["29"] == 4 and iva["74"] == 500 and iva["75"] == 105
    )  # el vino no se ha pagado: no se deduce
    assert "62" not in iva and p["caja"]["destinatario"] and not p["caja"]["propio"]
    hoja = c.b.hoja(2026)
    vino = next(f["id"] for f in c.b.todas() if f["datos"]["numero_factura"] == "BF-1")
    guardar(
        c.b,
        2026,
        1,
        hoja["version"],
        {
            "ingresos": hoja["ingresos"]["1"],
            "otros": [],
            "tratos": hoja["tratos"],
            "datos": hoja["datos"],
            "modulos": {},
            "caja": {f"recibida:{vino}": "2026-02-05"},
        },
    )
    assert preparar(c.b, 2026, 1)["modelos"][0][0]["29"] == 109
    assert (
        C.pendientes(preparar(c.b, 2026, 1)["caja"], 2026)[0]["valor"] == "2026-02-05"
    )


def test_libros_registro(b):
    """Validaciones 7, 11, 12 y 31 del diseño LSI: clave 07, una línea por cobro o pago en el periodo de su fecha y, de lo no cobrado a
    31 de diciembre del año siguiente, el medio 03."""
    import openpyxl

    from facturas.cuentas import ficheros

    ficheros(b, 2026, 4)
    libro = next((b.carpeta / "trimestres").glob("2026*C*.xlsx"))
    wb = openpyxl.load_workbook(libro)

    def filas(hoja):
        ws = wb[hoja]
        nombres = [((ws.cell(1, i).value or "") + "|" + (ws.cell(2, i).value or "")) for i in range(1, ws.max_column + 1)]
        col = {k: next(i for i, n in enumerate(nombres) if k in n) for k in ("Ejercicio", "Periodo", "Clave", "Medio Utilizado")}
        col["numero"] = next(i for i, n in enumerate(nombres) if n.endswith("|Número") or "Serie-Número" in n)
        col["importe"] = col["Medio Utilizado"] - 1
        return [{k: r[i] for k, i in col.items()} for r in ws.iter_rows(min_row=3, values_only=True)]

    ventas = filas("EXPEDIDAS")
    assert {v["Clave"] for v in ventas} == {"07"}
    cobros = [(v["numero"], v["Ejercicio"], v["Periodo"], v["importe"], v["Medio Utilizado"]) for v in ventas if v["Medio Utilizado"]]
    assert ("2026-009", 2026, "2T", 3630, "04") in cobros and ("2026-009", 2026, "3T", 3630, "04") in cobros
    assert ("2025-031", 2026, "1T", 12100, "04") in cobros and ("2025-034", 2026, "4T", 2420, "03") in cobros
    assert not any(n == "2026-027" for n, *_ in cobros)  # se cobra en 2027
    assert any(v["numero"] == "2025-031" and v["Ejercicio"] == 2025 and v["Periodo"] == "4T" and not v["Medio Utilizado"] for v in ventas)
    pagos = [(v["numero"], v["Periodo"], v["importe"]) for v in filas("RECIBIDAS") if v["Medio Utilizado"]]
    assert sorted(pagos) == [("AF-25-900", "1T", 3630), ("AF-26-100", "1T", 2420)]


def test_el_cobro_de_una_factura_con_retencion_va_entero_en_los_libros_y_en_el_sii(tmp_path):
    """Hacienda saca el 303 de los libros con «base imponible × importe del cobro ÷ total de la factura», y el total no resta la retención del
    IRPF: con los 1.060 € que llegan al banco de una factura de 1.210 € salía cobrada al 88 % y su IVA, corto. Lo mismo al pagar a un
    profesional en criterio de caja."""
    import openpyxl
    from comun import Caso

    from facturas import sii
    from facturas.cuentas import ficheros
    from medicion.libros_casillas import comparar

    c = Caso(tmp_path / "f", "Fontanero Inventado", "00000012N", 2026)
    c.datos = {"epigrafe": "504.2", "criterio_caja": "si"}
    c.ingreso("2026-02-10", "2026-001", "B00012013", "Reformas Ficticias SL", 1000, retencion=150, cobro="10/02/2026: 530; 20/05/2026")
    c.recibida("Ana Inventada Gestora", "00000014Z", "G-7", "2026-01-15", [("Asesoría", 200, 21)], retencion=30)
    c.trato("00000014Z", "G19")
    c.terminar()
    _pagada(c.b, "G-7", "2026-03-01")
    p = preparar(c.b, 2026, 2)
    assert [(iva["07"], iva["09"], iva.get("28", 0), iva.get("29", 0)) for iva, _ in p["modelos"]] == [(500, 105, 200, 42), (500, 105, 0, 0)]
    ws = openpyxl.load_workbook(next(x for x in ficheros(c.b, 2026, 2)[1] if "C" in x.name[:17]))
    campos = [f"{a or ''} {b or ''}".strip() for a, b in zip(*(next(ws["EXPEDIDAS"].iter_rows(min_row=n, max_row=n, values_only=True)) for n in (1, 2)))]
    cobros = [r[next(i for i, x in enumerate(campos) if x.startswith("Medio") or x == "Cobro Medio Utilizado" or "Medio Utilizado" in x) - 1]
              for r in ws["EXPEDIDAS"].iter_rows(min_row=4, values_only=True)]
    assert cobros == [605, 605]
    assert not [x for x in comparar(c.b, 2026, preparar(c.b, 2026, 4)) if abs(x[1] - x[2]) > .01]
    assert [x["cobro"][1][1] for x in sii.cobros_pagos(p["caja"], {}, "00000012N", 2026)] == ["605.00", "605.00", "242.00"]


def test_el_cobro_de_un_tique_lleva_la_cuota_a_cero_en_el_libro(tmp_path):
    """El validador de la AEAT falla con la línea de cobro de un tique, o de lo que se devuelve de él, si no lleva cuota: el libro de quien
    vende con tiques en criterio de caja no valía (22-dic-2026). En las facturas a un cliente con nombre no hace falta."""
    from comun import Caso

    from facturas.cuentas import ficheros
    from medicion.libros_casillas import _filas

    c = Caso(tmp_path / "f", "Fontanero Inventado", "00000012N", 2026)
    c.datos = {"epigrafe": "504.2", "criterio_caja": "si"}
    c.ingreso("2026-02-10", "T-1", "", "", 100, cobro="10/02/2026")
    c.ingreso("2026-02-12", "T-2", "", "", -20, cobro="12/02/2026")
    c.ingreso("2026-02-14", "F-1", "B00012013", "Reformas Ficticias SL", 1000, cobro="14/02/2026")
    c.terminar()
    ventas = _filas(next(x for x in ficheros(c.b, 2026, 1)[1] if "C" in x.name[:17]), "EXPEDIDAS")
    cobros = [(x["Tipo de Factura"], x["Cobro Importe"], x["Base Imponible"], x["Tipo de IVA"], x["Cuota IVA Repercutida"]) for x in ventas if x["Cobro Importe"]]
    assert cobros == [("F2", 121, None, None, 0), ("R5", -24.2, None, None, 0), ("F1", 1210, None, None, None)]


def test_las_informativas_del_criterio_de_caja_se_enseñan():
    """Las casillas 62-63 y 74-75 se calculaban e iban al fichero de la sede, pero ni la pantalla ni el Excel las enseñaban."""
    from facturas.libros import TITULOS_303

    assert {"62", "63", "74", "75"} <= set(dict(TITULOS_303))


def _fontanero(carpeta, año, ventas=(), compras=()):
    """Un fontanero inventado en criterio de caja: ventas escritas a mano [(fecha, número, base, cobro)] y compras [(fecha, número, base)]."""
    from comun import Caso

    c = Caso(carpeta, "Fontanero Inventado", "00000012N", año)
    c.datos = {"epigrafe": "504.2", "criterio_caja": "si"}
    for fecha, numero, base, cobro in ventas:
        c.ingreso(fecha, numero, "H00012013", "Comunidad Ficticia", base, cobro=cobro)
    for fecha, numero, base in compras:
        c.recibida("Almacén de Fábula SL", "B00012021", numero, fecha, [("Material", base, 21)])
    c.trato("B00012021", "G01")
    c.terminar()
    return c


def _pagada(b, numero, texto, año=2026):
    """Escribe el pago de una compra, como la pantalla: en «Cobros y pagos» del 1T de ese año."""
    i = next(f["id"] for f in b.todas() if f["datos"]["numero_factura"] == numero)
    _escribir(b, año, {f"recibida:{i}": texto})
    return i


def _escribir(b, año, cobros, t=1):
    """Guarda la pantalla de ese trimestre con lo que enseña «Cobros y pagos» y, encima, `cobros`."""
    from facturas.cuentas import ver

    v = ver(b, año, t)
    caja = {x["clave"]: x["valor"] or "" for x in v["caja"]} | cobros
    guardar(b, año, t, v["version"], {"ingresos": v["ingresos"], "otros": v["otros"], "tratos": v["tratos"], "datos": v["datos"],
                                      "modulos": v["modulos"], "caja": caja})


def _suma(p, casilla):
    return round(sum(iva.get(casilla, 0) for iva, _ in p["modelos"]), 2)


def test_compra_pagada_antes_de_tener_la_factura(tmp_path):
    """El IVA de una compra se deduce al pagarla, pero no antes de tener la factura (art. 97 de la Ley del IVA): la que llega con el
    trimestre del pago ya presentado se deduce en el trimestre en que entra (antes se quedaba en el presentado y no se deducía en
    ningún 303), y la pagada el año anterior a su fecha, el día de la factura (antes, nunca)."""
    from comun import ubl

    from facturas.cuentas import presentar

    c = _fontanero(tmp_path / "f", 2026, [("2026-01-20", "2026-002", 4000, "2026-01-20"), ("2026-04-20", "2026-010", 4000, "2026-04-20")],
                   [("2026-01-02", "AF-26-001", 1000)])
    b = c.b
    _pagada(b, "AF-26-001", "2025-12-28")  # pagada por adelantado, el año anterior
    p = preparar(b, 2026, 2)
    assert [iva.get("29", 0) for iva, _ in p["modelos"]] == [210, 0]
    presentar(b, 2026, 1)
    # el 25 de abril llega una factura de febrero que se pagó en marzo
    (b.carpeta / "900 tarde.xml").write_text(
        ubl("Almacén de Fábula SL", "B00012021", "Fontanero Inventado", "00000012N", "AF-26-077", "2026-02-15", [("Material", 2000, 21)]), encoding="utf-8")
    b.meter_electronicas()
    f = next(x for x in b.todas() if x["datos"]["numero_factura"] == "AF-26-077")
    b.decidir(f["id"], "aprobada", f["datos"])
    _escribir(b, 2026, {f"recibida:{f['id']}": "2026-03-01"}, t=2)
    p = preparar(b, 2026, 2)
    assert [(iva.get("28", 0), iva.get("29", 0)) for iva, _ in p["modelos"]] == [(1000, 210), (2000, 420)]
    assert not any("ya se presentó y ahora" in x for _, x in p["avisos"])
    pieza = next(x for x in p["caja"]["piezas"] if x["numero"] == "AF-26-077")
    assert (pieza["t"], pieza["fecha"]) == (2, "2026-04-01") and "01/03/2026" in pieza["de"]  # se dice cuándo se pagó de verdad
    # en la contabilidad, el IVA pendiente (4729) pasa a deducible con la fecha en que se deduce, y cada 303 cuadra con su trimestre
    r = partidas.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), [c for c in r["comprobaciones"] if not c["cuadra"]]
    assert sorted(a["fecha"] for a in r["asientos"] if "IVA pagado (criterio de caja)" in a["concepto"]) == ["2026-01-02", "2026-04-01"]
    # y en el libro de recibidas, cada pago en el periodo del 303 que lo deduce, con el día en que entra la factura: el validador de la
    # AEAT no admite un pago con otro ejercicio que el del libro (antes, el pagado en 2025 salía con el ejercicio 2025 en el de 2026)
    # ni con un periodo que no sea el de su fecha
    import openpyxl

    from facturas.cuentas import ficheros

    ficheros(b, 2026, 2)
    ws = openpyxl.load_workbook(next((b.carpeta / "trimestres").glob("2026*C*.xlsx")))["RECIBIDAS"]
    nombres = [f"{ws.cell(1, i).value or ''}|{ws.cell(2, i).value or ''}" for i in range(1, ws.max_column + 1)]
    col = {k: next(i for i, n in enumerate(nombres) if k in n) for k in ("Ejercicio", "Periodo", "Medio Utilizado")}
    numero, dia = next(i for i, n in enumerate(nombres) if "Serie-Número" in n), col["Medio Utilizado"] - 2
    pagos = sorted((r[numero], r[col["Ejercicio"]], r[col["Periodo"]], str(r[dia])[:10]) for r in ws.iter_rows(min_row=3, values_only=True) if r[col["Medio Utilizado"]])
    assert pagos == [("AF-26-001", 2026, "1T", "2026-01-02"), ("AF-26-077", 2026, "2T", "2026-04-01")]


def test_lo_que_se_cobra_despues_de_cerrar_se_declara(tmp_path):
    """El IVA se devenga al cobrar, y como muy tarde el 31 de diciembre del año siguiente (art. 163 terdecies.Uno de la Ley del IVA), esté abierto el negocio o no: por la fecha de la factura,
    del trimestre en que se cobraba decía que no había nada que presentar."""
    from datetime import date

    from facturas.resumen import proximos

    b = _fontanero(tmp_path / "f", 2026, ventas=[("2026-08-05", "V-1", 1000, "05/11/2026"), ("2026-08-06", "V-2", 2000, "sin cobrar")]).b
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"cese": "2026-08-31"}, "version": h["version"] + 1})
    tocan = [(x["año"], x["t"], x["modelos"], dict(x["importes"])) for x in proximos(b, date(2026, 10, 21), date(2028, 2, 5)) if x["t"]]
    assert tocan == [(2026, 4, ["303"], {"303": 210}), (2027, 4, ["303"], {"303": 420})]


def test_cobro_de_antes_del_año_de_la_factura(tmp_path):
    """Un cobro fechado antes del año de la factura (un anticipo, o el año mal tecleado) no se declaró aquel año, porque la factura no
    estaba: cuenta el día de la factura y se avisa (antes esa parte no salía en ningún 303, sin aviso)."""
    _fontanero(tmp_path / "f", 2025, [("2025-06-01", "2025-012", 1000, "2025-06-01")])
    c = _fontanero(tmp_path / "f", 2026, [("2026-01-20", "2026-001", 10000, "2025-12-20: 3000; 2026-05-10")])
    p = preparar(c.b, 2026, 4)
    assert [iva.get("07", 0) for iva, _ in p["modelos"]] == [2479.34, 7520.66, 0, 0] and _suma(p, "09") == 2100
    assert sum("con un cobro de antes del año de la factura" in x and "2026-001" in x for g, x in p["avisos"] if g == "antes") == 1
    cobros = next(g["cobros"] for g in p["caja"]["grupos"].values() if "2026-001" in g["nombre"])
    assert cobros == [("2026-01-20", 3000, "04"), ("2026-05-10", 9100, "04")]  # así van a los libros y al SII
    antes = preparar(c.b, 2025, 4)
    assert _suma(antes, "07") == 1000 and not any("de antes del año" in x for _, x in antes["avisos"])


def test_cobros_y_pagos_en_la_hoja_del_año_de_la_factura(tmp_path):
    """Lo escrito en «Cobros y pagos» de una factura se guarda en la hoja del año de esa factura, se escriba en la pantalla de su año
    o en la del siguiente, y los dos años leen lo mismo. Antes cada pantalla lo guardaba en su año (con una copia de lo que enseñaba)
    y cada año leía lo suyo: lo escrito después en una no llegaba a las cuentas del otro."""
    hotel = {"nombre": "Hotel Ficticio SL", "nif": "B00011833", "direccion": "Calle Imaginaria, 3, 00000 Ninguna"}
    c = _fontanero(tmp_path / "f", 2025)
    c.emitir("2025-11-10", {"tipo": "F1", "cliente": hotel, "lineas": [{"concepto": "Obra", "cantidad": 1, "precio": 10000, "tipo": 21}]})
    b = _fontanero(tmp_path / "f", 2026, [("2026-01-15", "2026-001", 1000, "2026-01-15")]).b
    clave = "emitida:F2025-00001"
    bases = lambda año: [round(iva.get("07", 0), 2) for iva, _ in preparar(b, año, 4)["modelos"]]
    _escribir(b, 2025, {clave: "2025-12-10: 6050"}, t=4)  # la mitad, cobrada en diciembre
    _escribir(b, 2026, {})  # la pantalla de 2026 la enseña (queda por cobrar) y se guarda sin tocarla: no se queda con una copia
    assert b.hoja(2025)["caja"] == {clave: "2025-12-10: 6050"} and not b.hoja(2026).get("caja")
    _escribir(b, 2025, {clave: "2025-12-10: 6050; 2026-02-10"}, t=4)  # el resto, escrito en la pantalla de 2025
    assert bases(2025) == [0, 0, 0, 5000] and bases(2026) == [6000, 0, 0, 0]
    version = b.hoja(2025)["version"]
    _escribir(b, 2026, {clave: "2025-12-10: 6050; 2026-04-10"})  # corregido desde la pantalla de 2026: va a la hoja de 2025
    assert b.hoja(2025)["caja"] == {clave: "2025-12-10: 6050; 2026-04-10"} and not b.hoja(2026).get("caja")
    assert b.hoja(2025)["version"] == version + 1  # quien tenga abierta la pantalla de 2025 tiene que recargar
    assert bases(2025) == [0, 0, 0, 5000] and bases(2026) == [1000, 5000, 0, 0]
    _escribir(b, 2026, {clave: ""})  # borrado: no queda en ninguna
    assert not b.hoja(2025)["caja"] and bases(2025) == [0, 0, 0, 10000]

    # lo que dejaron las versiones de antes: un texto en cada hoja. Los dos años usan el de la hoja del año de la factura, y se avisa
    for año, texto in ((2025, "2025-12-10: 6050"), (2026, "2025-12-10: 2420; 2026-02-01")):
        h = b.hoja(año)
        b.guardar_hoja(año, h | {"caja": {clave: texto}, "version": h["version"] + 1})
    assert bases(2025) == [0, 0, 0, 5000] and bases(2026)[3] == 5000  # sin cobrar del todo: vence el 31 de diciembre de 2026
    for año in (2025, 2026):
        assert sum("dos cobros o pagos distintos" in x and "F2025-00001" in x for g, x in preparar(b, año, 4)["avisos"] if g == "antes") == 1
    # corregido en la pantalla de 2026, que manda lo que se veía: no es que lo haya cambiado otra persona (`a_la_vez`)
    from facturas.cuentas import ver

    v = ver(b, 2026, 1)
    visto = next(x["valor"] for x in v["caja"] if x["clave"] == clave)
    guardar(b, 2026, 1, None, {k: v[k] for k in ("ingresos", "otros", "tratos", "datos", "modulos")} | {"caja": {clave: "2025-12-10: 1210; 2026-02-01"}, "visto": {"caja": {clave: visto}}})
    assert b.hoja(2025)["caja"] == {clave: "2025-12-10: 1210; 2026-02-01"} and not b.hoja(2026).get("caja")
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"caja": {clave: "2025-12-10: 2420; 2026-02-01"}, "version": h["version"] + 1})
    _escribir(b, 2026, {clave: "2025-12-10: 2420; 2026-02-01"})  # al guardar el bueno queda uno solo
    assert b.hoja(2025)["caja"] == {clave: "2025-12-10: 2420; 2026-02-01"} and not b.hoja(2026).get("caja")
    assert bases(2025) == [0, 0, 0, 2000] and bases(2026) == [9000, 0, 0, 0]
    assert not any("dos cobros o pagos distintos" in x for _, x in preparar(b, 2026, 4)["avisos"])


def test_cobros_y_pagos_de_un_año_que_no_se_lleva(tmp_path):
    """El pago de una factura del año anterior, si ese año no se lleva en el programa, se queda en la hoja del año en que se escribe
    (no se estrena una hoja de aquel año: la contabilidad la tomaría por un año llevado aquí)."""
    from comun import Caso

    c = Caso(tmp_path / "bar", "Bar Inventado", "00000013J", 2026)
    c.ingreso("2026-01-31", "T-1", "", "Ventas de enero", 1000, 10)
    c.recibida("Bodegas de Fábula SL", "B00013018", "BF-25-9", "2025-12-20", [("Vino. Régimen especial del criterio de caja", 500, 21)])
    c.trato("B00013018", "G01")
    c.terminar()
    b = c.b
    i = _pagada(b, "BF-25-9", "2026-01-20")
    assert b.hoja(2026)["caja"] == {f"recibida:{i}": "2026-01-20"}
    assert b.hoja(2025)["version"] == 0 and not (b.datos / "apuntes-2025.json").exists()
    assert [(x["clave"], x["valor"]) for x in C.pendientes(preparar(b, 2026, 4)["caja"], 2026)] == [(f"recibida:{i}", "2026-01-20")]
