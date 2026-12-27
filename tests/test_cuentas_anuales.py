import json
import shutil
import threading

import openpyxl
import pytest

from facturas import cuentas_anuales as ca
from facturas import partidas as P
from facturas.bandeja import Bandeja
from facturas.cuentas_anuales import _e, aplicacion, certificacion, excel, huella, preparar
from facturas.ejemplo import crear as ejemplo
from test_sociedades import _sociedad


def test_aplicacion_del_resultado():
    # beneficio: compensa pérdidas, 10 % a reserva legal hasta el 20 % del capital y el resto a voluntarias
    assert aplicacion(10000, 3000, 0, 2000) == [
        ("A compensar resultados negativos de ejercicios anteriores", "121", 2000),
        ("A reserva legal", "112", 600),
        ("A reservas voluntarias", "113", 7400),
    ]
    assert aplicacion(10000, 100000, 0, 0)[0] == ("A reserva legal", "112", 1000)
    assert aplicacion(10000, 3000, 600, 0) == [
        ("A reservas voluntarias", "113", 10000)
    ]  # la reserva legal ya llega al 20 %
    assert aplicacion(-500, 3000) == [
        ("A resultados negativos de ejercicios anteriores", "121", 500)
    ]
    assert aplicacion(0, 3000) == []


def test_reserva_legal_de_una_limitada_con_menos_de_3000_de_capital():
    """Con 1 € de capital, el 20 % del beneficio hasta que con él sume 3.000 € (art. 4.1 de la Ley de Sociedades de Capital), y no el 20 % de ese euro."""
    legal = lambda *x: dict((c, i) for _, c, i in aplicacion(*x)).get("112", 0)  # noqa: E731
    assert [legal(10000, 1), legal(20000, 1), legal(20000, 1, 2500), legal(20000, 1, 2999), legal(10000, 1000, 0, 4000)] == [2000, 2999, 499, 0, 1200]
    assert [legal(10000, 3000), legal(500, 3000), legal(10000, 0)] == [600, 50, 0]
    # con 2.900 €, el 20 % acaba en 100 €, pero el 10 % sigue hasta los 580 €, que son el 20 % del capital (art. 274, «en todo caso»)
    assert [legal(500, 2900), legal(10000, 2900), legal(1000, 2900, 100), legal(1000, 2900, 580), legal(10000, 2500)] == [100, 580, 100, 0, 500]
    filas = [("A dividendos", "526", 10000)]
    texto, = ca.avisos_reparto(filas, aplicacion(10000, 1), {"20000": 10001}, 1)
    assert "tienen que ir 2.000,00 € (el 20 % del beneficio, hasta que con el capital sume 3.000 €: art. 4.1" in texto
    texto, = ca.avisos_reparto(filas, aplicacion(10000, 2900), {"20000": 12900}, 2900)
    assert "tienen que ir 580,00 € (el 10 % del beneficio, hasta que llegue al 20 % del capital: art. 274" in texto


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def sl(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2025, 20000)
    _sociedad(b, 2026, 30000)
    return b


def test_cuentas_de_una_sociedad(sl):
    ca = preparar(sl, 2026)
    c, a = ca["actual"], ca["anterior"]
    assert (
        ca["errores"] == []
        and c["10000"] == c["30000"]
        and c["21700"] == c["49500"] == P.pyg(P.llevar(sl, 2026)["asientos"])[1]
    )
    assert (
        c["21110"] == 3000 and c["40100"] == 30000 and c["41900"] < 0 and c["12382"] > 0
    )
    assert (
        a["40100"] == 20000 and a["21700"] == a["49500"] and a["21500"] == -3000
    )  # 2025: la apertura sin saldos dejó pérdidas de antes
    assert c["21360"] == round(
        a["21700"] - 3000, 2
    )  # el resultado de 2025, compensado y a reservas
    assert any(
        "efectivo sale negativo" in x for x in ca["avisos"]
    )  # los 202 se pagan del banco y no hay extracto
    texto = dict(ca["memoria"])
    assert (
        "Plan General de Contabilidad de Pequeñas y Medianas Empresas"
        in texto["2. Bases de presentación de las cuentas anuales"]
    )
    assert f"({_e(c['49500'])} €)" in texto["3. Aplicación de resultados"]  # importes a la española
    cert = certificacion(ca, huella="ABC=")
    assert "huella digital SHA-256 ABC=" in cert and "2026" in cert

    f = excel(sl.carpeta / "ca.xlsx", ca)
    wb = openpyxl.load_workbook(f)
    assert wb.sheetnames == [
        "Comprobaciones",
        "Balance",
        "Pérdidas y ganancias",
        "Aplicación del resultado",
        "Memoria",
        "Certificación",
    ]
    balance = {r[0]: r[2] for r in wb["Balance"].iter_rows(values_only=True) if r[0]}
    assert balance["10000"] == c["10000"] and balance["30000"] == c["30000"]
    assert len(huella(f)) == 44  # SHA-256 en Base64


