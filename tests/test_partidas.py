import shutil

import openpyxl
import pytest

from facturas import partidas as P
from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.ejemplo import crear as ejemplo
from facturas.partidas_excel import excel
from facturas.propuestas import Propuestas

PAN, ACEITE = "B00000018", "B00000059"


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "bar")
    return Bandeja(tmp_path / "bar")


def _saldos(r):
    return {
        s["cuenta"]: round(s["debe"] - s["haber"], 2)
        for s in P.sumas_y_saldos(r["asientos"], antes_de_cerrar=False)
    }


def test_lo_basico_cuadra(b):
    r = P.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    for a in r["asientos"]:
        assert round(sum(x["debe"] for x in a["apuntes"]), 2) == round(
            sum(x["haber"] for x in a["apuntes"]), 2
        ), a
    assert [a["n"] for a in r["asientos"]] == list(range(1, len(r["asientos"]) + 1))
    bal = P.balance(r["asientos"])
    assert bal["total_activo"] == bal["total_pasivo"]
    assert "sin tipo de gasto" in r["avisos"][0]


def test_un_año_completo(b):
    p = Propuestas(b)
    for x in (
        p.proponer(
            "tipo_proveedor",
            None,
            {"año": 2026, "nif": PAN, "concepto": "G01"},
            "x",
            "a",
        ),
        p.proponer(
            "bien_alta",
            None,
            {
                "nombre": "Freidora",
                "clase": "maquinaria",
                "fecha": "2026-03-12",
                "factura": next(
                    f["id"] for f in b.todas() if f["datos"]["nif_emisor"] == ACEITE
                ),
            },
            "x",
            "a",
        ),
    ):
        p.aceptar(x["id"], con_avisos=True)
    v = b.bienes
    b.bienes = v | {
        "version": v["version"] + 1,
        "lista": [
            *v["lista"],
            {
                "id": "viejo",
                "nombre": "Cafetera",
                "clase": "maquinaria",
                "fecha": "2024-07-01",
                "valor": "3000",
                "porcentaje": "",
                "afecto": "",
                "escaso": "",
                "baja": "",
                "factura": "",
            },
        ],
    }
    hoja = b.hoja(2026)
    hoja["ingresos"] = {
        "1": [
            {
                "fecha": "2026-01-31",
                "numero": "",
                "hasta": "",
                "nif": "",
                "nombre": "Caja de enero",
                "base": "2000",
                "tipo": "10",
                "cuota": "",
                "retencion": "",
            },
            {
                "fecha": "2026-02-15",
                "numero": "F1",
                "hasta": "",
                "nif": "B12345674",
                "nombre": "Cliente SL",
                "base": "500",
                "tipo": "21",
                "cuota": "",
                "retencion": "75",
            },
        ]
    }
    hoja["otros"] = {
        "1": [
            {
                "fecha": "2026-01-31",
                "concepto": "G04",
                "nombre": "Nómina de enero",
                "importe": "1200",
                "nif": "00000002W",
                "retencion": "120",
            },
            {
                "fecha": "2026-01-31",
                "concepto": "G45",
                "nombre": "Cuota de autónomo",
                "importe": "300",
                "nif": "",
                "retencion": "",
            },
        ]
    }
    b.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1})
    banco = Banco(b)
    banco.meter(
        "e.csv",
        (
            "Cuenta;ES00 1111 2222 00 3333334444\n\nFecha;Fecha valor;Movimiento;Más datos;Importe;Saldo\n"
            "05/01/2026;;INGRESO EFECTIVO;;+500,00;5.500,00\n"
            "05/02/2026;;TRANSFERENCIA 77;;-218,40;5.281,60\n"
            "10/02/2026;;CARGO RARO;;-50,00;5.231,60\n"
        ).encode("cp1252"),
    )
    movs = {m["texto"]: m["id"] for m in banco.ver()["movimientos"]}
    pan = next(
        f["id"]
        for f in b.todas()
        if f["datos"]["nif_emisor"] == PAN and f["datos"]["fecha"] == "2026-01-31"
    )
    assert banco.unir(movs["TRANSFERENCIA 77"], [pan])
    banco.entrada(movs["INGRESO EFECTIVO"], "venta")

    r = P.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    s = _saldos(r)
    g = {x["cuenta"]: round(x["debe"] - x["haber"], 2) for x in P.sumas_y_saldos(r["asientos"])}  # antes de cerrar: gastos e ingresos
    assert s["572"] == 5231.6  # el saldo real del extracto al final
    apertura = r["asientos"][0]
    assert apertura["concepto"] == "Asiento de apertura" and {
        (x["cuenta"], x["debe"], x["haber"]) for x in apertura["apuntes"]
    } >= {("572", 5000, 0), ("213", 3000, 0)}
    assert next(
        x["haber"] for x in apertura["apuntes"] if x["cuenta"] == "2813"
    ) == round(3000 * 0.12 * 549 / 365, 2)  # lo amortizado en 2024 y 2025
    assert s["555"] == 50  # el cargo sin explicar
    assert (
        s["4751"] == -120
        and s["465"] == -1080
        and s["473"] == 75
        and s["570"] == 2200 - 500
    )  # caja: ventas menos lo ingresado en el banco
    assert s["400"] == round(
        -(206.44), 2
    )  # pagada la de enero; la de febrero sigue debiéndose
    assert s["213"] == 3180 and g["681"] > 0 and g["640"] == 1200 and g["642"] == 300 and s["681"] == 0
    bal = P.balance(r["asientos"])
    filas, resultado = P.pyg(r["asientos"])
    assert bal["total_activo"] == bal["total_pasivo"] and s["129"] == -resultado
    irpf = r["comprobaciones"][1]
    assert (
        round(2500 - irpf["modelos"], 2) == resultado
    )  # ingresos menos los gastos del 130 (sin difícil justificación)
    assert not [a for a in r["avisos"] if "no cuadra" in a]

    f = excel(b.carpeta / "c.xlsx", r)
    wb = openpyxl.load_workbook(f)
    assert wb.sheetnames == [
        "Comprobaciones",
        "Balance",
        "Pérdidas y ganancias",
        "Sumas y saldos",
        "Diario",
        "Mayor",
    ]
    assert (
        wb["Pérdidas y ganancias"].cell(wb["Pérdidas y ganancias"].max_row - 2, 2).value
        == resultado
    )


