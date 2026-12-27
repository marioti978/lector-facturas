"""Lo que se compró para durar y sale del negocio: se vende, se rompe, lo roban o se lo queda quien lo lleva. Su venta lleva IVA como cualquier
otra, pero no es un ingreso de la actividad (art. 28.2 de la Ley del IRPF) ni cuenta en el volumen de operaciones ni en la prorrata
(arts. 121.Tres y 104.Tres de la Ley del IVA), y el IVA de su compra se regulariza de una vez (art. 110). El año entero de un taller que
vende dos bienes, calculado a mano, está en tests/casos/taller."""

import sys

import pytest

from facturas import anual as A
from facturas import bienes, niveles
from facturas import partidas as P
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, preparar, ver_anual
from medicion.casos import CASOS

if str(CASOS) not in sys.path:
    sys.path.insert(0, str(CASOS))
from comun import Caso  # noqa: E402

CLIENTE, FABRICA = ("B00210005", "Cliente de Fábula SL"), ("Fábrica Imaginaria SA", "A00013029")


def año(carpeta, cual, *, datos=None, ventas=(), compras=(), lista=None, renta=None, tratos=None):
    """Un año de un negocio inventado. `ventas`: [(día, número, base, tipo, por qué no lleva IVA)] (al 0 % y sin decirlo, exenta); `compras`:
    [(número, día, base)] de bienes, al 21 %."""
    c = Caso(carpeta, "Negocio Inventado", "00000013J", cual)
    c.datos = {"epigrafe": "6151"} | (datos or {})
    c.renta = renta or {}
    for dia, numero, base, tipo, *causa in ventas:
        c.ingreso(dia, numero, *CLIENTE, base, tipo, causa=causa[0] if causa else "")
    for numero, dia, base in compras:
        c.recibida(*FABRICA, numero, dia, [("Maquinaria", base, 21)])
    c.trato(FABRICA[1], "INV", **(tratos or {}))
    c.terminar()
    b = Bandeja(carpeta)
    if lista is not None:
        de = {f["datos"]["numero_factura"]: f["id"] for f in b.todas()}
        c.bienes([x | ({"factura": de[x["factura"]]} if x.get("factura") in de else {}) for x in lista])
        b = Bandeja(carpeta)
    return b


def bien(nombre="Torno", **k):
    return {"nombre": nombre, "clase": "maquinaria", "fecha": "2025-01-01", "valor": "10000", "afecto": "100"} | k


def dicho(p, trozo):
    return [x for _, x in p["avisos"] if trozo in x]


def renta(b, cual):
    """(casillas, avisos) de la renta de ese año."""
    r = ver_anual(b, cual)["renta"]
    return {x["casilla"]: x["importe"] for x in r["actividad"] + r["cuota"]}, r["avisos"]


@pytest.mark.parametrize("precio,tipo,sale", [(1000000, 21, 189000), (1000000, 0, -189000), (500000, 21, 105000)])
def test_el_ejemplo_del_manual_del_iva(tmp_path, precio, tipo, sale):
    """Manual práctico del IVA 2026, «Entregas de bienes de inversión durante el período de regularización»: un edificio de 2.000.000 € más
    420.000 € de IVA, comprado el año anterior con el 50 % de prorrata, se vende por 1.000.000 €. Con IVA, 189.000 € más de deducción; exento,
    189.000 € de ingreso. La tercera, vendido por la mitad: no se deduce más que el IVA de la venta."""
    mitades = lambda a: [(f"{a}-03-20", f"G{a}", 50000, 21), (f"{a}-03-20", f"E{a}", 50000, 0)]  # noqa: E731
    año(tmp_path, 2025, datos={"prorrata": "general", "prorrata_provisional": "50"}, ventas=mitades(2025), compras=[("ED-1", "2025-02-01", 2000000)])
    b = año(tmp_path, 2026, datos={"prorrata": "general"}, ventas=[*mitades(2026), ("2026-06-30", "V-9", precio, tipo)],
            lista=[bien("Edificio", clase="edificio", valor="2210000", fecha="2025-02-01", factura="ED-1", baja="2026-06-30", motivo="02", venta="V-9")])
    p = preparar(b, 2026, 4)
    assert p["prorrata"]["definitiva"] == 50  # la venta del edificio no mueve la prorrata (art. 104.Tres.3.º)
    assert p["prorrata"]["43"] == sale == p["modelos"][3][0]["43"] and not p["modelos"][3][0].get("44")
    assert not p["modelos"][2][0].get("43")  # en la última del año (art. 107.Siete)
    m = anual(b, 2026)["390"]
    assert m["106"] == precio and m["108"] == 100000 and m["63"] == sale and m.get("107", 0) == 0
    (texto,) = dicho(p, "Bien vendido")
    assert "quedaban 9 de los 10 años" in texto and ("Se deducen" if sale > 0 else "Se devuelven") in texto


