"""Las facturas de un año que llegan con sus cuatro trimestres ya presentados (`tardias`): su IVA se deduce en el primer trimestre sin
presentar y su gasto se queda en su año. Todo con datos inventados."""
import http.client
import json
import threading

import openpyxl
import pytest
from test_pantalla import meter

from facturas import niveles, tardias
from facturas import partidas as P
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, deshacer_presentado, ficheros, guardar, preparar, presentar, ver

NEGOCIO = {"nombre": "Bar Inventado", "nif": "00000001R"}
DATOS = {"epigrafe": "673.2"}
TRATO = {"B12345674": {"concepto": "G16", "iva": "", "gasto": "", "base": ""}}
VENTA = {"fecha": "2026-11-15", "numero": "V1", "hasta": "", "nif": "", "nombre": "", "base": "5000", "tipo": "10", "cuota": "", "retencion": ""}


def factura(numero, fecha, base=1000, tipo=21, **mas):
    cuota = round(base * tipo / 100, 2)
    return {"emisor": "Ejemplo SL", "nif_emisor": "B12345674", "numero_factura": numero, "fecha": fecha, "iva": [{"tipo": tipo, "base": base, "cuota": cuota}],
            "recargo": 0, "retencion": 0, "total": round(base + cuota - mas.get("retencion", 0), 2), **mas}


def entra(b, numero, fecha, **mas):
    d = factura(numero, fecha, **mas)
    clave = meter(b, numero, d)
    b.decidir(clave, "aprobada", d)
    return clave


def llevar(b, año, datos=None, ingresos=(), t=4, tratos=TRATO, **mas):
    guardar(b, año, t, b.hoja(año)["version"], {"ingresos": list(ingresos), "otros": [], "tratos": tratos, "datos": DATOS | (datos or {}), **mas})


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path)
    b.negocio = NEGOCIO
    entra(b, "N-1", "2026-10-05")
    llevar(b, 2026, ingresos=[VENTA])
    return b


def con_otro_programa(b):
    """2026, presentado con otro programa con lo que ya había en la carpeta."""
    b.cierres = {2026: {q: {"facturas": [f["id"] for f in b.todas()] if q == 4 else [], "303": {}, "130": {}, "externo": True} for q in (1, 2, 3, 4)}}


def textos(b, año, t, que="ya presentado"):
    dichos = [(g, x) for g, x in preparar(b, año, t)["avisos"] if que in x]
    assert all(niveles.aviso(x) != x and "303" not in niveles.aviso(x) for _, x in dichos)  # en los niveles llanos, sin jerga
    return dichos


def test_su_iva_en_el_primer_trimestre_sin_presentar_y_su_gasto_en_su_año(b):
    """Antes solo salía un aviso: el IVA de una factura de diciembre que llega en febrero no se deducía en ningún sitio."""
    presentar(b, 2026, 4)
    i = entra(b, "T-9", "2026-12-20")
    p = preparar(b, 2027, 1)
    (iva, irpf), = p["modelos"]
    assert (iva["28"], iva["29"], irpf["02"]) == (1000, 210, 0) and not irpf.lineas.get("02")  # ni una línea de 0 € en sus gastos
    linea, = [x for x in p["gastos"] if x.get("id") == i]
    assert (linea["fecha"], linea["recibida"], linea["gasto"], linea["de_antes"]) == ("2026-12-20", "2027-01-01", 0, 2026)
    (g, aviso), = textos(b, 2027, 1)
    assert g == "ojo" and "T-9.pdf" in aviso and "Su IVA (210,00 €) se deduce en este trimestre" in aviso and "Su gasto es de 2026" in aviso
    assert not [x for _, x in p["avisos"] if "Falta decir qué tipo de gasto es" in x]
    assert [(x["gasto"], x["deducible"]) for x in preparar(b, 2026, 4)["tardios"]] == [(1000, 210)]  # y su gasto, en la renta de 2026
    # también en el 390 y en el 347 de 2027, que piden lo registrado en 2027
    for n, f in (("R-1", "2027-02-10"), ("R-2", "2027-03-10")):
        entra(b, n, f)
    a = anual(b, 2027)
    assert a["390"]["49"] == 630 and [(d["nif"], d["trimestres"]) for d in a["347"]] == [("B12345674", [3630, 0, 0, 0])]
    aviso, = [x for g, x in anual(b, 2026)["graves"] if g == "ojo" and "cuatro trimestres ya presentados" in x]
    assert "Su IVA (210,00 €) se deduce en el 1T de 2027." in aviso and "retención" not in aviso
    assert niveles.aviso(aviso) == ("Estas facturas son de 2026 y llegaron cuando ese año ya estaba presentado: T-9.pdf. Su gasto cuenta en la renta de 2026. "
                                    "Su IVA (210,00 €) se deduce en el 1T de 2027.")


# --- las de un trimestre de este año que se presentó con otro programa ---


def con_tres_fuera(b, **cierre):
    """De enero a septiembre de 2026, presentado con otro programa antes de meter nada: en el 2.º se dedujeron 210 euros."""
    b.cierres = {2026: {q: {"facturas": [], "303": {"45": 210.0, "46": 0} if q == 2 else {}, "130": {}, "externo": True} | cierre for q in (1, 2, 3)}}


