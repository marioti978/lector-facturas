"""Lee facturas electrónicas (Facturae, UBL y CII, también la CII que va dentro de un PDF: Factur-X o ZUGFeRD). Los datos los escribió el programa del proveedor: no hace falta la IA ni cuesta nada.

La firma no se comprueba; si la trae, se dice. Los formatos admitidos entre empresas están en el RD 238/2026."""
import re
import xml.etree.ElementTree as ET
from datetime import date

from . import isp
from .comprobar import cuentas
from .importes import iva_ue_valido, nif_extranjero, nif_valido, solo_codigo, solo_codigo_nif

FORMATOS = {".xml", ".xsig"}
MAXIMO = 30_000_000
IMPUESTOS = {"02": "IPSI", "03": "IGIC"}
RECARGOS = {5.2, 1.4, .5, 1.75, .62}  # en UBL el recargo de equivalencia llega como un impuesto más
PAGOS_FACTURAE = {"01": "Al contado", "02": "Recibo domiciliado", "03": "Recibo", "04": "Transferencia", "05": "Letra aceptada", "11": "Cheque", "19": "Tarjeta"}
TIPOS_CII = {"380": 1, "381": -1, "384": 1, "389": 1, "751": 1}  # factura, abono, corrección, autofactura, a efectos contables
PAGOS_UBL = {"10": "Efectivo", "20": "Cheque", "30": "Transferencia", "31": "Transferencia", "48": "Tarjeta", "49": "Recibo domiciliado", "58": "Transferencia", "59": "Recibo domiciliado"}


# Sin IVA y de un proveedor con número de IVA de otro país de la UE: es una compra intracomunitaria. Con un proveedor ya aprobado antes, pasa sola.
COMPRA_UE = "compra en otro país de la UE: el IVA lo declaras tú (en las dos columnas del 303) y va al 349; mira que es para el negocio"


SIN_IVA = "sin IVA: mira si es exenta o si el IVA lo declaras tú"


class NoSeEntiende(Exception):
    """El mensaje es para quien revisa la factura."""


def leer(crudo):
    """Una lectura por factura: un fichero Facturae puede traer varias."""
    if len(crudo) > MAXIMO:
        raise NoSeEntiende("el fichero es demasiado grande para ser una factura electrónica")
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)", crudo.replace(b"\0", b"")):  # una factura no los lleva y sirven para colgar el programa
        raise NoSeEntiende("no es una factura electrónica")
    try:
        raiz = ET.fromstring(crudo)
    except (ET.ParseError, LookupError, ValueError):
        raise NoSeEntiende("el fichero está roto o no es una factura electrónica") from None
    firmada = False
    for e in raiz.iter():
        if not isinstance(e.tag, str):
            continue
        e.tag = e.tag.rsplit("}", 1)[-1]
        firmada |= e.tag == "SignatureValue"
    try:
        for e in raiz.iter():  # la firma puede ir dentro de la factura o por fuera
            if e.tag == "Facturae":
                salen = [_facturae(e, f) for f in e.findall("Invoices/Invoice")]
                break
            if e.tag in ("Invoice", "CreditNote") and e.find("LegalMonetaryTotal") is not None:
                salen = [_ubl(e)]
                break
            if e.tag == "CrossIndustryInvoice":
                salen = [_cii(e)]
                break
        else:
            salen = []
    except (ValueError, OverflowError):
        raise NoSeEntiende("la factura electrónica tiene un importe o una fecha que no se entiende") from None
    except (AttributeError, TypeError, KeyError, IndexError, ArithmeticError):
        # le falta una parte que el formato da por segura: es un fichero de otro, y que esté a medias no puede dejar la carpeta sin abrir
        # (un UBL con un impuesto sin su importe tumbaba «revisar», «leer» y la puerta del programa)
        raise NoSeEntiende("a la factura electrónica le falta algo que tenía que llevar: está a medias o mal hecha") from None
    if not salen:
        raise NoSeEntiende("no es una factura electrónica")
    for s in salen:
        s["ficha"]["firmada"] = firmada
    return salen


