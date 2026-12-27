"""Gastos que llegan cada mes y un mes faltan: la nómina, la luz, el teléfono. Nadie echa de menos lo que no está."""
from datetime import date, timedelta
from statistics import median

from .apuntes import GASTOS
from .importes import solo_codigo_nif

MES = 365.25 / 12
CADA_MES = (25, 37)  # días entre uno y el siguiente
HUECO = 45  # el que se pasa a primeros del mes siguiente no es un hueco
MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()


def huecos(pagos, hasta):
    """[(año, mes)] que faltan en una lista de (fecha, importe), o nada si no es algo mensual. `hasta`: último día que se mira."""
    por_dia = {}
    for f, n in pagos:
        try:
            dia = date.fromisoformat(f)
        except (ValueError, TypeError):  # una fecha que no lo es (de una carpeta leída antes de que se comprobara): no cuenta
            continue
        por_dia[dia] = por_dia.get(dia, 0) + n
    dias = sorted(por_dia)
    saltos = [(b - a).days for a, b in zip(dias, dias[1:])]
    seguidos = sum(CADA_MES[0] <= s <= CADA_MES[1] for s in saltos)
    # dos meses justos también es llevar el ritmo: es que falta uno
    a_ritmo = seguidos + sum(s > HUECO and abs(s - round(s / MES) * MES) <= 6 for s in saltos)
    if seguidos < 2 or a_ritmo < .6 * len(saltos):
        return []
    normal, faltan = median(por_dia.values()), []
    for a, b in zip(dias, [*dias[1:], None]):
        dias_sin = ((b or hasta) - a).days
        if dias_sin <= HUECO:
            continue
        # al final solo cuenta el mes entero que ha pasado, con margen para que llegue
        n = round(dias_sin / MES) - 1 if b else int((dias_sin - (HUECO - MES)) / MES)
        if b and por_dia[b] >= .8 * normal * (n + 1):  # llegaron juntos en uno
            continue
        # los meses de en medio; si no salen tantos (del 31 de enero al 1 de abril), por los días que tocaba
        mes = a.year * 12 + a.month - 1
        if b and b.year * 12 + b.month - 1 - mes - 1 != n:
            faltan += [((x := a + timedelta(days=dias_sin / (n + 1) * k)).year, x.month) for k in range(1, n + 1)]
        else:
            faltan += [((mes + k) // 12, (mes + k) % 12 + 1) for k in range(1, n + 1)]
    return faltan


def faltan(pagos, año, hasta):
    """Meses de ese año que faltan. Se mira el año solo y también con el anterior: lo que deja de apuntarse en enero solo se ve así."""
    pagos = [p for p in pagos if p[0] <= hasta.isoformat()]
    este = [p for p in pagos if p[0][:4] == str(año)]
    return sorted({m for p in (este, pagos) for a, m in huecos(p, hasta) if a == año})


def avisos(año, t, facturas, sin_factura, hoy=None):
    """Un texto por cada gasto mensual al que le falta algún mes de ese año (si son varios, uno para todos, con lo que más cuesta delante), y otro con lo que llegaba el año anterior y este no.
    `facturas` y `sin_factura`, de los dos años. Las facturas por revisar cuentan como llegadas."""
    grupos, años = {}, (str(año - 1), str(año))
    for f in facturas:
        d = f["datos"]
        if f["estado"] != "apartada" and (d.get("fecha") or "")[:4] in años and solo_codigo_nif(d["nif_emisor"]):
            grupos.setdefault(solo_codigo_nif(d["nif_emisor"]), (d["emisor"].strip(), []))[1].append((d["fecha"], d["total"]))
    for x in sin_factura:
        grupos.setdefault(x["concepto"], (GASTOS[x["concepto"]], []))[1].append((x["fecha"], x["gasto"]))
    fin = min(date(año + t // 4, 3 * t % 12 + 1, 1) - timedelta(days=1), hoy or date.today())
    sale, parados = [], []
    for nombre, pagos in grupos.values():
        meses = [MESES[m - 1] for m in faltan(pagos, año, fin)]
        if meses and not any(f[:4] == str(año) and f <= fin.isoformat() for f, _ in pagos):
            parados.append(f"«{nombre}»")
        elif meses:
            sale.append((-abs(median(n for _, n in pagos)), nombre, " y ".join([", ".join(meses[:-1]), meses[-1]] if len(meses) > 1 else meses)))
    if len(sale) > 2:
        sale = ["Llegan cada mes y les falta alguno: " + "; ".join(f"«{nombre}» ({cuales})" for _, nombre, cuales in sorted(sale)) + ". Busca si faltan; de lo que ya no pagues, no hagas caso."]
    else:
        sale = [f"«{nombre}» llega cada mes y no hay nada de {cuales}. Busca si falta; si ya no lo pagas, no hagas caso." for _, nombre, cuales in sale]
    if parados:
        sale.append(f"En {año - 1} llegaba cada mes y en {año} no hay nada: {', '.join(sorted(parados))}. Busca si falta; si ya no lo pagas, no hagas caso.")
    return sorted(sale)
