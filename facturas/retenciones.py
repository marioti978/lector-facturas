"""Retenciones que el negocio practica a otros y luego ingresa en Hacienda: 111 y 115 cada trimestre, 190 y 180 al año.

- 111: sueldos (trabajo, casillas 01-03) y profesionales (actividades económicas, 07-09). Las nóminas se escriben a mano en «Gastos sin
  factura», con el NIF del trabajador y la retención; los profesionales salen de sus facturas.
- 115: alquiler de local con retención: las facturas del proveedor cuyo tipo de gasto es «Alquileres y renting».
Lo de un trimestre es lo pagado en él; aquí se toma la fecha de la factura o de la nómina."""

import re

from .trimestre import Modelo

TRABAJO = {"G04", "G10"}  # sueldos y otros gastos de personal
# indemnizaciones y dietas: lo que no pasa de sus límites está exento y no va en el 111; lo que lleva retención, sí
TRABAJO_SI_RETIENE = {"G07", "G08"}
ALQUILER = "G12"
# a quién se le retiene por lo que vende del campo: a una persona y a las comunidades de bienes y sociedades civiles (art. 89.2 de la Ley del
# IRPF); a una sociedad o a una cooperativa, no
SE_RETIENE = re.compile(r"[0-9XYZKLMEJ]")

TITULOS_111 = (
    ("01", "Trabajo: número de perceptores"),
    ("02", "Trabajo: lo pagado"),
    ("03", "Trabajo: retenciones"),
    ("07", "Profesionales: número de perceptores"),
    ("08", "Profesionales: lo pagado"),
    ("09", "Profesionales: retenciones"),
    ("28", "Total retenciones"),
    ("30", "Resultado"),
)
TITULOS_115 = (
    ("01", "Número de arrendadores"),
    ("02", "Base de las retenciones"),
    ("03", "Retenciones"),
    ("05", "Resultado"),
)
IMPORTANTES = {"111": {"28", "30"}, "115": {"03", "05"}}


def percibido(x):
    """Lo que se paga por esa línea de una factura, que es sobre lo que se retiene. A un agricultor o a un ganadero en su régimen se le paga además la
    compensación, que es más precio (consulta V1293-21 de la Dirección General de Tributos)."""
    return round(x["base"] + (x["cuota"] if x.get("agraria") else 0), 2)


def quien(x):
    return x.get("nif_perceptor") or x.get("nif") or x["nombre"].strip().lower()


def retenidas(gastos):
    """Facturas con retención: la lleva la primera línea, pero la base es la de todas."""
    return {x["id"] for x in gastos if x.get("retencion") and not x.get("sin_factura") and x.get("id")}


def clase(x, con):
    """«trabajo», «profesional», «alquiler» o None si esa línea no lleva retención que ingresar. `con`: lo de `retenidas`."""
    if x.get("sin_factura"):
        return "trabajo" if x.get("concepto") in TRABAJO or x.get("retencion") and x.get("concepto") in TRABAJO_SI_RETIENE else None
    if x.get("id") not in con:
        return None
    return "alquiler" if x.get("concepto") == ALQUILER else "profesional"


def modelo_111(t, gastos):
    con = retenidas(gastos)
    m, perceptores = Modelo(), {"trabajo": set(), "profesional": set()}
    for x in gastos:
        c = clase(x, con)
        if x["t"] != t or c not in perceptores:
            continue
        base, ret = ("02", "03") if c == "trabajo" else ("08", "09")
        m.sumar(base, x, x["gasto"] if c == "trabajo" else percibido(x))
        if x.get("retencion"):
            m.sumar(ret, x, x["retencion"])
        perceptores[c].add(quien(x))
    m["01"], m["07"] = len(perceptores["trabajo"]), len(perceptores["profesional"])
    m["28"] = m.suma("03", "09")
    m["30"] = m["28"]
    return m


def modelo_115(t, gastos):
    con = retenidas(gastos)
    m, arrendadores = Modelo(), set()
    for x in gastos:
        if x["t"] == t and clase(x, con) == "alquiler":
            m.sumar("02", x, x["base"]), m.sumar("03", x, x["retencion"])
            arrendadores.add(quien(x))
    m["01"] = len(arrendadores)
    m["05"] = m.suma("03")
    return m


# Qué clave y subclave del 190 le toca a una factura por el tanto por ciento que lleva retenido (art. 95 del Reglamento del IRPF): el 15 %
# de los profesionales, el 7 % de los que empiezan, el 1 % de las actividades en módulos y el 2 % de las agrícolas y ganaderas
POR_PORCENTAJE = ((15, "G01"), (7, "G03"), (1, "H04"), (2, "H01"))
PORCENTAJES = (15, 7, 19, 1, 2)  # con el 19 % de los alquileres, por orden de cuál es más corriente


