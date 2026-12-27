"""El IVA de lo que se importa, que se paga en la aduana y se deduce con su documento, el DUA (`aduana`). Documentos y empresas, inventados."""
import http.client
import json
import shutil
import sys
import threading
import xml.etree.ElementTree as ET

import pytest

from facturas import aduana, niveles, separar, sii, tardias
from facturas.bandeja import Bandeja, corregir
from facturas.banco import Banco
from facturas.cuentas import anual, guardar, preparar, presentar, ver
from facturas.libros import recibida
from facturas.partidas import llevar, sumas_y_saldos
from medicion.casos import CASOS, _modulo

sys.path.insert(0, str(CASOS))
from comun import Caso  # noqa: E402

I = _modulo("importa")  # de ahí, los textos de un DUA y de la factura de una agencia
JUGUETES, AGENCIA, OTRA = I.JUGUETES, I.TRANSITARIO, ("Paquetería Fingida SL", "B00310052")
D1, D2, H7 = "26ES00280110012345", "26ES00460110004321", "26ESH7A012345678R4"
SERVICIO = ("Despacho de aduanas y gestión", 100)


def dua(numero=D1, dia="2026-02-10", valor=1000, recargo=False, **k):
    """Un DUA de mercancía que vale eso: un 2,5 % de arancel y, sobre la suma, el 21 % (y su recargo). Con 1.000: 25 + 215,25 (+ 53,30)."""
    arancel = round(valor * .025, 2)
    base = valor + arancel
    return I.dua(numero, dia, "2801 MADRID", JUGUETES[0], "CN", [("A00", valor, 2.5, arancel), ("B00", base, 21, round(base * .21, 2)),
                                                                *([("B01", base, 5.2, round(base * .052, 2))] if recargo else [])], **k)


def factura(quien, numero, dia, sin_iva, servicio=100):
    """Lo que el lector saca de la factura de una agencia: su servicio, al 21 %, y lo demás junto, al 0 %."""
    cuota = round(servicio * .21, 2)
    return {"emisor": quien[0], "nif_emisor": quien[1], "numero_factura": numero, "fecha": dia, "recargo": 0, "retencion": 0,
            "iva": [{"tipo": 0, "base": sin_iva, "cuota": 0}, {"tipo": 21, "base": servicio, "cuota": cuota}], "total": round(servicio + cuota + sin_iva, 2)}


@pytest.fixture
def c(tmp_path):
    c = Caso(tmp_path / "Importadora", I.NOMBRE, I.NIF, 2026)
    c.datos = {"epigrafe": "619.9"}
    c.ingreso("2026-03-15", "V-1", I.CLIENTE[1], I.CLIENTE[0], 10000)
    return c


def agencia(c, numero, dia, renglones, quien=AGENCIA, nota=""):
    c.documento(f"{quien[0]} {numero}", I.agencia(quien, numero, dia, SERVICIO, renglones, nota), factura(quien, numero, dia, round(sum(n for _, n in renglones), 2)))
    c.trato(quien[1], "G22")


def modelos(c, t=1):
    return preparar(c.b, 2026, t)["modelos"][t - 1]


def dichos(c, t=1, que="DUA"):
    """Los avisos de la aduana en ese trimestre. En los niveles llanos se dicen sin jerga."""
    sale = [(g, x) for g, x in preparar(c.b, 2026, t)["avisos"] if que in x or "aduana" in x]
    assert all(niveles.aviso(x) != x and "303" not in niveles.aviso(x) for _, x in sale)
    return sale


def por_numero(c, numero):
    return next(f for f in c.b.todas() if f["datos"]["numero_factura"] == numero)


def test_el_numero_de_un_dua():
    assert all(map(aduana.es_dua, (D1, H7, "26 ES 00280110012345", "26-ES-0028-0110012345", "26ES00280 1A2B3C456")))
    assert not any(map(aduana.es_dua, ("", None, "26FR00280110012345", "26ES0028011001234", "26ES002801100123456", "2026/118", "ES00280110012345")))
    assert aduana.numeros_en(f"MRN {D1}\notro 26ES 0046 011 0004321 y otra vez {D1}") == (D1, D2)


