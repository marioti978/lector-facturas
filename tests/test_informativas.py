"""Los ficheros del 190 y del 180: cada dato en su posición del diseño de registro de la AEAT, lo que falta, y lo que se guarda de cada uno."""
import pytest

from facturas import informativas as inf
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, fichero_informativa, guardar_terceros, preparar, ver_anual
from facturas.ejemplo import crear as ejemplo
from facturas.retenciones import resumen_anual

from test_pantalla import BUENA, b, meter, pedir  # noqa: F401
from test_retenciones import nomina
from test_trimestre import factura, gastos

QUIEN = {"nif": "B00000018", "nombre": "Ejemplo Inventado, S.L.", "telefono": "600 111 222", "contacto": "Persona Inventada", "correo": "correo@ejemplo.es"}
EMPLEADA = {"nombre": "Primero Ñandú, Ana", "provincia": "17", "nace": "1980", "situacion": "2", "conyuge": "00000002W", "contrato": "1",
            "hijos_medias": "2009, 2024", "hijos_enteros": "2012 2016", "gastos": "1.234,56"}
LOCAL = {"inmueble": "1", "catastral": "9872023VH5797S0001WX", "via_tipo": "Avinguda", "via": "Conde de la Inventada", "numero": "12", "local_provincia": "08",
         "municipio": "L'Hospitalet de Llobregat", "cp": "08901"}


def fila(clave, nif, importe, retencion, nombre="Inventada SL", porcentaje=0):
    return {"modelo": "190" if clave != "180" else "180", "clave": clave[0] if clave != "180" else "", "subclave": clave[1:] if clave != "180" else "",
            "clase": {"A": "trabajo", "E": "trabajo", "1": "alquiler"}.get(clave[0], "profesional"), "nif": nif, "nombre": nombre, "importe": importe,
            "retencion": retencion, "porcentaje": porcentaje}


def registros(crudo):
    t = crudo.decode("latin-1")
    assert len(t) % 500 == 0 and "\n" not in t
    return [lambda desde, hasta, r=t[i:i + 500]: r[desde - 1:hasta] for i in range(0, len(t), 500)]


def test_el_190_posicion_a_posicion():
    """Las posiciones son las del diseño de registro (Orden HAC/1310/2026). La AEAT imprimió uno igual en su entorno de pruebas (22-dic-2026)
    y cada dato salió en su casilla."""
    casos = [(fila("A00", "00000001R", 20000.5, 2000.25), EMPLEADA | {"it": "321,09", "it_retencion": "12,34", "discapacidad": "1", "movilidad": "1", "vivienda": "1",
                                                                      "compensatoria": "111,11", "alimentos": "222,22", "mayores": "1", "mayores75": "2",
                                                                      "mayores75_enteros": "1", "hijos33": "2", "hijos33_ayuda": "1", "mayores65": "1", "ceuta": "1"}),
             (fila("E03", "00000003A", 9000, 1710), {"nombre": "Tercero Luis", "provincia": "53"}),
             (fila("G03", "B00000026", 700, 49), {"provincia": "08", "reducciones": "50"})]
    assert [inf.faltan(f, d, 2026) for f, d in casos] == [[], [], []]
    cab, ana, luis, eva = registros(inf.fichero_190(2026, QUIEN, casos))
    assert cab(1, 17) == "11902026B00000018" and cab(18, 57).rstrip() == "EJEMPLO INVENTADO, S.L." and cab(58, 67) == "T600111222"
    assert cab(108, 122) == "1902026000001  " and cab(123, 135) == "0" * 13 and cab(136, 144) == "000000003"
    assert cab(145, 160) == " 000000002970050" and cab(161, 175) == "000000000375925" and cab(176, 225).rstrip() == "correo@ejemplo.es" and not cab(226, 500).strip()
    assert ana(1, 26) == "21902026B0000001800000001R" and not ana(27, 35).strip() and ana(36, 75).rstrip() == "PRIMERO ÑANDU ANA" and ana(76, 81) == "17A00 "
    assert ana(82, 107) == "0000001967941" + "0000000198791"  # lo de la baja va aparte
    assert ana(256, 281) == "0000000032109" + "0000000001234" and ana(108, 108) == ana(255, 255) == ana(282, 282) == " "
    assert ana(148, 170) == "0000" + "1" + "1980" + "2" + "00000002W" + "1" + "1" + "0" + "1"
    assert ana(184, 222) == "0000000123456" + "0000000011111" + "0000000022222"
    assert ana(223, 228) == "10" + "0302"  # uno de menos de tres años, a medias; otros tres, dos de ellos enteros
    assert ana(229, 240) == "02" + "00" + "01" + "00" + "00" + "00" and ana(241, 250) == "1021" + "000010"
    assert ana(251, 254) == "211" + "1"  # los tres mayores: 2009 a medias, 2012 y 2016 enteros
    assert ana(323, 407) == "0" * 85 and not ana(408, 500).strip()
    assert luis(76, 80) == "53E03" and luis(323, 335) == "0000000171000" and luis(153, 170) == "00000" + " " * 9 + "0000" and luis(184, 196) == "0" * 13
    assert eva(36, 75).rstrip() == "INVENTADA SL" and eva(78, 80) == "G03" and eva(171, 183) == "0000000005000"


