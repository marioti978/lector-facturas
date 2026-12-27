"""TicketBAI (territorio foral de Gipuzkoa): el fichero de alta de cada factura emitida, firmado XAdES-EPES y encadenado, su código
TicketBAI y su QR, y el envío al servicio de la Hacienda Foral.

Fuentes (www.gipuzkoa.eus, «TicketBAI > Documentación y normativa», descargado el 2026-12-20, copiadas en docs/ticketbai): esquemas de
alta y anulación 1.2.2 (ticketbaiv1-2-2.xsd) con sus ejemplos; Orden Foral 521/2020, anexos I (estructura y validaciones del alta), III
(especificaciones de la firma: XAdES-EPES enveloped con la política https://www.gipuzkoa.eus/ticketbai/sinadura), IV (envío por REST con
certificado de cliente) y V (código TicketBAI de 39 caracteres con CRC-8 y QR); y la «Guía de entorno de pruebas».

Para mandar al entorno de pruebas hace falta una LicenciaTBAI de pruebas, que da la Hacienda Foral a quien la pide por correo
(ticketbaikontsultak@gipuzkoa.eus) con el NIF y el nombre del software. Álava y Bizkaia (Batuz) tienen su propia política de firma,
QR y servicio: aún no."""

import base64
import secrets
from datetime import datetime
from urllib.parse import quote

from . import verifactu as vf
from .certificados import desde_p12
from .emitir import NoSePuede
from .facturae import DS, XADES, E, _openssl, _resumen, _serie_y_numero, c14n, certificado

T = "urn:ticketbai:emision"
TERRITORIOS = {
    "gipuzkoa": {
        "nombre": "Gipuzkoa",
        # anexo III y su SigPolicyHash (el de los ejemplos oficiales de la Hacienda Foral)
        "politica": "https://www.gipuzkoa.eus/ticketbai/sinadura",
        "huella_politica": "4LDJbY5hqHHHX858s9QV1P8yVGzo6H23P/iNRRv+PnQ=",
        "qr": {
            "produccion": "https://tbai.egoitza.gipuzkoa.eus/qr/",
            "pruebas": "https://tbai.prep.gipuzkoa.eus/qr/",
        },
        "alta": {
            "produccion": "https://tbai-z.egoitza.gipuzkoa.eus/sarrerak/alta",
            "pruebas": "https://tbai-z.prep.gipuzkoa.eus/sarrerak/alta",
        },
        "baja": {
            "produccion": "https://tbai-z.egoitza.gipuzkoa.eus/sarrerak/baja",
            "pruebas": "https://tbai-z.prep.gipuzkoa.eus/sarrerak/baja",
        },
    },
}
# causa de VERI*FACTU → causa de no sujeción de TicketBAI (OT: arts. 7 y 14 y otros; RL: reglas de localización)
NO_SUJETA = {"N1": "OT", "N2": "RL"}


def crc8(texto):
    """CRC-8 del anexo V (polinomio x^8 + x^2 + x + 1, inicio 0, sin reflejar), en decimal con tres cifras."""
    c = 0
    for b in texto.encode("utf-8"):
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return f"{c:03d}"


def identificador(nif, fecha_iso, firma):
    """El código TicketBAI: TBAI-NIF-DDMMAA-13 primeros caracteres de la firma-CRC (39 caracteres)."""
    d = datetime.strptime(fecha_iso, "%Y-%m-%d")
    base = f"TBAI-{nif}-{d:%d%m%y}-{firma[:13]}-"
    return base + crc8(base)


def url_qr(territorio, ident, serie, numero, total, entorno="pruebas"):
    """La dirección del QR, con el CRC del propio contenido al final (anexo V)."""
    url = (
        f"{TERRITORIOS[territorio]['qr'][entorno]}?id={quote(ident, safe='')}&s={quote(serie, safe='')}&nf={quote(numero, safe='')}"
        f"&i={_importe(total)}"
    )
    return f"{url}&cr={crc8(url)}"