def test_se_lee_solo_del_papel_y_lo_mira_siempre_una_persona(c):
    c.documento("dua", dua(recargo=True))
    f = c.b.todas()[0]
    assert f["dua"] and f["estado"] == "revisar" and [m["texto"] for m in f["motivos"]] == [aduana.MOTIVO]
    assert f["datos"] == {"emisor": "Aduana", "nif_emisor": "", "numero_factura": D1, "fecha": "2026-02-10", "iva": [{"tipo": 21, "base": 1025, "cuota": 215.25}],
                          "recargo": 53.3, "retencion": 0, "arancel": 25, "total": 293.55}


def test_varias_partidas_y_su_resumen_cuentan_una_vez():
    """Un DUA con tres mercancías: cada una con sus tributos y, al final, la suma. Las dos del mismo importe son dos."""
    filas = "\n".join(f"  {k}   {b}   {t}   {q}  R" for k, b, t, q in (
        ("A00", "100,00", "5,00", "5,00"), ("B00", "105,00", "21,00", "22,05"), ("A00", "200,00", "5,00", "10,00"), ("B00", "210,00", "21,00", "44,10"),
        ("A00", "300,00", "5,00", "15,00"), ("B00", "315,00", "21,00", "66,15"), ("B00", "630,00", "21,00", "132,30"), ("A00", "600,00", "5,00", "30,00"),
        ("B00", "50,00", "4,00", "2,00")))
    d = aduana.leer(I.dua(D1, "2026-02-10", "2801 MADRID", "X", "CN", []).replace("   Total:", filas + "\n   Total:"))
    assert d["iva"] == [{"tipo": 4, "base": 50, "cuota": 2}, {"tipo": 21, "base": 630, "cuota": 132.3}] and d["arancel"] == 30 and d["total"] == 164.3


def test_lo_que_no_esta_en_el_papel_sale_de_la_lectura_y_se_dice():
    """Una foto mala: el texto no trae ni el número ni las filas. Vale lo que haya leído el lector, si la cuenta sale."""
    leido = {"numero_factura": D1, "fecha": "2026-02-10", "iva": [{"tipo": 21, "base": 1025, "cuota": 215.25}, {"tipo": 0, "base": 1025, "cuota": 0}, {"tipo": 21, "base": 9, "cuota": 100}]}
    d = aduana.leer("borroso", leido)
    assert (d["numero_factura"], d["fecha"], d["iva"], d["total"]) == (D1, "2026-02-10", [{"tipo": 21, "base": 1025, "cuota": 215.25}], 215.25)
    nada = aduana.motivos(aduana.leer("borroso"), "borroso", True)
    assert nada[0] == aduana.MOTIVO and any("sin su número" in m for m in nada) and "sin fecha" in nada


def test_la_factura_de_la_agencia_no_es_el_dua(c):
    """La que lo nombra con todas sus letras, y con el desglose de lo pagado, sigue siendo una factura."""
    agencia(c, "A-1", "2026-02-12", [("IVA de la importación", 215.25), ("Derechos de importación", 25)], nota=f"Su DUA {D1}, aduana de despacho 2801, masa bruta 214 kg")
    f = c.b.todas()[0]
    assert not f.get("dua") and f["datos"]["numero_factura"] == "A-1" and f["aduana"] == {"cita": [D1], "suyos": [25, 215.25], "importes": [21, 25, 100, 215.25, 240.25]}


