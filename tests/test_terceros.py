import pytest

from facturas.anual import errores_347, fichero_347
from facturas.bandeja import Bandeja
from facturas.cuentas import Viejo, anual, fichero_informativa, guardar_terceros, ver_anual
from facturas.ejemplo import crear as ejemplo
from facturas.terceros import junto_al_nif, propuestas

from test_pantalla import b, meter, pedir  # noqa: F401

DECLARANTE = {"nif": "00000001R", "nombre": "Ejemplo Inventado, Ana", "telefono": "600 000 000", "contacto": "Ana"}
TERCEROS = [{"nif": "B00000018", "nombre": "Panadería Ñandú, S.L.", "clave": "A", "provincia": "17", "total": 3080.5, "trimestres": [770, 770.5, 770, 770]},
            {"nif": "B00000042", "nombre": "Máquinas SA", "clave": "B", "provincia": "08", "total": 5500, "trimestres": [5500, 0, 0, 0]}]


def test_provincia_por_el_codigo_postal():
    bar = "BAR DE EJEMPLO / C/ Inventada, 1 / 17190 Salt (Girona) / NIF 00000001R"
    pan = "PANADERIA INVENTADA SL / Pol. Ficticio, 3 / 17460 Celrà / CIF B-00000018 / " + bar
    vecino = "OTRO SL / B00000026 / C/ Mayor 2 - 17190 Salt / " + bar + " / Producto 28240         Media docena"
    lejos = "TOSTADORES / 08001 Barcelona / " + bar
    filas = [("B00000018", pan, "")] * 2 + [("B00000026", vecino, ""), ("B00000059", lejos, ""), ("B00000067", bar, "46001")]
    assert junto_al_nif("B00000018", pan) == "17460"
    # el del negocio sale en todas; aun así vale si está junto al NIF del proveedor. La electrónica manda
    assert propuestas(filas) == {"B00000018": "17", "B00000026": "17", "B00000059": "08", "B00000067": "46"}


def test_fichero_347(tmp_path):
    crudo = fichero_347(2026, DECLARANTE, TERCEROS)
    t = crudo.decode("latin-1")
    r = [t[i:i + 500] for i in range(0, len(t), 500)]
    assert len(crudo) == 1500 and [x[0] for x in r] == ["1", "2", "2"]
    assert r[0][:17] == "1347202600000001R" and r[0][17:57].rstrip() == "EJEMPLO INVENTADO ANA" and r[0][57:67] == "T600000000"
    assert r[0][135:144] == "000000002" and r[0][144:160] == " 000000000858050"
    # el contacto, escrito como «Apellidos, Nombre», va sin la coma, como en el 190 y el 180 (aquí se quedaba)
    assert fichero_347(2026, DECLARANTE | {"contacto": "Inventada, Ana"}, TERCEROS).decode("latin-1")[67:107].rstrip() == "INVENTADA ANA"
    assert r[1][17:26] == "B00000018" and r[1][35:75].rstrip() == "PANADERIA ÑANDU, S.L." and r[1][75:82] == "D17   A"
    assert r[1][82:98] == " 000000000308050" and r[1][135:151] == " 000000000077000" and r[1][167:183] == " 000000000077050"
    assert r[1][284:305] == "0" * 21 and r[1][305:].strip() == ""
    from medicion.anuales import declarados_347  # el mismo lector que compara con lo presentado
    (tmp_path / "x.347").write_bytes(crudo)
    assert declarados_347(tmp_path / "x.347") == {("B00000018", "A"): {"total": 3080.5, "trimestres": [770, 770.5, 770, 770]},
                                                  ("B00000042", "B"): {"total": 5500, "trimestres": [5500, 0, 0, 0]}}
    assert errores_347(DECLARANTE, TERCEROS) == []
    assert len(errores_347({**DECLARANTE, "telefono": "12"}, [{**TERCEROS[0], "provincia": ""}])) == 2


