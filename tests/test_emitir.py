import shutil
import sqlite3
import subprocess
from datetime import date
from pathlib import Path

import pytest

from facturas import verifactu as vf
from facturas.bandeja import Bandeja
from facturas.emitir import Emision, NoSePuede

ESQUEMAS = Path(__file__).parent.parent / "docs/verifactu"
HOY = date(2026, 12, 17)
CLIENTE = {"nombre": "Empresa Inventada SL", "nif": "B00000018", "direccion": "Calle Ficticia, 2, 00000 Ninguna"}


@pytest.fixture
def e(tmp_path):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    x = Emision(b)
    x.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    return x


def test_huella_con_los_ejemplos_de_la_aeat():
    a = vf.huella_alta("89890001K", "12345678/G33", "01-01-2024", "F1", "12.35", "123.45", "", "2024-01-01T19:20:30+01:00")
    assert a == "3C464DAF61ACB827C65FDA19F352A4E3BDC2C640E9E9FC4CC058073F38F12F60"
    b = vf.huella_alta("89890001K", "12345679/G34", "01-01-2024", "F1", "12.35", "123.45", a, "2024-01-01T19:20:35+01:00")
    assert b == "F7B94CFD8924EDFF273501B01EE5153E4CE8F259766F88CF6ACB8935802A2B97"
    assert vf.huella_anulacion("89890001K", "12345679/G34", "01-01-2024", b, "2024-01-01T19:20:40+01:00") == \
        "177547C0D57AC74748561D054A9CEC14B4C4EA23D1BEFD6F2E69E3A388F90C68"


def test_qr_con_el_ejemplo_de_la_aeat():
    assert vf.url_qr("89890001K", "12345678&G33", "2024-01-01", 241.4) == \
        "https://prewww2.aeat.es/wlpl/TIKE-CONT/ValidarQR?nif=89890001K&numserie=12345678%26G33&fecha=01-01-2024&importe=241.40"


def test_antes_de_emitir_hacen_falta_datos(tmp_path):
    b = Bandeja(tmp_path)
    with pytest.raises(NoSePuede, match="dirección"):
        Emision(b).emitir({"tipo": "F2", "lineas": [{"concepto": "Café", "precio": 1, "tipo": 10}]}, HOY)


def test_emitir_numerar_y_encadenar(e):
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Comida de empresa", "cantidad": "10", "precio": "18,50", "tipo": 10},
                                                                {"concepto": "Vino", "cantidad": 2, "precio": 12, "tipo": 21}]}, HOY)
    assert (f["numserie"], f["cuota"], f["total"]) == ("F2026-00001", 23.54, 232.54)
    assert f["desglose"] == [{"tipo": 10, "base": 185, "cuota": 18.5}, {"tipo": 21, "base": 24, "cuota": 5.04}]
    t = e.emitir({"tipo": "F2", "lineas": [{"concepto": "Menú", "precio": "12", "tipo": "10"}]}, HOY)
    assert t["numserie"] == "T2026-00001" and t["destinatario"] is None
    assert e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 21}]}, HOY)["numserie"] == "F2026-00002"
    r = e.rectificar("F2026-00001", [{"concepto": "Devuelto un vino", "precio": -12, "tipo": 21}], hoy=HOY)
    assert (r["numserie"], r["tipo"], r["total"], r["rectificadas"]) == ("R2026-00001", "R1", -14.52, [{"numserie": "F2026-00001", "fecha": "2026-12-17"}])
    assert e.rectificar("T2026-00001", [{"concepto": "Cosa", "precio": -2, "tipo": 10}], hoy=HOY)["tipo"] == "R5"
    e.anular("F2026-00002")
    with pytest.raises(NoSePuede, match="ya está anulada"):
        e.anular("F2026-00002")
    assert e.comprobar_cadena() == []
    assert [x["numserie"] for x in e.todas() if x["anulada"]] == ["F2026-00002"]
    # al trimestre van las no anuladas, una línea por tipo de IVA
    ing = e.ingresos(2026)
    assert sorted((x["numero"], x["tipo"], x["base"]) for x in ing) == [("F2026-00001", 10, 185), ("F2026-00001", 21, 24), ("R2026-00001", 21, -12),
                                                                         ("RT2026-00001", 10, -2), ("T2026-00001", 10, 12)]


@pytest.mark.parametrize("datos, motivo", [
    ({"tipo": "F1", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "NIF"),
    ({"tipo": "F1", "cliente": {**CLIENTE, "pais": "Francia"}, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "dos letras"),
    ({"tipo": "F1", "cliente": {**CLIENTE, "pais": "ZZ"}, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "dos letras"),  # el envío entero se rechazaría
    ({"tipo": "F1", "cliente": {**CLIENTE, "pais": "UK"}, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "es GB"),
    ({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 0, "causa": "E5"}]}, "otro país de la UE"),  # 1289 de la AEAT
    ({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 0, "causa": "E5"}]}, "otro país de la UE"),
    ({"tipo": "F2", "fecha_operacion": "2000-01-01", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "20 años"),
    ({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 100_000_000, "tipo": 0, "causa": "E1"}]}, "100 millones"),
    ({"tipo": "F1", "cliente": {**CLIENTE, "direccion": ""}, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "domicilio"), ({"tipo": "F2", "lineas": []}, "ninguna línea"),
    ({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 7}]}, "0, 4, 10 o 21"), ({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": "mucho", "tipo": 10}]}, "no es un número"),
    ({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 500, "tipo": 10}]}, "simplificada"), ({"tipo": "F2", "fecha_operacion": "2027-01-01", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "futura"),
    ({"tipo": "F2", "fecha": "2026-12-01", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "fecha de hoy"), ({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 0}]}, "por qué"),
    ({"tipo": "R1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, "qué factura")])
def test_lo_que_no_se_emite(e, datos, motivo):
    with pytest.raises(NoSePuede, match=motivo):
        e.emitir(datos, HOY)


def test_no_se_puede_ir_hacia_atras(e):
    """Con el reloj del ordenador cambiado hacia atrás, por ejemplo."""
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, date(2026, 12, 10))
    with pytest.raises(NoSePuede, match="anterior"):
        e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, date(2026, 12, 1))


def test_fecha_de_la_operacion(e):
    """Se expide hoy; si la operación fue otro día, va aparte (FechaOperacion) y cuenta en el trimestre de la operación."""
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "fecha_operacion": "2026-09-30", "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 21}]}, HOY)
    assert (f["fecha"], f["fecha_operacion"]) == ("2026-12-17", "2026-09-30")
    xml = e.pendientes()[-1]["xml"]
    assert "<sf:FechaExpedicionFactura>17-12-2026<" in xml and "<sf:FechaOperacion>30-09-2026</sf:FechaOperacion>" in xml
    assert [x["t"] for x in e.ingresos(2026)] == [3]
    g = e.emitir({"tipo": "F2", "fecha_operacion": "2026-12-17", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    assert "fecha_operacion" not in g and "FechaOperacion" not in e.pendientes()[-1]["xml"]  # la misma: no se repite


def test_al_cero_por_ciento_dice_por_que(e):
    francia = {"nombre": "Société Inventée", "nif": "FR11123456782", "pais": "FR", "direccion": "Rue Fausse 1, Paris"}
    f = e.emitir({"tipo": "F1", "cliente": francia, "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 0, "causa": "e5"}]}, HOY)
    assert f["desglose"] == [{"tipo": 0, "base": 100, "cuota": 0, "causa": "E5"}]
    assert "<sf:OperacionExenta>E5</sf:OperacionExenta>" in e.pendientes()[-1]["xml"]
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 20, "tipo": 0, "causa": "N2"}, {"concepto": "Cosa", "precio": 10, "tipo": 21},
                                                                {"concepto": "Cosa", "precio": 5, "tipo": 0, "causa": "E3"}]}, HOY)
    xml = e.pendientes()[-1]["xml"]
    assert "<sf:CalificacionOperacion>N2</sf:CalificacionOperacion>" in xml
    # E3 (servicios ligados a la exportación) va con la clave 02, como la E2: con la 01 la AEAT la rechaza
    assert "<sf:ClaveRegimen>02</sf:ClaveRegimen><sf:OperacionExenta>E3</sf:OperacionExenta>" in xml.replace("\n", "")
    from facturas.trimestre import calcular

    iva = calcular(HOY.year, (HOY.month - 1) // 3 + 1, e.ingresos(HOY.year), [])[-1][0]
    assert (iva["59"], iva["120"], iva["07"]) == (100, 20, 10)  # la E3 va a otra casilla  # el servicio no sujeto a un cliente español no es intracomunitario
    with pytest.raises(NoSePuede, match="por qué"):
        e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 0, "causa": "E9"}]}, HOY)


def test_lo_emitido_no_se_toca(e):
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 3, "tipo": 10}]}, HOY)
    db = sqlite3.connect(e.b.datos / "facturas.db", isolation_level=None)
    for orden in ("UPDATE emitidas SET total = 1", "DELETE FROM emitidas", "UPDATE registros SET xml = 'x'", "DELETE FROM registros"):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(orden)
    db.execute("UPDATE registros SET estado = 'Correcto'")  # lo que contesta la AEAT sí se apunta
    # quien quita los disparadores y toca un importe queda delatado por la huella
    db.execute("DROP TRIGGER registros_no_cambian")
    db.execute("UPDATE registros SET xml = replace(xml, '<sf:ImporteTotal>3.30<', '<sf:ImporteTotal>1.30<')")
    assert any("huella" in m for m in e.comprobar_cadena())
    with pytest.raises(NoSePuede, match="rota"):
        e.enviar("c", "k", mandar=lambda *a: b"")


@pytest.mark.skipif(not shutil.which("xmllint"), reason="hace falta xmllint")
def test_el_envio_cumple_el_esquema_de_la_aeat(e, tmp_path):
    e.emitir({"tipo": "F1", "cliente": CLIENTE, "fecha_operacion": "2026-12-01",
              "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 10}, {"concepto": "Cosa", "precio": 5, "tipo": 0, "causa": "E1"}, {"concepto": "Cosa", "precio": 7, "tipo": 0, "causa": "N1"},
                         {"concepto": "Cosa", "precio": 9, "tipo": 0, "causa": "E2"}]}, HOY)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 2.5, "tipo": 10}]}, HOY)
    e.rectificar("F2026-00001", [{"concepto": "Cosa", "precio": -10, "tipo": 10}], hoy=HOY)
    e.anular("T2026-00001")
    e.emitir({"tipo": "F1", "cliente": {"nombre": "Société Inventée", "nif": "FR 11 123456782", "pais": "fr", "direccion": "Rue Fausse 1, Paris"},
              "lineas": [{"concepto": "Cosa", "precio": 50, "tipo": 21}]}, HOY)
    assert "<sf:IDOtro><sf:CodigoPais>FR</sf:CodigoPais><sf:IDType>02</sf:IDType><sf:ID>FR11123456782</sf:ID>" in e.pendientes()[-1]["xml"]
    import xml.etree.ElementTree as ET
    f = tmp_path / "lote.xml"
    f.write_text(ET.tostring(vf.lote(e.emisor(), [x["xml"] for x in e.pendientes()], incidencia=True), encoding="unicode"))
    r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(ESQUEMAS / "SuministroLR.xsd"), str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_enviar_y_apuntar_la_respuesta(e):
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 2, "tipo": 10}]}, HOY)
    enviado = {}

    def mandar(contenido, certificado, clave, entorno):
        enviado.update(contenido=contenido, entorno=entorno)
        return (f'<env:Envelope xmlns:env="{vf.SOAP}"><env:Body><tikR:RespuestaRegFactuSistemaFacturacion xmlns:tikR="x" xmlns:tik="y">'
                "<tikR:TiempoEsperaEnvio>60</tikR:TiempoEsperaEnvio><tikR:EstadoEnvio>ParcialmenteCorrecto</tikR:EstadoEnvio>"
                "<tikR:RespuestaLinea><tikR:IDFactura><tik:IDEmisorFactura>00000001R</tik:IDEmisorFactura><tik:NumSerieFactura>T2026-00001</tik:NumSerieFactura>"
                "</tikR:IDFactura><tikR:Operacion><tik:TipoOperacion>Alta</tik:TipoOperacion></tikR:Operacion><tikR:EstadoRegistro>Correcto</tikR:EstadoRegistro>"
                "</tikR:RespuestaLinea><tikR:RespuestaLinea><tikR:IDFactura><tik:NumSerieFactura>T2026-00002</tik:NumSerieFactura></tikR:IDFactura>"
                "<tikR:Operacion><tik:TipoOperacion>Alta</tik:TipoOperacion></tikR:Operacion><tikR:EstadoRegistro>Incorrecto</tikR:EstadoRegistro>"
                "<tikR:CodigoErrorRegistro>1100</tikR:CodigoErrorRegistro><tikR:DescripcionErrorRegistro>Valor no válido</tikR:DescripcionErrorRegistro>"
                "</tikR:RespuestaLinea></tikR:RespuestaRegFactuSistemaFacturacion></env:Body></env:Envelope>").encode()
    r = e.enviar("cert.pem", "clave.pem", mandar=mandar)
    assert r["estado"] == "ParcialmenteCorrecto" and enviado["entorno"] == "pruebas" and b"RegFactuSistemaFacturacion" in enviado["contenido"]
    assert {x["numserie"]: x["envio"] for x in e.todas()} == {"T2026-00001": "Correcto", "T2026-00002": "Incorrecto"}
    assert e.pendientes() == []  # lo rechazado no se reenvía igual: daría el mismo error
    falla = f'<e:Envelope xmlns:e="{vf.SOAP}"><e:Body><e:Fault><faultstring>Certificado no válido</faultstring></e:Fault></e:Body></e:Envelope>'
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 3, "tipo": 10}]}, HOY)
    # la espera que pide la AEAT vale también para la orden de terminal y otras pantallas: se guarda en la carpeta
    with pytest.raises(NoSePuede, match="esperar entre envíos"):
        e.enviar("c", "k", mandar=lambda *a: falla.encode())
    assert 55 < e.espera() <= 60
    (e.b.datos / "envio-aeat.json").unlink()  # como si hubiera pasado el minuto
    assert e.enviar("c", "k", mandar=lambda *a: falla.encode()) == {"error": "Certificado no válido"}


@pytest.mark.skipif(not shutil.which("zbarimg"), reason="hace falta zbarimg para leer el QR")
def test_pdf_con_su_qr(e, tmp_path):
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cena", "precio": 100, "tipo": 10}]}, HOY)
    (tmp_path / "f.pdf").write_bytes(e.pdf(f["numserie"]))
    texto = subprocess.run(["pdftotext", "-layout", str(tmp_path / "f.pdf"), "-"], capture_output=True, text=True).stdout
    assert "QR tributario:" in texto and "VERI*FACTU" in texto and "F2026-00001" in texto and "110,00" in texto and "entorno de pruebas" in texto
    subprocess.run(["pdftoppm", "-r", "200", "-png", "-singlefile", str(tmp_path / "f.pdf"), str(tmp_path / "f")], check=True)
    leido = subprocess.run(["zbarimg", "-q", "--raw", str(tmp_path / "f.png")], capture_output=True, text=True).stdout.strip()
    assert leido == vf.url_qr("00000001R", "F2026-00001", "2026-12-17", 110)


