"""Los ficheros de los modelos 303, 130, 111, 115 y 309 en el formato de los diseños de registro de la AEAT, para importarlos en el formulario de
la sede (la persona los revisa allí y presenta) y para comprobarlos antes con el servicio de validación de la AEAT, que no pide certificado
ni presenta nada.

Los diseños están en `datos/aeat/<modelo>_<año>.json`, sacados de los Excel de la sede con `scripts/disenos_aeat.py`; cada campo va a su
posición y longitud según su tipo (An: texto a la izquierda con blancos; Num: cifras a la derecha con ceros; N: igual, con «N» delante si
es negativo). Lo que no se rellena aquí va en blanco o a cero, como dicen los diseños.

Se hace el régimen general del IVA, con prorrata (casillas 43 y 44, y la opción o revocación de la especial en el 4T) y criterio de caja
(marcas de la página 01 e informativas 62, 63, 74 y 75), por trimestres o, con el SII, por meses; el régimen simplificado y el 131 de
módulos; y en una comunidad de bienes, el 130 de cada uno de los que la forman. Sin concurso ni tributación foral. Nada de esto presenta:
presentar es de una persona, con su certificado."""

import json
import re
import unicodedata
from copy import copy
from pathlib import Path
from . import privado
from .importes import centimos, iban_valido, nif_valido
from .version import ORDEN

DATOS = Path(__file__).parent / "datos" / "aeat"
VALIDAR = "https://prewww2.aeat.es/wlpl/PFTW-PICW/ServValiDos"  # validación y prueba de impresión: entorno de pruebas, laborables de 8 a 15 h


class NoSeHace(ValueError):
    """Ese fichero no se puede hacer (falta un dato o es un caso que el programa no lleva): el texto dice por qué."""


def diseño(modelo, año):
    """El diseño que vale para ese año: el último publicado desde un año que no pase del pedido."""
    hay = sorted((int(f.stem.split("_")[1]), f) for f in DATOS.glob(f"{modelo}_*.json"))
    validos = [f for desde, f in hay if desde <= año]
    if not validos:
        raise NoSeHace(f"No hay diseño de registro del {modelo} para {año}.")
    return json.loads(validos[-1].read_text())


def _letras(texto, largo):
    """Mayúsculas sin tildes (salvo Ñ y Ç); solo letras, números y blancos, como piden los campos An."""
    t = "".join(
        c if c in "ÑÇ" else unicodedata.normalize("NFD", c)[0]
        for c in str(texto or "").upper()
    )
    return " ".join(re.sub(r"[^A-Z0-9ÑÇ]", " ", t).split())[:largo].ljust(largo)


def _cifra(valor, campo):
    lon = int(campo["lon"])
    decimales = 2 if "decimal" in (campo["contenido"] + campo["desc"]).lower() else 0
    n = round(float(valor or 0) * 10**decimales)
    if n < 0:
        if campo["tipo"].strip() != "N":
            raise NoSeHace(
                f"la casilla {campo['casilla'] or campo['n']} no admite negativos ({valor})"
            )
        return "N" + str(-n).rjust(lon - 1, "0")
    if len(str(n)) > lon:
        raise NoSeHace(
            f"la casilla {campo['casilla'] or campo['n']} no cabe en {lon} cifras ({valor})"
        )
    return str(n).rjust(lon, "0")


def _constante(campo):
    m = re.search(r'"([^"]*)"', campo["contenido"])
    if m and (
        "constante" in campo["contenido"].lower() or "tipo %" in campo["desc"].lower()
    ):
        return m[1]
    return None


def pagina(p, por_n=None, casillas=None):
    """El texto de una página. `por_n`: {número de campo: valor}; `casillas`: {casilla: importe}; lo demás, constante, cero o blanco."""
    por_n, casillas, sale = por_n or {}, casillas or {}, []
    for c in p["campos"]:
        lon, tipo = int(c["lon"]), c["tipo"].strip()
        numerico = tipo in ("Num", "N")
        if c["n"] in por_n or (c["casilla"] and c["casilla"] in casillas):
            v = por_n[c["n"]] if c["n"] in por_n else casillas[c["casilla"]]
            if isinstance(v, (int, float)):
                texto = _cifra(v, c)
            elif numerico:
                texto = str(v).rjust(lon, "0")
                if not texto.isdigit():  # una marca en el sitio de un importe: el diseño de ese año no es el que se espera
                    raise NoSeHace(f"campo {c['n']} de {p['hoja']}: «{v}» no es un número")
            else:
                texto = _letras(v, lon) if v.strip() else " " * lon
        elif (k := _constante(c)) is not None:  # tal cual: «<T», «303», «</T30301000>»…
            texto = k
        else:
            texto = _cifra(0, c) if numerico else " " * lon
        if len(texto) != lon:
            raise NoSeHace(f"campo {c['n']} de {p['hoja']}: {len(texto)} posiciones y tocan {lon}")
        sale.append(texto)
    return "".join(sale)


def _cabecera(d, año, periodo, paginas, version, nif_productor):
    """La página 0: envoltorio con el modelo, el periodo y quién ha hecho el programa (Nota 1 de los diseños)."""
    modelo = d["modelo"]
    disc = "0"
    p0 = d["paginas"][0]
    fijos = {c["n"]: c for c in p0["campos"]}
    t = (
        "<T"
        + modelo
        + disc
        + str(año)
        + periodo
        + "0000>"
        + "<AUX>"
        + " " * 70
        + _letras(version, 4)
        + " " * 4
        + _letras(nif_productor, 9)
        + " " * 213
        + "</AUX>"
    )
    assert fijos[13]["pos"] == "323" and len(t) == 328, (
        "la página 0 del diseño ha cambiado"
    )
    return t + "".join(paginas) + "</T" + modelo + disc + str(año) + periodo + "0000>"


def _nombre(declarante, entera, donde="en «Año», en «Quién declara»"):
    """(apellidos o razón social, nombre). Una persona física se escribe «Apellidos, Nombre» en `donde`; una sociedad o una comunidad de
    bienes (`entera`), su nombre entero."""
    n = declarante["nombre"].strip()
    if entera:
        return n, ""
    apellidos, _, nombre = (x.strip() for x in n.partition(","))
    if not (apellidos and nombre):
        raise NoSeHace(
            f"Falta el nombre ante Hacienda como «Apellidos, Nombre» ({donde}): sin él, "
            "los modelos de una persona no se pueden identificar."
        )
    return apellidos, nombre


def _tipo(resultado, opciones, negativo_letra, ultimo=False):
    if resultado > 0.005:
        return "U" if opciones.get("domiciliar") else "I"
    if resultado < -0.005:
        return negativo_letra(ultimo)
    return "N"


def _complementaria(modelo, m, opciones):
    """(el modelo, la «X» y el justificante) de una complementaria (`rectificar`): con lo que ya salió a pagar restado. Si no lo es, el modelo como está."""
    c = opciones.get("corrige")
    if not c:
        return m, " ", " " * 13
    from .rectificar import DEDUCIR

    m, (de_antes, final) = copy(m), DEDUCIR[modelo]
    m[de_antes], m[final] = c["antes"], c["sale"]
    return m, "X", c["justificante"]


def _personal(a, md, cuenta, horas):
    """Las horas de personal de la página 02 del 303: asalariados, sus unidades × 1.800 con 1.800 de convenio; no asalariados, `_sin_sueldo`. Si el módulo es solo
    de una parte de la gente («Personal empleado reparación»), las suyas: las de los asalariados y, si no llegan, las del titular. Devuelve ({campo: valor},
    aviso o None)."""
    from .modulos import _llano, horas_no_asalariados

    asal = sum(v for k, v in cuenta.items() if "asalariado" in k and "no asalariado" not in k)
    suyo = next((k for m in a.get("iva", []) if (k := _llano(m["definicion"])).startswith("personal empleado ")), None)
    if suyo:
        u, gente = cuenta.get(suyo, 0), asal
        asal = min(asal, u)
        sin_sueldo, aviso = horas_no_asalariados({}, round(u - asal, 2), asal), None
        if not sin_sueldo:
            raise NoSeHace("en «Módulos» hay más personal en la reparación del que trabaja en el negocio: corrígelo.")
        if gente and 0 < u < gente + cuenta.get("personal no asalariado", 0):
            aviso = ("las horas de la reparación se han puesto a los asalariados y, si no llegan, al titular. Si las hace otro, cámbialas en la sede: el "
                     "resultado es el mismo.")
    else:
        sin_sueldo, aviso = _sin_sueldo(md, cuenta, horas)
    horas = round(asal * HORAS)
    sale = {97: str(horas), 98: "0", 99: "0", 100: str(HORAS) if horas else "0", 102: "X" if md.get("titular_discapacidad") and not suyo else " "}
    return sale | {n: str(h) for n, h in zip((101, 103, 104), sin_sueldo)}, aviso


