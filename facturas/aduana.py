"""El IVA de lo que se compra fuera de la Unión Europea (o llega de Canarias): se paga en la aduana al entrar la mercancía y se deduce con el
documento de la importación (el DUA o, en los envíos de poco valor, la declaración H7; art. 97.Uno.3.º de la Ley del IVA). No con la factura de
quien lo vendió, que llega sin IVA, ni con la de la agencia de transporte que lo adelantó y lo cobra en la suya.

El DUA es un fichero más de la carpeta. Se conoce por lo que dice (`lo_es`) o por su número (`es_dua`: 18 letras y cifras, «26ES00280110012345»;
validaciones del SII y preguntas frecuentes 4.5) y lo mira siempre una persona. Sus datos (`completo`): la base y la cuota de la casilla 47 y, en
«arancel», lo demás que se paga con él. Su «total» es lo que se paga en la aduana, no la suma de la base y la cuota: la base es sobre todo el
valor de una mercancía que se le paga a quien la vende, con su factura.

Lo que sale de él (`apuntes.de_facturas`, líneas con «dua»): su IVA, en las casillas 32 a 35 del 303, y 52 a 55 del 390; en los libros y en el SII, «F5» con
el propio negocio como proveedor; de gasto, solo el arancel (`coste_de`), porque la mercancía ya lo es con su factura. No va al 347 (art. 33.2.g del
RD 1065/2007) ni por el criterio de caja (art. 163 duodecies.Dos.e de la ley).

Casi siempre lo paga la agencia, que lo cobra en su factura en un renglón sin IVA: `casar` busca en cuál, para que no cuente dos veces ni se le deba dos
veces a nadie. De ese renglón se quita justo lo que está en el DUA; si hay algo más (un transporte exento), sigue siendo gasto de esa factura.

Sin hacer: el IVA de la importación que se paga con el 303 (casilla 77, solo con autorización), las liquidaciones que la aduana hace después y los
documentos de la aduana de otro país."""

import json
import re
from functools import lru_cache
from itertools import combinations

from .importes import coma, importe, nif_extranjero, nif_valido, solo_codigo, solo_codigo_nif

QUIEN = "Aduana"
BUENAS = ("sola", "aprobada")
NUMERO = r"\d{2}ES(?:00\d{4}[A-Z0-9]{7}|H7A[A-Z0-9]{10})\d"
MOTIVO = "es el documento de una importación (DUA): compáralo entero con el papel antes de aprobarlo"
OTRO_NUMERO = "ese número es el del DUA, y esto parece la factura de quien trajo la mercancía: pon el número de la factura"
DIAS = (-15, 120)  # cuánto antes o después del DUA puede llevar su fecha la factura de quien lo pagó
CENTIMOS = .05

# Lo que un documento de la aduana dice y una factura no: los títulos de sus casillas (instrucciones del DUA, BOE-A-2014-7683)
CASILLAS = [re.compile(x, re.I) for x in (
    r"documento\s+[uú]nico\s+administrativo", r"declaraci[oó]n\s+(?:aduanera\s+)?(?:de\s+)?importaci[oó]n", r"env[ií]os?\s+de\s+escaso\s+valor",
    r"aduana\s+de\s+(?:despacho|presentaci[oó]n|importaci[oó]n|entrada)|\brecinto\b", r"c[aá]lculo\s+de\s+(?:los\s+)?tributos|clase\s+(?:de\s+)?tributos?|tipo\s+de\s+tributo",
    r"pa[ií]s\s+de\s+(?:expedici[oó]n|exportaci[oó]n)", r"masa\s+(?:bruta|neta)", r"valor\s+(?:estad[ií]stico|en\s+aduana)",
    r"c[oó]digo\s+(?:de\s+)?(?:las\s+)?mercanc[ií]as?|partida\s+arancelaria|\btaric\b", r"expedidor\s*/?\s*exportador", r"condiciones\s+de\s+entrega",
    r"r[eé]gimen\s+(?:solicitado|aduanero)", r"documentos?\s+(?:de\s+cargo|precedentes?|previos?)|declaraci[oó]n\s+sumaria",
    r"fecha\s+(?:de\s+)?(?:la\s+)?(?:admisi[oó]n|aceptaci[oó]n|levante)", r"declarante\s*/\s*representante", r"carta\s+de\s+pago|modelo\s+031")]