def test_produccion_solo_con_la_declaracion_suscrita(e):
    from facturas import declaracion as dr
    assert "SIN SUSCRIBIR" in dict((n, t) for n, _, t in dr.apartados())["1.l"]
    with pytest.raises(NoSePuede, match="declaración responsable"):
        e.ajustes = {"entorno": "produccion"}
    with pytest.raises(dr.NoSePuede, match="dirección"):
        dr.suscribir("Salt", HOY)
    dr.poner_productor(direccion="Calle Inventada, 3, 00000 Ninguna")
    dr.suscribir("Ninguna", HOY)
    assert dict((n, t) for n, _, t in dr.apartados())["1.l"] == "17/12/2026, en Ninguna"
    # los datos del productor y la firma son del programa: los ajustes de una carpeta no los cambian
    e.ajustes = {"productor": {"nombre": "Otro", "nif": "00000003A"}, "declaraciones": {}}
    assert dr.suscrita() and e.sistema()["NombreRazon"] == "Productor Inventado" and "productor" not in e.ajustes
    e.ajustes = {"entorno": "produccion"}
    e.ajustes = {"direccion": "Otra calle, 4"}  # cambiar otra cosa no lo devuelve a pruebas
    assert e.ajustes["entorno"] == "produccion"
    assert e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)["numserie"] == "T2026-00001"
    with pytest.raises(NoSePuede):
        e.ajustes = {"entorno": "pruebas"}


from test_pantalla import b, pedir  # noqa: E402,F401


def test_servidor_de_emitir(b, pedir):  # noqa: F811
    assert pedir("GET", "/emitir")[0] == 200 and pedir("GET", "/emitir.js")[0] == 200
    r = pedir("GET", "/api/emitir")[1]
    assert r["falta"] and r["facturas"] == []
    nueva = {"factura": {"tipo": "F2", "lineas": [{"concepto": "Café", "cantidad": "2", "precio": "1,20", "tipo": "10"}]}}
    assert pedir("POST", "/api/emitir/nueva", nueva)[0] == 409  # faltan los datos para emitir
    ajustes = {"ajustes": {"direccion": "Calle Inventada, 1", "entorno": "pruebas"}}
    assert pedir("POST", "/api/emitir/ajustes", ajustes)[1]["falta"] == []
    # donde va la ruta de la clave, una contraseña no se guarda (y el aviso no la repite)
    codigo, r = pedir("POST", "/api/emitir/ajustes", {"ajustes": {**ajustes["ajustes"], "clave": "secreta123"}})
    assert codigo == 409 and "secreta123" not in r["error"] and "clave privada" in r["error"]
    assert Emision(b).ajustes.get("clave", "") == ""
    codigo, r = pedir("POST", "/api/emitir/nueva", nueva)
    assert codigo == 200 and r["hecha"].startswith("T20") and r["pendientes"] == 1
    n = r["hecha"]
    pdf = pedir("GET", f"/api/emitir/pdf/{n}")[1]
    assert pdf.startswith(b"%PDF") and pedir("GET", "/api/emitir/pdf/T2026-99999")[0] == 404
    rt = pedir("POST", "/api/emitir/rectificar", {"numserie": n, "lineas": [{"concepto": "Cosa", "precio": "-1,20", "tipo": "10"}]})[1]["hecha"]
    assert rt.startswith("RT")
    codigo, r = pedir("POST", "/api/emitir/anular", {"numserie": n})  # con su rectificativa viva, no: primero ella
    assert codigo == 409 and f"la {rt}: anula antes la rectificativa" in r["error"]
    assert pedir("POST", "/api/emitir/anular", {"numserie": rt})[0] == 200 and pedir("POST", "/api/emitir/anular", {"numserie": n})[0] == 200
    assert pedir("POST", "/api/emitir/anular", {"numserie": n})[0] == 409
    assert pedir("POST", "/api/emitir/nueva", nueva, **{"X-Facturas": ""})[0] == 403
    assert pedir("POST", "/api/emitir/ajustes", {"ajustes": []})[0] == 400
    r = pedir("GET", "/api/declaracion")[1]
    assert r["suscrita"] is None and r["falta"] == ["su dirección postal"] and pedir("GET", "/declaracion")[0] == 200
    assert r["titulo"] == "DECLARACIÓN RESPONSABLE DEL SISTEMA INFORMÁTICO DE FACTURACIÓN"
    assert r["cambios"][0]["version"] == r["version"] and r["cambios"][0]["cambios"]  # lo que cambia en cada versión
    assert pedir("GET", "/api/declaracion.pdf")[1].startswith(b"%PDF")
    # desde la pantalla (la usan los clientes) no se suscribe ni se cambian los datos de quien fabrica el programa
    assert pedir("POST", "/api/emitir/suscribir", {"fecha": "2026-12-17", "lugar": "Ninguna", "de_acuerdo": True})[0] == 404


def test_entran_en_el_trimestre(e):
    from facturas.cuentas import preparar
    e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 1000, "tipo": 21}]}, HOY)
    p = preparar(e.b, 2026, 4)
    assert p["modelos"][-1][0]["07"] == 1000 and any("sin enviar a la AEAT" in x for _, x in p["avisos"])
    h = e.b.hoja(2026)
    h["ingresos"] = {"4": [{"fecha": "2026-12-17", "numero": "F2026-00001", "hasta": "", "nif": "", "nombre": "", "base": "1000", "tipo": "21", "cuota": "", "retencion": ""}]}
    e.b.guardar_hoja(2026, h)
    assert any("también están escritas a mano" in x for _, x in preparar(e.b, 2026, 4)["avisos"])


def _certificado(carpeta):
    """Un certificado inventado con la clave cifrada, como el que se exporta del navegador."""
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", str(carpeta / "clave.pem"), "-out", str(carpeta / "cert.pem"),
                    "-days", "1", "-subj", "/CN=Prueba Inventada", "-passout", "pass:secreta"], check=True, capture_output=True)
    return str(carpeta / "cert.pem"), str(carpeta / "clave.pem")


@pytest.mark.skipif(not shutil.which("openssl"), reason="hace falta openssl")
def test_envio_solo_con_el_certificado_desbloqueado(e, tmp_path):
    from facturas.emitir import Enviador
    cert, clave = _certificado(tmp_path)
    ahora, enviados = [1000.0], []

    def mandar(contenido, certificado, clave_, entorno, ctx=None):
        enviados.append(ctx)
        lineas = "".join(f"<RespuestaLinea><IDFactura><NumSerieFactura>{n}</NumSerieFactura></IDFactura><Operacion><TipoOperacion>Alta</TipoOperacion>"
                         "</Operacion><EstadoRegistro>Correcto</EstadoRegistro></RespuestaLinea>" for n in ("T2026-00001", "T2026-00002"))
        return (f"<Envelope><Body><RespuestaRegFactuSistemaFacturacion><TiempoEsperaEnvio>60</TiempoEsperaEnvio><EstadoEnvio>Correcto</EstadoEnvio>"
                f"{lineas}</RespuestaRegFactuSistemaFacturacion></Body></Envelope>").encode()
    x = Enviador(e.b, mandar=mandar, reloj=lambda: ahora[0])
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    assert x.enviar() is None  # bloqueado: no se envía nada
    with pytest.raises(NoSePuede, match="dónde está"):
        x.desbloquear("secreta")
    e.ajustes = {"certificado": cert, "clave": clave}
    with pytest.raises(NoSePuede, match="contraseña"):
        x.desbloquear("otra")
    x.desbloquear("secreta")
    assert x.enviar()["estado"] == "Correcto" and enviados[0] is x.ctx and e.pendientes() == []
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 2, "tipo": 10}]}, HOY)
    assert x.enviar() is None and x.estado()["espera"] == 60  # la AEAT pide esperar entre envíos
    ahora[0] += 61
    assert x.enviar() is None  # la de la carpeta sigue: el minuto aún no ha pasado de verdad
    (e.b.datos / "envio-aeat.json").unlink()
    assert x.enviar()["estado"] == "Correcto" and len(enviados) == 2
    x.bloquear()
    assert not x.estado()["desbloqueado"]


def test_desbloquear_desde_la_pantalla(b, pedir):  # noqa: F811
    assert pedir("POST", "/api/emitir/desbloquear", {"contraseña": "x"})[1]["error"].startswith("Primero escribe")
    assert pedir("POST", "/api/emitir/enviar", {})[1]["error"] == "Primero desbloquea el certificado."
    assert pedir("GET", "/api/emitir")[1]["envio"] == {"desbloqueado": False, "espera": 0, "ultimo": None, "hora": ""}


def test_iva_de_la_ue_que_no_cuadra(e):
    """La AEAT rechazó (1239) un registro con «FR12345678901»: su clave no sale. Ahora no se emite."""
    francia = {"nombre": "Société Inventée", "nif": "FR12345678901", "pais": "FR", "direccion": "Rue Fausse 1, Paris"}
    with pytest.raises(NoSePuede, match="no es válido en FR"):
        e.emitir({"tipo": "F1", "cliente": francia, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    f = e.emitir({"tipo": "F1", "cliente": {**francia, "nif": "11123456782"}, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    assert f["destinatario"]["nif"] == "FR11123456782"  # sin el país delante, se le pone


def test_corregir_el_cliente_de_un_registro_rechazado(e, tmp_path):
    import xml.etree.ElementTree as ET

    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 10, "tipo": 10}]}, HOY)
    with pytest.raises(NoSePuede, match="ya ha contestado"):  # mientras está pendiente, no
        e.corregir(f["numserie"], {"nif": "B00000026"})
    with e.b._db() as db:  # como si la AEAT lo hubiera rechazado
        db.execute("UPDATE registros SET estado = 'Incorrecto' WHERE numserie = ?", (f["numserie"],))
    assert e.pendientes() == []
    with pytest.raises(NoSePuede, match="NIF"):
        e.corregir(f["numserie"], {"nif": "B00000027"})
    g = e.corregir(f["numserie"], {"nif": "B00000026"})
    assert g["destinatario"] == {**CLIENTE, "nif": "B00000026", "pais": "ES"} and e.factura(f["numserie"])["envio"] == "pendiente"
    (x,) = e.pendientes()
    # la AEAT no tiene ninguno aceptado: con «S, S» contesta 3002 (no existe el registro)
    assert "<sf:Subsanacion>S</sf:Subsanacion><sf:RechazoPrevio>X</sf:RechazoPrevio>" in x["xml"] and "<sf:NIF>B00000026</sf:NIF>" in x["xml"]
    assert e.comprobar_cadena() == []
    lote = tmp_path / "lote.xml"
    lote.write_text(ET.tostring(vf.lote(e.emisor(), [x["xml"]]), encoding="unicode"))
    r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(ESQUEMAS / "SuministroLR.xsd"), str(lote)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    with pytest.raises(NoSePuede):
        e.corregir(f["numserie"], {"nif": "B00000034"})  # su último registro está pendiente
    with e.b._db() as db:  # aceptado (con errores o con un dato mal): se subsana sin rechazo previo
        db.execute("UPDATE registros SET estado = 'AceptadoConErrores' WHERE n = ?", (x["n"],))
    e.corregir(f["numserie"], {"nif": "B00000034"})
    y = e.pendientes()[-1]["xml"]
    assert "<sf:Subsanacion>S</sf:Subsanacion>" in y and "RechazoPrevio" not in y and "<sf:NIF>B00000034</sf:NIF>" in y


def test_repetir_una_anulacion_rechazada(e):
    f = e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    with e.b._db() as db:
        db.execute("UPDATE registros SET estado = 'Correcto' WHERE numserie = ?", (f["numserie"],))
    e.anular(f["numserie"])
    with pytest.raises(NoSePuede, match="ya está anulada"):
        e.anular(f["numserie"])
    with e.b._db() as db:  # la AEAT rechaza la anulación: la factura sigue contando y se puede anular otra vez
        db.execute("UPDATE registros SET estado = 'Incorrecto' WHERE clase = 'anulacion'")
    assert not e.factura(f["numserie"])["anulada"]
    e.anular(f["numserie"])
    x = e.pendientes()[-1]["xml"]
    assert "<sf:RechazoPrevio>S</sf:RechazoPrevio>" in x and "SinRegistroPrevio" not in x  # anulación por rechazo (servicio web 9.2.2)
    assert e.factura(f["numserie"])["anulada"]


def test_claves_de_regimen(e):
    e.emitir({"tipo": "F1", "cliente": {**CLIENTE, "direccion": "Calle Falsa 3, 35001 Las Palmas"},
              "lineas": [{"concepto": "Cosa", "precio": 10, "tipo": 0, "causa": "N2"}, {"concepto": "Cosa", "precio": 10, "tipo": 21}]}, HOY)
    xml = e.pendientes()[-1]["xml"]
    assert "<sf:ClaveRegimen>08</sf:ClaveRegimen><sf:CalificacionOperacion>N2" in xml and "<sf:ClaveRegimen>01</sf:ClaveRegimen><sf:CalificacionOperacion>S1" in xml
    e.b.guardar_hoja(HOY.year, e.b.hoja(HOY.year) | {"datos": {"regimen_iva": "simplificado", "metodo_irpf": "modulos"}})
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    assert "<sf:ClaveRegimen>20</sf:ClaveRegimen>" in e.pendientes()[-1]["xml"]


def test_irlanda_del_norte(e):
    f = e.emitir({"tipo": "F1", "cliente": {"nombre": "Belfast Ltd", "nif": "123456789", "pais": "XI", "direccion": "1 Fake St, Belfast"},
                  "lineas": [{"concepto": "Cosa", "precio": 10, "tipo": 21}]}, HOY)
    assert f["destinatario"]["nif"] == "XI123456789"
    assert "<sf:IDOtro><sf:IDType>02</sf:IDType><sf:ID>XI123456789</sf:ID></sf:IDOtro>" in e.pendientes()[-1]["xml"]


def test_de_pruebas_a_produccion_no_en_la_misma_carpeta(e, monkeypatch):
    from facturas import declaracion

    monkeypatch.setattr(declaracion, "suscrita", lambda p=None: {"fecha": "19/12/2026", "lugar": "Ninguna"})
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    with pytest.raises(NoSePuede, match="emitidas en pruebas"):
        e.ajustes = {"entorno": "produccion"}
    assert e.ajustes["entorno"] == "pruebas"


def test_anular_lo_que_la_aeat_no_tiene(e):
    f = e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    g = e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 2, "tipo": 10}]}, HOY)
    with e.b._db() as db:
        db.execute("UPDATE registros SET estado = 'Incorrecto' WHERE numserie = ?", (f["numserie"],))
        db.execute("UPDATE registros SET estado = 'Correcto' WHERE numserie = ?", (g["numserie"],))
    e.anular(f["numserie"]), e.anular(g["numserie"])
    sin, con = (x["xml"] for x in e.pendientes())
    assert "<sf:SinRegistroPrevio>S</sf:SinRegistroPrevio>" in sin and "SinRegistroPrevio" not in con
    import xml.etree.ElementTree as ET
    lote = e.b.datos / "lote.xml"
    lote.write_text(ET.tostring(vf.lote(e.emisor(), [sin, con]), encoding="unicode"))
    r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(ESQUEMAS / "SuministroLR.xsd"), str(lote)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_varios_negocios_en_el_mismo_ordenador(e, tmp_path):
    assert e.sistema()["IndicadorMultiplesOT"] == "N"
    (tmp_path / "otro").mkdir()
    otro = Bandeja(tmp_path / "otro")
    otro.negocio = {"nombre": "Otro Bar", "nif": "00000003A"}
    Emision(otro).sistema()
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    assert "<sf:IndicadorMultiplesOT>S</sf:IndicadorMultiplesOT>" in e.pendientes()[-1]["xml"]


