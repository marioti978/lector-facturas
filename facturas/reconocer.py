"""Leer una factura sin ningún modelo: del texto se saca lo que lleva delante o encima su rótulo («Factura n.º», «Fecha», «Total»), el único desglose
de IVA que da el total y lo aprendido del proveedor. Al momento, sin coste y sin que nada salga del ordenador.

Es lo primero que se prueba con cada PDF con texto: si es de un proveedor conocido y las comprobaciones de siempre no dicen nada, vale, y no hace falta
modelo. Para quien no ha instalado Ollama ni usa la API, es además como se lee todo: lo que no está claro se queda en blanco y lo escribe una persona,
que ve siempre la primera de cada proveedor. Se mide con `medicion.medir --modelo reglas` y con `medicion.azar lecturas`."""
import re
from datetime import date
from functools import lru_cache
from itertools import combinations, product

from . import comprobar
from .banco import FORMAS, palabras
from .comprobar import DESTINATARIO, FECHA_AJENA, MESES, NO_DEL_NUMERO, PEGADO, RETENCIONES, RETENIDO, SIN_TILDE, _celdas, de_otra_factura, numero_a_medias, rotulo, solo_retenido
from .cuadrar import RECARGOS, TIPOS, _cuotas
from .fichas import es_el_propio
from .importes import _IMPORTE, importe, importes, iva_ue_valido, nif_valido, nifs, solo_codigo_nif

_NOMBRES = "|".join(MESES)
FECHA = re.compile(rf"(?<![\w/.,-])(?:(\d{{1,2}})\s?[-/.]\s?(\d{{1,2}})\s?[-/.]\s?(\d{{4}}|\d{{2}})|(\d{{4}})[-/.](\d{{1,2}})[-/.](\d{{1,2}})"
                   rf"|(\d{{1,2}})(?:[ºo°.])?\s*(?:de\s|d['’´`]|[-/.,])?\s*({_NOMBRES})[a-z]*\.?\s*(?:de\s|del\s|[-/.,])?\s*(\d{{4}}|\d{{2}}))(?![\d/]|[.,]\d)", re.I)
DE_FECHA = re.compile(r"\b(?:fecha|data|date|d[ií]a)\b", re.I)
VENCE = re.compile(r"\bvenc|\bvto\b", re.I)
ALBARAN = re.compile(r"\balb\b", re.I)
DE_FACTURA = re.compile(r"\b(?:facturas?|factures?|fra|invoice)\b|emisi[oó]n|emissi[oó]|expedici[oó]", re.I)
DE_TOTAL = re.compile(r"\btotal\b|l[ií]quido|\ba\s+pagar\b", re.I)
FUERTE = re.compile(r"total\s+(?:de\s+(?:la\s+)?)?(?:factura|fra|a\s+pagar|importe|euros|eur|documento)|importe?\s+total|l[ií]quido|a\s+pagar", re.I)
NO_ES_EL_TOTAL = re.compile(r"\b(?:base|iva|i\.v\.a|igic|cuota|bruto|neto|descuentos?|dto|suma|sub|l[ií]neas?|unidades|bultos|kg|kilos|peso|retenci[oó]n|irpf|recargo)\b", re.I)
# Una palabra con alguna cifra, con la serie delante si va aparte («A 0012», «31 004517»)
CANDIDATO = re.compile(r"(?:(?<!\S)(?!(?:[NC]IF|DNI|NIE|VAT|TEL|FAX|CP|IBAN) )(?:[A-Z]{1,4}\d{0,4}|\d{1,4}) (?=\d{3,}(?!\S)))?\S*\d\S*")
CODIGO_POSTAL = re.compile(r"\d{5}(?=,? [A-ZÀ-Ý])")
CLAVE = re.compile(r"(?=.*\d)(?=.*[a-zA-Z].*\d.*[a-zA-Z])[A-Za-z0-9+/=]{18,}")  # una huella o un código de verificación, y no un número
RE = re.compile(r"recargo|equivalencia|\br\.?\s?e\.?(?=\s|:|$)", re.I)
SIN_IVA = re.compile(r"\bexent[oa]s?\b|\bno\s+sujet[oa]s?\b|inversi[oó]n\s+del\s+sujeto\s+pasivo", re.I)
PARTE_EXENTA = re.compile(SIN_IVA.pattern + r"|\bsuplidos?\b|(?<![\d.,])0(?:[.,]0{1,2})?\s?%", re.I)
SOCIEDAD = re.compile(r"\b(?:S\.?\s?L\.?\s?[ULP]?|S\.?\s?A\.?\s?U?|S\.?\s?C\.?\s?P|C\.?\s?B|S\.?\s?COOP|S\.?C\.?C\.?L|SOCIEDAD\s+(?:LIMITADA|AN[OÓ]NIMA)[A-Z ]*)\b\.?", re.I)
PERSONA = re.compile(r"(?:D\.|D[ªa]\.|Don|Doña)?\s*[A-ZÀ-Ý][\w'’·.-]+(?:\s+(?:(?:de|del|la|las|los|i|y)\s+){0,2}[A-ZÀ-Ý][\w'’·.-]*){1,4}")
NO_ES_NOMBRE = re.compile(r"\d|\b(?:factura|abono|nota|cliente|calle|c/|avda|avenida|av|plaza|pza|pol|pg|passeig|carrer|tel|m[oó]vil|email|p[aá]gina|fecha|data|n[uú]mero|total)\b", re.I)
SU_NIF = re.compile(r"\b[NC]\.?\s?I\.?\s?F\b[.:/ ]*(.{0,24})")
UE = re.compile(r"\b((?:AT|BE|BG|CY|CZ|DE|DK|EE|EL|FI|FR|HR|HU|IE|IT|LT|LU|LV|MT|NL|PL|PT|RO|SE|SI|SK)[ ]?[A-Z0-9][A-Z0-9 .]{6,13}[A-Z0-9])\b")


