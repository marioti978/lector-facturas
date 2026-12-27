"""Lo que llega cada mes sin IVA con que comprobar la lectura: recibos que no son facturas (la comunidad, el seguro) y facturas
exentas (la comisión del datáfono).

La primera vez lo ve una persona. Después pasa solo el que es igual que otro aprobado: mismo importe, mismo texto y mismo emisor."""
import re

from .banco import nombrado, palabras
from .comprobar import fecha_impresa
from .fichas import forma
from .importes import importes, solo_codigo, solo_codigo_nif

MESES = {*"""ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE GENER FEBRER MARC ABRIL MAIG JUNY JULIOL AGOST SETEMBRE
OCTUBRE NOVEMBRE DESEMBRE""".split()}
PARECIDO = .85
AVISO = "parece un recibo, no una factura: pon de quién es"
_EXENTA = re.compile(r"\b(EXEN[TC]|EXEMP[TC]|NO SUJET|NO SUBJECT)", re.I)
_TIPO = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_ACREEDOR = re.compile(r"\b[A-Z]{2}\d\d[0-9A-Z]{3}([A-Z]\d{7}[0-9A-J]|\d{8}[A-Z])\b")  # quien cobra un recibo domiciliado
_MES = re.compile(r"[-/ ]?(20\d\d)[-/]?(0[1-9]|1[0-2])$")


# si habla de IVA o de factura, es una factura mal leída; de un préstamo o una nómina no es gasto lo que se cobra
_OTRA_COSA = re.compile(r"\b(I\.?V\.?A|IGIC|FACTURA|INVOICE|VAT)\b|\b(PR[EÉ]ST(AM|EC)|AMORTI|N[OÓ]MINA)", re.I)


def es_recibo(d, texto):
    return bool(texto and d["total"] and d["fecha"] and not d["iva"]) and not _OTRA_COSA.search(texto)


def proponer(d, texto):
    """Lo que falta, rellenado como recibo sin IVA para que la persona solo tenga que confirmarlo. El NIF que se lee en un
    recibo domiciliado suele ser el del banco: vale más el de quien lo cobra."""
    acreedor = set(_ACREEDOR.findall(texto))
    return {**d, "nif_emisor": acreedor.pop() if len(acreedor) == 1 else d["nif_emisor"], "numero_factura": _numero(d["numero_factura"], _mes(d["fecha"])), "iva": [{"tipo": 0, "base": d["total"], "cuota": 0}]}


def como_otro(d, texto, aprobados):
    """Los datos de un recibo igual que otro aprobado, o None. `aprobados`: [(lectura, texto, lo que aprobó la persona)]. Lo único que cambia
    de uno a otro es la fecha: tiene que estar escrita en él."""
    if not fecha_impresa(d["fecha"], texto):
        return None
    for leido, suyo, bueno in aprobados:
        if leido["total"] != d["total"] or not _mismo(texto, suyo, bueno):
            continue
        # puede haberse aprobado solo una parte, como un seguro dentro de un recibo de varios: tiene que seguir saliendo
        if not {abs(l["base"]) for l in bueno["iva"]} | {abs(bueno["total"])} <= {abs(v) for v in importes(texto)}:
            continue
        m = _MES.search(bueno["numero_factura"])  # «COMUNIDAD-202605» en un recibo de abril: el siguiente, también un mes después
        salto = int(m[1]) * 12 + int(m[2]) - 1 - _mes(leido["fecha"]) if m else 0
        if abs(salto) > 12:
            salto = 0  # esas cifras no eran un mes
        return {**bueno, "fecha": d["fecha"], "numero_factura": _numero(bueno["numero_factura"], _mes(d["fecha"]) + salto)}
    return None


def exenta_como_otra(d, texto, aprobadas):
    """El número de una factura exenta igual que otra aprobada, o None. `aprobadas`: [(texto, lo que aprobó la persona)]."""
    if not _EXENTA.search(texto):
        return None
    for suyo, buena in aprobadas:
        if buena["total"] != d["total"] or solo_codigo_nif(buena["nif_emisor"]) != solo_codigo_nif(d["nif_emisor"]):
            continue
        # el mismo total podría llevar ahora IVA dentro: entonces sale un porcentaje que antes no estaba
        if set(_TIPO.findall(texto)) != set(_TIPO.findall(suyo)) or not _mismo(texto, suyo, buena):
            continue
        # la serie y el número van a veces en casillas separadas, y la lectura trae solo el número
        leido, como = solo_codigo(d["numero_factura"]), forma(buena["numero_factura"])
        enteros = {p.strip(".,;:()") for p in texto.split()} | {d["numero_factura"]}
        iguales = {p for p in enteros if leido and forma(p) == como and solo_codigo(p).endswith(leido)}
        if len(iguales) == 1:
            return iguales.pop()
    return None


def _mes(fecha):
    return int(fecha[:4]) * 12 + int(fecha[5:7]) - 1


def _numero(antes, mes):
    """Un recibo no trae número o trae el del contrato, que es siempre el mismo: lo distingue el mes."""
    return f"{_MES.sub('', antes.strip()) or 'RECIBO'}-{mes // 12}{mes % 12 + 1:02}"


def _palabras(texto):
    return {p for p in palabras(texto) if len(p) > 2 and not re.search(r"\d", p)} - MESES


def _mismo(uno, otro, bueno):
    a, b = _palabras(uno), _palabras(otro)
    if not a or len(a & b) / len(a | b) < PARECIDO:
        return False
    acreedor = set(_ACREEDOR.findall(uno))
    if acreedor or _ACREEDOR.search(otro):  # dos recibos del mismo banco solo se distinguen en esto
        return acreedor == set(_ACREEDOR.findall(otro))
    return solo_codigo_nif(bueno["nif_emisor"]) in "".join(palabras(uno)) and nombrado(bueno["emisor"], palabras(uno))
