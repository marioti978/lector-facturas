"""Registros de facturación VERI*FACTU: huella encadenada, XML según los esquemas de la AEAT, código QR y envío.

Fuentes (sede de la Agencia Tributaria, área de desarrolladores, copiadas en docs/verifactu): «Detalle de las especificaciones técnicas para
generación de la huella o hash» v0.1.2, «Detalle de las especificaciones técnicas del código QR» v0.5.0, SuministroLR.xsd y
SuministroInformacion.xsd, y la descripción del servicio web. Orden HAC/1177/2024 y RD 1007/2023.

Solo la modalidad VERI*FACTU (cada registro se envía a la AEAT): así los registros no necesitan firma electrónica ni registro de eventos."""

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from urllib.parse import quote

SF = "https://www2.agenciatributaria.gob.es/static_files/common/internet/dep/aplicaciones/es/aeat/tike/cont/ws/SuministroInformacion.xsd"
SFLR = "https://www2.agenciatributaria.gob.es/static_files/common/internet/dep/aplicaciones/es/aeat/tike/cont/ws/SuministroLR.xsd"
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
ET.register_namespace("sf", SF)
ET.register_namespace("sfLR", SFLR)
ET.register_namespace("soapenv", SOAP)

SERVICIO = {
    "pruebas": "https://prewww1.aeat.es/wlpl/TIKE-CONT/ws/SistemaFacturacion/VerifactuSOAP",
    "produccion": "https://www1.agenciatributaria.gob.es/wlpl/TIKE-CONT/ws/SistemaFacturacion/VerifactuSOAP",
}
COTEJO = {
    "pruebas": "https://prewww2.aeat.es/wlpl/TIKE-CONT/ValidarQR",
    "produccion": "https://www2.agenciatributaria.gob.es/wlpl/TIKE-CONT/ValidarQR",
}
TIPOS = {
    "F1": "Factura",
    "F2": "Factura simplificada",
    "R1": "Rectificativa",
    "R2": "Rectificativa por concurso del cliente",
    "R3": "Rectificativa por impago",
    "R4": "Rectificativa",
    "R5": "Rectificativa de una simplificada",
}
MAXIMO_ENVIO = 1000
# Recargo de equivalencia que se cobra a un cliente en ese régimen, según el IVA (art. 161 de la Ley del IVA; validación 15.3 de la AEAT).
# El de 1,75 % del tabaco no se emite aquí.
RECARGOS = {21: 5.2, 10: 1.4, 4: 0.5}
TARDE = 240  # segundos: lo que llega más tarde, la AEAT lo marca con el aviso 2004; si sale tan tarde es que hubo una incidencia
# Solo VERI*FACTU; puede llevar la facturación de varios negocios (una carpeta cada uno). IndicadorMultiplesOT lo calcula `Emision.sistema`
USO = {"TipoUsoPosibleSoloVerifactu": "S", "TipoUsoPosibleMultiOT": "S", "IndicadorMultiplesOT": "N"}
# IVA al 0 %: exenta (OperacionExenta) o no sujeta (CalificacionOperacion). Lo que sale en la factura, que tiene que decir por qué
CAUSAS = {
    "E1": "Exenta (art. 20 de la Ley del IVA)",
    "E2": "Exenta: exportación (art. 21 de la Ley del IVA)",
    "E3": "Exenta: operación asimilada a la exportación (art. 22 de la Ley del IVA)",
    "E4": "Exenta: régimen aduanero o fiscal (arts. 23 y 24 de la Ley del IVA)",
    "E5": "Exenta: entrega intracomunitaria (art. 25 de la Ley del IVA)",
    "E6": "Exenta por otra causa",
    "N1": "No sujeta (arts. 7 y 14 de la Ley del IVA y otros)",
    "N2": "No sujeta por las reglas de localización",
    "S2": "Inversión del sujeto pasivo (art. 84.Uno.2.º de la Ley del IVA)",  # sujeta: el IVA lo declara el cliente (`isp`, en las compras)
}
IMPAGO = {"R2": "Modificación de la base imponible por concurso de acreedores (art. 80.Tres de la Ley del IVA)",
          "R3": "Modificación de la base imponible por crédito incobrable (art. 80.Cuatro de la Ley del IVA)"}
