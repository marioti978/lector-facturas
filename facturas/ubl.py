"""La factura emitida en UBL 2.5 con el perfil de la solución pública de facturación electrónica de la AEAT (SPFE): la factura
electrónica entre empresas del RD 238/2026, con el contenido del anexo I de la Orden HAC/1028/2026 (`docs/spfe/`).

Solo facturas completas (F1) y sus rectificativas (R1) a clientes en España: es lo que va a la SPFE. Cada línea lleva su categoría
de IVA (S, E, O o N si el cliente está en recargo de equivalencia) y la clave de régimen 01; las rectificativas, el tipo R1 y la
modalidad «por diferencias» (I), que es como rectifica el programa. Sin firma: la SPFE no la pide (art. 3.6 de la Orden).

La retención de IRPF, como dice el anexo I (grupos BG-34 y BG-ES-4, lista L5): en `cac:WithholdingTaxTotal` (base, tipo, importe, esquema
«WTH» y la clave L5 de la retención) y en una `cac:CollectionInvoiceLine` con la clave «RETE» (lista L7) y el importe que resta del
total a pagar (BT-179, en `cbc:TaxInclusiveLineExtensionAmount`, y BT-180, en `cac:Item/cbc:Description`: rutas que da la validación de
la AEAT, no la Orden; en negativo, porque se paga menos).

Los suplidos (`fondos`) van cada uno en su `cac:CollectionInvoiceLine` con la clave «SUPL» (BG-34, «cargos en nombre de un tercero»), y la
provisión que se descuenta, en `cbc:PrepaidAmount` (BT-113, «importe pagado»: no es para los anticipos que ya llevaron su IVA)."""

from .comprobar import fecha_escrita
from .facturae import E, c14n, en_espana
from .emitir import SOLO_IVA, NoSePuede
from .fondos import sumas
from . import verifactu as vf
from .importes import importe_linea

IN = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
PERFIL = "urn:aeat:names:specification:schema:profile:B2B"  # BT-23
ESPECIFICACION = (
    "urn:cen.eu:en16931:2026#conformant#urn:aeat.es:spfe:1.0.0:extended"  # BT-24
)
AEAT = "urn:aeat:names:specification:schema:"  # calificador de las listas L8 y L10 (la L7, con «add:» detrás)
DESDE = "2026-10-06"  # BR-ES-CO-1: entrada en vigor de la Orden
RETENCION_L5 = "01"  # lista L5: art. 75.1.c), inciso primero, del Reglamento del IRPF (rendimientos de actividades profesionales)
# causa del IVA al 0 % (las de VERI*FACTU) → categoría (lista L4) y código VATEX (BT-121); E2 y E5 son a clientes de fuera
EXENCION = {
    "E1": ("E", "VATEX-ES-IVA20"),
    "E3": ("E", "VATEX-ES-IVA22"),
    "E4": ("E", "VATEX-ES-IVA23/24"),
    "E6": ("E", "VATEX-ES-OTROS"),
    "N1": ("O", "VATEX-ES-N1"),
    "N2": ("O", "VATEX-ES-N2"),
    "S2": ("AE", "VATEX-EU-AE"),  # inversión del sujeto pasivo: al 0 %, con el número de IVA de los dos (BR-AE)
}


def _d(n):
    return f"{n:.2f}"


def _eur(etiqueta, n):
    return E(etiqueta, _d(n), currencyID="EUR")


def _exacto(n, minimo=2):
    """Una cantidad o un precio con los decimales que se escribieron (hasta 8), y `minimo` siempre."""
    entero, _, dec = f"{n:.8f}".partition(".")
    dec = dec.rstrip("0").ljust(minimo, "0")
    return entero + ("." + dec if dec else "")


def _categoria(l, recargo):
    if l.get("causa"):
        if l["causa"] not in EXENCION:
            raise NoSePuede(
                f"Una línea con la causa {l['causa']} (exportación o entrega a otro país de la UE) no va a la SPFE."
            )
        return EXENCION[l["causa"]]
    return ("N", None) if recargo else ("S", None)