def test_no_se_lleva_en_modulos(b):
    hoja = b.hoja(2026)
    hoja["datos"] = {"metodo_irpf": "modulos", "regimen_iva": "simplificado"}
    b.guardar_hoja(2026, hoja)
    with pytest.raises(P.NoSeLleva):
        P.llevar(b, 2026)


def test_pantalla_y_mcp(b, tmp_path):
    import json

    from facturas.despacho import Despacho
    from facturas.mcp import Servidor
    from test_usuarios import _pedir
    from facturas.pantalla import servidor
    import threading

    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = _pedir(s)
        r = pedir("GET", "/api/contabilidad/2026")[1]
        assert (
            r["balance"]["total_activo"] == r["balance"]["total_pasivo"]
            and r["comprobaciones"]
        )
        libros = pedir("GET", "/api/contabilidad/2026/diario")[1]
        assert "629" in libros["mayor"] and [x["n"] for x in libros["asientos"]] == list(range(1, len(libros["asientos"]) + 1))
        assert pedir("GET", "/api/contabilidad/plan")[1]["629"] == "Otros servicios"
        assert (
            pedir("POST", "/api/contabilidad/2026/excel", {})[1]["fichero"]
            == "Contabilidad 2026.xlsx"
        )
        assert (b.carpeta / "trimestres" / "Contabilidad 2026.xlsx").exists()
    finally:
        s.shutdown()
        s.server_close()
    d = Despacho(tmp_path / "d.json")
    d.alta("bar", b.carpeta)
    m = Servidor(d)
    for que, clave in (
        ("comprobaciones", "comprobaciones"),
        ("balance", "total_activo"),
        ("pyg", "resultado"),
        ("sumas", "cuentas"),
        ("diario", "asientos"),
    ):
        res = m.atender(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "contabilidad",
                    "arguments": {"cliente": "bar", "año": 2026, "que": que},
                },
            }
        )
        assert clave in json.loads(res["result"]["content"][0]["text"]), que
    res = m.atender(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "contabilidad",
                "arguments": {
                    "cliente": "bar",
                    "año": 2026,
                    "que": "mayor",
                    "cuenta": "410",
                },
            },
        }
    )
    assert json.loads(res["result"]["content"][0]["text"])["saldo"] < 0


def _ingreso(b, año, t, fecha, base, tipo="10", nif="", nombre="Caja"):
    hoja = b.hoja(año)
    hoja["ingresos"].setdefault(str(t), []).append({"fecha": fecha, "numero": "", "hasta": "", "nif": nif, "nombre": nombre, "base": str(base),
                                                    "tipo": tipo, "cuota": "", "retencion": ""})
    b.guardar_hoja(año, hoja | {"version": hoja["version"] + 1})


def test_cierre_y_apertura_escrita(b):
    r = P.llevar(b, 2026)
    cierre = r["asientos"][-1]
    assert cierre["concepto"] == "Asiento de cierre"
    saldo = {}
    for a in r["asientos"]:
        for x in a["apuntes"]:
            saldo[x["cuenta"]] = round(saldo.get(x["cuenta"], 0) + x["debe"] - x["haber"], 2)
    assert not any(saldo.values())  # tras el cierre, todo a cero
    assert P.balance(r["asientos"])["total_activo"] == 62.24 and P.mayor(r["asientos"])["410"]["saldo"] < 0  # sin el cierre

    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"apertura": [{"cuenta": "572", "debe": "1.000,00", "haber": ""}, {"cuenta": "102", "debe": "", "haber": "900"},
                                              {"cuenta": "nada", "debe": "1"}]})
    r = P.llevar(b, 2026)
    a = r["asientos"][0]
    assert a["origen"] == r["apertura"] == "Escrita a mano" and {(x["cuenta"], x["debe"], x["haber"]) for x in a["apuntes"]} == {("572", 1000, 0), ("102", 0, 900), ("555", 0, 100)}
    assert any("no cuadra" in x for x in r["avisos"]) and any("línea 3" in x for x in r["avisos"])


