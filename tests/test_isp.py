"""Inversión del sujeto pasivo: el IVA lo declara quien compra (`isp`). Todo inventado."""
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zlib
from datetime import date

import openpyxl
import pytest
from test_trimestre import crudo, factura, gastos, venta

from facturas import aduana, isp, modulos, niveles, prorrata, renta
from facturas import verifactu as vf
from facturas.anual import modelo_390
from facturas.apuntes import leer, limpiar, proveedor, trato_de
from facturas.bandeja import Bandeja
from facturas.cuentas import ficheros, guardar, preparar, ver
from facturas.electronica import leer as leer_electronica
from facturas.electronica import motivos
from facturas.emitir import Emision, NoSePuede
from facturas.libros import EXPEDIDAS, RECIBIDAS, expedida, recibida
from facturas.partidas import llevar, sumas_y_saldos
from facturas.trimestre import calcular

MENCION = "Factura con INVERSIÓN DEL SUJETO PASIVO (art. 84.Uno.2.º f de la Ley 37/1992)"
OBRA, NUBE = "B00000026", "US-123456"  # un subcontratista de aquí y uno de fuera de la UE


def trato(concepto="G02", **k):
    return {"concepto": concepto, "iva": 100, "gasto": 100, "uso": ""} | k


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path / "Obras Inventadas")
    b.negocio = {"nombre": "Obras Inventadas SL", "nif": "B00000018"}
    return b


def meter(b, i, dia, base, nif, emisor, numero, texto="", iva=0, **mas):
    d = factura(i, dia, [(iva, base)], nif=nif, numero=numero)["datos"] | {"emisor": emisor} | mas
    f = b.carpeta / f"{i}.pdf"
    f.write_bytes(b"%PDF " + i.encode())
    b.guardar(i, f, texto, {"leido": d, "visto": True, "coste": 0})
    b.decidir(i, "aprobada", d)
    return d


def test_la_mencion_en_varias_lenguas_y_partida_en_dos_renglones():
    for t in (MENCION, "operación con inversión  del\n sujeto pasivo", "Inversió del subjecte passiu", "inversión do suxeito pasivo", "VAT reverse charge", "Reverse-Charge",
              '{"avisos": ["el IVA lo declaras t\\u00fa (inversi\\u00f3n del sujeto pasivo)"]}'):
        assert isp.menciona(t), t
    for t in ("", "NIF del sujeto pasivo", "una inversión en bolsa", "Impuesto: sujeto pasivo, el emisor"):
        assert not isp.menciona(t), t


def test_el_iva_lo_declara_quien_compra_en_los_dos_lados():
    """12 y 13 del 303 y, si se deduce, 28 y 29 (o 30 y 31 en un bien de inversión). Antes, una factura con la mención no entraba en el IVA."""
    fs = [factura("obra", "2026-01-10", [(0, 1000)], nif=OBRA) | {"isp": True}, factura("vivienda", "2026-01-11", [(0, 500)], nif="B00000034"),
          factura("programa", "2026-01-12", [(0, 100)], nif=NUBE), factura("exenta", "2026-01-13", [(0, 80)], nif="B00000042"),
          factura("maquina", "2026-01-14", [(0, 4000)], nif="B00000059") | {"isp": True}, factura("sin decir", "2026-01-15", [(0, 40)], nif="GB123")]
    g = gastos(*fs, tratos={(OBRA, ""): trato(), ("B00000034", ""): trato(isp="10"), ("US123456", ""): trato("G17", pais="US"), ("B00000042", ""): trato("G24"),
                            ("B00000059", ""): trato("INV")})
    iva, irpf = calcular(2026, 1, [venta(1, 5000, 21)], g)[0]
    assert {k: iva[k] for k in ("12", "13", "28", "29", "30", "31")} == {
        "12": 5600, "13": round(210 + 50 + 21 + 840, 2), "28": 1600, "29": 281, "30": 4000, "31": 840}
    assert iva["46"] == 1050 and not iva.get("10")  # lo que se declara es lo que se deduce: no cuesta nada
    assert round(irpf["02"] - irpf["dificil"], 2) == 1000 + 500 + 100 + 80 + 40
    por = {x["id"]: x for x in g}
    assert (por["obra"]["clave"], por["obra"]["isp"], por["vivienda"]["isp"], por["programa"]["pais"]) == ("ISP", "texto", "10", "US")
    assert por["exenta"]["clave"] == por["sin decir"]["clave"] == "" and por["obra"]["deducible"] == 210


