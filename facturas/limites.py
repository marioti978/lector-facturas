"""Hasta dónde se puede seguir en módulos (y en el régimen simplificado del IVA) o en el de la agricultura, la ganadería y la pesca. Quien pasa en un año de unos
límites queda fuera desde el 1 de enero del siguiente, y sus impuestos son otros: hay que saberlo antes de presentar un trimestre que no toca.

- Módulos (art. 31.1.3.ª de la Ley del IRPF, 34 de su Reglamento, 122.Dos de la Ley del IVA y 3 de la Orden de módulos): 250.000 € de ventas, 125.000 € facturados a
  otros negocios, 250.000 € de compras de bienes y servicios (sin los bienes de inversión) y las personas o los vehículos de cada actividad.
- Agricultura, ganadería y pesca (arts. 124.Dos de la Ley del IVA y 43.2 de su Reglamento): 250.000 € de ventas y 250.000 € de compras.

Esos importes valen hasta 2027 (disposiciones transitorias 32.ª de la Ley del IRPF y 13.ª de la del IVA, según el Real Decreto-ley 43/2026); desde 2028, si no se
alargan otra vez, 150.000, 75.000 y 150.000 € (las ventas del campo siguen en 250.000 €). De quien empieza ese año, cuenta lo que sería en el año entero.
Sin hacer: también suma la misma actividad de la familia, o de sus comunidades de bienes, si se lleva junto con ella; el programa no lo sabe (se dice en la ayuda)."""

import re
from datetime import date

from .importes import coma, eur, nif_ue

NEGOCIO = re.compile(r"(ES)?[ABCDEFJNUVW]\d")  # sociedades, cooperativas y comunidades de bienes: un ayuntamiento o una asociación no compran como negocio
# lo que se paga sin comprar nada: sueldos, Seguridad Social, tributos, intereses, amortizaciones, impagados…
NO_ES_COMPRA = {"G04", "G05", "G07", "G08", "G10", "G23", "G26", "G27", "G28", "G29", "G30", "G31", "G32", "G34", "G45", "G46", "G47", "G48", "INV"}


def topes(año, campo=False):
    """Lo más que pudo haber el año anterior para estar en el régimen en `año`."""
    largo = año <= 2027
    return {"ventas": 250000 if largo or campo else 150000, "negocios": None if campo else 125000 if largo else 75000, "compras": 250000 if largo else 150000}