def test_dos_años_y_pagos_de_impuestos(b):
    from test_pantalla import BUENA, meter

    vieja = meter(b, "vieja", {**BUENA, "numero_factura": "V-1", "fecha": "2025-12-10", "total": 1100})
    b.decidir(vieja, "aprobada", {**BUENA, "numero_factura": "V-1", "fecha": "2025-12-10"})
    _ingreso(b, 2025, 4, "2025-12-20", 3000)  # IVA del 4T de 2025: 300 - 100 = 200, a pagar en enero
    _ingreso(b, 2026, 1, "2026-02-20", 2000)  # IVA del 1T de 2026: 200 - 62,24, a pagar en abril
    banco = Banco(b)
    banco.meter("e.csv", ("Fecha;Concepto;Importe\n"
                          "15/01/2026;TRANSFERENCIA EJEMPLO SL;-1100,00\n"
                          "20/01/2026;AEAT MODELO 303;-200,00\n"
                          "20/04/2026;AEAT MODELO 303;-137,76\n"
                          "20/04/2026;AEAT MODELO 130;-5,00\n").encode())
    movs = {(m["fecha"], m["importe"]): m["id"] for m in banco.ver()["movimientos"]}
    assert banco.unir(movs["2026-01-15", -1100], [vieja])

    r25 = P.llevar(b, 2025)
    assert r25["debido"][vieja] == ["410", 1100] and r25["apertura"] == "Bienes de inversión y banco"
    r = P.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    apertura = {x["cuenta"]: round(x["debe"] - x["haber"], 2) for x in r["asientos"][0]["apuntes"]}
    assert r["asientos"][0]["origen"] == "Cierre de 2025" and apertura["4750"] == -200 and apertura["410"] == -1100
    assert "129" not in apertura and "102" in apertura  # el resultado de 2025, al capital del titular
    s = {x["cuenta"]: round(x["debe"] - x["haber"], 2) for x in P.sumas_y_saldos(r["asientos"], antes_de_cerrar=False)}
    assert s["4750"] == 0  # el 4T de 2025 pagado en enero y el 1T de 2026 en abril; los demás trimestres no salen a pagar
    assert s["410"] < 0 and "555" in s  # la factura vieja ya no se debe; el cargo del 130 de 5 € no casa (el 130 sale a cero) y queda pendiente
    assert any("pago de un impuesto" in a for a in r["avisos"])
    pago = next(a for a in r["asientos"] if a["concepto"].startswith("Pago: TRANSFERENCIA EJEMPLO"))
    assert {(x["cuenta"], x["debe"]) for x in pago["apuntes"] if x["debe"]} == {("410", 1100)}


def _caso(carpeta, año, que=None, ventas=10000):
    """Un taller inventado, montado como lo haría una persona (`tests/casos/comun.Caso`): una venta al trimestre y lo que añada `que`."""
    import sys

    from medicion.casos import CASOS

    if str(CASOS) not in sys.path:
        sys.path.insert(0, str(CASOS))
    from comun import Caso

    c = Caso(carpeta, "Taller Inventado", "00000013J", año)
    c.datos = {"epigrafe": "6151"}
    for t in range(1, 5) if ventas else ():
        c.ingreso(f"{año}-{3 * t:02d}-28", f"V{año}-{t}", "A00012203", "Cliente de Fábula SA", ventas)
    if que:
        que(c)
    c.terminar()
    return Bandeja(carpeta)


def test_la_cuenta_de_resultados_da_siempre_el_resultado_de_la_129(b):
    """Toda cuenta de los grupos 6 y 7 está en alguna partida (la variación de existencias, los ajustes del IVA de la prorrata, un deterioro) o, si no
    tiene partida en el modelo, en una fila aparte: lo que enseña la pantalla es lo que la regularización lleva a la 129. Antes, la 61, la 634
    y la 639 y las cuentas de un ajuste a mano se quedaban fuera y el resultado de la pantalla no era el del balance."""
    antes, resultado_antes = P.pyg(P.llevar(b, 2026)["asientos"])
    antes = dict(antes)

    def ajuste(concepto, debe, haber, n):
        return {"fecha": "2026-12-31", "concepto": concepto, "apuntes": [{"cuenta": debe, "debe": n, "haber": ""}, {"cuenta": haber, "debe": "", "haber": n}]}

    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1, "ajustes": [
        ajuste("Existencias finales", "300", "610", "500,00"), ajuste("Prorrata definitiva", "472", "639", "40,00"),
        ajuste("IVA que no se deduce", "634", "472", "15,00"), ajuste("Deterioro de un cliente", "694", "490", "100,00"),
        ajuste("Intereses de la cuenta", "572", "769", "5,00"), ajuste("Una cuenta que no existe", "619", "410", "3,00")]})
    r = P.llevar(b, 2026)
    filas, resultado = P.pyg(r["asientos"])
    filas = dict(filas)
    assert resultado == -_saldos(r)["129"] == round(resultado_antes + 500 + 40 - 15 - 100 + 5 - 3, 2)
    assert filas["4. Aprovisionamientos"] == round(antes.get("4. Aprovisionamientos", 0) + 500 - 3, 2)  # la 619 cuelga de la 61
    assert filas["7. Otros gastos de explotación"] == round(antes.get("7. Otros gastos de explotación", 0) + 40 - 15 - 100, 2)
    assert filas["13. Ingresos financieros"] == 5 and P.SIN_PARTIDA not in {**filas, **antes}
    # la que no está en el modelo (la 77 a secas no dice de qué es)
    b.guardar_hoja(2026, b.hoja(2026) | {"ajustes": [ajuste("Una cuenta que no existe", "570", "777", "3,00")]})
    assert dict(P.pyg(P.llevar(b, 2026)["asientos"])[0])[P.SIN_PARTIDA] == 3