def test_una_carpeta_que_ya_no_esta_no_cuenta(e, tmp_path, programa):
    """Mover o borrar la carpeta de otro negocio no deja para siempre la «S» de varios obligados: solo cuentan las que siguen ahí. Lo
    apuntado no se pierde: si la carpeta vuelve (un disco que no estaba puesto), vuelve a contar."""
    import json
    import shutil

    from facturas.emitir import obligados

    (tmp_path / "otro").mkdir()
    otro = Bandeja(tmp_path / "otro")
    otro.negocio = {"nombre": "Otro Bar", "nif": "00000003A"}
    Emision(otro).sistema()
    assert e.sistema()["IndicadorMultiplesOT"] == "S"
    shutil.move(tmp_path / "otro", tmp_path / "otro-movido")
    assert e.sistema()["IndicadorMultiplesOT"] == "N" and obligados() == {str(e.b.carpeta.resolve())}
    assert str((tmp_path / "otro").resolve()) in json.loads((programa / "obligados.json").read_text())
    shutil.move(tmp_path / "otro-movido", tmp_path / "otro")
    assert e.sistema()["IndicadorMultiplesOT"] == "S"


def test_varios_negocios_que_emiten_por_primera_vez_a_la_vez(tmp_path, monkeypatch):
    """La lista de los negocios que emiten se escribía a trozos y sin turno: con dos pantallas abiertas, uno la leía a medias y no podía
    emitir, o se quedaba sin apuntar. Y si se estropeaba, ya no emitía ninguno."""
    from concurrent.futures import ThreadPoolExecutor

    from facturas.emitir import obligados

    monkeypatch.setenv("FACTURAS_MAQUINA", str(tmp_path / "maquina"))
    carpetas = [tmp_path / f"negocio {n}" for n in range(24)]
    for c in carpetas:
        c.mkdir()
    with ThreadPoolExecutor(8) as hilos:
        assert all(str(c) in lista for c, lista in zip(carpetas, hilos.map(obligados, carpetas)))
    assert obligados() == {str(c) for c in carpetas}
    (tmp_path / "maquina/obligados.json").write_text("")  # un corte a medias
    assert obligados(carpetas[0]) == {str(carpetas[0])} and obligados(carpetas[1]) == {str(c) for c in carpetas[:2]}


def test_dos_facturaciones_del_mismo_nif(e, tmp_path, programa):
    """Preguntas frecuentes de la AEAT, 3: «S» con más de una facturación, también si son del mismo NIF (dos tiendas)."""
    (programa / "obligados.json").unlink(missing_ok=True)
    assert e.sistema()["IndicadorMultiplesOT"] == "N"
    (tmp_path / "tienda2").mkdir()
    otra = Bandeja(tmp_path / "tienda2")
    otra.negocio = e.b.negocio
    Emision(otra).sistema()
    assert e.sistema()["IndicadorMultiplesOT"] == "S"


def test_lo_que_sale_tarde_va_con_incidencia_y_queda_apuntado(e):
    from datetime import datetime, timedelta

    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    enviado = []

    def sin_red(contenido, *a, **k):
        enviado.append(contenido)
        raise OSError("sin red")
    with pytest.raises(OSError):
        e.enviar("c", "k", mandar=sin_red)
    assert b"Incidencia" not in enviado[0]  # recién generado: aún no es tarde
    # como si hubiera pasado media hora sin red
    viejo = (datetime.now().astimezone() - timedelta(minutes=30)).isoformat()
    real = e.pendientes

    def pendientes():
        return [{**x, "generado": viejo} for x in real()]
    e.pendientes = pendientes
    with pytest.raises(OSError):
        e.enviar("c", "k", mandar=sin_red)
    assert b"<sf:RemisionVoluntaria><sf:Incidencia>S</sf:Incidencia></sf:RemisionVoluntaria>" in enviado[1]
    assert [(x["incidencia"], x["resultado"]) for x in e.envios()] == [(1, "No se ha podido enviar: sin red"), (0, "No se ha podido enviar: sin red")]
    db = sqlite3.connect(e.b.datos / "facturas.db", isolation_level=None)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM envios")


def test_en_produccion_se_envia_al_momento_y_con_la_hora_bien(e):
    from facturas import declaracion as dr
    from facturas.emitir import Enviador

    dr.poner_productor(direccion="Calle Inventada, 3")
    dr.suscribir("Ninguna", HOY)
    e.ajustes = {"entorno": "produccion"}
    x = Enviador(e.b, desfase=lambda entorno: 95)
    with pytest.raises(NoSePuede, match="desbloquea"):
        x.puede_registrar()
    x.ctx = object()  # como si estuviera desbloqueado
    x.puede_registrar()
    assert x.comprobar_hora() == 95 and "95 s adelantada" in x.estado()["hora"] and "ponla en hora" in x.estado()["hora"]
    x._desfase = lambda entorno: None  # sin red: se queda con lo último que supo
    assert x.comprobar_hora() == 95
    x._desfase = lambda entorno: -3
    x.comprobar_hora()
    assert x.estado()["hora"] == ""


def test_la_declaracion_en_pdf(tmp_path):
    from facturas import declaracion as dr

    (tmp_path / "d.pdf").write_bytes(dr.pdf())
    texto = subprocess.run(["pdftotext", "-layout", str(tmp_path / "d.pdf"), "-"], capture_output=True, text=True).stdout
    assert dr.TITULO in texto and "BORRADOR" in texto and "Productor Inventado" in texto and "1.k) Cumplimiento" in texto
    dr.poner_productor(direccion="Calle Inventada, 3")
    dr.suscribir("Ninguna", HOY)
    (tmp_path / "d.pdf").write_bytes(dr.pdf())
    texto = subprocess.run(["pdftotext", "-layout", str(tmp_path / "d.pdf"), "-"], capture_output=True, text=True).stdout
    assert "BORRADOR" not in texto and "17/12/2026, en Ninguna" in texto
    dr.poner_productor(direccion="Otra calle, 4")  # cambiar los datos deja la declaración sin suscribir
    assert dr.suscrita() is None


def test_retencion_de_irpf(e, tmp_path):
    """Un profesional que factura a una empresa: el cliente le retiene el 15 % de la base. La factura dice cuánto y lo que se paga; el
    registro VERI*FACTU va con el total con IVA; el 130 del emisor la resta."""
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "retencion": "15", "lineas": [{"concepto": "Asesoría de marzo", "precio": 200, "tipo": 21}]}, HOY)
    assert f["retencion"] == {"tipo": 15, "importe": 30} and f["total"] == 242 and f["a_pagar"] == 212
    assert [x["retencion"] for x in e.ingresos(2026)] == [30]
    (tmp_path / "f.pdf").write_bytes(e.pdf(f["numserie"]))
    texto = subprocess.run(["pdftotext", "-layout", str(tmp_path / "f.pdf"), "-"], capture_output=True, text=True).stdout
    assert "Retención IRPF 15 %" in texto and "A PAGAR 212,00" in texto
    r = e.rectificar(f["numserie"], [{"concepto": "Descuento", "precio": -100, "tipo": 21}], hoy=HOY)
    assert r["retencion"] == {"tipo": 15, "importe": -15}  # la rectificativa lleva la misma retención
    with pytest.raises(NoSePuede, match="completa"):
        e.emitir({"tipo": "F2", "retencion": "15", "lineas": [{"concepto": "Cosa", "precio": 10, "tipo": 21}]}, HOY)
    with pytest.raises(NoSePuede, match="del 1 al 47"):
        e.emitir({"tipo": "F1", "cliente": CLIENTE, "retencion": "60", "lineas": [{"concepto": "Cosa", "precio": 10, "tipo": 21}]}, HOY)
    # en el UBL para la SPFE, en tests/test_spfe.py (pide una dirección con código postal)


def test_cantidad_y_precio_con_sus_decimales(e, tmp_path):
    """Un precio por unidad o una cantidad con más de dos decimales (1,459 €/l; 0,0825 €/kWh; 0,125 kg) se guardan como se escriben:
    antes se redondeaban a dos al llegar como texto de la pantalla, y la factura salía por otro importe que el que se veía al
    escribirla (100 l a 1,459 € eran 146,00 € en lugar de 145,90 €)."""
    from facturas import facturae, ubl
    from facturas.emitir import documento, exacto

    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [
        {"concepto": "Gasóleo", "cantidad": "100", "precio": "1,459", "tipo": "21"},
        {"concepto": "Electricidad", "cantidad": "1.250", "precio": "0,0825", "tipo": "21"},
        {"concepto": "Jamón", "cantidad": "0,125", "precio": "80 €", "tipo": "10"}]}, HOY)
    assert [(l["cantidad"], l["precio"]) for l in f["lineas"]] == [(100, 1.459), (1250, 0.0825), (0.125, 80)]
    assert f["desglose"] == [{"tipo": 10, "base": 10, "cuota": 1}, {"tipo": 21, "base": 249.03, "cuota": 52.3}]  # 145,90 + 103,13
    assert f["total"] == 312.33
    # lo mismo si llegan como números (el agente, otra orden): ni se redondean ni «1.459» pasa a ser mil y pico
    n = e.calcular({"tipo": "F2", "lineas": [{"concepto": "Gasóleo", "cantidad": 100, "precio": 1.459, "tipo": 21}]}, HOY)
    assert n["desglose"] == [{"tipo": 21, "base": 145.9, "cuota": 30.64}]
    # y se ven enteros donde se enseñan: la factura en PDF, Facturae y UBL
    assert (exacto(1.459), exacto(0.0825), exacto(80), exacto(1250, 0), exacto(0.125, 0), exacto(-1234.5)) == \
        ("1,459", "0,0825", "80,00", "1.250", "0,125", "-1.234,50")
    pdf = tmp_path / "f.pdf"
    pdf.write_bytes(documento(f, e.emisor(), e.ajustes))
    texto = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True, text=True, check=True).stdout
    assert "1,459 €" in texto and "0,0825 €" in texto and "1.250" in texto and "0,125" in texto and "145,90 €" in texto and "103,13 €" in texto
    direccion = "Calle Inventada 1, 28001 Madrid"  # Facturae pide código postal y población de verdad
    f = f | {"destinatario": f["destinatario"] | {"direccion": "Calle Ficticia 2, 08001 Barcelona"}}
    for doc in (facturae.escrito(facturae.factura(f, e.emisor(), direccion)), ubl.escrito(ubl.factura(f, e.emisor(), direccion))):
        doc = doc if isinstance(doc, str) else doc.decode()
        assert ">1.459<" in doc and ">0.0825<" in doc and ">0.125<" in doc and ">1250" in doc
    u = ubl.escrito(ubl.factura(f, e.emisor(), direccion))
    u = u if isinstance(u, str) else u.decode()
    assert '<cbc:PriceAmount currencyID="EUR">80.00</cbc:PriceAmount>' in u and '<cbc:InvoicedQuantity unitCode="C62">1250</cbc:InvoicedQuantity>' in u


def _respuesta(*lineas, estado="Correcto"):
    """Lo que contesta la AEAT a un envío. `lineas`: (número, «Alta» o «Anulacion», estado del registro, lo demás de su RespuestaLinea)."""
    return ("<Envelope><Body><RespuestaRegFactuSistemaFacturacion><TiempoEsperaEnvio>60</TiempoEsperaEnvio>"
            f"<EstadoEnvio>{estado}</EstadoEnvio>" + "".join(
                f"<RespuestaLinea><IDFactura><NumSerieFactura>{n}</NumSerieFactura></IDFactura><Operacion><TipoOperacion>{operacion}"
                f"</TipoOperacion></Operacion><EstadoRegistro>{como}</EstadoRegistro>{mas}</RespuestaLinea>" for n, operacion, como, mas in lineas)
            + "</RespuestaRegFactuSistemaFacturacion></Body></Envelope>").encode()


def test_un_caracter_de_control_pegado_no_llega_al_registro(e):
    """Un texto pegado de Word o de un PDF trae caracteres de control (el salto de línea de Word es U+000B) que un XML no admite. El
    registro quedaba guardado mal formado, y como no se puede cambiar ni borrar, «Emitir» dejaba de abrir y ya no se enviaba nada."""
    import xml.etree.ElementTree as ET

    from facturas import facturae, ubl

    f = e.emitir({"tipo": "F1", "cliente": {**CLIENTE, "nombre": "Empresa\x0bInventada SL\x00", "direccion": "Calle Ficticia 2,\x1d 08001 Barcelona"},
                  "descripcion": "Obra\x0bde marzo", "lineas": [{"concepto": "Reparación de persiana\x0bLamas nuevas\x08", "precio": 50, "tipo": 21}]}, HOY)
    assert f["lineas"][0]["concepto"] == "Reparación de persiana Lamas nuevas" and f["descripcion"] == "Obra de marzo"
    assert f["destinatario"]["nombre"] == "Empresa Inventada SL" and f["destinatario"]["direccion"] == "Calle Ficticia 2, 08001 Barcelona"
    # lo que no pasa por la factura (el nombre del negocio va derecho al registro) tampoco lo rompe
    e.b.negocio = {"nombre": "Bar de\x0bEjemplo", "nif": "00000001R"}
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Café", "precio": 1, "tipo": 10}]}, HOY)
    for x in e.pendientes():
        assert ET.fromstring(x["xml"]) is not None and not vf.NO_XML.search(x["xml"])
    assert "<sf:NombreRazonEmisor>Bar deEjemplo</sf:NombreRazonEmisor>" in e.pendientes()[-1]["xml"] and e.comprobar_cadena() == []
    for doc in (facturae.escrito(facturae.factura(f, e.emisor(), "Calle Inventada 1, 28001 Madrid")),
                ubl.escrito(ubl.factura(f, e.emisor(), "Calle Inventada 1, 28001 Madrid"))):
        assert ET.fromstring(doc) is not None  # Facturae y UBL llevan el nombre del negocio: bien formados también


def test_un_registro_guardado_con_un_caracter_de_control_se_lee_sin_el(e):
    """Los que se guardaron así no se pueden cambiar: se leen sin el carácter. La huella no depende de ningún texto libre, así que la
    cadena sigue cuadrando y lo pendiente (ese registro también) sale a la AEAT."""
    import xml.etree.ElementTree as ET

    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Persiana", "precio": 50, "tipo": 21}]}, HOY)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Café", "precio": 1, "tipo": 10}]}, HOY)
    db = sqlite3.connect(e.b.datos / "facturas.db", isolation_level=None)
    db.execute("DROP TRIGGER registros_no_cambian")  # como lo dejó guardado el programa cuando el carácter aún se colaba
    db.execute("UPDATE registros SET xml = replace(xml, '>Persiana<', '>Persiana' || char(11) || 'Lamas<') WHERE numserie = 'T2026-00001'")
    with pytest.raises(ET.ParseError):
        ET.fromstring(e.pendientes()[0]["xml"])
    assert e.comprobar_cadena() == []
    enviado = []

    def mandar(contenido, *a, **k):
        enviado.append(contenido)
        return _respuesta(("T2026-00001", "Alta", "Correcto", ""), ("T2026-00002", "Alta", "Correcto", ""))
    assert e.enviar("c", "k", mandar=mandar)["estado"] == "Correcto" and e.pendientes() == []
    assert b"PersianaLamas</sf:DescripcionOperacion>" in enviado[0] and ET.fromstring(enviado[0]) is not None


