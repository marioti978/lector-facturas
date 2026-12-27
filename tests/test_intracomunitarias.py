from datetime import date

import pytest

from facturas import niveles
from facturas.bandeja import Bandeja
from facturas.cuentas import ficheros, guardar_terceros, preparar, ver
from facturas.ejemplo import crear as ejemplo
from facturas.emitir import Emision
from facturas.intracomunitarias import errores_349, fichero_349, modelo_349
from test_trimestre import factura, gastos, venta

QUIEN = {
    "nif": "00000001R",
    "nombre": "Bar de Ejemplo",
    "telefono": "600 000 000",
    "contacto": "Persona Inventada",
}


def operaciones():
    ingresos = [
        venta(1, 1000),
        venta(
            1,
            300,
            0,
            causa="E5",
            nif="FR11123456782",
            pais="FR",
            nombre="Société Inventée SARL",
        ),
        venta(
            1, 50, 0, causa="N2", nif="DE123456789", pais="DE", nombre="Erfundene GmbH"
        ),
        venta(
            1,
            20,
            0,
            causa="E5",
            nif="FR11123456782",
            pais="FR",
            nombre="Société Inventée SARL",
        ),
        venta(1, 70, 0, causa="N2", nif="US1", pais="US"),
        venta(1, 80, 0, causa="E2"),
        venta(2, 999, 0, causa="E5", nif="FR11123456782", pais="FR"),
    ]
    g = gastos(
        factura(
            "anuncios",
            "2026-02-01",
            [(0, 40)],
            nif="IE1234567FA",
            emisor="Anuncios Inventados Ltd",
        ),
        factura(
            "mercancía",
            "2026-03-01",
            [(0, 200)],
            nif="PT123456789",
            emisor="Conservas Inventadas Lda",
        ),
        factura("nacional", "2026-03-02", [(21, 100)]),
    )
    for x in g:
        x["clave"] = "09" if x["nif"][:2] in ("IE", "PT") else x.get("clave")
        x["concepto"] = "G01" if x["nif"].startswith("PT") else x["concepto"]
    return ingresos, g


def test_349_una_fila_por_operador_y_clave():
    m = modelo_349(1, *operaciones())
    assert {c: m[c] for c in m.operadores} == {
        "A PT123456789": 200,
        "E FR11123456782": 320,
        "I IE1234567FA": 40,
        "S DE123456789": 50,
    }
    assert (m["total"], m["vendido"]) == (610, 370)
    assert m.nombres["S DE123456789"] == "Erfundene GmbH"
    assert errores_349(QUIEN, m, [0, 0, 0, 0]) == []
    assert errores_349(QUIEN, m, [0, 60000, 0, 0]) == []  # el mensual ya se prepara (periodos)
    assert any("teléfono" in x for x in errores_349(QUIEN | {"telefono": ""}, m))


def test_349_lo_que_no_se_puede_presentar_asi():
    ingresos = [
        venta(1, 300, 0, causa="E5", nif="FR11123456782", pais="FR", nombre="A"),
        venta(1, -300, 0, causa="E5", nif="FR11123456782", pais="FR", nombre="A"),
    ]
    assert any(
        "rectificación" in x for x in errores_349(QUIEN, modelo_349(1, ingresos, []))
    )
    g = gastos(
        factura("sin nif", "2026-02-01", [(0, 40)], nif="", emisor="Sin NIF Ltd")
    )
    g[0]["clave"] = "09"
    assert any("NIF de la UE" in x for x in errores_349(QUIEN, modelo_349(1, [], g)))


CLIENTE = {"nombre": "Société Inventée SARL", "nif": "FR11123456782", "pais": "FR", "direccion": "1 rue Fausse, Paris"}


def _con_todo(tmp_path):
    """Una carpeta con lo que hace falta para el 349."""
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    guardar_terceros(b, b.terceros["version"], {}, {"telefono": "600000000", "contacto": "Persona Inventada"})
    return b, e


def _vende(e, dia, precio, concepto="Aceite"):
    return e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": concepto, "precio": precio, "tipo": 0, "causa": "E5"}]}, dia)


def _registros(ficheros_, nombre):
    s = next(f for f in ficheros_ if f.name == nombre).read_bytes().decode("latin-1")
    return [s[i:i + 500] for i in range(0, len(s), 500)]


def _rectificaciones(registros):
    """(operadores, su importe, rectificaciones, su importe) de la cabecera y [(NIF, clave, ejercicio, periodo, queda, se declaró)] de los registros de rectificación."""
    c = registros[0]
    return (int(c[137:146]), int(c[146:161]) / 100, int(c[161:170]), int(c[170:185]) / 100), [
        (r[75:92].strip(), r[132], r[146:150], r[150:152], int(r[152:165]) / 100, int(r[165:178]) / 100) for r in registros[1:] if r[146:152].strip()]


def test_349_una_rectificativa_no_se_resta_sin_mas():
    """Una factura en negativo se restaba de las entregas del trimestre al mismo cliente y el fichero salía con el neto, sin aviso. Solo se
    resta sin más la que dice («rectifica») que es de una operación de este mismo periodo; si no se sabe de cuándo es, o no consta lo que se
    declaró entonces, se avisa y no hay fichero."""
    def lineas(**k):
        return [venta(2, 5000, 0, causa="E5", nif="FR11123456782", pais="FR", nombre="A", numero="F-2"),
                venta(2, -2000, 0, causa="E5", nif="FR11123456782", pais="FR", nombre="A", numero="R-1", **k)]

    m = modelo_349(2, lineas(), [])
    assert m["E FR11123456782"] == 3000
    mal = errores_349(QUIEN, m)
    assert len(mal) == 1 and "Con A hay facturas que rectifican otras (R-1)" in mal[0] and "rectificación de aquel" in mal[0]
    for otra in ("2026-02-10", "2025-04-02"):  # del 1T, y de abril pero de otro año: no consta lo que se declaró
        m = modelo_349(2, lineas(rectifica=otra), [])
        assert errores_349(QUIEN, m) == mal and m["E FR11123456782"] == 5000 and not m.rectificaciones
    assert not errores_349(QUIEN, modelo_349(2, lineas(rectifica="2026-04-02"), []))  # de este trimestre: el neto vale
    assert not errores_349(QUIEN, modelo_349(2, lineas(rectifica="2026-04-02"), [], (4,)))  # 349 de abril, y la venta es de abril


