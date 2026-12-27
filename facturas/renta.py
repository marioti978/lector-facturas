"""Renta (modelo 100) de un autónomo: el apartado de su actividad económica, con las casillas del modelo, y una estimación de la cuota.

- Actividad en estimación directa simplificada (apartado D1): ingresos y gastos del año por tipo de gasto (los mismos apuntes que los
  cuatro 130), provisiones y gastos de difícil justificación, rendimiento neto y reducciones del art. 32 de la Ley del IRPF (2.1.º:
  autónomo dependiente o con un solo cliente; 2.3.º: rentas de menos de 12.000 €; 3: inicio de actividad).
- En módulos (D2): el rendimiento del año con las unidades medias (las de 1 de enero son solo para los pagos) y su reducción general.
- Retenciones de los clientes (0599) y pagos fraccionados del 130 o del 131 (0604): lo presentado si está marcado, si no lo calculado.
- Estimación de la cuota: escalas estatal y de la comunidad autónoma, mínimo personal y familiar (los de la comunidad, si tiene los
  suyos) con el método del art. 63 (la escala a la base y al mínimo), y lo que se escriba de otras rentas, reducciones de la base y
  deducciones, ya calculadas. Tributación individual; País Vasco y Navarra no (son forales).

Las reglas de cada año en `datos/renta/<año>.json`, con sus fuentes; las casillas son las del último modelo aprobado (el de 2025, Orden
HAC/277/2026), que el de 2026 puede cambiar. Nada se presenta: es un borrador para pasar a Renta WEB."""

import json
from pathlib import Path

from . import bienes
from .aduana import coste_de
from .importes import cantidad, seguidos
from .importes import eur as _eur

DATOS = Path(__file__).parent / "datos" / "renta"
# Tipo de gasto (libros registro) → casilla del apartado D1 (Traslado_Libros_a_Casillas_IRPF.xlsx, de los libros registro de la sede)
CASILLA_GASTO = {
    "G01": "0181",
    "G03": "0183",
    "G04": "0184",
    "G05": "0185",
    "G45": "0186",
    "G46": "0195",
    "G47": "0196",
    "G48": "0197",
    "G07": "0187",
    "G08": "0188",
    "G10": "0190",
    "G11": "0191",
    "G12": "0192",
    "G13": "0193",
    "G14": "0194",
    "G15": "0194",
    "G16": "0194",
    "G17": "0194",
    "G18": "0198",
    "G19": "0199",
    "G20": "0200",
    "G22": "0202",
    "G44": "0202",
    "G23": "0203",
    "G24": "0203",
    "G26": "0206",
    "G28": "0208",
    "G29": "0208",
    "G30": "0208",
    "G31": "0208",
    "G32": "0208",
    "G27": "0208",
    "G34": "0214",
    "G37": "0217",
}
TITULOS_D1 = (
    ("0171", "Ingresos de explotación"),
    ("0173", "Subvenciones corrientes"),
    ("0174", "Subvenciones de capital (la parte de este año)"),
    ("0176", "IVA cobrado (recargo de equivalencia) o compensación (agricultura, ganadería y pesca)"),
    ("0177", "Variación de existencias (suben las finales)"),
    ("0178", "Otros ingresos"),
    ("0180", "Total ingresos computables"),
    ("0181", "Compras de existencias"),
    ("0182", "Variación de existencias (bajan las finales)"),
    ("0183", "Otros consumos de explotación"),
    ("0184", "Sueldos y salarios"),
    ("0185", "Seguridad Social a cargo de la empresa"),
    ("0186", "Seguridad Social del titular"),
    ("0195", "Mutualidad del titular (en vez de la Seguridad Social)"),
    ("0196", "Regularización de autónomos, pagada"),
    ("0197", "Regularización de autónomos, devuelta (resta)"),
    ("0187", "Indemnizaciones"),
    ("0188", "Dietas y viajes de empleados"),
    ("0190", "Otros gastos de personal"),
    ("0191", "Manutención del titular"),
    ("0192", "Arrendamientos y cánones"),
    ("0193", "Reparaciones y conservación"),
    ("0194", "Suministros (luz, agua, gas, teléfono e internet)"),
    ("0198", "Otros suministros"),
    ("0199", "Servicios de profesionales independientes"),
    ("0200", "Primas de seguros"),
    ("0202", "Otros servicios exteriores"),
    ("0203", "Gastos financieros"),
    ("0205", "IVA soportado que no se deduce"),
    ("0206", "Otros tributos deducibles"),
    ("0208", "Amortización del inmovilizado material"),
    ("0214", "Clientes que no han pagado"),
    ("0217", "Otros conceptos deducibles"),
    ("0218", "Suma de gastos"),
    ("0219", "Provisiones deducibles (estimación directa normal)"),
    ("0220", "Total gastos deducibles (estimación directa normal)"),
    ("0221", "Diferencia"),
    ("0222", "Provisiones y gastos de difícil justificación"),
    ("0223", "Total gastos deducibles"),
    ("0224", "Rendimiento neto"),
    ("0226", "Rendimiento neto reducido"),
    ("0231", "Suma de rendimientos netos reducidos"),
    ("0232", "Reducción del art. 32.2.1.º (dependiente o un solo cliente)"),
    ("0233", "Reducción del art. 32.2.3.º (rentas de menos de 12.000 €)"),
    ("0234", "Reducción por inicio de actividad (art. 32.3)"),
    ("0235", "Rendimiento neto reducido total en estimación directa"),
)
TITULOS_D2 = (
    ("1465", "Rendimiento neto previo"),
    ("1466", "Minoración por incentivos al empleo"),
    ("1468", "Rendimiento neto minorado"),
    ("1474", "Rendimiento neto de módulos"),
    ("1475", "Reducción de carácter general"),
    ("1479", "Rendimiento neto de la actividad"),
    ("1482", "Suma de rendimientos netos reducidos"),
    ("1483", "Reducción del art. 32.2.3.º (rentas de menos de 12.000 €)"),
    ("1484", "Rendimiento neto reducido total en estimación objetiva"),
)
TITULOS_CUOTA = (("0435", "Base imponible general"), ("0460", "Base imponible del ahorro"),
                 ("conjunta", "Reducción por tributación conjunta (art. 84.2)"), ("planes", "Reducción por planes de pensiones (arts. 51 y 52)"),
                 ("reducciones_base", "Otras reducciones de la base (escritas)"), ("0500", "Base liquidable general"),
                 ("0510", "Base liquidable del ahorro"), ("0519", "Mínimo personal y familiar estatal"),
                 ("0520", "Mínimo personal y familiar autonómico"), ("0545", "Cuota íntegra estatal"), ("0546", "Cuota íntegra autonómica"),
                 ("donativos", "Deducción por donativos (Ley 49/2002, art. 19)"), ("autonomicas", "Deducciones autonómicas calculadas"),
                 ("deducciones", "Otras deducciones (escritas)"),
                 ("0570", "Cuota líquida estatal"), ("0571", "Cuota líquida autonómica"), ("0595", "Cuota resultante"),
                 ("0599", "Retenciones de actividades económicas"), ("otras_retenciones", "Otras retenciones (escritas)"),
                 ("0604", "Pagos fraccionados (130 o 131)"), ("0610", "Cuota diferencial"),
                 ("maternidad", "Deducción por maternidad (art. 81)"), ("familia", "Deducciones por familia numerosa o discapacidad a cargo (art. 81 bis)"),
                 ("0670", "Resultado (positivo: a pagar; negativo: a devolver)"))