def _importe(n):
    return f"{n:.2f}"


def _serie_numero(numserie):
    """«F2026-00005» → («F2026», «00005»): la serie y el número por separado, como los pide TicketBAI."""
    return _serie_y_numero(numserie)


def _fecha(iso):
    return vf.fecha_aeat(iso)


def _detalle_iva(x):
    hijos = [
        E("BaseImponible", _importe(x["base"])),
        E("TipoImpositivo", f"{x['tipo']:.2f}"),
        E("CuotaImpuesto", _importe(x["cuota"])),
    ]
    if x.get("recargo"):
        hijos += [
            E("TipoRecargoEquivalencia", f"{x['recargo']:.2f}"),
            E("CuotaRecargoEquivalencia", _importe(x["cuota_recargo"])),
        ]
    return E("DetalleIVA", *hijos)


def _bloque(desglose):
    """Sujeta (exenta y no exenta) y no sujeta de unas líneas del desglose de la factura."""
    no_exentas = [("S1", [x for x in desglose if x["tipo"] and not x.get("oss")]),
                  ("S2", [x for x in desglose if not x["tipo"] and x.get("causa") == "S2"])]  # sin y con inversión del sujeto pasivo
    exentas = [
        x
        for x in desglose
        if not x["tipo"]
        and (x.get("causa") or "E1").startswith("E")
        and not x.get("oss")
    ]
    no_sujetas = {}
    for x in desglose:
        if x.get("oss"):
            no_sujetas["RL"] = no_sujetas.get("RL", 0) + x["base"]
        elif not x["tipo"] and (x.get("causa") or "").startswith("N"):
            c = NO_SUJETA[x["causa"]]
            no_sujetas[c] = no_sujetas.get(c, 0) + x["base"]
    sujeta = []
    if exentas:
        sujeta.append(
            E(
                "Exenta",
                *[
                    E(
                        "DetalleExenta",
                        E("CausaExencion", x.get("causa") or "E1"),
                        E("BaseImponible", _importe(x["base"])),
                    )
                    for x in exentas
                ],
            )
        )
    if any(xs for _, xs in no_exentas):
        sujeta.append(E("NoExenta", *[E("DetalleNoExenta", E("TipoNoExenta", s), E("DesgloseIVA", *[_detalle_iva(x) for x in xs])) for s, xs in no_exentas if xs]))
    hijos = [E("Sujeta", *sujeta)] if sujeta else []
    if no_sujetas:
        hijos.append(
            E(
                "NoSujeta",
                *[
                    E("DetalleNoSujeta", E("Causa", c), E("Importe", _importe(n)))
                    for c, n in no_sujetas.items()
                ],
            )
        )
    return hijos


def _destinatario(c):
    pais = c.get("pais", "ES") or "ES"
    if pais == "ES":
        ident = E("NIF", c["nif"])
    else:
        ident = E(
            "IDOtro",
            *(
                []
                if pais == vf.XI
                else [E("CodigoPais", "GR" if pais == "EL" else pais)]
            ),
            E(
                "IDType",
                "02" if pais in vf.UE | {vf.XI} and not c.get("particular") else "04",
            ),
            E("ID", c["nif"][:20]),
        )
    cp = next(
        (
            p
            for p in c.get("direccion", "").replace(",", " ").split()
            if len(p) == 5 and p.isdigit()
        ),
        "",
    )
    return E(
        "IDDestinatario",
        ident,
        E("ApellidosNombreRazonSocial", c["nombre"][:120]),
        E("CodigoPostal", cp) if cp else None,
        E("Direccion", c["direccion"][:250]) if c.get("direccion") else None,
    )