def test_se_elige_en_cada_proveedor():
    """El tipo de lo de la UE, que era siempre el 21 %; y «No»: una compra exenta a otro país de la UE no se autorrepercute ni va al 349."""
    ue = factura("libros", "2026-02-01", [(0, 100)], nif="FR11123456782")
    assert [(x["clave"], x["tipo"], x["cuota"]) for x in gastos(ue)] == [("09", 21, 21)]
    assert [(x["clave"], x["tipo"], x["cuota"]) for x in gastos(ue, tratos={("FR11123456782", ""): trato(isp="4")})] == [("09", 4, 4)]
    assert [(x["clave"], x["cuota"], x["gasto"]) for x in gastos(ue, tratos={("FR11123456782", ""): trato("G24", isp="no")})] == [("", 0, 100)]
    dice = factura("obra", "2026-02-01", [(0, 100)], nif=OBRA) | {"isp": True}
    assert gastos(dice, tratos={(OBRA, ""): trato(isp="no")})[0]["clave"] == ""
    # con una parte con IVA y otra sin él, solo la segunda; y un abono, en negativo en los dos lados
    mixta = factura("mixta", "2026-02-02", [(21, 100), (0, 300)], nif=OBRA) | {"isp": True}
    assert [(x["base"], x["clave"], x["cuota"]) for x in gastos(mixta)] == [(100, "", 21), (300, "ISP", 63)]
    abono = calcular(2026, 1, [], gastos(factura("abono", "2026-02-03", [(0, -50)], nif=OBRA) | {"isp": True}))[0][0]
    assert {k: abono[k] for k in ("14", "15", "40", "41")} == {"14": -50, "15": -10.5, "40": -50, "41": -10.5}


def test_la_mercancia_de_fuera_de_la_ue_va_por_la_aduana():
    """Su IVA se paga con el DUA: ni se autorrepercute ni se da por exenta, y se avisa. Con el país puesto, un servicio sí."""
    f = factura("telas", "2026-01-12", [(0, 100)], nif="CHE123")
    g = gastos(f, tratos={("CHE123", ""): trato("G01", pais="CH")})
    assert g[0]["clave"] == "" and g[0]["importado"] and [x for _, x in aduana.avisos(1, [], g) if "DUA" in x and "Inventada SL" in x]
    m = modelo_390(2026, [], g)
    assert not m.get("230") and not m.get("523")


def test_en_recargo_el_recargo_es_solo_de_lo_que_se_revende():
    """Arts. 156 y 157.3.º de la Ley del IVA: ni los servicios ni lo de uso propio llevan recargo. Antes se sumaba el 5,2 % a todo lo de la UE."""
    from facturas.apuntes import de_facturas

    fs = [factura("ropa", "2026-01-10", [(0, 100)], nif="FR11123456782"), factura("programa", "2026-01-11", [(0, 100)], nif="IE1234567FA"),
          factura("obra", "2026-01-12", [(0, 100)], nif=OBRA) | {"isp": True}]
    g = de_facturas(fs, {("FR11123456782", ""): trato("G01"), ("IE1234567FA", ""): trato("G17"), (OBRA, ""): trato("G02")}, 2026, {}, recargo=True)
    assert {x["id"]: x["gasto"] for x in g} == {"ropa": 126.2, "programa": 121, "obra": 121} and not any(x["deducible"] for x in g)


def test_en_modulos_los_servicios_de_la_ue_y_la_inversion_van_a_la_53():
    """Instrucciones del 303, régimen simplificado: la 51 es solo de bienes. Antes todo lo de la UE iba a la 51, y la 53 no existía."""
    from test_modulos import DATOS

    a = modulos.actividad(2026, "673.2")
    g = gastos(factura("cafe", "2026-11-10", [(0, 100)], nif="FR11123456782"), factura("programa", "2026-11-11", [(0, 200)], nif="IE1234567FA"),
               factura("obra", "2026-11-12", [(0, 300)], nif=OBRA) | {"isp": True},
               tratos={("FR11123456782", ""): trato("G01"), ("IE1234567FA", ""): trato("G17"), (OBRA, ""): trato("G17")})
    sin, con = (modulos.calcular(2026, 4, a, DATOS, [], x, [])[3][0] for x in ([], g))
    assert (con["51"], con["53"], con["G"]) == (21, 105, round(sin["G"] + 126, 2))
    assert con["54"] == round(con["50"] + 126, 2) and con["58"] == sin["58"]
    # y el aviso dice su casilla, no las del régimen general
    (mio,), (suyo,) = ([x for _, x in isp.avisos(4, [x | {"isp": "si"} for x in g if x["id"] == "obra"], simplificado=s) if "lo declaras tú" in x] for s in (True, False))
    assert "casilla 53 del 303" in mio and "12 y 13" not in mio and "casillas 12 y 13" in suyo


