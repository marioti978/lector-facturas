"""Quién no presenta el pago a cuenta de la renta (modelo 130) y por qué (art. 109 del Reglamento del IRPF).

- Un profesional o quien tiene una actividad agrícola, ganadera o forestal no está obligado si al menos el 70 % de los ingresos que tuvo el
  año anterior llevó retención (apartados 2 a 4). El año en que empieza se mira cada trimestre por separado (apartado 5): puede tocar en
  uno y en otro no.
- Desde 2027 (Real Decreto-ley 43/2026), tampoco quien facturó menos de 85.000 € el último año declarado y cuya renta salió a devolver
  por lo menos lo que había pagado con los 130, y quien ha optado por que se lo calcule Hacienda, que se lo cobra domiciliado.

Los trimestres en los que no toca no se presentan, no salen en los plazos ni en la previsión, no tienen fichero y no cuentan como
pagados en los siguientes ni en la renta. El cálculo se hace igual: de él sale lo ganado en el año. Al dar el trimestre por presentado
queda en su cierre («sin_130») que se hizo sin él."""

from . import inicio
from .importes import coma, solo_codigo

MINIMO = 70
OPCIONES = {
    "": "Sin decir: se presenta",
    "toca": "Sí me toca: el año pasado llevó retención menos del 70 % de lo que facturé",
    "retencion": "No me toca: el año pasado llevó retención el 70 % o más de lo que facturé",
    "empiezo": "Empecé este año: solo los trimestres en que menos del 70 % lleve retención",
    "exento": "No me toca (desde 2027): facturé menos de 85.000 € y la renta salió a devolver",
    "aeat": "Los calcula Hacienda y los domicilia (desde 2027)",
}
POR_RETENCION = ("toca", "retencion", "empiezo")
# los códigos de los libros registro: profesionales, y agrícolas, ganaderas y forestales (las de pesca no están en el art. 109)
PROFESIONALES, DEL_CAMPO = {"A05", "A04"}, {"A02", "B01", "B02", "B03"}
AGRARIAS = DEL_CAMPO | {"B04", "B05"}  # su 130 va en el apartado II: el 2 % de los ingresos del trimestre (art. 110.1.c)
# lo que más se retiene en cada una (arts. 101.5 de la Ley del IRPF y 95 de su Reglamento): con lo retenido y lo ingresado, lo que por lo
# menos llevó retención
RETIENEN = {True: 15, False: 2}
POR_QUE = {
    "sin_empezar": "No hay que presentarlo: todavía no había negocio.",
    "retencion": "No hay que presentarlo: el año pasado llevó retención el 70 % o más de lo que facturaste (art. 109 del Reglamento del IRPF).",
    "empiezo": "No hay que presentarlo este trimestre: ha llevado retención el 70 % o más de lo que has facturado en él (art. 109 del Reglamento del IRPF, "
               "para el año en que se empieza).",
    "exento": "No hay que presentarlo: facturaste menos de 85.000 € en el último año declarado y la renta salió a devolver por lo menos lo pagado con los 130 "
              "(art. 109.2 del Reglamento del IRPF).",
    "aeat": "No hay que presentarlo: lo calcula Hacienda y lo cobra en tu cuenta el último día del plazo (art. 110.5 del Reglamento del IRPF).",
    "cerrado": "No hay que presentarlo: el negocio ya había cerrado.",
}


def codigo(datos):
    from .libros import actividad

    return actividad(datos["epigrafe"], datos["actividad"])[0] if datos["epigrafe"] or datos["actividad"] else ""


def agraria(datos):
    return codigo(datos) in AGRARIAS


def por_retencion(datos):
    """Si por su actividad puede no estar obligado por llevar retención lo que cobra (en estimación directa; una sociedad no tiene 130)."""
    return not datos.get("sociedad") and not datos["modulos"] and codigo(datos) in PROFESIONALES | DEL_CAMPO


def opciones(año, datos):
    """Las respuestas que se ofrecen a ese negocio, [(clave, texto)]; ninguna, si el 130 no puede dejar de tocarle (o no lo tiene)."""
    from .trimestre import RDL_43_2026

    if datos.get("sociedad") or datos["modulos"]:
        return []
    suyas = [c for c in POR_RETENCION if por_retencion(datos)]
    if año >= 2027 and RDL_43_2026 and not datos.get("atribucion") and not agraria(datos):  # en una comunidad de bienes es cosa de cada uno
        suyas += ["exento", "aeat"]
    return [(c, OPCIONES[c]) for c in ("", *suyas)] if suyas else []


def con_retencion(ingresos, datos):
    """El tanto por ciento de esos ingresos que llevó retención, o None si no hay. La de una factura va en una sola de sus líneas. En el
    régimen de la agricultura, la compensación que se cobra es también ingreso."""
    de = lambda x: (solo_codigo(x["numero"]), x["nif"], x["fecha"])  # noqa: E731
    suyo = lambda x: x["ingreso"] + (x["cuota"] if datos.get("agricola") else 0)  # noqa: E731
    ingresos = [x for x in ingresos if not x.get("vendido")]  # vender un bien del negocio no es un ingreso de la actividad
    if agraria(datos):  # «los ingresos procedentes de la explotación», sin subvenciones ni indemnizaciones (art. 109 del Reglamento del IRPF)
        ingresos = [x for x in ingresos if not x.get("que_es")]
    con = {de(x) for x in ingresos if x.get("retencion") and x["numero"]}
    total = sum(map(suyo, ingresos))
    if total <= 0:
        return None
    return 100 * sum(suyo(x) for x in ingresos if x.get("retencion") or de(x) in con) / total


