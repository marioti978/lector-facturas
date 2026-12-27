"""Los cobros de las facturas emitidas: qué debe cada cliente, lo que dice el banco, lo que marca una persona y dónde se ve."""
import json
import re
import shutil
import subprocess
from datetime import date

import pytest

from facturas import cobros
from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.emitir import Emision, NoSePuede, documento
from test_repaso_datos import Pantalla

HOY = date(2026, 11, 2)
OBRAS = {"nombre": "Obras Inventadas del Norte SL", "nif": "B00000018", "direccion": "Calle Ficticia, 2, 28001 Madrid"}
COLEGIO = {"nombre": "Colegio Imaginario SA", "nif": "A00000018", "direccion": "Plaza Falsa, 1, 28001 Madrid"}
IBAN = "ES9121000418450200051332"
CAB = "Fecha;Concepto;Importe\n"


@pytest.fixture
def b(tmp_path):
    (tmp_path / "negocio").mkdir()
    x = Bandeja(tmp_path / "negocio")
    x.negocio = {"nombre": "Taller Inventado", "nif": "00000001R"}
    Emision(x).ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    return x


@pytest.fixture
def pantalla(b):
    p = Pantalla(b)
    yield p
    p.s.shutdown()
    p.s.server_close()


def emitir(b, fecha, base, cliente=OBRAS, **mas):
    """Una factura completa de `base` más el 21 %; devuelve su número."""
    return Emision(b).emitir({"tipo": "F1", "cliente": cliente, "lineas": [{"concepto": "Reparación", "precio": base, "tipo": 21}], **mas},
                             date.fromisoformat(fecha))["numserie"]


def extracto(b, *filas, nombre="octubre.csv"):
    """Entradas y cargos [(día/mes/año, concepto, importe)] en un CSV del banco."""
    return Banco(b).meter(nombre, (CAB + "".join(f"{f};{t};{n}\n" for f, t, n in filas)).encode())


def como(b, hoy=HOY):
    return {x["id"]: (x["estado"], x["falta"]) for x in cobros.ver(b, hoy)}


def entradas(b):
    return {m["texto"]: m for m in Banco(b).ver()["movimientos"] if m["importe"] > 0}


# --- qué se debe ---


def test_lo_que_se_debe_de_cada_factura(b):
    """El total menos la retención, con lo que le quitan sus rectificativas; ni tiques, ni anuladas, ni los honorarios del despacho."""
    a = emitir(b, "2026-10-01", 1000)
    con_retencion = emitir(b, "2026-10-02", 1000, COLEGIO, retencion=15)
    anulada = emitir(b, "2026-10-03", 50)
    e = Emision(b)
    e.anular(anulada)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Café", "precio": 1, "tipo": 10}]}, HOY)
    e.emitir({"tipo": "F1", "cliente": OBRAS, "lineas": [{"concepto": "Cuota", "precio": 60, "tipo": 21}]}, HOY, origen={"honorarios": "x", "periodo": "2026-10"})
    assert como(b) == {a: ("pendiente", 1210.0), con_retencion: ("pendiente", 1060.0)}
    r = e.rectificar(a, [{"concepto": "Rebaja", "precio": -200, "tipo": 21}], hoy=HOY)["numserie"]
    assert como(b)[a] == ("pendiente", 968.0)
    e.rectificar(r, [{"concepto": "Rebaja de más", "precio": 100, "tipo": 21}], hoy=HOY)  # la de la rectificativa, también a la primera
    assert como(b)[a] == ("pendiente", 1089.0)
    e.rectificar(con_retencion, [{"concepto": "Todo", "precio": -1000, "tipo": 21}], hoy=HOY)
    assert como(b)[con_retencion] == ("cobrada", 0.0)  # no queda nada que cobrar


@pytest.mark.parametrize("dice", ["TRANSFERENCIA F2026-00012", "TRF F2026 12 COMUNIDAD", "PAGO 2026/12", "FACTURA 12", "FRA. Nº 12", "FRA NUM 0012 GRACIAS", "F202600012"])
def test_el_banco_nombra_la_factura(dice):
    from facturas.banco import palabras

    assert cobros.nombradas(" ".join(palabras(dice)), {12: ["F2026-00012"]}) == {"F2026-00012"}


@pytest.mark.parametrize("dice", ["TRANSFERENCIA 12", "FACTURA 12/11/2026", "FACTURA 120", "PAGO 2026-12-11", "FACTURA 2026/00120", "FRA 112", "RECIBO 20261200"])
def test_una_cifra_cualquiera_no_es_la_factura(dice):
    from facturas.banco import palabras

    assert not cobros.nombradas(" ".join(palabras(dice)), {12: ["F2026-00012"]})


# --- lo que dice el banco ---


def test_lo_que_entra_del_cliente_con_ese_importe_pasa_solo(b):
    a, c, otra = emitir(b, "2026-10-01", 1000), emitir(b, "2026-10-02", 500, COLEGIO), emitir(b, "2026-10-03", 300)
    extracto(b, ("05/10/2026", "TRANSFERENCIA DE OBRAS INVENTADAS DEL NORTE", "1210,00"), ("06/10/2026", "TRANSF A00000018 MATERIAL", "605,00"),
             ("07/10/2026", f"ABONO {otra}", "363,00"))
    assert como(b) == {a: ("cobrada", 0.0), c: ("cobrada", 0.0), otra: ("cobrada", 0.0)}
    x = next(x for x in cobros.ver(b, HOY) if x["id"] == a)
    assert [(c_["fecha"], c_["importe"], c_["de"]) for c_ in x["cobros"]] == [("2026-10-05", 1210.0, "banco")]
    m = entradas(b)["TRANSFERENCIA DE OBRAS INVENTADAS DEL NORTE"]
    assert (m["estado"], m["clase"], m["persona"], m["cobra"]) == ("entrada", "cliente", False, {a: 1210.0})


