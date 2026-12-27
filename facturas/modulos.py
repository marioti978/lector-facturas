"""Módulos: estimación objetiva del IRPF (pago fraccionado, modelo 131) y régimen simplificado del IVA (303), con la Orden de módulos.

Las tablas salen del BOE con `scripts/modulos_orden.py` (`facturas/modulos/<año>.json`). Las reglas, de las instrucciones del anexo II de
la Orden HAC/1425/2025 (para 2026) y de las del modelo 131 y el 303 de la Agencia Tributaria:
- IRPF: rendimiento neto previo (unidades × rendimiento por unidad), menos los incentivos al empleo y la amortización, por los índices
  correctores generales (pequeña dimensión, temporada, exceso, inicio de actividad) y menos la reducción general (5 % en 2026).
  Cada trimestre se paga el 4 % (3 % con una persona asalariada como mucho, 2 % sin ninguna) del rendimiento con los datos a 1 de enero.
- IVA: cuota devengada por operaciones corrientes (unidades × cuota por unidad). Los tres primeros trimestres se ingresa a cuenta un
  porcentaje de la de 1 de enero; en el cuarto, la cuota del año (devengada menos lo soportado en el año y el 1 % de difícil
  justificación, con una cuota mínima) menos lo ingresado a cuenta.
Se calculan las actividades que el lector cotejó cifra a cifra con el BOE (`_se_calcula`); las de `COMPROBADAS`, además, a mano.
"""

import json
import math
import re
import unicodedata
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from .importes import centimos, eur

CARPETA = Path(__file__).parent / "modulos"
# Comparadas una a una con el BOE (rendimientos, cuotas, cuota mínima, ingreso a cuenta y cuantía de exceso)
COMPROBADAS = {2026: {"671.4", "671.5", "672.1, 2 y 3", "673.1", "673.2", "675", "676"}}
# En las que reparten el personal asalariado en dos módulos (panaderías y pastelerías: fabricación y resto) la Orden no dice cómo se calcula
# la rebaja por empleo; aquí, como el formulario del 131 (servicio de validación, 23-dic-2026): los tramos, con la suma de las dos, y el
# coeficiente que sale, por el rendimiento medio de una unidad. Para lo demás (pequeña dimensión, porcentaje del 131) también cuentan juntas.
# «Hasta 2 trabajadores», «no más de una persona asalariada»: son unidades, es decir, horas, y no personas (dos a media jornada son una).
# Sentencia del Tribunal Supremo 1667/2023, de 13 de diciembre, que siguen el Manual de Renta y las instrucciones y el formulario del 131.
# Índices correctores especiales (letra a de la instrucción 2.3 del anexo II): prensa en quioscos (a.1), taxis (a.2), transporte de
# viajeros (a.3) y de mercancías y mudanzas (a.4). A estas tres últimas no se les aplica el de empresa de pequeña dimensión.
TRANSPORTE = {"un_vehiculo": "Un único vehículo", "tractocamiones": "Con tractocamiones y sin semirremolques",
              "un_tractocamion": "Un único tractocamión, sin semirremolques"}


def quiosco(a):
    """Prensa en un quiosco de la vía pública: tiene su índice especial, sus tramos de población y su letra en el 131. La otra actividad del 659.4 (librería y
    papelería) los nombra para decir que no lo es: «excepto en quioscos situados en la vía pública»."""
    nombre = llano_actividad(a)
    return a["epigrafe"].startswith("659.4") and "quioscos" in nombre and "excepto" not in nombre


def especial(a, datos):
    """(nombre, índice) del índice corrector especial de la actividad; (nombre, None) si falta un dato para saberlo; None si no tiene."""
    e, transporte = a["epigrafe"], datos.get("transporte") or ""
    poblacion = datos.get("poblacion") or 0
    if quiosco(a):
        if datos.get("madrid_barcelona"):
            return "Quiosco de prensa en Madrid o Barcelona", 1.00
        return ("Quiosco de prensa", 0.95 if poblacion > 100000 else 0.80) if poblacion else ("Quiosco de prensa", None)
    if e == "721.2":
        if not poblacion:
            return "Taxi", None
        return "Taxi", next(i for tope, i in ((2000, 0.75), (10000, 0.80), (50000, 0.85), (100000, 0.90), (float("inf"), 1.00)) if poblacion <= tope)
    if e == "721.1 y 3":
        return ("Transporte de viajeros con un único vehículo", 0.80) if transporte == "un_vehiculo" else ("Transporte de viajeros", 1.00)
    if e.startswith(("722", "757")):
        i = {"un_vehiculo": 0.80, "tractocamiones": 0.90, "un_tractocamion": 0.75}.get(transporte, 1.00)
        return (TRANSPORTE.get(transporte, "Transporte de mercancías o mudanzas"), i)
    return None


def llano_actividad(a):
    return _llano(a["actividad"])


def _sin_pequeña(a):
    return a["epigrafe"].startswith(("721.", "722", "757"))


def pocos_vehiculos(datos):
    """Requisito del índice de empresa de pequeña dimensión: «no más de un vehículo afecto, y de hasta 1.000 kg de carga» (la marca de
    «Módulos»). Con el número de vehículos escrito: ninguno lo cumple siempre; uno, si está la marca; dos o más, nunca."""
    n = datos.get("vehiculos")
    if n is None:
        return bool(datos.get("vehiculo"))
    return n == 0 or (n == 1 and bool(datos.get("vehiculo")))


def _asalariados(a):
    return [m for m in a.get("irpf", []) if "asalariado" in _llano(m["definicion"]) and "no asalariado" not in _llano(m["definicion"])]


def _se_calcula(a):
    """Cotejada cifra a cifra con el BOE al leerla (`scripts/modulos_orden.py`), con módulos del IRPF y, si los tiene del IVA, con su cuota mínima y su ingreso a
    cuenta. Todas las de 2026 se han pasado por el servicio de validación de la AEAT (`scripts/servalidos.py preparar --orden`)."""
    return (not a.get("dudosa") and a.get("irpf") and _asalariados(a)
            and (not a.get("iva") or (a.get("minima") is not None and a.get("ingreso_a_cuenta") is not None)))
TRAMOS_EMPLEO = ((1, 0.10), (3, 0.15), (5, 0.20), (8, 0.25), (float("inf"), 0.30))
# Amortización en módulos: coeficiente lineal máximo de la tabla de la Orden, por grupo (clases de `bienes`)
AMORTIZACION = {
    "edificio": 5,
    "nave": 5,
    "informatica": 40,
    "utiles": 40,
    "mobiliario": 25,
    "maquinaria": 25,
    "vehiculo": 25,
}
DATOS = (
    "epigrafe",
    "poblacion",
    "un_local",
    "vehiculo",
    "vehiculos",
    "temporada",
    "inicio",
    "asalariados_antes",
    "amortizacion",
    "alta",
    "baja",
    "transporte",
    "madrid_barcelona",
    "empleo",
    "personas",
    "personas_antes",
    "dias_antes",
    "dias1",
    "dias2",
    "dias3",
    "dias4",
    "sin_datos_base",
    "horas_titular",
    "horas_conyuge",
    "horas_hijos",
    "titular_discapacidad",
    "mesas_capacidad",
    "comisiones1",
    "comisiones2",
    "comisiones3",
    "comisiones4",
)


