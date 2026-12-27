"""Lo que lleva la hoja de cálculo de cada uno y el libro de un programa no: facturas anuladas y borradores entre las buenas, los ingresos y los gastos en la misma hoja, la suma del
trimestre como una línea más… Se mira al abrirla (`importar.hojas`) y sale como un libro de los que ya se leen, sin lo que no es una factura. Lo que se quita deja su fila en blanco: las
demás siguen en la suya, que es la que se dice si no se entiende.

Nada se queda fuera sin decirlo: `Notas` es donde los que leen un libro (`importar`, `del_libro`) apuntan lo que no entra, las hojas que no se leen y las columnas que no se usan."""
import re
from collections import Counter

from .comprobar import fecha_escrita
from .importes import eur, seguidos

# Lo que dice una columna de estado (o el número) de lo que no es una factura que haya que contar. Una pagada, pendiente, vencida o enviada sí lo es
NO_VALE = re.compile(r"(?<!no )(?<!sin )\b(?:anulad|cancelad|borrador|pro-?\s?forma|presupuest|albar[aá])", re.I)
_DE_QUE_CLASE = {"tipo", "clase", "documento", "tipodocumento", "tipodedocumento", "clasededocumento"}  # columnas que a veces dicen «Factura» o «Presupuesto»
_ES_UN = {"ingresos": re.compile(r"(?:facturas?(?:de)?)?(?:ingreso|venta|emitida|expedida)s?"), "gastos": re.compile(r"(?:facturas?(?:de)?)?(?:gasto|compra|recibida)s?")}
MARCAS = {"ingresos": " (ventas)", "gastos": " (compras y gastos)"}  # lo que se añade al nombre de la hoja que dice de qué es en una columna
_TOTAL = r"\s*(?:sub)?(?:total(?:es)?|suma(?:s|n)?)\b"
_MES = "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre"
# «TOTAL 1T», «Total ventas hasta septiembre», «Suma y sigue»: nada más que eso
_SOLO_UN_TOTAL = re.compile(rf"{_TOTAL}(?:[\s:.,/()ºª€-]+(?:de|del|la|las|el|los|y|a|al|hasta|en|sigue|total(?:es)?|iva|irpf|bases?|cuotas?|imponibles?|importes?|ventas?|compras?|gastos?|"
                            rf"ingresos?|facturas?|facturad[oa]s?|general|parcial|final|acumulad[oa]s?|neto|bruto|anual|mensual|trimestral|año|ejercicio|periodo|mes|trimestre|trim|semestre|"
                            rf"[1-4](?:er|do|to)?|[1-4]\s?[ºª]?\s?t|t\s?[1-4]|\d+\s?%|20\d\d|{_MES}))*[\s:.,/()ºª€-]*", re.I)
_DE_PROGRAMA = {"clavedeoperacion", "calificaciondelaoperacion", "grupooepigrafedeliae", "numeroregistro", "numeroasiento"}  # títulos que solo pone el libro de un programa
SIN_DECIR = "no dice si es un ingreso o un gasto"
SIN_NUMERO = "lleva IVA y no pone el número de la factura"


def es_un_total(fila, dia=""):
    """Si una fila pone que es un total. La que lleva su fecha (`dia`), solo si no pone otra cosa: «Suma Gestión Tributaria» es quien cobra unos impuestos."""
    return any(isinstance(v, str) and (_SOLO_UN_TOTAL.fullmatch(v) if dia else re.match(_TOTAL, v, re.I)) for v in fila)


