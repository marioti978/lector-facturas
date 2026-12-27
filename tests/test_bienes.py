from datetime import date

import pytest

from facturas import bienes
from facturas.bandeja import Bandeja
from facturas.cuentas import Viejo, guardar_bienes, preparar, presentar, ver_anual
from facturas.ejemplo import crear as ejemplo

from test_pantalla import b, meter, pedir  # noqa: F401


def bien(**k):
    return {"nombre": "Batidora", "clase": "utiles", "fecha": "2024-09-04", "valor": "55", **k}


def test_por_dias_como_tugesto():
    (x,), mal = bienes.leer([bien()])
    assert not mal and x["porcentaje"] == 30  # sin escribirlo, el máximo de la tabla
    # cifras de un bien real amortizado por Tugesto
    assert bienes.cuotas(x, 2024) == [0, 0, 1.22, 4.16]
    assert bienes.cuotas(x, 2025) == [4.07, 4.11, 4.16, 4.16]


def test_se_acaba_y_se_da_de_baja():
    (x,), _ = bienes.leer([bien(valor="100", porcentaje="25", baja="2027-06-30")])
    total = sum(sum(bienes.cuotas(x, a)) for a in range(2024, 2031))
    assert round(total, 2) == round(bienes.acumulado(x, date(2030, 12, 31)), 2) < 100
    assert bienes.cuotas(x, 2027)[2:] == [0, 0]
    (x,), _ = bienes.leer([bien(valor="100", porcentaje="30")])
    assert round(sum(sum(bienes.cuotas(x, a)) for a in range(2024, 2030)), 2) == 100  # nunca más que su valor


def test_escaso_valor_de_una_vez():
    (x,), _ = bienes.leer([bien(escaso="1", valor="250")])
    assert bienes.cuotas(x, 2024) == [0, 0, 250, 0] and bienes.cuotas(x, 2025) == [0] * 4


@pytest.mark.parametrize("malo,campo", [({"clase": ""}, "clase"), ({"valor": "x"}, "valor"), ({"valor": ""}, "valor"), ({"fecha": ""}, "fecha"),
                                        ({"porcentaje": "40"}, "porcentaje"), ({"porcentaje": "2"}, "porcentaje"), ({"escaso": "1", "valor": "301"}, "escaso"),
                                        ({"afecto": "120"}, "afecto"), ({"baja": "2020-01-01"}, "baja")])
def test_lo_mal_escrito_no_se_amortiza(malo, campo):
    x, mal = bienes.leer([bien(**malo)])
    assert x == [] and [e["campo"] for e in mal] == [campo]


def test_lineas_del_130_y_lo_ya_presentado():
    (x,), _ = bienes.leer([bien(id="b1", valor="1000", clase="mobiliario", fecha="2026-01-01", afecto="50")])
    lineas = bienes.de_bienes([x], 2026, {})
    assert bienes.cuotas(x, 2026) == [24.66, 24.93, 25.2, 25.21]  # 100 € justos en el año: el 10 % de 1.000
    assert [(l["t"], l["gasto"], l["concepto"]) for l in lineas] == [(1, 12.33, "G28"), (2, 12.46, "G28"), (3, 12.6, "G28"), (4, 12.61, "G28")]
    # el 1T y el 2T se presentaron sin ella: lo suyo va al 3T, porque el 130 suma desde enero
    movidas = bienes.de_bienes([x], 2026, {1: set(), 2: {"amortizacion:b1:2026:2"}})
    assert [(l["t"], l["tarde"]) for l in movidas] == [(3, True), (2, False), (3, False), (4, False)]


