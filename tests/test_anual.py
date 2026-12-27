import openpyxl

from facturas.anual import avisos_390, modelo_347, modelo_390
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, ficheros_anual
from facturas.ejemplo import crear as ejemplo

from test_trimestre import factura, gastos, venta


def test_390_cada_cosa_en_su_casilla():
    g = gastos(
        factura("normal", "2026-01-05", [(10, 100), (21, 200)]),
        factura("abono", "2026-04-06", [(10, -20)]),
        factura("ue", "2026-07-07", [(0, 50)], nif="IE1234567FA"),
        factura("horno", "2026-10-08", [(21, 4000)], nif="B00000026"),
        factura("coche", "2026-01-09", [(21, 100)], nif="B00000034"),
        factura("exenta", "2026-01-10", [(0, 80)]),
        tratos={
            ("B00000026", ""): {"concepto": "INV", "iva": 100, "gasto": 100},
            ("B00000034", ""): {"concepto": "G13", "iva": 50, "gasto": 0},
        },
    )
    ingresos = [venta(t, 5000) for t in (1, 2, 3, 4)] + [
        venta(2, 300, 21),
        venta(3, 40, 0),
        venta(4, -10),
    ]
    m = modelo_390(2026, ingresos, g)
    assert {
        k: m[k]
        for k in ("03", "04", "05", "06", "29", "30", "551", "552", "105", "99", "108")
    } == {
        "03": 20000,
        "04": 2000,
        "05": 300,
        "06": 63,
        "29": -10,
        "30": -1,
        "551": 50,
        "552": 10.5,
        "105": 40,
        "99": 20290,
        "108": 20330,
    }
    assert m["34"] == m["47"] == round(2000 + 63 - 1 + 10.5, 2)
    # deducible: corrientes al 10 y al 21 (el coche, a medias), el horno como inversión, el servicio de la UE y el abono
    assert {
        k: m[k]
        for k in (
            "603",
            "604",
            "605",
            "606",
            "613",
            "614",
            "637",
            "638",
            "639",
            "62",
            "230",
            "232",
        )
    } == {
        "603": 100,
        "604": 10,
        "605": 300,
        "606": 52.5,
        "613": 4000,
        "614": 840,
        "637": 50,
        "638": 10.5,
        "639": -20,
        "62": -2,
        "230": 80,
        "232": 50,
    }
    assert m["64"] == round(10 + 52.5 + 840 + 10.5 - 2, 2)
    # el año cuadra con la suma de sus cuatro 303
    assert m["86"] == m["65"] == round(m["95"] - m["97"] - m["662"], 2)
    assert any("servicios" in a for a in avisos_390(m, g))
    assert not any(
        "servicios" in a
        for a in avisos_390(
            modelo_390(2026, ingresos, g, ue_bienes={"IE1234567FA"}), g, {"IE1234567FA"}
        )
    )


def test_390_lo_de_antes_se_compensa():
    m = modelo_390(2026, [venta(1, 1000)], [], pendiente=30)
    assert (m["84"], m["85"], m["86"], m["95"]) == (100, 30, 70, 70)


