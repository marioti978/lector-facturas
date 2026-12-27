"""Renta (modelo 100): escalas, mínimos, reducciones del art. 32 y la estimación de la cuota. El año entero de un perfil, calculado a mano,
en tests/casos/profesional (apartado «Renta de 2026» de su CALCULO.md)."""

import shutil
import sys

import pytest

from facturas import renta as R
from facturas.bandeja import Bandeja
from facturas.cuentas import Viejo, guardar_renta, ver_anual
from medicion.casos import CASOS, _modulo

sys.path.insert(0, str(CASOS))
T = R.tablas(2026)


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("profesional")
    _modulo("profesional").crear(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    return Bandeja(shutil.copytree(molde, tmp_path / "profesional"))


def _con(b, **datos):
    guardar_renta(
        b,
        2026,
        b.hoja(2026)["version"],
        {"comunidad": "madrid", "nacimiento": "1980", "hijos": "2015, 2024"} | datos,
    )
    return R.calcular(b, 2026)


def test_escalas_cuadran_con_las_tablas_oficiales():
    # la cuota íntegra de cada tramo, como sale en la ley (art. 63) y en el Manual de Renta
    assert (
        R.escala(60000, T["estatal"]["general"]) == 8950.75
        and R.escala(300000, T["estatal"]["general"]) == 62950.75
    )
    assert R.escala(50000, T["estatal"]["ahorro"]) == 5190
    assert R.escala(57320.40, T["comunidades"]["madrid"]["escala"]) == 7651.10
    assert R.escala(200000, T["comunidades"]["valencia"]["escala"]) == 47114
    assert len(T["comunidades"]) == 15 and "pais_vasco" not in T["comunidades"]
    for k, c in T["comunidades"].items():
        assert c["escala"][-1][0] is None and all(
            a[0] < b[0] for a, b in zip(c["escala"], c["escala"][1:-1])
        ), k


def test_minimo_personal_y_familiar():
    d, _ = R.leer(
        {
            "nacimiento": "1950",
            "hijos": "2000, 2010, 2012, 2015, 2025",
            "hijos_compartidos": "no",
            "ascendientes_75": "1",
            "discapacidad": "33",
            "asistencia": "si",
        },
        2026,
        T,
    )
    m = R.minimo(d, 2026, T["minimos"], 76)
    assert m["contribuyente"] == 5550 + 1150 + 1400
    assert (
        m["descendientes"] == 2400 + 2700 + 4000 + 4500 + 2800
    )  # el de 2000 tiene 26 años: no cuenta
    assert m["ascendientes"] == 1150 + 1400 and m["discapacidad"] == 3000 + 3000


def test_el_minimo_que_no_cabe_va_al_ahorro():
    # base general 4.000 y mínimo 5.550: la general sale a cero y los 1.550 que sobran se restan en la del ahorro
    total, g, a = R._cuotas(
        4000, 10000, 5550, T["estatal"]["general"], T["estatal"]["ahorro"]
    )
    assert (
        g == 0
        and a == round(R.escala(10000, T["estatal"]["ahorro"]) - 1550 * 0.095, 2)
        and total == a
    )


def test_reduccion_rentas_bajas_y_dependiente(b):
    r = _con(b)
    assert r["d1"]["0233"] == 155.71 and r["d1"]["0232"] == 0
    r = _con(b, dependiente="si")
    # sin difícil justificación (art. 32.2.2.º a): rendimiento 12.906,16; 2.000 + 6.498 por no pasar de 14.047,5
    assert (
        r["d1"]["0222"] == 0
        and r["d1"]["0232"] == 8498
        and r["d1"]["0233"] == 0
        and r["d1"]["0235"] == round(12906.16 - 8498, 2)
    )
    assert any(
        "30 % de los ingresos" in a for a in r["avisos"]
    )  # 7.893,84 de gastos sobre 20.800 de ingresos
    r = _con(
        b, otros_general="10.000"
    )  # con un sueldo, las rentas pasan de 12.000: sin reducción
    assert r["d1"]["0233"] == 0 and r["cuota"]["0435"] == round(11615.54 + 10000, 2)


def test_inicio_de_actividad(b):
    r = _con(b, inicio="primero")
    assert r["d1"]["0234"] == round((11615.54 - 155.71) * 0.20, 2)


def test_sin_comunidad_no_estima(b):
    guardar_renta(b, 2026, b.hoja(2026)["version"], {})
    r = R.calcular(b, 2026)
    assert r["cuota"] is None and r["faltan"] and r["d1"]["0235"] == 11459.83


def test_pantalla_y_version(b):
    v = ver_anual(b, 2026)
    assert v["renta"]["cuota"] and v["renta"]["actividad"][0]["casilla"] == "0171"
    with pytest.raises(Viejo):
        guardar_renta(b, 2026, v["hoja_version"] - 1, {"comunidad": "galicia"})
    guardar_renta(b, 2026, v["hoja_version"], {"comunidad": "galicia", "nada": "x"})
    assert b.hoja(2026)["renta"] == {"comunidad": "galicia"}


def test_errores_de_lo_escrito():
    d, e = R.leer(
        {
            "comunidad": "navarra",
            "nacimiento": "ayer",
            "hijos": "2015, mucho",
            "otros_general": "abc",
        },
        2026,
        T,
    )
    assert {x["campo"] for x in e} == {
        "comunidad",
        "nacimiento",
        "hijos",
        "otros_general",
    } and d["hijos"] == [(2015, None)]


def test_maternidad_por_meses(b):
    r = _con(b, madre="si", hijos="2015, 2024-05-10", guarderia="1.500")
    assert r["cuota"]["maternidad"] == 1200 + 1000  # el de 2024 es menor de 3 todo 2026; la guardería, hasta 1.000
    r = _con(b, madre="si", hijos="2023-05-10", guarderia="600")
    assert r["cuota"]["maternidad"] == round(400 + 1000 * 4 / 12, 2)  # cumple 3 en mayo: enero a abril
    assert r["cuota"]["0670"] == round(r["cuota"]["0610"] - r["cuota"]["maternidad"], 2)
    r = _con(b, madre="si", hijos="2023")  # sin el mes no se puede contar: no se deduce y se avisa
    assert r["cuota"]["maternidad"] == 0 and any("fecha de nacimiento" in a for a in r["avisos"])
    r = _con(b, madre="si", hijos="2024-05-10", anticipada="si")
    assert r["cuota"]["maternidad"] == 1200 and r["cuota"]["0670"] == r["cuota"]["0610"]


def test_familia_numerosa(b):
    r = _con(b, familia_numerosa="general", fn_de_mas="1")  # hijos compartidos: la mitad de 1.200 + 600
    assert r["cuota"]["familia"] == 900
    r = _con(b, familia_numerosa="especial", hijos_compartidos="no")
    assert r["cuota"]["familia"] == 2400


def test_donativos_y_planes(b):
    r = _con(b, donativos="1.000", donativos_recurrentes="300")
    # 250 al 80 %; de los 750 restantes, el 30 % (lo recurrente) al 45 % y el resto al 40 %
    assert r["cuota"]["donativos"] == round(200 + 225 * 0.45 + 525 * 0.40, 2) and r["cuota"]["0595"] == 0
    r = _con(b, planes="2.000")
    assert r["cuota"]["planes"] == 1500 and r["cuota"]["0500"] == round(11459.83 - 1500, 2) and any("cinco siguientes" in a for a in r["avisos"])
    r = _con(b, planes="1.000", planes_autonomo="3.000")
    # el 30 % manda, y es del rendimiento neto antes de la reducción del art. 32.2.3.º (11.615,54; reducido, 11.459,83)
    assert r["d1"]["0231"] == 11615.54 and r["cuota"]["planes"] == round(11615.54 * 0.30, 2)


def test_conjunta_con_el_conyuge(b):
    r = _con(b, conjunta="matrimonio", conyuge_nacimiento="1979", conyuge_general="9.000", conyuge_retenciones="500")
    c = r["cuota"]
    assert r["d1"]["0233"] == 0  # las rentas de los dos pasan de 12.000
    assert c["conjunta"] == 3400 and c["0500"] == round(11615.54 + 9000 - 3400, 2)
    assert c["0519"] == 5550 + 2400 + 2700 + 2800 and c["0520"] == round(5956.65 + 2575.85 + 2897.83 + 3005.16, 2)  # hijos sin repartir
    assert (c["0545"], c["0546"]) == (451.86, 297.46)
    # Madrid, nacimiento: el hijo de 2024, entero en la conjunta (721,70 €), se come la cuota autonómica
    assert c["autonomicas"] == 721.70 and c["0571"] == 0
    assert c["0610"] == round(451.86 - 2070 - 500 - 253.11, 2)


def test_el_agente_la_consulta(b, tmp_path):
    from facturas.despacho import Despacho
    from facturas.mcp import Servidor

    _con(b)
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("abogada", b.carpeta)
    s = Servidor(d)
    r = s.renta({"cliente": "abogada", "año": 2026})
    assert {c["casilla"]: c["importe"] for c in r["cuota"]}["0670"] == -2136.93 and r["actividad"][0]["casilla"] == "0171"
    # las deducciones autonómicas calculadas van en la cuota: el agente las ve con su norma, y la nota no dice lo contrario
    assert r["autonomicas"] and all(x["importe"] > 0 and x["norma"] for x in r["autonomicas"]) and isinstance(r["no_calculadas"], list)
    assert "sin deducciones autonómicas" not in r["nota"] and "ya restadas de la cuota" in " ".join(r["nota"].split())


def test_lo_que_entra_con_los_cuatro_trimestres_presentados_es_gasto_del_año(b):
    """El 130 del 4.º trimestre se presenta en enero y la renta se prepara en primavera: un bien que se da de alta entonces, o una
    factura de diciembre que se aprueba en febrero, ya no caben en ningún 130, pero son gasto del año. Antes se perdían sin aviso."""
    from comun import ubl

    from facturas.cuentas import guardar_bienes, preparar, presentar

    antes = R.calcular(b, 2026)
    presentar(b, 2026, 4)
    presentado = preparar(b, 2026, 4)
    assert sorted(presentado["hecho"]) == [1, 2, 3, 4]
    guardar_bienes(b, b.bienes["version"], b.bienes["lista"] + [
        {"nombre": "Mobiliario del despacho", "clase": "mobiliario", "fecha": "2026-03-01", "valor": "6000", "porcentaje": "", "afecto": "100"}])
    (b.carpeta / "900 Formación Inventada SL FI-99.xml").write_text(
        ubl("Formación Inventada SL", "B00001131", b.negocio["nombre"], b.negocio["nif"], "FI-99", "2026-12-20", [("Curso", 2000, 21)]), encoding="utf-8")
    b.meter_electronicas()
    for x in b.todas():
        if "FI-99" in x["fichero"]:
            b.decidir(x["id"], "aprobada", x["datos"])
    p = preparar(b, 2026, 4)
    assert [(x["t"], x["gasto"]) for x in p["tardios"]] == [(5, 2000), (5, 50.96), (5, 149.59), (5, 151.23), (5, 151.23)]  # 6.000 al 10 %, por días
    assert not [x for x in p["gastos"] if x["t"] > 4]
    assert [(m303["46"], m130["02"], m130["19"]) for m303, m130 in p["modelos"]] == [(m303["46"], m130["02"], m130["19"]) for m303, m130 in presentado["modelos"]]
    despues = R.calcular(b, 2026, p)
    assert despues["d1"]["0208"] == round(antes["d1"]["0208"] + 503.01, 2)  # la amortización
    assert despues["d1"]["0218"] == round(antes["d1"]["0218"] + 503.01 + 2000, 2)
    aviso = next(x for x in despues["avisos"] if "cuatro trimestres ya presentados" in x)
    assert "2.503,01 €" in aviso and "Amortización: Mobiliario del despacho" in aviso and "FI-99" in aviso
    # los modelos del año no cambian: ni el 130 ni el 303 presentados salen distintos, ni el 390 lleva ese IVA
    assert not [x for _, x in p["avisos"] if "sale distinto" in x]
    assert any("FI-99" in x and "cuenta en la renta" in x for _, x in preparar(b, 2027, 1)["avisos"])


def test_hijo_con_discapacidad_de_25_o_mas_y_conyuge_con_discapacidad(b):
    """Art. 58.1: da mínimo el descendiente «menor de veinticinco años o con discapacidad cualquiera que sea su edad» (antes, con 25 o
    más, nunca). Art. 81 bis.1.d: la deducción por cónyuge con discapacidad no se pierde por tener además un hijo con discapacidad."""
    suyos = {"hijos_compartidos": "no"}  # sin repartir con el otro progenitor
    base = _con(b, hijos="1996", **suyos)  # 30 años, sin discapacidad: no cuenta
    assert base["minimo"]["estatal"]["descendientes"] == 0
    r = _con(b, hijos="1996", hijos_discapacidad="1", **suyos)
    assert r["minimo"]["estatal"]["descendientes"] == 2400 + 3000
    assert any("nacido en 1996" in x for x in r["avisos"]) and any("65 % o más" in x for x in r["avisos"])
    menor = _con(b, hijos="2015", hijos_discapacidad="1", **suyos)
    assert menor["minimo"]["estatal"]["descendientes"] == 2400 + 3000 and not any("nacido en" in x for x in menor["avisos"])
    # dos de 25 o más y uno solo con discapacidad: cuenta uno (el más joven), y se dice cuál
    dos = _con(b, hijos="1990, 1996", hijos_discapacidad="1", **suyos)
    assert dos["minimo"]["estatal"]["descendientes"] == 2400 + 3000 and any("nacido en 1996" in x for x in dos["avisos"])
    solo = _con(b, conyuge_discapacidad_cargo="si", hijos="")["cuota"]["familia"]
    los_dos = _con(b, conyuge_discapacidad_cargo="si", hijos="2015", hijos_discapacidad="1", **suyos)["cuota"]["familia"]
    assert (solo, menor["cuota"]["familia"], los_dos) == (1200, 1200, 2400)


def test_la_deduccion_del_ascendiente_con_dos_hijos_se_avisa(b):
    """Art. 81 bis.1.c, segunda parte: no se calcula (no se sabe si hay anualidades por alimentos), pero se dice."""
    assert any("art. 81 bis.1.c" in x for x in _con(b, hijos="2015, 2018", monoparental="si", hijos_compartidos="no")["avisos"])
    assert not any("art. 81 bis.1.c" in x for x in _con(b, hijos="2015, 2018")["avisos"])
    assert not any("art. 81 bis.1.c" in x for x in _con(b, hijos="2015", monoparental="si")["avisos"])


def test_la_rioja_sube_el_minimo_por_discapacidad_de_los_hijos(b):
    """Art. 31 bis de la Ley 10/2017 de La Rioja: 3.300 € en el tramo autonómico (el dato estaba en la nota del fichero y no se leía)."""
    r = _con(b, comunidad="rioja", hijos="2015", hijos_discapacidad="1", hijos_compartidos="no")
    assert r["minimo"]["estatal"]["descendientes"] == 2400 + 3000 and r["minimo"]["autonomico"]["descendientes"] == 2400 + 3300


def test_guarderia_por_meses_completos(b):
    """El incremento por guardería (art. 81.2) es de 83,33 € por cada mes completo de guardería, no por cada mes con menos de 3 años:
    quien entra en septiembre tiene 4 meses, no 12. Sin escribir los meses se cuentan todos, y se dice."""
    todo = _con(b, hijos="2024-05-10", madre="si", guarderia="1.200")
    assert todo["cuota"]["maternidad"] == 1200 + 1000 and any("mes completo de guardería" in x for x in todo["avisos"])
    cuatro = _con(b, hijos="2024-05-10", madre="si", guarderia="1.200", guarderia_meses="4")
    assert cuatro["cuota"]["maternidad"] == round(1200 + 1000 * 4 / 12, 2) and not any("mes completo de guardería" in x for x in cuatro["avisos"])
    assert _con(b, hijos="2024-05-10", madre="si", guarderia="1.200", guarderia_meses="40")["cuota"]["maternidad"] == 2200  # no más que los que tuvo menos de 3
    assert _con(b, hijos="2024-05-10", madre="si", guarderia="1.200", guarderia_meses="x")["errores"]


def test_el_limite_de_las_cotizaciones_es_de_cada_progenitor():
    """Art. 81 bis y 60 bis del Reglamento: con el otro progenitor la deducción va a medias, y el límite de las cotizaciones es el de
    cada uno contra su mitad. Antes se partía por dos después de toparla: con 960 € de cuotas (tarifa plana), 480 € donde tocan 600."""
    x = T["deducciones"]
    d = {"madre": False, "hijos": [], "guarderia": 0, "guarderia_meses": None, "hijos_discapacidad": 1, "ascendientes_discapacidad": 0,
         "familia_numerosa": "", "fn_de_mas": 0, "conyuge_discapacidad_cargo": False, "anticipada": False, "hijos_compartidos": True}
    assert R._cuota_diferencial(d, 2026, x, 960, [])[1] == 600
    assert R._cuota_diferencial(d, 2026, x, 400, [])[1] == 400
    assert R._cuota_diferencial(d | {"hijos_compartidos": False}, 2026, x, 960, [])[1] == 960
    assert R._cuota_diferencial(d | {"hijos_compartidos": False}, 2026, x, 5000, [])[1] == 1200
    numerosa = d | {"hijos_discapacidad": 0, "familia_numerosa": "especial", "fn_de_mas": 1}
    assert R._cuota_diferencial(numerosa, 2026, x, 960, [])[1] == 600 + (1200 + 600) / 2


def test_en_modulos_sin_actividad_no_hay_renta(b):
    """Con «módulos» elegido y sin una actividad de las que se calculan, la renta salía como estimación directa (todos los gastos y un
    rendimiento negativo), sin decir nada."""
    import pytest

    from facturas.cuentas import ver_anual

    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"metodo_irpf": "modulos", "regimen_iva": "simplificado"}})
    with pytest.raises(ValueError, match="«Módulos»"):
        R.calcular(b, 2026)
    v = ver_anual(b, 2026)
    assert v["renta"] is None and v["sin_renta"].startswith("No se puede preparar: en módulos")