def test_con_el_numero_del_dua_por_numero_de_factura_se_pregunta(c):
    """El lector coge a veces el MRN como número de la factura de la agencia: con él se tomaría por el documento de la aduana."""
    texto = I.agencia(AGENCIA, "A-1", "2026-02-12", SERVICIO, [("IVA de la importación", 215.25)], f"MRN {D1}")
    c.documento("agencia", texto, factura(AGENCIA, D1, "2026-02-12", 215.25))
    f = c.b.todas()[0]
    assert f["datos"]["numero_factura"] == "" and f["motivos"][0] == {"texto": aduana.OTRO_NUMERO, "campo": "numero_factura"} and not f.get("dua")
    assert aduana.OTRO_NUMERO in c.b.segun_el_papel(f["id"], f["datos"] | {"numero_factura": D1})  # y al aprobarla a mano


def test_el_dua_detras_de_la_factura_en_el_mismo_pdf():
    """Las agencias mandan un solo PDF con su factura y, detrás, el documento de la aduana: son dos cosas, y se ofrece separarlas."""
    suya = I.agencia(AGENCIA, "A-1", "2026-02-12", SERVICIO, [("IVA de la importación", 215.25)], f"MRN {D1}")
    assert separar.empiezan(f"{suya}\f{dua()}", I.NIF, "A-1") == (1, 2)
    assert separar.empiezan(f"{dua()}\f{dua(D2)}", I.NIF, D1) == (1, 2)
    assert separar.empiezan(f"{dua()}\f{dua()}", I.NIF, D1) == (1,)  # dos hojas del mismo


def test_lo_que_adelanta_la_agencia_no_cuenta_dos_veces(c):
    """La factura de la agencia nombra el DUA y cobra 300 de un transporte exento además de lo que pagó en la aduana: esos 300 sí son suyos."""
    c.recibida(*JUGUETES, "FT-1", "2026-02-01", [("Juguetes", 1000, 0)], cero=I.FUERA)
    c.trato(JUGUETES[1], "G01", pais="CN")
    c.documento("dua", dua())
    agencia(c, "A-1", "2026-02-12", [("Transporte hasta el puerto", 300), ("IVA de la importación", 215.25), ("Derechos de importación", 25)], nota=f"MRN {D1}")
    c.terminar()
    iva, irpf = modelos(c)
    assert {k: iva[k] for k in ("28", "29", "32", "33", "45")} == {"28": 100, "29": 21, "32": 1025, "33": 215.25, "45": 236.25}
    assert round(irpf["02"] - irpf["dificil"], 2) == 1000 + 25 + 300 + 100 and not dichos(c)
    f, d = por_numero(c, "A-1"), por_numero(c, D1)
    assert f["suplido"] == {"importe": 240.25, "duas": [D1], "como": "cita"} and (d["cobrada"]["numero"], d["cobrada"]["importe"]) == ("A-1", 240.25)
    assert aduana.por_pagar(d) == 0  # en el banco no se busca: lo pagó la agencia


def test_la_agencia_que_solo_pago_el_iva(c):
    """Dice el IVA y no el arancel, que pagó el negocio: los 80 de más que cobra sin IVA son suyos."""
    c.documento("dua", dua())
    agencia(c, "A-1", "2026-02-12", [("IVA de la importación", 215.25), ("Transporte hasta el puerto", 80)], nota=f"MRN {D1}")
    c.terminar()
    assert por_numero(c, "A-1")["suplido"]["importe"] == 215.25 and aduana.por_pagar(por_numero(c, D1)) == 25
    irpf = modelos(c)[1]
    assert round(irpf["02"] - irpf["dificil"], 2) == 25 + 80 + 100


