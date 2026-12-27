import pytest

from facturas.bandeja import Bandeja
from facturas.ejemplo import ACEITE, LUZ
from facturas.electronica import NoSeEntiende, leer, motivos
from test_pantalla import b, estado, meter, pedir  # noqa: F401 (fixtures)

YO = "00000001R"


def una(x):
    (l,) = leer(x.encode())
    return l


def test_facturae():
    l = una(LUZ)
    assert l["leido"] == {"emisor": "Luz Imaginaria SL", "nif_emisor": "B00000042", "numero_factura": "L26-77", "fecha": "2026-03-31",
                          "iva": [{"tipo": 21, "base": 160, "cuota": 33.6}], "recargo": 0, "retencion": 0, "total": 193.6}
    assert l["cliente"] == {"nombre": "Bar de Ejemplo", "nif": YO} and motivos(l, YO) == [] and len(l["ficha"]["conceptos"]) == 2
    assert l["ficha"]["pagos"] == [{"fecha": "2026-04-10", "importe": 193.6, "como": "Recibo domiciliado"}] and not l["ficha"]["firmada"]


def test_ubl_y_abono():
    l = una(ACEITE)
    assert (l["leido"]["numero_factura"], l["leido"]["iva"], l["leido"]["total"]) == ("AC/2026/0031", [{"tipo": 4, "base": 150, "cuota": 6}, {"tipo": 21, "base": 30, "cuota": 6.3}], 192.3)
    assert motivos(l, YO) == []
    abono = una(ACEITE.replace("<Invoice ", "<CreditNote ").replace("</Invoice>", "</CreditNote>"))
    assert abono["leido"]["total"] == -192.3 and abono["leido"]["iva"][0] == {"tipo": 4, "base": -150, "cuota": -6} and motivos(abono, YO) == []


def test_retencion_y_recargo():
    t = LUZ.replace("<TotalTaxesWithheld>0.00", "<TotalTaxesWithheld>24.00").replace("<InvoiceTotal>193.60", "<InvoiceTotal>169.60")
    assert una(t)["leido"]["retencion"] == 24 and motivos(una(t), YO) == []
    r = LUZ.replace("<TotalAmount>33.60</TotalAmount></TaxAmount>", "<TotalAmount>33.60</TotalAmount></TaxAmount><EquivalenceSurcharge>5.20</EquivalenceSurcharge>"
                    "<EquivalenceSurchargeAmount><TotalAmount>8.32</TotalAmount></EquivalenceSurchargeAmount>").replace("<InvoiceTotal>193.60", "<InvoiceTotal>201.92")
    assert una(r)["leido"]["recargo"] == 8.32 and motivos(una(r), YO) == []


@pytest.mark.parametrize("x, de, a, motivo", [
    (LUZ, "<InvoiceTotal>193.60", "<InvoiceTotal>193.00", "no suman el total"), (LUZ, "00000001R", "B00000018", "a nombre de otro: «Bar de Ejemplo B00000018»"),
    (LUZ, "ESB00000042", YO, "la has emitido tú"), (LUZ, "ESB00000042", "B00000043", "NIF del emisor"), (LUZ, "<InvoiceClass>OO", "<InvoiceClass>CO", "copia"),
    (LUZ, "<InvoiceClass>OO</InvoiceClass>", "<InvoiceClass>OR</InvoiceClass><Corrective><InvoiceNumber>70</InvoiceNumber><CorrectionMethod>01</CorrectionMethod></Corrective>", "aparta la anterior «70»"),
    (LUZ, "<TaxCurrencyCode>EUR", "<TaxCurrencyCode>USD", ""), (LUZ, "<TaxTypeCode>01", "<TaxTypeCode>03", "IGIC"), (LUZ, "2026-03-31", "2999-03-31", "futura"),
    (ACEITE, "<cbc:DocumentCurrencyCode>EUR", "<cbc:DocumentCurrencyCode>USD", "euros"), (ACEITE, "<cbc:ID>S</cbc:ID>", "<cbc:ID>AE</cbc:ID>", "inversión del sujeto pasivo"),
    (ACEITE, "TypeCode>380", "TypeCode>384", "corrige a otra")])
