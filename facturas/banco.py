"""Empareja los cargos del banco con las facturas: qué se ha pagado sin factura y qué factura no aparece pagada.

Solo se guarda lo que decide una persona. Lo demás se calcula cada vez, con lo aprendido de esas decisiones."""
import json
import re
import unicodedata
from collections import Counter
from copy import copy
from datetime import date
from functools import lru_cache
from itertools import combinations

from . import a_la_vez, aduana
from .comprobar import fecha_escrita
from .extracto import COMUNES, NoSeEntiende, al_acabar_el_dia, al_contrario, leer, no_casan, saltos
from .importes import eur, solo_codigo_nif
from .portal import PREFIJO

# Qué es un cargo que no lleva factura. Solo son gasto directo aquellos en que se gasta justo lo que se paga: una nómina se paga
# en neto y se deduce en bruto, y de un préstamo solo son gasto los intereses
SIN_FACTURA = {"G45": "Cuota de autónomo", "G47": "Autónomos: regularización que pagas", "G46": "Mutualidad (en vez de autónomos)",
               "G24": "Comisiones del banco", "G23": "Intereses", "G20": "Seguros", "G26": "Tasas y tributos del local: IBI, IAE, basuras, terraza",
               "G44": "Comunidad de propietarios",
               "nomina": "Nómina de empleados", "seguros": "Seguros sociales de empleados (TGSS)", "prestamo": "Cuota de un préstamo",
               "compra": "Compra del negocio sin factura: no se deduce", "impuestos": "Impuestos que pagas a Hacienda (303, 130, 111…): no son un gasto",
               "multa": "Multa, sanción o recargo de Hacienda: no se deduce", "traspaso": "Traspaso a otra cuenta del negocio", "personal": "Lo que sacas para ti",
               "socio": "A un socio o administrador: préstamo, anticipo o lo que se le debía", "dividendo": "Dividendo a los socios",
               "devuelto": "Recibo que el banco devolvió después", "recibo_cliente": "Recibo que cobraste a un cliente con una remesa, y lo ha devuelto",
               "donativo": "Donativo a una entidad sin ánimo de lucro (Ley 49/2002)",
               "": "No es un gasto del negocio: otra cosa",
               "suplido": "Suplido: un gasto de un cliente, que pagas por él", "provision": "Devolución a un cliente de lo que sobró de su provisión"}
# Qué es una entrada de dinero. Solo «venta» y «cliente» son ingresos del negocio que deben estar apuntados en el trimestre
ENTRADAS = {"venta": "Ventas: cobros con tarjeta o caja ingresada", "cliente": "Cobro de una factura a un cliente",
            "cliente_antes": "Cobro de una factura de otro trimestre, que ya está apuntada", "otro": "Otro ingreso del negocio",
            "devolucion": "Devolución de un proveedor", "hacienda": "Devolución de Hacienda o de la Seguridad Social",
            "propio": "Dinero propio o traspaso entre cuentas", "prestamo": "Préstamo recibido", "capital": "Aportación de capital de los socios",
            "provision": "Provisión de fondos de un cliente, para los gastos de su asunto", "suplido": "Un cliente te devuelve un suplido, sin factura"}
DE_CLIENTES = ("suplido", "provision")  # dinero de los clientes que pasa por el negocio (`fondos`): de quién es se dice cada vez, así que no se aprende
# lo que solo es de una sociedad y lo que no puede ser suyo: no se ofrece a quien no le toca (lo que ya se dijo se sigue viendo)
DE_SOCIEDAD, DE_AUTONOMO = ("socio", "dividendo", "capital"), ("G45", "G46", "G47", "personal")
# Las que se reconocen solas: el abono del datáfono, Hacienda y los traspasos que el banco ya llama propios
SOLAS = ((re.compile(r"^ON \d|COMERCIA GLOBAL|REDSYS|SUMUP|\bTPV\b|DATAFONO|LIQ TPV|ABONO TARJETAS"), "venta"),
         (re.compile(r"DEVOLUCION(ES)? TRIBUTARIA|\bAEAT\b|AGENCIA TRIBUTARIA|\bTGSS\b"), "hacienda"), (re.compile(r"TRASPASO PROPIO"), "propio"))
CAJA = re.compile(r"^(INGRESO|IMPOSICION|ING EFECTIVO|INGRESO EFECTIVO)\b")
CAPITAL = re.compile(r"\bCAPITAL SOCIAL\b|\bAPORTACION(ES)?( \w+)? CAPITAL\b|\bCONSTITUCION( DE)?( LA)? SOCIEDAD\b")  # se propone, antes que la caja: «INGRESO CAPITAL SOCIAL»
IMPUESTOS = re.compile(r"\bAEAT\b|AGENCIA (ESTATAL )?TRIBUTARIA|\bIMPUESTOS?\b|HACIENDA PUBLICA|\bMODELO \d{3}\b|\bMOD \d{3}\b")
# Lo que se paga con estos modelos no es un gasto del negocio: el IVA se ha cobrado a los clientes, lo retenido ya es parte del sueldo o de la factura que se
# dedujo, y la renta y el Impuesto sobre Sociedades (y sus pagos a cuenta) son de quien gana (art. 15.b de la Ley del Impuesto sobre Sociedades). Una tasa sí puede serlo (el 790)
NO_ES_GASTO = re.compile(r"\b(?:MOD(?:ELO)?|AEAT|IMPUESTOS?|AUTOLIQUIDACION) ?(100|102|111|115|117|123|124|126|128|130|131|200|202|206|216|220|222|303|309|369|390|714)\b")
# Qué parece un cargo por lo que pone el banco: se propone y lo dice una persona. El orden cuenta: los autónomos también pagan a la TGSS
PARECE = ((re.compile(r"\b(TGSS|TESORERIA GENERAL|SEGURIDAD SOCIAL|COTIZACION|CUOTA)\b.*\b(AUTONOMOS?|RETA)\b"), "G45"),
          (re.compile(r"\bNOMINAS?\b"), "nomina"), (re.compile(r"\bTGSS\b|TESORERIA GENERAL|SEGURIDAD SOCIAL|SEGUROS SOCIALES"), "seguros"),
          (re.compile(r"\b(MULTAS?|SANCION(ES)?)\b"), "multa"),  # antes que los tributos: la cobra también el ayuntamiento, y no se deduce (art. 15.c de la Ley del Impuesto sobre Sociedades)
          (re.compile(r"\b(IBI|IAE|IVTM|AYUNTAMIENTO|AYTO|AJUNTAMENT|DIPUTACION?|BASURAS?|TASAS?)\b|BIENES INMUEBLES|ACTIVIDADES ECONOMICAS|\b(IMPUESTOS?|TRIBUTOS?|RECIBOS?) MUNICIPAL|"
                      r"\bIMPUESTOS?\b.*\b(VEHICULOS?|CIRCULACION)\b"), "G26"),
          (IMPUESTOS, "impuestos"), (re.compile(r"\bTRASPASOS?\b"), "traspaso"), (re.compile(r"\b(PRESTAMO|PTMO)\b"), "prestamo"),
          (re.compile(r"\bCOMISION(ES)?\b"), "G24"), (re.compile(r"\bSEGUROS?\b"), "G20"))
RECIBO_CLIENTE = "recibo_cliente"  # de los de las remesas (`honorarios`): de cuál es se dice cada vez (`Banco.recibo`), así que ni se aprende ni se ofrece a quien no las hace
DEVUELTO = re.compile(r"\bDEV(OL(UCION)?|UELTO)?\b.*\b(RECIBOS?|RBO|ADEUDOS?)\b|\b(RECIBOS?|RBO|ADEUDOS?)\b.*\bDEV(OL(UCION)?|UELTO)?\b")
RECIBO = re.compile(r"\b(RECIBOS?|RBO|ADEUDOS?|DOMICILIA\w*)\b")
DE_REMESA = re.compile(r"\bREMESAS?\b|\b(NORMA|CUADERNO|CSB) ?19\b|\bSEPA CORE\b|" + RECIBO.pattern)  # el abono de una, aunque lleve un solo recibo y diga de quién
PLAZO_DEVOLVER, PLAZO_TRASPASO = 60, 3  # días: un recibo se devuelve hasta ocho semanas después; un traspaso entre cuentas llega ese día o en un fin de semana
SEGURA, AMPLIA, NOMBRADA = (-10, 75), (-15, 150), (-90, 1500)  # días desde la factura hasta el cargo; la última, si el banco dice su número
FECHA_VALOR = 4  # días entre el de la operación y la fecha valor, con un fin de semana en medio
UNEN = {"DE", "DEL", "LA", "EL", "LOS", "LAS", "Y", "E", "I", "D", "DELS", "LES", "ELS"}  # en castellano y en catalán
FORMAS = {"SL", "SA", "SLU", "SAU", "SLL", "SCP", "CB", "SCCL", "COOP", "LTD", "GMBH", "SARL", "SRL", "BV", "SOCIEDAD", "LIMITADA", "ANONIMA", "UNIPERSONAL"}
GENERICAS = {"TRANSFERENCIA", "TRANSF", "TRANSFER", "TRF", "INMEDIATA", "RECIBO", "RECIBOS", "PAGO", "PAGOS", "COMPRA", "COMPRAS", "TARJETA", "TARJ", "TARG", "TRJ",
             "ADEUDO", "ADEUDOS", "CARGO", "CARGOS", "SEPA", "CORE", "B2B", "DOMICILIACION", "DOMICILIADO", "BIZUM", "FAVOR", "CONCEPTO", "OPERACION", "FECHA", "FACTURA",
             "FACTURAS", "FRA", "FRAS", "FAC", "REF", "REFERENCIA", "NUM", "ENVIADO", "ENVIADA", "EMITIDA", "REINTEGRO", "CAJERO", "DISPOSICION", "EFECTIVO", "WEB", "INTERNET",
             "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE",
             "DE", "DEL", "LA", "EL", "LOS", "LAS", "EN", "POR", "PARA", "CON", "AL", "SU", "EUR", "ES"}


def partir(texto):
    """Las palabras de un texto, en mayúsculas y sin tildes. Para una factura entera; lo corto, con `palabras`, que se acuerda."""
    t = "".join(c for c in unicodedata.normalize("NFD", texto.upper()) if not unicodedata.combining(c))
    t = re.sub(r"\b([A-Z])\.\s?(?=[A-Z]\b)", r"\1", t)  # S.L. → SL
    return tuple(re.findall(r"[A-Z0-9]+", t))


_partido = lru_cache(maxsize=20000)(partir)  # los mismos textos se miran muchas veces en cada pantalla


def palabras(texto):
    return list(_partido(str(texto)))


_COMUN = re.compile("^(?:" + "|".join(map(re.escape, COMUNES.values())) + r")\b")


@lru_cache(maxsize=20000)
def clave(texto):
    """Lo que se repite de un mes a otro en el mismo cargo, sin espacios: en Norma 43 las palabras llegan partidas («CASH DIN VENT») y en Excel, enteras. Vacía si solo hay
    palabras que sirven para cualquiera."""
    p = _propias(texto)
    return "".join(p) if any(len(x) > 3 for x in p) else ""


@lru_cache(maxsize=20000)
def _propias(texto):
    """Las palabras de un movimiento que dicen algo de él."""
    texto = _COMUN.sub("", str(texto))  # «Varios» o «Ingreso», puesto por el programa porque el banco no decía nada: no se aprende de él
    return tuple(x for x in palabras(texto) if x not in GENERICAS and x not in FORMAS and not re.search(r"\d", x) and len(x) > 1)


def grupo(gasto):
    """Bajo qué título sale en la lista de lo que puede ser un cargo sin factura (`SIN_FACTURA`)."""
    return "Es un gasto del negocio" if gasto[:1] == "G" else "Su gasto se escribe en «Trimestre»" if gasto in ("nomina", "seguros", "prestamo") else "No cuenta como gasto"