def test_las_que_entran_con_su_trimestre_presentado_fuera_se_preguntan(b):
    """Quien empieza trae los justificantes y después las facturas de todo el año: las de esos trimestres se deducían otra vez en el de ahora."""
    con_tres_fuera(b)
    ids = [entra(b, "A-1", "2026-05-03", base=600), entra(b, "A-2", "2026-06-03", base=400), entra(b, "J-1", "2026-07-03", base=100)]

    def sale():
        p = preparar(b, 2026, 4)
        return p["modelos"][3][0]["29"], {x["id"]: x["t"] for x in p["gastos"] if x.get("id") in ids}, p["modelos"][3][1]["02"] - p["modelos"][3][1]["dificil"]

    # sin decir nada: cuentan en el suyo (también para el 130, que suma desde enero), no se deducen ahora y se pregunta antes de presentar
    assert sale() == (210, dict(zip(ids, (2, 2, 3))), 2100)
    (g, aviso), = textos(b, 2026, 4, "que han entrado después")
    assert g == "antes" and "(3): A-1.pdf, A-2.pdf, J-1.pdf." in aviso and "su IVA (231,00 €) y su gasto cuentan en este trimestre" in aviso
    v = ver(b, 2026, 4)
    assert [(x["trimestre"], x["que"], x["dicho"], [o for o, _ in x["opciones"]]) for x in v["tardias"]] == [(q, "falta", "", ["", "no", "si"]) for q in (2, 2, 3)]
    # con las del 2.º sale lo mismo que en su justificante: es que ya iban
    assert [(x["trimestre"], x["n"], "210,00 € y aquí, contándolas, salen 210,00 €: parece que ya iban." in x["texto"]) for x in v["tardias_por"]] == [(2, 2, True), (3, 1, False)]
    # dichas: las del 2.º ya iban y la de julio, no
    llevar(b, 2026, tardias={ids[0]: "no", ids[1]: "no", ids[2]: "si"}, ingresos=[VENTA])
    assert sale() == (231, dict(zip(ids, (2, 2, 4))), 2100) and not textos(b, 2026, 4, "que han entrado después")
    v = ver(b, 2026, 4)
    assert [x["dicho"] for x in v["tardias"]] == ["no", "no", "si"] and not v["tardias_por"]
    # presentado el 4.º, la que no iba fue en él; las otras siguen en el suyo y en el año siguiente no se vuelve a preguntar
    presentar(b, 2026, 4)
    assert ids[2] in b.cierres[2026][4]["facturas"] and not set(ids[:2]) & set(b.cierres[2026][4]["facturas"])
    assert sale() == (231, dict(zip(ids, (2, 2, 4))), 2100) and not preparar(b, 2026, 4)["tardios"]
    assert not preparar(b, 2027, 1)["de_otro_año"] and anual(b, 2026)["390"]["49"] == 441


def test_sin_decidir_se_pregunta_otra_vez_en_el_año_siguiente(b):
    """Presentado el 4.º sin decir nada, ni se deduce ni se pierde: queda por decir en el primer trimestre del año siguiente, y vale lo que se diga allí."""
    con_tres_fuera(b)
    i = entra(b, "A-1", "2026-05-03", base=600)
    presentar(b, 2026, 4)
    assert i not in b.cierres[2026][4]["facturas"]
    x, = preparar(b, 2027, 1)["de_otro_año"]
    assert (x["id"], x["que"], x["externo"]) == (i, "falta", True)
    assert [y["id"] for y in preparar(b, 2026, 4)["tardios"]] == [i]  # su gasto, mientras, en la renta de su año
    llevar(b, 2027, t=1, tardias={i: "no"})
    assert preparar(b, 2027, 1)["modelos"][0][0].get("29", 0) == 0 and not preparar(b, 2026, 4)["tardios"]
    assert [y["t"] for y in preparar(b, 2026, 4)["gastos"] if y.get("id") == i] == [2]  # ya iba: en el 390 de 2026 está donde se dedujo
    llevar(b, 2027, t=1, tardias={i: "si"})
    assert preparar(b, 2027, 1)["modelos"][0][0]["29"] == 126 and [y["id"] for y in preparar(b, 2026, 4)["tardios"]] == [i]


def test_con_el_libro_del_otro_programa_no_se_pregunta(b):
    """Se sabe qué entró en cada trimestre: la que el libro no trae va en el de ahora. Y lo que se presentó aquí, igual que siempre."""
    con_tres_fuera(b, incluidas_de="libro.xlsx")
    i = entra(b, "A-1", "2026-05-03", base=600)
    assert preparar(b, 2026, 4)["modelos"][3][0]["29"] == 336 and not ver(b, 2026, 4)["tardias"] and not textos(b, 2026, 4, "que han entrado después")
    llevar(b, 2026, tardias={i: "no"}, ingresos=[VENTA])  # si una persona dice que sí iba, manda
    assert preparar(b, 2026, 4)["modelos"][3][0]["29"] == 210
    b.cierres = {}
    llevar(b, 2026, ingresos=[VENTA])
    b.guardar_hoja(2026, {k: v for k, v in b.hoja(2026).items() if k != "tardias"})
    presentar(b, 2026, 2)
    entra(b, "A-2", "2026-06-03", base=400)
    assert preparar(b, 2026, 3)["modelos"][2][0]["29"] == 84 and not ver(b, 2026, 3)["tardias"]