def test_sin_que_lo_nombre_se_casa_por_el_importe(c):
    """Dos envíos cobrados en una factura que no dice de cuáles son: la suma coincide. La otra agencia cobra solo el IVA del tercero."""
    c.documento("dua 1", dua(D1, "2026-02-10"))
    c.documento("dua 2", dua(D2, "2026-02-14", 600))  # 15 + 129,15
    c.documento("dua 3", dua("26ES00080110000003", "2026-02-15", 800))  # 20 + 172,20
    agencia(c, "A-1", "2026-02-20", [("Impuestos y aranceles pagados por su cuenta", 240.25 + 144.15)])
    agencia(c, "B-1", "2026-02-21", [("IVA importación", 172.2)], quien=OTRA)
    c.terminar()
    assert [por_numero(c, n)["cobrada"]["numero"] for n in (D1, D2, "26ES00080110000003")] == ["A-1", "A-1", "B-1"]
    assert por_numero(c, "26ES00080110000003")["cobrada"]["importe"] == 172.2 and aduana.por_pagar(por_numero(c, "26ES00080110000003")) == 20
    iva, irpf = modelos(c)
    assert (iva["28"], iva["32"], iva["33"]) == (200, 1025 + 615 + 820, round(215.25 + 129.15 + 172.2, 2))
    assert round(irpf["02"] - irpf["dificil"], 2) == 200 + 25 + 15 + 20 and not dichos(c)


def test_la_unica_que_puede_ser_se_dice_y_si_hay_dos_no_se_elige(c):
    c.documento("dua 1", dua(D1))
    agencia(c, "A-1", "2026-02-20", [("IVA importación y gastos del puerto", 260)])  # 240,25 de la aduana, y algo más que no se explica
    c.terminar()
    assert por_numero(c, "A-1")["suplido"] == {"importe": 240.25, "duas": [D1], "como": "sola"}
    assert [g for g, _ in dichos(c)] == ["revisa"] and "se da por cobrado" in dichos(c)[0][1]
    c.documento("dua 2", dua(D2, "2026-02-14", 990))
    f = por_numero(c, D2)
    c.b.decidir(f["id"], "aprobada", f["datos"])
    assert not por_numero(c, "A-1").get("suplido")
    (g, x), = dichos(c)
    assert g == "antes" and "no se sabe de qué DUA" in x and "A-1" in x


def test_sin_el_dua_se_pide(c):
    """El IVA de la aduana no se deduce con la factura de la agencia ni con la de quien vende (art. 97.Uno.3.º de la ley)."""
    c.recibida(*JUGUETES, "FT-1", "2026-02-01", [("Juguetes", 1000, 0)], cero=I.FUERA)
    c.trato(JUGUETES[1], "G01", pais="CN")
    agencia(c, "A-1", "2026-02-12", [("IVA de la importación", 215.25)])
    c.terminar()
    assert modelos(c)[0]["45"] == 21 and [g for g, _ in dichos(c)] == ["antes", "antes"]
    assert any(AGENCIA[0] in x for _, x in dichos(c)) and any(JUGUETES[0] in x for _, x in dichos(c))


def test_un_gasto_exento_del_mismo_importe_no_es_lo_de_la_aduana(c):
    c.documento("dua", dua())
    c.recibida("Seguros Inventados SA", "A00310060", "S-1", "2026-02-20", [("Póliza", 240.25, 0)])
    c.trato("A00310060", "G21")
    c.terminar()
    assert not por_numero(c, "S-1").get("suplido") and not por_numero(c, D1).get("cobrada")


def test_una_exportacion_no_paga_nada_en_la_aduana(c):
    agencia(c, "A-1", "2026-02-12", [("Despacho de exportación, DUA y aduana", 90)])
    assert not (c.b.todas()[0].get("aduana") or {}).get("suyos")
    c.terminar()
    assert not dichos(c)