def test_una_cuota_de_cada_mes_cobra_la_mas_antigua(b):
    """El mismo importe cada mes: cada transferencia cobra la más vieja que queda, no una cualquiera."""
    tres = [emitir(b, f"2026-{m:02d}-01", 100) for m in (8, 9, 10)]
    extracto(b, ("10/09/2026", "TRF OBRAS INVENTADAS DEL NORTE SL", "121,00"), ("12/10/2026", "TRF OBRAS INVENTADAS DEL NORTE SL", "121,00"))
    assert [como(b)[n][0] for n in tres] == ["cobrada", "cobrada", "pendiente"]


def test_si_nombra_una_factura_no_cobra_otra(b):
    a, c = emitir(b, "2026-10-01", 100), emitir(b, "2026-10-02", 100)
    extracto(b, ("05/10/2026", "OBRAS INVENTADAS DEL NORTE PAGO FACTURA 2", "121,00"))
    assert como(b) == {a: ("pendiente", 121.0), c: ("cobrada", 0.0)}


def test_lo_dudoso_se_propone_y_lo_decide_una_persona(b):
    a, c, otra = emitir(b, "2026-10-01", 100), emitir(b, "2026-10-05", 200), emitir(b, "2026-10-06", 400, COLEGIO)
    extracto(b, ("10/10/2026", "ABONO REF 5512", "121,00"), ("11/10/2026", "TRANSF OBRAS INVENTADAS DEL NORTE", "363,00"),
             ("12/10/2026", "TRANSF COLEGIO IMAGINARIO", "200,00"), ("13/10/2026", "TRANSFERENCIA DE UN PARTICULAR", "17,00"))
    m = entradas(b)
    # sin nombre, solo el importe: se propone la que lo tiene; la suma de dos del mismo cliente; una parte de lo que debe
    assert (m["ABONO REF 5512"]["estado"], m["ABONO REF 5512"]["opciones"]) == ("cobro", [[a]])
    assert m["TRANSF OBRAS INVENTADAS DEL NORTE"]["opciones"] == [[a, c]] and m["TRANSF OBRAS INVENTADAS DEL NORTE"]["propuesta"] == "cliente"
    assert m["TRANSF COLEGIO IMAGINARIO"]["opciones"] == [[otra]] and m["TRANSF COLEGIO IMAGINARIO"]["quien"] == "Colegio Imaginario SA"
    assert "opciones" not in m["TRANSFERENCIA DE UN PARTICULAR"] and m["TRANSFERENCIA DE UN PARTICULAR"]["propuesta"] == ""
    assert {e for e, _ in como(b).values()} == {"pendiente"}  # nada se da por cobrado sin que alguien lo diga
    x = Banco(b)
    assert x.cobrar(m["TRANSF OBRAS INVENTADAS DEL NORTE"]["id"], [a, c]) is True
    assert x.cobrar(m["TRANSF COLEGIO IMAGINARIO"]["id"], [otra]) is False  # no suma lo mismo: hay que decirlo a propósito
    assert x.cobrar(m["TRANSF COLEGIO IMAGINARIO"]["id"], [otra], con_diferencia=True) is True
    assert como(b) == {a: ("cobrada", 0.0), c: ("cobrada", 0.0), otra: ("parte", 284.0)}
    # lo decidido se deshace, y con «no es esa» no se vuelve a proponer
    x.deshacer(m["TRANSF COLEGIO IMAGINARIO"]["id"])
    x.rechazar(m["TRANSF COLEGIO IMAGINARIO"]["id"], [otra])
    assert como(b)[otra] == ("pendiente", 484.0) and "opciones" not in entradas(b)["TRANSF COLEGIO IMAGINARIO"]


def test_el_nombre_del_banco_se_aprende(b):
    """Un cliente que en el banco se llama de otra manera: dicho una vez, el siguiente cobro suyo pasa solo."""
    a, c = emitir(b, "2026-09-01", 100), emitir(b, "2026-10-01", 250)
    extracto(b, ("05/09/2026", "TRF GRUPO EDIFICANTE 88", "121,00"), ("05/10/2026", "TRF GRUPO EDIFICANTE 91", "302,50"))
    m = [x for x in Banco(b).ver()["movimientos"] if x["fecha"] == "2026-09-05"][0]
    assert m["estado"] == "cobro" and como(b)[c] == ("pendiente", 302.5)
    Banco(b).cobrar(m["id"], [a])
    assert como(b) == {a: ("cobrada", 0.0), c: ("cobrada", 0.0)}


def test_deshacer_lo_que_paso_solo(b):
    a = emitir(b, "2026-10-01", 100)
    extracto(b, ("05/10/2026", "TRF OBRAS INVENTADAS DEL NORTE", "121,00"))
    m = entradas(b)["TRF OBRAS INVENTADAS DEL NORTE"]
    assert m["cobra"] == {a: 121.0}
    Banco(b).deshacer(m["id"])
    m = entradas(b)["TRF OBRAS INVENTADAS DEL NORTE"]
    assert m["estado"] == "cobro" and m["opciones"] == [[a]] and como(b)[a] == ("pendiente", 121.0)


