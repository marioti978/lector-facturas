"""El cambio de año: un año sin nada escrito empieza como acabó el anterior (`empezar`, `cuentas._del_año_anterior`)."""
import re
from datetime import date

import pytest

from facturas import empezar, niveles
from facturas.bandeja import Bandeja
from facturas.cuentas import guardar, preparar, presentar, ver
from facturas.ejemplo import crear as ejemplo

VACIO = {"ingresos": [], "otros": [], "tratos": {}, "datos": {}}
VENTA = {"fecha": "2026-12-31", "numero": "", "hasta": "", "nif": "", "nombre": "", "base": "100", "tipo": "21", "cuota": "", "retencion": ""}


@pytest.fixture
def b(tmp_path):
    ejemplo(tmp_path)
    return Bandeja(tmp_path)


def test_un_año_nuevo_sigue_como_el_anterior(b):
    """El 1 de enero todo volvía a «Régimen general» y sin tipo de gasto para ningún proveedor. Ahora sigue lo que el negocio es; los
    importes, lo que se opta cada año y lo de una sola factura, no. Nada se guarda hasta que se escribe algo, y entonces, entero."""
    b.guardar_hoja(2026, {"version": 7, "ingresos": {"4": [VENTA]}, "otros": {},
                          "tratos": {"B00000018": {"concepto": "G01", "iva": "", "gasto": "", "base": ""}, "B00000018|F1": {"concepto": "INV", "iva": "", "gasto": "", "base": ""}},
                          "datos": {"epigrafe": "673.2", "regimen_iva": "recargo", "metodo_irpf": "normal", "pendiente": "300", "beneficio_anterior": "9000",
                                    "devolucion": "ES9121000418450200051332", "existencias_finales": "50"},
                          "caja": {"recibida:x": "2026-12-01"}, "apertura": [{"cuenta": "572", "debe": "1", "haber": ""}]})
    h = b.hoja(2027)
    assert h == {"version": 0, "ingresos": {}, "otros": {}, "tratos": {"B00000018": {"concepto": "G01", "iva": "", "gasto": "", "base": ""}},
                 "datos": {"epigrafe": "673.2", "regimen_iva": "recargo", "metodo_irpf": "normal"}, "heredada": 2026}
    assert b.hoja(2025) == empezar.vacia() and not (b.datos / "apuntes-2027.json").exists()  # hacia atrás no se inventa nada
    p = preparar(b, 2027, 1)
    assert p["datos"]["recargo"] and p["datos"]["normal"]
    aviso, = [x for g, x in p["avisos"] if x.startswith("2027 empieza con los datos de 2026") and g == "ojo"]
    assert "epígrafe 673.2" in aviso and "«Recargo de equivalencia (comercio minorista)»" in aviso and "el tipo de gasto de 1 proveedor." in aviso
    # se guarda con lo primero que se escriba (también desde otra pantalla) y desde ahí es suyo: lo que cambie 2026 ya no le llega
    guardar(b, 2027, 1, 0, VACIO | {"datos": h["datos"], "tratos": h["tratos"], "ingresos": [{"fecha": "2027-01-31", "base": "10", "tipo": "21"}]})
    assert b.hoja(2027)["version"] == 1 and b.hoja(2027)["datos"]["regimen_iva"] == "recargo"
    assert [x for _, x in preparar(b, 2027, 1)["avisos"] if "2027 empieza con" in x]  # se sigue diciendo mientras nadie toque los datos
    guardar(b, 2027, 1, 1, VACIO | {"datos": h["datos"] | {"regimen_iva": ""}, "tratos": h["tratos"]})
    assert not [x for _, x in preparar(b, 2027, 1)["avisos"] if "2027 empieza con" in x]
    assert not preparar(b, 2027, 1)["datos"]["recargo"] and preparar(b, 2026, 1)["datos"]["recargo"]


@pytest.mark.parametrize("datos, clave", [({"regimen_iva": "recargo"}, "18"), ({"criterio_caja": "si"}, "07"), ({}, "01")])
def test_la_primera_factura_del_año_lleva_su_clave_de_regimen(tmp_path, datos, clave):
    """En enero, sin haber escrito nada del año nuevo, lo emitido salía con la clave 01 (y sin la mención del criterio de caja): el
    registro VERI*FACTU no se puede cambiar después."""
    from facturas.emitir import Emision

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Tienda de Ejemplo", "nif": "00000001R"}
    b.guardar_hoja(2025, empezar.vacia() | {"version": 1, "datos": datos | {"epigrafe": "659.4"}})
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 10, "tipo": 21}]}, date(2026, 1, 2))
    assert f"<sf:ClaveRegimen>{clave}</sf:ClaveRegimen>" in e.pendientes()[-1]["xml"]