def test_390_lo_que_queda_a_compensar_va_en_su_casilla():
    """Apartado 9 de las instrucciones del 390: la 97 es solo lo que dio a compensar el último 303 (la 98, si se pidió la devolución); lo
    de trimestres anteriores del año que sigue sin aplicar va en la 662, y lo que venía de otros años y no se ha gastado, en ninguna. Así
    86 = 95 − 97 − 98 − 662 siempre, y no salta el aviso de que el año no cuadra con sus cuatro 303."""
    def año(resultados, pendiente=0, **k):
        # cada trimestre vende 1.000 € al 10 % y compra lo justo para que el 303 dé ese resultado
        ingresos = [venta(t, 1000) for t in (1, 2, 3, 4)]
        g = gastos(*[factura(f"c{t}", f"2026-{3 * t - 2:02d}-05", [(10, round((100 - r) * 10, 2))]) for t, r in enumerate(resultados, 1)])
        m = modelo_390(2026, ingresos, g, pendiente=pendiente, **k)
        assert m["86"] == round(m["95"] - m["97"] - m["98"] - m["662"], 2) and not avisos_390(m, g)
        return {c: m[c] for c in ("84", "85", "86", "95", "97", "98", "662")}

    # 5.000 € de años anteriores y cuatro trimestres negativos: nada de lo de antes se gasta ni va en el 390
    assert año((-20, -20, -20, -20), 5000) == {"84": -80, "85": 0, "86": -80, "95": 0, "97": 20, "98": 0, "662": 60}
    # lo de antes se gasta primero (85); lo negativo del 3T sigue sin aplicar al acabar el año (662), aunque el último 303 salga a cero
    assert año((30, 20, -10, 5), 100) == {"84": 45, "85": 55, "86": -10, "95": 0, "97": 0, "98": 0, "662": 10}
    assert año((30, -10, 5, -2)) == {"84": 23, "85": 0, "86": 23, "95": 30, "97": 2, "98": 0, "662": 5}
    # la devolución es de todo el saldo (el formulario del 303 no admite pedirla y dejar algo a compensar): también lo que quedaba del
    # 2T (98 y no 662) y lo que venía de otros años, que así queda aplicado (85)
    assert año((30, -10, 5, -2), devolver=True) == {"84": 23, "85": 0, "86": 23, "95": 30, "97": 0, "98": 7, "662": 0}
    assert año((-20, -20, -20, -20), 5000, devolver=True) == {"84": -80, "85": 5000, "86": -5080, "95": 0, "97": 0, "98": 5080, "662": 0}
    assert año((30, 20, -10, 5), 100, devolver=True) == {"84": 45, "85": 100, "86": -55, "95": 0, "97": 0, "98": 55, "662": 0}


def test_390_con_lo_que_dijeron_los_303_presentados():
    """Quien presentó el 4.º trimestre sin restar lo que tenía a compensar pagó ese trimestre: el 390 suma los 303 que Hacienda tiene, no los que saldrían ahora, y avisa de que
    el año no cuadra. Lo que venía del año anterior es lo que dijo el primero, aunque no esté escrito."""
    g = gastos(factura("c", "2026-07-05", [(10, 1200)]))
    ventas = [venta(1, 1000), venta(2, 500), venta(3, 1000), venta(4, 300)]
    dijeron = {1: {"71": 0, "78": 100, "87": 200, "110": 300}, 2: {"71": 0, "78": 50, "87": 150, "110": 200}, 3: {"71": -20, "78": 0, "87": 150, "110": 150}}
    casillas = ("84", "85", "86", "95", "97", "662")
    m = modelo_390(2026, ventas, g, presentados=dijeron)  # el 4.º, por presentar: resta lo que quedaba
    assert {c: m[c] for c in casillas} == {"84": 160, "85": 180, "86": -20, "95": 0, "97": 0, "662": 20} and not avisos_390(m, g)
    m = modelo_390(2026, ventas, g, presentados=dijeron | {4: {"71": 30, "78": 0, "87": 0, "110": 0}})
    assert {c: m[c] for c in casillas} == {"84": 160, "85": 150, "86": 10, "95": 30, "97": 0, "662": 0}
    assert [x for x in avisos_390(m, g) if "no se restó lo que quedaba a compensar" in x]
    # sin justificante de uno (se guarda vacío), lo que sale aquí
    assert modelo_390(2026, ventas, g, pendiente=300, presentados={1: {}})["85"] == 180


def test_347_solo_quien_pasa_del_limite():
    g = gastos(
        *[
            factura(f"m{t}", f"2026-{3 * t - 2:02d}-03", [(10, 700)])
            for t in (1, 2, 3, 4)
        ],  # 3.080 € con IVA: entra
        factura("poco", "2026-02-01", [(21, 2400)], nif="B00000026"),  # 2.904 €: no
        factura(
            "abogado", "2026-02-01", [(21, 4000)], nif="B00000034", retencion=-600
        ),  # con retención: va al 190
        factura("ue", "2026-02-01", [(0, 9000)], nif="IE1234567FA"),  # va al 349
        factura("yo", "2026-02-01", [(21, 9000)], nif="00000001R"),
    )  # el propio negocio
    ingresos = [
        venta(1, 5000, nif="B00000042", nombre="Máquinas SA"),
        venta(2, 900000),
        venta(3, 9000, nif="00000000X"),
    ]
    lista = modelo_347(ingresos, g, propio="00000001R")
    assert [(d["nif"], d["clave"], d["trimestres"], d["total"]) for d in lista] == [
        ("B00000018", "A", [770, 770, 770, 770], 3080),
        ("B00000042", "B", [5500, 0, 0, 0], 5500),
    ]