@lru_cache(maxsize=20000)
def parece(texto):
    """Qué es ese cargo por lo que pone el banco (`PARECE`), o «» si no lo dice."""
    t = " ".join(palabras(texto))
    return next((que for r, que in PARECE if r.search(t)), "")


def es_impuesto(texto):
    """El modelo que se paga con ese cargo, si es de los que no son un gasto (`NO_ES_GASTO`)."""
    m = NO_ES_GASTO.search(" ".join(palabras(texto)))
    return m[1] if m else ""


@lru_cache(maxsize=4096)
def _principio(nombre):
    """Las palabras del nombre que tienen que salir en el banco: las dos primeras sin contar la forma (o la única que hay) ni las que solo
    unen («Almacén de Cuento» y «Almacén de Pinturas» no son el mismo), que solo cuentan si no hay otras («La Huerta»). Vacío si no
    bastan para saber quién es."""
    todas = [x for x in palabras(nombre) if x not in FORMAS]
    n = [x for x in todas if x not in UNEN][:2]
    n = n if len(n) == 2 else todas[:2]
    return n if len("".join(n)) >= 5 else []


def nombrado(nombre, texto):
    """¿Sale ese proveedor en el texto del banco (en palabras)? Los bancos cortan los nombres por el final."""
    n = _principio(nombre)
    if not n:
        return False
    texto = [x for x in texto if x not in UNEN or x in n]
    for i in range(len(texto) - len(n) + 1):
        ultima = texto[i + len(n) - 1]
        if (len(n) == 1 or texto[i] == n[0]) and (ultima == n[-1] or len(ultima) > 3 and n[-1].startswith(ultima)):
            return True
    return False


def sale_el_numero(numero, texto):
    """¿Nombra el texto (en palabras) esa factura? Su número entero, no un trozo de otra cifra: la «2026/10» salía dentro de una fecha («20261015», «2026-10-21») o de una
    referencia más larga, y con el mismo importe el cargo pasaba solo con esa factura."""
    n = "".join(palabras(numero))
    if n not in "".join(texto) or len(n) <= 4 or not re.search(r"\d{3}", n):  # lo primero, lo barato: se mira en todas las de cada proveedor
        return False
    if n.isdigit():  # solo cifras: ni pegadas a más cifras ni seguidas de otro número
        antes, despues = r"(?<![0-9])(?<![0-9] )", r"(?![0-9])(?! [0-9])"
    else:
        antes, despues = (r"(?<![0-9])" if n[0].isdigit() else r"(?<![A-Z])"), (r"(?![0-9])" if n[-1].isdigit() else r"(?![A-Z])")
    return bool(re.search(antes + " ?".join(map(re.escape, n)) + despues, " ".join(texto)))


def quien_sale(nombres):
    """De {quién: nombre}, una función que dice a quiénes nombra un texto en palabras: lo mismo que mirarlos todos con `nombrado`, pero solo
    mira los que empiezan por alguna de sus palabras (con muchos clientes y muchos movimientos se notaba)."""
    por_primera, sueltos = {}, []
    for p, n in nombres.items():
        x = _principio(n)
        if len(x) > 1:
            por_primera.setdefault(x[0], []).append((p, n))
        elif x:
            sueltos.append((p, n))
    return lambda t: {p for w in dict.fromkeys(t) for p, n in por_primera.get(w, ()) if nombrado(n, t)} | {p for p, n in sueltos if nombrado(n, t)}


@lru_cache(maxsize=4096)
def dia(fecha):
    return date.fromisoformat(fecha).toordinal()


def _dias(m, f):
    return dia(m["fecha"]) - dia(f["fecha"])


def _lejos(m, f):
    d = _dias(m, f)
    return d if d >= 0 else 30 - d  # pagar antes de tener la factura es lo raro


def _cabe(m, que):
    """Si un movimiento puede ser `que` con lo que ha dicho de él una persona: nada, o eso mismo."""
    d = m["decision"] or {}
    return not {"facturas", "lleva", "mirar"} & set(d) and (d.get("gasto", "") in que if d.get("no_lleva") else not d.get("entrada") or d["entrada"] in que)


def devueltos(movimientos):
    """{movimiento: el otro} de los recibos que el banco cobró y devolvió: la entrada dice que es la devolución de un recibo, y antes hay un cargo por lo mismo en la misma
    cuenta que nombra a los mismos o, si no dice de quién era, es el único que puede ser y un recibo. Sin esto, el devuelto se quedaba con la factura, y el que se volvía a cobrar,
    con otra."""
    sale, cargos = {}, {}
    for m in movimientos:
        if m["importe"] < 0 and _cabe(m, ("devuelto",)):
            cargos.setdefault((m.get("cuenta"), round(-m["importe"] * 100)), []).append(m)
    for e in sorted((m for m in movimientos if m["importe"] > 0 and _cabe(m, ("devolucion",)) and DEVUELTO.search(" ".join(palabras(m["texto"])))), key=lambda m: m["fecha"]):
        suyas = {x for x in _propias(e["texto"]) if not x.startswith("DEV")}
        antes = [c for c in cargos.get((e.get("cuenta"), round(e["importe"] * 100)), ()) if c["id"] not in sale and 0 <= _dias(e, c) <= PLAZO_DEVOLVER]
        nombran = [c for c in antes if suyas and (suyas <= set(_propias(c["texto"])) or set(_propias(c["texto"])) and set(_propias(c["texto"])) <= suyas)]
        if nombran or len(antes) == 1 and not suyas and RECIBO.search(" ".join(palabras(antes[0]["texto"]))):
            c = max(nombran or antes, key=lambda c: (c["fecha"], str(c["id"])))
            sale[e["id"]], sale[c["id"]] = c["id"], e["id"]
    return sale


def traspasos(movimientos, es_traspaso, de_otro):
    """{movimiento: el otro} del dinero que pasa de una cuenta del negocio a otra: sale de una y entra en la otra lo mismo, esos días. Que coincidan no basta: uno de los dos
    tiene que decir que es un traspaso, o haberlo dicho una persona (`es_traspaso`), y ninguno ser otra cosa (`de_otro`)."""
    sale, cargos = {}, {}
    if len({m.get("cuenta") for m in movimientos}) < 2:
        return sale
    for m in movimientos:
        if m["importe"] < 0 and _cabe(m, ("traspaso", "")):
            cargos.setdefault(round(-m["importe"] * 100), []).append(m)
    parejas = sorted(((abs(_dias(e, c)), c["fecha"], str(c["id"]), str(e["id"]), e, c) for e in movimientos if e["importe"] > 0 and _cabe(e, ("propio",))
                      for c in cargos.get(round(e["importe"] * 100), ()) if c.get("cuenta") != e.get("cuenta") and abs(_dias(e, c)) <= PLAZO_TRASPASO and (es_traspaso(e) or es_traspaso(c)) and not (de_otro(c) or de_otro(e))),
                     key=lambda p: p[:4])
    for *_, e, c in parejas:
        if e["id"] not in sale and c["id"] not in sale:
            sale[e["id"]], sale[c["id"]] = c["id"], e["id"]
    return sale