def test_un_bien_escrito_a_mano_encuentra_su_factura_de_otro_año(tmp_path):
    """El mismo edificio, dado de alta sin decir su factura: es la que coincide en día y valor (2.000.000 € y la mitad de su IVA, que no se
    dedujo). Antes no se encontraba: ni se regularizaba su venta ni, mientras se tiene, en diez años en vez de cinco."""
    ventas = lambda a, exentas: [(f"{a}-03-20", f"G{a}", 50000, 21), (f"{a}-03-20", f"E{a}", exentas, 0)]  # noqa: E731
    año(tmp_path, 2025, datos={"prorrata": "general", "prorrata_provisional": "50"}, ventas=ventas(2025, 50000), compras=[("ED-1", "2025-02-01", 2000000)])
    edificio = bien("Edificio", clase="edificio", valor="2210000", fecha="2025-02-01", factura="")
    b = año(tmp_path, 2026, datos={"prorrata": "general"}, ventas=ventas(2026, 150000), lista=[edificio])
    assert preparar(b, 2026, 4)["prorrata"]["43"] == -10500  # la prorrata baja del 50 al 25 %: 420.000 × 25 % / 10
    b = año(tmp_path / "otro", 2025, datos={"prorrata": "general", "prorrata_provisional": "50"}, ventas=ventas(2025, 50000), compras=[("ED-1", "2025-02-01", 2000000)])
    b = año(tmp_path / "otro", 2026, datos={"prorrata": "general"}, ventas=[*ventas(2026, 50000), ("2026-06-30", "V-9", 1000000, 21)],
            lista=[edificio | {"baja": "2026-06-30", "motivo": "02", "venta": "V-9"}])
    assert preparar(b, 2026, 4)["prorrata"]["43"] == 189000


def test_sin_prorrata_lo_vendido_exento_devuelve_parte_de_su_iva(tmp_path):
    """Art. 110.Dos: aunque no haya prorrata. Un torno de 10.000 € + 2.100 € de IVA que se vende sin IVA al año siguiente devuelve cuatro quintos."""
    año(tmp_path, 2025, ventas=[("2025-03-20", "A1", 20000, 21)], compras=[("TO-1", "2025-01-01", 10000)])
    lista = [bien(factura="TO-1", baja="2026-06-30", motivo="02", venta="V-9")]
    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-06-30", "V-9", 7000, 0)], lista=lista)
    p = preparar(b, 2026, 4)
    assert p["modelos"][3][0]["43"] == -1680
    antes = [x for g, x in preparar(b, 2026, 2)["avisos"] if g == "antes"]
    assert any("Venta sin IVA de un bien de inversión: «Torno» (factura V-9)" in x and "Haz la factura con su IVA" in x for x in antes)
    # lo que se devuelve es un gasto del 4.º trimestre: 1.680 € más que sin ello, menos su difícil justificación
    suyo = {q: round(m[1]["02"] - m[1]["dificil"], 2) for q, m in enumerate(p["modelos"], 1)}
    # el último trimestre: los 1.680 € y nada de amortización, que acabó con la venta (el 12 % por días hasta el 30 de junio)
    assert suyo[1] == 295.89 and suyo[2] == suyo[3] == 595.07 and round(suyo[4] - suyo[3], 2) == 1680
    # vendido con el negocio entero no se regulariza nada: quien lo compra sigue en su lugar (art. 110.Cuatro)
    b = año(tmp_path / "otro", 2026, ventas=[("2026-06-30", "V-9", 7000, 0, "N1")], lista=[bien(baja="2026-06-30", motivo="02", venta="V-9")])
    assert not preparar(b, 2026, 4)["modelos"][3][0].get("43")