class Notas:
    """Lo que hay que decir de un libro. Cada fila que no entra, con su ficha (`ficha`)."""

    def __init__(self):
        self.de_programa = False  # si es el libro de un programa: sus columnas y sus hojas son las que son
        self.malas, self.sin_tipo = {}, {}  # {(hoja, fila): ficha}: lo que no se entiende y los gastos sin factura que no se sabe de qué son
        self.fuera, self.sumas, self.repetidas = [], [], []  # lo que no vale, los totales y las ventas escritas dos veces
        self.leidas, self.sin_leer, self.en_dos_hojas = [], {}, {}  # las hojas que se leen, {la que no: por qué} y {la que repite algunas líneas de otra: cuántas}
        self.distintas = []  # las facturas que en dos hojas son de otro importe
        self.titulos, self.usadas = [], set()  # los títulos de las columnas que llevan algo y los de las que se usan
        self.sin_iva, self.al_reves = [], []  # las hojas que no tienen ninguna columna con el IVA y las que llevan los gastos en negativo
        self.con_numero = 0  # compras con número de factura que ha visto `importar.leer_gastos`, que son de `del_libro`
        self.nombres = {}  # {título con que se lee una hoja: como se llama en su fichero}

    def lee(self, hoja, filas, empieza, col, titulos):
        """Apunta que esa hoja se lee, y con qué columnas."""
        if hoja not in self.leidas:
            self.leidas.append(hoja)
            if not self.de_programa and not {"tipo", "cuota", "resto"} & col.keys():
                self.sin_iva.append(hoja)
        for j, t in enumerate(titulos):
            if (t := " ".join(str(t or "").split())) and t not in self.titulos and any(j < len(x) and x[j] not in (None, "") for x in filas[empieza:]):
                self.titulos.append(t)
        self.usa(titulos, col.values())

    def usa(self, titulos, columnas):
        self.usadas |= {" ".join(str(titulos[j] or "").split()) for j in columnas if j < len(titulos)}

    def sin_usar(self):
        """Los títulos de las columnas que no se usan. Las del libro de un programa son las que son, y no se dicen."""
        return [] if self.de_programa else [t for t in self.titulos if t not in self.usadas]

    def hoja(self, titulo):
        return self.nombres.get(titulo, next((titulo.removesuffix(m) for m in MARCAS.values() if titulo.endswith(m)), titulo))

    def fila(self, x):
        """«fila 10 de «2T» (30/06/2026, A-26, Talleres SL, (200,00))»."""
        return f"fila {x['fila']}" + (f" de «{self.hoja(x['hoja'])}»" if len({*map(self.hoja, self.leidas)}) > 1 else "") + (f" ({x['dice']})" if x["dice"] else "")

    def filas(self, xs, hasta=6):
        dichas = [self.fila(x) + (f", {x['por']}" if x["por"] else "") for x in xs[:hasta]]
        return "; ".join(dichas) + (f"; y {len(xs) - hasta} más" if len(xs) > hasta else "")

    def no_entran(self, nombre):
        """[(texto, ficha de la primera)] de lo que una persona tiene que escribir o arreglar, porque el libro no se entiende o no lo dice todo."""
        grupos, sale = {}, []
        for x in self.malas.values():
            grupos.setdefault((x["de"], None), []).append(x)
        for x in self.sin_tipo.values():
            grupos.setdefault((x["de"], x["por"]), []).append(x | {"por": ""})
        for (_, por), xs in grupos.items():
            una = len(xs) == 1
            if por is None:
                texto = f"{'Una línea' if una else f'{len(xs)} líneas'} de «{nombre}» no se {'entiende, y no se trae' if una else 'entienden, y no se traen'}: {self.filas(xs)}."
            elif por:
                cada = "" if una or por.startswith("de ") else "cada una "
                texto = f"{'Una línea' if una else f'{len(xs)} líneas'} de «{nombre}» no se {'trae' if una else 'traen'}, porque {cada}{por}: {self.filas(xs)}."
                if por == SIN_NUMERO:
                    texto += (f" Añade {'esa factura' if una else 'esas facturas'} en «Facturas», o pon en el libro {'su número' if una else 'el número de cada una'} (y el NIF de quien la hace, "
                              "si falta) y vuelve a traerlo.")
            else:
                texto = (f"{'Un gasto' if una else f'{len(xs)} gastos'} sin factura de «{nombre}» no {'dice de qué es, y no se trae' if una else 'dicen de qué son, y no se traen'}: {self.filas(xs)}. "
                         f"{'Escríbelo' if una else 'Escríbelos'} en «Gastos sin factura» de su trimestre.")
            sale.append((texto, min(xs, key=lambda x: x["dia"] or "9")))
        return sale

    def no_cuentan(self, nombre):
        """Lo que no se trae porque no es una factura que cuente, y las ventas escritas dos veces, que cuentan una."""
        a, n = [], len(self.fuera)
        if self.fuera:
            a.append(f"{'Una línea' if n == 1 else f'{n} líneas'} de «{nombre}» no {'es una factura que cuente, y no se trae' if n == 1 else 'son facturas que cuenten, y no se traen'}: "
                     f"{self.filas(self.fuera)}.")
        if self.repetidas:
            mas = len(self.repetidas) - 8
            a.append(f"Ventas que «{nombre}» tiene dos veces: {seguidos(self.repetidas[:8] + ([f'{mas} más'] if mas > 0 else []))}. Aquí cada una entra una vez. Si de verdad eran dos "
                     "iguales, apunta la otra en «Ingresos» con su número.")
        return a

    def dichas(self, nombre):
        """[(gravedad, texto)] de lo demás que hay que decir de ese libro antes de traerlo."""
        a, n = [("revisa", texto) for texto in self.no_cuentan(nombre)], len(self.sumas)
        if self.distintas:
            mas = len(self.distintas) - 8
            a.append(("revisa", f"Dos hojas de «{nombre}» no dicen lo mismo de alguna factura, y se toma lo primero: {'; '.join(self.distintas[:8])}{f'; y {mas} más' if mas > 0 else ''}."))
        if self.sin_iva:
            a.append(("revisa", f"«{nombre}» no tiene ninguna columna con el IVA, y todo entra sin él. Si lo lleva, ponlo en una («IVA %» o «Cuota IVA») y vuelve a dejar el fichero."))
        if self.al_reves:
            a.append(("ojo", f"«{nombre}» lleva los gastos en negativo, y aquí entran en positivo. El que esté en positivo entra como un abono."))
        if self.sumas:
            a.append(("ojo", f"{'Una línea' if n == 1 else f'{n} líneas'} de «{nombre}» {'es la suma de las de encima, y no entra' if n == 1 else 'son la suma de las de encima, y no entran'}: "
                             f"{self.filas(self.sumas)}."))
        dichas, leidas = [], list(dict.fromkeys(self.hoja(h) for h in self.leidas if h not in self.sin_leer))
        if self.sin_leer or self.en_dos_hojas or len(leidas) > 1 and not self.de_programa:
            dichas.append(f"Se {'lee la hoja' if len(leidas) == 1 else 'leen las hojas'} {seguidos(leidas)}." if leidas else "No se lee ninguna hoja.")
            dichas += [f"No se lee «{self.hoja(h)}»: {por}." for h, por in self.sin_leer.items()]
            dichas += [f"{'Una línea' if n == 1 else f'{n} líneas'} de «{self.hoja(h)}» ya {'está en otra, y cuenta' if n == 1 else 'están en otra, y cuentan'} una vez." for h, n in self.en_dos_hojas.items()]
        if sin := self.sin_usar():
            dichas.append(f"No se usa: {', '.join(sin)}.")
        if dichas:
            a.append(("revisa" if any(x.startswith(("no dice", "parece")) for x in self.sin_leer.values()) else "ojo", f"«{nombre}»: {' '.join(dichas)}"))
        return a


