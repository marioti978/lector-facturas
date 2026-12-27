"""Factura en UBL para la solución pública de la AEAT (SPFE) y sus mensajes: esquemas oficiales, cuentas de la norma europea y
lo que contesta la AEAT (con sus ejemplos publicados). Nada sale del ordenador: la AEAT la hace un servidor falso."""

import email.parser
import email.policy
import shutil
import subprocess
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import pytest

from facturas import spfe
from facturas.bandeja import Bandeja
from facturas.emitir import Emision, NoSePuede

RAIZ = Path(__file__).parent.parent / "docs/spfe"
UBL = RAIZ / "ubl-2.5/maindoc"
HOY = date(2026, 12, 17)
CLIENTE = {
    "nombre": "Empresa Inventada SL",
    "nif": "B00000018",
    "direccion": "Calle Ficticia 2, 28001 Madrid",
}
NS = {"cac": spfe.CAC, "cbc": spfe.CBC}
hay_xmllint = pytest.mark.skipif(
    not shutil.which("xmllint"), reason="hace falta xmllint"
)


@pytest.fixture
def e(tmp_path):
    b = Bandeja(tmp_path / "carpeta")
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    x = Emision(b)
    x.ajustes = {"direccion": "Calle Inventada 1, 17190 Salt"}
    x.emitir(
        {
            "tipo": "F1",
            "cliente": CLIENTE,
            "fecha_operacion": "2026-12-01",
            "lineas": [
                {"concepto": "Comida", "cantidad": "10", "precio": "18,5", "tipo": 10},
                {"concepto": "Vino", "cantidad": 3, "precio": "7,15", "tipo": 21},
                {"concepto": "Curso", "precio": 9, "tipo": 0, "causa": "E1"},
            ],
        },
        HOY,
    )
    x.emitir(
        {
            "tipo": "F1",
            "cliente": {**CLIENTE, "nombre": "Tienda Inventada", "nif": "00000023T", "recargo": True},
            "lineas": [
                {"concepto": "Cajas", "cantidad": 3, "precio": "3,33", "tipo": 21},
                {"concepto": "Cosa", "precio": 5, "tipo": 10},
            ],
        },
        HOY,
    )
    x.rectificar(
        "F2026-00001",
        [{"concepto": "Devuelto", "precio": -18.5, "tipo": 10}],
        "Un menú de menos",
        hoy=HOY,
    )
    x.emitir(
        {
            "tipo": "F1",
            "cliente": CLIENTE,
            "lineas": [
                {"concepto": "Mediación", "precio": 40, "tipo": 0, "causa": "N1"}
            ],
        },
        HOY,
    )
    x.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 2.5, "tipo": 10}]}, HOY)
    return x