def test_quien_cierra_y_vende_el_local_sin_iva_lo_devuelve_en_el_ultimo_303_del_año(tmp_path):
    """Un local de 100.000 € con 21.000 € de IVA, comprado en 2025 y vendido exento al cerrar en mayo de 2026: se devuelven nueve de los diez años, 18.900 € (art. 110 de la Ley del IVA), en la
    declaración del último periodo del año (art. 107.Siete). De ese trimestre decía que era de después de cerrar y que no había nada que presentar."""
    from datetime import date

    from facturas.resumen import proximos

    año(tmp_path, 2025, ventas=[("2025-03-20", "A1", 20000, 21)], compras=[("LO-1", "2025-02-01", 100000)])
    b = año(tmp_path, 2026, datos={"cese": "2026-05-31"}, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-05-31", "V-9", 150000, 0, "E6")],
            lista=[bien("Local", clase="edificio", valor="100000", fecha="2025-02-01", factura="LO-1", baja="2026-05-31", motivo="02", venta="V-9")])
    p = preparar(b, 2026, 4)
    assert (p["modelos"][3][0]["43"], p["modelos"][3][0]["71"]) == (-18900, 18900)
    x, = dicho(p, "pero este 303 hay que presentarlo")
    assert "(casilla 43)" in x and niveles.aviso(x) != x
    assert [(x["modelos"], dict(x["importes"])) for x in proximos(b, date(2027, 1, 5), date(2027, 2, 10)) if x["t"]] == [(["303"], {"303": 18900})]
    # y si cierra y lo vende al año siguiente, los ocho que quedan, 16.800 €, en el último de ese año
    b = año(tmp_path / "otro", 2025, ventas=[("2025-03-20", "A1", 20000, 21)], compras=[("LO-1", "2025-02-01", 100000)])
    año(tmp_path / "otro", 2026, datos={"cese": "2026-05-31"}, ventas=[("2026-03-20", "B1", 20000, 21)])
    b = año(tmp_path / "otro", 2027, datos={"cese": "2026-05-31"}, ventas=[("2027-03-15", "V-9", 150000, 0, "E6")],
            lista=[bien("Local", clase="edificio", valor="100000", fecha="2025-02-01", factura="LO-1", baja="2027-03-15", motivo="02", venta="V-9")])
    assert [(x["t"], x["modelos"], dict(x["importes"])) for x in proximos(b, date(2027, 4, 1), date(2028, 2, 10)) if x["t"]] == [(1, ["303"], {"303": 0}), (4, ["303"], {"303": 16800})]


def test_vendido_con_iva_sin_prorrata_no_regulariza_nada(tmp_path):
    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-06-30", "V-9", 7000, 21)], compras=[("TO-1", "2026-01-01", 10000)],
            lista=[bien(fecha="2026-01-01", factura="TO-1", baja="2026-06-30", motivo="02", venta="V-9")])
    p = preparar(b, 2026, 4)
    assert not p["modelos"][3][0].get("43") and not dicho(p, "Bien vendido")
    assert p["modelos"][1][0]["07"] == 7000 and p["modelos"][1][0]["09"] == 1470  # su IVA, en el trimestre de la venta
    assert p["modelos"][3][1]["01"] == 20000  # y en el 130, solo lo que es del negocio
    m = anual(b, 2026)["390"]
    assert m["107"] == 7000 and m["99"] == 27000 and m["108"] == 20000


def test_un_bien_de_menos_de_tres_mil_euros_cuenta_en_el_volumen(tmp_path):
    """Para el IVA no es un bien de inversión (art. 108.Dos.5.º): su venta cuenta en el volumen de operaciones como otra cualquiera, pero en la
    renta sigue sin ser un ingreso del negocio."""
    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-06-30", "V-9", 700, 21)],
            lista=[bien(valor="1000", baja="2026-06-30", motivo="02", venta="V-9")])
    m = anual(b, 2026)["390"]
    assert m.get("107", 0) == 0 and m["108"] == 20700 and preparar(b, 2026, 2)["modelos"][1][1]["01"] == 20000