# …y lo que solo lleva una factura, junto a su número
DE_FACTURA = re.compile(r"\bvencimiento|forma\s+de\s+pago|total\s+a\s+pagar|amount\s+due|domiciliaci[oó]n|\biban\b|registro\s+mercantil", re.I)
# Lo que la agencia cobra por cuenta del cliente, en su factura. Un «despacho del DUA» es un servicio suyo, y en una exportación no se paga nada
ADELANTA = re.compile(r"\biva\s+(?:de\s+|a\s+|en\s+)?(?:la\s+)?(?:importaci[oó]n|aduanas?|dua\b|h7\b)|\bimport\s+(?:vat|tax)|\bvat\s+(?:on\s+)?import|\baranceles?\b|"
                      r"\bderechos\s+(?:de\s+(?:la\s+)?)?(?:aduana|arancelari|importaci[oó]n|e\s+impuestos)|\bdut(?:y|ies)\b|\bimpuestos\s+(?:y|e)\s+(?:derechos|aranceles)|"
                      r"\b(?:suplidos?|liquidaci[oó]n|pago|impuestos|tributos)\b.{0,40}\b(?:aduanas?|dua|h7|importaci[oó]n)\b", re.I)
EXPORTA = re.compile(r"\bexport", re.I)
TRIBUTO = re.compile(r"(?<![A-Z0-9])([AB][0-9O]{2})(?![A-Z0-9])(.*)")  # A00, arancel; B00, IVA; B01, su recargo (anexo X de esas instrucciones)
CIFRA = re.compile(r"(?<![\d.,A-Z])\d[\d.,]*(?![\dA-Z])")
ADMISION = re.compile(r"(?:admisi[oó]n|admitid[ao]|aceptaci[oó]n|aceptad[ao])\D{0,80}?(\d{4}[/.-]\d\d?[/.-]\d\d?|\d\d?[/.-]\d\d?[/.-](?:\d{4}|\d\d))(?!\d)", re.I)


def es_dua(numero):
    """Si es el número de una declaración de importación hecha en España (el DUA) o de una de poco valor (H7)."""
    return bool(re.fullmatch(NUMERO, solo_codigo(numero)))


@lru_cache(maxsize=1024)  # con cada decisión se vuelve a mirar todo: los textos no cambian
def numeros_en(texto):
    """Los números de DUA que hay escritos, sin repetir."""
    sale = []
    for l in (texto or "").upper().splitlines():
        if "ES" in l:
            sale += re.findall(NUMERO, re.sub(r"[\s./-]+", "", l))
    return tuple(dict.fromkeys(sale))


def _tributos(pagina):
    """[(código, base, tipo, cuota)] de las filas de la casilla 47 en las que la cuenta sale. Las repetidas, una vez; y si una es la suma de las
    demás de su clase (el resumen de varias partidas), solo esa."""
    filas = []
    for l in pagina.upper().splitlines():
        if m := TRIBUTO.search(l):
            n = [importe(x) for x in CIFRA.findall(m[2])]
            trio = next((x for x in zip(n, n[1:], n[2:]) if None not in x and x[2] and abs(x[0] * x[1] / 100 - x[2]) <= CENTIMOS), None)
            if trio:
                filas.append((m[1].replace("O", "0"), *trio))
    sale = []
    for clase in dict.fromkeys((c, t) for c, _, t, _ in filas):
        suyas = list(dict.fromkeys(x for x in filas if (x[0], x[2]) == clase))
        mayor = max(suyas, key=lambda x: x[1])
        sale += [mayor] if len(suyas) > 2 and abs(sum(x[1] for x in suyas) - 2 * mayor[1]) < .01 else suyas
    return sale


def de_la_pagina(pagina):
    """Si la página es de un documento de la aduana, su número («?» si no se lee); si no, «». La factura de una agencia que lo nombra no lo es."""
    dichas = sum(bool(x.search(pagina)) for x in CASILLAS)
    if dichas < 2:
        return ""
    numeros, iva = numeros_en(pagina), any(c == "B00" for c, *_ in _tributos(pagina))
    if es_factura(pagina) and not (iva and dichas > 3):
        return ""
    return (numeros[0] if numeros else "?") if iva or dichas > (3 if numeros else 5) else ""


def es_factura(texto):
    """Si parece una factura: la de una agencia dice cuándo y cómo se paga; un documento de la aduana, no."""
    return bool(DE_FACTURA.search(texto) and re.search(r"\bfactura\b|\binvoice\b", texto, re.I))


@lru_cache(maxsize=512)
def lo_es(texto):
    """Si el fichero es un documento de la aduana: lo dice su primera página."""
    return bool(texto) and bool(de_la_pagina(next((p for p in texto.split("\f") if p.strip()), "")))