INVERSION = "Inversión del sujeto pasivo"  # la mención obligatoria si el IVA lo declara el cliente (art. 6.1.m del Reglamento de facturación)
UE = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "GR", "FI", "FR", "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO",
      "SE", "SI", "SK"}  # registros por envío
# los países que admite el esquema de la AEAT (CountryType2 de SuministroInformacion.xsd): con otro código se rechaza el envío entero
PAISES = frozenset({
    "AF", "AL", "DE", "AD", "AO", "AI", "AQ", "AG", "SA", "DZ", "AR", "AM", "AW", "AU", "AT", "AZ", "BS", "BH", "BD", "BB", "BE", "BZ", "BJ", "BM",
    "BY", "BO", "BA", "BW", "BV", "BR", "BN", "BG", "BF", "BI", "BT", "CV", "KY", "KH", "CM", "CA", "CF", "CC", "CO", "KM", "CG", "CD", "CK", "KP",
    "KR", "CI", "CR", "HR", "CU", "TD", "CZ", "CL", "CN", "CY", "CW", "DK", "DM", "DO", "EC", "EG", "AE", "ER", "SK", "SI", "ES", "US", "EE", "ET",
    "FO", "PH", "FI", "FJ", "FR", "GA", "GM", "GE", "GS", "GH", "GI", "GD", "GR", "GL", "GU", "GT", "GG", "GN", "GQ", "GW", "GY", "HT", "HM", "HN",
    "HK", "HU", "IN", "ID", "IR", "IQ", "IE", "IM", "IS", "IL", "IT", "JM", "JP", "JE", "JO", "KZ", "KE", "KG", "KI", "KW", "LA", "LS", "LV", "LB",
    "LR", "LY", "LI", "LT", "LU", "XG", "MO", "MK", "MG", "MY", "MW", "MV", "ML", "MT", "FK", "MP", "MA", "MH", "MU", "MR", "YT", "UM", "MX", "FM",
    "MD", "MC", "MN", "ME", "MS", "MZ", "MM", "NA", "NR", "CX", "NP", "NI", "NE", "NG", "NU", "NF", "NO", "NC", "NZ", "IO", "OM", "NL", "BQ", "PK",
    "PW", "PA", "PG", "PY", "PE", "PN", "PF", "PL", "PT", "PR", "QA", "GB", "RW", "RO", "RU", "RE", "SB", "SV", "WS", "AS", "KN", "SM", "SX", "PM",
    "VC", "SH", "LC", "ST", "SN", "RS", "SC", "SL", "SG", "SY", "SO", "LK", "SZ", "ZA", "SD", "SS", "SE", "CH", "SR", "TH", "TW", "TZ", "TJ", "PS",
    "TF", "TL", "TG", "TK", "TO", "TT", "TN", "TC", "TM", "TR", "TV", "UA", "UG", "UY", "UZ", "VU", "VA", "VE", "VN", "VG", "VI", "WF", "YE", "DJ",
    "ZM", "ZW", "QU", "XB", "XU", "XN",
})
XI = "XI"  # Irlanda del Norte: tiene NIF-IVA (va como de la UE, sin país), pero no es un país del esquema
CANARIAS_CEUTA_MELILLA = ("35", "38", "51", "52")  # códigos postales donde no se aplica el IVA (va el IGIC o el IPSI)
# Lo que un XML 1.0 no admite: los caracteres de control que se cuelan al pegar un texto (el salto de línea de Word es U+000B). Un
# registro con uno no se puede leer ni enviar, y lo guardado no se cambia: no entran (`_e`) y lo ya guardado se lee sin ellos (`leer`)
NO_XML = re.compile("[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


CRITERIO_DE_CAJA = "Régimen especial del criterio de caja"  # la mención que ha de llevar la factura (art. 6.1 del Reglamento de facturación)


def en_caja(f, x):
    """Si una línea de la factura (o de su desglose) va por el régimen especial del criterio de caja: las que llevan IVA, de quien está
    acogido. Lo exento, lo no sujeto y la ventanilla única quedan fuera del régimen (como en `caja.venta` y en los libros)."""
    return f.get("regimen") == "07" and bool(x["tipo"]) and not f.get("oss")


def mencion_caja(f):
    """La mención que lleva la factura (PDF, Facturae y UBL), o None si nada de ella va por el criterio de caja. Si solo va una parte,
    dice cuál."""
    cuantas = sum(en_caja(f, l) for l in f["lineas"])
    return (CRITERIO_DE_CAJA + ("" if cuantas == len(f["lineas"]) else " (lo que lleva IVA)")) if cuantas else None


def mencion_inversion(f):
    """La mención de las facturas en las que el IVA lo declara el cliente, o None: las de aquí (S2) y los servicios a una empresa de otro país
    de la UE, que lo declara en el suyo (art. 2.3.b).b').a'' del Reglamento de facturación; también en inglés, que es para ella). Si solo
    va una parte, dice cuál."""
    c = f.get("destinatario") or {}
    fuera = c.get("pais", "ES") in UE and not c.get("particular") and not f.get("oss")
    suyas = [l.get("causa") == "S2" or fuera and l.get("causa") == "N2" for l in f["lineas"]]
    if not any(suyas):
        return None
    return INVERSION + (" (reverse charge)" if fuera else "") + ("" if all(suyas) else " (lo que va sin IVA)")


def _clave_regimen(f, x, causa):
    """Clave de régimen (lista L8A) de una línea del desglose."""
    if x.get("oss"):  # ventanilla única (pregunta frecuente de la AEAT sobre la OSS): clave 17
        return "17"
    if not x["tipo"] and causa in ("E2", "E3"):  # exportación: con la 01 no se admiten E2 ni E3 (validación 15.5)
        return "02"
    if not x["tipo"] and causa == "N2" and f.get("igic_ipsi"):  # cliente en Canarias, Ceuta o Melilla (preguntas frecuentes 22 y 23)
        return "08"
    if f.get("regimen") == "07":  # criterio de caja: solo lo que lleva IVA; lo exento y lo no sujeto, como en el régimen general
        return "07" if en_caja(f, x) else "01"
    return f.get("regimen", "01")


def fecha_aeat(iso):
    """2026-04-15 → 15-04-2026, como quieren el XML y el QR."""
    return date.fromisoformat(iso).strftime("%d-%m-%Y")


def importe(n):
    return f"{n:.2f}"


def ahora():
    """Fecha, hora y huso, como pide FechaHoraHusoGenRegistro: 2026-12-17T21:30:00+01:00."""
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def huella(campos):
    """SHA-256 en hexadecimal y mayúsculas de «nombre=valor&nombre=valor…», con los valores sin espacios a los lados."""
    cadena = "&".join(
        f"{k}={str(v if v is not None else '').strip()}" for k, v in campos
    )
    return hashlib.sha256(cadena.encode("utf-8")).hexdigest().upper()


def huella_alta(nif, numserie, fecha, tipo, cuota, total, anterior, generado):
    return huella(
        (
            ("IDEmisorFactura", nif),
            ("NumSerieFactura", numserie),
            ("FechaExpedicionFactura", fecha),
            ("TipoFactura", tipo),
            ("CuotaTotal", cuota),
            ("ImporteTotal", total),
            ("Huella", anterior),
            ("FechaHoraHusoGenRegistro", generado),
        )
    )


def huella_anulacion(nif, numserie, fecha, anterior, generado):
    return huella(
        (
            ("IDEmisorFacturaAnulada", nif),
            ("NumSerieFacturaAnulada", numserie),
            ("FechaExpedicionFacturaAnulada", fecha),
            ("Huella", anterior),
            ("FechaHoraHusoGenRegistro", generado),
        )
    )


def url_qr(nif, numserie, fecha_iso, total, entorno="pruebas"):
    """La dirección que lleva el QR: los parámetros codificados en UTF-8 («URL encoding»)."""
    return (
        f"{COTEJO[entorno]}?nif={quote(nif, safe='')}&numserie={quote(numserie, safe='')}&fecha={fecha_aeat(fecha_iso)}"
        f"&importe={quote(importe(total), safe='')}"
    )


# ---------------------------------------------------------------- XML de los registros


def _e(padre, nombre, texto=None):
    e = ET.SubElement(padre, f"{{{SF}}}{nombre}")
    if texto is not None:
        e.text = NO_XML.sub("", str(texto))
    return e


def leer(xml):
    """Un registro guardado, como elemento. Los que se guardaron con un carácter que un XML no admite (antes se colaban) se leen sin
    él: la huella sale igual, porque en ella no entra ningún texto libre, y así se pueden comprobar y enviar."""
    return ET.fromstring(NO_XML.sub("", xml))


def _sistema(padre, s):
    """El programa que genera el registro y quién lo fabrica."""
    x = _e(padre, "SistemaInformatico")
    for k in (
        "NombreRazon",
        "NIF",
        "NombreSistemaInformatico",
        "IdSistemaInformatico",
        "Version",
        "NumeroInstalacion",
    ):
        _e(x, k, s[k])
    for k in (
        "TipoUsoPosibleSoloVerifactu",
        "TipoUsoPosibleMultiOT",
        "IndicadorMultiplesOT",
    ):
        _e(x, k, s.get(k, USO[k]))


def _encadenamiento(padre, anterior):
    """`anterior`: {nif, numserie, fecha (dd-mm-aaaa), huella} del último registro, o None si es el primero."""
    e = _e(padre, "Encadenamiento")
    if not anterior:
        _e(e, "PrimerRegistro", "S")
        return
    r = _e(e, "RegistroAnterior")
    for k, v in (
        ("IDEmisorFactura", anterior["nif"]),
        ("NumSerieFactura", anterior["numserie"]),
        ("FechaExpedicionFactura", anterior["fecha"]),
        ("Huella", anterior["huella"]),
    ):
        _e(r, k, v)


# Lo que quieren decir algunos códigos de la AEAT, para quien no los conoce
EXPLICA = {
    "2004": "se generó hace más de 4 minutos: la AEAT lo da por bueno, pero avisa de que llegó tarde. Para que no pase, deja "
            "desbloqueado el certificado en «Emitir» y los registros salen al momento.",
    "1239": "el NIF del cliente no está en el censo de Hacienda, o no casa con el nombre escrito: corrige el cliente de esa factura (el "
            "nombre como figura en Hacienda) y se vuelve a enviar.",
    "3002": "la AEAT no tiene esa factura: el registro corregía uno que ella nunca aceptó. Corrígela otra vez y se manda como nuevo.",
}
# Un registro rechazado por duplicado trae cómo lo tiene ya la AEAT (RegistroDuplicado/EstadoRegistroDuplicado: Correcta,
# AceptadaConErrores o Anulada). Si ya había salido en un envío del que no llegó la respuesta, es que lo aceptó entonces, y se apunta
# así (`Emision.enviar`): un alta, como la tiene; una anulación, si la factura está anulada
YA_LO_TIENE = {"alta": {"Correcta": "Correcto", "AceptadaConErrores": "AceptadoConErrores"}, "anulacion": {"Anulada": "Correcto"}}


def registro_alta(f, emisor, sistema, anterior, generado, rechazo_previo=False):
    """(XML del RegistroAlta, huella). `f`: {numserie, fecha (ISO), tipo, descripcion, destinatario {nombre, nif} o None, desglose [{tipo, base,
    cuota}], cuota, total, rectificadas [{numserie, fecha}]}; `emisor`: {nombre, nif}."""
    fecha, cuota, total = (
        fecha_aeat(f["fecha"]),
        importe(f["cuota"]),
        importe(f["total"]),
    )
    h = huella_alta(
        emisor["nif"],
        f["numserie"],
        fecha,
        f["tipo"],
        cuota,
        total,
        anterior["huella"] if anterior else "",
        generado,
    )
    r = ET.Element(f"{{{SF}}}RegistroAlta")
    _e(r, "IDVersion", "1.0")
    i = _e(r, "IDFactura")
    (
        _e(i, "IDEmisorFactura", emisor["nif"]),
        _e(i, "NumSerieFactura", f["numserie"]),
        _e(i, "FechaExpedicionFactura", fecha),
    )
    _e(r, "NombreRazonEmisor", emisor["nombre"][:120])
    if rechazo_previo == "N":  # subsana uno que la AEAT aceptó (con errores o con un dato mal): sin rechazo previo
        _e(r, "Subsanacion", "S")
    elif rechazo_previo:  # corrige un registro que la AEAT rechazó: «X» si la AEAT no tiene ninguno de esa factura, «S» si tiene uno anterior
        _e(r, "Subsanacion", "S"), _e(r, "RechazoPrevio", rechazo_previo)
    _e(r, "TipoFactura", f["tipo"])
    if f["tipo"].startswith("R"):
        _e(
            r, "TipoRectificativa", "I"
        )  # por diferencias: la rectificativa lleva lo que cambia
        lista = _e(r, "FacturasRectificadas")
        for x in f["rectificadas"]:
            y = _e(lista, "IDFacturaRectificada")
            (
                _e(y, "IDEmisorFactura", emisor["nif"]),
                _e(y, "NumSerieFactura", x["numserie"]),
                _e(y, "FechaExpedicionFactura", fecha_aeat(x["fecha"])),
            )
    if f.get("fecha_operacion") and f["fecha_operacion"] != f["fecha"]:
        _e(r, "FechaOperacion", fecha_aeat(f["fecha_operacion"]))
    _e(r, "DescripcionOperacion", (f["descripcion"] or "Venta")[:500])
    if f.get("destinatario"):
        d = _e(_e(r, "Destinatarios"), "IDDestinatario")
        c = f["destinatario"]
        _e(d, "NombreRazon", c["nombre"][:120])
        if c.get("pais", "ES") in ("ES", ""):
            _e(d, "NIF", c["nif"])
        elif c["pais"] == XI:  # NIF-IVA de Irlanda del Norte: no lleva país (no es exigible con el tipo 02, y XI no está en la lista)
            o = _e(d, "IDOtro")
            _e(o, "IDType", "02"), _e(o, "ID", c["nif"][:20])
        else:  # de otro país: su número de IVA si es de la UE; si no, el documento de su país
            o = _e(d, "IDOtro")
            # un particular (ventanilla única) se identifica con el documento de su país (04), no con el número de IVA (02)
            _e(o, "CodigoPais", "GR" if c["pais"] == "EL" else c["pais"]), _e(o, "IDType", "02" if c["pais"] in UE and not c.get("particular") else "04"),
            _e(o, "ID", c["nif"][:20])
    desglose = _e(r, "Desglose")
    for x in f["desglose"]:
        d = _e(desglose, "DetalleDesglose")
        causa = x.get("causa") or ("N2" if x.get("oss") else "E1")  # las emitidas antes de poder elegirla salieron como E1
        _e(d, "Impuesto", "01"), _e(d, "ClaveRegimen", _clave_regimen(f, x, causa))
        if x.get("oss"):  # no sujeta aquí por reglas de localización: sin tipo ni cuota (validación 15.4); el IVA del otro país, en el 369
            _e(d, "CalificacionOperacion", "N2"), _e(d, "BaseImponibleOimporteNoSujeto", importe(x["base"]))
        elif x["tipo"]:
            (
                _e(d, "CalificacionOperacion", "S1"),
                _e(d, "TipoImpositivo", importe(x["tipo"])),
            )
            (
                _e(d, "BaseImponibleOimporteNoSujeto", importe(x["base"])),
                _e(d, "CuotaRepercutida", importe(x["cuota"])),
            )
            if x.get("recargo"):
                _e(d, "TipoRecargoEquivalencia", importe(x["recargo"])), _e(d, "CuotaRecargoEquivalencia", importe(x["cuota_recargo"]))
        elif causa == "S2":  # sujeta y no exenta, con el IVA a cargo del cliente: tipo y cuota tienen que ir, y a cero (validación 15.4)
            _e(d, "CalificacionOperacion", "S2"), _e(d, "TipoImpositivo", "0.00")
            _e(d, "BaseImponibleOimporteNoSujeto", importe(x["base"])), _e(d, "CuotaRepercutida", "0.00")
        else:
            _e(d, "CalificacionOperacion" if causa.startswith("N") else "OperacionExenta", causa)
            _e(d, "BaseImponibleOimporteNoSujeto", importe(x["base"]))
    _e(r, "CuotaTotal", cuota), _e(r, "ImporteTotal", total)
    _encadenamiento(r, anterior)
    _sistema(r, sistema)
    (
        _e(r, "FechaHoraHusoGenRegistro", generado),
        _e(r, "TipoHuella", "01"),
        _e(r, "Huella", h),
    )
    return ET.tostring(r, encoding="unicode"), h


def registro_anulacion(f, emisor, sistema, anterior, generado, sin_registro_previo=False, rechazo_previo=False):
    """`sin_registro_previo`: la AEAT no tiene el alta de esa factura (la rechazó). `rechazo_previo`: repite una anulación que la AEAT
    rechazó, de un alta que sí tiene («anulación por rechazo» del servicio web, 9.2.2)."""
    fecha = fecha_aeat(f["fecha"])
    h = huella_anulacion(
        emisor["nif"],
        f["numserie"],
        fecha,
        anterior["huella"] if anterior else "",
        generado,
    )
    r = ET.Element(f"{{{SF}}}RegistroAnulacion")
    _e(r, "IDVersion", "1.0")
    i = _e(r, "IDFactura")
    (
        _e(i, "IDEmisorFacturaAnulada", emisor["nif"]),
        _e(i, "NumSerieFacturaAnulada", f["numserie"]),
        _e(i, "FechaExpedicionFacturaAnulada", fecha),
    )
    if sin_registro_previo:
        _e(r, "SinRegistroPrevio", "S")
    elif rechazo_previo:
        _e(r, "RechazoPrevio", "S")
    _encadenamiento(r, anterior)
    _sistema(r, sistema)
    (
        _e(r, "FechaHoraHusoGenRegistro", generado),
        _e(r, "TipoHuella", "01"),
        _e(r, "Huella", h),
    )
    return ET.tostring(r, encoding="unicode"), h


def comprobar(xml):
    """Recalcula la huella de un registro guardado: (huella que dice, huella que sale, huella anterior que dice)."""
    r = leer(xml)

    def t(ruta):
        return (r.findtext("/".join(f"{{{SF}}}{p}" for p in ruta.split("/"))) or "").strip()

    anterior = t("Encadenamiento/RegistroAnterior/Huella")
    if r.tag.endswith("RegistroAlta"):
        sale = huella_alta(
            t("IDFactura/IDEmisorFactura"),
            t("IDFactura/NumSerieFactura"),
            t("IDFactura/FechaExpedicionFactura"),
            t("TipoFactura"),
            t("CuotaTotal"),
            t("ImporteTotal"),
            anterior,
            t("FechaHoraHusoGenRegistro"),
        )
    else:
        sale = huella_anulacion(
            t("IDFactura/IDEmisorFacturaAnulada"),
            t("IDFactura/NumSerieFacturaAnulada"),
            t("IDFactura/FechaExpedicionFacturaAnulada"),
            anterior,
            t("FechaHoraHusoGenRegistro"),
        )
    return t("Huella"), sale, anterior


def lote(emisor, registros, incidencia=False):
    """El RegFactuSistemaFacturacion con la cabecera y hasta 1.000 registros. `incidencia`: salen tarde por un problema técnico (art. 16.4
    de la Orden), y así se dice en la cabecera."""
    raiz = ET.Element(f"{{{SFLR}}}RegFactuSistemaFacturacion")
    cab = ET.SubElement(raiz, f"{{{SFLR}}}Cabecera")
    o = _e(cab, "ObligadoEmision")
    _e(o, "NombreRazon", emisor["nombre"][:120]), _e(o, "NIF", emisor["nif"])
    if incidencia:
        _e(_e(cab, "RemisionVoluntaria"), "Incidencia", "S")
    for x in registros[:MAXIMO_ENVIO]:
        ET.SubElement(raiz, f"{{{SFLR}}}RegistroFactura").append(leer(x))
    return raiz


def sobre(emisor, registros, incidencia=False):
    """El mensaje SOAP que se envía."""
    e = ET.Element(f"{{{SOAP}}}Envelope")
    ET.SubElement(e, f"{{{SOAP}}}Header")
    ET.SubElement(e, f"{{{SOAP}}}Body").append(lote(emisor, registros, incidencia))
    return b'<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(
        e, encoding="utf-8", xml_declaration=False
    )