def ficha(hoja, n, fila, col, de="", por=""):
    """Una fila como hay que decirla: {"hoja", "fila", "dia": AAAA-MM-DD o «», "dice": «30/06/2026, A-26, Talleres SL, (200,00)», "de": «ingresos», «gastos» (sin factura) o «compras»,
    "por": por qué no entra}."""
    from .importar import _celda, _escrito, _fecha

    dia = next((d for c in ("contabilizado", "fecha", "registro") if (d := _fecha(_celda(fila, col.get(c))))), "")
    base = _celda(fila, col.get("base"))
    dichos = [fecha_escrita(dia) if dia else _escrito(_celda(fila, col.get("fecha"))), *(_escrito(_celda(fila, col.get(c))) for c in ("numero", "nombre")),
              eur(base) if isinstance(base, (int, float)) and abs(base) < 1e12 else _escrito(base)]
    return {"hoja": hoja, "fila": n, "dia": dia, "dice": ", ".join(" ".join(x.split())[:60] for x in dichos if x), "de": de, "por": por}


def es_de_programa(filas):
    from .importar import _nombre

    hay = {_nombre(v) for fila in filas[:8] for v in fila}
    return bool(hay & _DE_PROGRAMA) or {"ejercicio", "periodo"} <= hay


def _encabezado_de(filas):
    """Lo de `importar._encabezado`, con la fecha y la base o, si hay una para cada tipo de IVA, el número; None si no es un libro."""
    from .importar import NoSeEntiende, _encabezado

    for hacen_falta in (("fecha", "base"), ("fecha", "numero")):
        try:
            return _encabezado(filas, hacen_falta)
        except NoSeEntiende:
            continue


