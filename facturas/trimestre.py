"""Borradores del 303 y del 130 a partir de apuntes. Cada casilla guarda las líneas de las que sale.

Las reglas son las de la Agencia Tributaria para calcular las casillas desde los libros registro (sede, Pre303, «Especificaciones
del cálculo de las casillas») y las del 130. Solo régimen general y estimación directa simplificada; la prorrata, de `prorrata` (se aplica al leer las facturas y se regulariza en el
4.º trimestre con `regularizacion`).

Un apunte es una línea de una factura: {"t": trimestre 1-4, "base", "tipo", "cuota"} y además
  en ingresos: "ingreso" y "retencion";
  en gastos: "deducible" (parte de la cuota), "gasto" (lo que cuenta en el 130), "inversion" y "clave" ("09" comprada en otro país
  de la UE, "ISP" inversión del sujeto pasivo: en las dos el IVA lo declara quien compra, y por eso va en los dos lados).
"""

import re

from .bienes import de_inversion
from .importes import coma

CASILLAS_IVA = {4: ("01", "03"), 10: ("04", "06"), 21: ("07", "09")}
# Ventas sin IVA (las emitidas dicen por qué: la causa de VERI*FACTU), en «Información adicional» del 303 (instrucciones de 2026):
# 59 entregas intracomunitarias exentas (art. 25) y servicios intracomunitarios; 60 exportaciones y asimiladas (arts. 21 a 24);
# 120 no sujetas por reglas de localización; 122 aquellas en las que el IVA lo declara quien compra (S2, inversión del sujeto pasivo). Las
# exentas del art. 20 (E1), las de otra causa (E6) y las no sujetas por los arts. 7 y 14 (N1) no tienen casilla en el 303 trimestral.
SIN_IVA = {"E2": "60", "E3": "60", "E4": "60", "E5": "59", "S2": "122"}
# Recargo de equivalencia cobrado a clientes en ese régimen: tipo → (base, cuota) (instrucciones del 303 de 2026). Lo que se devuelve, a 25 y 26.
RECARGO_303 = {1.75: ("156", "158"), 0.5: ("168", "170"), 1.4: ("19", "21"), 5.2: ("22", "24")}


def casilla_sin_iva(x):
    """Casilla del 303 de una venta sin IVA, o None si no va en ninguna."""
    if x.get("oss"):  # ventanilla única: no sujeta por localización acogida a ella (123), no la 120
        return "123"
    if x.get("causa") == "N2":  # un servicio a una empresa de otro país de la UE es intracomunitario (va también al 349)
        from .verifactu import UE

        return "59" if x.get("pais") in UE and x.get("nif") and not x.get("particular") else "120"  # a un particular, no
    return SIN_IVA.get(x.get("causa"))
# Real Decreto-ley 43/2026 (BOE-A-2026-24701): en vigor desde el 26-11-2026 y convalidado por la Diputación Permanente del Congreso el
# 22-12-2026 (por la prensa de ese día; falta ver el acuerdo en el BOE). Con False volverían las reglas de antes: difícil justificación y
# reducción de módulos del 5 % en el 4T de 2026, pago fraccionado del 130 del 20 % y sin la declaración anual del IVA en 2027.
RDL_43_2026 = True
# Gastos de difícil justificación: parte del beneficio y tope anual (art. 30 del Reglamento del IRPF). El aumento de 2026 solo cuenta
# desde el 4.º trimestre (disp. adic. 67.ª de la Ley del IRPF, que añade el RDL 43/2026).
DIFICIL = {2024: (5, 2000), 2025: (5, 2000), 2026: (5, 2000), 2027: (5, 2000), **({(2026, 4): (10, 3000)} if RDL_43_2026 else {})}
AÑOS = sorted(k for k in DIFICIL if isinstance(k, int))
# Lo que se resta cada trimestre según el beneficio del año anterior (art. 110.3.c del Reglamento del IRPF)
MINORACION = ((9000, 100), (10000, 75), (11000, 50), (12000, 25))