def respuesta(crudo):
    """{estado, espera (segundos), lineas: [{numserie, estado, codigo, texto, duplicado}]} de RespuestaRegFactuSistemaFacturacion, o {error}
    si es un fallo SOAP. `duplicado`: si lo rechaza por estar duplicado, cómo tiene ya la AEAT ese registro ({estado, codigo, texto})."""
    raiz = ET.fromstring(crudo)
    for e in raiz.iter():
        e.tag = e.tag.rsplit("}", 1)[-1]
    fallo = next(raiz.iter("Fault"), None)
    if fallo is not None:
        return {
            "error": " ".join(
                (fallo.findtext("faultstring") or "fallo sin explicar").split()
            )
        }
    r = next(raiz.iter("RespuestaRegFactuSistemaFacturacion"), None)
    if r is None:
        return {"error": "la respuesta de la AEAT no se entiende"}
    lineas = [
        {
            "numserie": (x.findtext("IDFactura/NumSerieFactura") or "").strip(), "operacion": x.findtext("Operacion/TipoOperacion") or "",
            "estado": x.findtext("EstadoRegistro") or "",
            "codigo": x.findtext("CodigoErrorRegistro") or "",
            "texto": " ".join((x.findtext("DescripcionErrorRegistro") or "").split()),
            "duplicado": None if (d := x.find("RegistroDuplicado")) is None else {
                "estado": (d.findtext("EstadoRegistroDuplicado") or "").strip(), "codigo": d.findtext("CodigoErrorRegistro") or "",
                "texto": " ".join((d.findtext("DescripcionErrorRegistro") or "").split())},
        }
        for x in r.iter("RespuestaLinea")
    ]
    return {
        "estado": r.findtext("EstadoEnvio") or "",
        "espera": int(r.findtext("TiempoEsperaEnvio") or 60),
        "csv": r.findtext("CSV") or "",
        "lineas": lineas,
    }


