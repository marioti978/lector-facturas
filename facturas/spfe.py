"""La solución pública de facturación electrónica de la AEAT (SPFE): mensajes y servicios web.

Servicios web SOAP 1.2 con la cabecera ebMS 3.0 y los documentos UBL como adjuntos MIME (multipart/related, referenciados por
`cid:`), según el catálogo de servicios (versión 0.1.7) y los WSDL de preproducción de la sede (`docs/spfe/wsdl`). La validación de una
factura, que solo existe en preproducción, va sin ebMS: la factura en el cuerpo SOAP. Se entra con el certificado del negocio (el de
VERI*FACTU). Las direcciones de producción no están publicadas: hasta entonces, solo pruebas.

Aquí no se guarda nada: `emitir.Emision` apunta cada intento y lo que contesta la AEAT."""

import email.parser
import email.policy
import secrets
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from .facturae import E, c14n

SERVICIO = {
    "pruebas": "https://prewww1.aeat.es/wlpl/SPFE-FACT/ws/"
}  # certificado de persona o empresa (no de sello)
NIF_AEAT = "Q2826000H"
SOAP = "http://www.w3.org/2003/05/soap-envelope"
EB = "http://docs.oasis-open.org/ebxml-msg/ebms/v3.0/ns/core/200704/"
AR = "urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
DS = "urn:oasis:names:specification:ubl:schema:xsd:DocumentStatus-2"
CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
ISO6523 = "urn:oasis:names:tc:ebcore:partyid-type:iso6523:9920"
WS = "https://www.agenciatributaria.gob.es/spfe/ns/services/{0}/v1/{0}"  # soapAction de cada servicio
# servicio → (dirección, servicio ebMS, acción ebMS)
OPERACIONES = {
    "enviar": (
        "SendInvoiceSOAP",
        "SendInvoice",
        "urn:cen.eu:en16931:submitinvoice",
        "SUBMITINVOICE",
    ),
    "anular": (
        "CancelInvoiceSOAP",
        "CancelInvoice",
        "urn:cen.eu:en16931:cancelinvoice",
        "CANCELINVOICE",
    ),
    "consultar": ("GetRegisteredInvoiceSOAP", "GetRegisteredInvoice", "urn:cen.eu:en16931:queryinvoices", "QUERYBYFILTER"),
    "descargar": ("DownloadInvoicesByLOCSOAP", "DownloadInvoicesByLOC", "urn:cen.eu:en16931:downloadinvoice", "DOWNLOADBYLOC"),
    "destinatario": ("CustomerInvoiceEventsSOAP", "CustomerInvoiceEvents", "urn:cen.eu:en16931:submitaction", "ACCOUNTINGCUSTOMERPARTYACTION"),
    "estado": (
        "SupplierInvoiceEventsSOAP",
        "SupplierInvoiceEvents",
        "urn:cen.eu:en16931:submitaction",
        "ACCOUNTINGSUPPLIERPARTYACTION",
    ),
}
# lo que el emisor puede comunicar de una factura suya (catálogo, 6.9): cobro e impago, y deshacerlos
ESTADOS = {
    "cobrada": "SETTLEMENT",
    "no cobrada": "CANCELSETTLEMENT",
    "impagada": "DEFAULT",
    "no impagada": "CANCELDEFAULT",
}
MAXIMO = 100  # facturas por remesa (catálogo, 6.2.3)


class NoContesta(Exception):
    """La AEAT no ha contestado con lo esperado (o con un fallo SOAP): se puede volver a intentar más tarde."""