class Modelo(dict):
    """Casilla → importe. `lineas[casilla]` son los apuntes que la forman. En un 130, `no_toca`: por qué no hay que presentarlo (`pagos_130`);
    `agraria`: va por el apartado II, y `sin_saber`: no consta nada de ese trimestre (`no_consta`)."""

    no_toca, agraria, sin_saber = "", False, False

    def __init__(self):
        super().__init__()
        self.lineas, self.falta = {}, {}  # `falta`: lo de los trimestres de antes que no está en la carpeta y sale de su justificante (`lo_que_falta`)

    def sumar(self, casilla, apunte, importe):
        self[casilla] = round(self.get(casilla, 0) + importe, 2)
        self.lineas.setdefault(casilla, []).append((apunte, importe))

    def suma(self, *casillas):
        return round(sum(self.get(c, 0) for c in casillas), 2)


def modelo_303(t, ingresos, gastos, pendiente=0, regularizacion=None, devolver=False):
    """`pendiente`: IVA a compensar que queda de trimestres anteriores. `regularizacion`: {"43": bienes de inversión, "44": prorrata
    definitiva, "apunte": de dónde sale}, solo en el último trimestre. `devolver`: se pide la devolución del saldo (al acabar el año,
    art. 115.Uno de la Ley del IVA; cada mes en el registro de devolución mensual, art. 116): todo lo pendiente se aplica (78 = 110) y
    el resultado es el saldo entero. El formulario de la AEAT no admite una devolución que deje algo a compensar (error 5133 de su
    servicio de validación, 22-dic-2026)."""
    m = Modelo()
    for x in ingresos:
        base = x.get("rebaja", x["base"])  # de lo que un cliente no ha pagado, la base cuyo IVA se recupera (`impagos`)
        if x["t"] == t and x["cuota"]:
            par = ("14", "15") if x["cuota"] < 0 else CASILLAS_IVA.get(x["tipo"])
            if not par:
                raise ValueError(f"no hay casilla para un IVA del {coma(x['tipo'])} %")
            m.sumar(par[0], x, base), m.sumar(par[1], x, x["cuota"])
        elif x["t"] == t and (c := casilla_sin_iva(x)):
            m.sumar(c, x, x["base"])
        if x["t"] == t and x.get("recargo"):
            par = ("25", "26") if x["recargo"] < 0 else RECARGO_303.get(x.get("recargo_tipo"))
            if not par:
                raise ValueError(f"no hay casilla para un recargo del {x.get('recargo_tipo')} %")
            m.sumar(par[0], x, base), m.sumar(par[1], x, x["recargo"])
    for x in gastos:
        if x["t"] != t or not x["cuota"]:
            continue
        comunitaria = x.get("clave") == "09"
        if x.get("clave"):
            par = ("14", "15") if x["cuota"] < 0 else ("10", "11") if comunitaria else ("12", "13")
            m.sumar(par[0], x, x["base"]), m.sumar(par[1], x, x["cuota"])
        if x.get("agraria"):  # la compensación de un agricultor, también la de un abono (así la suma Hacienda desde los libros)
            if x["deducible"]:
                m.sumar("42", x, x["deducible"])
        elif x["deducible"]:
            par = (("40", "41") if x["cuota"] < 0 else ("38", "39") if comunitaria and de_inversion(x) else ("36", "37") if comunitaria
                   else ("34", "35") if x.get("dua") and de_inversion(x) else ("32", "33") if x.get("dua")  # lo que pasó por la aduana
                   else ("30", "31") if de_inversion(x) else ("28", "29"))
            m.sumar(par[0], x, x.get("rebaja", x["base"])), m.sumar(par[1], x, x["deducible"])
    for c in ("43", "44"):
        if (regularizacion or {}).get(c):
            m.sumar(c, regularizacion["apunte"], regularizacion[c])
    m["27"] = m.suma("03", "06", "09", "11", "13", "15", "158", "170", "21", "24", "26")
    m["45"] = m.suma("29", "31", "33", "35", "37", "39", "41", "42", "43", "44")
    m["46"] = round(m["27"] - m["45"], 2)
    m["110"] = round(pendiente, 2)
    m["78"] = m["110"] if devolver else min(m["110"], max(0, m["46"]))
    m["87"] = round(m["110"] - m["78"], 2)
    m["71"] = round(m["46"] - m["78"], 2)
    if devolver and m["71"] < 0:
        m["73"] = round(-m["71"], 2)  # «a devolver», como en el justificante: así lo presentado dice que se pidió
    return m