def test_se_corrige_en_la_pantalla(c):
    crudo = {"numero_factura": "26 ES 00280110012345", "fecha": "2026-02-10", "iva": [{"tipo": "21", "base": "1.025", "cuota": "215,25"}], "arancel": "25", "total": "9", "nif_emisor": ""}
    d, avisos, suma = corregir(crudo, I.NIF)
    assert not avisos and suma == d["total"] == 240.25 and d["numero_factura"] == D1 and d["arancel"] == 25
    # a medio escribir su número, si ya se sabía que lo era, sigue siéndolo; sin decirlo, es una factura cualquiera
    assert "arancel" in corregir(crudo | {"numero_factura": "", "dua": True})[0] and "arancel" not in corregir(crudo | {"numero_factura": ""})[0]
    assert any("arancel" in a["texto"] or "«mucho»" in a["texto"] for a in corregir(crudo | {"arancel": "mucho"})[1])
    # el año del número y la fecha; el mismo DUA dos veces, aunque se lean distinto
    c.documento("dua", dua())
    c.terminar()
    f = c.b.todas()[0]
    assert c.b.segun_el_papel(f["id"], f["datos"]) == []
    assert any("no es de 2026" in a for a in c.b.segun_el_papel(f["id"], f["datos"] | {"fecha": "2025-02-10"}))
    assert any("no sale en el documento" in a for a in c.b.segun_el_papel(f["id"], f["datos"] | {"numero_factura": D2}))
    c.documento("otra vez", dua() + "\n copia para el destinatario")
    assert any("repetida" in m["texto"] for f in c.b.todas() if f["estado"] == "revisar" for m in f["motivos"])


def test_por_la_pantalla(c, abrir):
    c.documento("dua", dua())
    f = c.b.todas()[0]
    r = abrir(c.b)("POST", "/api/comprobar", {"id": f["id"], "datos": {"numero_factura": D1, "fecha": "2026-02-10", "arancel": "25", "iva": [{"tipo": "21", "base": "1025", "cuota": "215,25"}]}})
    assert r["dua"] is True and r["avisos"] == [] and r["suma"] == 240.25


@pytest.fixture
def abrir():
    """Una carpeta abierta en la pantalla: da con qué pedirle cosas."""
    from facturas.pantalla import servidor

    abiertos = []

    def de(b):
        s = servidor(b, 0)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        abiertos.append(s)

        def pedir(metodo, ruta, cuerpo=None):
            con = http.client.HTTPConnection("127.0.0.1", s.server_address[1], timeout=20)
            con.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1", "Content-Type": "application/json"})
            return json.loads(con.getresponse().read())
        return pedir
    yield de
    for s in abiertos:
        s.shutdown()
        s.server_close()


def test_en_tipo_de_gasto_es_mercancia_mientras_no_se_diga_otra_cosa(c):
    c.documento("dua", dua())
    c.terminar()
    v = ver(c.b, 2026, 1)
    (p,) = [p for p in v["proveedores"] if p["nif"] == "@ADUANA"]
    assert (p["nombre"], p["concepto"], p["sin_iva"], p["fuera"], p["propio"]) == ("Aduana", "G01", False, False, False)
    assert {"clave": f"@ADUANA|{D1}", "texto": f"Aduana, {D1}"} in v["sueltas"]
    assert not any("tipo de gasto" in a["texto"] for a in v["avisos"])


@pytest.mark.parametrize("regimen", ["recargo", "exento", "agricola"])
def test_quien_no_deduce_el_iva_lo_tiene_de_gasto(c, regimen):
    """También la aduana cobra el recargo a quien está en él (art. 156.2.º de la ley). Si el DUA no lo trae, se dice."""
    c.datos |= {"regimen_iva": regimen, "epigrafe": "" if regimen == "agricola" else "659.4", **({"actividad": "B01"} if regimen == "agricola" else {})}
    c.documento("dua", dua(recargo=regimen == "recargo"))
    c.documento("otro", dua(D2, "2026-03-01"))
    agencia(c, "A-1", "2026-02-12", [("IVA de la importación", 215.25 + (53.3 if regimen == "recargo" else 0)), ("Aranceles", 25)], nota=f"MRN {D1}")
    c.terminar()
    p = preparar(c.b, 2026, 1)
    irpf = p["modelos"][0][1]
    gasto = 121 + 2 * 240.25 + (53.3 if regimen == "recargo" else 0)
    assert round(irpf["02"] - irpf["dificil"], 2) == round(gasto, 2) and not any(x["deducible"] for x in p["gastos"])
    assert [g for g, x in dichos(c) if "sin recargo" in x and D2 in x and D1 not in x] == (["revisa"] if regimen == "recargo" else [])


