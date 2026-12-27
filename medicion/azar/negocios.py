"""Todo lo que el programa da de un negocio tiene que decir lo mismo: el 303 y su suma en el 390, el 130 y la renta, los libros y las casillas que
Hacienda saca de ellos, la contabilidad, los ficheros para la sede, el 347… Y no puede depender del orden en que se metan las cosas, ni de cómo
se repartan entre dos carpetas que luego se juntan, ni moverse por presentar un trimestre. Con `dos`, el mismo negocio dos años seguidos."""

import json
import random
import re
import shutil
from collections import Counter
from datetime import date

from .comun import fallo
from .mundo import AÑO, CAJA, PROVEEDORES, Mundo, ident

DEVENGADO = ("03", "06", "09", "11", "13", "15", "18", "21", "24", "26", "152", "155", "158", "167", "170")
DEDUCIBLE = ("29", "31", "33", "35", "37", "39", "41", "42", "43", "44")
UNO, DOS = {}, {}


def de_uno(f):
    UNO[f.__name__] = f
    return f


def de_dos(f):
    DOS[f.__name__] = f
    return f


def igual(a, b, tol=.011):
    return abs((a or 0) - (b or 0)) <= tol


def suma(m, casillas):
    return round(sum(m.get(k, 0) for k in casillas), 2)


def distintas(a, b, tol=.011):
    return {k: (a.get(k, 0), b.get(k, 0)) for k in sorted({*a, *b}) if not igual(a.get(k, 0), b.get(k, 0), tol)}


def cifras(m):
    return {k: v for k, v in m.items() if isinstance(v, (int, float))}


class Visto:
    """Lo que el programa da de un año: `p`, el trimestre visto desde el cuarto; `a`, el año; `r`, la contabilidad (None si no se lleva)."""

    def __init__(self, m, b=None):
        from facturas import cuentas, partidas

        self.m, self.b = m, b or m.b
        self.p, self.a = cuentas.preparar(self.b, m.año, 4), cuentas.anual(self.b, m.año)
        self.d, self.modelos = self.p["datos"], self.p["modelos"]
        self.con_390 = not (self.d["sin_303"] or self.d["simplificado"] or self.d["sii"])  # su resumen anual sale de sus 303 del régimen general
        try:
            self.r = partidas.llevar(self.b, m.año)
        except partidas.NoSeLleva:
            self.r = None

    def numeros(self):
        """Todas las cifras que tienen que salir iguales se monte como se monte."""
        from facturas import partidas

        sale = {f"{n} {t}T {k}": v for t, par in enumerate(self.modelos, 1) for n, x in zip(("303", "130"), par) for k, v in cifras(x).items()}
        sale |= {f"{n} {k}": v for n, x, _ in self.p["retenciones"] for k, v in cifras(x).items()}
        sale |= {f"390 {k}": v for k, v in cifras(self.a["390"]).items()}
        por = Counter()
        for x in self.a["347"]:
            por[" ".join(str(x.get(k, "")) for k in ("clave", "nif", "pais", "isp", "caja", "local")) + " 347"] += x["total"]
        for x in self.a["190"]:
            por[" ".join(str(x.get(k, "")) for k in ("modelo", "nif", "clave", "subclave"))] += x["importe"]
        for x in partidas.sumas_y_saldos(self.r["asientos"]) if self.r else ():
            por[f"cuenta {x['cuenta']}"] += x["deudor"] - x["acreedor"]
        return sale | {k: round(v, 2) for k, v in por.items()}


# ---------------------------------------------------------------- un año
@de_uno
def el_trimestre_no_depende_de_cual_se_mire(m, v):
    from facturas import cuentas

    for t in (1, 2, 3):
        for n, a, b in zip(("303", "130"), cuentas.preparar(m.b, m.año, t)["modelos"][t - 1], v.modelos[t - 1]):
            if mal := distintas(cifras(a), cifras(b), .001):
                yield f"{n} del {t}T: {mal}"


@de_uno
def el_303_suma(m, v):
    if v.d["sin_303"] or v.d["simplificado"]:
        return
    for t, (x, _) in enumerate(v.modelos, 1):
        dev, ded = suma(x, DEVENGADO), suma(x, DEDUCIBLE)
        if not (igual(dev, x["27"]) and igual(ded, x["45"]) and igual(x["27"] - x["45"], x["46"])):
            yield f"{t}T: devengado {dev} y 27 {x['27']}; deducible {ded} y 45 {x['45']}; 46 {x['46']}"


@de_uno
def el_390_es_la_suma_de_los_303(m, v):
    if not v.con_390:
        return
    x, q = v.a["390"], [y for y, _ in v.modelos]  # en declaración anual, todo está en el 4.º
    pares = [("47", "27"), ("64", "45"), ("65", "46"), ("02 04 06 644 646 648", "03 06 09"), ("51", "31"), ("61", "42"), ("63", "43"), ("522", "44"), ("62", "41"), ("59", "39"),
             ("30 32", "15"), ("57 598", "37"), ("28", "13"), ("49", "29"), ("53", "33"), ("55", "35")]
    for k9, k3 in pares:
        a, b = suma(x, k9.split()), round(sum(suma(y, k3.split()) for y in q), 2)
        if not igual(a, b):
            yield f"390 {k9} = {a}, 303 {k3} = {b}"
    if x.sin_casilla:
        yield f"sin casilla: {x.sin_casilla}"


@de_uno
def el_iva_del_año_es_el_de_los_cuatro_trimestres(m, v):
    """En una sola declaración al año (desde 2027) sale el mismo IVA que en cuatro, y lo que se paga en enero es eso menos lo que quedaba a compensar y los tres pagos."""
    from facturas import cuentas

    if not v.d["anual"]:
        return
    b, x = m.b, v.modelos[3][0]
    h = b.hoja(m.año)
    b.guardar_hoja(m.año, h | {"datos": h["datos"] | {"regimen_iva": ""}})
    try:
        q = [y for y, _ in cuentas.preparar(b, m.año, 4)["modelos"]]
    finally:
        b.guardar_hoja(m.año, h)
    m.notas["negocios con el IVA en declaración anual"] += 1
    cuales = (*DEVENGADO, *DEDUCIBLE, "27", "45", "46")
    if mal := distintas({k: x.get(k, 0) for k in cuales}, {k: sum(y.get(k, 0) for y in q) for k in cuales}):
        yield f"en una declaración y en cuatro: {mal}"
    pagos = [y["71"] for y, _ in v.modelos[:3]]
    if len({*pagos}) != 1 or pagos[0] < 0 or not igual(pagos[0] * 4, max(0, v.d["cuota_referencia"] or 0), .03):
        yield f"pagos {pagos} con una cuota de referencia de {v.d['cuota_referencia']}"
    if not igual(x["71"], x["46"] - x.get("78", 0) - sum(pagos)) or not igual(x.get("110", 0) - x.get("78", 0), x.get("87", 0)):
        yield f"71 {x['71']} = 46 {x['46']} − 78 {x.get('78')} − {pagos}; 110 {x.get('110')}, 87 {x.get('87')}"