def test_un_registro_que_no_se_puede_leer_es_un_problema_de_la_cadena(b, pedir):  # noqa: F811
    """Un registro cortado o tocado por fuera ya no es XML: se dice como un problema más de la cadena, en vez de dejar «Emitir» (y el
    inicio, el trimestre y «Para decidir») con un «Fallo del programa»."""
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Café", "precio": 1, "tipo": 10}]}, HOY)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Menú", "precio": 12, "tipo": 10}]}, HOY)
    db = sqlite3.connect(b.datos / "facturas.db", isolation_level=None)
    db.execute("DROP TRIGGER registros_no_cambian")
    db.execute("UPDATE registros SET xml = substr(xml, 1, 300) WHERE numserie = 'T2026-00001'")
    assert e.comprobar_cadena() == ["El registro de la T2026-00001 no se puede leer: se ha tocado por fuera del programa."]
    with pytest.raises(NoSePuede, match="rota"):
        e.enviar("c", "k", mandar=lambda *a, **k: b"")
    codigo, r = pedir("GET", "/api/emitir")
    assert codigo == 200 and r["cadena"] == e.comprobar_cadena()
    for ruta in ("/api/resumen", "/api/trimestre", "/api/decidir"):
        assert pedir("GET", ruta)[0] == 200, ruta


def _duplicado(como, mas=""):
    """El nodo con que la AEAT dice, al rechazar un registro por duplicado, cómo lo tiene ya (RespuestaSuministro.xsd). El código y la
    descripción del rechazo, que van delante, no se miran: aquí no se ponen."""
    return (f"<RegistroDuplicado><IdPeticionRegistroDuplicado>1</IdPeticionRegistroDuplicado><EstadoRegistroDuplicado>{como}"
            f"</EstadoRegistroDuplicado>{mas}</RegistroDuplicado>")


def test_lo_que_la_aeat_ya_tenia_no_queda_como_rechazado(e):
    """El envío llega a la AEAT pero su respuesta no llega aquí (se corta la conexión). Al reintentarlo, la AEAT rechaza cada registro
    por duplicado y dice cómo lo tiene: antes quedaban como rechazados, y «Corregir» mandaba después un registro como si la AEAT no
    tuviera ninguno."""
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 2, "tipo": 10}]}, HOY)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 3, "tipo": 10}]}, HOY)
    with e.b._db() as db:
        db.execute("UPDATE registros SET estado = 'Correcto' WHERE numserie = 'T2026-00003'")
    e.anular("T2026-00003")

    def se_corta(*a, **k):
        raise TimeoutError("timed out")
    with pytest.raises(TimeoutError):
        e.enviar("c", "k", mandar=se_corta)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 4, "tipo": 10}]}, HOY)  # esta no había salido nunca
    r = e.enviar("c", "k", mandar=lambda *a, **k: _respuesta(
        ("T2026-00001", "Alta", "Incorrecto", _duplicado("Correcta")),
        ("T2026-00002", "Alta", "Incorrecto", _duplicado("AceptadaConErrores", "<CodigoErrorRegistro>2004</CodigoErrorRegistro>"
                                                         "<DescripcionErrorRegistro>Llegó tarde</DescripcionErrorRegistro>")),
        ("T2026-00003", "Anulacion", "Incorrecto", _duplicado("Anulada")),
        ("T2026-00004", "Alta", "Incorrecto", _duplicado("Correcta")), estado="Incorrecto"))
    assert r["lineas"][0]["duplicado"] == {"estado": "Correcta", "codigo": "", "texto": ""}
    # las tres que ya habían salido, como las tiene la AEAT (la aceptada con errores, con los suyos); la otra, que alguien registró con
    # ese número desde otro sitio, sigue rechazada
    assert {x["numserie"]: x["envio"] for x in e.todas()} == {"T2026-00001": "Correcto", "T2026-00002": "AceptadoConErrores",
                                                              "T2026-00003": "Correcto", "T2026-00004": "Incorrecto"}
    assert [(l["estado"], l["codigo"], l["texto"]) for l in r["lineas"]][1] == ("AceptadoConErrores", "2004", "Llegó tarde")
    assert e.factura("T2026-00003")["anulada"] and e.pendientes() == []


def test_la_respuesta_de_un_envio_no_pisa_lo_que_ya_apunto_otro(e):
    """Dos envíos del mismo registro (otra pantalla, la orden de terminal): el segundo vuelve rechazado por duplicado. Lo que apuntó
    el primero no se pisa."""
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)

    def mandar(*a, **k):
        with e.b._db() as db:  # mientras este espera la respuesta, el otro envío apunta la suya
            db.execute("UPDATE registros SET estado = 'Correcto', respuesta = 'la buena'")
        return _respuesta(("T2026-00001", "Alta", "Incorrecto", _duplicado("Correcta")), estado="Incorrecto")
    e.enviar("c", "k", mandar=mandar)
    with e.b._db() as db:
        assert tuple(db.execute("SELECT estado, respuesta FROM registros").fetchone()) == ("Correcto", "la buena")


def test_un_envio_cada_vez(e):
    """Con un envío en marcha, otro (el de otra pantalla o el de la orden de terminal) espera a que acabe y lee entonces lo pendiente:
    el mismo registro no sale dos veces."""
    import threading

    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    dentro, sigue, salidas, fin = threading.Event(), threading.Event(), [], {}

    def mandar(contenido, *a, **k):
        salidas.append(contenido)
        dentro.set()
        assert sigue.wait(20)
        return _respuesta(("T2026-00001", "Alta", "Correcto", ""))

    def otro(nombre):
        try:
            fin[nombre] = Emision(e.b).enviar("c", "k", mandar=mandar)
        except NoSePuede as x:
            fin[nombre] = str(x)
    uno, dos = (threading.Thread(target=otro, args=(x,), daemon=True) for x in ("uno", "dos"))
    try:
        uno.start()
        assert dentro.wait(20)
        dos.start()
        dos.join(0.5)
        assert dos.is_alive() and len(salidas) == 1  # el segundo espera: no lee lo pendiente ni envía
    finally:
        sigue.set()
    uno.join(20), dos.join(20)
    assert len(salidas) == 1 and fin["uno"]["estado"] == "Correcto" and "esperar entre envíos" in fin["dos"]
    assert e.factura("T2026-00001")["envio"] == "Correcto"


def test_la_orden_abre_el_certificado_antes_de_leer_lo_pendiente(e, monkeypatch, capsys):
    """La contraseña se escribe a mano y puede tardar: si mientras tanto la pantalla envía lo pendiente, la orden ya no lo manda otra vez."""
    import sys
    import urllib.request

    from facturas.__main__ import main

    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 10}]}, HOY)
    salidas = []

    def contexto(certificado, clave, contraseña=None):  # mientras se escribe la contraseña, otro envío lo manda y apunta la respuesta
        with e.b._db() as db:
            db.execute("UPDATE registros SET estado = 'Correcto'")
        return object()

    class Contesta:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return _respuesta(("T2026-00001", "Alta", "Incorrecto", _duplicado("Correcta")), estado="Incorrecto")

    def urlopen(peticion, **k):
        salidas.append(peticion)
        return Contesta()
    monkeypatch.setattr(vf, "contexto", contexto)
    monkeypatch.setattr(vf, "desfase", lambda *a, **k: 0)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(sys, "argv", ["facturas", "emitidas", str(e.b.carpeta), "enviar", "--certificado", "cert.pem", "--clave", "clave.pem"])
    main()
    assert salidas == [] and e.factura("T2026-00001")["envio"] == "Correcto"
    assert "Ya no queda nada por enviar" in capsys.readouterr().out


def _en_criterio_de_caja(e):
    e.b.guardar_hoja(HOY.year, e.b.hoja(HOY.year) | {"datos": {"criterio_caja": "si"}})


def _texto(pdf, tmp_path):
    (tmp_path / "f.pdf").write_bytes(pdf)
    return subprocess.run(["pdftotext", "-layout", str(tmp_path / "f.pdf"), "-"], capture_output=True, text=True, check=True).stdout


def test_criterio_de_caja_en_la_factura_y_en_su_registro(e, tmp_path):
    """Acogido al criterio de caja («Datos del año»), la factura tiene que decirlo y su registro lleva la clave 07, como ya la llevan
    los libros y el SII (antes salía sin la mención y con la 01). Lo exento, la exportación y la ventanilla única no van por él."""
    import xml.etree.ElementTree as ET

    _en_criterio_de_caja(e)
    claves = lambda: [x.text for x in ET.fromstring(e.pendientes()[-1]["xml"]).iter("{%s}ClaveRegimen" % vf.SF)]  # noqa: E731
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Instalación", "precio": 1000, "tipo": 21}]}, HOY)
    assert f["regimen"] == "07" and claves() == ["07"] and vf.mencion_caja(f) == "Régimen especial del criterio de caja"
    assert "Régimen especial del criterio de caja" in _texto(e.pdf(f["numserie"]), tmp_path)
    t = e.emitir({"tipo": "F2", "lineas": [{"concepto": "Enchufe", "precio": 10, "tipo": 21}]}, HOY)
    assert claves() == ["07"] and "criterio de caja" in _texto(e.pdf(t["numserie"]), tmp_path)
    # con una parte exenta: la 07 solo en lo que lleva IVA, y la factura dice a qué se refiere
    m = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Curso", "precio": 50, "tipo": 0, "causa": "E1"},
                                                                {"concepto": "Libro", "precio": 20, "tipo": 4}]}, HOY)
    assert claves() == ["01", "07"] and "Régimen especial del criterio de caja (lo que lleva IVA)" in _texto(e.pdf(m["numserie"]), tmp_path)
    # nada de la factura va por el criterio de caja: ni clave ni mención
    x = e.emitir({"tipo": "F1", "cliente": {"nombre": "Client Inventé SARL", "nif": "FR11123456782", "pais": "FR", "direccion": "1 rue Inventée, Paris"},
                  "lineas": [{"concepto": "Aceite", "precio": 100, "tipo": 0, "causa": "E5"}, {"concepto": "Aceite a Suiza", "precio": 5, "tipo": 0, "causa": "E2"}]}, HOY)
    assert sorted(claves()) == ["01", "02"] and vf.mencion_caja(x) is None and "criterio de caja" not in _texto(e.pdf(x["numserie"]), tmp_path)
    o = e.emitir({"tipo": "F2", "oss": {"clase": "bienes", "pais": "FR"}, "lineas": [{"concepto": "Aceite", "precio": 100, "tipo": 20}]}, HOY)
    assert claves() == ["17"] and vf.mencion_caja(o) is None
    lote = tmp_path / "lote.xml"
    lote.write_text(ET.tostring(vf.lote(e.emisor(), [r["xml"] for r in e.pendientes()]), encoding="unicode"))
    s = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(ESQUEMAS / "SuministroLR.xsd"), str(lote)], capture_output=True, text=True)
    assert s.returncode == 0, s.stderr
    # sin criterio de caja, como siempre
    e.b.guardar_hoja(HOY.year, e.b.hoja(HOY.year) | {"datos": {}})
    n = e.emitir({"tipo": "F2", "lineas": [{"concepto": "Enchufe", "precio": 10, "tipo": 21}]}, HOY)
    assert "regimen" not in n and claves() == ["01"] and "criterio de caja" not in _texto(e.pdf(n["numserie"]), tmp_path)


def test_el_pdf_sigue_en_otra_hoja(e, tmp_path):
    """Una factura larga no cabe en una hoja: antes, desde unas 33 líneas el desglose y el total caían fuera del papel. Ahora sigue en
    otra hoja, con los títulos de las columnas y, al pie, de qué factura es y qué hoja."""
    import re

    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": f"Artículo número {i}", "precio": 10 + i, "tipo": 21} for i in range(1, 91)]}, HOY)
    pdf = e.pdf(f["numserie"])
    hojas = _texto(pdf, tmp_path).split("\f")[:-1]
    assert len(hojas) == 3 and b"/Count 3" in pdf
    assert sum(len(re.findall(r"Artículo número \d+\b", h)) for h in hojas) == 90 and all("Concepto" in h and "Importe" in h for h in hojas)
    assert [re.search(r"F2026-00001 · hoja (\d de \d)", h)[1] for h in hojas] == ["1 de 3", "2 de 3", "3 de 3"]
    assert "TOTAL 6.043,95 €" in hojas[-1] and "QR tributario" in hojas[0] and "QR tributario" not in hojas[1]
    assert all(float(y) >= 30 for y in re.findall(rb" Tf [\d.-]+ ([\d.-]+) Td ", pdf))  # nada por debajo del borde
    # justo las que caben: el desglose y el total no se quedan solos a medias, pasan enteros a la hoja siguiente
    for n in (30, 31, 32, 33):
        f = e.emitir({"tipo": "F2", "lineas": [{"concepto": f"Artículo número {i}", "precio": 1, "tipo": t} for i in range(n) for t in (4, 10, 21)][:n]}, HOY)
        hojas = _texto(e.pdf(f["numserie"]), tmp_path).split("\f")[:-1]
        assert "TOTAL" in hojas[-1] and all(f"Base al {t} %" in hojas[-1] for t in (4, 10, 21)), n
    assert len(_texto(e.pdf("T2026-00001"), tmp_path).split("\f")) == 2 and len(hojas) == 2  # 30 líneas, en una hoja; 33, en dos


def test_el_pdf_no_corta_ni_monta_los_textos_largos(tmp_path):
    """El concepto se guarda con 200 letras y salían 55; un nombre de negocio largo se montaba sobre «FACTURA» y la dirección sobre la
    fecha; las letras que Helvetica no tiene (polaco, griego, búlgaro) salían como «?»; y la retención de una rectificativa, «--6,30 €»."""
    import re

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Asesoría Fiscal, Laboral y Contable Hermanos Inventados, S.L.P.", "nif": "00000001R"}
    e = Emision(b)
    e.ajustes = {"direccion": "Avenida de la Constitución Española, 123, escalera B, 4.º 2.ª, 08201 Sabadell (Barcelona)"}
    concepto = "Mantenimiento informático de la oficina (5 puestos), con la copia de seguridad diaria, la sustitución de los dos discos del " \
               "servidor y la puesta al día de la contabilidad, diciembre de 2026"
    assert 180 < len(concepto) <= 200
    f = e.emitir({"tipo": "F1", "cliente": {"nombre": "Łódzka Spółka Handlowa Sp. z o.o.", "nif": "PL5260250995", "pais": "PL", "direccion": "ul. Żurawia 6, Łódź"},
                  "lineas": [{"concepto": concepto, "precio": 250, "tipo": 0, "causa": "E5"}]}, HOY)
    assert f["lineas"][0]["concepto"] == concepto
    pdf = e.pdf(f["numserie"])
    texto = _texto(pdf, tmp_path)
    assert " ".join(" ".join(l.split("   ")[0] for l in texto.split("Importe")[1].split("Exenta")[0].splitlines()).split()).startswith(concepto)
    assert "Cliente: Lódzka Spólka Handlowa Sp. z o.o." in texto and "ul. Zurawia 6, Lódz" in texto and "?" not in texto
    escritos = [(float(x), float(y), int(tam), s.decode("cp1252")) for tam, x, y, s in re.findall(rb"BT /F\d (\d+) Tf ([\d.-]+) ([\d.-]+) Td \((.*?)\) Tj ET", pdf)]
    from facturas.emitir import _ancho

    y_titulo = next(y for x, y, _, s in escritos if s == "FACTURA")
    izquierda = [(x, y, tam, s) for x, y, tam, s in escritos if x == 50 and y_titulo - 60 < y <= y_titulo]
    assert [s for *_, s in izquierda][:2] == ["Asesoría Fiscal, Laboral y Contable", "Hermanos Inventados, S.L.P."]
    assert all(x + _ancho(s, tam, tam == 14) <= 350 for x, _, tam, s in izquierda)  # nada llega a la columna de la derecha (360)
    assert _texto(e.pdf(f["numserie"]), tmp_path).count("Sabadell (Barcelona)") == 1
    # griego y búlgaro, con su transcripción; lo que no tiene letra parecida, «?»
    from facturas.emitir import _latino

    assert _latino("Ελληνική Εταιρεία ΑΕ · Българска фирма ЕООД · Čeština · 東京") == "Elliniki Etaireia AE · Balgarska firma EOOD · Ceština · 東京"
    o = e.emitir({"tipo": "F1", "cliente": CLIENTE, "retencion": "15", "lineas": [{"concepto": "Proyecto", "precio": 1000, "tipo": 21}]}, HOY)
    assert "-150,00 €" in _texto(e.pdf(o["numserie"]), tmp_path)
    r = e.rectificar(o["numserie"], [{"concepto": "Proyecto: rebaja", "precio": -42, "tipo": 21}], hoy=HOY)
    texto = _texto(e.pdf(r["numserie"]), tmp_path)
    assert r["retencion"]["importe"] == -6.3 and re.search(r"Retención IRPF 15 %\s+6,30 €", texto) and "--" not in texto and "A PAGAR -44,52 €" in texto