def test_el_180_posicion_a_posicion():
    d = LOCAL | {"nombre": "Octavo, Rita", "provincia": "43", "calificador": "bis", "bloque": "2", "portal": "A", "escalera": "B", "planta": "3", "puerta": "4",
                 "complemento": "Centro Comercial Inventado, local 7", "localidad": "Pueblo Pequeño"}
    f = fila("180", "00000005M", 12000, 2280, porcentaje=19)
    assert inf.faltan(f, d, 2026) == []
    cab, r = registros(inf.fichero_180(2026, QUIEN, [(f, d)]))
    assert cab(1, 8) == "11802026" and cab(136, 175) == "000000001" + " 000000001200000" + "000000000228000" and not cab(176, 500).strip()
    assert r(18, 26) == "00000005M" and r(76, 113) == "43" + "1" + " " + "0000001200000" + "1900" + "0000000228000" + "0000"
    assert r(114, 134) == "1" + "9872023VH5797S0001WX" and r(135, 139) == "AVGDA" and r(140, 189).rstrip() == "CONDE DE LA INVENTADA"
    assert r(190, 215) == "NUM00012BIS2  A  B  3  4  " and r(216, 255).rstrip() == "CENTRO COMERCIAL INVENTADO, LOCAL 7" and r(256, 285).rstrip() == "PUEBLO PEQUEÑO"
    assert r(286, 315).rstrip() == "L HOSPITALET DE LLOBREGAT" and r(316, 327) == "08101" + "08" + "08901" and not r(328, 500).strip()
    _, sin = registros(inf.fichero_180(2026, QUIEN, [(f, d | {"numero": "", "inmueble": "4"})]))
    assert sin(190, 197) == "S/N00000" and sin(114, 134) == "4" + " " * 20
    _, km = registros(inf.fichero_180(2026, QUIEN, [(f, d | {"numero": "km 12", "local_provincia": "53", "municipio": "Los Llanos de Aridane", "cp": "38760"})]))
    assert km(190, 197) == "KM.00012" and km(316, 327) == "38024" + "53" + "38760"  # La Palma: provincia 53, con los códigos de Santa Cruz de Tenerife


def test_el_telefono_con_su_prefijo():
    from facturas.anual import errores_declarante, nueve_cifras

    assert [nueve_cifras(x) for x in ("600 111 222", "+34 600111222", "0034-600-111-222", "60011122", "346001112", "", None)] == ["600111222"] * 3 + ["", "346001112", "", ""]
    assert errores_declarante(QUIEN | {"telefono": "+34 600 111 222"}) == [] != errores_declarante(QUIEN | {"telefono": "+33 6 00 11 12 22"})


def test_el_registro_de_cada_año():
    """Hasta dónde llegan los ceros: la AEAT añadió casillas en 2024, 2025 y 2026."""
    f = [(fila("G01", "B00000026", 100, 15), {"provincia": "17"})]
    for año, hasta in ((2023, 387), (2024, 388), (2025, 394), (2026, 407), (2027, 407)):
        r = registros(inf.fichero_190(año, QUIEN, f))[1]
        assert r(323, 500) == "0" * (hasta - 322) + " " * (500 - hasta), año