def test_un_bien_facturado_en_diciembre_y_en_uso_desde_enero_no_se_da_de_alta_dos_veces(tmp_path):
    """La factura de la máquina es de diciembre (el diario de ese año ya la lleva a su cuenta) y se empieza a usar en enero, que es la
    fecha del bien. Al año siguiente viene en la apertura: antes se daba de alta otra vez, contra el titular, y el balance la tenía dos veces."""
    from facturas.cuentas import guardar_bienes

    maquinas = ("Máquinas de Fábula SA", "A00011197")
    b = _caso(tmp_path / "t", 2026, lambda c: (c.trato(maquinas[1], "INV"), c.recibida(*maquinas, "MQ-26-12", "2026-12-20", [("Torno", 10000, 21)])))
    torno = next(f["id"] for f in b.todas() if f["datos"]["numero_factura"] == "MQ-26-12")
    guardar_bienes(b, b.bienes["version"], [{"nombre": "Torno", "clase": "maquinaria", "fecha": "2027-01-10", "valor": "10000", "afecto": "100", "factura": torno}])
    b = _caso(tmp_path / "t", 2027, lambda c: c.trato(maquinas[1], "INV"))
    r26, r27 = P.llevar(b, 2026), P.llevar(b, 2027)
    assert _saldos(r26)["213"] == 10000
    assert r27["apertura"] == "Cierre de 2026" and not [a for a in r27["asientos"] if a["concepto"].startswith("Alta del bien")]
    s = _saldos(r27)
    assert s["213"] == 10000 and s["2813"] == -1170.41 and not s.get("550")  # 12 % de 10.000 por 356 días; nada aportado por el titular
    assert all(c["cuadra"] for c in r27["comprobaciones"]), r27["comprobaciones"]

    # con la apertura escrita a mano (el balance a 1 de enero de otro programa, que ya trae la máquina), tampoco
    hoja = b.hoja(2027)
    b.guardar_hoja(2027, hoja | {"version": hoja["version"] + 1, "apertura": [
        {"cuenta": "213", "debe": "10.000,00", "haber": ""}, {"cuenta": "572", "debe": "2.000,00", "haber": ""}, {"cuenta": "102", "debe": "", "haber": "12.000,00"}]})
    r27 = P.llevar(b, 2027)
    assert r27["apertura"] == "Escrita a mano" and not [a for a in r27["asientos"] if a["concepto"].startswith("Alta del bien")]
    assert _saldos(r27)["213"] == 10000

    # y un bien sin factura, o con la factura de este año, sigue como estaba: el primero lo aporta el titular
    guardar_bienes(b, b.bienes["version"], b.bienes["lista"] + [
        {"nombre": "Banco de trabajo", "clase": "mobiliario", "fecha": "2027-02-01", "valor": "600", "afecto": "100"}])
    r27 = P.llevar(b, 2027)
    assert [a["concepto"] for a in r27["asientos"] if a["concepto"].startswith("Alta del bien")] == ["Alta del bien Banco de trabajo"]
    assert r26["inversiones"] == [torno]  # lo que cada año lleva a una cuenta de inmovilizado desde su factura, para el siguiente


def test_la_baja_de_un_bien_se_avisa_hasta_que_tiene_su_asiento(tmp_path):
    """Al dar de baja un bien sin decir por qué deja de amortizarse, pero no se sabe si se vendió o se tiró: el asiento no se hace y se avisa.
    Antes no se decía y el bien se quedaba en el balance para siempre."""
    b = _caso(tmp_path / "t", 2026, lambda c: c.bienes([
        {"nombre": "Torno", "clase": "maquinaria", "fecha": "2025-01-10", "valor": "10000", "afecto": "100", "baja": "2026-06-30"},
        {"nombre": "Fresadora", "clase": "maquinaria", "fecha": "2025-01-10", "valor": "4000", "afecto": "100"}]))
    r = P.llevar(b, 2026)
    (aviso,) = [a for a in r["avisos"] if "se dio de baja" in a]
    assert "«Torno»" in aviso and "30/06/2026" in aviso and "cuenta 213" in aviso and "2813" in aviso and "no dice por qué" in aviso
    s = _saldos(r)
    assert s["213"] == 14000  # sigue en el balance mientras nadie apunte la baja

    # con el asiento de ajuste que lo saca de su cuenta (vendido por 7.000 €, con 1.760 € amortizados), ya no se avisa
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1, "ajustes": [{"fecha": "2026-06-30", "concepto": "Baja del torno", "apuntes": [
        {"cuenta": "2813", "debe": "1.760,00", "haber": ""}, {"cuenta": "572", "debe": "7.000,00", "haber": ""},
        {"cuenta": "671", "debe": "1.240,00", "haber": ""}, {"cuenta": "213", "debe": "", "haber": "10.000,00"}]}]})
    r = P.llevar(b, 2026)
    assert not [a for a in r["avisos"] if "se dio de baja" in a] and not [a for a in r["avisos"] if a.startswith("El ajuste")]
    assert _saldos(r)["213"] == 4000


