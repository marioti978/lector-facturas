"""Busca entre los importes impresos el desglose de IVA que da exactamente el total.

El modelo acierta el total más que el desglose. Si hay una única combinación de bases y cuotas impresas que
cumple las cuentas, esa es la buena y sustituye a la del modelo; si hay varias o ninguna, no se toca nada."""
import re
from functools import lru_cache
from itertools import combinations, product

from .comprobar import cobra_el_de_aqui, retencion, solo_iva
from .importes import importes, nif_extranjero, nif_valido, nifs, solo_codigo_nif

TIPOS = (21, 10, 4)
RECARGOS = {21: 5.2, 10: 1.4, 4: .5}


def cuadra(d):
    lineas = d["iva"]
    suma = sum(l["base"] + l["cuota"] for l in lineas) + d["recargo"] - retencion(d)  # la de un abono se devuelve
    return bool(lineas) and abs(suma - d["total"]) < 0.015 and (solo_iva(d) or all(
        abs(l["base"] * l["tipo"] / 100 - l["cuota"]) < 0.015 for l in lineas))


def desgloses(total, impresos):
    """Se cuenta en céntimos; la última línea se busca por lo que falta, que si no hay miles de combinaciones."""
    vistos = {round(abs(v) * 100) for v in impresos if v}
    meta = round(abs(total) * 100)
    pares, por_suma = {}, {}
    for t in TIPOS:
        pares[t] = [(b, c) for b in vistos if b < meta for c in _cuotas(b, t) if c in vistos]
        por_suma[t] = {}
        for b, c in pares[t]:
            por_suma[t].setdefault(b + c, []).append((b, c))
    for n in (1, 2, 3):
        salen = [[{"tipo": t, "base": b / 100, "cuota": c / 100} for t, (b, c) in zip(tipos, (*primeras, ultima))]
                 for tipos in combinations(TIPOS, n) for primeras in product(*(pares[t] for t in tipos[:-1]))
                 for ultima in por_suma[tipos[-1]].get(meta - sum(b + c for b, c in primeras), [])]
        if salen:
            return salen
    return []


@lru_cache(maxsize=4096)  # la búsqueda es lo que más tarda al repasar, y se repite igual con cada decisión
def _el_unico(total, impresos):
    """Las líneas (tipo, base, cuota) del único desglose que da ese total, o None si hay varios o ninguno."""
    salen = desgloses(total, impresos)
    return tuple((l["tipo"], l["base"], l["cuota"]) for l in salen[0]) if len(salen) == 1 else None


# Donde la factura dice cuál es su total. Detrás, en el mismo renglón, el importe
ROTULO = re.compile(r"\b(?:total\s+(?:de\s+(?:la\s+)?)?factura|importe?\s+total|total\s+(?:a\s+pagar|importe|euros)|l[ií]quido\s+a\s+(?:pagar|percibir))\b([^\n]{0,60})", re.I)


def otro_total(d, texto):
    """El total de la factura si es mayor que el leído, o None: lo que pone detrás de «Total factura», u otro importe impreso que también sale
    de una base y su cuota. Lo leído puede cuadrar y estar impreso, y ser solo una parte: un albarán, una página o la primera de varias."""
    leido = round(abs(d["total"]) + abs(d.get("retencion") or 0), 2)
    dichos = [v for m in ROTULO.finditer(texto) if (v := {abs(x) for x in importes(m[1])} - {0})]
    if dichos and all(min(v) > leido + .03 for v in dichos):
        return min(min(v) for v in dichos)
    return _otro_que_cuadra(leido, importes(texto))


@lru_cache(maxsize=4096)
def _otro_que_cuadra(leido, impresos):
    mayores = sorted({abs(v) for v in impresos if abs(v) > leido + .03}, reverse=True)[:8]  # el total suele ser el importe más alto
    return next((v for v in mayores if desgloses(v, impresos)), None)