def _sin_sueldo(md, cuenta, horas):
    """((titular, cónyuge, hijos), aviso o None): las horas al año de quienes trabajan sin sueldo, `horas` (`modulos.horas_no_asalariados`, `horas_del_año`)."""
    from .importes import coma

    u = cuenta.get("personal no asalariado", 0)
    if horas is None:
        raise NoSeHace(f"hay {coma(u)} personas no asalariadas, más de las que suman el titular y su cónyuge a jornada completa: escribe en «Módulos» las horas de "
                       "cada uno.")
    if u > 1 and not any(md.get(x) is not None for x in ("horas_titular", "horas_conyuge", "horas_hijos")):
        return horas, ("más de una persona no asalariada y sin horas escritas; se ha puesto lo que pasa de una como horas del cónyuge. Escribe las horas de "
                       "cada uno en «Módulos» para que vaya exacto.")
    return horas, None


SIN_ACTIVIDAD = ("sin actividad en el trimestre (antes del alta o después del cese) no hay nada que declarar y no se hace el fichero; si "
                 "Hacienda no tiene aún la baja y la pide, se presenta «sin actividad» en la sede.")
DIAS_DE_TEMPORADA = ("en una actividad de temporada los formularios no admiten que el año anterior abriera más de 180 días: corrígelo en «Módulos» o hazlo en la sede.")
MESAS_DE_TEMPORADA = ("en una actividad de temporada el formulario cuenta las mesas por los días que abrió el año anterior: escribe en «Módulos» "
                      "cuántas hay de cada tamaño («Mesas por capacidad»).")


def _pagina_rs(p02, a, md, v):
    """La página 02 del 303: el régimen simplificado de una actividad (B), con sus módulos, la cuota devengada y el ingreso a cuenta (1T-3T)
    o la liquidación del año (4T), y las casillas 47 a 58."""
    from .modulos import _llano, dias_de_antes, por_signo

    det = getattr(v, "detalle", None) or {}
    if not det and not any(v.get(k) for k in ("51", "52", "53", "54", "55", "56", "58")):
        raise NoSeHace(SIN_ACTIVIDAD + " La liquidación del IVA del año va en el 303 del 4.º trimestre.")
    cuenta = {_llano(k): x for k, x in (det.get("unidades") or {}).items()}
    z = det.get("Z") or 0
    if z and not det.get("ultimo") and dias_de_antes(md) > 180:
        raise NoSeHace(DIAS_DE_TEMPORADA)
    campos = {22: _epigrafe(a["epigrafe"]), 23: _auxiliar(a, "303")}
    for i, (u, n) in enumerate(por_signo(a.get("iva", [])[:7], cuenta)):  # en el orden de la Orden
        campos |= {24 + 2 * i: u, 25 + 2 * i: n}
    campos |= {38: det.get("C", 0), 39: 0}
    if not det.get("ultimo"):
        campos |= {40: z, 41: float(a["ingreso_a_cuenta"]), 42: v.get("47", 0), 90: str(round(dias_de_antes(md))) if z else "0",
                   91: str(det.get("dias", 0))}
    else:
        g, agrarias = v.get("G", 0), det.get("agrarias") or 0  # las compensaciones a agricultores están en la G y van también aparte
        campos |= {43: g, 44: z, 45: centimos((det.get("C", 0) - g) * (z or 1)), 46: float(a["minima"]), 47: 0, 48: v.get("L", 0),
                   49: v.get("48", 0), 93: str(round(md.get("temporada") or 0)) if z else "0", 95: round(g - agrarias - centimos(det.get("C", 0) / 100), 2), 96: agrarias}
    personal, aviso = _personal(a, md, cuenta, det.get("horas"))
    campos |= personal
    if det.get("ultimo") and det.get("horno") and det["horno"][0]:  # la superficie (dm²) y los días que estuvo: de ahí salen sus unidades del año
        campos |= {149 + i: str(n) for i, n in enumerate(det["horno"])}
    if any(_llano(m["definicion"]) == "mesas" for m in a.get("iva", [])):
        # en la liquidación del año, las mesas que había y los días que estuvieron (la media del año sale de ahí); antes, las de 1 de enero
        enero = {_llano(k): x for k, x in (det.get("enero") or {}).items()}
        pares = md.get("mesas_capacidad") or []
        if not pares and z and cuenta.get("mesas"):
            raise NoSeHace(MESAS_DE_TEMPORADA)
        pares = pares or [(round(enero.get("mesas", 0)), 4)]
        if len(pares) > 4:
            raise NoSeHace("el 303 admite cuatro tamaños de mesa como mucho.")
        # el formulario cuenta las mesas por días sobre 365 y corta en el segundo decimal: en la liquidación del año, los días que
        # estuvieron puestas (`modulos.mesas_del_año`, de donde salen también las unidades); de temporada, antes, los del año anterior
        dias = (det.get("dias_mesas") or 0) if det.get("ultimo") else 0
        for i, (n, plazas) in enumerate(pares):
            campos |= {105 + 3 * i: str(plazas), 106 + 3 * i: str(n), 107 + 3 * i: str(dias)}
    casillas = {k: x for k, x in v.items() if re.fullmatch(r"\d+", k) and 47 <= int(k) <= 58}
    # el total de lo deducible por bienes de inversión (57 = 55 + 56): el formulario lo exige escrito para restarlo en la 58
    if total := round(casillas.get("55", 0) + casillas.get("56", 0), 2):
        casillas["57"] = total
    return pagina(p02, campos, casillas), aviso


