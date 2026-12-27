"""¿Módulos o estimación directa? Lo del año calculado de las dos maneras con lo que hay apuntado, para decidir si se sigue en módulos el siguiente.

Salir de módulos (o volver) se dice en diciembre con el modelo 036, o presentando en abril el 130 en vez del 131, y vale tres años como poco (art. 33 del Reglamento
del IRPF). Quien sale en la renta sale también del régimen simplificado del IVA (art. 33.2 del Reglamento del IVA); quien está en recargo de equivalencia sigue en él.
Solo para quien está en módulos: al revés harían falta sus personas, metros, kilovatios… No decide nada: enseña los dos resultados y dice qué falta por apuntar. Lo
comprado a quien está en el criterio de caja cuenta entero, aunque aún no esté pagado: lo contrario sería comparar años distintos."""

from .importes import eur

AUTONOMO = {"G45", "G46"}  # la cuota o la mutualidad: en módulos no cambia nada, y por eso no suele estar apuntada


def _trimestres(xs):
    return " y ".join(filter(None, [", ".join(f"{q}.º" for q in xs[:-1]), f"{xs[-1]}.º"])) + " trimestre"


def _falta(p, año):
    """Lo que en módulos no hace falta apuntar y en estimación directa cambia el resultado."""
    from . import modulos

    md, simplificado, ventas = p["datos"]["md"], p["datos"]["simplificado"], [x for x in p["ingresos"] if not x.get("vendido")]
    sin_ventas = [q for q in (1, 2, 3, 4) if (md.get(f"dias{q}") if md.get("temporada") else modulos.parte(año, q, md)) and not any(x["t"] == q for x in ventas)]
    hay = {x.get("concepto") for x in p["gastos"] + p["tardios"]}
    sale = []
    if sin_ventas:
        sale.append(f"No hay ninguna venta apuntada en el {_trimestres(sin_ventas)}: lo de la estimación directa es solo lo de los demás.")
    if simplificado and not any(x["cuota"] for x in ventas):
        sale.append("Las ventas están apuntadas sin su IVA: el del régimen general no se puede calcular.")
    if not any(x["t"] <= 4 and not x.get("bien") for x in p["gastos"]):
        sale.append("No hay ninguna compra ni ningún gasto apuntado: en estimación directa restan.")
    else:
        if not hay & AUTONOMO:
            sale.append("No hay ninguna cuota de autónomo apuntada: en estimación directa es un gasto (en «Gastos sin factura»).")
        if modulos._con_sueldo(md.get("enero") or {}) and "G04" not in hay:
            sale.append("Hay personas asalariadas en los módulos y ningún sueldo apuntado: en estimación directa, los sueldos y su Seguridad Social son gastos.")
    return sin_ventas, sale


def comparar(b, año, p=None):
    """{año, filas: [[qué, en módulos, en estimación directa]], falta: [lo que falta por apuntar], dice, sin_renta} con lo del año, o None si no toca."""
    from . import renta
    from .almacen import Almacen
    from .cuentas import mirar
    from .trimestre import calcular

    p = p or mirar(b, año, 4)
    d, a = p["datos"], p["actividad_modulos"]
    if not d["modulos"] or not a or not d["md"].get("enero") or d["md"].get("sin_datos_base"):
        return None
    if not any(not x.get("vendido") for x in p["ingresos"]):
        return {"año": año, "filas": [], "falta": [], "sin_renta": "", "dice": f"No hay ninguna venta de {año} apuntada, y sin ellas no se puede saber qué saldría en estimación "
                "directa. Basta una línea por día en «Ingresos», con el total de la caja, y las compras y los gastos."}
    sin_ventas, falta = _falta(p, año)
    en_directa = p | {"datos": d | {"modulos": False, "simplificado": False}, "actividad_modulos": None,
                      "modelos": calcular(año, 4, p["ingresos"], p["gastos"], 0, d["beneficio_anterior"], recargo=d["recargo"], regularizacion=p.get("regularizacion"),
                                          exento=d["sin_303"])}
    dependiente = (b.hoja(año).get("renta") or {}).get("dependiente") == "si"
    filas = [["Lo que gana el negocio, para la renta", renta.actividad_modulos(p, año, p["bienes"])[0]["1482"],
              renta.actividad_directa(en_directa, año, dependiente, Almacen(b).variacion(año))[0]["0231"]]]
    iva = None
    if d["simplificado"] and any(x["cuota"] for x in p["ingresos"] if not x.get("vendido")):
        iva = ["IVA del año", round(sum(m["58"] for m, _ in p["modelos"]), 2), round(sum(m["46"] for m, _ in en_directa["modelos"]), 2)]
        filas.append(iva)
    cuotas, sin_renta = None, ""
    try:
        cuotas = [r["cuota"] and r["cuota"]["0595"] for r in (renta.calcular(b, año, x) for x in (p, en_directa))]
    except ValueError:  # una comunidad de bienes, o un año del que aún no hay reglas de la renta
        pass
    if cuotas and None in cuotas:
        cuotas, sin_renta = None, "Para ver también lo que se pagaría de renta, elige arriba la comunidad autónoma donde vive."
    dice = ""
    if cuotas:
        filas.append(["Renta (estimación), sin restar retenciones ni pagos a cuenta", *cuotas])
        if iva:
            filas.append(["Entre la renta y el IVA", *(round(x + y, 2) for x, y in zip(cuotas, iva[1:]))])
        if not sin_ventas and (iva or not d["simplificado"]):
            de_mas = round(filas[-1][2] - filas[-1][1], 2)
            dice = (f"Con lo que hay apuntado, en estimación directa se habrían pagado {eur(abs(de_mas))} {'más' if de_mas > 0 else 'menos'}." if de_mas else
                    "Con lo que hay apuntado, se habría pagado lo mismo de las dos maneras.")
    return {"año": año, "filas": filas, "falta": falta, "sin_renta": sin_renta, "dice": dice}


def en_una_linea(c):
    """Lo mismo, para la lista del cierre del año: lo que se habría pagado o, si no se sabe, lo que gana el negocio."""
    if not c or not c["filas"]:
        return c["dice"] if c else ""
    que, en_modulos, en_directa = c["filas"][-1] if len(c["filas"]) > 2 or c["filas"][-1][0].startswith("Renta") else c["filas"][0]
    return (f"con lo apuntado en {c['año']}, {que[0].lower()}{que[1:]}: {eur(en_modulos)} en módulos y {eur(en_directa)} en estimación directa"
            f"{' (falta por apuntar: mira en «Año» qué)' if c['falta'] else ''}. Dejar los módulos se dice en diciembre")