@de_uno
def los_libros_dan_las_casillas(m, v):
    from medicion.libros_casillas import comparar

    for clave, quiere, hay, _ in comparar(m.b, m.año, v.p):
        if not igual(quiere, hay):
            yield f"{clave}: {quiere} en el modelo, {hay} en los libros"


@de_uno
def la_contabilidad_cuadra(m, v):
    from facturas import partidas

    if not v.r:
        return
    for x in v.r["comprobaciones"]:
        if not x["cuadra"]:
            yield f"{x['que']}: contabilidad {x['contabilidad']}, modelos {x['modelos']}"
    for a in v.r["asientos"]:
        if s := round(sum(y["debe"] - y["haber"] for y in a["apuntes"]), 2):
            yield f"asiento que no cuadra ({s}): {a['fecha']} {a['concepto']}"
    if abs(sum(x["deudor"] - x["acreedor"] for x in partidas.sumas_y_saldos(v.r["asientos"]))) > .01:
        yield "sumas y saldos"


def para_fichero(modelo, m):
    """Las casillas de un modelo que van a su fichero."""
    if modelo == "309":  # con el porcentaje de cada línea que lleva algo
        return {**m, **{pct: n for base, pct, n in (("01", "02", 4), ("04", "05", 10), ("07", "08", 21), ("10", "11", .5), ("13", "14", 1.4), ("16", "17", 5.2)) if m.get(base)}}
    # la 73, «a devolver», va en el tipo de declaración y en la 71; la agricultura, en su apartado
    fuera = {"303": ("73",), "131": ("19",), "130": ("01", "02", "03") if getattr(m, "agraria", False) else ()}.get(modelo, ())
    return {k: n for k, n in m.items() if k not in fuera}


def _del_modelo(p, modelo, t, de=""):
    """Lo que dice el programa de un modelo, con las casillas que van a su fichero. `de`: en el 309, la clase de compra; en el 303 de quien lleva el SII, el
    mes; en el 130 de una comunidad de bienes, de quién es."""
    iva, irpf = p["modelos"][t - 1]
    if de:
        suyo = (next(x for x in p["m309"] if x.hecho == de) if modelo == "309" else next(x for per, _, x in p["meses_303"] if per == de) if modelo == "303" else
                next(p["130s"][x["clave"]][t] for x in p["participes"] if de in (x["clave"], x["nif"])))
    else:
        suyo = iva if modelo == "303" else irpf if modelo in ("130", "131") else next((y for n, y, _ in p["retenciones"] if n.startswith(modelo)), {})
    return para_fichero(modelo, suyo)


def del_fichero(texto, modelo, año):
    """Las casillas que lleva un fichero de la sede. Las del 111 y dos del 115 no las numera su diseño: por el sitio que ocupan."""
    from facturas import ficheros_aeat as F

    campos, casillas = F.leer(texto, modelo, año)
    if modelo == "111":  # los campos 12 a 41 son de la 01 a la 30
        hoja = next(h for h, n in campos if n == 40)
        return {f"{i + 1:02d}": int(campos[hoja, 12 + i].replace("N", "-")) / (1 if i < 27 and not i % 3 else 100) for i in range(30)}
    if modelo == "115":  # su resultado no lleva número, y los perceptores no son un importe
        hoja = next(h for h, n in campos if n == 16)
        return casillas | {"01": int(campos[hoja, 12] or 0), "05": int(campos[hoja, 16]) / 100}
    return casillas


def en_el_fichero(que, casillas, suyo):
    """Lo que un fichero dice distinto que el modelo (`para_fichero`), y lo que se deja."""
    mal = {k: (n, suyo[k]) for k, n in casillas.items() if k in suyo and not igual(n, suyo[k])}
    falta = {k: n for k, n in suyo.items() if k.isdigit() and isinstance(n, (int, float)) and round(n, 2) and k not in casillas}
    if mal or falta:
        yield f"{que}: distintas {mal}; sin su sitio {falta}"


@de_uno
def los_ficheros_dicen_lo_mismo(m, v):
    from facturas import cuentas
    from facturas import ficheros_aeat as F

    for t in range(1, 5):
        p = cuentas.preparar(m.b, m.año, t)
        for clave, texto in F.hacer(m.b, m.año, t)[0].items():
            modelo = clave[:3]
            m.notas[f"fichero del {modelo} de {m.año}"] += 1
            yield from en_el_fichero(f"{clave} {t}T", del_fichero(texto, modelo, m.año), _del_modelo(p, modelo, t, clave[4:]))
    if v.con_390 and not v.d["anual"]:  # del de declaración anual aún no hay modelo
        texto, problemas = F.hacer_anual(m.b, m.año)
        if texto:
            yield from en_el_fichero("390", F.leer(texto, "390", m.año)[1], v.a["390"])
        elif not any("no admite negativos" in x for x in problemas):  # con más devuelto que vendido, su diseño no lo deja
            yield f"390 sin fichero: {problemas}"


