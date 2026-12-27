"""La factura emitida en Facturae 3.2.2, firmada con XAdES-EPES según la política de firma de Facturae 3.1: la que se presenta en FACe
(facturas a las Administraciones públicas, Ley 25/2013) y una de las sintaxis admitidas entre empresas (art. 7 del RD 238/2026).

El documento se escribe ya en su forma canónica (C14N 1.0 inclusiva, sin comentarios): así lo que se firma es exactamente lo que se
escribe, sin bibliotecas de XML de fuera. La firma la hace `openssl` con la clave del certificado del negocio (RSA): la contraseña se
le pasa por una tubería y se olvida. Esquema en `docs/facturae/Facturaev3_2_2.xsd` (facturae.gob.es)."""

import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
from datetime import datetime
from pathlib import Path

from .terceros import PROVINCIAS

FE = "http://www.facturae.gob.es/formato/Versiones/Facturaev3_2_2.xml"
DS = "http://www.w3.org/2000/09/xmldsig#"
XADES = "http://uri.etsi.org/01903/v1.3.2#"
# Política de firma de Facturae 3.1 (facturae.gob.es): la huella es la de su fichero «politica_firma_v3_1_sha1.txt», no la del PDF
# que se sirve hoy, que se retocó después
POLITICA = {
    "url": "http://www.facturae.es/politica_de_firma_formato_facturae/politica_de_firma_formato_facturae_v3_1.pdf",
    "descripcion": "Política de firma electrónica para facturación electrónica con formato Facturae",
    "huella": "Ohixl6upD6av8N7pEvDABhEL6hM=",
}
PAISES3 = json.loads((Path(__file__).parent / "datos/paises3.json").read_text())
PARTICULAS = {
    "de",
    "del",
    "la",
    "las",
    "los",
    "y",
    "i",
    "da",
    "dos",
    "van",
    "von",
    "san",
    "santa",
}
# rectificativa por diferencias de la base (el programa rectifica así: las líneas llevan lo que cambia)
RAZON = ("16", "Base imponible")
METODO = ("02", "Rectificación por diferencias")


from .certificados import desde_p12  # noqa: E402
from .comprobar import fecha_escrita  # noqa: E402
from .emitir import SOLO_IVA, NoSePuede  # noqa: E402  (emitir importa este módulo solo al usarlo)
from .fondos import sumas  # noqa: E402
from .importes import eur, nif_extranjero, nif_valido  # noqa: E402
from .verifactu import NO_XML, mencion_caja, mencion_inversion  # noqa: E402
from .version import ORDEN  # noqa: E402


# ---------------------------------------------------------------- XML en forma canónica


class E:
    """Un elemento: etiqueta con su prefijo, atributos, espacios de nombres que declara y contenido (texto o elementos)."""

    def __init__(self, etiqueta, *hijos, ns=None, **atributos):
        self.etiqueta, self.ns, self.atributos = etiqueta, ns or {}, atributos
        self.hijos = [h for h in hijos if h is not None]

    def buscar(self, etiqueta):
        if self.etiqueta == etiqueta:
            return self
        for h in self.hijos:
            if isinstance(h, E) and (x := h.buscar(etiqueta)):
                return x
        return None


def _texto(s):
    return (
        NO_XML.sub("", str(s))  # un carácter de control de una factura guardada cuando aún se colaban: sin él, o no sería XML
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\r", "&#xD;")
    )


def _atributo(s):
    return (
        NO_XML.sub("", str(s))
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace('"', "&quot;")
        .replace("\t", "&#x9;")
        .replace("\n", "&#xA;")
        .replace("\r", "&#xD;")
    )


def c14n(e, ambito=None, escritos=None):
    """La forma canónica de `e`. `ambito`: espacios de nombres de sus antepasados, que en la C14N inclusiva lleva el primero."""
    escritos = dict(escritos or {})
    propios = {**(ambito or {}), **e.ns}
    nuevos = {p: u for p, u in propios.items() if escritos.get(p) != u}
    escritos.update(nuevos)
    # sin atributos con espacio de nombres: basta ordenarlos por su nombre
    cabeza = "".join(f' xmlns:{p}="{_atributo(u)}"' for p, u in sorted(nuevos.items()))
    cabeza += "".join(f' {k}="{_atributo(v)}"' for k, v in sorted(e.atributos.items()))
    dentro = "".join(
        c14n(h, None, escritos) if isinstance(h, E) else _texto(h) for h in e.hijos
    )
    return f"<{e.etiqueta}{cabeza}>{dentro}</{e.etiqueta}>"