def m303(d, año, t, nif, nombre, iva, opciones, rs=None, prorrata_cambio="", caja=None, periodo=None, sii=None, meses=None, resumen=None):
    """`prorrata_cambio`: «optar» o «revocar» la prorrata especial desde el año siguiente; se dice en el último periodo (art. 103.Dos.1.º
    de la Ley del IVA y nota 6 del diseño). `periodo`: «01» a «12» en el 303 mensual de quien lleva el SII (por defecto, el trimestre).
    `sii`: {"motivo": «redeme», «voluntario» u otro} de quien lleva el SII. `resumen` (de `resumen_exonerado`, solo en el último periodo
    del año): quien no presenta el 390 (SII, régimen simplificado, solo alquiler de inmuebles urbanos) da en la página 04 del último
    303 su actividad, si presenta el 347 y el volumen de operaciones del año. En una rectificativa, `opciones["corrige"]`: las casillas del
    final y el justificante del que se presentó (`rectificar.resolver`)."""
    p = {
        x["hoja"][-2:] if x["hoja"].startswith("DP303") else x["hoja"]: x
        for x in d["paginas"]
    }
    casillas = {k: v for k, v in iva.items() if re.fullmatch(r"\d+", k)}
    simplificado = any(casillas.get(c) for c in ("47", "48", "49", "50", "51", "52", "53", "54", "55", "56", "58")) or "C" in iva
    if simplificado and not rs:
        raise NoSeHace("El 303 del régimen simplificado necesita los datos de la actividad de módulos.")
    # resultado (régimen común o simplificado, sin tributación foral): 64 = 46 + 58; 65 = 100 %; 66 = 64; 69 = 66 − 78; 71 = 69
    r46 = round(casillas.get("46", 0) + (casillas.get("58", 0) if rs else 0), 2)
    casillas |= {
        "64": r46,
        "65": 100,
        "66": r46,
        "69": round(r46 - casillas.get("78", 0), 2),
    }
    if abs(casillas["69"] - casillas.get("71", 0)) > 0.005:
        raise NoSeHace(
            f"El resultado no cuadra: 69 = {casillas['69']:.2f} y 71 = {casillas.get('71', 0):.2f}."
        )
    periodo = periodo or f"{t}T"
    # el último del año es el que lleva diciembre (un «4T» con los meses de antes de entrar en el SII no lo es)
    ultimo = 12 in meses if meses else periodo in ("4T", "12")
    redeme = bool(sii) and sii.get("motivo") == "redeme"  # en el registro de devolución mensual se pide cada mes (art. 30 del Reglamento)
    sin_actividad = not any(abs(v) > 0.005 for k, v in casillas.items() if k != "65")
    corrige, devolver = opciones.get("corrige"), opciones.get("devolver")
    if corrige:  # una rectificativa: al final entra lo que ya se presentó, y el tipo es el de lo que queda sin la 111 (nota 1 del diseño)
        casillas |= {k: corrige[k] for k in ("70", "109", "71", "111")}
        devolver = bool(corrige["73"])
    tipo = _tipo(
        casillas["71"] + (corrige["111"] if corrige else 0), opciones, lambda u: "D" if (u or redeme) and devolver else "C", ultimo
    )
    if redeme and tipo == "C":
        # el cálculo da por pedida la devolución de cada mes (`trimestre.mensuales_303` no pasa lo negativo al mes siguiente): un fichero
        # «a compensar» diría otra cosa, y lo que se compensa no saldría en el mes siguiente
        raise NoSeHace(
            "Registro de devolución mensual: este periodo sale a devolver, y aquí lo negativo de un mes no pasa al siguiente. Para su "
            f"fichero hace falta la cuenta de la devolución: escríbela en «Datos del año» (o «{ORDEN} validar <carpeta> "
            f"{t}T{año} --devolver IBAN»)."
        )
    if devolver and tipo != "D" and not redeme:  # en el registro de devolución mensual, la cuenta vale para los meses que salgan a devolver
        raise NoSeHace(
            "Solo se pide devolución en el último periodo del año (o cada mes en el registro de devolución mensual) y con resultado negativo."
        )
    if iva.get("73") and tipo != "D" and not corrige:  # se presentó pidiéndola (o así lo dice su justificante) y ya no hay cuenta en «Datos del año»
        raise NoSeHace("Este 303 pide la devolución del saldo y falta la cuenta: escríbela en «Datos del año».")
    if tipo == "D" and abs(casillas.get("87", 0)) > 0.005:  # el formulario no lo admite (error 5133): la devolución es de todo el saldo
        raise NoSeHace(
            f"Se pide la devolución y quedan {casillas['87']:.2f} € a compensar (casilla 87): la devolución es de todo el saldo. Si este 303 "
            "se presentó así con otro programa, su fichero no se puede hacer aquí."
        )
    volumen = (resumen or {}).get("volumen") or {}
    exonerado = resumen is not None  # no presenta el 390 (art. 71.7 del Reglamento del IVA y art. 1.2 de la Orden EHA/3111/2009)
    p01 = {
        6: tipo,
        7: nif,
        8: nombre,
        9: str(año),
        10: periodo,
        11: "2",
        12: "1" if redeme else "2",
        13: "1" if rs else "3",  # solo régimen simplificado, o solo general
        14: "2",
        15: "1" if caja and caja["propio"] else "2",  # acogido al criterio de caja
        16: "1" if caja and caja["destinatario"] else "2",  # compra a quien lo está
        17: "1" if ultimo and prorrata_cambio == "optar" else "2",
        18: "1" if ultimo and prorrata_cambio == "revocar" else "2",
        19: "2",
        20: " " * 8,
        21: " ",
        22: "1" if sii and sii.get("motivo") == "voluntario" else "2",
        23: ("1" if exonerado else "2") if ultimo else "0",  # nota 4
        24: ("1" if abs(volumen.get("88", 0)) > 0.005 else "2") if ultimo and exonerado else "0",  # nota 3
        25: "0" if periodo.endswith("T") or periodo == "01" and año < 2027 else "2",  # nota 8: gasolinas, en el mensual (en 2026, solo del 02 en adelante)
    }

    def n(desc):  # el campo de la página 03 con esa descripción: en 2027 tienen otro número que en 2026
        return next(c["n"] for c in p["03"]["campos"] if desc in c["desc"])

    p03 = {n("Sin actividad"): "X" if sin_actividad else " "}
    if corrige:  # el motivo, «Rectificaciones»: el otro es una discrepancia de criterio con Hacienda, que va con la 108
        p03 |= {n("- Autoliquidación rectificativa"): "X", n("Número justificante"): corrige["justificante"], n("Motivo de la rectificación: Rectificaciones"): "X"}
        p03[n("solicito dar de baja")] = "X" if corrige["domiciliada"] else " "
        if corrige.get("anula"):  # desde 2027: lo que salió a pagar (A) y lo domiciliado que se da de baja (B); la 70 es A menos B
            p03 |= {n("(A)"): corrige["anula"], n("(B)"): corrige["anula"]}
    paginas = [pagina(p["01"], p01, casillas)]
    if rs:
        p02, aviso = _pagina_rs(p["02"], rs[0], rs[1], iva)
        paginas.append(p02)
        if aviso:
            rs[2].append(f"303: {aviso}")
    paginas.append(pagina(p["03"], p03, casillas))
    if ultimo and exonerado:  # página 04: el resumen del año que llevaría el 390 (sin contenido no va)
        # la tributación por territorios (89 a 92 y 107) va vacía: con el 100 % del Estado en la 65, la AEAT no la admite rellena (E040192)
        p04 = {6: resumen.get("actividad", ""), 7: _epigrafe(resumen.get("epigrafe", "")), 18: "X" if resumen.get("terceros") else " "}
        paginas.append(pagina(p["04"], p04, {c: v for c, v in volumen.items() if c in ("80", "81", "93", "94", "83", "84", "125", "126", "86", "79", "99", "88")}))
    iban, devuelve = "", tipo == "D" or bool(corrige and corrige["111"] and not corrige["domiciliada"])  # nota 3 de la página DID
    if tipo == "U" or devuelve:
        iban = re.sub(r"\s", "", (corrige or opciones).get("iban", "")).upper()
        if not iban_valido(iban):
            raise NoSeHace("Para domiciliar o pedir la devolución hace falta un IBAN bueno.")
    # la página DID va siempre (lo pide el servicio de validación), con la cuenta si se domicilia o se pide la devolución; la marca
    # SEPA, solo en la devolución
    paginas.append(pagina(p["ID"], {5: " " * 11, 6: iban, 11: ("1" if iban.startswith("ES") else "2") if devuelve else "0"}))
    return paginas


def _iban(opciones, tipo):
    if tipo != "U":
        return ""
    iban = re.sub(r"\s", "", opciones.get("iban", "")).upper()
    if not iban_valido(iban):
        raise NoSeHace("Para domiciliar hace falta un IBAN bueno.")
    return iban


def m130(d, año, t, nif, apellidos, nombre, irpf, opciones):
    irpf, marca, justificante = _complementaria("130", irpf, opciones)
    # lo ganado en el año (01 a 03) no va en el de las actividades del campo, que es el apartado II (08 a 11)
    casillas = {k: v for k, v in irpf.items() if re.fullmatch(r"\d+", k) and not (getattr(irpf, "agraria", False) and k < "08")}
    # el negativo (por la rebaja del art. 110.3.c) se resta en los pagos siguientes del año («B»); en el 4.º trimestre ya no hay
    # siguientes y Hacienda solo lo admite como negativa («N»; error 3921 de su servicio de validación)
    tipo = _tipo(casillas.get("19", 0), opciones, lambda u: "N" if t == 4 else "B")
    por_n = {
        6: tipo,
        7: nif,
        8: apellidos,
        9: nombre,
        10: str(año),
        11: f"{t}T",
        31: marca,
        32: justificante,
        33: _iban(opciones, tipo),
    }
    return [pagina(d["paginas"][1], por_n, casillas)]


