"""Decide si una lectura puede pasar sola o tiene que verla una persona. Ante la duda, revisión."""
import re
import unicodedata
from datetime import date
from functools import lru_cache

from . import isp
from .aduana import es_dua, pagado
from .importes import _IMPORTE, coma, eur, importe, importes, nif_extranjero, nif_ue, nif_valido, nifs, solo_codigo, solo_codigo_nif

CENTIMOS = 0.03
SIN_IVA = "sin IVA: no hay cuentas que comprobar"
FECHA_NO_SALE = "la fecha no aparece tal cual en la factura"
FECHA_LEIDA = "la fecha leída es la que pone junto a"
OTRO_NOMBRE = "con ese NIF has aprobado facturas de "  # y detrás, el nombre: la pantalla ofrece ponerlo
OTRO_NIF = "de «{}» has aprobado facturas con otro NIF, el {}: mira cuál es el de esta"  # también
VARIOS_NIF = "en la factura hay más de un NIF: mira cuál es el de quien la emite"  # el transportista, el que guarda los datos…; solo con un proveedor nuevo
# Los tipos del IVA de la península y Baleares; hasta 2024 hubo además rebajas temporales (alimentos, luz y gas)
TIPOS = {4, 10, 21}
TIPOS_HASTA_2024 = TIPOS | {2, 5, 7.5}
# Lo que paga quien le compra su cosecha, su ganado o su pesca a quien está en el régimen especial de la agricultura (art. 130.Cinco de la Ley
# del IVA): no es IVA, pero se deduce igual (art. 134; casilla 42). El recibo lo hace quien compra, y dice de qué régimen es (art. 16.1 del
# Reglamento de facturación)
COMPENSACIONES = {12, 10.5}
SIMPLIFICADA = 3000  # lo más que puede sumar una factura simplificada, con su IVA (art. 4.2 del Reglamento de facturación)
# Qué clase de factura es una recibida, por si es un tique (sin el NIF de quien compra) y por si resta: «F1» es la completa y la simplificada que lo identifica (preguntas frecuentes del SII de la
# AEAT, 2.49 y 4.19). También la que no lo lleva y pasa de lo que puede una simplificada: el validador de la AEAT no la admite como «F2» (comprobado el 24-dic-2026)
DE_RECIBIDA = {(False, False): "F1", (False, True): "R4", (True, False): "F2", (True, True): "R5"}
AGRARIO = re.compile(r"compensaci[oó]n|agricultur|agrari|agr[ií]col|ganader|\bREAG|\bpesca|pesquer|forestal", re.I)
IVA_DE_FUERA = "IVA de otro país: no se deduce aquí (se le pide a ese país) y cuenta como gasto"
# Qué casilla hay que mirar por cada motivo, para señalarla en la pantalla
CAMPOS = (("iva", "IVA|cuota|base"), ("total", "total"), ("emisor", "mira de quién es"), ("nif_emisor", "NIF"), ("numero_factura", "número"), ("fecha", "fecha"),
          ("emisor", "de quién es|falta el proveedor|como proveedor|no el del proveedor"), ("retencion", "retención"), ("arancel", "arancel"))


def fecha_iso(v):
    """La fecha como AAAA-MM-DD, o «» si no lo es. Un modelo a veces la copia como viene impresa («05/11/2026»: el día primero) o
    escribe una que no existe; sin una fecha de verdad, la factura no pasa sola ni entra en ningún trimestre. Tampoco vale la de un año que
    no puede ser: la casilla de fecha del navegador admite el 0026 y el 9999, y basta con una tecla de más o de menos."""
    v = str(v or "").strip()
    m = (re.fullmatch(r"(?P<d>\d{1,2})[/.-](?P<m>\d{1,2})[/.-](?P<a>\d{4})", v)
         or re.fullmatch(r"(?P<a>\d{4})[/.-](?P<m>\d{1,2})[/.-](?P<d>\d{1,2})(?:[T ].*)?", v))
    try:
        return date(int(m["a"]), int(m["m"]), int(m["d"])).isoformat() if m and 1900 <= int(m["a"]) < 2100 else ""
    except ValueError:
        return ""


def fecha_escrita(f):
    """Una fecha como se lee aquí, 20/04/2026 (de AAAA-MM-DD o de un `date`). Lo que se enseña o se imprime no lleva la de dentro."""
    return "/".join(reversed(str(f).split("-")))


# Cómo empieza el nombre de cada mes, sin tildes, en lo que puede mandar un proveedor: español, catalán, gallego, inglés, francés, alemán,
# portugués e italiano
MESES = ("ene|gen|jan|xan", "feb|fev", "mar|maer", "abr|apr|avr", "may|mai|mag", "jun|juin|xun|giu", "jul|juil|xul|lug|lul", "ago|aug|aout", "sep|set", "oct|okt|out|ott",
         "nov", "dic|dec|des|dez")


# Las letras con tilde y sin ella: cada una por una, que las columnas no se muevan
SIN_TILDE = {n: b for n in range(0xC0, 0x250) if (b := unicodedata.normalize("NFD", chr(n))[0]).isascii()}


@lru_cache(maxsize=2048)  # con cada decisión se vuelve a comprobar lo no decidido, y montar el patrón cuesta más que buscarlo
def _patron_de_fecha(fecha):
    a, m, d = map(int, fecha.split("-"))
    año, mes, dia, nombre = rf"(?:{a}|{a % 100:02d})", rf"0?{m}", rf"0?{d}", rf"(?:{MESES[m - 1]})[a-z]*\.?"
    sep, de = r"\s{0,8}[-/.\s]\s{0,8}", r"\s*(?:de\s|del\s|of\s|d['’´`]|[-/.,])?\s*"
    return re.compile(rf"(?<!\d)(?:{dia}{sep}{mes}{sep}{año}|{a}{sep}{mes}{sep}{dia}|{dia}(?:st|nd|rd|th|\.|[ºoª])?{de}{nombre}{de}{año}"
                      rf"|{a}{m:02d}{d:02d}|{d:02d}{m:02d}{a})(?!\d)|\b{nombre}\s*{dia}(?:st|nd|rd|th)?\s*,?\s*{año}(?!\d)", re.I)