def _porcentajes(gastos, con):
    """{id de cada factura con retención: el tanto por ciento retenido}. Sobre todas sus líneas o, si así no da ninguno de los que hay, sobre
    las que lleven IVA o una sola: los suplidos de un abogado o de una gestoría (una tasa, un registro) van en la factura sin retención. Uno de los
    que hay vale si da lo retenido al céntimo: 0,01 € de un recibo de 0,74 € es el 2 %, no el 1,4."""
    lineas = {}
    for x in gastos:
        if clase(x, con) in ("profesional", "alquiler"):
            lineas.setdefault(x["id"], []).append(x)
    sale = {}
    for i, suyas in lineas.items():
        retenido = sum(x.get("retencion") or 0 for x in suyas)
        bases = [sum(map(percibido, suyas)), sum(percibido(x) for x in suyas if x.get("tipo")), *map(percibido, suyas)]
        tantos = [100 * retenido / n for n in bases if n]
        suyos = (2, 1) if any(x.get("agraria") for x in suyas) else PORCENTAJES
        justo = (n for base in bases for n in suyos if retenido and abs(retenido - base * n / 100) < .0051)
        sale[i] = next(justo, None) or next((x for x in tantos if any(abs(x - n) < .3 for n in PORCENTAJES)), tantos[0] if tantos else 0)
    return sale


def resumen_anual(gastos, claves=None):
    """190 (trabajo, clave A; profesionales, G; actividades en módulos o del campo, H) y 180 (alquiler): una fila por perceptor, clave y
    subclave. La de una factura sale de su porcentaje; si no es de ninguna, la subclave va vacía y la elige una persona. `claves`:
    {nif: «G05»}, las elegidas (`informativas`). En el 180, el último «porcentaje» del año, como lo pide su diseño de registro."""
    filas, con, claves = {}, retenidas(gastos), claves or {}
    tantos = _porcentajes(gastos, con)
    for x in sorted(gastos, key=lambda x: x.get("fecha") or ""):
        c = clase(x, con)
        if not c:
            continue
        nif = x.get("nif_perceptor") or x.get("nif", "")
        if c == "alquiler":
            modelo, cual = "180", ""
        else:
            de_oficio = "A00" if c == "trabajo" else next((k for n, k in POR_PORCENTAJE if abs(tantos[x["id"]] - n) < .3), "H" if x.get("agraria") else "G")
            if x.get("agraria") and de_oficio == "H04":  # con compensación agraria, el 1 % es el del engorde de porcino y la avicultura
                de_oficio = "H02"
            elegida = claves.get(nif) or ""  # la de quien cobra un sueldo y además hace facturas, solo donde puede ser
            modelo, cual = "190", elegida if elegida[:1] in tuple("AEF" if c == "trabajo" else "FGHI") else de_oficio
        f = filas.setdefault(
            (modelo, cual, quien(x)),
            {
                "modelo": modelo,
                "clave": cual[:1],
                "subclave": cual[1:],
                "clase": c,
                "de_oficio": "" if c == "alquiler" else de_oficio,
                "nif": nif,
                "nombre": x["nombre"],
                "importe": 0,
                "retencion": 0,
                "porcentaje": 0,
                "lineas": [],
            },
        )
        importe = x["gasto"] if c == "trabajo" else percibido(x)
        f["importe"] = round(f["importe"] + importe, 2)
        f["retencion"] = round(f["retencion"] + (x.get("retencion") or 0), 2)
        f["porcentaje"] = round(tantos.get(x.get("id"), 0), 1) or f["porcentaje"]
        f["lineas"].append((x, importe))
    # una factura y su abono entero se anulan: quien se queda sin importe ni retención no es perceptor del año
    return sorted(
        (f for f in filas.values() if f["importe"] or f["retencion"]),
        key=lambda f: (f["modelo"], f["clave"], f["nombre"].lower(), f["subclave"]),
    )