# Lo que se escribe en «Renta» (datos personales y lo que no lleva el programa), como texto
CAMPOS = ("comunidad", "nacimiento", "discapacidad", "asistencia", "hijos", "hijos_compartidos", "hijos_discapacidad", "ascendientes_65",
          "ascendientes_75", "ascendientes_discapacidad", "dependiente", "inicio", "trabajo", "otros_general", "otros_ahorro", "planes",
          "planes_autonomo", "reducciones_base", "donativos", "donativos_recurrentes", "madre", "guarderia", "guarderia_meses", "familia_numerosa",
          "fn_de_mas", "conyuge_discapacidad_cargo", "anticipada", "deducciones", "otras_retenciones", "conjunta", "conyuge_nacimiento",
          "conyuge_discapacidad", "conyuge_general", "conyuge_ahorro", "conyuge_retenciones",
          # para las deducciones autonómicas (`autonomicas`): gastos del año y las que la persona quita
          "alquiler", "educativos", "donativos_autonomicos", "autonomicas_quitar", "monoparental",
          # lo que Hacienda ha cobrado de pagos a cuenta, si los calcula ella (`pagos_130`, desde 2027)
          "pagos_hacienda",
          # si sale a pagar, el 60 % al presentarla y el 40 % el 5 de noviembre (art. 62.2 del Reglamento): no cambia la cuota, sino cuándo se paga
          "dos_veces")
INICIO = {"": "No", "primero": "Primer año con rendimiento positivo", "segundo": "El año siguiente a ese"}
CONJUNTA = {"": "Individual", "matrimonio": "Conjunta con el cónyuge (3.400 €)", "monoparental": "Conjunta, padre o madre solo con sus hijos (2.150 €)"}


def tablas(año):
    """Las reglas de ese año. ValueError si no están."""
    f = DATOS / f"{año}.json"
    if not f.exists():
        raise ValueError(f"las reglas de la renta de {año} no están en el programa")
    return json.loads(f.read_text(encoding="utf-8"))


def escala(base, tramos):
    """Cuota de una escala [[hasta, tipo], …, [None, tipo]] sobre `base`."""
    cuota, abajo = 0.0, 0.0
    for hasta, tipo in tramos:
        if base <= abajo:
            break
        cuota += (
            ((min(base, hasta) if hasta is not None else base) - abajo) * tipo / 100
        )
        if hasta is None:
            break
        abajo = hasta
    return round(cuota, 2)


def limpiar(crudo):
    if not isinstance(crudo, dict):
        raise ValueError("se esperaban los datos de la renta")
    return {
        c: str(crudo.get(c, "")).strip()[:200]
        for c in CAMPOS
        if str(crudo.get(c, "")).strip()
    }


def _fecha(x, año):
    """«2015» → (2015, None); «2024-05-10» o «10/05/2024» → (2024, 5). None si no se entiende."""
    import re

    if x.isdigit() and len(x) == 4:
        a, m = int(x), None
    elif m_ := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", x):
        a, m = int(m_[1]), int(m_[2])
    elif m_ := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", x):
        a, m = int(m_[3]), int(m_[2])
    else:
        return None
    return (a, m) if 1900 < a <= año and (m is None or 1 <= m <= 12) else None