def _escrita(fecha, texto):
    """[(principio, final)] de cada vez que el texto dice esa fecha (AAAA-MM-DD), de cualquiera de las maneras corrientes: 03/02/2026, 3.2.26,
    2026-02-03, 3 de febrero de 2026, d'abril, 03-FEB-26, February 3, 2026. Con el día y el mes al revés, no."""
    return [x.span() for x in _patron_de_fecha(fecha).finditer(texto.translate(SIN_TILDE))]


def fecha_impresa(fecha, texto):
    """Si la fecha está escrita en la factura."""
    return bool(_escrita(fecha, texto))


PALABRA = re.compile(r"[^\W\d_]{2,}|\bn\.?\s?[ºo°]", re.I)


def _celdas(renglon):
    """[(principio, final, texto)] de lo que en un renglón va separado por dos blancos o más: las columnas."""
    return [(m.start(), m.end(), m[0]) for m in re.finditer(r"\S+(?: \S+)*", renglon)]


def _encima(texto, p):
    """Los cinco renglones con algo que hay encima del que empieza en p, del más cercano al más lejano."""
    sale = []
    while p > 0 and len(sale) < 5:
        q = texto.rfind("\n", 0, p - 1) + 1
        if (renglon := texto[q:p - 1]).strip():
            sale.append(renglon)
        p = q
    return sale


def rotulo(texto, a, z):
    """Lo que dice qué es lo que está en texto[a:z]: lo que lleva delante en su renglón («Fecha de vencimiento:») o, en una tabla, lo que hay encima
    en su columna. Un rótulo partido en dos renglones («Fecha de la factura/Fecha» y debajo «de la entrega») cuenta entero."""
    p = texto.rfind("\n", 0, a) + 1
    delante, i, j = texto[p:a].rstrip(), a - p, z - p
    arriba = _encima(texto, p)
    if delante:
        k, f, suyo = _celdas(delante)[-1]
        if not suyo[0].isdigit() and PALABRA.search(re.sub(r"\S*\d\S*", " ", suyo)):  # «18 de febrero de 2026» no es un rótulo: es la columna de al lado
            encima = next((c for q, w, c in _celdas(arriba[0]) if q < f and w > k), "") if suyo[0].islower() and arriba else ""
            return f"{encima} {suyo}".strip()
    suyas = _celdas(texto[p:].split("\n", 1)[0])
    for renglon in arriba:
        if len(celdas := _celdas(renglon)) == len(suyas) > 2:  # las mismas columnas: la suya es la que va en el mismo orden, aunque no estén alineadas
            c = next((c for (k, f, _), (*_, c) in zip(suyas, celdas) if k <= i < f), "")
            if c and not re.search(r"\d", c):
                return c if PALABRA.search(c) else ""
        if toca := [(min(j, f) - max(i, k), c) for k, f, c in celdas if k < j + 2 and f > i - 2]:
            c = max(toca)[1]
            if not re.search(r"\d", c):
                return c if PALABRA.search(c) else ""
    return ""


# Una rectificativa o un abono dice también el número y la fecha de la factura de que es (art. 15 del RD 1619/2012), y hay quien pone las que quedan por
# pagar: no son los suyos
OTRA_FACTURA = re.compile(r"\brectific(?:a|an|ad[ao]s?)\b|\b(?:factura|fra)\.?\s+(?:original|anterior|anulada|abonada|de\s+origen)\b|\b(?:anula|sustituye)\b"
                         r"|\b(?:abono|anticipo|pendiente|saldo|deuda)\b(?:(?!  )[^\d\n]){0,25}\b(?:factura|fra)\b|\b(?:facturas?|fras?)\.?\s+(?:pendientes?|vencidas?|impagadas?)\b", re.I)


def de_otra_factura(texto, a):
    """Lo que dice que lo que empieza en texto[a] es de otra factura (la que esta rectifica, una por pagar): lo pone delante en su renglón o, en una tabla, encima de su columna
    o de una de antes («Factura rectificada | Fecha»)."""
    p = texto.rfind("\n", 0, a) + 1
    if x := OTRA_FACTURA.search(texto[p:a]):
        return x[0].lower()
    if (delante := texto[p:a].rstrip()) and not re.search(r"\d", _celdas(delante)[-1][2]):  # tiene su propio rótulo delante
        return ""
    x = next((x for r in _encima(texto, p)[:1] if (x := OTRA_FACTURA.search(r[:a - p + 1 + len(r[a - p + 1:].split("  ")[0])]))), None)
    return x[0].lower() if x else ""


def _de_otra_cosa(donde, texto, ajeno):
    """La palabra que dice de qué es lo que sale en esos sitios del texto, si en todos es de otra cosa y no de la factura; o «»."""
    cosas = []
    for a, z in donde:
        if x := de_otra_factura(texto, a):
            cosas.append(x)
            continue
        r = rotulo(texto, a, z)
        if DE_LA_FACTURA.search(r) or not (x := ajeno.search(r)):
            return ""
        cosas.append(x[1].lower())
    return cosas[0] if cosas else ""