def test_autonomo_no_tiene(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "a")
    with pytest.raises(P.NoSeLleva, match="sociedades"):
        preparar(Bandeja(tmp_path / "a"), 2026)


def test_pantalla_y_agente(sl, tmp_path):
    from facturas.despacho import Despacho
    from facturas.mcp import Servidor
    from facturas.pantalla import servidor
    from test_usuarios import _pedir

    s = servidor(sl, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = _pedir(s)
        ca = pedir("GET", "/api/contabilidad/2026")[1]["cuentas_anuales"]
        assert (
            ca["errores"] == []
            and ca["hay_anterior"]
            and any(l[0] == "49500" for l in ca["pyg"])
        )
        assert (
            pedir("POST", "/api/contabilidad/2026/cuentas_anuales", {})[1]["fichero"]
            == "Cuentas anuales 2026.xlsx"
        )
    finally:
        s.shutdown()
        s.server_close()
    d = Despacho(tmp_path / "d.json")
    d.alta("sl", sl.carpeta)
    r = Servidor(d).atender(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "contabilidad",
                "arguments": {"cliente": "sl", "año": 2026, "que": "cuentas_anuales"},
            },
        }
    )
    x = json.loads(r["result"]["content"][0]["text"])
    assert (
        x["cuadres"] == ["todo cuadra"]
        and next(l for l in x["balance"] if l["codigo"] == "21110")["ejercicio"] == 3000
    )


def test_el_excel_y_el_agente_llevan_la_memoria_que_se_ha_escrito(sl, tmp_path):
    """El Excel de las cuentas y el agente enseñaban siempre el borrador, con sus «[completar]», aunque la memoria estuviera ya escrita en «Contabilidad»."""
    from facturas import contable
    from facturas.despacho import Despacho
    from facturas.mcp import Servidor
    from test_ajustes import _llamar

    dep, socios = contable.deposito(sl, 2026), "12. Operaciones con partes vinculadas"
    contable.guardar_deposito(sl, 2026, {"version": dep["version"], "datos": dep["datos"], "memoria": [[t, "No ha habido ninguna." if t == socios else x] for t, x in dep["memoria"]]})
    en_excel = dict(openpyxl.load_workbook(excel(tmp_path / "c.xlsx", suyas := preparar(sl, 2026)))["Memoria"].iter_rows(values_only=True))
    assert en_excel[socios] == "No ha habido ninguna." and en_excel["8. Fondos propios"] == dict(suyas["memoria"])["8. Fondos propios"] and "[" in dict(suyas["memoria"])[socios]
    (d := Despacho(tmp_path / "d.json")).alta("sl", sl.carpeta)
    assert [socios, "No ha habido ninguna."] in _llamar(Servidor(d), "contabilidad", cliente="sl", año=2026, que="cuentas_anuales")[1]["memoria"]


def test_la_memoria_solo_lista_los_bienes_del_ejercicio(sl):
    """El apartado 5 listaba todos los bienes de la carpeta: también los comprados después del cierre y los dados de baja años antes,
    que no están en el inmovilizado del balance."""
    from facturas.cuentas import guardar_bienes

    guardar_bienes(sl, sl.bienes["version"], [
        {"nombre": "Horno", "clase": "maquinaria", "fecha": "2025-03-01", "valor": "5000", "afecto": "100"},
        {"nombre": "Furgoneta nueva", "clase": "vehiculo", "fecha": "2027-02-01", "valor": "20000", "afecto": "100"},
        {"nombre": "Impresora vieja", "clase": "informatica", "fecha": "2020-01-01", "valor": "300", "afecto": "100", "baja": "2023-06-30"},
        {"nombre": "Cafetera", "clase": "maquinaria", "fecha": "2025-03-01", "valor": "900", "afecto": "100", "baja": "2026-09-30"}])
    texto = dict(preparar(sl, 2026)["memoria"])["5. Inmovilizado material, intangible e inversiones inmobiliarias"]
    assert "Horno: valor 5.000,00 €" in texto and "Furgoneta nueva" not in texto and "Impresora vieja" not in texto
    assert "Cafetera: valor 900,00 €" in texto and texto.endswith("Dado de baja el 30/09/2026.")
    assert "Dado de baja" not in dict(preparar(sl, 2025)["memoria"])["5. Inmovilizado material, intangible e inversiones inmobiliarias"]