def test_lo_raro_lo_ve_una_persona(x, de, a, motivo):
    assert de in x
    m = motivos(una(x.replace(de, a)), YO)
    assert motivo in " | ".join(m) and bool(m) == bool(motivo)


@pytest.mark.parametrize("crudo", ["", "hola", "<html/>", "<Invoice/>", LUZ[:900], LUZ.replace("193.60</InvoiceTotal>", "mil</InvoiceTotal>"), LUZ.replace("2026-03-31", "31/03/2026"),
                                   '<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>', "<CrossIndustryInvoice/>", LUZ.replace("193.60</InvoiceTotal>", "NaN</InvoiceTotal>")])
def test_lo_que_no_se_entiende(crudo):
    with pytest.raises(NoSeEntiende):
        leer(crudo.encode())
    with pytest.raises(NoSeEntiende):
        leer(crudo.encode("utf-16"))


def test_en_la_bandeja(b, pedir):  # noqa: F811
    (b.carpeta / "luz.xml").write_text(LUZ)
    (b.carpeta / "otra cosa.xml").write_text("<a/>")
    dos = LUZ[LUZ.index("<Invoice>"):LUZ.index("</Invoices>")]
    (b.carpeta / "lote.xsig").write_text(LUZ.replace("<InvoiceNumber>77", "<InvoiceNumber>80").replace("</Invoices>", dos.replace(">77<", ">81<") + "</Invoices>"))
    assert b.meter_electronicas() == 4 and b.meter_electronicas() == 0
    t = {(x["fichero"], x["datos"]["numero_factura"]): x for x in b.todas()}
    assert {k: x["estado"] for k, x in t.items()} == {("luz.xml", "L26-77"): "sola", ("otra cosa.xml", ""): "revisar", ("lote.xsig", "L26-80"): "sola", ("lote.xsig", "L26-81"): "sola"}
    v = pedir("GET", "/api/paginas/" + t["luz.xml", "L26-77"]["id"])[1]
    assert v["paginas"] == 0 and v["electronica"]["ficha"]["formato"] == "Facturae"
    assert pedir("GET", "/api/paginas/" + t["otra cosa.xml", ""]["id"])[1]["electronica"] is None


def test_su_pdf_sobra(b):  # noqa: F811
    (b.carpeta / "luz.xml").write_text(LUZ)
    b.meter_electronicas()
    (b.carpeta / "luz.pdf").write_bytes(b"%PDF")
    assert list(b.nuevas()) == []  # no se paga por leerla
    (b.carpeta / "luz.pdf").unlink()
    pdf = meter(b, "recibida por correo", una(LUZ)["leido"])
    xml = next(x["id"] for x in b.todas() if x["id"] != pdf)
    assert estado(b) == {xml: "sola", pdf: "revisar"} and "aparta esta" in str(next(x for x in b.todas() if x["id"] == pdf)["motivos"])
    b.decidir(pdf, "aprobada", una(LUZ)["leido"])
    assert estado(b)[xml] == "revisar"


def test_sin_saber_el_nif_del_negocio(tmp_path):
    x = Bandeja(tmp_path)
    (tmp_path / "luz.xml").write_text(LUZ)
    x.meter_electronicas()
    assert x.todas()[0]["estado"] == "sola"