HORAS = 1800  # horas al año de una persona a jornada completa en los módulos (Orden de módulos, normas comunes: 1.800 horas/año)
INDICES = {"Empresa de pequeña dimensión": 59, "Temporada": 60, "Inicio de actividad": 62}  # el resto: especiales (58) o de exceso (61)


def _epigrafe(e):
    return re.sub(r"\D", "", e)[:4]


def _auxiliar(a, modelo):
    """El indicador de las actividades que comparten epígrafe (nota 2 de la página DPA del 131 y nota 3 de la 02 del 303): «1» o «2»
    según cuál sea; en blanco en las demás. En el 131, el 659.4 (1: librería y papelería; 2: quiosco de prensa) y el 691.9 (1: reparación
    de calzado; 2: de otros bienes de consumo); en el 303, el 691.9 igual y el 722 (1: transporte de mercancías, que es el que tienen
    las tablas de aquí; el 2 es el de residuos, con otros módulos)."""
    from .modulos import llano_actividad, quiosco

    e, nombre = a["epigrafe"], llano_actividad(a)
    if e.startswith("691.9"):
        return "1" if "calzado" in nombre and "excepto" not in nombre else "2"
    if e.startswith("659.4") and modelo == "131":
        return "2" if quiosco(a) else "1"
    if e.startswith("722") and modelo == "303":
        return "1"
    return " "


def _vehiculos(a, md):
    """Lo que pregunta la página DPA del 131 sobre los vehículos: {13: cuántos hay afectos, 14 y 15: las marcas de los tractocamiones,
    16: si el único que hay pasa de 1.000 kg de carga}. Sale de «Módulos»: el número escrito; si no, uno cuando se dice que es uno solo
    (el transporte con un único vehículo o tractocamión, o la marca de «como mucho un vehículo, de hasta 1.000 kg»: en el formulario va
    como uno de hasta 1.000 kg, que da lo mismo que ninguno). El formulario calcula con ello el índice de empresa de pequeña dimensión y
    los especiales del transporte, y rechaza el fichero si no le sale lo mismo: si no se puede saber y cuenta, no se hace."""
    from .modulos import _sin_pequeña

    transporte, n = md.get("transporte") or "", md.get("vehiculos")
    de_transporte = _sin_pequeña(a)  # viajeros, taxis, mercancías y mudanzas: sin vehículo no hay actividad
    if n is None:
        if transporte in ("un_vehiculo", "un_tractocamion") or md.get("vehiculo"):
            n = 1
        elif de_transporte or md.get("un_local"):
            raise NoSeHace("falta cuántos vehículos tiene la actividad («Vehículos de la actividad», en «Módulos»): el formulario lo pregunta y "
                           "de ello salen los índices correctores.")
        else:
            n = 0  # sin un solo local no hay índice de pequeña dimensión que dependa de ello: como en blanco
    n = round(n)
    if de_transporte and n < 1:
        raise NoSeHace("una actividad de transporte tiene al menos un vehículo: corrige «Vehículos de la actividad», en «Módulos».")
    if n > 99:
        raise NoSeHace("el 131 admite 99 vehículos como mucho.")
    uno = (n == 1) == (transporte in ("un_vehiculo", "un_tractocamion"))
    if de_transporte and not uno and not a["epigrafe"].startswith("721.2"):  # el índice especial va por si es uno solo
        raise NoSeHace("en «Módulos», «Vehículos de la actividad» y «Transporte y mudanzas: vehículos» no dicen lo mismo (uno solo o varios).")
    return {13: str(n), 14: "X" if transporte == "tractocamiones" else " ", 15: "X" if transporte == "un_tractocamion" else " ",
            # la pregunta de la carga solo cuenta para el índice de pequeña dimensión, con un único vehículo
            16: ("2" if md.get("vehiculo") else "1") if n == 1 and not de_transporte else "0"}


def _municipio(a, poblacion, madrid_barcelona=False):
    """Nota 3 de la página DPA: el tramo de población del municipio. Los quioscos de prensa (659.4) y los taxis (721.2) tienen los suyos
    (su índice especial); el transporte no lo dice; las demás actividades, siempre (de él sale el índice de empresa de pequeña dimensión
    y el formulario no admite la pregunta sin contestar)."""
    from .modulos import _sin_pequeña, quiosco

    epigrafe = a["epigrafe"]
    if quiosco(a):
        if madrid_barcelona:
            return "1"
        tramos = ((2000, "5"), (5000, "4"), (100000, "3"), (float("inf"), "2"))
    elif epigrafe == "721.2":
        tramos = ((2000, "5"), (10000, "4"), (50000, "3"), (100000, "2"), (float("inf"), "1"))
    elif _sin_pequeña(a):
        return "0"
    else:
        tramos = ((2000, "1"), (5000, "2"), (float("inf"), "3"))
        if not poblacion:
            raise NoSeHace("falta la población del municipio («Habitantes del municipio», en «Módulos»): el formulario la pregunta siempre.")
    return next(c for tope, c in tramos if (poblacion or 0) <= tope) if poblacion else "0"