def factura(f, emisor, software, hora, anterior=None):
    """El fichero de alta sin firmar (elemento raíz). `f`: la factura emitida; `emisor`: {nombre, nif}; `software`: {licencia, nif,
    nombre, version}; `hora`: la de expedición (hh:mm:ss); `anterior`: {serie, numero, fecha (ISO), firma} de la última factura."""
    serie, numero = _serie_numero(f["numserie"])
    cabecera = [
        E("SerieFactura", serie),
        E("NumFactura", numero),
        E("FechaExpedicionFactura", _fecha(f["fecha"])),
        E("HoraExpedicionFactura", hora),
        E("FacturaSimplificada", "S" if f["tipo"] in ("F2", "R5") else "N"),
    ]
    if f["tipo"].startswith("R"):
        cabecera.append(
            E("FacturaRectificativa", E("Codigo", f["tipo"]), E("Tipo", "I"))
        )
        if f.get("rectificadas"):
            cabecera.append(
                E(
                    "FacturasRectificadasSustituidas",
                    *[
                        E(
                            "IDFacturaRectificadaSustituida",
                            E("SerieFactura", _serie_numero(r["numserie"])[0]) if _serie_numero(r["numserie"])[0] else None,
                            E("NumFactura", _serie_numero(r["numserie"])[1]),
                            E("FechaExpedicionFactura", _fecha(r["fecha"])),
                        )
                        for r in f["rectificadas"]
                    ],
                )
            )
    detalles = []
    for l in f["lineas"]:
        bruto = l["cantidad"] * l["precio"]
        cuota = bruto * (l["tipo"] or 0) / 100 if not f.get("oss") else 0
        detalles.append(
            E(
                "IDDetalleFactura",
                E("DescripcionDetalle", (l["concepto"] or "Venta")[:250]),
                E("Cantidad", f"{l['cantidad']:.8f}"),
                E("ImporteUnitario", f"{l['precio']:.8f}"),
                E("ImporteTotal", f"{bruto + cuota:.8f}"),
            )
        )
    claves = []
    for x in f["desglose"]:
        # lista L9: 17 ventanilla única, 02 exportación, 08 IGIC/IPSI, 51 recargo de equivalencia y 52 régimen simplificado (los que
        # VERI*FACTU manda como 18 y 20), 07 criterio de caja (solo lo que lleva IVA, como en el registro VERI*FACTU), 01 lo demás
        if x.get("oss"):
            c = "17"
        elif not x["tipo"] and x.get("causa") in ("E2", "E3"):
            c = "02"
        elif not x["tipo"] and x.get("causa") == "N2" and f.get("igic_ipsi"):
            c = "08"
        elif f.get("regimen") == "07":
            c = "07" if vf.en_caja(f, x) else "01"
        else:
            c = {"18": "51", "20": "52"}.get(f.get("regimen", ""), "01")
        if c not in claves:
            claves.append(c)
    datos = [
        E("FechaOperacion", _fecha(f["fecha_operacion"]))
        if f.get("fecha_operacion")
        else None,
        E("DescripcionFactura", (f.get("descripcion") or "Venta")[:250]),
        E("DetallesFactura", *detalles),
        E("ImporteTotalFactura", _importe(f["total"])),
        E("RetencionSoportada", _importe(f["retencion"]["importe"]))
        if f.get("retencion")
        else None,
        E(
            "Claves",
            *[E("IDClave", E("ClaveRegimenIvaOpTrascendencia", c)) for c in claves[:3]],
        ),
    ]
    c = f.get("destinatario")
    de_fuera = bool(c) and (c.get("pais", "ES") or "ES") != "ES"
    if de_fuera:  # a un cliente de fuera, por tipo de operación (como en el SII): las exportaciones e intracomunitarias, entregas
        bienes = [
            x
            for x in f["desglose"]
            if x.get("causa") in ("E2", "E3", "E4", "E5")
            or (x.get("oss") and (f.get("oss") or {}).get("clase") == "bienes")
        ]
        servicios = [x for x in f["desglose"] if x not in bienes]
        partes = (
            [E("PrestacionServicios", *_bloque(servicios))] if servicios else []
        ) + ([E("Entrega", *_bloque(bienes))] if bienes else [])
        desglose = E("DesgloseTipoOperacion", *partes)
    else:
        desglose = E("DesgloseFactura", *_bloque(f["desglose"]))
    huella = [
        E(
            "EncadenamientoFacturaAnterior",
            E("SerieFacturaAnterior", anterior["serie"]),
            E("NumFacturaAnterior", anterior["numero"]),
            E("FechaExpedicionFacturaAnterior", _fecha(anterior["fecha"])),
            E("SignatureValueFirmaFacturaAnterior", anterior["firma"][:100]),
        )
        if anterior
        else None,
        E(
            "Software",
            E("LicenciaTBAI", software["licencia"]),
            E("EntidadDesarrolladora", E("NIF", software["nif"])),
            E("Nombre", software["nombre"][:120]),
            E("Version", software["version"][:20]),
        ),
    ]
    return E(
        "T:TicketBai",
        E("Cabecera", E("IDVersionTBAI", "1.2")),
        E(
            "Sujetos",
            E(
                "Emisor",
                E("NIF", emisor["nif"]),
                E("ApellidosNombreRazonSocial", emisor["nombre"][:120]),
            ),
            E("Destinatarios", _destinatario(c)) if c else None,
            E("VariosDestinatarios", "N"),
            E("EmitidaPorTercerosODestinatario", "N"),
        ),
        E(
            "Factura",
            E("CabeceraFactura", *cabecera),
            E("DatosFactura", *datos),
            E("TipoDesglose", desglose),
        ),
        E("HuellaTBAI", *huella),
        ns={"T": T, "ds": DS},
    )