def test_dos_bienes_en_una_factura(tmp_path):
    """Se venden juntos por un solo importe: se dice una vez, con lo que valían los dos, y la contabilidad los saca de sus cuentas en un asiento."""
    lista = [bien(fecha="2026-01-01", baja="2026-06-30", motivo="02", venta="V-9"),
             bien("Camioneta", clase="vehiculo", valor="20000", fecha="2026-01-01", baja="2026-06-30", venta="v 9", identificador="1234-bcd")]
    b = año(tmp_path, 2026, ventas=[("2026-06-30", "V-9", 25000, 21)], lista=lista)
    p = preparar(b, 2026, 2)
    # 181 días: el torno, 10.000 × 12 % × 181 / 365 = 595,07; la camioneta, 20.000 × 16 % × 181 / 365 = 1.586,85
    (texto,) = dicho(p, "Venta de un bien del negocio")
    assert "«Torno» y «Camioneta» (factura V-9). Valía 27.818,08 €" in texto and "Lo que se pierde, 2.818,08 €" in texto
    r = P.llevar(b, 2026)
    (a,) = [x for x in r["asientos"] if x["concepto"].startswith("Venta de Torno, Camioneta")]
    assert {(x["cuenta"], x["debe"], x["haber"]) for x in a["apuntes"]} == {
        ("430", 30250, 0), ("477", 0, 5250), ("2813", 595.07, 0), ("213", 0, 10000), ("2818", 1586.85, 0), ("218", 0, 20000), ("671", 2818.08, 0)}
    assert all(c["cuadra"] for c in r["comprobaciones"]), [c for c in r["comprobaciones"] if not c["cuadra"]]


def test_se_lo_queda_quien_lleva_el_negocio(tmp_path):
    """Motivo «Ya no se usa»: no hay ganancia ni pérdida (art. 28.3 de la Ley del IRPF); si se dedujo su IVA, se factura a sí mismo por lo que
    vale. En la contabilidad sale contra la cuenta del titular (550), sin resultado."""
    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 20000, 21)], lista=[bien(fecha="2026-01-01", baja="2026-06-30", motivo="99")])
    p = preparar(b, 2026, 2)
    assert dicho(p, "Bien que ya no se usa en el negocio: «Torno». Si se dedujo su IVA")
    r = P.llevar(b, 2026)
    (a,) = [x for x in r["asientos"] if x["concepto"] == "Baja de Torno: ya no se usa"]
    assert {(x["cuenta"], x["debe"], x["haber"]) for x in a["apuntes"]} == {("2813", 595.07, 0), ("213", 0, 10000), ("550", 9404.93, 0)}
    # con la factura del autoconsumo: su IVA se declara, y ni es ingreso ni ganancia
    b = año(tmp_path / "otro", 2026, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-06-30", "V-9", 6000, 21)], renta={"comunidad": "madrid", "nacimiento": "1980"},
            lista=[bien(fecha="2026-01-01", baja="2026-06-30", motivo="99", venta="V-9")])
    p = preparar(b, 2026, 2)
    assert p["modelos"][1][0]["09"] == 1260 and p["modelos"][1][1]["01"] == 20000 and dicho(p, "Bien que se queda quien lleva el negocio: «Torno» (factura V-9)")
    r = P.llevar(b, 2026)
    (a,) = [x for x in r["asientos"] if x["concepto"].startswith("Torno: se lo queda el titular")]
    assert {(x["cuenta"], x["debe"], x["haber"]) for x in a["apuntes"]} == {("477", 0, 1260), ("550", 10664.93, 0), ("2813", 595.07, 0), ("213", 0, 10000)}
    assert not renta(b, 2026)[0].get("0460")