def m131(d, año, t, nif, apellidos, nombre, p, a, md, beneficio_anterior, opciones):
    """El 131 de estimación objetiva: página 1, la de la actividad (DPA, salvo sin ningún dato-base) y la de domiciliación (DID).
    Las horas de personal que pide la DPA salen de las unidades a 1 de enero con 1.800 horas al año (las del convenio, también 1.800):
    así la AEAT calcula las mismas unidades."""
    from .modulos import _asalariados, _llano, dias_de_antes, indice_temporada, por_signo
    from .trimestre import MINORACION

    p, marca, justificante = _complementaria("131", p, opciones)
    det = getattr(p, "detalle", None) or {}
    temporada = indice_temporada(md.get("temporada"))
    if "dias" in det and not det["dias"] and not temporada:
        raise NoSeHace(SIN_ACTIVIDAD)
    if temporada and dias_de_antes(md) > 180:
        raise NoSeHace(DIAS_DE_TEMPORADA)
    # de temporada, el trimestre que no abre también se declara (instrucción 4 del anexo II), pero sin la actividad: el formulario no
    # admite su página con cero días de ejercicio (PAR015) y, sin ella, tampoco la rebaja del art. 110.3.c
    sin_dias = bool(temporada) and "dias" in det and not det["dias"]
    paginas, problemas = {k["hoja"]: k for k in d["paginas"]}, []
    # el negativo se resta en los pagos siguientes del año («B»); el del 4.º trimestre ya no tiene dónde y va como negativa («N»)
    tipo = _tipo(p.get("15", 0), opciones, lambda u: "N" if t == 4 else "B")
    sin_datos = det.get("sin_datos")
    rebaja = next((str(i + 1) for i, (tope, _) in enumerate(MINORACION) if beneficio_anterior is not None and beneficio_anterior <= tope), "0")
    p1 = {6: tipo, 7: nif, 8: apellidos, 9: nombre, 10: str(año), 11: f"{t}T", 12: "X" if md.get("titular_discapacidad") else " ",
          35: "0", 56: rebaja if p.get("09") else "0", 61: "X" if p.get("12") else " ", 62: det.get("vivienda_antes", 0) if p.get("12") else 0,
          67: marca, 68: justificante}
    if sin_datos:
        p1 |= {36: p.get("03", 0)}
        if det.get("primeras_ventas"):  # la rebaja por la vivienda: con estos tres datos mira el formulario si se pasa del límite
            ventas, *dias = det["primeras_ventas"]
            p1 |= {38: ventas, 39: str(dias[0]), 40: str(dias[1])}
    elif not sin_dias:
        p1 |= {13: _epigrafe(a["epigrafe"]), 14: p.get("01", 0), 15: float(getattr(p, "pct", 0)), 16: p.get("02", 0)}
    casillas = {k: v for k, v in p.items() if re.fullmatch(r"\d{2}", k)}
    sale = [pagina(paginas["Pág. 1"], p1, casillas)]
    if not sin_datos and not sin_dias:
        enero = det.get("unidades") or {}
        cuenta = {_llano(k): float(str(v).replace(",", ".")) if isinstance(v, str) else v for k, v in enero.items()}
        asalariados = _asalariados(a)
        u = lambda m: cuenta.get(_llano(m["definicion"]), 0)  # noqa: E731
        # Los «datos de cumplimentación obligatoria» del formulario (sin ellos no importa el fichero): Ceuta y Melilla (aquí no se
        # calcula su deducción: «no»), un solo local, los vehículos y el municipio. Comprobado en ServaliDos el 22-dic-2026.
        dpa = {6: _epigrafe(a["epigrafe"]), 7: _auxiliar(a, "131"), 8: 0, 9: str(round(dias_de_antes(md))) if temporada else "0",
               10: str(int(inicio)) if (inicio := md.get("inicio") or (md["alta"].year if md.get("alta") else None)) and año - int(inicio) in (0, 1)
               else "0", 11: "2",
               12: "1" if md.get("un_local") else "2", **_vehiculos(a, md),
               17: _municipio(a, md.get("poblacion"), md.get("madrid_barcelona")), 18: "0", 19: " ", 20: " ", 21: " ", 22: 0}
        if asalariados:  # el de fabricación (o el único) en 23-26; el resto de personal (644.1, 2, 3 y 6) en 27-30
            for m, base in zip(asalariados, (23, 27)):
                horas = round(u(m) * HORAS)
                dpa |= {base: str(horas), base + 1: "0", base + 2: "0", base + 3: str(HORAS) if horas else "0"}
        for m in a["irpf"]:
            k = _llano(m["definicion"])
            if k == "personal no asalariado":  # horas trabajadas: el 50 % y la discapacidad los aplica el formulario
                horas, aviso = _sin_sueldo(md, cuenta, det.get("horas"))
                dpa |= {31 + i: str(h) for i, h in enumerate(horas)}
                if aviso:
                    problemas.append(f"131: {aviso}")
            elif k == "mesas":
                pares = md.get("mesas_capacidad") or []
                if len(pares) > 4:
                    raise NoSeHace("el 131 admite cuatro tamaños de mesa como mucho.")
                if not pares and temporada and u(m):
                    raise NoSeHace(MESAS_DE_TEMPORADA)
                if not pares:
                    if u(m) != int(u(m)):
                        problemas.append("131: las mesas no son un número entero: escribe en «Módulos» cuántas hay de cada capacidad.")
                    pares = [(int(u(m)), 4)]
                for i, (n, plazas) in enumerate(pares):
                    dpa |= {34 + 2 * i: str(plazas), 35 + 2 * i: str(n)}
        for i, (unidades, n) in enumerate(por_signo(a["irpf"][:7], cuenta)):  # en el orden de la Orden (Nota 8)
            dpa |= {42 + 2 * i: unidades, 43 + 2 * i: n}
        dpa |= {56: p.get("empleo", 0), 57: p.get("amortizacion", 0)}
        for nombre_indice, valor in det.get("indices") or ():
            campo = INDICES.get(nombre_indice, 61 if nombre_indice.startswith("Exceso") else 58)
            dpa[campo] = float(valor)
        dpa[65] = str(det.get("dias", 0))
        sale.append(pagina(paginas["DPA"], dpa))
    iban = ""
    if tipo == "U":
        iban = re.sub(r"\s", "", opciones.get("iban", "")).upper()
        if not iban_valido(iban):
            raise NoSeHace("Para domiciliar hace falta un IBAN bueno.")
    sale.append(pagina(paginas["DID"], {5: iban}))
    return sale, problemas


def _sin_negativos(modelo, m, contadores=()):
    """El 111 y el 115 no admiten importes negativos (un abono con retención sin nada más en el trimestre): no se hace el fichero."""
    if any(v < 0 for c, v in m.items() if c not in contadores):
        raise NoSeHace(f"sale negativo por un abono con retención y Hacienda no admite un {modelo} negativo: mira el aviso del trimestre")


def m111(d, año, t, nif, apellidos, nombre, m, opciones):
    _sin_negativos("111", m, ("01", "07"))
    m, marca, justificante = _complementaria("111", m, opciones)
    tipo = _tipo(m.get("30", 0), opciones, lambda u: "N")
    # el diseño no numera las casillas: van en el orden del formulario, del 01 (campo 12) al 30 (campo 41)
    por_n = {
        6: tipo,
        7: nif,
        8: apellidos,
        9: nombre,
        10: str(año),
        11: f"{t}T",
        42: marca,
        43: justificante,
        44: " ",
        45: _iban(opciones, tipo),
    }
    por_n |= {12 + i: m.get(f"{i + 1:02d}", 0) for i in range(30)}
    return [pagina(d["paginas"][1], por_n)]


def m115(d, año, t, nif, apellidos, nombre, m, opciones):
    _sin_negativos("115", m, ("01",))
    m, marca, justificante = _complementaria("115", m, opciones)
    tipo = _tipo(m.get("05", 0), opciones, lambda u: "N")
    por_n = {
        6: tipo,
        7: nif,
        8: apellidos,
        9: nombre,
        10: str(año),
        11: f"{t}T",
        17: marca,
        18: justificante,
        19: _iban(opciones, tipo),
    }
    por_n |= {
        12 + i: m.get(f"{i + 1:02d}", 0) for i in range(5)
    }  # el 05 lleva «[03] - [04]» en la descripción: por orden, no por corchete
    return [pagina(d["paginas"][1], por_n)]


def m309(d, año, t, nif, apellidos, nombre, m, opciones):
    """El IVA de las compras de quien no presenta el 303 (`no_periodica`): las líneas que llevan algo, con su porcentaje."""
    if m["24"] <= 0:
        raise NoSeHace("no sale a pagar, por un abono, y Hacienda no lo admite así: mira el aviso del trimestre")
    from . import no_periodica

    lineas = no_periodica.tipos(m)
    m, marca, justificante = _complementaria("309", m, opciones)
    tipo = _tipo(m["24"], opciones, lambda u: "N")
    por_n = {
        6: tipo,
        7: nif,
        8: apellidos,
        9: nombre,
        10: str(año),
        11: f"{t}T",
        16: m.situacion,
        17: no_periodica.HECHOS[m.hecho][0],
        59: marca,
        60: justificante,
        61: _iban(opciones, tipo),
    }
    return [pagina(d["paginas"][1], por_n, {**m, **lineas})]


def hacer(b, año, t, opciones=None):
    """{modelo: texto del fichero} del trimestre, y los problemas: [texto] de lo que no se ha podido hacer y por qué.
    `opciones`: {"domiciliar": bool, "devolver": bool, "iban": "ES…"}."""
    return _hacer(b, año, t, opciones)[:2]