def test_349_la_rectificacion_del_manual():
    """Ejemplos 1 y 2 del manual de IVA de la AEAT (cap. 9, rectificaciones): el registro lleva la base que queda de todo el periodo y la que
    se había declarado; una devolución del mismo periodo va en el registro de siempre, con el neto."""
    from facturas.intracomunitarias import titulos

    abono = {"t": 1, "fecha": "2026-01-20", "clave": "09", "concepto": "G01", "nif": "PT123456789", "nombre": "Operador Portugués", "base": -1224.56, "numero": "NC-1",
             "rectifica": "2025-11-10"}
    pedido = []
    m = modelo_349(1, [], [abono], declarado=lambda *x: pedido.append(x) or ("4T", 1234.56))
    assert pedido == [("A PT123456789", (2025, 11), 1)] and errores_349(QUIEN, m) == [] and not m.operadores
    r = fichero_349(2026, 1, QUIEN, m).decode("latin-1")
    assert len(r) == 1000 and _rectificaciones([r[:500], r[500:]]) == ((0, 0, 1, 10), [("PT123456789", "A", "2025", "4T", 10, 1234.56)])
    # posiciones 147 a 178 del ejemplo: «2025», «4T», la rectificada y la declarada anteriormente, sin decimales ni signo
    assert r[500 + 146:500 + 178] == "20254T" + "0000000001000" + "0000000123456" and r[500 + 133:500 + 146] == " " * 13
    assert titulos(m)[0][1].startswith("Rectifica el 4.º trimestre de 2025. ") and "(PT123456789). Se declaró 1.234,56 €" in titulos(m)[0][1]
    del_mismo = modelo_349(1, [_entrega(1, 1000), _entrega(2, -500) | {"rectifica": "2026-01-10"}], [])
    assert {c: del_mismo[c] for c in del_mismo.operadores} == {"E FR11123456782": 500} and not del_mismo.rectificaciones
    # devuelta entera en el mismo periodo: no queda operación que declarar (daba «sale a cero», sin fichero)
    nada = modelo_349(1, [_entrega(1, 1000), _entrega(2, -1000) | {"rectifica": "2026-01-10"}], [])
    assert nada.operadores == [] and errores_349(QUIEN, nada) == [] and nada["total"] == 0


@pytest.mark.parametrize("marcando", [False, True])
def test_349_rectificar_lo_de_un_periodo_ya_declarado(tmp_path, marcando):
    """La devolución en abril de una venta de febrero dejaba el 349 del 2T sin fichero («a mano»). Va en su registro: lo de todo el 1T, como
    se declaró y como queda; una segunda rectificación parte de la primera, y la de una rectificativa es la de la venta. Sale igual de lo que hay
    en la carpeta que de lo guardado al marcar cada trimestre como presentado."""
    from facturas.cuentas import presentar

    def presentado(año, t):
        if marcando:
            presentar(b, año, t)
    b, e = _con_todo(tmp_path)
    _vende(e, date(2026, 2, 10), 10000), _vende(e, date(2026, 3, 5), 500)
    presentado(2026, 1)
    r1 = e.rectificar("F2026-00001", [{"concepto": "Devolución", "precio": -2000, "tipo": 0, "causa": "E5"}], hoy=date(2026, 4, 20))
    _vende(e, date(2026, 5, 5), 5000)
    assert _rectificaciones(_registros(ficheros(b, 2026, 1)[1], "2026_1T.349")) == ((1, 10500, 0, 0), [])
    p, hechos = ficheros(b, 2026, 2)
    assert _rectificaciones(_registros(hechos, "2026_2T.349")) == ((1, 5000, 1, 8500), [("FR11123456782", "E", "2026", "1T", 8500, 10500)])
    aviso = [x for g, x in p["avisos"] if x.startswith("Modelo 349: rectifica")]
    assert aviso == ["Modelo 349: rectifica lo declarado en otros periodos: Société Inventée SARL, el 1.er trimestre de 2026, de 10.500,00 € a 8.500,00 €."]
    assert not any(x.startswith("349: ") for _, x in p["avisos"])
    # en la pantalla, la base que queda, con lo que se declaró y la rectificativa
    m = next(x for x in ver(b, 2026, 2)["modelos"] if x["nombre"] == "349")
    c = next(x for x in m["casillas"] if x["casilla"] == "E FR11123456782 2026-1T")
    assert c["importe"] == 8500 and [(x["nombre"], x["importe"]) for x in c["lineas"]] == [("Lo declarado entonces", 10500), ("Société Inventée SARL", -2000)]
    assert m["casillas"][-1]["importe"] == 5000
    presentado(2026, 2)
    # en julio se rectifica la rectificativa (se había devuelto de más) y se anula lo que quedaba de la otra venta: las dos son del 1T
    e.rectificar(r1["numserie"], [{"concepto": "No se devolvió tanto", "precio": 300, "tipo": 0, "causa": "E5"}], hoy=date(2026, 7, 2))
    e.rectificar("F2026-00002", [{"concepto": "Devolución", "precio": -500, "tipo": 0, "causa": "E5"}], hoy=date(2026, 8, 3))
    p, hechos = ficheros(b, 2026, 3)
    assert _rectificaciones(_registros(hechos, "2026_3T.349")) == ((0, 0, 1, 8300), [("FR11123456782", "E", "2026", "1T", 8300, 8500)])
    presentado(2026, 3)
    # la que rectifica una entrega de su mismo trimestre se resta sin más
    f = _vende(e, date(2026, 10, 6), 3000)
    e.rectificar(f["numserie"], [{"concepto": "Devolución", "precio": -500, "tipo": 0, "causa": "E5"}], hoy=date(2026, 11, 20))
    assert _rectificaciones(_registros(ficheros(b, 2026, 4)[1], "2026_4T.349")) == ((1, 2500, 0, 0), [])
    presentado(2026, 4)
    # y en el año siguiente, la devolución entera de lo que quedaba: el Excel y la pantalla la enseñan aunque quede en cero
    e.rectificar(f["numserie"], [{"concepto": "Devolución", "precio": -2500, "tipo": 0, "causa": "E5"}], hoy=date(2027, 1, 12))
    p, hechos = ficheros(b, 2027, 1)
    assert _rectificaciones(_registros(hechos, "2027_1T.349")) == ((0, 0, 1, 0), [("FR11123456782", "E", "2026", "4T", 0, 2500)])
    import openpyxl

    filas = [f for f in openpyxl.load_workbook(next(f for f in hechos if f.suffix == ".xlsx" and "1T" in f.name and "Libro" not in f.name))["Resumen"].iter_rows(values_only=True)]
    assert [(f[0], f[2]) for f in filas if str(f[1]).startswith("Rectifica el 4.º trimestre de 2026")] == [("E", 0)]
    assert any("Rectifica el 4.º trimestre de 2026" in c["texto"] for x in ver(b, 2027, 1)["modelos"] if x["nombre"] == "349" for c in x["casillas"])


