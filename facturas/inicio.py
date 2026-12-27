"""Desde cuándo hay negocio: «Empecé el…», en «Datos del año» y en la puerta al empezar uno (`inicio`).

De antes de empezar no hay nada que presentar: el 303 y el pago a cuenta de la renta son de quien tiene una actividad (arts. 164.Uno de la Ley del IVA y 109.1 del
Reglamento del IRPF). Esos trimestres no salen en los plazos ni se marcan como presentados, y no dejan nada para los siguientes: la rebaja de la casilla 13 que no se gasta se
resta en otros pagos del mismo año (art. 110.3.c), y de esos trimestres no hubo ninguno. Al que empezaba en octubre se le restaban 300 € que no eran suyos. Lo que se compró
antes para el negocio cuenta en el primer trimestre: su IVA se puede deducir (arts. 99.Tres y 111 de la Ley del IVA).

Sin ese día no se sabe si un trimestre en el que no hay nada apuntado es de antes de empezar, si falta por apuntar o si lo presentó otro: su rebaja no se arrastra
(`trimestre.no_consta`) y se pregunta. Tampoco si el negocio es de otro año y ese año no está aquí: entonces lo normal es que falte lo de esos meses."""
from datetime import date

from .comprobar import fecha_escrita, fecha_iso
from .importes import seguidos

DE_LA_REBAJA = ("13", "14", "15", "17", "19")  # lo que lleva un 130 vacío si el año anterior se ganó poco
REGULARIZA = ("43", "44", "56")  # casillas del último 303 del año con lo que se regulariza al acabarlo (la 56, en el régimen simplificado)
AUN_NO = "Si el negocio empezó después de este trimestre, escribe en «Datos del año» qué día: de antes no hay nada que presentar."


def primero(año, dia):
    """El primer trimestre de ese año en que hay negocio: el 1 si ya venía de antes (o no se sabe) y el 5, ninguno, si empezó después."""
    return 1 if not dia or dia.year < año else 5 if dia.year > año else (dia.month - 1) // 3 + 1


def primer_mes(año, datos):
    """El mes en que empezó, si fue ese año y no hay nada de antes que lo contradiga (`mirar`); si no, enero."""
    return datos["inicio"].month if empieza(año, datos) and primero(año, datos["inicio"]) == datos["primero"] else 1


def ultimo(año, dia):
    """El último trimestre de ese año en que hubo negocio, si cerró ese día (`cese`): el 4 si no ha cerrado (o no se sabe) y el 0, ninguno, si cerró antes."""
    return 4 if not dia or dia.year > año else 0 if dia.year < año else (dia.month - 1) // 3 + 1


def empieza(año, datos):
    """Si se sabe que el negocio empezó ese año."""
    return bool(datos.get("inicio")) and datos["inicio"].year == año


def abierto(hecho, datos):
    """El trimestre que toca: el siguiente al último presentado o, si no hay ninguno, el primero con negocio."""
    return max(max(hecho, default=0) + 1, datos.get("primero", 1))


def de_la_hoja(hoja):
    """El día que dice la hoja de un año: el escrito (o el de alta en los módulos, si es de antes) y, si no está, el de constitución de la sociedad."""
    datos = hoja.get("datos") or {}
    dichos = [datos.get("inicio"), datos.get("metodo_irpf") == "modulos" and (hoja.get("modulos") or {}).get("alta")]
    dia = min(filter(None, map(fecha_iso, dichos)), default="") or datos.get("forma") == "sociedad" and fecha_iso(datos.get("constitucion"))
    return date.fromisoformat(dia) if dia else None


def escrito(b):
    """El día en que empezó, esté en la hoja del año que esté. Si dicen dos distintos, el primero: con él no se deja de pedir nada."""
    from .trimestre import AÑOS

    return b.una_vez("inicio", lambda: min(filter(None, (de_la_hoja(b.leido(f"apuntes-{a}.json", {})) for a in AÑOS)), default=None))


def cierre(b, año):
    """El día en que cerró, si lo dice la hoja de ese año (que empieza con lo del anterior: `empezar`), o None."""
    from .apuntes import leer
    from .trimestre import AÑOS

    return leer(b.hoja(año), año)[3]["cese"] if año in AÑOS else None