def test_rectificar_la_rectificativa_de_una_simplificada(e):
    """La rectificativa de una simplificada (R5) no lleva destinatario: al rectificarla a ella salía como R1, que lo pide, y no se podía."""
    f = e.emitir({"tipo": "F2", "lineas": [{"concepto": "Silla", "precio": 100, "tipo": 21}]}, HOY)
    r = e.rectificar(f["numserie"], [{"concepto": "Devuelve la silla", "precio": -100, "tipo": 21}], hoy=HOY)
    s = e.rectificar(r["numserie"], [{"concepto": "La devolución era de 50", "precio": 50, "tipo": 21}], hoy=HOY)
    assert (r["tipo"], s["tipo"], s["numserie"], s["destinatario"]) == ("R5", "R5", "RT2026-00002", None)
    assert s["rectificadas"] == [{"numserie": r["numserie"], "fecha": r["fecha"]}] and e.comprobar_cadena() == []
    xml = e.pendientes()[-1]["xml"]
    assert "<sf:TipoFactura>R5</sf:TipoFactura>" in xml and "Destinatarios" not in xml and f"<sf:NumSerieFactura>{r['numserie']}</sf:NumSerieFactura>" in xml


def test_no_se_anula_una_factura_con_una_rectificativa_viva(e):
    """Anulada la factura, su rectificativa se quedaba sola restando de los ingresos lo que ya no había de dónde restar."""
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Mesa", "precio": 1000, "tipo": 21}]}, HOY)
    r = e.rectificar(f["numserie"], [{"concepto": "Descuento", "precio": -100, "tipo": 21}], hoy=HOY)
    de_las_dos = lambda: sum(x["base"] for x in e.ingresos(HOY.year) if x["numero"] in (f["numserie"], r["numserie"]))  # noqa: E731
    with pytest.raises(NoSePuede, match=f"tiene una rectificativa, la {r['numserie']}: anula antes la rectificativa"):
        e.anular(f["numserie"])
    assert de_las_dos() == 900 and not e.factura(f["numserie"])["anulada"]
    e.anular(r["numserie"])
    with e.b._db() as db:  # la AEAT rechaza la anulación de la rectificativa: sigue viva
        db.execute("UPDATE registros SET estado = 'Incorrecto' WHERE clase = 'anulacion'")
    with pytest.raises(NoSePuede, match="anula antes la rectificativa"):
        e.anular(f["numserie"])
    e.anular(r["numserie"]), e.anular(f["numserie"])  # primero la rectificativa; después, la factura
    assert de_las_dos() == 0 and e.factura(f["numserie"])["anulada"] and e.comprobar_cadena() == []


def test_una_linea_nueva_empieza_con_el_iva_de_siempre(e):
    """Salía siempre con el 10 % (el de un bar), también en una carpintería: quien no lo miraba emitía con el tipo que no es."""
    assert e.tipo_de_siempre(hoy=HOY) == "21"
    hoja = e.b.hoja(HOY.year)
    e.b.guardar_hoja(HOY.year, hoja | {"datos": hoja["datos"] | {"epigrafe": "673.2"}, "version": hoja["version"] + 1})
    assert e.tipo_de_siempre(hoy=HOY) == "10"  # un bar, sin nada emitido
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Libro", "precio": 10, "tipo": 4}]}, HOY)
    assert e.tipo_de_siempre(hoy=HOY) == "4"  # lo último que se emitió
    e.rectificar(f["numserie"], [{"concepto": "Otra cosa", "precio": -1, "tipo": 21}], hoy=HOY)
    assert e.tipo_de_siempre(hoy=HOY) == "4"  # una rectificativa no dice nada de la siguiente
    e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Clase", "precio": 10, "tipo": 0, "causa": "E1"}]}, HOY)
    assert e.tipo_de_siempre(hoy=HOY) == "0:E1"
    mal = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Con el tipo que no es", "precio": 10, "tipo": 21}]}, HOY)
    e.anular(mal["numserie"])
    assert e.tipo_de_siempre(hoy=HOY) == "0:E1"


def test_se_empieza_con_la_clase_de_factura_de_siempre(e):
    """Salía siempre «Simplificada (tique)», también a una abogada que solo factura a empresas."""
    assert e.clase_de_siempre(hoy=HOY) == "F2"  # no se sabe a qué se dedica
    for epigrafe, clase in (("731", "F1"), ("673.2", "F2"), ("501.1", "F1"), ("647.1", "F2"), ("972.1", "F2")):
        hoja = e.b.hoja(HOY.year)
        e.b.guardar_hoja(HOY.year, hoja | {"datos": hoja["datos"] | {"epigrafe": epigrafe}, "version": hoja["version"] + 1})
        assert e.clase_de_siempre(hoy=HOY) == clase, epigrafe
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Peinado para un anuncio", "precio": 100, "tipo": 21}]}, HOY)
    e.rectificar(f["numserie"], [{"concepto": "Rebaja", "precio": -1, "tipo": 21}], hoy=HOY)
    assert e.clase_de_siempre(hoy=HOY) == "F1"
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Corte", "precio": 10, "tipo": 21}]}, HOY)
    assert e.clase_de_siempre(hoy=HOY) == "F2"


def _suma_de_la_pantalla(tmp_path, acaba):
    """Un guion de node con lo que suma la página de «Emitir», tal cual está escrito, sobre unas casillas de mentira. `acaba`: lo que hace con ello; lo que
    se ve queda en `dicho`."""
    import re

    from facturas import emitir

    web = Path(emitir.__file__).parent / "web"
    comun, pagina = (web / "comun.js").read_text(encoding="utf-8"), (web / "emitir.js").read_text(encoding="utf-8")
    guion = tmp_path / "sumar.js"
    guion.write_text("\n".join([*(re.search(rf"^const {n} = .*$", comun, re.M)[0] for n in ("euros", "centimos", "exacto")),
                                *(re.search(rf"^function {n}\(.*?^}}\n", comun, re.M | re.S)[0] for n in ("redondo", "cantidad")), re.search(r"^const RECARGOS = .*$", pagina, re.M)[0],
                                *(re.search(rf"^function {n}\(.*?^}}\n", pagina, re.M | re.S)[0] for n in ("sumar", "conFondos", "empezarRectificar", "conSuIva"))]) + """
let rectifica = null, ajena = null, editando = null, dicho = '', d = { rectificadas: {} };
const nodo = (tipo, texto) => ({ textContent: texto }), decirBoton = () => {}, conIvaCambia = () => {}, preguntar = () => sumar();
const linea = l => { const num = {}; return { querySelectorAll: () => ['cantidad', 'precio', 'tipo'].map(k => ({ dataset: { k }, value: l[k] })), querySelector: () => num }; };
const cosas = { lineas: { children: [], replaceChildren(...xs) { this.children = xs; } }, cliente: { hidden: false }, con_fondos: { hidden: true },
  nueva: { recargo: { checked: false }, con_iva: { checked: false }, retencion: { value: '' }, querySelector: () => ({ closest: () => ({}) }), scrollIntoView() {} },
  total: { replaceChildren: (...xs) => { dicho = xs.map(x => typeof x === 'string' ? x : x.textContent).join(''); } } };
const $ = id => cosas[id] || (cosas[id] = {});
""" + acaba, encoding="utf-8")
    return guion


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
def test_al_rectificar_la_pantalla_cuenta_la_retencion(e, tmp_path):
    """La rectificativa lleva la retención de la factura que rectifica, pero la suma de la pantalla no la contaba al rectificar: enseñaba
    un total y se emitía otro «a pagar». Aquí, `empezarRectificar` y `sumar` de la página, tal cual, con node."""
    import json

    guion = _suma_de_la_pantalla(tmp_path, "empezarRectificar(JSON.parse(require('fs').readFileSync(0, 'utf8')));\nconsole.log(dicho);")
    eur = lambda n: f"{n:,.2f}".translate(str.maketrans(",.", ".,"))  # noqa: E731
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "retencion": 15, "lineas": [{"concepto": "Asesoría", "cantidad": "2,5", "precio": "61,333", "tipo": 21}]}, HOY)
    dicho = subprocess.run(["node", str(guion)], input=json.dumps(f), capture_output=True, text=True, check=True).stdout.strip()
    r = e.rectificar(f["numserie"], [{"concepto": "Asesoría", "cantidad": "2,5", "precio": "-61,333", "tipo": 21}], hoy=HOY)  # lo que propone la pantalla
    assert (r["total"], r["retencion"]["importe"], r["a_pagar"]) == (-185.53, -23, -162.53)
    assert dicho == f"{eur(r['total'])} € total con IVA ({eur(r['cuota'])} € de IVA); con la retención de {eur(r['retencion']['importe'])} €, a pagar {eur(r['a_pagar'])} €"
    g = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Asesoría", "precio": 100, "tipo": 21}]}, HOY)  # sin retención, como antes
    assert subprocess.run(["node", str(guion)], input=json.dumps(g), capture_output=True, text=True, check=True).stdout.strip() == "-121,00 € total con IVA (-21,00 € de IVA)"


@pytest.mark.parametrize("apuntada", (True, False))
def test_la_copia_de_una_factura_dice_lo_mismo_que_la_que_se_dio(e, apuntada):
    """El PDF, el Facturae y el UBL se hacen al pedirlos: con el negocio mudado o con otro nombre, la copia de una factura de antes salía con lo de ahora."""
    e.ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    n = e.emitir({"tipo": "F1", "cliente": CLIENTE | {"direccion": "Calle Ficticia, 2, 28002 Madrid"}, "lineas": [{"concepto": "Comida", "precio": 100, "tipo": 10}]}, HOY)["numserie"]
    if not apuntada:  # las emitidas antes de que se guardara en cada una
        with e.b._db() as db:
            for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'emitidas'").fetchall():
                db.execute(f"DROP TRIGGER {t}")
            db.execute("UPDATE emitidas SET datos = json_remove(datos, '$.expedida_por')")
        assert "expedida_por" not in e.factura(n)
    e.ajustes = {"plazo": "", "iban": ""}
    copias = lambda: (e.pdf(n), e.facturae(n, firmar=False), e.ubl(n))  # noqa: E731
    antes = copias()
    e.poner_negocio("Bar de Otro Nombre")
    e.ajustes = {"direccion": "Avenida Nueva, 9, 28003 Madrid"}
    e.ajustes = {"direccion": "Plaza Tercera, 3, 28004 Madrid"}  # y se muda dos veces
    assert copias() == antes and b"Bar de Ejemplo" in antes[2] and b"Calle Inventada" in antes[1]
    otra = e.emitir({"tipo": "F1", "cliente": CLIENTE | {"direccion": "Calle Ficticia, 2, 28002 Madrid"}, "lineas": [{"concepto": "Cena", "precio": 50, "tipo": 10}]}, HOY)["numserie"]
    assert b"Bar de Otro Nombre" in e.ubl(otra) and b"Plaza Tercera" in e.facturae(otra, firmar=False) and e.comprobar_cadena() == []


def test_con_otro_nif_es_otro_negocio(e):
    assert e.negocio() == {"nombre": "Bar de Ejemplo", "nif": "00000001R", "emitido": False}
    e.b.negocio = {"nombre": "", "nif": ""}
    assert e.poner_negocio(nif="00000003a") == {"nombre": "", "nif": "00000003A", "emitido": False}  # lo que no se dice, se queda como está
    e.poner_negocio("Bar\x0b de  Ejemplo\n")
    for malo in ("", "00000003B", "hola", "FR12345678901"):
        with pytest.raises(NoSePuede, match="NIF"):
            e.poner_negocio("Bar", malo)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Café", "precio": 1, "tipo": 10}]}, HOY)
    with pytest.raises(NoSePuede, match="otro negocio"):
        e.poner_negocio("Bar", "00000001R")
    assert e.negocio() == {"nombre": "Bar de Ejemplo", "nif": "00000003A", "emitido": True}


FRANCIA = {"nombre": "Meubles Imaginaires SARL", "nif": "FR05987654321", "pais": "FR", "direccion": "1 rue Inventée, 75001 Paris"}


def _una(concepto="Mesa", precio=100, tipo=21, **k):
    return {"concepto": concepto, "precio": precio, "tipo": tipo, **k}


def test_el_iva_del_cliente_de_antes_no_pasa_al_siguiente(e, b, pedir):  # noqa: F811
    """La línea nueva empezaba con el IVA de lo último emitido, fuera de quien fuera: tras un servicio a Estados Unidos, la factura de una empresa de Madrid
    salía sin IVA; y a una francesa, facturada siempre sin él, se le ponía el 21 %. El de cada cliente es el suyo; el de uno nuevo, el del negocio."""
    from facturas.pantalla import _clientes

    e.emitir({"tipo": "F1", "cliente": CLIENTE, "retencion": 15, "lineas": [_una(tipo=10)]}, HOY)
    e.emitir({"tipo": "F1", "cliente": FRANCIA, "lineas": [_una(tipo=0, causa="E5")]}, HOY)
    assert e.tipo_de_siempre(hoy=HOY) == "10"  # el de lo de aquí
    e.emitir({"tipo": "F1", "cliente": {"nombre": "Imaginary Studio LLC", "nif": "12-3456789", "pais": "US", "direccion": "5 Nowhere Ave, Springfield"},
              "lineas": [_una("Diseño", tipo=0, causa="N2")]}, HOY)
    assert e.tipo_de_siempre(hoy=HOY) == "10"
    suyos = {c["nombre"]: c["iva"] for c in _clientes(e.todas(), [], [])}
    assert suyos == {"Empresa Inventada SL": "10", "Meubles Imaginaires SARL": "0:E5", "Imaginary Studio LLC": "0:N2"}
    # también a quien solo está en un presupuesto o en lo escrito a mano; la factura anulada, solo si no se sabe de otro sitio
    presupuesto = {"datos": {"cliente": {"nombre": "Möbel Erfunden GmbH", "nif": "DE100000008", "pais": "DE"}, "lineas": [_una(precio="5", tipo="0", causa="N2")]}}
    a_mano = [{"nif": "B00000026", "nombre": "Zumos Imaginarios SL", "tipo": "4"}, {"nif": "PT123456789", "nombre": "Papelaria", "tipo": "0", "causa": "E5"},
              {"nif": "B00000034", "nombre": "Sin tipo SL", "tipo": ""}, {"nif": "", "nombre": "Ventas del día", "tipo": "21"}, {"nif": "12-3456", "nombre": "De no se sabe dónde", "tipo": "0"}]
    n = e.emitir({"tipo": "F1", "cliente": CLIENTE | {"nombre": "Con el NIF mal SL", "nif": "B00000042"}, "lineas": [_una()]}, HOY)["numserie"]
    m = e.emitir({"tipo": "F1", "cliente": CLIENTE | {"nif": "B00000059"}, "lineas": [_una()]}, HOY)["numserie"]
    e.anular(n), e.anular(m)
    suyos = {c["nif"]: (c["iva"], c["pais"]) for c in _clientes(e.todas(), [presupuesto], [], a_mano)}
    assert suyos == {"B00000018": ("10", "ES"), "FR05987654321": ("0:E5", "FR"), "123456789": ("0:N2", "US"), "DE100000008": ("0:N2", "DE"), "B00000026": ("4", "ES"),
                     "PT123456789": ("0:E5", "PT"), "B00000034": ("", "ES"), "B00000042": ("21", "ES")}  # la B00000059 se llama como la buena: no se propone
    # y con ellos se pinta la pantalla
    hoja = b.hoja(date.today().year)
    b.guardar_hoja(date.today().year, hoja | {"version": hoja["version"] + 1, "ingresos": {"1": [{"fecha": "", "numero": "", "hasta": "", "base": "", "cuota": "", "retencion": "", **a_mano[0]}]}})
    r = pedir("GET", "/api/emitir")[1]
    assert {(c["nombre"], c["iva"]) for c in r["clientes"]} >= {("Zumos Imaginarios SL", "4"), ("Meubles Imaginaires SARL", "0:E5")} and r["sin_iva"]["N2"] == "Servicio a un cliente de otro país"


