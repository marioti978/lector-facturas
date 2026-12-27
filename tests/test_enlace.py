"""El diario hacia otros programas (Sage 50 y Excel) y los saldos de otro programa hacia la apertura."""

import io
import shutil
from collections import defaultdict

import openpyxl
import pytest

from facturas import enlace
from facturas import partidas as P
from facturas.bandeja import Bandeja
from facturas.ejemplo import crear as ejemplo
from facturas.juntar import juntar


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "bar")
    return Bandeja(tmp_path / "bar")


def _lineas(f):
    texto = f.read_bytes().decode("cp1252")
    assert texto.endswith("\r\n") and "\n" not in texto.replace("\r\n", "")
    return [x.split("|") for x in texto.split("\r\n") if x]


def test_sage50(b):
    f, asientos, apuntes = enlace.exportar(b, 2026, "sage50")
    lineas = _lineas(f)
    assert len(lineas) == apuntes and all(
        len(x) == 9 for x in lineas
    )  # el formato estándar pide al menos 6 separadores
    r = P.llevar(b, 2026)
    assert asientos == len(
        [a for a in r["asientos"] if a["orden"] < 9]
    )  # sin regularización ni cierre
    suma = defaultdict(float)
    for n, fecha, sub, concepto, lado, importe, *_ in lineas:
        assert len(sub) == 8 and sub.isdigit() and lado in "DH" and len(concepto) <= 50
        assert len(fecha) == 8 and fecha[2] == fecha[5] == "/" and fecha.endswith("/26")
        assert "," not in importe and float(importe) > 0
        suma[n] += float(importe) * (1 if lado == "D" else -1)
    assert all(abs(v) < 0.005 for v in suma.values())
    assert not any(
        x[3].startswith(("Regularización", "Asiento de cierre")) for x in lineas
    )
    # cada proveedor, su subcuenta, con su nombre para que Sage la cree; las demás, la cuenta y ceros
    proveedores = {x[2]: x[8] for x in lineas if x[2][:3] in ("400", "410")}
    assert (
        proveedores
        and all(s[3:] != "00000" for s in proveedores)
        and len(set(proveedores.values())) == len(proveedores)
    )
    assert any(x[2] == "47200000" for x in lineas)
    numeros = b.subcuentas["terceros"]
    assert sorted(numeros.values()) == list(range(1, len(numeros) + 1))
    # otra vez, y en Excel: las mismas subcuentas
    f2, _, _ = enlace.exportar(b, 2026, "excel")
    assert b.subcuentas["terceros"] == numeros
    hoja = openpyxl.load_workbook(f2)["Diario"]
    filas = list(hoja.iter_rows(min_row=2, values_only=True))
    assert len(filas) == apuntes and {r[2] for r in filas} == {x[2] for x in lineas}
    assert round(sum(r[6] or 0 for r in filas), 2) == round(
        sum(r[7] or 0 for r in filas), 2
    )
    assert {
        r[0]: r[2]
        for r in openpyxl.load_workbook(f2)["Subcuentas"].iter_rows(
            min_row=2, values_only=True
        )
    }.keys() >= set(proveedores)
    # con 10 cifras, más largas
    f3, _, _ = enlace.exportar(b, 2026, "sage50", digitos=10)
    assert {len(x[2]) for x in _lineas(f3)} == {10}
    with pytest.raises(ValueError):
        enlace.exportar(b, 2026, "sage50", digitos=3)


def test_subcuentas_al_juntar(tmp_path, molde):
    a, c = (
        Bandeja(shutil.copytree(molde, tmp_path / "a")),
        Bandeja(shutil.copytree(molde, tmp_path / "c")),
    )
    a.subcuentas = {"terceros": {"B00000018": 1, "B00000026": 2}}
    c.subcuentas = {"terceros": {"B00000026": 1, "B00000059": 2}}
    juntar(tmp_path / "nueva", [a.carpeta, c.carpeta])
    assert Bandeja(tmp_path / "nueva").subcuentas == {
        "terceros": {"B00000018": 1, "B00000026": 2, "B00000059": 3}
    }