def _ahora():
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _sobre(nif, servicio, accion, adjuntos, propiedades=None):
    """La cabecera ebMS con una referencia por adjunto. `adjuntos`: [(cid, bytes)]; `propiedades`: las de MessageProperties (el
    papel con que se actúa y los filtros de una consulta)."""

    def parte(cid):
        return E(
            "eb:PartInfo",
            E(
                "eb:PartProperties",
                E("eb:Property", "application/xml", name="MimeType"),
            ),
            href=f"cid:{cid}",
        )

    return E(
        "soap:Envelope",
        E(
            "soap:Header",
            E(
                "eb:Messaging",
                E(
                    "eb:UserMessage",
                    E(
                        "eb:MessageInfo",
                        E("eb:Timestamp", _ahora()),
                        E("eb:MessageId", f"{secrets.token_hex(16)}@facturas"),
                    ),
                    E(
                        "eb:PartyInfo",
                        E(
                            "eb:From",
                            E("eb:PartyId", nif, type=ISO6523),
                            E("eb:Role", "ebms:initiator"),
                        ),
                        E(
                            "eb:To",
                            E("eb:PartyId", NIF_AEAT, type=ISO6523),
                            E("eb:Role", "ebms:responder"),
                        ),
                    ),
                    E(
                        "eb:CollaborationInfo",
                        E("eb:Service", servicio),
                        E("eb:Action", accion),
                        E("eb:ConversationId", secrets.token_hex(16)),
                    ),
                    E("eb:MessageProperties", *(E("eb:Property", v, name=k) for k, v in propiedades.items())) if propiedades else None,
                    E("eb:PayloadInfo", *(parte(cid) for cid, _ in adjuntos)) if adjuntos else None,
                ),
            ),
        ),
        E("soap:Body"),
        ns={"soap": SOAP, "eb": EB},
    )


def mensaje(nif, operacion, adjuntos, propiedades=None):
    """(cabeceras HTTP, cuerpo) del mensaje multipart/related: el sobre SOAP y un adjunto por documento."""
    _, ws, servicio, accion = OPERACIONES[operacion]
    frontera = "frontera-" + secrets.token_hex(12)
    tipo_soap = f'application/soap+xml; charset=UTF-8; action="{WS.format(ws)}"'
    if not adjuntos:  # sin documentos (una consulta), el sobre solo: la AEAT no lee un multipart con una sola parte (error 4022)
        return {"Content-Type": tipo_soap}, c14n(_sobre(nif, servicio, accion, adjuntos, propiedades)).encode()
    partes = [
        (
            f"<sobre@facturas>",
            tipo_soap,
            c14n(_sobre(nif, servicio, accion, adjuntos, propiedades)).encode(),
        )
    ]
    partes += [
        (f"<{cid}>", "application/xml; charset=UTF-8", datos) for cid, datos in adjuntos
    ]
    cuerpo = b""
    for cid, tipo, datos in partes:
        cuerpo += (
            f"--{frontera}\r\nContent-Type: {tipo}\r\nContent-Transfer-Encoding: binary\r\nContent-ID: {cid}\r\n\r\n"
        ).encode()
        cuerpo += datos + b"\r\n"
    cuerpo += f"--{frontera}--\r\n".encode()
    cabeceras = {
        "Content-Type": f'multipart/related; type="application/soap+xml"; boundary="{frontera}"; start="<sobre@facturas>"; '
        f'start-info="application/soap+xml"; action="{WS.format(ws)}"'
    }
    return cabeceras, cuerpo


def validacion(factura):
    """(cabeceras, cuerpo) para el servicio de validación de preproducción: la factura dentro del cuerpo SOAP."""
    cuerpo = (
        factura.split(b"?>", 1)[1].strip() if factura.startswith(b"<?xml") else factura
    )
    sobre = (
        f'<env:Envelope xmlns:env="{SOAP}"><env:Header/><env:Body>'.encode()
        + cuerpo
        + b"</env:Body></env:Envelope>"
    )
    return {
        "Content-Type": f'application/soap+xml; charset=UTF-8; action="{WS.format("ValidationInvoice")}"'
    }, sobre


def respuesta_anulacion(emisor, numserie, fecha, motivo, hoy):
    """El ApplicationResponse que anula una factura en la SPFE (solo si no debió emitirse: si estaba mal, se rectifica)."""
    return _respuesta(
        "CANCEL", emisor, [(numserie, fecha, "CANCELINVOICE", hoy, motivo)]
    )


def respuesta_estado(emisor, cambios):
    """El ApplicationResponse con estados del emisor. `cambios`: [(numserie, fecha de la factura, código ESTADOS, fecha del cobro)]."""
    return _respuesta(
        "ESTADOS", emisor, [(n, f, c, cuando, None) for n, f, c, cuando in cambios]
    )