def test_el_390_y_los_libros():
    fs = [factura("obra", "2026-01-10", [(0, 1000)], nif=OBRA) | {"isp": True}, factura("programa", "2026-02-12", [(0, 100)], nif=NUBE),
          factura("nube", "2026-03-12", [(0, 60)], nif="IE1234567FA"), factura("exenta", "2026-01-13", [(0, 80)], nif="B00000042")]
    g = gastos(*fs, tratos={(OBRA, ""): trato(), ("US123456", ""): trato("G17", pais="US"), ("IE1234567FA", ""): trato("G17"), ("B00000042", ""): trato("G24")})
    m = modelo_390(2026, [], g)
    assert (m["27"], m["28"], m["551"], m["552"]) == (1100, 231, 60, 12.6)
    assert m["523"] == 160 and m["230"] == 80  # lo prestado aquí por alguien de fuera: la obra es de uno de aquí
    assert (m["605"], m["606"], m["637"]) == (1100, 231, 60) and m["86"] == 0
    r = {x["id"]: recibida(x, 2026, "5011", 1) for x in g}
    assert (r["obra"]["isp"], r["obra"]["clave"], r["obra"]["total"], r["obra"]["cuota"], r["obra"]["deducible"]) == ("S", "01", 1000, 210, 210)
    assert (r["programa"]["nif_tipo"], r["programa"]["pais"], r["programa"]["isp"]) == ("04", "US", "S")
    assert (r["nube"]["isp"], r["nube"]["clave"], r["nube"]["total"]) == ("N", "09", 60) and r["exenta"]["isp"] == "N"


def test_de_la_factura_leida_al_303_a_la_contabilidad_y_a_los_libros(b):
    meter(b, "obra", "2026-01-10", 1000, OBRA, "Encofrados Sur SL", "14", MENCION)
    meter(b, "programa", "2026-02-12", 100, "", "Nube Inventada Inc.", "77", "Invoice 77")
    guardar(b, 2026, 1, 0, crudo([{"fecha": "2026-01-31", "base": "5000", "tipo": "21"}], tratos={OBRA: {"concepto": "G02"}}, epigrafe="501.1", beneficio_anterior="20000"))
    p = preparar(b, 2026, 1)
    iva = p["modelos"][0][0]
    assert (iva["12"], iva["13"], iva["29"]) == (1000, 210, 210)
    dichos = dict((x, g) for g, x in p["avisos"])
    assert [g for x, g in dichos.items() if x.startswith("Facturas que dicen que el IVA lo declara quien las recibe") and "Encofrados Sur SL 14" in x] == ["revisa"]
    assert [g for x, g in dichos.items() if x.startswith("Compras sin IVA a quien no tiene un NIF español") and "Nube Inventada Inc. 77" in x] == ["antes"]
    v = ver(b, 2026, 1)
    suyo = {x["nif"]: x for x in v["proveedores"]}
    assert suyo[OBRA]["propio"] and suyo["@NUBEINVENTADAINC"]["mirar"] and suyo["@NUBEINVENTADAINC"]["fuera"] and v["isp"][1] == ("21", "Sí, al 21 %")
    # una persona dice de dónde es quien no traía NIF: antes no había dónde escribirlo
    guardar(b, 2026, 1, v["version"], crudo(v["ingresos"], tratos={OBRA: {"concepto": "G02", "isp": "10"}, "@NUBEINVENTADAINC": {"concepto": "G17", "pais": "us"}},
                                            epigrafe="501.1", beneficio_anterior="20000"))
    p = preparar(b, 2026, 1)
    iva = p["modelos"][0][0]
    assert (iva["12"], iva["13"], iva["29"], iva["46"]) == (1100, 121, 121, 1050)
    dichos = [x for g, x in p["avisos"] if g == "ojo" and x.startswith("Compras en las que el IVA lo declaras tú")]
    assert dichos and "Encofrados Sur SL, Nube Inventada Inc." in dichos[0] and not [x for _, x in p["avisos"] if x.startswith(("Facturas que dicen", "Compras sin IVA"))]
    assert all(niveles.aviso(x) != x and "303" not in niveles.aviso(x) for x in dichos)
    # al proveedor se le debe la base; el IVA, a la 472 y a la 477
    saldos = {s["cuenta"]: round(s["debe"] - s["haber"], 2) for s in sumas_y_saldos(llevar(b, 2026)["asientos"])}
    assert saldos.get("400", 0) + saldos.get("410", 0) == -1100 and saldos["4750"] == -1050, saldos
    _, rutas = ficheros(b, 2026, 1)
    campos = [c for _, _, c in RECIBIDAS]
    filas = [dict(zip(campos, f)) for f in openpyxl.load_workbook(rutas[1])["RECIBIDAS"].iter_rows(min_row=3, values_only=True)]
    assert sorted((f["clave"], f["isp"], f["total"], f["cuota"], f["deducible"]) for f in filas) == [("01", "S", 100, 21, 21), ("01", "S", 1000, 100, 100)]