def test_un_cliente_ya_decidido_no_tapa_la_factura(b):
    """Quien ya marcó «cobro a un cliente» en entradas parecidas: si ahora debe facturas de otro importe, se pregunta cuál cobra."""
    extracto(b, ("05/09/2026", "TRF OBRAS INVENTADAS DEL NORTE", "50,00"))
    Banco(b).entrada(entradas(b)["TRF OBRAS INVENTADAS DEL NORTE"]["id"], "cliente")
    a = emitir(b, "2026-10-01", 100)
    extracto(b, ("05/10/2026", "TRF OBRAS INVENTADAS DEL NORTE", "60,00"), nombre="otro.csv")
    m = [x for x in Banco(b).ver()["movimientos"] if x["fecha"] == "2026-10-05"][0]
    assert m["estado"] == "cobro" and m["opciones"] == [[a]]


# --- lo que marca una persona ---


def test_apuntar_un_cobro_en_efectivo_y_quitarlo(b):
    a = emitir(b, "2026-10-01", 100)
    cobros.apuntar(b, a, "05/10/2026", "50", "efectivo", HOY)
    assert como(b)[a] == ("parte", 71.0)
    cobros.apuntar(b, a, "2026-10-06", None, "", HOY)  # sin importe, lo que queda
    x, = cobros.ver(b, HOY)
    assert x["estado"] == "cobrada" and [(c["importe"], c["medio"], c["de"]) for c in x["cobros"]] == [(50.0, "efectivo", "mano"), (71.0, "", "mano")]
    with pytest.raises(NoSePuede, match="ya está cobrada"):
        cobros.apuntar(b, a, "2026-10-06", "1", "", HOY)
    cobros.quitar(b, x["cobros"][0]["n"])
    assert como(b)[a] == ("parte", 50.0)
    with pytest.raises(NoSePuede, match="ya no está"):
        cobros.quitar(b, x["cobros"][0]["n"])


@pytest.mark.parametrize("fecha, importe, medio, dice", [("2026-11-03", "10", "", "no puede ser un día que no ha llegado"), ("31/02/2026", "10", "", "Escribe el día"),
                                                         ("2026-10-05", "500", "", "hasta 121,00 €"), ("2026-10-05", "-5", "", "hasta 121,00 €"),
                                                         ("2026-10-05", "diez", "", "hasta 121,00 €"), ("2026-10-05", "10", "bitcoin", "forma de cobro")])
def test_un_cobro_mal_escrito_no_se_apunta(b, fecha, importe, medio, dice):
    a = emitir(b, "2026-10-01", 100)
    with pytest.raises(NoSePuede, match=re.escape(dice)):
        cobros.apuntar(b, a, fecha, importe, medio, HOY)
    assert como(b)[a] == ("pendiente", 121.0)


def test_lo_marcado_a_mano_que_luego_llega_al_banco_cuenta_una_vez(b):
    """«Transferencia» marcada el día 5 y el extracto con esa entrada el 6: es el mismo dinero. Lo de efectivo no puede ser."""
    a, c = emitir(b, "2026-10-01", 100), emitir(b, "2026-10-01", 300)
    cobros.apuntar(b, a, "2026-10-05", None, "transferencia", HOY)
    cobros.apuntar(b, c, "2026-10-05", None, "efectivo", HOY)
    extracto(b, ("06/10/2026", "TRF OBRAS INVENTADAS DEL NORTE", "121,00"))
    x = {x["id"]: x for x in cobros.ver(b, HOY)}
    assert [(p["de"], p["fecha"]) for p in x[a]["cobros"]] == [("banco", "2026-10-06")] and x[a]["estado"] == "cobrada"
    assert [(p["de"], p["fecha"]) for p in x[c]["cobros"]] == [("mano", "2026-10-05")]
    assert Banco(b).ver()["emitidas"][a]["falta"] == 0 and Banco(b).ver()["emitidas"][c]["falta"] == 0
    extracto(b, ("07/10/2026", "TRF OBRAS INVENTADAS DEL NORTE", "363,00"), nombre="otro.csv")  # la de efectivo no es: se pregunta
    assert [m["estado"] for m in Banco(b).ver()["movimientos"] if m["importe"] == 363] == ["cobro"]


def test_cobrar_una_factura_de_otro_trimestre_no_pide_apuntarla_otra_vez(b):
    """Emitida (y rebajada) en septiembre y cobrada en octubre: el banco la casaba con su factura y, a la vez, el 4T decía en rojo «Si falta algún ingreso, apúntalo»."""
    from facturas.cuentas import preparar

    a = emitir(b, "2026-09-21", 802.27)
    Emision(b).rectificar(a, [{"concepto": "Rebaja", "precio": -190, "tipo": 21}], hoy=date(2026, 9, 22))
    h = b.hoja(2026)
    linea = {"hasta": "", "nif": "", "nombre": "", "tipo": "10", "cuota": "", "retencion": ""}
    h["ingresos"] = {"4": [linea | {"fecha": "2026-12-31", "numero": "Z4", "base": "1000"}]}
    b.guardar_hoja(2026, h)
    extracto(b, ("02/10/2026", "ABONO TPV", "500,00"), ("20/10/2026", f"TRF OBRAS INVENTADAS DEL NORTE {a}", "740,85"), ("23/12/2026", "ABONO TPV", "600,00"), ("31/12/2026", "COMPRA", "-5,00"))
    assert entradas(b)[f"TRF OBRAS INVENTADAS DEL NORTE {a}"]["cobra"] == {a: 740.85}
    faltan = lambda: [x for g, x in preparar(b, 2026, 4)["avisos"] if g == "antes" and "Al banco han entrado" in x]  # noqa: E731
    assert faltan() == []
    # y si de verdad falta, se dice, aunque lo último que haya entrado sea del 23: el extracto llega a fin de mes
    h = b.hoja(2026)
    h["ingresos"]["4"][0]["base"] = "900"
    b.guardar_hoja(2026, h)
    assert "han entrado 1.100,00 €" in faltan()[0] and "suman 990,00 €" in faltan()[0]