@pytest.mark.parametrize("motivo,dice", [("03", "roto o tirado"), ("06", "robado")])
def test_lo_que_se_rompe_o_lo_roban(tmp_path, motivo, dice):
    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 20000, 21)], lista=[bien(fecha="2026-01-01", baja="2026-06-30", motivo=motivo)])
    (texto,) = dicho(preparar(b, 2026, 2), "Bien que ya no está")
    assert f"«Torno» ({dice})" in texto and "9.404,93 €" in texto and "pérdida patrimonial" in texto
    assert not dicho(preparar(b, 2026, 1), "Bien que ya no está")  # solo en su trimestre
    r = P.llevar(b, 2026)
    assert [x["debe"] for a in r["asientos"] for x in a["apuntes"] if x["cuenta"] == "671" and a["concepto"].startswith("Baja de")] == [9404.93]


def test_en_una_sociedad_la_venta_va_al_resultado(tmp_path):
    """No hay ganancia patrimonial aparte: lo que se gana o se pierde va a la 771 o a la 671 y, con ellas, al Impuesto sobre Sociedades."""
    datos = {"forma": "sociedad", "capital": "3000", "constitucion": "2020-01-01", "cifra_anterior": "20000"}
    b = año(tmp_path, 2026, datos=datos, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-06-30", "V-9", 11000, 21)],
            lista=[bien(fecha="2026-01-01", baja="2026-06-30", motivo="02", venta="V-9")])
    (texto,) = dicho(preparar(b, 2026, 2), "Venta de un bien del negocio")
    gana = float(texto.split("Lo que se gana, ")[1].split(" €")[0].replace(".", "").replace(",", "."))
    assert "cuenta 771" in texto and "Impuesto sobre Sociedades" in texto
    r = P.llevar(b, 2026)
    assert [x["haber"] for a in r["asientos"] for x in a["apuntes"] if x["cuenta"] == "771" and a["concepto"].startswith("Venta de")] == [gana] and gana > 1000
    assert not [x for a in r["asientos"] for x in a["apuntes"] if x["cuenta"][:3] in ("213", "281") and a["concepto"].startswith("Cierre")]


def test_en_recargo_se_cuenta_todo_lo_cobrado(tmp_path):
    """Art. 154.Dos de la Ley del IVA: su IVA no se ingresa, así que lo que se saca por el bien es todo lo que se cobra."""
    b = año(tmp_path, 2026, datos={"regimen_iva": "recargo", "epigrafe": "6412"}, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-06-30", "V-9", 10000, 21)],
            lista=[bien(fecha="2026-01-01", baja="2026-06-30", motivo="02", venta="V-9")])
    p = preparar(b, 2026, 2)
    (texto,) = dicho(p, "Venta de un bien del negocio")
    assert "se vende por 12.100,00 €, IVA incluido. Lo que se gana, 2.695,07 €" in texto  # 12.100 − (10.000 − 595,07)
    assert p["modelos"][1][1]["01"] == 24200  # las ventas, con su IVA; el torno, no


def test_modulos_casilla_52(tmp_path):
    """En el régimen simplificado, el IVA de la venta de un bien del negocio se suma a la cuota de los módulos en su trimestre (casilla 52, art.
    123.Uno.B.3.º de la Ley del IVA), y ni ella ni su precio cuentan en el 131."""
    from facturas import modulos

    epigrafe = next(e for e, _ in modulos.actividades(2026) if e.startswith("673"))
    datos = {"regimen_iva": "simplificado", "metodo_irpf": "modulos", "epigrafe": epigrafe}
    c = Caso(tmp_path, "Bar Inventado", "00000013J", 2026)
    c.datos = datos
    c.modulos = {"epigrafe": epigrafe}
    c.ingreso("2026-06-30", "V-9", *CLIENTE, 2000, 21)
    c.terminar()
    c.bienes([bien(fecha="2026-01-01", baja="2026-06-30", motivo="02", venta="V-9")])
    b = Bandeja(tmp_path)
    p = preparar(b, 2026, 2)
    assert p["modelos"][0][0].get("52", 0) == 0 and p["modelos"][1][0]["52"] == 420
    assert p["modelos"][1][0]["54"] == round(p["modelos"][0][0]["54"] + 420, 2)