# Lo que en una factura también lleva número, o fecha, y no es el suyo. «Referencia» no: hay quien llama así al número de la factura
DE_LA_FACTURA = re.compile(r"\bfactura\b|\bfra\b|\binvoice\b|emisi[oó]n|emissi[oó]|expedici[oó]", re.I)
NUMERO_AJENO = re.compile(r"\b(albar[aáà]n?(?:es)?|pedido|comanda|presupuesto|contrato|contracte|clientes?|client|cuenta|p[oó]liza|tel[eé]fono|tel|fax|cups|iban|matr[ií]cula|expediente|mandato|nif|cif|tomo|folio)\b", re.I)
FECHA_AJENA = re.compile(r"\b(venc[a-z]*|vto|pag[oa]r?|cargo|cobro|adeudo|due|albar[aáà]n?(?:es)?|pedido|comanda|entrega|contrato|contracte|per[ií]odo|desde|hasta)\b", re.I)


def fecha_dudosa(fecha, texto, de_ocr=False):
    """Motivo de revisión, o «»: la fecha leída no está en la factura, o es la del vencimiento, el pago, el albarán… Es la que decide el trimestre: de
    un «1.10.26» un modelo sacó el 26-oct-2024, y otra factura pasaba sola con una fecha que no estaba en ninguna parte. Que no esté en el texto de
    un escaneo no dice nada: el OCR no lo saca todo, y para eso se compara con la otra lectura."""
    if not (donde := _escrita(fecha, texto)):
        return "" if de_ocr else FECHA_NO_SALE
    cosa = _de_otra_cosa(donde, texto, FECHA_AJENA)
    return f"{FECHA_LEIDA} «{cosa}»: mira cuál es la de la factura" if cosa else ""


def numero_ajeno(numero, texto):
    """«albarán», «pedido»… si el número leído solo sale en la factura como el de otra cosa, o «»."""
    numero, sale, i = numero.strip(), [], -1
    while numero and (i := texto.find(numero, i + 1)) >= 0:
        a, z = i, i + len(numero)
        while a and texto[a - 1] == "0":  # el «45» que se ha leído es también el de «Factura 0045»
            a -= 1
        if not re.match(r"[\w/-]", texto[a - 1:a]) and not re.match(r"[\w/-]", texto[z:z + 1]):
            sale.append((a, z))
    return _de_otra_cosa(sale, texto, NUMERO_AJENO)


# Lo que va pegado al número: con guiones, barras o puntos, la coma de unos céntimos («11,58» no dice el 11), o la serie delante y un blanco («31 004517»)
DELANTE = re.compile(r"(?:[^\W_]+[-/.]|\d+,)*[^\W_]*$")
SERIE = re.compile(r"(?<![^\s:])(?:[A-Z]{1,3}\d{0,4}|\d{1,4}) $")
DETRAS = re.compile(r"[^\W_]*(?:[-/.][^\W_]+|,\d+)*(?: \d{3,}(?![^\s]))?")
PEGADO = re.compile(r"^(?:facturas?|fact?|fra|n[uú]m(?:ero)?|n)[ºo°]?[-/.]*", re.I)  # «Fra.0012», «Nº0012»: eso no es del número
UN_DIA = re.compile(rf"\s*(?:de\s|d['’´`])?\s*(?:{'|'.join(MESES)})[a-z]*\b", re.I)  # lo que sigue al día en una fecha con palabras


@lru_cache(maxsize=2048)
def _patron_de_numero(letras, ancho):
    entre = rf"[^A-Za-z0-9,\n]{{0,{ancho}}}"
    return re.compile("0*" + entre.join(letras), re.I)


def numero_de_dos_sitios(numero, texto):
    """Si las letras y las cifras del número salen seguidas en el texto, pero juntando dos cosas («15,00   3,01» no dice el 5003). Lo que se parte
    detrás de un guion o una barra al acabar el renglón sigue siendo uno."""
    if numero in texto and not re.search(r"[,\n]", numero):  # lo corriente: hacer el patrón de cada número es lo que tarda
        return False
    letras = re.sub(r"[^A-Za-z0-9]+", "", numero).lstrip("0")
    return bool(letras) and not _patron_de_numero(letras, 12).search(re.sub(r"(?<=[-/])\s*\n\s*", "", texto))


# Lo que dice que ahí va el número de la factura, y no su fecha ni su importe
DEL_NUMERO = re.compile(r"\b(?:factura|fra|invoice|n[uú]m(?:ero)?)\b|\bn\.?\s?[ºo°](?!\w)", re.I)
NO_DEL_NUMERO = re.compile(rf"{NUMERO_AJENO.pattern}|\b(?:fecha|data|date|total|importe|base|euros|iva|p[aá]gina)\b", re.I)