def fechas(texto):
    """[(AAAA-MM-DD, principio, final)] de todas las fechas escritas, en el orden en que salen; el día, delante del mes."""
    salen = []
    for m in FECHA.finditer(texto.translate(SIN_TILDE)):
        g = m.groups()
        if g[7]:
            d, mes, a = g[6], next(n for n, xs in enumerate(MESES, 1) if re.fullmatch(xs, g[7], re.I)), g[8]
        else:
            d, mes, a = (g[0], g[1], g[2]) if g[0] else (g[5], g[4], g[3])
        try:
            salen.append((date(int(a) + (2000 if len(a) == 2 else 0), int(mes), int(d)).isoformat(), m.start(), m.end()))
        except ValueError:
            pass
    return salen


def _fecha(texto):
    """La de la factura: la que dice «Fecha de factura»; si no, la que dice «Fecha» o lleva delante el sitio («Girona, 3 de febrero»), o la única que
    hay. Nunca la del vencimiento o la del albarán, ni las de un periodo («del 1/1 al 31/1»)."""
    todas, mejor = fechas(texto), {}
    for n, (f, a, z) in enumerate(todas):
        if not "2000" < f <= comprobar.hoy():
            continue
        r = rotulo(texto, a, z)
        junto = [texto[todas[k][2]:todas[k + 1][1]] for k in (n - 1, n) if 0 <= k < len(todas) - 1]
        if any(re.fullmatch(r"\s*(?:al?|hasta(?:\s+el)?|-|–|/|to|fins(?:\s+al)?)\s*", x, re.I) for x in junto) or VENCE.search(r) or de_otra_factura(texto, a):
            vale = 0
        elif DE_FACTURA.search(r):
            vale = 3
        elif FECHA_AJENA.search(r) or ALBARAN.search(r):
            vale = 0
        elif re.search(r"\bope", r, re.I):  # «Fecha ope.»: la de la operación, si no hay otra
            vale = 1
        else:
            vale = 2 if DE_FECHA.search(r) or re.fullmatch(r"[^\W\d_][^\d:]{2,30},(?:\s+a)?", r) else 1
        mejor.setdefault(vale, []).append(f)
    for vale in (3, 2):
        if vale in mejor:
            return mejor[vale][0]
    return mejor[1][0] if len(set(mejor.get(1, ()))) == 1 else ""