def _parte(etiqueta, nombre, nif, direccion, quien):
    calle, cp, pueblo, provincia = en_espana(direccion, quien)
    return E(
        etiqueta,
        E(
            "cac:Party",
            E(
                "cac:PostalAddress",
                E("cbc:StreetName", calle),
                E("cbc:CityName", pueblo),
                E("cbc:PostalZone", cp),
                E("cbc:CountrySubentity", provincia),
                E("cac:Country", E("cbc:IdentificationCode", "ES")),
            ),
            # BT-32 (NIF, «LOC» con schemeID «FC») y BT-30 igual (BR-ES-CO-10)
            E(
                "cac:PartyTaxScheme",
                E("cbc:CompanyID", nif, schemeID="FC"),
                E("cac:TaxScheme", E("cbc:ID", "LOC")),
            ),
            E(
                "cac:PartyLegalEntity",
                E("cbc:RegistrationName", nombre),
                E("cbc:CompanyID", nif),
            ),
        ),
    )


def _documento(codigo, *hijos):
    return E("cac:AdditionalDocumentReference", E("cbc:ID", AEAT + codigo), *hijos)


def factura(f, emisor, direccion, entorno="pruebas"):
    """El elemento raíz `Invoice` de una factura emitida."""
    if f["tipo"] in SOLO_IVA:
        raise NoSePuede("La rectificativa de lo que no se ha cobrado, que solo baja el IVA, se manda en PDF: en UBL no se prepara.")
    if f["tipo"] not in ("F1", "R1"):
        raise NoSePuede(
            "A la SPFE solo van las facturas completas, con los datos del cliente; un tique (factura simplificada) no."
        )
    if f.get("anulada"):
        raise NoSePuede("Esa factura está anulada.")
    c = f["destinatario"]
    if c.get("pais", "ES") != "ES":
        raise NoSePuede(
            "A la SPFE van las facturas a empresas y profesionales de España; esta es a un cliente de otro país."
        )
    if f["fecha"] < DESDE:
        raise NoSePuede(
            "La SPFE no admite facturas anteriores al 6 de octubre de 2026."
        )
    recargo = bool(c.get("recargo"))
    categorias = [_categoria(l, recargo) for l in f["lineas"]]
    if any(k == "O" for k, _ in categorias) and len({k for k, _ in categorias}) > 1:
        # EN 16931 (BR-O-11 a BR-O-14): lo no sujeto no comparte factura con otras categorías
        raise NoSePuede(
            "Lo no sujeto a IVA no puede ir en la misma factura electrónica que otras líneas: la norma europea lo impide."
        )
    rect = f["tipo"] == "R1"
    # la mención del criterio de caja, delante de la descripción en la nota de la factura (BT-22). La clave de régimen de cada línea se
    # queda en 01: la lista del anexo I no está en `docs/spfe/` para saber si admite la 07
    nota = ". ".join(t for t in (vf.mencion_caja(f), vf.mencion_inversion(f), f.get("descripcion")) if t)
    cabeza = [
        E("cbc:CustomizationID", ESPECIFICACION),
        E("cbc:ProfileID", PERFIL),
        E("cbc:ID", f["numserie"]),
        E("cbc:IssueDate", f["fecha"]),
        E("cbc:DueDate", f["vence"]) if f.get("vence") else None,
        E("cbc:InvoiceTypeCode", "384" if rect else "380"),
        E("cbc:Note", nota[:500]) if nota else None,
        E("cbc:TaxPointDate", f["fecha_operacion"])
        if f.get("fecha_operacion")
        else None,
        E("cbc:DocumentCurrencyCode", "EUR"),
    ]
    if rect:
        de = f["rectificadas"][0]
        cabeza.append(
            E(
                "cac:BillingReference",
                E(
                    "cac:InvoiceDocumentReference",
                    E("cbc:ID", de["numserie"]),
                    E("cbc:IssueDate", de["fecha"]),
                ),
            )
        )
    cabeza.append(
        _documento(
            "QR",
            E(
                "cbc:UUID",
                vf.url_qr(
                    emisor["nif"], f["numserie"], f["fecha"], f["total"], entorno
                ),
            ),
            E("cbc:DocumentDescription", "VERIFACTU"),
        )
    )
    if rect:
        cabeza += [
            _documento("RECT:TIPO", E("cbc:DocumentTypeCode", "R1")),
            _documento("RECT:MODALIDAD", E("cbc:DocumentTypeCode", "I")),
        ]

    subtotales = []
    for x in f["desglose"]:
        k, vatex = (
            ("N", None)
            if recargo and x["tipo"]
            else EXENCION.get(x.get("causa"), ("S", None))
        )
        motivo = (
            [
                E("cbc:TaxExemptionReasonCode", vatex),
                E("cbc:TaxExemptionReason", vf.CAUSAS[x["causa"]]),
            ]
            if vatex
            else []
        )
        tramos = [(x["tipo"], x["cuota"])] + (
            [(x["recargo"], x["cuota_recargo"])] if x.get("recargo") else []
        )
        for (
            tipo,
            cuota,
        ) in tramos:  # en recargo, dos desgloses N: el IVA y el recargo (BR-ES-N-2)
            subtotales.append(
                E(
                    "cac:TaxSubtotal",
                    _eur("cbc:TaxableAmount", x["base"]),
                    _eur("cbc:TaxAmount", cuota),
                    E(
                        "cac:TaxCategory",
                        E("cbc:ID", k),
                        # lo no sujeto, sin tipo como su línea: la AEAT empareja línea y desglose también por el tipo (BR-CO-18)
                        E("cbc:Percent", _d(tipo)) if k != "O" else None,
                        *motivo,
                        E("cac:TaxScheme", E("cbc:ID", "VAT")),
                    ),
                )
            )
    neto, provision = round(sum(x["base"] for x in f["desglose"]), 2), sumas(f)[1]
    lineas = []
    for n, (l, (k, vatex)) in enumerate(zip(f["lineas"], categorias), 1):
        importe = importe_linea(l)
        cantidad = (
            -l["cantidad"] if l["precio"] < 0 else l["cantidad"]
        )  # el precio no puede ser negativo (BR-27): lo es la cantidad
        lineas.append(
            E(
                "cac:InvoiceLine",
                E("cbc:ID", str(n)),
                E("cbc:InvoicedQuantity", _exacto(cantidad, 0), unitCode="C62"),
                _eur("cbc:LineExtensionAmount", importe),
                E(
                    "cac:Item",
                    E("cbc:Name", (l["concepto"] or "Venta")[:200]),
                    E(
                        "cac:ClassifiedTaxCategory",
                        E("cbc:ID", k),
                        # lo no sujeto no lleva tipo en la línea (BR-O-05); lo exento y lo no sujeto, su motivo también en la
                        # línea (EN 16931 de 2026, BT-194 y 195; si no, la AEAT da SPFE-LIST-10 y BR-CO-18)
                        E("cbc:Percent", _d(l["tipo"])) if k != "O" else None,
                        *([E("cbc:TaxExemptionReasonCode", vatex), E("cbc:TaxExemptionReason", vf.CAUSAS[l["causa"]])] if vatex else []),
                        E("cac:TaxScheme", E("cbc:ID", "VAT")),
                    ),
                    E(
                        "cac:AdditionalItemProperty",
                        E("cbc:Name", AEAT + "lin:REGI"),
                        E("cbc:Value", "01"),
                        E("cbc:ValueQualifier", "IVA"),
                    ),
                ),
                # el precio, con sus decimales (BT-146 no los limita): con dos, cantidad × precio dejaría de dar el importe de la línea
                E("cac:Price", E("cbc:PriceAmount", _exacto(abs(l["precio"])), currencyID="EUR")),
            )
        )
    return E(
        "in:Invoice",
        *cabeza,
        _parte(
            "cac:AccountingSupplierParty",
            emisor["nombre"],
            emisor["nif"],
            direccion,
            "tu negocio",
        ),
        _parte(
            "cac:AccountingCustomerParty",
            c["nombre"],
            c["nif"],
            c.get("direccion", ""),
            "el cliente",
        ),
        # la cuenta en la que se paga, por transferencia (30), como en la factura de ejemplo de la AEAT
        E("cac:PaymentMeans", E("cbc:PaymentMeansCode", "30", listID="UN/ECE 4461"),
          E("cac:PayeeFinancialAccount", E("cbc:ID", f["iban"], schemeID="IBAN"))) if f.get("iban") else None,
        # con importe a pagar, hace falta el vencimiento o las condiciones de pago (BR-CO-25)
        E("cac:PaymentTerms", E("cbc:Note", "Según lo acordado con el cliente."))
        if f.get("a_pagar", f["total"]) > 0 and not f.get("vence")
        else None,
        E("cac:TaxTotal", _eur("cbc:TaxAmount", f["cuota"]), *subtotales),
        *_retencion(f.get("retencion"), neto),
        E(
            "cac:LegalMonetaryTotal",
            _eur("cbc:LineExtensionAmount", neto),
            _eur("cbc:TaxExclusiveAmount", neto),
            _eur("cbc:TaxInclusiveAmount", f["total"]),
            _eur("cbc:PrepaidAmount", provision) if provision else None,
            _eur("cbc:PayableAmount", f.get("a_pagar", f["total"])),
        ),
        *_cobro_retencion(f.get("retencion")),
        *_suplidos(f.get("fondos")),
        *lineas,
        ns={"in": IN, "cac": CAC, "cbc": CBC},
    )