def numero_a_medias(numero, texto, año=""):
    """El número como lo pone la factura si lo leído es solo un trozo («0012» o «F-001» de «F-0012»), o «» si está entero. `año`: el de su fecha.
    El día o el año de una fecha con palabras («26 de febrero de 2026») no dicen que «26» o «2026» sean el número de «212/26» o «2026/03070»;
    y si donde pone «Factura n.º» hay más («1/26»), un «1» suelto en otra parte tampoco dice que esté entero."""
    letras = (leido := re.sub(r"[^A-Za-z0-9]+", "", numero)).lstrip("0")
    del_numero = lambda a, z: DEL_NUMERO.search(r := rotulo(texto, a, z)) and not NO_DEL_NUMERO.search(r)

    def mirar(a, z):
        """(dónde empieza lo que hay ahí, si es el número entero, de qué es un trozo)."""
        while a and texto[a - 1] == "0":  # sus ceros, que pueden haber ido con lo de antes: «68 00» y «6800», de «68 006800»
            a -= 1
        izquierda = texto[max(0, a - 40):a]
        antes = PEGADO.sub("", DELANTE.search(izquierda)[0] or (texto[a].isdigit() and (s := SERIE.search(izquierda)) and s[0]) or "")
        despues = DETRAS.match(texto[z:z + 40])[0]
        # las palabras de al lado salen a veces pegadas («envíoF24-77», «F24-77Fecha»): de un número son, como mucho, sus mayúsculas («AB0012»)
        if re.fullmatch(r"[^\W\d_]+", antes) and not (len(antes) < 5 and antes.isupper() and texto[a].isdigit()):
            antes = ""
        if antes.strip("0-/.") or despues and not re.fullmatch(r"[^\W\d_]{3,}", despues):  # los ceros de delante no cuentan: «0-0012»
            return a, False, f"{antes}{texto[a:z]}{despues}".strip()
        return a, not (letras == año and re.search(r"[^\W\d_]\s*$", texto[max(0, a - 9):a]) or len(letras) < 3 and UN_DIA.match(texto, z)
                       # ni el «45» de «folio 45» es el «0045» que se ha leído, ni el «21» de «21 %» el número de la «212»
                       or len(re.sub(r"[^A-Za-z0-9]+", "", antes + texto[a:z])) < len(leido) or re.match(r"\s*%", texto[z:z + 4])), ""

    # tal cual y donde pone «Factura n.º», que es lo corriente, no hace falta el patrón de cada número: hacerlo es lo que tarda, y con cada decisión se vuelven a mirar todas
    if letras and (tal_cual := re.search(r"[A-Za-z1-9](?:.*[A-Za-z0-9])?", numero)):
        for x in re.finditer(re.escape(numero), texto):
            a, entero, _ = mirar(x.start() + tal_cual.start(), z := x.start() + tal_cual.end())
            if entero and del_numero(a, z):
                return ""
    for ancho in (2, 12) if letras else ():  # «31    004517» también es «31 004517»
        enteros, trozos = [], []
        for x in _patron_de_numero(letras, ancho).finditer(texto):
            z = x.end()
            a, entero, trozo = mirar(x.start(), z)
            if trozo:
                trozos.append((trozo, a, z))
            elif entero:
                enteros.append((a, z))
        if enteros:
            return "" if any(del_numero(a, z) for a, z in enteros) else next((t for t, a, z in trozos if del_numero(a, z)), "")
        if trozos:
            return trozos[0][0]
    return ""


RETENIDO = re.compile(r"\b(?:i\.?r\.?p\.?f|retenci[oó]n(?:es)?|retenido)\b\.?([^\n]{0,70})", re.I)
RETENCIONES = (15, 7, 19, 24, 2, 1)
# Con palabras, o con el signo delante, como lo escriben ellos («$20.00»): hay PDF cuya letra saca «99 $» donde se ve «99 €»
OTRA_MONEDA = re.compile(r"\b(USD|GBP|CHF|US dollars?|d[oó]lares|libras esterlinas|francos suizos)\b|(US\$|[$£])(?=\s?\d)", re.I)
EUROS = re.compile(r"€|\bEUR\b|\beuros?\b", re.I)


# Los tantos por ciento que se escriben en una factura: IVA, recargo, compensación y retención
TANTOS = {*TIPOS_HASTA_2024, *COMPENSACIONES, *RETENCIONES, 5.2, 1.4, .5}


def es_un_tanto(v, texto):
    """Ese importe solo sale en la factura como un tanto por ciento («21,00 %», o debajo de «% Ret.»): no es su total ni una de sus bases."""
    return v in TANTOS and all(re.match(r"\s?%", texto[m.end():m.end() + 2]) or re.search(r"(?<![\d ])%|(?<!\d) %|^%", rotulo(texto, m.start(), m.end()))
                               for m in _IMPORTE.finditer(texto) if abs(importe(m[0]) or 0) == v)


def solo_retenido(texto):
    """Los importes que la factura solo pone como lo retenido (es su rótulo todas las veces que salen): no pueden ser la cuota del IVA. Con 148,30 al
    21 %, 65,31 de suplidos y 22,25 retenidos, lo que se paga (222,50) y lo retenido parecen una base y su IVA al 10 %, y dan el mismo total."""
    de, de_otro = set(), set()
    for m in _IMPORTE.finditer(texto):
        if (v := importe(m[0])) and not re.match(r"\s?%", texto[m.end():m.end() + 2]):
            (de if RETENIDO.search(rotulo(texto, m.start(), m.end())) else de_otro).add(round(abs(v), 2))
    return de - de_otro


def retencion_sin_leer(d, texto):
    """Motivo de revisión si la factura lleva una retención y en los datos no hay ninguna, o «». Sin ella las cuentas cuadran igual (base, IVA y
    el total de antes de retener), pero falta en el 111 o en el 115, y eso lo ingresa quien paga. Cuenta el importe que es un tanto por ciento
    de los que se retienen y va en el renglón que la nombra, o en otro si también está impreso lo que queda por pagar."""
    lineas = d.get("iva") or []
    if d.get("retencion") or not lineas or not (la_nombra := list(RETENIDO.finditer(texto))):
        return ""
    junto = {round(abs(v), 2) for m in la_nombra for v in importes(m[1])}
    if junto & (cuotas := {round(abs(l["cuota"]), 2) for l in lineas}) and (suya := cuotas & solo_retenido(texto)):
        return f"la factura lleva una retención de {eur(max(suya))} que se ha leído como IVA"
    leidos = {round(abs(x), 2) for l in lineas for x in (l["base"], l["cuota"])}
    bases = {abs(sum(l["base"] for l in lineas)), abs(sum(l["base"] for l in lineas if l["tipo"])), *(abs(l["base"]) for l in lineas)}
    impresos = {round(abs(v), 2) for v in importes(texto)}
    bruto = abs(sum(l["base"] + l["cuota"] for l in lineas))
    hay = [x for x in impresos - leidos - {0} if any(abs(b * t / 100 - x) < .015 for b in bases for t in RETENCIONES)
           and (x in junto or round(bruto - x, 2) in impresos)]
    return f"la factura lleva una retención de {eur(max(hay))} que no se ha leído" if hay else ""