def test_la_cifra_del_303_es_la_del_resultado(tmp_path):
    """La cifra grande de cada modelo salía de su última casilla, y detrás del resultado (71) del 303 van las informativas: con ventas a la UE
    por 5.000 €, un 303 a cero se enseñaba «5.000,00 € a pagar», y así se contaba en «paso a paso»."""
    b, e = _con_todo(tmp_path)
    _vende(e, date(2026, 5, 5), 5000)
    m = ver(b, 2026, 2)["modelos"]
    iva = next(x for x in m if x["nombre"] == "303")
    assert iva["casillas"][-1]["casilla"] == "59" and iva["casillas"][-1]["importe"] == 5000
    assert iva["resultado"] == next(c["importe"] for c in iva["casillas"] if c["casilla"] == "71") != 5000 and "5.000" not in iva["frase"]
    assert {x["nombre"]: x["resultado"] for x in m}["349"] == 5000 and all("resultado" in x for x in m)


def test_349_mensual_con_rectificaciones(tmp_path):
    """Con el 349 mensual, la devolución en junio de una entrega de abril rectifica el 349 de abril, no el trimestre; y uno del 2T desde el
    3T, también el suyo."""
    b, e = _con_todo(tmp_path)
    _vende(e, date(2026, 4, 10), 60000), _vende(e, date(2026, 6, 10), 500)
    e.rectificar("F2026-00001", [{"concepto": "Devolución", "precio": -1000, "tipo": 0, "causa": "E5"}], hoy=date(2026, 6, 20))
    e.rectificar("F2026-00001", [{"concepto": "Devolución", "precio": -2000, "tipo": 0, "causa": "E5"}], hoy=date(2026, 7, 20))
    _, hechos = ficheros(b, 2026, 2)
    assert sorted(f.name for f in hechos if f.suffix == ".349") == ["2026_04.349", "2026_06.349"]
    assert _rectificaciones(_registros(hechos, "2026_04.349")) == ((1, 60000, 0, 0), [])
    assert _rectificaciones(_registros(hechos, "2026_06.349")) == ((1, 500, 1, 59000), [("FR11123456782", "E", "2026", "04", 59000, 60000)])
    _, hechos = ficheros(b, 2026, 3)
    assert _rectificaciones(_registros(hechos, "2026_07.349")) == ((0, 0, 1, 57000), [("FR11123456782", "E", "2026", "04", 57000, 59000)])
    # en la pantalla, uno por declaración, con su mes
    v = [(m["periodo"], m["casillas"][-1]["importe"]) for m in ver(b, 2026, 2)["modelos"] if m["nombre"] == "349"]
    assert v == [("abril", 60000), ("junio", 500)]


def test_los_plazos_del_349_mensual(tmp_path):
    """«Inicio» solo decía el 349 en el plazo del trimestre: el de los dos primeros meses, si es mensual, vence antes (y el de julio, el 20 de
    septiembre)."""
    from facturas.resumen import plazo_349, ver as inicio

    assert [plazo_349(2026, m).isoformat() for m in (1, 6, 7, 8, 11, 12)] == ["2026-02-20", "2026-07-20", "2026-09-21", "2026-09-21", "2026-12-21", "2027-02-01"]
    b, e = _con_todo(tmp_path)
    _vende(e, date(2026, 4, 10), 60000), _vende(e, date(2026, 5, 10), 700), _vende(e, date(2026, 6, 10), 500)

    def dichos(hoy):
        return [(x["fecha"], x.get("mes", ""), x["operadores_349"]) for x in inicio(b, hoy=hoy)["plazos"] if "349" in x["modelos"]]

    assert dichos(date(2026, 5, 12)) == [("2026-05-20", "abril", 1), ("2026-06-22", "mayo", 1), ("2026-07-20", "", 1)]
    _vende(e, date(2026, 7, 10), 100)
    assert dichos(date(2026, 8, 5)) == [("2026-09-21", "julio", 1)]
    # cada mes se marca aparte; el del último, con su trimestre, que cierra los tres
    from facturas.cuentas import presentar, presentar_aparte

    def vencidos(hoy):
        return [(v["aparte"], v["texto"].partition(" y no")[0]) for v in inicio(b, hoy=hoy)["vencidos"] if v["aparte"]]

    assert vencidos(date(2026, 6, 25)) == [(["349 04"], "El 349 de abril de 2026 venció el 20/05/2026"), (["349 05"], "El 349 de mayo de 2026 venció el 22/06/2026")]
    presentar_aparte(b, 2026, ["349 04"])
    assert [c for c, _ in vencidos(date(2026, 6, 25))] == [["349 05"]]
    presentar(b, 2026, 2)
    assert vencidos(date(2026, 7, 25)) == []