def leer(crudo, año, t):
    """(datos con números, errores)."""
    d, errores = {}, []

    def mal(campo, texto):
        errores.append({"campo": campo, "texto": texto})

    def numero(c, entero=False):
        v = crudo.get(c, "")
        if entero:
            if v and not v.isdigit():
                mal(c, "escribe cuántos")
            return int(v) if v.isdigit() else 0
        n = cantidad(v) if v else 0
        if v and n is None:
            mal(c, f"«{v}» no es un importe")
        return n or 0

    def nacido(c):
        v = crudo.get(c, "")
        if v and not (v.isdigit() and 1900 < int(v) <= año):
            mal(c, "escribe el año de nacimiento, como 1980")
        return int(v) if v.isdigit() and 1900 < int(v) <= año else None

    d["comunidad"] = crudo.get("comunidad", "")
    if d["comunidad"] and d["comunidad"] not in t["comunidades"]:
        mal("comunidad", "esa comunidad no se conoce")
        d["comunidad"] = ""
    d["nacimiento"], d["conyuge_nacimiento"] = nacido("nacimiento"), nacido("conyuge_nacimiento")
    for c in ("discapacidad", "conyuge_discapacidad"):
        d[c] = crudo.get(c, "") if crudo.get(c, "") in ("", "33", "65") else ""
    d["asistencia"] = crudo.get("asistencia") == "si"
    d["hijos"] = []  # [(año, mes o None)]
    for x in filter(None, (y.strip() for y in crudo.get("hijos", "").replace(";", ",").split(","))):
        f = _fecha(x, año)
        if f:
            d["hijos"].append(f)
        else:
            mal("hijos", f"«{x}» no es un año ni una fecha de nacimiento")
    d["conjunta"] = crudo.get("conjunta", "") if crudo.get("conjunta", "") in CONJUNTA else ""
    # en conjunta, los hijos están en la misma declaración que sus padres (o la madre o el padre solo): el mínimo no se reparte
    d["hijos_compartidos"] = crudo.get("hijos_compartidos", "si") != "no" and not d["conjunta"]
    for c in ("hijos_discapacidad", "ascendientes_65", "ascendientes_75", "ascendientes_discapacidad", "fn_de_mas"):
        d[c] = numero(c, entero=True)
    d["guarderia_meses"] = numero("guarderia_meses", entero=True) if crudo.get("guarderia_meses", "").strip() else None
    d["dependiente"] = crudo.get("dependiente") == "si"
    d["inicio"] = crudo.get("inicio", "") if crudo.get("inicio", "") in INICIO else ""
    d["madre"] = crudo.get("madre") == "si"
    d["monoparental"] = crudo.get("monoparental") == "si"
    d["familia_numerosa"] = crudo.get("familia_numerosa", "") if crudo.get("familia_numerosa", "") in ("", "general", "especial") else ""
    d["conyuge_discapacidad_cargo"] = crudo.get("conyuge_discapacidad_cargo") == "si"
    d["anticipada"] = crudo.get("anticipada") == "si"
    for c in ("trabajo", "otros_general", "otros_ahorro", "planes", "planes_autonomo", "reducciones_base", "donativos", "donativos_recurrentes",
              "guarderia", "deducciones", "otras_retenciones", "conyuge_general", "conyuge_ahorro", "conyuge_retenciones", "alquiler", "educativos",
              "donativos_autonomicos", "pagos_hacienda"):
        d[c] = numero(c)
    d["autonomicas_quitar"] = {x.strip() for x in crudo.get("autonomicas_quitar", "").split(",") if x.strip()}
    if d["donativos_recurrentes"] > d["donativos"]:
        mal("donativos_recurrentes", "no puede pasar del total de donativos")
        d["donativos_recurrentes"] = d["donativos"]
    if d["conjunta"] != "matrimonio" and any(crudo.get(c) for c in ("conyuge_general", "conyuge_ahorro", "conyuge_retenciones", "conyuge_nacimiento")):
        mal("conjunta", "lo del cónyuge solo cuenta en la conjunta con el cónyuge")
    return d, errores


def _r(n):
    return round(n + 0.0, 2)


def actividad_directa(p, año, dependiente=False, variacion=None):
    """Casillas del apartado D1 con los apuntes del año (los de `cuentas.preparar`). `variacion`: la de existencias del año
    (`almacen.Almacen.variacion`): si suben, ingreso (0177); si bajan, gasto (0182)."""
    from .trimestre import DIFICIL

    c = {}

    def sumar(k, n):
        c[k] = _r(c.get(k, 0) + n)

    recargo = p["datos"]["recargo"] or p["datos"]["agricola"]  # el IVA cobrado o la compensación, que son ingreso
    for x in p["ingresos"]:
        if x.get("vendido"):  # un bien del negocio: va como ganancia o pérdida patrimonial (`calcular`)
            continue
        sumar({"I03": "0173", "I04": "0174", "I07": "0178"}.get(x.get("que_es"), "0171"), x["ingreso"])
        if recargo and not x.get("solo_iva"):
            sumar("0176", x["cuota"] + (x.get("recargo") or 0))
    sin_tipo = []
    # con lo que entró con los cuatro trimestres ya presentados: no fue en ningún 130, pero es gasto del año
    for x in p["gastos"] + p.get("tardios", []):
        if not x["gasto"]:
            continue
        casilla = CASILLA_GASTO.get(x["concepto"])
        if not casilla:
            casilla = "0217"
            sin_tipo.append(x["nombre"])
        coste = coste_de(x)
        iva = (
            x["gasto"] - coste
            if (coste > 0 or x.get("dua")) and x["gasto"] > coste + 0.005
            else 0
        )  # el IVA que no se deduce (recargo, prorrata)
        sumar(casilla, x["gasto"] - iva)
        if iva:
            sumar("0205", iva)
    reg = p.get("regularizacion") or {}
    if n := _r(
        reg.get("43", 0) + reg.get("44", 0)
    ):  # la regularización de la prorrata: ingreso si se deduce más, gasto si menos
        sumar("0178" if n > 0 else "0205", abs(n))
    if variacion and variacion["variacion"]:
        sumar("0177" if variacion["variacion"] > 0 else "0182", abs(variacion["variacion"]))
    c["0180"] = _r(sum(c.get(k, 0) for k in ("0171", "0173", "0174", "0176", "0177", "0178")))
    c["0218"] = _r(
        sum(v for k, v in c.items() if k in set(CASILLA_GASTO.values()) | {"0182", "0205"})
    )
    if p["datos"].get("normal"):  # estimación directa normal: provisiones (las que haya, escritas como gasto) y sin difícil justificación
        c["0219"] = 0.0
        c["0220"] = c["0218"]
        c["0224"] = c["0226"] = c["0231"] = _r(c["0180"] - c["0220"])
        return c, sin_tipo, None
    c["0221"] = _r(c["0180"] - c["0218"])
    parte, tope = DIFICIL.get((año, 4)) or DIFICIL[año]
    c["0222"] = 0 if dependiente else _r(min(tope, max(0, c["0221"]) * parte / 100))
    c["0223"] = _r(c["0218"] + c["0222"])
    c["0224"] = c["0226"] = c["0231"] = _r(c["0180"] - c["0223"])
    return c, sin_tipo, (parte, tope)


def actividad_modulos(p, año, bienes):
    """Casillas del apartado D2: el rendimiento del año con las unidades medias."""
    from . import modulos

    a, md = p["actividad_modulos"], p["datos"]["md"]
    # las medias escritas; lo que falte, lo de 1 de enero por los días con actividad (alta, baja o temporada), como en el IVA del 4T
    media = modulos.media_del_año(año, md)[0]
    amortizado = (
        md["amortizacion"]
        if md.get("amortizacion") is not None
        else modulos.amortizacion(bienes, año)
    )
    r = modulos.irpf(a, media, md, amortizado, año)
    reduccion = _r(max(0, r["modulos"]) * modulos.reduccion(año, 4, a) / 100)
    c = {
        "1465": r["previo"],
        "1466": r["empleo"],
        "1468": r["minorado"],
        "1474": r["modulos"],
        "1475": reduccion,
    }
    c["1479"] = c["1482"] = _r(r["modulos"] - reduccion)
    return c, not md.get("media")