def test_un_proveedor_sin_nif_ya_no_comparte_su_tipo_de_gasto(b):
    d = {"emisor": "Nube Inventada, Inc.", "nif_emisor": "", "numero_factura": "A-1"}
    assert proveedor(d) == "@NUBEINVENTADAINC" and proveedor(d | {"nif_emisor": "ES B00000018"}) == "B00000018" and proveedor({}) == ""
    tratos = {("@NUBEINVENTADAINC", ""): trato("G17"), ("", "A2"): trato("G24"), ("B00000018", "A1"): trato("INV")}
    assert trato_de(d, tratos)["concepto"] == "G17" and trato_de(d | {"numero_factura": "A2"}, tratos)["concepto"] == "G24"  # como se guardaba antes
    assert trato_de(d | {"nif_emisor": "B00000018"}, tratos)["concepto"] == "INV" and trato_de(d | {"emisor": "Otro"}, tratos)["concepto"] == ""
    # lo guardado con la clave de antes se enseña con la nueva, y así se queda al guardar
    meter(b, "recibo", "2026-01-10", 50, "", "Comunidad Falsa", "A2")
    guardar(b, 2026, 1, 0, crudo([{"fecha": "2026-01-31", "base": "5000", "tipo": "21"}], tratos={"|A2": {"concepto": "G16"}}))
    v = ver(b, 2026, 1)
    assert v["tratos"] == {"@COMUNIDADFALSA|A2": v["tratos"]["@COMUNIDADFALSA|A2"]} and v["sueltas"][0]["clave"] == "@COMUNIDADFALSA|A2"
    assert preparar(b, 2026, 1)["gastos"][0]["concepto"] == "G16"


def test_lo_mal_escrito_se_dice(b):
    c = limpiar(crudo(tratos={"X": {"concepto": "G17", "isp": "7", "pais": "FR"}, "Y": {"pais": "ZZ"}, "Z": {"isp": "", "pais": ""}}))
    assert c["tratos"]["Z"] == {"concepto": "", "iva": "", "gasto": "", "base": ""}
    *_, tratos, _, errores = leer(c | {"ingresos": {}, "otros": {}}, 2026)
    assert {(e["fila"], e["campo"]) for e in errores} == {("X", "isp"), ("X", "pais"), ("Y", "pais")} and "isp" not in tratos["X", ""]


UBL = """<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" xmlns:a="urn:cac" xmlns:b="urn:cbc"><b:ID>U-1</b:ID><b:IssueDate>2026-02-01</b:IssueDate>
<b:DocumentCurrencyCode>EUR</b:DocumentCurrencyCode>{nota}
<a:AccountingSupplierParty><a:Party><a:PartyTaxScheme><b:CompanyID>{nif}</b:CompanyID><a:TaxScheme><b:ID>VAT</b:ID></a:TaxScheme></a:PartyTaxScheme><a:PartyLegalEntity><b:RegistrationName>Encofrados Sur SL</b:RegistrationName></a:PartyLegalEntity></a:Party></a:AccountingSupplierParty>
<a:AccountingCustomerParty><a:Party><a:PartyTaxScheme><b:CompanyID>ESB00000018</b:CompanyID><a:TaxScheme><b:ID>VAT</b:ID></a:TaxScheme></a:PartyTaxScheme></a:Party></a:AccountingCustomerParty>
<a:TaxTotal><b:TaxAmount>0</b:TaxAmount><a:TaxSubtotal><b:TaxableAmount>1000</b:TaxableAmount><b:TaxAmount>0</b:TaxAmount><a:TaxCategory><b:ID>{cat}</b:ID><b:Percent>0</b:Percent><a:TaxScheme><b:ID>VAT</b:ID></a:TaxScheme></a:TaxCategory></a:TaxSubtotal></a:TaxTotal>
<a:LegalMonetaryTotal><b:TaxExclusiveAmount>1000</b:TaxExclusiveAmount><b:TaxInclusiveAmount>1000</b:TaxInclusiveAmount><b:PayableAmount>1000</b:PayableAmount></a:LegalMonetaryTotal></Invoice>"""