def _compra(b, i, fecha, base, numero, texto, nif="PT123456789"):
    """Una factura recibida de Portugal, ya aprobada."""
    import json

    d = {"emisor": "Conservas Inventadas Lda", "nif_emisor": nif, "numero_factura": numero, "fecha": fecha, "iva": [{"tipo": 0, "base": base, "cuota": 0}],
         "recargo": 0, "retencion": 0, "total": base}
    with b._db() as db:
        db.execute("INSERT INTO facturas (id, fichero, texto, lectura, datos, motivos, estado, coste) VALUES (?,?,?,?,?,?,?,?)",
                   (i, f"{i}.pdf", texto, json.dumps({"leido": d, "visto": ""}), json.dumps(d), "[]", "aprobada", 0))


def test_349_un_abono_de_una_compra(tmp_path):
    """Un abono de un proveedor de la UE dejaba el 349 sin fichero siempre. Casi todos dicen qué factura corrigen: si está en la carpeta, se
    sabe de qué periodo es (también del año anterior)."""
    b, _ = _con_todo(tmp_path)
    _compra(b, "c1", "2025-11-10", 800, "FT 2025/118", "Conservas Inventadas Lda Fatura FT 2025/118 Total 800,00")
    _compra(b, "c2", "2026-02-01", 1000, "FT 2026/7", "Fatura FT 2026/7 Total 1.000,00")
    _compra(b, "c3", "2026-05-02", 300, "FT 2026/31", "Fatura FT 2026/31 Total 300,00")
    _compra(b, "a1", "2026-05-20", -100, "NC 2026/2", "Nota de crédito NC 2026/2 Referente à fatura FT 2026/7 Total -100,00")
    _compra(b, "a2", "2026-05-21", -50, "NC 2026/3", "Nota de crédito NC 2026/3 Ref.: FT 2025/118. Total -50,00")
    _compra(b, "a3", "2026-06-01", -30, "NC 2026/4", "Nota de crédito NC 2026/4 (FT 2026/31) Total -30,00")
    p, hechos = ficheros(b, 2026, 2)
    cabecera, filas = _rectificaciones(_registros(hechos, "2026_2T.349"))
    assert cabecera == (1, 270, 2, 1650) and sorted(filas) == [("PT123456789", "I", "2025", "4T", 750, 800), ("PT123456789", "I", "2026", "1T", 900, 1000)]
    # uno que no dice cuál corrige: sin fichero, y se dice
    _compra(b, "a4", "2026-06-02", -5, "NC 2026/5", "Nota de crédito NC 2026/5 Total -5,00")
    p, hechos = ficheros(b, 2026, 2)
    assert not any(f.suffix == ".349" for f in hechos)
    assert [x for _, x in p["avisos"] if x.startswith("349: ")] == [
        "349: Con Conservas Inventadas Lda hay facturas que rectifican otras (NC 2026/5) y no consta aquí la que rectifican o lo que se declaró de ella: si es de un "
        "periodo ya declarado, no se resta de este, va como rectificación de aquel. Hay que presentarlo a mano en el formulario de Hacienda."]


def _cambia(b, i, **datos):
    import json

    with b._db() as db:
        d = json.loads(db.execute("SELECT datos FROM facturas WHERE id = ?", (i,)).fetchone()[0])
        db.execute("UPDATE facturas SET datos = ? WHERE id = ?", (json.dumps(d | datos), i))


def _dichos(b, año, t):
    """Lo del 349 de ese trimestre: (los operadores, las rectificaciones con lo que queda y lo que se declaró, los avisos de lo que no iba)."""
    p, hechos = ficheros(b, año, t)
    f = [x.name for x in hechos if x.suffix == ".349"]
    (n, total, _, _), filas = _rectificaciones(_registros(hechos, f[0])) if f else ((0, 0, 0, 0), [])
    return (n, total), sorted(filas), [x for _, x in p["avisos"] if "no iba" in x]


def test_349_el_nif_corregido_despues_de_presentar(tmp_path):
    """Manual de IVA de la AEAT (cap. 9): el NIF o la clave que estaban mal se corrigen con dos registros, el que se declaró a cero y el bueno entero. Antes, al
    corregir la factura de un trimestre presentado, el 349 se quedaba como estaba y nadie lo decía."""
    from facturas.cuentas import antes_de_quitar, deshacer_presentado, presentar

    b, _ = _con_todo(tmp_path)
    _compra(b, "c1", "2026-02-01", 1000, "FT 2026/7", "Fatura FT 2026/7 Total 1.000,00")
    _compra(b, "c2", "2026-03-01", 200, "FT 2026/8", "Fatura FT 2026/8 Total 200,00")
    _compra(b, "c3", "2026-05-02", 300, "FT 2026/31", "Fatura FT 2026/31 Total 300,00", nif="PT999999990")
    presentar(b, 2026, 1)
    assert _dichos(b, 2026, 2) == ((1, 300), [], []) and not antes_de_quitar(b, 2026, 1)
    _cambia(b, "c1", nif_emisor="PT999999990")
    assert "no sale como se presentó el 349 del 1.º trimestre" in antes_de_quitar(b, 2026, 1)["textos"][0]  # el 303 y el 130 salen igual
    dos = [("PT123456789", "I", "2026", "1T", 200, 1200), ("PT999999990", "I", "2026", "1T", 1000, 0)]
    assert _dichos(b, 2026, 1) == ((1, 1200), [], [])  # el presentado sigue como se presentó
    assert _dichos(b, 2026, 2) == ((1, 300), dos, []) and _dichos(b, 2026, 3) == ((0, 0), [], [])  # solo en el primero sin presentar
    aviso = next(a for a in ver(b, 2026, 2)["avisos"] if "rectifica lo declarado" in a["texto"])["texto"]
    assert "(I PT123456789), el 1.er trimestre de 2026, de 1.200,00 € a 200,00 €" in aviso and "(I PT999999990), el 1.er trimestre de 2026, de 0,00 € a 1.000,00 €" in aviso
    presentar(b, 2026, 2)
    assert _dichos(b, 2026, 2) == ((1, 300), dos, []) and _dichos(b, 2026, 3) == ((0, 0), [], [])
    # la otra también era del bueno, y además de otro importe; el abono de una se une a lo mismo
    _cambia(b, "c2", nif_emisor="PT999999990", total=150, iva=[{"tipo": 0, "base": 150, "cuota": 0}])
    _compra(b, "a1", "2026-08-20", -100, "NC 2026/2", "Nota de crédito NC 2026/2 Referente à fatura FT 2026/7 Total -100,00", nif="PT999999990")
    assert _dichos(b, 2026, 3)[1] == [("PT123456789", "I", "2026", "1T", 0, 200), ("PT999999990", "I", "2026", "1T", 1050, 1000)]
    assert _dichos(b, 2026, 2) == ((1, 300), dos, [])
    presentar(b, 2026, 3), presentar(b, 2026, 4)
    # y desde el año siguiente: una de mayo que se quita
    _cambia(b, "c3", iva=[{"tipo": 0, "base": 100, "cuota": 0}], total=100)
    assert _dichos(b, 2027, 1)[1] == [("PT999999990", "I", "2026", "2T", 100, 300)] and _dichos(b, 2026, 4)[1] == []
    deshacer_presentado(b, 2026, 4), deshacer_presentado(b, 2026, 3), deshacer_presentado(b, 2026, 2)
    assert _dichos(b, 2026, 2)[1] == [("PT123456789", "I", "2026", "1T", 0, 1200), ("PT999999990", "I", "2026", "1T", 1150, 0)]
    assert _dichos(b, 2026, 3)[1] == [("PT999999990", "I", "2026", "1T", 1050, 1150)]  # con el 2T sin presentar, sigue de lo que saldrá en él