def test_en_criterio_de_caja_se_deduce_al_importar(c):
    """Las importaciones quedan fuera del criterio de caja (art. 163 duodecies.Dos.e de la ley): no esperan al pago."""
    c.datos |= {"criterio_caja": "si"}
    c.documento("dua", dua())
    agencia(c, "A-1", "2026-02-12", [("IVA y aranceles de la importación", 240.25)], nota=f"MRN {D1}")
    c.terminar()
    assert (modelos(c)[0]["33"], modelos(c)[0].get("29", 0)) == (215.25, 0)
    por_pagar = json.dumps(ver(c.b, 2026, 1)["caja"])
    assert "A-1" in por_pagar and D1 not in por_pagar


def test_con_prorrata_se_deduce_su_parte(c):
    c.datos |= {"prorrata": "general", "prorrata_provisional": "40"}
    c.documento("dua", dua())
    c.terminar()
    iva, irpf = modelos(c)
    assert (iva["32"], iva["33"]) == (1025, 86.1) and round(irpf["02"] - irpf["dificil"], 2) == round(25 + 215.25 - 86.1, 2)


def test_la_que_llega_con_su_año_presentado(c):
    """Su IVA va al primer trimestre sin presentar, en las mismas casillas; su arancel, a su año."""
    c.terminar()
    for t in (1, 2, 3, 4):
        presentar(c.b, 2026, t)
    guardar(c.b, 2027, 1, 0, {"ingresos": [], "otros": [], "tratos": {}, "datos": c.datos})
    c.documento("dua", dua(dia="2026-12-20"))
    f = c.b.todas()[0]
    c.b.decidir(f["id"], "aprobada", f["datos"])
    p = preparar(c.b, 2027, 1)
    assert (p["modelos"][0][0]["32"], p["modelos"][0][0]["33"], p["modelos"][0][1]["02"]) == (1025, 215.25, 0)
    assert [(x["gasto"], x["cuota"]) for x in preparar(c.b, 2026, 4)["tardios"]] == [(25, 215.25)] and tardias  # el gasto, en 2026


def test_un_dua_solo_con_aranceles_no_entra_en_el_iva(c):
    """La importación exenta (o la que paga el IVA con el 303, que este programa no hace): solo cuesta el arancel."""
    c.documento("dua", I.dua(D1, "2026-02-10", "2801 MADRID", "X", "CN", [("A00", 1000, 2.5, 25)]))
    d = c.b.todas()[0]["datos"]
    assert d["iva"] == [] and d["total"] == 25
    c.terminar()
    iva, irpf = modelos(c)
    assert not iva.get("32") and not iva.get("33") and round(irpf["02"] - irpf["dificil"], 2) == 25


def test_en_los_libros_y_en_el_sii(c, tmp_path):
    """«F5», con el propio negocio como proveedor y sin inversión del sujeto pasivo; la del vendedor de fuera no se registra en el IVA."""
    c.recibida(*JUGUETES, "FT-1", "2026-02-01", [("Juguetes", 1000, 0)], cero=I.FUERA)
    c.trato(JUGUETES[1], "G01", pais="CN")
    c.documento("dua", dua())
    c.datos |= {"sii": "1"}
    c.terminar()
    p = preparar(c.b, 2026, 1)
    f = {x["numero"]: recibida(x, 2026, "", 1, "A03") for x in p["gastos"]}
    assert (f[D1]["factura"], f[D1]["clave"], f[D1]["base"], f[D1]["cuota"], f[D1]["deducible"], f[D1]["gasto"]) == ("F5", "01", 1025, 215.25, 215.25, 25)
    assert (f["FT-1"]["factura"], f["FT-1"]["cuota"], f["FT-1"]["gasto"], f["FT-1"]["solo_irpf"]) == ("F6", "", 1000, True)
    regs, sin_numero = sii.Suministro(c.b).registros(2026)
    assert [(r["numero"], r["nif"]) for r in regs if r["libro"] == "R"] == [(D1, I.NIF)] and not sin_numero