def test_una_electronica_lo_dice_con_su_codigo_o_en_una_nota(b):
    for cat, nota in (("AE", ""), ("E", "<b:Note>Inversión del sujeto pasivo</b:Note>")):
        l, = leer_electronica(UBL.format(nif="ESB00000026", cat=cat, nota=nota).encode())
        assert motivos(l, "B00000018") == [isp.MOTIVO]
    l, = leer_electronica(UBL.format(nif="ESB00000026", cat="E", nota="").encode())
    assert motivos(l, "B00000018") == ["sin IVA: mira si es exenta o si el IVA lo declaras tú"]
    l, = leer_electronica(UBL.format(nif="IE1234567FA", cat="AE", nota="").encode())
    assert len(motivos(l, "B00000018")) == 1 and "otro país de la UE" in motivos(l, "B00000018")[0]
    # y en la bandeja: aprobada una, la siguiente del mismo proveedor pasa sola y su IVA se declara
    (b.carpeta / "u1.xml").write_text(UBL.format(nif="ESB00000026", cat="AE", nota=""))
    b.meter_electronicas()
    una, = b.todas()
    assert una["estado"] == "revisar" and una["isp"] and [m["texto"] for m in una["motivos"]] == [isp.MOTIVO] and una["motivos"][0]["campo"] == "iva"
    b.decidir(una["id"], "aprobada", una["datos"])
    (b.carpeta / "u2.xml").write_text(UBL.format(nif="ESB00000026", cat="AE", nota="").replace("U-1", "U-2"))
    b.meter_electronicas()
    b.repasar()
    assert [x["estado"] for x in b.todas()] == ["aprobada", "sola"]
    assert [(x["clave"], x["cuota"]) for x in gastos(*b.todas())] == [("ISP", 210), ("ISP", 210)]


def test_en_el_sii_va_en_su_bloque():
    """Pregunta 4.3 de la AEAT: el bloque InversionSujetoPasivo con el IVA que calcula quien compra, y nada en las expedidas."""
    from facturas.sii import recibidas

    fs = [factura("obra", "2026-01-10", [(21, 50), (0, 1000)], nif=OBRA) | {"isp": True}, factura("programa", "2026-02-12", [(0, 100)], nif=NUBE)]
    sale, _ = recibidas(gastos(*fs, tratos={("US123456", ""): trato("G17", pais="US")}))
    por = {r["numero"]: dict(dict(r["contenido"])["FacturaRecibida"]) for r in sale}
    obra, programa = por["N-obra"], por["N-programa"]
    assert [k for k, _ in obra["DesgloseFactura"]] == ["InversionSujetoPasivo", "DesgloseIVA"]
    assert dict(obra["DesgloseFactura"][0][1][0][1]) == {"TipoImpositivo": "21.00", "BaseImponible": "1000.00", "CuotaSoportada": "210.00"}
    assert (obra["ClaveRegimenEspecialOTrascendencia"], obra["ImporteTotal"], obra["CuotaDeducible"]) == ("01", "1060.50", "220.50")
    assert [k for k, _ in programa["DesgloseFactura"]] == ["InversionSujetoPasivo"] and programa["CuotaDeducible"] == "21.00"
    quien = programa["Contraparte"][1]
    assert quien[0] == "IDOtro" and dict(quien[1]) == {"CodigoPais": "US", "IDType": "04", "ID": "US123456"} and not any(r["bloquea"] for r in sale)


# ---------------------------------------------------------------- al emitir (S2) y en lo escrito a mano
HOY = date(2026, 12, 17)
CLIENTE = {"nombre": "Promotora Inventada SL", "nif": "B00000026", "direccion": "Calle Ficticia 2, 28001 Madrid"}
CHAPA = {"concepto": "Encofrado de la nave", "cantidad": 2, "precio": 500, "tipo": 0, "causa": "S2"}


@pytest.fixture
def e(b):
    x = Emision(b)
    x.ajustes = {"direccion": "Calle Inventada 1, 17190 Salt"}
    return x


def test_al_corregir_el_cliente_sigue_siendo_de_los_que_declaran_el_iva(e):
    """El NIF español de quien declara el IVA es obligatorio: con otro país, la AEAT rechazaría también el registro corregido."""
    n = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [CHAPA]}, HOY)["numserie"]
    with e.b._db() as db:
        db.execute("UPDATE registros SET estado = 'Incorrecto' WHERE numserie = ?", (n,))
    with pytest.raises(NoSePuede, match="con NIF español"):
        e.corregir(n, {"nif": "FR11123456782", "pais": "FR"})
    assert e.corregir(n, {"nif": "B00000034"})["destinatario"]["nif"] == "B00000034"