def _hacer(b, año, t, opciones=None, p=None):
    """Lo de `hacer` y, detrás, si se ha llegado a mirar modelo por modelo: con la versión caducada o sin el nombre ante Hacienda no se
    mira nada, y lo que haya escrito de antes no se toca. Para corregir lo ya presentado (`rectificar.fichero`), `opciones` lleva «solo» (la clave
    de esa declaración) y «corrige». `p`: lo de `cuentas.preparar`, si ya está hecho (`preparado`)."""
    from .version import Caducada, comprobar

    try:
        comprobar()
    except Caducada as e:
        return {}, [str(e)], False
    from .cuentas import _declarante, preparar
    from .declaracion import productor
    from .atribucion import del_trimestre, llamarlo
    from .inicio import lleva_iva, mes_fuera
    from .no_periodica import HECHOS, con_lo_tardio
    from .version import VERSION

    opciones, sale, problemas = opciones or {}, {}, []
    p = p or preparar(b, año, t, devolver=True if opciones.get("devolver") else None)
    datos = p["datos"]

    def del_303(m):
        """Las opciones del 303: si el cálculo pide la devolución (su «73»: el último del año con la cuenta escrita en «Datos del año»,
        o cada mes en el registro de devolución mensual), el fichero va con esa cuenta; lo pedido al hacer el fichero manda."""
        if opciones.get("devolver") or not m.get("73") or not datos.get("devolucion"):
            return opciones
        return opciones | {"devolver": True, "iban": datos["devolucion"]}

    modulos_131 = None
    if p["actividad_modulos"]:  # estimación objetiva: el 131 en fichero; el 303 simplificado, aún no
        modulos_131 = p["actividad_modulos"]

    # los avisos de «Antes de presentar» no paran el fichero (puede que no toquen a ese modelo), pero se recuerdan: en la sede se ve
    # lo que lleva antes de presentarlo
    graves = sum(g == "antes" for g, _ in p["avisos"])
    declarante = _declarante(b)
    nif = declarante["nif"]
    sociedad, de_varios = bool(datos.get("sociedad")), bool(datos.get("atribucion"))
    try:
        apellidos, nombre = _nombre(declarante, sociedad or de_varios)
    except NoSeHace as e:
        return {}, [str(e)], False
    completo = f"{apellidos} {nombre}".strip()
    # con el IVA en declaración anual (`iva_anual`) no hay 303 hasta enero, y ese aún no se hace: su modelo no está aprobado
    sin_303 = año >= 2027 and bool(datos.get("anual"))
    version, desarrollo = VERSION, productor().get("nif", "")
    iva, irpf = p["modelos"][t - 1]
    a_hacer = []
    if modulos_131:
        extra = []

        def hacer_131(d):
            paginas, avisos = m131(d, año, t, nif, apellidos, nombre, irpf, modulos_131, datos["md"], datos.get("beneficio_anterior"), opciones)
            extra.extend(avisos)
            return paginas

        if de_varios:
            problemas.append("131: en una comunidad de bienes cada uno presenta el suyo, con su parte. Aquí no se prepara ese fichero.")
        else:
            a_hacer.append(("131", hacer_131))
        if datos.get("simplificado") and not datos["recargo"]:
            # en el régimen simplificado no se presenta el 390: el 303 del 4.º trimestre lleva el resumen del año
            resumen = resumen_exonerado(b, año, datos | {"epigrafe": datos["epigrafe"] or modulos_131["epigrafe"]}, extra) if t == 4 else None
            a_hacer.append(("303", lambda d: m303(d, año, t, nif, completo, iva, del_303(iva), (modulos_131, datos["md"], extra),
                                                  resumen=resumen)))
    elif sin_303:
        if t == 4:
            problemas.append("303: el modelo de la declaración anual del IVA aún no está aprobado, y aquí no se prepara su fichero.")
    elif not datos["sin_303"] and p.get("meses_303"):  # SII: un 303 por mes (los meses de antes de entrar, por trimestre)
        for periodo, meses, m in p["meses_303"]:
            if (meses[0] - 1) // 3 + 1 != t or mes_fuera(año, meses, p):
                continue
            sii = {"motivo": datos["sii_motivo"]} if meses[0] >= datos["mensual"] else None
            resumen = resumen_exonerado(b, año, datos, problemas, sii=True) if 12 in meses else None  # el último del año: lo que iría en el 390
            a_hacer.append((f"303:{periodo}", lambda d, m=m, periodo=periodo, meses=meses, sii=sii, resumen=resumen: m303(
                d, año, t, nif, completo, m, del_303(m), prorrata_cambio=datos.get("prorrata_cambio", ""), caja=p["caja"],
                periodo=periodo, sii=sii, meses=meses, resumen=resumen)))
    elif not datos["sin_303"] and (t in p["hecho"] or lleva_iva(año, t, p)):
        # quien lleva el SII porque quiere y quien solo alquila inmuebles urbanos tampoco presentan el 390: su resumen, en el 303 del 4.º trimestre
        sii = {"motivo": datos["sii_motivo"]} if datos["sii"] and datos["sii"] <= 3 * t else None
        resumen = resumen_exonerado(b, año, datos, problemas, sii=bool(sii)) if t == 4 and (sii or arrendador_urbano(datos)) else None
        a_hacer.append(("303", lambda d: m303(d, año, t, nif, completo, iva, del_303(iva), prorrata_cambio=datos.get("prorrata_cambio", ""),
                                              caja=p["caja"], sii=sii, resumen=resumen)))
    if de_varios:  # comunidad de bienes: el 130 de cada uno, con su NIF (y sin la cuenta de la comunidad, si se domicilia lo demás)
        def de_uno(d, x, m):
            if not nif_valido(x["nif"]):
                raise NoSeHace("falta su NIF, en «Quiénes la forman» («Datos del año»).")
            return m130(d, año, t, x["nif"], *_nombre(x, False, "en «Datos del año», en «Quiénes la forman»"), m, {"corrige": opciones.get("corrige")})

        a_hacer += [(f"130:{x['clave']}", lambda d, x=x, m=m: de_uno(d, x, m)) for x, m in del_trimestre(p, t)]
    elif not sociedad and not modulos_131 and not irpf.no_toca:  # hay quien no tiene que presentarlo (`pagos_130`)
        a_hacer.append(
            ("130", lambda d: m130(d, año, t, nif, apellidos, nombre, irpf, opciones))
        )
    # al corregir el de un trimestre presentado, también lo suyo que llegó después
    m309_ = con_lo_tardio(t, p["gastos"] + p["tardios"], datos)[0] if opciones.get("solo") else p["m309"]
    a_hacer += [(f"309:{m.hecho}", lambda d, m=m: m309(d, año, t, nif, apellidos, nombre, m, opciones)) for m in m309_]
    for n, m, _ in p["retenciones"]:
        if n.startswith("111"):
            a_hacer.append(
                (
                    "111",
                    lambda d, m=m: m111(d, año, t, nif, apellidos, nombre, m, opciones),
                )
            )
        elif n.startswith("115"):
            a_hacer.append(
                (
                    "115",
                    lambda d, m=m: m115(d, año, t, nif, apellidos, nombre, m, opciones),
                )
            )
    quienes = {x["clave"]: llamarlo(x) for x in p["participes"]} | {h: que for h, (_, que) in HECHOS.items()}
    for clave, hacer_paginas in a_hacer:
        if clave != opciones.get("solo", clave):
            continue
        modelo, periodo, quien = partes_clave(clave, t)
        try:
            d = diseño(modelo, año)
            sale[clave] = _cabecera(
                d, año, periodo, hacer_paginas(d), version, desarrollo
            )
        except NoSeHace as e:
            problemas.append(f"{modelo}{f' de {quienes[quien]}' if quien else '' if periodo == f'{t}T' else f' de {periodo}'}: {e}")
    if modulos_131:
        problemas += extra
    if opciones.get("solo"):
        return sale, problemas, True
    if sale and t in p["hecho"]:
        problemas.insert(0, f"El {t}T ya está presentado: estos ficheros son para comprobar, no para volver a presentarlo (si hay algo que corregir, "
                            "sale arriba, en «Corregir lo presentado»).")
    if graves and sale:
        problemas.insert(0, f"Hechos, pero hay {'1 aviso de «Antes de presentar»: míralo' if graves == 1 else f'{graves} avisos de «Antes de presentar»: míralos'} antes de presentar.")
    return sale, problemas, True


def partes_clave(clave, t):
    """(modelo, periodo, de qué) de la clave de un fichero: «303:05» es el 303 de mayo (SII; «303:1T», el de antes de entrar en él); «130:NIF», el
    de uno de los que forman una comunidad de bienes; «309:ue», el de una clase de compras (`no_periodica`); sin nada detrás, el del trimestre."""
    modelo, _, resto = clave.partition(":")
    mes = bool(re.fullmatch(r"\d\d|0A|[1-4]T", resto))
    return modelo, resto if mes else f"{t}T", "" if mes else resto