def test_lo_que_era_de_este_año_es_lo_del_anterior():
    """Módulos, renta y sociedad: lo que cuenta de un año para el siguiente pasa a su casilla, y solo una vez."""
    antes = {"datos": {"forma": "sociedad", "capital": "3.000", "plantilla": "4,5", "plantilla_antes": "3", "sii": "7", "prorrata": "general",
                       "prorrata_cambio": "optar", "bases_negativas": "900"},
             "modulos": {"epigrafe": "673.2", "poblacion": "9000", "alta": "", "personas": "2", "personas_antes": "1", "asalariados_antes": "0,5",
                         "temporada": "120", "dias1": "0", "dias2": "50", "dias3": "70", "dias4": "", "empleo": "10", "inicio": "2025",
                         "enero": {"personal asalariado": "1", "personal no asalariado": "1", "mesas": "6"}, "media": {"personal asalariado": "1,25"}},
             "renta": {"comunidad": "09", "nacimiento": "1980-05-01", "hijos": "2015-02-03", "trabajo": "12000", "planes": "500", "inicio": "primero"},
             "deposito": {"domicilio": "Calle Falsa, 1", "fijos": "3", "titulares": [{"nombre": "Ana Inventada"}], "actualizacion": "2"}}
    h = empezar.desde(antes, 2026)
    assert h["datos"] == {"forma": "sociedad", "capital": "3.000", "prorrata": "especial", "sii": "1", "plantilla_antes": "4,5"}
    assert h["modulos"] == {"epigrafe": "673.2", "poblacion": "9000", "temporada": "120", "inicio": "2025", "personas_antes": "2", "dias_antes": "120",
                            "asalariados_antes": "1,25"}
    assert h["renta"] == {"comunidad": "09", "nacimiento": "1980-05-01", "hijos": "2015-02-03", "inicio": "segundo"}
    assert h["deposito"] == {"domicilio": "Calle Falsa, 1", "titulares": [{"nombre": "Ana Inventada"}]}
    dos = empezar.desde(h, 2026)  # dos años después: la plantilla y las personas de hace dos años no son las del anterior
    assert "plantilla_antes" not in dos["datos"] and not {"personas_antes", "dias_antes", "asalariados_antes"} & set(dos["modulos"])
    assert "inicio" not in dos["renta"] and dos["modulos"]["inicio"] == "2025" and dos["heredada"] == 2026
    # empezó a mitad de año: el año de alta es el de inicio y la media la escribe quien la sabe; si cesó, no hay nada que seguir
    m = antes["modulos"] | {"alta": "2026-05-01", "inicio": ""}
    assert empezar.desde({"modulos": m}, 2026)["modulos"]["inicio"] == "2026" and "asalariados_antes" not in empezar.desde({"modulos": m}, 2026)["modulos"]
    cerrado = empezar.desde({"modulos": m | {"baja": "2026-10-31"}}, 2026)  # solo queda qué día cerró
    assert cerrado == empezar.vacia() | {"datos": {"cese": "2026-10-31"}, "heredada": 2026}
    # las unidades se ofrecen, no se ponen: las de 1 de enero o, de temporada, las medias
    assert empezar.unidades_de_antes(antes) == {"personal asalariado": "1,25", "personal no asalariado": "1", "mesas": "6"}
    assert empezar.unidades_de_antes({"modulos": antes["modulos"] | {"temporada": ""}})["personal asalariado"] == "1"
    assert empezar.unidades_de_antes({}) == {}


def test_varios_años_sin_escribir_nada(b):
    b.guardar_hoja(2024, empezar.vacia() | {"version": 1, "datos": {"epigrafe": "673.2", "plantilla": "4"}})
    assert b.hoja(2025)["datos"] == {"epigrafe": "673.2", "plantilla_antes": "4"}
    assert b.hoja(2027)["datos"] == {"epigrafe": "673.2"} and b.hoja(2027)["heredada"] == 2024
    assert b.hoja(2999)["datos"] == {"epigrafe": "673.2"}  # una fecha mal escrita no recorre mil años