@de_uno
def el_309_es_lo_que_llega_sin_iva(m, v):
    """Quien no presenta el 303 declara en el 309, en el trimestre en que lo compra, el IVA de lo que viene de otro país de la UE o con inversión del
    sujeto pasivo, y en recargo también el de lo que es para revender: una declaración por cada clase. Lo que llega con su trimestre ya presentado
    no entra en otro: un aviso dice cuánto es. Quien presenta el 303, ninguna."""
    from facturas import cuentas, no_periodica
    from facturas.importes import eur
    from facturas.trimestre import AÑOS

    clases, espera, tarde = {nif: c for c in ("ue_bienes", "ue_servicios", "fuera", "isp") for _, nif, *_ in PROVEEDORES[c]}, Counter(), Counter()
    donde = {x["id"]: (x["t"], x["tarde"]) for x in v.p["gastos"] + v.p["tardios"] if x.get("id")}
    for d, _ in m.recibidas:
        if (clase := clases.get(d["nif_emisor"])) and v.d["sin_303"]:
            bienes, base, suyo = clase == "ue_bienes", sum(x["base"] for x in d["iva"]), (int(d["fecha"][5:7]) + 2) // 3
            cuanto = round(base * 21 / 100, 2) + (round(base * 5.2 / 100, 2) if bienes and v.d["recargo"] else 0)
            t, llega_tarde = donde[ident(d["numero_factura"])]
            if t > 4 or llega_tarde:
                tarde[t, "" if t > 4 else suyo] += cuanto
            else:
                espera[suyo, "ue" if bienes else "isp"] += cuanto
    for (t, suyo), n in tarde.items():
        if t > 4 and m.año + 1 not in AÑOS:  # del último año que se sabe preparar no hay siguiente que avise
            continue
        lista = cuentas.preparar(m.b, *((m.año + 1, 1) if t > 4 else (m.año, t)))["avisos"]
        # con el año ya presentado se prepara en el trimestre de cada una, que es donde impide seguir («por_corregir»): en el siguiente solo se dice
        grave = "ojo" if t > 4 and any(x["modelo"] == "309" and x["tarde"] for x in v.p["por_corregir"]) else "antes"
        if not any(g == grave and eur(n) in x and "309" in x and (t > 4 or f"Compras del {suyo}T" in x) for g, x in lista):
            yield f"llega tarde y no se avisa: {t} {suyo} {n:.2f}"
    sale = {(t, x.hecho): x["24"] for t in range(1, 5) for x in no_periodica.modelos(t, v.p["gastos"], v.d)}
    if mal := distintas(espera, sale):
        yield f"por sus facturas y en el modelo: {mal}"


@de_uno
def las_retenciones_del_año(m, v):
    from facturas.retenciones import modelo_111, modelo_115

    for n, hacer, k in (("190", modelo_111, "28"), ("180", modelo_115, "03")):
        a = round(sum(x["retencion"] for x in v.a["190"] if x["modelo"] == n), 2)
        b = round(sum(hacer(t, v.p["gastos"]).get(k, 0) for t in range(1, 5)), 2)
        if not igual(a, b):
            yield f"{n}: {a} en el año, {b} en los trimestres"
        pagado = ("02", "08") if n == "190" else ("02",)  # y lo que se les ha pagado
        a = round(sum(x["importe"] for x in v.a["190"] if x["modelo"] == n), 2)
        b = round(sum(hacer(t, v.p["gastos"]).get(c, 0) for t in range(1, 5) for c in pagado), 2)
        if not igual(a, b):
            yield f"{n}: se ha pagado {a} en el año y {b} en los trimestres"
    # lo pagado a un agricultor, por sus recibos: el precio y la compensación
    suyo = sum(l["base"] + l["cuota"] for f, _ in m.recibidas if f["retencion"] for l in f["iva"] if l["tipo"] in (12, 10.5))
    dice = sum(x["importe"] for x in v.a["190"] if x["clave"] == "H")
    if not v.p["tardios"] and not igual(round(suyo, 2), round(dice, 2)):
        yield f"190: a agricultores, {suyo:.2f} por sus recibos y {dice:.2f} en el modelo"


@de_uno
def los_recibos_del_campo(m, v):
    """Cada recibo hecho aquí tiene su compra, que dice lo mismo, y el anulado no la tiene."""
    from facturas import agrarios

    for x in agrarios.ver(m.b)["filas"]:
        if x["aviso"]:
            yield f"{x['numserie']}: {x['aviso']}"


@de_uno
def la_renta_es_lo_del_130(m, v):
    from facturas import renta

    irpf = v.modelos[3][1]
    if v.d["modulos"] or v.d["sociedad"] or v.d["atribucion"] or irpf.agraria:
        return
    d1 = renta.actividad_directa(v.p, m.año)[0]
    neto = irpf["01"] - irpf["02"] + irpf["dificil"] - sum(x["gasto"] for x in v.p["tardios"])
    if not igual(d1["0180"] - d1["0218"], neto):
        yield f"renta {d1['0180']} − {d1['0218']}, y el 130 da {neto:.2f}"


@de_uno
def en_directa_sale_lo_que_se_dice(m, v):
    """Lo que `conviene` enseña a quien está en módulos es lo que sale en una copia de su carpeta que está en estimación directa."""
    from facturas import conviene, renta
    from facturas.almacen import Almacen
    from facturas.bandeja import Bandeja
    from facturas.cuentas import preparar

    c = conviene.comparar(m.b, m.año, v.p)
    if not c or not c["filas"]:
        return
    copia = m.carpeta.parent / "en directa"
    shutil.copytree(m.carpeta, copia)
    b = Bandeja(copia)
    h = b.hoja(m.año)
    en_directa = {"metodo_irpf": ""} | ({"regimen_iva": ""} if v.d["simplificado"] else {}) | ({"cese": v.d["cese"].isoformat()} if v.d["cese"] else {})  # la baja se escribe con los módulos
    b.guardar_hoja(m.año, h | {"datos": h["datos"] | en_directa, "version": h["version"] + 1})
    p = preparar(b, m.año, 4)
    saldria = [renta.actividad_directa(p, m.año, variacion=Almacen(b).variacion(m.año))[0]["0231"], round(sum(x["46"] for x, _ in p["modelos"]), 2)]
    for (que, _, dice), n in zip(c["filas"], saldria):
        if que.startswith("IVA") and p["caja"]:  # lo comprado a quien está en criterio de caja se deduce al pagarlo: ahí se cuenta entero
            continue
        m.notas["en directa: " + ("IVA" if que.startswith("IVA") else "renta")] += 1
        if not igual(dice, n):
            yield f"{que}: se dice {dice} y saldría {n}"


@de_uno
def el_184_reparte_todo(m, v):
    r = v.a.get("184")
    if r and not igual(s := sum(x["atribuido"] for x in r["socios"]), r["neto"], .02):
        yield f"neto {r['neto']}, repartido {s:.2f}"


@de_uno
def el_303_mensual_es_el_trimestral(m, v):
    for k in ("27", "45", "46") if v.p["meses_303"] else ():
        a, b = round(sum(x[2][k] for x in v.p["meses_303"]), 2), round(sum(y[k] for y, _ in v.modelos), 2)
        if not igual(a, b, .02):
            yield f"casilla {k}: {a} por meses, {b} por trimestres"