def escribir(b, año, t, opciones=None):
    """Escribe en `trimestres` los que se pueden hacer: [(modelo, fichero)], problemas. Si de una preparación anterior queda el fichero
    de un modelo que ahora no sale (ya no hay retenciones, cambió el régimen o no se puede hacer), se quita y se dice: se quedaría
    en la carpeta con datos viejos, listo para importarlo en la sede por error. Igual con el de una corrección que ya no toca."""
    from . import rectificar
    from .bandeja import carpeta_privada

    hechos, problemas, mirado = _hacer(b, año, t, opciones)
    salida = b.carpeta / "trimestres"
    carpeta_privada(salida)
    sale = []
    for clave, texto in hechos.items():
        modelo, periodo, quien = partes_clave(clave, t)
        f = salida / f"{año}_{periodo}_{modelo}{f'_{quien}' if quien else ''}.txt"
        privado.sustituir(f, texto.encode("iso-8859-15"))
        sale.append((clave, f))
    if mirado:
        periodos = [f"{t}T", *(f"{m:02d}" for m in range(3 * t - 2, 3 * t + 1))]  # el trimestre y, con el SII, sus tres meses
        posibles = {salida / f"{año}_{p}_{modelo}.txt" for p in periodos for modelo in ("303", "130", "131", "111", "115")}
        posibles |= {*salida.glob(f"{año}_{t}T_130_*.txt"), *salida.glob(f"{año}_{t}T_309_*.txt")}  # los de cada uno de una comunidad de bienes; los de cada clase de compra
        problemas += _quitar_viejos((posibles | rectificar.de_mas(b, año, t)) - {f for _, f in sale})
    return sale, problemas


def _quitar_viejos(ficheros):
    """Quita los ficheros para la sede que quedaron de una preparación anterior y ya no corresponden; devuelve con qué decirlo."""
    quitados = []
    for f in sorted(ficheros):
        if f.is_file():
            f.unlink()
            quitados.append(f.name)
    if not quitados:
        return []
    return [f"Se {'ha' if len(quitados) == 1 else 'han'} quitado de la carpeta {', '.join(quitados)}, de una preparación anterior: con lo que "
            "hay ahora no se puede hacer o no hay que presentarlo."]