def motivos(l, nif_propio=""):
    """Por qué tiene que verla una persona. Los datos no se han podido leer mal, pero sí pueden venir mal."""
    declaro = isp.menciona(*l["avisos"])  # que el IVA lo declara quien la recibe: va con lo de no llevar IVA, no aparte
    d, m = l["leido"], cuentas(l["leido"]) + [a for a in l["avisos"] if not isp.menciona(a)]
    nif = solo_codigo_nif(d["nif_emisor"])
    if nif_propio and nif == solo_codigo_nif(nif_propio):
        m.append("ese NIF es el tuyo: la factura la has emitido tú")
    elif not nif_valido(nif) and not nif_extranjero(nif):
        m.append("NIF del emisor no válido o no está")
    cliente = l["cliente"]["nif"]
    if nif_propio and cliente != solo_codigo_nif(nif_propio):
        m.append(f"está a nombre de otro: «{l['cliente']['nombre']} {cliente}»".replace(" »", "»"))
    if d["iva"] and not any(x["tipo"] for x in d["iva"]):
        if nif_extranjero(nif) and not nif_valido(nif):
            m.append(COMPRA_UE if iva_ue_valido(nif) else f"compra en otro país de la UE, pero el número de IVA {nif} no tiene la forma de su país: "
                     "pídele el bueno al proveedor (sin él, Hacienda puede no admitir la compra como intracomunitaria)")
        else:
            m.append(isp.MOTIVO if declaro else SIN_IVA)
    elif declaro:
        m.append(isp.MOTIVO)
    if not solo_codigo(d["numero_factura"]):
        m.append("sin número de factura")
    if not d["fecha"]:
        m.append("sin fecha")
    elif d["fecha"] > date.today().isoformat():
        m.append("la fecha es futura")
    return m


def _texto(e, *rutas):
    """El primero que tenga algo escrito."""
    for r in rutas:
        v = " ".join((e.findtext(r) or "").split()) if e is not None else ""
        if v:
            return v
    return ""


def _n(e, ruta, falta=0.0):
    v = _texto(e, ruta)
    if not v:
        return falta
    if not re.fullmatch(r"[+-]?\d{1,15}(\.\d+)?([eE][+-]?\d{1,2})?", v):
        raise ValueError(v)
    return float(v)


def _lo_dice(f):
    """La mención de la inversión del sujeto pasivo, en cualquier sitio de la factura: cada programa la pone en uno (Facturae no tiene el suyo)."""
    return [isp.MOTIVO] if any(isp.menciona(e.text) for e in f.iter() if e.text) else []


def _fecha(e, ruta):
    v = _texto(e, ruta)[:10]
    return date.fromisoformat(v).isoformat() if v else ""


def _desglose(lineas):
    """Una línea por tipo de IVA, como en el 303."""
    por = {}
    for tipo, base, cuota in lineas:
        x = por.setdefault(tipo, [0, 0])
        x[0] += base
        x[1] += cuota
    return [{"tipo": int(t) if t == int(t) else t, "base": round(b, 2), "cuota": round(c, 2)} for t, (b, c) in por.items() if b or c]


def _facturae(raiz, f):
    avisos = []

    def parte(quien):
        p = raiz.find(f"Parties/{quien}")
        persona = " ".join(x for x in (_texto(p, f"Individual/{c}") for c in ("Name", "FirstSurname", "SecondSurname")) if x)
        return {"nombre": _texto(p, "LegalEntity/CorporateName") or persona, "nif": solo_codigo_nif(_texto(p, "TaxIdentification/TaxIdentificationNumber")),
                "cp": _texto(p, "LegalEntity/AddressInSpain/PostCode", "Individual/AddressInSpain/PostCode")}
    vende, compra = parte("SellerParty"), parte("BuyerParty")
    c, dato, t = f.find("InvoiceHeader"), f.find("InvoiceIssueData"), f.find("InvoiceTotals")
    serie, numero = _texto(c, "InvoiceSeriesCode"), _texto(c, "InvoiceNumber")
    if serie and not solo_codigo(numero).startswith(solo_codigo(serie)):
        numero = f"{serie}-{numero}"
    clase = _texto(c, "InvoiceClass")
    if clase.startswith("C"):
        avisos.append("el proveedor la manda como copia: mira si ya tienes el original")
    if clase.endswith("R") and _texto(c, "Corrective/CorrectionMethod") == "01":
        otra = "-".join(x for x in (_texto(c, "Corrective/InvoiceSeriesCode"), _texto(c, "Corrective/InvoiceNumber")) if x)
        avisos.append(f"sustituye entera a otra factura: aparta la anterior «{otra}» si la tienes")
    if _texto(dato, "InvoiceCurrencyCode") not in ("EUR", ""):
        avisos.append("los importes no están en euros: escribe el total en euros")
    lineas, recargo = [], 0
    for x in f.findall("TaxesOutputs/Tax"):
        codigo = _texto(x, "TaxTypeCode")
        if codigo != "01":
            avisos.append(f"lleva {IMPUESTOS.get(codigo, 'otro impuesto')}, que no es IVA")
        lineas.append((_n(x, "TaxRate"), _n(x, "TaxableBase/TotalAmount"), _n(x, "TaxAmount/TotalAmount")))
        recargo += _n(x, "EquivalenceSurchargeAmount/TotalAmount")
    avisos += _lo_dice(f)
    retencion = _n(t, "TotalTaxesWithheld")
    datos = {"emisor": vende["nombre"], "nif_emisor": vende["nif"], "numero_factura": numero, "fecha": _fecha(dato, "IssueDate"), "iva": _desglose(lineas),
             "recargo": round(recargo, 2), "retencion": round(retencion, 2), "total": round(_n(t, "InvoiceTotal"), 2)}
    pagos = [{"fecha": _fecha(p, "InstallmentDueDate"), "importe": round(_n(p, "InstallmentAmount"), 2), "como": PAGOS_FACTURAE.get(_texto(p, "PaymentMeans"), "")}
             for p in f.findall("PaymentDetails/Installment")]
    conceptos = [{"texto": _texto(x, "ItemDescription")[:300], "cantidad": _n(x, "Quantity"), "precio": _n(x, "UnitPriceWithoutTax"), "importe": round(_n(x, "GrossAmount"), 2)}
                 for x in f.findall("Items/InvoiceLine")]
    return {"leido": datos, "cliente": {k: compra[k] for k in ("nombre", "nif")}, "avisos": list(dict.fromkeys(avisos)),
            "ficha": {"formato": "Facturae", "conceptos": conceptos, "pagos": pagos, "a_pagar": round(_n(t, "TotalExecutableAmount", datos["total"]), 2),
                      "cp_emisor": vende["cp"]}}