def porcentaje_130(año, cifra_negocios=None):
    """El 20 % del beneficio; desde 2027, el 19 % si la cifra de negocios del último año declarado en la renta no llegó a 250.000 €
    (art. 101.11.a de la Ley del IRPF, en la redacción del RDL 43/2026). Sin ese dato se da por hecho que no llegó."""
    if año >= 2027 and RDL_43_2026 and (cifra_negocios is None or cifra_negocios < 250000):
        return 19
    return 20


def modelo_130(año, t, ingresos, gastos, anteriores=(), beneficio_anterior=None, pct=20, regularizacion=None, normal=False, agraria=False,
               vivienda=False):
    """`anteriores`: los 130 de los trimestres previos del mismo año. Los importes son desde el 1 de enero. `regularizacion`: la de la
    prorrata (43 y 44 del 303), que es ingreso (si se deduce más) o gasto del año: va restando en la casilla 02. `normal`: estimación
    directa normal, sin gastos de difícil justificación (son de la simplificada, art. 30.2.4.ª de la Ley del IRPF).

    `agraria`: actividad agrícola, ganadera, forestal o pesquera, que va en el apartado II: el 2 % de los ingresos del trimestre (08 a 11),
    sin arrastrar nada. Lo del apartado I se suma igual (01 a 03, lo ganado en el año, para la renta y la contabilidad), pero no se declara.

    `vivienda`: la rebaja de quien paga el préstamo de su vivienda habitual, comprada antes de 2013 (casilla 16, `por_vivienda`)."""
    m = Modelo()
    for x in ingresos:
        if x.get("vendido"):  # un bien del negocio que se vende no es un ingreso de la actividad (`bienes.vendidos`)
            continue
        if x["t"] <= t:
            m.sumar("01", x, x["ingreso"])
            if x.get("retencion"):
                m.sumar("06", x, x["retencion"])
        if agraria and x["t"] == t and x.get("que_es") not in ("I04", "I07"):  # ni las subvenciones de capital ni las indemnizaciones
            m.sumar("08", x, x["ingreso"])
            if x.get("retencion"):
                m.sumar("10", x, x["retencion"])
    for x in gastos:
        if x["t"] <= t and not x.get("de_antes"):  # las de otro año que llegaron tarde no tienen gasto aquí (`tardias`)
            m.sumar("02", x, x["gasto"])
    if regularizacion and (n := round(regularizacion.get("43", 0) + regularizacion.get("44", 0), 2)):
        m.sumar("02", regularizacion["apunte"], -n)
    return resto_130(m, año, t, anteriores, beneficio_anterior, pct, normal, agraria=agraria, vivienda=vivienda and por_vivienda(ingresos, t))


VIVIENDA, TOPE_VIVIENDA = 33007.2, 660.14  # art. 110.3.d del Reglamento del IRPF


def por_vivienda(ingresos, t):
    """Si a quien paga el préstamo de su vivienda habitual (comprada antes de 2013) le toca la rebaja: lo que previsiblemente ingresará en
    el año, que es lo del primer trimestre (o del primero con ingresos, si empezó después) por cuatro, no llega a 33.007,20 €."""
    por = [round(sum(x["ingreso"] for x in ingresos if x["t"] == q), 2) for q in range(1, t + 1)]
    primero = next((n for n in por if n), None)
    return primero is not None and primero * 4 < VIVIENDA