def valida(xml, esquema, tmp_path):
    f = tmp_path / "doc.xml"
    f.write_bytes(xml)
    r = subprocess.run(
        ["xmllint", "--nonet", "--noout", "--schema", esquema, f],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr


def cuentas(xml):
    """Las reglas de cálculo de la EN 16931 (BR-CO-10, 13 a 17, BR-27) y las del anexo I que se pueden comprobar aquí."""
    r = ET.fromstring(xml)
    n = lambda e, ruta: float(e.findtext(ruta, namespaces=NS))  # noqa: E731
    lineas = r.findall("cac:InvoiceLine", NS)
    suma = round(sum(n(l, "cbc:LineExtensionAmount") for l in lineas), 2)
    total = r.find("cac:LegalMonetaryTotal", NS)
    assert (
        suma
        == n(total, "cbc:LineExtensionAmount")
        == n(total, "cbc:TaxExclusiveAmount")
    )
    impuestos = r.find("cac:TaxTotal", NS)
    subtotales = impuestos.findall("cac:TaxSubtotal", NS)
    assert round(sum(n(s, "cbc:TaxAmount") for s in subtotales), 2) == n(
        impuestos, "cbc:TaxAmount"
    )
    assert (
        round(n(total, "cbc:TaxExclusiveAmount") + n(impuestos, "cbc:TaxAmount"), 2)
        == n(total, "cbc:TaxInclusiveAmount")
        == n(total, "cbc:PayableAmount")
    )
    for s in subtotales:
        tipo = float(s.findtext("cac:TaxCategory/cbc:Percent", "0", NS))  # lo no sujeto, sin tipo: cuota 0
        assert round(n(s, "cbc:TaxableAmount") * tipo / 100, 2) == n(s, "cbc:TaxAmount")
    for l in lineas:
        assert n(l, "cac:Price/cbc:PriceAmount") >= 0
        assert round(
            n(l, "cbc:InvoicedQuantity") * n(l, "cac:Price/cbc:PriceAmount"), 2
        ) == n(l, "cbc:LineExtensionAmount")
        assert l.findtext(
            "cac:Item/cac:AdditionalItemProperty/cbc:Name", namespaces=NS
        ).endswith(":lin:REGI")
    # por categoría y tipo, la base es la suma de las líneas (BR-S-08 y equivalentes)
    # BR-CO-18 y la base de cada desglose (BR-S-08, BR-E-08, BR-O-08): la suma de las líneas con la misma categoría, tipo y motivo
    def clave(c, linea):
        motivo = c.findtext("cbc:TaxExemptionReasonCode", namespaces=NS)
        tipo = c.findtext("cbc:Percent", namespaces=NS)
        if c.findtext("cbc:ID", namespaces=NS) == "O":
            assert tipo is None  # BR-O-05 en la línea; en el desglose, igual, o la AEAT no los empareja (BR-CO-18)
        return c.findtext("cbc:ID", namespaces=NS), None if tipo is None else float(tipo), motivo

    desgloses = {clave(s.find("cac:TaxCategory", NS), False): s for s in subtotales}
    for l in lineas:
        k = clave(l.find("cac:Item/cac:ClassifiedTaxCategory", NS), True)
        assert k in desgloses or k[0] == "N", k
        if k[0] in ("E", "O"):  # el motivo, en la línea y en el desglose (SPFE-LIST-10)
            assert k[2].startswith("VATEX-ES-")
    for k, s in desgloses.items():
        if k[0] != "N":
            de = [l for l in lineas if clave(l.find("cac:Item/cac:ClassifiedTaxCategory", NS), True) == k]
            assert round(sum(n(l, "cbc:LineExtensionAmount") for l in de), 2) == n(s, "cbc:TaxableAmount"), k
    return r


@hay_xmllint
def test_ubl_cumple_el_esquema_y_las_cuentas(e, tmp_path):
    valida(
        (RAIZ / "ejemplos/factura.xml").read_bytes(),
        UBL / "UBL-Invoice-2.5.xsd",
        tmp_path,
    )  # el esquema, con el ejemplo de la AEAT
    for n in ("F2026-00001", "F2026-00002", "R2026-00001", "F2026-00003"):
        xml = e.ubl(n)
        valida(xml, UBL / "UBL-Invoice-2.5.xsd", tmp_path)
        cuentas(xml)


def test_ubl_contenido(e):
    r = ET.fromstring(e.ubl("F2026-00001"))
    t = lambda ruta: r.findtext(ruta, namespaces=NS)  # noqa: E731
    assert (
        t("cbc:CustomizationID")
        == "urn:cen.eu:en16931:2026#conformant#urn:aeat.es:spfe:1.0.0:extended"
    )
    assert (
        t("cbc:ProfileID") == "urn:aeat:names:specification:schema:profile:B2B"
        and t("cbc:InvoiceTypeCode") == "380"
    )
    assert t("cbc:TaxPointDate") == "2026-12-01"
    assert (
        t("cac:AccountingCustomerParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID")
        == "B00000018"
    )
    assert (
        r.find(
            "cac:AccountingSupplierParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID", NS
        ).get("schemeID")
        == "FC"
    )
    assert (
        t(
            "cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:CountrySubentity"
        )
        == "Girona"
    )
    assert t("cac:AdditionalDocumentReference/cbc:UUID").startswith(
        "https://prewww2.aeat.es/wlpl/TIKE-CONT/ValidarQR?nif=00000001R"
    )
    assert {
        s.findtext("cac:TaxCategory/cbc:ID", namespaces=NS)
        for s in r.iterfind("cac:TaxTotal/cac:TaxSubtotal", NS)
    } == {"S", "E"}
    recargo = ET.fromstring(e.ubl("F2026-00002"))
    porcentajes = sorted(
        float(s.findtext("cac:TaxCategory/cbc:Percent", namespaces=NS))
        for s in recargo.iterfind("cac:TaxTotal/cac:TaxSubtotal", NS)
    )
    assert porcentajes == [1.4, 5.2, 10, 21]  # IVA y recargo, cada uno en su desglose N
    rect = ET.fromstring(e.ubl("R2026-00001"))
    assert rect.findtext("cbc:InvoiceTypeCode", namespaces=NS) == "384"
    assert (
        rect.findtext(
            "cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID", namespaces=NS
        )
        == "F2026-00001"
    )
    codigos = {
        d.findtext("cbc:ID", namespaces=NS).rsplit(":", 2)[-2:][-1]
        if "RECT" not in d.findtext("cbc:ID", namespaces=NS)
        else d.findtext("cbc:ID", namespaces=NS).split("schema:")[1]: d.findtext(
            "cbc:DocumentTypeCode", namespaces=NS
        )
        for d in rect.iterfind("cac:AdditionalDocumentReference", NS)
    }
    assert codigos["RECT:TIPO"] == "R1" and codigos["RECT:MODALIDAD"] == "I"
    linea = rect.find("cac:InvoiceLine", NS)
    assert (
        linea.findtext("cbc:InvoicedQuantity", namespaces=NS) == "-1"
        and linea.findtext("cac:Price/cbc:PriceAmount", namespaces=NS) == "18.50"
    )


def test_lo_que_no_va_a_la_spfe(e):
    with pytest.raises(NoSePuede, match="tique"):
        e.ubl("T2026-00001")
    e.emitir(
        {
            "tipo": "F1",
            "cliente": CLIENTE,
            "lineas": [
                {"concepto": "Cosa", "precio": 40, "tipo": 0, "causa": "N1"},
                {"concepto": "Cosa", "precio": 10, "tipo": 21},
            ],
        },
        HOY,
    )
    with pytest.raises(NoSePuede, match="no sujeto"):
        e.ubl("F2026-00004")
    e.emitir(
        {
            "tipo": "F1",
            "cliente": {
                "nombre": "Société Inventée",
                "nif": "FR 11 123456782",
                "pais": "FR",
                "direccion": "Rue Fausse 1, Paris",
            },
            "lineas": [{"concepto": "Cosa", "precio": 50, "tipo": 21}],
        },
        HOY,
    )
    with pytest.raises(NoSePuede, match="otro país"):
        e.ubl("F2026-00005")


def test_mensaje_ebms(tmp_path):
    cabeceras, cuerpo = spfe.mensaje(
        "00000001R",
        "enviar",
        [("F2026-00001.xml", b"<a/>"), ("F2026-00002.xml", b"<b/>")],
    )
    m = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
        f"Content-Type: {cabeceras['Content-Type']}\r\n\r\n".encode() + cuerpo
    )
    partes = list(m.iter_parts())
    assert [p["Content-ID"] for p in partes] == [
        "<sobre@facturas>",
        "<F2026-00001.xml>",
        "<F2026-00002.xml>",
    ]
    assert (
        partes[0].get_content_type() == "application/soap+xml"
        and partes[2].get_payload(decode=True) == b"<b/>"
    )
    sobre = ET.fromstring(partes[0].get_payload(decode=True))
    eb = {"eb": spfe.EB}
    assert [p.get("href") for p in sobre.iterfind(".//eb:PartInfo", eb)] == [
        "cid:F2026-00001.xml",
        "cid:F2026-00002.xml",
    ]
    assert (
        sobre.findtext(".//eb:Action", namespaces=eb) == "SUBMITINVOICE"
        and sobre.findtext(".//eb:To/eb:PartyId", namespaces=eb) == "Q2826000H"
    )
    assert sobre.findtext(".//eb:From/eb:PartyId", namespaces=eb) == "00000001R"
    if shutil.which("xmllint"):  # la cabecera, con el esquema ebMS de la AEAT
        esquema = tmp_path / "eb.xsd"
        esquema.write_text(
            f'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:import namespace="{spfe.SOAP}" schemaLocation="{RAIZ}/wsdl/xsd/w3/soap-envelope.xsd"/>'
            f'<xs:import namespace="{spfe.EB}" schemaLocation="{RAIZ}/wsdl/xsd/ebms/ebms-header-3_0-200704.xsd"/></xs:schema>'
        )
        f = tmp_path / "sobre.xml"
        f.write_bytes(partes[0].get_payload(decode=True))
        r = subprocess.run(
            ["xmllint", "--nonet", "--noout", "--schema", esquema, f],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr


@hay_xmllint
def test_anulacion_y_estados_cumplen_el_esquema(tmp_path):
    emisor = {"nif": "00000001R", "nombre": "Bar de Ejemplo"}
    valida(
        spfe.respuesta_anulacion(
            emisor, "F2026-00001", "2026-12-17", "Emitida por error", "2026-12-18"
        ),
        UBL / "UBL-ApplicationResponse-2.5.xsd",
        tmp_path,
    )
    valida(
        spfe.respuesta_estado(
            emisor, [("F2026-00001", "2026-12-17", "SETTLEMENT", "2026-12-18")]
        ),
        UBL / "UBL-ApplicationResponse-2.5.xsd",
        tmp_path,
    )


def test_leer_las_respuestas_de_ejemplo_de_la_aeat():
    alta = (RAIZ / "ejemplos/RespuestaAltaFacturas.xml").read_bytes()
    r = spfe.leer("application/xml", alta)
    assert (
        r["codigo"] == "200"
        and r["facturas"][0]["bien"]
        and r["facturas"][0]["localizador"].startswith("LOCGENV1:")
    )
    # como llega de verdad: multipart con el sobre ebMS y el DocumentStatus
    cab, cuerpo = spfe.mensaje(
        "Q2826000H", "enviar", [("RespuestaAltaFacturas.xml", alta)]
    )
    assert (
        spfe.leer(cab["Content-Type"], cuerpo)["facturas"][0]["numserie"]
        == "CLASEA00000182"
    )
    mala = spfe.leer(
        "application/soap+xml",
        (RAIZ / "ejemplos/RespuestaFacturaValidation.xml").read_bytes(),
    )
    assert mala["codigo"] == "400" and not mala["facturas"][0]["bien"]
    assert (
        "SPFE-CORE-18" in mala["facturas"][0]["codigos"]
        and len(mala["facturas"][0]["textos"]) == 4
    )
    with pytest.raises(spfe.NoContesta, match="Sender.*NIF"):
        spfe.leer(
            "application/soap+xml",
            f'<env:Envelope xmlns:env="{spfe.SOAP}"><env:Body><env:Fault><env:Code><env:Value>env:Sender</env:Value></env:Code>'
            '<env:Reason><env:Text xml:lang="es">4001 NIF mal</env:Text></env:Reason></env:Fault></env:Body></env:Envelope>'.encode(),
        )
    with pytest.raises(spfe.NoContesta):
        spfe.leer("text/html", b"<html>Mantenimiento</html>")


def test_enviar_anular_y_estados_apuntados(e):
    pedido = []

    def aeat(codigo="200", texto="Factura Ok"):
        def mandar(operacion, cabeceras, cuerpo, ctx, entorno):
            pedido.append((operacion, cuerpo))
            if operacion == "validar":
                return "application/soap+xml", (
                    RAIZ / "ejemplos/RespuestaFacturaValidation.xml"
                ).read_bytes()
            doc = (
                f'<DocumentStatus xmlns="{spfe.DS}" xmlns:cac="{spfe.CAC}" xmlns:cbc="{spfe.CBC}"><cbc:ID>x</cbc:ID><cac:DocumentResponse><cac:Response>'
                f"<cbc:ResponseCode>{codigo}</cbc:ResponseCode></cac:Response>"
                + "".join(
                    f"<cac:DocumentReference><cbc:ID>{n}</cbc:ID><cbc:IssueDate>2026-12-17</cbc:IssueDate><cbc:ReferencedDocumentInternalAddress>LOC-{n}"
                    f"</cbc:ReferencedDocumentInternalAddress><cbc:DocumentStatusCode>{codigo}</cbc:DocumentStatusCode><cbc:DocumentDescription>{texto}"
                    f"</cbc:DocumentDescription></cac:DocumentReference>"
                    for n in ("F2026-00001", "F2026-00002")
                    if n.encode() in cuerpo
                )
                + "</cac:DocumentResponse></DocumentStatus>"
            ).encode()
            cab, cuerpo = spfe.mensaje("Q2826000H", "enviar", [("r.xml", doc)])
            return cab["Content-Type"], cuerpo

        return mandar

    r = e.spfe_validar("F2026-00001", None, aeat())
    assert (
        not r["facturas"][0]["bien"] and e.spfe()["F2026-00001"]["dentro"] is False
    )  # validar no da de alta
    e.spfe_enviar(["F2026-00001", "F2026-00002"], None, aeat())
    s = e.spfe()
    assert (
        s["F2026-00001"]["dentro"]
        and s["F2026-00001"]["localizador"] == "LOC-F2026-00001"
        and s["F2026-00002"]["dentro"]
    )
    with pytest.raises(NoSePuede, match="ya están"):
        e.spfe_enviar(["F2026-00001"], None, aeat())
    e.spfe_estado("F2026-00001", "cobrada", "2026-12-18", None, aeat())
    assert (
        e.spfe()["F2026-00001"]["estado"] == "cobrada"
        and b"SETTLEMENT" in pedido[-1][1]
    )
    e.spfe_estado("F2026-00001", "no cobrada", "2026-12-18", None, aeat())
    assert e.spfe()["F2026-00001"]["estado"] == ""
    with pytest.raises(NoSePuede, match="por qué"):
        e.spfe_anular("F2026-00002", "", None, aeat())
    e.spfe_anular("F2026-00002", "Emitida por error", None, aeat(), hoy=HOY)
    assert not e.spfe()["F2026-00002"]["dentro"] and b"CANCELINVOICE" in pedido[-1][1]
    # rechazada por la AEAT, o sin respuesta: queda apuntado y no cuenta como dentro
    e.spfe_enviar(
        ["F2026-00002"],
        None,
        aeat("400", "SPFE-IDEN-05 El NIF tiene un formato erróneo"),
    )
    assert (
        not e.spfe()["F2026-00002"]["dentro"]
        and "SPFE-IDEN-05" in e.spfe()["F2026-00002"]["ultimo"]["texto"]
    )

    def caida(*a):
        raise spfe.NoContesta("No se ha podido llegar a la AEAT")

    r = e.spfe_enviar(["F2026-00002"], None, caida)
    assert r.get("fallo") and "llegar" in e.spfe()["F2026-00002"]["ultimo"]["texto"]
    with pytest.raises(NoSePuede, match="no está en la SPFE"):
        e.spfe_estado("F2026-00002", "cobrada", "2026-12-18", None, aeat())


def test_produccion_aun_no(e):
    with pytest.raises(spfe.NoContesta, match="producción"):
        spfe.llamar("enviar", {}, b"", None, "produccion")


@hay_xmllint
def test_ubl_con_retencion(e, tmp_path):
    """Anexo I de la Orden HAC/1028/2026: la retención en WithholdingTaxTotal (BG-ES-4, esquema WTH, clave L5) y en una
    CollectionInvoiceLine «RETE» (BG-34) que resta del total a pagar."""
    f = e.emitir({"tipo": "F1", "cliente": e.factura("F2026-00001")["destinatario"], "retencion": 15,
                  "lineas": [{"concepto": "Asesoría", "precio": 200, "tipo": 21}]}, HOY)
    xml = e.ubl(f["numserie"])
    valida(xml, UBL / "UBL-Invoice-2.5.xsd", tmp_path)
    r = ET.fromstring(xml)
    t = lambda ruta: r.findtext(ruta, namespaces=NS)  # noqa: E731
    assert t("cac:WithholdingTaxTotal/cbc:TaxAmount") == "30.00"
    assert t("cac:WithholdingTaxTotal/cac:TaxSubtotal/cbc:TaxableAmount") == "200.00"
    assert t("cac:WithholdingTaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent") == "15.00"
    assert t("cac:WithholdingTaxTotal/cac:TaxSubtotal/cac:TaxCategory/cac:TaxScheme/cbc:ID") == "WTH"
    assert t("cac:WithholdingTaxTotal/cac:TaxSubtotal/cac:TaxCategory/cac:TaxScheme/cbc:TaxTypeCode") == "01"
    assert (t("cac:CollectionInvoiceLine/cbc:ID"), t("cac:CollectionInvoiceLine/cbc:LineExtensionAmount")) == (
        "urn:aeat:names:specification:schema:add:RETE", "-30.00")
    assert t("cac:CollectionInvoiceLine/cbc:TaxInclusiveLineExtensionAmount") == "-30.00"
    assert t("cac:CollectionInvoiceLine/cac:Item/cbc:Description") == "Retención IRPF 15 %"
    assert (t("cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount"), t("cac:LegalMonetaryTotal/cbc:PayableAmount")) == ("242.00", "212.00")


@hay_xmllint
def test_ubl_con_criterio_de_caja(e, tmp_path):
    """La mención «régimen especial del criterio de caja» va en la nota de la factura (BT-22), delante de la descripción."""
    e.b.guardar_hoja(HOY.year, e.b.hoja(HOY.year) | {"datos": {"criterio_caja": "si"}})
    f = e.emitir({"tipo": "F1", "cliente": e.factura("F2026-00001")["destinatario"], "lineas": [{"concepto": "Asesoría", "precio": 200, "tipo": 21}]}, HOY)
    xml = e.ubl(f["numserie"])
    valida(xml, UBL / "UBL-Invoice-2.5.xsd", tmp_path)
    assert [n.text for n in ET.fromstring(xml).findall("cbc:Note", NS)] == ["Régimen especial del criterio de caja. Asesoría"]
    assert ET.fromstring(e.ubl("F2026-00001")).findtext("cbc:Note", namespaces=NS) == "Comida; Vino; Curso"  # la de antes de acogerse