def _cuanto_vale(r, t, suya):
    """De quién es el número `t` por su rótulo `r`: cuanto más alto, más seguro que es el de la factura; 0, nada lo dice."""
    if NO_DEL_NUMERO.search(r) or ALBARAN.search(r):
        return 0
    factura, numero = re.search(r"\b(?:factura|fra|invoice)\b(?!\s+(?:de|del)\s)", r, re.I), re.search(r"\bn[uú]m(?:ero)?\b|\bn\.?\s?[ºo°](?!\w)", r, re.I)
    if suya and (factura or numero):
        return 6
    corto = len(r.split()) < 6  # «Pago fraccionado del servicio de… Factura: 25AA001» nombra otra, y de la letra pequeña sale cualquier cosa
    if factura and corto:
        return 5 if numero else 4
    if suya and len(t) > 4:
        return 3
    return 0 if not corto or len(t) < 2 else 2 if numero else 1 if DE_FACTURA.search(r) else 0


def _candidatos(texto):
    """[(lo que puede ser el número de la factura, su rótulo)], en el orden en que salen."""
    fechas_, salen = [m.span() for m in FECHA.finditer(texto.translate(SIN_TILDE))], []
    for m in CANDIDATO.finditer(texto):
        t = m[0].lstrip("(«\"'#:").rstrip(".,;:)»\"'")
        a, pegado = m.start() + m[0].find(t), (PEGADO.match(t) or [""])[0]
        if len(pegado) > 1:  # «Nº0012», «Fra.0012»; en «N0012», la ene es del número
            a, t = a + len(pegado), t[len(pegado):]
        z = a + len(t)
        if (not re.search(r"\d", t) or len(t) > 40 or _IMPORTE.fullmatch(t) or re.search(r"[%€@]", t) or any(p < z and a < q for p, q in fechas_)
                or re.fullmatch(r"(?:19|20)\d\d", t) or CODIGO_POSTAL.match(texto, a) or de_otra_factura(texto, a)):  # ni un año suelto
            continue
        r = rotulo(texto, a, z)
        if not r and re.search(r"\b(?:factura|fra|invoice)\b[^\n]{0,12}$", texto[max(0, a - 30):a], re.I):
            r = "factura"
        salen.append((t, r))
    return salen


def _numero(texto, candidatos, nif, propio, fichas, fecha):
    """El que lleva delante o encima «Factura n.º»; de un proveedor conocido, el que tiene la forma de los suyos."""
    mejor = 0, ""
    for t, r in candidatos:
        suya = bool(fichas and nif and fichas.forma_habitual(nif, t))
        if solo_codigo_nif(t) in (nif, propio) or not suya and (CLAVE.fullmatch(t) or nif_valido(t)):
            continue
        if (vale := _cuanto_vale(r, t, suya)) > mejor[0]:
            mejor = vale, t
    n = mejor[1]
    entero = numero_a_medias(n, texto, fecha[:4]).strip() if len(n) > 2 else ""
    return entero if entero and not FECHA.search(entero) else n


def _nif(texto, propio, fichas):
    """El del proveedor: uno conocido, el único que hay sin contar el del negocio, o el primero que lleva delante «NIF» y no va detrás de «Cliente» (con
    varios, `comprobar` lo manda a que lo mire una persona)."""
    hay = [n for n in nifs(texto) if n != propio]
    if conocidos := [n for n in hay if fichas and fichas.conoce(n)]:
        return conocidos[0] if len(conocidos) == 1 else ""
    if len(hay) > 1:
        lineas = texto.upper().splitlines()
        ajenos = {n for i, l in enumerate(lineas) if DESTINATARIO.search(l) for n in nifs("\n".join(lineas[i:i + 5]))}
        con_rotulo = [n for l in lineas for m in SU_NIF.finditer(l) for n in nifs(m[1])[:1]]
        hay = [n for n in dict.fromkeys(con_rotulo) if n in hay and n not in ajenos][:1] or [n for n in hay if n not in ajenos]
    if len(hay) == 1:
        return hay[0]
    if not hay:
        fuera = {solo_codigo_nif(m) for m in UE.findall(texto.upper()) if iva_ue_valido(m)}
        return fuera.pop() if len(fuera) == 1 else ""
    return ""