def test_el_beneficio_del_año_anterior_sale_de_su_130(b):
    """La rebaja de la casilla 13 (beneficio de 12.000 € o menos) se perdía si nadie escribía el beneficio: está en el 130 del 4.º."""
    guardar(b, 2026, 4, 0, VACIO | {"ingresos": [{"fecha": "2026-12-31", "base": "12000", "tipo": "10"}], "datos": {"epigrafe": "673.2"}})
    presentar(b, 2026, 4)
    beneficio = b.cierres[2026][4]["130"]["03"]
    assert 9000 < beneficio <= 12000
    p = preparar(b, 2027, 1)
    rebaja = 75 if beneficio <= 10000 else 50 if beneficio <= 11000 else 25
    assert p["solos"]["beneficio_anterior"] == p["datos"]["beneficio_anterior"] == beneficio and p["modelos"][0][1]["13"] == rebaja
    aviso, = [x for g, x in p["avisos"] if g == "ojo" and x.startswith("El beneficio de 2026")]
    assert f"cada pago de este año baja {rebaja} €" in aviso and not [x for _, x in p["avisos"] if "No se ha escrito el beneficio" in x]
    # una venta de 2026 que era de menos no obliga a corregir su 130 (lo pagado de más lo devuelve la renta), pero la rebaja va por lo que se ganó
    guardar(b, 2026, 4, 1, VACIO | {"ingresos": [{"fecha": "2026-12-31", "base": "6000", "tipo": "10"}], "datos": {"epigrafe": "673.2"}})
    assert b.cierres[2026][4]["130"]["03"] == beneficio and [x["clase"] for x in preparar(b, 2026, 4)["por_corregir"] if x["que"] == "130"] == ["sola"]
    p = preparar(b, 2027, 1)
    assert p["datos"]["beneficio_anterior"] < 9000 and p["modelos"][0][1]["13"] == 100
    aviso, = [x for g, x in p["avisos"] if x.startswith("El beneficio de 2026")]
    assert "con lo que ha cambiado después de presentar sus pagos a cuenta" in aviso and niveles.aviso(aviso) != aviso
    guardar(b, 2027, 1, 0, VACIO | {"datos": {"beneficio_anterior": "40.000"}})  # lo escrito manda
    p = preparar(b, 2027, 1)
    assert p["modelos"][0][1]["13"] == 0 and "beneficio_anterior" not in p["solos"] and not [x for _, x in p["avisos"] if "El beneficio de 2026" in x]
    # en módulos sin la actividad elegida no se sabe: se pide, como hasta ahora
    b.guardar_hoja(2026, b.hoja(2026) | {"datos": {"metodo_irpf": "modulos", "regimen_iva": "recargo"}})
    guardar(b, 2027, 1, 1, VACIO)
    assert "beneficio_anterior" not in preparar(b, 2027, 1)["solos"]


def test_el_beneficio_del_año_anterior_es_el_de_su_renta(tmp_path):
    """El del último 130 no lleva la factura que llegó tarde, y del 131 no salía ninguno: la rebaja era otra que la que dice la propia renta."""
    from facturas import renta
    from medicion.casos import _modulo
    from test_rectificar import entra

    def rebaja(b):  # (lo ganado en 2026, lo que baja el primer pago de 2027, el aviso)
        p = preparar(b, 2027, 1)
        return p["solos"].get("beneficio_anterior"), p["modelos"][0][1].get("13", 0), [x for g, x in p["avisos"] if x.startswith("El beneficio de 2026")]

    for nombre in ("bar", "modulos_bar"):
        _modulo(nombre).crear(tmp_path / nombre)
    b = Bandeja(tmp_path / "bar")
    presentar(b, 2026, 4)
    assert rebaja(b)[:2] == (9718.67, 75) == (b.cierres[2026][4]["130"]["03"], 75)
    entra(b, "T-1", "2026-11-20", 1000)
    n, baja, (aviso,) = rebaja(b)
    assert (n, baja) == (renta.calcular(b, 2026)["d1"]["0224"], 100) == (8818.67, 100) and "8.818,67 €" in aviso and "sale de su renta, en «Año», con lo que ha cambiado" in aviso
    # en módulos, el rendimiento neto de la actividad (casilla 1479)
    b = Bandeja(tmp_path / "modulos_bar")
    presentar(b, 2026, 4)
    n, _, (aviso,) = rebaja(b)
    assert n == renta.calcular(b, 2026)["d2"]["1479"] == 6501.09 and "sale de su renta, en «Año»: como no pasa de 12.000 €, cada pago de este año baja 100 €" in aviso
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"version": 1, "modulos": h["modulos"] | {"enero": empezar.unidades_de_antes(b.hoja(2026))}})
    assert (p := preparar(b, 2027, 1)["modelos"][0][1])["09"] == 100 and p["13"] == round(p["07"] - 100, 2) > 0