def test_lo_que_falta_de_cada_uno():
    def faltan(clave, d, **k):
        return [dato for dato, _ in inf.faltan(fila(clave, k.pop("nif", "00000001R"), 1000, 100, **k), d, 2026)]
    assert faltan("A00", {}) == ["nombre", "provincia", "gastos", "nace", "situacion", "contrato"]
    assert faltan("A00", {}, nif="") == ["nif"]  # sin NIF no se le puede guardar nada
    assert faltan("A00", EMPLEADA) == [] and faltan("A00", EMPLEADA | {"gastos": "0"}) == []
    assert faltan("A00", EMPLEADA | {"conyuge": ""}) == ["conyuge"] == faltan("A00", EMPLEADA | {"conyuge": "00000001R"})  # el suyo no vale
    assert faltan("A00", EMPLEADA | {"situacion": "1", "hijos_medias": "", "hijos_enteros": "1995"}) == ["hijos_enteros"]  # con 31 años ya no cuenta
    assert faltan("A00", EMPLEADA | {"hijos_medias": "dos"}) == ["hijos_medias"] == faltan("A00", EMPLEADA | {"hijos_medias": "2031"})
    assert faltan("A00", EMPLEADA | {"mayores": "x", "nace": "20"}) == ["nace", "mayores"]
    assert faltan("A00", EMPLEADA | {"mayores_enteros": "1", "hijos33": "4", "hijos65": "1"}) == ["mayores_enteros", "hijos33"]
    assert faltan("A00", EMPLEADA | {"it": "1000,01", "gastos": "mil"}) == ["gastos", "it"]
    assert faltan("E01", {"nombre": "x", "provincia": "28"}) == ["gastos"] and faltan("E03", {"nombre": "x", "provincia": "28"}) == []
    assert faltan("G01", {"provincia": "28"}, nif="B00000026") == [] and faltan("G01", {"provincia": "28"}, nombre="Sol, Eva") == []
    assert faltan("G", {"nombre": "x", "provincia": "28"}, porcentaje=19) == ["clave"]
    assert faltan("180", LOCAL | {"provincia": "28"}, nif="B00000026") == []
    assert faltan("180", {"provincia": "28"}, nif="B00000026") == ["inmueble", "via_tipo", "via", "local_provincia", "cp"]
    assert faltan("180", LOCAL | {"provincia": "28", "catastral": "9872023VH5797S0001WY", "municipio": "Salt", "cp": "17190"}, nif="B00000026") == ["catastral", "municipio", "cp"]
    negativo = [frase for _, frase in inf.faltan(fila("G01", "B00000026", -100, -15), {"provincia": "28"}, 2026)]
    assert len(negativo) == 1 and "Hacienda no lo admite" in negativo[0]


def test_lo_escrito_que_no_vale_no_falta():
    """Con «90» en el año, «Avda.» en la calle o el NIF del cónyuge mal, decía «falta el año en que nació», «falta el tipo de vía» y «falta el NIF»."""
    def dice(clave, d, dato):
        return dict(inf.faltan(fila(clave, "00000001R", 1000, 100), d, 2026)).get(dato, "")
    assert dice("A00", EMPLEADA | {"nace": "90"}, "nace") == "no se entiende «90»: escribe el año en que nació con sus cuatro cifras, como «1990»"
    assert dice("A00", EMPLEADA | {"nace": "2020"}, "nace") == "el año en que nació no puede ser 2020: en 2026 tendría 6 años"
    assert dice("A00", EMPLEADA | {"nace": "2031"}, "nace") == "el año en que nació no puede ser 2031" and dice("A00", EMPLEADA | {"nace": ""}, "nace") == "falta el año en que nació"
    assert "su letra no sale" in dice("A00", EMPLEADA | {"conyuge": "00000002A"}, "conyuge") and "está el suyo" in dice("A00", EMPLEADA | {"conyuge": "00000001R"}, "conyuge")
    suyo = LOCAL | {"provincia": "28"}
    assert dice("180", suyo | {"via_tipo": "Glorietilla"}, "via_tipo").startswith("no se entiende el tipo de vía «Glorietilla»")
    assert dice("180", suyo | {"municipio": "Salt"}, "municipio") == "«Salt» no es un municipio de Barcelona: elígelo en la lista"
    assert dice("180", suyo | {"cp": "0890"}, "cp") == "«0890» no es un código postal: son cinco cifras" and "no es de Barcelona" in dice("180", suyo | {"cp": "17190"}, "cp")
    assert dice("180", suyo | {"via_tipo": ""}, "via_tipo").startswith("falta el tipo de vía") and dice("180", suyo | {"cp": ""}, "cp") == "falta el código postal del local"