def otra_moneda(texto, de_ocr=False):
    """Motivo de revisión si los importes no están en euros, o «»: a los impuestos van al cambio oficial del día (art. 79.Once de la Ley del IVA).
    De un escaneo solo cuentan las palabras: el OCR saca dólares y libras de cualquier mancha."""
    if EUROS.search(texto):
        return ""
    cual = next((m[1] or m[2] for m in OTRA_MONEDA.finditer(texto) if m[1] or not de_ocr), "")
    return f"los importes no están en euros («{cual}»): pásalos al cambio oficial de ese día" if cual else ""


def segun_el_papel(d, texto, de_ocr=False):
    """Lo que dice la factura y los datos no. Se mira al leerla y otra vez cuando una persona la da por buena, que también se le puede pasar."""
    fecha = d.get("fecha") or ""
    seguro = fecha and fecha == fecha_iso(fecha) and fecha <= hoy()
    return [m for m in (fecha_dudosa(fecha, texto, de_ocr) if seguro else "", retencion_sin_leer(d, texto), otra_moneda(texto, de_ocr)) if m]


def hoy():
    """El día de hoy, AAAA-MM-DD (aparte, para que una prueba ponga el suyo)."""
    return date.today().isoformat()


# Quién recibe la factura: la etiqueta que suele llevar delante. Y lo que dice un abono en su título (al empezar el renglón, en su
# columna o detrás de dos puntos: «se emitirá factura rectificativa si…», en la letra pequeña de una factura corriente, no lo es)
DESTINATARIO = re.compile(r"\b(cliente|destinatari[oa]|receptor|comprador|adquirente|facturar a|facturado a|datos de facturaci[oó]n)\b", re.I)
NIF_ESCRITO = re.compile(r"(?<![A-Z0-9])(?:ES[ -]?)?([A-Z][ .-]?\d{2}[ .]?\d{3}[ .]?\d{2}[ .-]?[A-Z0-9]|\d{2}[ .]?\d{3}[ .]?\d{3}[ .-]?[A-Z])(?![A-Z0-9])", re.I)
# mirando hacia atrás, y no «dos blancos o más»: en un texto con columnas (filas de cien blancos) tardaba muchísimo más
ABONO = re.compile(r"(?:^|(?<=\s\s)|(?<=:)|(?<=:[ \t]))[\"«(]?((?:nota|factura|documento)\s+de\s+(?:abono|cr[eé]dito)\b|factura\s+rectificativa\b|abono\s+n[ºo°.uú])", re.I | re.M)
DICE_ABONO = re.compile(r"\b(?:rectific|abono|abonam|cr[eé]dito|devol|devuel|anula|reembols|regulariza|negativ)", re.I)  # no «abonado n.º», ni «Costabona»


def junto_a_su_nif(nombre, nif, texto):
    """Si ese nombre está donde ese NIF, como en la firma de una factura: en su celda o en los cuatro renglones de encima, en su columna."""
    from .fichas import nombra

    for m in NIF_ESCRITO.finditer(texto):
        if solo_codigo_nif(m[1]) != nif:
            continue
        p = texto.rfind("\n", 0, m.start()) + 1
        k, f, suya = next(x for x in _celdas(texto[p:].split("\n", 1)[0]) if x[0] <= m.start() - p < x[1])
        if nombra(" ".join([*(c for r in reversed(_encima(texto, p)[:4]) for a, z, c in _celdas(r) if a < f and z > k), suya]), nombre):
            return True
    return False


def nombre_de_otro(d, texto, fichas):
    """El aviso de que con el NIF de un proveedor conocido va el nombre de otra empresa; «» si es el suyo, si no se le conoce o si puede ser que firme también así."""
    nif = solo_codigo_nif(d["nif_emisor"])
    suyo = fichas.otro_nombre(nif, d["emisor"]) if str(d["emisor"]).strip() else ""
    return f"{OTRO_NOMBRE}«{suyo}», y aquí pone otro nombre: mira de quién es" if suyo and not (
        junto_a_su_nif(d["emisor"], nif, texto) and fichas.puede_ser_suyo(nif, d["emisor"], texto)) else ""


def nif_de_otro(d, fichas):
    """El aviso de que con el nombre de un proveedor conocido va un NIF que no es el suyo ni se conoce; «» si no."""
    suyo = fichas.otro_nif(solo_codigo_nif(d["nif_emisor"]), d["emisor"])
    return OTRO_NIF.format(str(d["emisor"]).strip(), suyo) if suyo else ""


def a_nombre_de_otro(texto, nif_emisor, nif_propio):
    """El NIF de quien recibe la factura, si el texto lo dice y no es el del negocio; «» si no hay señal clara. Solo cuenta un NIF
    válido, que no sea el de quien la emite, junto a «Cliente», «Destinatario»… (en su renglón o en los cuatro siguientes), y solo si
    el del negocio no sale en ninguna parte: un tique sin destinatario, o un NIF propio que el OCR ha leído mal, no dan motivo."""
    propio, emisor = solo_codigo_nif(nif_propio), solo_codigo_nif(nif_emisor)
    if not propio or propio in re.sub(r"[^A-Z0-9]+", "", texto.upper()):
        return ""
    lineas = texto.splitlines()
    for n, l in enumerate(lineas):
        if DESTINATARIO.search(l):
            for m in NIF_ESCRITO.finditer("\n".join(lineas[n:n + 5])):
                nif = solo_codigo_nif(m[1])
                if nif_valido(nif) and nif not in (emisor, propio):
                    return nif
    return ""


