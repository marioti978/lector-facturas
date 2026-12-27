"""La apertura escrita a mano, o traída del balance de otro programa, y lo que de ella cuenta en otro sitio.

El diario la toma tal cual (`partidas._apertura`), pero el IVA a compensar, las bases negativas y el capital se leen de «Datos del año», y lo que se amortiza, de
«Bienes de inversión». Con 1.500 € en la 4700 de la apertura y la casilla de «Datos del año» en blanco, el primer 303 pagaba 1.500 € de más; con una máquina en la 213 sin dar de
alta, no se amortizaba nunca; y nadie lo decía. Aquí se compara (`cotejar`) y se dice cada diferencia, con lo que hay que poner si se sabe. No se cambia nada solo: lo pone
una persona, que es quien sabe si esas pérdidas ya se compensaron o si el balance estaba mal."""

from collections import defaultdict
from datetime import date

from .importes import cantidad, eur

DATOS = ("pendiente", "bases_negativas", "capital")  # lo que se puede llevar desde aquí a «Datos del año»
TERRENOS = ("210", "220")  # no se amortizan


def _escrito(n):
    """Un importe como lo deja la pantalla en su casilla: «1.500,00»."""
    return eur(n).removesuffix(" €")


def cotejar(año, hoja, datos, bienes, facturas=(), presentado=False, con_anterior=False):
    """[{«que»: iva | bases | capital | bienes, «texto», «poner»: [(cómo se dice, campo de «Datos del año», valor)]}] de lo que no coincide. `presentado`: el 303 del 1.er
    trimestre ya no se puede cambiar; `con_anterior`: el 200 del año anterior se hizo aquí, y de él salen las bases negativas."""
    from .partidas import leer_apertura

    saldos = defaultdict(float)
    for c, v in leer_apertura(hoja.get("apertura") or [])[0]:
        saldos[c] += v
    if not saldos:
        return []

    def suma(*cuentas):
        return round(sum(v for c, v in saldos.items() if c.startswith(cuentas)), 2)

    sale = []

    def di(que, texto, *poner):
        sale.append({"que": que, "texto": texto, "poner": [list(x) for x in poner]})

    iva, escrito, crudo = max(0, suma("4700")), datos["pendiente"] or 0, str((hoja.get("datos") or {}).get("pendiente") or "").strip()
    # en la 4700 está también lo que se pidió devolver, que no se resta en ningún 303: lo dice una persona, con un 0 en su casilla
    pedida = [] if escrito else [("Se pidió su devolución", "pendiente", "0")]
    if not datos["sin_303"] and abs(iva - escrito) > .005 and not (iva and crudo and cantidad(crudo) == 0):
        dice = f"La apertura trae {eur(iva)} de IVA a compensar (cuenta 4700) y en «Datos del año» hay {eur(escrito)}"
        if presentado:
            di("iva", f"{dice}, que es lo que restó el 303 del 1.er trimestre, ya presentado: corrige la apertura{', salvo que se pidiera su devolución' * bool(pedida)}.", *pedida)
        elif iva:
            di("iva", f"{dice}: de ahí sale lo que resta el primer 303.", (f"Poner {eur(iva)} en «Datos del año»", "pendiente", _escrito(iva)), *pedida)
        else:
            di("iva", f"En «Datos del año» hay {eur(escrito)} de IVA a compensar del año anterior y la apertura no los trae: añade esa línea, al debe de la 4700.")
    perdidas = max(0, round(suma("121") + max(0, suma("129")), 2))
    if datos["sociedad"] and perdidas and datos["bases_negativas"] is None and not con_anterior:
        di("bases", f"La apertura trae {eur(perdidas)} de pérdidas de años anteriores (121). Si quedan bases negativas por compensar en el Impuesto sobre Sociedades, hay que "
                    "decirlo en «Datos del año»: están en el último 200, y no siempre son lo mismo que las pérdidas. Mientras, el 200 no resta nada.",
           (f"Quedan {eur(perdidas)} por compensar", "bases_negativas", _escrito(perdidas)), ("Ya no queda nada", "bases_negativas", "0"))
    capital = max(0, -suma("100"))
    if datos["sociedad"] and capital and abs(capital - (datos["capital"] or 0)) > .005:
        dice = "no está" if datos["capital"] is None else f"hay {eur(datos['capital'])}"
        di("capital", f"El capital de la apertura es de {eur(capital)} (100) y en «Datos del año» {dice}: de él depende la reserva legal.",
           (f"Poner {eur(capital)} en «Datos del año»", "capital", _escrito(capital)))
    return sale + _bienes(año, saldos, suma, bienes, facturas)


def _bienes(año, saldos, suma, bienes, facturas):
    """Lo mismo con lo que se amortiza: lo que trae la apertura en los subgrupos 20, 21 y 22, y los bienes de antes de este año dados de alta."""
    from . import bienes as inversiones
    from .pgc import nombre

    fin, fechas = date(año - 1, 12, 31), {f["id"]: f["datos"].get("fecha") or "9" for f in facturas}
    # los de antes: en uso, o comprados y en uso desde este año
    suyos = [x for x in bienes if (x["desde"] <= fin or fechas.get(x.get("factura"), "9") < str(año)) and not (x["hasta"] and x["hasta"] <= fin)]
    valor = round(sum(v for c, v in saldos.items() if c[:2] in ("20", "21", "22") and not c.startswith(TERRENOS)), 2)
    amortizado, alta = -suma("280", "281", "282"), round(sum(x["valor"] for x in suyos), 2)
    suyo = round(sum(inversiones.amortizado(x, fin) for x in suyos if x["desde"] <= fin), 2)
    dicho = "; ".join(f"{c} {nombre(c)}, {eur(v)}" for c, v in sorted(saldos.items()) if c[:2] in ("20", "21", "22") and not c.startswith(TERRENOS) and v)
    neto, suyo_neto = valor - amortizado, alta - suyo  # lo que queda por amortizar: lo que ya no vale nada puede estar en un sitio y no en el otro
    if valor - alta > 1 and neto > 1:
        texto = (f"La apertura trae bienes que se amortizan ({dicho}), con {eur(amortizado)} ya amortizados, y en «Bienes de inversión» "
                 + (f"solo hay {eur(alta)}" if alta else "no hay ninguno") + f" de antes de {año}. Los que no están no se amortizan: dalos de alta en «Año», con lo que llevaba cada "
                 f"uno en «Ya amortizado», el 31/12/{año - 1}.")
    elif alta - valor > 1 and suyo_neto - neto > 1:
        texto = (f"En «Bienes de inversión» hay {eur(alta)} de antes de {año} y la apertura trae {eur(valor)}: lo que falta no está en el balance y se amortiza igual. Añádelo a la "
                 "apertura, con lo que llevaba amortizado.")
    elif alta and abs(neto - suyo_neto) > max(1, alta * .005):
        texto = (f"La apertura trae {eur(amortizado)} de amortización acumulada (281) y los bienes dados de alta de antes de {año} llevaban {eur(suyo)}. Si vale lo de la apertura, "
                 "escríbelo en «Ya amortizado» de cada bien, en «Año».")
    else:
        return []
    return [{"que": "bienes", "texto": texto, "poner": []}]