def test_el_cargo_del_303_casa_con_lo_que_queda_tras_compensar_el_trimestre_anterior(tmp_path):
    """El 1T sale a compensar (1.050 €) y el 2T, con 4.200 € de diferencia, paga 3.150 €: ese es el cargo del banco. Antes se esperaba
    un pago de 4.200 €, el cargo se quedaba «sin explicar» en la 555 y Hacienda seguía como acreedora al cierre."""
    def año(c):
        c.trato("A00013029", "G01")
        c.recibida("Fábrica de Cables Imaginaria SA", "A00013029", "FC-1", "2026-02-10", [("Material", 10000, 21)])
        c.ingreso("2026-03-20", "V-1", "B00011833", "Hotel Ficticio SL", 5000)
        c.ingreso("2026-05-20", "V-2", "B00011833", "Hotel Ficticio SL", 20000)
        c.ingreso("2026-08-20", "V-3", "B00011833", "Hotel Ficticio SL", 10000)

    b = _caso(tmp_path / "t", 2026, año, ventas=0)
    Banco(b).meter("e.csv", ("Fecha;Concepto;Importe;Saldo\n20/07/2026;AEAT MODELO 303 2T;-3.150,00;16.850,00\n"
                             "20/10/2026;AEAT MODELO 303 3T;-2.100,00;14.750,00\n").encode())
    r = P.llevar(b, 2026)
    pagos = {a["concepto"]: [(x["cuenta"], x["debe"]) for x in a["apuntes"] if x["debe"]] for a in r["asientos"] if "AEAT" in a["concepto"]}
    assert pagos == {"Pago: IVA del 2T (AEAT MODELO 303 2T)": [("4750", 3150)], "Pago: IVA del 3T (AEAT MODELO 303 3T)": [("4750", 2100)]}
    s = _saldos(r)
    assert not s.get("4750") and not s.get("555") and not s.get("4700")
    assert not [a for a in r["avisos"] if "partidas pendientes de aplicación" in a]


def test_el_aviso_del_extracto_sin_saldos_sale_cuando_no_los_trae(tmp_path, molde):
    """El aviso colgaba de si había IVA a compensar del año anterior, no de si el extracto traía saldos: salía con un extracto que los
    trae y faltaba con uno que no, si además había IVA a compensar."""
    con = Bandeja(shutil.copytree(molde, tmp_path / "con"))
    Banco(con).meter("e.csv", "Fecha;Concepto;Importe;Saldo\n05/01/2026;COMISION MANTENIMIENTO;-10,00;4.990,00\n".encode())
    r = P.llevar(con, 2026)
    assert not [a for a in r["avisos"] if "no trae saldos" in a]
    assert {x["cuenta"]: x["debe"] for x in r["asientos"][0]["apuntes"]}["572"] == 5000

    sin = Bandeja(shutil.copytree(molde, tmp_path / "sin"))
    hoja = sin.hoja(2026)
    sin.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1, "datos": hoja["datos"] | {"pendiente": "500"}})
    Banco(sin).meter("e.csv", "Fecha;Concepto;Importe\n05/01/2026;COMISION MANTENIMIENTO;-10,00\n".encode())
    r = P.llevar(sin, 2026)
    abre = {x["cuenta"]: x["debe"] for x in r["asientos"][0]["apuntes"]}
    assert abre["4700"] == 500 and "572" not in abre
    assert [a for a in r["avisos"] if "no trae saldos" in a] == ["El extracto no trae saldos: el banco empieza el año a cero y su saldo final no será el real."]