# ---------------------------------------------------------------- la factura


def _d(n, decimales=2):
    return f"{n:.{decimales}f}"


def _exacto(n):
    """Una cantidad o un precio tal como se escribió (hasta 8 decimales), con dos como mínimo."""
    t = f"{n:.8f}".rstrip("0")
    return t + "0" * max(0, 2 - len(t.split(".")[1]))


def _importe(n):
    return E("TotalAmount", _d(n))


def _persona_fisica(nif):
    return bool(re.match(r"[0-9KLMXYZ]", nif))


def _partes_del_nombre(nombre):
    """(nombre, primer apellido, segundo) de una persona: los dos apellidos son lo último, con sus partículas («de la Fuente»)."""
    t = nombre.split()
    apellidos = []
    while t and len(apellidos) < 2:
        a = [t.pop()]
        while t and t[-1].lower() in PARTICULAS and len(t) > 1:
            a.insert(0, t.pop())
        apellidos.insert(0, " ".join(a))
    if not t:  # no queda nombre de pila: lo que se tomó por segundo apellido no lo era
        t, apellidos = apellidos[:1], apellidos[1:]
    if not apellidos:
        raise NoSePuede(
            f"«{nombre}» es una persona física: en Facturae va con su nombre y al menos un apellido."
        )
    return " ".join(t), apellidos[0], apellidos[1] if len(apellidos) > 1 else None


def en_espana(texto, quien):
    """(calle, código postal, población, provincia) de una dirección española escrita de corrido, como «Calle Mayor 1, 28001 Madrid»."""
    texto = re.sub(r"\s+", " ", str(texto or "")).strip()
    m = re.search(r"\b((?:0[1-9]|[1-4]\d|5[0-2])\d{3})\b[\s,-]*([^,]+)", texto)
    if not m:
        raise NoSePuede(f"La dirección {_de(quien)} tiene que llevar el código postal y la población, como «Calle Mayor 1, 28001 Madrid».")
    return texto[: m.start()].strip(" ,-") or texto, m[1], m[2].strip(), PROVINCIAS[m[1][:2]]


def _de(quien):
    return "del cliente" if quien == "el cliente" else f"de {quien}"


def _direccion(texto, pais, quien):
    texto = re.sub(r"\s+", " ", str(texto or "")).strip()
    if pais == "ES":
        calle, cp, pueblo, provincia = en_espana(texto, quien)
        return E("AddressInSpain", E("Address", calle[:80]), E("PostCode", cp), E("Town", pueblo[:50]), E("Province", provincia[:20]),
                 E("CountryCode", "ESP"))
    trozos = [t.strip() for t in texto.split(",") if t.strip()]
    if not trozos:
        raise NoSePuede(f"Falta la dirección {_de(quien)}.")
    pueblo = trozos[-1] if len(trozos) > 1 else trozos[0]
    # Irlanda del Norte (XI, por su número de IVA) no es un país de la ISO 3166: su domicilio está en el Reino Unido
    codigo = PAISES3.get("GB" if pais == "XI" else pais)
    if not codigo:
        raise NoSePuede(f"Facturae no tiene código de país para «{pais}» ({quien}): esa factura no se puede sacar en Facturae.")
    return E(
        "OverseasAddress",
        E("Address", ", ".join(trozos[:-1] or trozos)[:80]),
        E("PostCodeAndTown", pueblo[:50]),
        E("Province", pueblo[:20]),
        E("CountryCode", codigo),
    )


def _parte(etiqueta, nombre, nif, pais, direccion, quien, centros=None):
    residencia = "R" if pais == "ES" else "U" if pais in UE else "E"
    fisica = pais == "ES" and _persona_fisica(nif)
    domicilio = _direccion(direccion, pais, quien)
    if fisica:
        n, a1, a2 = _partes_del_nombre(nombre)
        quien_es = E(
            "Individual",
            E("Name", n[:40]),
            E("FirstSurname", a1[:40]),
            E("SecondSurname", a2[:40]) if a2 else None,
            domicilio,
        )
    else:
        quien_es = E("LegalEntity", E("CorporateName", nombre[:80]), domicilio)
    return E(
        etiqueta,
        E(
            "TaxIdentification",
            E("PersonTypeCode", "F" if fisica else "J"),
            E("ResidenceTypeCode", residencia),
            E("TaxIdentificationNumber", nif),  # el de otro país de la UE ya lleva delante sus dos letras (`emitir`)
        ),
        _centros(centros, domicilio) if centros else None,
        quien_es,
    )