def test_presentado_el_trimestre_se_queda_en_el(b):
    """Lo que ya fue en un 303 no se mueve ni se deduce otra vez: ni al presentar el siguiente ni al deshacer lo de su año."""
    presentar(b, 2026, 4)
    i = entra(b, "T-9", "2026-12-20")
    presentar(b, 2027, 1)
    c = b.cierres[2027][1]
    assert c["tardias"] == [i] and i not in c["facturas"] and c["303"]["29"] == 210
    j = entra(b, "T-10", "2026-12-28", base=500)
    p = preparar(b, 2027, 2)
    assert [m["29"] for m, _ in p["modelos"]] == [210, 105] and not [x for x in p["avisos"] if "ahora su" in x[1]]
    assert {x["id"]: x["t"] for x in p["gastos"] if x.get("de_antes")} == {i: 1, j: 2}
    # si se quita la marca del 4T de 2026, la que ya se dedujo en 2027 no vuelve a él; la otra, que no ha ido en ninguno, sí
    deshacer_presentado(b, 2026, 4)
    p = preparar(b, 2026, 4)
    assert {x["id"]: x["t"] for x in p["gastos"] + p["tardios"] if x.get("id") in (i, j)} == {i: 5, j: 4}
    assert [m.get("29", 0) for m, _ in preparar(b, 2027, 2)["modelos"]] == [210, 0]
    # y con 2027 entero presentado, la siguiente va a 2028: aquí no se inventa nada
    presentar(b, 2026, 4), presentar(b, 2027, 4)
    k = entra(b, "T-11", "2026-12-29", base=300)
    assert tardias.destinos(b.todas(), b.cierres)[k] == (2026, 2028, 1) and not [x for x in preparar(b, 2027, 4)["gastos"] if x.get("id") == k]
    assert "se podrá deducir en el primer trimestre sin presentar" in tardias.aviso_de_su_año(
        b, 2026, [x for x in preparar(b, 2026, 4)["tardios"] if x["id"] == k], [f for f in b.todas() if f["id"] == k], b.cierres)[0][1]


def test_lo_presentado_con_otro_programa_se_pregunta(b):
    """No se sabe si la factura ya iba en lo que presentó otro programa: sin decirlo no se deduce, y se avisa antes de presentar."""
    con_otro_programa(b)
    i = entra(b, "T-9", "2026-12-20")
    (g, aviso), = textos(b, 2027, 1, "llegaron después de presentarlo con otro programa")
    assert g == "antes" and "T-9.pdf" in aviso and "(210,00 €)" in aviso and preparar(b, 2027, 1)["modelos"][0][0].get("29", 0) == 0
    x, = [x for x in ver(b, 2027, 1)["tardias"] if x["id"] == i]
    assert (x["que"], x["dicho"], [v for v, _ in x["opciones"]]) == ("falta", "", ["", "si", "no"])
    assert [g for g, x in anual(b, 2026)["graves"] if "falta decir si ya iban" in x] == ["revisa"]

    def decir(v):
        llevar(b, 2027, t=1, tardias={i: v})
        return preparar(b, 2027, 1)["modelos"][0][0].get("29", 0), len(textos(b, 2027, 1, "otro programa")), b.hoja(2027).get("tardias")

    assert decir("si") == (210, 0, {i: "si"}) and decir("no") == (0, 0, {i: "no"})
    assert not [x for x in anual(b, 2026)["avisos"] if "falta decir" in x or "se deduce en el" in x]
    llevar(b, 2027, t=1)  # quien no manda nada de ellas no las borra
    assert b.hoja(2027)["tardias"] == {i: "no"}
    assert decir("") == (0, 1, None)
    # lo dicho vale también si el trimestre se presenta sin haberlo decidido y pasa al siguiente
    presentar(b, 2027, 1)
    assert "tardias" not in b.cierres[2027][1] and [x["t"] for x in preparar(b, 2027, 2)["de_otro_año"]] == [2]


def test_una_que_ya_esta_declarada_en_otro_sitio(b):
    presentar(b, 2026, 4)
    i = entra(b, "T-9", "2026-12-20")
    llevar(b, 2027, t=1, tardias={i: "no"})
    p = preparar(b, 2027, 1)
    assert p["modelos"][0][0].get("29", 0) == 0 and not textos(b, 2027, 1) and [x["que"] for x in p["de_otro_año"]] == ["no"]
    with pytest.raises(ValueError):
        llevar(b, 2027, t=1, tardias={i: "quizá"})


def test_un_abono_y_una_con_retencion(b):
    """El abono que llega tarde resta en el periodo en que se recibe (art. 114.Dos); la retención, en el 111 de ese trimestre y en su 190."""
    presentar(b, 2026, 4)
    entra(b, "AB-1", "2026-12-20", base=-200)
    entra(b, "P-1", "2026-12-21", retencion=150)
    p = preparar(b, 2027, 1)
    iva = p["modelos"][0][0]
    assert (iva["29"], iva["40"], iva["41"]) == (210, -200, -42)
    assert [(n[:3], m["28"]) for n, m, _ in p["retenciones"]] == [("111", 150)]
    (_, aviso), = textos(b, 2027, 1)
    assert "Su retención (150,00 €) va en el 111 o el 115 de este trimestre" in aviso and "(168,00 €)" in aviso
    assert [(f["modelo"], f["importe"], f["retencion"]) for f in anual(b, 2027)["190"]] == [("190", 1000, 150)] and not anual(b, 2026)["190"]