def test_lo_raro_se_pregunta_antes_de_emitir(e, b, pedir):  # noqa: F811
    """Una factura no se puede deshacer: lo que casi siempre es un descuido se pregunta, y con otra pulsación («seguro») sale."""
    raro = lambda datos: e.raro(e.calcular(datos, HOY))  # noqa: E731
    f1 = lambda cliente, *lineas, **k: {"tipo": "F1", "cliente": cliente, "lineas": [*lineas], **k}  # noqa: E731
    assert "Empresa Inventada SL es de España" in raro(f1(CLIENTE, _una(tipo=0, causa="N2")))[0] and "es de España" in raro(f1(CLIENTE, _una(tipo=0, causa="E2")))[0]
    assert raro({"tipo": "F2", "lineas": [_una(tipo=0, causa="N2")]}) == ["Va sin IVA como si el cliente fuera de otro país."]
    assert "número de IVA: lo normal es que vaya sin él" in raro(f1(FRANCIA, _una()))[0]
    assert raro({"tipo": "F2", "lineas": [_una(precio=0)]}) == ["El total es cero."] and "está «Rectificar»" in raro(f1(CLIENTE, _una(precio=-100)))[0]
    # y lo que está bien, no
    las_palmas = CLIENTE | {"direccion": "Calle Falsa 3, 35001 Las Palmas"}
    for datos in (f1(CLIENTE, _una()), f1(CLIENTE, _una(tipo=0, causa="E1")), f1(CLIENTE, _una(tipo=0, causa="S2")), f1(FRANCIA, _una(tipo=0, causa="N2")), f1(las_palmas, _una(tipo=0, causa="N2")),
                  f1(FRANCIA | {"nif": "X4RTBPFW4", "particular": True}, _una()), {"tipo": "F2", "lineas": [_una()]}):
        assert raro(datos) == [], datos
    # desde la pantalla: la primera de prueba de una carpeta, también
    Emision(b).ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    sin_iva = {"factura": f1(CLIENTE, _una(tipo=0, causa="N2"))}
    codigo, r = pedir("POST", "/api/emitir/nueva", sin_iva | {"seguro": False})
    assert codigo == 409 and [x.split(":")[0] for x in r["raro"]] == ["Es de prueba", "Va sin IVA como si el cliente fuera de otro país, y Empresa Inventada SL es de España."]
    assert Emision(b).todas() == [] and pedir("GET", "/api/emitir")[1]["de_prueba"] is True
    assert pedir("POST", "/api/emitir/nueva", sin_iva | {"seguro": True})[0] == 200
    codigo, r = pedir("POST", "/api/emitir/nueva", sin_iva | {"seguro": False})  # ya no es la primera
    assert codigo == 409 and len(r["raro"]) == 1
    assert pedir("POST", "/api/emitir/nueva", {"factura": f1(CLIENTE, _una()), "seguro": False})[0] == 200


def test_en_un_negocio_inventado_no_se_avisa_de_las_pruebas(e):
    from facturas.cuentas import preparar
    from facturas.demo import MARCA

    dice = lambda: [(g, x) for g, x in preparar(e.b, 2026, 4)["avisos"] if "es de prueba" in x]  # noqa: E731
    assert not dice() and e.de_prueba()
    e.emitir({"tipo": "F2", "lineas": [_una()]}, HOY)
    (g, x), = dice()
    assert g == "revisa" and "(una factura)" in x and "cuenta en estos impuestos" in x and not [1 for _, y in preparar(e.b, 2026, 3)["avisos"] if "es de prueba" in y]
    e.emitir({"tipo": "F2", "lineas": [_una()]}, HOY)
    assert "(2 facturas)" in dice()[0][1]
    e.b._escribir(MARCA, {"negocio": "bar", "hecho": "2026-12-17"})
    assert not dice() and not e.de_prueba()


def test_un_ajuste_que_no_se_admite_no_deja_sin_guardar_los_demas(b, pedir):  # noqa: F811
    """La pantalla mandaba todas las casillas juntas: rechazada «Producción», ya no se guardaba nada hasta recargar; y con dos pestañas, la segunda pisaba la
    dirección cambiada en la primera."""
    guarda = lambda **a: pedir("POST", "/api/emitir/ajustes", {"ajustes": a})  # noqa: E731
    assert guarda(direccion="Calle Inventada, 1")[0] == 200 and guarda(entorno="produccion")[0] == 409
    assert guarda(plazo="60")[1]["ajustes"]["plazo"] == 60 and guarda(iban="ES00")[0] == 409 and guarda(hosteleria=True)[0] == 200 and guarda(con_iva=["F2", "x"])[0] == 200
    a = Emision(b).ajustes
    assert (a["direccion"], a["plazo"], a["hosteleria"], a["entorno"], a["con_iva"]) == ("Calle Inventada, 1", 60, True, "pruebas", ["F2"])


def test_dos_ajustes_que_llegan_a_la_vez_se_guardan_los_dos(b, pedir):  # noqa: F811
    """La pantalla manda cada casilla por su cuenta: con dos cambiadas casi a la vez, la segunda escribía encima lo que había leído antes de la primera."""
    from concurrent.futures import ThreadPoolExecutor

    guarda = lambda a: pedir("POST", "/api/emitir/ajustes", {"ajustes": a})[0]  # noqa: E731
    for n in range(12):
        quiere = {"direccion": f"Calle Inventada, {n}", "hosteleria": n % 2 == 0, "plazo": str(n + 1), "con_iva": ["F2"] if n % 2 else []}
        with ThreadPoolExecutor(4) as varios:
            assert set(varios.map(guarda, [{k: v} for k, v in quiere.items()])) == {200}
        assert {k: Emision(b).ajustes[k] for k in quiere} == quiere | {"plazo": n + 1}, n


def test_una_linea_sin_concepto_no_se_emite(e):
    """La factura tiene que decir qué se vende, también un tique (arts. 6.1.f y 7.1.e del Reglamento de facturación): el PDF salía con el renglón en blanco. Y
    lo que falta se dice con su línea."""
    for datos, dice in (({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una(), _una("")]}, "concepto de la línea 2"), ({"tipo": "F2", "lineas": [_una("  ")]}, "concepto de la línea 1"),
                        ({"tipo": "F2", "lineas": [_una("Diseño", "")]}, "Falta el precio de «Diseño»"), ({"tipo": "F2", "lineas": [_una("Diseño", "x")]}, "«x» no es un número: mira el precio de «Diseño»"),
                        ({"tipo": "F2", "lineas": [_una("Diseño", cantidad="dos")]}, "mira la cantidad de «Diseño»"), ({"tipo": "F2", "lineas": [_una("Diseño", tipo="")]}, "Falta el IVA de «Diseño»")):
        with pytest.raises(NoSePuede, match=dice):
            e.emitir(datos, HOY)
    assert e.todas() == []


def test_los_libros_llevan_el_dia_en_que_se_expidio_y_el_de_la_operacion(e):
    """El Reglamento del IVA pide las dos fechas si no son la misma (art. 63.3): la de la operación salía como la de expedición, y la suya, vacía. El trimestre
    es el de la operación."""
    from facturas.cuentas import ficheros
    from medicion.libros_casillas import _filas, del_130, del_303

    enero = date(2027, 1, 29)
    e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una()]}, HOY)
    n = e.emitir({"tipo": "F1", "cliente": CLIENTE, "fecha_operacion": "2026-12-28", "retencion": 15, "lineas": [_una("Maquetación", 1000), _una("Ejemplares", "12,5", 4, cantidad=20)]}, enero)["numserie"]
    e.b.guardar_hoja(2026, e.b.hoja(2026) | {"datos": {"epigrafe": "751", "beneficio_anterior": "20000"}})
    _, hechos = ficheros(e.b, 2026, 4)
    c, d = (next(f for f in hechos if f.name.startswith(f"202600000001R{letra}")) for letra in "CD")
    for fichero, hoja in ((c, "EXPEDIDAS"), (d, "INGRESOS")):
        suyas = {(x["Identificación de la Factura Número"], x["Fecha Expedición"].date(), x["Fecha Operación"] and x["Fecha Operación"].date(), x["Autoliquidación Periodo"]) for x in _filas(fichero, hoja)}
        assert suyas == {("F2026-00001", HOY, None, "4T"), (n, enero, date(2026, 12, 28), "4T")}, hoja
    # y la retención de una factura con dos tipos de IVA, en cada línea la suya: toda en la primera daba un 75 %
    retenido = [(x["Base Imponible"], x["Tipo Retención del IRPF"], x["Importe Retenido del IRPF"]) for x in _filas(d, "INGRESOS") if x["Identificación de la Factura Número"] == n]
    assert retenido == [(250, 15, 37.5), (1000, 15, 150)]
    assert del_130(d, 4)["06"] == 187.5 and del_303(c, 4)["07"] == 1100


def test_el_libro_dice_la_misma_clase_de_factura_que_el_registro(e):
    """La rectificativa hecha aquí es R1 (art. 80 de la Ley del IVA) en su registro VERI*FACTU y en el SII, y en el libro salía como R4."""
    from facturas.libros import expedida

    una = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una()]}, HOY)
    tique = e.emitir({"tipo": "F2", "lineas": [_una("Café", 1, 10)]}, HOY)
    e.rectificar(una["numserie"], [_una("Una menos", -50)], hoy=HOY), e.rectificar(tique["numserie"], [_una("Café", -1, 10)], hoy=HOY)
    libro = {x["numero"]: expedida(x, 2026, "751")["factura"] for x in e.ingresos(2026)}
    assert sorted(libro.values()) == ["F1", "F2", "R1", "R5"] and libro == {f["numserie"]: f["tipo"] for f in e.todas()}


def test_la_retencion_se_reparte_al_centimo(e):
    from facturas.libros import expedida

    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "retencion": 15, "lineas": [_una("Tres", "33,333", cantidad=3), _una("Un poco", "19,99", 10, cantidad="0,1"), _una("Exento", "0,35", 0, causa="E1")]}, HOY)
    suyas = [(x["base"], x["retencion"], x.get("ret_tipo")) for x in e.ingresos(2026)]
    assert suyas == [(.35, .05, 15), (2, .3, 15), (100, 15, 15)] and round(sum(x[1] for x in suyas), 2) == f["retencion"]["importe"]
    assert [expedida(x, 2026, "751")["ret_tipo"] for x in e.ingresos(2026)] == [15] * 3  # el que dice la factura, y no el que salga de dividir (de 0,05 entre 0,35, un 14,29)
    e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una()]}, HOY)
    assert [(x["retencion"], "ret_tipo" in x) for x in e.ingresos(2026) if x["numero"] == "F2026-00002"] == [(0, False)]


def test_al_rectificar_solo_se_propone_lo_que_queda(e):
    """La misma factura se podía rectificar entera dos veces sin que nada lo dijera: la segunda volvía a restar su IVA."""
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "retencion": 15, "lineas": [_una("Mesa", 100, cantidad=3), _una("Portes", 20), _una("Libro", 50, 4)]}, HOY)["numserie"]
    assert e.rectificadas() == {} and e.sin_rectificar(f)["por"] == [] and e.sin_rectificar("F2026-99999") is None
    r1 = e.rectificar(f, [_una("Mesa", 100, cantidad=-1)], hoy=HOY)["numserie"]  # se devuelve una de las tres
    lineas = lambda q: [(l["concepto"], l["cantidad"], l["precio"], l["tipo"]) for l in q["lineas"]]  # noqa: E731
    q = e.rectificadas()[f]
    assert q["por"] == [r1] and lineas(q) == [("Mesa", 2, 100, 21), ("Portes", 1, 20, 21), ("Libro", 1, 50, 4)] and q["total"] == 318.2
    r2 = e.rectificar(f, [_una("Rebaja", -15)], hoy=HOY)["numserie"]  # lo que no casa con ninguna línea junta las de su IVA
    assert lineas(e.rectificadas()[f]) == [("Libro", 1, 50, 4), (f"Lo que queda de la {f}", 1, 205, 21)]
    e.rectificar(r2, [_una("La rebaja era de 10", 5)], hoy=HOY)  # la rectificativa de una rectificativa suya, también cuenta
    q = e.rectificadas()[f]
    assert [(x["tipo"], x["base"], x["cuota"]) for x in q["desglose"]] == [(4, 50, 2), (21, 210, 44.1)] and len(q["por"]) == 3
    raro = lambda precio, tipo=21: e.raro(e.calcular(e.de_rectificativa(f, [_una("Otra", precio, tipo)]), HOY))  # noqa: E731
    assert raro(-210) == [] and raro(-300)[0].startswith(f"La {f} ya está rectificada por la {r1} y la ") and "(439,20 €)" in raro(-300)[0]
    g = e.emitir({"tipo": "F2", "lineas": [_una()]}, HOY)["numserie"]
    assert e.raro(e.calcular(e.de_rectificativa(g, [_una("Todo y más", -101)]), HOY)) == ["Con esta se devuelve más de lo que se facturó (121,00 €)."]
    e.rectificar(g, [_una("Mesa", -100)], hoy=HOY)
    assert e.rectificadas()[g]["lineas"] == [] and e.rectificadas()[g]["total"] == 0