def _xlsx(filas):
    wb = openpyxl.Workbook()
    for f in filas:
        wb.active.append(f)
    x = io.BytesIO()
    wb.save(x)
    return x.getvalue()


def test_saldos_de_otro_programa():
    # como lo sacan los programas: título, cabecera, cuentas de grupo con sus subcuentas, y totales
    filas = [
        ["Balance de sumas y saldos 2025"],
        [],
        [
            "Cuenta",
            "Descripción",
            "Sumas debe",
            "Sumas haber",
            "Saldo deudor",
            "Saldo acreedor",
        ],
        ["572", "Bancos", 50000, 41000, 9000, 0],
        ["57200001", "Banco Uno", 30000, 25000, 5000, 0],
        ["57200002", "Banco Dos", 20000, 16000, 4000, 0],
        ["21600000", "Mobiliario", 6000, 0, 6000, 0],
        ["28160000", "Amort. acum. mobiliario", 0, 1200, 0, 1200],
        ["40000012", "Bebidas SL", 3000, 3500, 0, 500],
        ["47510000", "HP acreedora retenciones", 0, 190, 0, 190],
        ["10200000", "Capital", 0, 10000, 0, 10000],
        ["60000000", "Compras", 20000, 0, 20000, 0],
        ["70000000", "Ventas", 0, 23110, 0, 23110],
        ["", "Totales", 0, 0, 39000, 39000],
    ]
    sale, avisos = enlace.leer_saldos("sumas.xlsx", _xlsx(filas))
    assert sale == [
        {"cuenta": "102", "debe": "", "haber": "10.000,00"},
        {"cuenta": "129", "debe": "", "haber": "3.110,00"},
        {"cuenta": "216", "debe": "6.000,00", "haber": ""},
        {"cuenta": "2816", "debe": "", "haber": "1.200,00"},
        {"cuenta": "400", "debe": "", "haber": "500,00"},
        {"cuenta": "4751", "debe": "", "haber": "190,00"},
        {"cuenta": "572", "debe": "9.000,00", "haber": ""},
    ]
    assert (
        len(avisos) == 1 and "no estaba cerrado" in avisos[0]
    )  # sin «no cuadran»: el 572 de grupo no cuenta dos veces
    filas_ok, errores = P.leer_apertura(sale)
    assert not errores and round(sum(s for _, s in filas_ok), 2) == 0
    # CSV con punto y coma, decimales con coma y un saldo con signo
    csv = "Subcuenta;Nombre;Saldo\n57200000;Banco;1.234,56\n10200000;Capital;-1.234,56\n".encode(
        "cp1252"
    )
    assert enlace.leer_saldos("s.csv", csv) == (
        [
            {"cuenta": "102", "debe": "", "haber": "1.234,56"},
            {"cuenta": "572", "debe": "1.234,56", "haber": ""},
        ],
        [],
    )
    malo = "Subcuenta;Saldo\n57200000;100\n10200000;-90\n".encode()
    assert "no cuadran" in enlace.leer_saldos("s.csv", malo)[1][0]
    with pytest.raises(enlace.NoSeEntiende):
        enlace.leer_saldos("s.csv", "Fecha;Importe\n01/01/2026;3\n".encode())
    with pytest.raises(enlace.NoSeEntiende):
        enlace.leer_saldos("s.pdf", b"%PDF")


def test_un_saldo_imposible_se_dice():
    for malo in (1e300, True, "9" * 20):
        with pytest.raises(enlace.NoSeEntiende, match="no es un importe"):
            enlace.leer_saldos("sumas.xlsx", _xlsx([["Cuenta", "Nombre", "Saldo deudor", "Saldo acreedor"], ["57200001", "Banco Uno", malo, 0], ["10200000", "Capital", 0, 100]]))