def test_se_emite_con_la_mencion_y_en_su_serie(e, tmp_path):
    """Arts. 6.1.m y 6.1.a).4.º del Reglamento de facturación y validación 15.4 de VERI*FACTU: S2 con el tipo y la cuota a cero."""
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [CHAPA]}, HOY)
    assert (f["numserie"], f["cuota"], f["total"]) == ("I2026-00001", 0, 1000) and f["desglose"] == [{"tipo": 0, "base": 1000, "cuota": 0, "causa": "S2"}]
    xml = e.pendientes()[-1]["xml"]
    assert ("<sf:ClaveRegimen>01</sf:ClaveRegimen><sf:CalificacionOperacion>S2</sf:CalificacionOperacion><sf:TipoImpositivo>0.00</sf:TipoImpositivo>"
            "<sf:BaseImponibleOimporteNoSujeto>1000.00</sf:BaseImponibleOimporteNoSujeto><sf:CuotaRepercutida>0.00</sf:CuotaRepercutida>") in xml
    # con otra línea con IVA, también en su serie; la rectificativa, en la de las rectificativas, y las demás siguen en la suya
    dos = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [CHAPA, {"concepto": "Alquiler de una grúa", "precio": 100, "tipo": 21}]}, HOY)
    assert dos["numserie"] == "I2026-00002" and dos["total"] == 1121
    assert vf.mencion_inversion(f) == "Inversión del sujeto pasivo" and vf.mencion_inversion(dos) == "Inversión del sujeto pasivo (lo que va sin IVA)"
    assert e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 21}]}, HOY)["numserie"] == "F2026-00001"
    assert e.rectificar("I2026-00001", [CHAPA | {"precio": -100}], hoy=HOY)["numserie"] == "R2026-00001"
    assert e.comprobar_cadena() == []
    ingresos = e.ingresos(2026)
    assert sorted((x["numero"], x["causa"], x["base"]) for x in ingresos if x.get("causa")) == [("I2026-00001", "S2", 1000), ("I2026-00002", "S2", 1000), ("R2026-00001", "S2", -200)]
    iva = calcular(2026, 4, ingresos, [])[-1][0]
    assert (iva["122"], iva["07"], iva["46"]) == (1800, 101, 21.21)  # informativa: no cambia el resultado
    m = modelo_390(2026, ingresos, [])
    assert m["125"] == 1800 and m["108"] == 1901 and not m.get("105")
    assert prorrata.operaciones(ingresos)[:2] == (1901, 1901)  # da derecho a deducir
    r = {x["numero"]: expedida(x, 2026, "5011") for x in ingresos}
    assert (r["I2026-00001"]["calificacion"], r["I2026-00001"]["exenta"], r["I2026-00001"]["clave"], r["I2026-00001"]["total"]) == ("S2", "", "01", 1000)


@pytest.mark.parametrize("datos", [{"tipo": "F2", "lineas": [CHAPA]}, {"tipo": "F1", "cliente": CLIENTE | {"nif": "FR11123456782", "pais": "FR"}, "lineas": [CHAPA]},
                                   {"tipo": "F1", "cliente": CLIENTE | {"nif": "123", "pais": "US"}, "lineas": [CHAPA]}])
def test_solo_en_una_completa_a_un_cliente_de_aqui(e, datos):
    with pytest.raises(NoSePuede, match="el IVA lo declara el cliente"):
        e.emitir(datos, HOY)


def test_la_mencion_tambien_en_un_servicio_a_una_empresa_de_la_ue(e):
    """Art. 2.3.b).b').a'' del Reglamento de facturación: el IVA lo declara el cliente en su país. No la llevaba."""
    informe = {"concepto": "Informe", "precio": 100, "tipo": 0, "causa": "N2"}
    fuera = {"nombre": "Meubles Imaginaires SARL", "nif": "FR11123456782", "pais": "FR", "direccion": "1 rue Inventée, Paris"}
    ue = e.emitir({"tipo": "F1", "cliente": fuera, "lineas": [informe]}, HOY)
    assert ue["numserie"] == "F2026-00001" and vf.mencion_inversion(ue) == "Inversión del sujeto pasivo (reverse charge)"
    assert b"Inversi\xf3n del sujeto pasivo \\(reverse charge\\)" in documento_plano(ue, e)
    suiza = e.emitir({"tipo": "F1", "cliente": fuera | {"nif": "CHE123", "pais": "CH"}, "lineas": [informe]}, HOY)
    entrega = e.emitir({"tipo": "F1", "cliente": fuera, "lineas": [informe | {"causa": "E5"}]}, HOY)
    assert vf.mencion_inversion(suiza) is vf.mencion_inversion(entrega) is None


def documento_plano(f, e):
    """El PDF con sus textos sin comprimir."""
    from facturas.emitir import documento

    pdf = documento(f, e.emisor(), e.ajustes)
    return b"".join(zlib.decompress(t) if t[:1] == b"x" else t for t in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S)) or pdf