def test_el_390(c):
    c.documento("dua", dua())
    c.documento("libros", I.dua(D2, "2026-05-10", "2801 MADRID", "X", "US", [("B00", 500, 4, 20)]))
    c.documento("maquina", dua("26ES00080110000003", "2026-06-15", 8000))
    c.trato("@ADUANA|26ES00080110000003", "INV")
    c.terminar()
    m = anual(c.b, 2026)["390"]
    assert {k: m[k] for k in ("202", "203", "621", "622", "52", "53", "625", "626", "54", "55", "64")} == {
        "202": 500, "203": 20, "621": 1025, "622": 215.25, "52": 1525, "53": 235.25, "625": 8200, "626": 1722, "54": 8200, "55": 1722, "64": 1957.25}


def test_en_la_contabilidad_se_le_debe_a_quien_lo_pago(c):
    """Lo que pagó la agencia se le debe a ella, y a la aduana nada; lo que se paga en la aduana, a la aduana."""
    c.recibida(*JUGUETES, "FT-1", "2026-02-01", [("Juguetes", 1000, 0)], cero=I.FUERA)
    c.trato(JUGUETES[1], "G01", pais="CN")
    c.documento("dua", dua())
    agencia(c, "A-1", "2026-02-12", [("IVA y aranceles de la importación", 240.25)], nota=f"MRN {D1}")
    c.documento("otro", dua(D2, "2026-03-01"))
    c.terminar()
    saldos = {s["cuenta"]: round(s["debe"] - s["haber"], 2) for s in sumas_y_saldos(llevar(c.b, 2026)["asientos"])}
    assert saldos["600"] == 1050 and saldos["400"] == -1000 and saldos["410"] == -round(121 + 240.25 + 240.25, 2)


def test_el_cargo_del_banco(c):
    """El adeudo de la agencia paga su factura entera, y el de la aduana, el DUA que se pagó allí."""
    c.documento("dua", dua())
    agencia(c, "A-1", "2026-02-12", [("IVA y aranceles de la importación", 240.25)], nota=f"MRN {D1}")
    c.documento("otro", dua(D2, "2026-03-01", 600))
    c.terminar()
    banco = Banco(c.b)
    banco.meter("extracto.csv", ("Fecha;Concepto;Importe;Saldo\n15/02/2026;RECIBO TRANSPORTES TRANSITARIOS DE FABULA SL;-361,25;1000,00\n"
                                 f"02/03/2026;ADUANA PAGO DUA {D2};-144,15;855,85\n").encode())
    pagos = banco.pagos()
    assert [round(sum(n for _, n in pagos.get(por_numero(c, x)["id"], [])), 2) for x in ("A-1", D1, D2)] == [361.25, 0, 144.15]


def test_el_arancel_de_una_maquina_se_amortiza_con_ella(c):
    c.documento("dua", dua(valor=8000))
    c.trato(f"@ADUANA|{D1}", "INV")
    c.terminar()
    p = preparar(c.b, 2026, 1)
    assert [(x["nombre"], x["valor"]) for x in p["propuestas"]] == [(f"Aranceles del DUA {D1}", 200)] and p["modelos"][0][0]["34"] == 8200


def test_no_enseña_nada_a_las_fichas(c):
    c.documento("dua", dua())
    c.terminar()
    c.documento("otro", dua(D2))
    assert [m["texto"] for m in por_numero(c, D2)["motivos"]] == [aduana.MOTIVO]