def test_la_devolucion_de_una_rectificada_ya_cobrada(b):
    a = emitir(b, "2026-10-01", 100)
    cobros.apuntar(b, a, "2026-10-05", None, "", HOY)
    Emision(b).rectificar(a, [{"concepto": "Devuelto", "precio": -20, "tipo": 21}], hoy=HOY)
    assert como(b)[a] == ("devolver", -24.2)
    cobros.apuntar(b, a, "2026-11-01", "-24,20", "efectivo", HOY)
    assert como(b)[a] == ("cobrada", 0.0)


def test_dar_por_cobradas_las_viejas(b):
    viejas, nueva = [emitir(b, "2026-07-01", 100), emitir(b, "2026-08-01", 100)], emitir(b, "2026-10-01", 100)
    assert cobros.cobradas_hasta(b, "31/08/2026") == 2
    assert [como(b)[n][0] for n in (*viejas, nueva)] == ["cobrada", "cobrada", "pendiente"]
    assert [x["cobros"][0]["fecha"] for x in cobros.ver(b, HOY) if x["id"] in viejas] == ["2026-08-01", "2026-07-01"]


def test_en_criterio_de_caja_no_se_dan_por_cobradas_de_golpe(b):
    """El día del cobro decide en qué trimestre va su IVA: el de la factura no vale por defecto."""
    b.guardar_hoja(2026, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {"epigrafe": "691.2", "criterio_caja": "si"}})
    a = emitir(b, "2026-07-01", 100)
    assert cobros.cobradas_hasta(b, "2026-12-31") == 0 and como(b)[a] == ("pendiente", 121.0)
    assert [x["caja"] for x in cobros.ver(b, HOY)] == [True]
    cobros.apuntar(b, a, "2026-10-05", None, "efectivo", HOY)  # una a una, con su día, sí
    assert como(b)[a] == ("cobrada", 0.0)


# --- plazo, cuenta y lo que sale en la factura ---


def test_vence_a_los_dias_dichos_y_solo_entonces_se_avisa(b):
    from facturas.para_decidir import ver as decidir
    from facturas.pasos import ver as pasos
    from facturas.resumen import ver as inicio

    def dicho():
        return [x["dicho"] for x in inicio(b, HOY)["pendiente"] if "vencida" in x["texto"]]

    a = emitir(b, "2026-09-01", 100)
    assert dicho() == [] and cobros.vencidas(b, HOY) == []  # sin plazo no se sabe si se cobró en el momento: no se avisa
    Emision(b).ajustes = {"plazo": "30"}
    c = emitir(b, "2026-10-20", 200)
    assert Emision(b).factura(c)["vence"] == "2026-11-19" and "vence" not in Emision(b).factura(a)
    assert [(x["id"], x["vence"], x["dias"]) for x in cobros.vencidas(b, HOY)] == [(a, "2026-10-01", 32)]
    assert dicho() == ["1 factura emitida vencida sin cobrar (121,00 €)"]
    # es para saberlo: ni es un paso más ni algo que decidir antes de presentar
    x, = [x for x in decidir(b, HOY)["cosas"] if "vencida" in x["titulo"]]
    assert (x["gravedad"], x["enlace"]) == ("ojo", "/emitir#cobros")
    p = pasos(b, HOY)
    assert not [x for x in p["pasos"] if "vencida" in x["titulo"]]
    assert "Te deben 121,00 € de una factura que ya tenía que estar pagada: mírala en «Hacer una factura»." in p["para_saber"]
    # y lo que falta por enviar a la AEAT, una vez (salía como aviso del trimestre y como cosa pendiente)
    assert len([x for x in decidir(b, HOY)["cosas"] if "sin enviar a la AEAT" in x["titulo"]]) == 1
    cobros.apuntar(b, a, "2026-10-05", None, "", HOY)
    assert dicho() == []


@pytest.mark.parametrize("ajustes, dice", [({"iban": "ES00 1234"}, "IBAN"), ({"plazo": "un mes"}, "de 0 a 365"), ({"plazo": "400"}, "de 0 a 365"), ({"plazo": "-3"}, "de 0 a 365")])
def test_el_plazo_y_la_cuenta_se_comprueban(b, ajustes, dice):
    e = Emision(b)
    with pytest.raises(NoSePuede, match=dice):
        e.ajustes = ajustes
    assert (e.ajustes["plazo"], e.ajustes["iban"]) == ("", "")
    e.ajustes = {"plazo": 15, "iban": "es91 2100 0418 4502 0005 1332"}
    assert (e.ajustes["plazo"], e.ajustes["iban"]) == (15, IBAN)
    e.ajustes = {"plazo": "", "iban": ""}
    assert (e.ajustes["plazo"], e.ajustes["iban"]) == ("", "")