def test_lo_que_no_se_deduce_solo(b, monkeypatch):
    """Compras en la UE, un régimen que no es el general, prorrata en un solo año y más de cuatro años: se dice por qué, y nada se suma."""
    presentar(b, 2026, 4)
    d = factura("UE-1", "2026-12-20", tipo=0) | {"nif_emisor": "DE999999999", "emisor": "Cerveza Fingida GmbH"}
    ue = meter(b, "UE-1", d)
    b.decidir(ue, "aprobada", d)
    p = preparar(b, 2027, 1)
    assert p["modelos"][0][0].get("37", 0) == 0 and not p["m349"].operadores and [x["que"] for x in p["de_otro_año"]] == ["ue"]
    (g, aviso), = textos(b, 2027, 1)
    assert g == "ojo" and "la rectificativa del 303 de entonces se prepara en ese trimestre de 2026, en «Corregir lo presentado» (y el 390, si ya se presentó). Aquí no se suma nada" in aviso
    assert [x for x in textos(b, 2027, 1, "Modelo 349")] == [
        ("revisa", "Modelo 349: el del 4.º trimestre de 2026 no se presentó, y ahora hay algo que va en él: Cerveza Fingida GmbH, UE-1 (1.000,00 €). Se presenta fuera de plazo: en el "
         "4T de 2026, en «Corregir lo presentado».")]
    llevar(b, 2027, t=1, tardias={ue: "no"})
    assert not textos(b, 2027, 1) and [v for v, _ in ver(b, 2027, 1)["tardias"][0]["opciones"]] == ["", "no"]

    entra(b, "T-9", "2026-12-20")
    casos = (({"regimen_iva": "recargo"}, "regimen"), ({"prorrata": "general", "prorrata_provisional": "50"}, "prorrata"), ({}, "deduce"))
    for datos, que in casos:
        llevar(b, 2027, datos, t=1)
        p = preparar(b, 2027, 1)
        assert [x["que"] for x in p["de_otro_año"] if x["quien"].endswith("T-9")] == [que]
        assert p["modelos"][0][0].get("29", 0) == (210 if que == "deduce" else 0)
        assert [g for g, x in textos(b, 2027, 1) if "T-9.pdf" in x] == ["ojo" if que == "deduce" else "antes"]
        assert [x["deducible"] for x in p["gastos"] if x.get("de_antes")] == [210 if que == "deduce" else 0]  # se registra igual
    monkeypatch.setattr(tardias, "AÑOS_PARA_DEDUCIR", 0)
    (g, aviso), = [x for x in textos(b, 2027, 1, "Han pasado más de cuatro años")]
    assert g == "ojo" and preparar(b, 2027, 1)["modelos"][0][0].get("29", 0) == 0


UE = {"nif_emisor": "IE00000000A", "emisor": "Anuncios Irlanda Ltd", "tipo": 0}
OBRA = {"nif_emisor": "B00000018", "emisor": "Derribos Inventados SL", "tipo": 0}  # una obra de un subcontratista de aquí
TRATOS = TRATO | {"B00000018": {"concepto": "G19", "iva": "", "gasto": "", "base": "", "isp": "21"}, "IE00000000A": {"concepto": "G16", "iva": "", "gasto": "", "base": ""}}


def test_la_compra_cuyo_iva_declara_quien_compra_va_en_el_303_de_su_trimestre(b, tmp_path):
    """Llega con el año presentado: solo salía un aviso, y ni el 303 de entonces, ni el 390, ni los libros la llevaban. Ahora se prepara la rectificativa, como si hubiera estado allí."""
    import shutil
    from datetime import date

    from facturas import cierre, cuentas, para_decidir, rectificar, resumen, sustitutivas

    hoy, dice = date(2027, 2, 10), {"justificante": "303000000001" + rectificar.control("303000000001"), "iban": "", "devuelta": None}
    llevar(b, 2026, ingresos=[VENTA], tratos=TRATOS)
    cuentas.guardar_terceros(b, 0, {}, {"nombre": "Inventada Prueba, Rosa", "telefono": "600000000", "contacto": "Rosa Inventada"})
    shutil.copytree(b.carpeta, tmp_path / "otra", copy_function=shutil.copyfile)
    otra = Bandeja(tmp_path / "otra")
    for x in (b, otra):  # en la otra, a tiempo
        if x is b:
            presentar(b, 2026, 4, con_390=True)
            antes = dict(b.cierres[2026][4]["303"]), dict(b.cierres[2026][4]["130"]), dict(b.cierres[2026][1]["303"])
        ue, obra = entra(x, "UE-1", "2026-12-10", **UE), entra(x, "OB-1", "2026-02-10", base=5000, **OBRA)
    por = lambda: [(x["que"], x["t"], x["clase"], x["era"], x["es"], x["tarde"]) for x in preparar(b, 2026, 4)["por_corregir"]]  # noqa: E731
    assert por() == [("303", 1, "rectificativa", 0, 0, (obra,)), ("303", 4, "rectificativa", antes[0]["71"], antes[0]["71"], (ue,))]
    cambia = {x["t"]: {c: es - era for c, era, es in x["cambia"]} for x in preparar(b, 2026, 4)["por_corregir"]}
    assert cambia == {1: {"12": 5000, "13": 1050, "27": 1050, "28": 5000, "29": 1050, "45": 1050}, 4: {"10": 1000, "11": 210, "27": 210, "36": 1000, "37": 210, "45": 210}}
    # se dice donde se corrige, aunque salga lo mismo; el 390 espera a los dos, y el 349 va aparte
    dichos = [c for c in para_decidir.ver(b, hoy)["cosas"] if c.get("corregir")]
    assert [c["titulo"].split(" Se corrige")[0] for c in dichos if c["titulo"].startswith("Al 303")] == [
        f"Al 303 del {q}.º trimestre de 2026, ya presentado, le falta una compra en la que el IVA lo declaras tú, y sale lo mismo." for q in (1, 4)]
    assert all(niveles.aviso(c["titulo"]) != c["titulo"] for c in dichos) and not [c for c in para_decidir.ver(b, hoy)["cosas"] if c["titulo"].startswith("Compras de 2026")]
    assert next(c["dicho"] for c in resumen.ver(b, hoy)["pendiente"] if "distintas" in c["dicho"]).startswith("4 declaraciones presentadas")
    assert "303 del 4.º trimestre: le falta una compra" in next(x["detalle"] for x in cierre.lista(b, 2026) if x["que"].startswith("Lo presentado"))
    assert [(x["modelo"], x["espera"]) for x in sustitutivas.pendientes(b, 2026)] == [("390", "303 del 1.º trimestre de 2026")]
    assert not [x for _, x in anual(b, 2026)["graves"] if "que entraron con los cuatro" in x]
    v = next(x for x in rectificar.ver(b, 2026, 4, preparar(b, 2026, 4), hoy)["por"] if x["que"] == "303")
    assert "Anuncios Irlanda Ltd UE-1" in v["notas"][0] and not [x for x in v["notas"] if "mira también el 349" in x] and v["fichero"]
    assert rectificar.cual(preparar(b, 2026, 4)["por_corregir"][1]) == "el 303 (le falta una compra en la que el IVA lo declaras tú, y sale lo mismo)"

    for q in (1, 4):
        assert rectificar.fichero(b, 2026, q, "303", dice, hoy)[0].is_file()
        y = rectificar.presentada(b, 2026, q, "303", dice, hoy)
        assert (y["pagar"], y["devolver"], len(y["tarde"])) == (0, 0, 1)
    assert not por() and not textos(b, 2027, 1) and {x["que"] for x in preparar(b, 2027, 1)["de_otro_año"]} == {"no"}
    assert ver(b, 2027, 1)["tardias"][0]["opciones"] == [("", "Ya está en el 303 corregido de su trimestre")]
    # queda como en la que la tuvo a tiempo: los 303, el 390, el 347 y lo que se debe; el pago a cuenta no se corrige, que el gasto va en la renta
    for x in (preparar(z, 2026, 4) for z in (b, otra)):
        assert [m["46"] for m, _ in x["modelos"]] == [m["46"] for m, _ in preparar(otra, 2026, 4)["modelos"]]
    uno, dos = (anual(z, 2026) for z in (b, otra))
    assert dict(uno["390"]) == dict(dos["390"]) and [(d["quien"], d["total"], d["trimestres"]) for d in uno["347"]] == [(d["quien"], d["total"], d["trimestres"]) for d in dos["347"]]
    assert b.cierres[2026][4]["130"] == antes[1]
    saldo = lambda z: {x["cuenta"]: x["deudor"] - x["acreedor"] for x in P.sumas_y_saldos(P.llevar(z, 2026)["asientos"])}  # noqa: E731
    assert saldo(b) == saldo(otra) and all(c["cuadra"] for c in P.llevar(b, 2026)["comprobaciones"] + P.llevar(b, 2027)["comprobaciones"])
    # en los libros, una vez en cada uno
    libros = [f for f in ficheros(b, 2026, 4)[1] if f.suffix == ".xlsx" and f.name.startswith("2026")]
    assert sorted(ws.title for f in libros for ws in openpyxl.load_workbook(f) for r in ws.iter_rows(values_only=True) if "UE-1" in r) == ["GASTOS", "RECIBIDAS"]
    # y se deshace
    rectificar.deshacer(b, 2026, 4, "303")
    assert [x[1] for x in por()] == [4] and [x["que"] for x in preparar(b, 2027, 1)["de_otro_año"]] == ["no", "ue"]
    llevar(b, 2027, t=1, tardias={ue: "no"})  # ya lo hizo en la sede
    assert not por() and not textos(b, 2027, 1)