def _faltan(b, año, t):
    """Los avisos de un 349 ya presentado al que le falta algo, o que no se presentó."""
    dichos = [x for _, x in preparar(b, año, t)["avisos"] if x.startswith("Modelo 349: e") and "Corregir lo presentado" in x]
    assert all(niveles.aviso(x) != x for x in dichos)
    return dichos


def test_349_la_clave_y_lo_que_no_iba(tmp_path):
    """Lo que se declaró como servicios y era mercancía, dos registros; la venta que no se escribió, una complementaria (casilla 121). Se avisa hasta que consta que está
    presentada: antes, al marcar el trimestre siguiente no se volvía a decir."""
    from facturas import rectificar
    from facturas.cuentas import presentar

    b, _ = _con_todo(tmp_path)
    _compra(b, "c1", "2026-02-01", 1000, "FT 2026/7", "Fatura FT 2026/7 Total 1.000,00")
    presentar(b, 2026, 1)
    h = b.hoja(2026)
    suya = {"t": 1, "fecha": "2026-03-04", "numero": "V-9", "hasta": "", "retencion": "", "nif": "FR11123456782", "nombre": "Société Inventée SARL", "base": "70", "tipo": "0", "cuota": "0", "causa": "E5"}
    b.guardar_hoja(2026, h | {"tratos": {"PT123456789": {"concepto": "G01", "iva": "100", "gasto": "100"}}, "version": h["version"] + 1,
                              "ingresos": h["ingresos"] | {"1": [suya]}})
    _, filas, no_iba = _dichos(b, 2026, 2)
    assert filas == [("PT123456789", "A", "2026", "1T", 1000, 0), ("PT123456789", "I", "2026", "1T", 0, 1000)]
    aviso = ("Modelo 349: en el del 1.er trimestre de 2026, ya presentado, no iba Société Inventée SARL, V-9 (70,00 €). Si no se declaró, se presenta una "
             "complementaria de aquel periodo, solo con eso: en el 1T de 2026, en «Corregir lo presentado».")
    assert no_iba == [aviso] and rectificar.enlace_del_aviso(aviso, 2027) == "/trimestre#2026/1/corregir"
    presentar(b, 2026, 2)
    assert _dichos(b, 2026, 3) == ((0, 0), [], [aviso])

    def ver_():
        v = rectificar.ver(b, 2026, 1, preparar(b, 2026, 1))
        return [x for x in v["por"] if x["modelo"] == "349"], v["hechas"]
    (x,), _ = ver_()
    assert (x["que"], x["clase"], x["dicho"], x["dice"], x["numero"]) == (
        "349:1T", "complementaria", "349 del 1.º trimestre", "Se presentó sin esto: Société Inventée SARL, V-9 (70,00 €).", "3492026100001")
    assert 1 in rectificar.ver(b, 2026, 2, preparar(b, 2026, 2))["otros"]
    for malo, dice in (({}, "Falta el número de justificante del 349"), ({"justificante": "3032026100001"}, "empieza por 349")):
        with pytest.raises(rectificar.NoSePuede, match=dice):
            rectificar.fichero(b, 2026, 1, "349:1T", malo)
    f, r = rectificar.fichero(b, 2026, 1, "349:1T", {"justificante": "3492026100001"})
    texto = f.read_text("latin-1")
    # «C», su número y el de la que se presentó (posiciones 108 a 135 del diseño), y solo el que faltaba
    assert f.name == "2026_1T_complementaria.349" and len(texto) == 1000 and texto[107:137] == "3492026100002C 34920261000011T" and texto[137:161] == "000000001000000000007000"
    assert (texto[500 + 75:500 + 77], texto[500 + 132], texto[500 + 133:500 + 146], r["pagar"]) == ("FR", "E", "0000000007000", 0)
    assert _dichos(b, 2026, 1)[0] == (1, 1000) and f.exists()  # al volver a preparar los ficheros de ese trimestre no se quita
    rectificar.presentada(b, 2026, 1, "349:1T")
    por, (hecha,) = ver_()
    assert not por and (hecha["dicho"], hecha["como"], hecha["justificante"]) == ("349 del 1.º trimestre", "complementaria", "3492026100001")
    assert _dichos(b, 2026, 3) == ((0, 0), [], [])
    # desde ahí es como lo demás: si cambia, se rectifica en el siguiente
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"version": h["version"] + 1, "ingresos": h["ingresos"] | {"1": [suya | {"base": "90"}]}})
    assert _dichos(b, 2026, 3) == ((0, 0), [("FR11123456782", "E", "2026", "1T", 90, 70)], [])
    b.guardar_hoja(2026, h | {"version": h["version"] + 2})
    # y si falta otra más, el número que se pide es el de la última
    b.guardar_hoja(2026, h | {"version": h["version"] + 3, "ingresos": h["ingresos"] | {"1": [suya, suya | {"numero": "V-10", "base": "30"}]}})
    (x,), _ = ver_()
    assert x["numero"] == "" and x["ultima"] and "V-10 (30,00 €)" in x["dice"] and "V-9" not in x["dice"]
    with pytest.raises(rectificar.NoSePuede, match="hace falta el del último"):
        rectificar.fichero(b, 2026, 1, "349:1T", {"justificante": "3492026100001"})
    f, _ = rectificar.fichero(b, 2026, 1, "349:1T", {"justificante": "3492026100002"})
    assert f.read_text("latin-1")[107:135] == "3492026100003C 3492026100002"
    b.guardar_hoja(2026, h | {"version": h["version"] + 4})
    assert _dichos(b, 2026, 1) and not f.exists()  # ya no falta nada: el que se iba a presentar no se queda
    rectificar.deshacer(b, 2026, 1, "349:1T")
    assert _dichos(b, 2026, 3)[2] == [aviso]