def test_del_cierre_de_un_año_a_la_apertura_del_siguiente(b):
    """Lo que saldría de otro programa al cerrar 2026 (aquí, el propio cierre) da la misma apertura de 2027 que si se lleva aquí."""
    r = P.llevar(b, 2026)
    saldos = [
        [s["cuenta"].ljust(8, "0"), s["nombre"], s["deudor"], s["acreedor"]]
        for s in P.sumas_y_saldos(r["asientos"], antes_de_cerrar=False)
    ]
    sale, avisos = enlace.leer_saldos(
        "b.xlsx",
        _xlsx([["Cuenta", "Nombre", "Saldo deudor", "Saldo acreedor"], *saldos]),
    )
    assert not avisos
    hoja = b.hoja(2027)
    b.guardar_hoja(2027, hoja | {"apertura": sale})
    r27 = P.llevar(b, 2027, con_anterior=False)
    escrita = {
        x["cuenta"]: round(x["debe"] - x["haber"], 2)
        for x in r27["asientos"][0]["apuntes"]
    }
    cierre = defaultdict(float)  # las de proveedores y clientes, una línea por cada uno
    for x in r["asientos"][-1]["apuntes"]:
        cierre[x["cuenta"]] = round(cierre[x["cuenta"]] + x["haber"] - x["debe"], 2)
    # el resultado de 2026 no se queda en la 129, que es la del resultado de 2027: pasa al capital del titular, y se dice
    esperada = {c: v for c, v in cierre.items() if v}
    esperada["102"] = round(esperada.get("102", 0) + esperada.pop("129"), 2)
    assert escrita == esperada and "129" not in escrita
    assert any("resultado de 2026" in a and "capital del titular (102)" in a for a in r27["avisos"])


def test_la_apertura_traída_de_otro_programa_no_deja_el_resultado_anterior_en_la_129(tmp_path):
    """El balance a 31 de diciembre de cualquier programa trae el resultado del año en la 129. Si se quedara ahí, el balance de este año
    enseñaría el resultado de dos y las cuentas anuales de una sociedad no cuadrarían (21700 distinto de 49500)."""
    from facturas import cuentas_anuales as CA

    def carpeta(nombre, datos, saldos):
        c = Bandeja(tmp_path / nombre)
        c.negocio = {"nombre": "Prueba Inventada", "nif": "B00011189"}
        filas, avisos = enlace.leer_saldos("balance.csv", ("Cuenta;Saldo\n57200000;34.000,00\n12900000;-10.000,00\n" + saldos).encode())
        assert not avisos and {"cuenta": "129", "debe": "", "haber": "10.000,00"} in filas
        venta = {"fecha": "2026-02-10", "numero": "1", "hasta": "", "nif": "B12345674", "nombre": "Cliente SL", "base": "20000", "tipo": "21",
                 "cuota": "", "retencion": ""}
        c.guardar_hoja(2026, c.hoja(2026) | {"version": 1, "datos": datos, "apertura": filas, "ingresos": {"1": [venta]}})
        return c

    sl = carpeta("sl", {"forma": "sociedad", "capital": "3000", "incn_anterior": "500000"},
                 "10000000;-3.000,00\n11200000;-100,00\n11300000;-20.900,00\n")
    r = P.llevar(sl, 2026)
    abre = {x["cuenta"]: round(x["haber"] - x["debe"], 2) for x in r["asientos"][0]["apuntes"]}
    # 10 % a reserva legal hasta el 20 % del capital (600; ya había 100): 500; el resto, a voluntarias
    assert "129" not in abre and abre["112"] == 600 and abre["113"] == 30400 and abre["100"] == 3000
    assert any("resultado de 2025" in a and "10.000,00 € de beneficio" in a and "reserva legal" in a for a in r["avisos"])
    ca = CA.preparar(sl, 2026)
    assert not ca["errores"] and ca["actual"]["21700"] == ca["actual"]["49500"] == P.pyg(r["asientos"])[1]

    yo = carpeta("yo", {}, "10200000;-24.000,00\n")
    r = P.llevar(yo, 2026)
    abre = {x["cuenta"]: round(x["haber"] - x["debe"], 2) for x in r["asientos"][0]["apuntes"]}
    assert "129" not in abre and abre["102"] == 34000
    resultado = P.pyg(r["asientos"])[1]
    assert resultado == 20000  # el del año, solo: la 129 del balance es la misma cifra
    assert next(i for _, cuentas, _ in P.balance(r["asientos"])["pasivo"] for c, _, i in cuentas if c == "129") == resultado