def _texto(pdf, tmp_path):
    (tmp_path / "x.pdf").write_bytes(pdf)
    return " ".join(subprocess.run(["pdftotext", "-layout", tmp_path / "x.pdf", "-"], capture_output=True, text=True).stdout.split())


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="hace falta pdftotext")
def test_la_factura_dice_cuando_vence_y_donde_se_paga(b, tmp_path):
    e = Emision(b)
    sin = e.factura(emitir(b, "2026-10-01", 100))
    assert not {"vence", "iban"} & sin.keys() and "Vencimiento" not in _texto(documento(sin, e.emisor(), e.ajustes), tmp_path)
    e.ajustes = {"plazo": "30", "iban": IBAN}
    f = e.factura(emitir(b, "2026-10-02", 100))
    dice = _texto(documento(f, e.emisor(), e.ajustes), tmp_path)
    assert "Vencimiento: 01/11/2026" in dice and "Se paga por transferencia a la cuenta ES91 2100 0418 4502 0005 1332" in dice
    e.ajustes = {"plazo": "", "iban": ""}  # lo que se le dio al cliente no cambia al cambiar los ajustes
    assert (e.factura(f["numserie"])["vence"], e.factura(f["numserie"])["iban"]) == ("2026-11-01", IBAN)
    # un tique se cobra en el momento, una rectificativa no se paga y los honorarios se cobran con su remesa
    e.ajustes = {"plazo": "30", "iban": IBAN}
    assert not {"vence", "iban"} & e.emitir({"tipo": "F2", "lineas": [{"concepto": "Café", "precio": 1, "tipo": 10}]}, HOY).keys()
    assert not {"vence", "iban"} & e.rectificar(f["numserie"], [{"concepto": "Rebaja", "precio": -10, "tipo": 21}], hoy=HOY).keys()
    h = e.emitir({"tipo": "F1", "cliente": OBRAS, "lineas": [{"concepto": "Cuota", "precio": 60, "tipo": 21}]}, HOY, origen={"honorarios": "x", "periodo": "2026-10"})
    assert "vence" in h and "iban" not in h
    # una página con muchas líneas: lo de abajo no se pisa con el pie, pasa de página
    larga = e.emitir({"tipo": "F1", "cliente": OBRAS, "lineas": [{"concepto": f"Trabajo {i}", "precio": 1, "tipo": 21} for i in range(27)]}, HOY)
    assert "Vencimiento: 02/12/2026" in _texto(documento(larga, e.emisor(), e.ajustes), tmp_path)


@pytest.mark.skipif(not shutil.which("xmllint"), reason="hace falta xmllint")
def test_en_facturae_y_en_ubl_van_el_vencimiento_y_la_cuenta(b, tmp_path):
    from facturas import facturae
    from test_facturae import RAIZ

    e = Emision(b)
    e.ajustes = {"plazo": "30", "iban": IBAN}
    f = e.factura(emitir(b, "2026-10-07", 100, retencion=15))
    doc = facturae.escrito(facturae.factura(f, e.emisor(), e.ajustes["direccion"]))
    dice = re.search(r"<PaymentDetails>.*</PaymentDetails>", doc.decode(), re.S)[0]
    assert re.findall(r">([^<>\s]+)<", dice) == ["2026-11-06", "106.00", "04", IBAN]
    u = e.ubl(f["numserie"])
    assert b"<cbc:DueDate>2026-11-06</cbc:DueDate>" in u and f'schemeID="IBAN">{IBAN}<'.encode() in u and b"PaymentTerms" not in u
    esquema = RAIZ / "docs/spfe/ubl-2.5/maindoc/UBL-Invoice-2.5.xsd"
    (tmp_path / "f.xml").write_bytes(u)
    r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", esquema, tmp_path / "f.xml"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_el_recordatorio_dice_lo_que_falta_y_no_se_envia(b):
    a = emitir(b, "2026-09-01", 100)
    assert "No nos consta el pago de la factura F2026-00001, del 01/09/2026, de 121,00 €. ¿Puedes" in cobros.recordatorio(b, a, HOY)
    Emision(b).ajustes = {"plazo": "30", "iban": IBAN}
    cobros.apuntar(b, a, "2026-10-05", "21", "", HOY)
    t = cobros.recordatorio(b, a, HOY)
    assert "quedan por pagar 100,00 € de 121,00 €, que venció el 01/10/2026" in t and "ES91 2100 0418 4502 0005 1332" in t and t.endswith("Gracias.\nTaller Inventado")
    cobros.apuntar(b, a, "2026-10-06", None, "", HOY)
    with pytest.raises(NoSePuede, match="no queda nada"):
        cobros.recordatorio(b, a, HOY)


# --- dónde más se ve ---


def test_en_la_contabilidad_cada_cobro_va_a_su_cliente(b):
    from facturas.partidas import llevar

    _, c, d = emitir(b, "2026-10-01", 100), emitir(b, "2026-10-02", 200, COLEGIO), emitir(b, "2026-10-03", 50, COLEGIO)
    extracto(b, ("05/10/2026", "TRF OBRAS INVENTADAS DEL NORTE", "121,00"), ("06/10/2026", "TRF COLEGIO IMAGINARIO", "250,00"))
    Banco(b).cobrar(entradas(b)["TRF COLEGIO IMAGINARIO"]["id"], [c], con_diferencia=True)  # ocho euros de más
    cobros.apuntar(b, d, "2026-10-07", "20", "efectivo", HOY)
    r = llevar(b, 2026)
    saldo = {}
    for x in [x for a_ in r["asientos"] if a_["orden"] < 10 for x in a_["apuntes"]]:  # sin el de cierre
        saldo[(x["cuenta"], x["tercero"])] = round(saldo.get((x["cuenta"], x["tercero"]), 0) + x["debe"] - x["haber"], 2)
    clientes = {t: n for (cuenta, t), n in saldo.items() if cuenta == "430"}
    assert clientes == {"B00000018 Obras Inventadas del Norte SL": 0, "A00000018 Colegio Imaginario SA": 32.5}  # 302,50 − 250 − 20
    assert saldo[("570", "")] == 20 and saldo[("572", "")] == 371