def test_dos_que_se_llaman_igual_se_distinguen():
    """Dos sueldos apuntados como «Nómina»: los dos errores empezaban igual, y era fácil cruzar los datos de dos personas."""
    dos = [(fila("A00", nif, 1000, 100, nombre="Nómina"), {}) for nif in ("00000012N", "00000011B")]
    mal = inf.errores(2026, QUIEN, [*dos, (fila("G01", "00000005M", 100, 15, nombre="Sol, Eva"), {})])
    assert [x.split(":")[0] for x in mal] == ["Nómina (00000012N)", "Nómina (00000011B)", "Sol, Eva"]


def test_la_clave_sale_de_lo_que_se_retiene():
    g = gastos(factura("a", "2026-02-01", [(21, 100), (10, 50)], nif="B00000026", retencion=-22.5), factura("b", "2026-02-01", [(21, 1000)], nif="B00000034", retencion=-70),
               factura("c", "2026-02-01", [(21, 1000)], nif="B00000042", retencion=-10), factura("d", "2026-02-01", [(21, 1000)], nif="A00000018", retencion=-190),
               factura("e", "2026-05-01", [(21, 1000)], nif="B00000034", retencion=-150)) + [nomina(1, 1323, 66.15)]

    def claves(elegidas=None):
        return sorted((f["nif"], f["clave"] + f["subclave"], f["importe"], f["porcentaje"]) for f in resumen_anual(g, elegidas) if f["modelo"] == "190")
    assert claves() == [("00000002W", "A00", 1323, 0), ("A00000018", "G", 1000, 19), ("B00000026", "G01", 150, 15), ("B00000034", "G01", 1000, 15),
                        ("B00000034", "G03", 1000, 7), ("B00000042", "H04", 1000, 1)]  # el que pasó del 7 al 15 % en el año, en dos registros
    # una factura con suplidos (una tasa que paga la gestoría por su cliente): la retención es solo de sus honorarios
    g += gastos(factura("s", "2026-06-01", [(21, 200), (0, 37)], nif="B00000059", retencion=-30))
    assert ("B00000059", "G01", 237, 15) in claves()
    assert ("A00000018", "I03", 1000, 19) in claves({"A00000018": "I03"}) and ("00000002W", "E04", 1323, 0) in claves({"00000002W": "E04"})
    assert ("00000002W", "A00", 1323, 0) in claves({"00000002W": "G01"})  # un sueldo no puede ir con la clave de un profesional


def test_lo_escrito_va_por_años_y_el_siguiente_empieza_con_ello():
    de_2026 = EMPLEADA | {"it": "100"}
    g = inf.juntar({}, {"00000001r": de_2026 | {"raro": "x", "clave": "Z99", "situacion": "2 "}, "": {"nombre": "sin NIF"}}, 2026)
    assert g == {"00000001R": {"2026": de_2026}}
    assert inf.escrito(g, "00000001R", 2027) == {k: v for k, v in de_2026.items() if k not in ("gastos", "it")}  # los importes son de cada año
    assert inf.juntar(g, {"00000001R": inf.escrito(g, "00000001R", 2027)}, 2027) == g  # sin cambiar nada no se apunta nada
    g2 = inf.juntar(g, {"00000001R": inf.escrito(g, "00000001R", 2027) | {"situacion": "3", "conyuge": ""}}, 2027)
    assert inf.escrito(g2, "00000001R", 2026)["situacion"] == "2" and inf.escrito(g2, "00000001R", 2027)["situacion"] == "3"  # lo declarado en 2026 no cambia
    assert inf.escrito(g2, "00000001R", 2028)["situacion"] == "3" and inf.escrito({"X": {"2027": {"nombre": "a", "it": "3"}}}, "X", 2026) == {"nombre": "a"}
    assert inf.elegidas({"X": {"2026": {"clave": "G05"}}, "Y": {"2026": {}}}, 2027) == {"X": "G05"}