def test_347_alquiler_del_local_sin_retencion():
    """Art. 34.1.d del RD 1065/2007: el alquiler del local va aparte de lo demás con el mismo NIF, pero el límite se mira con todo junto;
    en el fichero, una X en la posición 100 (Orden EHA/3012/2008, registro de declarado). A mano: 2.000 de alquiler (2.420 con IVA) y 600
    de otra cosa (726): 3.146 juntos, pasa; cada parte por sí sola no."""
    from facturas.anual import avisos_347, fichero_347

    casero = "B00000026"
    g = gastos(factura("alquiler", "2026-01-05", [(21, 2000)], nif=casero), factura("toldo", "2026-05-05", [(21, 600)], nif=casero),
               tratos={(casero, ""): {"concepto": "G12", "iva": 100, "gasto": 100}})
    for x in g:  # el toldo, otro tipo de gasto del mismo proveedor
        if x["numero"] == "N-toldo":
            x["concepto"] = "G13"
    sin_marcar = modelo_347([], g)
    assert [(d["total"], d["local"], d["alquiler"]) for d in sin_marcar] == [(3146, False, True)]
    assert any("Alquileres sin retención" in x for x in avisos_347(sin_marcar, [], g))
    assert not any("Alquileres sin retención" in x for x in avisos_347(sin_marcar, [], g, decididos={casero}))
    lista = modelo_347([], g, locales={casero})
    assert [(d["nif"], d["local"], d["trimestres"], d["total"]) for d in lista] == [(casero, False, [0, 726, 0, 0], 726),
                                                                                    (casero, True, [2420, 0, 0, 0], 2420)]
    assert not any("Alquileres sin retención" in x for x in avisos_347(lista, [], g))
    assert modelo_347([], [x for x in g if x["numero"] == "N-alquiler"], locales={casero}) == []  # solo 2.420: no llega
    t = fichero_347(2026, {"nif": "00000001R", "nombre": "Bar", "telefono": "600000000", "contacto": "Ana"},
                    [d | {"provincia": "17"} for d in lista]).decode("latin-1")
    r = [t[i:i + 500] for i in range(0, len(t), 500)]
    assert [x[98:100] for x in r[1:]] == ["  ", " X"] and r[0][135:144] == "000000002"


QUIEN = {"nif": "00000001R", "nombre": "Bar", "telefono": "600000000", "contacto": "Ana"}


def _registros(lista):
    from facturas.anual import fichero_347

    t = fichero_347(2026, QUIEN, [d | {"provincia": "17"} for d in lista]).decode("latin-1")
    return [t[i:i + 500] for i in range(0, len(t), 500)]


def test_347_lineas_aparte_y_gente_de_fuera():
    """Arts. 33 y 34 del RD 1065/2007. La inversión del sujeto pasivo la marca quien compra, en su línea y sin ese IVA (34.1.k y 34.2.b); de
    quien no tiene NIF de aquí, su país (99 y las dos letras) y, si es una empresa de la UE, su número de IVA. Fuera, lo del 349 y lo que
    se exporta (33.2.g). Antes no salía nada de esto: ni la obra con inversión del sujeto pasivo iba sin su IVA ni los de fuera iban."""
    obra = "B00000026"
    g = gastos(factura("obra", "2026-02-01", [(0, 5000)], nif=obra), factura("grua", "2026-05-01", [(21, 1000)], nif=obra, emisor="Obras SL"),
               factura("nube", "2026-03-01", [(0, 4000)], nif="US987654321"), factura("ue", "2026-02-01", [(0, 9000)], nif="IE1234567FA"),
               factura("hotel", "2026-06-01", [(10, 4000)], nif="FR11123456782"),
               tratos={(obra, "NOBRA"): {"concepto": "G06", "iva": 100, "gasto": 100, "isp": "21"}, ("US987654321", ""): {"concepto": "G22", "iva": 100, "gasto": 100, "pais": "US"}})
    ventas = [venta(1, 4000, 0, nif="B00000042", nombre="Promotora SL", causa="S2"), venta(2, 5000, 0, nif="CHE123456", nombre="Uhren AG", causa="N2", pais="CH"),
              venta(2, 9000, 0, nif="99-1", nombre="Import Inc", causa="E2", pais="US"), venta(3, 9000, 0, nif="FR11123456782", nombre="Meubles", causa="E5", pais="FR"),
              venta(4, 4000, 10, nif="DE999999999", nombre="Reisen GmbH", pais="DE"), venta(4, 5000, 0, nif="B00000059", nombre="Seguro SA", causa="N1", que_es="I07")]
    lista = modelo_347(ventas, g, propio="00000001R")
    assert [(d["quien"], d["clave"], d["isp"], d["pais"], d["operador"], d["total"], d["trimestres"]) for d in lista] == [
        (obra, "A", False, "", "", 1210, [0, 1210, 0, 0]), (obra, "A", True, "", "", 5000, [5000, 0, 0, 0]),
        ("FR11123456782", "A", False, "FR", "FR11123456782", 4400, [0, 4400, 0, 0]), ("US987654321", "A", True, "US", "", 4000, [4000, 0, 0, 0]),
        ("CHE123456", "B", False, "CH", "", 5000, [0, 5000, 0, 0]), ("DE999999999", "B", False, "DE", "DE999999999", 4400, [0, 0, 0, 4400]),
        ("B00000042", "B", False, "", "", 4000, [4000, 0, 0, 0])]
    r = _registros(lista)[1:]
    assert [(x[17:26].strip(), x[76:80], x[81], x[263:280].strip(), x[280:283]) for x in r] == [
        (obra, "17  ", "A", "", "   "), (obra, "17  ", "A", "", " X "), ("", "99FR", "A", "FR11123456782", "   "), ("", "99US", "A", "", " X "),
        ("", "99CH", "B", "", "   "), ("", "99DE", "B", "DE999999999", "   "), ("B00000042", "17  ", "B", "", "   ")]
    # en módulos y recargo de equivalencia, solo aquello de lo que se emite factura (art. 32.b)
    assert {d["clave"] for d in modelo_347(ventas, g, sin_compras=True)} == {"B"}