def resto_130(m, año, t, anteriores=(), beneficio_anterior=None, pct=20, normal=False, neto=None, agraria=False, vivienda=False):
    """Las demás casillas del 130, con las sumas de los ingresos (01), los gastos (02) y las retenciones (06) ya puestas (y, si es `agraria`,
    los ingresos y las retenciones del trimestre, 08 y 10). `neto`: el beneficio del que sale lo de difícil justificación, si no es 01
    menos 02 (`atribucion`: sin los gastos propios de cada partícipe)."""
    parte, tope = DIFICIL.get((año, t)) or DIFICIL[año]
    m.regla_dificil = (parte, tope)
    neto = m.suma("01") - m.suma("02") if neto is None else neto
    m["dificil"] = 0 if normal else round(min(tope, max(0, neto) * parte / 100), 2)
    m["01"], m["06"] = m.suma("01"), m.suma("06")
    m["02"] = m.suma("02", "dificil")
    m["03"] = round(m["01"] - m["02"], 2)
    m.agraria = agraria
    if agraria:  # el apartado I, a cero: las retenciones del trimestre van en la 10
        m["04"] = m["05"] = m["06"] = m["07"] = 0
        m["08"], m["10"] = m.suma("08"), m.suma("10")
        m["09"] = round(max(0, m["08"]) * 2 / 100, 2)
        m["11"] = round(m["09"] - m["10"], 2)
        m["12"] = max(0, m["11"])
    else:
        m["04"] = round(max(0, m["03"]) * pct / 100, 2)
        m.pct = pct
        # lo pagado antes, sin lo que se rebajó por la vivienda (la 16 se calcula otra vez sobre lo acumulado)
        m["05"] = round(sum(max(0, a["07"]) - a.get("16", 0) for a in anteriores), 2)
        m["07"] = round(m["04"] - m["05"] - m["06"], 2)
        m["12"] = max(0, m["07"])
    m["13"] = 0 if beneficio_anterior is None else next((q for hasta, q in MINORACION if beneficio_anterior <= hasta), 0)
    m["14"] = round(m["12"] - m["13"], 2)
    debe = round(sum(max(0, -a["19"]) - a["15"] for a in anteriores), 2)  # negativos de antes que aún no se han restado
    m["15"] = min(max(0, debe), max(0, m["14"]))
    if vivienda and (base := m["08"] if agraria else m["03"]) > 0:
        # la del apartado I va sobre lo acumulado, con el tope en cada trimestre; la del II, sobre el trimestre, con el tope en el año
        tope = TOPE_VIVIENDA - (sum(a.get("16", 0) for a in anteriores) if agraria else 0)
        m["16"] = round(max(0, min(base * 2 / 100, tope, m["14"] - m["15"])), 2)
    m["19"] = m["17"] = round(m["14"] - m["15"] - m.get("16", 0), 2)
    return m


def lo_presentado(ahora, antes, externo=False):
    """El 130 de un trimestre ya presentado, para lo que pasa a los siguientes: lo que se presentó (`antes`), y no lo que sale ahora. Pero el que no salió
    a pagar no se corrige si sigue sin salir nada, y de él solo pasa lo que es: ni un negativo de más ni los de antes que ahora se gasta él, que restarlos
    después sería pagar de menos (art. 110.3.c del Reglamento del IRPF). En el apartado I, que va sumando desde enero, eso solo cambia con la rebaja
    (casilla 13), si el año anterior se ganó más de lo que parecía; el de la agricultura no suma, y cuenta todo. De lo presentado con otro programa
    (`externo`), siempre lo que se presentó: aquí puede faltar algo suyo."""
    sale = {**ahora, **antes}
    if getattr(ahora, "sin_saber", False):
        return sale | {"15": 0, "19": max(0, sale["19"])}
    if not antes or externo or sale["19"] > 0:
        return sale
    if getattr(ahora, "agraria", False):
        def deja(m):  # lo que suma (o quita) a los negativos que quedan por restar
            return max(0, -m["19"]) - m["15"]

        if deja(ahora) < deja(sale):
            sale |= {"15": ahora["15"], "19": min(0, ahora["19"])}
    elif (de_mas := antes.get("13", 0) - ahora["13"]) > 0:
        queda = round(sale["19"] + de_mas, 2)  # si pasa de cero, tenía que haber salido de los negativos de antes, hasta donde los haya
        sale |= {"15": min(round(sale["15"] + max(0, queda), 2), max(sale["15"], ahora["15"])), "19": min(0, queda)}
    return sale


def no_consta(m, presentado, dudoso, se_sabe):
    """Si de un trimestre no hay nada: ni apuntes desde enero ni su 130 (`presentado`; `dudoso`, si se dio por presentado al marcar otro de después). Puede que aún no hubiera
    negocio, o que falte aquí lo de entonces: la rebaja que no gastó no pasa a los siguientes (`lo_presentado`), que sería pagar de menos. `se_sabe`: que está vacío porque lo
    está (`inicio.se_sabe`)."""
    return not (se_sabe or m.no_toca or any(m.lineas.values()) or presentado and not dudoso)