def test_entra_en_el_trimestre_y_se_propone(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    antes = preparar(b, 2026, 1)["modelos"][0][1]["02"]
    guardar_bienes(b, 0, [bien(fecha="2026-01-01", valor="3650", clase="mobiliario")])
    with pytest.raises(Viejo):
        guardar_bienes(b, 0, [])
    p = preparar(b, 2026, 1)
    assert round(p["modelos"][0][1]["02"] - antes, 2) == 90  # 365 € al año, 90 días
    assert b.bienes["lista"][0]["id"]
    presentar(b, 2026, 1)
    assert any(i.startswith("amortizacion:") for i in b.cierres[2026][1]["facturas"])
    assert not [a for a in preparar(b, 2026, 2)["avisos"] if "distinto" in a[1]]
    # una factura marcada como bien de inversión se propone hasta que se añade
    hoja = b.hoja(2026)
    nif = next(x["datos"]["nif_emisor"] for x in b.todas() if x["estado"] in ("sola", "aprobada"))
    hoja["tratos"] = {nif: {"concepto": "INV", "iva": "100", "gasto": "100"}}
    b.guardar_hoja(2026, hoja)
    v = ver_anual(b, 2026)
    assert v["propuestas"] and any("sin dar de alta" in a for a in v["avisos"])
    assert v["amortizacion"][0]["trimestres"][0] == 90


def test_servidor_del_año(b, pedir):  # noqa: F811
    meter(b, "uno")
    assert pedir("GET", "/anual")[0] == 200 and pedir("GET", "/anual.js")[0] == 200
    assert pedir("GET", "/api/anual/2026")[1]["casillas"] and pedir("GET", "/api/anual/2031")[0] == 404
    cuerpo = {"año": 2026, "version": 0, "bienes": [bien(fecha="2026-02-01")]}
    codigo, r = pedir("POST", "/api/anual/bienes", cuerpo)
    assert codigo == 200 and r["version"] == 1 and r["amortizacion"][0]["gasto"] > 0
    assert pedir("POST", "/api/anual/bienes", cuerpo)[0] == 409
    for roto in ({}, {**cuerpo, "version": 1, "bienes": {}}, {**cuerpo, "version": 1, "año": 2031}, {**cuerpo, "version": 1, "bienes": [{"nombre": {}}]}):
        assert pedir("POST", "/api/anual/bienes", roto)[0] == 400
    assert b.bienes["version"] == 1
    assert pedir("POST", "/api/anual/ficheros", {"año": 2026})[1]["ficheros"] == ["Año 2026.xlsx"]
    assert pedir("POST", "/api/anual/bienes", {**cuerpo, "version": 1}, **{"X-Facturas": ""})[0] == 403


def test_un_bien_escrito_a_mano_se_enlaza_con_su_factura():
    """Si se escribe el bien en «Año» sin elegir su factura y coinciden fecha y valor, es esa factura: ni se avisa de que falta darlo de alta
    ni la contabilidad lo cuenta otra vez como aportado por un socio."""
    (x,), _ = bienes.leer([bien(nombre="Sierra", clase="maquinaria", fecha="2026-03-01", valor="24000")])
    propuesta = {"factura": "f1", "nombre": "Máquinas", "fecha": "2026-03-01", "valor": 24000.0, "de": "f1.xml"}
    otra = {"factura": "f2", "nombre": "Otra", "fecha": "2026-03-01", "valor": 500.0, "de": "f2.xml"}
    assert bienes.enlazar([x], [propuesta, otra]) == [otra] and x["factura"] == "f1"


def test_en_una_sociedad_la_tabla_del_impuesto_sobre_sociedades():
    """Ordenadores y útiles: 26 % y 30 % en la tabla simplificada del IRPF; 25 % en la del Impuesto sobre Sociedades (art. 12.1.a)."""
    for clase, irpf in (("informatica", 26), ("utiles", 30)):
        (x,), _ = bienes.leer([bien(clase=clase)])
        (y,), _ = bienes.leer([bien(clase=clase)], sociedad=True)
        assert (x["porcentaje"], y["porcentaje"]) == (irpf, 25)
    _, mal = bienes.leer([bien(clase="informatica", porcentaje="26")], sociedad=True)
    assert mal and mal[0]["campo"] == "porcentaje"


def test_tabla_del_impuesto_sobre_sociedades():
    """Sociedades y estimación directa normal: art. 12.1.a de la Ley del Impuesto sobre Sociedades. Los locales comerciales, 2 % (la
    simplificada, 3 %); las naves industriales, 3 % en las dos; ordenadores y útiles, 25 %."""
    from facturas import bienes as B

    assert B.tabla(True)["edificio"][1:3] == (2, 100) and B.tabla(False)["edificio"][1:3] == (3, 68)
    assert B.tabla(True)["nave"][1:3] == B.tabla(False)["nave"][1:3] == (3, 68)
    assert B.tabla(True)["informatica"][1] == 25 and B.tabla(False)["informatica"][1] == 26
    fila = {"nombre": "Local", "clase": "edificio", "fecha": "2026-01-01", "valor": "100000"}
    assert B.leer([fila], sociedad=True)[0][0]["porcentaje"] == 2 and B.leer([fila])[0][0]["porcentaje"] == 3
    _, mal = B.leer([fila | {"porcentaje": "3"}], sociedad=True)
    assert mal  # con la tabla del Impuesto sobre Sociedades, un local no pasa del 2 %


def test_lo_que_ya_venia_amortizado():
    """Cada bien lleva un solo porcentaje para toda su vida: al cambiarlo se recalculaba lo ya declarado y lo deducido en total dejaba
    de ser el valor (10.000 € al 26 % un año y al 12 % después: 11.400 €). Con lo que llevaba amortizado un día, se sigue desde ahí."""
    fila = {"nombre": "Servidor", "clase": "informatica", "fecha": "2026-01-01", "valor": "10000"}
    (al_26,), _ = bienes.leer([fila])
    assert round(sum(bienes.cuotas(al_26, 2026)), 2) == 2600
    (cambiado,), _ = bienes.leer([fila | {"porcentaje": "12"}])
    assert bienes.acumulado(cambiado, date(2026, 12, 31)) == 1200  # sin decir lo que llevaba, 2026 se recalcula: no es lo deducido
    (x,), mal = bienes.leer([fila | {"porcentaje": "12", "amortizado": "2.600,00", "amortizado_el": "2026-12-31"}])
    assert not mal and x["ya"] == (2600, date(2026, 12, 31))
    assert bienes.acumulado(x, date(2026, 12, 31)) == 2600 and round(sum(bienes.cuotas(x, 2026)), 2) == 2600
    assert round(sum(bienes.cuotas(x, 2027)), 2) == 1200 and bienes.cuotas(x, 2027)[0] == round(10000 * 0.12 * 90 / 365, 2)
    assert round(sum(sum(bienes.cuotas(x, a)) for a in range(2026, 2040)), 2) == 10000  # ni más ni menos que su valor
    # viene de otro programa a mitad de año, amortizado más despacio: desde el día siguiente, con el porcentaje de aquí
    (y,), _ = bienes.leer([fila | {"fecha": "2023-07-01", "amortizado": "3000", "amortizado_el": "2026-06-30"}])
    assert bienes.cuotas(y, 2026)[2:] == [round(10000 * 0.26 * 92 / 365, 2)] * 2 and bienes.acumulado(y, date(2026, 6, 30)) == 3000
    assert 0 < bienes.acumulado(y, date(2024, 12, 31)) < bienes.acumulado(y, date(2025, 12, 31)) < 3000


@pytest.mark.parametrize("malo,campo", [({"amortizado": "10"}, "amortizado_el"), ({"amortizado_el": "2025-12-31"}, "amortizado"),
                                        ({"amortizado": "60", "amortizado_el": "2025-12-31"}, "amortizado"),
                                        ({"amortizado": "10", "amortizado_el": "2024-01-01"}, "amortizado_el"),
                                        ({"amortizado": "x", "amortizado_el": "2025-12-31"}, "amortizado"),
                                        ({"escaso": "1", "amortizado": "10", "amortizado_el": "2025-12-31"}, "amortizado")])
def test_lo_ya_amortizado_mal_escrito(malo, campo):
    x, mal = bienes.leer([bien(**malo)])
    assert x == [] and [e["campo"] for e in mal] == [campo]


def test_al_cerrar_el_negocio_dejan_de_amortizarse_y_se_pregunta(tmp_path):
    """Lo que no se había dado de baja se seguía amortizando después de cerrar, también los años siguientes: bajaba lo ganado con algo que ya no es del negocio (art. 22 del Reglamento del
    IRPF). Y no se decía que quedárselo lleva IVA."""
    from facturas import donde, niveles

    b = Bandeja(tmp_path)  # noqa: F811
    b.negocio = {"nombre": "Taller Inventado", "nif": "00000001R"}
    cobro = {"fecha": "2026-02-10", "numero": "", "hasta": "", "nif": "", "nombre": "Caja", "base": "9000", "tipo": "21", "cuota": "", "retencion": ""}
    hoja = {"version": 1, "ingresos": {"1": [cobro]}, "otros": {}, "tratos": {}, "datos": {"epigrafe": "691.2", "inicio": "2024-01-01", "cese": "2026-08-15"}}
    b.guardar_hoja(2026, hoja)
    guardar_bienes(b, 0, [bien(id="t", nombre="Torno", clase="maquinaria", fecha="2025-01-01", valor="10000"), bien(id="v", nombre="Taladro", fecha="2025-01-01", valor="1000", baja="2026-03-31", motivo="03")])

    def amortiza(año):
        return {x["t"]: x["gasto"] for x in preparar(b, año, 4)["gastos"] if x.get("bien") == "t"}
    # el 12 % de 10.000 €, por los 273 días que van del 1 de enero al 30 de septiembre, en que acaba el trimestre: escribir el día en que cerró no cambia lo ya presentado
    assert round(sum(amortiza(2026).values()), 2) == round(1200 * 273 / 365, 2) and sorted(amortiza(2026)) == [1, 2, 3] and amortiza(2027) == {}
    aviso, = [x for g, x in preparar(b, 2026, 3)["avisos"] if "qué ha sido de sus bienes" in x and g == "revisa"]
    assert "(Torno)" in aviso and "79.Tres" in aviso and niveles.aviso(aviso) != aviso and donde.de(aviso, 2026, 3)["enlace"] == "/anual#2026/bienes"
    assert aviso in ver_anual(b, 2026)["avisos"] and not [x for x in ver_anual(b, 2027)["avisos"] if "Torno" in x]
    b.guardar_hoja(2026, hoja | {"version": 2, "datos": hoja["datos"] | {"cese": ""}})
    presentar(b, 2026, 3)
    b.guardar_hoja(2026, hoja | {"version": 3})
    assert not preparar(b, 2026, 4)["por_corregir"]
    b.cierres = {}
    # una sociedad los sigue teniendo en su balance aunque deje la actividad
    b.negocio = {"nombre": "Inventos SL", "nif": "B00000018"}
    b.guardar_hoja(2026, hoja | {"version": 4, "datos": hoja["datos"] | {"forma": "sociedad"}})
    assert sorted(amortiza(2026)) == [1, 2, 3, 4]


def test_otra_tabla_que_el_año_anterior_se_avisa(tmp_path):
    """De estimación directa simplificada a normal, los ordenadores pasan del 26 al 25 %: lo de antes se recalcularía con el 25. Se
    avisa con lo que llevaba cada bien a 31 de diciembre; escrito en «Ya amortizado», el aviso se va y se sigue desde ahí."""
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    fila = {"nombre": "Servidor", "clase": "informatica", "fecha": "2026-01-01", "valor": "10000"}
    guardar_bienes(b, 0, [fila])
    presentar(b, 2026, 4)
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"datos": h["datos"] | {"metodo_irpf": "normal"}})

    def aviso():
        return [(g, x) for g, x in preparar(b, 2027, 1)["avisos"] if "otra tabla" in x]

    (gravedad, texto), = aviso()
    assert gravedad == "antes" and "Servidor, 2.600,00 €" in texto and "31-12-2026" in texto
    assert not [x for _, x in preparar(b, 2026, 4)["avisos"] if "otra tabla" in x]
    guardar_bienes(b, 1, [b.bienes["lista"][0] | {"amortizado": "2600", "amortizado_el": "2026-12-31"}])
    assert not aviso()
    assert ver_anual(b, 2027)["amortizacion"][0]["año"] == 2500 and ver_anual(b, 2027)["amortizacion"][0]["pendiente"] == 4900