def test_lo_que_entra_con_los_cuatro_trimestres_presentados_va_al_diario(b):
    """Una factura de diciembre aprobada en febrero, o un bien dado de alta al preparar la renta, ya no caben en ningún 303 ni 130 del año
    (`tardios` de `cuentas.preparar`), pero son gasto del año: el diario los lleva, el IVA de la factura queda pendiente en la 472 y las
    comprobaciones siguen cuadrando, con lo tardío sumado a lo que dice el 130."""
    from test_pantalla import BUENA, meter

    from facturas.cuentas import guardar_bienes, preparar, presentar

    antes = P.llevar(b, 2026)
    presentar(b, 2026, 4)
    guardar_bienes(b, b.bienes["version"], b.bienes["lista"] + [
        {"nombre": "Mesas de la terraza", "clase": "mobiliario", "fecha": "2026-07-01", "valor": "3650", "porcentaje": "", "afecto": "100"}])
    tarde = meter(b, "tarde", {**BUENA, "numero_factura": "T-9", "fecha": "2026-12-10"})
    b.decidir(tarde, "aprobada", {**BUENA, "numero_factura": "T-9", "fecha": "2026-12-10"})
    p = preparar(b, 2026, 4)
    assert sorted((x["t"], x["gasto"], x["deducible"]) for x in p["tardios"]) == [(5, 92, 0), (5, 92, 0), (5, 1000, 100)]  # 3.650 al 10 %: 1 € al día
    assert [m130["02"] for _, m130 in p["modelos"]] == [m130["02"] for _, m130 in preparar(b, 2026, 4)["modelos"]]

    r = P.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    gastos = next(c for c in r["comprobaciones"] if c["que"].startswith("Gastos (6)"))
    assert "más lo que entró con los cuatro trimestres presentados" in gastos["que"]
    assert gastos["modelos"] == round(p["modelos"][-1][1]["02"] - p["modelos"][-1][1]["dificil"] + 1184, 2)
    factura = next(a for a in r["asientos"] if a["concepto"] == "Factura T-9 de Ejemplo SL")
    assert factura["fecha"] == "2026-12-10" and {(x["cuenta"], x["debe"], x["haber"]) for x in factura["apuntes"]} == {("629", 1000, 0), ("472", 100, 0), ("410", 0, 1100)}
    assert [(a["fecha"], x["cuenta"], x["debe"]) for a in r["asientos"] if a["concepto"] == "Amortización: Mesas de la terraza" for x in a["apuntes"] if x["debe"]] == [
        ("2026-09-30", "681", 92), ("2026-12-31", "681", 92)]
    s, s0 = _saldos(r), _saldos(antes)
    assert s["472"] == round(s0.get("472", 0) + 100, 2)  # no entra en la liquidación de ningún trimestre: pendiente de deducir
    assert P.pyg(r["asientos"])[1] == round(P.pyg(antes["asientos"])[1] - 1184, 2)
    (aviso,) = [a for a in r["avisos"] if "cuatro trimestres ya presentados" in a]
    assert "1.184,00 €" in aviso and "Su IVA (100,00 €) queda en la 472" in aviso and "retención" not in aviso
    assert not [a for a in antes["avisos"] if "cuatro trimestres ya presentados" in a]
    bal = P.balance(r["asientos"])
    assert bal["total_activo"] == bal["total_pasivo"]


def test_el_año_avisa_de_las_facturas_que_entraron_con_todo_presentado(b):
    """Una factura del año aprobada con sus cuatro trimestres presentados no está en ningún 303 suyo, ni en su 390, su 347, su 190 o su
    180: la pantalla del año no decía nada (solo la renta y la contabilidad). Ahora dice en qué trimestre entra cada cosa (`tardias`)."""
    from test_pantalla import BUENA, meter

    from facturas.cuentas import anual, presentar

    assert not [x for x in anual(b, 2026)["avisos"] if "cuatro trimestres ya presentados" in x]
    presentar(b, 2026, 4)
    datos = {**BUENA, "numero_factura": "T-9", "fecha": "2026-12-10", "retencion": 150, "total": 950}
    b.decidir(meter(b, "tarde", datos), "aprobada", datos)
    a = anual(b, 2026)
    (aviso,) = [x for g, x in a["graves"] if g == "ojo" and "cuatro trimestres ya presentados" in x]
    assert "tarde.pdf" in aviso and "Su IVA (100,00 €) se deduce en el 1T de 2027." in aviso
    assert "Su retención (150,00 €) va en el 111 o el 115 del 1T de 2027." in aviso
    assert not [f for f in a["190"] if f["nif"] == "B12345674"] and not [d for d in a["347"] if d["nif"] == "B12345674"]  # lo que dice el aviso


def test_lo_que_cobra_quien_presta_servicios_va_a_la_705():
    """Todo iba a «Ventas de mercaderías» (700), también lo de una abogada o un taller."""
    from facturas.pgc import de_ventas

    assert [de_ventas(*x) for x in (("731", "A05"), ("861.2", "A01"), ("691.2", "A03"), ("722", "A03"), ("681", "A03"), ("972.1", "A03"))] == ["705"] * 6
    assert [de_ventas(*x) for x in (("673.2", "A03"), ("647.1", "A03"), ("659.4", "A03"), ("", "A03"), ("419", "A03"))] == ["700"] * 5


def test_la_caja_no_acaba_el_año_por_debajo_de_cero(tmp_path):
    """Por el banco entra más, con la tarjeta de los clientes, que lo apuntado como vendido: faltan ventas, y se dice cuánto."""
    def con(nombre, entra):
        b = _caso(tmp_path / nombre, 2026, lambda c: c.ingreso("2026-03-28", "V1", "", "Ventas del día", 10000), ventas=0)  # con su IVA, 12.100 €
        Banco(b).meter("e.csv", f"Fecha;Concepto;Importe;Saldo\n31/03/2026;LIQ TPV COMERCIO;{entra},00;{entra + 500},00\n".encode())
        r = P.llevar(b, 2026)
        return _saldos(r)["570"], [a for a in r["avisos"] if "570" in a]

    assert con("justo", 12100) == (0, []) and con("de menos", 8000) == (4100, [])  # lo que se cobró en efectivo
    falta, avisos = con("de más", 12890)
    assert falta == -790 and len(avisos) == 1 and "acaba el año con 790,00 € menos que cero" in avisos[0] and "Faltan ventas por apuntar" in avisos[0]