def signo_dudoso(d, texto):
    """Motivo de revisión si el signo de los importes no casa con lo que dice la factura, o «»: un abono (nota de abono, factura
    rectificativa) leído en positivo cuenta como un gasto más en vez de restar; y unos importes en negativo en una factura que no dice
    por ninguna parte que devuelva nada suelen ser un signo mal leído."""
    total = importe(d.get("total")) or 0
    if total > 0 and all(l["base"] >= 0 for l in d.get("iva") or []) and (m := ABONO.search(texto)):
        dice = " ".join(m[1].lower().split())
        return f"dice «{'abono n.º' if dice.startswith('abono') else dice}» y el total está en positivo: si es un abono, los importes van en negativo"
    if total < 0 and texto.strip() and not DICE_ABONO.search(texto):
        return "el total está en negativo y la factura no dice que sea un abono"
    return ""


# Un tique o una factura simplificada: lo dice el papel o, en el que no se llama factura (el resumen de un pedido por Internet, muchas veces), que sus precios llevan el
# IVA dentro (art. 7.1.f del Reglamento de facturación). «Simplificado» a secas es un régimen del IVA, y un «ticket restaurant», una marca
TIQUE = re.compile(r"\bf(?:act(?:ura)?|ra|ac)?\s*[.:]?\s*simplif|\bt[ií](?:que|quet|cket)s?\b(?!\s+rest)", re.I)
CON_EL_IVA_DENTRO = re.compile(r"\bi\.?v\.?a\.?\s+incl", re.I)
ES_FACTURA = re.compile(r"\b(?:facturas?|factures?|fra|invoice)\b", re.I)
SIN_TU_NIF = "es un tique (o un pedido) sin tu NIF: cuenta como gasto, pero su IVA no se puede restar. Para restarlo, pide factura con tus datos"
# Lo que el OCR confunde, para reconocer el NIF del negocio aunque lo haya leído a medias
CONFUNDE = str.maketrans("OQDILZSGB", "000112568")


def lleva_el_nif(nif, texto, de_ocr=False):
    """Si ese NIF está en la factura. De un escaneo vale también con dos letras o cifras cambiadas: que el OCR lo haya leído mal no dice que no esté."""
    suyo, junto = solo_codigo_nif(nif), re.sub(r"[^A-Z0-9]+", "", texto.upper())
    corto = suyo.lstrip("0")  # hay quien no escribe los ceros de delante de un DNI
    if suyo in junto or len(corto) > 6 and corto in junto:
        return True
    suyo, junto = suyo.translate(CONFUNDE), junto.translate(CONFUNDE)
    return de_ocr and any(sum(a != b for a, b in zip(suyo, junto[i:])) < 3 for i in range(len(junto) - len(suyo) + 1))


def es_tique(d, texto, nif_propio, de_ocr=False):
    """Si es un tique o una factura simplificada en la que no está el NIF del negocio: vale como gasto, pero sin el NIF y el domicilio de quien compra no da derecho a
    deducir el IVA (arts. 97.Uno.1.º y Dos de la Ley del IVA y 7.2 del Reglamento de facturación). No lo es lo que no lleva IVA de aquí que deducir: lo exento, y lo de otro país."""
    lineas, nif = d.get("iva") or [], solo_codigo_nif(d.get("nif_emisor"))
    if not solo_codigo_nif(nif_propio) or lineas and not any(l["cuota"] for l in lineas) or nif_extranjero(nif) and not nif_valido(nif) or isp.menciona(texto) or es_dua(d.get("numero_factura")):
        return False
    return bool(TIQUE.search(texto) or CON_EL_IVA_DENTRO.search(texto) and not ES_FACTURA.search(texto)) and not lleva_el_nif(nif_propio, texto, de_ocr)


def campo(motivo):
    motivo = re.sub("«.*»", "", motivo)  # ahí dentro hay nombres de fichero
    return next((c for c, p in CAMPOS if re.search(p, motivo)), "")


NO_PAGADA = "solo baja el IVA: es de una factura que no se le ha pagado"


def solo_iva(d):
    """La rectificativa que manda un proveedor al que no se le ha pagado (o que nos tiene en su concurso): la base se queda como estaba y la cuota
    se quita (art. 80.Tres y Cuatro de la Ley del IVA; preguntas frecuentes del SII, 2.9, ejemplo 3). Las que hace el negocio, en `impagos`."""
    con_iva = [l for l in d.get("iva") or [] if l["cuota"]]
    return bool(con_iva) and all(l["tipo"] and not l["base"] and l["cuota"] < 0 for l in con_iva)


def cuentas(d):
    """Lo que se puede comprobar solo con los datos, sin la factura delante."""
    m, lineas, total = [], d.get("iva") or [], importe(d.get("total"))
    if not total and not (lineas and es_dua(d.get("numero_factura"))):  # una importación exenta y sin arancel no paga nada en la aduana
        m.append("sin total")
    if not lineas and not d.get("tique"):  # un tique no tiene por qué llevar su IVA aparte, y no se deduce
        m.append("sin desglose de IVA")
    if solo_iva(d):  # la mira siempre una persona
        m.append(NO_PAGADA)
    for l in lineas if not solo_iva(d) else ():
        if abs(l["base"] * l["tipo"] / 100 - l["cuota"]) > CENTIMOS:
            m.append(f"la cuota del {coma(l['tipo'])} % no sale")
    if total and lineas and abs(suma(d) - total) > CENTIMOS:
        m.append("bases, IVA y retención no suman el total")
    if ajeno := iva_ajeno(d):
        m.append(ajeno)
    return m


def de_fuera(d):
    """La factura es de un proveedor de otro país de la UE (su número de IVA, no un NIF español) y trae cuota: es el IVA de su país
    (un hotel en Francia, gasóleo en Portugal). En el 303 solo se deducen cuotas devengadas aquí (art. 92.Uno de la Ley del IVA)."""
    nif = solo_codigo_nif(d.get("nif_emisor"))
    return nif_extranjero(nif) and not nif_valido(nif) and any(l["cuota"] for l in d.get("iva") or []) and not cobra_el_de_aqui(d)