def test_con_el_sii_va_en_el_303_del_mes_en_que_se_devengo(b):
    """Una compra que llega con su mes presentado pasa al primero abierto (o, sin ninguno, al de diciembre); el IVA que declara quien compra, no. Y al SII va con ese periodo."""
    from facturas.sii import Suministro

    llevar(b, 2026, {"sii": "1"}, ingresos=[VENTA], tratos=TRATOS)
    presentar(b, 2026, 4)
    i = entra(b, "OB-1", "2026-10-10", retencion=10, **OBRA)
    assert [(x["que"], x["tarde"]) for x in preparar(b, 2026, 4)["por_corregir"]] == [("303:10", (i,))]  # la retención, tampoco: el 111 de entonces no la llevaba
    assert [x["periodo"] for x in Suministro(b).registros(2026)[0] if x["numero"] == "OB-1"] == [(2026, 10)]


def test_la_que_no_se_puede_poner_sola_en_su_303(b):
    """Con prorrata cambia también la definitiva, y de lo que presentó otro programa no se sabe qué llevaba: se dice qué casillas son, y nada más."""
    llevar(b, 2026, {"prorrata": "general", "prorrata_provisional": "100"}, ingresos=[VENTA])
    presentar(b, 2026, 4)
    entra(b, "UE-1", "2026-12-10", **UE)
    (g, aviso), = textos(b, 2027, 1)
    assert g == "antes" and ("rectifica el 303 de entonces (y el 390, si ya se presentó). Esa rectificativa aquí no se prepara: hazla en la sede. En el del 4T, suma 1.000,00 € en las casillas "
                             "10 y 36 y 210,00 € en las 11 y 37. Aquí no se suma nada; cuando esté hecho, dilo en «Facturas que llegaron tarde».") in aviso
    assert not [x for x in preparar(b, 2026, 4)["por_corregir"] if x["modelo"] == "303"]
    assert ver(b, 2027, 1)["tardias"][0]["opciones"] == [("", "Falta rectificar el 303 de su trimestre"), ("no", "Ya está rectificado")]
    llevar(b, 2026, ingresos=[VENTA])
    assert [x["que"] for x in preparar(b, 2026, 4)["por_corregir"]] == ["303"]
    b.cierres = {2026: {q: {"facturas": [], "303": {}, "130": {}, "externo": True} for q in (1, 2, 3, 4)}}
    assert not [x for x in preparar(b, 2026, 4)["por_corregir"] if x["clase"] != "externo"]
    assert "hazla en la sede" in next(x for g, x in textos(b, 2027, 1) if g == "antes" and "UE-1.pdf" in x)