def medir(año, t, datos, ingresos, gastos):
    """Lo de `año` hasta el trimestre `t`: «ventas», «negocios» (a empresas y a quien retiene), «quizas» (a personas con su NIF, que pueden ser autónomos o no), «compras»,
    los «dias» de los que es y «veces», por cuánto se multiplica para llevarlo al año entero."""
    def importe(x):  # sin el IVA ni la compensación; en recargo de equivalencia, el IVA que se cobra es ingreso (art. 3.1 de la Orden)
        return x["base"] + (x["cuota"] + (x.get("recargo") or 0) if datos["recargo"] else 0)

    ventas = [x for x in ingresos if x["t"] <= t and not x.get("que_es") and not x.get("vendido")]  # ni subvenciones ni la venta de un bien del negocio
    con_nif = [x for x in ventas if x.get("nif")]
    seguras = [x for x in con_nif if x.get("retencion") or NEGOCIO.match(x["nif"].upper()) or nif_ue(x["nif"])]
    compras = [x for x in gastos if (x["t"] <= t or t == 4) and x.get("concepto") not in NO_ES_COMPRA and not x.get("inversion") and not x.get("en_el_suyo")]  # esa, solo una vez
    md = datos["md"] if datos["modulos"] else {}
    desde = md["alta"] if md.get("alta") and md["alta"].year == año else date(año, 1, 1)
    dias = (date(año + t // 4, 3 * t % 12 + 1, 1) - desde).days
    # en el campo y en un negocio de temporada lo que va de año no dice lo que será; de quien ya ha cesado, no habrá más
    a_saltos = datos["agricola"] or md.get("temporada") or md.get("baja")
    return {"ventas": round(sum(map(importe, ventas)), 2), "negocios": round(sum(map(importe, seguras)), 2),
            "quizas": round(sum(map(importe, con_nif)) - sum(map(importe, seguras)), 2),
            "compras": round(sum((x.get("gasto") or 0) if x.get("dua") else x["base"] for x in compras), 2),  # de un DUA, el arancel: lo comprado va en su factura
            "dias": dias, "veces": 1 if a_saltos or dias <= 0 else (date(año + 1, 1, 1) - date(año, 1, 1)).days / dias}


def plantilla(año, a, md, al_empezar=False):
    """(cuántas personas trabajan de media, con el titular, o cuántos vehículos hay; el tope de la actividad; «personas» o «vehículos»), o None si no se sabe. Cada cual
    cuenta por sus horas: ni la mitad del cónyuge ni el 75 % de quien tiene una discapacidad (art. 3.1.d de la Orden)."""
    from . import modulos

    if tope := a.get("tope_vehiculos"):
        return (md["vehiculos"], tope, "vehículos") if md.get("vehiculos") is not None else None
    if not (tope := a.get("tope_personas")) or not (enero := md.get("enero") or {}):
        return None
    media, con_sueldo = md.get("media") or {}, modulos._con_sueldo(enero)
    sin_sueldo = enero.get(modulos.SIN_SUELDO) or 0
    horas = modulos.horas_no_asalariados(md, sin_sueldo, con_sueldo)
    if not al_empezar and any("asalariado" in k and k != modulos.SIN_SUELDO for k in media):
        # la media está repartida entre el año entero, y aquí se mira la de los días en que hubo actividad
        con_sueldo = modulos._con_sueldo(media) / (sum(modulos.parte(año, q, md) for q in (1, 2, 3, 4)) / 4 or 1)
    return round(con_sueldo + (sum(horas) / 1800 if horas else sin_sueldo), 2), tope, "personas"


def _redondo(n):
    return eur(round(n)).replace(",00", "")


def pasan(año, t, datos, a, ingresos, gastos, campo):
    """Qué límites pasa lo de `año` para seguir el siguiente en su régimen (`campo`: el de la agricultura): los que ya ha pasado, los que pasaría a este ritmo y lo que
    no se sabe de quien compra, cada cosa dicha para una persona."""
    m, tope, ya, a_este_paso, dudas = medir(año, t, datos, ingresos, gastos), topes(año + 1, campo), [], [], []
    for k, que in (("ventas", "de ventas"), ("negocios", "facturados a otros negocios"), ("compras", "de compras y gastos (sin IVA, sueldos ni bienes de inversión)")):
        n, limite, entero = m[k], tope[k], m[k] * m["veces"]
        if not limite:
            continue
        if n > limite:
            ya.append(f"{eur(n)} {que}, y el tope son {_redondo(limite)}")
        elif entero > limite and t == 4:  # empezó este año
            ya.append(f"{eur(n)} {que} en {m['dias']} días, que en un año entero serían {_redondo(entero)}, y el tope son {_redondo(limite)}")
        elif entero > limite:
            a_este_paso.append(f"unos {_redondo(round(entero, -3))} {que} (van {eur(n)}), y el tope son {_redondo(limite)}")
        elif k == "negocios" and m["quizas"] > 0 and (n + m["quizas"]) * m["veces"] > limite:
            dudas.append(f"{eur(n)} facturados a empresas y {eur(m['quizas'])} a personas con su NIF. Si esas personas son autónomos y compran para su negocio, "
                         f"también cuentan en el tope de {_redondo(limite)} facturados a otros negocios")
    if datos["modulos"] and a and (x := plantilla(año, a, datos["md"])) and x[0] > x[1]:
        ya.append(f"{coma(x[0])} personas trabajando de media (el titular también cuenta), y el tope de esta actividad son {x[1]}" if x[2] == "personas" else
                  f"{coma(x[0])} vehículos, y el tope de esta actividad son {x[1]}")
    return ya, a_este_paso, dudas


def avisos(año, t, datos, a, ingresos, gastos, pasado=None):
    """Lo que hay que decir en el trimestre `t`. `pasado`: lo de `cuentas.preparar` del año anterior, que decide si se puede estar en este."""
    campo = datos["agricola"]
    if not datos["modulos"] and not campo:
        return []
    que, seguir = ("Régimen de la agricultura", "seguir en él") if campo else ("Módulos", "seguir en módulos")
    if campo:
        cambia = ("el IVA va en el régimen general: se cobra el IVA en vez de la compensación, se deduce el de las compras y se presenta el 303 (art. 124.Dos de la Ley "
                  "del IVA)")
    elif datos["simplificado"]:
        cambia = ("y durante los tres años siguientes, la renta va en estimación directa (con el 130) y el IVA, en el régimen general (arts. 34 del Reglamento del IRPF y 122 "
                  "de la Ley del IVA)")
    else:
        cambia = "y durante los tres años siguientes, la renta va en estimación directa, con el 130 (art. 34 del Reglamento del IRPF)"
    sale = []
    if pasado and (pasado["ingresos"] or pasado["gastos"]):
        if ya := pasan(año - 1, 4, pasado["datos"], pasado["actividad_modulos"], pasado["ingresos"], pasado["gastos"] + pasado["tardios"], campo)[0]:
            sale.append(("antes", f"{que}: en {año - 1} hubo {'; '.join(ya)}. Con eso no se puede estar en {'él' if campo else 'módulos'} en {año}: desde el 1 de enero, "
                                  f"{cambia}. Cambia el régimen en «Datos del año» o, si esas cifras no son las buenas, corrígelas en {año - 1}."))
    md = datos["md"] if datos["modulos"] else {}
    if a and md.get("alta") and md["alta"].year == año and (x := plantilla(año, a, md, al_empezar=True)) and x[0] > x[1]:
        sale.append(("antes", f"{que}: la actividad empezó con {coma(x[0])} {x[2]}{' (el titular también cuenta)' if x[2] == 'personas' else ''}, y el tope de esta "
                              f"actividad son {x[1]}: no puede estar en módulos en {año} (art. 3 de la Orden de módulos)."))
    ya, a_este_paso, dudas = pasan(año, t, datos, a, ingresos, gastos, campo)
    salvo = " (salvo que se alarguen otra vez los límites, que valen hasta 2027)" if año == 2027 else ""
    if ya:
        sale.append(("revisa", f"{que}: en {año} hay {'; '.join(ya)}. Con eso no se puede {seguir} en {año + 1}{salvo}: desde el 1 de enero de {año + 1}, {cambia}. Se le "
                               "dice a Hacienda con el modelo 036."))
    if a_este_paso:
        sale.append(("ojo", f"{que}: a este paso, en {año} serán {'; '.join(a_este_paso)}. Quien lo pasa no puede {seguir} en {año + 1}{salvo}."))
    if dudas:
        sale.append(("ojo", f"{que}: en {año} hay {'; '.join(dudas)}. Quien lo pasa no puede {seguir} en {año + 1}{salvo}."))
    return sale