@pytest.mark.parametrize("recargo", (False, True))
def test_precios_con_el_iva_dentro(e, recargo):
    """100 € con el IVA incluido no se podían cobrar: 82,64 daba 99,99 € y 82,65, 100,01. El total es justo lo escrito, la base sale de dividir y la cuota es
    lo que falta, a un céntimo como mucho de la de siempre. Lo que se guarda es una factura como las demás."""
    cliente = {"nombre": "Tienda Inventada", "nif": "00000023T", "direccion": "Calle Ficticia, 2, 28001 Madrid", "recargo": recargo}
    con = lambda *lineas, **k: e.calcular({"tipo": "F1", "cliente": cliente, "con_iva": True, "lineas": [*lineas], **k}, HOY)  # noqa: E731
    for n in range(1, 201):
        for tipo in (21, 10, 4):
            f = con(_una(precio=n, tipo=tipo))
            (x,), (l,) = f["desglose"], f["lineas"]
            assert f["total"] == n and abs(x["cuota"] - x["base"] * tipo / 100) < .0151 and l["importe"] == x["base"] == round(l["cantidad"] * l["precio"], 2), (n, tipo)
    f = con(_una("Tres", "10", cantidad=3), _una("Uno", "33,33"), _una("Otro", "33,33"), _una("Libro", "9,99", 4), _una("Exento", 7, 0, causa="E1"))
    assert f["total"] == 113.65 and "con_iva" not in f and [round(sum(l["importe"] for l in f["lineas"] if l["tipo"] == x["tipo"]), 2) == x["base"] for x in f["desglose"]] == [True] * 3
    if not recargo:
        assert con(_una(precio=100))["desglose"] == [{"tipo": 21, "base": 82.64, "cuota": 17.36}] and [l["precio"] for l in f["lineas"][:2]] == [8.264, 27.55]
        assert con(_una(precio=121), retencion=15)["a_pagar"] == 106
        # y al devolverla entera no queda un céntimo suelto, aunque la pantalla la proponga con el precio sin IVA
        t = e.emitir({"tipo": "F2", "con_iva": True, "lineas": [_una(precio=100)]}, HOY)
        r = e.rectificar(t["numserie"], [_una(precio=-82.64)], hoy=HOY)
        assert (r["total"], r["cuota"]) == (-100, -17.36) and e.rectificadas()[t["numserie"]]["total"] == 0
        xml = e.pendientes()[0]["xml"]
        assert "<sf:CuotaRepercutida>17.36</sf:CuotaRepercutida>" in xml and "<sf:ImporteTotal>100.00</sf:ImporteTotal>" in xml


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
def test_la_pantalla_suma_como_el_programa_tambien_con_el_iva_dentro(e, tmp_path):
    import json
    import random

    r, casos, dichos = random.Random(7), [], []
    eur = lambda n: f"{n:,.2f}".translate(str.maketrans(",.", ".,"))  # noqa: E731
    tienda = {"nombre": "Tienda Inventada", "nif": "00000023T", "direccion": "Calle Ficticia, 2, 28001 Madrid"}
    for _ in range(150):
        recargo, con_iva = r.random() < .3, r.random() < .7
        lineas = [_una(cantidad=r.choice([1, 2, 3, .5, 1.25]), precio=r.choice([round(r.random() * 300, 2), 10, 100, 9.99, 33.333]), tipo=r.choice([21, 21, 10, 4])) for _ in range(r.choice([1, 1, 2, 4]))]
        f = e.calcular({"tipo": "F1", "cliente": tienda | {"recargo": recargo}, "con_iva": con_iva, "lineas": lineas}, HOY)
        casos.append({"recargo": recargo, "con_iva": con_iva, "f": f, "lineas": [{k: str(v).replace(".", ",") if k in ("precio", "cantidad") else str(v) for k, v in l.items()} for l in lineas]})
        dichos.append(f"{eur(f['total'])} €")
    t = e.emitir({"tipo": "F2", "con_iva": True, "lineas": [_una(precio=100)]}, HOY)  # y al rectificarla entera
    guion = _suma_de_la_pantalla(tmp_path, """
const { casos, f } = JSON.parse(require('fs').readFileSync(0, 'utf8')), sale = [];
for (const c of casos) {
  cosas.nueva.recargo.checked = c.recargo;
  cosas.nueva.con_iva.checked = c.con_iva;
  cosas.lineas.children = c.lineas.map(linea);
  sumar();
  sale.push(dicho.split('€')[0] + '€');
}
empezarRectificar(f);
console.log(JSON.stringify([...sale, dicho, casos.map(c => conSuIva(c.f))]));
""")
    *salen, otras = json.loads(subprocess.run(["node", str(guion)], input=json.dumps({"casos": casos, "f": t}), capture_output=True, text=True, check=True).stdout)
    assert salen[:-1] == dichos and salen[-1] == "-100,00 € total con IVA (-17,36 € de IVA)"
    for c, lineas in zip(casos, otras):  # «Hacer otra igual», con los precios otra vez con su IVA: suma lo mismo
        otra = e.calcular({"tipo": "F1", "cliente": tienda | {"recargo": c["recargo"]}, "con_iva": True, "lineas": lineas}, HOY)
        assert otra["total"] == c["f"]["total"], c


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
def test_la_pantalla_suma_como_el_programa_al_rectificar(e, tmp_path):
    """Con lo que queda de cada factura, entera o a trozos, con recargo, retención, por la ventanilla única o con el IVA dentro de los precios."""
    import json
    import random

    r, casos, dichos = random.Random(11), [], []
    eur = lambda n: f"{n + 0.0:,.2f}".translate(str.maketrans(",.", ".,"))  # noqa: E731
    como = lambda v: f"{v:.8f}".rstrip("0").rstrip(".").replace(".", ",")  # noqa: E731
    una = lambda tipos, signo=1: _una(cantidad=r.choice([1, 2, 1.25, .333]), precio=signo * r.choice([round(r.random() * 300, 2), 9.99, 33.333, .01]), tipo=r.choice(tipos))  # noqa: E731
    marie, tienda = {"nombre": "Marie Inventée", "nif": "AB12", "pais": "FR", "direccion": "Rue 1, Paris"}, {"nombre": "Tienda Inventada", "nif": "00000023T", "direccion": "Calle Ficticia, 2, 28001 Madrid"}
    for i in range(24):
        tipos = (20, 10, 5.5) if i % 4 == 0 else (21, 10, 4)
        de = {"cliente": marie, "oss": {"clase": "bienes", "pais": "FR"}} if i % 4 == 0 else {"cliente": tienda | {"recargo": i % 4 == 1}, "retencion": r.choice([0, 15])}
        f = e.emitir({"tipo": "F1", "con_iva": r.random() < .5, "lineas": [una(tipos) for _ in range(r.choice([1, 2, 4]))], **de}, HOY)
        while (queda := e.sin_rectificar(f["numserie"]))["lineas"] and len(queda["por"]) < 3:
            lineas = [{**l, "precio": -l["precio"]} for l in queda["lineas"]] if r.random() < .5 else [una([x["tipo"] for x in f["desglose"]], -.1)]
            g = e.rectificar(f["numserie"], lineas, hoy=HOY, con_iva=(con_iva := r.random() < .3))
            casos.append({"f": f, "queda": queda["desglose"], "con_iva": con_iva, "lineas": [{"cantidad": como(l["cantidad"]), "precio": como(l["precio"]), "tipo": str(l["tipo"])} for l in lineas]})
            iva, recargo, retenido = (round(sum(n), 2) for n in ((x["cuota"] for x in g["desglose"]), (x.get("cuota_recargo", 0) for x in g["desglose"]), [(g.get("retencion") or {}).get("importe", 0)]))
            total = round(g["total"] + g.get("iva_oss", 0), 2)
            dichos.append(f"{eur(total)} € total con IVA ({eur(iva)} € de IVA{f' y {eur(recargo)} € de recargo' if recargo else ''})"
                          + (f"; con la retención de {eur(retenido)} €, a pagar {eur(round(total - retenido, 2))} €" if retenido else ""))
    guion = _suma_de_la_pantalla(tmp_path, """
console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0, 'utf8')).map(c => {
  rectifica = { cliente: c.f.destinatario, retencion: c.f.retencion ? c.f.retencion.tipo : 0, queda: c.queda };
  cosas.nueva.con_iva.checked = c.con_iva;
  cosas.lineas.children = c.lineas.map(linea);
  sumar();
  return dicho;
})));
""")
    assert len(casos) > 40 and json.loads(subprocess.run(["node", str(guion)], input=json.dumps(casos), capture_output=True, text=True, check=True).stdout) == dichos


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
def test_intro_no_emite(tmp_path):
    """Intro en cualquier casilla emitía la factura a medias, y no tiene vuelta atrás: pasa a la siguiente y, desde la última línea, añade otra."""
    import json
    import re

    from facturas import emitir

    guion = tmp_path / "intro.js"
    guion.write_text(re.search(r"^function introPasa\(.*?^}\n", (Path(emitir.__file__).parent / "web/emitir.js").read_text(encoding="utf-8"), re.M | re.S)[0] + """
let foco = null, oye, añadidas = 0;
const casilla = (nombre, fila, value = '') => ({ nombre, value, type: 'text', offsetParent: {}, matches: s => s === 'input, select', closest: () => fila || null, focus() { foco = this; }, select() {} });
const fila = (...valores) => { const tr = { contains: x => tr.suyas.includes(x), querySelectorAll: () => tr.suyas.slice(0, 2) }; tr.suyas = ['concepto', 'precio', 'tipo'].map((n, i) => casilla(n, tr, valores[i])); return tr; };
const cliente = casilla('cliente'), una = fila('Diseño', '120', '21'), otra = fila('', '', '21'), filas = [una, otra];
const formulario = { addEventListener: (que, f) => { oye = f; }, querySelectorAll: () => [cliente, ...filas.flatMap(tr => tr.suyas)] };
introPasa(formulario, { get lastElementChild() { return filas.at(-1); } }, { click: () => { añadidas++; } });
const intro = x => { let parado = false; foco = x; oye({ key: 'Enter', target: x, preventDefault: () => { parado = true; } }); return [parado, foco.nombre, añadidas]; };
const dice = [intro(cliente), intro(una.suyas[1]), intro(una.suyas[2]), intro(otra.suyas[2])];
otra.suyas[0].value = 'Otra cosa';
console.log(JSON.stringify([...dice, intro(otra.suyas[2])]));
""", encoding="utf-8")
    dice = json.loads(subprocess.run(["node", str(guion)], capture_output=True, text=True, check=True).stdout)
    assert dice == [[True, "concepto", 0], [True, "tipo", 0], [True, "concepto", 0], [True, "tipo", 0], [True, "tipo", 1]]  # la última, vacía, no añade nada


def test_un_particular_de_otro_pais_de_la_ue_va_con_su_documento(e):
    """Un servicio hecho aquí a un particular francés lleva el IVA de aquí: pedía su número de IVA, que no tiene, y como tique no puede pasar de 400 €."""
    from facturas.cuentas import preparar

    claire = {"nombre": "Claire Imaginaire", "nif": "X4RTBPFW4", "pais": "FR", "direccion": "3 Rue Vide, 33000 Bordeaux"}
    with pytest.raises(NoSePuede, match="Si el cliente es un particular, márcalo"):
        e.emitir({"tipo": "F1", "cliente": claire, "lineas": [_una("Retrato de familia", 600)]}, HOY)
    f = e.emitir({"tipo": "F1", "cliente": claire | {"particular": True}, "lineas": [_una("Retrato de familia", 600)]}, HOY)
    assert f["total"] == 726 and "<sf:CodigoPais>FR</sf:CodigoPais><sf:IDType>04</sf:IDType><sf:ID>X4RTBPFW4</sf:ID>" in e.pendientes()[-1]["xml"]
    with pytest.raises(NoSePuede, match="con su número de IVA"):
        e.emitir({"tipo": "F1", "cliente": claire | {"particular": True}, "lineas": [_una(tipo=0, causa="E5")]}, HOY)
    # lo que no va aquí (una casa de allí) no es un servicio a una empresa: ni a la 59 del 303 ni al 349
    e.emitir({"tipo": "F1", "cliente": claire | {"particular": True}, "lineas": [_una("Reforma de su casa de Burdeos", 1000, 0, causa="N2")]}, HOY)
    p = preparar(e.b, 2026, 4)
    assert (p["modelos"][-1][0]["120"], p["modelos"][-1][0].get("59", 0)) == (1000, 0) and p["m349"].operadores == []
    r = e.rectificar(f["numserie"], [_una("Rebaja", -100)], hoy=HOY)
    assert r["destinatario"]["particular"] is True and r["total"] == -121
    # y si el documento parece un número de IVA (el NIF de un portugués), tampoco lo es en ningún sitio
    from facturas import anual, libros, sii

    x = {"nif": "PT123456789", "nombre": "João Inventado", "pais": "PT", "base": 4000, "tipo": 21, "cuota": 840, "t": 4, "numero": "F1", "fecha": "2026-12-17", "retencion": 0, "hasta": "", "ingreso": 4000}
    dice = lambda x: (libros.expedida(x, 2026, "")["nif_tipo"], dict(sii.identidad(x["nif"], x["pais"], x.get("particular"))[1])["IDType"], anual._con_quien(x, "B")["operador"])  # noqa: E731
    assert dice(x | {"particular": True}) == ("04", "04", "") and dice(x) == ("02", "02", "PT123456789")
    # cuenta para el límite de 10.000 €, aunque su documento empiece por dos letras como un número de IVA
    e.emitir({"tipo": "F1", "cliente": {"nombre": "Paolo Inventato", "nif": "CA00000AA", "pais": "IT", "direccion": "Via Falsa 1, Roma", "particular": True}, "lineas": [_una("Mueble a medida", 10_000)]}, HOY)
    assert any("pasan de 10.000 €" in x and "F2026-00003" in x for _, x in preparar(e.b, 2026, 4)["avisos"])


def test_el_pdf_de_una_anulada_lo_dice(e, tmp_path):
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una(f"Artículo {i}", 1) for i in range(60)]}, HOY)
    antes = _texto(e.pdf(f["numserie"]), tmp_path)
    e.anular(f["numserie"])
    pdf = e.pdf(f["numserie"])
    assert "ANULADA" not in antes and "ANULADA" in _texto(pdf, tmp_path) and pdf.count(b"(ANULADA)") == 3 and b"/Count 2" in pdf  # en las dos hojas, y encima del título
    with e.b._db() as db:  # si la AEAT rechaza la anulación, sigue siendo buena
        db.execute("UPDATE registros SET estado = 'Incorrecto' WHERE clase = 'anulacion'")
    assert b"ANULADA" not in e.pdf(f["numserie"])


def test_sin_iva_a_una_empresa_de_la_ue_la_factura_lleva_el_numero_de_iva(e, tmp_path):
    """El de quien vende es su NIF con ES delante: es el que mira el cliente en VIES (art. 6.1.d del Reglamento de facturación)."""
    e.ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    n = e.emitir({"tipo": "F1", "cliente": FRANCIA, "lineas": [_una(tipo=0, causa="E5")]}, HOY)["numserie"]
    m = e.emitir({"tipo": "F1", "cliente": FRANCIA, "lineas": [_una()]}, HOY)["numserie"]
    assert "NIF ES00000001R" in _texto(e.pdf(n), tmp_path) and "NIF 00000001R" in _texto(e.pdf(m), tmp_path)
    assert e.factura(n)["expedida_por"]["nif"] == "00000001R" and ">00000001R</TaxIdentificationNumber>" in e.facturae(n, firmar=False).decode()


def test_lo_emitido_se_encuentra_desde_cualquier_pantalla(b, pedir):  # noqa: F811
    from facturas.presupuestos import Presupuestos

    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    n = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una()]})["numserie"]
    t = e.emitir({"tipo": "F2", "lineas": [_una()]})["numserie"]
    e.anular(t)
    p = Presupuestos(b).crear({"tipo": "F1", "cliente": {"nombre": "Cafetería Nueva"}, "lineas": [_una()]})
    codigo, r = pedir("GET", "/api/emitidas")
    hoy = date.today().isoformat()
    assert codigo == 200 and r["emitidas"] == [
        {"numero": t, "fecha": hoy, "cliente": "", "nif": "", "total": 121, "que": "anulada"},
        {"numero": n, "fecha": hoy, "cliente": CLIENTE["nombre"], "nif": CLIENTE["nif"], "total": 121, "que": ""},
        {"numero": p, "fecha": hoy, "cliente": "Cafetería Nueva", "nif": "", "total": 121, "que": "presupuesto pendiente"}]