def test_en_la_terminal_la_apertura_se_mira_como_en_la_pantalla(tmp_path, monkeypatch, capsys):
    """La orden `saldos` guardaba también las cuentas que no existen, que no van a ninguna casilla de las cuentas anuales."""
    from facturas.__main__ import main

    c = Bandeja(tmp_path / "sl")
    c.negocio = {"nombre": "Prueba Inventada", "nif": "B00011189"}
    c.guardar_hoja(2026, c.hoja(2026) | {"version": 1, "datos": {"forma": "sociedad", "capital": "3000"}})

    def orden(texto):
        (f := tmp_path / "balance.csv").write_text("Cuenta;Saldo\n" + texto, encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["facturas", "saldos", str(c.carpeta), "2026", str(f)])
        main()
    with pytest.raises(SystemExit, match="No se guarda: la apertura tiene que cuadrar"):
        orden("57200000;34.000,00\n10000000;-3.000,00\n")
    with pytest.raises(SystemExit, match="No se guarda: La cuenta 590 no está en el Plan General"):
        orden("57200000;34.000,00\n59000000;-34.000,00\n")
    assert not c.hoja(2026).get("apertura")
    orden("57200000;34.000,00\n10000000;-3.000,00\n70000000;-40.000,00\n64000000;9.000,00\n")  # de antes de cerrar: con sus gastos e ingresos
    assert "3 cuentas y 2 de gastos e ingresos de 2025" in capsys.readouterr().out
    hoja = c.hoja(2026)
    assert {x["cuenta"] for x in hoja["apertura"]} == {"572", "100", "129"} and {x["cuenta"] for x in hoja["pyg_anterior"]} == {"700", "640"} and hoja["version"] == 2


def test_pantalla(b):
    import http.client
    import json
    import threading

    from facturas.pantalla import servidor

    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(ruta, cuerpo, **cabeceras):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("POST", ruta, cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo), {"X-Facturas": "1", **cabeceras})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    try:
        r = pedir("/api/contabilidad/2026/exportar", {"formato": "sage50", "digitos": 8})
        assert r[0] == 200 and r[1]["fichero"] == "Diario 2026 para Sage 50.txt" and r[1]["asientos"] > 0
        assert pedir("/api/contabilidad/2026/exportar", {"formato": "otro"})[0] == 404
        assert pedir("/api/contabilidad/2026/exportar", {"formato": "excel", "digitos": 2})[0] == 409
        # los saldos se leen y vuelven para revisarlos; no se guarda nada
        antes = b.hoja(2026).get("apertura")
        r = pedir("/api/contabilidad/2026/saldos", "Subcuenta;Saldo\n57200000;100\n10200000;-100\n".encode(), **{"X-Nombre": "s.csv"})
        assert r == (200, {"filas": [{"cuenta": "102", "debe": "", "haber": "100,00"}, {"cuenta": "572", "debe": "100,00", "haber": ""}],
                           "anterior": [], "avisos": []})
        assert b.hoja(2026).get("apertura") == antes
        assert pedir("/api/contabilidad/2026/saldos", b"no es nada", **{"X-Nombre": "s.xlsx"})[0] == 409
    finally:
        s.shutdown()
        s.server_close()