@lru_cache
def _paises():
    from .oss import tabla

    return tabla()


def cobra_el_de_aqui(d):
    """El nombre del país de quien la emite, si lo que cobra no puede ser el IVA de allí y sí el de aquí: el 21 % con un número de Luxemburgo, donde el IVA es
    el 17. Vende en España con un NIF español, que tiene que estar en la
    factura (las grandes tiendas de Internet ponen los dos, o solo el de allí). Ese IVA sí se deduce."""
    nif, suyos = solo_codigo_nif(d.get("nif_emisor")), {l["tipo"] for l in d.get("iva") or [] if l["cuota"]}
    if not suyos or not suyos <= TIPOS or not nif_extranjero(nif) or nif_valido(nif):
        return ""
    pais = _paises().get(nif_ue(nif)[0])
    return pais["nombre"] if pais and not suyos & {pais["general"], *pais["reducidos"]} else ""


def tipos_raros(d):
    """Tipos con cuota que no son del IVA de aquí en la fecha de la factura: IGIC (7 %), IVA de otro país, tipos de antes o mal leídos."""
    validos = (TIPOS_HASTA_2024 if (d.get("fecha") or "9") < "2025" else TIPOS) | COMPENSACIONES
    return sorted({l["tipo"] for l in d.get("iva") or [] if l["cuota"] and l["tipo"] not in validos})


def compensacion_dudosa(d, texto):
    """Motivo de revisión, o «»: un 12 o un 10,5 % solo puede ser la compensación de un agricultor, y su recibo tiene que decirlo."""
    suyos = sorted({l["tipo"] for l in d.get("iva") or [] if l["cuota"] and l["tipo"] in COMPENSACIONES})
    if not suyos or de_fuera(d) or AGRARIO.search(texto):
        return ""
    return f"el {' y el '.join(map(coma, suyos))} % no es un tipo de IVA: es lo que se paga a un agricultor o a un ganadero en su régimen, y no lo dice"


def iva_ajeno(d):
    """Motivo de revisión si la cuota no es IVA de aquí, o «»: antes pasaba sola y el 303 la deducía sin aviso."""
    if de_fuera(d):
        return IVA_DE_FUERA
    if pais := cobra_el_de_aqui(d):
        return (f"el {' y el '.join(coma(t) for t in sorted({l['tipo'] for l in d['iva'] if l['cuota']}))} % es de aquí y el NIF, de otro país ({pais}): pon el NIF "
                "español de quien vende (suele empezar por N o por W) y, si la factura no lo lleva, pídele una que lo lleve")
    if raros := tipos_raros(d):
        return f"el {' y el '.join(map(coma, raros))} % no es un tipo de IVA de aquí: ¿IGIC, IVA de otro país o mal leído?"
    return ""


def retencion(d):
    """La retención con el signo de la factura. En un abono (importes en negativo) lo retenido también se devuelve, se haya escrito
    «30» o «-30»: −200 − 42 + 30 = −212. Antes se restaba siempre, y un abono con retención no cuadraba nunca: ni leído, ni en una
    factura electrónica, ni corregido a mano por quien revisa."""
    r = abs(d.get("retencion") or 0)
    return -r if (importe(d.get("total")) or sum(l["base"] + l["cuota"] for l in d.get("iva") or [])) < 0 else r


def suma(d):
    if es_dua(d.get("numero_factura")):  # su base es el valor de la mercancía, que se le paga a quien la vende
        return pagado(d)
    return sum(l["base"] + l["cuota"] for l in d["iva"]) + (d.get("recargo") or 0) - retencion(d)