def es_documento(texto, leido=None):
    """Si lo que se ha leído es un documento de la aduana: por su texto o, si no se reconoce (una foto mala), por el número que ha leído el
    lector, que también puede ser el que nombra la factura de una agencia."""
    return lo_es(texto or "") or es_dua((leido or {}).get("numero_factura")) and not es_factura(texto or "")


def coste_de(x):
    """Lo que cuesta lo comprado en esa línea de gasto, sin su IVA: la base, salvo en un DUA, que solo cuesta el arancel."""
    return x["arancel"] if x.get("dua") else x["base"]


def pagado(d):
    """Lo que se paga en la aduana."""
    return round(sum(l["cuota"] for l in d.get("iva") or []) + (d.get("recargo") or 0) + (d.get("arancel") or 0), 2)


def por_pagar(f):
    """El total de una factura que hay que buscar en el banco: el suyo o, en un DUA que pagó la agencia, lo que esa no cobró."""
    total = f["datos"]["total"]
    queda = round(total - f["cobrada"]["importe"], 2) if f.get("cobrada") else total
    return queda if queda == total or abs(queda) > CENTIMOS else 0


def completo(d):
    """Los datos de un DUA con lo que no hay que escribir: quién lo hace (sin NIF), que no lleva retención y su total."""
    d = d | {"emisor": QUIEN, "nif_emisor": "", "numero_factura": solo_codigo(d.get("numero_factura")), "retencion": 0, "recargo": d.get("recargo") or 0,
             "arancel": d.get("arancel") or 0}
    return d | {"total": pagado(d)}


def leer(texto, leido=None):
    """Los datos de un documento de la aduana, para que una persona los mire. Lo que no se encuentra en su texto, de lo que ha leído el lector
    (`leido`), que no conoce este documento: de él solo vale el IVA en el que la cuenta sale."""
    from .comprobar import fecha_iso

    leido, filas = leido or {}, []
    for p in (texto or "").split("\f"):
        filas += [x for x in _tributos(p) if x not in filas]
    iva = {}
    for c, base, tipo, cuota in filas:
        if c == "B00":
            iva[tipo] = tuple(round(a + b, 2) for a, b in zip(iva.get(tipo, (0, 0)), (base, cuota)))
    lineas = [{"tipo": t, "base": b, "cuota": c} for t, (b, c) in sorted(iva.items())]
    numeros = [solo_codigo(n) for n in (*numeros_en(texto or ""), leido.get("numero_factura")) if es_dua(n)]
    m = ADMISION.search(texto or "")
    fecha = re.sub(r"(?<=[/.-])(\d\d)$", r"20\1", m[1]) if m and not re.match(r"\d{4}", m[1]) and re.search(r"[/.-]\d\d$", m[1]) else m[1] if m else ""
    return completo({"numero_factura": numeros[0] if numeros else "", "fecha": fecha_iso(fecha) or fecha_iso(leido.get("fecha")),
                     "iva": lineas or [l for l in leido.get("iva") or [] if l["cuota"] and abs(l["base"] * l["tipo"] / 100 - l["cuota"]) <= CENTIMOS],
                     "recargo": round(sum(x[3] for x in filas if x[0] == "B01"), 2), "arancel": round(sum(x[3] for x in filas if x[0] not in ("B00", "B01")), 2)})


def dudas(d, texto="", de_ocr=False):
    """Lo que no casa en los datos de un DUA, para quien lo revisa: con ellos solos y, si se da, con el texto del documento."""
    from .comprobar import fecha_impresa

    a, numero, fecha = [], solo_codigo(d.get("numero_factura")), d.get("fecha") or ""
    if es_dua(numero) and es_factura(texto):
        return [OTRO_NUMERO]
    if es_dua(numero) and fecha and not (fecha[2:4] == numero[:2] or fecha[2:4] == f"{int(numero[:2]) + 1:02d}" and fecha[5:] < "01-16"):
        a.append(f"la fecha no es de 20{numero[:2]}, el año que dice su número")
    if numero and not es_dua(numero):
        a.append("es el documento de la aduana (DUA) y ese no es su número: son 18 letras y cifras, como 26ES00280110012345")
    elif numero and not de_ocr and len(texto) > 40 and numero not in numeros_en(texto):
        a.append("ese número no sale en el documento")
    if fecha and not de_ocr and len(texto) > 40 and not fecha_impresa(fecha, texto):
        a.append("esa fecha no sale en el documento")
    return a


