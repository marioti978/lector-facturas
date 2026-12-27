"""Negocio en recargo de equivalencia (comercio minorista): sin 303 ni 390, y en el 130 el IVA es ingreso y gasto."""
import subprocess
import xml.etree.ElementTree as ET
from datetime import date

from facturas import verifactu as vf
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, guardar, ver
from facturas.ejemplo import crear as ejemplo
from facturas.emitir import Emision
from facturas.trimestre import calcular
from test_emitir import ESQUEMAS
from test_trimestre import crudo, factura, gastos, venta

TRATOS = {("B00000018", ""): {"concepto": "G01", "iva": 100, "gasto": 100}, ("B00000026", ""): {"concepto": "G17", "iva": 100, "gasto": 50}}


def test_el_iva_y_el_recargo_que_se_pagan_son_gasto():
    mercancia = factura("mercancía", "2026-01-10", [(21, 100)], recargo=5.2)
    mercancia["datos"]["total"] = 126.2
    telefono = factura("teléfono", "2026-01-11", [(21, 50)], nif="B00000026")
    general = gastos(mercancia, telefono, tratos=TRATOS)
    assert [(x["deducible"], x["gasto"]) for x in general] == [(0, 100), (10.5, 25)]  # en régimen general, el recargo no se deduce
    from facturas.apuntes import de_facturas

    rec = de_facturas([mercancia, telefono], TRATOS, 2026, {}, recargo=True)
    assert [(x["deducible"], x["gasto"], x["recargo"]) for x in rec] == [(0, 126.2, 5.2), (0, 30.25, 0)]


def test_sin_303_y_el_iva_cobrado_es_ingreso():
    ingresos = [venta(1, 1000), venta(1, 200, 21)]
    g = [{"t": 1, "base": 100, "tipo": 21, "cuota": 21, "deducible": 0, "gasto": 126.2, "retencion": 0, "concepto": "G01", "clave": "", "fecha": "2026-01-10",
          "numero": "1", "nombre": "x", "de": "x"}]
    iva, irpf = calcular(2026, 1, ingresos, g, pendiente=50, recargo=True)[0]
    assert iva["71"] == iva["27"] == iva["45"] == iva["87"] == 0
    assert irpf["01"] == 1000 + 100 + 200 + 42 and round(irpf["02"] - irpf["dificil"], 2) == 126.2


def test_el_trimestre_y_el_año_en_recargo(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    pan = {"B00000018": {"concepto": "G01", "iva": "", "gasto": "", "base": ""}}  # la panadería del ejemplo vende mercancía
    guardar(b, 2026, 1, 0, crudo([{"fecha": "2026-01-31", "base": "1000", "tipo": "21"}], tratos=pan, regimen_iva="recargo"))
    v = ver(b, 2026, 1)
    assert [m["nombre"] for m in v["modelos"]] == ["130"] and v["datos"]["regimen_iva"] == "recargo"
    textos = " ".join(a["texto"] for a in v["avisos"])
    assert "no se presenta el 303" in textos and "Compras de mercancía sin recargo" in textos
    irpf = {c["casilla"]: c["importe"] for c in v["modelos"][0]["casillas"]}
    assert irpf["01"] == 1210
    a = anual(b, 2026)
    assert a["390"]["86"] == 0 and any("no se presenta el 390" in x for x in a["avisos"])
    guardar(b, 2026, 1, 1, crudo([{"fecha": "2026-01-31", "base": "1000", "tipo": "21"}], regimen_iva="otro"))
    assert any(e["campo"] == "regimen_iva" for e in ver(b, 2026, 1)["errores"])


def test_emitir_en_recargo_lleva_la_clave_18(tmp_path):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Tienda de Ejemplo", "nif": "00000001R"}
    hoja = b.hoja(2026)
    hoja["datos"] = {"regimen_iva": "recargo"}
    b.guardar_hoja(2026, hoja)
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 10, "tipo": 21}]}, date(2026, 12, 17))
    xml = e.pendientes()[-1]["xml"]
    assert "<sf:ClaveRegimen>18</sf:ClaveRegimen>" in xml and "RecargoEquivalencia" not in xml
    lote = tmp_path / "lote.xml"
    lote.write_text(ET.tostring(vf.lote(e.emisor(), [xml]), encoding="unicode"))
    r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(ESQUEMAS / "SuministroLR.xsd"), str(lote)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