UE = {
    "AT",
    "BE",
    "BG",
    "CY",
    "CZ",
    "DE",
    "DK",
    "EE",
    "EL",
    "GR",
    "FI",
    "FR",
    "HR",
    "HU",
    "IE",
    "IT",
    "LT",
    "LU",
    "LV",
    "MT",
    "NL",
    "PL",
    "PT",
    "RO",
    "SE",
    "SI",
    "SK",
}
DIR3 = (
    ("oficina", "01", "Oficina contable"),
    ("organo", "02", "Órgano gestor"),
    ("unidad", "03", "Unidad tramitadora"),
)


def _centros(dir3, domicilio):
    """Los tres códigos DIR3 que pide FACe: oficina contable, órgano gestor y unidad tramitadora (y la oficina que propone, si la hay)."""
    falta = [n for k, _, n in DIR3 if not str(dir3.get(k) or "").strip()]
    if falta:
        raise NoSePuede(
            "Para FACe faltan los códigos DIR3 de: "
            + ", ".join(falta).lower()
            + ". Los da la Administración que recibe la factura."
        )
    return E(
        "AdministrativeCentres",
        *(
            E(
                "AdministrativeCentre",
                E("CentreCode", str(dir3[k]).strip().upper()[:10]),
                E("RoleTypeCode", rol),
                domicilio,
                E("CentreDescription", nombre),
            )
            for k, rol, nombre in DIR3
        ),
    )


def _serie_y_numero(numserie):
    """«F2026-00005» → («F2026», «00005»). El de una hecha con otro programa puede no llevar serie, o pasar de las 20 letras que caben en cada casilla: lo que sobra
    va en la de la serie."""
    serie, _, numero = numserie.rpartition("-")
    return (serie, numero) if numero and len(serie) <= 20 and len(numero) <= 20 else (numserie[:-20][-20:], numserie[-20:])


def _impuestos(desglose):
    impuestos = []
    for x in desglose:
        impuestos.append(
            E(
                "Tax",
                E("TaxTypeCode", "01"),
                E("TaxRate", _d(x["tipo"])),
                E("TaxableBase", _importe(x["base"])),
                E("TaxAmount", _importe(x["cuota"])),
                E("EquivalenceSurcharge", _d(x["recargo"]))
                if x.get("recargo")
                else None,
                E("EquivalenceSurchargeAmount", _importe(x["cuota_recargo"]))
                if x.get("recargo")
                else None,
            )
        )
    return E("TaxesOutputs", *impuestos)


def _linea(l, recargo):
    from .importes import centimos, importe_linea
    from .verifactu import CAUSAS, RECARGOS

    coste = importe_linea(l)
    cuota = centimos(coste * l["tipo"] / 100)
    r = RECARGOS.get(l["tipo"]) if recargo else None
    exenta = l.get("causa", "")
    return E(
        "InvoiceLine",
        E("ItemDescription", l["concepto"] or "Venta"),
        E("Quantity", _exacto(l["cantidad"])),
        E("UnitOfMeasure", "01"),
        E("UnitPriceWithoutTax", _exacto(l["precio"])),
        E("TotalCost", _d(coste)),
        E("GrossAmount", _d(coste)),
        E(
            "TaxesOutputs",
            E(
                "Tax",
                E("TaxTypeCode", "01"),
                E("TaxRate", _d(l["tipo"])),
                E("TaxableBase", _importe(coste)),
                E("TaxAmount", _importe(cuota)),
                E("EquivalenceSurcharge", _d(r)) if r else None,
                E("EquivalenceSurchargeAmount", _importe(centimos(coste * r / 100)))
                if r
                else None,
            ),
        ),
        E(
            "SpecialTaxableEvent",
            E("SpecialTaxableEventCode", "01" if exenta.startswith("E") else "02"),
            E("SpecialTaxableEventReason", CAUSAS[exenta]),
        )
        if exenta and exenta != "S2"  # con inversión del sujeto pasivo está sujeta y no exenta: solo lleva la mención
        else None,
    )