def test_349_de_un_trimestre_que_no_lo_tuvo(tmp_path):
    """Lo que llega de la UE con su año presentado: el 349 de su trimestre falta entero. Solo lo nombraba, entre paréntesis, el aviso del 309, que se iba al presentarlo."""
    from facturas import para_decidir, rectificar, resumen
    from facturas.cuentas import presentar

    b, _ = _con_todo(tmp_path)
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"regimen_iva": "recargo"}, "version": h["version"] + 1})
    presentar(b, 2026, 4)
    assert b.cierres[2026][4]["349"] == [] and not preparar(b, 2027, 1)["m349"].omitidas
    _compra(b, "it", "2026-12-10", 2000, "TF 2026/9", "Fattura TF 2026/9 Totale 2.000,00", nif="IT00000000000")
    aviso, = _faltan(b, 2027, 1)
    assert "el del 4.º trimestre de 2026 no se presentó, y ahora hay algo que va en él: " in aviso and "TF 2026/9 (2.000,00 €)" in aviso
    hoy = date(2027, 2, 10)
    cosa, = [x for x in para_decidir.ver(b, hoy)["cosas"] if x["titulo"] == aviso]
    assert (cosa["enlace"], cosa["enlace_texto"]) == ("/trimestre#2026/4/corregir", "Ir a corregirlo")
    from facturas import pasos
    paso, = [x for x in pasos.ver(b, hoy)["pasos"] if x["tipo"] == "corregir" and "(modelo 349" in x["titulo"]]
    assert "No se paga nada" in paso["titulo"] and paso["detalle"] == "Es para que Hacienda tenga lo mismo que tú." and paso["enlace"] == "/trimestre#2026/4/corregir"  # decía que «el recargo sube cada mes»
    # lo dice el primer trimestre sin presentar: vencido el 1.º y sin marcar, el que toca es el 2.º, y dejaba de salir. Se sigue diciendo, una vez
    assert [x["enlace"] for x in para_decidir.ver(b, date(2027, 5, 10))["cosas"] if x["titulo"] == aviso] == ["/trimestre#2026/4/corregir"]
    en_inicio, = [x for x in resumen.ver(b, hoy)["pendiente"] if "salen distintas" in x["texto"]]
    assert en_inicio["n"] == 2 and "309 del 4.º trimestre" in en_inicio["dicho"]
    from facturas import cierre

    def del_año():
        return next(x for x in cierre.lista(b, 2026) if x["que"].startswith("Lo presentado"))
    assert "349 del 4.º trimestre: no se presentó, y hay algo que va en él" in del_año()["detalle"] and del_año()["donde"] == "/trimestre#2026/4/corregir"
    # al quitar la marca del trimestre y volver a ponerla se perdería lo de los dos
    from facturas.cuentas import antes_de_quitar
    assert all(x in antes_de_quitar(b, 2026, 4)["textos"][0] for x in ("el 309 de ", "el 349 del 4.º trimestre (no se presentó)"))
    # el 309 lleva su marca y el 349 la suya: presentado uno, queda el otro
    por = {x["modelo"]: x for x in rectificar.ver(b, 2026, 4, preparar(b, 2026, 4), hoy)["por"]}
    assert por["349"]["clase"] == "nueva" and not por["349"]["justificante"] and set(por) == {"309", "349"}
    rectificar.presentada(b, 2026, 4, por["309"]["que"], hoy=hoy)
    assert _faltan(b, 2027, 1) == [aviso]
    f, _ = rectificar.fichero(b, 2026, 4, "349:4T")
    texto = f.read_text("latin-1")
    assert f.name == "2026_4T_fuera_de_plazo.349" and texto[107:137] == "3492026400001  00000000000004T" and texto[137:161] == "000000001000000000200000"
    rectificar.presentada(b, 2026, 4, "349:4T", hoy=hoy)
    assert not _faltan(b, 2027, 1) and not rectificar.faltan_349(b, hoy) and [y["que"] for y in b.cierres[2026][4]["corregido"]] == [por["309"]["que"], "349:4T"]
    assert del_año()["estado"] == "bien"
    assert not [x for x in resumen.ver(b, hoy)["pendiente"] if "salen distintas" in x["texto"]]