def en_todos(b, año, antes, ahora):
    """Al cambiar o quitar el día en la hoja de `año` (`antes` y `ahora`), lo mismo en las de los demás años que lo llevan: cada una guarda el suyo desde que se empezó, y el corregido en
    la de este año no valía, que seguía contando el de la otra (`escrito`) sin que se viera por qué."""
    from .trimestre import AÑOS

    if ahora == antes or ahora and not fecha_iso(ahora):
        return
    for a in AÑOS:
        hoja = b.leido(f"apuntes-{a}.json", {}) if a != año else {}
        if (hoja.get("datos") or {}).get("inicio", ahora) not in ("", ahora):
            b.guardar_hoja(a, hoja | {"datos": hoja["datos"] | {"inicio": ahora}, "version": hoja["version"] + 1})


def dia_de_cierre(hoja):
    """El último día que dice la hoja de un año: el escrito o, en módulos, el de baja (`apuntes.leer`). Uno que no se entiende no es ninguno."""
    datos = hoja.get("datos") or {}
    return fecha_iso(datos.get("cese") or datos.get("metodo_irpf") == "modulos" and (hoja.get("modulos") or {}).get("baja")) or ""


def _vendio_despues(b, año, dia):
    """Si ese año hay ventas de después de ese día que no son de un bien del negocio (`avisos`): o el día está mal, o ha vuelto a abrir."""
    from . import bienes
    from .apuntes import leer
    from .emitir import Emision

    ventas = bienes.vendidos(leer(b.hoja(año), año)[0] + Emision(b).ingresos(año), bienes.leer(b.bienes["lista"])[0])
    return any(x["fecha"] > dia and not x.get("vendido") for x in ventas)


def cierre_en_los_demas(b, año, antes, ahora):
    """Lo mismo con el último día (`dia_de_cierre`): los demás años seguían pidiendo sus trimestres y preguntando qué día cerró, que ya estaba dicho. Vale en el año en que cerró, aunque se
    escriba en el siguiente, y en los de después (el que no tiene hoja empieza con él: `empezar`), hasta que haya ventas. Al quitarlo, solo en los de después: quien vuelve a abrir lo quita en el
    año en que abre, y el año en que cerró sigue cerrado."""
    from .trimestre import AÑOS

    if ahora == antes or ahora and _vendio_despues(b, año, ahora):
        return
    cerro = int((ahora or antes)[:4])
    for a in (a for a in AÑOS if a != año):
        hoja, toca = b.leido(f"apuntes-{a}.json", {}), ahora if a >= cerro else ""
        if toca and _vendio_despues(b, a, toca):
            if a > cerro:
                return
            continue
        dice = dia_de_cierre(hoja)
        if not hoja or dice == toca or dice not in ("", antes) and not (ahora and a == cerro) or not ahora and a < año:  # el que dice otro día suyo, con el suyo se queda
            continue
        en_modulos = bool(toca) and a == cerro and hoja["datos"].get("metodo_irpf") == "modulos"  # allí se dice en «Módulos», que cambia lo que se paga
        b.guardar_hoja(a, hoja | {"datos": hoja["datos"] | {"cese": "" if en_modulos else toca}, "version": hoja["version"] + 1}
                       | ({"modulos": (hoja.get("modulos") or {}) | {"baja": toca if en_modulos else ""}} if en_modulos or (hoja.get("modulos") or {}).get("baja") else {}))


def _con_algo(c):
    """Si en ese trimestre se presentó algo de verdad. Al marcar uno se marcan también los de antes, y de los vacíos solo queda la rebaja del 130."""
    suyos = (c.get("303"), c.get("130"), c.get("111"), c.get("115"), *(c.get("participes") or {}).values(), *(c.get("309") or {}).values())
    # en módulos, el de un trimestre sin un solo día de actividad («parte») lleva las cuentas del año, y no paga nada
    return bool(c.get("facturas") and not c.get("externo")) or any(n for m in suyos if m and m.get("parte") != 0 for k, n in m.items() if k not in DE_LA_REBAJA)


def se_sabe(b, año, datos, cierres):
    """Si un trimestre vacío de ese año lo está de verdad: el negocio empezó en él, o el anterior ya se llevaba aquí. Si no, puede que falte algo."""
    return empieza(año, datos) or any(map(_con_algo, cierres.get(año - 1, {}).values())) or any(b.hoja(año - 1)["ingresos"].values())