def test_el_pago_de_una_factura_va_a_la_subcuenta_de_su_proveedor(b):
    """La factura va al haber de la subcuenta de su proveedor y su pago iba al debe de la genérica: al importar el diario en otro
    programa, al proveedor se le debía todo para siempre y la 41000000 quedaba con saldo deudor."""
    from test_pantalla import BUENA, meter

    from facturas.banco import Banco

    pagada = meter(b, "pagada")
    b.decidir(pagada, "aprobada", BUENA)
    banco = Banco(b)
    banco.meter("e.csv", "Fecha;Concepto;Importe\n20/02/2026;TRANSFERENCIA EJEMPLO SL;-1100,00\n".encode())
    cargo = next(m["id"] for m in banco.ver()["movimientos"] if m["importe"] == -1100)
    assert banco.unir(cargo, [pagada])
    lineas = _lineas(enlace.exportar(b, 2026, "sage50")[0])
    suya = {x[2] for x in lineas if x[8] == "Ejemplo SL"}
    assert len(suya) == 1 and next(iter(suya))[:3] == "410" and next(iter(suya))[3:] != "00000"
    de_ejemplo = [(x[3], x[4], float(x[5])) for x in lineas if x[2] in suya]
    assert de_ejemplo == [("Factura F-0012 de Ejemplo SL", "H", 1100), ("Pago: TRANSFERENCIA EJEMPLO SL", "D", 1100)]  # facturada y pagada: nada
    assert not [x for x in lineas if x[2] == "41000000" and x[4] == "D"]


def test_saldos_con_el_de_antes_y_el_del_final():
    """«Saldo anterior, Debe, Haber, Saldo final»: vale el del final. Se tomaba el debe menos el haber, que ahí son solo los movimientos
    del año, y se perdía lo que venía de antes (el capital entero) sin avisar."""
    cuentas = [{"cuenta": "100", "debe": "", "haber": "10.000,00"}, {"cuenta": "129", "debe": "", "haber": "2.000,00"},
               {"cuenta": "572", "debe": "12.000,00", "haber": ""}]
    texto = ("Cuenta;Descripción;Saldo anterior;Debe;Haber;Saldo final\n57200000;Bancos;10.000,00;5.000,00;3.000,00;12.000,00\n"
             "10000000;Capital;-10.000,00;0,00;0,00;-10.000,00\n12900000;Resultado;0,00;0,00;2.000,00;-2.000,00\n")
    assert enlace.leer_saldos("b.csv", texto.encode()) == (cuentas, [])
    # «Saldos deudor» y «Saldos acreedor», en plural, son los saldos (no hace falta ir a las sumas)
    texto = ("Cuenta;Título;Sumas debe;Sumas haber;Saldos deudor;Saldos acreedor\n57200000;Bancos;15.000,00;3.000,00;12.000,00;\n"
             "10000000;Capital;;10.000,00;;10.000,00\n12900000;Resultado;;2.000,00;;2.000,00\n")
    assert enlace.leer_saldos("b.csv", texto.encode()) == (cuentas, [])
    # y si hay que ir al debe menos el haber con una columna de saldos que no se entiende, se dice: puede faltar lo de antes
    texto = "Cuenta;Saldo inicial;Debe;Haber\n57200000;10.000,00;5.000,00;3.000,00\n10000000;-10.000,00;0,00;0,00\n12900000;0,00;0,00;2.000,00\n"
    filas, avisos = enlace.leer_saldos("b.csv", texto.encode())
    assert filas == [{"cuenta": "129", "debe": "", "haber": "2.000,00"}, {"cuenta": "572", "debe": "2.000,00", "haber": ""}]
    assert len(avisos) == 1 and "(Saldo inicial)" in avisos[0] and "falta lo que venía de antes" in avisos[0]


def _por_subcuenta(b, año):
    """{(subcuenta, nombre): saldo deudor} de lo que sale para otro programa."""
    suma = defaultdict(float)
    for x in enlace.apuntes(P.llevar(b, año), enlace.Subcuentas(b)):
        suma[x[2], x[3]] += x[6] - x[7]
    return {k: n for k, v in suma.items() if (n := round(v, 2))}


def _perfil(nombre, carpeta):
    from medicion.casos import _modulo

    _modulo(nombre).crear(carpeta)
    return Bandeja(carpeta)