def _pago(f):
    """Cómo se paga: el vencimiento, lo que se paga y, por transferencia (04), la cuenta. Solo si la factura lo dice (`emitir._pago`)."""
    if not f.get("iban"):
        return None
    return E("PaymentDetails", E("Installment", E("InstallmentDueDate", f.get("vence") or f["fecha"]), E("InstallmentAmount", _d(f.get("a_pagar", f["total"]))),
                                 E("PaymentMeans", "04"), E("AccountToBeCredited", E("IBAN", f["iban"]))))


def _de_terceros(f):
    """Lo que hay entre el total de la factura y lo que se paga: la provisión que se descuenta (anticipos sobre el total) y los suplidos."""
    x = f.get("fondos") or {}
    provisiones, suplidos = x.get("provisiones"), x.get("suplidos")
    return (E("PaymentsOnAccount", *(E("PaymentOnAccount", E("PaymentOnAccountDate", p["fecha"]), E("PaymentOnAccountAmount", _d(p["importe"]))) for p in provisiones))
            if provisiones else None,
            E("ReimbursableExpenses", *(E("ReimbursableExpenses", _identificado("ReimbursableExpensesSellerParty", s["nif"]), _identificado(
                "ReimbursableExpensesBuyerParty", f["destinatario"]["nif"], f["destinatario"].get("pais", "ES")), E("IssueDate", s["fecha"]),
                E("ReimbursableExpensesAmount", _d(s["importe"]))) for s in suplidos)) if suplidos else None)


def _suplidos_dichos(f):
    """Qué se pagó por el cliente y a quién: en Facturae un suplido solo lleva su importe y los NIF, y el resto va en la información adicional."""
    suplidos = (f.get("fondos") or {}).get("suplidos")
    if not suplidos:
        return None
    dicho = "; ".join(f"{fecha_escrita(s['fecha'])}, {', a '.join(t for t in (s['concepto'], s['tercero']) if t)}: {eur(s['importe'])}" for s in suplidos)
    return E("AdditionalData", E("InvoiceAdditionalInformation", f"Suplidos, pagados en nombre y por cuenta del cliente, sin IVA (art. 78.Tres.3.º de la Ley del IVA). {dicho}."[:2500]))


def _identificado(etiqueta, nif, pais="ES"):
    """Quién es, por su NIF: quien cobró el suplido y el cliente, por el que se pagó. Sin NIF, no se dice."""
    if not nif:
        return None
    pais = nif[:2] if pais == "ES" and nif_extranjero(nif) and not nif_valido(nif) else pais
    return E(etiqueta, E("PersonTypeCode", "F" if pais == "ES" and _persona_fisica(nif) else "J"), E("ResidenceTypeCode", "R" if pais == "ES" else "U" if pais in UE else "E"),
             E("TaxIdentificationNumber", nif))


