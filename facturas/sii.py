"""Suministro Inmediato de Información del IVA (SII): los libros registro de facturas expedidas y recibidas, factura a factura, por el
servicio web de la AEAT (arts. 62.6 y 69 bis del Reglamento del IVA).

Fuentes (sede de la AEAT, «SII. Información técnica», versión 1.1, copiadas en docs/sii): SuministroLR.xsd, SuministroInformacion.xsd,
RespuestaSuministro.xsd, los WSDL de emitidas y recibidas, «Validaciones y errores» v1.1 y la «Descripción del servicio web».

Cada factura es un registro con su periodo: el del 303 en que va, un mes o, si el 303 es de cada trimestre (quien lleva el SII porque quiere,
`apuntes.cada_mes`, y lo de antes de entrar en él), un trimestre. Lo que la AEAT ya aceptó se recuerda por su huella (tabla `sii`, que no se
cambia ni se borra): si la factura cambia, se manda como modificación (A1); si desaparece, se da de baja. Lleva el SII quien lo dice en «Datos
del año» (gran empresa, REDEME, grupo de IVA u opción voluntaria), desde el mes que diga; quien entra con el año empezado manda también lo de
antes de ese año, hasta el 31 de diciembre (art. 68 ter del Reglamento; pregunta 2.48 de la AEAT, que lo admite con las mismas claves que lo demás).

También los cobros y pagos del criterio de caja (`cobros_pagos`, servicios aparte) y, con prorrata, el libro de bienes de inversión
(`bienes_inversion`).

La inversión del sujeto pasivo (preguntas 3.5 y 4.3 de la AEAT): en lo comprado, su bloque con el IVA que calcula quien compra (en lo de otro
país de la UE no: va con la clave 09); en lo vendido, «S2» con el tipo y la cuota a cero, y con «S1» en la misma factura, «S3».

Lo comprado fuera de la UE va con el DUA («F5») y no con la factura de quien lo vende (pregunta 4.5).

Lo que no se hace: el libro aparte de operaciones intracomunitarias."""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

from .bienes import de_inversion
from .comprobar import DE_RECIBIDA, fecha_escrita
from .importes import eur, nif_extranjero, nif_valido
from .verifactu import NO_XML

SII = "https://www2.agenciatributaria.gob.es/static_files/common/internet/dep/aplicaciones/es/aeat/ssii/fact/ws/SuministroInformacion.xsd"
SIILR = "https://www2.agenciatributaria.gob.es/static_files/common/internet/dep/aplicaciones/es/aeat/ssii/fact/ws/SuministroLR.xsd"
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
ET.register_namespace("sii", SII)
ET.register_namespace("siiLR", SIILR)
ET.register_namespace("soapenv", SOAP)

# Direcciones de los WSDL de la sede (puerto de pruebas: «prewww1»; con certificado de sello, «www10»/«prewww10»)
SERVICIO = {
    "pruebas": {"E": "https://prewww1.aeat.es/wlpl/SSII-FACT/ws/fe/SiiFactFEV1SOAP", "R": "https://prewww1.aeat.es/wlpl/SSII-FACT/ws/fr/SiiFactFRV1SOAP",
                "C": "https://prewww1.aeat.es/wlpl/SSII-FACT/ws/fe/SiiFactCOBV1SOAP", "P": "https://prewww1.aeat.es/wlpl/SSII-FACT/ws/fr/SiiFactPAGV1SOAP",
                "B": "https://prewww1.aeat.es/wlpl/SSII-FACT/ws/bi/SiiFactBIV1SOAP"},
    "produccion": {"E": "https://www1.agenciatributaria.gob.es/wlpl/SSII-FACT/ws/fe/SiiFactFEV1SOAP",
                   "R": "https://www1.agenciatributaria.gob.es/wlpl/SSII-FACT/ws/fr/SiiFactFRV1SOAP",
                   "C": "https://www1.agenciatributaria.gob.es/wlpl/SSII-FACT/ws/fe/SiiFactCOBV1SOAP",
                   "P": "https://www1.agenciatributaria.gob.es/wlpl/SSII-FACT/ws/fr/SiiFactPAGV1SOAP",
                   "B": "https://www1.agenciatributaria.gob.es/wlpl/SSII-FACT/ws/bi/SiiFactBIV1SOAP"},
}
LIBROS = {"E": "facturas expedidas", "R": "facturas recibidas", "C": "cobros (criterio de caja)", "P": "pagos (criterio de caja)",
          "B": "bienes de inversión"}
MEDIOS = {"01": "transferencia", "02": "cheque", "03": "no se cobra (fin del plazo)", "04": "otros medios", "05": "domiciliación"}
MAXIMO = 10000  # registros por envío (maxOccurs de SuministroLR.xsd)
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
    "XI",
}
# Lo que quieren decir algunos códigos de error de la AEAT («Validaciones y errores», 4.2)
EXPLICA = {
    "3000": "la AEAT ya tenía esa factura (también si se dio de baja: queda como anulada): la próxima vez irá como modificación.",
    "3001": "la AEAT ya tenía esa factura dada de baja.",
    "3002": "la AEAT no tiene esa factura: se volverá a mandar como nueva.",
    "1104": "el NIF de la contraparte no está identificado en el censo de Hacienda, o no casa con el nombre: corrígelo.",
    "1117": "el NIF de la contraparte no está identificado en el censo de Hacienda, o no casa con el nombre: corrígelo.",
}
# Quiere decir que la AEAT ya tiene la factura (dada de alta) aunque esta vez rechace el registro
YA_DENTRO = {"3000"}
NO_ESTA = {"3002"}


# ------------------------------------------------------------------------------------------------------------- fechas y plazos
def _pascua(año):
    a, b, c = año % 19, año // 100, año % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    return date(año, mes, (h + l - 7 * m + 114) % 31 + 1)


def festivos(año):
    """Los festivos nacionales que no cambian de una comunidad a otra (los únicos que excluye el art. 69 bis del Reglamento)."""
    fijos = {
        date(año, m, d)
        for m, d in (
            (1, 1),
            (1, 6),
            (5, 1),
            (8, 15),
            (10, 12),
            (11, 1),
            (12, 6),
            (12, 8),
            (12, 25),
        )
    }
    return fijos | {_pascua(año) - timedelta(days=2)}  # Viernes Santo


def habiles(desde, n):
    """El día en que se cumplen `n` días desde `desde`, sin contar sábados, domingos ni festivos nacionales."""
    d = desde
    while n:
        d += timedelta(days=1)
        if d.weekday() < 5 and d not in festivos(d.year):
            n -= 1
    return d


def periodo_del(fecha, mensual):
    """El periodo de una fecha: (año, mes) desde el mes `mensual`, en que se empieza a presentar un 303 cada mes, y (año, «1T») antes o si no se
    presenta así (None)."""
    año, mes = int(fecha[:4]), int(fecha[5:7])
    return (año, mes) if mensual and mes >= mensual else (año, f"{(mes + 2) // 3}T")


def _meses(periodo):
    """El primer mes y el último de un periodo."""
    p = periodo[1]
    return (3 * int(p[0]) - 2, 3 * int(p[0])) if isinstance(p, str) else (p or 1, p or 12)


def antes_de_entrar(periodo, desde):
    """Si ese periodo es de antes de llevar el SII, dentro del mismo año."""
    return bool(desde) and periodo[1] != 0 and (periodo[0], _meses(periodo)[0]) < tuple(desde)