def _emisor(texto, nif, propio, fichas):
    """El nombre de siempre de un proveedor conocido o, de uno nuevo, el de la sociedad que está más cerca de su NIF; de una persona, el que encabeza lo
    que hay encima de su NIF."""
    if fichas and nif in fichas.escritos:
        return fichas.escritos[nif].most_common(1)[0][0]
    lineas = texto.splitlines()
    donde = [i for i, l in enumerate(lineas) if nif and nif in nifs(l)] or [0]
    hay = []
    if not re.match(r"[\dXYZ]", nif):
        for i, l in enumerate(lineas):
            for _, _, c in _celdas(l):
                if (m := SOCIEDAD.search(c)) and m.start() > 2 and not es_el_propio(c[:m.end()], propio):
                    nombre = re.sub(r"^.*?:\s*", "", c[:m.end()]).strip()
                    if len(nombre) < 70 and re.search(r"[^\W\d_]{3}", nombre) and not re.match(r"\d{4}", nombre) and any(p not in FORMAS for p in palabras(nombre)):
                        hay.append((min(abs(i - d) for d in donde) if i > 8 else 0, i, nombre))  # o el del membrete
    if hay and min(hay)[0] < 3:
        return min(hay)[2]
    i = arriba = donde[0]
    while arriba and i - arriba < 6 and lineas[arriba - 1].strip():
        arriba -= 1
    for _, _, c in (x for l in lineas[arriba:i + 1] for x in _celdas(l)[:2]):
        c = re.split(r"\s*(?:[-–|·,(]\s*)?\b(?:[NC]\.?\s?I\.?\s?F|D\.?N\.?I)\b", c)[0].strip()
        if PERSONA.fullmatch(c) and not NO_ES_NOMBRE.search(c) and not es_el_propio(c, propio):
            return c
    return min(hay)[2] if hay else ""


def _desgloses(impresos, recargo=False):
    """{suma en céntimos: [líneas]} de los desgloses que se pueden hacer con los importes impresos (los de menos líneas que dan esa suma), con una línea
    por tipo; cada línea, (tipo, base, cuota, recargo)."""
    vistos, por_tipo, salen = {round(abs(v) * 100) for v in impresos if v}, {}, {}
    tope = 1.3 * max(vistos, default=0)  # el total está impreso, y como mucho le falta lo retenido
    for t in TIPOS:
        por_tipo[t] = [(t, b, c, r) for b in vistos for c in _cuotas(b, t) if c in vistos
                       for r in ({round(b * RECARGOS[t] / 100 + x) for x in (-.001, .001)} & vistos if recargo else (0,))]
    for n in (1, 2, 3):
        if n == 3 and max(map(len, por_tipo.values())) > 40:  # una factura con cientos de líneas: demasiadas combinaciones, y casi ninguna de verdad
            break
        for tipos in combinations(TIPOS, n):
            for lineas in product(*(por_tipo[t] for t in tipos)):
                s = sum([b + c + r for _, b, c, r in lineas])
                if s <= tope and len(xs := salen.setdefault(s, [])) < 9 and (not xs or len(xs[0]) == n):
                    xs.append(lineas)
    return salen