# Inventada, con la estructura de EN 16931 en sintaxis CII (la de Factur-X y ZUGFeRD)
CAFE = """<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
 xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
<rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter><ram:ID>urn:cen.eu:en16931:2017</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter></rsm:ExchangedDocumentContext>
<rsm:ExchangedDocument><ram:ID>CF-2026-118</ram:ID><ram:TypeCode>380</ram:TypeCode>
<ram:IssueDateTime><udt:DateTimeString format="102">20260415</udt:DateTimeString></ram:IssueDateTime></rsm:ExchangedDocument>
<rsm:SupplyChainTradeTransaction>
<ram:IncludedSupplyChainTradeLineItem><ram:AssociatedDocumentLineDocument><ram:LineID>1</ram:LineID></ram:AssociatedDocumentLineDocument>
<ram:SpecifiedTradeProduct><ram:Name>Café en grano, 1 kg</ram:Name></ram:SpecifiedTradeProduct>
<ram:SpecifiedLineTradeAgreement><ram:NetPriceProductTradePrice><ram:ChargeAmount>20.00</ram:ChargeAmount></ram:NetPriceProductTradePrice></ram:SpecifiedLineTradeAgreement>
<ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="KGM">10</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
<ram:SpecifiedLineTradeSettlement><ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>10</ram:RateApplicablePercent></ram:ApplicableTradeTax>
<ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>200.00</ram:LineTotalAmount></ram:SpecifiedTradeSettlementLineMonetarySummation></ram:SpecifiedLineTradeSettlement>
</ram:IncludedSupplyChainTradeLineItem>
<ram:ApplicableHeaderTradeAgreement>
<ram:SellerTradeParty><ram:Name>Tostadores de Mentira SL</ram:Name><ram:PostalTradeAddress><ram:PostcodeCode>08001</ram:PostcodeCode><ram:CountryID>ES</ram:CountryID></ram:PostalTradeAddress>
<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">ESB00000059</ram:ID></ram:SpecifiedTaxRegistration></ram:SellerTradeParty>
<ram:BuyerTradeParty><ram:Name>Bar de Ejemplo</ram:Name><ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">ES00000001R</ram:ID></ram:SpecifiedTaxRegistration></ram:BuyerTradeParty>
</ram:ApplicableHeaderTradeAgreement>
<ram:ApplicableHeaderTradeDelivery/>
<ram:ApplicableHeaderTradeSettlement><ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode></ram:SpecifiedTradeSettlementPaymentMeans>
<ram:ApplicableTradeTax><ram:CalculatedAmount>20.00</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode><ram:BasisAmount>200.00</ram:BasisAmount><ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>10</ram:RateApplicablePercent></ram:ApplicableTradeTax>
<ram:SpecifiedTradePaymentTerms><ram:DueDateDateTime><udt:DateTimeString format="102">20260515</udt:DateTimeString></ram:DueDateDateTime></ram:SpecifiedTradePaymentTerms>
<ram:SpecifiedTradeSettlementHeaderMonetarySummation><ram:LineTotalAmount>200.00</ram:LineTotalAmount><ram:TaxBasisTotalAmount>200.00</ram:TaxBasisTotalAmount>
<ram:TaxTotalAmount currencyID="EUR">20.00</ram:TaxTotalAmount><ram:GrandTotalAmount>220.00</ram:GrandTotalAmount><ram:DuePayableAmount>220.00</ram:DuePayableAmount>
</ram:SpecifiedTradeSettlementHeaderMonetarySummation></ram:ApplicableHeaderTradeSettlement>
</rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>"""