def plazo(libro, fecha, periodo, desde=None):
    """Último día para enviar un registro (art. 69 bis.1 del Reglamento del IVA): cuatro días (sin sábados, domingos ni festivos nacionales)
    desde la expedición (expedidas) o el registro contable (recibidas), y en todo caso antes del día 16 del mes siguiente al periodo; si el 15 no
    es hábil, el primero que lo sea (pregunta 1.12 de la AEAT). Lo del año de antes de entrar en el SII (`desde`), hasta que acabe el año."""
    from .resumen import habil

    año, mes = periodo[0], _meses(periodo)[1]
    if periodo[1] == 0:  # libro de bienes de inversión: anual, con el último periodo del año (hasta el 30 de enero)
        return habil(date(año + 1, 1, 30))
    if antes_de_entrar(periodo, desde):
        return date(año, 12, 31)
    return min(habiles(date.fromisoformat(fecha), 4), habil(date(año + (mes == 12), mes % 12 + 1, 15)))


def fecha_aeat(iso):
    return date.fromisoformat(iso).strftime("%d-%m-%Y")


def _dia(marca):
    """El día, con la hora de aquí, de una marca de tiempo de la base (que las guarda en UTC: «2026-03-09 23:30:00»); None si no lo es."""
    try:
        return datetime.fromisoformat(marca).replace(tzinfo=timezone.utc).astimezone().date().isoformat()
    except (TypeError, ValueError):
        return None


def _imp(n):
    return f"{round(n, 2):.2f}"


def _tipo(t):
    return f"{float(t):.2f}"


# ------------------------------------------------------------------------------------------------------------- identificación
def identidad(nif, pais="", particular=False):
    """Cómo se identifica a la otra parte: ("NIF", nif) si es español; ("IDOtro", [...]) si es de fuera; None si no se puede.
    El número de IVA de otro país de la UE va con el tipo 02 y entero, con su prefijo (validación 14); de fuera de la UE, el documento de su
    país (04). También el de un `particular` de la UE, aunque parezca un número de IVA (el NIF de un portugués)."""
    n = re.sub(r"[^A-Z0-9]+", "", str(nif or "").upper())
    if not n:
        return None
    if nif_valido(n):
        return ("NIF", n[2:] if n.startswith("ES") and len(n) == 11 else n)
    prefijo = n[:2]
    if (nif_extranjero(n) or prefijo == "XI") and not particular:
        otro = (
            []
            if prefijo == "XI"
            else [("CodigoPais", "GR" if prefijo == "EL" else prefijo)]
        )
        return ("IDOtro", otro + [("IDType", "02"), ("ID", n[:20])])
    if pais and pais not in ("ES", ""):
        return (
            "IDOtro",
            [
                ("CodigoPais", "GR" if pais == "EL" else pais),
                ("IDType", "04"),
                ("ID", n[:20]),
            ],
        )
    return None


def _de_fuera(ident):
    return ident is not None and (ident[0] == "IDOtro" or ident[1].startswith("N"))


# ------------------------------------------------------------------------------------------------------------- registros
def _registro(
    libro,
    nif,
    numero,
    fecha,
    periodo,
    contenido,
    nombre,
    total,
    plazo_desde,
    de,
    avisos=(),
    bloquea=False,
    desde=None,
):
    """Un registro: lo que se envía (`contenido`, como lista de (etiqueta, valor o lista)) y lo que hace falta para seguirlo. `bloquea`:
    le falta algo sin lo que la AEAT lo rechazaría; no se envía hasta que se arregle (lo dicen sus avisos). `desde`: (año, mes) en que se entró en
    el SII, por el plazo de lo de antes."""
    clave = json.dumps(
        [list(periodo), contenido], ensure_ascii=False, separators=(",", ":")
    )
    return {
        "libro": libro,
        "nif": nif,
        "numero": numero,
        "fecha": fecha,
        "periodo": periodo,
        "contenido": contenido,
        "nombre": nombre,
        "total": total,
        "plazo": plazo(libro, plazo_desde, periodo, desde).isoformat(),
        "previo": antes_de_entrar(periodo, desde),
        "de": de,
        "avisos": list(avisos),
        "bloquea": bloquea,
        "huella": hashlib.sha256(clave.encode("utf-8")).hexdigest(),
    }


def _detalle_emitida(lineas, recargo=True):
    sale = []
    for x in lineas:
        d = [
            ("TipoImpositivo", _tipo(x["tipo"])),
            ("BaseImponible", _imp(x["base"])),
            ("CuotaRepercutida", _imp(x["cuota"])),
        ]
        if recargo and x.get("recargo"):
            d += [
                ("TipoRecargoEquivalencia", _tipo(x["recargo_tipo"])),
                ("CuotaRecargoEquivalencia", _imp(x["recargo"])),
            ]
        sale.append(("DetalleIVA", d))
    return sale


def _desglose_bloque(lineas, servicios):
    """Sujeta (exenta y no exenta) y no sujeta de un conjunto de líneas; [] si no hay nada."""
    no_exentas = [x for x in lineas if x["calificacion"] in ("S1", "S2")]
    hay = {x["calificacion"] for x in no_exentas}
    exentas, no_sujetas = {}, {}
    for x in lineas:
        if x["calificacion"] in ("S1", "S2"):
            continue
        if x["calificacion"] in ("N1", "N2"):
            no_sujetas[x["calificacion"]] = (
                no_sujetas.get(x["calificacion"], 0) + x["base"]
            )
        else:
            exentas[x["exenta"] or "E1"] = (
                exentas.get(x["exenta"] or "E1", 0) + x["base"]
            )
    bloque, sujeta = [], []
    if exentas:
        sujeta.append(
            (
                "Exenta",
                [
                    (
                        "DetalleExenta",
                        [("CausaExencion", c), ("BaseImponible", _imp(b))],
                    )
                    for c, b in exentas.items()
                ],
            )
        )
    if no_exentas:
        sujeta.append(
            (
                "NoExenta",
                [
                    ("TipoNoExenta", "S3" if len(hay) > 1 else hay.pop()),
                    (
                        "DesgloseIVA",
                        _detalle_emitida(no_exentas, recargo=not servicios),
                    ),
                ],
            )
        )
    if sujeta:
        bloque.append(("Sujeta", sujeta))
    if no_sujetas:
        bloque.append(
            (
                "NoSujeta",
                [
                    (k, _imp(no_sujetas[c]))
                    for c, k in (
                        ("N1", "ImportePorArticulos7_14_Otros"),
                        ("N2", "ImporteTAIReglasLocalizacion"),
                    )
                    if c in no_sujetas
                ],
            )
        )
    return bloque


def _es_entrega(x, entregas):
    """En el desglose por tipo de operación: entrega de bienes o prestación de servicios. Las exenciones de exportación y la entrega
    intracomunitaria (E2-E5) son entregas; la venta a distancia de la ventanilla única, también; lo demás, lo que diga «entregas»."""
    if x["calificacion"] not in ("S1", "S2") and x["exenta"] in ("E2", "E3", "E4", "E5"):
        return True
    if x.get("oss_clase") == "bienes":
        return True
    if x["calificacion"] in ("N1", "N2") or x["exenta"] in ("E1", "E6"):
        return x.get("oss_clase") == "bienes"
    return entregas


