"""Ingresos desde un libro registro de facturas expedidas en Excel, y gastos sin factura (nóminas, cuotas de autónomo…) desde uno de
gastos: el que exporta Tugesto, el de Hacienda (el que saca este programa) u otro con columnas parecidas, también la hoja de cálculo de cada uno (`hoja_propia`). Van a lo escrito a mano de
cada trimestre, como si se hubiera tecleado. Los gastos con factura no: entran por sus facturas."""

import os
import re
import unicodedata
from collections import Counter
from datetime import date
from functools import lru_cache
from pathlib import Path

from . import extracto
from .apuntes import GASTOS, INGRESO, NO_ES_VENTA, OTRO, SIN_IVA
from .comprobar import RETENCIONES, TIPOS, fecha_escrita, fecha_iso
from .importes import DEMASIADO, cantidad, centimos, eur, solo_codigo

# Nombre de columna (sin tildes, signos ni espacios) → campo. «Número registro» de Tugesto no es el de la factura.
COLUMNAS = {
    "fecha": {"fecha", "fechaexpedicion", "fechafactura", "fechadeexpedicion"},
    "numero": {
        "nufra",
        "nfra",
        "numfra",
        "numero",
        "numerofactura",
        "nfactura",
        "numerodefactura",
        "factura",
        "serienumero",  # «(Serie-Número)»: así se llama en la hoja de recibidas y de gastos del libro de Hacienda
    },
    "serie": {"serie"},  # en la hoja de expedidas del de Hacienda va en su propia columna
    "hasta": {"numerofinal"},
    "nif": {"nifcif", "nif", "identificacion", "nifdestinatario", "cif"},
    "nombre": {"nombreorazonsocial", "nombredestinatario", "nombreexpedidor", "nombre", "cliente"},
    "base": {"base", "baseimponible"},
    "tipo": {"iva", "tipodeiva", "tipoiva", "ivaigic", "tipoimpositivo"},
    "cuota": {"importeiva", "cuotaivarepercutida", "cuotaiva", "cuota"},
    "retencion": {"importeretencion", "importeretenidodelirpf", "retencion"},
    "recargo": {"cuotarec", "cuotarecargoeq", "cuotarecargo", "recargoequivalencia", "totalreceq"},  # el que se cobra a un comerciante en recargo de equivalencia
    # por qué no lleva IVA, en el libro de Hacienda: no sujeta o con inversión del sujeto pasivo (N1, N2, S2) o exenta (E1 a E6)
    "calificacion": {"calificaciondelaoperacion"},
    "exenta": {"operacionexenta"},
    "ingreso": {"conceptodeingreso"},
    "clave": {"clavedeoperacion"},
    # y en el de Tugesto, el importe en la columna de lo que es
    "exportacion": {"exportacionnoue", "exportacion"},
    "ue": {"intracomunitarias"},
    "isp": {"isp", "inversiondelsujetopasivo"},
    # cuándo se hizo lo que se factura, que es lo que dice en qué trimestre va el IVA
    "operacion": {"fechaoperacion", "fechadeoperacion"},
    # solo en los de gastos
    "contabilizado": {"fechacontabilizado"},
    "cuenta": {"cuenta"},
    "concepto": {"conceptodegasto"},
    "gasto": {"gastocomputable", "gastodeducible"},
    "clase": {"tipodefactura"},
    "orden": {"numeroregistro", "numerorecepcion"},
    # en la hoja que lleva cada uno: si la factura vale (`hoja_propia`), de qué es y lo que suma, con lo que se sabe de qué va un importe que se puede leer de dos maneras
    "estado": {"estado", "situacion", "estadofactura", "estadodelafactura"},
    "texto": {"concepto", "descripcion", "detalle"},
    "categoria": {"categoria", "tipodegasto", "tipogasto"},
    "total": {"total", "totalfactura", "importetotal"},
}
# Cuenta del plan contable → tipo de gasto. La 681 (amortización) no: la calcula el programa con los bienes de «Año».
CUENTAS = {"640": "G04", "641": "G07", "642": "G05", "649": "G10", "621": "G12", "622": "G13", "623": "G19", "624": "G22", "625": "G20", "626": "G24",
           "627": "G22", "628": "G18", "629": "G22", "631": "G26", "650": "G34", "659": "G37", "662": "G23", "665": "G23", "668": "G23", "669": "G23"}
# Los conceptos de gasto de un libro de Hacienda (LSI.xlsx, nota 11) que aquí van en otro, y los de amortización, que no se importan
# Los que empiezan por GX son de un diseño anterior, y aún los pone alguno (Contasimple)
EN_OTRO = {"G06": "G45", "G09": "G10", "G40": "G19", "G41": "G19", "G42": "G19", "G43": "G37", "GX1": "G01", "GX2": "G05", "GX3": "G10", "GX4": "GY4", "GX5": "G22",
           "GX6": "G23", "GX7": "G26"}
AMORTIZACION = {"GX8", "GY8", "G27", "G28", "G29", "G30", "G31", "G32", "G33", "G38"}
HACEN_FALTA = ("fecha", "base")
_DICHOS = {"fecha": "la fecha", "numero": "el número de la factura", "base": "la base", "nif": "el NIF"}
_QUE_FALTA = {"fecha": "la fecha", "numero": "el número de la factura", "base": "la base, que es el importe sin IVA"}
# Los mismos campos con los títulos que ponen otros programas y quien lo lleva en una hoja de cálculo, en limpio (`_en_limpio`): «Nº Fra.» es «numerofactura».
# Solo para lo que no está con uno de los de arriba
OTROS_NOMBRES = {
    "fecha": {"fechafactura", "fechaexpedicion", "fechaemision", "fechaexpedida", "fechadocumento", "facturafecha", "emision"},
    "registro": {"fecharegistro", "fechacontable", "fechacontabilizacion", "fechacontabilizado", "fechacontabilizada", "fechaasiento", "fecharecepcion", "fechaentrada"},
    "numero": {"numero", "numerofactura", "facturanumero", "numerodocumento", "documento", "serienumero", "numeroserie", "serienumerofactura", "codigofactura"},
    "nif": {"nif", "cif", "dni", "nifcif", "cifnif", "nifdni", "dninif", "dnicif", "nifcifdni", "nifdnicif", "identificacionfiscal", "numeroidentificacionfiscal", "nifiva"}
           | {n + de for n in ("nif", "cif", "nifcif", "cifnif") for de in ("cliente", "proveedor", "destinatario", "expedidor", "emisor", "acreedor", "tercero")},
    "nombre": {"nombre", "cliente", "proveedor", "acreedor", "razonsocial", "nombrerazonsocial", "nombreapellidos", "nombreapellidosrazonsocial", "nombrefiscal", "denominacion",
               "contacto", "destinatario", "tercero", "clienteproveedor", "emisor"} | {n + de for n in ("nombre", "razonsocial") for de in ("cliente", "proveedor", "destinatario", "emisor")},
    "base": {"base", "baseimponible", "baseimporte", "baseiva", "importebase", "basefactura", "baseimponibleiva", "subtotal", "importesiniva", "basesiniva", "importeneto", "neto",
             "totalbase", "totalbaseimponible", "importesinimpuestos"},
    "tipo": {"iva", "tipoiva", "tipoimpositivo", "ivaigic", "igic"},
    "cuota": {"cuota", "cuotaiva", "importeiva", "ivaimporte", "totaliva", "ivarepercutido", "ivasoportado", "cuotarepercutida", "cuotasoportada", "importecuota", "cuotaivarepercutido",
              "cuotaivasoportado", "impuestos", "totalimpuestos"},
    "retencion": {"retencion", "importeretencion", "importeretenido", "retencionirpf", "irpf", "importeirpf", "cuotairpf", "cuotaretencion", "totalretencion", "totalirpf", "importeretencionirpf"},
    "recargo": {"recargo", "recargoequivalencia", "cuotarecargo", "cuotarecargoequivalencia", "importerecargo", "importerecargoequivalencia", "cuotare", "re"},
}
_PALABRAS = {"n": "numero", "no": "numero", "num": "numero", "nro": "numero", "fra": "factura", "fact": "factura", "fac": "factura", "facturas": "factura", "f": "fecha", "fec": "fecha",
             "b": "base", "imp": "importe", "ret": "retencion", "retenido": "retencion", "rec": "recargo", "eq": "equivalencia", "equiv": "equivalencia", "bases": "base", "cuotas": "cuota"}
_SOBRAN = {"de", "del", "la", "el", "los", "las", "y", "o", "al", "a", "en", "por", "eur", "euros", "porcentaje", "pct"}
# El IVA y lo retenido pueden ir en euros, en tanto por ciento o de las dos maneras (`_tantos_y_euros`): el campo del tanto → el de los euros, las palabras de su título y los tantos que hay
_DOBLES = {"tipo": ("cuota", {"iva", "igic"}, TIPOS), "tanto": ("retencion", {"irpf", "retencion"}, RETENCIONES)}
_LO_COBRADO = {"repercutido", "repercutida", "soportado", "soportada"}
# El recargo de equivalencia de cada tipo de IVA (`apuntes.RECARGO_UE`, y el del tabaco), para las columnas que lo llevan en el título
_DE_RECARGO = {5.2: 21, 1.75: 21, 1.4: 10, .5: 4}


class NoSeEntiende(ValueError):
    pass


@lru_cache(maxsize=8192, typed=True)  # cada título se mira muchas veces
def _nombre(v):
    s = (
        unicodedata.normalize("NFKD", str(v or ""))
        .encode("ascii", "ignore")
        .decode()
        .lower()
    )
    return re.sub(r"[^a-z0-9]", "", s)