def ganado(b, año, p):
    """El rendimiento neto de la actividad ese año, con lo que llegó tarde y lo que no va en ningún pago a cuenta: la 0224 en estimación directa y la 1479 en módulos. None, si en
    módulos no se puede saber. De él depende la rebaja de los pagos del año siguiente (art. 110.3.c del Reglamento del IRPF). `p`: lo de `cuentas.preparar` del 4.º trimestre."""
    from .almacen import Almacen

    datos, irpf = p["datos"], p["modelos"][3][1]
    if datos["modulos"]:
        return actividad_modulos(p, año, p["bienes"])[0]["1479"] if p["actividad_modulos"] and (datos["md"]["enero"] or datos["md"]["media"]) else None
    if irpf.falta:  # hay trimestres que presentó otro programa y aquí no están: sí en el último 130, que va sumando desde enero
        neto, (parte, tope) = irpf["03"] + irpf["dificil"] - sum(x["gasto"] for x in p["tardios"]), irpf.regla_dificil
        return round(neto - (0 if datos["normal"] else min(tope, max(0, neto) * parte / 100)), 2)
    return actividad_directa(p, año, (b.hoja(año).get("renta") or {}).get("dependiente") == "si", Almacen(b).variacion(año))[0]["0224"]


def hijos_que_cuentan(d, año):
    """(años de nacimiento de los hijos que dan mínimo por descendientes, del mayor al menor; los de 25 años o más contados por su
    discapacidad). Art. 58.1 de la Ley del IRPF: el menor de 25 a 31 de diciembre «o con discapacidad cualquiera que sea su edad». De los
    escritos con 25 o más cuentan tantos como hijos con discapacidad se hayan dicho (no se sabe cuál la tiene: se dice en un aviso)."""
    menores = [a for a, _ in d["hijos"] if año - a < 25]
    mayores = sorted(a for a, _ in d["hijos"] if año - a >= 25)[-d["hijos_discapacidad"]:] if d["hijos_discapacidad"] else []
    return sorted(menores + mayores), mayores


def minimo(d, año, m, edad):
    """{contribuyente, descendientes, ascendientes, discapacidad, total} con los importes `m` (estatales o de la comunidad). En la
    conjunta con el cónyuge, un solo mínimo del contribuyente con lo de la edad y la discapacidad de cada uno (art. 84.2.2.º)."""
    def por_edad(e):
        return (m["mas65"] if e is not None and e >= 65 else 0) + (m["mas75"] if e is not None and e >= 75 else 0)

    def por_discapacidad(grado, asistencia):
        if not grado:
            return 0
        return m["discapacidad"][0 if grado == "33" else 1] + (m["asistencia"] if asistencia or grado == "65" else 0)

    conyuge = d["conjunta"] == "matrimonio"
    edad_c = año - d["conyuge_nacimiento"] if conyuge and d["conyuge_nacimiento"] else None
    s = {"contribuyente": m["contribuyente"] + por_edad(edad) + por_edad(edad_c)}
    hijos = hijos_que_cuentan(d, año)[0]
    desc = sum(m["descendientes"][min(i, 3)] + (m["menor3"] if año - a < 3 else 0) for i, a in enumerate(hijos))
    # discapacidad de los hijos (del 33 al 64 %); alguna comunidad la sube en su tramo (La Rioja: «discapacidad_descendientes»)
    desc += d["hijos_discapacidad"] * m.get("discapacidad_descendientes", m["discapacidad"])[0]
    s["descendientes"] = _r(desc / 2 if d["hijos_compartidos"] else desc)
    s["ascendientes"] = _r(d["ascendientes_65"] * m["ascendientes"] + d["ascendientes_75"] * (m["ascendientes"] + m["ascendiente75"])
                           + d["ascendientes_discapacidad"] * m["discapacidad"][0])
    s["discapacidad"] = por_discapacidad(d["discapacidad"], d["asistencia"]) + (por_discapacidad(d["conyuge_discapacidad"], False) if conyuge else 0)
    s["total"] = _r(sum(s.values()))
    return s


def _planes(d, rn_actividad, limites):
    """Reducción por aportaciones a planes de pensiones (art. 52): hasta 1.500 € (más 4.250 si van a planes de empleo de autónomos o
    sectoriales), y no más del 30 % de los rendimientos netos del trabajo y de actividades. `rn_actividad`: el rendimiento neto antes
    de las reducciones del art. 32, que es el que cuenta para ese límite (Manual de Renta de la AEAT, capítulo 13, «Límites y exceso
    de aportaciones»); antes se tomaba el reducido, que lo bajaba a quien tiene la reducción del art. 32.2. (reducción, lo que no cabe)."""
    aportado = d["planes"] + d["planes_autonomo"]
    tope = min(limites["general"] + min(d["planes_autonomo"], limites["autonomos"]), max(0, (d["trabajo"] + rn_actividad) * limites["pct"] / 100))
    return _r(min(aportado, tope)), _r(max(0, aportado - tope))


def _donativos(d, base_liquidable, x):
    """Art. 19 de la Ley 49/2002: 80 % de los primeros 250 €, 45 % de lo recurrente y 40 % del resto; la base, hasta el 10 % de la base
    liquidable (art. 69.1)."""
    base = min(d["donativos"], base_liquidable * x["limite"] / 100)
    if not base:
        return 0.0
    primeros = min(base, x["tramo"])
    resto = base - primeros
    recurrente = resto * d["donativos_recurrentes"] / d["donativos"]  # lo de más de 250 €, repartido en proporción a lo donado
    return _r(primeros * x["pct_tramo"] / 100 + recurrente * x["pct_recurrente"] / 100 + (resto - recurrente) * x["pct_resto"] / 100)