@pytest.mark.skipif(not shutil.which("xmllint"), reason="hace falta xmllint")
def test_s2_en_los_esquemas(e, tmp_path):
    """El registro VERI*FACTU, Facturae, UBL y TicketBAI, contra su esquema."""
    import test_emitir
    import test_facturae
    import test_spfe
    import test_ticketbai

    from facturas import facturae, ticketbai

    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [CHAPA, {"concepto": "Grúa", "precio": 100, "tipo": 21}]}, HOY)
    lote = tmp_path / "lote.xml"
    lote.write_text(ET.tostring(vf.lote(e.emisor(), [x["xml"] for x in e.pendientes()], incidencia=False), encoding="unicode"))
    r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(test_emitir.ESQUEMAS / "SuministroLR.xsd"), str(lote)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    fe = facturae.escrito(facturae.factura(f, e.emisor(), e.ajustes["direccion"]))
    test_facturae.valida(fe, tmp_path)
    assert "<LegalReference>Inversión del sujeto pasivo (lo que va sin IVA)</LegalReference>" in fe.decode() and b"SpecialTaxableEvent" not in fe
    ubl = e.ubl(f["numserie"])
    test_spfe.valida(ubl, test_spfe.UBL / "UBL-Invoice-2.5.xsd", tmp_path)
    test_spfe.cuentas(ubl)
    assert b"<cbc:ID>AE</cbc:ID><cbc:Percent>0.00</cbc:Percent><cbc:TaxExemptionReasonCode>VATEX-EU-AE</cbc:TaxExemptionReasonCode>" in ubl
    documento = ticketbai.factura(f, e.emisor(), test_ticketbai.SOFTWARE, "10:00:00")
    texto = ET.tostring(ET.fromstring(facturae.escrito(documento))).decode()
    assert re.findall(r"TipoNoExenta>(S\d)<", texto) == ["S1", "S2"] and "<ImporteTotalFactura>1121.00<" in texto.replace("ns0:", "")


def test_lo_escrito_a_mano_dice_por_que_no_lleva_iva(b):
    """Un 0 % escrito en «Ingresos» era siempre una venta exenta: ni la 59 ni la 60 ni la 122 del 303, ni el 349, y pedía la prorrata."""
    def fila(base, causa="", nif="", **k):
        return {"fecha": "2026-05-04", "numero": f"M{base}", "nif": nif, "nombre": f"Cliente {base}", "base": str(base), "tipo": "0", **({"causa": causa} if causa else {})} | k
    filas = [fila(100, "E5", "FR11123456782"), fila(200, "N2", "DE999999999"), fila(300, "N2", "CHE123456"), fila(400, "E2"), fila(500, "S2", OBRA), fila(600, "E3"),
             fila(700), fila(50, "I03", "S0000001A"), fila(60, "I04"), fila(70, "I07"), fila(1000, tipo="21")]
    guardar(b, 2026, 2, 0, crudo(filas, epigrafe="501.1", beneficio_anterior="20000"))
    p = preparar(b, 2026, 2)
    assert not [x for x in p["errores"] if x["grave"]]
    iva, irpf = p["modelos"][-1]
    assert {k: iva.get(k) for k in ("59", "60", "120", "122", "07")} == {"59": 300, "60": 1000, "120": 300, "122": 500, "07": 1000}
    assert irpf["01"] == 100 + 200 + 300 + 400 + 500 + 600 + 700 + 50 + 60 + 70 + 1000  # todo es ingreso en la renta
    assert {k: round(n, 2) for k, n in p["m349"].items()} and sorted(k[:1] for k in p["m349"].operadores) == ["E", "S"]
    assert prorrata.operaciones(p["ingresos"])[:2] == (3800, 3100)  # lo exento (700) no da derecho; lo que no es una venta no cuenta
    # en la renta, cada cosa en su casilla
    c = renta.actividad_directa(p, 2026)[0]
    assert (c["0171"], c["0173"], c["0174"], c["0178"], c["0180"]) == (3800, 50, 60, 70, 3980)
    _, rutas = ficheros(b, 2026, 2)
    campos = [c for _, _, c in EXPEDIDAS]
    iva_, irpf_ = ([dict(zip(campos, f)) for f in openpyxl.load_workbook(r)[h].iter_rows(min_row=3, values_only=True)] for r, h in ((rutas[1], "EXPEDIDAS"), (rutas[2], "INGRESOS")))
    dicho = {f["numero"]: (f["calificacion"], f["exenta"], f["clave"], f["nif_tipo"], f["pais"]) for f in iva_}
    v = None
    assert dicho == {"M100": (v, "E5", "01", "02", v), "M200": ("N2", v, "01", "02", v), "M300": ("N2", v, "01", "04", "CH"), "M400": (v, "E2", "02", v, v),
                     "M500": ("S2", v, "01", v, v), "M600": (v, "E3", "02", v, v), "M700": (v, "E1", "01", v, v), "M1000": ("S1", v, "01", v, v)}
    assert [(f["numero"], f["factura"], f["concepto"], f["ingreso"]) for f in irpf_ if f["factura"] == "SF"] == [("M50", "SF", "I03", 50), ("M60", "SF", "I04", 60), ("M70", "SF", "I07", 70)]
    # en la contabilidad, a sus cuentas; en el 347, las subvenciones sí y las indemnizaciones no
    saldos = {s["cuenta"]: round(s["haber"] - s["debe"], 2) for s in sumas_y_saldos(llevar(b, 2026)["asientos"])}
    assert (saldos["740"], saldos["746"], saldos["778"], saldos["700"]) == (50, 60, 70, 3800)


