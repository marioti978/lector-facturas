"""Facturas inventadas para probar la pantalla sin datos reales y sin llamar a la API: las «lecturas» vienen escritas,
con los mismos fallos que comete el modelo en las de verdad."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from .bandeja import Bandeja
from .leer import normalizar
from .texto import IMAGEMAGICK, leer_texto

CLIENTE = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}


LUZ = """<?xml version="1.0" encoding="UTF-8"?>
<fe:Facturae xmlns:fe="http://www.facturae.gob.es/formato/Versiones/Facturaev3_2_2.xml">
<FileHeader><SchemaVersion>3.2.2</SchemaVersion><Modality>I</Modality><InvoiceIssuerType>EM</InvoiceIssuerType>
<Batch><BatchIdentifier>B00000042L26-77</BatchIdentifier><InvoicesCount>1</InvoicesCount><TotalInvoicesAmount><TotalAmount>193.60</TotalAmount></TotalInvoicesAmount>
<TotalOutstandingAmount><TotalAmount>193.60</TotalAmount></TotalOutstandingAmount><TotalExecutableAmount><TotalAmount>193.60</TotalAmount></TotalExecutableAmount>
<InvoiceCurrencyCode>EUR</InvoiceCurrencyCode></Batch></FileHeader>
<Parties><SellerParty><TaxIdentification><PersonTypeCode>J</PersonTypeCode><ResidenceTypeCode>R</ResidenceTypeCode><TaxIdentificationNumber>ESB00000042</TaxIdentificationNumber></TaxIdentification>
<LegalEntity><CorporateName>Luz Imaginaria SL</CorporateName><AddressInSpain><Address>Calle Inventada, 4</Address><PostCode>00000</PostCode><Town>Ninguna</Town><Province>Ninguna</Province><CountryCode>ESP</CountryCode></AddressInSpain></LegalEntity></SellerParty>
<BuyerParty><TaxIdentification><PersonTypeCode>F</PersonTypeCode><ResidenceTypeCode>R</ResidenceTypeCode><TaxIdentificationNumber>00000001R</TaxIdentificationNumber></TaxIdentification>
<Individual><Name>Bar</Name><FirstSurname>de Ejemplo</FirstSurname><AddressInSpain><Address>Calle Inventada, 5</Address><PostCode>00000</PostCode><Town>Ninguna</Town><Province>Ninguna</Province><CountryCode>ESP</CountryCode></AddressInSpain></Individual></BuyerParty></Parties>
<Invoices><Invoice><InvoiceHeader><InvoiceNumber>77</InvoiceNumber><InvoiceSeriesCode>L26</InvoiceSeriesCode><InvoiceDocumentType>FC</InvoiceDocumentType><InvoiceClass>OO</InvoiceClass></InvoiceHeader>
<InvoiceIssueData><IssueDate>2026-03-31</IssueDate><InvoiceCurrencyCode>EUR</InvoiceCurrencyCode><TaxCurrencyCode>EUR</TaxCurrencyCode><LanguageName>es</LanguageName></InvoiceIssueData>
<TaxesOutputs><Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate><TaxableBase><TotalAmount>160.00</TotalAmount></TaxableBase><TaxAmount><TotalAmount>33.60</TotalAmount></TaxAmount></Tax></TaxesOutputs>
<InvoiceTotals><TotalGrossAmount>160.00</TotalGrossAmount><TotalGrossAmountBeforeTaxes>160.00</TotalGrossAmountBeforeTaxes><TotalTaxOutputs>33.60</TotalTaxOutputs><TotalTaxesWithheld>0.00</TotalTaxesWithheld>
<InvoiceTotal>193.60</InvoiceTotal><TotalOutstandingAmount>193.60</TotalOutstandingAmount><TotalExecutableAmount>193.60</TotalExecutableAmount></InvoiceTotals>
<Items><InvoiceLine><ItemDescription>Electricidad de marzo</ItemDescription><Quantity>800</Quantity><UnitPriceWithoutTax>0.175</UnitPriceWithoutTax><TotalCost>140.00</TotalCost><GrossAmount>140.00</GrossAmount>
<TaxesOutputs><Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate><TaxableBase><TotalAmount>140.00</TotalAmount></TaxableBase></Tax></TaxesOutputs></InvoiceLine>
<InvoiceLine><ItemDescription>Potencia contratada</ItemDescription><Quantity>1</Quantity><UnitPriceWithoutTax>20</UnitPriceWithoutTax><TotalCost>20.00</TotalCost><GrossAmount>20.00</GrossAmount>
<TaxesOutputs><Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate><TaxableBase><TotalAmount>20.00</TotalAmount></TaxableBase></Tax></TaxesOutputs></InvoiceLine></Items>
<PaymentDetails><Installment><InstallmentDueDate>2026-04-10</InstallmentDueDate><InstallmentAmount>193.60</InstallmentAmount><PaymentMeans>02</PaymentMeans></Installment></PaymentDetails>
</Invoice></Invoices></fe:Facturae>
"""

ACEITE = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
<cbc:CustomizationID>urn:cen.eu:en16931:2017</cbc:CustomizationID><cbc:ID>AC/2026/0031</cbc:ID><cbc:IssueDate>2026-03-12</cbc:IssueDate><cbc:DueDate>2026-04-12</cbc:DueDate>
<cbc:InvoiceTypeCode>380</cbc:InvoiceTypeCode><cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>
<cac:AccountingSupplierParty><cac:Party><cac:PostalAddress><cac:Country><cbc:IdentificationCode>ES</cbc:IdentificationCode></cac:Country></cac:PostalAddress><cac:PartyTaxScheme><cbc:CompanyID>ESB00000059</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme><cac:PartyLegalEntity><cbc:RegistrationName>Aceites de Fábula SL</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingSupplierParty>
<cac:AccountingCustomerParty><cac:Party><cac:PostalAddress><cac:Country><cbc:IdentificationCode>ES</cbc:IdentificationCode></cac:Country></cac:PostalAddress><cac:PartyTaxScheme><cbc:CompanyID>ES00000001R</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme><cac:PartyLegalEntity><cbc:RegistrationName>Bar de Ejemplo</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingCustomerParty>
<cac:PaymentMeans><cbc:PaymentMeansCode>30</cbc:PaymentMeansCode></cac:PaymentMeans>
<cac:TaxTotal><cbc:TaxAmount currencyID="EUR">12.30</cbc:TaxAmount>
<cac:TaxSubtotal><cbc:TaxableAmount currencyID="EUR">150.00</cbc:TaxableAmount><cbc:TaxAmount currencyID="EUR">6.00</cbc:TaxAmount><cac:TaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>4</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal>
<cac:TaxSubtotal><cbc:TaxableAmount currencyID="EUR">30.00</cbc:TaxableAmount><cbc:TaxAmount currencyID="EUR">6.30</cbc:TaxAmount><cac:TaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>21</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal></cac:TaxTotal>
<cac:LegalMonetaryTotal><cbc:LineExtensionAmount currencyID="EUR">180.00</cbc:LineExtensionAmount><cbc:TaxExclusiveAmount currencyID="EUR">180.00</cbc:TaxExclusiveAmount>
<cbc:TaxInclusiveAmount currencyID="EUR">192.30</cbc:TaxInclusiveAmount><cbc:PayableAmount currencyID="EUR">192.30</cbc:PayableAmount></cac:LegalMonetaryTotal>
<cac:InvoiceLine><cbc:ID>1</cbc:ID><cbc:InvoicedQuantity unitCode="C62">25</cbc:InvoicedQuantity><cbc:LineExtensionAmount currencyID="EUR">150.00</cbc:LineExtensionAmount><cac:Item><cbc:Name>Aceite de oliva, garrafa de un litro</cbc:Name><cac:ClassifiedTaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>4</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item><cac:Price><cbc:PriceAmount currencyID="EUR">6.00</cbc:PriceAmount></cac:Price></cac:InvoiceLine>
<cac:InvoiceLine><cbc:ID>2</cbc:ID><cbc:InvoicedQuantity unitCode="C62">3</cbc:InvoicedQuantity><cbc:LineExtensionAmount currencyID="EUR">30.00</cbc:LineExtensionAmount><cac:Item><cbc:Name>Detergente</cbc:Name><cac:ClassifiedTaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>21</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item><cac:Price><cbc:PriceAmount currencyID="EUR">10.00</cbc:PriceAmount></cac:Price></cac:InvoiceLine>
</Invoice>
"""


