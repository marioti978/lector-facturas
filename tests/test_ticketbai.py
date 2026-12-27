"""TicketBAI de Gipuzkoa: código TicketBAI y QR con su CRC-8 (los ejemplos del anexo V), el fichero de alta según el esquema 1.2.2 y su
firma XAdES (comprobada con xmlsec1), y el encadenamiento con la firma de la anterior."""

import shutil
import subprocess
from datetime import date
from pathlib import Path
from urllib.parse import quote

import pytest

from facturas import ticketbai as tb
from facturas.bandeja import Bandeja
from facturas.emitir import Emision

RAIZ = Path(__file__).parent.parent
HOY = date(2026, 12, 17)
CLIENTE = {"nombre": "Empresa Inventada SL", "nif": "B00000018", "direccion": "Calle Ficticia 2, 20001 Donostia"}
SOFTWARE = {"licencia": "TBAIGIPRE00000000000", "nif": "00000002W", "nombre": "Asiento", "version": "0.2"}
herramientas = pytest.mark.skipif(not all(shutil.which(p) for p in ("openssl", "xmllint", "xmlsec1")), reason="hacen falta openssl, xmllint y xmlsec1")


def test_codigo_y_qr_del_anexo_v():
    assert tb.crc8("TBAI-44619360G-261020-EzyQEMtxw37Gm-") == "161"
    assert tb.crc8("TBAI-00000006Y-251019-btFpwP8dcLGAF-") == "237"
    assert tb.identificador("00000006Y", "2019-10-25", "btFpwP8dcLGAFxxxxx") == "TBAI-00000006Y-251019-btFpwP8dcLGAF-237"
    # el ejemplo de QR del anexo V, con la dirección de producción
    url = tb.url_qr("gipuzkoa", "TBAI-44619360G-261020-EzyQEMtxw37Gm-161", "TB-2020-F", "419", 1542.75, "produccion")
    assert url == "https://tbai.egoitza.gipuzkoa.eus/qr/?id=TBAI-44619360G-261020-EzyQEMtxw37Gm-161&s=TB-2020-F&nf=419&i=1542.75&cr=182"
    assert len(tb.identificador("00000006Y", "2019-10-25", "btFpwP8dcLGAF")) == 39


@pytest.fixture
def cert(tmp_path):
    c, k = tmp_path / "cert.pem", tmp_path / "clave.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", k, "-out", c, "-days", "2", "-subj",
                    "/C=ES/O=Pruebas, inventadas/CN=BAR DE EJEMPLO", "-passout", "pass:secreta"], check=True, capture_output=True)
    return c, k


@pytest.fixture
def e(tmp_path):
    b = Bandeja(tmp_path / "carpeta")
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    x = Emision(b)
    x.ajustes = {"direccion": "Calle Inventada 1, 20001 Donostia"}
    x.emitir({"tipo": "F1", "cliente": CLIENTE, "fecha_operacion": "2026-12-01", "lineas": [
        {"concepto": "Comida", "cantidad": "10", "precio": "18,5", "tipo": 10}, {"concepto": "Curso", "precio": 9, "tipo": 0, "causa": "E1"}]}, HOY)
    x.emitir({"tipo": "F2", "lineas": [{"concepto": "Café", "precio": 2.5, "tipo": 10}]}, HOY)
    x.rectificar("F2026-00001", [{"concepto": "Devuelto", "precio": -18.5, "tipo": 10}], "Un menú de menos", hoy=HOY)
    x.emitir({"tipo": "F1", "cliente": {"nombre": "Meubles Imaginaires SARL", "nif": "FR05987654321", "pais": "FR", "direccion": "1 rue Inventée, Paris"},
              "lineas": [{"concepto": "Aparador", "precio": 2000, "tipo": 0, "causa": "E5"}]}, HOY)
    return x


def valida(xml, tmp_path):
    f = tmp_path / "tbai.xml"
    f.write_bytes(xml)
    r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", RAIZ / "docs/ticketbai/ticketbaiv1-2-2.xsd", f], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return f


def verifica(f, c):
    r = subprocess.run(["xmlsec1", "--verify", "--trusted-pem", c, "--id-attr:Id", "SignedProperties", "--id-attr:Id", "KeyInfo", f],
                       capture_output=True, text=True)
    return "Verification status: OK" in r.stderr + r.stdout