def test_en_modulos_lo_vendido_exento_va_a_la_56(tmp_path):
    """Un local comprado en 2025 con 21.000 € de IVA, que en el simplificado se dedujeron enteros, y vendido exento en 2026: se devuelven 9 de sus
    10 años (art. 110 de la Ley del IVA), 18.900 €, en la 56 del 4.º trimestre, con el signo de una deducción."""
    from facturas import modulos

    epigrafe = next(e for e, _ in modulos.actividades(2026) if e.startswith("673"))
    for cual in (2025, 2026):
        c = Caso(tmp_path, "Bar Inventado", "00000013J", cual)
        c.datos = {"regimen_iva": "simplificado", "metodo_irpf": "modulos", "epigrafe": epigrafe}
        c.modulos = {"epigrafe": epigrafe}
        c.trato(FABRICA[1], "INV")
        if cual == 2025:
            c.recibida(*FABRICA, "ED-1", "2025-02-01", [("Local", 100000, 21)])
        else:
            c.ingreso("2026-06-30", "V-9", *CLIENTE, 90000, 0)
        c.terminar()
    c.bienes([bien("Local", clase="edificio", valor="100000", fecha="2025-02-01", baja="2026-06-30", motivo="02", venta="V-9")])
    p = preparar(Bandeja(tmp_path), 2026, 4)
    iva = [m[0] for m in p["modelos"]]
    assert [m.get("56", 0) for m in iva] == [0, 0, 0, -18900] and not any(m.get("52") for m in iva)
    assert iva[3]["58"] == round(iva[3]["54"] - iva[3].get("55", 0) + 18900, 2)


def test_347_los_inmuebles_en_su_sitio(tmp_path):
    """Lo cobrado por un local va en el total del 347 y además en sus propias posiciones (art. 34.1.i del Reglamento de gestión)."""
    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-06-30", "V-9", 100000, 21)],
            lista=[bien("Local", clase="edificio", valor="80000", fecha="2020-01-01", baja="2026-06-30", motivo="02", venta="V-9")])
    (x,) = anual(b, 2026)["347"]
    assert x["total"] == 145200 and x["trimestres"] == [24200, 121000, 0, 0] and x["inmuebles"] == [0, 121000, 0, 0]
    (texto,) = dicho(preparar(b, 2026, 2), "Venta de un inmueble del negocio: «Local»")
    assert "lo que costó el suelo" in texto and "«Renta» no la suma" in texto
    r = P.llevar(b, 2026)
    assert any("está en la 555" in x for x in r["avisos"]) and all(c["cuadra"] for c in r["comprobaciones"])


def test_quien_no_presenta_el_390_lo_dice_en_su_ultimo_303(tmp_path):
    """Página 04 del 303 (casillas 79 y 99 de `ficheros_aeat.resumen_exonerado`): lo vendido de bienes va aparte del volumen de operaciones."""
    from facturas.ficheros_aeat import resumen_exonerado

    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 20000, 21), ("2026-06-30", "V-9", 7000, 21), ("2026-09-30", "V-10", 100000, 21)],
            lista=[bien(baja="2026-06-30", motivo="02", venta="V-9"),
                   bien("Local", clase="edificio", valor="80000", fecha="2010-01-01", baja="2026-09-30", motivo="02", venta="V-10")])
    v = resumen_exonerado(b, 2026, preparar(b, 2026, 4)["datos"], [])["volumen"]
    assert (v["80"], v["79"], v["99"], v["88"]) == (127000, 100000, 7000, 20000)


def test_sii_con_que_factura_se_entrego(tmp_path):
    from facturas.sii import bienes_inversion

    x = {"factura": "ED-1", "nif": "A00013029", "nombre": "Fábrica", "fecha": "2025-02-01", "bien": "Torno", "inicio": "2025-02-01", "id": "t1", "venta": "V-9"}
    (r,) = bienes_inversion([x], 2026, 50, [{"venta": "V-9", "bien": "t1", "importe": 840.0, "factura": "ED-1", "fecha": "2025-02-01"}])
    cuerpo = dict(dict(r["cuerpo"])["BienesInversion"]) if "cuerpo" in r else {}
    texto = str(r)
    assert "IdentificacionEntrega" in texto and "V-9" in texto and "RegularizacionDeduccionEfectuada" in texto and "840.00" in texto, cuerpo
    (r,) = bienes_inversion([{k: v for k, v in x.items() if k != "venta"}], 2026, 50, [])
    assert "IdentificacionEntrega" not in str(r)