def limpiar(titulo, filas, notas):
    """Las filas de una hoja sin lo que no es una factura; ninguna, si la hoja entera no lo es."""
    from .importar import COLUMNAS, _celda, _escrito, _nombre

    if not (propia := not es_de_programa(filas)):
        notas.de_programa = True
        if not any(_nombre(v) in COLUMNAS["estado"] for fila in filas[:8] for v in fila):  # el de Hacienda no lo dice; la exportación de Contasimple, sí
            return filas
    if not (hay := _encabezado_de(filas)):
        return filas
    empieza, col, titulos = hay
    if propia and NO_VALE.search(str(titulo)) and not re.search(r"venta|ingreso|emitid|expedid|compra|gasto|recibid", str(titulo), re.I):
        notas.sin_leer[titulo] = "no es de facturas"
        return []
    quitar = {i for i in range(empieza, len(filas)) if _otra_vez(filas[i], titulos)}
    estados, clases, anulada = _que_columnas(col, titulos, propia)
    for i in range(empieza, len(filas)):
        fila = filas[i]
        numero = _escrito(_celda(fila, col.get("numero")))
        por = next((_escrito(_celda(fila, j)) for j in estados if NO_VALE.search(_escrito(_celda(fila, j)))), "") or next(
            (_escrito(_celda(fila, j)) for j in clases if NO_VALE.match(_escrito(_celda(fila, j)))), "") or (
            "anulada" if any(_escrito(_celda(fila, j)).lower() in ("sí", "si", "s", "x", "1", "true", "verdadero") for j in anulada) else "") or (
            "no es una factura" if propia and NO_VALE.match(numero) else "")
        if por and i not in quitar:
            quitar.add(i)
            notas.fuera.append(ficha(titulo, i + 1, fila, col, por=por.lower()))
    notas.usa(titulos, (*estados, *anulada))
    for i, dia in _totales(filas, empieza, col, quitar).items() if propia else ():
        quitar.add(i)
        if dia is not None:
            notas.sumas.append(ficha(titulo, i + 1, filas[i], col))
    return [[None] * len(x) if i in quitar else x for i, x in enumerate(filas)] if quitar else filas