# lo que el destinatario comunica de una factura recibida (catálogo, 6.8; anexo II de la Orden): pago o rechazo, y deshacerlos
RECIBIDAS = {"pagada": "PAYMENT", "no pagada": "CANCELPAYMENT", "rechazada": "REJECTION", "no rechazada": "CANCELREJECTION"}
RECHAZOS = {"01": "Rechazo comercial", "02": "Consumo particular o no afectado a la actividad"}  # lista L1 del anexo II


def respuesta_destinatario(proveedor, numserie, fecha, que, cuando=None, vencimiento=None, motivo=None):
    """El ApplicationResponse con lo que comunica quien recibe la factura. `proveedor`: {nif, nombre} de quien la emitió; `cuando`: la
    fecha del pago o del rechazo; `vencimiento`: el del plazo de pago (obligatorio al pagar); `motivo`: el del rechazo (RECHAZOS)."""
    codigo = RECIBIDAS[que]
    estado = None
    if codigo == "PAYMENT":
        estado = E("cac:Status", E("cbc:ReferenceDate", vencimiento), E("cac:Condition", E("cbc:AttributeID", "DueDate")))
    elif codigo == "REJECTION":
        estado = E("cac:Status", E("cbc:ConditionCode", motivo))
    efectiva = cuando if codigo in ("PAYMENT", "REJECTION") else None
    return _respuesta("RECIBIDA", None, [(numserie, fecha, codigo, efectiva, None, estado, proveedor)])


def peticion_descarga(localizadores):
    """El ApplicationResponse que pide descargar facturas por su localizador (hasta 100)."""
    hoy = datetime.now().date().isoformat()
    raiz = E("ar:ApplicationResponse", E("cbc:ID", f"DESCARGA-{hoy.replace('-', '')}-{secrets.token_hex(4)}"), E("cbc:IssueDate", hoy),
             E("cac:SenderParty"), E("cac:ReceiverParty"),
             E("cac:DocumentResponse", E("cac:Response", E("cbc:ResponseCode", "DOWNLOADBYLOC"), E("cbc:Description", "Solicitud de descarga")),
               *(E("cac:DocumentReference", E("cbc:ID", x)) for x in localizadores)),
             ns={"ar": AR, "cac": CAC, "cbc": CBC})
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + c14n(raiz)).encode()


def propiedades_consulta(nif, nombre, desde, hasta, secuencia=None, por="IssueDate"):
    """Las MessageProperties de una consulta por fechas como destinatario: `por` IssueDate (expedición, días) o RegistrationDate
    (presentación en la SPFE, con hora)."""
    p = {"Role": "AccountingCustomerParty", "InvoiceCompanyID": nif, "InvoiceRegistrationName": nombre, "DateFilter": por}
    p.update({"IssueStartDate": desde, "IssueEndDate": hasta} if por == "IssueDate" else {"RegistrationStartDate": desde, "RegistrationEndDate": hasta})
    if secuencia:
        p["SequenceID"] = secuencia
    return p


def _partes(tipo, cuerpo):
    if "multipart" not in (tipo or "").lower():
        return [cuerpo]
    m = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(f"Content-Type: {tipo}\r\n\r\n".encode() + cuerpo)
    return [p.get_payload(decode=True) for p in m.iter_parts()]


def _raices(tipo, cuerpo):
    """Los documentos XML de una respuesta; un fallo SOAP lanza NoContesta."""
    for d in _partes(tipo, cuerpo):
        try:
            raiz = ET.fromstring(d)
        except ET.ParseError:
            continue
        fallo = raiz.find(f".//{{{SOAP}}}Fault")
        if fallo is not None:
            codigo = "".join(fallo.find(f"{{{SOAP}}}Code").itertext()).strip()
            razon = " ".join("".join(fallo.find(f"{{{SOAP}}}Reason").itertext()).split())
            raise NoContesta(f"La AEAT no lo ha admitido ({codigo.split(':')[-1]}): {razon}")
        yield d, raiz