@de_uno
def el_sii_da_los_303(m, v):
    """De lo que se manda al SII salen las cuotas de cada 303, que es lo que Hacienda compara: lo repercutido (con el recargo, lo comprado en la UE y la
    inversión del sujeto pasivo) y lo que se deduce, periodo a periodo. En el criterio de caja va por lo cobrado y lo pagado: solo se mira que salga."""
    from facturas.sii import Suministro, periodo_del

    if not v.d["sii"] or v.d["sin_303"] or v.d["simplificado"]:
        return

    def cuotas(contenido, etiquetas, dentro=""):
        return sum(cuotas(x, etiquetas, k) if isinstance(x, list) else float(x) if k in etiquetas else 0 for k, x in contenido)

    regs, _ = Suministro(m.b).registros(m.año)
    m.notas["registros del SII"] += len(regs)
    if v.p["caja"]:
        return
    da = {}
    for r in regs:
        if r["libro"] not in ("E", "R"):  # los bienes de inversión van una vez al año
            continue
        suma_a, cuerpo = da.setdefault(r["periodo"], Counter()), dict(r["contenido"])
        if r["libro"] == "E":
            suma_a["27"] += cuotas(r["contenido"], ("CuotaRepercutida", "CuotaRecargoEquivalencia"))
        else:
            suyo = cuerpo["FacturaRecibida"]
            suma_a["45"] += cuotas(suyo, ("CuotaDeducible",))
            de_la_ue = dict(suyo)["ClaveRegimenEspecialOTrascendencia"] == "09"
            suma_a["27"] += cuotas(suyo if de_la_ue else dict(dict(suyo)["DesgloseFactura"]).get("InversionSujetoPasivo", []), ("CuotaSoportada",))
    for x in v.p["ingresos"]:  # lo que no se puede mandar por no llevar número
        if not x["numero"] and not x.get("que_es"):
            da.setdefault(periodo_del(x["fecha"], v.d["mensual"]), Counter())["27"] += x["cuota"] + (x.get("recargo") or 0)
    los_303 = [((m.año, int(per) if per.isdigit() else per), x) for per, _, x in v.p["meses_303"] or ()] or [((m.año, f"{t}T"), x) for t, (x, _) in enumerate(v.modelos, 1)]
    for periodo, x in los_303:
        suyo = da.pop(periodo, {})
        m.notas["303 cotejado con el SII"] += 1
        for k, n in (("27", x["27"]), ("45", x["45"] - x.get("43", 0) - x.get("44", 0))):  # sin las regularizaciones, que no son de una factura
            if not igual(suyo.get(k), n, .02):
                yield f"{periodo[1]}, casilla {k}: {suyo.get(k, 0):.2f} con el SII y {n:.2f} en el 303"
    if da:
        yield f"periodos del SII sin 303: {sorted(map(str, da))}"


@de_uno
def el_347_a_mano(m, v):
    """De cada proveedor, lo del 347 echando la cuenta por otro lado, con las facturas tal como llegaron (la que entra con todo presentado, en el
    del año siguiente)."""
    if m.caja or v.d["modulos"] or v.d["sin_303"] or v.d["sii"] or any(CAJA in t for _, t in m.recibidas):
        return
    por, retiene = Counter(), {f["nif_emisor"] for f, _ in m.recibidas if f["retencion"]}
    adelantado = {f["datos"]["numero_factura"]: f["suplido"]["importe"] for f in m.b.todas() if f.get("suplido")}  # lo que la agencia pagó en la aduana
    tarde = {x["numero"] for x in v.p["tardios"]}
    for f, _ in m.recibidas:
        nif = f["nif_emisor"]
        if nif and nif not in retiene and f["numero_factura"] not in tarde and (nif[1].isdigit() or not nif[:2].isalpha()):  # de aquí
            por[nif] += sum(x["base"] + x["cuota"] for x in f["iva"]) + (f["recargo"] or 0) - adelantado.get(f["numero_factura"], 0)
    hay = {x["nif"]: x["total"] for x in v.a["347"] if x["clave"] == "A"}
    for nif, n in por.items():
        if abs(n) > 3005.06 and not igual(hay.get(nif), n, .02):
            yield f"{nif}: {n:.2f} a mano, {hay.get(nif)} en el 347"


@de_uno
def la_aduana_se_casa(m, v):
    """Lo que la agencia adelantó se quita de su factura y no de otra: siempre si nombra el DUA; si no, y no se sabe de cuál es, con su aviso."""
    todas, avisos = {f["datos"]["numero_factura"]: f for f in m.b.todas()}, " ".join(x for _, x in v.p["avisos"] if "aduana" in x)
    for i, (duas, pago, cita) in m.adelanta.items():
        s = todas[i].get("suplido")
        if s and (sorted(s["duas"]) != sorted(duas) or not igual(s["importe"], pago)):
            yield f"{i}: pagó {pago} de {duas}, y se quita {s}"
        elif not s and (cita or i not in avisos and not v.d["sin_303"]):
            yield f"{i}: pagó {pago} de {duas} (los nombra: {cita}) y no se quita nada"
    for n, f in todas.items():
        if f.get("cobrada") and f["cobrada"]["numero"] not in m.adelanta:
            yield f"{n}: cobrado en {f['cobrada']['numero']}, que no es de una agencia"