def _ubl(f):
    avisos = []

    def parte(quien):
        p = f.find(f"{quien}/Party")
        nif = next((_texto(x, "CompanyID") for x in (p.findall("PartyTaxScheme") if p is not None else ()) if _texto(x, "TaxScheme/ID") in ("VAT", "")), "")
        return {"nombre": _texto(p, "PartyLegalEntity/RegistrationName", "PartyName/Name"), "nif": solo_codigo_nif(nif or _texto(p, "PartyLegalEntity/CompanyID", "PartyIdentification/ID")),
                "cp": _texto(p, "PostalAddress/PostalZone") if _texto(p, "PostalAddress/Country/IdentificationCode") in ("ES", "") else ""}
    vende, compra = parte("AccountingSupplierParty"), parte("AccountingCustomerParty")
    tipo = _texto(f, "InvoiceTypeCode", "CreditNoteTypeCode")
    t = f.find("LegalMonetaryTotal")
    # un abono trae los importes en positivo; si ya vienen en negativo (hay quien los escribe así), se dejan: salían en positivo, como un gasto
    signo = -1 if (f.tag == "CreditNote" or tipo in ("381", "396")) and _n(t, "TaxInclusiveAmount") >= 0 else 1
    if tipo == "384":
        otra = _texto(f, "BillingReference/InvoiceDocumentReference/ID")
        avisos.append(f"corrige a otra factura: mira si sustituye a la anterior «{otra}»")
    # la moneda de la factura: la que dice o, si no lo dice (no es obligatorio), la de su total. Sin ella, todos los impuestos se
    # tomaban por «de otra moneda» y la factura se quedaba sin IVA
    moneda = _texto(f, "DocumentCurrencyCode") or next(
        (x.get("currencyID") for r in ("TaxInclusiveAmount", "PayableAmount") if (x := t.find(r)) is not None and x.get("currencyID")), "")
    if moneda not in ("EUR", ""):
        avisos.append("los importes no están en euros: escribe el total en euros")
    lineas, recargo = [], 0
    for x in f.findall("TaxTotal/TaxSubtotal"):
        if (cuota := x.find("TaxAmount")) is not None and cuota.get("currencyID", moneda) != moneda:
            continue  # el total del impuesto en otra moneda
        cat, pct = x.find("TaxCategory"), _n(x, "TaxCategory/Percent")
        que = _texto(cat, "TaxScheme/ID")
        if pct in RECARGOS and pct:
            recargo += _n(x, "TaxAmount")
            continue
        if que not in ("VAT", ""):
            avisos.append(f"lleva {que}, que no es IVA")
        if _texto(cat, "ID") in ("L", "M"):
            avisos.append("lleva IGIC o IPSI, que no es IVA")
        if _texto(cat, "ID") == "AE":
            avisos.append(isp.MOTIVO)
        lineas.append((pct, signo * _n(x, "TaxableAmount"), signo * _n(x, "TaxAmount")))
    avisos += _lo_dice(f)
    retencion = sum(_n(x, "TaxAmount") for x in f.findall("WithholdingTaxTotal"))
    total = signo * (_n(t, "TaxInclusiveAmount") - retencion)
    datos = {"emisor": vende["nombre"], "nif_emisor": vende["nif"], "numero_factura": _texto(f, "ID"), "fecha": _fecha(f, "IssueDate"), "iva": _desglose(lineas),
             "recargo": round(signo * recargo, 2), "retencion": round(signo * retencion, 2), "total": round(total, 2)}
    como = PAGOS_UBL.get(_texto(f, "PaymentMeans/PaymentMeansCode"), "")
    vence, pagar = _fecha(f, "DueDate") or _fecha(f, "PaymentMeans/PaymentDueDate"), round(signo * _n(t, "PayableAmount"), 2)
    conceptos = []
    for x in f.findall("InvoiceLine") + f.findall("CreditNoteLine"):
        cantidad = "CreditedQuantity" if x.tag == "CreditNoteLine" else "InvoicedQuantity"
        conceptos.append({"texto": _texto(x, "Item/Name", "Item/Description")[:300], "cantidad": signo * _n(x, cantidad), "precio": _n(x, "Price/PriceAmount"),
                          "importe": round(signo * _n(x, "LineExtensionAmount"), 2)})
    return {"leido": datos, "cliente": {k: compra[k] for k in ("nombre", "nif")}, "avisos": list(dict.fromkeys(avisos)),
            "ficha": {"formato": "UBL", "cp_emisor": vende["cp"], "conceptos": conceptos, "pagos": [{"fecha": vence, "importe": pagar, "como": como}] if vence or como else [], "a_pagar": pagar}}