def de_antes_130(trimestres, este=None):
    """Los 130 de los trimestres de antes, para lo que pasa a los siguientes (`anteriores` de `modelo_130`). `trimestres`: [(lo que sale ahora, lo que se
    presentó, si fue con otro programa)]. De alguno puede no haber justificante: lo pagado hasta ahí lo dice el siguiente que sí lo tiene (casilla 05), que
    puede ser el del trimestre que se calcula (`este`, lo que se presentó de él con otro programa). También si dice que nada: no había que presentarlo."""
    sale, todos = [], True

    def segun(x):
        return [{"07": x["05"], "15": sum(y["15"] for y in sale), "19": -sum(max(0, -y["19"]) for y in sale)}]
    for ahora, antes, externo in trimestres:
        if getattr(ahora, "agraria", False):  # en la agricultura no se suma desde enero: la 05 no dice nada
            este = None
        elif externo and not todos and "05" in (antes or {}):
            sale = segun(antes)
        sale.append(lo_presentado(ahora, antes or {}, externo))
        todos = todos and bool(antes)
    return segun(este) if este and not todos and "05" in este else sale


def fin_de(año, t):
    return f"{año}-{3 * t:02d}-{30 if t in (2, 3) else 31}"


BAILA = 100, .01  # lo que puede faltar sin dar por hecho que falta algo: esos euros, o esa parte de lo presentado (una factura suelta, unos céntimos)


def lo_que_falta(año, q, presentado, m, normal, ingresos, gastos):
    """Lo declarado en el 130 del trimestre `q`, que se presentó con otro programa, y que no está en la carpeta: {"01": ingresos, "02": gastos, "06":
    retenciones}; nada, si está o si no se tiene su justificante. `m`: ese 130 con lo que hay aquí; `ingresos` y `gastos`: sus líneas.

    El 130 va sumando desde enero. Quien solo trae los justificantes tendría en el siguiente lo de ese trimestre nada más y, restado, lo pagado en todos
    los de antes: no pagaba nada. En cuanto falta algo de verdad (`BAILA`) se parte de lo presentado en las tres casillas, y no solo en la que falta. En
    sus gastos van los de difícil justificación, sin decir cuántos son: se quitan los que tocaban, porque se calculan otra vez con todo lo del año. El de la
    agricultura no va sumando: cada uno es de su trimestre."""
    if not presentado or getattr(m, "agraria", False):
        return {}
    cifras = {c: presentado.get(c) or 0 for c in ("01", "02", "06")}
    aqui = {"01": m.get("01") or 0, "02": (m.get("02") or 0) - (m.get("dificil") or 0), "06": m.get("06") or 0}
    neto, (parte, tope) = cifras["01"] - cifras["02"], DIFICIL.get((año, q)) or DIFICIL[año]
    if abs(cifras["02"] - (m.get("02") or 0)) < 1:  # sale lo mismo, y aquí sí se sabe cuántos eran
        cifras["02"] = aqui["02"]
    elif neto > 0 and not normal:  # el neto que se declara es el de antes de ellos menos su parte
        dificil = min(tope, neto * parte / (100 - parte))
        cifras["02"] -= 0 if 0 <= cifras["02"] < dificil else dificil  # con menos gastos que esos, es que el otro programa no los puso
    falta = {c: round(n - aqui[c], 2) + 0.0 for c, n in cifras.items()}
    # lo que aquí hay de más es algo que entonces no se declaró, y se queda; salvo que de ese trimestre no haya nada: entonces lo que falta es un abono
    con_ventas = any(x["t"] == q and not x.get("vendido") for x in ingresos)
    hay = {"01": con_ventas, "06": con_ventas, "02": any(x["t"] == q and not str(x.get("id", "")).startswith("amortizacion:") for x in gastos)}
    return falta if any((n if hay[c] else abs(n)) > max(BAILA[0], cifras[c] * BAILA[1]) for c, n in falta.items()) else {}