@pytest.mark.parametrize("perfil,cambia,dice", [("sociedad", {}, "el Impuesto sobre Sociedades"), ("modulos_bar", {"regimen_iva": "recargo"}, ""), ("bar", {}, "la renta")])
def test_donde_cuenta_el_gasto_de_lo_que_llega_tarde(tmp_path, perfil, cambia, dice):
    """Decía que en la renta, también a una sociedad y a quien va por módulos, que de lo que gasta solo resta la amortización."""
    from medicion.casos import _modulo

    _modulo(perfil).crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | cambia, "version": h["version"] + 1})
    presentar(b, 2026, 4)
    entra(b, "B-1", "2026-11-28", base=300)
    en_su_año, = [x for _, x in anual(b, 2026)["graves"] if "que entraron con los cuatro" in x]
    al_entrar, = [x for _, x in preparar(b, 2027, 1)["avisos"] if "que llegaron con ese año ya presentado" in x]
    assert (f"su gasto cuenta en {dice}, pero" if dice else "en módulos lo que se gasta no cambia la renta") in en_su_año
    assert (f"cuenta en {dice} y en la contabilidad de ese año, no aquí." if dice else "Lo que se gastó en 2026 no cambia la renta: iba por módulos.") in al_entrar
    for x in (en_su_año, al_entrar):
        assert niveles.aviso(x) != x and (f"cuenta en {dice} de 2026" if dice else "no cambia tu renta") in niveles.aviso(x)


def test_lo_que_no_se_deduce_solo_se_puede_dar_por_visto(b):
    """El aviso rojo mandaba a preguntar a la gestoría y no se quitaba nunca, salvo diciendo que ya estaba declarada, que no era verdad."""
    presentar(b, 2026, 4)
    i = entra(b, "T-9", "2026-12-20")
    llevar(b, 2027, {"regimen_iva": "recargo"}, t=1)
    (g, aviso), = textos(b, 2027, 1)
    assert g == "antes" and "gestoría" not in aviso and "dilo en «Facturas que llegaron tarde» y no se avisa más" in aviso and "gestoría" in niveles.aviso(aviso)
    assert ver(b, 2027, 1)["tardias"][0]["opciones"] == [("", "Su IVA no se deduce aquí"), ("nada", "No se deduce: ya está visto"), ("no", "Ya está declarada en otro sitio")]
    assert [g for g, x in anual(b, 2026)["graves"] if "que entraron con los cuatro" in x] == ["revisa"]
    llevar(b, 2027, {"regimen_iva": "recargo"}, t=1, tardias={i: "nada"})
    assert not textos(b, 2027, 1) and [g for g, x in anual(b, 2026)["graves"] if "que entraron con los cuatro" in x] == ["ojo"]
    assert [x["deducible"] for x in preparar(b, 2027, 1)["gastos"] if x.get("de_antes")] == [0]  # se registra igual


def test_en_el_simplificado_va_en_el_ultimo_trimestre(tmp_path):
    """En módulos los dos años: el IVA de la factura que se recibe en 2027 se resta en la liquidación de ese año, y no hay nada que preguntar (Orden de módulos, 2.2, regla 2.ª)."""
    from medicion.casos import _modulo

    _modulo("modulos_bar").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    presentar(b, 2026, 4)
    h = b.hoja(2027)
    enero = b.hoja(2026)["modulos"]["enero"]
    b.guardar_hoja(2027, h | {"version": 1, "modulos": h["modulos"] | {"enero": enero, "media": enero}})
    antes = [m for m, _ in preparar(b, 2027, 4)["modelos"]]
    entra(b, "B-1", "2026-11-28", base=300)
    p = preparar(b, 2027, 4)
    ahora = [m for m, _ in p["modelos"]]
    assert [(x["que"], x["t"], x["en"], x["iva"]) for x in p["de_otro_año"]] == [("deduce", 1, 4, 63)]
    dice, = [x for _, x in anual(b, 2026)["graves"] if "que entraron con los cuatro" in x]  # decía que su gasto cuenta en la renta, y que no está en un 390 que no hay
    assert "en módulos lo que se gasta no cambia la renta" in dice and "390" not in dice and dice.endswith("Su IVA (63,00 €) se deduce en el 4T de 2027.") and niveles.aviso(dice) != dice
    assert round(ahora[3]["G"] - antes[3]["G"], 2) == 63 and ahora[:3] == antes[:3]
    (g, aviso), = textos(b, 2027, 1)
    assert g == "ojo" and "Su IVA (63,00 €) se resta en el 303 del 4.º trimestre de 2027" in aviso and "hay que rectificar el 303 del 4.º trimestre de 2026" in aviso
    assert "último trimestre de 2027" in niveles.aviso(aviso) and ver(b, 2027, 1)["tardias"][0]["opciones"][0] == ("", "Su IVA se resta en el 4.º trimestre")
    assert "Su IVA (63,00 €) se deduce en el 4T de 2027." in next(x for _, x in anual(b, 2026)["graves"] if "que entraron con los cuatro" in x)
    # presentado el primero, sigue contando en el último
    presentar(b, 2027, 1)
    assert round(preparar(b, 2027, 4)["modelos"][3][0]["G"] - antes[3]["G"], 2) == 63


def test_en_el_simplificado_con_el_negocio_cerrado_no_hay_donde_restarlo(tmp_path):
    """El transportista cerró en septiembre: en 2027 no hay otro 303 de fin de año. Se dice, y no se le pide que presente nada por esa factura."""
    from medicion.casos import _modulo

    from facturas.resumen import que_toca

    _modulo("modulos_transporte").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    presentar(b, 2026, 4)
    i = entra(b, "T-1", "2026-08-20", base=200)
    (g, aviso), = textos(b, 2027, 1)
    assert g == "antes" and "porque el negocio ya había cerrado y no hay otra declaración del IVA de fin de año" in aviso and "ya había cerrado" in niveles.aviso(aviso)
    assert [x["que"] for x in preparar(b, 2027, 4)["de_otro_año"]] == ["regimen"] and not que_toca(b, 2027, 1)["modelos"] and not que_toca(b, 2027, 4)["modelos"]
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"tardias": {i: "nada"}, "version": h["version"] + 1})
    assert not textos(b, 2027, 1)