def _retencion(r, base):
    """BG-ES-4 (y BT-ES-17): la retención practicada, en `cac:WithholdingTaxTotal`."""
    if not r:
        return []
    return [E("cac:WithholdingTaxTotal", _eur("cbc:TaxAmount", r["importe"]),
              E("cac:TaxSubtotal", _eur("cbc:TaxableAmount", base), _eur("cbc:TaxAmount", r["importe"]),
                E("cac:TaxCategory", E("cbc:ID", "S"), E("cbc:Percent", _d(r["tipo"])),
                  E("cac:TaxScheme", E("cbc:ID", "WTH"), E("cbc:TaxTypeCode", RETENCION_L5)))))]


def _cargo(clave, importe, texto):
    """Una línea del grupo BG-34, lo que cambia lo que se paga sin ser de la factura: BT-179 en `cbc:TaxInclusiveLineExtensionAmount` y BT-180 en
    `cac:Item/cbc:Description` (así lo pide la validación de la AEAT, SPFE-CORE-48; la Orden no da su ruta). `cbc:LineExtensionAmount` es
    obligatorio en la línea: lleva lo mismo (BR-CO-16: BT-115 = BT-112 − BT-113 + BT-179 + BT-114)."""
    # el código de la lista L7 va con su calificador delante, como los de L8 y L10 (sin él, la AEAT da SPFE-LIST-15)
    return E("cac:CollectionInvoiceLine", E("cbc:ID", AEAT + "add:" + clave), _eur("cbc:LineExtensionAmount", importe),
             _eur("cbc:TaxInclusiveLineExtensionAmount", importe), E("cac:Item", E("cbc:Description", texto), E("cbc:Name", texto)))


def _cobro_retencion(r):
    """La retención, con la clave RETE (BT-ES-16) y en negativo: lo que resta del total a pagar."""
    return [_cargo("RETE", -r["importe"], f"Retención IRPF {r['tipo']:g} %".replace(".", ","))] if r else []


def _suplidos(fondos):
    """Lo pagado en nombre y por cuenta del cliente, con la clave SUPL (BT-ES-10)."""
    return [_cargo("SUPL", x["importe"], f"Suplido del {fecha_escrita(x['fecha'])}: {x['concepto']}, a {x['tercero']}"[:200]) for x in (fondos or {}).get("suplidos", ())]


def escrito(raiz):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + c14n(raiz)).encode()