def test_349_de_lo_presentado_antes_de_guardar_que_decia(tmp_path):
    """De lo que se marcó con una versión que no lo guardaba no se sabe qué decía su 349: solo que no llevaba lo que ha llegado después. De otro programa, nada."""
    from facturas import rectificar
    from facturas.cuentas import presentar

    b, _ = _con_todo(tmp_path)
    _compra(b, "c1", "2026-11-01", 1000, "FT 2026/7", "Fatura FT 2026/7 Total 1.000,00")
    presentar(b, 2026, 4)
    c = b.cierres
    for x in c[2026].values():
        del x["349"]
    b.cierres = c
    assert not _faltan(b, 2027, 1)
    _compra(b, "c2", "2026-12-10", 500, "FT 2026/90", "Fatura FT 2026/90 Total 500,00")
    aviso, = _faltan(b, 2027, 1)
    assert "en el del 4.º trimestre de 2026, ya presentado, no iba " in aviso and "FT 2026/90 (500,00 €)" in aviso and "2026/7" not in aviso
    rectificar.presentada(b, 2026, 4, "349:4T", igual=True)
    assert not _faltan(b, 2027, 1) and not rectificar.del_349(b, 2026, 4, preparar(b, 2026, 4))
    rectificar.deshacer(b, 2026, 4, "349:4T")
    assert _faltan(b, 2027, 1) == [aviso] and "349" not in b.cierres[2026][4]
    c = b.cierres
    for x in c[2026].values():
        x["externo"] = True
    b.cierres = c
    assert not _faltan(b, 2027, 1)


def test_349_el_nif_corregido_en_uno_mensual(tmp_path):
    from facturas.cuentas import antes_de_quitar_aparte, presentar, presentar_aparte

    b, e = _con_todo(tmp_path)
    _vende(e, date(2026, 4, 10), 60000), _vende(e, date(2026, 6, 10), 500)
    _compra(b, "c1", "2026-04-11", 1000, "FT 2026/7", "Fatura FT 2026/7 Total 1.000,00")
    presentar_aparte(b, 2026, ["349 04"])
    assert b.otros_presentados[2026]["349 04"]["349"]["periodo"] == "04" and not antes_de_quitar_aparte(b, 2026, ["349 04"])
    _cambia(b, "c1", nif_emisor="PT999999990")
    texto, = antes_de_quitar_aparte(b, 2026, ["349 04"])["textos"]  # de lo que decía sale lo que rectifica el siguiente: al volver a marcarlo se perdía
    assert texto.startswith("Con lo que hay ahora no sale como se presentó el 349 de abril. ") and texto.endswith("déjala: lo rectifica el siguiente 349.")
    dos = [("PT123456789", "I", "2026", "04", 0, 1000), ("PT999999990", "I", "2026", "04", 1000, 0)]

    def hay():
        _, hechos = ficheros(b, 2026, 2)
        return {f.name[5:7]: sorted(_rectificaciones(_registros(hechos, f.name))[1]) for f in hechos if f.suffix == ".349"}
    assert hay() == {"04": [], "05": dos, "06": []}  # mayo no tenía operaciones: su declaración es solo la rectificación
    presentar(b, 2026, 2)
    assert hay() == {"04": [], "05": dos, "06": []}
    assert not [x for x in _dichos(b, 2026, 3)[1]]


def test_349_fichero_con_el_diseño_de_registro():
    m = modelo_349(1, *operaciones())
    filas = fichero_349(2026, 1, QUIEN, m).decode("latin-1")
    filas = [filas[i : i + 500] for i in range(0, len(filas), 500)]
    assert len(filas) == 5 and all(len(f) == 500 for f in filas)
    c = filas[0]
    # posiciones del diseño (contadas desde 1): tipo, modelo, ejercicio, NIF, nombre, teléfono, contacto, número, periodo, operadores, importe
    assert (
        c[0],
        c[1:4],
        c[4:8],
        c[8:17],
        c[17:57].strip(),
        c[58:67],
        c[67:107].strip(),
    ) == (
        "1",
        "349",
        "2026",
        "00000001R",
        "BAR DE EJEMPLO",
        "600000000",
        "PERSONA INVENTADA",
    )
    assert (
        c[107:120],
        c[120:122],
        c[122:135],
        c[135:137],
        c[137:146],
        c[146:161],
        c[161:185],
        c[185],
    ) == (
        "3492026100001",
        "  ",
        "0" * 13,
        "1T",
        "000000004",
        "000000000061000",
        "0" * 24,
        " ",
    )
    e = next(f for f in filas[1:] if f[132] == "E")
    assert (
        e[0:8],
        e[8:17],
        e[17:75].strip(),
        e[75:77],
        e[77:92],
        e[92:132].strip(),
        e[133:146],
        e[146:].strip(),
    ) == (
        "23492026",
        "00000001R",
        "",
        "FR",
        "11123456782    ",
        "SOCIETE INVENTEE SARL",
        "0000000032000",
        "",
    )