def test_en_la_carpeta(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)  # noqa: F811
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    h = b.hoja(2026)
    h["otros"] = {"1": [{"fecha": "2026-01-31", "concepto": "G04", "nombre": "Ana", "importe": "1.323,00", "nif": "00000002W", "retencion": "66,15"}]}
    b.guardar_hoja(2026, h)
    f, mal = fichero_informativa(b, 2026, "190")
    assert f is None and any(x.startswith("Ana: faltan sus apellidos") for x in mal) and any("teléfono" in x for x in mal)
    assert fichero_informativa(b, 2026, "180") == (None, ["No hay alquileres con retención este año: no hay 180 que presentar."])
    quien = {"nombre": "Ejemplo Bar", "telefono": "600000000", "contacto": "Ana", "correo": "ana@ejemplo.es"}
    guardar_terceros(b, 0, {}, quien, perceptores={"00000002W": EMPLEADA | {"conyuge": "00000003A"}}, año=2026)
    guardar_terceros(b, 1, {}, quien)  # guardar otra cosa no borra lo de cada uno
    f, mal = fichero_informativa(b, 2026, "190")
    assert not mal and f.name == "2026_190.190" and len(f.read_bytes()) == 1000 and f.read_bytes()[517:526] == b"00000002W"
    assert ver_anual(b, 2026)["perceptores"][0]["escrito"]["nombre"] == "Primero Ñandú, Ana" and ver_anual(b, 2026)["errores_190"] == []
    guardar_terceros(b, 2, {}, quien, perceptores={"00000002W": EMPLEADA | {"conyuge": ""}}, año=2026)
    nada, mal = fichero_informativa(b, 2026, "190")  # si falta algo, el de antes no se queda en la carpeta
    assert nada is None and not f.exists() and "falta el NIF de su cónyuge" in mal[0] and "2026_190.190" in mal[-1]


def local_alquilado(b):  # noqa: F811
    """Una factura del alquiler del local, con retención, y su proveedor marcado como alquiler."""
    alquiler = BUENA | {"emisor": "Inmuebles Mar SL", "nif_emisor": "B00000034", "numero_factura": "7", "iva": [{"tipo": 21, "base": 1000, "cuota": 210}],
                        "retencion": -190, "total": 1020}
    b.decidir(meter(b, "local", alquiler), "aprobada", alquiler)
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"tratos": {"B00000034": {"concepto": "G12", "iva": "100", "gasto": "100"}}, "version": h["version"] + 1})


def test_el_local_se_pide_en_el_trimestre_mientras_falte_algo(b, pedir):  # noqa: F811
    """El aviso del trimestre salía siempre, también con el local ya escrito; y la provincia se toma de la del 347."""
    local_alquilado(b)

    def aviso():
        return [x for _, x in preparar(b, 2026, 1)["avisos"] if x.startswith("Para el 180 del año")]
    assert len(aviso()) == 1
    v = pedir("GET", "/api/anual/2026")[1]
    (casero,), quien = v["perceptores"], {"telefono": "600000000", "contacto": "Ana", "nombre": "Ejemplo Bar"}
    assert (casero["cual"], casero["nif"], casero["importe"], casero["retencion"]) == ("180", "B00000034", 1000, 190) and v["municipios"] == {}
    assert {"inmueble", "catastral", "municipio"} <= {c["dato"] for c in v["campos"] if "180" in c["para"]} and "Calle" in v["vias"]
    ok = pedir("POST", "/api/anual/terceros", {"año": 2026, "version": 0, "provincias": {"B00000034": "17"}, "declarante": quien,
                                               "perceptores": {"B00000034": LOCAL | {"municipio": "Salt"}}})[1]
    assert ok["perceptores"][0]["escrito"]["provincia"] == "17" and [k for k, _ in ok["perceptores"][0]["faltan"]] == ["municipio"]
    assert "L'Hospitalet de Llobregat" in ok["municipios"]["08"] and ok["errores_180"] == ["Inmuebles Mar SL: «Salt» no es un municipio de Barcelona: elígelo en la lista."]
    assert pedir("POST", "/api/anual/fichero180", {"año": 2026})[0] == 409 and len(aviso()) == 1
    ok = pedir("POST", "/api/anual/terceros", {"año": 2026, "version": 1, "provincias": {}, "declarante": quien, "perceptores": {"B00000034": LOCAL}})[1]
    assert ok["errores_180"] == [] and aviso() == []
    codigo, r = pedir("POST", "/api/anual/fichero180", {"año": 2026})
    assert codigo == 200 and r["ficheros"] == ["2026_180.180"] and (b.carpeta / "trimestres" / "2026_180.180").read_bytes()[575:577] == b"17"
    for malo in ([], {"B00000034": "x"}):
        assert pedir("POST", "/api/anual/terceros", {"año": 2026, "version": 2, "provincias": {}, "declarante": {}, "perceptores": malo})[0] == 400


