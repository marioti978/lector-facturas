"""Corregir lo ya presentado.

Lo que se toca de un trimestre marcado como presentado (una venta que faltaba, un importe mal escrito, el tipo de gasto de un proveedor…) se
compara con lo que se presentó, modelo a modelo (`comparar`, que llama `cuentas.preparar`). Cada diferencia dice cómo se arregla («clase»):

- «rectificativa»: el 303, cambie lo que cambie y salga más o menos (art. 74 bis del Reglamento del IVA). Vuelve a llevar todo el periodo, y al
  final entra lo de antes: en la 70, lo que salió a pagar; en la 109, lo que Hacienda ya ha devuelto; y de lo que sale a favor, la parte que se
  había pagado va en la 111 (`del_303`; los ejemplos del Manual de IVA de la AEAT están en las pruebas).
- «complementaria»: el 130, el 131, el 111, el 115 y el 309, si sale a pagar más (art. 122.2 de la Ley General Tributaria y las instrucciones de
  cada uno): todo el trimestre bien, menos lo que ya salió a pagar.
- «nueva»: el 111, el 115 o el 309 que entonces no salía, y por eso no se presentó. Va fuera de plazo, pero es el primero de ese trimestre.
- «solicitud»: el 111, el 115 y el 309, si sale a pagar menos. No hay declaración que lo arregle: se pide a Hacienda que rectifique la presentada
  y devuelva lo que sobra (art. 120.3 de la misma ley; arts. 126 a 129 del RD 1065/2007). Aquí se da el escrito.
- «sola»: el 130 y el 131, si sale a pagar menos. No hace falta presentar nada: el 130 va sumando desde enero y resta lo que se pagó de verdad,
  así que lo de más se descuenta en el siguiente, y la renta resta lo pagado con los dos.

El 349 no lleva casillas que comparar: de él, lo que tenía que haber ido en uno ya presentado y ha llegado después (`del_349`; «349:4T»). Va en una complementaria, solo
con eso, o, si aquel periodo no lo hubo, en el suyo, fuera de plazo («nueva»). Lo que cambia de lo que sí iba se rectifica solo en el siguiente (`intracomunitarias`).

Se va por orden: lo que cambia en un 303 cambia lo que deja a compensar en el siguiente, y un 130 resta lo pagado en los de antes («espera»). Al
darla por presentada (`presentada`), lo que vale de ese trimestre pasa a ser lo de ahora, con sus casillas de siempre (sin las de la
corrección), que es de donde salen el trimestre siguiente, el año y la renta; lo de antes queda en «corregido», y se puede deshacer. Si lo
que se presentó ya llevaba lo que se ha escrito después (se cambió a mano en la sede), no hay nada que corregir: se dice («igual») y vale lo de ahora.

Lo presentado con otro programa no se corrige aquí: no se sabe si lo que falta en la carpeta es un error de entonces. Sin hacer: el 303 de la
declaración anual (2027), el 131 de cada uno de los que forman una comunidad de bienes, la discrepancia de criterio con Hacienda (casilla 108) y
lo que se presentó con un periodo que no era."""

import re
from datetime import date

from . import intracomunitarias as ue
from . import no_periodica
from . import retenciones as ret
from .comprobar import fecha_escrita
from .importes import centimos, iban_valido
from .importes import eur as _eur
from .importes import seguidos
from .libros import RESULTADO, TITULOS_303, titulos_130
from .modulos import TITULOS_131, TITULOS_303S
from .trimestre import mes_de, nombre_periodo, trimestre_de

# en una complementaria: la casilla de lo que ya salió a pagar y la de lo que queda (el resultado)
DEDUCIR = {"130": ("18", "19"), "131": ("14", "15"), "111": ("29", "30"), "115": ("04", "05"), "309": ("23", "24")}
CON_FICHERO = {"rectificativa": "rectificativa", "complementaria": "complementaria", "nueva": "fuera_de_plazo"}  # y cómo se llama
CENTIMO = .005


class NoSePuede(ValueError):
    pass


# ---------------------------------------------------------------- qué ha cambiado