def test_en_criterio_de_caja_se_propone_lo_cobrado_y_manda_lo_escrito(b):
    from facturas.cuentas import guardar
    from facturas.cuentas import ver as trimestre

    datos = {"epigrafe": "691.2", "criterio_caja": "si"}
    b.guardar_hoja(2026, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "datos": datos})
    a, c = emitir(b, "2026-09-20", 100), emitir(b, "2026-09-21", 200, COLEGIO)
    extracto(b, ("05/10/2026", "TRF OBRAS INVENTADAS DEL NORTE", "121,00"))
    filas = {x["clave"]: x for x in trimestre(b, 2026, 3)["caja"]}
    assert filas[f"emitida:{a}"]["cobrado"] == "05/10/2026: 121,00 transferencia" and not filas[f"emitida:{c}"].get("cobrado")
    guardar(b, 2026, 3, 1, {"ingresos": [], "otros": [], "tratos": {}, "datos": datos, "caja": {f"emitida:{a}": filas[f"emitida:{a}"]["cobrado"], f"emitida:{c}": ""}})
    v = trimestre(b, 2026, 3)
    assert {x["clave"]: x["valor"] for x in v["caja"]}[f"emitida:{a}"] == "05/10/2026: 121,00 transferencia"
    x = {x["id"]: x for x in cobros.ver(b, HOY)}[a]
    assert x["estado"] == "cobrada" and [p["de"] for p in x["cobros"]] == ["trimestre"]
    with pytest.raises(NoSePuede, match="Cobros y pagos"):
        cobros.apuntar(b, a, "2026-10-06", None, "", HOY)
    # de un trimestre ya presentado no se propone: se declaró como cobrada el día de la factura
    b.cierres = {2026: {3: {"facturas": [], "303": {}, "130": {}}}}
    extracto(b, ("06/10/2026", "TRF COLEGIO IMAGINARIO", "242,00"), nombre="otro.csv")
    assert not [x for x in trimestre(b, 2026, 4)["caja"] if x.get("cobrado")]


def test_la_tesoreria_dice_lo_que_deben_sin_sumarlo(b):
    from facturas.tesoreria import prevision

    emitir(b, "2026-09-01", 100)
    antes = prevision(b, HOY, a_mano={"saldo": "1000", "fecha": "2026-11-01"})
    assert antes["por_cobrar"]["n"] == 0  # sin plazo no se sabe si se cobró en el momento
    Emision(b).ajustes = {"plazo": "30"}
    emitir(b, "2026-10-20", 200)
    p = prevision(b, HOY, a_mano={"saldo": "1000", "fecha": "2026-11-01"})
    assert p["por_cobrar"] == {"n": 2, "importe": 363.0, "vencido": 121.0}
    assert [m["entradas"] for m in p["meses"]] == [0] * len(p["meses"])


def test_al_juntar_carpetas_van_los_cobros_de_la_que_emite(b, tmp_path):
    from facturas.juntar import juntar

    a, c = emitir(b, "2026-10-01", 100), emitir(b, "2026-10-02", 200)
    cobros.apuntar(b, a, "2026-10-05", None, "efectivo", HOY)
    extracto(b, ("06/10/2026", "TRF DE UN DESCONOCIDO", "242,00"))
    Banco(b).cobrar(entradas(b)["TRF DE UN DESCONOCIDO"]["id"], [c])
    otra = tmp_path / "otra"
    otra.mkdir()
    Bandeja(otra).negocio = b.negocio
    juntar(tmp_path / "nueva", [b.carpeta, otra])
    assert como(Bandeja(tmp_path / "nueva")) == {a: ("cobrada", 0.0), c: ("cobrada", 0.0)}


def test_con_muchas_facturas_no_se_para():
    """Cada entrada se comparaba con cada factura (y con trescientas de cada, el inicio tardaba más de un minuto): ahora, con índices."""
    from time import perf_counter

    from facturas.banco import emparejar

    def f(i, **mas):
        return {"id": f"F2026-{i:05d}", "fecha": f"2026-{i % 12 + 1:02d}-10", "nif": f"B{i % 300:08d}", "nombre": f"Obras {i % 300} Inventadas SL", "total": 100 + i / 100,
                "falta": 100 + i / 100, "marcas": [], **mas}
    emitidas = [f(i) for i in range(1, 2001)]
    entradas = [{"id": i, "fecha": f"2026-{i % 12 + 1:02d}-20", "texto": t.format(i), "importe": 100 + i / 100, "decision": None}
                for i in range(1, 2001) for t in [("TRANSF FACTURA {}", "ABONO REF {}", "TRF 2026 {}")[i % 3]]]
    antes = perf_counter()
    sale, _ = emparejar(entradas, [], (), emitidas)
    assert perf_counter() - antes < 5  # décimas de segundo
    assert sum("cobra" in x for x in sale.values()) == 1333 and sum(bool(x.get("opciones")) for x in sale.values()) == 667