def test_el_año_se_abre_con_lo_de_cada_proveedor_y_cada_cliente(tmp_path):
    """El segundo año, la apertura entera iba a un «Proveedores» y un «Clientes» de todos: en el otro programa el saldo de ninguno valía. Se cierra y se abre con lo de
    cada uno, y lo que se paga este año de una factura del anterior va a su cuenta."""
    from facturas.banco import Banco

    b = _perfil("sociedad_nueva", tmp_path / "sl")
    apertura = {x[3]: round(x[6] - x[7], 2) for x in enlace.apuntes(P.llevar(b, 2026), enlace.Subcuentas(b)) if x[0] == 1 and x[8] in P.POR_TERCERO}
    assert apertura == {"Estudio Ficticio SA": 63283, "Suministros Inventados SL": -21780, "Inmobiliaria de Mentira SL": -11220, "Informática Ficticia SL": -2420}
    # se paga en enero la factura del ordenador, de 2025
    banco = Banco(b)
    banco.meter("e.csv", "Fecha;Concepto;Importe\n12/01/2026;TRANSFERENCIA INFORMATICA FICTICIA SL;-2420,00\n".encode())
    assert banco.unir(banco.ver()["movimientos"][0]["id"], [next(f["id"] for f in b.todas() if f["datos"]["numero_factura"] == "IF-25-0201")])
    saldos = {n: v for (_, n), v in _por_subcuenta(b, 2026).items()}
    assert "Informática Ficticia SL" not in saldos and "Proveedores de inmovilizado a corto plazo" not in saldos


def test_un_cobro_va_a_la_cuenta_de_su_cliente(tmp_path):
    """Los cobros de lo que se escribe a mano en «Ingresos» iban a un cliente de todos: el que ya había pagado seguía debiendo lo suyo entero. Van al que nombra el banco
    o, si no nombra a nadie, al único con una factura de ese importe."""
    from facturas.banco import Banco

    b = _perfil("sociedad", tmp_path / "sl")
    banco = Banco(b)
    banco.meter("e.csv", ("Fecha;Concepto;Importe\n20/04/2026;TRANSF CONSTRUCCIONES DE MENTIRA SA;72600,00\n20/07/2026;TRANSFERENCIA RECIBIDA 000123;84700,00\n"
                          "20/10/2026;TRANSFERENCIA RECIBIDA 000124;1234,00\n").encode())
    for m in banco.ver()["movimientos"]:
        banco.entrada(m["id"], "cliente")
    saldos = {n: v for (s, n), v in _por_subcuenta(b, 2026).items() if s.startswith("430")}
    assert saldos == {"Construcciones de Mentira SA": 314600 - 72600 - 84700, "Clientes": -1234}  # el último no se sabe de quién es
    cobro = next(x for x in P.mayor(P.llevar(b, 2026)["asientos"])["430"]["apuntes"] if x["haber"] == 84700)
    assert cobro["tercero"] == "A00011189 Construcciones de Mentira SA"  # y el mayor también lo dice


def test_dos_clientes_con_facturas_del_mismo_importe():
    """Una factura ya cobrada no vale para otro cobro: con dos clientes de 1.210 €, el segundo cobro sin nombre es del que queda por pagar."""
    def ingreso(nif, numero, fecha):
        return {"nif": nif, "numero": numero, "fecha": fecha, "base": 1000, "cuota": 210, "retencion": 0}
    diario = P.Diario(2026)
    for x in (("B00000018", "Uno Inventado SL"), ("B00000026", "Dos Inventado SL")):
        diario.asiento("2026-01-10", "Ingreso", [("430", 1210, 0, " ".join(x)), ("700", 0, 1210, "")])
    de = P._quien_paga([ingreso("B00000018", "1", "2026-01-10"), ingreso("B00000026", "2", "2026-02-10")], diario)
    cobro = lambda dia, texto="TRANSFERENCIA RECIBIDA 0001": de({"fecha": dia, "texto": texto, "importe": 1210})  # noqa: E731
    assert [cobro("2026-01-05"), cobro("2026-01-20"), cobro("2026-02-20"), cobro("2026-02-21")] == ["", "B00000018 Uno Inventado SL", "B00000026 Dos Inventado SL", ""]