def tipo_desglose(lineas, contraparte, tipo_factura, entregas=False):
    if tipo_factura not in ("F2", "F4", "R5") and _de_fuera(
        contraparte
    ):  # obligatorio por tipo de operación (validaciones, desglose)
        servicios = [x for x in lineas if not _es_entrega(x, entregas)]
        bienes = [x for x in lineas if _es_entrega(x, entregas)]
        partes = []
        if servicios:
            partes.append(("PrestacionServicios", _desglose_bloque(servicios, True)))
        if bienes:
            partes.append(("Entrega", _desglose_bloque(bienes, False)))
        return ("DesgloseTipoOperacion", partes)
    return ("DesgloseFactura", _desglose_bloque(lineas, False))


def _clave_emitida(lineas, f=None):
    """Clave de régimen (L3.1 de la descripción del servicio): 17 ventanilla única, 02 exportación, 08 IGIC/IPSI, 07 criterio de caja, 01."""
    claves = []
    for x in lineas:
        if x.get("oss"):
            c = "17"
        elif not x["calificacion"] and x["exenta"] in ("E2", "E3"):
            c = "02"
        elif x["calificacion"] == "N2" and f and f.get("igic_ipsi"):
            c = "08"
        elif x.get("en_caja"):
            c = "07"
        else:
            c = "01"
        if c not in claves:
            claves.append(c)
    # la principal ha de admitir a las demás como adicionales (validaciones de ClaveRegimenEspecialOTrascendenciaAdicional1): con la 07
    # (criterio de caja) van la 01 y otras; con la 01 solo la 02. Por eso, si hay 07, va primero (probado con la AEAT el 20-dic-2026)
    if "07" in claves:
        claves.remove("07")
        claves.insert(0, "07")
    return claves[:3]


def _linea(x):
    """Calificación y exención de una línea de ingresos, como en los libros (`libros.expedida`)."""
    causa = x.get("causa", "")
    if x["tipo"]:
        return {"calificacion": "S1", "exenta": ""}
    if causa.startswith("N") or causa == "S2":
        return {"calificacion": causa, "exenta": ""}
    return {"calificacion": "", "exenta": causa or "E1"}


def emitidas(ingresos, emitidas_programa, titular_nif, desde=None, entregas=False, mensual=1):
    """Registros del libro de facturas expedidas. `ingresos`: las líneas del año (`cuentas.preparar`), una por tipo de IVA;
    `emitidas_programa`: {numserie: factura} de las emitidas con el programa, que dan el tipo de factura, la fecha de expedición, la
    descripción y lo que rectifican. `desde`: (año, mes) en que empieza el SII; `mensual`: el mes desde el que el 303 es mensual (`periodo_del`)."""
    grupos = {}
    for x in ingresos:
        if x.get("que_es"):  # una subvención o una indemnización no es una factura expedida
            continue
        grupos.setdefault(
            (x["numero"], x.get("hasta", ""), x["nif"], x["fecha"]), []
        ).append(x | _linea(x))
    sale, sin_numero = [], []
    for (numero, hasta, nif, fecha), lineas in grupos.items():
        periodo = periodo_del(fecha, mensual)
        if not numero:
            sin_numero.append(lineas[0]["de"])
            continue
        f = emitidas_programa.get(numero) if lineas[0].get("emitida") else None
        avisos = []
        contraparte = identidad(nif, lineas[0].get("pais", ""), lineas[0].get("particular"))
        base = sum(x["base"] for x in lineas)
        total = round(
            sum(x["base"] + x["cuota"] + (x.get("recargo") or 0) for x in lineas), 2
        )
        if f:
            tipo = f["tipo"]
            expedida, operacion = f["fecha"], f.get("fecha_operacion", "")
            descripcion = f.get("descripcion") or "Venta"
        else:
            tipo = ("F4" if hasta or abs(total) > 3000 else "F2") if not nif else "F1"
            if base < 0:
                tipo = "R4" if nif else "R5"
            expedida, operacion, descripcion = fecha, "", "Ingresos de la actividad"
        bloquea = False
        if nif and contraparte is None:
            avisos.append(
                f"El NIF «{nif}» no es español ni de la UE y no se sabe de qué país es: no se puede identificar a la otra parte."
            )
            bloquea = True
        claves = _clave_emitida(lineas, f)
        cuerpo = [("TipoFactura", tipo)]
        if tipo.startswith("R"):
            cuerpo.append(("TipoRectificativa", "I"))
            rect = (f or {}).get("rectificadas") or []
            if rect:
                cuerpo.append(
                    (
                        "FacturasRectificadas",
                        [
                            (
                                "IDFacturaRectificada",
                                [
                                    ("NumSerieFacturaEmisor", r["numserie"]),
                                    (
                                        "FechaExpedicionFacturaEmisor",
                                        fecha_aeat(r["fecha"]),
                                    ),
                                ],
                            )
                            for r in rect
                        ],
                    )
                )
        if operacion and operacion != expedida:
            cuerpo.append(("FechaOperacion", fecha_aeat(operacion)))
        cuerpo.append(("ClaveRegimenEspecialOTrascendencia", claves[0]))
        for i, c in enumerate(claves[1:], 1):
            cuerpo.append((f"ClaveRegimenEspecialOTrascendenciaAdicional{i}", c))
        cuerpo += [
            ("ImporteTotal", _imp(total)),
            ("DescripcionOperacion", descripcion[:500]),
        ]
        if tipo not in ("F2", "F4", "R5") and contraparte:
            nombre = (lineas[0]["nombre"] or nif)[:120]
            cuerpo.append(("Contraparte", [("NombreRazon", nombre), contraparte]))
        elif tipo not in ("F2", "F4", "R5"):
            avisos.append(
                "Falta el NIF del cliente: una factura completa lo necesita en el SII."
            )
            bloquea = True
        cuerpo.append(
            ("TipoDesglose", [tipo_desglose(lineas, contraparte, tipo, entregas)])
        )
        idf = [
            ("IDEmisorFactura", [("NIF", titular_nif)]),
            ("NumSerieFacturaEmisor", numero[:60]),
        ]
        if tipo == "F4":
            if hasta and hasta != numero:
                idf.append(("NumSerieFacturaEmisorResumenFin", hasta[:60]))
            else:  # un asiento resumen va del primer número al último (validaciones de IDFactura)
                avisos.append("Es un asiento resumen de tiques (pasa de 3.000 € o junta varios) y le falta el último número, en «Hasta».")
                bloquea = True
        idf.append(("FechaExpedicionFacturaEmisor", fecha_aeat(expedida)))
        contenido = [("IDFactura", idf), ("FacturaExpedida", cuerpo)]
        sale.append(
            _registro(
                "E",
                titular_nif,
                numero,
                expedida,
                periodo,
                contenido,
                lineas[0]["nombre"] or "",
                total,
                expedida,
                lineas[0]["de"],
                avisos,
                bloquea,
                desde,
            )
        )
    return sale, sin_numero