@de_uno
def el_dinero_de_los_clientes(m, v):
    """Las provisiones y los suplidos no mueven ningún impuesto ni el resultado: sin ellos sale todo igual (menos en criterio de caja, donde la provisión que
    paga la factura es un cobro, y si se recupera el IVA de lo que no se cobra). Lo que queda en la contabilidad es lo pendiente."""
    from facturas import fondos
    from facturas.emitir import Emision

    if not (hay := fondos.todo(m.b)):
        return
    if v.r:
        saldo, queda = Counter(), Counter()
        for x in (y for a in v.r["asientos"] if a["orden"] < 10 for y in a["apuntes"]):
            saldo[x["cuenta"][:3]] += x["debe"] - x["haber"]
        for x in hay:
            queda[fondos.CUENTA[x["clase"]]] += x["queda"] * (1 if x["clase"] == "suplido" else -1)
        if mal := {k: (round(saldo[k], 2), round(queda[k], 2)) for k in ("438", "440") if not igual(saldo[k], queda[k])}:
            yield f"en la contabilidad y pendiente: {mal}"
    sin = Mundo(m.semilla, m.carpeta.parent / "sin fondos", m.año, clase=m.pedida, con_fondos=False).crear().declara()
    emitido = [[(f["numserie"], f["total"]) for f in Emision(x.b).todas()] for x in (m, sin)]
    if m.caja or emitido[0] != emitido[1]:  # lo que pagó la provisión no se recupera: esa rectificativa es otra o no sale, y lo de detrás cambia
        return
    m.notas["con fondos y sin ellos"] += 1
    otro = Visto(sin)
    dinero = ("cuenta 430", "cuenta 438", "cuenta 440", "cuenta 550", "cuenta 551", "cuenta 555", "cuenta 570", "cuenta 572")
    a, b = v.numeros(), otro.numeros()
    if mal := {k: x for k, x in distintas(a, b).items() if not k.startswith(dinero)}:
        yield f"con ellos y sin ellos: {dict(list(mal.items())[:8])}"
    if not igual(*(sum(n for k, n in x.items() if k.startswith(dinero)) for x in (a, b)), .02):
        yield "el dinero y lo que deben los clientes no suman lo mismo con ellos que sin ellos"


RARO = re.compile(r"\bnan\b|\bNone\b|\{|\}|\binf\b|\d{4}-\d{2}-\d{2}|(?<![\d.,-])\d+\.\d{2} €|(?<![\d.,])\d{4,},\d{2} €| ,|\(\)|  ")


@de_uno
def los_textos_son_para_una_persona(m, v):
    """Ni fechas al revés, ni importes a la inglesa, ni nada sin valor, en ningún aviso ni en su manera llana."""
    from facturas import cuentas, niveles

    avisos = {x for t in range(1, 5) for _, x in cuentas.preparar(m.b, m.año, t)["avisos"]} | {*v.a["avisos"]}
    for x in sorted(avisos):
        for y in {x, niveles.aviso(x)}:
            if s := RARO.search(re.sub(r"«[^»]*»", "«»", y)):
                yield f"«{s[0]}» en: {y[:240]}"


def _otra(m, carpeta, recibidas, ingresos, otros, bienes):
    """Otra carpeta con lo de `m` metido de otra forma."""
    from facturas.cuentas import guardar_bienes

    o = Mundo(m.semilla, carpeta, m.año, clase=m.clase)
    o.b.negocio, o.datos, o.modulos, o.participes, o.tratos, o.ingresos, o.otros = dict(m.b.negocio), m.datos, m.modulos, m.participes, m.tratos, ingresos, otros
    for d, texto in recibidas:
        o.mete(d, texto)
    o.guarda()
    if bienes:
        guardar_bienes(o.b, o.b.bienes["version"], [dict(x) for x in bienes])
    return o.declara()


@de_uno
def da_igual_el_orden(m, v):
    """Metido todo de una vez y en otro orden, sale lo mismo, avisos incluidos."""
    if m.presenta or m.emitidas:
        return
    r = random.Random(m.semilla + 7)

    def baraja(xs):
        return r.sample(xs, len(xs))
    o = Visto(_otra(m, m.carpeta.parent / "otra", baraja(m.recibidas), {t: baraja(x) for t, x in m.ingresos.items()}, {t: baraja(x) for t, x in m.otros.items()}, baraja(m.bienes)))
    if mal := distintas(v.numeros(), o.numeros()):
        yield f"{dict(list(mal.items())[:8])}"
    # una lista puede ir en otro orden; que el recibo sea de un pescador, a quien no se le retiene, solo se sabe del que se hizo aquí; y a la otra carpeta no se llevan los ficheros leídos
    sobran = ("Facturas sin leer en la carpeta", *(["Recibos de agricultores o ganaderos sin"] if m.con_recibos else []))
    a, b = ({" ".join(sorted(re.findall(r"\w+", x))): x for _, x in y.p["avisos"] if not x.startswith(sobran)}
            for y in (v, o))
    for k in sorted({*a} ^ {*b})[:3]:
        yield f"aviso solo en una: {(a.get(k) or b.get(k))[:260]}"


@de_uno
def juntar_las_dos_mitades(m, v):
    """Partido en dos carpetas y juntado, sale lo mismo."""
    from facturas import juntar
    from facturas.bandeja import Bandeja

    if m.presenta or m.emitidas:
        return
    r, d = random.Random(m.semilla + 9), m.carpeta.parent

    def parte(xs):
        suyo = [r.random() < .5 for _ in xs]
        return [x for x, y in zip(xs, suyo) if y], [x for x, y in zip(xs, suyo) if not y]
    recibidas, ingresos, otros = parte(m.recibidas), {t: parte(x) for t, x in m.ingresos.items()}, {t: parte(x) for t, x in m.otros.items()}
    for i in (0, 1):
        _otra(m, d / f"mitad{i}", recibidas[i], {t: x[i] for t, x in ingresos.items()}, {t: x[i] for t, x in otros.items()}, [] if i else m.bienes)
    juntar.juntar(d / "junta", [d / "mitad0", d / "mitad1"])
    if mal := distintas(v.numeros(), Visto(m, Bandeja(d / "junta")).numeros()):
        yield f"{dict(list(mal.items())[:8])}"