def puede_ser_de_antes(b, año, t, p):
    """Si ese trimestre, sin una sola venta, puede ser de antes de empezar y nadie lo ha dicho: ni está el día, ni hay nada presentado, ni nada de antes. Quien acababa de darse de alta
    solo leía que le faltaba apuntar lo cobrado, y no cómo contestar que aún no tenía el negocio (`AUN_NO`). `p`: lo de `cuentas.preparar`."""
    return not (p["datos"]["inicio"] or p["hecho"] or any(x["t"] <= t for x in p["ingresos"])) and not se_sabe(b, año, p["datos"], b.cierres)


def mirar(año, datos, ingresos, otros, hecho):
    """(primer trimestre con negocio, aviso). Si hay ventas, sueldos o algo presentado de antes de ese día, una de las dos cosas está mal: se dice y,
    mientras, cuenta desde ahí."""
    q = primero(año, datos["inicio"])
    apuntado = min((x["t"] for x in [*ingresos, *(x for x in otros if x["concepto"] in ("G04", "G05"))]), default=5)
    antes = min(apuntado, *(t for t, c in hecho.items() if _con_algo(c)), 5)
    if antes >= q:
        return q, ""
    return antes, (f"En «Datos del año» pone que el negocio empezó el {fecha_escrita(datos['inicio'])}, y hay {'ventas o sueldos' if antes == apuntado else 'algo presentado'} del {antes}T de "
                   f"{año}: corrige lo que esté mal. Mientras, se cuenta desde ese trimestre.")


def años_sin_negocio(b):
    """Los años de antes de empezar, sin los que tengan algo que diga lo contrario (`mirar`): lo comprado en ellos entra en el primer trimestre (`tardias`)."""
    from .apuntes import leer
    from .emitir import Emision
    from .trimestre import AÑOS

    def vacio(a):
        ingresos, otros = leer(b.hoja(a), a)[:2]
        return mirar(a, {"inicio": dia}, ingresos + Emision(b).ingresos(a), otros, b.cierres.get(a, {}))[0] > 4
    if not (dia := escrito(b)):
        return set()
    return b.una_vez("sin negocio", lambda: {a for a in range(2000, dia.year) if a not in AÑOS or vacio(a)})


def sin_negocio(año, t, datos):
    """Lo que se dice de un trimestre de antes de empezar."""
    return f"En «Datos del año» pone que el negocio empezó el {fecha_escrita(datos['inicio'])}: el {t}T de {año} es de antes, y no hay nada que presentar."


def _el_ultimo_303(p):
    """El último 303 del año: el del 4.º trimestre o, presentando uno cada mes, el de diciembre. Nada, si `p` no llega hasta él."""
    return {} if len(p.get("modelos") or ()) < 4 else p["meses_303"][-1][2] if p.get("meses_303") else p["modelos"][3][0]


def _lleva_lo_del_año(año, p):
    """Si el último 303 de ese año hay que presentarlo aunque se cerrara antes. En el régimen simplificado (`modulos.calcular`) y en la declaración anual (`iva_anual`) lleva el IVA de todo el
    año; si queda a favor, solo en él se puede pedir que lo devuelvan («el saldo a su favor existente a 31 de diciembre», art. 115.Uno de la Ley del IVA): ya no habrá otro donde restarlo; y
    en él se regulariza lo de la prorrata y lo de los bienes que se venden sin IVA («en la última declaración-liquidación» del año, arts. 105.Cuatro y 107.Siete).
    De los años de después de cerrar, solo si se vende entonces un bien suyo sin IVA o si hubo otro 303, por una factura que llegó tarde."""
    datos, iva = p["datos"], _el_ultimo_303(p)
    suyo = datos["cese"].year == año
    return any(iva.get(c) for c in REGULARIZA) or suyo and bool(datos["simplificado"] or datos["anual"]) or iva.get("110", 0) > 0 and (suyo or any(m.get("46") for m, _ in p["modelos"][:3]))