def _meses_menor3(año, nacido, mes):
    """Meses del año con el hijo menor de 3 años a fin de mes (art. 60 del Reglamento); None si hace falta el mes y no se sabe."""
    if año - nacido > 3 or año < nacido:
        return 0
    if año - nacido < 3 and año > nacido:
        return 12
    if mes is None:
        return None
    return 12 - mes + 1 if año == nacido else mes - 1  # el año en que nace, desde su mes; el que cumple 3, hasta el anterior


def _cuota_diferencial(d, año, x, cotizaciones, avisos):
    """Deducciones de la cuota diferencial (art. 81 y 81 bis): (maternidad, familia)."""
    maternidad = 0.0
    if d["madre"]:
        meses = 0
        for a, mes in d["hijos"]:
            n = _meses_menor3(año, a, mes)
            if n is None:
                avisos.append(f"Maternidad: del hijo de {a} hace falta la fecha de nacimiento (día, mes y año) para contar los meses.")
                continue
            meses += n
        maternidad = x["maternidad"] * meses / 12
        if d["guarderia"]:
            # el incremento es por cada mes completo de guardería con menos de 3 años (art. 81.2): 83,33 € al mes y no más que lo pagado
            en_guarderia = meses if d["guarderia_meses"] is None else min(meses, d["guarderia_meses"])
            maternidad += min(d["guarderia"], x["guarderia"] * en_guarderia / 12)
            if d["guarderia_meses"] is None and meses:
                avisos.append(f"Guardería: el incremento de la deducción por maternidad es de {_eur(x['guarderia'] / 12)} por cada mes completo "
                              f"de guardería; se han contado todos los meses con menos de 3 años ({meses}). Si fueron menos, escribe cuántos.")
    familia, limite = 0.0, cotizaciones
    partes = []
    # con el otro progenitor, cada uno la mitad (art. 60 bis del Reglamento); el límite de las cotizaciones es el de cada uno contra su
    # mitad (antes se partía por dos después de toparlo: con la tarifa plana, 480 € donde tocan 600)
    entre = 2 if d["hijos_compartidos"] else 1
    if d["hijos_discapacidad"]:
        partes.append(min(x["familia"] / entre, limite) * d["hijos_discapacidad"])
    if d["ascendientes_discapacidad"]:
        partes.append(min(x["familia"] * d["ascendientes_discapacidad"], limite * d["ascendientes_discapacidad"]))
    if d["familia_numerosa"]:
        # el doble de la especial y los 600 € por hijo de más no tienen el límite de las cotizaciones (art. 81 bis.1.c)
        partes.append(min(x["familia"] / entre, limite)
                      + ((x["familia"] if d["familia_numerosa"] == "especial" else 0) + x["por_hijo_de_mas"] * d["fn_de_mas"]) / entre)
    # «ni genere el derecho a las deducciones de las letras a) y b)» (art. 81 bis.1.d) se dice del cónyuge, no de la familia: tener
    # además un hijo o un ascendiente con discapacidad no la quita (antes se negaba)
    if d["conyuge_discapacidad_cargo"]:
        partes.append(min(x["familia"], limite))
    familia = sum(partes)
    if (maternidad or familia) and not cotizaciones:
        avisos.append("Deducciones de maternidad y familia: piden estar de alta en la Seguridad Social o una mutualidad; no hay cuotas del titular.")
    if d["anticipada"] and (maternidad or familia):
        avisos.append("Cobradas por adelantado: las deducciones de maternidad y familia no restan en la declaración (se regularizan con lo "
                      "cobrado). Se enseñan, pero no cuentan en el resultado.")
    return _r(maternidad), _r(familia)


def _cuotas(blg, bla, min_total, general, ahorro):
    """Art. 63 y 66 (y 74 y 76): la escala a la base y al mínimo; lo que del mínimo no cabe en la general, a la del ahorro."""
    en_general = min(min_total, blg)
    cuota_g = max(0, _r(escala(blg, general) - escala(en_general, general)))
    resto = min(max(0, min_total - blg), bla)
    cuota_a = max(0, _r(escala(bla, ahorro) - escala(resto, ahorro)))
    return _r(cuota_g + cuota_a), cuota_g, cuota_a


def estimada(b, año):
    """Lo que saldría hoy en la renta de ese año, para los plazos y la previsión de tesorería: {importe (None si no se puede decir), falta (por
    qué), dos_veces (si se paga en dos partes)}. None si no la hace el negocio (una sociedad, una comunidad de bienes) o no hay nada de ese
    año."""
    from .atribucion import forma_de
    from .cuentas import mirar

    p = mirar(b, año, 4)
    # la amortización de lo comprado hace años sale en todos, también en los que aquí no hay nada: al empezar con el programa se pedía la renta del año anterior, y hasta a una
    # sociedad, que en ese año todavía no ha dicho que lo es
    hay = p["ingresos"] or p["tardios"] or p["hecho"] or any(not x.get("bien") for x in p["gastos"])
    if p["datos"].get("sociedad") or p["datos"].get("atribucion") or forma_de(b.negocio.get("nif")) or not hay:
        return None
    dos_veces = (b.hoja(año).get("renta") or {}).get("dos_veces") == "si"
    if p["modelos"][3][1].falta:
        return {"importe": None, "falta": "para estimarla, trae lo que se declaró este año con otro programa («Venir de otro programa»)", "dos_veces": dos_veces}
    try:
        r = b.una_vez(("renta", año), lambda: calcular(b, año, p))
    except ValueError as e:  # módulos sin actividad, un año sin reglas
        return {"importe": None, "falta": str(e), "dos_veces": dos_veces}
    if not r["cuota"]:
        return {"importe": None, "falta": "para estimarla, elige la comunidad autónoma en «Año», en «Renta»", "dos_veces": dos_veces}
    return {"importe": r["cuota"]["0670"], "falta": "", "dos_veces": dos_veces}