def _sl(carpeta, año=2026, **datos):
    """Una sociedad sin nada apuntado."""
    b = Bandeja(carpeta)
    b.negocio = {"nombre": "Nueva Inventada SL", "nif": "B00011197"}
    b.guardar_hoja(año, b.hoja(año) | {"version": 1, "datos": {"epigrafe": "844", "forma": "sociedad", "capital": "3.000", "constitucion": "2026-02-01", "nueva_creacion": "si"} | datos})
    return b


def _lineas(r, concepto):
    return [(a["fecha"], [(x["cuenta"], x["debe"], x["haber"]) for x in a["apuntes"]]) for a in r["asientos"] if a["concepto"].startswith(concepto)]


def test_una_sociedad_en_su_primer_año(tmp_path):
    """Abría el 1 de enero, antes de existir, con todo su capital como pérdidas de años anteriores (121); y al decir en el banco que lo habían puesto los socios quedaba
    además una deuda con ellos: el patrimonio era cero. Ahora se constituye su día: el capital lo deben los socios (5580) hasta que lo ponen."""
    from facturas.cuentas_anuales import preparar as cuentas

    b = _sl(tmp_path / "sl")
    r = P.llevar(b, 2026)
    assert _lineas(r, "Constitución") == [("2026-02-01", [("100", 0, 3000), ("5580", 3000, 0)])] and r["apertura"] == "Constitución de la sociedad"
    assert any("No consta que los socios hayan puesto 3.000,00 € del capital" in a for a in r["avisos"])
    ca = cuentas(b, 2026)
    assert ca["errores"] == [] and ca["anterior"] is None and (ca["actual"]["12370"], ca["actual"]["20000"], ca["actual"].get("21500", 0)) == (3000, 3000, 0)

    banco = Banco(b)
    banco.meter("e.csv", "Fecha;Concepto;Importe;Saldo\n03/02/2026;INGRESO CAPITAL SOCIAL CONSTITUCION SOCIEDAD;3000,00;3000,00\n04/02/2026;PRESTAMO DE ANA;500,00;3500,00\n".encode())
    capital, prestamo = sorted(banco.ver()["movimientos"], key=lambda m: m["fecha"])
    assert capital["propuesta"] == "capital"  # y no «¿Ventas?»
    for como in ("capital", "propio"):  # lo primero que ponen los socios es el capital, se diga como se diga
        banco.entrada(capital["id"], como)
        banco.entrada(prestamo["id"], "propio")
        r = P.llevar(b, 2026)
        assert _saldos(r) == {"100": -3000, "551": -500, "5580": 0, "572": 3500}
        assert not any("del capital" in a for a in r["avisos"])
    ca = cuentas(b, 2026)["actual"]
    assert (ca["20000"], ca["32390"], ca["12370"]) == (3000, 500, 0)


def test_antes_de_constituirse_no_hay_asientos(tmp_path):
    """Lo de antes (la factura del notario, la apertura escrita a mano) se apunta el día de la constitución; y el año de antes, sin existir, no tiene capital."""
    b = _sl(tmp_path / "sl")
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"otros": {"1": [{"fecha": "2026-01-20", "concepto": "G22", "nombre": "Notaría", "importe": "300", "nif": "", "retencion": ""}]}})
    r = P.llevar(b, 2026)
    assert [a["fecha"] for a in r["asientos"]][:2] == ["2026-02-01"] * 2 and r["asientos"][0]["concepto"] == "Constitución de la sociedad"
    b.guardar_hoja(2026, hoja | {"apertura": [{"cuenta": "572", "debe": "3000", "haber": ""}, {"cuenta": "100", "debe": "", "haber": "3000"}]})
    assert _lineas(P.llevar(b, 2026), "Asiento de apertura") == [("2026-02-01", [("572", 3000, 0), ("100", 0, 3000)])]
    b.guardar_hoja(2025, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "datos": hoja["datos"]})
    assert P.llevar(b, 2025)["asientos"] == []


def test_el_capital_que_se_pone_con_un_bien(tmp_path):
    from facturas.cuentas import guardar_bienes

    b = _sl(tmp_path / "sl")
    guardar_bienes(b, b.bienes["version"], [{"nombre": "Torno del socio", "clase": "maquinaria", "fecha": "2026-02-01", "valor": "3500", "afecto": "100"}])
    r = P.llevar(b, 2026)
    assert _lineas(r, "Alta del bien") == [("2026-02-01", [("213", 3500, 0), ("5580", 0, 3000), ("551", 0, 500)])]