def test_en_criterio_de_caja_se_deduce_al_pagarla(b):
    """La del año anterior en criterio de caja la deduce el pago; si ya estaba pagada cuando llegó, el primer trimestre sin presentar
    (antes se iba al de su pago, que ya estaba presentado, y no se deducía nunca)."""
    llevar(b, 2026, {"criterio_caja": "si"}, ingresos=[VENTA])
    presentar(b, 2026, 4)
    i, j = entra(b, "T-9", "2026-12-20"), entra(b, "T-10", "2026-12-21", base=500)
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"caja": {f"recibida:{i}": "2026-12-22", f"recibida:{j}": "2027-05-03"}})
    p = preparar(b, 2027, 2)
    assert [m.get("29", 0) for m, _ in p["modelos"]] == [210, 105] and {x["que"] for x in p["de_otro_año"]} == {"caja"}
    assert not [x for x in p["gastos"] if x.get("de_antes")]  # no se cuentan dos veces
    assert "se deduce cuando se pagan" in textos(b, 2027, 1)[0][1]
    presentar(b, 2027, 1)
    assert b.cierres[2027][1]["tardias"] == sorted([i, j])  # y presentado el 1.º, no pasan al 2.º
    assert [m.get("29", 0) for m, _ in preparar(b, 2027, 2)["modelos"]] == [210, 105]


def test_la_contabilidad_la_apunta_una_vez(b):
    """Con el año anterior llevado aquí, la factura está en su diario y su IVA viene en la 472 de la apertura: la liquidación del trimestre
    en que se deduce lo saca. Las comprobaciones con el 303 cuadran y la 472 acaba a cero."""
    presentar(b, 2026, 4)
    i = entra(b, "T-9", "2026-12-20", retencion=150)
    r = P.llevar(b, 2027)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    apertura = {x["cuenta"]: x["debe"] - x["haber"] for x in r["asientos"][0]["apuntes"]}
    assert apertura["472"] == 210 and apertura["4751"] == -150
    assert not [a for a in r["asientos"] if "T-9" in a["concepto"]] and not [a for a in r["avisos"] if "T-9" in a]
    liquidacion, = [a for a in r["asientos"] if a["concepto"] == "Liquidación del IVA del 1T"]
    assert {(x["cuenta"], x["debe"], x["haber"]) for x in liquidacion["apuntes"]} == {("472", 0, 210), ("4700", 210, 0)}
    assert i in r["debido"] and r["debido"][i][1] == 1060  # lo que se le debe, menos la retención


def test_la_contabilidad_no_deja_abierto_el_iva_de_una_compra_de_la_ue(b):
    """Se declara en los dos lados en su trimestre, corrigiendo su 303, y no se deduce en ninguno de después: la 472 y la 477 se quedaban con él para siempre."""
    presentar(b, 2026, 4)
    antes = P.llevar(b, 2026)
    entra(b, "T-9", "2026-12-20")
    entra(b, "UE-1", "2026-12-10", tipo=0, nif_emisor="IE00000000A", emisor="Anuncios Irlanda Ltd")

    def saldos(r):
        suyos = {}
        for x in (x for a in r["asientos"] if a["orden"] < 9 for x in a["apuntes"]):
            suyos[x["cuenta"]] = round(suyos.get(x["cuenta"], 0) + x["debe"] - x["haber"], 2)
        return [suyos.get(c, 0) for c in ("472", "477", "4750")]
    r = P.llevar(b, 2026)
    assert saldos(r) == [n + m for n, m in zip(saldos(antes), (210, 0, 0))] and saldos(P.llevar(b, 2027))[:2] == [0, 0]  # la otra factura sí espera a su 303
    (aviso,) = [x for x in r["avisos"] if "cuatro trimestres ya presentados" in x]
    assert "Su IVA (210,00 €) queda en la 472" in aviso and "El IVA que declaras tú (210,00 €) va en el 303 del trimestre de cada una" in aviso
    assert all(c["cuadra"] for a in (2026, 2027) for c in P.llevar(b, a)["comprobaciones"])
    # quien no presenta el 303 lo paga con el 309
    guardar(b, 2026, 4, b.hoja(2026)["version"], {"ingresos": [VENTA | {"tipo": "", "que": "E1"}], "otros": [], "tratos": TRATO, "datos": DATOS | {"regimen_iva": "exento"}})
    r = P.llevar(b, 2026)
    assert saldos(r)[1:] == [0, -210] and "va en el 309 del trimestre" in " ".join(r["avisos"])