def emparejar(movimientos, facturas, aparte=(), emitidas=(), dichas=None, fondos=()):
    """Devuelve ({id del movimiento: {estado, persona, facturas, opciones, quien}}, {id de la factura: lo que falta por pagar}).

    movimientos: {id, fecha, texto, importe, decision}; facturas: {id, fecha, nif, nombre, numero, total}; `emitidas`: las facturas del
    negocio cuyo cobro se sigue (`cobros.facturas`). La entrada que cobra alguna lo dice en «cobra»: {número: importe}. En `dichas` (un
    conjunto, si se da) quedan los cobros marcados a mano que el banco ya trae, para no contarlos dos veces. `fondos`: las provisiones y los
    suplidos apuntados que tienen que salir en el banco (`fondos.esperados`); el movimiento que es uno lo dice en «fondo», «de» y «tercero».
    «con»: el otro movimiento de un recibo devuelto o de un traspaso entre dos cuentas, que se anulan entre sí. De un cargo por mirar, «propuesta»: qué
    parece (de `SIN_FACTURA`), y si lo es por otro igual ya decidido («como_otro»); «nombra»: las facturas que dice el banco, si no se propone ninguna, y
    «porque» (la han «descartada», se paga «aparte», ya está «pagada» o es de otro «importe»)."""
    por_id = {f["id"]: f for f in facturas}
    falta = {f["id"]: round(f["total"], 2) for f in facturas}
    nombres, sale, libres = {}, {}, []
    for f in facturas:
        nombres.setdefault(f["nif"] or f["nombre"], f["nombre"])
    quien_es = {f["id"]: f["nif"] or f["nombre"] for f in facturas}

    # 1. Lo que ha dicho una persona, y lo que enseña
    alias, no_lleva, si_lleva, entradas = {}, {}, set(), {}
    por_cobrar, clientes = {f["id"]: f["falta"] for f in emitidas}, {}
    cliente_de = {f["id"]: f["nif"] or f["nombre"] for f in emitidas}
    for m in movimientos:
        d = m["decision"] or {}
        suyas = {i: n for i, n in d.get("facturas", {}).items() if i in por_id}
        if suyas:
            for i, n in suyas.items():
                falta[i] = round(falta[i] - n, 2)
            sale[m["id"]] = {"estado": "factura", "persona": True, "facturas": suyas}
            alias.setdefault(clave(m["texto"]), set()).update(quien_es[i] for i in suyas)
            si_lleva.add(clave(m["texto"]))
        elif d.get("entrada") in ENTRADAS:
            sale[m["id"]] = {"estado": "entrada", "persona": True, "clase": d["entrada"]} | {k: d[k] for k in ("remesa", "reparto", "parte") if d.get(k)}
            if d["entrada"] != "cliente_antes" and not d.get("remesa"):  # de qué trimestre es la factura, o de qué remesa el abono, se dice cada vez
                entradas.setdefault(clave(m["texto"]), set()).add(d["entrada"])
            if cobra := {i: n for i, n in (d.get("cobra") or {}).items() if i in por_cobrar}:
                sale[m["id"]]["cobra"] = cobra
                clientes.setdefault(clave(m["texto"]), set()).update(cliente_de[i] for i in cobra)
                for i, n in cobra.items():
                    por_cobrar[i] = round(por_cobrar[i] - n, 2)
        elif d.get("no_lleva"):
            sale[m["id"]] = {"estado": "no_lleva", "persona": True, "gasto": d.get("gasto", "")} | ({"impuesto": d["impuesto"]} if d.get("impuesto") else {})
            if d.get("recibo"):
                sale[m["id"]] |= {"recibo": d["recibo"], "remesa": d["remesa"], "tercero": next((f["tercero"] for f in emitidas if f["id"] == d["recibo"]), "")}
            if d.get("gasto") not in ("devuelto", RECIBO_CLIENTE):  # que se devolviera un recibo no dice nada de los siguientes
                no_lleva.setdefault(clave(m["texto"]), set()).add(d.get("gasto", ""))
        else:
            if d.get("lleva"):
                si_lleva.add(clave(m["texto"]))
            libres.append(m)
    alias.pop("", None)
    clientes.pop("", None)
    # con el mismo concepto pueden venir cosas distintas (Hacienda, la Seguridad Social): entonces no se aprende
    no_lleva = {k: next(iter(v)) for k, v in no_lleva.items() if k and k not in si_lleva and len(v) == 1 and not v & set(DE_CLIENTES)}

    def de_clientes(hallados):  # una provisión o un suplido apuntado en «Emitir»
        for i, x in hallados.items():
            sale[i] = (sale.get(i) or ({"estado": "entrada", "persona": False, "clase": x["clase"]} if x["importe"] > 0 else
                                       {"estado": "no_lleva", "persona": False, "gasto": x["clase"]})) | {"fondo": x["id"], "de": x["dicho"], "tercero": x["tercero"]}

    if fondos:
        from .fondos import casar as los_que_nombran, solos

        dichos = [(m, s.get("gasto") or s.get("clase")) for m in movimientos
                  if (s := sale.get(m["id"])) and (s.get("gasto") if s["estado"] == "no_lleva" else s.get("clase")) in DE_CLIENTES]
        de_clientes(los_que_nombran(dichos, [m for m in libres if not {"lleva", "mirar"} & set(m["decision"] or ())], fondos))
        libres = [m for m in libres if m["id"] not in sale]

    con_nif, sale_en = [p for p in nombres if re.fullmatch(r"[A-Z0-9]{9,14}", p)], quien_sale(nombres)

    def de_quien_es(m):
        t = palabras(m["texto"])
        junto = "".join(t)
        return {p for p in con_nif if p in junto} or alias.get(clave(m["texto"]), set()) or sale_en(t)

    def es_traspaso(m):  # lo pone el banco, o lo ha dicho una persona de él o de otros iguales
        k = clave(m["texto"])
        return (parece(m["texto"]) == "traspaso" or no_lleva.get(k) == "traspaso" or entradas.get(k) == {"propio"}
                or (sale.get(m["id"]) or {}).get("clase") == "propio" or (sale.get(m["id"]) or {}).get("gasto") == "traspaso")

    clientes_en = quien_sale({f["nombre"]: f["nombre"] for f in emitidas})

    def de_otro(m):  # ni lo que nombra a un proveedor o a un cliente ni lo que ya se sabe que es otra cosa: el abono del datáfono por lo mismo que se ha pasado
        k, t = clave(m["texto"]), palabras(m["texto"])
        if de_quien_es(m) or m["importe"] > 0 and clientes_en(t):
            return True
        if (sale.get(m["id"]) or {}).get("persona"):
            return False
        if m["importe"] > 0:
            return entradas.get(k, {"propio"}) != {"propio"} or next((c for r, c in SOLAS if r.search(" ".join(t))), "propio") != "propio"
        return bool({no_lleva.get(k, ""), parece(m["texto"])} - {"", "traspaso"})

    sueltos = [m for m in movimientos if not (sale.get(m["id"]) or {}).get("fondo")]
    parejas, entra = devueltos(sueltos), {m["id"]: m["importe"] > 0 for m in movimientos}
    for i, otro in (parejas | traspasos([m for m in sueltos if m["id"] not in parejas], es_traspaso, de_otro)).items():
        que = ("devolucion" if entra[i] else "devuelto") if i in parejas else "propio" if entra[i] else "traspaso"
        sale[i] = {"persona": False} | (sale.get(i) or {}) | {"con": otro, "estado": "entrada" if entra[i] else "no_lleva", "clase" if entra[i] else "gasto": que}
    libres = [m for m in libres if m["id"] not in sale]

    # 2. A quién nombra cada cargo
    quien = {m["id"]: de_quien_es(m) for m in libres}

    def numerada(m, f):
        return sale_el_numero(f["numero"], palabras(m["texto"]))

    # las facturas de su proveedor que nombra cada cargo: si nombra alguna, solo puede ser esa, aunque ya esté pagada (un recibo que se cobra otra vez se iba con la
    # del mes anterior por lo mismo)
    facturas_de = {}
    for f in facturas:
        facturas_de.setdefault(quien_es[f["id"]], []).append(f)
    nombra = {m["id"]: {f["id"] for p in quien[m["id"]] for f in facturas_de.get(p, ()) if numerada(m, f)} for m in libres if m["importe"] < 0}
    # una factura de antes del primer movimiento que hay de esa cuenta pudo pagarse antes también: si otra suya más nueva y por lo mismo ya está pagada, es eso
    empieza, se_pago = {}, {}
    for m in movimientos:
        empieza[m.get("cuenta")] = min(m["fecha"], empieza.get(m.get("cuenta"), m["fecha"]))

    def apuntar_pago(f, m):
        se_pago.setdefault((quien_es[f["id"]], round(f["total"] * 100)), []).append((f["fecha"], m["fecha"]))

    for m in movimientos:
        for i in (sale.get(m["id"]) or {}).get("facturas", ()):
            apuntar_pago(por_id[i], m)

    def vale(m, f, ventana, sola=True):
        suyas = nombra.get(m["id"], ())
        return (f["id"] not in aparte and falta[f["id"]] and ventana[0] <= _dias(m, f) <= ventana[1] and f["id"] not in (m["decision"] or {}).get("rechazadas", ())
                and (f["id"] in suyas or not (sola and suyas) and not (
                    f["fecha"] < empieza[m.get("cuenta")] and any(otra > f["fecha"] and el < m["fecha"] for otra, el in se_pago.get((quien_es[f["id"]], round(f["total"] * 100)), ())))))

    # 3. Solo: mismo importe y además el banco nombra al proveedor o la factura. Primero lo más claro
    parejas, por_importe = [], {}
    for f in facturas:
        por_importe.setdefault(round(falta[f["id"]] * 100), []).append(f)
    for m in libres:
        if (m["decision"] or {}).get("mirar"):  # alguien ha deshecho lo que pasó solo: que lo diga
            continue
        for f in por_importe.get(round(-m["importe"] * 100), ()):
            n = numerada(m, f)
            if vale(m, f, SEGURA) and (n or quien_es[f["id"]] in quien[m["id"]]):
                parejas.append((not n, _lejos(m, f), m["fecha"], str(m["id"]), m, f))
    hechas, pagadas = {}, set()
    for *_, m, f in sorted(parejas, key=lambda p: p[:4]):
        if m["id"] not in hechas and f["id"] not in pagadas:
            hechas[m["id"]] = f
            pagadas.add(f["id"])
    # Lo que se cobra cada mes unos días antes de la fecha de su factura: con «pagar antes es lo raro» cada cargo se iba con la factura
    # del mes anterior, el primero se quedaba por mirar y la última factura sin pagar. Si en las facturas de un proveedor con un mismo
    # importe casan más cargos mirando solo lo cerca que están, es eso; si casan los mismos, se queda como estaba
    series = {}
    for p in parejas:
        series.setdefault((quien_es[p[5]["id"]], round(-p[4]["importe"] * 100)), []).append(p)
    for serie in series.values():
        suyas = {p[5]["id"] for p in serie}
        ahora = [i for i, f in hechas.items() if f["id"] in suyas]
        cerca, usadas = {}, set()
        for *_, m, f in sorted(serie, key=lambda p: (p[0], abs(_dias(p[4], p[5])), p[2], p[3])):
            if m["id"] not in cerca and f["id"] not in usadas and (m["id"] not in hechas or hechas[m["id"]]["id"] in suyas):
                cerca[m["id"]] = f
                usadas.add(f["id"])
        if len(cerca) > len(ahora):
            for i in ahora:
                del hechas[i]
            hechas.update(cerca)
    por_mov = {p[4]["id"]: p[4] for p in parejas}
    for i, f in hechas.items():
        apuntar_pago(f, por_mov[i])
    for i, f in hechas.items():
        if i not in sale and falta[f["id"]] and vale(por_mov[i], f, SEGURA):
            sale[i] = {"estado": "factura", "persona": False, "facturas": {f["id"]: falta[f["id"]]}}
            falta[f["id"]] = 0

    # 4. Entradas de dinero: el cobro de una factura emitida (mismo importe y nombra la factura o al cliente) pasa solo, y las que se
    # reconocen o se parecen a una ya decidida; las demás, con una propuesta
    entradas = {k: next(iter(v)) for k, v in entradas.items() if k and len(v) == 1 and not v & set(DE_CLIENTES)}
    por_ver = [m for m in libres if m["id"] not in sale and m["importe"] > 0]
    cobran, cuales, clientela, marcas = {}, {}, {}, set()
    if emitidas:
        from .cobros import casar

        cobran, cuales, clientela, marcas = casar(por_ver, emitidas, por_cobrar, clientes)
    if fondos:  # y la que no nombra a nadie ni se reconoce, si no puede ser otra
        ya, sin_nombre = {(sale[m["id"]]["fondo"], m["importe"] > 0) for m in movimientos if sale.get(m["id"], {}).get("fondo")}, []
        for m in libres:
            conocido = clave(m["texto"]) in (no_lleva if m["importe"] < 0 else entradas) or m["importe"] > 0 and any(r.search(" ".join(palabras(m["texto"]))) for r, _ in SOLAS)
            if not (m["id"] in sale or m["id"] in cobran or quien[m["id"]] or clientela.get(m["id"]) or conocido or {"lleva", "mirar"} & set(m["decision"] or ())):
                sin_nombre.append(m)
        de_clientes(solos(sin_nombre, [x for x in fondos if (x["id"], x["importe"] > 0) not in ya]))
    for m in por_ver:
        if m["id"] in sale:
            continue
        if m["id"] in cobran:
            sale[m["id"]] = {"estado": "entrada", "persona": False, "clase": "cliente", "cobra": cobran[m["id"]]}
            continue
        texto, de_quien, opciones = " ".join(palabras(m["texto"])), clientela.get(m["id"], ""), cuales.get(m["id"]) or []
        sola = None if (m["decision"] or {}).get("mirar") else entradas.get(clave(m["texto"])) or next((c for r, c in SOLAS if r.search(texto)), None)
        if sola and not (sola == "cliente" and opciones and de_quien):  # de un cliente que debe facturas: hay que decir cuál cobra
            sale[m["id"]] = {"estado": "entrada", "persona": False, "clase": sola}
        else:
            de = " o ".join(sorted(nombres[p] for p in quien[m["id"]])[:2])
            capital = CAPITAL.search(texto)
            caja = (capital or CAJA.search(texto)) and not de_quien
            sale[m["id"]] = {"estado": "cobro", "persona": False, "quien": de_quien or de,
                             "propuesta": "capital" if caja and capital else "venta" if caja else "cliente" if opciones or de_quien else "devolucion" if de else ""}
            if opciones and not caja:
                sale[m["id"]]["opciones"] = opciones
    if dichas is not None:
        dichas |= marcas

    # 4. Lo demás lo decide una persona, con propuestas si las hay
    for m in libres:
        if m["id"] in sale or m["importe"] > 0:
            continue
        debe, q, como = round(-m["importe"] * 100), quien[m["id"]], no_lleva.get(clave(m["texto"]))
        # lo que se dijo de otro igual no vale si nombra a un proveedor con facturas aquí (el recibo de la luz de casa escondía el del negocio, sin factura) ni para
        # contar como gasto lo que se paga a Hacienda: entonces se propone, y lo dice una persona
        if como is not None and not {"lleva", "mirar"} & set(m["decision"] or ()) and (parece(m["texto"]) != "impuestos" if como[:1] == "G" else not q):
            sale[m["id"]] = {"estado": "no_lleva", "persona": False, "gasto": como}
            continue
        # si no se sabe de quién es, solo sirven las que son por lo mismo. Si nombra una puede pagar también otras, pero no otras en lugar de ella
        suyas = nombra[m["id"]]
        cerca = sorted((f for f in ((f for p in q for f in facturas_de[p]) if q else por_importe.get(debe, ())) if vale(m, f, NOMBRADA if f["id"] in suyas else AMPLIA, False)),
                       key=lambda f: _lejos(m, f))
        que = parece(m["texto"]) if como is None or como[:1] == "G" else como
        # lo que dice que es de Hacienda o de la Seguridad Social no paga la factura de nadie, aunque haya una por lo mismo
        opciones = [[f["id"]] for f in cerca if round(falta[f["id"]] * 100) == debe and (not suyas or f["id"] in suyas)] if q or que not in ("impuestos", "G45", "nomina", "seguros") else []
        if q and not opciones:
            opciones = [g for g in _juntas(cerca, falta, quien_es, debe) if not suyas or suyas & set(g)]
        sale[m["id"]] = {"estado": "mirar", "persona": False, "opciones": opciones[:3], "quien": " o ".join(sorted(nombres[p] for p in q)[:2])}
        if suyas and not opciones:
            sale[m["id"]] |= {"nombra": sorted(suyas), "porque": "descartada" if suyas <= set((m["decision"] or {}).get("rechazadas", ())) else "aparte" if suyas <= set(aparte) else
                              "importe" if any(falta[i] for i in suyas) else "pagada"}
        if que or como == "":
            sale[m["id"]] |= {"propuesta": que, "como_otro": que == como}
    return sale, falta