TIENDA = {"nombre": "Tienda Inventada", "nif": "00000023T", "direccion": "Calle Ficticia, 3, 00000 Ninguna", "recargo": True}


def test_emitir_a_un_cliente_en_recargo(tmp_path):
    import pytest

    from facturas.anual import modelo_390
    from facturas.emitir import NoSePuede

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Mayorista de Ejemplo", "nif": "00000001R"}
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    hoy = date(2026, 12, 17)
    f = e.emitir({"tipo": "F1", "cliente": TIENDA, "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 21}, {"concepto": "Cosa", "precio": 50, "tipo": 10}, {"concepto": "Cosa", "precio": 20, "tipo": 0, "causa": "E1"}]}, hoy)
    assert [(x["tipo"], x.get("recargo"), x.get("cuota_recargo")) for x in f["desglose"]] == [(0, None, None), (10, 1.4, 0.7), (21, 5.2, 5.2)]
    assert (f["cuota"], f["total"]) == (31.9, 201.9)  # IVA 21 + 5 y recargo 5,20 + 0,70; con las bases, 170
    xml = e.pendientes()[-1]["xml"]
    assert "<sf:TipoRecargoEquivalencia>5.20</sf:TipoRecargoEquivalencia><sf:CuotaRecargoEquivalencia>5.20</sf:CuotaRecargoEquivalencia>" in xml
    assert "<sf:CuotaTotal>31.90</sf:CuotaTotal><sf:ImporteTotal>201.90</sf:ImporteTotal>" in xml
    r = e.rectificar(f["numserie"], [{"concepto": "Cosa", "precio": -100, "tipo": 21}], "Devolución", hoy)
    assert r["desglose"] == [{"tipo": 21, "base": -100, "cuota": -21, "recargo": 5.2, "cuota_recargo": -5.2}]
    lote = tmp_path / "lote.xml"
    lote.write_text(ET.tostring(vf.lote(e.emisor(), [x["xml"] for x in e.pendientes()]), encoding="unicode"))
    s = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(ESQUEMAS / "SuministroLR.xsd"), str(lote)], capture_output=True, text=True)
    assert s.returncode == 0, s.stderr
    assert b"Recargo de equivalencia 5,2 %" in e.pdf(f["numserie"])

    ingresos = e.ingresos(2026)
    iva = calcular(2026, 4, ingresos, [])[-1][0]
    assert {k: iva.get(k) for k in ("19", "21", "22", "24", "25", "26")} == {"19": 50, "21": 0.7, "22": 100, "24": 5.2, "25": -100, "26": -5.2}
    assert iva["27"] == round(21 + 5 - 21 + 0.7 + 5.2 - 5.2, 2)
    irpf = calcular(2026, 4, ingresos, [])[-1][1]
    assert irpf["01"] == 70  # el recargo no es ingreso de quien lo cobra
    m = modelo_390(2026, ingresos, [])
    assert {k: m.get(k) for k in ("599", "600", "601", "602", "43", "44")} == {"599": 50, "600": 0.7, "601": 100, "602": 5.2, "43": -100, "44": -5.2}
    assert m["47"] == round(m["34"] + 0.7 + 5.2 - 5.2, 2)

    with pytest.raises(NoSePuede, match="completa"):
        e.emitir({"tipo": "F2", "cliente": TIENDA, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 21}]}, hoy)
    with pytest.raises(NoSePuede, match="España"):
        e.emitir({"tipo": "F1", "cliente": TIENDA | {"pais": "FR", "nif": "FR11123456782"}, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 21}]}, hoy)
    with pytest.raises(NoSePuede, match="Una sociedad no puede estar en recargo"):
        e.emitir({"tipo": "F1", "cliente": TIENDA | {"nif": "B00000018"}, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 21}]}, hoy)