def como_las_otras(hojas):
    """Las hojas de un libro ([(título, filas)]), con lo que lleva cada columna «IVA» o «IRPF» puesto en su título donde solo se sabe por las otras hojas que tienen los mismos títulos: con una
    para cada mes, en la que solo hay una factura de 210 € con un 21, ese 21 puede ser el tipo o los euros del 10 %."""
    from .importar import _celda, _de_cual, _de_un_tipo, _dice_que_lleva, _es_un_tanto, _lo_que_dicen

    iguales, sale = {}, list(hojas)
    for n, (_, filas) in enumerate(hojas):
        if len(hojas) > 1 and not es_de_programa(filas) and (hay := _encabezado_de(filas)):
            iguales.setdefault(tuple(str(t or "") for t in hay[2]), []).append((n, *hay[:2]))
    for titulos, suyas in iguales.items():
        # con una columna para cada tipo de IVA no hace falta, y la base de la factura no está en ninguna
        for j, t in enumerate(titulos if len(suyas) > 1 and not any(map(_de_un_tipo, titulos)) else ()):
            if not (campo := _de_cual(t)) or _dice_que_lleva(t):
                continue
            ternas = {n: [(_celda(x, j), _celda(x, col.get("base")), _celda(x, col.get("total"))) for x in hojas[n][1][empieza:]] for n, empieza, col in suyas}
            todas = [x for xs in ternas.values() for x in xs]
            tanto = _es_un_tanto(todas, t, campo)
            for n, empieza, _ in suyas if _lo_que_dicen(todas, campo)[0] else ():
                if not _lo_que_dicen(ternas[n], campo)[0]:
                    titulo, filas = sale[n]
                    dicho = f"{'%' if tanto else 'Importe'} {'IVA' if campo == 'tipo' else 'retención'}"
                    sale[n] = titulo, [[dicho if k == j else v for k, v in enumerate(x)] if i == empieza - 1 else x for i, x in enumerate(filas)]
    return sale


def _otra_vez(fila, titulos):
    """Si esa fila son los títulos otra vez, de quien tiene un bloque para cada trimestre."""
    iguales = [str(v).strip() == str(t).strip() for v, t in zip(fila, titulos) if t not in (None, "")]
    return len(iguales) > 1 and sum(iguales) * 2 > len(iguales)


def _que_columnas(col, titulos, propia):
    """Las columnas que dicen el estado de cada factura y, en la hoja de uno (`propia`), las que pueden decir qué clase de documento es y las que se llaman «Anulada»."""
    from .importar import COLUMNAS, _nombre

    nombres = [_nombre(t) for t in titulos]
    otras = {j for c, j in col.items() if c not in ("estado", "numero")}
    return tuple([j for j, n in enumerate(nombres) if n in cuales and j not in otras]
                 for cuales in (COLUMNAS["estado"], *((_DE_QUE_CLASE, {"anulada", "anulado", "anuladas"}) if propia else ((), ()))))


def _totales(filas, empieza, col, fuera):
    """{índice: el día que lleva, o None si no hay que decirlo} de las filas que no son una factura sino la suma de las de encima: lo pone en ellas («TOTAL 1T») o no tienen ni número ni
    nombre y suman lo mismo. Las de la caja del día tampoco los tienen: ahí, solo la última de unas cuantas."""
    from .importar import _celda, _escrito, _fecha, _importe

    def tiene(fila, *campos):
        return any(_escrito(_celda(fila, col.get(c))) for c in campos)
    hay = [i for i in range(empieza, len(filas)) if any(v not in (None, "") for v in filas[i])]
    anonimas = {i for i in hay if i not in fuera and not tiene(filas[i], "numero", "nombre", "nif", "texto")}
    de_caja, sale, bloque = len(anonimas) * 2 > len(hay), {}, empieza
    for i in hay:
        fila, dia = filas[i], _fecha(_celda(filas[i], col.get("fecha")))
        lo_pone = not tiene(fila, "numero", "nif") and es_un_total(fila)
        if i in fuera or not lo_pone and i not in anonimas:
            continue
        rotulo = lo_pone and es_un_total(fila, dia)
        ultima = i + 1 >= len(filas) or not any(v not in (None, "") for v in filas[i + 1])
        if not rotulo:
            if (dia or de_caja) and not ultima and not lo_pone:
                continue
            importes = {j: n for j, v in enumerate(fila) if j != col.get("fecha") and v not in (None, "") and (n := _importe(v)) is not None}
            encima = [k for k in hay if k < i and k not in sale]
            if not any(importes.values()) or len(encima) < (4 if de_caja else 2 if dia else 1):
                continue
            if not any(_suman(filas, [k for k in encima if k >= desde and k not in sin], importes, col.get("base")) for desde in {bloque, empieza} for sin in ((), fuera)):
                continue
        sale[i], bloque = dia or (None if rotulo else ""), i + 1
    return sale