def test_el_agente_no_ve_los_datos_de_salud(b, tmp_path):
    """Lo que ve el agente va a su proveedor de IA: de la renta le llegaban la discapacidad de quien la hace y la de su hijo, con el año en que nació (art. 9 del RGPD)."""
    import json

    from facturas.despacho import Despacho
    from facturas.mcp import Servidor

    guardar_renta(b, 2026, b.hoja(2026)["version"], {"comunidad": "canarias", "nacimiento": "1970", "discapacidad": "33", "hijos": "1998, 2015", "hijos_discapacidad": "1", "ascendientes_65": "1",
                                                     "ascendientes_discapacidad": "1"})
    suya = ver_anual(b, 2026)["renta"]
    d = Despacho(tmp_path / "d.json")
    d.alta("abogada", b.carpeta)
    r = Servidor(d).renta({"cliente": "abogada", "año": 2026})
    dicho = json.dumps({k: v for k, v in r.items() if k not in ("no_calculadas", "nota", "cuota")}, ensure_ascii=False)  # la lista de todas las de la comunidad es igual para cualquiera
    assert any("nacido en 1998" in x for x in suya["avisos"]) and suya["minimo"]["estatal"]["discapacidad"] and any("discapacidad" in x["nombre"] for x in suya["autonomicas"])  # la persona, sí
    assert not any(x in dicho.lower() for x in ("discapaci", "1998", "enferm")) and "datos personales (" in dicho
    assert r["minimo"] == {k: {"total": x["total"]} for k, x in suya["minimo"].items()} and [x["importe"] for x in r["autonomicas"]] == [x["importe"] for x in suya["autonomicas"]]
    assert {c["casilla"]: c["importe"] for c in r["cuota"]} == {c["casilla"]: c["importe"] for c in suya["cuota"]}  # y las cuentas, las mismas