def calcular(b, año, p=None):
    """La renta de ese año: {d1 o d2, cuota (casillas), datos escritos, errores, avisos, faltan}."""
    from .cuentas import preparar

    t = tablas(año)
    p = p or preparar(b, año, 4)
    if p["datos"].get("sociedad"):
        raise ValueError(
            "una sociedad no hace la renta: paga el Impuesto sobre Sociedades (200)"
        )
    if p["datos"].get("atribucion"):
        raise ValueError("una comunidad de bienes no hace la renta: lo que gana lo declara cada uno en la suya (el 184 dice cuánto le toca)")
    crudo = b.hoja(año).get("renta") or {}
    d, errores = leer(crudo, año, t)
    avisos = []
    edad = año - d["nacimiento"] if d["nacimiento"] else None
    modulos_ = bool(p.get("actividad_modulos"))
    if p["datos"].get("modulos") and not modulos_:  # sin esto salía como estimación directa: todos los gastos y un rendimiento negativo
        raise ValueError("en módulos la renta sale de la actividad elegida en «Datos del año» > «Módulos», y no hay elegida ninguna de las "
                         "que se calculan")
    sale = {
        "año": año,
        "escrito": crudo,
        "errores": errores,
        "modulos": modulos_,
        "comunidades": {k: v["nombre"] for k, v in t["comunidades"].items()},
        "de_hacienda": any(irpf.no_toca == "aeat" for _, irpf in p["modelos"]),  # los pagos a cuenta los calcula y los cobra ella (`pagos_130`)
        "inicio": INICIO,
        "fuentes": t["fuentes"],
    }
    red = t["reducciones"]
    if modulos_:
        act, sin_media = actividad_modulos(p, año, p["bienes"])
        if sin_media:
            avisos.append(
                "Módulos: no se han escrito las unidades medias del año; se han usado las de 1 de enero"
                + (", por los días que hubo actividad." if (md_ := p["datos"]["md"]).get("alta") or md_.get("baja") or md_.get("temporada") else ".")
            )
        rn = act["1482"]
    else:
        from .almacen import Almacen

        act, sin_tipo, regla = actividad_directa(p, año, d["dependiente"], Almacen(b).variacion(año))
        rn = act["0231"]
        if sin_tipo:
            avisos.append(
                f"Gastos sin tipo, puestos en «otros conceptos» (0217): {', '.join(sorted(set(sin_tipo))[:6])}."
            )
        if tarde := tardios(p, año):
            avisos.append(tarde + " Aquí, en la renta, sí cuentan.")
    conyuge = d["conjunta"] == "matrimonio"
    vendido = bienes.ventas(p["ingresos"], p["bienes"], p["datos"])  # los bienes del negocio que se han vendido: van a la base del ahorro, no aquí
    resultado = _r(sum(v["gana"] or 0 for v in vendido))  # unas con otras: art. 49.1.b de la Ley del IRPF
    ganado = max(0, resultado)
    otras = _r(d["trabajo"] + d["otros_general"] + d["otros_ahorro"] + ganado + (d["conyuge_general"] + d["conyuge_ahorro"] if conyuge else 0))
    # art. 32.2.1.º (solo estimación directa) o 32.2.3.º
    r1 = r3 = 0.0
    if d["dependiente"] and not modulos_:
        x = red["dependiente"]
        r1 = x["fija"]
        if rn < x["hasta"] and otras <= x["otras_rentas"]:
            r1 += x["base"] if rn <= x["desde"] else max(0, x["base"] - x["coef"] * (rn - x["desde"]))
        if d["discapacidad"]:
            r1 += x["discapacidad"][1 if d["discapacidad"] == "65" or d["asistencia"] else 0]
        r1 = _r(min(r1, max(0, rn)))
        if act["0180"] and act["0218"] > act["0180"] * 0.30:
            avisos.append("Reducción de autónomo dependiente (art. 32.2.1.º): los gastos pasan del 30 % de los ingresos, y es uno de sus "
                          "requisitos. Revísalo; sin ella vuelven los gastos de difícil justificación.")
        if d["trabajo"]:
            avisos.append("Reducción de autónomo dependiente (art. 32.2.1.º): uno de sus requisitos es no tener rendimientos del trabajo (salvo "
                          "el paro hasta 4.000 €).")
        avisos.append("Reducción de autónomo dependiente (art. 32.2.1.º): comprueba sus requisitos (un solo cliente no vinculado o TRADE, "
                      "el 70 % de los ingresos con retención). Con ella no hay gastos de difícil justificación.")
    else:
        x = red["bajas"]
        rentas = _r(rn + otras)
        if rentas < x["limite"]:
            r3 = x["importe"] if rentas <= x["hasta"] else max(0, x["importe"] - x["coef"] * (rentas - x["hasta"]))
            r3 = _r(min(r3, max(0, rn)))
            if r3 and d["trabajo"]:
                avisos.append(f"Reducción del art. 32.2.3.º: junto con la de rendimientos del trabajo (art. 20) no puede pasar de "
                              f"{_eur(x['tope_con_trabajo'])}. Revísala con la del trabajo.")
    rinicio = 0.0
    if d["inicio"] and not modulos_:
        rinicio = _r(max(0, min(rn - r1 - r3, red["inicio"]["tope"])) * red["inicio"]["pct"] / 100)
    if modulos_:
        act["1483"] = r3
        act["1484"] = rendimiento = _r(max(0, act["1482"] - r3) if act["1482"] > 0 else act["1482"])
        if d["dependiente"] or d["inicio"]:
            avisos.append("La reducción de autónomo dependiente (art. 32.2.1.º) y la de inicio de actividad no valen en módulos.")
    else:
        act["0232"], act["0233"], act["0234"] = r1, r3, rinicio
        act["0235"] = rendimiento = _r(rn - r1 - r3 - rinicio if rn > 0 else rn)
    sale["d2" if modulos_ else "d1"] = act
    if not modulos_:
        sale["dificil"] = regla
        sale["normal"] = bool(p["datos"].get("normal"))
        existencias = act.get("0177", 0) - act.get("0182", 0)
        if existencias:
            avisos.append(f"Variación de existencias del año: {_eur(existencias)} ({'0177' if existencias > 0 else '0182'}). Los 130 no la llevan: "
                          "por eso el rendimiento de la renta no es el del 130 del 4.º trimestre.")
        if falta := p["modelos"][3][1].falta:
            avisos.append(f"Falta aquí lo que se declaró con otro programa hasta el {falta['hasta']}T ({_eur(falta['01'])} de ventas y {_eur(falta['02'])} de gastos): sin eso, esta renta "
                          "no es la del año. Tráelo de los libros de aquel programa, en «Venir de otro programa».")
        elif not d["dependiente"] and not existencias and abs(act["0224"] - p["modelos"][3][1].get("03", act["0224"])) > 0.01:
            avisos.append(f"El rendimiento neto ({_eur(act['0224'])}) no es el beneficio del 130 del 4.º trimestre "
                          f"({_eur(p['modelos'][3][1]['03'])}): revisa qué ha cambiado.")
    # base imponible y liquidable
    general = _r(rendimiento + d["trabajo"] + d["otros_general"] + (d["conyuge_general"] if conyuge else 0))
    c = {"0435": max(0.0, general), "0460": _r(max(0, d["otros_ahorro"] + ganado + (d["conyuge_ahorro"] if conyuge else 0)))}
    avisos += _avisos_vendido(vendido, resultado)
    if general < 0:
        avisos.append("La base imponible general sale negativa: se compensa en los cuatro años siguientes (no se lleva aquí).")
    big, bia = c["0435"], c["0460"]
    if d["conjunta"]:  # art. 84.2.3.º y 4.º: primero a la general, lo que sobra al ahorro
        c["conjunta"] = red["conjunta"][d["conjunta"]]
        a_general = min(big, c["conjunta"])
        big, bia = _r(big - a_general), _r(max(0, bia - (c["conjunta"] - a_general)))
        avisos.append("Tributación conjunta: compárala con la individual de cada uno antes de elegir; aquí solo se calcula la conjunta.")
        if d["conjunta"] == "monoparental":
            avisos.append("Conjunta monoparental: no vale si se convive con el otro progenitor de alguno de los hijos (art. 84.2.4.º).")
    c["planes"], sobra = _planes(d, rn, red["planes"])
    if sobra:
        avisos.append(f"Planes de pensiones: {_eur(sobra)} no caben este año y se pueden reducir en los cinco siguientes (art. 52.2).")
    c["reducciones_base"] = _r(d["reducciones_base"])
    c["0500"] = _r(max(0, big - c["planes"] - c["reducciones_base"]))
    c["0510"] = bia
    if not d["comunidad"]:
        sale |= {"d": d, "cuota": None, "avisos": avisos, "faltan": ["la comunidad autónoma de residencia"]}
        return sale
    ccaa = t["comunidades"][d["comunidad"]]
    if (d["monoparental"] or d["conjunta"] == "monoparental") and len(hijos_que_cuentan(d, año)[0]) == 2 and not d["familia_numerosa"]:
        avisos.append("Con dos hijos a cargo, sin el otro progenitor y sin derecho a anualidades por alimentos, hay una deducción de hasta "
                      "1.200 € al año (art. 81 bis.1.c) que aquí no se calcula: mírala en Renta WEB.")
    if mayores := hijos_que_cuentan(d, año)[1]:
        avisos.append(f"Se ha contado como descendiente con discapacidad al hijo nacido en {' y en '.join(str(a) for a in mayores)}: con 25 años "
                      "o más solo cuentan los que la tienen. Si el de la discapacidad es otro, quita ese año de la lista de hijos.")
    if d["hijos_discapacidad"] or d["ascendientes_discapacidad"]:
        avisos.append("La discapacidad de hijos y ascendientes se cuenta como del 33 al 64 %: con el 65 % o más, o con ayuda de otra persona, "
                      "el mínimo es mayor (9.000 € y 3.000 € más) y aquí no se calcula.")
    est = minimo(d, año, t["minimos"], edad)
    aut = minimo(d, año, ccaa["minimos"] if isinstance(ccaa["minimos"], dict) else t["minimos"], edad)
    c["0519"], c["0520"] = est["total"], aut["total"]
    ahorro_aut = t["estatal"]["ahorro"] if ccaa.get("ahorro", "estatal") == "estatal" else ccaa["ahorro"]
    c["0545"], gen_e, aho_e = _cuotas(c["0500"], c["0510"], est["total"], t["estatal"]["general"], t["estatal"]["ahorro"])
    c["0546"], gen_a, aho_a = _cuotas(c["0500"], c["0510"], aut["total"], ccaa["escala"], ahorro_aut)
    c["donativos"] = _donativos(d, c["0500"] + c["0510"], t["deducciones"]["donativos"])
    c["deducciones"] = _r(d["deducciones"])
    # las del art. 68.3 (donativos) y las escritas, mitad estatal y mitad autonómica (arts. 67 y 77): es una estimación
    media = (c["donativos"] + c["deducciones"]) / 2
    c["0570"] = _r(max(0, c["0545"] - media))
    from . import autonomicas

    todas = autonomicas.reglas(año)
    ded_aut, av_aut = autonomicas.aplicar(todas, d["comunidad"], d, c, año, d["autonomicas_quitar"])
    avisos += av_aut
    c["autonomicas"] = _r(sum(x["importe"] for x in ded_aut))  # solo restan de la cuota autonómica
    c["0571"] = _r(max(0, c["0546"] - media - c["autonomicas"]))
    if c["autonomicas"] > c["0546"] - media:
        avisos.append("Las deducciones autonómicas pasan de la cuota autonómica: lo que sobra no se aprovecha.")
    c["0595"] = _r(c["0570"] + c["0571"])
    c["0599"] = _r(sum(x.get("retencion") or 0 for x in p["ingresos"]))
    c["otras_retenciones"] = _r(d["otras_retenciones"] + (d["conyuge_retenciones"] if conyuge else 0))
    c["0604"], de_donde = _pagos(p)
    c["0604"] = _r(c["0604"] + d["pagos_hacienda"])
    if not d["pagos_hacienda"] and sale["de_hacienda"]:
        avisos.append("Los pagos a cuenta los calcula y los cobra Hacienda: escribe en «Pagos a cuenta cobrados por Hacienda» lo que sumen los de este año, que restan "
                      "aquí (casilla 0604).")
    c["0610"] = _r(c["0595"] - c["0599"] - c["otras_retenciones"] - c["0604"])
    # las del titular, también a una mutualidad, con lo que le regularizan (art. 81 bis)
    cotizaciones = (_r(sum(act.get(k) or 0 for k in ("0186", "0195", "0196", "0197"))) if not modulos_ else
                    sum(x["gasto"] for x in p["gastos"] if x.get("concepto") in ("G45", "G46", "G47", "G48")))
    c["maternidad"], c["familia"] = _cuota_diferencial(d, año, t["deducciones"], cotizaciones, avisos)
    c["0670"] = _r(c["0610"] - (0 if d["anticipada"] else c["maternidad"] + c["familia"]))
    if de_donde:
        avisos.append(f"Pagos a cuenta de la renta (130 o 131): {de_donde}.")
    if ccaa.get("duda"):
        avisos.append(f"{ccaa['nombre']}: {ccaa['duda']}")
    if todas and todas.get("año") != año:
        avisos.append(f"Deducciones autonómicas con las cifras del manual de {todas.get('año')} (el último publicado): las leyes de {año} "
                      "pueden cambiarlas.")
    avisos.append("Las deducciones autonómicas que se calculan aquí salen con su norma; las que piden datos que aquí no están, en la lista de "
                  "«Otras deducciones de la comunidad»: si alguna toca, escríbela ya calculada en «Otras deducciones», igual que las estatales "
                  "que no salen aquí (vivienda anterior a 2013…).")
    sale |= {"d": d, "cuota": c, "minimo": {"estatal": est, "autonomico": aut}, "avisos": avisos, "faltan": [], "autonomicas": ded_aut,
             "no_calculadas": autonomicas.no_calculadas(todas, d["comunidad"]),
             "parciales": {"general_estatal": gen_e, "ahorro_estatal": aho_e, "general_autonomica": gen_a, "ahorro_autonomica": aho_a}}
    return sale