@pytest.mark.parametrize("forma", ["", "sociedad"])
def test_la_contabilidad_si_la_apertura_no_la_trae(b, forma):
    """La apertura es de otro programa y no la lleva: se apunta con su IVA, y lo demás contra reservas o capital, que no es gasto de 2027."""
    datos = {"forma": forma, "capital": "3000", "constitucion": "2020-01-01", "incn_anterior": "50000"} if forma else {}
    presentar(b, 2026, 4)
    entra(b, "T-9", "2026-12-20")
    llevar(b, 2027, datos, t=1)
    b.guardar_hoja(2027, b.hoja(2027) | {"apertura": [{"cuenta": "572", "debe": "3000", "haber": ""}, {"cuenta": "100" if forma else "102", "debe": "", "haber": "3000"}]})
    r = P.llevar(b, 2027)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    a, = [a for a in r["asientos"] if "T-9" in a["concepto"]]
    assert a["fecha"] == "2027-01-01" and {(x["cuenta"], x["debe"], x["haber"]) for x in a["apuntes"]} == {
        ("472", 210, 0), ("113" if forma else "102", 1000, 0), ("410", 0, 1210)}
    assert [x for x in r["avisos"] if "la apertura de 2027 no la trae" in x]
    # con su IVA en la 472 de la apertura escrita, ya está
    b.guardar_hoja(2027, b.hoja(2027) | {"apertura": [{"cuenta": "572", "debe": "2790", "haber": ""}, {"cuenta": "472", "debe": "210", "haber": ""},
                                                      {"cuenta": "100" if forma else "102", "debe": "", "haber": "3000"}]})
    r = P.llevar(b, 2027)
    assert all(c["cuadra"] for c in r["comprobaciones"]) and not [a for a in r["asientos"] if "T-9" in a["concepto"]]


def test_en_los_libros_una_vez_en_cada_uno(b, tmp_path):
    """El libro del IVA de 2027 la lleva en el 1.er trimestre, con su fecha y su cuota deducible; el del IRPF, no: su gasto está en el de 2026."""
    presentar(b, 2026, 4)
    entra(b, "T-9", "2026-12-20")

    def filas(año, t, letra, hoja):
        ficheros(b, año, t)
        f, = (tmp_path / "trimestres").glob(f"{año}*{letra}Bar Inventado.xlsx")
        ws = openpyxl.load_workbook(f)[hoja]
        titulos = [ws[1][n].value or ws[2][n].value for n in range(ws.max_column)]
        return [dict(reversed(list(zip(titulos, [c.value for c in fila])))) for fila in ws.iter_rows(min_row=3)]  # de los repetidos, el primero

    nueva, = filas(2027, 1, "C", "RECIBIDAS")
    assert (nueva["Autoliquidación"], nueva["Periodo"]) == (2027, "1T")
    assert (nueva["Fecha Expedición"].isoformat()[:10], nueva["Fecha Recepción"].isoformat()[:10], nueva["Cuota Deducible"]) == ("2026-12-20", "2027-01-01", 210)
    assert not filas(2027, 1, "D", "GASTOS")
    assert [x["Cuota Deducible"] for x in filas(2026, 4, "C", "RECIBIDAS")] == [210]  # solo la de octubre
    assert [x["Gasto Deducible"] for x in filas(2026, 4, "D", "GASTOS")] == [1000, 1000]


def test_la_que_otro_programa_registro_en_enero_no_cuenta_en_los_dos_años(b):
    """El libro del otro programa registró en enero una factura de diciembre (`presentados.incluidas`): entera en 2027, también contaba en
    2026, con su IVA y su gasto."""
    i = entra(b, "E-1", "2026-12-20")
    b.cierres = {2027: {1: {"facturas": [i], "303": {}, "130": {}, "externo": True}}}
    assert not [x for x in preparar(b, 2026, 4)["gastos"] if x.get("id") == i] and preparar(b, 2026, 4)["modelos"][3][0]["29"] == 210  # la de octubre
    p = preparar(b, 2027, 1)
    assert [(x["gasto"], x["deducible"], x["t"]) for x in p["gastos"] if x.get("id") == i] == [(1000, 210, 1)] and not p["de_otro_año"]
    # en lo presentado de los dos (se podía, con versiones de antes): vale lo presentado con este programa
    b.cierres = {2026: {4: {"facturas": [i], "303": {}, "130": {}}}, 2027: {1: {"facturas": [i], "303": {}, "130": {}, "externo": True}}}
    assert [x["id"] for x in preparar(b, 2026, 4)["gastos"] if x.get("id") == i] == [i] and not [x for x in preparar(b, 2027, 1)["gastos"] if x.get("id") == i]


def test_el_libro_de_otro_programa_no_se_lleva_la_que_ya_se_dedujo(b, tmp_path):
    """La que llegó tarde y ya fue en un 303 presentado aquí se queda en él, aunque el libro del otro programa la registre en otro trimestre."""
    from test_repaso_datos import libro_de_otro

    from facturas.presentados import incluidas

    presentar(b, 2026, 4)
    i = entra(b, "T-9", "2026-12-20")
    presentar(b, 2027, 1)
    b.cierres = b.cierres | {2027: b.cierres[2027] | {2: {"facturas": [], "303": {}, "130": {}, "externo": True}}}
    resumen, _ = incluidas(b, libro_de_otro(tmp_path / "libro.xlsx", ["08/04/2027", "20/12/2026", "T-9", "B12345674", 1000, 210]), 2027)
    assert resumen[2]["ya_presentadas"] == [i] and not resumen[2]["ids"] and b.cierres[2027][1]["tardias"] == [i]


def test_la_pantalla_guarda_lo_dicho(b):
    from facturas.pantalla import servidor

    con_otro_programa(b)
    i = entra(b, "T-9", "2026-12-20")
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(metodo, ruta, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    try:
        codigo, d = pedir("GET", "/api/trimestre/2027/1")
        assert codigo == 200 and [x["id"] for x in d["tardias"]] == [i]
        cuerpo = {"año": 2027, "t": 1, "version": d["version"], "ingresos": [], "otros": [], "tratos": d["tratos"], "datos": d["datos"], "modulos": {},
                  "tardias": {i: "si"}}
        codigo, d = pedir("POST", "/api/trimestre/guardar", cuerpo)
        assert codigo == 200 and d["tardias"][0]["dicho"] == "si" and b.hoja(2027)["tardias"] == {i: "si"}
        assert next(c["importe"] for c in d["modelos"][0]["casillas"] if c["casilla"] == "29") == 210
    finally:
        s.shutdown()