def factura(f, emisor, direccion, dir3=None):
    """El documento Facturae (sin firmar) de una factura emitida completa: el elemento raíz. `dir3`: códigos de FACe del cliente."""
    if f["tipo"] in SOLO_IVA:
        raise NoSePuede("La rectificativa de lo que no se ha cobrado, que solo baja el IVA, se manda en PDF: en Facturae no se prepara.")
    if f["tipo"] not in ("F1", "R1"):
        raise NoSePuede(
            "En Facturae solo van las facturas completas, con los datos del cliente; un tique (factura simplificada) no."
        )
    if f.get("anulada"):
        raise NoSePuede("Esa factura está anulada.")
    c = f["destinatario"]
    total = f["total"]
    serie, numero = _serie_y_numero(f["numserie"])
    cabecera = [
        E("InvoiceNumber", numero),
        E("InvoiceSeriesCode", serie),
        E("InvoiceDocumentType", "FC"),
        E("InvoiceClass", "OR" if f["tipo"] == "R1" else "OO"),
    ]
    if f["tipo"] == "R1":
        de = (f.get("rectificadas") or [{}])[0]
        s, n = _serie_y_numero(de["numserie"])
        fecha = de.get("fecha") or f["fecha"]
        cabecera.append(
            E(
                "Corrective",
                E("InvoiceNumber", n),
                E("InvoiceSeriesCode", s) if s else None,
                E("ReasonCode", RAZON[0]),
                E("ReasonDescription", RAZON[1]),
                E("TaxPeriod", E("StartDate", fecha), E("EndDate", fecha)),
                E("CorrectionMethod", METODO[0]),
                E("CorrectionMethodDescription", METODO[1]),
                E("AdditionalReasonDescription", f["descripcion"][:2500])
                if f.get("descripcion")
                else None,
            )
        )
    bruto = round(sum(x["base"] for x in f["desglose"]), 2)
    retenido = (f.get("retencion") or {}).get("importe", 0)
    total = round(total - retenido, 2)  # en la Facturae, el total de la factura ya resta la retención de IRPF
    suplidos, provision = sumas(f)
    pendiente, a_pagar = round(total - provision, 2), round(total - provision + suplidos, 2)  # las cuentas del esquema
    importe = lambda n: E("TotalAmount", _d(n))  # noqa: E731
    menciones = [m for m in (mencion_caja(f), mencion_inversion(f)) if m]
    return E(
        "fe:Facturae",
        E(
            "FileHeader",
            E("SchemaVersion", "3.2.2"),
            E("Modality", "I"),
            E("InvoiceIssuerType", "EM"),
            E(
                "Batch",
                E("BatchIdentifier", f"{emisor['nif']}{f['numserie']}"[:70]),
                E("InvoicesCount", "1"),
                E("TotalInvoicesAmount", importe(total)),
                E("TotalOutstandingAmount", importe(pendiente)),
                E("TotalExecutableAmount", importe(a_pagar)),
                E("InvoiceCurrencyCode", "EUR"),
            ),
        ),
        E(
            "Parties",
            _parte(
                "SellerParty",
                emisor["nombre"],
                emisor["nif"],
                "ES",
                direccion,
                "tu negocio",
            ),
            _parte(
                "BuyerParty",
                c["nombre"],
                c["nif"],
                c.get("pais", "ES"),
                c.get("direccion", ""),
                "el cliente",
                dir3,
            ),
        ),
        E(
            "Invoices",
            E(
                "Invoice",
                E("InvoiceHeader", *cabecera),
                E(
                    "InvoiceIssueData",
                    E("IssueDate", f["fecha"]),
                    E("OperationDate", f["fecha_operacion"])
                    if f.get("fecha_operacion")
                    else None,
                    E("InvoiceCurrencyCode", "EUR"),
                    E("TaxCurrencyCode", "EUR"),
                    E("LanguageName", "es"),
                    E("InvoiceDescription", f["descripcion"][:2500])
                    if f.get("descripcion")
                    else None,
                ),
                _impuestos(f["desglose"]),
                E("TaxesWithheld", E("Tax", E("TaxTypeCode", "04"), E("TaxRate", _d(f["retencion"]["tipo"])), E("TaxableBase", _importe(bruto)),
                                     E("TaxAmount", _importe(retenido)))) if retenido else None,
                E(
                    "InvoiceTotals",
                    E("TotalGrossAmount", _d(bruto)),
                    E("TotalGrossAmountBeforeTaxes", _d(bruto)),
                    E("TotalTaxOutputs", _d(f["cuota"])),
                    E("TotalTaxesWithheld", _d(retenido)),
                    E("InvoiceTotal", _d(total)),
                    *_de_terceros(f),
                    E("TotalOutstandingAmount", _d(pendiente)),
                    E("TotalPaymentsOnAccount", _d(provision)) if provision else None,
                    E("TotalExecutableAmount", _d(a_pagar)),
                    E("TotalReimbursableExpenses", _d(suplidos)) if suplidos else None,
                ),
                E("Items", *(_linea(l, bool(c.get("recargo"))) for l in f["lineas"])),
                _pago(f),
                # uno de los literales legales del esquema: «Régimen especial del criterio de caja» (dice de qué líneas, si no son todas)
                # y el de «Inversión del sujeto pasivo»
                E("LegalLiterals", *(E("LegalReference", m) for m in menciones)) if menciones else None,
                _suplidos_dichos(f),
            ),
        ),
        ns={"ds": DS, "fe": FE},
    )


def escrito(documento):
    """El documento entero, tal como se guarda (sin firmar, o firmado si ya lleva la firma)."""
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + c14n(documento)).encode()