def lleva_iva(año, t, p):
    """Si ese trimestre lleva 303 (o, quien no lo presenta, 309). De después de cerrar («Datos del año», `cese`; en módulos, el día de baja), solo si hay ventas o compras con IVA (en el criterio
    de caja, algo que se cobra o se paga) o si es el del IVA del año (`_lleva_lo_del_año`). `p`: lo que lleva `cuentas.preparar` (datos, ingresos, gastos, modelos, meses_303 y caja)."""
    datos, de_iva = p["datos"], p.get("caja") or p
    if t <= datos["ultimo"] or t == 4 and _lleva_lo_del_año(año, p):
        return True
    if datos["md"] and datos["md"].get("temporada") and datos["md"].get(f"dias{t}"):  # abrió días de después de la baja: una de las dos cosas está mal, y lo dice `modulos.avisos`
        return True
    return any(x["t"] == t for x in (*p["ingresos"], *de_iva["ingresos"])) or any(
        x["t"] == t and (x.get("clave") or x.get("deducible") and (x.get("inversion") or not datos["simplificado"])) for x in de_iva["gastos"])  # en el simplificado, lo corriente va en el del año


def cerrado(año, t, p):
    """Si ese trimestre empezó con el negocio ya cerrado y no hay nada suyo que declarar, ni IVA (`lleva_iva`) ni nada que se haya retenido a alguien: una comisión del banco no obliga a
    presentar nada."""
    return not lleva_iva(año, t, p) and not any(x["t"] == t and x.get("retencion") for x in p["gastos"])