def recibidas(gastos, desde=None, año=None, periodo_de=None, registradas=None, titular=None, mensual=1):
    """Registros del libro de facturas recibidas: las facturas de los gastos (no lo que va sin factura), en el periodo del 303 que las
    deduce: el de su fecha o, si llegó con ese 303 ya presentado, el del primero abierto (`periodo_de`, de `trimestre.reparto_303`;
    sin él, y en el criterio de caja, que deduce al pagar, el de su fecha). Así el libro y los 303 dicen lo mismo, y el plazo se
    cuenta con el periodo en que de verdad se incluye (art. 69 bis.1 del Reglamento del IVA). `desde` y `mensual`, como en `emitidas`.

    `registradas`: {id: día en que la factura entró en el programa}, que es su fecha de registro contable y desde el que corren los
    cuatro días; sin él, la fecha de la factura. Cada registro lleva en `antes` la huella que tenía con la fecha de registro de las
    versiones anteriores (la de la factura): lo que la AEAT aceptó así se deja como está (`pendientes`).

    `titular`: {nif, nombre} del negocio, que en sus importaciones va también como proveedor: se registra el DUA («F5») y no la factura de
    quien vendió la mercancía (preguntas frecuentes del SII, 4.5)."""
    grupos = {}
    for x in gastos:
        if x.get("sin_factura") or not x.get("id") or x.get("importado"):
            continue
        if x.get("dua"):
            x = x | (titular or {})
        grupos.setdefault(x["id"], []).append(x)
    sale, sin_numero = [], []
    for lineas in grupos.values():
        x0 = lineas[0]
        fecha = x0["fecha"]
        registro = max(x0.get("recibida") or fecha, fecha)
        periodo = periodo_del(registro, mensual)
        if periodo_de and not any(x.get("en_caja") for x in lineas):
            suyo = periodo_de(x0)
            periodo = (periodo[0], int(suyo) if suyo.isdigit() else suyo)
        if año and periodo[0] != año:
            continue
        de_antes, registro = registro, max((registradas or {}).get(x0["id"]) or registro, fecha)
        if not x0["numero"]:
            sin_numero.append(x0["de"])
            continue
        avisos, bloquea = [], False
        emisor = identidad(x0["nif"], x0.get("pais", ""))
        if emisor is None:
            avisos.append(
                f"El NIF del proveedor «{x0['nif'] or 'sin NIF'}» no sirve para identificarlo: el SII no admite la factura sin él."
            )
            emisor, bloquea = ("NIF", x0["nif"] or ""), True
        base = sum(x["base"] for x in lineas)
        total = round(  # el de la factura: el IVA de la inversión del sujeto pasivo no está en ella
            sum(x["base"] + (0 if x.get("clave") == "ISP" else x["cuota"]) + (x.get("recargo") or 0) for x in lineas), 2
        )
        recargo = any(x.get("recargo") for x in lineas)
        deducible = (
            0 if recargo else round(sum(x["deducible"] for x in lineas), 2)
        )  # validación 14 de recibidas
        cuotas = round(sum(x["cuota"] for x in lineas if x["cuota"] > 0), 2)
        deducible = min(deducible, cuotas) if deducible > 0 else deducible
        agraria = x0.get("agraria")  # el recibo de una compra a un agricultor (preguntas frecuentes del SII, 4.8)
        tipo = "F6" if agraria else "F5" if x0.get("dua") else x0.get("solo_iva") or DE_RECIBIDA[bool(x0.get("simplificada")), base < 0]  # «R3»: la de lo que no se le ha pagado, con base 0
        clave = (
            "02"
            if agraria
            else "09"
            if x0.get("clave") == "09"
            else "07"
            if any(x.get("en_caja") for x in lineas)
            else "01"
        )
        detalle, invertido = [], []
        for x in lineas:
            d = [
                ("TipoImpositivo", _tipo(x["tipo"])),
                ("BaseImponible", _imp(x["base"])),
                ("CuotaSoportada", _imp(x["cuota"])),
            ] if not x.get("agraria") else [
                ("BaseImponible", _imp(x["base"])),
                ("PorcentCompensacionREAGYP", _tipo(x["tipo"])),
                ("ImporteCompensacionREAGYP", _imp(x["cuota"])),
            ]
            if x.get("recargo"):
                d += [
                    (
                        "TipoRecargoEquivalencia",
                        _tipo(
                            round(x["recargo"] / x["base"] * 100, 2) if x["base"] else 0
                        ),
                    ),
                    ("CuotaRecargoEquivalencia", _imp(x["recargo"])),
                ]
            if de_inversion(x):
                d.append(("BienInversion", "S"))
            (invertido if x.get("clave") == "ISP" else detalle).append(("DetalleIVA", d))
        from .apuntes import GASTOS

        descripcion = "Importación de mercancía" if x0.get("dua") else (
            ("Bien de inversión" if de_inversion(x0) else "Compra de inmovilizado")
            if x0.get("inversion") and not x0.get("concepto")
            else GASTOS.get(x0.get("concepto"), "Compras y gastos")
        )
        cuerpo = [("TipoFactura", tipo)]
        if tipo[0] == "R":
            cuerpo.append(("TipoRectificativa", "I"))
        cuerpo += [
            ("ClaveRegimenEspecialOTrascendencia", clave),
            ("ImporteTotal", _imp(total)),
            ("DescripcionOperacion", descripcion[:500]),
            ("DesgloseFactura", [(k, v) for k, v in (("InversionSujetoPasivo", invertido), ("DesgloseIVA", detalle)) if v]),
            (
                "Contraparte",
                [("NombreRazon", (x0["nombre"] or x0["nif"])[:120]), emisor],
            ),
            ("FechaRegContable", fecha_aeat(registro)),
            ("CuotaDeducible", _imp(deducible)),
        ]
        idf = [
            ("IDEmisorFactura", [emisor]),
            ("NumSerieFacturaEmisor", x0["numero"][:60]),
            ("FechaExpedicionFacturaEmisor", fecha_aeat(fecha)),
        ]
        contenido = [("IDFactura", idf), ("FacturaRecibida", cuerpo)]
        nif = emisor[1] if emisor[0] == "NIF" else dict(emisor[1])["ID"]
        r = _registro("R", nif, x0["numero"], fecha, periodo, contenido, x0["nombre"], total, registro, x0["de"], avisos, bloquea, desde)
        if de_antes != registro:
            viejo = [(k, fecha_aeat(de_antes) if k == "FechaRegContable" else v) for k, v in cuerpo]
            r["antes"] = _registro("R", nif, x0["numero"], fecha, periodo, [("IDFactura", idf), ("FacturaRecibida", viejo)], "", 0, de_antes, "")["huella"]
        sale.append(r)
    return sale, sin_numero