# ---------------------------------------------------------------- la firma


def _openssl(*args, entrada=b"", contraseña=None):
    """`openssl` con la contraseña por una tubería (fd 3): no queda en la línea de órdenes ni en el entorno. En Windows no se heredan
    tuberías así: va en una variable del entorno solo de ese proceso (con un nombre al azar). Al firmar va siempre, aunque esté vacía:
    sin ella, con la clave cifrada, openssl la pregunta en el terminal desde el que se abrió el programa y la pantalla se queda
    esperando; con ella, vacía o mala, falla al momento (y una clave sin cifrar se abre igual)."""
    if contraseña is None and "-sign" in args:
        contraseña = ""
    if os.name == "nt":
        return _openssl_windows(args, entrada, contraseña)
    leer, escribir = os.pipe() if contraseña is not None else (None, None)
    try:
        if contraseña is not None:
            os.write(escribir, contraseña.encode() + b"\n")  # con el salto de línea: openssl lee un renglón, y vacío también lo es
            os.close(escribir)
            escribir = None
            args = (*args, "-passin", f"fd:{leer}")
        r = subprocess.run(["openssl", *args], input=entrada, capture_output=True, pass_fds=(leer,) if leer is not None else ())
    except FileNotFoundError:
        raise NoSePuede(f"Para firmar hace falta openssl ({ORDEN} comprobar dice cómo instalarlo).") from None
    finally:
        for fd in (leer, escribir):
            if fd is not None:
                os.close(fd)
    return _firmado(r)


def _openssl_windows(args, entrada, contraseña):
    import secrets

    entorno = dict(os.environ)
    if contraseña == "":  # vacía no es ningún secreto (y una variable vacía puede no llegar al proceso)
        args = (*args, "-passin", "pass:")
    elif contraseña is not None:
        nombre = "ASIENTO_" + secrets.token_hex(8).upper()
        entorno[nombre] = contraseña
        args = (*args, "-passin", f"env:{nombre}")
    try:
        r = subprocess.run(["openssl", *args], input=entrada, capture_output=True, env=entorno)
    except FileNotFoundError:
        raise NoSePuede(f"Para firmar hace falta openssl ({ORDEN} comprobar dice cómo instalarlo).") from None
    return _firmado(r)


def _firmado(r):
    if r.returncode:
        raise NoSePuede(
            "No se ha podido firmar con ese certificado: la contraseña no es esa o los ficheros no son los buenos."
        )
    return r.stdout


def certificado(fichero):
    """(certificado en DER, nombre del emisor del certificado, número de serie) del primero del fichero PEM."""
    try:
        texto = Path(fichero).read_text()
    except (OSError, UnicodeDecodeError):
        raise NoSePuede(f"No se puede leer el certificado en {fichero}: tiene que ser un fichero PEM.") from None
    m = re.search(
        r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", texto, re.S
    )
    if not m:
        raise NoSePuede(
            "El fichero del certificado no tiene ningún certificado en PEM."
        )
    der = base64.b64decode("".join(m[1].split()))
    datos = _openssl(
        "x509",
        "-inform",
        "DER",
        "-noout",
        "-issuer",
        "-serial",
        "-text",
        "-nameopt",
        "RFC2253",
        entrada=der,
    ).decode().replace("\r\n", "\n")  # en Windows, openssl acaba así los renglones: no se encontraba la serie y no se firmaba nada
    if "rsaEncryption" not in datos:
        raise NoSePuede(
            "Solo se firma con certificados RSA (los de la FNMT y la mayoría de los españoles lo son)."
        )
    emisor = re.search(r"^issuer=(.*)$", datos, re.M)[1].strip()
    serie = int(re.search(r"^serial=([0-9A-Fa-f]+)$", datos, re.M)[1], 16)
    return der, emisor, serie


def _resumen(datos):
    return base64.b64encode(hashlib.sha256(datos).digest()).decode()