def test_347_en_efectivo_y_sin_saber_el_pais(tmp_path):
    """Lo cobrado en metálico de una misma persona, si pasa de 6.000 € (art. 34.1.h), en las posiciones 101 a 115, con su año."""
    from datetime import date

    from facturas import cobros
    from facturas.anual import dicho_347, errores_347
    from facturas.emitir import Emision

    ventas = [venta(1, 9000, 10, nif="B00000042", nombre="Bodas SL")]
    lista = modelo_347(ventas, [], efectivo={"B00000042": 6500.5, "B00000059": 9000})
    r = _registros(lista)[1]
    assert (r[100:115], r[131:135], dicho_347(lista[0])) == ("000000000650050", "2026", "en efectivo, 6.500,50 €")
    assert _registros(modelo_347(ventas, [], efectivo={"B00000042": 6000}))[1][100:135] == "0" * 15 + " " + "0" * 19
    # lo que se marca como cobrado en efectivo en «Emitidas»
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1"}
    cliente = {"nombre": "Bodas SL", "nif": "B00000042", "direccion": "Calle Ficticia, 2"}
    for _ in range(2):
        n = e.emitir({"tipo": "F1", "cliente": cliente, "lineas": [{"concepto": "Banquete", "precio": 3000, "tipo": 10}]}, date(2026, 12, 1))["numserie"]
        cobros.apuntar(b, n, "2026-12-02", medio="efectivo", hoy=date(2026, 12, 3))
    assert cobros.en_efectivo(b, 2026) == {"B00000042": 6600} and cobros.en_efectivo(b, 2025) == {}
    assert anual(b, 2026)["347"][0]["metalico"] == 6600
    # con la mención en la factura y sin NIF de aquí ni país, no se puede hacer: hay que decirlo
    g = gastos(factura("nube", "2026-03-01", [(0, 4000)], nif="", emisor="Cloud Inc"), tratos={("@CLOUDINC", ""): {"concepto": "G22", "iva": 100, "gasto": 100, "isp": "21"}})
    sin = modelo_347([], g)
    assert [(d["quien"], d["pais"], d["isp"], d["total"]) for d in sin] == [("Cloud Inc", "", True, 4000)]
    assert any("Falta el país de: Cloud Inc" in x for x in errores_347(QUIEN, sin))