def test_todas_las_cuentas_del_cuadro_tienen_su_casilla():
    """El reparto es el de la columna «N.º cuentas» de los modelos del RD 1515/2007: cada cuenta del cuadro, a una casilla que existe y no es
    una suma. Sin ella, las de una apertura traída de otro programa descuadraban el balance."""
    from facturas.pgc import _cuadro

    hojas = {c for c, _, _ in (*ca.ACTIVO, *ca.PASIVO, *ca.PYG)} - set(ca.SUMAS)
    cuadro = _cuadro()
    sin = {c for c in cuadro if ca._casilla(c, 1) is None and ca._casilla(c, -1) is None}
    # las que dicen lo suyo con cuatro cifras («1605»), y el capital que se considera pasivo, que las pymes no tienen
    sin -= {c for c in sin if any(len(x) == 4 and x.startswith(c) and x not in sin for x in cuadro)}
    assert {c[:2] for c in sin} <= {"13", "15", "19", "50", "55"} and len(sin) < 25
    assert {ca._casilla(c, s) for c in cuadro for s in (1, -1)} - {None} <= hojas
    assert [ca._casilla(c, 100) for c in ("206", "260", "28160001", "5525", "551", "6930", "693", "768", "76")] == [
        "11100", "11500", "11200", "12500", "12500", "40200", "40400", "41700", None]
    assert ca._casilla("5525", -100) == "32390"


def test_una_cuenta_que_el_programa_no_usa_lleva_su_nombre():
    from facturas.pgc import nombre

    assert nombre("480") == nombre("4800001") == "Gastos anticipados" and nombre("430") == "Clientes" and nombre("999") == "999"
    assert nombre("40000012") == nombre("4000") == "Proveedores (euros)"


def test_el_balance_y_los_resultados_son_los_de_las_cuentas_anuales(sl):
    """Arriba de la página iban con listas propias: con un deterioro (490) o con un balance traído de otro programa, el mismo negocio tenía dos totales de activo, el
    inmovilizado intangible restaba en el material y el impuesto era la partida 17 en un sitio y la 19 en el otro."""
    apertura = [("206", 6000, 0), ("280", 0, 1600), ("213", 9000, 0), ("2813", 0, 3000), ("300", 700, 0), ("436", 1000, 0), ("490", 0, 1000), ("480", 120, 0), ("260", 300, 0),
                ("572", 40000, 0), ("551", 500, 0), ("555", 0, 40), ("520", 0, 2000), ("132", 0, 900), ("170", 0, 5000), ("438", 0, 80), ("100", 0, 3000), ("113", 0, 41000)]
    hoja = sl.hoja(2026)
    sl.guardar_hoja(2026, hoja | {"apertura": [{"cuenta": c, "debe": str(d or ""), "haber": str(h or "")} for c, d, h in apertura], "version": hoja["version"] + 1, "ajustes": [
        {"id": "a", "fecha": "2026-12-31", "concepto": "Deterioro", "apuntes": [{"cuenta": "694", "debe": "10000", "haber": ""}, {"cuenta": "490", "debe": "", "haber": "10000"}]}]})
    c, asientos = preparar(sl, 2026)["actual"], P.llevar(sl, 2026)["asientos"]
    arriba = P.balance(asientos)
    assert arriba["total_activo"] == arriba["total_pasivo"] == c["10000"] == c["30000"]
    # cada masa, con el importe de su casilla y con sus cuentas
    masas = {}
    for lado, modelo in (("activo", ca.ACTIVO), ("pasivo", ca.PASIVO)):
        suyas, de_casilla = {texto.split(": ", 1)[1]: ([f[0] for f in filas], total) for texto, filas, total in arriba[lado]}, {t: c.get(k, 0) for k, t, _ in modelo}
        assert {t: total for t, (_, total) in suyas.items()} == {t: de_casilla[t] for t in suyas} and len(suyas) > 5
        masas |= suyas
    assert masas["I. Inmovilizado intangible"] == (["206", "280"], 4400) and masas["II. Inmovilizado material"][0] == ["213", "2813"]
    assert "490" in masas["II. Deudores comerciales y otras cuentas a cobrar"][0] and masas["A-3) Subvenciones, donaciones y legados recibidos"][1] == 900
    filas, resultado = P.pyg(asientos)
    de_casilla = {t: c.get(k, 0) for k, t, _ in ca.PYG}
    assert resultado == c["49500"] and dict(filas) == {t: de_casilla[t] for t, _ in filas} and "19. Impuestos sobre beneficios" in dict(filas)


def test_la_cuenta_del_titular_va_con_su_capital(tmp_path, molde):
    """La 550 de un autónomo es suya: al acabar el año pasa a su capital (102), y en el balance va con él y no con las deudas. Las partidas de las sociedades no cambian."""
    b = Bandeja(shutil.copytree(molde, tmp_path / "a"))
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1, "ajustes": [
        {"id": "a", "fecha": "2026-06-30", "concepto": "Lo que saca", "apuntes": [{"cuenta": "550", "debe": "900", "haber": ""}, {"cuenta": "570", "debe": "", "haber": "900"}]}]})
    bal = P.balance(P.llevar(b, 2026)["asientos"])
    suya = next(m for m in bal["pasivo"] if m[0] == "A) Patrimonio neto: cuenta corriente del titular")
    assert suya[1][0][0] == "550" and suya[2] == -900 and bal["total_activo"] == bal["total_pasivo"]