@desde_p12
def firmar(documento, cert_pem, clave_pem, contraseña=None, ahora=None):
    """La factura firmada (bytes). `documento`: el elemento raíz de `factura`. XAdES-EPES enveloped, RSA-SHA256, con la política de
    Facturae 3.1 y el papel de «emisor»; se firman el documento, las propiedades firmadas y el certificado, como pide la política."""
    der, emisor_cert, serie = certificado(cert_pem)
    ahora = ahora or datetime.now().astimezone()
    id_ = secrets.token_hex(6)
    ids = {
        k: f"{k}-{id_}"
        for k in (
            "Signature",
            "SignedProperties",
            "KeyInfo",
            "Reference",
            "SignatureValue",
            "SignedInfo",
        )
    }
    raiz_ns = documento.ns  # ds y fe, declarados en la raíz
    digest = lambda: E(
        "ds:DigestMethod", Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"
    )  # noqa: E731

    propiedades = E(
        "xades:SignedProperties",
        E(
            "xades:SignedSignatureProperties",
            E("xades:SigningTime", ahora.isoformat(timespec="seconds")),
            E(
                "xades:SigningCertificate",
                E(
                    "xades:Cert",
                    E("xades:CertDigest", digest(), E("ds:DigestValue", _resumen(der))),
                    E(
                        "xades:IssuerSerial",
                        E("ds:X509IssuerName", emisor_cert),
                        E("ds:X509SerialNumber", str(serie)),
                    ),
                ),
            ),
            E(
                "xades:SignaturePolicyIdentifier",
                E(
                    "xades:SignaturePolicyId",
                    E(
                        "xades:SigPolicyId",
                        E("xades:Identifier", POLITICA["url"]),
                        E("xades:Description", POLITICA["descripcion"]),
                    ),
                    E(
                        "xades:SigPolicyHash",
                        E(
                            "ds:DigestMethod",
                            Algorithm="http://www.w3.org/2000/09/xmldsig#sha1",
                        ),
                        E("ds:DigestValue", POLITICA["huella"]),
                    ),
                ),
            ),
            E(
                "xades:SignerRole",
                E("xades:ClaimedRoles", E("xades:ClaimedRole", "emisor")),
            ),
        ),
        E(
            "xades:SignedDataObjectProperties",
            E(
                "xades:DataObjectFormat",
                E("xades:Description", "Factura"),
                E("xades:MimeType", "text/xml"),
                E("xades:Encoding", "UTF-8"),
                ObjectReference=f"#{ids['Reference']}",
            ),
        ),
        Id=ids["SignedProperties"],
    )
    llave = E(
        "ds:KeyInfo",
        E("ds:X509Data", E("ds:X509Certificate", base64.b64encode(der).decode())),
        Id=ids["KeyInfo"],
    )
    del_documento = _resumen(
        c14n(documento).encode()
    )  # la transformación enveloped quita la firma: es el documento de antes
    con_xades = {**raiz_ns, "xades": XADES}

    def referencia(uri, valor, transformar=False, **otros):
        return E(
            "ds:Reference",
            E("ds:Transforms", E("ds:Transform", Algorithm=f"{DS}enveloped-signature"))
            if transformar
            else None,
            digest(),
            E("ds:DigestValue", valor),
            URI=uri,
            **otros,
        )

    info = E(
        "ds:SignedInfo",
        E(
            "ds:CanonicalizationMethod",
            Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
        ),
        E(
            "ds:SignatureMethod",
            Algorithm="http://www.w3.org/2001/04/xmldsig-more#rsa-sha256",
        ),
        referencia("", del_documento, True, Id=ids["Reference"]),
        referencia(
            f"#{ids['SignedProperties']}",
            _resumen(c14n(propiedades, con_xades).encode()),
            Type="http://uri.etsi.org/01903#SignedProperties",
        ),
        referencia(f"#{ids['KeyInfo']}", _resumen(c14n(llave, raiz_ns).encode())),
        Id=ids["SignedInfo"],
    )
    firma = _openssl(
        "dgst",
        "-sha256",
        "-sign",
        str(clave_pem),
        entrada=c14n(info, raiz_ns).encode(),
        contraseña=contraseña,
    )
    documento.hijos.append(
        E(
            "ds:Signature",
            info,
            E(
                "ds:SignatureValue",
                base64.b64encode(firma).decode(),
                Id=ids["SignatureValue"],
            ),
            llave,
            E(
                "ds:Object",
                E(
                    "xades:QualifyingProperties",
                    propiedades,
                    ns={"xades": XADES},
                    Target=f"#{ids['Signature']}",
                ),
            ),
            Id=ids["Signature"],
        )
    )
    try:
        return escrito(documento)
    finally:
        documento.hijos.pop()