def _apuntadas(b, año, **trimestres):  # noqa: F811
    """Escribe en «Ingresos» las ventas de otro programa: `t3=[…]`."""
    vacia, hoja = dict.fromkeys(("fecha", "numero", "hasta", "nif", "nombre", "base", "tipo", "cuota", "retencion"), ""), b.hoja(año)
    b.guardar_hoja(año, hoja | {"version": hoja["version"] + 1, "ingresos": {t[1:]: [vacia | x for x in xs] for t, xs in trimestres.items()}})


def test_rectificar_una_factura_hecha_con_otro_programa(e, tmp_path):
    """Con el otro programa ya no se podía, y con este solo se rectificaba lo emitido aquí: un abono salía como una factura en negativo, sin decir cuál corrige (art. 15
    del Reglamento de facturación). Se dice su número y su día y, si está en «Ingresos», sale con lo que le queda."""
    juan, ingles = {"nif": "B00000026", "nombre": "Juan Inventado SL"}, {"nif": "GB123456789", "nombre": "Imaginary Shoes Ltd"}
    _apuntadas(e.b, 2025, t2=[{"fecha": "2025-05-02", "numero": "7", **juan, "base": "10", "tipo": "21", "cuota": "2,1"}])  # cada año, otra vez desde el 1
    _apuntadas(e.b, 2026, t2=[{"fecha": "2026-05-02", "numero": "7", **juan, "base": "82,65", "tipo": "21", "cuota": "17,35"}, {"fecha": "2026-05-03", "numero": "8", **ingles, "base": "50", "tipo": "0", "cuota": "", "causa": "N2"}],
               t3=[{"fecha": "2026-08-31", "numero": "F26-007", **juan, "base": "1.000", "tipo": "21", "cuota": "210", "retencion": "150"},
                   {"fecha": "2026-08-31", "numero": "F26-007", **juan, "base": "200", "tipo": "10", "cuota": "20", "retencion": "30"},
                   # lo que no se puede rectificar así: tiques sin NIF, lo que ya resta, la ventanilla única y el recargo del tabaco
                   {"fecha": "2026-08-31", "numero": "T1", "hasta": "T9", "base": "10", "tipo": "21", "cuota": "2,1"}, {"fecha": "2026-08-31", "numero": "F26-008", **juan, "base": "-10", "tipo": "21", "cuota": "-2,1"},
                   {"fecha": "2026-08-31", "numero": "F26-009", **juan, "base": "10", "tipo": "0", "cuota": "", "causa": "OSS"}, {"fecha": "2026-08-31", "numero": "F26-010", **juan, "base": "10", "tipo": "21", "cuota": "2,1", "recargo": "0,18"}])
    hay = {(f["numserie"], f["fecha"]): f for f in e.de_otro_programa(hoy=HOY)}
    assert [*hay] == [("F26-007", "2026-08-31"), ("8", "2026-05-03"), ("7", "2026-05-02"), ("7", "2025-05-02")]
    f = hay["F26-007", "2026-08-31"]
    assert (f["total"], f["retencion"], f["destinatario"]["pais"]) == (1430, {"tipo": 15, "importe": 180}, "ES") and hay["8", "2026-05-03"]["destinatario"]["pais"] == "GB"
    assert [(l["concepto"], l["precio"], l["tipo"]) for l in f["queda"]["lineas"]] == [("Abono de la F26-007", 200, 10), ("Abono de la F26-007", 1000, 21)] and f["queda"]["facturado"] == 1430
    cliente = juan | {"direccion": "Calle Ficticia, 2, 28001 Madrid"}
    de = lambda numero, fecha, *lineas, **k: e.de_rectificativa_de_otro({"tipo": "F1", "cliente": cliente, "lineas": [*lineas], "rectifica": {"numserie": numero, "fecha": fecha}, **k})  # noqa: E731
    raro = lambda *x, **k: e.raro(e.calcular(de(*x, **k), HOY))  # noqa: E731
    r = e.emitir(de("F26-007", "2026-08-31", _una("Rebaja acordada", -100), retencion="15"), HOY)
    assert (r["numserie"], r["tipo"], r["total"], r["retencion"]["importe"], r["descripcion"]) == ("R2026-00001", "R1", -121, -15, "Rectifica la F26-007")
    xml = e.pendientes()[-1]["xml"]
    assert "<sf:IDFacturaRectificada><sf:IDEmisorFactura>00000001R</sf:IDEmisorFactura><sf:NumSerieFactura>F26-007</sf:NumSerieFactura><sf:FechaExpedicionFactura>31-08-2026</sf:FechaExpedicionFactura>" in xml
    assert "Rectifica la F26-007 del 31/08/2026" in _texto(e.pdf("R2026-00001"), tmp_path) and [x["rectifica"] for x in e.ingresos(2026)] == ["2026-08-31"]
    # lo que queda, y lo que se pregunta
    queda = e.sin_rectificar("F26-007", "2026-08-31", HOY)
    assert queda["por"] == ["R2026-00001"] and [(l["concepto"], l["precio"]) for l in queda["lineas"]] == [("Abono de la F26-007", 200), ("Lo que queda de la F26-007", 900)]
    assert raro("F26-007", "2026-08-31", _una(precio=-900), _una(precio=-200, tipo=10)) == [] and "ya está rectificada por la R2026-00001, y con esta se devuelve más" in raro("F26-007", "2026-08-31", _una(precio=-1200))[0]
    assert raro("F26-007", "2026-08-31", _una(precio=20)) == ["Con esta se cobran 24,20 € más: lo que se devuelve o se rebaja va en negativo."]
    assert "no está entre las ventas apuntadas" in raro("F26-077", "2026-08-31", _una(precio=-1))[0]
    # la 7 de cada año es otra; y devuelta entera, no queda el céntimo que le puso el otro programa
    r = e.emitir(de("7", "2026-05-02", _una(precio="-82,65")), HOY)
    assert (r["total"], r["cuota"]) == (-100, -17.35) and [(f["fecha"], f["queda"]["total"]) for f in e.de_otro_programa(hoy=HOY) if f["numserie"] == "7"] == [("2026-05-02", 0), ("2025-05-02", 12.1)]
    assert e.sin_rectificar("7", "2025-05-02", HOY)["facturado"] == 12.1 and e.sin_rectificar("7", "2024-05-02", HOY) is None
    # lo que falta por decir
    for datos, dice in ((("", "2026-08-31"), "Escribe el número"), (("X1", ""), "Escribe el día en que se hizo la X1"), (("X1", "2026-12-18"), "posterior a hoy"), (("R2026-00001", "2026-12-17"), "está hecha con este programa")):
        with pytest.raises(NoSePuede, match=dice):
            e.calcular(de(*datos, _una(precio=-1)), HOY)
    with pytest.raises(NoSePuede, match="domicilio"):
        de("X1", "2026-08-31", _una(precio=-1), cliente=juan)
    # un tique, sin cliente; la segunda vez, se dice
    t = de("T-00231", "2026-06-03", _una("Camiseta", "-19,95"), tipo="F2", con_iva=True)
    assert e.emitir(t, HOY)["tipo"] == "R5" and e.todas()[0]["total"] == -19.95 and e.raro(e.calcular(t, HOY)) == ["La T-00231 ya está rectificada por la RT2026-00001."]
    # y la rectificativa se rectifica como cualquier otra, sin preguntar por qué cobra
    otra = e.calcular(e.de_rectificativa("R2026-00001", [_una("La rebaja era de 50", 50)]), HOY)
    assert e.raro(otra) == [] and e.comprobar_cadena() == []


def test_la_numeracion_sigue_a_la_del_otro_programa(e):
    """Quien venía de un programa que también numeraba F2026-00001 repetía los números: la primera de aquí sigue a la última apuntada, y se dice antes de hacerla."""
    una = {"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 21}]}
    assert e.raro(e.calcular(una, HOY)) == []
    venta = {"fecha": "2026-10-05", "nif": "B00000018", "nombre": "Empresa Inventada SL", "base": "100", "tipo": "21", "cuota": "21"}
    _apuntadas(e.b, 2026, t4=[*(venta | {"numero": n} for n in ("F2026-00007", "F2026/12", "2026-F-00099", "F2025-00400", "T-3")), venta | {"numero": "T2026-0001", "hasta": "T2026-0040"}])
    assert e.raro(e.calcular(una, HOY)) == ["Llevará el número F2026-00013: sigue a la F2026/12, que está apuntada en «Ingresos»."]
    assert [e.emitir(una, HOY)["numserie"] for _ in range(2)] == ["F2026-00013", "F2026-00014"] and e.raro(e.calcular(una, HOY)) == []  # ya se sabe por cuál va
    assert e.emitir({"tipo": "F2", "lineas": [{"concepto": "Menú", "precio": 12, "tipo": 10}]}, HOY)["numserie"] == "T2026-00041"
    assert e.rectificar("F2026-00013", [{"concepto": "Cosa", "precio": -10, "tipo": 21}], hoy=HOY)["numserie"] == "R2026-00001"


def test_la_de_otro_programa_puede_llevar_el_mismo_numero_que_una_de_aqui(e):
    """Los dos numeran «F2026-00001», y sus libros se traen después de emitir aquí: se distinguen por el día. Si no, lo que se devuelve de la del otro programa se le
    quitaba a la de aquí."""
    from facturas import cobros

    assert e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una()]}, HOY)["numserie"] == "F2026-00001"
    _apuntadas(e.b, 2026, t1=[{"fecha": "2026-03-02", "numero": "F2026-00001", "nif": "B00000026", "nombre": "Juan Inventado SL", "base": "500", "tipo": "21", "cuota": "105"}])
    de = lambda fecha, precio: e.de_rectificativa_de_otro({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una(precio=precio)], "rectifica": {"numserie": "F2026-00001", "fecha": fecha}})  # noqa: E731
    with pytest.raises(NoSePuede, match="está hecha con este programa"):
        de("2026-12-17", -10)
    e.emitir(de("2026-03-02", -200), HOY)
    assert e.rectificadas() == {} and [(f["numserie"], f["queda"]["total"]) for f in e.de_otro_programa(hoy=HOY)] == [("F2026-00001", 363)]
    assert "más de lo que se facturó (605,00 €)" in e.raro(e.calcular(de("2026-03-02", -400), HOY))[0] and [x["rectifica"] for x in e.ingresos(2026) if x.get("rectifica")] == ["2026-03-02"]
    assert [(f["id"], f["total"]) for f in cobros.facturas(e.b)] == [("F2026-00001", 121)]
    e.anular("F2026-00001")  # no tiene ninguna rectificativa
    assert [f["anulada"] for f in e.todas()] == [False, True]


def test_el_numero_de_otro_programa_cabe_en_todos_los_formatos(e, tmp_path):
    """Los de aquí son siempre «F2026-00001»: uno sin guion dejaba la rectificativa sin Facturae, y uno largo se salía del PDF y de las 20 letras que admiten Facturae y
    TicketBAI."""
    import re

    from facturas import emitir, facturae, ticketbai
    from tests.test_facturae import valida

    for numero, partes in (("F2026-00001", ("F2026", "00001")), ("A-26-7", ("A-26", "7")), ("F26007", ("", "F26007")), ("F26-", ("", "F26-")), ("X" * 30, ("X" * 10, "X" * 20))):
        assert facturae._serie_y_numero(numero) == ticketbai._serie_numero(numero) == partes, numero
    e.ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    cliente = CLIENTE | {"direccion": "Calle Ficticia, 2, 28002 Madrid"}
    for numero in ("F26007", "SERIE/LARGA/2026/0001-000000000000000000000123456789012345"):
        r = e.emitir(e.de_rectificativa_de_otro({"tipo": "F1", "cliente": cliente, "lineas": [_una(precio=-1)], "rectifica": {"numserie": numero, "fecha": "2026-08-31"}}), HOY)
        pdf = e.pdf(r["numserie"])
        escrito = [(float(x), int(tam), s) for tam, x, s in re.findall(r"BT /F1 (\d+) Tf ([\d.]+) [\d.]+ Td \((.*?)\) Tj", pdf.decode("latin-1"))]
        assert numero in "".join(s for x, _, s in escrito if x == 360) and all(x + emitir._ancho(s, tam) < 595 for x, tam, s in escrito if x == 360)
        xml = e.facturae(r["numserie"], firmar=False)
        assert "<InvoiceSeriesCode></InvoiceSeriesCode>" not in xml.decode()
        if shutil.which("xmllint"):
            valida(xml, tmp_path)


def test_una_rectificativa_a_cero_se_pregunta(e):
    n = e.emitir({"tipo": "F2", "lineas": [_una()]}, HOY)["numserie"]
    raro = lambda precio: e.raro(e.calcular(e.de_rectificativa(n, [_una("Mesa", precio)]), HOY))  # noqa: E731
    assert raro(0) == ["El total es cero."] and raro(10) == ["Con esta se cobran 12,10 € más: lo que se devuelve o se rebaja va en negativo."] and raro(-10) == []


def test_de_un_cliente_de_fuera_sin_causa_no_se_sabe_el_iva(e):
    """De una venta a mano al 0 % que no dice por qué se entiende que está exenta (art. 20); de un cliente de otro país de la UE no: así salía su siguiente factura, sin
    preguntar y sin ir al 349."""
    from facturas.pantalla import _clientes

    suyo = {"nif": "PT123456789", "nombre": "Papelaria", "tipo": "0"}
    assert _clientes([], [], [], [suyo])[0]["iva"] == "" and _clientes([], [], [], [suyo | {"causa": "N2"}])[0]["iva"] == "0:N2"
    assert _clientes([], [], [], [suyo | {"nif": "B00000026"}])[0]["iva"] == "0:E1"
    # y la rectificativa de una de otro programa dice el domicilio de su cliente
    e.emitir(e.de_rectificativa_de_otro({"tipo": "F1", "cliente": CLIENTE, "lineas": [_una(precio=-1)], "rectifica": {"numserie": "F26-1", "fecha": "2026-08-31"}}), HOY)
    assert [(c["nif"], c["direccion"]) for c in _clientes(e.todas(), [], [])] == [(CLIENTE["nif"], CLIENTE["direccion"])]


def test_sin_el_certificado_abierto_no_se_llama_a_hacienda(tmp_path, monkeypatch):
    """La hora de la AEAT se pregunta al abrir el certificado y cada hora mientras lo está, y así lo dice `docs/datos-y-privacidad.md`. Se preguntaba al abrir cualquier carpeta, también la de
    quien no emite nada y la de un ejemplo, donde pone que no sale nada del ordenador."""
    import threading
    import time

    from facturas.emitir import Enviador

    class Fin(Exception):
        pass

    hilos, preguntas, vueltas = [], [], []

    def duerme(_):
        vueltas.append(1)
        if len(vueltas) % 5 == 0:
            raise Fin
    monkeypatch.setattr(threading, "Thread", lambda target, daemon: hilos.append(target) or type("Hilo", (), {"start": lambda yo: None})())
    monkeypatch.setattr(time, "sleep", duerme)
    x = Enviador(Bandeja(tmp_path), desfase=lambda entorno: preguntas.append(entorno))
    x.vigilar()
    with pytest.raises(Fin):
        hilos[0]()
    assert not preguntas
    x.ctx = object()  # abierto
    with pytest.raises(Fin):
        hilos[0]()
    assert preguntas == ["pruebas"]  # una vez, y otra al cabo de una hora