def test_349_en_el_trimestre(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    e.emitir(
        {
            "tipo": "F1",
            "cliente": {
                "nombre": "Société Inventée SARL",
                "nif": "FR11123456782",
                "pais": "FR",
                "direccion": "1 rue Fausse, Paris",
            },
            "lineas": [{"concepto": "Aceite", "precio": 300, "tipo": 0, "causa": "E5"}],
        },
        date(2026, 2, 10),
    )
    v = ver(b, 2026, 1)
    m = next(x for x in v["modelos"] if x["nombre"] == "349")
    assert [(c["casilla"], c["importe"]) for c in m["casillas"]] == [
        ("E FR11123456782", 300),
        ("total", 300),
    ]
    textos = [a["texto"] for a in v["avisos"]]
    assert any(t.startswith("Modelo 349") for t in textos) and any(
        "teléfono" in t for t in textos
    )
    _, hechos = ficheros(b, 2026, 1)
    assert not any(f.suffix == ".349" for f in hechos)  # falta el teléfono: sin fichero
    # que haya un 349 no impide nada (decía «Impide presentar el trimestre» a cada negocio con algo de la UE); que le falte algo, sí, mientras no esté presentado
    grave = lambda: {a["texto"][:12]: a["gravedad"] for a in ver(b, 2026, 1)["avisos"] if "349" in a["texto"][:12]}  # noqa: E731
    assert grave() == {"Modelo 349: ": "ojo", "349: Falta u": "antes", "349: Falta l": "antes"}
    b.cierres = {2026: {1: {"303": {}, "130": {}, "facturas": []}}}
    assert set(grave().values()) == {"ojo"}
    b.cierres = {}
    guardar_terceros(
        b,
        b.terceros["version"],
        {},
        {"telefono": "600000000", "contacto": "Persona Inventada"},
    )
    _, hechos = ficheros(b, 2026, 1)
    f = next(f for f in hechos if f.suffix == ".349")
    assert f.name == "2026_1T.349" and len(f.read_bytes()) == 1000
    assert not any(x["nombre"] == "349" for x in ver(b, 2026, 2)["modelos"])
    # vuelve a faltar algo: el fichero de antes no se queda en la carpeta, y se dice
    guardar_terceros(b, b.terceros["version"], {}, {"telefono": "", "contacto": "Persona Inventada"})
    p, hechos = ficheros(b, 2026, 1)
    assert not f.exists() and not any(x.suffix == ".349" for x in hechos)
    assert any("Se ha quitado de la carpeta 2026_1T.349" in x for x in p["problemas_aeat"])


@pytest.mark.parametrize(
    "nif,sale",
    [
        ("FR11123456782", ("FR", "11123456782")),
        ("GR123456789", ("EL", "123456789")),
        ("ES12345678Z", None),
        ("B00000018", None),
        ("", None),
    ],
)
def test_nif_ue(nif, sale):
    from facturas.intracomunitarias import nif_ue

    assert nif_ue(nif) == sale


def _entrega(mes, base):
    t = (mes - 1) // 3 + 1
    return venta(t, base, 0, causa="E5", nif="FR11123456782", pais="FR", nombre="Société Inventée SARL", fecha=f"2026-{mes:02d}-10")


def test_349_mensual_segun_el_articulo_81():
    """Art. 81.2 del Reglamento del IVA: trimestral si ni el trimestre ni los cuatro anteriores pasan de 50.000 €; si pasan los anteriores,
    mensual; si se pasa dentro del trimestre, la del mes o los meses transcurridos (con la X si son los dos primeros)."""
    from facturas.intracomunitarias import periodos

    poco = [_entrega(4, 10000), _entrega(5, 10000), _entrega(6, 10000)]
    assert periodos(2, poco, []) == [("2T", (4, 5, 6), "")]
    assert periodos(2, poco, [], [0, 0, 60000, 0]) == [("04", (4,), ""), ("05", (5,), ""), ("06", (6,), "")]
    assert periodos(2, [_entrega(4, 60000), _entrega(6, 1)], []) == [("04", (4,), ""), ("05", (5,), ""), ("06", (6,), "")]
    assert periodos(2, [_entrega(4, 30000), _entrega(5, 30000), _entrega(6, 1)], []) == [("05", (4, 5), "X"), ("06", (6,), "")]
    assert periodos(2, [_entrega(4, 20000), _entrega(5, 20000), _entrega(6, 20000)], []) == [("2T", (4, 5, 6), "")]
    m = modelo_349(2, [_entrega(4, 30000), _entrega(5, 30000), _entrega(6, 1)], [], (4, 5))
    assert m["total"] == 60000
    filas = fichero_349(2026, 2, QUIEN, m, "05", "X").decode("latin-1")
    c = filas[:500]
    assert c[107:120] == "3492026050001" and c[135:137] == "05" and c[185] == "X"  # número, periodo y marca (posiciones 108, 136 y 186)
    assert fichero_349(2026, 2, QUIEN, m).decode("latin-1")[135:137] == "2T" and fichero_349(2026, 2, QUIEN, m).decode("latin-1")[185] == " "


def test_349_mensual_en_el_trimestre(tmp_path):
    """Una entrega de 60.000 € en abril: el 349 de abril, mayo y junio, cada uno con su fichero (los meses sin operaciones, sin
    declaración); en el 3.er trimestre, mensual también (el 2.º pasó de 50.000)."""
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    cliente = {"nombre": "Société Inventée SARL", "nif": "FR11123456782", "pais": "FR", "direccion": "1 rue Fausse, Paris"}
    for dia, precio in ((date(2026, 4, 10), 60000), (date(2026, 6, 10), 500), (date(2026, 8, 10), 700)):
        e.emitir({"tipo": "F1", "cliente": cliente, "lineas": [{"concepto": "Aceite", "precio": precio, "tipo": 0, "causa": "E5"}]}, dia)
    guardar_terceros(b, b.terceros["version"], {}, {"telefono": "600000000", "contacto": "Persona Inventada"})
    from facturas.cuentas import preparar

    p = preparar(b, 2026, 2)
    assert [(per, m["total"]) for per, _, _, m in p["d349"]] == [("04", 60000), ("06", 500)]
    assert any("Modelo 349 mensual" in x and "el de abril: 60.000,00 €" in x for _, x in p["avisos"])
    _, hechos = ficheros(b, 2026, 2)
    assert sorted(f.name for f in hechos if f.suffix == ".349") == ["2026_04.349", "2026_06.349"]
    assert [per for per, *_ in preparar(b, 2026, 3)["d349"]] == ["08"]


def test_349_lo_que_ya_se_dijo_en_una_carpeta_de_antes(tmp_path):
    """Las versiones de antes avisaban una vez de lo que no iba en un 349 presentado y lo apuntaban en el siguiente («omitidas»): al abrir esas carpetas no se vuelve a decir."""
    from facturas.cuentas import presentar

    b, _ = _con_todo(tmp_path)
    presentar(b, 2026, 1)
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"version": h["version"] + 1, "ingresos": h["ingresos"] | {"1": [{"fecha": "2026-02-14", "numero": "V-9", "hasta": "", "nif": "FR11123456782",
                                                                                              "nombre": "Société Inventée SARL", "base": "70", "tipo": "0", "cuota": "", "retencion": "", "causa": "E5"}]}})
    presentar(b, 2026, 2)
    assert len(_faltan(b, 2026, 3)) == 1
    c = b.cierres
    c[2026][2]["349"] = [f | {"omitidas": [[2026, "1T", "V-9"]]} for f in c[2026][2]["349"]] or [
        {"año": 2026, "periodo": "2T", "meses": [4, 5, 6], "operadores": {}, "rectificado": [], "omitidas": [[2026, "1T", "V-9"]]}]
    b.cierres = c
    assert not _faltan(b, 2026, 3)