def _cuotas(base, tipo):
    """Los redondeos posibles de base × tipo (en el medio céntimo, los dos)."""
    exacta = base * tipo
    return {exacta // 100, exacta // 100 + 1} if exacta % 100 == 50 else {(exacta + 50) // 100}


def _lo_retenido(d, impresos):
    """El modelo da a veces por retención su tanto por ciento («7», de «IRPF 7 %  -3,50»): lo retenido es lo que falta para llegar al total, si está
    impreso y es ese tanto por ciento de la base. Sin mirarlo, los 3,50 que no salían se tomaban por una parte exenta, y la factura cuadraba."""
    lineas, tanto = d["iva"], abs(d.get("retencion") or 0)
    falta = round(abs(sum(l["base"] + l["cuota"] for l in lineas)) - abs(d["total"]), 2)
    bases = {abs(sum(l["base"] for l in lineas)), abs(sum(l["base"] for l in lineas if l["tipo"]))}
    return {**d, "retencion": falta} if tanto and falta in {abs(v) for v in impresos} and any(abs(b * tanto / 100 - falta) < 0.015 for b in bases) else d


def arreglar_iva(d, texto):
    if cuadra(d) or not d["total"] or d["recargo"]:
        return d
    vistos = importes(texto)
    if cuadra(d := _lo_retenido(d, vistos)):
        return d
    bruto = d["total"] + retencion(d)
    # El modelo se deja a veces la parte exenta: si lo que falta está impreso tal cual, es eso
    # (salvo que lo sumado también lo esté: entonces es el total de la factura y lo otro, lo que se paga)
    sumado = round(sum(l["base"] + l["cuota"] for l in d["iva"]), 2)
    falta = round(bruto - sumado, 2)
    if d["iva"] and all(l["tipo"] for l in d["iva"]) and falta * bruto > 0:
        sin_signo = {abs(v) for v in vistos}
        # lo que falta puede ser también el recargo de equivalencia, entero o el de cada línea: se quedaba de base exenta
        suyos = [abs(l["base"]) * RECARGOS.get(l["tipo"], 0) / 100 for l in d["iva"]]
        if abs(sum(suyos) - abs(falta)) < 0.015 * len(suyos) and cuadra(d | {"recargo": falta}) and (
                abs(falta) in sin_signo or all(any(abs(v - x) < 0.006 for v in sin_signo) for x in suyos)):
            return d | {"recargo": falta}
        con_exento = {**d, "iva": [*d["iva"], {"tipo": 0, "base": falta, "cuota": 0}]}
        if abs(falta) in sin_signo and abs(sumado) not in sin_signo and cuadra(con_exento):
            return con_exento
    # con retención, lo que se paga no es ninguna base, ni lo retenido una cuota: 222,50 y 22,25 parecían el 10 % de una factura del 21
    suyos = {round(abs(d["total"]), 2), round(retencion(d), 2)} if d.get("retencion") else set()
    lineas = _el_unico(bruto, frozenset(v for v in vistos if abs(v) not in suyos) if suyos else vistos)
    return {**d, "iva": [{"tipo": t, "base": b, "cuota": c} for t, b, c in lineas]} if lineas else d


def arreglar_nif(d, texto, nif_propio):
    """Si el NIF no vale o es el del cliente y en la factura solo hay otro, es ese. Si es el de otro país y cobra el IVA de aquí, el español que tiene
    aquí quien no es de aquí (N, o W el de una sucursal), si la factura lo lleva y es uno solo: el de cualquier otro puede ser de quien lo trae."""
    n = solo_codigo_nif(d["nif_emisor"])
    if cobra_el_de_aqui(d):
        suyos = [x for x in nifs(texto) if x != nif_propio and x[0] in "NW"]
        return {**d, "nif_emisor": suyos[0]} if len(suyos) == 1 else d
    if n != nif_propio and (nif_valido(n) or nif_extranjero(n)):
        return d
    otros = [x for x in nifs(texto) if x != nif_propio]
    return {**d, "nif_emisor": otros[0]} if len(otros) == 1 else d


def arreglar(d, texto, nif_propio=""):
    return arreglar_nif(arreglar_iva(d, texto), texto, nif_propio)