def test_el_inicio_hace_cada_cuenta_una_vez(b, monkeypatch):
    """Las del 4.º trimestre se hacían para el 303, el 390, el 190 y el 347; y el banco se emparejaba tres veces en cada una."""
    from facturas import banco, cuentas
    from facturas.para_decidir import ver as decidir
    from facturas.resumen import ver as inicio

    emitir(b, "2026-10-01", 100)
    extracto(b, ("05/10/2026", "TRF OBRAS INVENTADAS DEL NORTE", "121,00"))
    hechas = []
    for donde, que in ((cuentas, "preparar"), (banco, "emparejar")):
        monkeypatch.setattr(donde, que, lambda *a, _f=getattr(donde, que), _que=que, **k: hechas.append((_que, a[1:3] if _que == "preparar" else "")) or _f(*a, **k))
    for mirar in (inicio, decidir):
        hechas.clear()
        mirar(b, date(2026, 12, 22))
        assert ("preparar", (2026, 4)) in hechas and len(hechas) == len(set(hechas)), hechas
    # y solo mientras dura: lo que se guarda después se ve la siguiente vez
    assert b.visto() is None and not [x for x in inicio(b, date(2026, 12, 22))["pendiente"] if "banco" in x["texto"]]
    extracto(b, ("06/10/2026", "COMPRA RARA", "-30,00"), nombre="otro.csv")
    assert [x["n"] for x in inicio(b, date(2026, 12, 22))["pendiente"] if "banco" in x["texto"]] == [1]