def contexto(certificado, clave, contraseña=None):
    """La conexión con el certificado ya abierto, en PEM o en un .p12 (`certificados`). La contraseña (texto o función que la pide) solo se usa aquí y no se
    guarda."""
    import ssl

    from .certificados import en_pem, es_p12

    if es_p12(certificado) and callable(contraseña):
        contraseña = contraseña()
    ctx = ssl.create_default_context()
    with en_pem(certificado, clave, contraseña) as (cert, suya):
        ctx.load_cert_chain(cert, suya, password=contraseña)
    return ctx


def enviar(contenido, certificado, clave, entorno="pruebas", tiempo=60, contraseña=None, ctx=None):
    """Lo envía a la AEAT con el certificado electrónico (PEM). Lo llama solo quien pulsa «Enviar»: es una presentación ante Hacienda.

    `contraseña`: función que la pide, si la clave está cifrada (lo recomendable); el programa no la guarda."""
    import urllib.request

    ctx = ctx or contexto(certificado, clave, contraseña)
    peticion = urllib.request.Request(
        SERVICIO[entorno],
        data=contenido,
        headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'},
    )
    try:
        with urllib.request.urlopen(peticion, context=ctx, timeout=tiempo) as r:
            return r.read()
    except (
        urllib.error.HTTPError
    ) as e:  # un fallo SOAP llega con código 500 y su explicación dentro
        return e.read()