def cobros_pagos(caja, programa, titular_nif, año, desde=None, mensual=1):
    """Registros de los cobros (C) y pagos (P) del criterio de caja del año: uno por cobro o pago, para saber cuáles ya tiene la AEAT
    (el servicio solo da de alta; un cobro mal mandado se corrige a mano). La factura tiene que estar ya en el SII con la clave 07."""
    sale = []
    for g in (caja or {}).get("grupos", {}).values():
        x0 = g["lineas"][0]
        venta = g["venta"]
        f = programa.get(x0["numero"]) if venta and x0.get("emitida") else None
        expedida = f["fecha"] if f else x0["fecha"]
        if venta:
            idf = [("IDEmisorFactura", [("NIF", titular_nif)]), ("NumSerieFacturaEmisor", x0["numero"][:60]),
                   ("FechaExpedicionFacturaEmisor", fecha_aeat(expedida))]
            nif = titular_nif
        else:
            ident = identidad(x0["nif"]) or ("NIF", x0["nif"])
            idf = [("IDEmisorFactura", [("NombreRazon", (x0["nombre"] or x0["nif"])[:120]), ident]), ("NumSerieFacturaEmisor", x0["numero"][:60]),
                   ("FechaExpedicionFacturaEmisor", fecha_aeat(expedida))]
            nif = ident[1] if ident[0] == "NIF" else dict(ident[1])["ID"]
        if not x0["numero"]:
            continue
        for fecha, importe, medio in g.get("cobros", []):
            # el pago de una compra hecho antes de tener la factura va cuando llega la factura (como en el 303, `caja.preparar`): antes
            # no hay factura en el SII a la que apuntarlo
            cuando = fecha if venta else max(fecha, x0.get("recibida") or fecha)
            if cuando[:4] != str(año):
                continue
            periodo = periodo_del(cuando, mensual)
            libro = "C" if venta else "P"
            cobro = [("Fecha", fecha_aeat(fecha)), ("Importe", _imp(importe)), ("Medio", medio)]
            r = _registro(libro, nif, f"{x0['numero']}|{fecha}|{importe:.2f}|{medio}", expedida, periodo, [("IDFactura", idf), ("Cobro", cobro)],
                          x0["nombre"] or "", importe, cuando, g.get("nombre", ""), desde=desde)
            r |= {"factura": x0["numero"], "idf": idf, "cobro": cobro}
            sale.append(r)
    return sale


def _agrupar_cobros(registros):
    """Los cobros o pagos de la misma factura, en un solo registro con su lista (como lo pide SuministroLRCobrosEmitidas)."""
    por = {}
    for r in registros:
        x = por.setdefault((r["nif"], r["factura"], r["fecha"]), {"idf": r["idf"], "cobros": [], "libro": r["libro"]})
        x["cobros"].append(r["cobro"])
    nombre = {"C": ("Cobros", "Cobro"), "P": ("Pagos", "Pago")}
    return [{"contenido": [("IDFactura", x["idf"]), (nombre[x["libro"]][0], [(nombre[x["libro"]][1], c) for c in x["cobros"]])]}
            for x in por.values()]


def bienes_inversion(bienes, año, definitiva, regularizaciones):
    """Registros del libro de bienes de inversión del año (B; solo con prorrata, art. 61 del Reglamento del IVA): cada bien con IVA
    deducido que sigue en su periodo de regularización (5 años, o 10 los inmuebles), con la prorrata definitiva del año y su
    regularización (`prorrata._bienes`); el que se vende, con el número de esa factura y lo que se regulariza de una vez (art. 110,
    `prorrata.por_venta`). `bienes`: [{factura (numero), nif, nombre (proveedor), fecha, bien, inicio, venta, id}]; `regularizaciones`: lo
    de `prorrata.cerrar` («bienes»)."""
    del_año, de_venta = {}, {}
    for x in regularizaciones:
        if x.get("venta"):
            de_venta[x["bien"]] = x["importe"]
        else:
            del_año[x["factura"], x["fecha"]] = x["importe"]
    sale = []
    for x in bienes:
        ident = identidad(x["nif"]) or ("NIF", x["nif"])
        idf = [("IDEmisorFactura", [("NombreRazon", (x["nombre"] or x["nif"])[:120]), ident]), ("NumSerieFacturaEmisor", x["factura"][:60]),
               ("FechaExpedicionFacturaEmisor", fecha_aeat(x["fecha"]))]
        cuerpo = [("IdentificacionBien", x["bien"][:40]), ("FechaInicioUtilizacion", fecha_aeat(x["inicio"])), ("ProrrataAnualDefinitiva", _tipo(definitiva))]
        reg = del_año.get((x["factura"], x["fecha"]))
        if reg:
            cuerpo.append(("RegularizacionAnualDeduccion", _imp(reg)))
        if x.get("venta"):
            cuerpo.append(("IdentificacionEntrega", x["venta"][:40]))
            if reg := de_venta.get(x["id"]):
                cuerpo.append(("RegularizacionDeduccionEfectuada", _imp(reg)))
        nif = ident[1] if ident[0] == "NIF" else dict(ident[1])["ID"]
        r = _registro("B", nif, f"{x['factura']}|{x['bien'][:40]}", x["fecha"], (año, 0), [("IDFactura", idf), ("BienesInversion", cuerpo)],
                      x["nombre"], reg or 0, f"{año}-12-31", x.get("de", ""))
        r["factura"] = x["factura"]
        sale.append(r)
    return sale


# ------------------------------------------------------------------------------------------------------------- XML
def _poner(padre, contenido, ns_raiz=None):
    for nombre, valor in contenido:
        if isinstance(
            valor, tuple
        ):  # ("NIF", "…") o ("IDOtro", [...]) dentro de una lista: identidad
            valor = [valor]
        if nombre in ("IDFactura", "FacturaExpedida", "FacturaRecibida", "BienesInversion", "Cobros", "Pagos") and ns_raiz:
            e = ET.SubElement(padre, f"{{{ns_raiz}}}{nombre}")
        else:
            e = ET.SubElement(padre, f"{{{SII}}}{nombre}")
        if isinstance(valor, list):
            _poner(e, valor)
        else:
            e.text = NO_XML.sub(" ", str(valor))  # el nombre de un proveedor puede traer un carácter de control: el envío entero no se leería


def _cabecera(raiz, titular, tipo=None):
    cab = ET.SubElement(raiz, f"{{{SII}}}Cabecera")
    _poner(
        cab,
        [
            ("IDVersionSii", "1.1"),
            (
                "Titular",
                [("NombreRazon", titular["nombre"][:120]), ("NIF", titular["nif"])],
            ),
        ]
        + ([("TipoComunicacion", tipo)] if tipo else []),
    )


def _periodo(p):
    return [("Ejercicio", str(p[0])), ("Periodo", "0A" if p[1] == 0 else p[1] if isinstance(p[1], str) else f"{p[1]:02d}")]


def lote(libro, titular, registros, tipo="A0"):
    """El envío de un libro con hasta 10.000 registros del mismo tipo de comunicación: SuministroLRFacturasEmitidas o
    SuministroLRFacturasRecibidas, SuministroLRBienesInversion (B), o los cobros (C) y pagos (P) del criterio de caja (sin tipo ni
    periodo: solo se dan de alta)."""
    raiz_, reg_ = {"E": ("SuministroLRFacturasEmitidas", "RegistroLRFacturasEmitidas"), "R": ("SuministroLRFacturasRecibidas", "RegistroLRFacturasRecibidas"),
                   "B": ("SuministroLRBienesInversion", "RegistroLRBienesInversion"), "C": ("SuministroLRCobrosEmitidas", "RegistroLRCobros"),
                   "P": ("SuministroLRPagosRecibidas", "RegistroLRPagos")}[libro]
    raiz = ET.Element(f"{{{SIILR}}}{raiz_}")
    _cabecera(raiz, titular, None if libro in "CP" else tipo)
    if libro in "CP":
        registros = _agrupar_cobros(registros)
    for r in registros[:MAXIMO]:
        reg = ET.SubElement(raiz, f"{{{SIILR}}}{reg_}")
        if libro not in "CP":
            _poner(reg, [("PeriodoLiquidacion", _periodo(r["periodo"]))])
        _poner(reg, r["contenido"], SIILR)
    return raiz