@lru_cache(maxsize=8192, typed=True)
def _trozos(v):
    """Las palabras de un título, enteras y sin lo que no dice nada: «N.º de Fra.» → [numero, factura]; «Base al 21 %» → [base, 21]."""
    s = unicodedata.normalize("NFKD", str(v if v is not None else "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(?:[a-z]\.){1,}[a-z]?\b\.?", lambda m: m[0].replace(".", "") + " ", s)  # I.V.A., C.I.F., N.º
    return [_PALABRAS.get(x, x) for x in re.findall(r"\d+(?:[.,]\d+)?|[a-z]+", s) if x not in _SOBRAN]


def _en_limpio(v):
    return "".join(_trozos(v))


def _columnas(nombres, columnas=COLUMNAS):
    """{campo: índice} con la primera columna que encaja de cada campo. Una columna de porcentaje («% Retención», que en el libro de
    Tugesto va delante de «Importe Retención») no es la de un importe: se tomaba el 15 del tipo por los euros retenidos."""
    hay = {}
    for i, n in enumerate(nombres):
        campo = next(
            (c for c, sinonimos in columnas.items() if _nombre(n) in sinonimos), None
        )
        if campo in ("base", "cuota", "retencion", "gasto", "recargo") and "%" in str(n or ""):
            continue
        if campo and campo not in hay:
            hay[campo] = i
    for i, n in enumerate(nombres):
        if i in hay.values() or not (limpio := _en_limpio(n)):
            continue
        en_tanto = "%" in str(n)
        campo = next((c for c in columnas if limpio in OTROS_NOMBRES.get(c, ()) and c not in hay and (c == "tipo" or not en_tanto)), None)
        if campo:
            hay[campo] = i
    return hay


def _cabecera(filas, hacen_falta=HACEN_FALTA + ("numero",), columnas=COLUMNAS):
    """(fila donde empiezan los datos, {campo: índice}). La cabecera puede ir en una fila o en dos (título y subtítulo)."""
    return _encabezado(filas, hacen_falta, columnas)[:2]


def _encabezado(filas, hacen_falta, columnas=COLUMNAS):
    """Lo de `_cabecera` y el título de cada columna."""
    for i, fila in enumerate(filas[:20]):
        una, dos = _columnas(fila, columnas), {}
        if i + 1 < len(filas):
            dos = _columnas(juntos := _en_una(fila, filas[i + 1]), columnas)
        if all(c in una for c in hacen_falta) and len(una) >= len(dos):
            return i + 1, _tantos_y_euros(filas[i + 1:], una, fila), fila
        if all(c in dos for c in hacen_falta):
            return i + 2, _tantos_y_euros(filas[i + 2:], dos, juntos), juntos
    faltan = [dicho for c, dicho in _DICHOS.items() if c in hacen_falta or c == "fecha"]
    raise NoSeEntiende("no encuentro la fila de títulos" + (f": hacen falta al menos {', '.join(faltan[:-1])} y {faltan[-1]}" if faltan[1:] else ""))


def que_le_falta(filas):
    """La columna que le falta a una hoja para leerse como un libro, si tiene las demás; si no se parece a uno, «»."""
    hay = max(({*_columnas(f), *_columnas(_en_una(f, g))} & _QUE_FALTA.keys() for f, g in zip(filas[:20], [*filas[1:21], []])), key=len, default=set())
    faltan = [dicho for c, dicho in _QUE_FALTA.items() if c not in hay]
    return faltan[0] if len(faltan) == 1 else ""


def _en_una(arriba, abajo):
    """Los títulos que van en dos filas, en una: vale el de abajo o, si no hay, el de arriba. El que solo dice «%», «Cuota» o «Importe» lleva detrás el de encima, que puede cubrir varias
    columnas («IRPF» sobre «%» y «Cuota»): sin él, la cuota del IRPF era otra del IVA y su tanto por ciento no se sabía de qué era."""
    sale, encima = [], ""
    for t, s in zip(arriba, abajo):
        dicho = str(s if s is not None else "").strip()
        encima = str(t or "").strip() or (encima if dicho else "")
        de_que = {*_trozos(encima)}
        if dicho and {*_trozos(s)} <= {"cuota", "importe", "tipo"} and de_que and de_que <= {"iva", "igic", "irpf", "retencion"}:
            sale.append(f"{dicho} {encima}")
        else:
            sale.append(s if _nombre(s) or dicho and not _nombre(t) else t)
    return sale


def _de_cual(titulo):
    """De los que pueden ir en euros o en tanto por ciento (`_DOBLES`), cuál es esa columna, o «»: «IVA», «% IRPF», «I.V.A. (€)», «Retención 15 %»; no «Total con IVA» ni «Base IRPF»."""
    palabras = {x for x in _trozos(titulo) if not x[0].isdigit()}
    suyos = [k for k, (_, de, _) in _DOBLES.items() if palabras & de]
    return suyos[0] if len(suyos) == 1 and palabras <= {"iva", "igic", "irpf", "retencion", "tipo", "impositivo", "cuota", "importe", "total"} | _LO_COBRADO else ""


def _dice_que_lleva(titulo):
    """«euros» o «tanto», si lo dice el título de la columna; si no, «»."""
    t = str(titulo or "").lower()
    if re.search(r"€|\beur", t) or {*_trozos(titulo)} & ({"cuota", "importe", "total"} | _LO_COBRADO):
        return "euros"
    return "tanto" if re.search(r"%|porcent|\bpct\b|\btipo\b", t) and not re.search(r"\d", t) else ""


def _da_el_total(base, x, total, campo):
    """Si con `x` de IVA (o de retención) la base da ese total, con alguno de los tantos por ciento que hay de lo otro."""
    otros, signo = (RETENCIONES, 1) if campo == "tipo" else (TIPOS, -1)
    return any(abs(base + signo * (x - base * o / 100) - total) < .03 for o in (0, *otros))


def _es_un_tanto(ternas, titulo, campo):
    """Si esa columna de `_DOBLES` lleva tantos por ciento y no euros: lo ponen sus celdas («21 %») o su título o, si no, lo dicen sus números. `ternas`: [(lo que lleva, la base, el total)].
    Un 21 de una base de 100 es las dos cosas y da igual; un 4 de una de 40, también, y no da igual (1,60 € o 4 €): lo dice el total. Si todos valen para las dos, son tantos: en «IRPF», un
    15 es el 15 %. Sin ninguno, «IVA» es el tipo, y lo retenido, los euros."""
    if any(isinstance(v, str) and re.search(r"\d\s*%", v) for v, _, _ in ternas):
        return True
    if dice := _dice_que_lleva(titulo):
        return dice == "tanto"
    mas, dos = _lo_que_dicen(ternas, campo)
    return mas > 0 or not mas and not re.search(r"\d", str(titulo)) and bool(dos or campo == "tipo")


def _lo_que_dicen(ternas, campo):
    """(cuántos números de una columna de `_DOBLES` solo pueden ser tantos por ciento, menos los que solo pueden ser euros; cuántos pueden ser las dos cosas)."""
    mas = dos = 0
    for v, base, total in ternas:
        n, base, total = (abs(_importe(x) or 0) for x in (v, base, total))
        if not n or not base:
            continue
        tantos, t = _DOBLES[campo][2], round(n * 100, 2) if n < 1 else n  # 0,21 por «21 %»
        tanto, euros = any(abs(t - x) < .001 for x in tantos), n > 47 or any(abs(n - base * x / 100) < .02 for x in tantos)
        if tanto and euros and total and abs(base * t / 100 - n) > .02:
            en_tanto, en_euros = (_da_el_total(base, x, total, campo) for x in (base * t / 100, n))
            tanto, euros = (en_tanto, en_euros) if en_tanto != en_euros else (True, True)
        mas, dos = mas + tanto - euros, dos + (tanto and euros)
    return mas, dos


def _tantos_y_euros(datos, col, titulos):
    """`col` con el IVA y lo retenido en su campo, según lleve euros («cuota», «retencion») o un tanto por ciento («tipo», «tanto»). El título muchas veces no lo dice («IVA», «IRPF»), y hay
    quien pone las dos columnas: la segunda se perdía, y quedaban 0 € de IVA o 15 € de retención."""
    col = dict(col)
    for tanto, (euros, _, _) in _DOBLES.items():
        otras = {j for c, j in col.items() if c not in (tanto, euros)}
        suyas = [j for j, t in enumerate(titulos) if j not in otras and (j in (col.get(tanto), col.get(euros)) or _de_cual(t) == tanto)]
        son = {j: _es_un_tanto([(_celda(x, j), _celda(x, col.get("base")), _celda(x, col.get("total"))) for x in datos], titulos[j], tanto) for j in suyas}
        en_tanto, en_euros = (sorted((j for j in suyas if son[j] == si), key=lambda j: _dice_que_lleva(titulos[j]) != dice) for si, dice in ((True, "tanto"), (False, "euros")))
        col = {c: j for c, j in col.items() if c not in (tanto, euros)} | ({tanto: en_tanto[0]} if en_tanto else {})
        if not en_euros and tanto in col:  # con el tanto en su columna, la otra son los euros si sale de él: también con un tipo que aquí no se conoce (el IGIC) o todo a cero
            en_euros = [j for j in suyas if j != col[tanto] and not _dice_que_lleva(titulos[j]) and _sale_de(datos, col, tanto, j)]
        if tanto == "tipo" and tanto not in col:  # «%» o «Tipo», sin decir de qué
            col |= next(({tanto: j} for j, t in enumerate(titulos) if j not in otras and (_en_limpio(t) in ("tipo", "impuesto") or "%" in str(t) and not _en_limpio(t)) and _son_tipos(datos, j)), {})
        if en_euros and not (tanto in col and _sin_calcular(datos, col, tanto, en_euros[0])):
            col[euros] = en_euros[0]
    if not {"tipo", "cuota"} & col.keys() and "total" in col and _hasta_el_total(datos, col):
        col["resto"] = col["total"]
    return col


def _sale_de(datos, col, tanto, j):
    """Si lo que lleva la columna `j` es la base por el tanto por ciento de su fila, en casi todas (la suma de muchos tiques baila unos céntimos)."""
    van = [(abs(_importe(_celda(x, j)) or 0), abs((_importe(_celda(x, col.get("base"))) or 0) * (_tanto(_celda(x, col[tanto])) or 0) / 100)) for x in datos]
    return sum(abs(n - sale) < max(.02, sale * .01) for n, sale in van) * 2 > len(van)


def _son_tipos(datos, j):
    hay = [None if re.match(r"0\d", str(v)) else _tanto(v) for x in datos if (v := _celda(x, j)) not in (None, "")]  # «04» es un código
    return any(hay) and all(n in TIPOS | {0} for n in hay)


def _sin_calcular(datos, col, tanto, j):
    """Si la columna de los euros va a cero en todas las filas y las hay con su tanto por ciento: es de un programa que guarda las fórmulas sin calcular. Salvo que el total diga lo mismo."""
    if any(_importe(_celda(x, j)) for x in datos):
        return False
    con = [(base, _importe(_celda(x, col.get("total")))) for x in datos if (base := _importe(_celda(x, col.get("base")))) and _tanto(_celda(x, col[tanto]))]
    return bool(con) and not any(total and _da_el_total(base, 0, total, tanto) for base, total in con)


def _hasta_el_total(datos, col):
    """Si en un libro que no dice el IVA, lo que va de la base al total es siempre uno de sus tipos."""
    van = [(base, total - base + abs(retencion or 0)) for x in datos if (base := _importe(_celda(x, col.get("base")))) and (total := _importe(_celda(x, col["total"])))
           for retencion in [_importe(_celda(x, col.get("retencion")))]]
    return any(abs(n) > .02 for _, n in van) and all(any(abs(n - base * t / 100) < .02 for t in (0, *TIPOS)) for base, n in van)


def _tanto(v):
    """Un tanto por ciento: 21, «21 %», «IVA 21%» o el 0,21 que guarda una celda con ese formato. «Exento» es 0. None si no se entiende."""
    if isinstance(v, str) and (m := re.search(r"(\d+(?:[.,]\d+)?)\s*%", v)):
        return float(m[1].replace(",", "."))
    if isinstance(v, str) and re.match(r"\s*(exent|no sujet)", v, re.I):
        return 0.0
    n = _importe(v)
    return round(n * 100, 2) if n and abs(n) < 1 else n


def _cuentas_de(valor):
    """(base, tipo, cuota, retención, recargo, si la cuota se ha calculado porque el libro no la trae) de una fila. `valor`: lo que hay en la casilla de cada campo. None lo que no se
    entiende. De lo retenido, los euros o, si solo dice el tanto por ciento, los que salen de él."""
    base, tipo, cuota, retencion, recargo = _importe(valor("base")), _tanto(valor("tipo")), _importe(valor("cuota")), _importe(valor("retencion")), _importe(valor("recargo"))
    if valor("retencion") in (None, ""):
        tanto = _tanto(valor("tanto"))
        retencion = None if tanto is None else centimos((base or 0) * tanto / 100)
    if valor("resto") not in (None, "") and None not in (base, retencion, total := _importe(valor("resto"))):
        cuota = round(total - base + (abs(retencion) if base > 0 else -abs(retencion)), 2)
    falta = bool(base and tipo) and valor("cuota") in (None, "")
    return base, tipo, centimos(base * tipo / 100) if falta else cuota, retencion, recargo, falta


def _de_un_tipo(titulo):
    """(«base», «cuota» o «recargo», el tipo de IVA) de una columna que lo lleva en el título («Base 21 %», «IVA 10%», «R.E. 5,2», «Exento»), o None."""
    trozos = _trozos(titulo)
    numeros, palabras = [float(x.replace(",", ".")) for x in trozos if x[0].isdigit()], {x for x in trozos if not x[0].isdigit()}
    if not numeros and palabras & {"exento", "exenta", "exentas"} and palabras <= {"exento", "exenta", "exentas", "base", "importe", "imponible", "iva", "total"}:
        return "base", 0
    if len(numeros) != 1 or palabras - {"base", "imponible", "importe", "iva", "cuota", "recargo", "equivalencia", "re", "tipo", "repercutido", "soportado", "total", "igic"}:
        return None
    if palabras & {"recargo", "re"}:
        return ("recargo", _DE_RECARGO[numeros[0]]) if numeros[0] in _DE_RECARGO else None
    if numeros[0] not in TIPOS:
        return None
    return ("base", numeros[0]) if "base" in palabras else ("cuota", numeros[0]) if palabras & {"cuota", "iva"} else None


def _por_tipos(filas):
    """La hoja con una columna de base y otra de cuota para cada tipo («Base 21 %», «IVA 21 %», «Base 10 %»…), que es como lo lleva quien lo hace a mano, con
    una línea por tipo. También con una sola base y el IVA de cada tipo en su columna («Base», «IVA 21 %», «IVA 10 %»). Las que se añaden van al final: cada fila sigue en la suya, que es
    la que se dice si no se entiende."""
    for i, fila in enumerate(filas[:20]):
        una = {}
        for dos in (False, True)[: 1 + (i + 1 < len(filas) and not any(map(_fecha, filas[i + 1])))]:  # la de abajo, con su fecha, es ya una factura (y sus 10 € de base, el 10 %)
            suyas, arriba = {}, ""
            for j in range(max(len(fila), len(filas[i + 1]) if dos else 0)):
                titulo, abajo = str(_celda(fila, j) or ""), str(_celda(filas[i + 1], j) or "") if dos else ""
                arriba = titulo or (arriba if abajo else "")
                if que := _de_un_tipo(f"{arriba} {abajo}" if dos else titulo):
                    suyas.setdefault(que, j)
            bases, cuotas = ({t for c, t in suyas if c == que} for que in ("base", "cuota"))
            if len(bases) > 1 or bases & cuotas or bases - {0} and not dos:
                return _una_por_tipo(filas, i + 1 + dos, suyas, dos=dos)
            una = una if dos else suyas
        if (cuotas := [j for (c, _), j in una.items() if c == "cuota"]) and (base := _columnas(fila).get("base")) is not None:
            if len(cuotas) == 1 and _es_un_tanto([(_celda(x, cuotas[0]), _celda(x, base), None) for x in filas[i + 1:]], fila[cuotas[0]], "tipo"):  # un 21 en cada fila: es el tipo
                return [*filas[:i], ["Tipo de IVA" if j == cuotas[0] else v for j, v in enumerate(fila)], *filas[i + 1:]]
            return _una_por_tipo(filas, i + 1, una, base)
    return filas


def _de_sus_cuotas(base, cuotas, exento):
    """[[base, tipo, cuota]] de una fila con una sola base y el IVA de cada tipo en su columna (`cuotas`: {tipo: euros}): la base de cada uno sale de su cuota, y lo que falta hasta la de la
    factura no llevaba IVA. `exento`: esa parte, si tiene su columna."""
    if len(cuotas) == 1:  # la de una factura al 10 % en la columna «IVA 21 %»: lo dicen sus números
        ((suyo, cuota),) = cuotas.items()
        if cuota and abs(base * suyo / 100 - cuota) > .02 and (otro := next((t for t in TIPOS if abs(base * t / 100 - cuota) < .02), None)):
            cuotas = {otro: cuota}
    por = {t: [round(n * 100 / t, 2), n] for t, n in cuotas.items() if n and t}
    falta = round(base - sum(b for b, _ in por.values()) - exento, 2)
    if por and (falta * base <= 0 or abs(falta) <= max(.01 + sum(1 / t for t in por), abs(base) * .001)):  # lo que baila por los céntimos de las cuotas, a la de más base
        mayor = max(por, key=lambda t: abs(por[t][0]))
        por[mayor][0], falta = round(por[mayor][0] + falta, 2), 0
    sin_iva = round(falta + exento, 2)
    return [[b, t, n] for t, (b, n) in sorted(por.items(), reverse=True)] + ([[sin_iva, 0, 0]] if sin_iva or not por else [])


def _una_por_tipo(filas, empieza, suyas, una_base=None, dos=False):
    """`una_base`: la columna de la base, si es una sola para todos los tipos. `dos`: si los títulos van en dos filas."""
    ancho = max(len(x) for x in filas)
    titulos = ["Base imponible", "Tipo de IVA", "Cuota IVA", "Cuota recargo"]
    cabecera, resto = [list(x) for x in filas[:empieza]], filas[empieza:]
    quitar = set(suyas.values())
    for fila in cabecera:  # los totales de la fila («Base», «Cuota IVA») ya están repartidos
        quitar |= {j for j, v in enumerate(fila) if _de_un_tipo(v) or _en_limpio(v) in OTROS_NOMBRES["base"] | OTROS_NOMBRES["tipo"] | OTROS_NOMBRES["cuota"] | OTROS_NOMBRES["recargo"]}

    def lineas_de(fila):
        if una_base is not None:
            base, exento, cuotas = _celda(fila, una_base), _celda(fila, suyas.get(("base", 0))), {t: _celda(fila, j) for (c, t), j in suyas.items() if c == "cuota"}
            if mal := [x for x in (base, exento, *cuotas.values()) if _importe(x) is None]:  # lo que no se entiende, que se diga
                return [[mal[0], None, None, None]]
            hay = _importe(base) or any(map(_importe, cuotas.values()))
            return [[*x, _celda(fila, suyas.get(("recargo", x[1])))] for x in _de_sus_cuotas(_importe(base), {t: _importe(x) for t, x in cuotas.items()}, _importe(exento))] if hay else []
        lineas = []
        for tipo in sorted({t for _, t in suyas}, reverse=True):
            base, cuota, recargo = (_celda(fila, suyas.get((c, tipo))) for c in ("base", "cuota", "recargo"))
            if _importe(base) or _importe(cuota) or _importe(base) is None:  # lo que no se entiende, que se diga
                lineas.append([base, tipo, cuota if cuota not in (None, "") else round((_importe(base) or 0) * tipo / 100, 2), recargo])
        return lineas

    todas = [lineas_de(x) for x in resto]
    # lo de la factura entera, solo en su primera línea. Lo retenido puede ir en tanto por ciento: si solo va así, en todas
    una_vez = {j for c, j in _columnas(cabecera[-1]).items() if c == "gasto"}
    retiene = {j: _es_un_tanto([(_celda(x, j), sum(_importe(l[0]) or 0 for l in xs), None) for x, xs in zip(resto, todas)], t, "tanto")
               for j, t in enumerate(_en_una(*cabecera[-2:]) if dos else cabecera[-1]) if _de_cual(t) == "tanto"}
    una_vez |= {j for j, tanto in retiene.items() if not tanto or not all(retiene.values())}
    for j, tanto in retiene.items():
        cabecera[-1][j] = "% Retención" if tanto else "Importe retención"

    def limpia(fila, sin=()):
        return [None if j in quitar or j in sin else _celda(fila, j) for j in range(ancho)]

    sale, detras = [limpia(x) + ([None] * 4 if x is not cabecera[-1] else titulos) for x in cabecera], []
    for fila, lineas in zip(resto, todas):
        sale.append(limpia(fila) + (lineas[0] if lineas else [None] * 4))
        if any(_fecha(v) for v in fila):  # sin su fecha no se entiende, y se dice una vez
            detras += [limpia(fila, una_vez) + x for x in lineas[1:]]
    return sale + detras


# Lo que dice de una hoja que es de gastos (o de facturas recibidas) o de ingresos: su nombre o los títulos de sus columnas
_ES_DE = {"gastos": (r"gasto|recibid|compra|soportad", {"conceptodegasto", "gastodeducible", "fecharecepcion", "nombreexpedidor", "cuotaivasoportado"}),
          "ingresos": (r"ingreso|expedid|emitid|venta|repercutid", {"conceptodeingreso", "ingresocomputable", "nombredestinatario", "cuotaivarepercutida"})}


def hojas(fichero, notas=None):
    """[(título, filas)] de un libro en Excel (también el de antes, .xls, o la página web que algunos programas llaman así) o en CSV, con una fila por tipo de
    IVA (`_por_tipos`); la exportación de Contasimple, que lleva cada factura en varias filas, como un libro (`contasimple`); y la hoja que lleva cada uno a mano, sin lo que no es una
    factura (`hoja_propia`). `fichero`: dónde está, lo que lleva dentro o lo que ya dio esta función. `notas`: donde se apunta lo que hay que decir (`hoja_propia.Notas`)."""
    from .contasimple import traducir
    from .hoja_propia import Notas, como_las_otras, limpiar, repartir

    if isinstance(fichero, list):
        return fichero
    notas, tal_cual = notas or Notas(), _hojas_tal_cual(fichero)
    suyas, de_antes = traducir(tal_cual), {id(filas) for _, filas in tal_cual}
    notas.de_programa |= any(id(filas) not in de_antes for _, filas in suyas)
    return [x for titulo, filas in como_las_otras([(titulo, limpiar(titulo, filas, notas)) for titulo, filas in suyas]) for x in repartir(titulo, _por_tipos(filas), notas)]


def _hojas_tal_cual(fichero):
    crudo = fichero if isinstance(fichero, bytes) else Path(fichero).read_bytes()
    try:
        if crudo[:2] == b"PK":
            return extracto.excel(crudo)
        if crudo[:4] == b"\xd0\xcf\x11\xe0":
            import xlrd

            with open(os.devnull, "w") as nada:
                w = xlrd.open_workbook(file_contents=crudo, logfile=nada)
            return [(h.name, [[xlrd.xldate_as_datetime(x.value, w.datemode) if x.ctype == 3 else x.value for x in h.row(i)] for i in range(h.nrows)]) for h in w.sheets()]
    except Exception:
        raise NoSeEntiende("no se puede abrir ese Excel: vuelve a sacarlo del otro programa") from None
    texto = extracto._texto(crudo)
    if "\0" in texto or crudo[:4] == b"%PDF":
        raise NoSeEntiende("no es un Excel ni un CSV")
    if re.match(r"\s*<", texto):
        t = extracto._Tablas()
        t.feed(texto)
        return [("", t.filas)]
    # el separador bueno es el que parte más las primeras líneas
    return [("", max((extracto.filas_csv(texto, s) for s in ";\t,|"), key=lambda filas: sum(len(x) for x in filas[:20])))]


def de_que_es(titulo, filas):
    """«gastos» (o facturas recibidas), «ingresos» o, si la hoja no lo dice, «»."""
    from .hoja_propia import MARCAS

    if dicho := next((que for que, marca in MARCAS.items() if str(titulo).endswith(marca)), ""):
        return dicho

    def es(que):
        patron, marcas = _ES_DE[que]
        return bool(re.search(patron, _nombre(titulo))) or any(_nombre(v) in marcas for fila in filas[:20] for v in fila)
    return "gastos" if es("gastos") and not es("ingresos") else "ingresos" if es("ingresos") and not es("gastos") else ""


def _hojas_de(fichero, de):
    """[(0 si la hoja es de lo que se busca, «gastos» o «ingresos»; 2 si es de lo otro; 1 si no lo dice, sus filas)], en ese orden."""
    return [(es, filas) for es, _, filas in _en_orden(hojas(fichero), de)]


def _en_orden(hojas_, de):
    """Lo de `_hojas_de`, con el título de cada una."""
    return sorted(((0 if (es := de_que_es(*h)) == de else 2 if es else 1, *h) for h in hojas_), key=lambda x: x[0])  # las que no lo dicen, en su orden


def _hojas_con(fichero, de, formas, notas=None, columnas=COLUMNAS, de_lo_otro=True):
    """[(título, filas, fila donde empiezan los datos, {campo: índice}, títulos de las columnas)] de las hojas que son de lo que se busca («gastos» o «ingresos») y tienen sus títulos; si
    ninguna, de las que no dicen de qué son; y si tampoco, la primera de lo otro (`de_lo_otro`): con una sola hoja, esa. Se leía solo la primera: de un Excel con una hoja para cada
    trimestre se traía uno, sin decirlo. `formas`: los campos que hacen falta, de más a menos.

    Si una hoja dice que es de lo que se busca y no se entiende (o está vacía), la de lo otro no la sustituye: las compras de «Gastos» entraban también como ventas, y las ventas sin
    número, como gastos. La que no dice de qué es, en un libro que tiene de las dos, tampoco."""
    en_orden, primero = _en_orden(hojas(fichero, notas), de), None
    dicen = {h[0] for h in en_orden}

    def con_titulos(cuales):
        nonlocal primero
        sale = []
        for titulo, filas in (h[1:] for h in en_orden if h[0] == cuales):
            for forma in formas:
                try:
                    sale.append((titulo, filas, *_encabezado(filas, forma, columnas)))
                    break
                except NoSeEntiende as e:
                    primero = primero or e
        return sale
    sale = con_titulos(0)
    if (sale or {0, 2} <= dicen) and notas:
        for titulo, *_ in con_titulos(1):
            notas.sin_leer.setdefault(titulo, "no dice si es de ventas o de compras")
    sale = sale or not {0, 2} <= dicen and con_titulos(1) or de_lo_otro and 0 not in dicen and con_titulos(2)[:1]
    if not sale:
        raise primero or NoSeEntiende("el libro no tiene ninguna hoja" if de_lo_otro else "no trae ninguna factura recibida con su número")
    for titulo, filas, empieza, col, titulos in sale if notas else ():
        # de una venta no hace falta de qué cuenta es, ni el concepto si dice a quién
        sobran = () if de == "gastos" else ("cuenta", "categoria", "gasto", *(["texto"] if "nombre" in col else []))
        notas.lee(titulo, filas, empieza, {c: j for c, j in col.items() if c not in sobran}, titulos)
    return sale


def _una_vez(leidas, clave, notas):
    """Las líneas de varias hojas ([(título, líneas)]), cada una una vez. Hay quien tiene el año entero en una y cada trimestre en la suya, o una con la suma de cada mes: contaban dos veces.
    De la venta que en dos hojas es de otro importe, vale la primera, y se dice."""
    def cual(x):
        return solo_codigo(x["numero"]) or x["numero"], x["fecha"], x["nombre"].upper(), x["tipo"]
    sale, estan, bases = [], Counter(), {}
    for titulo, lineas in sorted(leidas, key=lambda h: (not any(x.get("numero") for x in h[1]), -len(h[1]))):
        suyas, quedan = Counter(map(clave, lineas)), Counter(estan)
        por = "" if not sale or not lineas else "repite lo de las otras" if not suyas - estan else "es la suma de lo de las otras" if _es_un_resumen(lineas, sale) else ""
        estan |= suyas
        if por:
            notas.sin_leer[titulo] = por
            continue
        nuevas = []
        for x in lineas:
            if x.get("numero") and quedan[k := clave(x)]:
                quedan[k] -= 1
                notas.en_dos_hojas[titulo] = notas.en_dos_hojas.get(titulo, 0) + 1
            elif x.get("numero") and cual(x) in bases:
                notas.distintas.append(f"{x['nombre']} {x['numero']}".strip() + f": {eur(cantidad(bases[cual(x)]) or 0)} y {eur(cantidad(x['base']) or 0)}")
            else:
                nuevas.append(x)
        sale += nuevas
        bases |= {cual(x): x["base"] for x in nuevas if x.get("numero")}
    return sale


def _es_un_resumen(lineas, otras):
    """Si casi todas las líneas de una hoja de ventas son lo que suman las de las otras en su día, su mes, su trimestre o su año (o las de su tipo de IVA). El «número» de un resumen es
    cuántas facturas suma."""
    def periodos(x):
        for p in (x["fecha"], x["fecha"][:7], f"{x['fecha'][:4]} {(int(x['fecha'][5:7]) + 2) // 3}", x["fecha"][:4]):
            yield from (p, (p, x.get("tipo")))
    suman, cuantas = Counter(), Counter()
    for x in otras:
        for k in periodos(x):
            suman[k] += cantidad(x.get("base") or "0") or 0
            cuantas[k] += 1
    son = [max((cuantas[k] for k in periodos(x) if cuantas[k] and abs(suman[k] - (cantidad(x.get("base") or "0") or 0)) < .05 and x.get("numero") in (None, "", str(cuantas[k]))), default=0)
           for x in lineas]
    return sum(map(bool, son)) * 2 > len(son) and max(son) > 1


def _celda(fila, i):
    return fila[i] if i is not None and i < len(fila) else None


def con_retencion(filas):
    """Si una hoja dice lo que se retuvo (o que no se retuvo nada). El libro del IVA de Hacienda lleva la columna y va siempre vacía: solo va en el del IRPF."""
    for hacen_falta in (("numero", "base"), HACEN_FALTA):
        try:
            empieza, col = _cabecera(filas, hacen_falta)
        except NoSeEntiende:
            continue
        dicen = [col[c] for c in ("retencion", "tanto") if c in col]
        return bool(dicen) and any(_celda(fila, i) not in (None, "") for fila in filas[empieza:] for i in (*dicen, *(col.get(c) for c in ("ingreso", "concepto", "cuenta"))))
    return False


def actividades(fichero):
    """Las actividades que dice un libro en el formato de Hacienda: {(epígrafe, código y tipo como «A05»): en cuántas líneas}."""
    from .apuntes import ACTIVIDADES

    def codigo(v):
        return re.sub(r"\D", "", str(int(v) if isinstance(v, float) and v.is_integer() else v or ""))

    sale = Counter()
    for _, filas in hojas(fichero):
        for i, fila in enumerate(filas[:20]):
            j = next((j for j, v in enumerate(fila) if _nombre(v) == "grupooepigrafedeliae"), 0)
            if j < 2:
                continue
            for x in filas[i + 1:]:
                act = f"{str(_celda(x, j - 2) or '').strip().upper()}{codigo(_celda(x, j - 1)).zfill(2)}"
                epigrafe = codigo(_celda(x, j))
                if act in ACTIVIDADES and (epigrafe or act[0] == "B"):
                    sale[f"{epigrafe[:3]}.{epigrafe[3]}" if len(epigrafe) == 4 else epigrafe, act] += 1
            break
    return sale


def leer_cobros(fichero, de):
    """Los cobros («ingresos») o los pagos («gastos») de un libro del IVA de Hacienda en el criterio de caja, que van cada uno en su línea, sin base:
    ({(NIF o nombre, número, fecha de la factura): [(día, importe, medio)]}, las facturas que van así)."""
    from .importes import solo_codigo, solo_codigo_nif

    cobros, suyas = {}, set()
    for es, filas in _hojas_de(fichero, de):
        try:
            empieza, col = _cabecera(filas, ("numero", "base"))
        except NoSeEntiende:
            continue
        if es > 1 or "clave" not in col:
            continue
        donde = next((i for i, (t, s) in enumerate(zip(filas[max(0, empieza - 2)], filas[empieza - 1])) if _nombre(t).startswith(("cobro", "pago")) and _nombre(s) == "fecha"), None)
        for fila in filas[empieza:]:
            if str(_celda(fila, col["clave"]) or "").strip() != "07" or not (fecha := _fecha(_celda(fila, col.get("fecha")))):
                continue
            numero = _numero(fila, col)
            k = solo_codigo_nif(_celda(fila, col.get("nif"))) or str(_celda(fila, col.get("nombre")) or "").strip().upper(), solo_codigo(numero) or numero, fecha
            suyas.add(k)
            dia, n = _fecha(_celda(fila, donde)), _importe(_celda(fila, donde and donde + 1))
            if dia and n:
                cobros.setdefault(k, []).append((dia, n, str(_celda(fila, donde + 2) or "").strip().zfill(2)))
    return cobros, suyas


def cobro_escrito(cobros, entera, suya, limite=""):
    """Esos cobros (o pagos) de una factura, como se escriben en «Cobro» o en «Cobros y pagos». `entera`: su total en el libro, que no resta la retención;
    `suya`: lo que se cobra de esa línea o se paga de esa factura. `limite`: el día en que hay que declarar el IVA de lo que no se cobra, si lo hay."""
    from .caja import MEDIOS, NO_SE_COBRA

    medios = {v: k for k, v in reversed(MEDIOS.items()) if v != "04"}
    trozos, llevo, antes = [], 0.0, 0.0
    for dia, n, medio in sorted(cobros):
        if medio == NO_SE_COBRA or not entera:
            continue
        llevo = round(llevo + n, 2)
        hasta = round(suya * llevo / entera, 2)
        acaba = abs(llevo - entera) < .02
        trozos.append(f"{dia[8:]}/{dia[5:7]}/{dia[:4]}" + ("" if acaba else f": {_texto(abs(hasta - antes))}") + (f" {medios[medio]}" if medio in medios else ""))
        antes = hasta
        if acaba:
            return "; ".join(trozos)
    return "; ".join(trozos + ([f"{limite[8:]}/{limite[5:7]}/{limite[:4]}"] if limite else []))


def _escrito(v):
    """Lo que hay en una casilla, como texto: un número de factura que el Excel guarda como número (46006420.0) es «46006420»."""
    v = int(v) if isinstance(v, float) and v.is_integer() else v
    return str("" if v is None else v).strip().strip("'").strip()


def _numero(fila, col):
    """El número de la factura, con su serie si va en otra columna."""
    serie, numero = (_escrito(_celda(fila, col.get(c)) or "") for c in ("serie", "numero"))
    numero = numero if re.search(r"\w", numero) else ""  # un guion, donde no hay
    serie = "" if re.fullmatch(r"(?i)facturas? (normal(es)?|rectificativas?)", serie) else serie  # así llama Contasimple a sus series: no es parte del número
    return f"{serie}{'' if not numero or re.search(r'[^0-9A-Za-z]$', serie) or re.match(r'[^0-9A-Za-z]', numero) else '-'}{numero}" if serie else numero


def _fecha(v):
    """AAAA-MM-DD, o None si no es una fecha, no existe o es de un año que no puede ser (`comprobar.fecha_iso`). Puede llevar la hora detrás, el mes con letras («15-ene-26», «jueves, 15 de
    enero de 2026») y el año con dos cifras: «98» es 1998 (un bien de entonces), que el 2098 está por venir."""
    s = re.sub(r"[T ]+\d{1,2}:\d\d.*$", "", v.isoformat() if isinstance(v, date) else str(v or "").strip())
    if m := re.fullmatch(r"(\d{1,2}[/.-]\d{1,2}[/.-])(\d\d)", s):
        s = f"{m[1]}{20 if int(m[2]) <= date.today().year % 100 + 1 else 19}{m[2]}"
    return fecha_iso(s) or (extracto._fecha(re.sub(r"^[^\W\d]+,?\s+", "", s).replace(" del ", " de ")) if re.search(r"\d\D*[^\W\d]{3}", s) else "") or None


def _importe(v):
    if isinstance(v, (int, float)):  # ni «VERDADERO», ni el resultado de una fórmula que se ha ido al infinito
        return float(v) if not isinstance(v, bool) and abs(v) < DEMASIADO else None
    s = str(v or "").replace("%", "").strip()
    if re.fullmatch(r"-?\s*€?", s):  # «-   €»: el cero con el formato de contabilidad
        return 0.0
    return extracto._importe(re.sub(r"^\(([\d.,\s]+)€?\)(\s*€)?$", r"-\1", s).strip())  # y «(200,00)», 200 € en negativo


def _texto(v):
    return f"{v:.2f}".replace(".", ",")


def solo_el_total(valor, notas):
    """Si a una fila de la hoja de cada uno le falta la base y sí lleva el total: no entra, y se dice."""
    return not notas.de_programa and bool(_importe(valor("total")))


def leer_libro(fichero, notas=None):
    """{(año, trimestre): [filas como las escribe una persona]} y las filas que no se han entendido, con su número de fila. De todas las hojas que son de ingresos (`_hojas_con`). `notas`:
    donde se apunta lo que hay que decir (`hoja_propia.Notas`)."""
    from .hoja_propia import Notas, es_un_total, ficha

    notas, leidas, malas = notas or Notas(), [], []
    # el de lo vendido cada día no lleva números de factura: con la fecha, la base y el IVA basta
    for titulo, filas, empieza, col, titulos in _hojas_con(fichero, "ingresos", (HACEN_FALTA + ("numero",), (*HACEN_FALTA, "cuota"), (*HACEN_FALTA, "tipo")), notas):
        lineas, vistas = [], set()
        leidas.append((titulo, lineas))
        for n, fila in enumerate(filas[empieza:], empieza + 1):
            def valor(campo):
                return _celda(fila, col.get(campo))
            if not any(v not in (None, "") for v in fila):
                continue
            fecha, (base, tipo, cuota, retencion, recargo, calculada) = _fecha(valor("fecha")), _cuentas_de(valor)
            if not fecha or None in (base, tipo, cuota, retencion, recargo):
                if (fecha or base) and not es_un_total(fila, fecha):  # la línea de totales no cuenta
                    malas.append(n)
                    notas.malas[titulo, n] = ficha(titulo, n, fila, col, "ingresos")
                continue
            if not base and not cuota:
                if solo_el_total(valor, notas):
                    malas.append(n)
                    notas.malas[titulo, n] = ficha(titulo, n, fila, col, "ingresos", "le falta la base")
                continue
            if not tipo and cuota and base:  # el libro que no trae el tipo
                tipo = min(TIPOS | {10.5, 12}, key=lambda t: abs(t - cuota / base * 100))  # con la compensación que cobra un agricultor
            # lo que se factura en abril de lo hecho en marzo se declara en marzo
            if (hecha := _fecha(valor("operacion"))) and (hecha[:4], (int(hecha[5:7]) + 2) // 3) != (fecha[:4], (int(fecha[5:7]) + 2) // 3):
                fecha = hecha
            x = {c: "" for c in INGRESO} | {
                "fecha": fecha,
                "numero": _numero(fila, col),
                "hasta": _escrito(valor("hasta") or ""),
                "nif": _escrito(valor("nif") or ""),
                "nombre": _escrito(valor("nombre") or "") or _escrito(valor("texto") or ""),
                "base": _texto(base),
                "tipo": f"{tipo:g}",
                "cuota": "" if calculada else _texto(cuota),  # la que el libro no trae sale de la base y el tipo, como al pegar en «Ingresos»
                "retencion": _texto(abs(retencion)) if retencion else "",
            }
            # la causa «E1» (el art. 20) es lo que se entiende si no se dice nada
            motivo = next((c for k in ("ingreso", "calificacion", "exenta") if (c := str(valor(k) or "").strip().upper()) in SIN_IVA and c), "")
            motivo = motivo or next((c for k, c in (("exportacion", "E2"), ("ue", "E5"), ("isp", "S2")) if isinstance(valor(k), (int, float)) and valor(k)), "")
            if motivo and not tipo and not cuota:
                x["causa"] = motivo
            if not tipo and not cuota and str(valor("clave") or "").strip() == "17":  # la clave de régimen de la ventanilla única
                x["causa"] = "OSS"
            if cuota < 0 and (clase := str(valor("clase") or "").strip().upper()) in ("R2", "R3"):  # de lo que no se ha cobrado: baja el IVA y no la venta
                x["causa"] = clase
            if recargo:
                x["recargo"] = _texto(recargo)
            # la misma línea dos veces, sin nada que diga que son dos (un número de registro, otro concepto, otra cuenta): es una
            clave = (*x.values(), *(_escrito(valor(c) or "") for c in ("texto", "categoria", "ingreso", "cuenta")))
            if x["numero"] and not _escrito(valor("orden") or "") and clave in vistas:
                notas.repetidas.append(f"{x['nombre']} {x['numero']}".strip())
                continue
            vistas.add(clave)
            lineas.append(x)
    por = {}
    for x in _una_vez(leidas, lambda x: (x["fecha"], solo_codigo(x["numero"]) or x["numero"], x["nombre"].upper(), x["base"], x["tipo"], cuota_de(x)), notas):
        por.setdefault((int(x["fecha"][:4]), (int(x["fecha"][5:7]) + 2) // 3), []).append(x)
    for v in por.values():
        v.sort(key=lambda x: (x["fecha"], x["numero"]))
    return por, malas


def cuota_de(x):
    """La cuota de una línea de ingresos: la escrita o, si va en blanco, la que sale de su base y su tipo (`apuntes.leer`)."""
    if x["cuota"]:
        return cantidad(x["cuota"]) or 0
    return centimos((cantidad(x["base"]) or 0) * (cantidad(x["tipo"], 4) or 0) / 100)


def _tipo_de_gasto(concepto, cuenta, nombre, importe=0):
    concepto = EN_OTRO.get(concepto, concepto)
    suya = re.search(r"(?i)aut[oó]nom|\breta\b", nombre)
    if concepto in GASTOS and concepto != "INV" and not (concepto == "G05" and suya):  # la cuota del propio autónomo, que alguno pone con la de los empleados
        return concepto
    if concepto == "GY4":  # suministros, sin decir cuál
        return _suministro(nombre)
    c = "642" if concepto == "G05" else re.sub(r"\D", "", str(cuenta or ""))[:3]
    if c == "642" and re.search(r"(?i)mutua", nombre):
        return "G46"
    if c == "642" and suya:  # Tugesto lleva la cuota de autónomo en la 642
        return ("G48" if importe < 0 else "G47") if re.search(r"(?i)regulariz", nombre) else "G45"
    return CUENTAS.get(c)


def _suministro(nombre):
    return next((g for patron, g in SUMINISTROS if re.search(patron, nombre, re.I)), "G18")


def leer_gastos(fichero, notas=None):
    """Como `leer_libro`, con las líneas sin número de factura de un libro de gastos, como «gastos sin factura». También las que no se
    sabe de qué tipo son (con el número de fila) y las de amortización, que no se meten."""
    from .hoja_propia import SIN_NUMERO, Notas, es_un_total, ficha

    notas, leidas, malas, sin_tipo, amortizacion = notas or Notas(), [], [], [], 0
    try:
        suyas = _hojas_con(fichero, "gastos", (("numero", "base", "contabilizado"), ("numero", "base", "fecha")), notas)
    except NoSeEntiende as e:  # en la hoja de cada uno, los gastos muchas veces no llevan el número de la factura: de ahí salen los que no la tienen, y de los demás se dice
        try:
            suyas = _hojas_con(fichero, "gastos", ((*HACEN_FALTA, "nombre"), (*HACEN_FALTA, "texto")), notas, de_lo_otro=False)
        except NoSeEntiende:
            raise e from None
    for titulo, filas, empieza, col, titulos in suyas:
        lineas = []
        leidas.append((titulo, lineas))
        for n, fila in enumerate(filas[empieza:], empieza + 1):
            def valor(campo):
                return _celda(fila, col.get(campo))
            sin_factura = str(valor("clase") or "").strip().upper() == "SF"  # en el libro de Hacienda, aunque lleve la referencia de la nómina
            if not any(v not in (None, "") for v in fila):
                continue
            if str(valor("numero") or "").strip(" -'") and not sin_factura:
                notas.con_numero += 1
                continue
            fecha = _fecha(valor("contabilizado")) or _fecha(valor("fecha"))
            _, _, cuota, retencion, _, _ = _cuentas_de(valor)
            importe = _importe(valor("gasto") if valor("gasto") not in (None, "", "-") else valor("base"))
            nombre, texto = _escrito(valor("nombre") or ""), " ".join(_escrito(valor(c) or "") for c in ("texto", "categoria")).strip()
            if not fecha or importe is None or retencion is None:
                if (fecha or importe) and not es_un_total(fila, fecha):
                    malas.append(n)
                    notas.malas[titulo, n] = ficha(titulo, n, fila, col, "gastos")
                continue
            if not importe:
                if solo_el_total(valor, notas):
                    malas.append(n)
                    notas.malas[titulo, n] = ficha(titulo, n, fila, col, "gastos", "le falta la base")
                continue
            # lo que calcula el programa: la amortización y, en el libro de Hacienda, lo que ajusta la prorrata al acabar el año (con esos nombres)
            if (re.sub(r"\D", "", str(valor("cuenta") or ""))[:3] == "681" or str(valor("concepto") or "").strip() in AMORTIZACION
                    or re.match(r"(?i)\s*(ajuste prorrata|regularizaci[oó]n de bienes)", nombre)):
                amortizacion += 1
                continue
            concepto, por_que = _tipo_de_gasto(str(valor("concepto") or "").strip(), valor("cuenta"), nombre, importe), ""
            if not concepto and not _escrito(valor("cuenta") or ""):  # sin cuenta ni código: por lo que pone
                concepto, por_que = _por_su_texto(f"{nombre} {texto} {_escrito(valor('concepto') or '')}", importe)
                if cuota:  # una compra a la que le falta el número: como gasto sin factura, su IVA se perdía sin decirlo
                    concepto, por_que = "", SIN_NUMERO
            if not concepto:
                sin_tipo.append(n)
                notas.sin_tipo[titulo, n] = ficha(titulo, n, fila, col, "compras" if por_que == SIN_NUMERO else "gastos", por_que)
                continue
            nif = _escrito(valor("nif") or "")  # de quien cobra una nómina: Tugesto no lo trae y hace falta para el 111 y el 190
            lineas.append({c: "" for c in OTRO} | {"fecha": fecha, "concepto": concepto, "nombre": (nombre or texto)[:120], "importe": _texto(importe), "nif": nif,
                                                   "retencion": _texto(abs(retencion)) if retencion else ""})
    por = {}
    for x in _una_vez(leidas, lambda x: (x["fecha"], x["concepto"], x["nombre"].upper(), x["importe"]), notas):
        por.setdefault((int(x["fecha"][:4]), (int(x["fecha"][5:7]) - 1) // 3 + 1), []).append(x)
    for v in por.values():
        v.sort(key=lambda x: (x["fecha"], x["nombre"]))
    return por, malas, sin_tipo, amortizacion


# Cuenta del plan contable de una compra con factura → tipo de gasto (las de gastos sin factura, en `CUENTAS`). La 628 (suministros) se
# reparte por el nombre de quien factura; la 609 (rappels) no es un gasto.
COMPRAS = CUENTAS | {"600": "G01", "601": "G01", "602": "G03", "606": "G01", "607": "G22", "627": "G22"}
SUMINISTROS = ((r"telef|movistar|vodafone|orange|digi|telecom|fibra", "G17"), (r"aigua|agua|aguas", "G15"), (r"\bgas\b|naturgy|repsol|butano", "G16"),
               (r"energ|electric|endesa|iberdrola|holaluz|luz", "G14"))


def _de_compra(concepto, cuenta, nombre):
    concepto = EN_OTRO.get(concepto, concepto)
    if concepto in GASTOS:
        return concepto
    c = re.sub(r"\D", "", str(cuenta or ""))[:3]
    if c in ("626", "628", "629") and re.search(r"payment|\btpv\b|dat[aá]fono", nombre, re.I):
        return "G24"  # las comisiones del datáfono, aunque se apunten en otra cuenta
    if c == "628" or concepto == "GY4":
        return _suministro(nombre)
    return COMPRAS.get(c)


# Los gastos corrientes que se nombran y no están entre los que ya reconoce el banco (`banco.PARECE`) ni entre los suministros, y lo que el banco reconoce y no es un gasto
_CORRIENTES = ((r"\b(AUTONOMOS?|RETA)\b", "G45"), (r"\bALQUILER(ES)?\b|\bARRENDAMIENTOS?\b", "G12"), (r"\bINTERESES\b", "G23"), (r"\bTPV\b|\bDATAFONO\b", "G24"))
_NO_SON_GASTO = {"impuestos": "es un pago de impuestos, que no es un gasto", "multa": "es una multa o una sanción, que no se deduce", "traspaso": "es un traspaso, que no es un gasto", "prestamo": "de la cuota de un préstamo solo son gasto los intereses"}


def _por_su_texto(texto, importe=0):
    """(qué gasto corriente es, por lo que pone, el que no lleva ni cuenta ni código, o «»; por qué no se trae el que no es un gasto). Con las reglas de un cargo del banco
    (`banco.parece`) y las de los suministros."""
    from .banco import es_impuesto, palabras, parece

    junto = " ".join(palabras(texto))
    if modelo := es_impuesto(texto):
        return "", f"es el pago del {modelo}, que no es un gasto"
    que = next((g for patron, g in _CORRIENTES if re.search(patron, junto)), "") or {"nomina": "G04", "seguros": "G05"}.get(parece(texto), parece(texto))
    if que == "G45" and "REGULARIZ" in junto:
        que = "G48" if importe < 0 else "G47"
    if que:
        return (que, "") if que in GASTOS else ("", _NO_SON_GASTO.get(que, ""))
    # de una palabra de cuatro letras o menos («luz», «gas», «digi»), entera: «digital» no es del teléfono
    return next((g for palabra in junto.split() for patron, g in SUMINISTROS if (m := re.match(f"(?:{patron})", palabra, re.I)) and (m.end() > 4 or m.end() == len(palabra))), ""), ""


# Quién cobra, por su nombre: lo que no está entre los suministros ni entre lo que ya reconoce el banco
_POR_QUIEN = ((r"\b(ASESOR|GESTOR|ABOGAD|NOTAR|PROCURADOR|ARQUITECT|BUFETE)", "G19"), (r"\bCOMUNIDAD (DE )?PROPIETARIOS\b", "G44"), (r"\bRENTING\b", "G12"),
              (r"\bASEGURADOR|\b(MAPFRE|AXA|ALLIANZ|GENERALI|REALE|ZURICH|PELAYO|HELVETIA|OCASO|SANTALUCIA)\b|\bCATALANA OCCIDENTE\b", "G20"))


def tipo_que_parece(datos):
    """Qué tipo de gasto parece una factura, para proponerlo mientras nadie lo diga (en «Tipo de gasto» se elegía entre treinta y tantos por cada proveedor), o «». Por lo que se le
    retiene: el 19 % es de un alquiler (art. 100 del Reglamento del IRPF), y el 15 o el 7 %, de un profesional (art. 95); si no, por el nombre de quien cobra."""
    from .banco import palabras

    base, retenido = sum(x.get("base") or 0 for x in datos.get("iva") or ()), abs(datos.get("retencion") or 0)
    if base > 0 and retenido:
        return next((g for tanto, g in ((19, "G12"), (15, "G19"), (7, "G19")) if abs(100 * retenido / base - tanto) < .3), "")
    nombre = " ".join(palabras(datos.get("emisor") or ""))
    que = next((g for patron, g in _POR_QUIEN if re.search(patron, nombre)), "") or _por_su_texto(nombre)[0]
    return que if que not in ("G04", "G05", "G45", "G47", "G48", "G26") else ""  # un sueldo, una cotización o un impuesto no llegan con factura


def leer_tipos(fichero):
    """{NIF: (nombre, tipo de gasto)} de las compras con factura de un libro de gastos (Tugesto o Hacienda): el tipo con más importe
    de cada proveedor, por su cuenta contable o su «Concepto de gasto»."""
    from .importes import solo_codigo_nif

    con = [(filas[empieza:], col) for _, filas, empieza, col, _ in _hojas_con(fichero, "gastos", (("numero", "base"),)) if "nif" in col and ("cuenta" in col or "concepto" in col)]
    if not con:
        raise NoSeEntiende("no encuentro las columnas del NIF y de la cuenta contable (o el concepto de gasto)")
    valor = lambda fila, campo: (fila[col[campo]] if campo in col and col[campo] < len(fila) else None)
    suma, nombres = {}, {}
    for fila, col in ((fila, col) for filas, col in con for fila in filas):
        nif = solo_codigo_nif(str(valor(fila, "nif") or ""))
        base = _importe(valor(fila, "base"))
        if not nif or nif == "NONE" or not str(valor(fila, "numero") or "").strip() or not base:
            continue
        nombre = str(valor(fila, "nombre") or "").strip()
        if tipo := _de_compra(str(valor(fila, "concepto") or "").strip(), valor(fila, "cuenta"), nombre):
            suma.setdefault(nif, {}).setdefault(tipo, 0)
            suma[nif][tipo] += abs(base)
            nombres.setdefault(nif, nombre)
    return {nif: (nombres[nif], max(t, key=t.get)) for nif, t in suma.items()}


def poner_tipos(b, año, fichero):
    """Pone el tipo de gasto de cada proveedor de la carpeta que aún no lo tiene, como lo llevaba el libro. Lo ya escrito no se toca.
    Devuelve (puestos [(nif, nombre, tipo)], los del libro que no tienen facturas en la carpeta). Con las compras de ese libro ya traídas,
    `del_libro.poner_tratos` hace esto y más."""
    from .cuentas import guardar
    from .importes import solo_codigo_nif

    tipos, hoja = leer_tipos(fichero), b.hoja(año)
    tratos, puestos = dict(hoja["tratos"]), []
    de_la_carpeta = {solo_codigo_nif(f["datos"].get("nif_emisor") or "") for f in b.todas() if (f["datos"].get("fecha") or "")[:4] == str(año)}
    for nif, (nombre, tipo) in sorted(tipos.items(), key=lambda x: x[1][0].lower()):
        if nif not in de_la_carpeta or (tratos.get(nif) or {}).get("concepto"):
            continue
        tratos[nif] = {"iva": "", "gasto": "", "base": ""} | (tratos.get(nif) or {}) | {"concepto": tipo}
        puestos.append((nif, nombre, tipo))
    if puestos:
        for t in (1, 2, 3, 4):  # guardar escribe lo de un trimestre: se guarda el primero sin presentar, con lo que ya tenía
            if t not in b.cierres.get(año, {}):
                break
        guardar(b, año, t, hoja["version"], {"ingresos": hoja["ingresos"].get(str(t), []), "otros": hoja["otros"].get(str(t), []),
                                             "tratos": tratos, "datos": hoja["datos"], "modulos": hoja.get("modulos") or {}})
    return puestos, sorted(set(tipos) - de_la_carpeta)


def unir(unas, otras, distintas=None):
    """Los ingresos (o los gastos sin factura) de dos libros, {(año, t): filas}, cada factura una vez. El del IVA no lleva la retención ni lo que no es una
    venta (una subvención), y el del IRPF no dice por qué algo no lleva IVA: de la que está en los dos, lo que uno no dice lo pone el otro. `distintas`: ahí se apunta la que en cada uno es
    de otro importe, que es la del primero."""
    def de(filas):
        sale = {}
        for x in filas:
            sale.setdefault((x["fecha"], solo_codigo(x.get("numero")) or x["nombre"].upper(), x.get("concepto", "")), []).append(dict(x))
        return sale

    sale = {}
    for k in {**unas, **otras}:
        facturas = de(unas.get(k, []))
        for clave, filas in de(otras.get(k, [])).items():
            suyas = facturas.setdefault(clave, filas)
            if suyas is filas:
                continue
            iguales = [x.get("base") for x in suyas] == [x.get("base") for x in filas]
            a, z = (round(sum(cantidad(x.get("base") or "0") or 0 for x in xs), 2) for xs in (suyas, filas))
            if distintas is not None and abs(a - z) > .02:
                distintas.append(f"{suyas[0]['nombre']} {suyas[0].get('numero') or ''}".strip() + f": {eur(a)} y {eur(z)}")
            if not any(x["retencion"] for x in suyas) and any(x["retencion"] for x in filas):
                if iguales:
                    for x, y in zip(suyas, filas):
                        x["retencion"] = y["retencion"]
                else:  # uno la lleva en una línea por tipo de IVA y el otro entera
                    suyas[0]["retencion"] = _texto(round(sum(_importe(y["retencion"]) or 0 for y in filas), 2))
            for i, x in enumerate(suyas):
                y = filas[i] if iguales else filas[0]
                x.update({c: v for c, v in y.items() if c in ("nif", "nombre", "hasta", "recargo") and v and not x.get(c) and (c != "recargo" or iguales)})
                if iguales and y.get("causa") and not x.get("causa"):
                    x["causa"] = y["causa"]
        sale[k] = sorted((x for filas in facturas.values() for x in filas), key=lambda x: (x["fecha"], x.get("numero") or x["nombre"]))
    return sale


def importar(b, fichero, sustituir=False, lista="ingresos", notas=None, distintas=None):
    """Lo del libro, escrito en cada trimestre (`escribir`). Devuelve {(año, t): número de líneas} lo hecho, lo que no y las filas que no se entienden."""
    suyas = hojas(fichero, notas)
    por, malas = leer_libro(suyas, notas) if lista == "ingresos" else leer_gastos(suyas, notas)[:2]
    return (*escribir(b, por, lista, sustituir, distintas, any(con_retencion(f) for _, f in suyas)), malas)


def por_que_no(b, año, t):
    """Por qué no se puede escribir en ese trimestre lo de un libro, o «»."""
    from .cuentas import AÑOS

    if año not in AÑOS:
        return f"el año {año} no se puede llevar con este programa"
    return "ya está presentado" if (cierre := b.cierres.get(año, {}).get(t)) and not cierre.get("externo") else ""


def _emitidas(b, año):
    """Las ventas de ese año que se han emitido con este programa, como si se hubieran escrito a mano."""
    from .emitir import Emision

    return [x | {"tipo": f"{x['tipo']:g}"} | {c: _texto(x[c]) for c in ("base", "cuota", "retencion")} for x in Emision(b).ingresos(año)]


def _las_mismas(estas, otras):
    """La función que da, de una venta de `estas`, sus líneas entre las de `otras` (las escritas y las de un libro): las de su número y su día. Con otro día también, si ese número no se
    repite ni es de otro cliente: el de la caja de cada día no dice de qué venta es, y hay quien vuelve al 1 cada mes. Sin número, ninguna."""
    def cual(x):
        return x["fecha"][:4], solo_codigo(x["numero"]) or x["numero"]

    def de_otro(x, y):
        return next((x_ != y_ for x_, y_ in ((solo_codigo(x["nif"]), solo_codigo(y["nif"])), (_nombre(x["nombre"]), _nombre(y["nombre"]))) if x_ and y_), False)
    por, dias = {}, {}
    for x in otras:
        por.setdefault(cual(x), []).append(x)
    for x in estas:
        dias.setdefault(cual(x), set()).add(x["fecha"])

    def suyas(x):
        aqui = por.get(cual(x), []) if x["numero"] else []
        if mismas := [y for y in aqui if y["fecha"] == x["fecha"]]:
            return mismas
        return aqui if len({y["fecha"] for y in aqui}) == 1 == len(dias[cual(x)]) and not de_otro(x, aqui[0]) else []
    return suyas


def lo_que_falta(b, por, lista="ingresos", sustituir=False, retiene=True):
    """De lo que un libro trae para cada trimestre, {(año, t): (las filas que no están ya escritas, lo que está y dice otra cosa: [«Talleres SL F-4: aquí 900,00 € y en el libro 9.000,00 €»])}.
    Una venta se conoce por su número (`_las_mismas`); sin él, por su día y su importe. Un gasto sin factura no tiene número: solo se añade si lo que hay escrito sale todo en el libro, que es
    que vino de él; si no, None: no se sabe. Con `sustituir`, todas menos las que se han emitido con este programa, que ya entran solas. `retiene`: si el libro dice lo retenido."""
    por = {k: filas for k, filas in por.items() if not por_que_no(b, *k)}
    escritas, sale = {k: () if sustituir else b.hoja(k[0])[lista].get(str(k[1])) or () for k in por}, {}
    if lista == "otros":
        def clave(x):
            return x["fecha"], x["concepto"], cantidad(x["importe"])
        for k, filas in por.items():
            quedan, nuevas = Counter(map(clave, escritas[k])), []
            sobra = quedan - Counter(map(clave, filas))
            for x in filas:
                if quedan[clave(x)] > 0:
                    quedan[clave(x)] -= 1
                else:
                    nuevas.append(x)
            sale[k] = None if sobra else nuevas, []
        return sale

    def dicha(x, aqui, libro):
        dice = _dice_otra_cosa(aqui, libro, retiene)
        return [(f"{x['nombre']} {x['numero']}".strip() if x["numero"] else f"{x['nombre'] or 'lo vendido'} del {fecha_escrita(x['fecha'])}") + f": {dice}"] if dice else []
    # al cambiarlas, las escritas en un trimestre que el libro no trae se quedan: la que está en él con otra fecha no entra dos veces
    hay = [x for año in {año for año, _ in por} for x in (*_emitidas(b, año), *(y for q, ys in b.hoja(año)[lista].items() if not sustituir or (año, int(q)) not in por for y in ys))]
    aqui = _las_mismas([x for filas in por.values() for x in filas], hay)
    for k, filas in por.items():
        facturas, sueltas, quedan, nuevas, distintas, del_dia = {}, [], [], [], [], {}
        for x in escritas[k]:
            del_dia.setdefault(x["fecha"], []).append(x)
        for x in filas:
            facturas.setdefault((solo_codigo(x["numero"]) or x["numero"], x["fecha"]) if x["numero"] else id(x), []).append(x)
        for suyas in facturas.values():
            if mismas := aqui(suyas[0]):
                distintas += dicha(suyas[0], mismas, suyas)
            else:
                sueltas += suyas
        for x in sueltas:  # la que aquí o en el libro va sin su número es la de su día con la misma base
            del_suyo = del_dia.get(x["fecha"], [])
            if y := next((y for y in del_suyo if not (x["numero"] and y["numero"]) and all(cantidad(y[c] or "0") == cantidad(x[c] or "0") for c in ("tipo", "base"))), None):
                del_suyo.remove(y)
            else:
                quedan.append(x)
        for x in quedan:
            otra = next((y for y in del_dia.get(x["fecha"], ()) if not y["numero"]), None) if not x["numero"] else None
            if otra:
                del_dia[x["fecha"]].remove(otra)
                distintas += dicha(x, [otra], [x])
            else:
                nuevas.append(x)
        sale[k] = nuevas, distintas
    return sale


def _dice_otra_cosa(aqui, libro, retiene=True):
    """En qué no dicen lo mismo de una venta lo que hay escrito y un libro (cada uno, las líneas de sus tipos de IVA): «aquí 900,00 € y en el libro 9.000,00 €», o «». El libro del IVA de
    Hacienda no dice lo retenido (`retiene`): eso no es decir otra cosa."""
    def suma(xs, c):
        return round(sum(cuota_de(x) if c == "cuota" else cantidad(x.get(c) or "0") or 0 for x in xs), 2)
    for c, de in (("base", ""), ("cuota", " de IVA"), ("retencion", " de retención"))[:3 if retiene else 2]:
        if abs((a := suma(aqui, c)) - (z := suma(libro, c))) > .02:
            return f"aquí {eur(a)}{de} y en el libro {eur(z)}"
    a, z = min(x["fecha"] for x in aqui), min(x["fecha"] for x in libro)
    return f"aquí del {fecha_escrita(a)} y en el libro del {fecha_escrita(z)}" if a != z else ""


def _se_queda(x, retiene):
    """Si una línea de ingresos no se quita al poner en su lugar las de un libro: lo que no es una venta (una subvención) no puede estar en el del IVA, que es el que no dice lo retenido."""
    return not retiene and x.get("causa") in NO_ES_VENTA


def las_que_se_quitan(b, por, lista="ingresos", retiene=True):
    """{(año, t): [«Talleres SL F-9, 100,00 €»]} de lo escrito en los trimestres de un libro que no está en él: al poner lo del libro en su lugar (`escribir`, `sustituir`), se quita."""
    escritas = {k: b.hoja(k[0])[lista].get(str(k[1])) or [] for k in sorted(por) if not por_que_no(b, *k)}
    del_libro, sale = [x for xs in por.values() for x in xs], {}
    importe = "importe" if lista == "otros" else "base"
    en_el_libro = (lambda x: ()) if lista == "otros" else _las_mismas([x for xs in escritas.values() for x in xs], del_libro)
    hay = {(x["fecha"], x.get("concepto"), cantidad(x[importe])) for x in del_libro if lista == "otros"}, {(x["fecha"], cantidad(x[importe])) for x in del_libro}
    for k, xs in escritas.items():
        quitan = {}  # una factura de varios tipos de IVA, una vez
        for n, x in enumerate(xs):
            suya = (x["fecha"], x["concepto"], cantidad(x[importe])) in hay[0] if lista == "otros" else en_el_libro(x) or not x["numero"] and (x["fecha"], cantidad(x[importe])) in hay[1]
            if not suya and not _se_queda(x, retiene):
                de = x["nombre"] or (GASTOS.get(x["concepto"], "un gasto") if lista == "otros" else "lo vendido")
                quitan.setdefault((f"{de} {x['numero']}", x["fecha"]) if x.get("numero") else (f"{de} del {fecha_escrita(x['fecha'])}", n), []).append(cantidad(x[importe]) or 0)
        if quitan:
            sale[k] = [f"{dicho}, {eur(round(sum(ns), 2))}" for (dicho, _), ns in quitan.items()]
    return sale


def _con_lo_escrito(filas, escritas, retiene):
    """Las ventas de un libro que van en lugar de las escritas, con lo que de cada una no dice él y sí se había escrito: por qué no lleva IVA, cuándo se cobró, de quién es…"""
    aqui, en_el_libro, sale = _las_mismas(filas, escritas), _las_mismas(escritas, filas), []
    callan = ("nif", "nombre", "hasta", "causa", "cobro", *(() if retiene else ("retencion",)))
    for x in filas:
        suyas = aqui(x) or [y for y in escritas if not x["numero"] and y["fecha"] == x["fecha"] and cantidad(y["base"]) == cantidad(x["base"])]
        y = next((y for y in suyas if cantidad(y["tipo"] or "0") == cantidad(x["tipo"] or "0")), {})
        sale.append(x | {c: y[c] for c in callan if y.get(c) and not x.get(c)})
    return sorted(sale + [x for x in escritas if _se_queda(x, retiene) and not en_el_libro(x)], key=lambda x: (x["fecha"], x["numero"]))


def escribir(b, por, lista="ingresos", sustituir=False, distintas=None, retiene=True):
    """Escribe los ingresos (o los gastos sin factura) en cada trimestre. En el que ya tenga algo escrito se añade lo que falta (`lo_que_falta`) sin tocar lo demás, salvo con `sustituir`,
    que pone lo del libro en su lugar. No toca uno que se haya presentado aquí. El que se presentó con otro programa sí: su libro es justo lo que falta de él. `distintas`: ahí se
    apunta lo que ya estaba y en el libro dice otra cosa. `retiene`: si el libro dice lo retenido."""
    from .cuentas import guardar

    otra = "otros" if lista == "ingresos" else "ingresos"
    hechos, saltados, faltan = {}, {}, lo_que_falta(b, por, lista, sustituir, retiene)  # de todos antes de escribir ninguno: dos ventas del libro con el mismo número son dos
    for (año, t), filas in sorted(por.items()):
        if por_que := por_que_no(b, año, t):
            saltados[año, t] = por_que
            continue
        hoja = b.hoja(año)
        escritas = hoja[lista].get(str(t)) or []
        filas, otras = faltan[año, t]
        cuantas = len(filas or ())
        if distintas is not None:
            distintas += otras
        if not filas and (escritas or lista == "ingresos") and not (sustituir and escritas):
            saltados[año, t] = f"ya tiene {len(escritas)} {'ingresos' if lista == 'ingresos' else 'gastos sin factura'} escritos" if escritas else "se han emitido con este programa"
            continue
        if sustituir and lista == "ingresos":
            filas = _con_lo_escrito(filas, escritas, retiene)
        elif not sustituir and escritas:
            filas = sorted([*escritas, *filas], key=lambda x: (x["fecha"], x.get("numero", x["nombre"])))
        guardar(
            b,
            año,
            t,
            hoja["version"],
            {
                lista: filas,
                otra: hoja[otra].get(str(t), []),
                "tratos": hoja["tratos"],
                "datos": hoja["datos"],
                "modulos": hoja.get("modulos") or {},  # sin esto, guardar dejaría los datos de módulos en blanco
            },
        )
        hechos[año, t] = cuantas
    return hechos, saltados