def test_el_año_de_una_carpeta(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    a = anual(b, 2026)
    assert a["390"]["86"] == round(a["390"]["95"] - a["390"]["97"] - a["390"]["662"], 2)
    assert any("sin marcar como presentados" in x for x in a["avisos"])
    _, f = ficheros_anual(b, 2026)
    assert openpyxl.load_workbook(f).sheetnames == ["390", "347", "190 y 180", "Amortizaciones", "De dónde sale"]


def test_390_mercancia_de_la_ue_va_a_bienes():
    g = gastos(factura("ue", "2026-07-07", [(0, 50)], nif="IE1234567FA"), tratos={("IE1234567FA", ""): {"concepto": "G01", "iva": 100, "gasto": 100}})
    m = modelo_390(2026, [], g)
    assert (m["25"], m["26"], m["629"], m["630"], m.get("551", 0)) == (50, 10.5, 50, 10.5, 0)
    assert not avisos_390(m, g)


def test_390_ventas_sin_iva_segun_su_causa():
    v = venta
    ingresos = [v(1, 1000), v(1, 80, 0, causa="E2"), v(2, 20, 0, causa="E3"), v(2, 300, 0, causa="E5", nif="FR11123456782", pais="FR"),
                v(3, 50, 0, causa="N2", nif="DE123456789", pais="DE"), v(3, 70, 0, causa="N2", nif="US1", pais="US"),
                v(4, 15, 0, causa="E1"), v(4, 5, 0, causa="E6"), v(4, 25, 0, causa="N1")]
    m = modelo_390(2026, ingresos, [])
    assert {k: m.get(k) for k in ("99", "103", "104", "105", "110", "700", "108")} == {
        "99": 1000, "103": 350, "104": 100, "105": 20, "110": 70, "700": None, "108": 1540}
    assert not any("sin IVA" in a for a in avisos_390(m, []))


def test_390_un_tipo_sin_casilla_no_tumba_el_año():
    """Una factura aprobada con IGIC al 7 % (o un tipo mal leído) no tiene casilla en el 390: antes era un error y «Año», «Inicio» y el
    cierre dejaban de abrirse. Ahora queda fuera de las casillas por tipo y lo dice un aviso con la factura."""
    g = gastos(factura("normal", "2026-01-05", [(21, 200)]), factura("canarias", "2026-02-11", [(7, 1000)]))
    m = modelo_390(2026, [venta(1, 5000)], g)
    assert m.sin_casilla == [(7, "canarias.pdf")] and m["605"] == 200 and m["606"] == 42
    aviso, = [x for x in avisos_390(m, g) if "no tiene casilla en el 390" in x]
    assert "canarias.pdf (7 %)" in aviso
    assert not [x for x in avisos_390(modelo_390(2026, [venta(1, 5000)], g[:1]), g[:1]) if "no tiene casilla" in x]


def test_390_lo_exento_escrito_al_0_no_es_regimen_ordinario():
    """Una venta escrita a mano al 0 % (así se apuntan las exentas con prorrata) va al volumen de operaciones exentas (105), no a la
    casilla 700 («régimen ordinario al 0 %», que fue de los alimentos básicos hasta 2024) ni al total de bases (33)."""
    m = modelo_390(2026, [venta(1, 30000, 21), venta(2, 20000, 0)], [])
    assert m.get("700", 0) == 0 and m["33"] == 30000 and m["105"] == 20000 and m["99"] == 30000


def test_347_una_factura_con_retencion_queda_fuera_entera():
    """La retención va en la primera línea de la factura; las demás (otro tipo de IVA) son de la misma operación, que ya va en el 190:
    ninguna entra en el 347 (art. 33.2.i del RD 1065/2007). Antes solo se quedaba fuera la primera línea."""
    procurador = factura("proc", "2026-05-05", [(21, 1000), (0, 4000)], nif="00000006Y", retencion=150)
    g = gastos(procurador, factura("normal", "2026-05-06", [(21, 5000)], nif="B00000026"))
    assert [x["retencion"] for x in g if x["id"] == "proc"] == [150, 0]
    assert [(d["nif"], d["total"]) for d in modelo_347([], g)] == [("B00000026", 6050)]
    # emitida con retención y dos tipos: lo mismo en las ventas; otra factura al mismo cliente sin retención sí cuenta
    cliente = {"nif": "B00001008", "nombre": "Academia Ficticia SL"}
    ventas = [venta(2, 1000, 0, numero="F1", retencion=750, **cliente), venta(2, 4000, 21, numero="F1", **cliente), venta(3, 3000, 21, numero="F2", **cliente)]
    assert [(d["nif"], d["clave"], d["total"]) for d in modelo_347(ventas, [])] == [("B00001008", "B", 3630)]