def baja(libro, titular, registros):
    """BajaLRFacturasEmitidas o BajaLRFacturasRecibidas: `registros` con nif, numero, fecha, periodo (el del último alta o
    modificación, validación 24) y, en recibidas, nombre del emisor."""
    nombre = {"E": "Emitidas", "R": "Recibidas"}[libro]
    raiz = ET.Element(f"{{{SIILR}}}BajaLRFacturas{nombre}")
    _cabecera(raiz, titular)
    for r in registros[:MAXIMO]:
        reg = ET.SubElement(
            raiz,
            f"{{{SIILR}}}RegistroLRBaja{'Expedidas' if libro == 'E' else 'Recibidas'}",
        )
        _poner(
            reg,
            [
                (
                    "PeriodoLiquidacion",
                    _periodo(r["periodo"]),
                )
            ],
        )
        if libro == "E":
            emisor = [("NIF", titular["nif"])]
        else:
            ident = identidad(r["nif"]) or ("NIF", r["nif"])
            emisor = [("NombreRazon", (r.get("nombre") or r["nif"])[:120]), ident]
        idf = ET.SubElement(reg, f"{{{SIILR}}}IDFactura")
        _poner(
            idf,
            [
                ("IDEmisorFactura", emisor),
                ("NumSerieFacturaEmisor", r["numero"][:60]),
                ("FechaExpedicionFacturaEmisor", fecha_aeat(r["fecha"])),
            ],
        )
    return raiz


def sobre(cuerpo):
    e = ET.Element(f"{{{SOAP}}}Envelope")
    ET.SubElement(e, f"{{{SOAP}}}Header")
    ET.SubElement(e, f"{{{SOAP}}}Body").append(cuerpo)
    return b'<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(
        e, encoding="utf-8", xml_declaration=False
    )


def respuesta(crudo):
    """{estado (Correcto, ParcialmenteCorrecto, Incorrecto), csv, lineas: [{nif, numero, fecha (ISO), estado, codigo, texto}]}, o {error}."""
    try:
        raiz = ET.fromstring(crudo)
    except ET.ParseError:
        return {"error": "la respuesta de la AEAT no se entiende"}
    for e in raiz.iter():
        e.tag = e.tag.rsplit("}", 1)[-1]
    fallo = next(raiz.iter("Fault"), None)
    if fallo is not None:
        return {
            "error": " ".join(
                (fallo.findtext("faultstring") or "fallo sin explicar").split()
            )
        }
    r = next((x for x in raiz.iter() if x.tag.startswith("RespuestaLR")), None)
    if r is None:
        return {"error": "la respuesta de la AEAT no se entiende"}
    lineas = []
    for x in r.iter("RespuestaLinea"):
        emisor = x.find("IDFactura/IDEmisorFactura")
        nif = (
            (emisor.findtext("NIF") or emisor.findtext("IDOtro/ID") or "")
            if emisor is not None
            else ""
        )
        f = x.findtext("IDFactura/FechaExpedicionFacturaEmisor") or ""
        bien = x.findtext("IdentificacionBien")  # en el libro de bienes de inversión, cada bien de la factura
        lineas.append(
            {
                "nif": nif.strip(),
                "numero": (x.findtext("IDFactura/NumSerieFacturaEmisor") or "").strip() + (f"|{bien.strip()}" if bien else ""),
                "fecha": f"{f[6:10]}-{f[3:5]}-{f[0:2]}" if len(f) == 10 else "",
                "estado": x.findtext("EstadoRegistro") or "",
                "codigo": x.findtext("CodigoErrorRegistro") or "",
                "texto": " ".join(
                    (x.findtext("DescripcionErrorRegistro") or "").split()
                ),
                "csv": x.findtext("CSV") or "",
            }
        )
    return {
        "estado": r.findtext("EstadoEnvio") or "",
        "csv": r.findtext("CSV") or "",
        "lineas": lineas,
    }