def motivos(d, texto, de_ocr=False):
    """Por qué tiene que mirarlo una persona (siempre: es raro y mueve mucho IVA), con lo que no se ha encontrado."""
    from .comprobar import cuentas

    return [MOTIVO, *([] if d["numero_factura"] else ["sin su número: son 18 letras y cifras, como 26ES00280110012345"]), *([] if d["fecha"] else ["sin fecha"]),
            *cuentas(d), *dudas(d, texto, de_ocr)]


def sin_iva(d):
    """Lo que una factura cobra sin IVA: ahí va lo que la agencia adelantó en la aduana."""
    lineas = d.get("iva") or [{"tipo": 0, "base": (d.get("total") or 0) + abs(d.get("retencion") or 0), "cuota": 0}]
    return round(sum(l["base"] for l in lineas if not l["tipo"] and not l["cuota"]), 2)


def lo_que_dice(texto, lectura, d):
    """Lo que una factura dice de la aduana, o None: {"cita": los DUA que nombra, "suyos": los importes de sus renglones de la aduana, "importes":
    todos los que caben en lo que cobra sin IVA}. Una electrónica, por sus líneas."""
    if not texto:
        texto = "\n".join(f"{c['texto']}   {coma(c['importe'])}" for c in (json.loads(lectura).get("ficha") or {}).get("conceptos") or ())
    cita, suyos, importes = adelanta(texto, sin_iva(d))
    return {"cita": list(cita), "suyos": list(suyos), "importes": list(importes)} if cita or suyos else None


@lru_cache(maxsize=1024)
def adelanta(texto, hasta):
    """(los DUA que nombra, los importes de los renglones que dicen «IVA importación», «aranceles»…, y todos), de los que caben en `hasta`."""
    from .importes import importes

    def caben(renglones):
        return tuple(sorted({v for l in renglones for v in importes(l) if 0 < v <= hasta + CENTIMOS}))

    cita, renglones = numeros_en(texto), texto.splitlines()
    suyos = caben(l for l in renglones if ADELANTA.search(l) and not EXPORTA.search(l))
    return cita, suyos, caben(renglones) if cita or suyos else ()


