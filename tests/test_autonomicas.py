"""Deducciones autonómicas: las reglas del manual de la AEAT pasadas a datos y su cálculo, con casos hechos a mano desde el manual."""

import pytest

from facturas import autonomicas as A

AÑO = 2026


@pytest.fixture(scope="module")
def todas():
    return A.reglas(AÑO)


def persona(**k):
    d = {"conjunta": "", "nacimiento": 1990, "discapacidad": "", "hijos": [], "hijos_compartidos": True, "hijos_discapacidad": 0,
         "ascendientes_65": 0, "ascendientes_75": 0, "ascendientes_discapacidad": 0, "familia_numerosa": "", "alquiler": 0, "guarderia": 0,
         "educativos": 0, "donativos_autonomicos": 0}
    return d | k


def bases(general, ahorro=0):
    return {"0435": general, "0460": ahorro, "0500": general, "0510": ahorro}


def importes(todas, cc, d, c):
    sale, avisos = A.aplicar(todas, cc, d, c, AÑO)
    return {x["id"]: x["importe"] for x in sale}, avisos


def test_las_reglas_estan_bien_hechas(todas):
    assert todas["año"] == 2025 and len(todas["comunidades"]) == 15
    assert A.comprobar(todas) == []
    for cc, x in todas["comunidades"].items():
        assert x["calculadas"] and x["no_calculadas"], cc  # todas tienen de las dos


def test_madrid(todas):
    # nacimiento: 721,70 € por hijo nacido este año y los dos anteriores, a medias si el otro progenitor también declara
    d = persona(hijos=[(2026, 3), (2024, 5), (2015, None)], alquiler=6000)
    x, _ = importes(todas, "madrid", d, bases(25000))
    assert x["nacimiento"] == round(721.70 * 2 / 2, 2)
    # alquiler: 30 % con tope de 1.237,20 €, menores de 40 años y base de hasta 26.414,22 €
    assert x["alquiler_vivienda_habitual"] == 1237.20
    assert "alquiler_vivienda_habitual" not in importes(todas, "madrid", d, bases(27000))[0]
    assert "alquiler_vivienda_habitual" not in importes(todas, "madrid", persona(nacimiento=1980, alquiler=6000), bases(20000))[0]


def test_alternativas_del_alquiler(todas):
    # Murcia: 40 años o menos, o familia numerosa, o discapacidad del 65 %: 10 % con tope de 300 €
    mayor = persona(nacimiento=1970, alquiler=2000)
    assert "alquiler_vivienda_habitual" not in importes(todas, "murcia", mayor, bases(20000))[0]
    assert importes(todas, "murcia", mayor | {"familia_numerosa": "general"}, bases(20000))[0]["alquiler_vivienda_habitual"] == 200
    assert importes(todas, "murcia", mayor | {"discapacidad": "65"}, bases(20000))[0]["alquiler_vivienda_habitual"] == 200
    assert importes(todas, "murcia", persona(alquiler=5000), bases(20000))[0]["alquiler_vivienda_habitual"] == 300


def test_lo_mismo_no_se_suma(todas):
    # Murcia: dos deducciones del 50 % sobre los donativos; el programa solo sabe un importe: se toma una y se avisa
    x, avisos = importes(todas, "murcia", persona(donativos_autonomicos=100), bases(20000))
    assert sum(v for k, v in x.items() if k.startswith("donativos")) == 50 and any("se toma solo la mayor" in a for a in avisos)


def test_rebaja_en_linea_recta_y_edad(todas):
    # Valencia, discapacidad con 65 años o más: 197 €, entera hasta 27.000 € y bajando hasta 30.000 € de base liquidable
    d = persona(nacimiento=1955, discapacidad="33")
    assert importes(todas, "valencia", d, bases(20000))[0]["discapacidad_65"] == 197
    assert importes(todas, "valencia", d, bases(28500))[0]["discapacidad_65"] == 98.5
    assert "discapacidad_65" not in importes(todas, "valencia", d, bases(31000))[0]
    _, avisos = importes(todas, "valencia", d | {"nacimiento": None}, bases(20000))
    assert any("escribe el año de nacimiento" in a for a in avisos)