def test_las_nominas_la_seguridad_social_y_el_prestamo_van_a_su_cuenta(tmp_path):
    """El banco paga a los empleados su neto, a la Seguridad Social la parte de la empresa y la de ellos, y al banco la cuota con sus intereses. Todo lo de personal iba a la
    465 y los intereses escritos a mano se quedaban para siempre en la 410. A mano: sueldo 2.000 − 300 de IRPF − 130 suyos = 1.570; 600 + 130 = 730 a la TGSS."""
    b = _sl(tmp_path / "sl", constitucion="2020-01-01")
    otros = {}
    for mes in range(1, 13):
        otros.setdefault(str((mes - 1) // 3 + 1), []).extend([
            {"fecha": f"2026-{mes:02d}-28", "concepto": "G04", "nombre": "Nómina", "importe": "2000", "nif": "00000002W", "retencion": "300", "ss": "130"},
            {"fecha": f"2026-{mes:02d}-28", "concepto": "G05", "nombre": "Seguridad Social", "importe": "600", "nif": "", "retencion": ""}])
    otros["1"].append({"fecha": "2026-03-31", "concepto": "G23", "nombre": "Intereses del préstamo", "importe": "85,40", "nif": "", "retencion": ""})
    b.guardar_hoja(2026, b.hoja(2026) | {"otros": otros})
    lineas = [f"28/{mes:02d}/2026;NOMINA ANA;-1570,00" for mes in range(1, 13)] + [f"27/{mes:02d}/2026;ADEUDO TGSS COTIZACION;-730,00" for mes in range(2, 13)]
    lineas += ["10/02/2026;ABONO PRESTAMO;20000,00", "10/03/2026;CUOTA PRESTAMO;-585,40"]
    banco = Banco(b)
    banco.meter("e.csv", ("Fecha;Concepto;Importe\n" + "\n".join(lineas) + "\n").encode())
    assert {"seguros", "socio", "dividendo"} <= {k for k, *_ in banco.ver()["tipos"]} and {"G45", "G46"} <= set(banco.ver()["fuera"])
    for m in banco.ver()["movimientos"]:
        if m["importe"] > 0:
            banco.entrada(m["id"], "prestamo")
        else:  # las de la TGSS, dichas como antes, todo junto: por el texto se sabe cuál es
            banco.no_lleva(m["id"], "prestamo" if "CUOTA" in m["texto"] else "nomina")
    r = P.llevar(b, 2026)
    s = _saldos(r)
    assert (s["465"], s["476"], s["170"], s.get("410", 0), s["4751"]) == (0, -730, -19500, 0, -3600)  # queda por pagar lo de diciembre
    assert not any("se les descuenta de la nómina" in a for a in r["avisos"])
    for m in banco.ver()["movimientos"]:
        if "TGSS" in m["texto"]:
            banco.no_lleva(m["id"], "seguros")
    assert _saldos(P.llevar(b, 2026)) == s
    # sin escribir lo que paga el trabajador no cuadra ninguna de las dos, y se dice
    for filas in otros.values():
        for x in filas:
            x.pop("ss", None)
    b.guardar_hoja(2026, b.hoja(2026) | {"otros": otros})
    r = P.llevar(b, 2026)
    assert (_saldos(r)["465"], _saldos(r)["476"]) == (-1560, 830) and any("(465): falta la parte que pagan ellos" in a for a in r["avisos"])


def test_lo_de_los_socios_tiene_su_cuenta(tmp_path):
    """El anticipo a un socio solo cabía en «No es un gasto»: iba a la 555, y su aviso seguía aunque se llevara a la 551 con un ajuste."""
    b = _sl(tmp_path / "sl", constitucion="2020-01-01")
    banco = Banco(b)
    banco.meter("e.csv", "Fecha;Concepto;Importe\n10/02/2026;TRANSF ANA PEREZ;-900,00\n11/02/2026;OTRA COSA;-50,00\n".encode())
    ana, otra = (next(m["id"] for m in banco.ver()["movimientos"] if t in m["texto"]) for t in ("ANA", "OTRA"))
    banco.no_lleva(ana, "")
    banco.no_lleva(otra, "")
    assert any("2 movimientos del banco van a" in a for a in P.llevar(b, 2026)["avisos"])
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"ajustes": [{"id": "a", "fecha": "2026-02-11", "concepto": "Anticipos", "apuntes": [
        {"cuenta": "551", "debe": "950", "haber": ""}, {"cuenta": "555", "debe": "", "haber": "950"}]}]})
    r = P.llevar(b, 2026)
    assert _saldos(r)["551"] == 950 and not any("partidas pendientes" in a for a in r["avisos"])
    b.guardar_hoja(2026, hoja)
    banco.no_lleva(ana, "socio")
    banco.no_lleva(otra, "dividendo")
    s = _saldos(P.llevar(b, 2026))
    assert (s["551"], s["526"], s.get("555", 0)) == (900, 50, 0)


def test_la_seguridad_social_del_trabajador_va_en_su_sueldo():
    from facturas.apuntes import leer, limpiar

    fila = {"fecha": "2026-01-31", "concepto": "G04", "nombre": "Ana", "importe": "2000", "nif": "", "retencion": "300", "ss": "130", "no_deduce": ""}
    crudo = {"ingresos": [], "otros": [fila], "tratos": {}, "datos": {}}
    limpia = limpiar(crudo)["otros"][0]
    assert limpia["ss"] == "130" and "no_deduce" not in limpia  # lo que no se escribe no se guarda

    def lee(**mas):
        _, otros, _, _, errores = leer({"ingresos": {}, "otros": {"1": [fila | mas]}, "tratos": {}, "datos": {}}, 2026)
        return [x.get("ss") for x in otros], [e["texto"] for e in errores]
    assert lee() == ([130], [])
    assert lee(concepto="G05")[1] == ["esto es lo que se le descuenta a un trabajador de su sueldo: va en la línea del sueldo"]
    assert lee(ss="1.800") == ([], ["con la retención, pasa del sueldo"])