def _dias(a, b):
    from datetime import date

    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def casar(facturas):
    """Busca en qué factura cobró la agencia lo que pagó en la aduana, y lo apunta en las dos: en el DUA, «cobrada» ({id, nif, nombre, numero, fecha,
    importe}); en la factura, «suplido» ({importe, duas, como}). Solo entre las dadas por buenas. Por este orden:

    - la que nombra su número («cita») y cobra sin IVA al menos esa cuota;
    - la que cobra sin IVA justo lo de un DUA, o lo de varios juntos, con el arancel o sin él («igual»);
    - la que lo cobra con otras cosas, pero lo dice en un renglón de la aduana («escrito»);
    - la única que habla de IVA de importación o de aranceles y en la que cabe, si tampoco hay otro DUA que pueda ser («sola»)."""
    duas = [f for f in facturas if f.get("dua") and f["estado"] in BUENAS and f["datos"].get("fecha")]
    if not duas:
        return facturas
    quedan = {f["id"]: f for f in sorted(duas, key=lambda f: f["datos"]["fecha"])}
    otras = {}
    for f in facturas:
        d = f["datos"]
        if f["estado"] in BUENAS and not f.get("dua") and d.get("fecha") and (n := sin_iva(d)) > 0 and (nif_valido(d["nif_emisor"]) or nif_extranjero(solo_codigo_nif(d["nif_emisor"]))):
            otras[f["id"]] = (f, n)

    def caben(f):
        return [x for x in quedan.values() if DIAS[0] <= _dias(x["datos"]["fecha"], f["datos"]["fecha"]) <= DIAS[1]]

    def iva(x):
        return round(sum(l["cuota"] for l in x["datos"]["iva"]) + (x["datos"].get("recargo") or 0), 2)

    def arancel(x):
        return x["datos"].get("arancel") or 0

    def escritos(f):
        return (f.get("aduana") or {}).get("suyos") or ()

    def justo(f, n):
        """Los DUA de cerca de su fecha que suman eso: entero o solo el IVA."""
        cerca = caben(f)[:12]
        return next((c for k in range(1, 5) for c in combinations(cerca, k) for que in (lambda x: x["datos"]["total"], iva) if abs(sum(map(que, c)) - n) < .006), ())

    def sin_aranceles(f, suyos):
        """Si la agencia dice el IVA que pagó y no los aranceles, ni solos ni sumados: lo demás que cobra sin IVA es otra cosa."""
        def dice(que):
            suma, hay = round(sum(map(que, suyos)), 2), (f.get("aduana") or {}).get("importes") or ()
            return all(any(abs(n - v) < .006 for v in hay) for n in map(que, suyos) if n) or any(abs(suma - v) < .006 for v in hay)
        return dice(iva) and not dice(arancel) and not dice(lambda x: round(iva(x) + arancel(x), 2))

    def poner(i, suyos, como):
        (f, hay), por = otras.pop(i), {}
        d, queda = f["datos"], hay
        # primero, el IVA de todos; con lo que quede, los aranceles
        for que in (iva,) if como != "igual" and sin_aranceles(f, suyos) else (iva, arancel):
            for x in suyos:
                n = min(que(x), queda)
                por[x["id"]], queda = round(por.get(x["id"], 0) + n, 2), round(queda - n, 2)
        for x in suyos:
            quedan.pop(x["id"])
            x["cobrada"] = {"id": i, "nif": solo_codigo_nif(d["nif_emisor"]), "nombre": d["emisor"].strip(), "numero": d["numero_factura"].strip(), "fecha": d["fecha"],
                            "importe": por[x["id"]], "como": como}
        f["suplido"] = {"importe": round(sum(por.values()), 2), "duas": [x["datos"]["numero_factura"] for x in suyos], "como": como}

    for i, (f, hay) in list(otras.items()):
        son = [x for x in quedan.values() if x["datos"]["numero_factura"] in (f.get("aduana") or {}).get("cita", ())]
        if son and sum(map(iva, son)) <= hay + CENTIMOS:
            poner(i, son, "cita")
    por_fecha = sorted(otras.items(), key=lambda o: o[1][0]["datos"]["fecha"])
    for i, (f, hay) in por_fecha:  # un recibo exento puede costar lo mismo por casualidad
        if (escritos(f) or any(l["cuota"] for l in f["datos"]["iva"])) and i in otras and (son := justo(f, hay)):
            poner(i, son, "igual")
    for i, (f, hay) in por_fecha:
        if i in otras and (son := next((c for n in reversed(escritos(f)) if (c := justo(f, n))), ())):
            poner(i, son, "escrito")
    pares = [(i, x["id"]) for i, (f, hay) in otras.items() if escritos(f) for x in caben(f) if 0 < iva(x) <= hay + CENTIMOS]
    for i, x in pares:
        if sum(p[0] == i for p in pares) == 1 == sum(p[1] == x for p in pares):
            poner(i, [quedan[x]], "sola")
    return facturas


def sin_lo_adelantado(desglose, n):
    """Las líneas de la factura de la agencia sin lo que adelantó en la aduana (`n`), que está en el DUA."""
    sale = []
    for l in desglose:
        if n > 0 and not l["tipo"] and not l["cuota"] and l["base"] > 0:
            quita = min(n, l["base"])
            n, l = round(n - quita, 2), {**l, "base": round(l["base"] - quita, 2)}
            if l["base"] < .005:
                continue
        sale.append(l)
    return sale


def sin_dua(importadas, duas):
    """De las líneas de lo comprado fuera de la UE, las que no caben en ningún DUA de `duas` (facturas): con su fecha cerca y base bastante. El
    valor en la aduana puede bajar un poco del de la factura, por el cambio de la moneda."""
    libres, sale = [[f["datos"]["fecha"], sum(l["base"] for l in f["datos"]["iva"])] for f in sorted(duas, key=lambda f: f["datos"]["fecha"])], []
    for x in sorted(importadas, key=lambda x: x["fecha"]):
        if hay := next((d for d in libres if -30 <= _dias(x["fecha"], d[0]) <= 200 and d[1] >= x["base"] * .9), None):
            hay[1] -= x["base"]
        else:
            sale.append(x)
    return sale


def comprado_con(lineas, bienes, facturas):
    """El bien de inversión que trajo un DUA (`lineas`): está dado de alta con la factura de quien lo vendió, que llegó sin IVA. El de fecha cercana
    que más se acerca a su base sin pasarse; None si no hay."""
    d, base, sale = lineas[0]["fecha"], sum(x["base"] for x in lineas), []
    de = {f["id"]: f["datos"] for f in facturas if f["datos"].get("fecha") and not f.get("dua")}
    for x in bienes:
        f = de.get(x.get("factura"))
        if f and not any(l["cuota"] for l in f["iva"] or ()) and not nif_valido(n := solo_codigo_nif(f["nif_emisor"])) and not nif_extranjero(n) \
                and -30 <= _dias(f["fecha"], d) <= 200 and x["valor"] * .9 <= base:
            sale.append((base - x["valor"], x["nombre"], x))
    return min(sale, key=lambda s: s[:2])[2] if sale else None