def test_partos_y_conjunta(todas):
    # Castilla-La Mancha: por parto, 100 € con un hijo y 500 € con dos
    gemelos = persona(hijos=[(2026, 4), (2026, 4)], hijos_compartidos=False)
    assert importes(todas, "castilla_la_mancha", gemelos, bases(20000))[0]["nacimiento"] == 500
    # Cataluña: 150 € en individual y 300 € en conjunta
    uno = persona(hijos=[(2026, 1)], hijos_compartidos=False)
    assert importes(todas, "cataluna", uno, bases(20000))[0]["nacimiento"] == 150
    assert importes(todas, "cataluna", uno | {"conjunta": "matrimonio"}, bases(20000))[0]["nacimiento"] == 300


def test_quitar_y_sin_comunidad(todas):
    d = persona(hijos=[(2026, 3)], hijos_compartidos=False)
    assert "nacimiento" in importes(todas, "madrid", d, bases(20000))[0]
    assert A.aplicar(todas, "madrid", d, bases(20000), AÑO, {"nacimiento"})[0] == []
    assert A.aplicar(todas, "", d, bases(20000), AÑO) == ([], [])
    assert A.no_calculadas(todas, "madrid") and A.no_calculadas(todas, "") == []


def test_monoparental(todas):
    # Murcia: 303 € a quien vive solo con sus hijos, con base imponible de hasta 35.240 €
    sola = persona(hijos=[(2018, None)], monoparental=True)
    assert importes(todas, "murcia", sola, bases(30000))[0]["monoparental"] == 303
    assert "monoparental" not in importes(todas, "murcia", sola | {"hijos": []}, bases(30000))[0]  # sin hijos, no
    assert "monoparental" not in importes(todas, "murcia", sola | {"monoparental": False}, bases(30000))[0]
    assert "monoparental" not in importes(todas, "murcia", sola, bases(36000))[0]
    # Andalucía: 100 € y otros 100 € por cada ascendiente de más de 75 años que viva con ellos
    x, _ = importes(todas, "andalucia", sola | {"ascendientes_75": 1}, bases(30000))
    assert (x["monoparental"], x["monoparental_ascendientes"]) == (100, 100)


def test_limite_de_renta_menos_el_minimo(todas):
    # Castilla y León, alquiler de jóvenes: (0435 + 0460 − 0520) de hasta 18.900 €: 20 % con tope de 459 €
    joven = persona(nacimiento=1995, alquiler=3000)
    c = bases(20000) | {"0520": 3000}
    assert importes(todas, "castilla_y_leon", joven, c)[0]["alquiler_jovenes"] == 459
    assert "alquiler_jovenes" not in importes(todas, "castilla_y_leon", joven, c | {"0520": 1000})[0]


def test_cataluna_monoparental(todas):
    uno = persona(hijos=[(2026, 1)], hijos_compartidos=False)
    assert importes(todas, "cataluna", uno | {"monoparental": True}, bases(20000))[0]["nacimiento"] == 300


def test_asturias_libros_de_texto_en_familia_numerosa(todas):
    """El tope por hijo de las familias numerosas (75 € en individual, 150 € en conjunta) estaba en los datos y no se leía: salía el de
    la renta que tocara (aquí, 25 € por hijo)."""
    d = persona(hijos=[(2014, None), (2016, None), (2018, None)], educativos=600, hijos_compartidos=False)
    numerosa = d | {"familia_numerosa": "general"}
    assert importes(todas, "asturias", d, bases(20000))[0]["libros_material_escolar"] == 75
    assert importes(todas, "asturias", numerosa, bases(20000))[0]["libros_material_escolar"] == 225
    assert importes(todas, "asturias", numerosa | {"conjunta": "monoparental"}, bases(20000))[0]["libros_material_escolar"] == 450