def leer_consulta(tipo, cuerpo):
    """{"codigo", "texto", "secuencia", "facturas": [{numserie, fecha, nif, localizador, estado}]} de una consulta por fechas."""
    ns = {"cac": CAC, "cbc": CBC}
    for _, raiz in _raices(tipo, cuerpo):
        estado = raiz if raiz.tag == f"{{{DS}}}DocumentStatus" else raiz.find(f".//{{{DS}}}DocumentStatus")
        if estado is None:
            continue
        t = lambda e, ruta: (e.findtext(ruta, "", ns) or "").strip()  # noqa: E731
        st = estado.find("cac:DocumentResponse/cac:Response/cac:Status", ns)
        facturas = [{"numserie": t(x, "cac:DocumentReference/cbc:ID"), "fecha": t(x, "cac:DocumentReference/cbc:IssueDate"),
                     "nif": t(x, "cac:DocumentReference/cac:IssuerParty/cac:PartyTaxScheme/cbc:CompanyID"),
                     "localizador": t(x, "cac:DocumentReference/cbc:ReferencedDocumentInternalAddress"), "estado": t(x, "cac:Response/cbc:ResponseCode")}
                    for x in estado.iterfind("cac:AdditionalDocumentResponse", ns)]
        return {"codigo": t(st, "cbc:StatusReasonCode") if st is not None else "", "texto": t(st, "cbc:StatusReason") if st is not None else "",
                "secuencia": t(st, "cbc:SequenceID") if st is not None else "", "facturas": [x for x in facturas if x["numserie"]]}
    raise NoContesta("La AEAT no ha contestado con lo esperado: se puede volver a intentar más tarde.")


def leer_descarga(tipo, cuerpo):
    """Las facturas (bytes de cada Invoice) de una descarga; si la AEAT contesta con un DocumentStatus de errores, NoContesta."""
    facturas, errores = [], []
    for d, raiz in _raices(tipo, cuerpo):
        if raiz.tag.endswith("}Invoice"):
            facturas.append(d)
        elif raiz.tag == f"{{{DS}}}DocumentStatus":
            r = _estado(raiz)
            errores += [f"{c} {t}".strip() for x in r["facturas"] for c, t in zip(x["codigos"], x["textos"])] or [r["texto"]]
    if not facturas and errores:
        raise NoContesta("La AEAT no ha dado las facturas: " + "; ".join(errores))
    return facturas


def _respuesta(que, emisor, filas):
    hoy = datetime.now().date().isoformat()

    def una(numserie, fecha, codigo, efectiva, motivo, estado=None, de=None):
        """`estado`: el grupo cac:Status (vencimiento del pago o motivo del rechazo); `de`: quien emitió la factura, si no es `emisor`."""
        de = de or emisor
        return E(
            "cac:DocumentResponse",
            E(
                "cac:Response",
                E("cbc:ResponseCode", codigo),
                E("cbc:Description", motivo[:500]) if motivo else None,
                E("cbc:EffectiveDate", efectiva) if efectiva else None,
                estado,
            ),
            E(
                "cac:DocumentReference",
                E("cbc:ID", numserie),
                E("cbc:IssueDate", fecha),
                E("cbc:DocumentType", "Invoice"),
                E(
                    "cac:IssuerParty",
                    E(
                        "cac:PartyTaxScheme",
                        E("cbc:CompanyID", de["nif"]),
                        E("cac:TaxScheme"),
                    ),
                    E(
                        "cac:PartyLegalEntity",
                        E("cbc:RegistrationName", de["nombre"]),
                    ),
                ),
            ),
        )

    raiz = E(
        "ar:ApplicationResponse",
        E("cbc:ID", f"{que}-{hoy.replace('-', '')}-{secrets.token_hex(4)}"),
        E("cbc:IssueDate", hoy),
        E("cac:SenderParty"),
        E("cac:ReceiverParty"),
        *(una(*x) for x in filas),
        ns={"ar": AR, "cac": CAC, "cbc": CBC},
    )
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + c14n(raiz)).encode()