def mes_fuera(año, meses, p):
    """Lo mismo, de uno de los 303 de cada mes (`trimestre.mensuales_303`), el de esos `meses`: si acabaron antes de que empezara el negocio o empezaron con él ya cerrado, y no lleva nada. A
    quien empezaba en mayo se le pedía el de abril, y a quien cerraba, los de todos los meses siguientes. `p`: lo de `cuentas.preparar` de su trimestre."""
    dia, cese = p["datos"]["inicio"], p["datos"]["cese"]
    antes = bool(dia) and date(año + meses[-1] // 12, meses[-1] % 12 + 1, 1) <= dia
    if not antes and (not cese or cese >= date(año, meses[0], 1) or 12 in meses and _lleva_lo_del_año(año, p)):
        return False
    return not any(any(m.lineas.values()) for _, suyos, m in p["meses_303"] or () if suyos == meses)


def año_cerrado(año, p):
    """Si el negocio cerró antes de ese año y en él no hay nada que declarar: tampoco se presentan sus resúmenes (390, 190, 180 y 184)."""
    return bool(p["datos"]["cese"]) and p["datos"]["cese"].year < año and not p["hecho"] and all(cerrado(año, q, p) for q in (1, 2, 3, 4))


def por_marcar(año, p):
    """Los trimestres de ese año, con el negocio abierto, que no constan como presentados."""
    return [q for q in range(p["datos"]["primero"], 5) if q not in p["hecho"] and not cerrado(año, q, p)]


def ya_cerrado(año, t, datos):
    """Lo que se dice de un trimestre de después de cerrar."""
    return f"En «Datos del año» pone que el negocio cerró el {fecha_escrita(datos['cese'])}: el {t}T de {año} es de después, y no hay nada que presentar."


def nada_que_presentar(año, t, p):
    """Por qué de ese trimestre no hay nada que preparar ni que marcar, o «»."""
    return sin_negocio(año, t, p["datos"]) if t < p["datos"]["primero"] else ya_cerrado(año, t, p["datos"]) if t not in p["hecho"] and cerrado(año, t, p) else ""


def por_que_queda(año, p):
    """Por qué hay que presentar el último 303 de ese año, que es de después de cerrar (`_lleva_lo_del_año`), o «» si no hay que presentarlo."""
    from .libros import _eur
    from .rectificar import a_favor

    datos, iva = p["datos"], _el_ultimo_303(p)
    if datos["ultimo"] > 3 or not _lleva_lo_del_año(año, p):
        return ""
    if iva.get("73") or not (datos["simplificado"] or datos["anual"]) and a_favor(iva):
        return f"en él se pide la devolución de los {_eur(a_favor(iva))} de IVA que quedan a tu favor"
    return "lleva el IVA de todo el año" if datos["simplificado"] or datos["anual"] else (
        f"lleva lo que se regulariza al acabar el año (casilla{'s' * (len(cs) > 1)} {seguidos(cs)})" if (cs := [c for c in REGULARIZA if iva.get(c)]) else
        "en él se usa lo que quedaba de IVA a tu favor")


def _al_cerrar(año, p):
    """[(gravedad, texto)] del último 303 del año en que se cierra el negocio: lo que quede a favor se pide en él o se pierde. No, si ya consta como presentado."""
    from .libros import _eur
    from .rectificar import a_favor

    datos, iva = p["datos"], _el_ultimo_303(p)
    if not datos["cese"] or datos["cese"].year > año or datos["cese"].year < año and not _lleva_lo_del_año(año, p) or 4 in p["hecho"] or datos["sin_303"]:
        return []
    dia, queda = fecha_escrita(datos["cese"]), a_favor(iva)
    if queda and not iva.get("73"):
        return [("antes", f"El negocio cerró el {dia} y quedan {_eur(queda)} de IVA a tu favor. Este 303, el último del año, es el único en el que se puede pedir que te los devuelvan (art. "
                          "115.Uno de la Ley del IVA), y después ya no habrá otro donde restarlos: escribe en «Datos del año» la cuenta de la devolución.")]
    if datos["simplificado"] or not (por := por_que_queda(año, p)):  # si se cierra en el 4.º se presenta como siempre; en módulos ya lo dice `modulos.avisos`
        return []
    return [("ojo", f"El negocio cerró el {dia}, pero este 303 hay que presentarlo: {por}.")]


def _genero(año, t, p):
    """[(gravedad, texto)] del género que queda al cerrar: quedárselo o regalarlo es como venderlo, y no sale de ningún papel. El de una sociedad sigue siendo suyo; en módulos no cuenta aparte."""
    datos = p["datos"]
    if not datos["cese"] or datos["cese"].year != año or datos["ultimo"] != t or datos["sociedad"] or datos["modulos"] or not any(x["concepto"] == "G01" for x in p["gastos"]):
        return []
    return [("ojo", f"El negocio cerró el {fecha_escrita(datos['cese'])}. Si te quedas el género que no se vendió, o lo regalas, es como venderlo: cuenta como ingreso por su precio de mercado (art. "
                    "28.4 de la Ley del IRPF)" + ("" if datos["sin_303"] else " y lleva IVA, si se dedujo al comprarlo (arts. 9.1.º y 79.Tres de la Ley del IVA)")
                    + ". Escríbelo en «Ingresos». Lo que devuelvas a un proveedor va en su abono.")]


def avisos(año, t, p):
    """[(gravedad, texto)] para el trimestre `t`. `p`: lo que lleva `cuentas.preparar` (hecho, datos, ingresos, gastos, modelos y 130s)."""
    from .libros import _lista
    from .trimestre import MESES

    a, datos = [], p["datos"]
    if datos["cese"] and any(x["t"] == t and x["fecha"] > datos["cese"].isoformat() and not x.get("vendido") for x in p["ingresos"]):  # lo que se vende al cerrar (`bienes`), sí puede ser
        a.append(("revisa", f"En «Datos del año» pone que el negocio cerró el {fecha_escrita(datos['cese'])}, y hay ventas de después: si sigue abierto, quita ese día."))
    a += (_al_cerrar(año, p) if t == 4 else []) + _genero(año, t, p)
    if previas := sorted({x["de"] for x in p["gastos"] if x["t"] == t and x.get("previa")}):
        a.append(("ojo", f"Compras de antes de empezar, que cuentan en este trimestre ({len(previas)}): {_lista(previas)}. "
                         + ("" if datos["sin_303"] else "Su IVA se puede deducir si eran para el negocio (art. 111 de la Ley del IVA). ")
                         + "Si Hacienda te tiene de alta desde antes, corrige el día en «Datos del año»."))
    suyos = list(p["130s"].values()) or [{q: m for q, (_, m) in enumerate(p["modelos"], 1)}]  # en una comunidad de bienes, el de cada uno
    vacios = [q for q in range(1, t) if not (p["hecho"].get(q) or {}).get("externo") and any(q in x and x[q].sin_saber for x in suyos)]
    if vacios and t not in p["hecho"] and not datos["sociedad"] and any(t in x and x[t].get("13") and x[t].lineas for x in suyos):
        meses = f"{MESES[3 * vacios[0] - 3]} a {MESES[3 * vacios[-1] - 1]}"
        a.append(("revisa", f"La rebaja de los pagos a cuenta de antes (casilla 15 del 130) no se resta en este: de {meses} no hay nada apuntado. "
                  + ("Si los presentó otro programa o la gestoría, tráelos en «Venir de otro programa»; si los presentaste tú sin nada, márcalos como presentados." if datos["inicio"] else
                     "Escribe en «Datos del año» qué día empezó el negocio: si fue este año, está bien así. Si ya venía de antes, falta lo de esos meses, o marcarlos como presentados.")))
    return a