def _avisos_vendido(vendido, resultado):
    """Lo que hay que saber de los bienes del negocio que se han vendido: qué se ha sumado al ahorro y qué no. `resultado`: lo ganado menos lo
    perdido entre todos."""
    def nombres(si):
        return ", ".join(f"«{x['nombre']}»" for v in vendido if si(v) for x in v["bienes"])

    a, cuales = [], nombres(lambda v: v["gana"])
    if resultado > 0:
        a.append(f"Ganancia por vender bienes del negocio ({cuales}): {_eur(resultado)}, ya sumada en la base del ahorro (0460). No la escribas otra vez en «Rentas del ahorro».")
    elif resultado < 0:
        a.append(f"Pérdida por vender bienes del negocio ({cuales}): {_eur(-resultado)}. No se ha restado: se compensa con otras ganancias del ahorro de este año o de los cuatro "
                 "siguientes (art. 49 de la Ley del IRPF). Si las hay, escríbelas ya restadas en «Rentas del ahorro».")
    if inmuebles := nombres(lambda v: any(x["clase"] in bienes.INMUEBLES for x in v["bienes"])):
        a.append(f"Venta de {inmuebles}: la ganancia o la pérdida no está sumada, porque aquí no consta lo que costó el suelo. Calcúlala y escríbela en «Rentas del ahorro».")
    return a