def leer(tipo, cuerpo):
    """Lo que contesta la AEAT: {"codigo", "texto", "facturas": [{numserie, fecha, codigo, texto, localizador}]}.

    `tipo`: su Content-Type. Viene un multipart con el sobre ebMS y un DocumentStatus, o el DocumentStatus dentro del cuerpo SOAP (la
    validación). Un fallo SOAP (env:Sender: el mensaje está mal; env:Receiver: fallo suyo) lanza NoContesta con su explicación."""
    documentos = [cuerpo]
    if "multipart" in (tipo or "").lower():
        m = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
            f"Content-Type: {tipo}\r\n\r\n".encode() + cuerpo
        )
        documentos = [p.get_payload(decode=True) for p in m.iter_parts()]
    for d in documentos:
        try:
            raiz = ET.fromstring(d)
        except ET.ParseError:
            continue
        fallo = raiz.find(f".//{{{SOAP}}}Fault")
        if fallo is not None:
            codigo = "".join(fallo.find(f"{{{SOAP}}}Code").itertext()).strip()
            razon = " ".join(
                "".join(fallo.find(f"{{{SOAP}}}Reason").itertext()).split()
            )
            raise NoContesta(
                f"La AEAT no lo ha admitido ({codigo.split(':')[-1]}): {razon}"
            )
        estado = (
            raiz
            if raiz.tag == f"{{{DS}}}DocumentStatus"
            else raiz.find(f".//{{{DS}}}DocumentStatus")
        )
        if estado is not None:
            return _estado(estado)
    raise NoContesta(
        "La AEAT no ha contestado con lo esperado: se puede volver a intentar más tarde."
    )


def _estado(raiz):
    t = lambda e, ruta: (e.findtext(ruta, "", {"cac": CAC, "cbc": CBC}) or "").strip()  # noqa: E731
    general = raiz.find("cac:DocumentResponse/cac:Response", {"cac": CAC})
    facturas = {}
    for d in raiz.iterfind("cac:DocumentResponse/cac:DocumentReference", {"cac": CAC}):
        clave = (t(d, "cbc:ID"), t(d, "cbc:IssueDate"))
        x = facturas.setdefault(
            clave,
            {
                "numserie": clave[0],
                "fecha": clave[1],
                "codigos": [],
                "textos": [],
                "localizador": "",
            },
        )
        x["codigos"].append(t(d, "cbc:DocumentStatusCode"))
        x["textos"].append(t(d, "cbc:DocumentDescription"))
        x["localizador"] = x["localizador"] or t(
            d, "cbc:ReferencedDocumentInternalAddress"
        )
    return {
        "codigo": t(general, "cbc:ResponseCode") if general is not None else "",
        "texto": t(general, "cbc:Description") if general is not None else "",
        "facturas": [{**x, "bien": x["codigos"] == ["200"]} for x in facturas.values()],
    }


def llamar(operacion, cabeceras, cuerpo, ctx, entorno="pruebas", tiempo=60):
    """Lo manda a la AEAT con el certificado ya abierto (`ctx`, el de `verifactu.contexto`). Devuelve (Content-Type, cuerpo)."""
    import urllib.error
    import urllib.request

    if entorno not in SERVICIO:
        raise NoContesta(
            "La AEAT todavía no ha publicado las direcciones de producción de la SPFE: de momento, solo pruebas."
        )
    ruta = (
        OPERACIONES[operacion][0]
        if operacion in OPERACIONES
        else "ValidationInvoiceSOAP"
    )
    peticion = urllib.request.Request(
        SERVICIO[entorno] + ruta, data=cuerpo, headers=cabeceras
    )
    try:
        with urllib.request.urlopen(peticion, context=ctx, timeout=tiempo) as r:
            return r.headers.get("Content-Type", ""), r.read()
    except (
        urllib.error.HTTPError
    ) as e:  # los fallos SOAP llegan con 400 o 500 y su explicación dentro
        return e.headers.get("Content-Type", ""), e.read()
    except OSError as e:
        raise NoContesta(
            f"No se ha podido llegar a la AEAT: {type(e).__name__}. Se puede volver a intentar más tarde."
        ) from None