def test_avisos_y_errores_de_lo_que_no_lleva_iva(b):
    fila = {"fecha": "2026-05-04", "numero": "7", "nombre": "Muebles Falsos SARL", "nif": "FR11123456782", "base": "100", "tipo": "0"}
    guardar(b, 2026, 2, 0, crudo([fila], epigrafe="501.1", beneficio_anterior="20000"))
    dice = lambda: [(g, x) for g, x in preparar(b, 2026, 2)["avisos"] if x.startswith("Ventas sin IVA a clientes de otro país")]  # noqa: E731
    (g, aviso), = dice()
    assert g == "antes" and "Muebles Falsos SARL 7" in aviso and niveles.aviso(aviso) != aviso
    guardar(b, 2026, 2, 1, crudo([fila | {"causa": "N2"}], epigrafe="501.1", beneficio_anterior="20000"))
    assert not dice() and ver(b, 2026, 3)["usadas"] == ["causa"]
    # con IVA no hay motivo; sin el NIF que hace falta, se avisa; y uno que no existe no cuenta
    malas = [fila | {"tipo": "21", "causa": "E5"}, fila | {"causa": "S2"}, fila | {"causa": "E5", "nif": ""}, fila | {"causa": "XX"}]
    ingresos, *_, errores = leer(limpiar(crudo(malas)) | {"ingresos": {"2": limpiar(crudo(malas))["ingresos"]}, "otros": {}}, 2026)
    assert [(e["fila"], e["campo"], e["grave"]) for e in errores] == [(0, "causa", False), (1, "nif", False), (2, "nif", False), (3, "causa", True)]
    assert [x.get("causa") for x in ingresos] == [None, "S2", "E5"]


def test_en_el_campo_ni_las_subvenciones_de_capital_ni_las_indemnizaciones_pagan_a_cuenta(b):
    """Art. 110.1.c del Reglamento del IRPF. Y en la regla del 70 % con retención no cuenta ninguna subvención (art. 109)."""
    filas = [{"fecha": "2026-05-04", "numero": "1", "nif": OBRA, "base": "1000", "tipo": "12", "retencion": "20"}]
    filas += [{"fecha": "2026-05-04", "base": n, "tipo": "0", "causa": c} for n, c in (("300", "I03"), ("5000", "I04"), ("800", "I07"))]
    guardar(b, 2026, 2, 0, crudo(filas, actividad="B01", regimen_iva="agricola", beneficio_anterior="20000"))
    p = preparar(b, 2026, 2)
    assert p["modelos"][-1][1]["08"] == 1420  # la cosecha con su compensación y la subvención corriente
    from facturas.pagos_130 import con_retencion

    assert con_retencion(p["ingresos"], p["datos"]) == 100


def test_el_libro_de_hacienda_trae_el_motivo(b, tmp_path):
    """Lo que el programa escribe en el libro de expedidas se vuelve a leer igual (`ingresos`)."""
    from facturas.importar import leer_libro

    filas = [{"fecha": "2026-05-04", "numero": str(i), "nif": n, "nombre": "Alguien", "base": "100", "tipo": "0", **({"causa": c} if c else {})}
             for i, (c, n) in enumerate((("E5", "FR11123456782"), ("N2", "DE999999999"), ("S2", OBRA), ("", ""), ("I03", OBRA)))]
    guardar(b, 2026, 2, 0, crudo(filas, epigrafe="501.1", beneficio_anterior="20000"))
    _, rutas = ficheros(b, 2026, 2)
    leidas = [leer_libro(r)[0][2026, 2] for r in rutas[1:3]]
    assert [[x.get("causa", "") for x in suyas] for suyas in leidas] == [["E5", "N2", "S2", ""], ["", "", "", "", "I03"]]