def calcular(año, t, ingresos, gastos, pendiente=0, beneficio_anterior=None, presentados=None, recargo=False, cifra_negocios=None, anual=None,
             regularizacion=None, caja=None, normal=False, devolver=False, exento=False, sin_130=(), agraria=False, vivienda=False, se_sabe=False, dudosos=()):
    """Los trimestres de ese año hasta `t`: [(303, 130), …]. Los anteriores hacen falta para lo que se arrastra.

    `recargo`: el negocio está en recargo de equivalencia (o en el régimen de la agricultura, la ganadería y la pesca, con la compensación
    que cobra en lugar del IVA). No presenta 303 (el IVA lo ingresan sus proveedores con el recargo; sale a
    cero) y en el 130 el IVA que cobra es ingreso (Manual de Renta, «IVA devengado»); el que paga ya va en el gasto de cada compra.

    `anual`: régimen especial de declaración anual del IVA (desde 2027, arts. 163 novovicies y siguientes de la Ley del IVA): la cuota de
    referencia del año anterior. Los tres primeros trimestres se paga a cuenta la cuarta parte (cero si no fue positiva) y el cuarto
    liquida el año entero menos lo pagado.

    `presentados`: {trimestre: (casillas del 303, del 130, si fue con otro programa)} de lo ya presentado. Lo que se arrastra sale de ahí, no de lo
    calculado: el 130 resta lo que de verdad se pagó (`lo_presentado`) y el 303, lo que de verdad quedó a compensar. De lo presentado con otro programa,
    también lo que el 130 va sumando desde enero, si aquí no está (`lo_que_falta`; en los 130 de después, `falta` dice cuánto).

    `regularizacion`: la de la prorrata ({"43", "44", "apunte"}), en el 303 y el 130 del 4.º trimestre.

    `caja` (de `caja.preparar`): el 303 va con sus líneas (lo cobrado y pagado en cada trimestre) y sus informativas 62, 63, 74 y 75; el
    130, con las facturas.

    `devolver`: en el 4.º trimestre se pide la devolución de todo el saldo («Datos del año», la cuenta de la devolución).

    `exento`: solo hace operaciones exentas (sanidad, enseñanza…) y no presenta el 303 (art. 71.1 del Reglamento del IVA): sale a cero.

    `sin_130`: {trimestre: por qué} de los que no se presentan (`pagos_130.fuera`): llevan esa razón en `no_toca`, y en los siguientes no
    cuentan ni como pagados ni como negativos por restar. `agraria` y `vivienda`: como en `modelo_130`.

    `se_sabe` y `dudosos` (los trimestres que se dieron por presentados al marcar otro, sin nada dentro): para `no_consta`."""
    if año not in DIFICIL:
        raise ValueError(f"las reglas de {año} no están comprobadas: de momento, de {AÑOS[0]} a {AÑOS[-1]}")
    hechos, pagados, pct = [], [], porcentaje_130(año, cifra_negocios)
    sin_303 = recargo or exento
    if recargo:
        from .apuntes import con_su_iva

        ingresos = con_su_iva(ingresos)
    de_iva = (caja["ingresos"], caja["gastos"]) if caja else (ingresos, gastos)
    ingresos, gastos, falta = list(ingresos), list(gastos), {}  # los del 130: se les añade lo presentado que no está aquí
    for q in range(1, t + 1):
        reg = regularizacion if q == 4 and not sin_303 else None
        if anual is not None and not sin_303:
            iva = _anual(q, *de_iva, pendiente, anual, reg, devolver)
        else:
            iva = modelo_303(q, *(([], []) if sin_303 else de_iva), 0 if sin_303 else pendiente, reg, devolver and q == 4 and not sin_303)
        if caja and not sin_303 and (anual is None or q == 4):
            info = caja["info"][q] if anual is None else caja["año"]
            iva.update({c: v for c, v in info.items() if v})
        de_verdad = (presentados or {}).get(q)
        irpf = modelo_130(año, q, ingresos, gastos, de_antes_130(pagados, de_verdad[1] if de_verdad and de_verdad[2] else None), beneficio_anterior, pct, reg, normal,
                          agraria, vivienda)
        irpf.no_toca, irpf.falta = dict(sin_130).get(q, ""), falta
        irpf.sin_saber = no_consta(irpf, bool(de_verdad and de_verdad[1]), q in dudosos, se_sabe)
        hechos.append((iva, irpf))
        no_toca = irpf.no_toca
        if not no_toca:
            pagados.append((irpf, *(de_verdad[1:] if de_verdad else ({}, False))))
        if de_verdad:
            if de_verdad[2] and (n := lo_que_falta(año, q, de_verdad[1], irpf, normal, ingresos, gastos)):
                x = {"t": q, "fecha": fin_de(año, q), "numero": "", "nombre": "Lo presentado con otro programa que no está en la carpeta",
                     "de": f"Justificante del 130 del {q}T"}
                ingresos.append(x | {"ingreso": n["01"], "retencion": n["06"]})
                gastos.append(x | {"gasto": n["02"]})
                falta = {c: round(falta.get(c, 0) + n[c], 2) for c in n} | {"hasta": q}
            iva = {**iva, **de_verdad[0]}
        if anual is None or q == 4:
            pendiente = round(iva["87"] + max(0, -iva["46"]), 2)
    return hechos