def test_cii():
    l = una(CAFE)
    assert l["leido"] == {"emisor": "Tostadores de Mentira SL", "nif_emisor": "B00000059", "numero_factura": "CF-2026-118", "fecha": "2026-04-15",
                          "iva": [{"tipo": 10, "base": 200, "cuota": 20}], "recargo": 0, "retencion": 0, "total": 220}
    assert l["cliente"] == {"nombre": "Bar de Ejemplo", "nif": YO} and motivos(l, YO) == []
    assert l["ficha"]["pagos"] == [{"fecha": "2026-05-15", "importe": 220, "como": "Transferencia"}] and l["ficha"]["cp_emisor"] == "08001"
    assert l["ficha"]["conceptos"] == [{"texto": "Café en grano, 1 kg", "cantidad": 10, "precio": 20, "importe": 200}]
    abono = una(CAFE.replace("<ram:TypeCode>380", "<ram:TypeCode>381"))
    assert abono["leido"]["total"] == -220 and abono["leido"]["iva"] == [{"tipo": 10, "base": -200, "cuota": -20}] and motivos(abono, YO) == []
    assert "corrige a otra" in " ".join(motivos(una(CAFE.replace("<ram:TypeCode>380", "<ram:TypeCode>384")), YO))
    nota = "<rsm:ExchangedDocument><ram:IncludedNote><ram:Content>{}</ram:Content></ram:IncludedNote>"
    for x, retiene in ((CAFE.replace("Amount>220.00</ram:DuePayable", "Amount>190.00</ram:DuePayable"), True),  # se paga menos y no se dice por qué
                       (CAFE.replace("<rsm:ExchangedDocument>", nota.format("Retención IRPF 15 %: 30,00 €")), True), (CAFE.replace("<rsm:ExchangedDocument>", nota.format("Gracias")), False),
                       (CAFE.replace("<ram:DuePayableAmount>220.00", "<ram:TotalPrepaidAmount>50.00</ram:TotalPrepaidAmount><ram:DuePayableAmount>170.00"), False)):  # un anticipo
        assert [m for m in motivos(una(x), YO) if "retención de IRPF" in m and "escríbela" in m] == motivos(una(x), YO) and bool(motivos(una(x), YO)) == retiene
    with pytest.raises(NoSeEntiende):
        una(CAFE.replace("20260415", "15/04/2026"))


def test_cii_dentro_de_un_pdf(b):  # noqa: F811
    import shutil
    import subprocess

    from facturas.ejemplo import pdf
    if not shutil.which("qpdf"):
        pytest.skip("hace falta qpdf para fabricar el PDF de la prueba")
    (b.carpeta / "plano.pdf").write_bytes(pdf([(50, 700, 12, "Factura CF-2026-118")]))
    (b.carpeta / "factur-x.xml.tmp").write_text(CAFE)
    subprocess.run(["qpdf", str(b.carpeta / "plano.pdf"), "--add-attachment", str(b.carpeta / "factur-x.xml.tmp"), "--key=factur-x.xml", "--filename=factur-x.xml", "--",
                    str(b.carpeta / "cafe.pdf")], check=True)
    (b.carpeta / "factur-x.xml.tmp").unlink()
    assert b.meter_electronicas() == 1
    (x,) = [x for x in b.todas() if x["fichero"] == "cafe.pdf"]
    assert x["estado"] == "sola" and x["datos"]["total"] == 220 and b.electronica(x["id"])["ficha"]["formato"] == "CII"
    assert [f.name for _, f in b.nuevas()] == ["plano.pdf"]  # el PDF sin factura dentro sigue esperando a que se lea con la API