def test_el_agente_ve_lo_que_deben_y_propone_que_cobra_una_entrada(b, tmp_path):
    from facturas.despacho import Despacho
    from facturas.mcp import Servidor
    from facturas.propuestas import NoSePuede as Invalida, Propuestas

    d = Despacho(tmp_path / "despacho" / "despacho.json")
    d.alta("taller", b.carpeta)
    s = Servidor(d)
    s.atender({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})

    def llamar(nombre, **a):
        r = s.atender({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": nombre, "arguments": {"cliente": "taller", **a}}})["result"]
        return r["content"][0]["text"] if r["isError"] else json.loads(r["content"][0]["text"])

    assert llamar("cobros_pendientes") == {"total": 0, "por_cobrar": 0, "vencidas": 0, "facturas": []}
    primera, segunda = emitir(b, "2026-10-01", 1000), emitir(b, "2026-10-05", 500)
    deben = llamar("cobros_pendientes")
    assert [(f["numero"], f["falta"], f["vence"]) for f in deben["facturas"]] == [(primera, 1210.0, None), (segunda, 605.0, None)] and deben["por_cobrar"] == 1815.0
    extracto(b, ("20/10/2026", "TRANSFERENCIA DE OBRAS INVENTADAS DEL NORTE", "1815,00"), ("21/10/2026", "TRANSFERENCIA DE OBRAS INVENTADAS DEL NORTE", "700,00"))
    juntas, suelta = sorted(llamar("banco_pendiente")["movimientos"], key=lambda m: m["fecha"])
    assert [o["numero"] for o in juntas["opciones"][0]] == [primera, segunda] and juntas["opciones"][0][0]["falta_por_cobrar"] == 1210.0

    p = Propuestas(b)
    assert "por su número" in llamar("proponer_banco", movimiento_id=juntas["id"], accion="entrada", clase="cliente", facturas=["F2026-00099"], motivo="x")
    assert "Solo la entrada de un cliente" in llamar("proponer_banco", movimiento_id=juntas["id"], accion="entrada", clase="venta", facturas=[primera], motivo="x")
    sin_decir = llamar("proponer_banco", movimiento_id=juntas["id"], accion="entrada", clase="cliente", motivo="Es de Obras")
    assert "seguirán por cobrar" in sin_decir["avisos"][0]
    bien = llamar("proponer_banco", movimiento_id=juntas["id"], accion="entrada", clase="cliente", facturas=[segunda, primera], motivo="Suman lo mismo")
    a_medias = llamar("proponer_banco", movimiento_id=suelta["id"], accion="entrada", clase="cliente", facturas=[primera], motivo="A cuenta")
    assert not bien["avisos"] and "no suman" in a_medias["avisos"][0] and como(b)[primera][0] == "pendiente"
    assert p.aceptar(bien["id"]) == {"hecho": True} and como(b) == {primera: ("cobrada", 0.0), segunda: ("cobrada", 0.0)}
    with pytest.raises(Invalida, match="ha cambiado"):  # la factura que cobraba ya no tiene nada por cobrar
        p.aceptar(a_medias["id"], con_avisos=True)


def test_una_propuesta_no_deshace_el_cobro_que_ya_se_sabia(b):
    """«Es de un cliente», aceptado sobre una entrada que el programa ya había casado con su factura, la dejaba otra vez sin cobrar."""
    from facturas.propuestas import NoSePuede as Invalida, Propuestas

    n = emitir(b, "2026-10-01", 1000)
    extracto(b, ("20/10/2026", "TRANSFERENCIA DE OBRAS INVENTADAS DEL NORTE", "1210,00"))
    (m,) = Banco(b).ver()["movimientos"]
    p = Propuestas(b)
    with pytest.raises(Invalida, match=f"ya sabe qué es: el cobro de la {n}"):
        p.proponer("banco_entrada", m["id"], {"clase": "cliente"}, "Es de Obras", "agente")
    otra = emitir(b, "2026-10-02", 1000)
    i = p.proponer("banco_entrada", m["id"], {"clase": "cliente", "facturas": [otra]}, "Pagan la segunda", "agente")["id"]
    assert p.aceptar(i) == {"hecho": True} and como(b) == {n: ("pendiente", 1210.0), otra: ("cobrada", 0.0)}


def test_en_un_terminal(b, capsys, monkeypatch):
    from facturas.__main__ import main

    def orden(*args):
        monkeypatch.setattr("sys.argv", ["facturas", "emitidas", str(b.carpeta), *args])
        main()
        return capsys.readouterr().out

    assert "No queda ninguna" in orden("cobros")
    a, _ = emitir(b, "2026-09-01", 100), emitir(b, "2026-09-02", 200)
    dice = orden("cobros")
    assert "Obras Inventadas" in dice and "sin vencimiento" in dice and "Por cobrar: 363,00 €; vencido: 0,00 €." in dice
    dice = orden("cobrada", a, "--fecha", "2026-09-05", "--importe", "21", "--medio", "efectivo")
    assert f"Apuntado el cobro de la {a}." in dice and "Por cobrar: 342,00 €" in dice and como(b)[a] == ("parte", 100.0)
    with pytest.raises(SystemExit, match="de hasta 100,00 €"):
        orden("cobrada", a, "--fecha", "2026-09-05", "--importe", "500")


# --- en la pantalla ---


def test_en_la_pantalla(b, pantalla):
    a, c = emitir(b, "2026-10-01", 100), emitir(b, "2026-10-02", 200, COLEGIO)
    extracto(b, ("05/10/2026", "ABONO DE ALGUIEN", "121,00"), ("06/10/2026", "TRF COLEGIO IMAGINARIO", "42,00"))
    codigo, r = pantalla.pedir("GET", "/api/emitir")
    assert codigo == 200 and r["cobros"][a]["falta"] == 121 and ["efectivo", "Efectivo"] in r["medios"]
    m = {x["texto"]: x for x in pantalla.pedir("GET", "/api/banco")[1]["movimientos"]}
    x, = [x for x in pantalla.pedir("GET", "/api/decidir")[1]["cosas"] if x["objetivo"] == m["ABONO DE ALGUIEN"]["id"]]
    assert x["propone"]["texto"] == f"Cobra la factura {a} de Obras Inventadas del Norte SL (121,00 € sin cobrar)." and x["acciones"][0]["accion"] == "cobrar"
    assert pantalla.pedir("POST", "/api/banco/cobrar", {"id": m["ABONO DE ALGUIEN"]["id"], "facturas": [a]})[1]["emitidas"][a]["falta"] == 0
    assert pantalla.pedir("POST", "/api/banco/cobrar", {"id": m["TRF COLEGIO IMAGINARIO"]["id"], "facturas": [c]}) == (409, {"error": "no suman"})
    assert pantalla.pedir("POST", "/api/banco/cobrar", {"id": m["TRF COLEGIO IMAGINARIO"]["id"], "facturas": ["F2026-00099"]})[0] == 400
    r = pantalla.pedir("POST", "/api/banco/cobrar", {"id": m["TRF COLEGIO IMAGINARIO"]["id"], "facturas": [c], "con_diferencia": True})[1]
    assert r["emitidas"][c]["falta"] == 200
    codigo, r = pantalla.pedir("POST", "/api/emitir/cobrada", {"numserie": c, "fecha": "2026-10-07", "importe": "100", "medio": "efectivo"})
    assert codigo == 200 and r["cobros"][c]["falta"] == 100
    n = next(x["n"] for x in r["cobros"][c]["cobros"] if x["de"] == "mano")
    assert pantalla.pedir("POST", "/api/emitir/cobro-quitar", {"n": n})[1]["cobros"][c]["falta"] == 200
    assert pantalla.pedir("POST", "/api/emitir/cobrada", {"numserie": a, "fecha": "2026-10-07"}) == (409, {"error": "Esa factura ya está cobrada entera."})
    assert "quedan por pagar 200,00 €" in pantalla.pedir("POST", "/api/emitir/recordatorio", {"numserie": c})[1]["texto"]
    from facturas import copias

    antes = len(copias.lista(b))
    assert pantalla.pedir("POST", "/api/emitir/cobradas-hasta", {"fecha": ""})[0] == 409 and len(copias.lista(b)) == antes
    codigo, r = pantalla.pedir("POST", "/api/emitir/cobradas-hasta", {"fecha": "2026-10-31"})
    assert codigo == 200 and r["hechas"] == 1 and r["cobros"][c]["estado"] == "cobrada" and len(copias.lista(b)) == antes + 1
    codigo, r = pantalla.pedir("POST", "/api/emitir/ajustes", {"ajustes": {"direccion": "Calle Inventada, 1, 28001 Madrid", "plazo": "60", "iban": "ES91 2100 0418 4502 0005 1332"}})
    assert codigo == 200 and (r["ajustes"]["plazo"], r["ajustes"]["iban"]) == (60, IBAN)
    codigo, r = pantalla.pedir("POST", "/api/emitir/ajustes", {"ajustes": {"direccion": "Otra", "iban": "ES91 2100 0418 4502 0005 1333"}})
    assert codigo == 409 and "IBAN" in r["error"] and Emision(b).ajustes["direccion"] != "Otra"