def _anual(q, ingresos, gastos, pendiente, referencia, regularizacion=None, devolver=False):
    """El 303 del régimen de declaración anual (`iva_anual`): pagos a cuenta y, en el 4.º trimestre, el año entero menos esos tres. La cuota de referencia es una para
    todo el año (se fija con lo declarado hasta el 31 de marzo): si se corrige en «Datos del año», cambian los tres, también lo ya marcado como presentado."""
    pago = round(max(0, referencia) / 4, 2)
    if q < 4:
        m = Modelo()
        m["pago"] = m["71"] = pago
        m["46"] = m["27"] = m["45"] = m["87"] = m["110"] = m["78"] = 0
        return m
    año = [x | {"t": 4} for x in ingresos if x["t"] <= 4], [x | {"t": 4} for x in gastos if x["t"] <= 4]
    m = modelo_303(4, *año, pendiente, regularizacion, devolver)
    m["pagos"] = round(3 * pago, 2)
    m["71"] = round(m["71"] - m["pagos"], 2)
    m.pop("73", None)
    if devolver and m["71"] < 0:
        m["73"] = round(-m["71"], 2)
    return m


MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def mes_de(x):
    """El mes de una línea: el de su fecha (en los gastos, el de su registro si es posterior), dentro de su trimestre. Lo que llegó tarde
    a un trimestre ya presentado va al primer mes del trimestre en que entra."""
    f = max(x.get("recibida") or x["fecha"], x["fecha"])
    m = int(f[5:7])
    return m if f[:4] == x["fecha"][:4] and (m - 1) // 3 + 1 == x["t"] else 3 * x["t"] - 2


def periodos_303(t, desde):
    """[(periodo, meses)] del año hasta el trimestre `t`: mensuales desde el mes `desde` (SII, art. 71.3 del Reglamento del IVA) y
    trimestrales antes. Si `desde` no abre un trimestre, sus meses anteriores de ese trimestre van en un periodo con los meses que tocan."""
    sale = []
    for q in range(1, t + 1):
        meses = [3 * q - 2, 3 * q - 1, 3 * q]
        antes = [m for m in meses if m < desde]
        if antes == meses:
            sale.append((f"{q}T", meses))
            continue
        if antes:
            sale.append((f"{q}T", antes))
        sale += [(f"{m:02d}", [m]) for m in meses if m >= desde]
    return sale


def clave_linea(x):
    """Lo que identifica una línea para saber si entró en un 303 ya presentado: la factura (y la fecha, porque en el criterio de caja
    cada cobro es una línea) o, en lo escrito a mano, número, fecha, tipo y de dónde sale («Ingresos del 1T»), sin la fila: al quitar
    una fila, las de debajo suben y siguen siendo las mismas."""
    return f"{x['id']}|{x['fecha']}" if x.get("id") else f"{x.get('numero', '')}|{x['fecha']}|{x.get('tipo', '')}|{sin_fila(x.get('de', ''))}"


def sin_fila(clave):
    """Una clave sin la fila («Ingresos del 1T, línea 3»; en el criterio de caja, con el cobro detrás): las guardadas con las versiones
    de antes la llevaban, y se leen como las de ahora."""
    return re.sub(r", línea \d+(?= \(|$)", "", clave)