@pytest.mark.parametrize("escrito,mal", [({"motivo": "02"}, "baja"), ({"venta": "V-9"}, "baja"), ({"motivo": "03", "venta": "V-9", "baja": "2026-06-30"}, "motivo"),
                                         ({"motivo": "77", "baja": "2026-06-30"}, "motivo")])
def test_lo_que_se_escribe_mal(escrito, mal):
    leidos, errores = bienes.leer([bien(**escrito)])
    assert leidos == [] and [e["campo"] for e in errores] == [mal]


def test_lo_que_se_escribe_bien():
    (x,), errores = bienes.leer([bien(baja="2026-06-30", venta="V-9, v 10", identificador=" 1234-bcd ")])
    assert not errores and x["motivo"] == "02" and x["venta"] == ("V9", "V10") and x["identificador"] == "1234BCD"  # con factura, vendido
    assert "motivo" not in bienes.limpiar([bien()])[0]  # lo que no se escribe no se guarda


def test_lo_que_falta_por_decir(tmp_path):
    """Sin el número, sin la factura entre los ingresos o sin decir por qué se fue: cada cosa, en su trimestre y también sin jerga."""
    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 20000, 21)],
            lista=[bien("Uno", baja="2026-06-30", motivo="02"), bien("Dos", baja="2026-06-30", venta="V-77"), bien("Tres", baja="2026-06-30"), bien("Cuatro", baja="2026-09-30")])
    p = preparar(b, 2026, 2)
    uno, dos, tres = (next(a for a in p["avisos"] if x in a[1]) for x in ("«Uno»", "«Dos»", "«Tres»"))
    assert (uno[0], dos[0], tres[0]) == ("antes", "antes", "revisa") and not dicho(p, "«Cuatro»")
    assert "sin el número de su factura" in uno[1] and "V-77" in dos[1] and "sin decir por qué" in tres[1]
    for _, x in (uno, dos, tres):
        assert niveles.aviso(x) != x and "«Impuestos del año»" in niveles.aviso(x)
    v = ver_anual(b, 2026)
    assert [x["numero"] for x in v["ventas"]] == ["B1"] and v["motivos"]["02"] == "Vendido" and v["clases"]["vehiculo"]["identificador"] == "la matrícula"
    assert sum("«Cuatro»" in x for x in v["avisos"]) == 1  # en el año, todos


def test_la_perdida_no_se_resta_en_la_renta(tmp_path):
    """Lo que se pierde al vender va con las ganancias de vender otras cosas (art. 49.1.b de la Ley del IRPF); si sale en negativo, no baja nada más."""
    b = año(tmp_path, 2026, ventas=[("2026-03-20", "B1", 40000, 21), ("2026-06-30", "V-9", 1000, 21)], renta={"comunidad": "madrid", "nacimiento": "1980"},
            lista=[bien(fecha="2026-01-01", baja="2026-06-30", motivo="02", venta="V-9")])
    casillas, avisos = renta(b, 2026)
    assert not casillas.get("0460") and casillas["0180"] == 40000 and any("Pérdida por vender bienes del negocio («Torno»): 8.404,93 €. No se ha restado" in x for x in avisos)


def test_lo_que_se_gana_y_lo_que_se_pierde_se_juntan_en_el_ahorro(tmp_path):
    lista = [bien(fecha="2026-01-01", baja="2026-06-30", motivo="02", venta="V-8"), bien("Fresadora", valor="5000", fecha="2026-01-01", baja="2026-06-30", motivo="02", venta="V-9")]
    b = año(tmp_path, 2026, renta={"comunidad": "madrid", "nacimiento": "1980"}, lista=lista,
            ventas=[("2026-03-20", "B1", 40000, 21), ("2026-06-30", "V-8", 12000, 21), ("2026-06-30", "V-9", 4000, 21)])
    # el torno: 12.000 − 9.404,93 = 2.595,07; la fresadora: 4.000 − (5.000 − 297,53) = −702,47
    assert renta(b, 2026)[0]["0460"] == 1892.60


def test_titulos_del_390():
    assert {"106", "107"} <= {c for c, _ in A.TITULOS_390}