def test_compra_en_la_ue_sin_iva():
    """Una electrónica sin IVA de un proveedor con número de IVA de la UE es una compra intracomunitaria: se dice así, y la de un
    proveedor ya aprobado pasa sola."""
    import sys
    from pathlib import Path

    from facturas import electronica as el
    from facturas.bandeja import Bandeja

    sys.path.insert(0, str(Path(__file__).parent / "casos"))
    from comun import ubl

    def leida(nif, numero="1"):
        return el.leer(ubl("Tessuti Finti SRL", nif, "Tienda", "00000013J", numero, "2026-05-05", [("Tela", 400, 0)]).encode())[0]

    assert el.motivos(leida("IT00001230895"), "00000013J") == [el.COMPRA_UE]
    assert "no tiene la forma de su país" in el.motivos(leida("IT12345678"), "00000013J")[0]
    espana = el.leer(ubl("Exenta SL", "B00000018", "Tienda", "00000013J", "9", "2026-05-05", [("Curso", 400, 0)]).encode())[0]
    assert el.motivos(espana, "00000013J") == [el.SIN_IVA]

    import tempfile

    with tempfile.TemporaryDirectory() as d:
        b = Bandeja(Path(d))
        b.negocio = {"nombre": "Tienda", "nif": "00000013J"}
        for n in ("1", "2"):
            (Path(d) / f"{n}.xml").write_text(ubl("Tessuti Finti SRL", "IT00001230895", "Tienda", "00000013J", n, "2026-05-05", [("Tela", 400, 0)]))
        b.meter_electronicas()
        primera, segunda = sorted(b.todas(), key=lambda f: f["fichero"])
        assert primera["estado"] == segunda["estado"] == "revisar"
        b.decidir(primera["id"], "aprobada", primera["datos"])
        assert {f["fichero"]: f["estado"] for f in b.todas()}["2.xml"] == "sola"
        # en España igual: aprobada una sin IVA del colegio (exenta), la siguiente pasa sola
        (Path(d) / "3.xml").write_text(ubl("Colegio Ficticio", "Q0000108A", "Tienda", "00000013J", "C1", "2026-05-05", [("Cuota", 100, 0)]))
        (Path(d) / "4.xml").write_text(ubl("Colegio Ficticio", "Q0000108A", "Tienda", "00000013J", "C2", "2026-08-05", [("Cuota", 100, 0)]))
        b.meter_electronicas()
        tercera = next(f for f in b.todas() if f["fichero"] == "3.xml")
        assert tercera["estado"] == "revisar"
        b.decidir(tercera["id"], "aprobada", tercera["datos"])
        assert {f["fichero"]: f["estado"] for f in b.todas()}["4.xml"] == "sola"


def test_un_adjunto_enorme_se_corta_antes_de_llenar_el_disco(tmp_path, monkeypatch):
    """Comprimidos, unos gigas caben en un PDF de unos megas, que puede mandar un cliente por el portal: se sacaba entero a la carpeta temporal antes de mirar cuánto ocupaba."""
    import contextlib
    import shutil
    import tempfile
    import zlib

    from facturas import electronica
    if not shutil.which("pdfdetach"):
        pytest.skip("hace falta poppler")

    def pdf(megas):
        c = zlib.compressobj(1)
        dentro = b"".join([c.compress(b" " * 1_000_000) for _ in range(megas)]) + c.flush()
        objetos = (b"<</Type/Catalog/Pages 2 0 R/Names<</EmbeddedFiles<</Names[(factur-x.xml)4 0 R]>>>>>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                   b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>", b"<</Type/Filespec/F(factur-x.xml)/UF(factur-x.xml)/EF<</F 5 0 R>>>>",
                   b"<</Type/EmbeddedFile/Filter/FlateDecode/Length %d>>stream\n%b\nendstream" % (len(dentro), dentro))
        t, donde = b"%PDF-1.7\n", []
        for n, x in enumerate(objetos, 1):
            donde.append(len(t))
            t += b"%d 0 obj%bendobj\n" % (n, x)
        (tmp_path / "f.pdf").write_bytes(t + b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % x for x in donde)
                                         + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(t))
        return tmp_path / "f.pdf"

    monkeypatch.setattr(electronica, "MAXIMO", 2_000_000)
    assert electronica.dentro_del_pdf(pdf(1)) == b" " * 1_000_000  # el que cabe sale entero
    monkeypatch.setattr(tempfile, "TemporaryDirectory", lambda: contextlib.nullcontext(tmp_path))  # para ver lo que llegó a ocupar
    assert electronica.dentro_del_pdf(pdf(150)) is None
    ocupa = (tmp_path / "factura.xml").stat().st_size
    (tmp_path / "factura.xml").unlink()
    assert ocupa < 100_000_000