def indice_temporada(dias):
    """1,50, 1,35 o 1,25 según los días de temporada (hasta 180); None si no es actividad de temporada."""
    if not dias or dias > 180:
        return None
    return 1.50 if dias <= 60 else 1.35 if dias <= 120 else 1.25


def dias_de_antes(md):
    """De temporada: los días que abrió el año anterior (si no se han escrito, los de este). Los pagos del año van con los signos y los índices de entonces
    (instrucciones 3 del IRPF y 4 y 6 del IVA): por ellos se reparte lo del año, y ellos dicen qué índice de temporada toca en cada trimestre."""
    return md.get("dias_antes") or md["temporada"]


def periodo(año, md):
    """(primer día, último día) de actividad en el año: el de alta y el de baja, si son de ese año."""
    alta, baja = md.get("alta"), md.get("baja")
    return max(alta or date(año, 1, 1), date(año, 1, 1)), min(baja or date(año, 12, 31), date(año, 12, 31))


def parte(año, q, md):
    """Qué parte del trimestre `q` hubo actividad (días con actividad entre días del trimestre). Instrucción 5 del anexo II: el
    trimestre entero paga entero; el que se empieza o se acaba a medias, en proporción a sus días."""
    desde, hasta = periodo(año, md)
    inicio, fin = date(año, 3 * q - 2, 1), date(año + q // 4, 3 * q % 12 + 1, 1)
    dias = (min(hasta + timedelta(days=1), fin) - max(desde, inicio)).days
    return max(0, dias) / (fin - inicio).days


def _llano(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = re.sub(
        r"[^a-z0-9]+", " ", "".join(c for c in s if not unicodedata.combining(c))
    )
    return " ".join(
        p
        for p in s.split()
        if p not in ("de", "la", "del", "el", "los", "las", "y", "por")
    )


@lru_cache(maxsize=None)
def orden(año):
    """Las tablas de la Orden de ese año, leídas una sola vez (cada trimestre que se abría las leía setenta): lo que da no se cambia."""
    f = CARPETA / f"{año}.json"
    return json.loads(f.read_text()) if f.exists() else None


def actividades(año):
    """[(epígrafe, actividad)] que se pueden usar ese año."""
    o = orden(año) or {"actividades": {}}
    return [(e, a["actividad"]) for e, a in sorted(o["actividades"].items()) if _se_calcula(a)]


def actividad(año, epigrafe):
    o = orden(año)
    if not o or epigrafe not in o["actividades"] or not _se_calcula(o["actividades"][epigrafe]):
        return None
    return o["actividades"][epigrafe] | {
        "reduccion": o["reduccion"],
        "norma": o["norma"],
    }


def signos(a):
    """Lo que hay que contar, sin repetir: {clave: (definición, unidad)}. El «personal empleado» del IVA es la suma de las personas. Las comisiones no
    se cuentan un día: van por trimestres (`comisiones`)."""
    sale, suyas = {}, comisiones(a)
    for m in a.get("irpf", []) + a.get("iva", []):
        k = _llano(m["definicion"])
        if k != "personal empleado" and m is not suyas:
            sale.setdefault(k, (m["definicion"].rstrip("."), m["unidad"].rstrip(".")))
    return sale


def comisiones(a):
    """El módulo del IVA de las comisiones (loterías, máquinas de apuestas…), si la actividad lo tiene. Es una actividad accesoria: cada trimestre se
    ingresa entera la cuota de lo cobrado en él, no un porcentaje de la de 1 de enero (instrucción 7 del IVA, anexo II de la Orden)."""
    return next((m for m in a.get("iva", []) if _llano(m["definicion"]).startswith("importe total comisiones")), None)


def cobradas(a, md):
    """Lo cobrado por esas comisiones en cada trimestre. Antes se escribían todas juntas, con las unidades del año: si es lo único que hay, por igual."""
    if not (m := comisiones(a)):
        return [0, 0, 0, 0]
    suyas = [md.get(f"comisiones{q}") for q in (1, 2, 3, 4)]
    if any(n is not None for n in suyas):
        return [n or 0 for n in suyas]
    k = _llano(m["definicion"])
    todas = (md.get("media") or {}).get(k, (md.get("enero") or {}).get(k, 0))
    return [round(todas / 4, 2)] * 3 + [round(todas - 3 * round(todas / 4, 2), 2)]


@lru_cache(maxsize=None)
def para_elegir(año):
    """Lo que enseña «Módulos» en «Datos del año»: cada actividad con los signos que hay que contar."""
    sale = []
    for e, n in actividades(año):
        a = actividad(año, e)
        suyas = comisiones(a)
        sale.append({"epigrafe": e, "actividad": n, "signos": [{"clave": k, "texto": d, "unidad": u} for k, (d, u) in signos(a).items()]}
                    | ({"comisiones": {"texto": suyas["definicion"].rstrip("."), "clave": _llano(suyas["definicion"])}} if suyas else {}))
    return sale


def _unidades(m, cuenta):
    k = _llano(m["definicion"])
    if k == "personal empleado":  # todas las personas: no asalariadas y asalariadas (también las de fabricación y el resto)
        return round(sum(v for s, v in cuenta.items() if "asalariado" in s), 2)
    return cuenta.get(k, 0)


def por_signo(signos, cuenta):
    """[(unidades, importe)] de cada signo, con su importe al céntimo. El total es la suma de esos importes, como en los formularios del 131 y el 303: con la
    de los importes sin redondear puede salir un céntimo de diferencia, y entonces no admiten el fichero (servicio de validación, 23-dic-2026)."""
    return [(u, centimos(u * m["importe"])) for m in signos for u in [_unidades(m, cuenta)]]


def con_su_tabla(bienes):
    """Los bienes con el coeficiente máximo de la Orden, que es con el que se restan en módulos (no con la tabla de estimación directa, ni de
    una vez)."""
    return [x | {"porcentaje": AMORTIZACION.get(x["clase"], 25), "escaso": False} for x in bienes]


def amortizacion(bienes, año, hasta=None):
    """Amortización en módulos con el coeficiente lineal máximo. Sin `hasta`, la del año, por días. Con `hasta`, la del pago fraccionado:
    la de un año entero de cada bien que ya se usa ese día (instrucción 3 del anexo II: «el coeficiente lineal máximo que corresponde a
    cada uno de los bienes amortizables existentes en la fecha de cómputo de los datos-base», que es el 1 de enero o el día del alta),
    sin pasar de lo que le quede por amortizar."""
    def hecho(b, coef, dia):
        """Lo amortizado antes del día `dia`: por días desde que se usa o, si se escribió lo que ya llevaba un día, desde ese."""
        if b.get("ya") and dia > b["ya"][1]:
            return b["ya"][0] + b["valor"] * coef * ((dia - b["ya"][1]).days - 1) / 365
        antes = b["valor"] * coef * max(0, (dia - b["desde"]).days) / 365
        return min(antes, b["ya"][0]) if b.get("ya") else antes

    total = 0
    for b in bienes:
        coef = AMORTIZACION.get(b["clase"], 25) / 100
        desde, baja = b["desde"], b.get("hasta")
        fin_año = min(date(año, 12, 31), baja) if baja else date(año, 12, 31)  # un bien dado de baja (vendido, tirado) deja de amortizarse
        if hasta:
            if desde > hasta or baja and baja < hasta:
                continue
            cuota = min(b["valor"] * coef, max(0, b["valor"] - hecho(b, coef, hasta)))
        else:
            inicio = max(desde, date(año, 1, 1))
            if inicio > fin_año:
                continue
            dias = (fin_año - inicio).days + 1
            cuota = min(b["valor"] * coef * dias / 365, max(0, b["valor"] - hecho(b, coef, inicio)))
        total += cuota * b.get("afecto", 100) / 100
    return round(total, 2)


def indice_inicio(año, md):
    """El índice corrector del primer año de una actividad nueva y del segundo: 0,80 y 0,90 o, si el titular tiene una discapacidad del 33 % o más, 0,60 y
    0,70 (instrucción 2.3.b.4 del anexo II). None si no toca: la actividad es de antes o de temporada."""
    inicio = md.get("inicio") or (md["alta"].year if md.get("alta") else None)
    if not inicio or año - inicio not in (0, 1) or indice_temporada(md.get("temporada")):
        return None
    return {0: (0.80, 0.60), 1: (0.90, 0.70)}[año - inicio][bool(md.get("titular_discapacidad"))]


def irpf(a, cuenta, datos, amortizado=0, año=None, fraccionado=False):
    """Fases del rendimiento neto. `cuenta`: unidades por signo; `datos`: población, un_local, vehiculo, temporada, inicio, asalariados_antes.

    `fraccionado`: es el del pago fraccionado (131), con las unidades a 1 de enero. Ahí la rebaja por empleo es solo la de la tabla por
    tramos: el 0,40 de lo que sube la plantilla compara la media del año con la del anterior, que no se sabe hasta que acaba (el
    formulario del 131 no lo pide ni lo aplica, y rechaza el fichero que lo lleva: «los incentivos al empleo no coinciden»). Va en la renta."""
    modulos = a["irpf"]
    previo = round(sum(n for _, n in por_signo(modulos, cuenta)), 2)
    asalariados = _asalariados(a)
    unidades = asalariadas(a, cuenta)
    empleo = 0
    if datos.get("empleo") is not None:  # escrita a mano: manda
        empleo = datos["empleo"]
    elif unidades:
        # el 0,40 de lo que suben las unidades, si también sube el número de personas (Manual de Renta, minoración por incentivos al
        # empleo); si no se ha escrito cuántas personas son, se da por hecho
        personas, antes = datos.get("personas"), datos.get("personas_antes")
        sube = personas is None or antes is None or personas > antes
        # sin escribir las unidades del año anterior no se sabe cuánto suben: no es que antes no hubiera nadie (eso es un 0 escrito), y
        # darlo por cero ponía toda la plantilla al 0,40, la rebaja máxima; lo dice un aviso
        hubo = datos.get("asalariados_antes")
        diferencia = max(0, round(unidades - hubo, 2)) if sube and hubo is not None and not fraccionado else 0
        resto, coef, abajo = unidades - diferencia, 0.40 * diferencia, 0
        for tope, c in TRAMOS_EMPLEO:
            if resto <= abajo:
                break
            coef += (min(resto, tope) - abajo) * c
            abajo = tope
        # con dos módulos de personal asalariado (panaderías y pastelerías), por lo que da de media una unidad
        medio = sum(cuenta.get(_llano(m["definicion"]), 0) * m["importe"] for m in asalariados) / unidades
        empleo = centimos(coef * medio)
    minorado = round(previo - empleo - amortizado, 2)
    neto, indices = minorado, []
    if (x := especial(a, datos)) and x[1] is not None:  # primero los especiales (instrucción 2.3)
        neto, _ = centimos(neto * x[1]), indices.append(x)
    pequeña = datos.get("un_local") and pocos_vehiculos(datos) and unidades <= 2 and not _sin_pequeña(a)  # «hasta 2 trabajadores», por sus horas
    if pequeña:
        poblacion = datos.get("poblacion") or 0
        i = (
            0.90
            if unidades
            else 0.70
            if 0 < poblacion <= 2000
            else 0.75
            if 0 < poblacion <= 5000
            else 0.80
        )
        if unidades or poblacion:
            neto, _ = (
                centimos(neto * i),
                indices.append(("Empresa de pequeña dimensión", i)),
            )
        else:
            pequeña = False
    if indice_temporada(datos.get("temporada")) and (i := indice_temporada(dias_de_antes(datos) if fraccionado else datos["temporada"])):
        neto, _ = centimos(neto * i), indices.append(("Temporada", i))
    if not pequeña and a.get("exceso") and neto > a["exceso"]:
        neto, _ = (
            centimos(a["exceso"] + (neto - a["exceso"]) * 1.30),
            indices.append((f"Exceso sobre {eur(a['exceso'])}", 1.30)),
        )
    if año and (i := indice_inicio(año, datos)):
        neto, _ = centimos(neto * i), indices.append(("Inicio de actividad", i))
    reduccion = centimos(neto * a["reduccion"] / 100)
    return {
        "previo": previo,
        "empleo": empleo,
        "amortizacion": amortizado,
        "minorado": minorado,
        "indices": indices,
        "modulos": neto,
        "reduccion": reduccion,
        "neto": round(neto - reduccion, 2),
    }


def _coma(n):
    return f"{n:.2f}".replace(".", ",")


def _lista_y(cosas):
    cosas = [f"«{c}»" for c in cosas]
    return cosas[0] if len(cosas) == 1 else ", ".join(cosas[:-1]) + " ni " + cosas[-1]


def cortado(x):
    """Al segundo decimal, sin redondear: así pasan los formularios del 131 y el 303 las horas a personas y los días a mesas (servicio de validación de la AEAT,
    23-dic-2026; el Manual de Renta, 2.434 horas entre 1.800 son 1,35)."""
    return math.floor(round(x * 100, 6)) / 100


def no_asalariados(md, asalariados=0):
    """Unidades de personal no asalariado desde las horas al año (anexo II, regla 1.ª): el titular, por su tiempo (1.800 horas = 1; al
    75 % con discapacidad del 33 % o más); el cónyuge y los hijos menores, por sus horas y al 50 % si el titular se computa por entero (antes
    de la discapacidad) y no hay más de una persona asalariada. None si no se han escrito horas."""
    titular, conyuge, hijos = (md.get(k) for k in ("horas_titular", "horas_conyuge", "horas_hijos"))
    if titular is None and conyuge is None and hijos is None:
        return None
    t = min(titular or 0, 1800) / 1800
    unidades = t * (0.75 if md.get("titular_discapacidad") else 1)
    resto = ((conyuge or 0) + (hijos or 0)) / 1800
    return cortado(unidades + resto * (0.5 if t >= 1 and asalariados <= 1 else 1))


def horas_no_asalariados(md, unidades, asalariados=0):
    """(titular, cónyuge, hijos menores): las horas al año que piden los formularios del 131 y el 303. Las escritas en «Módulos» o, si no hay, las que dan esas
    unidades (`no_asalariados`, al revés): el titular a jornada completa y lo que pase de una persona, del cónyuge. None si ni él lo llena (más de 1.800 horas):
    los formularios no lo admiten y no se puede saber quién más trabaja."""
    escritas = [md.get(k) for k in ("horas_titular", "horas_conyuge", "horas_hijos")]
    if any(h is not None for h in escritas):
        return tuple(round(h or 0) for h in escritas)
    conyuge = round(max(0, unidades - 1) * 1800 / (0.5 if asalariados <= 1 else 1))
    return (round(min(unidades, 1) * 1800), conyuge, 0) if conyuge <= 1800 else None


SIN_SUELDO = "personal no asalariado"


def _con_sueldo(cuenta):
    """Las unidades de personal asalariado de esa cuenta, en cualquier actividad (`asalariadas`)."""
    return round(sum(n for k, n in cuenta.items() if "asalariado" in k and k != SIN_SUELDO), 2)


def horas_del_año(md, media):
    """(titular, cónyuge, hijos menores): sus horas en la liquidación del año. Las de 1 de enero, en la proporción que dé las unidades de `media`: el formulario
    del 303 las rehace con ellas. None si no hay manera."""
    u, asalariados = media.get(SIN_SUELDO) or 0, _con_sueldo(media)
    enero, cuenta = md.get("enero") or {}, {k: md.get(k) for k in ("titular_discapacidad",)}
    posibles, antes = [], horas_no_asalariados(md, enero.get(SIN_SUELDO) or 0, _con_sueldo(enero))
    if antes:
        todas = antes[0] * (0.75 if cuenta["titular_discapacidad"] else 1) + antes[1] + antes[2]
        posibles = [antes] + ([tuple(math.ceil(round(h * u * 1800 / todas, 6)) for h in antes)] if todas else [])
    for horas in (*posibles, horas_no_asalariados({}, u, asalariados)):
        if horas and max(horas[:2]) <= 1800 and no_asalariados(cuenta | dict(zip(("horas_titular", "horas_conyuge", "horas_hijos"), horas)), asalariados) == u:
            return horas
    return None


def mesas(md, dias=None):
    """Unidades del módulo de mesas desde su capacidad (regla 8.ª: la mesa es de cuatro plazas; las demás, en proporción). None si no se
    ha escrito. Con `dias` (los que estuvieron puestas), cuentan por días sobre 365 y cortando en el segundo decimal, que es como las
    cuenta el formulario de Hacienda (6 mesas 200 días son 3,28, no 3,29; comprobado en su servicio de validación). En una actividad de
    temporada los datos-base de los pagos son los del año anterior (instrucción 3 del anexo II): las mesas, por los días que abrió
    ese año."""
    pares = md.get("mesas_capacidad") or []
    if not pares:
        return None
    plazas = sum(n * p for n, p in pares)
    if dias is None and indice_temporada(md.get("temporada")):
        dias = dias_de_antes(md)
    return round(plazas / 4, 2) if dias is None else plazas * round(dias) * 100 // (4 * 365) / 100


def mesas_del_año(año, md, media):
    """(unidades, días) de las mesas en la liquidación del IVA del año, como las cuenta el formulario del 303: las mesas que hay (por
    capacidad; si no se han escrito, las de 1 de enero, de cuatro plazas) por los días que estuvieron puestas sobre 365, cortando en el
    segundo decimal. Los días: los del año con actividad (los de temporada, si lo es) o, si se escribió la media de las mesas, los
    que más se acercan a ella, sin pasar del año ni de la temporada. None si no hay mesas o no se sabe cuántas hay (de temporada, sin
    «Mesas por capacidad»: las de la primera columna ya van por días)."""
    temporada = indice_temporada(md.get("temporada"))
    plazas = sum(n * p for n, p in md.get("mesas_capacidad") or [])
    if not plazas and not temporada:
        plazas = round(((md.get("enero") or {}).get("mesas") or 0) * 4)
    if not plazas or media.get("mesas") is None:
        return None
    desde, hasta = periodo(año, md)
    tope = round(md["temporada"]) if temporada else min((hasta - desde).days + 1, 365)
    escrita = (md.get("media") or {}).get("mesas")
    dias = tope if escrita is None else min(round(escrita * 4 * 365 / plazas), tope)
    return plazas * dias * 100 // (4 * 365) / 100, dias


def horno_del_año(año, md, media):
    """(unidades, dm², días) del horno en la liquidación del IVA del año, como lo cuenta el formulario del 303: su superficie por los días que estuvo, sobre 365 y
    al segundo decimal. Sin escribir su media, el de 1 de enero (o el del alta) por los días con actividad; si se escribió, esa superficie el año entero, que da
    lo mismo que las que hubo por sus días. De temporada, los días que abre: los formularios no admiten más."""
    k = "superficie horno"
    escrita, enero = (md.get("media") or {}).get(k), (md.get("enero") or {}).get(k) or 0
    if indice_temporada(md.get("temporada")):  # lo de la primera columna ya va por los días del año anterior: la superficie que hay es más
        dias = round(md["temporada"])
        superficie = enero * 365 / dias_de_antes(md) if escrita is None else escrita * 365 / dias
    elif escrita is None:
        desde, hasta = periodo(año, md)
        superficie, dias = enero, min((hasta - desde).days + 1, 365)
    else:
        superficie, dias = escrita, 365
    dm2 = round(superficie * 100)
    return centimos(dm2 * dias / 36500), dm2, dias


def asalariadas(a, cuenta):
    """Unidades de personal asalariado, sumando los dos módulos en las actividades que lo parten (fabricación y resto)."""
    return round(sum(cuenta.get(_llano(m["definicion"]), 0) for m in _asalariados(a)), 2)


def reduccion(año, q, a):
    """La reducción general del rendimiento de módulos en el pago del trimestre `q`: la de la Orden; en el 4.º de 2026, 5 puntos más
    (disp. adic. 67.ª de la Ley del IRPF, del RDL 43/2026, que pide tenerlo en cuenta en el pago del cuarto trimestre)."""
    from .trimestre import RDL_43_2026

    return a["reduccion"] + (5 if RDL_43_2026 and (año, q) == (2026, 4) else 0)


def porcentaje_131(a, cuenta):
    """El porcentaje del pago fraccionado (art. 110.1.b del Reglamento del IRPF): 2 % sin personal asalariado, 3 % hasta una unidad y 4 % desde 1,01. Van por
    unidades, por sus horas: dos personas a media jornada son una (instrucciones del 131, casilla 02)."""
    u = asalariadas(a, cuenta)
    return 2 if not u else 3 if u <= 1 else 4


def media_del_año(año, md):
    """(unidades medias del año de cada signo, signos que no se escribieron). Con ellas se liquida el IVA en el último trimestre y se
    calcula la renta. El signo que no se escribe en «Media del año» vale lo de 1 de enero (o del día del alta) por la parte del año
    con actividad: quien solo escribe el que cambió no deja los demás a cero, y sin ninguno escrito es la media de un año a medias.
    De temporada, la primera columna es ya la media del año anterior (por sus días y sus horas): vale esa, por lo que cambien los días
    de temporada de un año a otro. Las personas, por sus horas: quien abre en mayo no trabaja 1.800 ese año, y entonces las del cónyuge cuentan enteras
    (`no_asalariados`; también si de media hay más de un asalariado). Lo segundo solo se da si se escribió alguno."""
    desde, hasta = periodo(año, md)
    del_año = (date(año, 12, 31) - date(año, 1, 1)).days + 1
    if indice_temporada(md.get("temporada")):  # la primera columna ya es la media del año anterior: lo que cambien los días de temporada
        dias = md["temporada"] / dias_de_antes(md)
    else:
        dias = ((hasta - desde).days + 1) / del_año
    escrita, enero = md.get("media") or {}, md.get("enero") or {}
    media = {k: cortado(round(v * dias * 1800) / 1800) if "asalariado" in k or "empleado" in k else round(v * dias, 2) for k, v in enero.items()} | escrita
    if SIN_SUELDO in enero and SIN_SUELDO not in escrita:
        antes, ahora = _con_sueldo(enero), _con_sueldo(media)
        horas = horas_no_asalariados(md, enero[SIN_SUELDO], antes)
        if horas and (dias != 1 or (antes <= 1) != (ahora <= 1)):
            suyas = {k: round(h * dias) for k, h in zip(("horas_titular", "horas_conyuge", "horas_hijos"), horas)}
            media[SIN_SUELDO] = no_asalariados(suyas | {"titular_discapacidad": md.get("titular_discapacidad")}, ahora)
    return media, sorted(k for k in enero if k not in escrita) if escrita else []


def iva_devengada(a, cuenta):
    return round(sum(n for _, n in por_signo(a.get("iva", []), cuenta)), 2)


TITULOS_131 = (("parte", "Días con actividad en el trimestre (%)"), ("dias", "Días de temporada en el trimestre"), ("previo", "Rendimiento neto previo (signos a 1 de enero)"), ("empleo", "…menos incentivos al empleo"),
               ("amortizacion", "…menos amortización"), ("indices", "…por los índices correctores"), ("reduccion", "…menos la reducción general"),
               ("01", "Rendimiento neto para el pago fraccionado"), ("02", "Pago fraccionado del trimestre"),
               ("03", "Ventas o ingresos del trimestre (sin ningún dato-base)"), ("04", "Pago fraccionado: el 2 % de las ventas"),
               ("08", "Retenciones que han hecho los clientes"),
               ("09", "Rebaja por beneficio bajo el año anterior"), ("10", "Diferencia"), ("11", "Resultados negativos de trimestres anteriores"),
               ("12", "Rebaja por el préstamo de la vivienda habitual (comprada antes de 2013)"), ("13", "Resultado"))
TITULOS_303S = (("parte", "Días con actividad en el trimestre (%)"), ("dias", "Días de temporada en el trimestre"),
                ("Z", "Índice corrector de temporada"), ("47", "Ingreso a cuenta (régimen simplificado)"), ("C", "Cuota devengada por operaciones corrientes del año"),
                ("G", "…menos el IVA pagado en el año y el 1 % de difícil justificación"), ("L", "Cuota mínima"),
                ("48", "Cuota anual del régimen simplificado"), ("49", "Ingresos a cuenta del año"), ("50", "Resultado del régimen simplificado"),
                ("51", "IVA de compras de bienes en otros países de la UE"), ("52", "IVA de los bienes del negocio que has vendido"),
                ("53", "IVA que declaras tú: servicios de otros países e inversión del sujeto pasivo"), ("54", "Total cuota resultante"),
                ("55", "IVA de los bienes de inversión"), ("56", "Regularización del IVA de los bienes de inversión"), ("58", "Resultado"), ("110", "A compensar de trimestres anteriores"),
                ("78", "Lo que se compensa ahora"), ("87", "Queda para después"), ("71", "Resultado"))


def _por_vivienda(año, q, md, sin_datos, neto, ingresos):
    """Lo que se rebaja un trimestre (casilla 12) a quien paga el préstamo de su vivienda habitual, comprada antes de 2013 (art. 110.3.d.2.º
    del Reglamento del IRPF): el 0,5 % del rendimiento neto de los datos-base o, sin ninguno, el 2 % de lo vendido en el trimestre. Solo si
    ese rendimiento (o lo que se venderá en el año, por lo del primer trimestre con actividad) no llega a 33.007,20 €."""
    from .trimestre import VIVIENDA

    if not sin_datos:
        return max(0, neto) * 0.5 / 100 if neto < VIVIENDA else 0
    ventas, dias, del_año = primeras_ventas(año, md, ingresos)
    if not dias or ventas / dias * del_año >= VIVIENDA:
        return 0
    return sum(x["base"] for x in ingresos if x["t"] == q and not x.get("vendido")) * 2 / 100


def primeras_ventas(año, md, ingresos):
    """(ventas del primer trimestre con actividad, sus días con actividad, días con actividad previstos en el año): lo que pregunta el
    formulario del 131 a quien no tiene ningún dato-base y se rebaja lo de la vivienda."""
    desde, hasta = periodo(año, md)
    q = (desde.month + 2) // 3
    dias = round(parte(año, q, md) * (date(año + q // 4, 3 * q % 12 + 1, 1) - date(año, 3 * q - 2, 1)).days)
    return round(sum(x["base"] for x in ingresos if x["t"] == q and not x.get("vendido")), 2), dias, (hasta - desde).days + 1


def calcular(año, t, a, md, ingresos, gastos, bienes, beneficio_anterior=None, pendiente=0, simplificado=True, devolver=False, vivienda=False,
             regularizacion=None, presentados=None):
    """[(303 del régimen simplificado, 131)] de los trimestres hasta `t`. `md`: datos de módulos (unidades a 1 de enero en `enero` y la
    media del año en `media`). Sin `simplificado` (recargo de equivalencia), el 303 sale a cero. `devolver`: en el 4.º trimestre se pide
    la devolución de todo el saldo (como en `trimestre.modelo_303`). `vivienda`: paga el préstamo de su casa (`_por_vivienda`).
    `regularizacion`: la de los bienes de inversión que se venden sin IVA («43», como en el régimen general), en la 56 del 4.º trimestre.
    `presentados`: {q: (303, 131)} de los trimestres que presentó otro programa, si se sabe qué: lo que pasa a los siguientes (lo pagado a cuenta, lo que
    queda a compensar) es lo que de verdad se presentó. Lo de los presentados aquí se corrige antes de seguir (`rectificar`)."""
    from .trimestre import MINORACION, TOPE_VIVIENDA, Modelo

    desde, hasta = periodo(año, md)
    enero = md.get("enero") or {}
    suyas = comisiones(a)  # van por trimestres, aparte de los demás signos
    k_comisiones, cobrado = _llano(suyas["definicion"]) if suyas else "", cobradas(a, md)
    enero = {k: n for k, n in enero.items() if k != k_comisiones}
    temporada, de_antes_z = indice_temporada(md.get("temporada")), 1  # el índice de la liquidación del año y el de los pagos
    if temporada:  # de temporada: el rendimiento de cada día sale de los que abrió el año anterior, y el índice de sus pagos también
        dias_antes, de_antes_z = dias_de_antes(md), indice_temporada(dias_de_antes(md)) or 1
    # el promedio del año: lo escrito; lo que falte, lo de 1 de enero (o del alta) por los días que hubo
    media = media_del_año(año, md)[0]
    # las mesas del año, como las cuenta el formulario del 303 (por días, cortando): si no, rechaza el fichero
    dias_mesas = None
    if any(_llano(m["definicion"]) == "mesas" for m in a.get("iva", [])) and (por_dias := mesas_del_año(año, md, media)):
        media, dias_mesas = media | {"mesas": por_dias[0]}, por_dias[1]
    horno = horno_del_año(año, md, media) if any(_llano(m["definicion"]) == "superficie horno" for m in a.get("iva", [])) else None
    if horno:
        media = media | {"superficie horno": horno[0]}
    if any(cobrado):
        media = media | {k_comisiones: round(sum(cobrado), 2)}
    # La liquidación del IVA del año va en la última declaración del ejercicio, que es la del 4.º trimestre también cuando se cesa antes
    # (instrucciones 5 y 8 del IVA: el trimestre del cese ingresa a cuenta por sus días; el formulario del 303 solo admite la cuota anual
    # y sus casillas 48 a 50 en el periodo 4T, y rechaza el fichero que las lleva en otro).
    ultimo = 4
    # la amortización escrita a mano manda (la de la Orden admite libertad de amortizar lo pequeño y otros coeficientes)
    amortizado = md["amortizacion"] if md.get("amortizacion") is not None else amortizacion(bienes, año, hasta=desde)
    rendimiento = irpf(a, enero, md, amortizado, año, fraccionado=True)
    horas_enero = horas_no_asalariados(md, enero.get(SIN_SUELDO) or 0, _con_sueldo(enero))
    sin_datos = bool(md.get("sin_datos_base"))  # no se puede determinar ningún dato-base (ni a 1 de enero ni el día del alta)
    pct = 2 if sin_datos else porcentaje_131(a, enero)
    rebaja = 0 if beneficio_anterior is None else next((q for hasta, q in MINORACION if beneficio_anterior <= hasta), 0)
    devengada_enero, a_cuenta, negativos, de_vivienda, sale = iva_devengada(a, enero), {}, 0, 0, []
    for q in range(1, t + 1):
        otro_303, otro_131 = (presentados or {}).get(q) or ({}, {})
        f = parte(año, q, md)
        if temporada:  # instrucción 6: por los días del trimestre, a razón de lo del año entre los días del año anterior
            d = md.get(f"dias{q}") or 0
            f = d / dias_antes
        p = Modelo()
        for k in ("previo", "empleo", "amortizacion", "reduccion"):
            p[k] = rendimiento[k]
        p["indices"] = round(rendimiento["modulos"] - rendimiento["minorado"], 2)
        if (extra := reduccion(año, q, a)) != a["reduccion"]:  # el RDL 43/2026 sube la de 2026 al 10 %, en el pago del 4.º trimestre
            p["reduccion"] = centimos(rendimiento["modulos"] * extra / 100)
        p["01"] = round(rendimiento["modulos"] - p["reduccion"], 2)
        neto = p["01"]
        p["02"] = p["07"] = centimos(max(0, p["01"]) * pct / 100 * f)
        if temporada:  # en la casilla 01, el rendimiento del trimestre
            p["01"], p["dias"] = centimos(neto * f), d
            p["02"] = p["07"] = centimos(max(0, p["01"]) * pct / 100)
        elif f < 1:
            p["parte"] = round(f * 100, 2)
        if sin_datos:  # instrucción 4 (y 5, si se empieza a mitad de año) de la Orden: el 2 % de las ventas o ingresos del trimestre
            for k in ("previo", "empleo", "amortizacion", "indices", "reduccion", "parte", "dias"):
                p.pop(k, None)
            p["01"] = p["02"] = 0
            for x in ingresos:
                if x["t"] == q and x.get("base") and not x.get("vendido"):
                    p.sumar("03", x, x["base"])
            p["03"] = p.get("03", 0)
            p["04"] = p["07"] = round(max(0, p["03"]) * 2 / 100, 2)
        for x in ingresos:
            if x["t"] == q and x.get("retencion"):
                p.sumar("08", x, x["retencion"])
        # sin actividad en todo el trimestre (antes del alta o después del cese) no hay pago fraccionado: tampoco la rebaja del
        # art. 110.3.c del Reglamento, que si no dejaría un negativo que se restaría después
        # (de temporada, el trimestre que no abre: el formulario del 131 no admite la rebaja sin actividad declarada)
        activo = bool(d) if temporada else bool(parte(año, q, md))
        p["08"], p["09"] = p.get("08", 0), rebaja if activo else 0
        p["10"] = round(p["07"] - p["08"] - p["09"], 2)
        p["11"] = min(negativos, max(0, p["10"]))
        suyo = otro_131 or p
        negativos = round(max(0, negativos - suyo.get("11", 0)) + max(0, -suyo.get("10", 0)), 2)
        de_antes = de_vivienda
        if vivienda and activo:
            p["12"] = round(max(0, min(_por_vivienda(año, q, md, sin_datos, neto, ingresos), TOPE_VIVIENDA - de_antes, p["10"] - p["11"])), 2)
        de_vivienda = round(de_vivienda + (otro_131 or p).get("12", 0), 2)
        p["13"] = p["15"] = p["19"] = round(p["10"] - p["11"] - p.get("12", 0), 2)  # «19»: el resultado, con el nombre que tiene en el 130
        p["dificil"] = 0
        p.pct = pct
        # para el fichero del 131 (página de la actividad): índices aplicados, unidades a 1 de enero y días con actividad en el trimestre
        inicio_q, fin_q = date(año, 3 * q - 2, 1), date(año + q // 4, 3 * q % 12 + 1, 1)
        p.detalle = {"indices": rendimiento["indices"], "unidades": enero, "horas": horas_enero, "sin_datos": sin_datos, "vivienda_antes": de_antes,
                     "primeras_ventas": primeras_ventas(año, md, ingresos) if sin_datos and p.get("12") else None,
                     "dias": round(d) if temporada else round(parte(año, q, md) * (fin_q - inicio_q).days)}

        v = Modelo()
        if simplificado:  # la venta de un bien del negocio no está en los módulos: su IVA va aparte (art. 123.Uno.B.3.º de la Ley del IVA)
            for x in ingresos:
                if x["t"] == q and x.get("vendido") and x["cuota"]:
                    v.sumar("52", x, x["cuota"])
            if q == ultimo and (regularizacion or {}).get("43"):
                v.sumar("56", regularizacion["apunte"], regularizacion["43"])
        if simplificado and (f or q == ultimo or temporada):  # de temporada, también el trimestre que no abre (con cero)
            if q < ultimo:
                # las comisiones, por lo cobrado en el trimestre y enteras (instrucción 7), también de temporada: así lo calcula el formulario
                v["47"] = centimos(centimos(devengada_enero * de_antes_z) * a["ingreso_a_cuenta"] / 100 * f)  # en este orden: un céntimo de menos y no lo admite
                if cobrado[q - 1]:
                    v["47"] = round(v["47"] + centimos(cobrado[q - 1] * suyas["importe"]), 2)
                if temporada:
                    v["dias"], v["Z"] = d, de_antes_z
                elif f < 1:
                    v["parte"] = round(f * 100, 2)
                a_cuenta[q] = v["47"]
            else:
                v["C"] = iva_devengada(a, media)
                # también el que declara quien compra en lo corriente (de otros países de la UE o con inversión del sujeto pasivo: se suma en
                # la 51 o la 53 y es cuota «soportada o satisfecha por operaciones corrientes», art. 123.Uno.A de la Ley del IVA): si no, se
                # pagaba y no se restaba
                for x in gastos:
                    if x["deducible"] and (x.get("agraria") or not x.get("inversion")):
                        v.sumar("G", x, x["deducible"])
                v["G"] = centimos(v.get("G", 0) + v["C"] / 100)
                # instrucción 2.3: lo que sale y la cuota mínima, por el índice de temporada (en el formulario, L = C × J × H)
                v["L"] = centimos(v["C"] * a["minima"] / 100 * (temporada or 1))
                if temporada:
                    v["Z"] = temporada
                v["48"] = max(centimos((v["C"] - v["G"]) * (temporada or 1)), v["L"])
                v["49"] = round(sum(a_cuenta.values()), 2)
                v["50"] = round(v["48"] - v["49"], 2)
            for x in gastos:
                if x["t"] == q and x.get("clave"):
                    v.sumar(_declarada(x), x, x["cuota"])
                if x["t"] == q and x.get("inversion") and x["deducible"] and not x.get("agraria"):
                    v.sumar("55", x, x["deducible"])
            # para el fichero del 303 (página 02): unidades (a 1 de enero en los ingresos a cuenta; la media del año en el último),
            # cuota devengada, porcentaje de ingreso a cuenta, índice de temporada y días del trimestre
            unidades = media if q == ultimo else enero | ({k_comisiones: cobrado[q - 1]} if cobrado[q - 1] else {})
            v.detalle = {"unidades": unidades, "enero": enero, "C": iva_devengada(a, unidades), "ultimo": q == ultimo,
                         "Z": 0 if not temporada else temporada if q == ultimo else de_antes_z, "dias": p.detalle["dias"], "dias_mesas": dias_mesas,
                         "horno": horno[1:] if horno else None, "horas": horas_del_año(md, media) if q == ultimo else horas_enero,
                         "agrarias": round(sum(x["deducible"] for x in gastos if x.get("agraria")), 2)}
            v["54"] = round(v.get("47", 0) + v.get("50", 0) + v.get("51", 0) + v.get("52", 0) + v.get("53", 0), 2)
            v["58"] = round(v["54"] - v.get("55", 0) - v.get("56", 0), 2)
        elif simplificado:  # un trimestre sin actividad (antes del alta o después del cese): solo el IVA que declara quien compra
            for x in gastos:
                if x["t"] == q and x.get("clave"):
                    v.sumar(_declarada(x), x, x["cuota"])
            v["54"] = v["58"] = round(v.get("51", 0) + v.get("52", 0) + v.get("53", 0), 2)
        else:
            v["58"] = 0
        v["46"] = v["27"] = v["45"] = 0  # las del régimen general, que aquí no hay
        v["110"] = round(pendiente, 2)
        v["78"] = v["110"] if devolver and q == 4 and simplificado else min(v["110"], max(0, v["58"]))
        v["87"] = round(v["110"] - v["78"], 2)
        v["71"] = round(v["58"] - v["78"], 2)
        if devolver and q == 4 and simplificado and v["71"] < 0:
            v["73"] = round(-v["71"], 2)  # «a devolver», como en `trimestre.modelo_303`
        pendiente = round(v["87"] + max(0, -v["58"]), 2)
        if otro_303:
            pendiente = round(otro_303.get("87", 0) + max(0, -otro_303.get("71", 0)), 2)
            if "47" in otro_303:
                a_cuenta[q] = otro_303["47"]
        sale.append((v, p))
    return sale


def _declarada(x):
    """La casilla del 303 simplificado con el IVA que declara quien compra: la 51, los bienes de otros países de la UE; la 53, lo que tiene
    inversión del sujeto pasivo, y ahí van también los servicios de la UE (instrucciones del 303)."""
    from .anual import son_bienes

    return "51" if x["clave"] == "09" and son_bienes(x) else "53"


def avisos(año, a, md, t=4):
    """Lo que falta o no se calcula, en el trimestre `t`."""
    from .comprobar import fecha_escrita
    from .importes import seguidos

    sale = []
    if md.get("sin_datos_base"):
        sale.append(("ojo", "Módulos sin ningún dato-base: el 131 es el 2 % de las ventas o ingresos de cada trimestre (casillas 03 y 04), "
                     "sin IVA; escríbelas en «Ingresos». Cuando se puedan saber las unidades, quita la marca."))
        if md.get("enero"):
            sale.append(("antes", "Módulos: está marcado que no hay ningún dato-base, pero hay unidades escritas a 1 de enero: si se conocen, "
                         "quita la marca; mientras esté, el 131 sale del 2 % de las ventas."))
        if a.get("iva"):
            sale.append(("antes", "Módulos sin ningún dato-base: el ingreso a cuenta del IVA simplificado (casilla 47) sale de las unidades y la "
                         "Orden no dice cómo hacerlo sin ellas; aquí sale a cero. Míralo antes de presentar el 303."))
    elif not md.get("enero"):
        sale.append(("antes", "Módulos: faltan las unidades de cada signo a 1 de enero (personas, potencia, mesas…): sin ellas no hay 131 ni 303. "
                     "Si no se puede saber ninguna, marca «No se puede determinar ningún dato-base»."))
    if not md.get("media"):
        sale.append(("ojo", "Módulos: para el último trimestre y la renta hacen falta las unidades medias del año; mientras falten se usan las de 1 de "
                     "enero" + (", por los días que hubo actividad." if md.get("alta") or md.get("baja") else ".")))
    elif faltan := [k for k in media_del_año(año, md)[1] if k in signos(a)]:  # las comisiones de antes, escritas para el año, tienen su aviso
        sale.append(("ojo", f"Módulos: en «Media del año» no se ha escrito {_lista_y(faltan)}: se toma lo de 1 de enero"
                     + (", por los días que hubo actividad" if md.get("alta") or md.get("baja") or md.get("temporada") else "")
                     + ". Si de media fue otra cosa (o nada), escríbelo: un cero también se escribe."))
    if md.get("empleo") is None and md.get("asalariados_antes") is None and (
            asalariadas(a, md.get("enero") or {}) or asalariadas(a, md.get("media") or {})):
        sale.append(("ojo", "Módulos: falta cuántas unidades de personal asalariado hubo el año anterior. Sin ese dato la renta no aplica el 0,40 "
                     "de la rebaja por empleo a lo que sube la plantilla (en los pagos del 131 no se aplica nunca: solo la tabla por tramos); si "
                     "el año anterior no había nadie, escribe 0."))
    if (x := especial(a, md)) and x[1] is None:
        sale.append(("antes", f"Módulos: falta la población del municipio, que decide el índice corrector especial ({x[0].lower()})."))
    if len(_asalariados(a)) > 1 and md.get("empleo") is None and asalariadas(a, md.get("enero") or {}):
        sale.append(("ojo", "Módulos: esta actividad reparte el personal asalariado entre fabricación y resto, y la Orden no dice cómo se calcula entonces la "
                     "rebaja por empleo. Aquí sale como en el formulario del 131: por lo que da de media una persona. En la renta, compruébala en Renta Web."))
    if (md.get("asalariados_antes") is not None and asalariadas(a, md.get("enero") or {}) > md["asalariados_antes"] and md.get("empleo") is None
            and (md.get("personas") is None or md.get("personas_antes") is None)):
        sale.append(("ojo", "Módulos: sube el personal asalariado; el 0,40 de la rebaja por empleo solo vale si también sube el número de personas. "
                     "Escribe cuántas personas asalariadas hubo este año y el anterior."))
    if (i := indice_inicio(año, md)) and not md.get("sin_datos_base"):
        sale.append(("ojo", f"Módulos: se aplica el índice corrector por inicio de nuevas actividades ({_coma(i)}). "
                     "Solo vale si la actividad no se ejercía antes con otro titular (en un traspaso no toca) y se hace en un local "
                     "dedicado solo a ella; si no es así, quita el año de inicio."))
    if indice_temporada(md.get("temporada")):
        if not md.get("dias_antes"):
            sale.append(("ojo", "Módulos de temporada: falta cuántos días abrió el año anterior; mientras, se toman los de este año."))
        elif not indice_temporada(md["dias_antes"]):
            sale.append(("antes", f"Módulos de temporada: el año anterior abrió {_coma(md['dias_antes'])[:-3]} días, y de temporada es quien abre 180 como mucho: los "
                         "formularios del 131 y el 303 no admiten más. Si se ha escrito mal, corrígelo; si es la primera temporada, mira cómo "
                         "se pagan los trimestres de este año."))
        if md.get("baja") and (mal := [q for q in (1, 2, 3, 4) if md.get(f"dias{q}") and date(año, 3 * q - 2, 1) > md["baja"]]):
            sale.append(("antes", f"Módulos de temporada: la actividad acabó el {fecha_escrita(md['baja'])} y hay días escritos en el {seguidos([f'{q}T' for q in mal])}, que es de después: corrige una de "
                         "las dos cosas."))
        if not any(md.get(f"dias{q}") for q in (1, 2, 3, 4)):
            sale.append(("antes", "Módulos de temporada: falta cuántos días abre en cada trimestre; sin ellos no se paga nada a cuenta."))
        sale.append(("ojo", "Módulos de temporada: en los pagos, las unidades son las del año anterior, que ya van por sus días y sus horas "
                     "(6 mesas abiertas 110 días son 1,80; una persona 600 horas, 0,33). Escríbelas así en la columna de 1 de enero; las "
                     "mesas, además, en «Mesas por capacidad»."))
    enero = md.get("enero") or {}
    if (u := no_asalariados(md, asalariadas(a, enero))) is not None and abs(u - (enero.get("personal no asalariado") or 0)) > 0.005:
        sale.append(("antes", f"Módulos: con las horas escritas, el personal no asalariado son {_coma(u)} personas (titular por su tiempo; cónyuge e "
                     f"hijos, al 50 % si el titular trabaja la jornada entera), y a 1 de enero pone {_coma(enero.get('personal no asalariado') or 0)}. "
                     "Corrige uno de los dos: el 131 lleva las horas."))
    if horas_no_asalariados(md, u := enero.get("personal no asalariado") or 0, asalariadas(a, enero)) is None:
        sale.append(("antes", f"Módulos: hay {_coma(u)} personas no asalariadas a 1 de enero, más de las que suman el titular y su cónyuge a jornada completa "
                     f"({'2' if asalariadas(a, enero) > 1 else '1,5'}: el cónyuge y los hijos "
                     "menores cuentan la mitad si no hay más de una persona asalariada). Escribe las horas de cada uno en «Módulos»: sin ellas no se puede "
                     "hacer el fichero para la sede."))
    if (u := mesas(md)) is not None and abs(u - (enero.get("mesas") or 0)) > 0.005:
        por_dias = (f" (por los {_coma(md.get('dias_antes') or md['temporada'])[:-3]} días que abrió el año anterior, sobre 365)"
                    if indice_temporada(md.get("temporada")) else "")
        sale.append(("antes", f"Módulos: las mesas por capacidad suman {_coma(u)} mesas de cuatro{por_dias}, y a 1 de enero pone "
                     f"{_coma(enero.get('mesas') or 0)}. Corrige uno de los dos."))
    escrita = (md.get("media") or {}).get("mesas")
    if escrita is not None and any(_llano(m["definicion"]) == "mesas" for m in a.get("iva", [])) and (
            x := mesas_del_año(año, md, md["media"])) and abs(x[0] - escrita) > 0.005:
        sale.append(("ojo", f"Módulos: las mesas de media ({_coma(escrita)}) van en el 303 del 4.º trimestre como {_coma(x[0])}: Hacienda las cuenta "
                     f"por días ({x[1]} de 365) y corta en el segundo decimal; con otra cifra no admite el fichero."))
    if md.get("baja"):
        sale.append(("ojo", f"Módulos: cese el {md['baja'].strftime('%d/%m/%Y')}. Ese trimestre paga el 131 y el ingreso a cuenta del IVA por sus "
                     "días, y después no hay más pagos; la liquidación del IVA del año va en el 303 del 4.º trimestre, que se presenta en enero "
                     "aunque ya no haya actividad. Recuerda la baja censal (modelo 036 o 037)."))
    if md.get("un_local") and pocos_vehiculos(md) and not asalariadas(a, md.get("enero") or {}) and not md.get("poblacion"):
        sale.append(("antes", "Módulos: falta la población del municipio, que decide el índice de empresa de pequeña dimensión."))
    if md.get("vehiculo") and (md.get("vehiculos") or 0) > 1:
        sale.append(("antes", f"Módulos: está marcado «Como mucho un vehículo, de hasta 1.000 kg de carga» y hay escritos {_coma(md['vehiculos'])[:-3]} "
                     "vehículos: con más de uno no se aplica el índice de empresa de pequeña dimensión. Corrige uno de los dos."))
    escritas = [md.get(f"comisiones{q}") is not None for q in (1, 2, 3, 4)]
    if any(cobradas(a, md)) and not any(escritas):
        sale.append(("revisa", f"Módulos: las comisiones ({eur(sum(cobradas(a, md)))}) están escritas para todo el año y se reparten por igual. Cada trimestre lleva "
                     "enteras las suyas: escribe en «Módulos» las que se cobraron en cada uno."))
    elif comisiones(a) and any(escritas) and not escritas[t - 1]:
        sale.append(("antes", f"Módulos: no hay comisiones escritas en el {t}.º trimestre, y sí en otro. Su IVA va entero en el trimestre en que se cobran: escríbelas "
                     "en «Módulos» (si no hubo, un cero)."))
    sale.append(("ojo", f"Módulos ({a['epigrafe']}, {a['actividad']}): según la {a['norma']}. Revísalo las primeras veces."))
    return sale