def nif_ok(n):
    return bool(re.fullmatch(r"[0-9A-Z]{9}", n or ""))


def desfase(entorno="pruebas", tiempo=10):
    """Segundos que va adelantado (positivo) o atrasado este ordenador respecto a la hora de la AEAT, por la cabecera «Date» de su
    servidor; None si no se puede saber. Los registros llevan la hora de este ordenador y su error máximo es de un minuto (art. 7.e de la Orden).
    No manda nada: solo pregunta la hora a la página de cotejo, sin certificado y sin caché (una copia guardada traería una hora vieja)."""
    import email.utils
    import time
    import urllib.request

    try:
        antes = time.time()
        with urllib.request.urlopen(urllib.request.Request(COTEJO[entorno], method="HEAD", headers={"Cache-Control": "no-cache"}), timeout=tiempo) as r:
            fecha = r.headers.get("Date")
        despues = time.time()
    except urllib.error.HTTPError as e:  # contesta con un error, pero también con su hora
        fecha, despues = e.headers.get("Date"), time.time()
    except (OSError, ValueError):
        return None
    if not fecha:
        return None
    suya = email.utils.parsedate_to_datetime(fecha).timestamp()
    return round((antes + despues) / 2 - suya)  # la cabecera va en segundos enteros: ±1 s