def _juntas(cerca, falta, quien_es, debe):
    """Un cargo que paga varias facturas del mismo proveedor: dos, tres o todas las de un mes."""
    hechas = []
    for p in dict.fromkeys(quien_es[f["id"]] for f in cerca):
        suyas = [f for f in cerca if quien_es[f["id"]] == p]
        meses = {}
        for f in suyas:
            meses.setdefault(f["fecha"][:7], []).append(f)
        grupos = [g for g in meses.values() if len(g) > 1] + [g for n in (2, 3) for g in combinations(suyas[:20], n)]
        hechas += [sorted(f["id"] for f in g) for g in grupos if round(sum(falta[f["id"]] for f in g) * 100) == debe]
    return [list(x) for x in dict.fromkeys(map(tuple, hechas))]


def _proveedor(f):
    return "proveedor:" + (f["nif"] or f["nombre"])


class Duda(NoSeEntiende):
    """No se sabe si el extracto es de una cuenta que ya está. El mensaje es para quien lo ha elegido, que es quien lo sabe. `cuentas`: de
    cuáles puede ser, [[la cuenta, cómo se le dice]]."""

    def __init__(self, texto, cuentas=()):
        super().__init__(texto)
        self.cuentas = [list(x) for x in cuentas]


def _por_dia(movimientos):
    """{(fecha, céntimos): [movimientos]}: dos cargos iguales el mismo día existen, y se comparan cuántos hay, no solo si hay."""
    grupos = {}
    for m in movimientos:
        grupos.setdefault((m["fecha"], round(m["importe"] * 100)), []).append(m)
    return grupos


def _repartir(grupos, estan):
    """De los movimientos de un fichero y los que ya están con su fecha y su importe: (los que entran, [(movimiento del fichero, el que ya
    estaba)])."""
    entran, repetidos = [], []
    for k, g in grupos.items():
        ya, distintos = list(estan.get(k, ())), []
        sobran = max(0, len(g) - len(ya))
        for m in g:
            igual = next((r for r in ya if r["texto"] == m["texto"]), None)
            if igual:
                ya.remove(igual)
                repetidos.append((m, igual))
            else:
                distintos.append(m)
        entran += distintos[:sobran]
        repetidos += zip(distintos[sobran:], ya)
    return entran, repetidos


def _con_otra_fecha(entran, estan, desde, hasta):
    """(Los que entran, [(movimiento del fichero, el que ya estaba)]) de los que iban a entrar, quitando los que ya estaban con otra fecha: hay bancos que unas veces dan la
    de la operación y otras la fecha valor, y el mismo mes entraba dos veces. En una cuenta, el mismo importe con el mismo saldo detrás, a unos días, es el mismo
    movimiento; si alguno no trae el saldo, también, si el que ya estaba es de los días de este fichero (de `desde` a `hasta`) y en él no sale: tendría que salir. Los de los
    cabos, que pueden venir a medias, solo cuando ya se ve que el fichero lleva otras fechas. Cada uno con el más cercano, que un recibo devuelto y vuelto a cobrar también deja
    el mismo saldo."""
    cent, por, suyo, usados = lambda n: round(n * 100), {}, {}, set()
    for r in estan:
        por.setdefault(cent(r["importe"]), []).append(r)
    for orilla in (0, FECHA_VALOR + 1):
        parejas = []
        for n, m in enumerate(entran):
            for r in por.get(cent(m["importe"]), ()):
                sin_saldo = r["saldo"] is None or m.get("saldo") is None
                de_estos_dias = dia(desde) - orilla < dia(r["fecha"]) < dia(hasta) + orilla
                if abs(_dias(m, r)) <= FECHA_VALOR and (de_estos_dias if sin_saldo else cent(m["saldo"]) == cent(r["saldo"])):
                    parejas.append((sin_saldo, abs(_dias(m, r)), n, r["id"], r))
        for *_, n, _, r in sorted(parejas, key=lambda p: p[:4]):
            if n not in suyo and r["id"] not in usados:
                suyo[n] = r
                usados.add(r["id"])
        if sum(entran[n]["fecha"] != r["fecha"] for n, r in suyo.items()) < 2:
            break
    return [m for n, m in enumerate(entran) if n not in suyo], [(entran[n], r) for n, r in suyo.items()]


def _parecido(grupos, estan):
    """De los movimientos de un fichero y los de una cuenta, por día e importe: (cuántos coinciden, cuántos además con el mismo saldo detrás,
    cuántos con otro, si todos dicen lo mismo)."""
    coinciden = por_saldo = con_saldo = por_texto = 0
    for k, g in grupos.items():
        ya = estan.get(k, [])
        coinciden += min(len(g), len(ya))
        suyos, otros = (Counter(round(m["saldo"] * 100) for m in l if m["saldo"] is not None) for l in ([{"saldo": None, **m} for m in g], ya))
        por_saldo += sum((suyos & otros).values())
        con_saldo += min(sum(suyos.values()), sum(otros.values()))
        por_texto += min(len(g), len(ya), sum((Counter(m["texto"] for m in g) & Counter(r["texto"] for r in ya)).values()))
    return coinciden, por_saldo, con_saldo - por_saldo, por_texto == coinciden


def _cotejo(grupos, estan, tramos, desde, hasta):
    """Lo que se sabe de si un fichero (sus movimientos por día, de `desde` a `hasta`) es de una cuenta (`estan`, los suyos por día; `tramos`,
    de cuándo a cuándo va cada uno de sus extractos) por los días que abarcan los dos, donde todo tendría que coincidir: «misma» si coincide
    todo, «otra» si no lo hace ni la mitad de los importes de uno ni de otro, «dudosa» si algo no coincide y «» si no hay con qué decirlo. Se
    cuentan importes distintos: dos cuentas del mismo banco pagan la misma comisión el mismo día de cada mes. El primer día y el último no se
    miran: pueden venir a medias."""
    dias = {(max(desde, a), min(hasta, z)) for a, z in tramos}
    los_dos = [k for k in {*grupos, *estan} if any(a < k[0] < z for a, z in dias)]
    del_fichero, suyos, iguales = ({k[1] for k in los_dos if si(k)} for si in (grupos.__contains__, estan.__contains__, lambda k: k in grupos and k in estan))
    if all(len(grupos.get(k, ())) == len(estan.get(k, ())) for k in los_dos):
        return "misma" if len(iguales) >= 3 else ""
    return "otra" if not iguales or len(iguales) * 2 < min(len(del_fichero), len(suyos)) else "dudosa"


def _cabos(movimientos):
    """(Los movimientos en que empieza cada trozo seguido, en los que acaba): los que llevan delante un saldo que no es el de detrás de ningún
    otro, y al revés. Si no falta nada hay uno de cada. No se mira por qué orden van: muchos bancos dan el día del último al primero."""
    antes, luego = Counter(_antes(m) for m in movimientos), Counter(round(m["saldo"] * 100) for m in movimientos)
    empiezan, acaban, por_fecha = antes - luego, luego - antes, sorted(movimientos, key=lambda m: m["fecha"])
    primeros, ultimos = [], []
    for m in por_fecha:
        if empiezan[_antes(m)] > 0:
            empiezan[_antes(m)] -= 1
            primeros.append(m)
    for m in reversed(por_fecha):
        if acaban[round(m["saldo"] * 100)] > 0:
            acaban[round(m["saldo"] * 100)] -= 1
            ultimos.append(m)
    return primeros or por_fecha[:1], ultimos[::-1] or por_fecha[-1:]  # si acaba con lo mismo con que empezó, no hay ninguno suelto


def _antes(m):
    return round((m["saldo"] - m["importe"]) * 100)


def _al_dia(movimientos):
    """Los de una cuenta, por días (`extracto.al_acabar_el_dia`), si alguno de sus extractos da un solo saldo al día: entonces el de cada movimiento no dice nada. Si no, nada."""
    por = {}
    for m in movimientos:
        por.setdefault(m["extracto"], []).append(m)
    return al_acabar_el_dia(movimientos) if any(any(m["saldo"] is not None for m in l) and al_acabar_el_dia(l) for l in por.values()) else []


def _siguen(nuevos, suyos):
    """Si los movimientos de un fichero van a continuación de los de una cuenta, o justo antes: empiezan con el saldo con que acaban ellos."""
    nuevos, suyos = ([m for m in l if m["saldo"] is not None] for l in ([{"saldo": None, **m} for m in nuevos], suyos))
    if not nuevos or not suyos:
        return False
    (primeros, ultimos), (empiezan, acaban) = _cabos(nuevos), _cabos(suyos)
    desde, hasta = min(m["fecha"] for m in nuevos), max(m["fecha"] for m in nuevos)
    return (len(primeros) == 1 and _antes(primeros[0]) and any(round(m["saldo"] * 100) == _antes(primeros[0]) and m["fecha"] <= desde for m in acaban)
            or len(ultimos) == 1 and round(ultimos[0]["saldo"] * 100) and any(_antes(m) == round(ultimos[0]["saldo"] * 100) and m["fecha"] >= hasta for m in empiezan))


def _cortado(nuevos, suyos):
    """Si un fichero que no sigue a una cuenta (`_siguen`) tendría que hacerlo si fuera suyo: los dos llevan saldo, y el del fichero va de un
    movimiento al otro sin saltos. O falta algo entre medias o es otra cuenta."""
    nuevos = [m for m in nuevos if m.get("saldo") is not None]
    return bool(nuevos) and any(m["saldo"] is not None for m in suyos) and all(len(l) == 1 for l in _cabos(nuevos))


def dicha(d):
    """Cómo se dice lo que alguien decidió de un movimiento: de otra persona, de uno mismo y sin saber de quién (`a_la_vez.quien_y_cuando`)."""
    if (d or {}).get("facturas"):
        return "lo emparejó con su factura", "Lo emparejaste", "Se emparejó"
    if (d or {}).get("cobra"):
        return "dijo qué factura cobra", "Dijiste qué factura cobra", "Se dijo qué factura cobra"
    if es := ENTRADAS.get((d or {}).get("entrada")) or (d or {}).get("no_lleva") and SIN_FACTURA.get(d.get("gasto", "")):
        return f"dijo que es «{es}»", f"Dijiste que es «{es}»", f"Se dijo que es «{es}»"
    if (d or {}).get("rechazadas") and not (d.get("mirar") or d.get("lleva")):
        return "dijo que no es la factura que se proponía", "Dijiste que no es la factura que se proponía", "Se dijo que no es la factura que se proponía"
    return "lo dejó por mirar", "Lo dejaste por mirar", "Se dejó por mirar"


def _suelta(cuenta):
    """Si es una cuenta de la que ningún extracto ha dicho el número."""
    return not cuenta or bool(re.fullmatch(r"otra cuenta \(\d+\)", cuenta))