def test_la_cifra_de_negocios_de_una_sociedad(b):
    """Decide el tipo del impuesto: sin escribirla, salía el general. Si el año anterior se llevó aquí entero, son sus ventas."""
    datos = {"forma": "sociedad", "capital": "3000", "constitucion": "2020-01-15"}
    guardar(b, 2026, 1, 0, VACIO | {"ingresos": [{"fecha": "2026-01-31", "base": "80000", "tipo": "21"}], "datos": datos})
    assert "incn_anterior" not in preparar(b, 2027, 1)["solos"]  # aún sin presentar entero
    presentar(b, 2026, 4)
    p = preparar(b, 2027, 1)
    assert p["datos"]["incn_anterior"] == 80000 and [x for g, x in p["avisos"] if x.startswith("La cifra de negocios de 2026 (80.000,00 €)")]
    b.guardar_hoja(2026, b.hoja(2026) | {"datos": datos | {"constitucion": "2026-07-01"}})  # su primer año: habría que elevarlo al año
    assert "incn_anterior" not in preparar(b, 2027, 1)["solos"]


def test_quien_certifica_las_cuentas_sigue_y_lo_que_paso_en_la_junta_no(b):
    """El administrador que firma es el mismo de un año a otro; que la junta fuera universal, qué día y por cuántos votos, lo dice cada año quien lo certifica."""
    suyo = {"certifica": "Ana Pérez Gómez", "cargo": "administrador", "junta_lugar": "Soria", "presidente": "", "cnae": "5630"}
    junta = {"junta": "universal", "junta_fecha": "2027-06-15", "votos": "unanimidad", "acta": "junta", "expedida": "2027-06-16", "auditoria": "no", "pmp": "30"}
    guardar(b, 2026, 1, 0, VACIO | {"datos": {"forma": "sociedad", "capital": "3000", "constitucion": "2020-01-15"}})
    b.guardar_hoja(2026, b.hoja(2026) | {"deposito": suyo | junta})
    pasa = b.hoja(2027)["deposito"]
    assert {k: pasa.get(k) for k in suyo if suyo[k]} == {k: v for k, v in suyo.items() if v} and not junta.keys() & pasa.keys()


def test_la_pantalla_ofrece_lo_del_año_anterior(b):
    fila = {"fecha": "2026-12-31", "concepto": "G45", "nombre": "Cuota de autónomo", "importe": "300", "nif": "", "retencion": ""}
    unidades = {"personal no asalariado": "1", "mesas": "6"}
    guardar(b, 2026, 4, 0, VACIO | {"otros": [fila], "datos": {"metodo_irpf": "modulos", "regimen_iva": "simplificado"},
                                    "modulos": {"epigrafe": "673.2", "poblacion": "9000", "enero": unidades}})
    v = ver(b, 2027, 1)
    assert v["otros_antes"] == [fila] and v["unidades_antes"] == unidades and v["modulos"]["epigrafe"] == "673.2" and not v["modulos"].get("enero")
    assert ver(b, 2027, 2)["otros_antes"] == [] and ver(b, 2026, 4)["unidades_antes"] == {}
    assert any(a["antes"] and "faltan las unidades de cada signo a 1 de enero" in a["texto"] for a in v["avisos"])
    # los avisos del cambio de año, también dichos llanamente
    empieza, = [a["llano"] for a in v["avisos"] if a["texto"].startswith("2027 empieza con los datos de 2026: epígrafe")
                or a["texto"].startswith("2027 empieza con los datos de 2026: régimen")]
    assert empieza.startswith("2027 empieza con los datos de tu negocio de 2026") and not re.search(r"epígrafe|IRPF", empieza)


def test_el_iva_a_compensar_y_el_beneficio_dichos_llanamente(b):
    guardar(b, 2026, 4, 0, VACIO | {"ingresos": [VENTA], "datos": {"epigrafe": "673.2"}})
    presentar(b, 2026, 4)
    llanos = [a["llano"] for a in ver(b, 2027, 1)["avisos"]]
    assert any(x.startswith("El último IVA de 2026 salió a tu favor") for x in llanos), llanos
    assert ver(b, 2027, 1)["solos"]["pendiente"] > 0