def test_varios_locales_del_mismo_dueño(b, pedir):  # noqa: F811
    """En el 180 va un registro por local, con su parte de lo pagado, y el dueño cuenta tantas veces como locales (preguntas frecuentes del 180 de la
    AEAT). Antes salía uno solo, con todo."""
    local_alquilado(b)
    quien, OTRO = {"telefono": "600000000", "contacto": "Ana", "nombre": "Ejemplo Bar"}, {"inmueble": "4", "via_tipo": "Calle", "via": "Otra Inventada", "numero": "3",
                                                                                          "local_provincia": "17", "municipio": "Salt", "cp": "17190"}
    version = iter(range(9))

    def poner(d):
        return pedir("POST", "/api/anual/terceros", {"año": 2026, "version": next(version), "provincias": {"B00000034": "17"}, "declarante": quien, "perceptores": {"B00000034": d}})[1]

    def aviso():
        return [x for _, x in preparar(b, 2026, 1)["avisos"] if x.startswith("Para el 180 del año")]
    v = poner(LOCAL | {"locales": "2"})
    assert [(x["local"], x["importe"], x["retencion"]) for x in v["perceptores"]] == [(1, 1000, 190), (2, 0, 0)] and aviso()
    assert [k for k, _ in v["perceptores"][1]["faltan"]] == ["2.pagado", "2.inmueble", "2.via_tipo", "2.via", "2.local_provincia", "2.cp"] and not v["perceptores"][0]["faltan"]
    assert len(v["errores_180"]) == 1 and v["errores_180"][0].startswith("Inmuebles Mar SL (local 2): falta lo pagado")
    dos = LOCAL | {"locales": "2"} | {f"2.{k}": x for k, x in OTRO.items()}
    assert not poner(dos)["perceptores"][0]["faltan"] and not aviso()  # lo pagado por cada uno no se pide en el trimestre
    assert [k for k, _ in poner(dos | {"2.pagado": "1.000,01"})["perceptores"][0]["faltan"]] == ["2.pagado"]
    repetido = poner(dos | {"2.pagado": "1", "2.inmueble": "1", "2.catastral": LOCAL["catastral"].lower()})
    assert [k for k, _ in repetido["perceptores"][1]["faltan"]] == ["2.catastral"]
    v = poner(dos | {"2.pagado": "333,33"})
    assert v["errores_180"] == [] and {"Salt"} <= set(v["municipios"]["17"]) and v["municipios"]["08"]
    assert pedir("POST", "/api/anual/fichero180", {"año": 2026})[0] == 200
    cab, uno, otro = registros((b.carpeta / "trimestres" / "2026_180.180").read_bytes())
    assert cab(136, 175) == "000000002" + " 000000000100000" + "000000000019000"
    assert uno(80, 109) == "0000000066667" + "1900" + "0000000012667" and uno(114, 134) == "1" + LOCAL["catastral"]
    assert otro(18, 26) == "B00000034" and otro(76, 77) == "17" and otro(80, 109) == "0000000033333" + "1900" + "0000000006333" and otro(140, 153) == "OTRA INVENTADA"
    assert inf.escrito(b.terceros["perceptores"], "B00000034", 2027) == dos  # el año siguiente, sin lo pagado


def test_lo_ingresado_cada_trimestre_se_guarda_y_se_compara(b):  # noqa: F811
    """Al dar un trimestre por presentado se guarda también su 111 y su 115: si luego cambia algo (una factura con retención que se corrige o
    se quita), se avisa, como con el 303 y el 130. Antes no: el 190 salía distinto de lo ingresado sin que nadie lo dijera."""
    from facturas.cuentas import presentar

    local_alquilado(b)
    presentar(b, 2026, 1)
    assert b.cierres[2026][1]["115"]["05"] == 190 and b.cierres[2026][1]["111"]["30"] == 0
    assert not [x for _, x in preparar(b, 2026, 1)["avisos"] if "sale distinto" in x]
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"tratos": {"B00000034": {"concepto": "G19", "iva": "100", "gasto": "100"}}, "version": h["version"] + 1})  # no era un alquiler
    dice, = [x for g, x in preparar(b, 2026, 1)["avisos"] if g == "antes" and "Corregir lo presentado" in x]
    assert "ahora no salen igual el 111 (no se presentó; 190,00 € ahora) y el 115 (190,00 € presentado, 0,00 € ahora)." in dice