def reparto_303(desde, presentados=None, empieza=1):
    """La función que dice en qué 303 del año («01» a «12»; «1T» antes de llevar el SII) entra cada línea de quien lo lleva desde el mes
    `desde`. `presentados`, como en `mensuales_303`: lo que entró en un 303 presentado se queda en él, aunque no sea el de su fecha; lo
    que no entró y era de un periodo presentado, si es una compra, va al primero que sigue abierto. `empieza`: el primer mes con negocio
    (`inicio.primer_mes`), en el que se deduce lo que se compró antes."""
    presentados = presentados or {}
    todos = periodos_303(4, desde)
    orden = [p for p, _ in todos]
    donde = {sin_fila(c): per for per in orden for c in (presentados.get(per) or {}).get("lineas", ())}

    def periodo_de(x, compra=True):
        if ya := donde.get(clave_linea(x)):
            return ya
        m = max(mes_de(x), empieza) if compra else mes_de(x)
        per = next(p for p, meses in todos if m in meses)
        if per not in presentados or not compra or x.get("en_el_suyo"):  # el IVA que declara quien compra es del periodo en que se devengó (`tardias.en_su_303`)
            return per
        return next((p for p in orden[orden.index(per) + 1:] if p not in presentados), orden[-1])

    return periodo_de


def mensuales_303(t, desde, ingresos, gastos, pendiente=0, regularizacion=None, presentados=None, facturas_caja=None, redeme=False, devolver=False, empieza=1):
    """Los 303 del año hasta el trimestre `t` de quien lleva el SII: [(periodo, meses, modelo)]. Lo que queda a compensar pasa de un
    periodo al siguiente (de lo presentado, si lo hay); la regularización de la prorrata, en el último del año.

    `presentados`: {periodo: {"lineas": [claves], "303": casillas}} de los 303 ya presentados. Lo que entró en uno se queda en él. Una
    compra que tocaba en uno presentado y no entró va al primer periodo que sigue abierto (como en los trimestres,
    `apuntes.de_facturas`: se puede deducir después, art. 99.Tres de la Ley del IVA); una venta no: su IVA es del periodo en que se
    devengó, y ese 303 sale distinto de lo presentado (lo avisa `cuentas.preparar`: se corrige con una rectificativa).

    `facturas_caja`: (ingresos, gastos) por sus facturas, en el criterio de caja (entonces `ingresos` y `gastos` son los cobros y pagos):
    dan las informativas 62-63 y 74-75 de cada periodo, por la fecha de devengo.

    `devolver`: en el último periodo del año se pide la devolución de todo el saldo. `redeme`: en el registro de devolución mensual se
    pide cada mes desde que se entra, y también de todo el saldo: lo que venía de antes, que en lo de antes queda a compensar. `empieza`: como en
    `reparto_303`."""
    presentados = presentados or {}
    periodos = periodos_303(t, desde)
    periodo_de = reparto_303(desde, presentados, empieza)
    por = {}
    for lista, k in ((ingresos, 0), (gastos, 1)):
        for x in lista:
            por.setdefault(periodo_de(x, compra=bool(k)), ([], []))[k].append(x | {"t": 0})
    sale = []
    for periodo, meses in periodos:
        ultimo, del_registro = 12 in meses, redeme and meses[0] >= desde
        ing, gas = por.get(periodo, ([], []))
        m = modelo_303(0, ing, gas, pendiente, regularizacion if ultimo else None, del_registro or (devolver and ultimo))
        if facturas_caja:
            for lista, (cb, cc) in zip(facturas_caja, (("62", "63"), ("74", "75"))):
                for x in lista:
                    if x.get("en_caja") and mes_de(x) in meses:
                        m[cb], m[cc] = round(m.get(cb, 0) + x["base"], 2), round(m.get(cc, 0) + x["cuota"], 2)
        sale.append((periodo, meses, m))
        hecho = {**m, **((presentados.get(periodo) or {}).get("303") or {})}
        # en el registro de devolución mensual (REDEME) lo negativo de cada mes se pide devolver (art. 30 del Reglamento): no pasa al siguiente
        pendiente = round(hecho["87"] + (0 if del_registro else max(0, -hecho["46"])), 2)
    return sale


def trimestre_de(periodo):
    """El trimestre de un periodo del 303: el 1 de «1T», «01», «02» y «03»."""
    return int(periodo[0]) if periodo.endswith("T") else (int(periodo) + 2) // 3


def nombre_periodo(periodo):
    return f"{periodo[0]}.º trimestre" if periodo.endswith("T") else MESES[int(periodo) - 1]