def test_el_agente_lo_propone_con_su_arancel(c):
    from facturas.propuestas import Propuestas

    c.documento("dua", dua())
    f = c.b.todas()[0]
    p = Propuestas(c.b)
    r = p.proponer("factura_aprobar", f["id"], {"datos": {"arancel": 30}}, "el arancel es 30", "agente")
    p.aceptar(r["id"])
    d = por_numero(c, D1)
    assert d["estado"] == "aprobada" and (d["datos"]["arancel"], d["datos"]["total"]) == (30, 245.25)


@pytest.mark.skipif(not shutil.which("xmllint"), reason="hace falta xmllint")
def test_el_registro_del_sii_vale_para_su_esquema(c, tmp_path):
    from test_sii import texto, valida

    c.documento("dua", dua())
    c.datos |= {"sii": "1"}
    c.terminar()
    lote = sii.lote("R", {"nombre": I.NOMBRE, "nif": I.NIF}, [r for r in sii.Suministro(c.b).registros(2026)[0] if r["libro"] == "R"])
    valida(ET.tostring(lote), tmp_path)
    (e,) = lote.iter(f"{{{sii.SIILR}}}RegistroLRFacturasRecibidas")
    assert texto(e, "lr:FacturaRecibida/sii:TipoFactura") == "F5" and texto(e, "lr:FacturaRecibida/sii:Contraparte/sii:NIF") == I.NIF


def test_en_otra_carpeta_sigue_siendo_un_dua(c):
    """Un DUA aprobado como una factura cualquiera, con una versión anterior del programa, se conoce por su número."""
    c.documento("dua", dua())
    i = c.b.todas()[0]["id"]
    c.b.decidir(i, "aprobada", {"emisor": "AEAT Aduanas", "nif_emisor": "Q2826000H", "numero_factura": D1, "fecha": "2026-02-10", "recargo": 0, "retencion": 0, "total": 1240.25,
                                "iva": [{"tipo": 21, "base": 1025, "cuota": 215.25}]})
    f = Bandeja(c.b.carpeta).todas()[0]
    assert f["dua"] and f["datos"]["total"] == 215.25 and f["datos"]["arancel"] == 0


@pytest.mark.parametrize("dia, de_la_agencia", [("2026-12-28", "2027-01-05"), ("2027-01-03", "2026-12-29")])
def test_la_agencia_cobra_en_otro_año(c, dia, de_la_agencia):
    """El DUA de fin de año, con la factura de la agencia del siguiente (o al revés): pagada entera desde el banco, no queda nada debido."""
    c.terminar()
    guardar(c.b, 2027, 1, 0, {"ingresos": [], "otros": [], "tratos": c.tratos, "datos": c.datos})
    c.documento("dua", dua(D1 if dia < "2027" else "27ES00280110012345", dia))
    agencia(c, "A-1", de_la_agencia, [("IVA y aranceles de la importación", 240.25)])
    for f in c.b.todas():
        c.b.decidir(f["id"], "aprobada", f["datos"])
    assert por_numero(c, "A-1")["suplido"]["importe"] == 240.25
    Banco(c.b).meter("extracto.csv", f"Fecha;Concepto;Importe;Saldo\n01/01/2026;INGRESO;5000,00;5000,00\n{int(de_la_agencia[8:]) + 1:02d}/{de_la_agencia[5:7]}/{de_la_agencia[:4]};"
                             "RECIBO TRANSITARIOS DE FABULA SL;-361,25;4638,75\n".encode())
    for año in (2026, 2027):
        r = llevar(c.b, año)
        assert not [a for a in r["avisos"] if "no cuadra" in a or "no coincide" in a]
        saldos = {s["cuenta"]: round(s["debe"] - s["haber"], 2) for s in sumas_y_saldos(r["asientos"])}
        gasto = {int(dia[:4]): 25}.get(año, 0) + {int(de_la_agencia[:4]): 100}.get(año, 0)
        assert round(sum(n for k, n in saldos.items() if k[0] == "6"), 2) == gasto, (año, saldos)
        assert abs(sum(n for n in saldos.values())) < .01
        if año == 2027:
            assert not saldos.get("410"), saldos