def test_en_la_carpeta(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    h = b.hoja(2026)
    h["ingresos"] = {"1": [{"fecha": "2026-01-31", "numero": "1", "hasta": "", "nif": "B00000042", "nombre": "Máquinas SA", "base": "5000", "tipo": "10",
                            "cuota": "", "retencion": ""}]}
    b.guardar_hoja(2026, h)
    assert anual(b, 2026)["347"][0]["provincia"] == ""  # de un cliente no hay facturas de las que sacarla
    f, mal = fichero_informativa(b, 2026, "347")
    assert f is None and any("provincia" in m for m in mal) and any("teléfono" in m for m in mal)
    guardar_terceros(b, 0, {"B00000042": "08", "X": "99"}, {"nombre": "Ejemplo Bar", "telefono": "600000000", "contacto": "Ana"})
    with pytest.raises(Viejo):
        guardar_terceros(b, 0, {}, {})
    assert b.terceros["provincias"] == {"B00000042": "08"}
    v = ver_anual(b, 2026)
    assert v["terceros"][0]["provincia"] == "08" and not v["terceros"][0]["propuesta"] and v["errores_347"] == []
    f, mal = fichero_informativa(b, 2026, "347")
    assert not mal and f.read_bytes()[75 + 500:78 + 500] == b"D08"
    # si luego falta algo (otro que pasa de 3.005,06 € y no tiene provincia), el fichero de antes no se queda: ya no corresponde
    h = b.hoja(2026)
    h["ingresos"]["1"].append({"fecha": "2026-02-28", "numero": "2", "hasta": "", "nif": "B00000018", "nombre": "Otra SL", "base": "4000", "tipo": "10",
                               "cuota": "", "retencion": ""})
    b.guardar_hoja(2026, h)
    nada, mal = fichero_informativa(b, 2026, "347")
    assert nada is None and not f.exists() and any("provincia" in m for m in mal) and "Se ha quitado de la carpeta 2026_347.347" in mal[-1]


def test_servidor(b, pedir):  # noqa: F811
    meter(b, "uno")
    r = pedir("GET", "/api/anual/2026")[1]
    assert r["errores_347"] == [] and r["terceros_version"] == 0
    assert pedir("POST", "/api/anual/fichero347", {"año": 2026})[0] == 409  # no hay nada que declarar
    ok = pedir("POST", "/api/anual/terceros", {"año": 2026, "version": 0, "provincias": {}, "declarante": {"telefono": "600000000"}})
    assert ok[0] == 200 and ok[1]["declarante"]["telefono"] == "600000000"
    assert pedir("POST", "/api/anual/terceros", {"año": 2026, "version": 0, "provincias": {}, "declarante": {}})[0] == 409
    assert pedir("POST", "/api/anual/terceros", {"año": 2026, "version": 1, "provincias": [], "declarante": {}})[0] == 400
    ok = pedir("POST", "/api/anual/terceros", {"año": 2026, "version": 1, "provincias": {}, "declarante": {}, "locales": {"B00000026": True, "X": "si"}})
    assert ok[0] == 200 and ok[1]["locales"] == {"B00000026": True}
    ok = pedir("POST", "/api/anual/terceros", {"año": 2026, "version": 2, "provincias": {}, "declarante": {}})  # sin «locales»: se quedan
    assert ok[1]["locales"] == {"B00000026": True}


def test_las_provincias_de_otros_años_no_se_borran(tmp_path):
    """Las provincias son de todos los años y la pantalla manda solo las de los declarados del año que enseña: guardar el teléfono
    desde 2027 borraba las de 2026 y su fichero dejaba de salir."""
    b = Bandeja(tmp_path)
    guardar_terceros(b, 0, {"B00000042": "08", "B00000018": "28"}, {"nombre": "Ejemplo Bar"})
    guardar_terceros(b, 1, {"B00000026": "46"}, {"nombre": "Ejemplo Bar", "telefono": "600000000"})  # desde otro año: otros declarados
    assert b.terceros["provincias"] == {"B00000042": "08", "B00000018": "28", "B00000026": "46"}
    guardar_terceros(b, 2, {"B00000018": "", "B00000026": "17"}, {})  # la que se deja en «Elige…» se quita; la otra se cambia
    assert b.terceros["provincias"] == {"B00000042": "08", "B00000026": "17"}