@herramientas
def test_alta_firmada_y_encadenada(e, cert, tmp_path):
    emisor = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    anterior, idents = None, []
    for f in sorted(e.todas(), key=lambda f: f["numserie"]):
        doc = tb.factura(f, emisor, SOFTWARE, "10:00:00", anterior)
        xml, firma = tb.firmar(doc, *cert, contraseña="secreta")
        fichero = valida(xml, tmp_path)
        assert verifica(fichero, cert[0]), f["numserie"]
        texto = xml.decode()
        assert "https://www.gipuzkoa.eus/ticketbai/sinadura" in texto and "4LDJbY5hqHHHX858s9QV1P8yVGzo6H23P/iNRRv+PnQ=" in texto
        if anterior:  # la huella de la anterior: los 100 primeros caracteres de su firma
            assert f"<SignatureValueFirmaFacturaAnterior>{anterior['firma'][:100]}</SignatureValueFirmaFacturaAnterior>" in texto
        serie, numero = tb._serie_numero(f["numserie"])
        anterior = {"serie": serie, "numero": numero, "fecha": f["fecha"], "firma": firma}
        idents.append(tb.identificador(emisor["nif"], f["fecha"], firma))
        if f["tipo"] == "R1":
            assert "<Codigo>R1</Codigo><Tipo>I</Tipo>" in texto and "<FacturasRectificadasSustituidas>" in texto
        if f["tipo"] == "F2":
            assert "<FacturaSimplificada>S</FacturaSimplificada>" in texto and "<Destinatarios>" not in texto
        if "FR05987654321" in texto:  # cliente de la UE: desglose por tipo de operación, entrega intracomunitaria exenta
            assert "<DesgloseTipoOperacion><Entrega>" in texto and "<CausaExencion>E5</CausaExencion>" in texto
    assert all(len(i) == 39 and i.startswith("TBAI-00000001R-171226-") for i in idents)


@herramientas
def test_firma_del_ejemplo_oficial():
    """El ejemplo firmado de la Hacienda Foral cumple el esquema que se usa aquí (con la copia local de xmldsig)."""
    ejemplo = RAIZ / "docs/ticketbai/TicketBAI_Alta_Faktura__Alta_Factura_02_hurrengoa__sucesiva.xml"
    r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", RAIZ / "docs/ticketbai/ticketbaiv1-2-2.xsd", ejemplo], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_respuesta():
    crudo = ("<TicketBaiResponse><Salida><IdentificadorTBAI>TBAI-1</IdentificadorTBAI><Estado>01</Estado><Descripcion>Rechazado</Descripcion>"
             "<ResultadosValidacion><ResultadoValidacion><Codigo>005</Codigo><Descripcion>Licencia no válida</Descripcion></ResultadoValidacion>"
             "</ResultadosValidacion></Salida></TicketBaiResponse>").encode()
    r = tb.respuesta(crudo)
    assert r["estado"] == "01" and r["errores"] == [("005", "Licencia no válida")]


@herramientas
def test_ficheros_de_todas(e, cert, tmp_path):
    hechos = tb.ficheros(e, tmp_path / "tbai", *cert, "TBAIGIPRE00000000000", contraseña="secreta", software=SOFTWARE)
    assert len(hechos) == 4
    for n, f, ident, qr in hechos:
        valida(f.read_bytes(), tmp_path)
        assert qr.startswith("https://tbai.prep.gipuzkoa.eus/qr/?id=" + quote(ident, safe="")) and "&cr=" in qr  # la firma puede traer «/» o «+»
    # cada uno lleva la huella del anterior
    textos = [f.read_text() for _, f, _, _ in hechos]
    assert "EncadenamientoFacturaAnterior" not in textos[0] and all("EncadenamientoFacturaAnterior" in t for t in textos[1:])


@herramientas
def test_lo_firmado_no_se_vuelve_a_firmar(e, cert, tmp_path):
    uno = tb.ficheros(e, tmp_path / "tbai", *cert, "TBAIGIPRE00000000000", contraseña="secreta", software=SOFTWARE)
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Té", "precio": 2, "tipo": 10}]}, HOY)
    dos = tb.ficheros(e, tmp_path / "tbai", *cert, "TBAIGIPRE00000000000", contraseña="secreta", software=SOFTWARE)
    # los códigos de antes no cambian y la nueva encadena con la firma que ya tenía la última
    assert [x[2] for x in dos[:len(uno)]] == [x[2] for x in uno] and len(dos) == len(uno) + 1


def test_claves_de_regimen():
    base = {"numserie": "F2026-00001", "fecha": "2026-12-17", "tipo": "F2", "lineas": [{"concepto": "X", "cantidad": 1, "precio": 10, "tipo": 21}],
            "desglose": [{"tipo": 21, "base": 10, "cuota": 2.1}], "total": 12.1, "descripcion": "X"}
    emisor = {"nombre": "Tienda", "nif": "00000001R"}
    for regimen, clave in (("", "01"), ("18", "51"), ("20", "52"), ("07", "07")):
        texto = tb.c14n(tb.factura(base | ({"regimen": regimen} if regimen else {}), emisor, SOFTWARE, "10:00:00"))
        assert f"<ClaveRegimenIvaOpTrascendencia>{clave}</ClaveRegimenIvaOpTrascendencia>" in texto
    # criterio de caja: solo lo que lleva IVA; lo exento, como en el régimen general
    exenta = base | {"regimen": "07", "lineas": [{"concepto": "X", "cantidad": 1, "precio": 10, "tipo": 0, "causa": "E1"}],
                     "desglose": [{"tipo": 0, "base": 10, "cuota": 0, "causa": "E1"}], "total": 10}
    texto = tb.c14n(tb.factura(exenta, emisor, SOFTWARE, "10:00:00"))
    assert "<ClaveRegimenIvaOpTrascendencia>01</ClaveRegimenIvaOpTrascendencia>" in texto and ">07<" not in texto