def enviar(libro, contenido, ctx, entorno="pruebas", tiempo=120):
    """Lo envía con el certificado ya abierto (`verifactu.contexto`). Es una presentación ante Hacienda: solo cuando una persona lo pide."""
    import urllib.request

    peticion = urllib.request.Request(
        SERVICIO[entorno][libro],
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


# ------------------------------------------------------------------------------------------------------------- lo enviado
def preparar_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS sii (n INTEGER PRIMARY KEY, cuando TEXT, entorno TEXT, libro TEXT, accion TEXT, nif TEXT,
        numero TEXT, fecha TEXT, ejercicio INTEGER, periodo INTEGER, nombre TEXT, huella TEXT, estado TEXT, codigo TEXT, texto TEXT, csv TEXT)""")
    db.execute(
        "CREATE TRIGGER IF NOT EXISTS sii_no_cambia BEFORE UPDATE ON sii BEGIN SELECT RAISE(ABORT, 'lo enviado al SII no se cambia'); END"
    )
    db.execute(
        "CREATE TRIGGER IF NOT EXISTS sii_no_se_borra BEFORE DELETE ON sii BEGIN SELECT RAISE(ABORT, 'lo enviado al SII no se borra'); END"
    )


def _clave(libro, nif, numero, fecha):
    return (libro, re.sub(r"[^A-Z0-9]+", "", nif.upper()), numero.strip().upper(), fecha)


def situacion(filas):
    """{clave: {dentro, huella (la aceptada), periodo, nombre, ultimo}} de lo apuntado, por orden."""
    por = {}
    for r in filas:
        x = por.setdefault(
            _clave(r["libro"], r["nif"], r["numero"], r["fecha"]),
            {
                "dentro": False,
                "huella": "",
                "periodo": None,
                "nombre": r["nombre"],
                "ultimo": None,
            },
        )
        x["ultimo"] = r
        bien = r["estado"] in ("Correcto", "AceptadoConErrores")
        if r["accion"] == "baja":
            if bien or r["codigo"] == "3001":  # la AEAT la guarda como «Anulada»: para volver, modificación (un alta da 3000)
                x.update(dentro=False, huella="", anulada=True)
            elif r["codigo"] in NO_ESTA:
                x.update(dentro=False, huella="", anulada=False)
        elif bien:
            x.update(
                dentro=True,
                huella=r["huella"],
                periodo=(r["ejercicio"], r["periodo"]),
                nombre=r["nombre"],
            )
        elif r["codigo"] in YA_DENTRO:
            x.update(
                dentro=True, periodo=(r["ejercicio"], r["periodo"])
            )  # sin huella: la próxima vez, modificación
        elif r["codigo"] in NO_ESTA:
            x.update(dentro=False, huella="")
    return por


def pendientes(registros, filas, desde=None):
    """{"A0": [...], "A1": [...], "baja": [...], "al_dia": n}: lo que hay que mandar para que la AEAT tenga lo mismo que el programa.
    Lo que la AEAT tiene y aquí ya no está se da de baja con el periodo de su último alta (validación 24)."""
    sit = situacion(filas)
    sale = {"A0": [], "A1": [], "baja": [], "al_dia": 0, "bloqueados": []}
    vistos = set()
    for r in registros:
        k = _clave(r["libro"], r["nif"], r["numero"], r["fecha"])
        vistos.add(k)
        s = sit.get(k)
        if r["bloquea"]:  # no se manda hasta que se arregle; si ya estaba dentro, se deja como está
            sale.setdefault("bloqueados", []).append(r)
            continue
        if s and not s["dentro"] and s.get("anulada"):  # dada de baja y vuelve: la AEAT pide modificación (probado el 20-dic-2026)
            sale["A1"].append(r)
        elif not s or not s["dentro"]:
            sale["A0"].append(r)
        elif s["huella"] not in (r["huella"], r.get("antes")):  # `antes`: aceptado con la fecha de registro de las versiones de antes
            if s["periodo"] and tuple(s["periodo"]) != tuple(
                r["periodo"]
            ):  # cambia de periodo: baja en el viejo y modificación en el nuevo (tras la baja queda «Anulada» y un alta da 3000)
                sale["baja"].append(
                    {
                        "libro": r["libro"],
                        "nif": r["nif"],
                        "numero": r["numero"],
                        "fecha": r["fecha"],
                        "periodo": tuple(s["periodo"]),
                        "nombre": r["nombre"],
                    }
                )
                sale["A1"].append(r)
            else:
                sale["A1"].append(r)
        else:
            sale["al_dia"] += 1
    for k, s in sit.items():
        if (
            k not in vistos
            and k[0] in "ER"  # cobros, pagos y bienes no se dan de baja desde aquí
            and s["dentro"]
            and s["periodo"]
            and (not desde or s["periodo"][0] == desde[0])  # solo las del año que se manda
        ):
            u = s["ultimo"]
            sale["baja"].append(
                {
                    "libro": u["libro"],
                    "nif": u["nif"],
                    "numero": u["numero"],
                    "fecha": u["fecha"],
                    "periodo": tuple(s["periodo"]),
                    "nombre": s["nombre"],
                }
            )
    return sale


# ------------------------------------------------------------------------------------------------------------- el SII de una carpeta
def dicho(r):
    """El número de un registro, para leerlo: el de un cobro o un pago lleva dentro su día, su importe y su medio, y el de un bien, su
    nombre («F-1|2026-02-11|1210.00|04»), que es como se distinguen entre ellos; así salía en la pantalla."""
    if r["libro"] in ("C", "P") and r["numero"].count("|") >= 3:
        numero, fecha, importe, medio = r["numero"].rsplit("|", 3)
        return f"{numero}: {fecha_escrita(fecha)}, {eur(importe)}, {MEDIOS.get(medio, medio)}"
    return r["numero"].replace("|", ": ", 1) if r["libro"] == "B" else r["numero"]


def sin_poder_mandar(bloqueados, maximo=12):
    """Lo que no se puede mandar, dicho una vez por motivo: a un bar con un cierre de caja al mes, el mismo le salía doce veces."""
    por = {}
    for r in bloqueados:
        por.setdefault(" ".join(r["avisos"]), []).append(r)
    return [f"La factura {rs[0]['numero']} ({rs[0]['nombre'] or LIBROS[rs[0]['libro']]}) no se puede mandar: {motivo}" if len(rs) == 1 else
            f"{len(rs)} facturas no se pueden mandar: {motivo} Son: " + ", ".join(r["numero"] for r in rs[:maximo])
            + (f" y {len(rs) - maximo} más." if len(rs) > maximo else ".") for motivo, rs in por.items()]


class Suministro:
    """El SII de una carpeta: lo que hay que mandar, mandarlo y lo que respondió la AEAT."""

    def __init__(self, bandeja):
        self.b = bandeja
        with bandeja._db() as db:
            preparar_db(db)

    def filas(self, entorno=None):
        from .emitir import Emision

        entorno = entorno or Emision(self.b).ajustes["entorno"]
        with self.b._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM sii WHERE entorno = ? ORDER BY n", (entorno,))]

    def desde(self, año):
        """(año, mes) desde el que se lleva el SII según «Datos del año», o None si no se lleva."""
        mes = str(self.b.hoja(año)["datos"].get("sii", "") or "")
        return (año, int(mes)) if mes.isdigit() and 1 <= int(mes) <= 12 else None

    def registros(self, año, p=None):
        """(registros, sin número: [de dónde sale cada línea]) de un año en que se lleva el SII, entero (`plazo`): facturas expedidas y recibidas,
        cobros y pagos del criterio de caja y, con prorrata, el libro de bienes de inversión. `p`: lo de `cuentas.preparar` del 4.º trimestre
        (ingresos, gastos, caja, prorrata, facturas y bienes), si ya se tiene."""
        from .emitir import Emision

        desde = self.desde(año)
        if not desde:
            return [], []
        if p is None:
            from .cuentas import preparar

            p = preparar(self.b, año, 4)
        programa = {f["numserie"]: f for f in Emision(self.b).todas() if not f["anulada"]}
        entregas, mensual, nif = p["datos"]["sii_entregas"], p["datos"]["mensual"], self.b.negocio["nif"]
        e, sin_e = emitidas(p["ingresos"], programa, nif, desde, entregas, mensual)
        from .inicio import primer_mes
        from .trimestre import reparto_303

        r, sin_r = recibidas(p["gastos"], desde, año, reparto_303(mensual or 13, self.b.meses_303.get(año, {}) if mensual else {}, primer_mes(año, p["datos"])), self._registradas(),
                             self.b.negocio, mensual)
        cp = cobros_pagos(p.get("caja"), programa, nif, año, desde, mensual)
        bi = []
        pr = p.get("prorrata")
        if pr and pr.get("definitiva") is not None and p.get("facturas") is not None:
            bi = bienes_inversion(self._bienes(p, año), año, pr["definitiva"], pr.get("bienes") or [])
        return e + r + cp + bi, sin_e + sin_r

    def _registradas(self):
        """{id: día} en que cada factura recibida entró en el programa (cuando se leyó): su fecha de registro contable. No la de
        aprobarla, que cambia cada vez que se corrige algo de ella y haría parecer tardío un registro ya mandado."""
        with self.b._db() as db:
            return {r["id"]: d for r in db.execute("SELECT id, leida FROM facturas") if (d := _dia(r["leida"]))}

    def _bienes(self, p, año):
        """Los bienes de inversión con IVA deducido que siguen en su periodo de regularización (como `prorrata._bienes`)."""
        from .prorrata import compras

        vendido = {i: x["numero"] for x in reversed(p["ingresos"]) for i in x.get("vendido") or ()}  # con qué factura se vendió este año
        sale = []
        for c in compras(self.b, año - 10, año, p["facturas"], p.get("bienes") or []):
            bien, x0 = c["bien"], c["lineas"][0]
            if año > c["hasta"] or bien.get("hasta") and bien["hasta"].year < año:
                continue
            sale.append({"factura": x0["numero"], "nif": x0["nif"], "nombre": x0["nombre"], "fecha": x0["fecha"],
                         "bien": bien.get("nombre") or f"Bien de la factura {x0['numero']}", "de": x0["de"], "id": bien.get("id"), "venta": vendido.get(bien.get("id")),
                         "inicio": bien["desde"].isoformat() if bien else x0["fecha"]})
        return sale

    def pendiente(self, año, p=None):
        registros, sin_numero = self.registros(año, p)
        q = pendientes(registros, self.filas(), self.desde(año))
        q["sin_numero"], q["registros"] = sin_numero, registros
        return q

    def avisos(self, año, p, hoy=None):
        """[(gravedad, texto)] para el trimestre: lo que falta por mandar (y lo que ya va tarde), lo que no se puede mandar y lo que el SII
        cambia en las declaraciones."""
        from .trimestre import MESES

        if not self.desde(año):
            return []
        hoy, datos = (hoy or date.today()).isoformat(), p["datos"]
        p = self.pendiente(año, p)
        sale = []
        n = len(p["A0"]) + len(p["A1"]) + len(p["baja"])
        if n:
            tarde = [r for r in p["A0"] + p["A1"] if r["plazo"] < hoy]
            partes = [f"{k} {uno if k == 1 else uno + 's'}" for k, uno in ((len(p["A0"]), "alta"), (len(p["A1"]), "cambio"), (len(p["baja"]), "baja")) if k]
            texto = f"SII: hay {n} registro{'s' if n > 1 else ''} por mandar a la AEAT ({', '.join(partes)})"
            if tarde:
                texto += f"; {len(tarde)} ya fuera de plazo (cuatro días sin contar sábados, domingos ni festivos nacionales)"
            texto += ". Se mandan en «SII», con el certificado."
            if previos := sum(r["previo"] for r in p["A0"] + p["A1"]):
                texto += (f" {'Uno es' if previos == 1 else f'{previos} son'} de antes de entrar en el SII, este mismo año, y también {'va' if previos == 1 else 'van'}: "
                          f"hay hasta el 31/12/{año} (art. 68 ter del Reglamento del IVA).")
            sale.append(("revisa" if previos == n else "antes", texto))
        sale += [("antes", f"SII: {x[0].lower() + x[1:]}") for x in sin_poder_mandar(p["bloqueados"])]
        if p["sin_numero"]:
            k = len(p["sin_numero"])
            sale.append(("antes", f"SII: hay {k} ingreso{'s' if k > 1 else ''} o gasto{'s' if k > 1 else ''} sin número de factura, que el SII necesita: "
                         + ", ".join(p["sin_numero"][:5]) + (f" y {k - 5} más" if k > 5 else "")))
        rechazos = [f for f in situacion(self.filas()).values() if f["ultimo"]["estado"] not in ("Correcto", "AceptadoConErrores")
                    and f["ultimo"]["codigo"] not in YA_DENTRO]
        if rechazos:
            sale.append(("antes", f"SII: la AEAT rechazó {len(rechazos)} registro{'s' if len(rechazos) > 1 else ''} la última vez: " + "; ".join(
                f"{dicho(f['ultimo'])} ({f['ultimo']['codigo']} {f['ultimo']['texto']})".replace(" )", ")") for f in rechazos[:3])))
        if datos["mensual"]:
            sale.append(("ojo", "SII: el 303 es mensual (art. 71.3 del Reglamento del IVA) y se presenta hasta el día 30 del mes siguiente (el de "
                         "enero, hasta el final de febrero; el de diciembre, hasta el 30 de enero). No se presentan el 390 ni el 347: el resumen del "
                         "año va en la página 4 del 303 de diciembre."))
        elif datos["anual"]:
            sale.append(("revisa", "SII por opción con el IVA en declaración anual: la AEAT aún no ha dicho con qué periodo van los registros. Aquí van por trimestres: "
                         "compruébalo antes de mandarlos."))
        elif not datos["sin_303"]:
            sale.append(("ojo", "SII por opción: el 303 sigue siendo de cada trimestre, en su plazo de siempre (art. 71.3 del Reglamento del IVA). No se presentan el "
                         "390 ni el 347: el resumen del año va en la página 4 del 303 del 4.º trimestre."))
        if datos["sii"] % 3 != 1:
            sale.append(("revisa", "SII: empieza siempre con un trimestre, el siguiente al que se eligió o a entrar en la devolución mensual (arts. 30 y 68 bis del Reglamento "
                         f"del IVA), y en «Datos del año» pone que se lleva desde {MESES[datos['sii'] - 1]}. Compruébalo: tiene que ser enero, abril, julio u octubre."))
        return sale

    def _apuntar(self, entorno, accion, r, linea, cuando, error="", csv=""):
        """Apunta lo que respondió la AEAT de un registro. Sin línea suya en la respuesta (un fallo de todo el envío), queda como «Error»
        con la explicación. `csv`: el del envío, si la línea no trae el suyo."""
        from .verifactu import ahora

        texto = linea["texto"] if linea else (error or "sin respuesta para este registro")
        with self.b._db() as db:
            db.execute(
                "INSERT INTO sii (cuando, entorno, libro, accion, nif, numero, fecha, ejercicio, periodo, nombre, huella, estado, codigo, texto, csv) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cuando or ahora(), entorno, r["libro"], accion, r["nif"], r["numero"], r["fecha"], r["periodo"][0], r["periodo"][1],
                 r.get("nombre", ""), r.get("huella", ""), linea.get("estado", "Error") if linea else "Error",
                 (linea or {}).get("codigo", ""), texto, (linea or {}).get("csv", "") or (csv if linea else "")))

    def enviar(self, año, ctx, mandar=enviar, cuando=None):
        """Manda lo pendiente: por cada libro, primero las bajas, luego las altas y luego las modificaciones. Apunta la respuesta de cada
        registro. Devuelve [{libro, accion, enviados, estado, error, lineas}]. Con la versión caducada, Caducada (no se manda nada)."""
        from .emitir import Emision
        from .version import comprobar

        comprobar()

        entorno = Emision(self.b).ajustes["entorno"]
        titular = {"nombre": self.b.negocio["nombre"], "nif": self.b.negocio["nif"]}
        p = self.pendiente(año)
        hecho = []
        for libro in ("E", "R", "C", "P", "B"):  # los cobros y pagos, detrás de sus facturas
            for accion in ("baja", "A0", "A1"):
                todos = [r for r in p[accion] if r["libro"] == libro]
                if libro in "CP" and accion != "A0" or libro == "B" and accion == "baja":
                    continue  # cobros y pagos solo se dan de alta; un bien que sale del libro se quita a mano
                for i in range(0, len(todos), MAXIMO):
                    trozo = todos[i:i + MAXIMO]
                    cuerpo = baja(libro, titular, trozo) if accion == "baja" else lote(libro, titular, trozo, accion)
                    try:
                        crudo = mandar(libro, sobre(cuerpo), ctx, entorno)
                        res = respuesta(crudo)
                    except OSError as x:  # sin red o la AEAT no contesta: no se apunta nada, queda pendiente
                        hecho.append({"libro": libro, "accion": accion, "enviados": len(trozo), "estado": "", "error": f"no se ha podido enviar: {type(x).__name__}",
                                      "lineas": []})
                        continue
                    por = {(_clave(libro, l["nif"], l["numero"], l["fecha"])): l for l in res.get("lineas", [])}
                    for r in trozo:
                        linea = por.get(_clave(libro, r["nif"], r.get("factura") if libro in "CP" else r["numero"], r["fecha"]))
                        self._apuntar(entorno, accion, r, linea, cuando, res.get("error", ""), res.get("csv", ""))
                    hecho.append({"libro": libro, "accion": accion, "enviados": len(trozo), "estado": res.get("estado", ""), "error": res.get("error", ""),
                                  "lineas": [l for l in res.get("lineas", []) if l["estado"] != "Correcto"]})
        return hecho

    def fuera_de_plazo(self, año, hoy=None):
        """Los registros pendientes de alta cuyo plazo ya pasó."""
        hoy = (hoy or date.today()).isoformat()
        return [r for r in self.pendiente(año)["A0"] if r["plazo"] < hoy]