def _fecha_cii(e, ruta):
    """CII escribe las fechas como 20260331 (formato 102)."""
    v = _texto(e, ruta)
    if not v:
        return ""
    if not re.fullmatch(r"\d{8}", v):
        raise ValueError(v)
    return date(int(v[:4]), int(v[4:6]), int(v[6:])).isoformat()


def _cii(f):
    avisos = []
    doc, trato = f.find("ExchangedDocument"), f.find("SupplyChainTradeTransaction")
    if doc is None or trato is None:
        raise NoSeEntiende("la factura CII está incompleta")
    acuerdo, cobro = trato.find("ApplicableHeaderTradeAgreement"), trato.find("ApplicableHeaderTradeSettlement")

    def parte(quien):
        p = acuerdo.find(quien) if acuerdo is not None else None
        ids = p.findall("SpecifiedTaxRegistration/ID") if p is not None else []
        nif = next((x.text for x in ids if x.get("schemeID") == "VA" and x.text), "") or next((x.text for x in ids if x.text), "")
        return {"nombre": _texto(p, "Name", "SpecifiedLegalOrganization/TradingBusinessName"),
                "nif": solo_codigo_nif(nif or _texto(p, "SpecifiedLegalOrganization/ID")), "cp": _texto(p, "PostalTradeAddress/PostcodeCode"),
                "pais": _texto(p, "PostalTradeAddress/CountryID")}
    vende, compra = parte("SellerTradeParty"), parte("BuyerTradeParty")
    tipo = _texto(doc, "TypeCode")
    signo = TIPOS_CII.get(tipo, 1)
    if tipo == "384":
        otra = _texto(cobro, "InvoiceReferencedDocument/IssuerAssignedID")
        avisos.append(f"corrige a otra factura: mira si sustituye a la anterior «{otra}»")
    elif tipo not in TIPOS_CII:
        avisos.append("el tipo de documento no es el de una factura normal: mira qué es")
    moneda = _texto(cobro, "InvoiceCurrencyCode")
    if moneda not in ("EUR", ""):
        avisos.append("los importes no están en euros: escribe el total en euros")
    lineas, recargo = [], 0
    for x in cobro.findall("ApplicableTradeTax") if cobro is not None else ():
        pct, que, cat = _n(x, "RateApplicablePercent"), _texto(x, "TypeCode"), _texto(x, "CategoryCode")
        if pct in RECARGOS and pct:
            recargo += _n(x, "CalculatedAmount")
            continue
        if que not in ("VAT", ""):
            avisos.append(f"lleva {que}, que no es IVA")
        if cat in ("L", "M"):
            avisos.append("lleva IGIC o IPSI, que no es IVA")
        if cat == "AE":
            avisos.append(isp.MOTIVO)
        lineas.append((pct, signo * _n(x, "BasisAmount"), signo * _n(x, "CalculatedAmount")))
    avisos += _lo_dice(f)
    suma = cobro.find("SpecifiedTradeSettlementHeaderMonetarySummation") if cobro is not None else None
    datos = {"emisor": vende["nombre"], "nif_emisor": vende["nif"], "numero_factura": _texto(doc, "ID"),
             "fecha": _fecha_cii(doc, "IssueDateTime/DateTimeString"), "iva": _desglose(lineas), "recargo": round(signo * recargo, 2), "retencion": 0,
             "total": round(signo * _n(suma, "GrandTotalAmount"), 2)}
    vence = _fecha_cii(cobro, "SpecifiedTradePaymentTerms/DueDateDateTime/DateTimeString") if cobro is not None else ""
    como = PAGOS_UBL.get(_texto(cobro, "SpecifiedTradeSettlementPaymentMeans/TypeCode"), "")  # la misma lista de códigos (UNCL 4461)
    pagar = round(signo * _n(suma, "DuePayableAmount", abs(datos["total"])), 2)
    # la CII no tiene dónde poner la retención de un profesional: lo que se paga de menos sin decir por qué, o una nota que la nombra
    notas = " ".join(x.text or "" for x in (*doc.findall("IncludedNote/Content"), *(cobro.findall("SpecifiedTradePaymentTerms/Description") if cobro is not None else ())))
    menos = abs(datos["total"]) - _n(suma, "TotalPrepaidAmount") + _n(suma, "RoundingAmount") - abs(pagar)
    if menos > .005 or re.search(r"\bIRPF\b|\bretenci[oó]n", notas, re.I):
        avisos.append("puede llevar una retención de IRPF, que este formato no dice aparte: mira lo que hay que pagar y, si la lleva, escríbela")
    conceptos = [{"texto": _texto(x, "SpecifiedTradeProduct/Name")[:300], "cantidad": signo * _n(x, "SpecifiedLineTradeDelivery/BilledQuantity"),
                  "precio": _n(x, "SpecifiedLineTradeAgreement/NetPriceProductTradePrice/ChargeAmount"),
                  "importe": round(signo * _n(x, "SpecifiedLineTradeSettlement/SpecifiedTradeSettlementLineMonetarySummation/LineTotalAmount"), 2)}
                 for x in trato.findall("IncludedSupplyChainTradeLineItem")]
    return {"leido": datos, "cliente": {k: compra[k] for k in ("nombre", "nif")}, "avisos": list(dict.fromkeys(avisos)),
            "ficha": {"formato": "CII", "conceptos": conceptos, "pagos": [{"fecha": vence, "importe": pagar, "como": como}] if vence or como else [],
                      "a_pagar": pagar, "cp_emisor": vende["cp"] if vende["pais"] in ("ES", "") else ""}}