def validar(texto, modelo, año, periodo, abrir=None):
    """Lo manda al servicio de validación de la AEAT («ServaliDos», entorno de pruebas; no pide certificado ni presenta). Devuelve
    (bien, PDF del borrador o None, [avisos o errores]). Abre los días laborables de 8 a 15 h. `abrir`: para las pruebas, en lugar de la red.
    Especificación: «Especificaciones de los servicios de Presentación Directa, Consulta de Declaraciones Presentadas y Validación de
    Impresión», versión 30, apartado 4.2."""
    import base64
    from urllib.request import Request, urlopen

    fic = texto.replace("\r", "").replace("\n", "").replace("\t", "")
    cuerpo = json.dumps({"MODELO": modelo, "EJERCICIO": str(año), "PERIODO": periodo, "IDI": "ES", "F01": fic}, ensure_ascii=False)
    pedido = Request(VALIDAR, data=cuerpo.encode("utf-8"), headers={"Content-Type": "application/json;charset=UTF-8"})
    with (abrir or urlopen)(pedido, timeout=90) as r:
        crudo = r.read()
    try:
        d = json.loads(crudo.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False, None, [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", crudo.decode("iso-8859-15", errors="replace"))).strip()[:2000]]
    r = d.get("RESPUESTA") or d.get("respuesta") or {}
    pdf = r.get("PDF") or r.get("pdf")
    if pdf:
        return True, base64.b64decode("".join(pdf)), list(r.get("AVISOS") or r.get("avisos") or [])
    return False, None, list(r.get("errores") or r.get("ERRORES") or ["La AEAT no ha devuelto ni el borrador ni errores."])


def leer(texto, modelo, año):
    """Lo contrario de `hacer`: {(página, número de campo): texto} y {casilla: importe} de un fichero. Para comprobar lo hecho. De una casilla
    que sale varias veces en el diseño (las líneas de la prorrata, la 84 de los territorios forales) vale la primera que lleve algo."""
    d = diseño(modelo, año)
    cuerpo = texto[328:-18]
    campos, casillas = {}, {}
    for p in d["paginas"][1:]:
        ident = p["campos"][0]["contenido"], p["campos"][2]["contenido"]
        marca = "<T" + modelo + re.search(r'"([^"]*)"', ident[1])[1] if re.search(r'"([^"]*)"', ident[1]) else None
        i = cuerpo.find(marca) if marca else -1
        if i < 0:
            continue
        for c in p["campos"]:
            pos, lon = int(c["pos"]) - 1, int(c["lon"])
            v = cuerpo[i + pos: i + pos + lon]
            campos[p["hoja"], c["n"]] = v
            if c["casilla"] and c["tipo"].strip() in ("Num", "N") and "decimal" in (c["contenido"] + c["desc"]).lower():
                casillas[c["casilla"]] = casillas.get(c["casilla"]) or (-1 if v.startswith("N") else 1) * int(v.lstrip("N") or 0) / 100
    return campos, casillas


# ---------------------------------------------------------------- el 390, resumen anual del IVA
# Régimen general en territorio común: páginas 1 a 4, 6 y 7. La 5 (régimen simplificado) y la 8 (sectores diferenciados) no se hacen:
# quien solo está en el simplificado no presenta el 390, y lo demás el programa no lo lleva.


def resumen_exonerado(b, año, datos, problemas, sii=False):
    """Lo que da en la página 04 de su último 303 quien no presenta el 390: {"actividad": clave, "epigrafe", "terceros": si presenta el
    347, "volumen": casillas del volumen de operaciones del año}. En el régimen simplificado el volumen son las ventas del año (casilla
    86): si no están escritas, se avisa en `problemas`. Con el SII tampoco se presenta el 347."""
    from .cuentas import anual

    a = anual(b, año)
    v, p = a["390"], a["preparado"]
    _, clave, epigrafe = datos_actividad(datos)
    if p["datos"]["simplificado"]:
        ventas = round(sum(x["base"] for x in p["ingresos"] if not x.get("no_habitual")), 2)
        volumen = {"86": ventas, "88": ventas}
        if not ventas:
            problemas.append("303: quien está en el régimen simplificado no presenta el 390 y da en el 303 del 4.º trimestre el volumen de "
                             "operaciones del año (casilla 86): no hay ventas escritas en «Ingresos»; escríbelas o rellénalo en el formulario.")
    else:
        volumen = {"80": v.get("99", 0), "81": v.get("653", 0), "93": v.get("103", 0), "94": v.get("104", 0), "83": v.get("105", 0),
                   "84": v.get("110", 0), "125": v.get("125", 0), "126": v.get("126", 0), "79": v.get("106", 0), "99": v.get("107", 0), "88": v.get("108", 0)}
    return {"actividad": clave, "epigrafe": epigrafe, "terceros": bool(a["347"]) and not sii, "volumen": volumen}


def datos_actividad(datos):
    """(nombre, clave, epígrafe) de la actividad para los «datos estadísticos» del 390 y para el 303 de quien no lo presenta: la clave es la
    de los libros registro (A01 arrendamiento, A03 empresarial, A05 profesional…; instrucciones del 390, apartado 3)."""
    from .apuntes import ACTIVIDADES
    from .libros import EPIGRAFES, actividad

    clave = actividad(datos["epigrafe"], datos["actividad"])[0]
    nombre = next((n for c, n in EPIGRAFES.get(datos["epigrafe"], []) if c == clave), "") or ACTIVIDADES.get(clave, "")
    return nombre, clave, _epigrafe(datos["epigrafe"])


def arrendador_urbano(datos):
    """Solo alquila inmuebles urbanos: como quien está en el régimen simplificado, no presenta el 390 y da el resumen del año en el 303
    del último trimestre (art. 1.2 de la Orden EHA/3111/2009; instrucciones del 390, «Quedan exonerados»). El 862 es el alquiler de
    fincas rústicas, que sí lo presenta."""
    _, clave, epigrafe = datos_actividad(datos)
    return clave == "A01" and not epigrafe.startswith("862")


def m390(d, año, nif, apellidos, nombre, m, quien):
    """Las páginas del 390. `m`: las casillas de `anual.modelo_390`. `quien`: {"actividad": su nombre, "clave": «A03»…, "epigrafe",
    "caja": (acogido, destinatario), "terceros": si presenta el 347, "representante": (nombre, NIF) del de una sociedad o una comunidad de bienes ("de_varios"), "cnae": el de la
    actividad, para el apartado de prorratas, "sustituye": el número de justificante del que se presentó antes, si es un sustitutivo (`sustitutivas`)}."""
    p = {x["hoja"]: x for x in d["paginas"]}
    conocidas = {c["casilla"]: c for x in d["paginas"][1:] for c in x["campos"] if c["casilla"]}
    casillas = {k: v for k, v in m.items() if re.fullmatch(r"\d+", k)}
    for k, v in casillas.items():  # las de tipos que ya no existen (2, 5 y 7,5 %) van a cero: nota 2 del diseño
        if abs(v) > 0.005 and (k not in conocidas or "nota 2" in conocidas[k]["contenido"].lower()):
            raise NoSeHace(f"la casilla {k} ({v:.2f}) no tiene sitio en el 390 de {año}.")
    # las que el diseño repite van por su campo, no por la casilla: la 84 sale otra vez en el apartado 8 (tributación en varios
    # territorios, que aquí va vacío) y las de la prorrata, una vez por cada una de las cinco actividades
    sueltas = {k: casillas.pop(k, 0) for k in ("84", "115", "116")}
    caja, destinatario = quien.get("caja") or (False, False)
    p1 = {7: nif, 8: apellidos, 9: nombre, 10: str(año), 12: "0", 13: "0", 15: "0", 16: "0", 17: "0", 19: "2", 20: "1" if caja else "2",
          21: "1" if destinatario else "2", 22: "2", 26: quien["actividad"], 27: quien["clave"], 28: quien["epigrafe"],
          44: "1" if quien.get("terceros") else "0"}
    if quien.get("representante"):  # el de una comunidad de bienes va con los de las personas físicas (campos 47 y 48)
        p1 |= {48: quien["representante"][0], 47: quien["representante"][1]} if quien.get("de_varios") else {59: quien["representante"][0], 60: quien["representante"][1]}
    if quien.get("sustituye"):
        p1 |= {23: "1", 25: quien["sustituye"]}
    p7 = {}
    if getattr(m, "prorrata", None):  # apartado 12: una sola actividad
        tipo, pct = m.prorrata
        p7 = {17: quien["actividad"], 18: quien.get("cnae", ""), 19: sueltas["115"], 20: sueltas["116"], 21: tipo, 22: float(pct)}
    return [pagina(p["Pág. 1"], p1), *(pagina(p[h], None, casillas) for h in ("Pág. 2", "Pág. 2 bis", "Pág. 3", "Pág. 4")),
            pagina(p["Pág. 6"], {7: sueltas["84"]}, casillas), pagina(p["Pág. 7"], p7, casillas)]


def hacer_anual(b, año, opciones=None):
    """El fichero del 390 del año: (texto o None, problemas). `opciones`: {"devolver": en el último 303 se pidió la devolución, "sustituye": el
    número de justificante del que se presentó antes, si es uno sustitutivo}. Sin 390 que presentar (recargo de equivalencia, régimen
    simplificado, SII, solo alquiler de inmuebles urbanos) no hay fichero, y se dice."""
    return _hacer_anual(b, año, opciones)[:2]


def _hacer_anual(b, año, opciones=None, a=None):
    """Lo de `hacer_anual` y, detrás, si se ha llegado a mirar (como `_hacer`). `a`: lo de `cuentas.anual`, si ya está hecho."""
    from .version import VERSION, Caducada, comprobar

    try:
        comprobar()
    except Caducada as e:
        return None, [str(e)], False
    from .cuentas import _declarante, anual, por_el_sii
    from .declaracion import productor
    from .inicio import por_marcar

    opciones, problemas = opciones or {}, []
    try:
        a = a or anual(b, año, devolver=bool(opciones.get("devolver")))
        p = a["preparado"]
        datos = p["datos"]
        if por_el_sii(datos) and not datos.get("sin_ultimo_303"):  # si cerró antes de su último 303 del año, sí (`cuentas.toca_390`)
            raise NoSeHace("con el SII no se presenta (art. 71.7 del Reglamento del IVA): el resumen del año va en el 303 "
                           f"{'de diciembre' if p['meses_303'] else 'del 4.º trimestre'}.")
        if por_el_sii(datos) and p["meses_303"]:
            raise NoSeHace("el de quien ha cerrado presentando un 303 cada mes no se prepara aquí: hazlo en la sede.")
        if datos["recargo"]:
            raise NoSeHace("en recargo de equivalencia no se presenta.")
        if datos["exento"] or datos["agricola"]:
            raise NoSeHace("quien solo hace operaciones exentas no lo presenta." if datos["exento"] else
                           "en el régimen de la agricultura, la ganadería y la pesca no se presenta.")
        if datos["simplificado"]:
            raise NoSeHace("en el régimen simplificado con declaraciones trimestrales no se presenta: el resumen del año va en el 303 del "
                           "4.º trimestre.")
        if arrendador_urbano(datos) and not datos.get("sin_ultimo_303"):
            raise NoSeHace("quien solo alquila inmuebles urbanos no lo presenta: el resumen del año va en el 303 del 4.º trimestre.")
        if año >= 2027 and datos.get("anual"):
            raise NoSeHace("con el IVA en declaración anual aún no se sabe si habrá que presentarlo (falta la Orden que lo diga), y aquí no se prepara su fichero.")
        declarante, sociedad, de_varios = _declarante(b), bool(datos.get("sociedad")), bool(datos.get("atribucion"))
        try:
            apellidos, nombre = _nombre(declarante, sociedad or de_varios)
        except NoSeHace as e:
            return None, [f"390: {e}"], False
        actividad, clave, epigrafe = datos_actividad(datos)
        m, caja = a["390"], p["caja"]
        quien = {"actividad": actividad, "clave": clave, "epigrafe": epigrafe, "terceros": bool(a["347"]),
                 "caja": (bool(caja and caja["propio"]), bool(caja and caja["destinatario"])),
                 "cnae": declarante.get("cnae") or str((b.hoja(año).get("deposito") or {}).get("cnae") or ""), "sustituye": opciones.get("sustituye") or ""}
        representante = (declarante.get("representante", "").strip(), declarante.get("nif_representante", "").strip())
        if (sociedad or de_varios) and all(representante):
            quien |= {"representante": representante, "de_varios": de_varios}
        elif sociedad or de_varios:
            problemas.append(f"390: en una {'sociedad' if sociedad else 'comunidad de bienes'} van los datos de su representante{' legal' if sociedad else ''} (apartado 4); "
                             "escríbelos en «Año», en «Quién declara», o en el formulario de la sede.")
        if getattr(m, "prorrata", None) and not re.fullmatch(r"\d{4}", quien["cnae"]):
            # sin él la sede no importa el fichero («el código CNAE es obligatorio para todas las prorratas»)
            raise NoSeHace("con prorrata, el apartado 12 lleva el código CNAE de la actividad (4 cifras): escríbelo en «Año», en «Quién declara».")
        d = diseño("390", año)
        texto = _cabecera(d, año, "0A", m390(d, año, declarante["nif"], apellidos, nombre, m, quien), VERSION, productor().get("nif", ""))
    except NoSeHace as e:
        return None, [f"390: {e}"], True
    if any(q < 4 for q in por_marcar(año, p)):  # el 4.º se presenta a la vez
        problemas.insert(0, "390: hay trimestres sin marcar como presentados; el resumen del año se presenta cuando los cuatro 303 lo están.")
    graves = sum(g == "antes" for g, _ in a["graves"])
    if graves:
        problemas.insert(0, f"390 hecho, pero hay {'1 aviso de «Antes de presentar»: míralo' if graves == 1 else f'{graves} avisos de «Antes de presentar»: míralos'} antes.")
    return texto, problemas, True


def escribir_anual(b, año, opciones=None):
    """Escribe en `trimestres` el 390 del año si se puede: (fichero o None, problemas)."""
    from .bandeja import carpeta_privada
    from .sustitutivas import ruta

    texto, problemas, mirado = _hacer_anual(b, año, opciones)
    f = ruta(b, año, "390") if (opciones or {}).get("sustituye") else b.carpeta / "trimestres" / f"{año}_0A_390.txt"
    if texto is None:  # el de una preparación anterior no se queda: ya no corresponde
        return None, problemas + (_quitar_viejos({f}) if mirado else [])
    carpeta_privada(f.parent)
    privado.sustituir(f, texto.encode("iso-8859-15"))
    return f, problemas