def pdf(lineas):
    """Un PDF de una página con (x, y, tamaño, texto), sin depender de nada."""
    t = "".join(f"BT /F1 {n} Tf {x} {y} Td ({s}) Tj ET\n" for x, y, n, s in
                ((x, y, n, s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")) for x, y, n, s in lineas))
    t = t.encode("cp1252")
    partes = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
              b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
              b"<</Length %d>>stream\n%s\nendstream" % (len(t), t),
              b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"]
    sale, donde = b"%PDF-1.4\n", []
    for i, p in enumerate(partes, 1):
        donde.append(len(sale))
        sale += b"%d 0 obj%s endobj\n" % (i, p)
    tabla = b"".join(b"%010d 00000 n \n" % d for d in donde)
    return sale + b"xref\n0 6\n0000000000 65535 f \n" + tabla + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(sale)


def factura(f, emisor, nif, numero, fecha, lineas, iva, total, escaneo=False, cliente=CLIENTE, mas=(), pie=""):
    """Un PDF como el de cualquier proveedor. `lineas`: [(concepto, importe)]; `iva`: [(tipo, base, cuota)]; `mas`: lo que va entre el IVA y el total (la
    retención, el recargo); `escaneo`: como una foto."""
    filas = [(50, 780, 20, emisor), (50, 760, 10, f"NIF {nif}"), (50, 745, 10, "Calle Inventada, 1"),
             (360, 780, 14, "FACTURA"), (360, 760, 11, f"Número: {numero}"), (360, 744, 11, f"Fecha: {fecha}"),
             (50, 690, 10, f"Cliente: {cliente['nombre']}"), (50, 676, 10, f"NIF {cliente['nif']}"),
             (50, 630, 10, "Concepto"), (480, 630, 10, "Importe")]
    filas += [z for i, (que, cuanto) in enumerate(lineas) for z in ((50, 608 - 18 * i, 11, que), (480, 608 - 18 * i, 11, cuanto))]
    filas += [z for i, (tipo, base, cuota) in enumerate(iva)
              for z in ((250, 240 - 18 * i, 11, f"Base {base}"), (370, 240 - 18 * i, 11, f"IVA {tipo} %"), (480, 240 - 18 * i, 11, cuota))]
    filas += [z for i, (que, cuanto) in enumerate(mas, len(iva)) for z in ((300, 240 - 18 * i, 11, que), (480, 240 - 18 * i, 11, cuanto))]
    filas += [(50, 120, 10, pie)] * bool(pie) + [(370, 160, 15, "TOTAL"), (460, 160, 15, f"{total} €")]
    f.write_bytes(pdf(filas))
    if escaneo and shutil.which(IMAGEMAGICK):  # como una foto: torcida, gris y con algo de ruido (sin ImageMagick, se queda en PDF)
        with tempfile.TemporaryDirectory() as c:
            subprocess.run(["pdftoppm", "-r", "130", "-singlefile", "-png", str(f), f"{c}/p"], check=True)
            subprocess.run([IMAGEMAGICK, f"{c}/p.png", "-background", "#d9d6cf", "-rotate", "0.7", "-blur", "0x0.6", "-fill", "#e9e5da",
                            "-tint", "40", "-quality", "70", f"{c}/p.jpg"], check=True)
            subprocess.run([IMAGEMAGICK, f"{c}/p.jpg", str(f)], check=True)


def crear(carpeta):
    b = Bandeja(carpeta)
    b.negocio = CLIENTE
    pan, bebidas, taller = ("Panadería Inventada SL", "B00000018"), ("Bebidas de Mentira SL", "B00000026"), ("Taller Ficticio SL", "B00000034")
    casos = [  # fichero, proveedor, número, fecha, conceptos, IVA, total, escaneo, fallos de la 1.ª lectura, de la 2.ª
        ("pan enero.pdf", pan, "PI-0101", "2026-01-31", [("Pan de enero", "210,00")], [(4, "210,00", "8,40")], "218,40", False, {}, {}),
        ("pan febrero.pdf", pan, "PI-0140", "2026-02-28", [("Pan de febrero", "198,50")], [(4, "198,50", "7,94")], "206,44", False, {}, {}),
        ("bebidas 1.pdf", bebidas, "7.B3.00145", "2026-02-03", [("Refrescos", "120,00"), ("Agua", "35,50")], [(10, "155,50", "15,55")], "171,05", True, {}, {}),
        ("bebidas 2.pdf", bebidas, "7.B3.00162", "2026-02-17", [("Refrescos", "96,00")], [(10, "96,00", "9,60")], "105,60", True, {}, {}),
        ("bebidas 3.pdf", bebidas, "7.B3.00188", "2026-03-03", [("Refrescos", "64,20"), ("Cerveza", "90,00")],
         [(10, "64,20", "6,42"), (21, "90,00", "18,90")], "179,52", True, {"numero_factura": "7.83.00188"}, {}),
        ("taller.pdf", taller, "2026/31", "2026-03-11", [("Reparación de la cafetera", "140,00"), ("Piezas", "38,00")],
         [(21, "178,00", "37,38")], "215,38", False, {"numero_factura": "", "iva": [], "total": "178,00"}, None),
    ]
    for nombre, (emisor, nif), numero, fecha, conceptos, iva, total, escaneo, fallo, fallo2 in casos:
        f = Path(carpeta) / nombre
        factura(f, emisor, nif, numero, "/".join(reversed(fecha.split("-"))), conceptos, iva, total, escaneo)
        bien = {"emisor": emisor, "nif_emisor": nif, "numero_factura": numero, "fecha": fecha, "recargo": "", "retencion": "", "total": total,
                "iva": [{"tipo": t, "base": x, "cuota": y} for t, x, y in iva]}
        texto, origen = leer_texto(f)
        (i, _), = b.nuevas()
        b.guardar(i, f, texto, {"leido": normalizar({**bien, **fallo}), "visto": escaneo, "escaneo": origen == "escaneo", "coste": 0,
                                "contraste": normalizar({**bien, **fallo2}) if escaneo else None})
    f = Path(carpeta) / "descarga de un portal.pdf"
    f.write_text("<!doctype html><title>Inicia sesión</title>")
    (i, _), = b.nuevas()
    b.guardar(i, f, "", {"leido": None, "contraste": None, "visto": False, "coste": 0})
    for nombre, x in (("luz marzo.xml", LUZ), ("aceite.xml", ACEITE)):
        (Path(carpeta) / nombre).write_text(x, encoding="utf-8")
    b.meter_electronicas()
    # para probar la pantalla del banco: no se añade solo
    (Path(carpeta) / "extracto del banco.csv").write_text("""Cuenta;ES00 0000 0000 00 0000001234

Fecha;Fecha valor;Movimiento;Más datos;Importe;Saldo
02/02/2026;02/02/2026;RECIBO;PANADERIA INVENTADA S.L. | B00000018001;-218,40;4.781,60
05/02/2026;05/02/2026;TGSS CUOTA AUTONOMOS;ENERO;-310,00;4.471,60
20/02/2026;20/02/2026;RECIBO;BEBIDAS DE MENTI;-276,65;4.194,95
02/03/2026;02/03/2026;RECIBO;PANADERIA INVENTADA S.L. | B00000018001;-206,44;3.988,51
05/03/2026;05/03/2026;TGSS CUOTA AUTONOMOS;FEBRERO;-310,00;3.678,51
06/03/2026;06/03/2026;INGRESO EFECTIVO;;1.500,00;5.178,51
12/03/2026;12/03/2026;COMPRA TARJ. 1234;CAFETERAS TF;-215,38;4.963,13
20/03/2026;20/03/2026;COMPRA TARJ. 1234;FERRETERIA SIN FACTURA;-48,90;4.914,23
31/03/2026;31/03/2026;COMISION MANTENIMIENTO;;-12,00;4.902,23
""")