def avisos(año, t, gastos, m111, m115, sin_local=True, ya=(), cerrado=False):
    """`sin_local`: si falta por escribir algo del local alquilado, que lo pide el 180 (`informativas`). `ya`: los que se dieron por presentados del
    4.º trimestre antes que lo demás (si han cambiado, lo dice `rectificar`); `cerrado`: si el trimestre entero ya está presentado."""
    from .libros import _eur

    a = []
    trabajo = [x for x in gastos if x["t"] == t and clase(x, set()) == "trabajo"]
    if any(not x.get("nif_perceptor") for x in trabajo):
        a.append(
            (
                "ojo",
                "Hay sueldos sin el NIF del trabajador: el 111 cuenta a los perceptores (casilla 01) por su NIF y, sin él, por cada texto "
                "distinto, así que puede salir de más o de menos (compruébalo antes de presentar); el 190 del año lo pide.",
            )
        )
    if trabajo and not m111.get("03"):
        a.append(
            (
                "ojo",
                "Hay sueldos y ninguna retención escrita. Si las nóminas llevan IRPF, escríbelo en la columna «Retención»: va al 111.",
            )
        )
    for modelo, m, casilla in (("111", m111, "30"), ("115", m115, "05")):
        if any(v < 0 for c, v in m.items() if c not in ("01", "07")):
            que = f"sale negativo ({_eur(m[casilla])})" if m[casilla] < 0 else "lleva importes en negativo"
            a.append(
                (
                    "antes",
                    f"El {modelo} de este trimestre {que} por un abono con retención: Hacienda no lo admite así y aquí no se hace su "
                    "fichero. Si la factura abonada no llegó a pagarse, lo ingresado de más se recupera rectificando el "
                    f"{modelo} de su trimestre; si se pagó, mira antes cómo se recupera.",
                )
            )
    if m115.get("02", 0) > 0 and m115["03"] > m115["02"] * .2:  # el formulario rechaza más del 20 % (servicio de validación de la AEAT, 23-dic-2026)
        con, por_factura = retenidas(gastos), {}
        for x in gastos:
            if x["t"] == t and clase(x, con) == "alquiler":
                por_factura.setdefault((x.get("id"), x["nombre"]), []).append(x)
        de_mas = {quien for (_, quien), suyas in por_factura.items() if sum(x.get("retencion") or 0 for x in suyas) > sum(x["base"] for x in suyas) * .2}
        a.append(
            (
                "antes",
                f"El 115 de este trimestre lleva {_eur(m115['03'])} retenidos de {_eur(m115['02'])} de alquiler, y lo que se retiene es el 19 %: Hacienda no "
                f"admite más del 20 %. Mira la base y la retención de {', '.join(sorted(de_mas)) or 'las facturas de alquiler'}.",
            )
        )
    # quien le compra a un agricultor que es una persona le retiene (art. 95.4 del Reglamento del IRPF), del precio y de la compensación
    del_campo, sin_retener, de_menos = {}, set(), set()
    for x in gastos:
        if x["t"] == t and x.get("id"):
            del_campo.setdefault(x["id"], []).append(x)
    for suyas in del_campo.values():
        if not any(x.get("agraria") for x in suyas) or suyas[0].get("recibo") == "pesca":
            continue
        retenido, precio, todo = abs(sum(x.get("retencion") or 0 for x in suyas)), abs(sum(x["base"] for x in suyas)), abs(sum(map(percibido, suyas)))
        if not retenido and any(x["cuota"] > 0 for x in suyas) and SE_RETIENE.match(suyas[0]["nif"] or ""):
            sin_retener.add(suyas[0]["nombre"])
        elif any(abs(retenido - precio * n / 100) < .015 < abs(retenido - todo * n / 100) for n in (1, 2)):
            de_menos.add(suyas[0]["nombre"])
    if sin_retener:
        a.append(
            (
                "revisa",
                f"Recibos de agricultores o ganaderos sin retención: {', '.join(sorted(sin_retener))}. A una persona o a una comunidad de bienes se le "
                "retiene el 2 % de lo que se le paga, también de la compensación (el 1 % por engordar cerdos o aves; a un pescador, nada), y se "
                "ingresa con el 111: si se le ha retenido, escríbelo en su factura.",
            )
        )
    if de_menos:
        a.append(
            (
                "revisa",
                f"Retención hecha solo sobre el precio, en recibos de agricultores o ganaderos: {', '.join(sorted(de_menos))}. Va sobre todo lo que se paga, el "
                "precio más la compensación (consulta V1293-21 de la Dirección General de Tributos), y lo que hay que ingresar es lo que se debió retener.",
            )
        )
    partes = [f"el {modelo} ({_eur(m[casilla])})" for modelo, m, casilla in (("111", m111, "30"), ("115", m115, "05")) if m[casilla] > 0 and modelo not in ya]
    if partes:
        from .comprobar import fecha_escrita
        from .resumen import plazo_retenciones

        # el del 4.º trimestre no espera al 30 de enero, como el 303 y el 130
        cuando = f" {'Se presenta' if len(partes) == 1 else 'Se presentan'} hasta el {fecha_escrita(plazo_retenciones(año, 4))}, antes que lo demás del trimestre."
        cuando = cuando if t == 4 and not cerrado else ""
        a.append(("ojo", "Este trimestre toca ingresar retenciones: " + " y ".join(partes) + "." + cuando))
    if m115["01"] and sin_local:
        a.append(
            (
                "ojo",
                "Para el 180 del año hacen falta la referencia catastral y la dirección del local alquilado, que no salen de la factura: "
                "se escriben en «Año», en la ficha de quien lo alquila.",
            )
        )
    return a