@de_uno
def desde_lo_que_presento_otro_programa(m, v):
    """Con solo los justificantes de los primeros trimestres (y nada suyo en la carpeta), el 130 y el 303 del cuarto salen igual que con todo."""
    from facturas import trimestre

    if m.presenta or m.emitidas or v.p["meses_303"] or v.d["sociedad"] or v.d["modulos"] or any(x.no_toca for _, x in v.modelos):
        return
    hasta, baila = random.Random(m.semilla + 11).choice([1, 2, 3]), trimestre.BAILA
    quedan = {t: x if int(t) > hasta else [] for t, x in m.ingresos.items()}, {t: x if int(t) > hasta else [] for t, x in m.otros.items()}
    o = _otra(m, m.carpeta.parent / "desde", [x for x in m.recibidas if (int(x[0]["fecha"][5:7]) + 2) // 3 > hasta], *quedan, m.bienes)

    def del_papel(x):
        return {k: n for k, n in x.items() if k.isdigit()}
    o.b.cierres = {m.año: {q: {"facturas": [], "externo": True, "303": del_papel(v.modelos[q - 1][0]), "130": {} if v.d["atribucion"] else del_papel(v.modelos[q - 1][1]),
                               "participes": {k: del_papel(x[q]) for k, x in v.p["130s"].items() if q in x}} for q in range(1, hasta + 1)}}
    try:
        trimestre.BAILA = .02, 0  # aquí cuenta cada céntimo
        w = Visto(o)
    finally:
        trimestre.BAILA = baila
    # los gastos de cada comunero (su cuota) no se separan en su justificante: lo de difícil justificación sale con ellos dentro
    propios = {k: sum(x["gasto"] for x in xs) for k, xs in v.p["propios"].items()} if v.d["atribucion"] else {}
    de_uno_ = {k: (x[4], w.p["130s"][k][4]) for k, x in v.p["130s"].items() if 4 in x} if v.d["atribucion"] else {"": (v.modelos[3][1], w.modelos[3][1])}
    for k, (era, es) in de_uno_.items():
        suyos = [x[q] for q in range(1, hasta + 1)] if (x := v.p["130s"].get(k)) else [y for _, y in v.modelos[:hasta]]
        # la prorrata del año sale de todas sus ventas y compras; y si los abonos pasan de los gastos, parece que no se restó lo de difícil justificación
        if v.p["prorrata"] or v.p["regularizacion"] or any(0 <= y["02"] < y["dificil"] for y in suyos if "02" in y):
            continue
        m.notas["130 desde lo presentado"] += bool(es.falta)
        era, es = ({c: n for c, n in del_papel(x).items() if not es.agraria or c > "07"} for x in (era, es))  # el del campo no va sumando: su apartado I es a cero
        if mal := distintas(era, es, .06 + propios.get(k, 0) * .05):
            yield f"{hasta} trimestres fuera, 130 {k}: {mal}"
    if not (v.p["prorrata"] or v.p["regularizacion"] or v.p["caja"] or v.d["anual"]) and (mal := distintas(del_papel(v.modelos[3][0]), del_papel(w.modelos[3][0]))):
        yield f"{hasta} trimestres fuera, 303: {mal}"


def _de_sus_libros(v, callan, sin):
    """Las cifras que se pueden sacar de los libros de un negocio y de lo que presentó. No están la contabilidad, los empleados de uno en uno (el formato de
    Hacienda no lleva su NIF) ni los trimestres ya presentados; y una sociedad solo tiene el libro del IVA, que no dice lo que retiene ni qué es de gasto.
    `callan` y `sin`: de quién no dicen todo (`traido_de_sus_libros`)."""
    sale, todas = Counter(), v.numeros()
    if v.d["atribucion"]:  # lo que presenta cada uno, y no la suma
        todas = {k: n for k, n in todas.items() if k[:3] != "130"} | {f"130 {t}T {nif} {k}": n for nif, x in v.p["130s"].items() for t, c in x.items() for k, n in cifras(c).items()}
    for k, n in todas.items():
        t = re.match(r"\d{3} ([1-4])T ", k)
        if (k.startswith("cuenta") or k == "111 (retenciones) 01" or t and int(t[1]) <= v.m.presenta or v.m.presenta == 4 and k[:3] in ("111", "115")
                or k.endswith(" 347") and any(nif in k for nif in callan) or sin and k in ("390 232", "390 656", "390 657")
                or v.d["sociedad"] and k[:4] != "303 " and k not in ("390 47", "390 64", "390 65", "390 84", "390 86", "390 95", "390 97")):
            continue
        sale["190 empleados" if k[:4] == "190 " and " A " in k + " " else k] += n
    return sale


@de_uno
def traido_de_sus_libros(m, v):
    """Los libros del año y los ficheros con que se presentó cada trimestre, dejados de cualquier manera en una carpeta vacía (`venir`): sale lo mismo."""
    from facturas import cuentas, venir
    from facturas.bandeja import Bandeja

    pr, sin_retener = v.p["prorrata"], [x for x in v.p["ingresos"] if not x["ingreso"]]
    # el 303 de cada mes o de todo el año no se trae; con la prorrata especial (o al 0 %) no se sabe para qué es cada compra; el libro de una sociedad no
    # dice qué se vendió que no cuente en ella; y en módulos, el DUA de un bien de poco importe es como el de una mercancía
    if (v.p["meses_303"] or v.d["anual"] or pr and (pr["especial"] or not pr["provisional"] or v.d["sociedad"] and sin_retener)
            or v.d["modulos"] and any(x.get("dua") and x.get("menor") for x in v.p["gastos"])):
        return
    for t in range(1, m.presenta + 1):  # sin el fichero de uno (no se podía hacer), no es lo mismo
        m303, m130 = v.modelos[t - 1]
        if not v.d["sin_303"] and f"{m.año}_{t}T_303.txt" not in m.presentado or not v.d["sociedad"] and not m130.no_toca and not any(f"_{t}T_13" in n for n in m.presentado):
            return
    libros = [(f.name, f.read_bytes()) for f in cuentas.ficheros(m.b, m.año, 4)[1] if f.suffix == ".xlsx" and f.name.startswith(str(m.año))]
    (carpeta := m.carpeta.parent / "de sus libros").mkdir()
    b = Bandeja(carpeta)
    b.negocio = m.b.negocio
    for año in (m.año - 1, m.año):  # lo que escribiría una persona de cómo es el negocio
        if (h := m.b.hoja(año)).get("version"):
            b.guardar_hoja(año, b.hoja(año) | {k: h[k] for k in ("datos", "modulos", "ajustes", "participes") if k in h})
    llega, dejados = venir.Venida(b), libros + sorted((n, x) for n, x in m.presentado.items() if "T_309" not in n)  # ese no se lee: sale de las compras
    for n, crudo in random.Random(m.semilla + 13).sample(dejados, len(dejados)):
        llega.dejar(n, crudo)
    if error := (antes := llega.ver())["error"]:
        yield f"no se puede traer: {error}"
        return
    for x in antes["ficheros"]:
        if x["mal"] or x["pregunta"]:
            yield f"{x['nombre']}: {x['mal'] or 'pregunta de qué es'}"
    llega.traer()
    m.notas["negocios traídos de sus libros"] += 1
    # ningún libro dice la retención de un bien vendido (por ella no va en el 347) ni que algo que no se deduce llegó con el año presentado
    sin = {x["nif"] for x in v.p["tardios"] if not x["deducible"]}
    callan = sin | {x["nif"] for x in v.p["ingresos"] if x["retencion"] and not x["ingreso"]}
    mal = distintas(_de_sus_libros(v, callan, sin), _de_sus_libros(Visto(m, b), callan, sin), .021)
    if mal := {k: (x, y) for k, (x, y) in mal.items() if abs(x - y) > abs(x) * (1e-4 if k.endswith("amortizacion") else 1e-6)}:
        yield f"{len(mal)}: {dict(list(mal.items())[:8])}"


@de_uno
def lo_presentado_no_se_mueve(m, v):
    """Al presentar un trimestre sus casillas no cambian, y al deshacerlo todo queda como estaba."""
    from facturas import cuentas

    if m.presenta or v.p["meses_303"]:
        return
    antes = v.numeros()
    for que, hacer, trimestres in (("al presentar", cuentas.presentar, (1, 2)), ("al deshacer", cuentas.deshacer_presentado, (2, 1))):
        for t in (t for t in trimestres if t >= m.primero):
            hacer(m.b, m.año, t)
        if mal := {k: x for k, x in distintas(antes, Visto(m).numeros()).items() if que == "al deshacer" or not k.startswith("cuenta")}:
            yield f"{que}: {dict(list(mal.items())[:8])}"


@de_uno
def los_plazos_dicen_lo_de_los_modelos(m, v):
    """Lo que «Inicio» dice que hay que presentar y pagar es lo de cada modelo, una vez y ninguno de menos; y la tesorería resta eso mismo, el
    mismo día. Al acabar el 1.º y el 4.º trimestre (en este, las retenciones van diez días antes). De lo que ya consta como presentado, lo que se presentó."""
    from facturas import cuentas, rectificar, resumen, tesoreria
    from facturas import no_periodica
    from facturas.pasos import SE_PAGAN

    b, año = m.b, m.año
    for hoy, t in ((date(año, 4, 2), 1), (date(año + 1, 1, 4), 4)):
        # el 390 vence con el 4.º trimestre, en su propia línea
        filas = [x for x in resumen.ver(b, hoy)["plazos"] if (x["año"], x["t"]) == (año, t) or t == 4 and x["año"] == año and x["modelos"] == ["390"]]
        dicho = Counter((modelo, x.get("mes") or "") for x in filas for modelo, _ in x["importes"])
        if varios := [k for k, n in dicho.items() if n > 1]:
            yield f"{t}T: dos veces {varios}"
        dicho = {(modelo, x.get("mes") or ""): n for x in filas for modelo, n in x["importes"] if modelo != "349" and not (modelo == "390" and v.d["anual"])}
        de_verdad = Counter()
        cobra = 0  # los pagos a cuenta del IVA en declaración anual: no se presentan, los cobra Hacienda
        for x in cuentas.ver(b, año, t)["modelos"]:
            if x.get("cobra"):
                cobra += x["resultado"]
            elif x["nombre"] != "349" and not x.get("no_toca"):  # en una comunidad de bienes, un 130 por persona: lo negativo de uno no resta a otro
                c = b.meses_303.get(año, {}).get(x["codigo"]) if x.get("codigo") else b.cierres.get(año, {}).get(t)
                hecho_ = f":{[h for h, (_, de) in no_periodica.HECHOS.items() if de == x['de']][0]}" if x["nombre"] == "309" else f":{x['quien']}" if x.get("quien") else ""
                salio = rectificar.salio(c, x["nombre"] + hecho_) if c else None
                n = x["resultado"] if salio is None else salio
                de_verdad[x["nombre"], x.get("periodo") or ""] += max(0, n) if x.get("de") else n
        if not igual(cobra, sum(c["importe"] or 0 for x in filas for c in x.get("cargos", ()))):
            yield f"{t}T: Hacienda cobra {cobra} y en «Inicio» sale {[x.get('cargos') for x in filas]}"
        if mal := {k: (n, de_verdad.get(k)) for k, n in dicho.items() if not igual(n, de_verdad.get(k))}:
            yield f"{t}T, en «Inicio» y en el modelo: {mal}"
        meses = {k[1] for k in dicho if k[1]}  # con el SII, los 303 de los dos primeros meses ya han vencido
        if faltan := [k for k, n in de_verdad.items() if n > .01 and k not in dicho and not (k[1] and k[1] not in meses)]:
            yield f"{t}T: no salen en «Inicio» {faltan}"
        inicio, restado = Counter(), Counter()
        for x in filas:
            inicio[x["fecha"]] += sum(c["importe"] or 0 for c in x.get("cargos", ()))
            for modelo, n in x["importes"]:
                if modelo in SE_PAGAN and n > 0 and not (v.d["atribucion"] and modelo in ("130", "131")):  # lo paga cada uno, no la comunidad
                    inicio[x["fecha"]] += n
        for x in tesoreria.impuestos(b, hoy, date.fromordinal(hoy.toordinal() + resumen.HORIZONTE), hoy)[0]:
            restado[x["fecha"]] += 0 if x["estimado"] else x["importe"]
        if mal := distintas(inicio, restado):
            yield f"{t}T, en «Inicio» y en la tesorería: {mal}"


@de_uno
def nada_se_rompe(m, v):
    """Todas las pantallas de esa carpeta salen, y lo que dan se puede mandar al navegador."""
    from facturas import cierre, cuentas, para_decidir, pasos, renta, resumen, revision, tesoreria
    from facturas.trimestre import AÑOS

    b, hoy = m.b, date(m.año + 1, 1, 12)
    cosas = {f"trimestre {t}": lambda t=t: cuentas.ver(b, m.año, t) for t in range(1, 5)} | {
        "año": lambda: cuentas.ver_anual(b, m.año), "ficheros": lambda: cuentas.ficheros(b, m.año, 4) and None, "ficheros del año": lambda: cuentas.ficheros_anual(b, m.año) and None,
        "resumen": lambda: resumen.ver(b, hoy), "para decidir": lambda: para_decidir.ver(b, hoy), "revisión": lambda: revision.alertas(b, hoy), "tesorería": lambda: tesoreria.prevision(b, hoy),
        "cierre": lambda: cierre.lista(b, m.año), "pasos": lambda: pasos.ver(b, hoy)}
    if m.año + 1 in AÑOS:
        cosas["año nuevo"] = lambda: cuentas.ver(b, m.año + 1, 1)
    if not (v.d["sociedad"] or v.d["atribucion"]) and (renta.DATOS / f"{m.año}.json").exists():  # hasta que salga el modelo de ese año no hay reglas
        cosas["renta"] = lambda: renta.calcular(b, m.año) and None
    for que, hacer in cosas.items():
        try:
            json.dumps(hacer(), allow_nan=False)
        except Exception as e:
            yield f"{que}: {fallo(e)}"


def _comprobar(cuales, solo, *cosas):
    mal = []
    for n, f in cuales.items():
        if not solo or n in solo:
            try:
                mal += [(n, x) for x in f(*cosas)]
            except Exception as e:
                mal.append((n, fallo(e)))
    return mal


def revisar(semilla, carpeta, solo=(), clase=None, año=AÑO):
    m = Mundo(semilla, carpeta / "carpeta", año, clase=clase).crear().declara()
    return m.clase + " (IVA anual)" * m.anual, _comprobar(UNO, solo, m, Visto(m)), m.notas


# ---------------------------------------------------------------- dos años seguidos
class Dos:
    def __init__(self, semilla, carpeta, clase=None):
        r = random.Random(semilla)
        self.uno = Mundo(semilla, carpeta / "carpeta", clase=clase).crear(r.choice([0, 4, 4, 4]))
        self.antes = Visto(self.uno.declara()).numeros()
        self.otro = Mundo(semilla + 500_000, carpeta / "carpeta", AÑO + 1, antes=self.uno).crear().declara()
        self.b, self.v = self.otro.b, (Visto(self.uno), Visto(self.otro))


@de_dos
def se_abre_como_se_cerro(c):
    a, b = (v.r for v in c.v)
    if not a or not b:
        return

    def saldos(r, cual):
        s = Counter()
        for x in (y for z in r["asientos"] if z["concepto"] == cual for y in z["apuntes"]):
            s[x["cuenta"]] += x["debe"] - x["haber"]
        return s
    for año, r in ((AÑO, a), (AÑO + 1, b)):
        for x in r["comprobaciones"]:
            if not x["cuadra"]:
                yield f"{año}: {x['que']}: contabilidad {x['contabilidad']}, modelos {x['modelos']}"
    cierre, apertura = saldos(a, "Asiento de cierre"), saldos(b, "Asiento de apertura")
    propias = {"100", "102", "112", "113", "1148", "1149", "118", "120", "121", "129", "526", "550", "551"}  # entre ellas se reparte el resultado
    if mal := {k: (round(-cierre[k], 2), round(apertura[k], 2)) for k in {*cierre, *apertura} - propias if not igual(-cierre[k], apertura[k])}:
        yield f"cierre y apertura: {mal}"
    x, y = -sum(cierre[k] for k in propias), sum(apertura[k] for k in propias)
    if not igual(x, y, .02):
        yield f"fondos propios: {x:.2f} al cerrar, {y:.2f} al abrir"


@de_dos
def lo_que_queda_a_compensar_sigue(c):
    a, b = c.v
    if a.d["sin_303"] or a.p["meses_303"] or b.p["meses_303"] or not c.uno.presenta:
        return  # de un año sin presentar no pasa solo: hay un aviso
    # lo que se presentó, que puede no ser lo que sale ahora: una compra que llega después corrige su 303. En declaración anual, lo de antes se compensa en la de enero
    x, y = c.b.cierres[AÑO][4]["303"], b.modelos[3 if b.d["anual"] else 0][0]
    queda = x.get("87", 0) + (0 if x.get("73") else max(0, -x["71"]))
    if not igual(y.get("110"), queda):
        yield f"4T del primero: 71 {x.get('71')}, 87 {x.get('87')}, 73 {x.get('73')}; 110 del 1T del segundo: {y.get('110')}"


@de_dos
def el_390_cierra(c):
    """Salvo con un 303 por corregir: la compra cuyo IVA declara quien compra que llega con el año presentado va en el de su trimestre, y hasta entonces no puede cuadrar."""
    for v in c.v:
        x = v.a["390"]
        if v.con_390 and not v.d["anual"] and not any(y["modelo"] == "303" for y in v.p["por_corregir"]) and not igual(x.get("86"), x.get("95", 0) - x.get("97", 0) - x.get("98", 0) - x.get("662", 0)):
            yield f"{v.m.año}: 86 {x.get('86')} = 95 {x.get('95')} − 97 {x.get('97')} − 98 {x.get('98')} − 662 {x.get('662')}"


@de_dos
def el_primero_no_se_mueve(c):
    """Con el segundo año metido, el primero sale igual."""
    if mal := {k: x for k, x in distintas(c.antes, c.v[0].numeros()).items() if not k.startswith("cuenta")}:
        yield f"{dict(list(mal.items())[:8])}"


@de_dos
def los_ficheros_del_segundo(c):
    """Cada año, con el diseño de registro que le toca."""
    yield from los_ficheros_dicen_lo_mismo(c.otro, c.v[1])


@de_dos
def lo_amortizado_no_pasa_del_valor(c):
    por = Counter()
    for x in (x for v in c.v for x in v.p["gastos"] + v.p["tardios"] if x.get("bien")):
        por[x["bien"]] += x["gasto"]
    for x in c.b.bienes["lista"]:
        if (n := por[x.get("id") or x["nombre"]]) > float(x["valor"]) + .01:
            yield f"{x['nombre']}: {n:.2f} de {x['valor']}"


@de_dos
def el_iva_en_caja_sale_todo(c):
    """De las facturas del primer año en criterio de caja, su IVA está entero en los 303 de los dos."""
    for que in ("ingresos", "gastos") if c.uno.caja else ():
        quiere, hay = Counter(), Counter()
        for x in (x for x in c.v[0].p[que] if x.get("en_caja")):
            quiere[x["numero"]] += x["cuota"]
        for x in (x for v in c.v for x in (v.p["caja"] or {"piezas": []})["piezas"]):
            if x["venta"] == (que == "ingresos") and x["numero"] in quiere:
                hay[x["numero"]] += x["cuota"]
        if mal := distintas(quiere, hay):
            yield f"{que}: {mal}"


@de_dos
def los_textos_de_los_dos_son_para_una_persona(c):
    for v in c.v:
        yield from (f"{v.m.año}: {x}" for x in los_textos_son_para_una_persona(v.m, v))


def dos(semilla, carpeta, solo=(), clase=None):
    c = Dos(semilla, carpeta, clase)
    return c.uno.clase, _comprobar(DOS, solo, c), c.uno.notas + c.otro.notas