def test_quien_esta_en_recargo_no_lo_cobra(tmp_path):
    """Una tienda en recargo cobra el IVA y nunca el recargo, tampoco a otra tienda (art. 154.Tres de la Ley del IVA). Si alguna vez lo cobró (lo
    que ya estaba emitido, o escrito a mano), es más ingreso en el 130, en la renta y en los libros: antes faltaba en el 130."""
    import pytest

    from facturas import renta
    from facturas.cuentas import guardar as guarda, preparar
    from facturas.emitir import NoSePuede

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Tienda de Ejemplo", "nif": "00000001R"}
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    hoy, una = date(2026, 12, 17), {"tipo": "F1", "cliente": TIENDA, "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 21}]}
    antes = e.emitir(una, hoy)["numserie"]
    guarda(b, 2026, 4, 0, crudo([], regimen_iva="recargo"))
    with pytest.raises(NoSePuede, match="nunca el recargo"):
        e.emitir(una, hoy)
    e.emitir(una | {"cliente": TIENDA | {"recargo": False}}, hoy)
    p = preparar(b, 2026, 4)
    assert p["modelos"][3][1]["01"] == 126.2 + 121
    d1 = renta.actividad_directa(p, 2026)[0]
    assert (d1["0171"], d1["0176"], d1["0180"]) == (200, 47.2, 247.2)
    assert e.rectificar(antes, [{"concepto": "Cosa", "precio": -100, "tipo": 21}], "Devolución", hoy)["total"] == -126.2  # la que corrige aquella, con su recargo


def test_libro_de_expedidas_con_recargo():
    from facturas.libros import expedida

    x = venta(1, 100, 21, nif="B00000018", nombre="Tienda", recargo=5.2, recargo_tipo=5.2)
    r = expedida(x, 2026, "6732")
    assert (r["total"], r["recargo"], r["rec_tipo"]) == (126.2, 5.2, 5.2)
    assert (expedida(venta(1, 10, 0, causa="N1"), 2026, "")["calificacion"], expedida(venta(1, 10, 0, causa="E2"), 2026, "")["exenta"]) == ("N1", "E2")


def test_una_compra_en_la_ue_en_recargo_es_gasto_con_su_iva_y_su_recargo():
    """El minorista en recargo liquida con el 309 el IVA y el recargo de lo que compra en otro país de la UE (art. 156 de la Ley del IVA)
    y no los deduce: son coste de la compra, como en las de España."""
    from facturas.apuntes import de_facturas

    italia = factura("italia", "2026-05-18", [(0, 4000)], nif="IT00001230895")
    tratos = {("IT00001230895", ""): {"concepto": "G01", "iva": 100, "gasto": 100}}
    x, = de_facturas([italia], tratos, 2026, {}, recargo=True)
    assert (x["clave"], x["cuota"], x["deducible"], x["gasto"]) == ("09", 840, 0, 5048)
    x, = de_facturas([italia], tratos, 2026, {})  # en régimen general, el IVA se declara y se deduce: no es gasto
    assert (x["deducible"], x["gasto"]) == (840, 4000)


def test_en_recargo_no_se_avisa_de_facturas_con_recargo():
    from facturas.libros import avisos

    f = factura("mercancía", "2026-01-10", [(21, 100)], recargo=5.2)
    f["datos"]["total"] = 126.2
    datos = {"epigrafe": "6512", "pendiente": 0, "beneficio_anterior": 20000}
    texto = lambda d: " ".join(x for _, x in avisos(2026, 1, [f], [venta(1, 500)], gastos(f, tratos=TRATOS), d))
    assert "Hay facturas con recargo" in texto(datos) and "Hay facturas con recargo" not in texto(datos | {"recargo": True})


def test_en_el_libro_del_irpf_el_iva_que_no_se_deduce_va_en_una_linea_g25():
    """Lo exige el validador de libros de la AEAT: en cada línea, el gasto no pasa de la base, salvo con el concepto G25."""
    from facturas.libros import _con_su_iva

    x = {"concepto": "G01", "gasto": 3786.0, "base": 3000.0, "tipo": 21, "cuota": 630.0, "rec_tipo": 5.2, "recargo": 156.0, "orden": "2",
         "nif": "B00011809", "fecha": "2026-01-05", "total": 3786.0}
    una, dos = _con_su_iva([x], "gasto", "G25")
    assert (una["concepto"], una["gasto"], una["base"], una["recargo"]) == ("G01", 3000.0, 3000.0, 156.0)
    assert (dos["concepto"], dos["gasto"], dos["orden"], dos["nif"]) == ("G25", 786.0, "2", "B00011809")
    assert "base" not in dos and "total" not in dos  # las columnas suman lo de la factura una sola vez
    normal = {"concepto": "G14", "gasto": 100.0, "base": 100.0}
    assert _con_su_iva([normal], "gasto", "G25") == [normal]


def test_claves_de_los_libros_de_quien_no_presenta_el_303(tmp_path):
    """Con la clave 01, Hacienda (Pre303) metería en un 303 lo que vende un comercio en recargo. Va con la 18 (la 19 en agricultura), y el
    IVA que cobra y no declara, en su línea I05: con I01 salía todo en la casilla 0171 de la renta y nada en la 0176."""
    import openpyxl

    from facturas.libros import expedida, libros

    v = venta(1, 100, 21)
    g = gastos(factura("mercancía", "2026-01-10", [(21, 50)], recargo=2.6), tratos=TRATOS)
    for regimen, clave in (("recargo", "18"), ("agricola", "19"), ("", "01")):
        iva, irpf = libros(tmp_path, {"nombre": "Comercio", "nif": "00000000T"}, 2026, 1, [v], g, "6732", regimen=regimen)
        filas = lambda f, hoja: [dict(zip("abcdefghijklmnopqrstuvwxyz", (c.value for c in fila))) for fila in openpyxl.load_workbook(f)[hoja].iter_rows(min_row=3)]
        assert {x["r"] for x in filas(iva, "EXPEDIDAS")} == {clave} and {x["t"] for x in filas(iva, "RECIBIDAS")} == {clave}
        assert [(x["g"], x["h"], x["u"], x["v"]) for x in filas(irpf, "INGRESOS")] == [
            ("I01", 100, 121, 100), *([("I05", 21, None, None)] if regimen else [])]  # quien presenta el 303 lo declara: no es ingreso
    # las ventas sin número ni cliente son un resumen (F4), y no un tique (F2): el validador suma las que no llevan número
    assert [expedida(venta(1, 100, 10, **x), 2026, "6732")["factura"] for x in ({"numero": ""}, {"numero": "T-1"}, {"numero": "T-1", "hasta": "T-9"})] == [
        "F4", "F2", "F4"]


def test_clientes_de_fuera_en_los_libros():
    from facturas.libros import expedida

    casos = (({"nif": "FR11123456782", "pais": "FR", "causa": "E5"}, ("02", "", "01", "E5")),
             ({"nif": "12-3456789", "pais": "US", "causa": "E2"}, ("04", "US", "02", "E2")),
             ({"nif": "EL123456783", "pais": "EL", "causa": "E5"}, ("02", "", "01", "E5")),
             ({"nif": "AB123456", "pais": "EL", "causa": "E2"}, ("04", "GR", "02", "E2")))
    for datos, esperado in casos:
        r = expedida(venta(1, 100, 0, nombre="Cliente", **datos), 2026, "6732")
        assert (r["nif_tipo"], r["pais"], r["clave"], r["exenta"]) == esperado, datos


def test_numero_de_iva_italiano_con_su_oficina():
    from facturas.importes import iva_ue_valido

    assert iva_ue_valido("IT00001230895")
    assert not iva_ue_valido("IT00001234566")  # cuadra el control, pero la oficina 456 no existe: la AEAT lo rechaza