def del_año_anterior(datos, ingresos, cierres, primero=1):
    """El tanto por ciento del año anterior, o None si no se sabe: con lo apuntado, si sus trimestres (desde el `primero` en que hubo negocio) se presentaron
    con el programa; con otro, el justificante del 130 del 4.º (lo retenido entre lo ingresado) dice por lo menos cuánto fue. `cierres`: los de ese año."""
    if primero <= 4 and set(range(primero, 5)) <= set(cierres) and not any(c.get("externo") for c in cierres.values()):
        return con_retencion(ingresos, datos)
    m = (cierres.get(4) or {}).get("130") or {}
    if m.get("01", 0) > 0 and m.get("06"):
        minimo = 100 * m["06"] / m["01"] * 100 / RETIENEN[codigo(datos) in PROFESIONALES]
        return min(100, minimo) if minimo >= MINIMO else None  # menos no dice nada: puede que se le retuviera el 7 %
    return None


def _cerrado(datos, ingresos, q):
    """Si ese trimestre empezó con el negocio ya cerrado (`inicio.ultimo`) y sin ninguna venta: el 130 es de quien ejerce una actividad (art. 109.1), y se pedía a la vez que el 303 en que
    se pide la devolución (`inicio.cerrado`)."""
    return q > datos.get("ultimo", 4) and not any(x["t"] == q and not x.get("vendido") for x in ingresos)


def toca(datos, ingresos, q):
    """Si por lo que pone en «Datos del año» hay que presentar el 130 de ese trimestre."""
    if _cerrado(datos, ingresos, q):
        return False
    que = datos.get("pagos_130") or ""
    if que == "empiezo":
        return (con_retencion([x for x in ingresos if x["t"] == q], datos) or 0) < MINIMO
    return que in ("", "toca")


def fuera(datos, ingresos, hecho):
    """{trimestre: por qué no toca} de ese año. En lo presentado manda lo que se hizo: con su 130, aunque no hiciera falta, o sin él. De los de antes de
    empezar (`inicio`) y de los de después de cerrar no hay ninguno."""
    if datos.get("sociedad") or datos["modulos"]:
        return {}
    sale = {}
    for q in (1, 2, 3, 4):
        c = hecho.get(q) or {}
        if q < datos.get("primero", 1):
            sale[q] = "sin_empezar"
        elif c.get("sin_130"):
            sale[q] = c["sin_130"]
        elif not (c.get("130") or c.get("participes")) and not toca(datos, ingresos, q):
            sale[q] = "cerrado" if _cerrado(datos, ingresos, q) else datos["pagos_130"]
    return sale


def _pct(n):
    return f"{coma(int(n * 10 + 1e-6) / 10)} %"  # sin redondear hacia arriba: el 69,97 no llega al 70


def avisos(año, t, datos, ingresos, hecho, anterior):
    """[(gravedad, texto)] sobre si toca presentar el 130. `hecho`: lo presentado del año; `anterior`: lo de `del_año_anterior`."""
    que, a = datos.get("pagos_130") or "", []
    if datos.get("sociedad") or datos["modulos"]:
        return a
    suyo, primero = con_retencion([x for x in ingresos if x["t"] == t], datos), t == inicio.abierto(hecho, datos)
    donde = "en «Datos del año», «Pago a cuenta de la renta (130)»"
    if sin := [q for q, c in sorted(hecho.items()) if q <= t and c.get("sin_130") and toca(datos, ingresos, q)]:
        cuales = " y ".join(f"{q}T" for q in sin)
        a.append(("antes", f"El {cuales} se dio por presentado sin el 130, y con lo que pone ahora {donde}, sí tocaba. Quita la marca de presentado, "
                           "presenta el 130 (fuera de plazo) y vuelve a ponerla."))
    if not por_retencion(datos):
        return a
    if que == "retencion" and anterior is not None and anterior < MINIMO:
        a.append(("antes", f"El 130 sí toca: {donde} pone que no, porque el año pasado llevó retención el 70 % o más de lo facturado, y con lo que hay aquí de "
                           f"{año - 1} fue el {_pct(anterior)}. Mientras lo ponga, no se presenta ni sale en los plazos."))
    elif que == "retencion" and t == 4 and (este := con_retencion(ingresos, datos)) is not None:
        a.append(("ojo", f"Este año ha llevado retención el {_pct(este)} de lo facturado: el año que viene el 130 "
                         + ("tampoco toca." if este >= MINIMO else f"sí toca (hace falta el {MINIMO} %). Cámbialo {donde} cuando empiece el año.")))
    elif que == "empiezo" and suyo is not None:
        a.append(("ojo", f"El año en que se empieza, el 130 se mira cada trimestre: en este ha llevado retención el {_pct(suyo)} de lo facturado y "
                         + (f"hay que presentarlo (no tocaría con el {MINIMO} %)." if toca(datos, ingresos, t) else "no hay que presentarlo.")))
    elif que in ("", "toca") and anterior is not None and anterior >= MINIMO and primero:
        a.append(("revisa", f"El 130 no hace falta: el año pasado llevó retención el {_pct(anterior)} de lo facturado, y con el {MINIMO} % o más no hay que presentarlo "
                            f"(art. 109 del Reglamento del IRPF). Dilo {donde}, y deja de salir."))
    elif not que and anterior is None and suyo is not None and suyo >= MINIMO:
        a.append(("revisa", f"El 130 puede que no haga falta: en este trimestre ha llevado retención el {_pct(suyo)} de lo facturado. Si el año pasado también llegó al "
                            f"{MINIMO} %, o si has empezado este año, no hay que presentarlo (art. 109 del Reglamento del IRPF). Dilo {donde}."))
    return a