def _suyo(fichero):
    """Cómo se llama un extracto para una persona: el que mandó el cliente, sin lo que se le pone delante al guardarlo (`portal.Portal.subir`)."""
    return PREFIJO.sub("", fichero or "")


def _nombre(cuenta, ficheros):
    """Cómo se le dice una cuenta a una persona."""
    return ("la de «" + "», «".join(list(dict.fromkeys(map(_suyo, ficheros)))[-2:]) + "»" if _suelta(cuenta)
            else f"la acabada en {cuenta[-4:]}" if re.search(r"\d{6}", cuenta) else f"«{cuenta}»")


class NoEsGasto(ValueError):
    """Se ha dicho que es un gasto del negocio y no lo es. El mensaje es para quien lo ha dicho."""


class Banco:
    visto = None  # lo que tenía delante quien decide (`viendo`)

    def __init__(self, bandeja):
        self.b = bandeja
        with bandeja._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS extractos (id INTEGER PRIMARY KEY AUTOINCREMENT, fichero TEXT, cuenta TEXT, desde TEXT, hasta TEXT)")
            db.execute("""CREATE TABLE IF NOT EXISTS movimientos (id INTEGER PRIMARY KEY AUTOINCREMENT, extracto INTEGER, cuenta TEXT, fecha TEXT, texto TEXT,
                importe REAL, decision TEXT)""")
            db.execute("CREATE TABLE IF NOT EXISTS aparte (que TEXT PRIMARY KEY)")  # id de una factura, o «proveedor:» y su NIF
            if "saldo" not in {r[1] for r in db.execute("PRAGMA table_info(movimientos)")}:
                db.execute("ALTER TABLE movimientos ADD COLUMN saldo REAL")  # el que da el banco tras el movimiento, si lo da
            if "decidido_por" not in {r[1] for r in db.execute("PRAGMA table_info(movimientos)")}:  # cuándo lo decidió una persona y quién, si se sabe
                db.execute("BEGIN IMMEDIATE")  # la puerta y la pantalla abren la misma carpeta a la vez: la segunda espera y ya las encuentra
                for c in ("decidido", "decidido_por"):
                    if c not in {r[1] for r in db.execute("PRAGMA table_info(movimientos)")}:
                        db.execute(f"ALTER TABLE movimientos ADD COLUMN {c} TEXT")
                db.execute("COMMIT")
            if "dice" not in {r[1] for r in db.execute("PRAGMA table_info(extractos)")}:
                db.execute("ALTER TABLE extractos ADD COLUMN dice TEXT")  # la cuenta que pone en el fichero: vacía si no lo dice
            # los movimientos que otro extracto también traía (se pisaban): al quitar el suyo no se van, pasan a ese otro
            db.execute("CREATE TABLE IF NOT EXISTS tambien (movimiento INTEGER, extracto INTEGER)")

    def meter(self, nombre, crudo, misma=None):
        """Añade un extracto. Puede pisarse con otro anterior: lo que ya estaba no se repite.

        Lo que ya estaba se busca en su cuenta. Cuando no se sabe si es la misma (el fichero no dice de qué cuenta es, o no lo decía
        lo que había: un CSV o un Excel sin el IBAN arriba) y hay movimientos con la misma fecha y el mismo importe, se mira si son los
        mismos: lo son si alguno lleva detrás el mismo saldo o, entre dos ficheros sin cuenta, si todos dicen lo mismo. Si no coincide
        nada, es la misma si el saldo con que empieza uno es el que deja el otro, y es otra si los dos traen movimientos de los mismos
        días. Si no se puede saber, no se añade nada y se pregunta (`Duda`); `misma` es la respuesta: True, es la misma cuenta y lo que
        coincide no se repite; el nombre de la cuenta, si puede ser de varias; False, es otra y entra todo. También se pregunta si no coincide
        nada y el saldo del fichero no sigue al de lo que había (`_cortado`). Antes, el mismo extracto en
        Norma 43 y luego en CSV entraba dos veces (y sus gastos, dos veces al 130), dos cuentas sin número se tomaban por una (el cargo de
        una que coincidía con otro de la otra se perdía) y el año en dos ficheros, uno con el número de cuenta y otro sin él, eran dos
        cuentas: en «Tesorería» se sumaban sus dos saldos."""
        cuentas, nuevos, repetidos = leer(crudo), 0, 0
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                for c in cuentas:
                    if c["movimientos"]:
                        entran, estaban = self._meter(db, nombre, c, misma, {x["cuenta"] for x in cuentas if x is not c and x["movimientos"]})
                        nuevos, repetidos = nuevos + entran, repetidos + estaban
                db.execute("COMMIT")
            except BaseException:
                db.rollback()
                raise
        fuera = {"sin_hacer": sum(c.get("sin_hacer", 0) for c in cuentas), "otras": dict(sum((Counter(c.get("otras")) for c in cuentas), Counter())),
                 "notas": [x for c in cuentas for x in c.get("notas", ())]}
        return {"nuevos": nuevos, "repetidos": repetidos, "saltadas": sum(c["saltadas"] for c in cuentas), **{k: v for k, v in fuera.items() if v}}

    def _meter(self, db, nombre, c, misma, del_fichero=frozenset()):
        """Los movimientos de una cuenta de un fichero, que puede traer otras (`del_fichero`). Devuelve (cuántos entran, cuántos ya estaban)."""
        cuenta, grupos = c["cuenta"], _por_dia(c["movimientos"])
        desde, hasta = min(m["fecha"] for m in c["movimientos"]), max(m["fecha"] for m in c["movimientos"])
        # lo que ya hay en su cuenta y en las que podrían ser la suya: las que no dicen cuál son o, si no lo dice él, todas
        todo, extractos = {}, {}
        for r in db.execute("SELECT id, extracto, cuenta, fecha, importe, texto, saldo FROM movimientos ORDER BY id"):
            if r["cuenta"] == cuenta or r["cuenta"] not in del_fichero and (not cuenta or _suelta(r["cuenta"])):
                todo.setdefault(r["cuenta"], []).append(r)
        for r in db.execute("SELECT * FROM extractos ORDER BY id"):
            extractos.setdefault(r["cuenta"], []).append(r)
        hay = {otra: _por_dia(r for r in l if desde <= r["fecha"] <= hasta) for otra, l in todo.items()}
        # lo que no esté ya en su cuenta puede estar en lo que entró sin decir de cuál era
        por_ver = _por_dia(_repartir(grupos, hay.get(cuenta, {}))[0]) if cuenta else grupos
        iguales, visto, cortado = {cuenta} & todo.keys() if cuenta else set(), {}, False
        pueden = set()
        for otra in todo:
            if otra != cuenta or not cuenta:
                n, por_saldo, con_otro, mismo_texto = _parecido(por_ver, hay[otra])
                dicen = _cotejo(por_ver, hay[otra], [(e["desde"], e["hasta"]) for e in extractos.get(otra, ())], desde, hasta)
                # el mismo día, con el mismo importe y el mismo saldo, solo pasa en la misma cuenta. Dos ficheros que no dicen la suya y
                # cuentan lo mismo con las mismas palabras, también
                visto[otra] = n, bool(por_saldo or not n and _siguen(c["movimientos"], todo[otra]) or not con_otro and (
                    dicen == "misma" or not dicen and n and mismo_texto and not cuenta and _suelta(otra)))
                if not visto[otra][1] and dicen != "otra":
                    pueden.add(otra)
        dudosas = {otra for otra in pueden if visto[otra][0]}
        if probadas := {otra for otra, (_, si) in visto.items() if si}:
            iguales |= probadas  # se sabe de qué cuenta es: lo que coincida con otras es de otras
        elif not dudosas:
            de_siempre, dudosas = self._sin_coincidir(cuenta, pueden, cuenta in todo, extractos)
            cortado = not cuenta and any(_cortado(c["movimientos"], todo[otra]) for otra in de_siempre)
            if cortado:  # no es seguro que sea la que se daba por hecha: puede ser cualquiera
                de_siempre, dudosas = set(), pueden
            iguales |= de_siempre
        if not probadas and dudosas:
            if misma is None:  # quien contesta tiene que poder decir cualquiera de las que pueden ser, no solo la que repite algo (una comisión)
                raise self._duda(nombre, cuenta, dudosas if cuenta else pueden, visto, extractos,
                                 {r["extracto"] for otra in dudosas for k in grupos for r in hay[otra].get(k, ())}, cortado)
            if misma is not False:  # «» también es una respuesta: la que no tiene ni nombre
                iguales |= {misma} & todo.keys() if isinstance(misma, str) else dudosas
        # de qué cuenta quedan: la que dice el fichero; si no la dice, la de lo que ya estaba y es lo mismo; si es otra sin número, aparte
        suya = cuenta or max((x for x in iguales if x), key=lambda x: visto[x][0], default="")
        if not suya and "" in todo and "" not in iguales:
            usadas, n = {r[0] for r in db.execute("SELECT DISTINCT cuenta FROM movimientos")}, 2
            while f"otra cuenta ({n})" in usadas:
                n += 1
            suya = f"otra cuenta ({n})"
        for otra in iguales - {suya}:
            if _suelta(otra):  # lo que no decía de qué cuenta era y es de esta: ya se sabe
                db.execute("UPDATE movimientos SET cuenta = ? WHERE cuenta = ?", (suya, otra))
                db.execute("UPDATE extractos SET cuenta = ? WHERE cuenta = ?", (suya, otra))
        estan = {}
        for otra in iguales:
            for k, ya in hay[otra].items():
                estan.setdefault(k, []).extend(ya)
        entran, repetidos = _repartir(grupos, estan)
        suyos = [r for otra in iguales for r in todo[otra]]
        # si van a continuación, y no hay nada de esos días, no puede repetir nada
        if entran and (any(desde < r["fecha"] < hasta for r in suyos) or not any(_siguen(c["movimientos"], todo[otra]) for otra in iguales)):
            ya = {r["id"] for _, r in repetidos}
            entran, con_otra_fecha = _con_otra_fecha(entran, [r for r in suyos if r["id"] not in ya], desde, hasta)
            repetidos += con_otra_fecha
        db.executemany("UPDATE movimientos SET saldo = ? WHERE id = ?",  # el que ya estaba no lo traía: sin él no se sabe con cuánto acaba
                       [(m["saldo"], r["id"]) for m, r in repetidos if r["saldo"] is None and m.get("saldo") is not None])
        if entran:
            i = db.execute("INSERT INTO extractos (fichero, cuenta, desde, hasta, dice) VALUES (?,?,?,?,?)", (nombre[:200], suya, desde, hasta, cuenta)).lastrowid
            db.executemany("INSERT INTO movimientos (extracto, cuenta, fecha, texto, importe, saldo) VALUES (?,?,?,?,?,?)",
                           [(i, suya, m["fecha"], m["texto"], m["importe"], m.get("saldo")) for m in sorted(entran, key=lambda m: m["fecha"])])
            db.executemany("INSERT INTO tambien (movimiento, extracto) VALUES (?,?)", [(r["id"], i) for _, r in repetidos])
        return len(entran), len(repetidos)

    @staticmethod
    def _sin_coincidir(cuenta, pueden, vista, extractos):
        """De qué cuenta es un extracto que no repite nada de lo que hay ni lo sigue: ({la que se da por suya}, {las que podrían serlo, y hay
        que preguntarlo})."""
        if cuenta:  # se pregunta una vez, la primera que se ve ese número
            return set(), set() if vista or not re.search(r"\d{6}", cuenta) else pueden
        sueltas = {otra for otra in pueden if _suelta(otra)}
        if len(sueltas) == 1:
            return sueltas, set()
        if not sueltas:  # lo que ya se contestó de otro fichero que tampoco lo decía
            dichas = [e for otra in pueden for e in extractos.get(otra, ()) if e["dice"] == ""]
            if dichas:
                return {max(dichas, key=lambda e: e["id"])["cuenta"]}, set()
        return set(), {otra for otra in pueden if _suelta(otra) or re.search(r"\d{6}", otra)}

    @staticmethod
    def _duda(nombre, cuenta, dudosas, visto, extractos, de, cortado=False):
        """La pregunta, para quien ha elegido el fichero. `de`: los extractos con los que coincide algo; `cortado`: su saldo no sigue al que había."""
        nombre = _suyo(nombre)
        dichas = [(otra, _nombre(otra, [e["fichero"] for e in extractos.get(otra, ())])) for otra in sorted(dudosas)]
        cuales = " y ".join(d for _, d in dichas)
        if n := sum(visto[otra][0] for otra in dudosas):
            cual = "«" + "», «".join(dict.fromkeys(_suyo(e["fichero"]) for l in extractos.values() for e in l if e["id"] in de)) + "»"
            que = ((f"«{nombre[:80]}» no dice de qué cuenta es, y " if not cuenta else f"Lo que ya estaba de {cual} no decía de qué cuenta era, y ")
                   + (f"{n} de los movimientos de este fichero tienen" if n > 1 else "uno de los movimientos de este fichero tiene")
                   + " la misma fecha y el mismo importe que " + ("otros" if n > 1 else "otro") + " que ya " + ("estaban" if n > 1 else "estaba")
                   + (f" (de {cual})" if not cuenta else "")
                   + (". Si es la misma cuenta, no se repiten; si es otra cuenta, entran todos." if len(dichas) == 1 else
                      ". Di de qué cuenta es: lo que ya esté en esa no se repite."))
        else:
            que = (f"«{nombre[:80]}» no dice de qué cuenta es, y ya hay {'otra' if len(dichas) == 1 else 'otras'}: {cuales}." if not cuenta else
                   f"Lo que ya estaba de {cuales.removeprefix('la de ')} no decía de qué cuenta era, y este fichero es de {_nombre(cuenta, ())}.")
            que += (" Si es la misma cuenta, su saldo es uno solo; si es otra, se suman los dos." if len(dichas) == 1 else
                    " Di cuál es: si es una de ellas, su saldo sigue al de esa; si es otra, se suma.")
            if cortado and len(dichas) == 1:
                que = (f"«{nombre[:80]}» no dice de qué cuenta es, y su saldo no sigue al de lo que ya estaba ({cuales.removeprefix('la de ')}). Si es la misma "
                       "cuenta, faltan los movimientos de en medio; si es otra, se suman sus dos saldos.")
        return Duda(que, dichas)

    def quitar(self, extracto):
        """Quita un extracto con sus movimientos y lo decidido sobre ellos. Los que otro extracto también traía (se pisaban) no se van
        con él: pasan a ese otro, con lo decidido (se iban, y el otro extracto se quedaba con un hueco en sus fechas)."""
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            for r in db.execute("""SELECT t.movimiento, MIN(t.extracto) AS otro FROM tambien t JOIN movimientos m ON m.id = t.movimiento
                    JOIN extractos e ON e.id = t.extracto WHERE m.extracto = ? AND t.extracto != ? GROUP BY t.movimiento""", (extracto, extracto)).fetchall():
                db.execute("UPDATE movimientos SET extracto = ? WHERE id = ?", (r["otro"], r["movimiento"]))
                db.execute("DELETE FROM tambien WHERE movimiento = ? AND extracto = ?", (r["movimiento"], r["otro"]))
            db.execute("DELETE FROM tambien WHERE extracto = ? OR movimiento IN (SELECT id FROM movimientos WHERE extracto = ?)", (extracto, extracto))
            db.execute("DELETE FROM movimientos WHERE extracto = ?", (extracto,))
            hecho = db.execute("DELETE FROM extractos WHERE id = ?", (extracto,)).rowcount
            db.execute("COMMIT")
        if not hecho:
            raise KeyError(extracto)

    def _todo(self):
        with self.b._db() as db:
            movimientos = [{**dict(r), "decision": json.loads(r["decision"] or "null")} for r in db.execute("SELECT * FROM movimientos ORDER BY fecha DESC, id DESC")]
            aparte = {r["que"] for r in db.execute("SELECT que FROM aparte")}
            extractos = [dict(r) for r in db.execute("""SELECT e.*, COUNT(m.id) AS movimientos FROM extractos e LEFT JOIN movimientos m ON m.extracto = e.id
                GROUP BY e.id ORDER BY e.hasta DESC""")]
        todas = self.b.todas() if movimientos else []
        facturas = [{"id": x["id"], "fecha": x["datos"]["fecha"], "nif": solo_codigo_nif(x["datos"]["nif_emisor"]), "nombre": x["datos"]["emisor"],
                     "numero": x["datos"]["numero_factura"], "total": total}
                    for x in todas if x["estado"] in ("sola", "aprobada") and x["datos"]["fecha"] and (total := aduana.por_pagar(x))]
        return movimientos, facturas, aparte, extractos, sum(x["estado"] == "revisar" for x in todas)

    def _como_acaban(self, movimientos, extractos):
        """Los extractos, con el «saldo» en que acaba cada uno y si está «mal», porque sus importes no casan con sus saldos (se añadió cuando no se miraba): con el «signo»
        cambiado, o le «faltan» movimientos."""
        suyos, por_id = {}, {m["id"]: m for m in movimientos}  # los de cada uno, también los que se cuentan en otro porque ya estaban
        for m in movimientos:
            suyos.setdefault(m["extracto"], []).append(m)
        with self.b._db() as db:
            for r in db.execute("SELECT movimiento, extracto FROM tambien"):
                if r["movimiento"] in por_id:
                    suyos.setdefault(r["extracto"], []).append(por_id[r["movimiento"]])
        con = {e: [m for m in l if m["saldo"] is not None] for e, l in suyos.items()}
        mal = lambda l: "" if not no_casan(*saltos(l)) else "signo" if al_contrario(l) else "faltan"
        return [e | {"fichero": _suyo(e["fichero"]), "saldo": _cabos(con[e["id"]])[1][-1]["saldo"] if con.get(e["id"]) else None, "mal": mal(suyos.get(e["id"], ()))} for e in extractos]

    def emparejado(self):
        """({movimientos, facturas, aparte, extractos, por_revisar, emitidas, sale, falta, dichas}) con todo lo guardado: lo que da `emparejar`
        y de dónde sale. Solo para leerlo."""
        def hacer():
            from .fondos import esperados

            movimientos, facturas, aparte, extractos, por_revisar = self._todo()
            emitidas, dichas = self.emitidas(), set()
            sale, falta = emparejar(movimientos, facturas, aparte, emitidas, dichas, esperados(self.b) if movimientos else ())
            return {"movimientos": movimientos, "facturas": facturas, "aparte": aparte, "extractos": extractos, "por_revisar": por_revisar,
                    "emitidas": emitidas, "sale": sale, "falta": falta, "dichas": dichas}
        return self.b.una_vez("banco", hacer)

    def ver(self):
        from . import fondos

        e = self.emparejado()
        movimientos, facturas, aparte, extractos, por_revisar = (e[k] for k in ("movimientos", "facturas", "aparte", "extractos", "por_revisar"))
        emitidas, dichas, sale, falta = e["emitidas"], e["dichas"], e["sale"], e["falta"]
        cobrado = Counter()
        for s in sale.values():
            cobrado.update(s.get("cobra") or {})
        recibos, abonos, con_remesas = self._de_remesas(e)
        # si no queda ninguno por decir, no se hacen esas cuentas
        impuestos = self.impuestos(movimientos) if any(m["importe"] < 0 and parece(m["texto"]) == "impuestos" and sale[m["id"]]["estado"] == "mirar" for m in movimientos if m["id"] in sale) else {}
        impuestos |= {i: s["impuesto"] for i, s in sale.items() if s.get("impuesto")}
        if impuestos:
            from .partidas import consta

            impuestos = {i: x | {"presentado": consta(self.b, x["año"], x["t"], x["clave"])} for i, x in impuestos.items()}
        # una factura solo se echa en falta si el extracto cubre su fecha
        desde, hasta = (min(m["fecha"] for m in movimientos), max(m["fecha"] for m in movimientos)) if movimientos else ("", "")
        fuera = (DE_AUTONOMO if (self.b.hoja(date.today().year).get("datos") or {}).get("forma") == "sociedad" else DE_SOCIEDAD) + (() if con_remesas else (RECIBO_CLIENTE,))
        sale = {i: {k: v for k, v in s.items() if k != "propuesta"} if s.get("propuesta") in fuera and not s.get("como_otro") else s for i, s in sale.items()}  # tampoco se propone
        return {"negocio": self.b.negocio["nombre"], "extractos": self._como_acaban(movimientos, extractos), "por_revisar": por_revisar, "tipos": [[k, v, grupo(k)] for k, v in SIN_FACTURA.items()],
                "clases": [[k, v] for k, v in ENTRADAS.items()], "fuera": list(fuera),  # lo que no se ofrece a este negocio
                "huecos": [self.dicho(h) for h in self.huecos()], "con_fondos": bool(fondos.todo(self.b)), "recibidos": self.recibidos(),
                "cuentas": {c: _nombre(c, [e["fichero"] for e in reversed(extractos) if e["cuenta"] == c]) for c in dict.fromkeys(m["cuenta"] for m in movimientos)},
                "movimientos": [{k: m[k] for k in ("id", "fecha", "texto", "importe", "cuenta")} | sale[m["id"]] | ({"impuesto": impuestos[m["id"]]} if m["id"] in impuestos else {})
                                | ({"recibos": recibos[m["id"]]} if m["id"] in recibos else {}) | ({"abono": abonos[m["id"]]} if m["id"] in abonos else {})
                                | ({"marca": x} if (x := a_la_vez.corta(m["decision"])) else {}) | ({"decidio": m["decidido_por"]} if m["decidido_por"] and sale[m["id"]].get("persona") else {})
                                for m in movimientos if m["id"] in sale],
                "facturas": {f["id"]: f | {"falta": falta[f["id"]], "aparte": f["id"] in aparte} for f in facturas},
                "emitidas": {f["id"]: {k: f[k] for k in ("id", "fecha", "vence", "nombre", "total", "caja", "parte", "escrito", "devengada")} | ({"honorarios": True} if f.get("honorarios") else {}) | {
                    "falta": f["falta"] if f["escrito"] else round(f["falta"] + sum(m[2] for m in f["marcas"] if m[0] in dichas) - cobrado[f["id"]], 2)} for f in emitidas},
                "sin_pago": [f["id"] for f in sorted(facturas, key=lambda f: f["fecha"], reverse=True)
                             if not {f["id"], _proveedor(f)} & aparte and falta[f["id"]] and desde <= f["fecha"] <= hasta],
                "proveedores_aparte": [{"que": _proveedor(f), "nombre": f["nombre"]} for f in {_proveedor(f): f for f in facturas}.values() if _proveedor(f) in aparte]}

    def recibidos(self):
        """Los extractos que ha mandado el cliente por su portal y están sin añadir (`portal.recibidos`)."""
        from .portal import recibidos

        def hacer():
            with self.b._db() as db:
                return recibidos(self.b, {r["fichero"] for r in db.execute("SELECT fichero FROM extractos")})
        return self.b.una_vez("recibidos", hacer)

    def _de_remesas(self, e, solo=None):
        """En la carpeta de un despacho que cobra sus honorarios con remesas (`honorarios`), qué puede ser cada movimiento sin explicar (o ese `solo`): ({cargo: [{factura, remesa,
        nombre, cargo, devuelto, nombra}]}, los recibos que puede haber devuelto el banco, por su importe y sus fechas; {entrada: {remesa, recibos, ya}}, la que puede ser el abono de
        una; si las hay). Si un cargo nombra la factura o al cliente, solo esos, y antes los que ya se han marcado en «Honorarios»; `nombra`: que lo diga, o que diga que es una
        devolución. `e`: lo de `emparejado`."""
        from .honorarios import DEVOLUCION, del_despacho

        h = del_despacho(self.b) if any(f.get("honorarios") for f in e["emitidas"]) else None
        suyos = h.recibos() if h else []
        if not suyos:
            return {}, {}, False

        def por_mirar(m, estado):
            return e["sale"].get(m["id"], {}).get("estado") == estado if solo is None else m["id"] == solo

        dichas = {s["remesa"] for s in e["sale"].values() if s.get("remesa") and not s.get("recibo")}
        abonos = {x["id"]: {"remesa": r, "recibos": sum(y["remesa"] == r and not y["devuelto"] for y in suyos), "ya": next(y["abonada"] for y in suyos if y["remesa"] == r)}
                  for r, x in h.abonos([m for m in reversed(e["movimientos"]) if m["importe"] > 0]).items() if r not in dichas and por_mirar(x, "cobro")}
        sale, dichos, nombres = {}, {(s["recibo"], s["remesa"]) for s in e["sale"].values() if s.get("recibo")}, {f["id"]: f["nombre"] for f in e["emitidas"]}
        if any(r["factura"] not in nombres for r in suyos):  # el de una factura que se anuló también lo puede devolver
            from .emitir import Emision

            nombres = {f["numserie"]: (f.get("destinatario") or {}).get("nombre", "") for f in Emision(self.b).todas()} | nombres
        for m in e["movimientos"]:
            if m["importe"] >= 0 or not por_mirar(m, "mirar"):
                continue
            t, pueden = palabras(m["texto"]), []
            for r in suyos:
                if abs(r["importe"] + m["importe"]) < .005 and 0 <= dia(m["fecha"]) - dia(r["cargo"]) <= DEVOLUCION and (r["factura"], r["remesa"]) not in dichos:
                    nombre = nombres.get(r["factura"], "")
                    pueden.append((2 if sale_el_numero(r["factura"], t) else 1 if nombrado(nombre, t) else 0, r | {"nombre": nombre}))
            mejor = max((n for n, _ in pueden), default=0)
            if pueden:
                sale[m["id"]] = [r | {"nombra": bool(mejor or DEVUELTO.search(" ".join(t)))} for _, r in sorted((x for x in pueden if x[0] == mejor), key=lambda x: (x[1]["devuelto"], x[1]["cargo"]), reverse=True)]
        return sale, abonos, True

    def emitidas(self):
        """Las facturas del negocio cuyo cobro se sigue, con lo que queda de cada una sin contar el banco."""
        from .cobros import facturas

        return self.b.una_vez("emitidas", lambda: facturas(self.b))

    def impuestos(self, movimientos):
        """{id: {«que»: «303 del 3T de 2026», «año», «t», «clave»}} de los cargos que son el pago de una declaración de este negocio, por su importe y sus fechas. Se le dan todos,
        también los ya decididos: así un mismo pago no sale en dos cargos (el alquiler y las nóminas dan lo mismo cada trimestre)."""
        from .partidas import pagos_de_declaraciones

        cargos = [m for m in movimientos if m["importe"] < 0 and (es_impuesto(m["texto"]) or parece(m["texto"]) == "impuestos")]
        return pagos_de_declaraciones(self.b, cargos) if cargos else {}

    def cobradas(self):
        """({número de factura emitida: [(fecha, importe, movimiento)]}, {cobros marcados a mano que el banco ya trae}) de las entradas que
        cobran facturas emitidas (solas o porque lo ha dicho una persona)."""
        e, cobradas = self.emparejado(), {}
        for m in e["movimientos"]:
            for i, n in (e["sale"].get(m["id"], {}).get("cobra") or {}).items():
                cobradas.setdefault(i, []).append((m["fecha"], round(n, 2), m["id"]))
        return {i: sorted(v) for i, v in cobradas.items()}, e["dichas"]

    def cargos(self, año):
        """Los cargos de ese año con lo que se sabe de cada uno: {fecha, texto, importe en positivo, estado, gasto, recibo (de qué factura es el que se devolvió)}."""
        e = self.emparejado()
        sale = e["sale"]
        return [{"fecha": m["fecha"], "texto": m["texto"], "importe": -m["importe"], "estado": sale[m["id"]]["estado"], "gasto": sale[m["id"]].get("gasto", ""), "recibo": sale[m["id"]].get("recibo", "")}
                for m in reversed(e["movimientos"]) if m["id"] in sale and m["importe"] < 0 and m["fecha"][:4] == str(año)]

    def pagos(self):
        """{id de factura: [(fecha, importe pagado)]} de los cargos que pagan facturas (emparejados solos o por una persona)."""
        e, pagos = self.emparejado(), {}
        sale = e["sale"]
        for m in e["movimientos"]:
            if m["importe"] < 0 and sale.get(m["id"], {}).get("estado") == "factura":
                for i, n in sale[m["id"]]["facturas"].items():
                    pagos.setdefault(i, []).append((m["fecha"], round(n, 2)))
        return {i: sorted(v) for i, v in pagos.items()}

    def viendo(self, visto):
        """El mismo banco, para quien decide teniendo delante eso (la `marca` del movimiento; None, sin mirarlo): lo que otra persona haya decidido entretanto
        no se pisa (`a_la_vez.Cambiada`)."""
        b = copy(self)
        b.visto = visto
        return b

    def unir(self, movimiento, ids, con_diferencia=False, enteras=False):
        """Una persona dice qué facturas paga un cargo. Devuelve False si no suman lo mismo y no lo ha dado por bueno: entonces, lo que se pagó se reparte entre ellas, de la
        más antigua a la más nueva, y lo que falte sigue sin pagar; con `enteras`, quedan pagadas todas (un descuento, unos céntimos)."""
        movimientos, facturas, *_ = self._todo()
        m = next((m for m in movimientos if m["id"] == movimiento), None)
        if not m or not ids or not set(ids) <= {f["id"] for f in facturas}:
            raise KeyError(movimiento)
        falta = {f["id"]: f["total"] for f in facturas}
        for x in movimientos:
            if x is not m:
                for i, n in (x["decision"] or {}).get("facturas", {}).items():
                    if i in falta:
                        falta[i] = round(falta[i] - n, 2)
        fecha = {f["id"]: f["fecha"] for f in facturas}
        partes = {i: falta[i] for i in sorted(dict.fromkeys(ids), key=lambda i: (fecha[i], i))}
        if abs(sum(partes.values()) + m["importe"]) > .005:
            if not con_diferencia or not any(partes.values()):  # ya las paga otro cargo: alguien lo ha dicho desde que se abrió la página
                return False
            if len(partes) == 1 and not enteras:  # un pago a cuenta: lo demás sigue pendiente
                i, n = next(iter(partes.items()))
                partes = {i: round(-m["importe"], 2) if abs(m["importe"]) < abs(n) else n}
            elif not enteras and m["importe"] < 0 and sum(partes.values()) > -m["importe"]:  # los abonos se descuentan enteros: con ellos también se paga
                hay = round(-m["importe"] - sum(n for n in partes.values() if n < 0), 2)
                for i, n in partes.items():
                    if n > 0:
                        partes[i] = round(max(0, min(n, hay)), 2)
                        hay = round(hay - partes[i], 2)
                partes = {i: n for i, n in partes.items() if n}
        self._decidir(movimiento, {"facturas": partes})
        return True

    def cobrar(self, movimiento, numseries, con_diferencia=False):
        """Una persona dice qué facturas emitidas cobra una entrada. Devuelve False si no suman lo mismo y no lo ha dado por bueno: entonces,
        lo que entró se reparte entre ellas, de la más antigua a la más nueva, y lo que falte sigue sin cobrar."""
        movimientos, *_ = self._todo()
        m = next((m for m in movimientos if m["id"] == movimiento), None)
        queda = {f["id"]: f for f in self.emitidas()}
        if not m or m["importe"] <= 0 or not numseries or not set(numseries) <= queda.keys():
            raise KeyError(movimiento)
        falta = {i: f["falta"] for i, f in queda.items()}
        for x in movimientos:
            if x is not m:
                for i, n in ((x["decision"] or {}).get("cobra") or {}).items():
                    if i in falta:
                        falta[i] = round(falta[i] - n, 2)
        partes = {i: falta[i] for i in sorted(dict.fromkeys(numseries), key=lambda i: (queda[i]["fecha"], i)) if falta[i] > 0}
        if not partes:
            raise KeyError(movimiento)
        if any(queda[i].get("en_remesa") for i in partes) and self._es_el_abono(m, partes, queda):  # se han buscado una a una las facturas de una remesa: es su abono
            return True
        if abs(sum(partes.values()) - m["importe"]) > .005:
            if not con_diferencia:
                return False
            hay = m["importe"]
            for i, n in partes.items():
                partes[i] = round(max(0, min(n, hay)), 2)
                hay = round(hay - partes[i], 2)
        self._decidir(movimiento, {"entrada": "cliente", "cobra": {i: n for i, n in partes.items() if n}})
        return True

    def _es_el_abono(self, m, partes, emitidas):
        """Si esas facturas ({número: importe}) son las de los recibos de una remesa que abona esa entrada, lo apunta así: los de toda ella (`abono`) o, si el banco los abona por separado,
        esos (`honorarios.abonar_parte`). Marcadas aquí como cobradas una a una, un recibo que el banco devolviera después no se podría decir. Con un solo recibo, o con unos cuantos,
        puede ser también una transferencia: es el abono si lo pone el banco."""
        e, lo_pone = self.emparejado(), bool(DE_REMESA.search(" ".join(palabras(m["texto"]))))
        x = self._de_remesas(e, m["id"])[1].get(m["id"])
        if x and {f["id"] for f in e["emitidas"] if f.get("en_remesa") == x["remesa"]} == {*partes} and (x["recibos"] > 1 or lo_pone):
            self.abono(m["id"], x["remesa"])
            return True
        remesas = {emitidas[i].get("en_remesa") for i in partes}
        if not lo_pone or len(remesas) > 1 or any(m["fecha"] < emitidas[i]["cargo"] for i in partes) or abs(sum(partes.values()) - m["importe"]) > .005:
            return False
        from .honorarios import del_despacho

        self.sin_cambiar(m["id"])
        (remesa,) = remesas
        del_despacho(self.b).abonar_parte(remesa, [*partes], m["fecha"], quien=self.b.quien())
        self._decidir(m["id"], {"entrada": "cliente", "remesa": remesa, "reparto": partes, "parte": True})
        return True

    def entrada(self, movimiento, clase):
        if clase not in ENTRADAS:
            raise ValueError(clase)
        self._decidir(movimiento, {"entrada": clase})

    def entradas(self, año):
        """Las entradas de dinero de ese año: {fecha, texto, importe, clase, cobra (también lo que abona una remesa)}; `clase` vacía si nadie ha dicho qué son."""
        e = self.emparejado()
        sale = e["sale"]
        return [{"fecha": m["fecha"], "texto": m["texto"], "importe": m["importe"], "clase": sale[m["id"]].get("clase", ""), "cobra": sale[m["id"]].get("cobra") or sale[m["id"]].get("reparto") or {}}
                for m in reversed(e["movimientos"]) if m["id"] in sale and m["importe"] > 0 and m["fecha"][:4] == str(año) and sale[m["id"]]["estado"] in ("entrada", "cobro")]

    def saldos(self):
        """[{cuenta, saldo, fecha}] de cada cuenta cuyo extracto trae saldos: el de su último día que lo trae. Ese día puede haber
        varios movimientos: vale el que no es el saldo de antes de otro."""
        with self.b._db() as db:
            filas = [dict(x) for x in db.execute("SELECT cuenta, fecha, importe, saldo FROM movimientos WHERE saldo IS NOT NULL ORDER BY id")]
        sale = []
        for cuenta in dict.fromkeys(x["cuenta"] for x in filas):
            suyas = [x for x in filas if x["cuenta"] == cuenta]
            sale.append({"cuenta": cuenta, "saldo": round(_cabos(suyas)[1][-1]["saldo"], 2), "fecha": max(x["fecha"] for x in suyas)})
        return sale

    def antes_de(self, año):
        """{cuenta: con cuánto empezó ese año}, de las cuentas cuyo extracto trae saldos."""
        with self.b._db() as db:
            filas = [dict(x) for x in db.execute("SELECT id, extracto, cuenta, fecha, importe, saldo FROM movimientos WHERE substr(fecha, 1, 4) = ? ORDER BY fecha, id", (str(año),))]
        sale = {}
        for cuenta in dict.fromkeys(x["cuenta"] for x in filas if x["saldo"] is not None):
            suyas = [x for x in filas if x["cuenta"] == cuenta]
            if al_dia := _al_dia(suyas):
                n = next(n for n, x in enumerate(al_dia) if x[2] is not None)
                sale[cuenta] = round((al_dia[n][2] - sum(x[1] for x in al_dia[:n + 1])) / 100, 2)
                continue
            primero = _cabos([x for x in suyas if x["saldo"] is not None])[0][0]
            # lo que venía delante en un extracto sin saldos también movió la cuenta
            sale[cuenta] = round(_antes(primero) / 100 - sum(x["importe"] for x in suyas if x["saldo"] is None and (x["fecha"], x["id"]) < (primero["fecha"], primero["id"])), 2)
        return sale

    def huecos(self):
        """[{cuenta, desde, hasta, importe}]: dónde faltan movimientos en los extractos de una cuenta. El saldo con que se sigue no es el que quedaba:
        entre esos dos días entró (o salió, en negativo) ese importe y no está."""
        with self.b._db() as db:
            filas = [dict(x) for x in db.execute("SELECT id, extracto, cuenta, fecha, importe, saldo FROM movimientos ORDER BY fecha, id")]
        sale = []
        for cuenta in dict.fromkeys(x["cuenta"] for x in filas if x["saldo"] is not None):
            suyas, por = [x for x in filas if x["cuenta"] == cuenta], {}
            for x in suyas:
                por.setdefault(x["extracto"], []).append(x)
            for l in por.values():  # el que repite todos los días el mismo saldo (el de hoy) no dice el que dejó cada movimiento
                if len({x["fecha"] for x in l}) > 1 and len({x["saldo"] for x in l}) == 1:
                    for x in l:
                        x["saldo"] = None
            if not any(x["saldo"] is not None for x in suyas):
                continue
            if al_dia := _al_dia(suyas):
                el, antes, van = "", None, 0
                for dia_, suma, saldo in al_dia:
                    van += suma
                    if saldo is not None:
                        if antes is not None and saldo - antes - van:
                            sale.append({"cuenta": cuenta, "desde": el, "hasta": dia_, "importe": round((saldo - antes - van) / 100, 2)})
                        el, antes, van = dia_, saldo, 0
                continue
            empiezan, acaban = _cabos([x for x in suyas if x["saldo"] is not None])
            # muchos, y no de días que falten entre un extracto y otro: alguno se leyó mal (cuando no se miraba), y ya se dice en él (`_como_acaban`)
            if len(empiezan) > max(5, len(suyas) // 10) and any(no_casan(*saltos(l)) for l in por.values()):
                continue
            for a, z in zip(acaban, empiezan[1:]):
                desde, hasta = sorted((a["fecha"], z["fecha"]))
                entre = sum(round(x["importe"] * 100) for x in suyas if x["saldo"] is None and desde <= x["fecha"] <= hasta)
                if falta := _antes(z) - round(a["saldo"] * 100) - entre:
                    sale.append({"cuenta": cuenta, "desde": desde, "hasta": hasta, "importe": round(falta / 100, 2)})
        return sale

    @staticmethod
    def dicho(hueco):
        """Un hueco (`huecos`), para una persona."""
        a, z = fecha_escrita(hueco["desde"]), fecha_escrita(hueco["hasta"])
        return (f"entre el {a} y el {z}" if a != z else f"el {a}") + f" el saldo {'sube' if hueco['importe'] > 0 else 'baja'} {eur(abs(hueco['importe']))} más de lo que se ve"

    def saldo(self):
        """(saldo, fecha) de lo que hay en el banco según los extractos que lo traen, o None: la suma del último saldo de cada cuenta
        (con dos cuentas salía el de una sola) y el día del más reciente."""
        suyos = self.saldos()
        return (round(sum(x["saldo"] for x in suyos), 2), max(x["fecha"] for x in suyos)) if suyos else None

    def no_lleva(self, movimiento, gasto=""):
        if gasto not in SIN_FACTURA:
            raise ValueError(gasto)
        cual = {}
        if gasto == "impuestos" or gasto[:1] == "G":
            with self.b._db() as db:
                todos = [dict(r) for r in db.execute("SELECT id, fecha, texto, importe FROM movimientos WHERE importe < 0")]
            m = next((m for m in todos if m["id"] == movimiento), None)
            if m and (es_impuesto(m["texto"]) or parece(m["texto"]) == "impuestos"):
                cual = self.impuestos(todos).get(movimiento, {})
                if gasto != "impuestos" and (cual or es_impuesto(m["texto"])):  # sumarlo al 130 baja lo que se paga de renta sin que toque
                    raise NoEsGasto(f"Ese cargo es el pago de un impuesto ({cual.get('que') or 'modelo ' + es_impuesto(m['texto'])}), y no es un gasto del negocio. "
                                    f"Elige «{SIN_FACTURA['impuestos']}».")
        self._decidir(movimiento, {"no_lleva": True, "gasto": gasto} | ({"impuesto": cual} if cual else {}))

    def recibo(self, movimiento, numserie, remesa):
        """Una persona dice que ese cargo es el recibo de una factura de honorarios, de los de esa remesa, que ha devuelto el banco: la factura vuelve a estar sin cobrar en el despacho,
        si allí no se había marcado ya (`ya`: entonces, al deshacerlo aquí tampoco se quita). `honorarios.NoSe`, si no se puede."""
        from .honorarios import del_despacho

        h, pueden = del_despacho(self.b), self._de_remesas(self.emparejado(), movimiento)[0].get(movimiento, ())
        r = next((r for r in pueden if (r["factura"], r["remesa"]) == (numserie, remesa)), None)
        if not r:
            raise KeyError(movimiento)
        self.sin_cambiar(movimiento)
        if not r["devuelto"]:
            h.devolver(numserie, self.b.quien())
        self._decidir(movimiento, {"no_lleva": True, "gasto": RECIBO_CLIENTE, "recibo": numserie, "remesa": remesa} | ({"ya": True} if r["devuelto"] else {}))

    def abono(self, movimiento, remesa):
        """Una persona dice que esa entrada es el abono de esa remesa de honorarios: en el despacho queda abonada ese día y cobradas sus facturas, si no se había marcado ya."""
        from .honorarios import del_despacho

        e, h = self.emparejado(), del_despacho(self.b)
        x = self._de_remesas(e, movimiento)[1].get(movimiento)
        if not x or x["remesa"] != remesa:
            raise KeyError(movimiento)
        self.sin_cambiar(movimiento)
        m = next(m for m in e["movimientos"] if m["id"] == movimiento)
        if not x["ya"]:
            h.abonar(remesa, m["fecha"], self.b.quien())
        # de quién es cada parte, para la contabilidad y para saber de qué trimestre: con lo que el banco devuelva después ya no saldría
        self._decidir(movimiento, {"entrada": "cliente", "remesa": remesa, "reparto": h.reparto(remesa, m["importe"])} | ({"ya": True} if x["ya"] else {}))

    def deshacer(self, movimiento):
        """Vuelve a quedar por mirar, también si lo había resuelto el programa."""
        e = self.emparejado()
        s = e["sale"][movimiento]
        m = next(m for m in e["movimientos"] if m["id"] == movimiento)
        if (d := m["decision"] or {}).get("remesa") and not d.get("ya"):  # lo que se marcó con él en el despacho (`recibo`, `abono`)
            from .honorarios import del_despacho

            self.sin_cambiar(movimiento)
            h, quien = del_despacho(self.b), self.b.quien()
            if h and d.get("parte"):
                h.abonar_parte(d["remesa"], [*d["reparto"]], "", m["fecha"], quien)
            for r in h.recibos() if h else ():
                if r["remesa"] == d["remesa"] and r["factura"] == d.get("recibo") and r["devuelto"]:
                    h.no_devuelto(d["recibo"], quien)
                elif r["remesa"] == d["remesa"] and not d.get("recibo") and not d.get("parte") and r["abonada"]:
                    h.abonar(d["remesa"], "", quien)
                    break
        antes = (m["decision"] or {}).get("rechazadas", []) + (list(s["facturas"]) if s["estado"] == "factura" and not s["persona"] else [])
        # `mirar`: que no lo vuelva a resolver solo, con otra factura por lo mismo o como otro igual. `lleva`: lo que se aprendió de otros no era verdad
        aprendido = s["estado"] == "no_lleva" and not s["persona"] and not s.get("con")
        self._decidir(movimiento, ({"rechazadas": antes} if antes else {}) | ({"lleva": True} if aprendido else {"mirar": True}))

    def rechazar(self, movimiento, ids):
        """«No es esta»: no se vuelve a proponer para ese cargo."""
        with self.b._db() as db:
            r = db.execute("SELECT decision FROM movimientos WHERE id = ?", (movimiento,)).fetchone()
        if not r:
            raise KeyError(movimiento)
        d = json.loads(r["decision"] or "{}")
        self._decidir(movimiento, d | {"rechazadas": sorted({*d.get("rechazadas", []), *map(str, ids)})})

    def pagada_aparte(self, que, si):
        """En efectivo o desde otra cuenta: no va a salir en el extracto. Vale para una factura o para todo un proveedor."""
        if not que.startswith("proveedor:"):
            self.b.fichero(que)  # que exista
        with self.b._db() as db:
            db.execute("INSERT OR IGNORE INTO aparte VALUES (?)" if si else "DELETE FROM aparte WHERE que = ?", (que,))

    def _decidir(self, movimiento, d):
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if self._ahora(movimiento, db, d) == d and self.visto is not None:
                return  # ya está como se pide
            db.execute("UPDATE movimientos SET decision = ?, decidido = CURRENT_TIMESTAMP, decidido_por = ? WHERE id = ?",
                       (json.dumps(d) if d else None, self.b.persona or None, movimiento))
            db.execute("COMMIT")

    def sin_cambiar(self, movimiento):
        """Que lo decidido de ese movimiento siga siendo lo que tenía delante quien decide (`viendo`): si no, `a_la_vez.Cambiada`."""
        with self.b._db() as db:
            self._ahora(movimiento, db)

    def _ahora(self, movimiento, db, d=...):
        """Lo decidido ahora mismo. `d`: lo que se va a decidir, si se sabe: que otra persona haya dicho eso mismo no estorba."""
        r = db.execute("SELECT decision, decidido, decidido_por FROM movimientos WHERE id = ?", (movimiento,)).fetchone()
        if not r:
            raise KeyError(movimiento)
        ahora = json.loads(r["decision"] or "null")
        if self.visto is not None and self.visto != a_la_vez.corta(ahora) and ahora != d:
            raise a_la_vez.Cambiada(r["decidido_por"], r["decidido"], ahora)
        return ahora