def _suman(filas, cuales, importes, base):
    """Si los importes de una fila son la suma de los de esas otras, columna a columna: el de la base y casi todos los demás."""
    from .importar import _celda, _importe

    son = {j: abs(sum(_importe(_celda(filas[k], j)) or 0 for k in cuales) - n) < .05 for j, n in importes.items()}
    return bool(cuales) and son.get(base, True) and sum(son.values()) * 2 > len(son)


def repartir(titulo, filas, notas):
    """[(título, filas)] de una hoja: en dos, si una columna dice cuáles son ingresos y cuáles gastos, cada fila en la suya y en blanco en la otra. Si pone lo mismo en todas, solo dice de
    qué es la hoja."""
    from .importar import _celda, _escrito, _fecha, _importe, _nombre, de_que_es

    if es_de_programa(filas) or not (hay := _encabezado_de(filas)):
        return [(titulo, filas)]
    empieza, col, titulos = hay

    def de(v):
        return next((k for k, patron in _ES_UN.items() if patron.fullmatch(_nombre(v))), "")
    ocupadas, datos = {j for c, j in col.items() if c not in ("texto", "categoria", "clase")}, range(empieza, len(filas))
    for j in range(max(map(len, filas), default=0)):
        cuales = Counter(de(v) for i in datos if j not in ocupadas and (v := _celda(filas[i], j)) not in (None, ""))
        if sum(cuales.values()) >= 2 * (cuales[""] or .5):
            break
    else:
        return [(titulo, filas)]
    notas.usa(titulos, [j])
    if not (cuales["ingresos"] and cuales["gastos"]):
        return [(titulo if de_que_es(titulo, filas) else f"{titulo}{MARCAS['ingresos' if cuales['ingresos'] else 'gastos']}", filas)]
    # hay quien pone los gastos en negativo, para que la hoja sume lo que queda
    dinero = [col[c] for c in ("base", "cuota", "retencion", "recargo", "total") if c in col]
    bases = [_importe(_celda(filas[i], col.get("base"))) or 0 for i in datos if de(_celda(filas[i], j)) == "gastos"]
    if al_reves := sum(n < 0 for n in bases) * 3 > len(bases) * 2:
        notas.al_reves.append(titulo)

    def suya(i, que):
        fila = filas[i]
        if i < empieza or not any(v not in (None, "") for v in fila):
            return fila
        es = de(_celda(fila, j))
        if es and es != que or not es and que == "ingresos":
            return [None] * len(fila)
        if not es:  # va con los gastos y sin su fecha: así ni entra ni se pierde, que sale entre lo que no se entiende
            return [f"{SIN_DECIR}: {fecha_escrita(_fecha(v) or '') or _escrito(v)}" if k == col.get("fecha") else v for k, v in enumerate(fila)]
        return [-n if al_reves and que == "gastos" and k in dinero and (n := _importe(v)) else v for k, v in enumerate(fila)]
    return [(f"{titulo}{marca}", [suya(i, que) for i in range(len(filas))]) for que, marca in MARCAS.items()]