def motivos(d, texto, nif_propio="", visto=False, contraste=None, fichas=None, propio="", reglas=False):
    """Lista de razones para revisarla. Vacía: pasa sola.

    `visto`: el modelo ha visto la página. Un NIF que está solo en el logotipo no sale en el texto; si la letra o el
    dígito de control cuadran, vale.
    `contraste`: segunda lectura independiente de un escaneo. Lo que el OCR no encuentra vale si las dos coinciden.
    `fichas`: proveedores ya revisados. Un escaneo de uno nuevo lo ve siempre una persona: hay letras y cifras que las
    dos lecturas y el OCR confunden igual (Q y 0), y solo se nota comparando con facturas anteriores.
    `propio`: el nombre del negocio, que también está en la factura.
    `reglas`: leída sin ningún modelo (`reconocer`): la primera de un proveedor también la ve siempre una persona.
    Los datos de un tique sin el NIF del negocio traen ya su marca (`tique`, de `es_tique`)."""
    from .cuadrar import otro_total
    from .fichas import es_el_propio

    m = cuentas(d)
    otra = contraste or {}
    total = importe(d.get("total"))
    nif = solo_codigo_nif(d.get("nif_emisor"))
    conocido = bool(fichas) and fichas.conoce(nif)
    lineas = d.get("iva") or []
    if lineas and not any(l["tipo"] for l in lineas):
        m.append(isp.MOTIVO if isp.menciona(texto) else SIN_IVA)
    # de un proveedor del que ya se ha dado por bueno un tique, los demás son iguales: pasan, sin restar su IVA
    if d.get("tique") and not (conocido and fichas.tambien(nif, lambda x, t: bool(x.get("tique")))):
        m.append(SIN_TU_NIF)
    vistos = {abs(v) for v in importes(texto)}
    vistos -= {v for v in {abs(total or 0), *(abs(round(l["base"], 2)) for l in lineas)} if es_un_tanto(v, texto)}
    if total and abs(total) not in vistos and total != otra.get("total"):
        m.append("el total no aparece tal cual en la factura")
    elif total and total > 0 and (mayor := otro_total(d, texto)) and not (conocido and fichas.tambien(nif, otro_total)):
        m.append(f"en la factura hay un total mayor, de {eur(mayor)}: mira si lo leído es solo una parte")
    if any(abs(round(l["base"], 2)) not in vistos and l not in otra.get("iva", []) for l in lineas if l["base"]):
        m.append("una base no aparece tal cual en la factura")

    impreso = nif in re.sub(r"[^A-Z0-9]+", "", texto.upper())
    ajeno = a_nombre_de_otro(texto, nif, nif_propio)
    if nif_propio and nif == solo_codigo_nif(nif_propio):
        m.append("ha tomado tu NIF como emisor")
    elif not conocido and not (nif_valido(nif) and (impreso or visto)) and not (nif_extranjero(nif) and impreso):
        m.append("NIF del emisor no válido o no está")
    elif fichas and (no_es_suyo := nif_de_otro(d, fichas)):
        m.append(no_es_suyo)
    elif nif_propio and not conocido and not contraste and len({*nifs(texto), nif} - {solo_codigo_nif(nif_propio), ajeno}) > 1:
        m.append(VARIOS_NIF)
    if not str(d.get("emisor") or "").strip():
        m.append("falta el proveedor")
    elif es_el_propio(d["emisor"], propio) and not (conocido and fichas.se_llama(nif, d["emisor"])):
        m.append("ha tomado tu nombre como proveedor")
    elif conocido and (ajena := nombre_de_otro(d, texto, fichas)):
        m.append(ajena)

    numero = solo_codigo(d.get("numero_factura"))
    habitual = conocido and fichas.forma_habitual(nif, d["numero_factura"])
    if not numero:
        m.append("sin número de factura")
    elif numero not in solo_codigo(texto) and not (habitual and numero == solo_codigo(otra.get("numero_factura"))):
        m.append("el número de factura no aparece tal cual")
    # de un proveedor conocido se calla solo lo que ya se contestó en otra suya: que numere siempre así no dice que este esté bien leído («0026/06298» por «2026/06298», o el del albarán)
    elif not contraste and numero_de_dos_sitios(str(d["numero_factura"]), texto) and not (habitual and fichas.tambien(nif, lambda x, t: numero_de_dos_sitios(str(x["numero_factura"]), t))):
        m.append("el número de factura no aparece tal cual")
    elif (entero := numero_a_medias(str(d["numero_factura"]), texto, str(d.get("fecha"))[:4])) and not (
            habitual and (contraste or fichas.tambien(nif, lambda x, t: numero_a_medias(str(x["numero_factura"]), t, str(x.get("fecha"))[:4])))):
        m.append(f"el número está a medias: en la factura pone «{entero}»")
    elif parece_otra_cosa(str(d["numero_factura"]), texto):
        m.append("el número de factura está a medias o es una dirección")
    elif de_pagina(str(d["numero_factura"]), texto):
        m.append("el número de factura parece el de una página, no el de la factura")
    elif (cosa := numero_ajeno(str(d["numero_factura"]), texto)) and not (conocido and fichas.tambien(nif, lambda x, t: numero_ajeno(str(x["numero_factura"]), t) == cosa)):
        m.append(f"el número leído es el que pone junto a «{cosa}»: mira cuál es el de la factura")
    elif conocido and not habitual and (contraste or fichas.siempre_igual(nif)):
        m.append("el número no tiene la forma habitual de ese proveedor")
    if (contraste or reglas) and not conocido:
        m.append("proveedor nuevo: compara los datos con el papel")
    if not d.get("fecha") or fecha_iso(d["fecha"]) != d["fecha"]:  # lo que no es una fecha de verdad es como no tenerla
        m.append("sin fecha")
    elif contraste and d["fecha"] != otra["fecha"]:
        m.append("las dos lecturas dan fechas distintas")
    elif d["fecha"] > hoy():  # como en la electrónica y al aprobar a mano: nadie tiene una factura de un día que no ha llegado
        m.append("la fecha es futura")
    papel = segun_el_papel(d, texto, bool(contraste))
    m += [x for x in papel if not (conocido and x.startswith(FECHA_LEIDA) and fichas.tambien(nif, lambda y, t: fecha_dudosa(y["fecha"], t, True) == x))]
    # lo que antes no se miraba en una factura leída y sí en una electrónica: a nombre de quién va y si resta. Solo con señal clara
    if ajeno:
        m.append(f"está a nombre de otro: «{ajeno}»")
    if signo := signo_dudoso(d, texto):
        m.append(signo)
    if duda := compensacion_dudosa(d, texto):
        m.append(duda)
    return m


def de_pagina(numero, texto):
    """«…-031223-000002» en la misma línea que «Página 2», y «…-031223» en otra sin ese final: es el código de la página."""
    m = re.fullmatch(r"(.*?\w)[-/.]?(\d{1,6})", numero.strip())
    if not m or len(m[1]) < 6:
        return False
    n = int(m[2])
    en_su_pagina = any(numero.strip() in l and re.search(rf"(p[aáà]gina|page)\s*0*{n}\b", l, re.I) for l in texto.splitlines())
    sin_ese_final = re.search(rf"{re.escape(m[1])}(?![-/.]?{m[2]}(?!\d))", texto)
    return en_su_pagina and bool(sin_ese_final)


def parece_otra_cosa(numero, texto):
    numero = numero.strip()
    if not re.search(r"\d", numero) and not re.fullmatch(r"[A-Z]{5,}", numero):  # la serie sola («F»), «S/N» o el concepto; hay quien numera con letras
        return True
    if re.fullmatch(r"[^\W\d]{3,}.* \d{5}|\d{5} [^\W\d]{3,}.*", numero):  # población y código postal
        return True
    # «31» cuando pone «31 004517»
    return len(numero) < 4 and numero.isdigit() and any(re.findall(rf"(?<![\w/-]){numero}(?![\w/-])( {{1,12}}\d{{3,}}(?![\d.,/-]))?", texto))