def comparar(año, t, p, meses=None, marcas=None):
    """[{«que», «modelo», «t», «periodo», «de», «era», «es», «cambia», «clase», «espera»…}] de lo presentado de ese año, hasta el trimestre `t`, que
    ahora sale distinto; lo más antiguo, antes. `p`: lo que lleva `cuentas.preparar` (hecho, modelos, 130s, meses_303, gastos, tardios, datos,
    actividad_modulos y participes); `meses`: los 303 mensuales presentados; `marcas`: el 111 y el 115 del 4.º trimestre que se presentaron antes de
    cerrarlo. «que» distingue lo que un modelo tiene repetido en un trimestre: «303:05», «130:<quién>», «309:ue»."""
    from .atribucion import llamarlo

    sale, frena = [], {}
    datos, hecho, de_modulos = p["datos"], p["hecho"], bool(p["actividad_modulos"])

    def mira(q, que, antes, ahora, c, periodo="", de="", **mas):
        modelo, periodo, externo = que.partition(":")[0], periodo or f"{q}T", bool(c.get("externo"))
        if externo and datos["modulos"] and not (de_modulos and datos["md"].get("enero")) and modelo in ("303", "130", "131"):
            return  # recién traído de otro programa: sin sus unidades no hay con qué comparar
        # con otro programa puede faltar aquí lo que venía a compensar: se compara lo del trimestre
        k = "46" if modelo == "303" and externo and not de_modulos else RESULTADO[modelo]
        era, es = round(antes.get(k) or 0, 2), round(ahora.get(k) or 0, 2)
        cambia = [] if externo or modelo != "303" and abs(era - es) <= CENTIMO else _cambia(antes, ahora)
        if abs(era - es) <= CENTIMO and not cambia:
            return
        sin_compensar = False
        if k == "46" and "71" in antes:  # y se dice lo que salió, que es lo que la persona conoce; lo de aquí, con lo mismo a compensar que entonces
            salio_, resto = round(antes["71"], 2), round(era - antes["71"], 2)
            saldria = round(es - (min(resto, max(0, es)) if resto > 0 else resto), 2)
            sin_compensar = abs(salio_ - saldria) <= CENTIMO  # sale lo mismo y lo que cambia es lo que se gasta de lo que venía de antes: lo del trimestre
            era, es = (era, es) if sin_compensar else (salio_, saldria)
        familia = modelo if modelo == "303" else que
        x = {"que": que, "modelo": modelo, "t": q, "periodo": periodo, "de": de, "era": era, "es": es, "sin_compensar": sin_compensar, "cambia": cambia, "antes": antes, "ahora": ahora,
             "clase": "externo" if externo else _clase(modelo, era, es, antes), "espera": "" if externo else frena.get(familia, ""),
             # lo que un 303 deja a compensar en el siguiente, si ahora es otra cosa: (era, es)
             "pasa": (_pasa(antes), _pasa(ahora)) if modelo == "303" and not externo and abs(_pasa(antes) - _pasa(ahora)) > CENTIMO else None,
             "hechas": [y for y in c.get("corregido") or () if y["que"] == que], "preparada": (c.get("por_presentar") or {}).get(que) or {},
             "sin_fichero": "", "aparte": False, "tarde": (), **mas}
        # lo que cambia en este cambia también los siguientes: hay que ir por orden
        if x["pasa"] or x["clase"] == "complementaria" and modelo == "130" and not getattr(ahora, "agraria", False):
            frena.setdefault(familia, dicho(x))
        sale.append(x)

    def tardias_de(meses_):  # las que llegaron con el año presentado y van en ese 303 (`tardias.en_su_303`)
        return tuple(sorted({y["id"] for y in p["gastos"] if y.get("en_el_suyo") and mes_de(y) in meses_}))

    for q, c in sorted(hecho.items()):
        if q > t:
            continue
        iva, irpf = p["modelos"][q - 1]
        # sin casillas: dado por presentado sin su justificante (`presentados.marcar`). Un pago a cuenta de la declaración anual (`iva_anual`) no se
        # presenta: lo cobra Hacienda
        if c.get("303") and not p["meses_303"] and not (datos["anual"] and q < 4):
            mira(q, "303", c["303"], iva, c, tarde=tardias_de((3 * q - 2, 3 * q - 1, 3 * q)), sin_fichero=(
                "Ese trimestre se marcó con el IVA en declaración anual, y ahora en «Datos del año» hay otro régimen: si es el de ahora, quita la marca de presentado y "
                "presenta su 303." if not datos["anual"] and {"pago", "pagos"} & set(c["303"]) else
                "Con la declaración anual del IVA, el programa todavía no hace el fichero del 303: corrígelo en la sede." if datos["anual"] else
                "Con el régimen de IVA que hay ahora en «Datos del año» no se presenta el 303: mira si es el que había en ese trimestre." if datos["sin_303"] else ""))
        if c.get("130") and not datos["sociedad"]:
            mira(q, "131" if de_modulos else "130", c["130"], irpf, c, sin_fichero="En una comunidad de bienes cada uno corrige el suyo, con su parte: aquí no se "
                 "prepara, hazlo en la sede." if de_modulos and datos["atribucion"] else "")
        for x in p["participes"]:
            era, es = (c.get("participes") or {}).get(x["clave"]), p["130s"].get(x["clave"], {}).get(q)
            if era and es:
                mira(q, f"130:{x['clave']}", era, es, c, de=llamarlo(x))
        for modelo, hacer in RETENCIONES:
            if c.get(modelo):
                mira(q, modelo, c[modelo], hacer(q, p["gastos"]), c)
        if "309" in c:
            ahora, tarde = no_periodica.con_lo_tardio(q, p["gastos"] + p["tardios"], datos)
            ahora = {m.hecho: m for m in ahora}
            for hecho_, (_, que_es) in no_periodica.HECHOS.items():
                antes, m = c["309"].get(hecho_) or {}, ahora.get(hecho_) or {}
                if max(antes.get("24", 0), m.get("24", 0)) > 0:  # el negativo no se presenta
                    mira(q, f"309:{hecho_}", antes, m, c, de=que_es, tarde=tuple(sorted({y["id"] for y in tarde if no_periodica.de_que(y) == hecho_})))
    for periodo, de, m in p["meses_303"] or ():  # con el SII, cada mes el suyo
        if (c := (meses or {}).get(periodo)) and c.get("303"):
            mira((de[0] - 1) // 3 + 1, f"303:{periodo}", c["303"], m, c, periodo=periodo, tarde=tardias_de(de))
    if t == 4 and 4 not in hecho:
        for modelo, hacer in RETENCIONES:
            if isinstance(c := (marcas or {}).get(f"{modelo} 4T"), dict):
                mira(4, modelo, c["casillas"], hacer(4, p["gastos"]), c, aparte=True)
    return sale


RETENCIONES = (("111", ret.modelo_111), ("115", ret.modelo_115))


def _cambia(antes, ahora):
    """[(casilla, era, es)] de las que no dicen lo mismo. Las que van con letra (las cuentas del 303 de módulos), si constan las dos."""
    cuales = [*sorted({k for k in (*antes, *ahora) if re.fullmatch(r"\d+", k)}, key=int), *(k for k in ahora if re.fullmatch("[A-Z]", k) and k in antes)]
    return [(k, era, es) for k in cuales if abs((era := round(antes.get(k) or 0, 2)) - (es := round(ahora.get(k) or 0, 2))) > CENTIMO]


def _clase(modelo, era, es, antes):
    if modelo == "303":
        return "rectificativa"
    mas = max(0, es) - max(0, era) > CENTIMO
    if modelo in ("130", "131"):
        return "complementaria" if mas else "sola"
    # el 111 y el 115 sin nadie a quien se retenga, y el 309 que no sale a pagar, no se presentan: no hay nada que complementar
    if not any(antes.values()) or modelo == "309" and era <= 0:
        return "nueva"
    return "complementaria" if mas else "solicitud"


def a_favor(c):
    """Lo que queda a favor en un 303: lo que venía de antes y no se ha usado y lo negativo suyo."""
    return round((c.get("87") or 0) + max(0, -(c.get("71") or 0)), 2)


def _pasa(c):
    """Lo que un 303 deja a compensar en el siguiente: nada, si se pide su devolución."""
    return 0 if c.get("73") else a_favor(c)


def dicho(x):
    """Qué declaración es: «303 del 1.º trimestre», «303 de enero», «130 del 1.º trimestre (Ana Pérez)»."""
    return f"{x['modelo']} {'del' if x['periodo'].endswith('T') else 'de'} {nombre_periodo(x['periodo'])}" + (f" ({x['de']})" if x["de"] else "")


def _suena(x):
    """Si hay que decirlo también fuera de su trimestre: hay algo que presentar y cambia lo que se paga, en ese periodo o en los siguientes, o falta un IVA que declara quien
    compra, que hay que declarar aunque se reste al lado (no hacerlo tiene su sanción: art. 170.Dos.4.º de la Ley del IVA)."""
    return x["clase"] not in ("externo", "sola") and (abs(x["era"] - x["es"]) > CENTIMO or bool(x["pasa"] or x["tarde"]))


def cuanto(x):
    """«262,00 € presentado, 114,00 € ahora», o lo que cambia si lo que sale es lo mismo."""
    n = len(x["tarde"])
    return (f"no se presentó; {_eur(x['es'])} ahora" if x["clase"] == "nueva" else
            f"{_eur(x['era'])} presentado, {_eur(x['es'])} ahora" if abs(x["era"] - x["es"]) > CENTIMO else
            f"dejaba a compensar {_eur(x['pasa'][0])}, y ahora {_eur(x['pasa'][1])}" if x["pasa"] else
            f"le falta{'n' * (n > 1)} {'una compra en la' if n == 1 else f'{n} compras en las'} que el IVA lo declaras tú, y sale lo mismo" if n else "")


def avisos(lista, t, hecho):
    """[(gravedad, texto)] para el trimestre `t`, de lo de `comparar`. Lo de las compras que llegan tarde al 309 lo dice `no_periodica.avisos`, y lo
    presentado con otro programa, `presentados.avisos`."""
    a = [("antes", texto) for _, texto in dichos([x for x in lista if _suena(x) and not (x["tarde"] and x["modelo"] == "309")])]
    for x in lista:
        if x["clase"] == "sola" and t in (x["t"], max(hecho, default=0) + 1) and x["era"] > CENTIMO:
            a.append(("ojo", f"El {dicho(x)} ya se presentó y ahora sale menor: {_eur(x['era'])} presentado, {_eur(x['es'])} ahora. No hace falta presentar nada: " + _sola(x)))
    return a


_COMO = {"rectificativa": "se corrige con una autoliquidación rectificativa", "complementaria": "se corrige con una complementaria",
         "nueva": "se presenta fuera de plazo", "solicitud": "se pide a Hacienda que lo rectifique y devuelva lo que sobra"}


def cual(x):
    """«el 303 (262,00 € presentado, 114,00 € ahora)», sin decir de qué trimestre."""
    que = f"el {x['modelo']}" + ("" if x["periodo"].endswith("T") else f" de {nombre_periodo(x['periodo'])}") + (f" de {x['de']}" if x["de"] else "")
    return que + (f" ({cuanto(x)})" if cuanto(x) else "")


def dichos(lista, año=""):
    """[(trimestre, texto)] de lo que hay que corregir: una frase por trimestre, con todo lo suyo. `año`: si no es el que se está viendo."""
    sale, de = [], f" de {año}" if año else ""
    for q in sorted({x["t"] for x in lista}):
        suyas = [x for x in lista if x["t"] == q]
        x, como, tocado = suyas[0], "se corrigen una a una", "Algo se ha tocado después. Si lo de ahora es lo bueno, "
        if len(suyas) > 1:
            dice = f"Del {nombre_periodo(f'{q}T')}{de}, ya presentado, ahora no salen igual {seguidos([cual(x) for x in suyas])}. "
        else:
            como = f"se corrige después del {x['espera']}, que cambia lo de este" if x["espera"] else _COMO[x["clase"]]
            dice = (f"El {dicho(x)}{de} no se presentó y ahora sale a pagar: {_eur(x['es'])}. " if x["clase"] == "nueva" else
                    f"El {dicho(x)}{de} ya se presentó y ahora sale distinto: {_eur(x['era'])} presentado, {_eur(x['es'])} ahora. " if abs(x["era"] - x["es"]) > CENTIMO else
                    f"El {dicho(x)}{de} ya se presentó y ahora deja a compensar otra cantidad: {_eur(x['pasa'][0])} presentado, {_eur(x['pasa'][1])} ahora. " if x["pasa"] else
                    f"Al {dicho(x)}{de}, ya presentado, {cuanto(x)}. ")
            if dice.startswith("Al "):  # nadie ha tocado nada: ha llegado después
                como, tocado = como[0].upper() + como[1:], ""
        sale.append((q, f"{dice}{tocado}{como}: en el {q}T{de}, en «Corregir lo presentado»."))
    return sale


def enlace(año, t):
    return f"/trimestre#{año}/{t}/corregir"


_AQUI = re.compile(r"en el (\d)T(?: de (\d{4}))?, en «Corregir lo presentado»")


def en_que_trimestre(aviso):
    """El trimestre en que se corrige lo que dice ese aviso, o 0 si no es de estos (en la pantalla lo hace `trimestre.js`)."""
    return int(m[1]) if (m := _AQUI.search(aviso)) else 0


def enlace_del_aviso(aviso, año):
    """A dónde lleva uno de esos. `año`: el del trimestre que lo dice, si él no nombra otro."""
    m = _AQUI.search(aviso)
    return enlace(int(m[2] or año), int(m[1]))


_SOLA = {"130": "el 130 va sumando desde enero, y lo que se pagó de más se descuenta en el siguiente del año o, si no queda ninguno, en la renta.",
         "131": "la renta del año resta lo que se ha pagado de verdad. Si no quieres esperar, se puede pedir a Hacienda que lo rectifique y lo devuelva."}


def _sola(x):
    return _SOLA["131" if getattr(x["ahora"], "agraria", False) else x["modelo"]]  # el de la agricultura va por trimestres: nada se descuenta en el siguiente


def de_estos_años(b, hoy):
    """{año: [lo de `pendientes`]} de este año y del anterior, sin los que no tienen nada."""
    from .trimestre import AÑOS

    return {año: x for año in (hoy.year - 1, hoy.year) if año in AÑOS and (x := pendientes(b, año))}


def pendientes(b, año):
    """Lo de ese año que hay que corregir y cambia lo que se paga (`comparar`), hasta el primer trimestre sin presentar."""
    from .cuentas import mirar

    hecho, marcas = b.cierres.get(año) or {}, b.otros_presentados.get(año) or {}
    con_marca = any(isinstance(marcas.get(f"{m} 4T"), dict) for m, _ in RETENCIONES)
    if not con_marca and not b.meses_303.get(año) and all(c.get("externo") for c in hecho.values()):
        return []
    return [x for x in mirar(b, año, 4 if con_marca else min(4, max(hecho, default=0) + 1))["por_corregir"] if _suena(x)]


def del_349(b, año, t, p):
    """[lo que hay que presentar] de los 349 de ese trimestre, ya cerrado (`cuentas.preparar`, en `p`): como lo de `comparar`, con la declaración a la que le falta
    («foto») y lo que le falta («lineas»), sin lo que solo tiene un modelo con importes."""
    c, sale = p["hecho"].get(t) or {}, {}
    for foto, hubo, quien, linea in p["faltan_349"] if c and not c.get("externo") else ():
        if trimestre_de(foto["periodo"]) == t:
            que = f"349:{foto['periodo']}"
            sale.setdefault(que, {"que": que, "modelo": "349", "t": t, "periodo": foto["periodo"], "de": "", "clase": "complementaria" if hubo else "nueva", "foto": foto, "lineas": [],
                                  "hechas": [y for y in c.get("corregido") or () if y["que"] == que], "preparada": (c.get("por_presentar") or {}).get(que) or {},
                                  "aparte": False})["lineas"].append((quien, linea))
    return list(sale.values())


def faltan_349(b, hoy):
    """[(año, trimestre, «349 del 4.º trimestre»)] de los de este año y el anterior, para «Inicio»."""
    from .cuentas import mirar
    from .trimestre import AÑOS

    años = [a for a in (hoy.year - 1, hoy.year) if a in AÑOS and b.cierres.get(a)]
    return [(a, t, dicho(x)) for a in años for t in sorted(b.cierres[a]) for x in del_349(b, a, t, mirar(b, a, max(b.cierres[a])))]


# ---------------------------------------------------------------- cómo se corrige


def con_efectos(versiones):
    """(casilla 70, casilla 109) de una rectificativa: lo que salió a pagar o lo que Hacienda ya ha devuelto con la última declaración que tiene efectos.
    La que pidió una devolución que no ha llegado no los tiene: su procedimiento termina con la nueva (art. 74 bis.4 del Reglamento del IVA).
    `versiones`: las presentadas de ese periodo, de la primera a la última, cada una con su 69, su 73 y su 111 y si se ha «devuelta»."""
    for v in reversed(versiones):
        if (v["73"] or v["111"]) and not v["devuelta"]:
            continue
        # lo negativo que se dejó a compensar no es una devolución: las dos, en blanco
        return (v["69"], 0) if v["69"] > 0 else (0, round(-v["69"], 2) if v["73"] else 0)
    return 0, 0


def del_303(c, versiones):
    """Las casillas del final de una rectificativa: {«69», «70», «109», «71», «111», «72», «73»}. `c`: las del 303 de siempre, con lo de ahora."""
    sale = {"69": round(c.get("71") or 0, 2)}
    sale["70"], sale["109"] = con_efectos(versiones)
    sale["71"] = round(sale["69"] - sale["70"] + sale["109"], 2)
    a_favor = max(0, round(-sale["71"], 2))
    sale["111"] = min(sale["70"], a_favor)  # lo que se había pagado se devuelve; el resto se compensa o, al acabar el año, se puede pedir
    resto = round(a_favor - sale["111"], 2)
    return sale | {"72": 0 if c.get("73") else resto, "73": resto if c.get("73") else 0}


def _versiones(x, devuelta):
    """Las declaraciones de ese periodo ya presentadas (`con_efectos`). `devuelta`: si ha llegado la devolución que pidió la última."""
    def primera(c):
        return {"69": round(c.get("71") or 0, 2), "73": c.get("73") or 0, "111": 0, "devuelta": False}

    valia = [*(y["antes"] for y in x["hechas"]), x["antes"]]  # lo que valía antes de cada corrección, y lo de ahora
    sale = [primera(valia[0])]
    for y, queda in zip(x["hechas"], valia[1:]):
        if y["clase"] == "igual":  # la última que se presentó ya decía eso
            de_antes = sale[:-1]
            sale[-1] = {k: v for k, v in del_303(queda, de_antes).items() if k in ("69", "73", "111")} | {"devuelta": False} if de_antes else primera(queda)
        else:
            sale[-1]["devuelta"] = y["devuelta"]
            sale.append({k: y[k] for k in ("69", "73", "111")} | {"devuelta": False})
    sale[-1]["devuelta"] = bool(devuelta)
    return sale


def _pidio_devolucion(x):
    return x["modelo"] == "303" and bool((v := _versiones(x, False)[-1])["73"] or v["111"])


def ultimo_dia(año, x):
    """Hasta cuándo se podía presentar en su plazo."""
    from .resumen import plazo_303_mensual
    from .tesoreria import plazo

    return plazo(año, x["t"], x["modelo"]) if x["periodo"].endswith("T") else plazo_303_mensual(año, int(x["periodo"]))


def _domiciliada(año, x, hoy):
    """Si puede que lo presentado esté todavía por cobrar en la cuenta del negocio: entonces la rectificativa que sale menor cambia ese cargo."""
    from .resumen import para_domiciliar

    return x["modelo"] == "303" and not x["hechas"] and x["era"] > x["es"] and x["era"] > 0 and hoy <= para_domiciliar(ultimo_dia(año, x))


def recargo(importe, ultimo, hoy):
    """Lo que Hacienda pide después por pagar algo tarde sin que lo haya reclamado (art. 27 de la Ley General Tributaria): el 1 % y otro 1 % por cada mes
    completo de retraso; desde los doce meses, el 15 % e intereses. Con una cuarta parte menos, si se paga a tiempo. None, si no toca."""
    if importe <= CENTIMO or hoy <= ultimo:
        return None
    meses = 12 * (hoy.year - ultimo.year) + hoy.month - ultimo.month - (hoy.day <= ultimo.day)
    pct = 15 if meses >= 12 else 1 + meses
    todo = centimos(importe * pct / 100)
    return {"pct": pct, "importe": todo, "reducido": centimos(todo * .75), "intereses": meses >= 12}


DE_IMPRESO = {"130": "134", "115": "116", "309": "312"}  # el formulario admite también los números que empiezan así


def control(doce):
    """La última cifra de un número de justificante, que sale de las doce de antes. No lo dice ninguna norma: así son los de verdad que se han podido mirar (los 38
    de las autoliquidaciones de un negocio), y los formularios del 111, el 115, el 130 y el 309 rechazan el que lleva otra (ServaliDos, 23-dic-2026)."""
    return str(-int(doce) % 7)


def ultima(x):
    """El día de la última corrección que fue otra declaración, que es la que se corrige ahora; «» si sigue siendo la primera."""
    return next((y["dia"] for y in reversed(x["hechas"]) if y["clase"] in CON_FICHERO), "")


YA_CORREGIDA = "ese es el de una que ya se corrigió"


def numero_malo(modelo, numero, ya=()):
    """Por qué no es ese el número de justificante de un `modelo` ya presentado; «» si lo es. `ya`: los de las que se han corregido con otra."""
    if numero in ya:
        return f"{YA_CORREGIDA}; hace falta el de la última que se presentó"
    if len(numero) != 13 or not numero.isdigit() or numero[:3] not in (modelo, DE_IMPRESO.get(modelo)):
        return f"son 13 cifras y empieza por {modelo}"
    return "" if control(numero[:12]) == numero[12] else "alguna cifra está mal copiada (la última es de control y no cuadra con las demás)"


def resolver(año, x, respuestas=None, hoy=None):
    """Lo que lleva la corrección `x` con lo que ha contestado una persona («justificante», «devuelta», «iban», «domiciliada»): {«casillas»: [(número, qué es,
    importe)], «pagar», «devolver», «compensar», «recargo», «cuenta» (si hace falta una), «falta»: [lo que queda por decir], «corrige»: para
    `ficheros_aeat`}."""
    r, hoy = respuestas or {}, hoy or date.today()
    justificante, iban = re.sub(r"\D", "", str(r.get("justificante") or "")), re.sub(r"\s", "", str(r.get("iban") or "")).upper()
    modelo, falta, corrige = x["modelo"], [], {"justificante": justificante}
    sale = {"pagar": 0, "devolver": 0, "compensar": 0, "cuenta": False}
    if x["clase"] == "rectificativa":
        pregunta = _pidio_devolucion(x)
        if pregunta and not isinstance(r.get("devuelta"), bool):
            falta.append("si Hacienda ya ha devuelto lo que pediste")
        versiones, domiciliada = _versiones(x, r.get("devuelta") is True), r.get("domiciliada") is True and _domiciliada(año, x, hoy)
        if anula := domiciliada and año >= 2027:  # hasta 2026 el cargo cambia de importe; desde 2027 se da de baja y se paga entero lo de ahora
            corrige["anula"] = versiones[-1]["69"]
        c = del_303(x["ahora"], [] if anula else versiones)
        sale |= {"pagar": max(0, c["71"]), "devolver": 0 if domiciliada else round(c["111"] + c["73"], 2), "compensar": c["72"]}
        sale["cuenta"] = sale["devolver"] > 0
        sale["casillas"] = [(k, texto, c[k]) for k, texto in _DE_RECTIFICATIVA if c[k] or k in ("69", "71")]
        corrige |= c | {"domiciliada": domiciliada, "iban": iban if sale["cuenta"] else "", "devuelta": r.get("devuelta") is True if pregunta else False}
    elif x["clase"] in ("complementaria", "nueva"):
        antes, (de_antes, final) = max(0, x["era"]), DEDUCIR[modelo]
        sale["pagar"] = round(x["es"] - antes, 2)
        sale["casillas"] = [(de_antes, "Lo que ya salió a pagar", antes), (final, "Lo que queda por pagar", sale["pagar"])] if x["clase"] == "complementaria" else [
            (final, "Resultado: a pagar", sale["pagar"])]
        corrige |= {"antes": antes, "sale": sale["pagar"]}
    else:
        sale["devolver"] = round(max(0, x["era"]) - max(0, x["es"]), 2) if x["clase"] == "solicitud" else 0
        sale["cuenta"], sale["casillas"] = sale["devolver"] > 0, []
    ya = {y["justificante"] for y in x["hechas"] if y["clase"] in CON_FICHERO and y["justificante"]}
    if x["clase"] in ("rectificativa", "complementaria", "solicitud") and (malo := numero_malo(modelo, justificante, ya)):
        falta.insert(0, f"el número de justificante de lo que presentaste: {malo}")
    if sale["cuenta"] and not iban_valido(iban):
        falta.append("la cuenta (IBAN) para la devolución")
    return sale | {"falta": falta, "corrige": corrige, "recargo": recargo(sale["pagar"], ultimo_dia(año, x), hoy)}


_DE_RECTIFICATIVA = (("69", "Resultado de todo el periodo, con lo de ahora"), ("70", "Lo que salió a pagar en lo presentado"), ("109", "Lo que Hacienda ya ha devuelto"),
                     ("71", "Resultado de la rectificativa"), ("111", "De lo que sale a favor, lo que se había pagado: se devuelve"),
                     ("72", "El resto queda a compensar en los siguientes"), ("73", "El resto, a devolver"))


# ---------------------------------------------------------------- el fichero para la sede, y darla por presentada


def _del_año_pasado(b, año):
    """El 303 del año anterior que está por corregir y cambia lo que llega a este, si lo hay: va antes."""
    from .trimestre import AÑOS

    x = next((x for x in pendientes(b, año - 1) if x["pasa"]), None) if año - 1 in AÑOS else None
    return f"{dicho(x)} de {año - 1}" if x else ""


def _hallar(b, año, t, que, clases=CON_FICHERO | {"solicitud": ""}):
    """Lo que hay que corregir de ese trimestre."""
    from .cuentas import preparar

    x = next((x for x in preparar(b, año, t)["por_corregir"] if (x["t"], x["que"]) == (t, que) and x["clase"] in clases), None)
    if x is None:
        raise NoSePuede("Eso ya no hay que corregirlo: con lo que hay ahora sale lo mismo que se presentó. Recarga la página.")
    if espera := x["espera"] or x["modelo"] == "303" and _del_año_pasado(b, año):
        raise NoSePuede(f"Corrige antes el {espera}: cambia lo que llega a este.")
    return x


def ruta(b, año, x):
    """El fichero para la sede. Con otro nombre que el del trimestre, para que no se confundan."""
    if x["modelo"] == "349":
        return b.carpeta / "trimestres" / f"{año}_{x['periodo']}_{CON_FICHERO[x['clase']]}.349"
    quien = x["que"].partition(":")[2]
    cola = "" if quien in ("", x["periodo"]) else "_" + re.sub(r"\W", "", quien)
    return b.carpeta / "trimestres" / f"{año}_{x['periodo']}_{CON_FICHERO[x['clase']]}_{x['modelo']}{cola}.txt"


def fichero(b, año, t, que, respuestas=None, hoy=None):
    """Escribe el fichero de la corrección, para importarlo en la sede: (ruta, lo de `resolver`). Lo contestado se guarda con lo presentado («por_presentar») hasta que se marca:
    el número escrito para el fichero se perdía al recargar la página, y la corrección quedaba apuntada sin él."""
    from . import cuentas, ficheros_aeat, privado
    from .bandeja import carpeta_privada

    if que.startswith("349"):
        return _fichero_349(b, año, t, que, respuestas)
    x = _hallar(b, año, t, que)
    if x["clase"] not in CON_FICHERO or x["sin_fichero"]:
        raise NoSePuede(x["sin_fichero"] or "Para esto no hay fichero: se pide a Hacienda que lo rectifique.")
    r = resolver(año, x, respuestas, hoy)
    if r["falta"]:
        raise NoSePuede("Falta " + "; ".join(r["falta"]) + ".")
    textos, problemas, _ = ficheros_aeat._hacer(b, año, t, {"solo": que, "corrige": r["corrige"] if x["clase"] != "nueva" else None})
    if que not in textos:
        raise NoSePuede("No se puede hacer el fichero. " + " ".join(problemas))
    f = ruta(b, año, x)
    carpeta_privada(f.parent)
    privado.sustituir(f, textos[que].encode("iso-8859-15"))
    _preparada(b, año, t, x, respuestas)
    return f, r


def _preparada(b, año, t, x, respuestas):
    from . import cuentas

    with cuentas._turno, b.turno():
        c, guardar = _abrir(b, año, t, x)
        c.setdefault("por_presentar", {})[x["que"]] = {k: v for k in ("justificante", "devuelta", "iban", "domiciliada") if (v := (respuestas or {}).get(k)) not in (None, "")}
        guardar()


def _hallar_349(b, año, t, que):
    from .cuentas import preparar

    if x := next((x for x in del_349(b, año, t, preparar(b, año, t)) if x["que"] == que), None):
        return x
    raise NoSePuede("A ese 349 ya no le falta nada. Recarga la página.")


def _anterior_349(x, respuestas):
    """El número del 349 que ya se presentó, que pide la complementaria."""
    n = re.sub(r"\D", "", str((respuestas or {}).get("justificante") or ""))
    if n in {y["justificante"] for y in x["hechas"] if y["justificante"]}:
        raise NoSePuede("Ese es el número de uno al que ya se le añadió otro: hace falta el del último que se presentó.")
    if len(n) != 13 or not n.startswith("349"):
        raise NoSePuede("Falta el número de justificante del 349 que se presentó: son 13 cifras y empieza por 349.")
    return n


def _fichero_349(b, año, t, que, respuestas):
    """El fichero de lo que falta de un 349, y lo que sale (`resolver`): nada que pagar."""
    from . import privado
    from .bandeja import carpeta_privada
    from .cuentas import _declarante
    from .version import Caducada, comprobar

    try:
        comprobar()
    except Caducada as e:
        raise NoSePuede(str(e)) from None
    x, quien = _hallar_349(b, año, t, que), _declarante(b)
    anterior = _anterior_349(x, respuestas) if x["clase"] == "complementaria" else ""
    m = ue.solo_con(x["lineas"], x["foto"]["meses"])
    if mal := ue.errores_349(quien, m):
        raise NoSePuede("No se puede hacer el fichero. " + " ".join(mal))
    f = ruta(b, año, x)
    carpeta_privada(f.parent)
    orden = 1 + bool(anterior) + sum(y["clase"] == "complementaria" for y in x["hechas"])
    privado.sustituir(f, ue.fichero_349(año, t, quien, m, x["periodo"], "X" if len(m.meses) == 2 else "", anterior, orden))
    _preparada(b, año, t, x, respuestas)
    return f, dict(_NADA)


_NADA = {"pagar": 0, "devolver": 0, "compensar": 0, "cuenta": False, "casillas": [], "recargo": None}


def de_mas(b, año, t):
    """Los ficheros de correcciones de ese trimestre que ya no tocan: lo que se iba a corregir ha vuelto a como se presentó, o se ha deshecho."""
    from .cuentas import mirar

    p, suyas = mirar(b, año, t), []
    otra = ((p["hecho"].get(t) or {}).get("por_presentar") or {})
    for y in _hechas(b, año, t, p):
        if y["que"] in otra:  # encima del suyo se preparó otra: si ya no hace falta, ese fichero no es el que se presentó
            continue
        modelo, _, resto = y["que"].partition(":")
        suyas.append({"que": y["que"], "modelo": modelo, "clase": y["clase"], "periodo": resto if modelo in ("303", "349") and resto else f"{t}T"})
    valen = {ruta(b, año, x) for x in [*p["por_corregir"], *del_349(b, año, t, p), *suyas] if x["clase"] in CON_FICHERO}
    periodos = [f"{t}T", *(f"{m:02d}" for m in range(3 * t - 2, 3 * t + 1))]
    return {f for per in periodos for como in CON_FICHERO.values() for cola in ("_*.txt", ".349") for f in (b.carpeta / "trimestres").glob(f"{año}_{per}_{como}{cola}")} - valen


def _abrir(b, año, t, x):
    """(todo lo presentado de su clase, el cierre de ese periodo, cómo se guarda)."""
    if x["aparte"]:
        todo = b.otros_presentados
        return todo[año][f"{x['modelo']} 4T"], lambda: setattr(b, "otros_presentados", todo)
    if ":" in x["que"] and x["modelo"] == "303":
        todo = b.meses_303
        return todo[año][x["periodo"]], lambda: setattr(b, "meses_303", todo)
    todo = b.cierres
    return todo[año][t], lambda: setattr(b, "cierres", todo)


def _poner(c, que, casillas, aparte=False):
    """Cambia en un cierre las casillas de una declaración. Sin casillas: no hubo."""
    modelo, _, quien = que.partition(":")
    if aparte:
        c["casillas"] = casillas
    elif quien and modelo in ("130", "309"):
        suyas = c["participes" if modelo == "130" else "309"]
        suyas[quien] = casillas
        if not casillas:
            del suyas[quien]
    else:
        c["130" if modelo == "131" else modelo] = casillas


def presentada(b, año, t, que, respuestas=None, hoy=None, igual=False, copia=lambda: None):
    """La corrección ya está presentada (o pedida): desde ahora, lo presentado de ese periodo es lo de ahora. `igual`: no se ha presentado nada más; lo
    que se presentó entonces ya decía lo de ahora. `copia`: guarda la de antes, si se va a cambiar algo."""
    from . import cuentas

    hoy = hoy or date.today()
    if que.startswith("349"):
        return _presentada_349(b, año, t, que, respuestas, hoy, igual, copia)
    with cuentas._turno, b.turno():
        x = _hallar(b, año, t, que, **({"clases": (*CON_FICHERO, "solicitud", "sola")} if igual else {}))
        apunte = {"que": que, "clase": "igual", "dia": hoy.isoformat(), "justificante": "", "antes": dict(x["antes"]), "pagar": 0, "devolver": 0, "compensar": 0}
        if not igual:
            r = resolver(año, x, x["preparada"] | {k: v for k, v in (respuestas or {}).items() if v not in (None, "")}, hoy)
            if falta := [y for y in r["falta"] if y.startswith("si Hacienda") or YA_CORREGIDA in y]:  # sin eso no se sabe qué salió; lo demás es para el fichero
                raise NoSePuede("Falta " + "; ".join(falta) + ".")
            apunte |= {"clase": x["clase"], "justificante": r["corrige"]["justificante"], **{k: r[k] for k in ("pagar", "devolver", "compensar")}}
            if x["clase"] == "rectificativa":
                apunte |= {k: r["corrige"][k] for k in ("69", "70", "109", "71", "111", "72", "73", "devuelta", "domiciliada")}
        copia()
        c, guardar = _abrir(b, año, t, x)
        if x["tarde"]:
            apunte["tarde"] = list(x["tarde"])  # las compras que llegaron después y van en este 309 o en este 303 (`no_periodica` y `tardias` ya no las dicen)
        if "lineas" in c:  # con el SII, lo que llevaba ese mes (`trimestre.mensuales_303`)
            apunte["lineas"] = c["lineas"]
            c["lineas"] = cuentas._lineas_de(x["ahora"])
        _poner(c, que, dict(x["ahora"]), x["aparte"])
        _apuntada(c, apunte)
        guardar()
        return apunte


def _apuntada(c, apunte):
    if c.get("por_presentar", {}).pop(apunte["que"], None) is not None and not c["por_presentar"]:
        del c["por_presentar"]
    c.setdefault("corregido", []).append(apunte)


def _presentada_349(b, año, t, que, respuestas, hoy, igual, copia):
    """Lo que faltaba de ese 349 ya se ha presentado (o, `igual`, ya iba en él): pasa a lo que se sabe que decía, y no se avisa más."""
    from . import cuentas

    with cuentas._turno, b.turno():
        x, respuestas = _hallar_349(b, año, t, que), {k: v for k, v in (respuestas or {}).items() if v not in (None, "")}
        anterior = _anterior_349(x, x["preparada"] | respuestas) if x["clase"] == "complementaria" and not igual else ""
        copia()
        c, guardar = _abrir(b, año, t, x)
        antes = c.get("349")
        c["349"] = [f for f in antes or () if f["periodo"] != x["periodo"]] + [ue.con_lo_que_faltaba(x["foto"], x["lineas"])]
        apunte = {"que": que, "clase": "igual" if igual else x["clase"], "dia": hoy.isoformat(), "justificante": anterior, "antes": antes, **{k: 0 for k in ("pagar", "devolver", "compensar")}}
        _apuntada(c, apunte)
        guardar()
        return apunte


def deshacer(b, año, t, que, copia=lambda: None):
    """Quita la última corrección de esa declaración: vuelve a valer lo que se presentó antes."""
    from . import cuentas

    with cuentas._turno, b.turno():
        aparte = t == 4 and t not in (b.cierres.get(año) or {}) and que in ("111", "115")
        x = {"que": que, "modelo": que.partition(":")[0], "periodo": que.partition(":")[2], "aparte": aparte}
        try:
            c, guardar = _abrir(b, año, t, x)
            i, suya = [(i, y) for i, y in enumerate(c["corregido"]) if y["que"] == que][-1]
        except (KeyError, IndexError):
            raise NoSePuede("Esa corrección ya no está. Recarga la página.") from None
        if suya.get("aparte"):
            raise NoSePuede("Se corrigió antes de cerrar el trimestre: quita primero su marca de presentado.")
        copia()
        if que.startswith("349"):
            c.pop("349", None)
            if suya["antes"] is not None:
                c["349"] = suya["antes"]
        else:
            _poner(c, que, suya["antes"], aparte)
        if "lineas" in suya:
            c["lineas"] = suya["lineas"]
        c["corregido"].pop(i)
        if not c["corregido"]:
            del c["corregido"]
        guardar()


def sin_corregir(c, que="Este trimestre"):
    """No se quita la marca de presentado de lo que ya se ha corregido: se perdería lo que se presentó cada vez."""
    if any(not y.get("aparte") for y in c.get("corregido") or ()):
        raise NoSePuede(f"{que} tiene declaraciones corregidas: deshaz antes sus correcciones, en «Corregir lo presentado».")


def suyas(c, que):
    """Las casillas que valen ahora de esa declaración, en su cierre (o su marca, si se presentó aparte). {}, si no la hubo."""
    modelo, _, quien = que.partition(":")
    if "casillas" in c:
        return c["casillas"]
    if quien and modelo in ("130", "309"):
        return (c.get("participes" if modelo == "130" else "309") or {}).get(quien) or {}
    return c.get("130" if modelo == "131" else modelo) or {}


def salio(c, que):
    """Lo que salió en esa declaración, tal como consta (con sus correcciones). None, si no se sabe: no la hubo, o la presentó otro programa y falta su justificante."""
    modelo = que.partition(":")[0]
    return round(m.get("19" if modelo == "131" else RESULTADO[modelo]) or 0, 2) if (m := suyas(c, que)) else None


def dinero(c, que):
    """Lo que ha movido una declaración presentada: {«pagar»: lo que salió a pagar al presentarla, «devolver»: lo que pidió, «despues»: [{«dia», «pagar»,
    «devolver», «de_mas»}]}, cada corrección con lo que con ella queda pagado de más (y Hacienda debe)."""
    k = RESULTADO[que.partition(":")[0]]
    mias = [y for y in c.get("corregido") or () if y["que"] == que]
    valia = [*(y["antes"] for y in mias), suyas(c, que)]  # lo que valía antes de cada una, y lo de ahora
    primera, veces = valia[0], []
    for y, antes, queda in zip(mias, valia, valia[1:]):
        era, es = (round(m.get(k) or 0, 2) for m in (antes, queda))
        if y["clase"] != "igual":
            saldo = y["71"] if y["clase"] == "rectificativa" else round(y["pagar"] - y["devolver"], 2)
            veces.append({"dia": y["dia"], "saldo": saldo, "devolver": y["devolver"], "es": es, "domiciliada": bool(y.get("domiciliada"))})
        elif veces:  # la última que se presentó ya decía lo que vale desde ahora
            veces[-1] |= {"saldo": round(veces[-1]["saldo"] + es - era, 2), "es": es}
        else:
            primera = queda
    sale = {"pagar": max(0, round(primera.get(k) or 0, 2)), "devolver": primera.get("73") or 0, "despues": []}
    if veces and veces[0]["domiciliada"]:  # el cargo de la primera cambió antes de llegar o, desde 2027, se dio de baja y se paga con la segunda
        sale["pagar"] = round(max(0, veces[0]["es"]) - max(0, veces[0]["saldo"]), 2)
    pagado, de_mas = sale["pagar"], 0
    for v in veces:
        pagado += max(0, v["saldo"])
        ahora = round(pagado - max(0, v["es"]), 2)
        sale["despues"].append({"dia": v["dia"], "pagar": max(0, v["saldo"]), "devolver": v["devolver"], "de_mas": round(ahora - de_mas, 2)})
        de_mas = ahora
    return sale


def tardias_declaradas(hecho):
    """Las compras que llegaron tarde y ya se han declarado en el 309 o en la rectificativa del 303 de su trimestre."""
    return {i for c in hecho.values() for y in c.get("corregido") or () for i in y.get("tarde", ())}


# ---------------------------------------------------------------- para la pantalla, la terminal y el agente

_QUE_HACER = {
    "rectificativa": "Se corrige con otro 303 del mismo periodo, marcado como autoliquidación rectificativa. Lleva otra vez todo, con lo de ahora, y al final se "
                     "descuenta lo que ya se presentó.",
    "complementaria": "Se corrige con otro {modelo} del mismo trimestre, marcado como complementaria. Lleva otra vez todo, con lo de ahora, y al final se descuenta "
                      "lo que ya salió a pagar.",
    "nueva": "Entonces no salía nada y no se presentó. Se presenta ahora, fuera de plazo, como uno cualquiera de ese trimestre.",
    "solicitud": "Salió a pagar de más, y eso no se arregla con otra declaración: se pide a Hacienda que rectifique la que se presentó y devuelva la diferencia. "
                 "Se hace en la sede, en la ficha del modelo {modelo}, con este escrito y los documentos que lo demuestran. Hay cuatro años para pedirlo.",
    "sola": "Salió a pagar de más, y no hace falta presentar nada: "}


def _titulos(x):
    """{casilla: qué es}, cada una entendible sola: «Compras y gastos: IVA que se deduce»."""
    tablas = {"303": TITULOS_303 + TITULOS_303S, "131": TITULOS_131, "111": ret.TITULOS_111, "115": ret.TITULOS_115, "309": no_periodica.TITULOS_309}
    sale, de = {}, ""
    for c, texto in tablas.get(x["modelo"]) or titulos_130(x["ahora"]):
        if texto.endswith(": base"):
            de = texto.removesuffix("base")
        sale.setdefault(c, de + texto if texto in ("IVA", "Recargo", "IVA que se deduce") else texto)
    return sale


def _notas(b, año, x, p):
    """Lo que además hay que mirar al corregir esa declaración."""
    from .cuentas import con_fichero_390
    from .sustitutivas import con_el_trimestre

    a, marcas, datos, cuales = [], b.otros_presentados.get(año) or {}, p["datos"], {c for c, _, _ in x["cambia"]}
    if x["modelo"] == "303" and (tarde := sorted({f"{y['nombre']} {y['numero']}".strip() for y in p["gastos"] if y.get("en_el_suyo") and y["id"] in x["tarde"]})):
        a.append(f"Lleva lo que llegó con el año ya presentado y cuyo IVA declaras tú ({seguidos(tarde)}): va en los dos lados y, si se deduce entero, sale lo mismo.")
    if x["modelo"] == "303":
        if any(c == "27" and es < era for c, era, es in x["cambia"]):
            a.append("Si lo que baja es IVA cobrado de más a un cliente, no se arregla así: hazle una factura rectificativa en «Emitir», y va en el 303 de ahora.")
        if ("390" in marcas or con_el_trimestre(b, año)) and con_fichero_390(datos):
            a.append(f"El 390 de {año} también cambia: cuando esté corregido este, se cambia en «Año», en «Corregir lo presentado».")
        if cuales & {"10", "36", "38", "59", "120"} and not x["tarde"]:  # de lo que llega tarde, su 349 sale aquí mismo (`del_349`)
            a.append("Si lo que cambia es de otros países de la UE, mira también el 349 de ese periodo: lo que cambia de él se rectifica en el siguiente 349.")
    for modelo, anual in (("111", "190"), ("115", "180")):
        if x["modelo"] == modelo and anual in marcas:
            a.append(f"El {anual} de {año} ya está presentado y tiene que sumar lo mismo que los cuatro {modelo}: después de este, se cambia en «Año», en «Corregir lo presentado».")
    if x["clase"] == "solicitud" and x["modelo"] in ("111", "115"):
        a.append("Una retención de más que se le quitó a alguien se la devuelven a esa persona, no al negocio, y solo si no la ha restado ya en su renta (art. 14 del "
                 "RD 520/2005): dilo en el escrito.")
    if x["modelo"] in ("303", "130", "131"):
        if datos["sociedad"] and "200" in marcas:
            a.append(f"El Impuesto sobre Sociedades de {año} ya está presentado: si cambia lo que se ha ganado, hay que corregirlo también.")
        elif not datos["sociedad"] and "100" in marcas:
            a.append(f"La renta de {año} ya está presentada: si cambia lo que se ha ganado, hay que corregirla también.")
    return a


def escrito(año, x, r, quien, hoy=None):
    """El escrito para pedir a Hacienda que rectifique lo que se presentó (arts. 126 y 129 del RD 1065/2007): se copia y se completa. Lo que va entre
    corchetes lo pone una persona; «[13 cifras]» y «[IBAN]», la pantalla y la terminal según se contestan."""
    titulos = _titulos(x)
    cambia = "\n".join(f"   - Casilla {c}, {titulos.get(c, '')}: {_eur(es)} (se declararon {_eur(era)})".replace(", :", ":") for c, era, es in x["cambia"])
    # lo retenido de más de verdad es de quien lo soportó, si no lo ha deducido ya (art. 14 del RD 520/2005)
    retenido = "" if x["modelo"] not in ("111", "115") else (
        "[Solo si se le retuvo de más a alguien:] Esa cantidad se le retuvo de más a [nombre y NIF], que no la ha deducido en ninguna declaración: la devolución es para "
        "esa persona, en su cuenta [su IBAN].\n\n")
    return (f"A LA AGENCIA ESTATAL DE ADMINISTRACIÓN TRIBUTARIA\n\n{quien['nombre'] or '[nombre]'}, con NIF {quien['nif'] or '[NIF]'}, expone:\n\n"
            f"1. Que presentó el modelo {x['modelo']} del {nombre_periodo(x['periodo'])} de {año}, con número de justificante "
            f"[13 cifras], y salió a pagar {_eur(max(0, x['era']))}.\n"
            f"2. Que tiene un error: [explica cuál]. Lo que tenía que decir es:\n{cambia}\n"
            f"3. Que con esos datos salen a pagar {_eur(max(0, x['es']))}, y se han pagado de más {_eur(r['devolver'])}.\n\n"
            "Por ello solicita que se rectifique esa autoliquidación (art. 120.3 de la Ley 58/2003, General Tributaria, y arts. 126 a 129 del Real Decreto "
            f"1065/2007) y que se devuelvan {_eur(r['devolver'])} por transferencia a la cuenta [IBAN].\n\n"
            f"{retenido}Se acompañan el justificante del pago y [los documentos que lo demuestran].\n\n{fecha_escrita((hoy or date.today()).isoformat())}")


def ver(b, año, t, p, hoy=None):
    """Lo que hay que corregir de ese trimestre, en qué otros hay algo y lo que ya se ha corregido, para la pantalla."""
    from .cuentas import _declarante
    from .niveles import MODELOS

    hoy, cuenta = hoy or date.today(), p["datos"].get("devolucion") or ""
    por, antes = [], _del_año_pasado(b, año) if any(x["modelo"] == "303" and x["t"] == t for x in p["por_corregir"]) else ""
    for x in p["por_corregir"]:
        if x["t"] != t or x["clase"] == "externo" or x["clase"] == "sola" and x["era"] <= CENTIMO:
            continue
        titulos, pregunta = _titulos(x), _pidio_devolucion(x)
        # lo que sale, según lo que se conteste a lo de la devolución: así la pantalla no tiene que volver a preguntarlo
        casos = {k: resolver(año, x, {"iban": cuenta, "devuelta": v}, hoy) for k, v in ((("si", True), ("no", False)) if pregunta else (("", None),))}
        if del_banco := _domiciliada(año, x, hoy):  # y con el cargo del banco por llegar
            casos["domiciliada"] = resolver(año, x, {"domiciliada": True}, hoy)
        con_titulo = [y for y in x["cambia"] if titulos.get(y[0])]  # los demás son sumas de estos
        por.append({k: x[k] for k in ("que", "modelo", "era", "es", "clase", "sin_fichero")} | {
            "dicho": dicho(x), "llano": MODELOS.get(x["modelo"], ""), "espera": x["espera"] or (antes if x["modelo"] == "303" else ""),
            "que_hacer": _QUE_HACER[x["clase"]].format(modelo=x["modelo"]) + (_sola(x) if x["clase"] == "sola" else ""),
            "fichero": x["clase"] in CON_FICHERO and not x["sin_fichero"],
            "cambia": [{"casilla": c, "texto": titulos.get(c, ""), "era": era, "es": es} for c, era, es in con_titulo or x["cambia"]],
            "justificante": x["clase"] not in ("nueva", "sola"), "ultima": ultima(x), "preparada": x["preparada"], "pregunta": pregunta, "domiciliada": del_banco, "cuenta": cuenta,
            "casos": {k: {y: r[y] for y in ("casillas", "pagar", "devolver", "compensar", "cuenta", "recargo")} for k, r in casos.items()},
            "escrito": escrito(año, x, casos[""], _declarante(b), hoy) if x["clase"] == "solicitud" else "", "notas": _notas(b, año, x, p)})
    for x in del_349(b, año, t, p):
        nueva, de_quien = x["clase"] == "nueva", "; ".join(f"{y.get('nombre') or quien[2:]}, {y.get('numero') or 'sin número'} ({_eur(y['base'])})" for quien, y in x["lineas"])
        por.append({k: x[k] for k in ("que", "modelo", "clase", "preparada")} | {
            "dicho": dicho(x), "llano": MODELOS["349"], "espera": "", "sin_fichero": "", "fichero": True, "era": 0, "es": 0, "cambia": [], "justificante": not nueva, "ultima": ultima(x),
            "dice": f"No se presentó, y ahora hay algo que va en él: {de_quien}." if nueva else f"Se presentó sin esto: {de_quien}.",
            "que_hacer": _DEL_349["nueva" if nueva else "complementaria"], "pregunta": False, "domiciliada": False, "cuenta": "", "casos": {"": dict(_NADA)}, "escrito": "", "notas": [],
            "numero": "" if nueva or x["hechas"] else ue.numero_349(año, x["periodo"])})
    marcas = b.otros_presentados.get(año) or {}
    luego = (any(q > t for q in p["hecho"]) or any(trimestre_de(per) > t for per in b.meses_303.get(año) or {})
             or t < 4 and any(isinstance(marcas.get(f"{m} 4T"), dict) for m, _ in RETENCIONES))
    # las cuentas de este trimestre no dicen si hay algo que corregir en los de después
    otros = {x["t"] for x in (pendientes(b, año) if luego else p["por_corregir"]) if x["t"] != t and _suena(x)}
    otros |= {q for q in p["hecho"] if q != t and del_349(b, año, q, p)}
    return {"por": por, "otros": sorted(otros), "hechas": _hechas(b, año, t, p)}


_DEL_349 = {"complementaria": "Se presenta otro 349 de aquel periodo, marcado como complementaria, solo con lo que faltaba. Se suma al que ya se presentó, y no se paga nada.",
            "nueva": "Se presenta ahora, fuera de plazo, como uno cualquiera de aquel periodo. No se paga nada."}
_HECHA = {"rectificativa": "autoliquidación rectificativa", "complementaria": "complementaria", "nueva": "presentado fuera de plazo",
          "solicitud": "pedido a Hacienda que lo rectifique", "igual": "lo presentado ya llevaba el cambio"}


def _hechas(b, año, t, p):
    """Las correcciones ya presentadas de ese trimestre, la última primero. `ultima`: se puede deshacer."""
    from .atribucion import llamarlo

    cierre, quienes = p["hecho"].get(t) or {}, {x["clave"]: llamarlo(x) for x in p["participes"]} | {k: de for k, (_, de) in no_periodica.HECHOS.items()}
    lista = [(y, f"{t}T") for y in cierre.get("corregido") or ()]
    lista += [(y, per) for per, de, _ in p["meses_303"] or () if (de[0] - 1) // 3 + 1 == t for y in (b.meses_303.get(año, {}).get(per) or {}).get("corregido") or ()]
    if t == 4 and not cierre:
        lista += [(y, "4T") for m, _ in RETENCIONES if isinstance(c := (b.otros_presentados.get(año) or {}).get(f"{m} 4T"), dict) for y in c.get("corregido") or ()]
    sale, vistas = [], set()
    for y, periodo in reversed(lista):
        modelo, _, quien = y["que"].partition(":")
        periodo = quien if modelo == "349" else periodo
        sale.append({k: y[k] for k in ("que", "clase", "dia", "justificante", "pagar", "devolver", "compensar")}
                    | {"como": _HECHA[y["clase"]], "dicho": dicho({"modelo": modelo, "periodo": periodo, "de": quienes.get(quien, "")}),
                       "ultima": y["que"] not in vistas and not y.get("aparte")})
        vistas.add(y["que"])
    return sale