def _importes(texto):
    """(total, líneas de IVA, recargo, retención), lo que las cuentas dejan claro; lo demás, a cero."""
    impresos, dichos = importes(texto), {}
    for m in _IMPORTE.finditer(texto):
        v = importe(m[0])
        if not v or re.match(r"\s?%", texto[m.end():m.end() + 2]):
            continue
        r = rotulo(texto, m.start(), m.end())
        if DE_TOTAL.search(r):
            dichos[v] = max(dichos.get(v, 0), 0 if NO_ES_EL_TOTAL.search(r) else 3 if FUERTE.search(r) else 1)
    enteros = {round(abs(v) * 100) for v in impresos} - {0}
    # si habla de una retención, puede ser cualquiera de los importes: tiene que ser su tanto por ciento de la base y dejar en lo que se paga
    retenido = {x for x in enteros if x < max(enteros) / 4} if RETENIDO.search(texto) and len(enteros) < 200 else set()
    no_es_iva = solo_retenido(texto) if retenido else set()
    tipos = {int(x) for x in re.findall(r"\b(21|10|4)(?:[.,]0{1,2})?\s?%", texto)}
    exenta = PARTE_EXENTA.search(texto) and not re.search(r"\b(?:2|5|7[.,]50?)(?:[.,]0{1,2})?\s?%", texto)  # el 2, el 5 y el 7,5 % de 2022 a 2024 no son nada exento
    del_iva = {v for v in impresos if round(abs(v), 2) not in no_es_iva}
    sumas = _desgloses(del_iva)
    con_re = _desgloses(del_iva, recargo=True) if RE.search(texto) else {}
    solo = lambda xs: [x for x in xs if {l[0] for l in x} <= tipos] or xs if len(xs) > 1 and tipos else xs

    def es_retencion(r, lineas):
        return any(abs(sum(b for _, b, *_ in lineas) * t / 100 - r) < 1.5 for t in RETENCIONES)

    def leidos(v):
        """[(cuánto vale, líneas, retención, exento)] de las maneras en que ese importe es el total."""
        meta, solo_puede_ser_lo_pagado = round(abs(v) * 100), v not in dichos and abs(v) < mayor
        for r in retenido:  # lo que se paga es el total menos lo retenido, si es un tanto por ciento de los que se retienen
            if (not solo_puede_ser_lo_pagado or meta + r in enteros) and (xs := [x for x in solo(sumas.get(meta + r, [])) if es_retencion(r, x)]):
                yield 1.7, xs, r, 0
        if solo_puede_ser_lo_pagado:  # sin nada que diga «total», solo puede serlo el importe más alto
            return
        if xs := solo(con_re.get(meta, [])):
            yield 1.6, xs, 0, 0
        if xs := solo(sumas.get(meta, [])):
            yield 1.5, xs, 0, 0
        if dichos.get(v, 0) > 0 and exenta:  # con una parte sin IVA, que también está impresa
            for r in (0, *retenido):
                if xs := [(x, e) for e in enteros if 0 < e < meta for x in solo(sumas.get(meta + r - e, [])) if not r or es_retencion(r, x) or es_retencion(r, [*x, (0, e, 0, 0)])]:
                    yield (1 if len(xs) == 1 else .5) + (.2 if r else 0), [x for x, _ in xs], r, xs[0][1]

    mejor, mayor = None, max(map(abs, impresos), default=0)
    for v in sorted((v for v in impresos if v), key=lambda v: (-dichos.get(v, 0), -abs(v))):
        for vale, xs, r, e in leidos(v):
            vale += dichos.get(v, 0)
            if mejor is None or vale > mejor[0]:
                mejor = vale, v, xs, r, e
    dicho = max(dichos, key=lambda v: (dichos[v], abs(v)), default=0)
    if dicho and dichos[dicho] and (mejor is None or dichos[dicho] > mejor[0]):  # lo pone la factura, y las cuentas no salen con lo impreso
        return dicho, [{"tipo": 0, "base": dicho, "cuota": 0}] if SIN_IVA.search(texto) and not tipos else [], 0, 0
    if mejor is None:
        return 0, [], 0, 0
    _, v, xs, r, e = mejor
    s = -1 if v < 0 else 1
    lineas = [{"tipo": t, "base": s * b / 100, "cuota": s * c / 100} for t, b, c, _ in xs[0]] if len(xs) == 1 else []
    return (v, lineas + ([{"tipo": 0, "base": s * e / 100, "cuota": 0}] if e and lineas else []),
            s * sum(x[3] for x in xs[0]) / 100 if lineas else 0, r / 100)


@lru_cache(maxsize=512)  # con cada decisión se vuelve a mirar todo lo no decidido, y esto no depende de lo que se sepa del proveedor
def _del_papel(texto, hoy):
    return _fecha(texto), _importes(texto), _candidatos(texto)


def leer(texto, nif_propio="", propio="", fichas=None):
    """Lo mismo que da un modelo (`leer.normalizar`), con lo que no está claro en blanco; None si no se reconoce nada."""
    texto, suyo = texto or "", solo_codigo_nif(nif_propio)
    fecha, (total, iva, recargo, retencion), candidatos = _del_papel(texto, comprobar.hoy())
    nif = _nif(texto, suyo, fichas)
    d = {"emisor": _emisor(texto, nif, propio, fichas), "nif_emisor": nif, "numero_factura": _numero(texto, candidatos, nif, suyo, fichas, fecha),
         "fecha": fecha, "iva": [dict(l) for l in iva], "recargo": recargo, "retencion": retencion, "total": total}
    return d if nif or fecha or total else None