def test_justificantes_del_111_y_del_115(b):  # noqa: F811
    """Los de los trimestres que se presentaron con otro programa: el 190 del año se compara con ellos."""
    from facturas.presentados import NoSeEntiende, de_texto, marcar

    def justificante(modelo, casillas, n):
        return (f"Modelo {modelo}\nNúmero de justificante: {modelo}{n:010d}\nNIF 00000001R\nEjercicio ...  2026   Período ..... 1T\n{casillas}")
    j111 = de_texto(justificante("111", "Rendimientos dinerarios .... 01      2      02      3.546,00   03   300,00\nRendimientos dinerarios .... 07      1      08   150,00  09   22,50\n"
                                        "Suma de retenciones 28   322,50\nResultado a ingresar ( 28 - 29 ) ... 30    322,50", 1))
    assert j111["modelo"] == "111" and {k: j111["casillas"][k] for k in ("01", "02", "03", "07", "08", "09", "30")} == {
        "01": 2, "02": 3546, "03": 300, "07": 1, "08": 150, "09": 22.5, "30": 322.5}
    j115 = de_texto(justificante("115", "Número de perceptores 01   1   02   1.000,00  03   190,00\nResultado a ingresar 05   190,00", 2))
    assert j115["casillas"]["05"] == 190
    with pytest.raises(NoSeEntiende, match="casilla 30"):
        de_texto(justificante("111", "01   1   02   10,00", 3))
    local_alquilado(b)
    assert marcar(b, [j111, j115]) == [(2026, 1, ["111", "115"])]
    graves = dict((x, g) for g, x in anual(b, 2026)["graves"])
    (aviso,) = [x for x in graves if "no sale igual que los" in x]
    assert graves[aviso] == "revisa" and aviso.startswith("El 190 no sale igual que los 111 presentados (1T: 322,50 € presentado, 0,00 € aquí).")


def test_al_juntar_carpetas_van_los_años_de_las_dos(tmp_path):
    from facturas.juntar import juntar

    for nombre, año in (("una", 2026), ("otra", 2025)):
        x = Bandeja(tmp_path / nombre) if (tmp_path / nombre).mkdir() is None else None
        x.negocio = {"nombre": "Bar", "nif": "00000001R"}
        guardar_terceros(x, 0, {}, {}, perceptores={"00000002W": {"nombre": nombre}, "B00000018" if año == 2025 else "B00000026": {"provincia": "17"}}, año=año)
    juntar(tmp_path / "nueva", [tmp_path / "una", tmp_path / "otra"])
    g = Bandeja(tmp_path / "nueva").terceros["perceptores"]
    assert g == {"00000002W": {"2026": {"nombre": "una"}, "2025": {"nombre": "otra"}}, "B00000026": {"2026": {"provincia": "17"}}, "B00000018": {"2025": {"provincia": "17"}}}


def test_municipios_y_vias():
    """Las tablas del INE y de la AEAT: cada provincia con sus municipios, y los nombres como se dicen, no «Hospitalet de Llobregat, L'»."""
    d = inf.domicilios()
    assert sorted(d["municipios"]) == [f"{n:02d}" for n in range(1, 53)] and all(x for x in d["municipios"].values())
    assert not [n for x in d["municipios"].values() for n in x.values() if "," in n]
    assert inf._municipio({"local_provincia": "03", "municipio": "alicante"})[1] == inf._municipio({"local_provincia": "03", "municipio": "Alacant"})[1] == "03014"
    assert [inf._via({"via_tipo": x}) for x in ("Calle", "carrer", "Plaza", "AVDA", "Ctra", "zzz", "")] == ["CALLE", "CARRE", "PLAZA", "AVDA", "CTRA", None, None]
    # como se abrevian de verdad: «Avda» valía y «Avda.» no
    assert [inf._via({"via_tipo": x}) for x in ("C/", "CL", "Avda.", "Av.", "Pza.", "Ctra.", "Pº", "Gran Vía")] == ["CALLE", "CALLE", "AVDA", "AVDA", "PLAZA", "CTRA", "PASEO", "G.V."]
    assert not [x for x, v in inf.ABREVIADAS.items() if v not in d["vias"] or x in d["vias"] or x in d["vias"].values()]  # ninguna tapa un código que ya era otra cosa
    assert inf.catastral_buena("9872023 VH5797S 0001 WX") and not inf.catastral_buena("9872023VH5797S0002WX") and not inf.catastral_buena("")