def avisos(t, facturas, gastos, sin_303=False, recargo=False):
    """[(gravedad, texto)] de la aduana en el trimestre `t`. `sin_303`: no deduce el IVA, que es más gasto lo diga el DUA o la agencia; `recargo`:
    por estar en recargo de equivalencia, que la aduana también cobra (art. 156.2.º de la Ley del IVA)."""
    a, mias = [], [x for x in gastos if x["t"] == t and not x.get("sin_factura") and not x.get("de_antes")]
    duas = [f for f in facturas if f.get("dua") and f["estado"] in BUENAS and f["datos"].get("fecha")]
    adelantan = [f for f in facturas if f["estado"] in BUENAS and (f.get("aduana") or {}).get("suyos")]
    ids = {x["id"] for x in mias}
    sueltas, sin_papel = [], []
    for f in adelantan if not sin_303 else ():
        if f["id"] in ids and not f.get("suplido"):
            quien = f"{f['datos']['emisor']} {f['datos']['numero_factura']}".strip()
            cerca = any(not d.get("cobrada") and DIAS[0] <= _dias(d["datos"]["fecha"], f["datos"]["fecha"]) <= DIAS[1] for d in duas)
            (sueltas if cerca else sin_papel).append(quien)
    if sin_papel:
        a.append(("antes", f"Facturas que cobran el IVA de la aduana o aranceles, y falta el DUA: {_lista(sin_papel)}. Ese IVA se deduce con el documento de la importación, "
                           "no con la factura de la agencia: pídeselo y déjalo en la carpeta. Mientras, lo que cobra sin IVA cuenta todo como gasto."))
    if sueltas:
        a.append(("antes", f"Facturas que cobran el IVA de la aduana o aranceles, y no se sabe de qué DUA son: {_lista(sueltas)}. Mira que los importes de los dos papeles estén bien. "
                           "Si lo que cobra sin IVA es lo que ya está en un DUA, quita esa línea al corregir la factura: si no, cuenta dos veces."))
    if solas := [f"{x['numero']} en la {x['cobrada']['numero']} de {x['cobrada']['nombre']}" for x in mias if (x.get("cobrada") or {}).get("como") == "sola"]:
        a.append(("revisa", f"DUA que se da por cobrado en la factura de una agencia que no lo nombra, y los importes no son iguales: {_lista(solas)}. Lo que se pagó en la aduana "
                            "se quita de lo que esa factura cobra sin IVA, para no contarlo dos veces. Mira que sea así."))
    fuera = [x for x in mias if x.get("importado")]
    if sin_303 and fuera and not adelantan and (faltan := sin_dua(fuera, duas)):
        a.append(("revisa", f"Mercancía o bienes comprados fuera de la UE, y falta lo que se pagó en la aduana: {_lista(x['nombre'] for x in faltan)}. Su IVA y sus aranceles "
                            "son más gasto: deja en la carpeta el documento de la importación (el DUA) o la factura de la agencia que lo pagó. Si aún no ha llegado, no hay que hacer nada."))
    elif not sin_303 and (faltan := sin_dua(fuera, duas)):
        a.append(("antes", f"Mercancía o bienes comprados fuera de la UE, y falta el DUA: {_lista(x['nombre'] for x in faltan)}. Su IVA se paga en la aduana y se deduce con el "
                           "documento de la importación: pídeselo a quien la trajo y déjalo en la carpeta. Si aún no ha llegado, no hay que hacer nada."))
    if recargo and (sin := {x["numero"] for x in mias if x.get("dua") and x["cuota"] and x["concepto"] == "G01"} - {x["numero"] for x in mias if x["recargo"]}):
        a.append(("revisa", f"DUA sin recargo de equivalencia: {_lista(sin)}. En lo que es para revender, la aduana lo cobra con el IVA (la fila B01): mira si falta al escribirlo. En los "
                            "envíos de poco valor (H7) va dentro del IVA, sin decirlo: entonces está bien."))
    return a


def _lista(nombres, maximo=8):
    n = sorted(set(nombres))
    return ", ".join(n[:maximo]) + (f" y {len(n) - maximo} más" if len(n) > maximo else "")