@desde_p12
def firmar(
    documento, cert_pem, clave_pem, territorio="gipuzkoa", contraseña=None, ahora=None
):
    """(fichero firmado en bytes, SignatureValue en Base64). XAdES-EPES enveloped (anexo III): se firman el documento, las propiedades
    firmadas (hora, certificado y la política del territorio con su huella) y el certificado, RSA-SHA256 y C14N inclusiva."""
    pol = TERRITORIOS[territorio]
    der, emisor_cert, serie = certificado(cert_pem)
    ahora = ahora or datetime.now().astimezone()
    id_ = secrets.token_hex(8)
    ids = {
        k: f"{k}-{id_}"
        for k in (
            "Signature",
            "SignedProperties",
            "KeyInfo",
            "Reference",
            "SignatureValue",
        )
    }
    raiz_ns = documento.ns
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
                    E("xades:SigPolicyId", E("xades:Identifier", pol["politica"])),
                    E(
                        "xades:SigPolicyHash",
                        digest(),
                        E("ds:DigestValue", pol["huella_politica"]),
                    ),
                    E(
                        "xades:SigPolicyQualifiers",
                        E(
                            "xades:SigPolicyQualifier",
                            E("xades:SPURI", pol["politica"]),
                        ),
                    ),
                ),
            ),
        ),
        E(
            "xades:SignedDataObjectProperties",
            E(
                "xades:DataObjectFormat",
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
        referencia("", _resumen(c14n(documento).encode()), True, Id=ids["Reference"]),
        referencia(
            f"#{ids['SignedProperties']}",
            _resumen(c14n(propiedades, con_xades).encode()),
            Type="http://uri.etsi.org/01903#SignedProperties",
        ),
        referencia(f"#{ids['KeyInfo']}", _resumen(c14n(llave, raiz_ns).encode())),
    )
    valor = base64.b64encode(
        _openssl(
            "dgst",
            "-sha256",
            "-sign",
            str(clave_pem),
            entrada=c14n(info, raiz_ns).encode(),
            contraseña=contraseña,
        )
    ).decode()
    documento.hijos.append(
        E(
            "ds:Signature",
            info,
            E("ds:SignatureValue", valor, Id=ids["SignatureValue"]),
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
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n' + c14n(documento)
        ).encode(), valor
    finally:
        documento.hijos.pop()


def enviar(
    contenido, ctx, territorio="gipuzkoa", entorno="pruebas", baja=False, tiempo=60
):
    """Lo manda al servicio REST del territorio con el certificado de cliente ya abierto (anexo IV). Devuelve la respuesta (bytes)."""
    import urllib.request

    url = TERRITORIOS[territorio]["baja" if baja else "alta"][entorno]
    peticion = urllib.request.Request(
        url, data=contenido, headers={"Content-Type": "application/xml;charset=UTF-8"}
    )
    try:
        with urllib.request.urlopen(peticion, context=ctx, timeout=tiempo) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        return e.read()


def respuesta(crudo):
    """{estado («00» recibido, «01» rechazado), descripcion, csv, errores: [(código, texto)]} de la respuesta de Gipuzkoa."""
    import xml.etree.ElementTree as ET

    try:
        raiz = ET.fromstring(crudo)
    except ET.ParseError:
        return {
            "estado": "",
            "descripcion": "la respuesta no se entiende",
            "csv": "",
            "errores": [],
        }
    for e in raiz.iter():
        e.tag = e.tag.rsplit("}", 1)[-1]
    errores = [
        (
            m.findtext("Codigo") or "",
            " ".join(
                (m.findtext("Descripcion") or m.findtext("Azalpena") or "").split()
            ),
        )
        for m in raiz.iter("ResultadoValidacion")
    ]
    return {
        "estado": raiz.findtext(".//Estado") or "",
        "descripcion": raiz.findtext(".//Descripcion") or "",
        "csv": raiz.findtext(".//CSV") or "",
        "errores": errores,
    }



def ficheros(e, carpeta, cert_pem, clave_pem, licencia, territorio="gipuzkoa", contraseña=None, software=None):
    """Los ficheros de alta de todas las facturas emitidas no anuladas, en orden y encadenados, en `carpeta` (uno por factura,
    «<numserie>.xml»), con su código TicketBAI y su QR: [(numserie, fichero, código, url del QR)]. Para probarlos o mandarlos; el
    programa aún no los genera solo al emitir."""
    from .declaracion import productor
    from .version import NOMBRE, ORDEN, VERSION

    software = software or {"licencia": licencia, "nif": productor().get("nif", ""), "nombre": NOMBRE, "version": VERSION}
    if not software["nif"]:
        raise NoSePuede(f"Falta el NIF de quien fabrica el programa ({ORDEN} declaracion --nif): va en cada fichero TicketBAI.")
    with e.b._db() as db:
        horas = {r["numserie"]: (r["creada"] or "")[11:19] for r in db.execute("SELECT numserie, creada FROM emitidas")}
    nif = e.emisor()["nif"]
    entorno = e.ajustes.get("entorno", "pruebas")
    anterior, sale = None, []
    carpeta.mkdir(parents=True, exist_ok=True)
    import re

    # todas, también las anuladas (su alta se expidió y está en la cadena); lo ya firmado no se vuelve a firmar: su firma es la que se
    # mandó, la que lleva el código TicketBAI y el QR impresos y la que encadena la siguiente
    for f in sorted(e.todas(), key=lambda f: (f["fecha"], horas.get(f["numserie"], ""), f["numserie"])):
        destino = carpeta / f"{f['numserie']}.xml"
        if destino.exists():
            m = re.search(r"<ds:SignatureValue[^>]*>([^<]+)</ds:SignatureValue>", destino.read_text(encoding="utf-8"))
            if not m:
                raise NoSePuede(f"El fichero {destino.name} no lleva firma: quítalo o arréglalo antes de seguir la cadena.")
            firma = m[1]
        else:
            xml, firma = firmar(factura(f, e.quien_la_dio(f), software, horas.get(f["numserie"]) or "00:00:00", anterior), cert_pem, clave_pem, territorio,
                                contraseña)
            destino.write_bytes(xml)
        serie, numero = _serie_numero(f["numserie"])
        ident = identificador(nif, f["fecha"], firma)
        sale.append((f["numserie"], destino, ident, url_qr(territorio, ident, serie, numero, f["total"], entorno)))
        anterior = {"serie": serie, "numero": numero, "fecha": f["fecha"], "firma": firma}
    return sale