def dentro_del_pdf(f):
    """La CII que lleva dentro un PDF (Factur-X, ZUGFeRD, XRechnung), o None. Con pdfdetach, de poppler, como el texto de los PDF."""
    import subprocess
    import tempfile
    from pathlib import Path

    try:
        lista = subprocess.run(["pdfdetach", "-list", str(f)], capture_output=True, text=True, errors="replace", timeout=60).stdout
    except (OSError, subprocess.SubprocessError):  # sin poppler completo (lo dice `comprobar`) o un PDF que lo cuelga: se lee como cualquier otro
        return None
    adjuntos = re.findall(r"^\s*(\d+): (.+?)\s*$", lista, re.M)
    elegido = next((n for n, nombre in adjuntos if re.search(r"(?i)(factur-?x|zugferd|xrechnung).*\.xml$", nombre)), None)
    if not elegido:
        return None
    with tempfile.TemporaryDirectory() as t:
        sale = Path(t) / "factura.xml"

        def ocupa():
            return sale.stat().st_size if sale.exists() else 0
        try:
            with subprocess.Popen(["pdfdetach", "-save", elegido, "-o", str(sale), str(f)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as p:
                for _ in range(1200):  # un minuto. Se mira mientras lo escribe: comprimidos, unos gigas caben en un PDF de unos megas, y llenaban el disco
                    try:
                        p.wait(.05)
                        break
                    except subprocess.TimeoutExpired:
                        if ocupa() > MAXIMO:
                            break
                if p.poll() is None:
                    p.kill()
                    return None
        except OSError:
            return None
        return sale.read_bytes() if 0 < ocupa() <= MAXIMO else None