def _pagos(p):
    """Lo ingresado con los 130 o 131 del año: lo presentado donde esté marcado; si no, lo calculado (y se dice). Los que no había que
    presentar (`pagos_130`), nada."""
    total, calculados = 0.0, []
    for q, (_, irpf) in enumerate(p["modelos"], 1):
        if irpf.no_toca or q < p["datos"]["primero"]:
            continue
        hecho = (p["hecho"].get(q) or {}).get("130")
        n = (hecho or irpf).get("19", 0)
        total += max(0, n)
        if not hecho:
            calculados.append(f"{q}T")
    if not calculados:
        return _r(total), ""
    return _r(total), (f"el del {calculados[0]} es el que sale aquí, porque no consta como presentado" if len(calculados) == 1 else
                       f"los del {seguidos(calculados)} son los que salen aquí, porque no constan como presentados")


def tardios(p, año):
    """Frase de lo que entró con los cuatro trimestres del año ya presentados (`p["tardios"]` de `cuentas.preparar`), o «»: una factura
    de diciembre aprobada en febrero, un bien dado de alta al preparar la renta. Los 130 son pagos a cuenta y no cierran el año: el
    gasto es del año y va en su renta (y en su contabilidad)."""
    con_gasto = [x for x in p.get("tardios") or [] if x["gasto"]]
    if not con_gasto:
        return ""
    cuales = sorted({x["nombre"] if x.get("sin_factura") else x.get("de") or x["nombre"] for x in con_gasto})
    return (f"Gastos de {año} que entraron con los cuatro trimestres ya presentados ({_eur(_r(sum(x['gasto'] for x in con_gasto)))}: "
            f"{', '.join(cuales[:6])}{'…' if len(cuales) > 6 else ''}): no fueron en ningún 130, pero son gasto de {año}.")


def vista(r):
    """Para la pantalla: las casillas con su texto, en orden, y lo demás tal cual."""
    if r is None:
        return None
    act = r.get("d2") or r.get("d1") or {}
    titulos = TITULOS_D2 if r.get("d2") else TITULOS_D1
    importantes = {"0224", "0235", "1474", "1484", "0500", "0595", "0670"}
    filas = [{"casilla": c, "texto": t, "importe": act[c], "importante": c in importantes} for c, t in titulos if act.get(c) or c in importantes]
    cuota = [{"casilla": c, "texto": t, "importe": r["cuota"][c], "importante": c in importantes} for c, t in TITULOS_CUOTA
             if r["cuota"] and (r["cuota"].get(c) or c in importantes)] if r.get("cuota") else []
    texto_dificil = ""
    if r.get("dificil"):
        parte, tope = r["dificil"]
        texto_dificil = f"Gastos de difícil justificación de {r['año']}: el {parte} % de la diferencia, con un tope de {_eur(tope)}."
    elif r.get("normal"):
        texto_dificil = "Estimación directa normal (casilla 0168: N): sin gastos de difícil justificación; las provisiones, si las hay, van aparte."
    return {"actividad": filas, "cuota": cuota, "escrito": r["escrito"], "errores": r["errores"], "avisos": r["avisos"], "faltan": r["faltan"],
            "comunidades": r["comunidades"], "inicio": r["inicio"], "conjunta": CONJUNTA, "modulos": r["modulos"], "dificil": texto_dificil,
            "de_hacienda": r["de_hacienda"], "minimo": r.get("minimo"), "autonomicas": r.get("autonomicas", []), "no_calculadas": r.get("no_calculadas", [])}
