"""Los ficheros del 190 (lo pagado y retenido a trabajadores y profesionales) y del 180 (el alquiler del local) para la sede de Hacienda, y los
datos de cada perceptor que no salen de las facturas ni de los sueldos: los escribe una persona en «Año». Se guardan con su año, y el
siguiente empieza con ellos (menos los importes): cambiarlos después no cambia lo que se declaró antes.

Diseños de registro de la AEAT: el 190 de 2026 (anexo II de la Orden EHA/3127/2009, con los cambios hasta la Orden HAC/1310/2026) y el
180 (el de 2023, que es el que sigue en la sede). Registros de 500 posiciones, uno detrás de otro sin nada en medio: el de tipo 1, quien
declara; los de tipo 2, uno por perceptor, clave y subclave. Comprobado con dos 190 que Hacienda admitió: rehechos aquí, salen iguales
byte a byte (`medicion.anuales`). ServaliDos (`ficheros_aeat.validar`) imprime el borrador de los tres informativos, y con todas las casillas
llenas cada dato sale en la suya (22-dic-2026), pero no comprueba nada de ellos: eso lo hace la sede al importarlos.

No los hace todo (y lo dice la ayuda): los pagos en especie, las dietas y rentas exentas (clave L), las pensiones y prestaciones, los
atrasos y los reintegros de otros años y los perceptores de menos de 14 años se completan en la sede.

Varios locales del mismo dueño: en el 180 va un registro por cada uno, con su parte de lo pagado, y el dueño cuenta tantas veces como registros
tiene (preguntas frecuentes del 180 de la AEAT). Cuántos son y lo pagado por los demás lo dice una persona; el primero lleva el resto (`por_local`).
Lo de los demás se guarda con su número delante («2.catastral»)."""
import json
import re
from functools import lru_cache
from pathlib import Path

from .anual import _letras, errores_declarante, identifica, nombre_oficial, nueve_cifras
from .importes import cantidad, centimos, nif_valido, solo_codigo, solo_codigo_nif
from .terceros import PROVINCIAS

PROVINCIAS_190 = PROVINCIAS | {"53": "Isla de La Palma"}  # el 190 y el 180 la piden aparte de Santa Cruz de Tenerife; el 347, no
CLAVES = {
    "A00": "Sueldo de un empleado",
    "E01": "Administrador o consejero, en el régimen general de la Seguridad Social",
    "E02": "Administrador en el régimen general, de una empresa que factura menos de 100.000 €",
    "E03": "Administrador autónomo, de una empresa que factura menos de 100.000 €",
    "E04": "Administrador o consejero, en los demás casos",
    "F02": "Cursos, conferencias y seminarios",
    "G01": "Profesional (retención del 15 %)",
    "G02": "Recaudador municipal, mediador de seguros con auxiliares o delegado de Loterías",
    "G03": "Profesional que empieza: el primer año y los dos siguientes (7 %)",
    "G04": "Artista con la retención reducida (art. 95.1.d del Reglamento)",
    "G05": "Propiedad intelectual, retención general",
    "G06": "Propiedad intelectual, retención reducida",
    "G07": "Anticipo de derechos de autor de varios años",
    "G08": "Derechos de imagen, si es un profesional",
    "H01": "Agricultor o ganadero (2 %)",
    "H02": "Engorde de porcino o avicultura (1 %)",
    "H03": "Actividad forestal (2 %)",
    "H04": "Autónomo en módulos: transporte, albañilería, fontanería… (1 %)",
    "I01": "Derechos de imagen, si no es un profesional",
    "I02": "Propiedad intelectual, si no es de un profesional ni como trabajo",
    "I03": "Alquiler de maquinaria o de un negocio, asistencia técnica",
}
SITUACIONES = {
    "1": "Soltero, viudo, divorciado o separado, con hijos que viven solo con él o ella",
    "2": "Casado, y su cónyuge no gana más de 1.500 € al año",
    "3": "Cualquier otra, o no lo ha querido decir",
}
CONTRATOS = {"1": "Indefinido, o de un año o más", "2": "De menos de un año", "3": "Relación especial dependiente", "4": "Por jornales o peonadas"}
DISCAPACIDADES = {"": "No, o de menos del 33 %", "1": "Del 33 al 64 %", "2": "Del 33 al 64 %, con ayuda de otra persona o movilidad reducida", "3": "Del 65 % o más"}
SI = {"": "No", "1": "Sí"}
INMUEBLES = {"1": "Con referencia catastral, en territorio común", "2": "Con referencia catastral, en el País Vasco", "3": "Con referencia catastral, en Navarra",
             "4": "Sin referencia catastral"}
CEUTA = {"": "No", "1": "Ceuta o Melilla", "2": "Isla de La Palma"}
LOCALES = {"": "Uno", "2": "Dos", "3": "Tres", "4": "Cuatro", "5": "Cinco"}

# Lo que se escribe de cada uno: (dato, qué es, cómo se llama, para quién, si va plegado en la pantalla). «Para quién», por el principio de
# su clave y subclave en el 190 («A00», «E01»…), o «180». Los números de personas son los que se contaron para calcular la retención
TODOS, TRABAJO, DEL_190, LOCAL = ("",), ("A",), ("A", "E", "F", "G", "H", "I"), ("180",)
OTRO_LOCAL = ("otro local",)  # solo del segundo local en adelante
CAMPOS = (
    ("nombre", "texto", "Apellidos y nombre, en ese orden (o el nombre de la empresa)", TODOS, False),
    ("provincia", PROVINCIAS_190, "Provincia donde vive o tiene su domicilio", TODOS, False),
    ("clave", CLAVES, "Por qué se le paga (la clave del 190)", DEL_190, False),
    ("nace", "año", "Año de nacimiento", TRABAJO, False),
    ("situacion", SITUACIONES, "Situación familiar", TRABAJO, False),
    ("conyuge", "nif", "NIF de su cónyuge", TRABAJO, False),
    ("contrato", CONTRATOS, "Contrato", TRABAJO, False),
    ("hijos_medias", "años", "Hijos que cuentan a medias con el otro progenitor: año de nacimiento de cada uno (como «2015, 2019»)", TRABAJO, False),
    ("hijos_enteros", "años", "Hijos que solo cuenta él o ella: año de nacimiento de cada uno", TRABAJO, False),
    ("gastos", "importe", "Seguridad Social descontada de sus nóminas en el año", ("A", "E01", "E02"), False),
    ("it", "importe", "De lo pagado en el año, lo cobrado por estar de baja (incapacidad laboral)", TRABAJO, True),
    ("it_retencion", "importe", "…y lo retenido de esa parte", TRABAJO, True),
    ("discapacidad", DISCAPACIDADES, "Discapacidad", TRABAJO, True),
    ("movilidad", SI, "Estaba en paro y se mudó de municipio para este empleo (movilidad geográfica)", TRABAJO, True),
    ("vivienda", SI, "Se le retiene menos por el préstamo de su vivienda, comprada antes de 2013", TRABAJO, True),
    ("mayores", "cifras", "Padres o abuelos a su cargo de menos de 75 años: cuántos", TRABAJO, True),
    ("mayores_enteros", "cifras", "…de ellos, los que solo cuenta él o ella", TRABAJO, True),
    ("mayores75", "cifras", "Padres o abuelos a su cargo de 75 años o más: cuántos", TRABAJO, True),
    ("mayores75_enteros", "cifras", "…de ellos, los que solo cuenta él o ella", TRABAJO, True),
    ("hijos33", "cifras", "Hijos con discapacidad del 33 al 64 %: cuántos", TRABAJO, True),
    ("hijos33_enteros", "cifras", "…de ellos, los que solo cuenta él o ella", TRABAJO, True),
    ("hijos33_ayuda", "cifras", "…de ellos, los que necesitan ayuda de otra persona o tienen movilidad reducida", TRABAJO, True),
    ("hijos33_ayuda_enteros", "cifras", "…y de estos, los que solo cuenta él o ella", TRABAJO, True),
    ("hijos65", "cifras", "Hijos con discapacidad del 65 % o más: cuántos", TRABAJO, True),
    ("hijos65_enteros", "cifras", "…de ellos, los que solo cuenta él o ella", TRABAJO, True),
    ("mayores33", "cifras", "Padres o abuelos con discapacidad del 33 al 64 %: cuántos", TRABAJO, True),
    ("mayores33_enteros", "cifras", "…de ellos, los que solo cuenta él o ella", TRABAJO, True),
    ("mayores33_ayuda", "cifras", "…de ellos, los que necesitan ayuda de otra persona o tienen movilidad reducida", TRABAJO, True),
    ("mayores33_ayuda_enteros", "cifras", "…y de estos, los que solo cuenta él o ella", TRABAJO, True),
    ("mayores65", "cifras", "Padres o abuelos con discapacidad del 65 % o más: cuántos", TRABAJO, True),
    ("mayores65_enteros", "cifras", "…de ellos, los que solo cuenta él o ella", TRABAJO, True),
    ("compensatoria", "importe", "Pensión compensatoria a su cónyuge en el año, por decisión de un juez", TRABAJO, True),
    ("alimentos", "importe", "Anualidades por alimentos a sus hijos en el año, por decisión de un juez", TRABAJO, True),
    ("reducciones", "importe", "Reducciones aplicadas en el año (rendimientos de varios años o irregulares)", DEL_190, True),
    ("ceuta", CEUTA, "Rentas con la deducción de Ceuta, Melilla o La Palma", DEL_190, True),
    ("locales", LOCALES, "Cuántos locales tuyos son de este dueño", LOCAL, False),
    ("pagado", "importe", "De lo pagado en el año, sin IVA, lo de este local (si no se puede separar, 0)", OTRO_LOCAL, False),
    ("inmueble", INMUEBLES, "El local", LOCAL, False),
    ("catastral", "texto", "Referencia catastral del local (20 letras y números; está en el recibo del IBI)", LOCAL, False),
    ("via_tipo", "via", "Tipo de vía (calle, avinguda, praza…)", LOCAL, False),
    ("via", "texto", "Nombre de la vía", LOCAL, False),
    ("numero", "texto", "Número (o «km 12»; en blanco, sin número)", LOCAL, False),
    ("local_provincia", PROVINCIAS_190, "Provincia del local", LOCAL, False),
    ("municipio", "municipio", "Municipio del local", LOCAL, False),
    ("cp", "cifras", "Código postal del local", LOCAL, False),
    ("planta", "texto", "Planta", LOCAL, True),
    ("puerta", "texto", "Puerta", LOCAL, True),
    ("escalera", "texto", "Escalera", LOCAL, True),
    ("portal", "texto", "Portal", LOCAL, True),
    ("bloque", "texto", "Bloque", LOCAL, True),
    ("calificador", "texto", "Lo que sigue al número (BIS, DUP…)", LOCAL, True),
    ("complemento", "texto", "Complemento (polígono, centro comercial, local…)", LOCAL, True),
    ("localidad", "texto", "Localidad, si no se llama como el municipio", LOCAL, True),
)
DEL_AÑO = {"pagado", "gastos", "it", "it_retencion", "compensatoria", "alimentos", "reducciones"}  # lo que no vale para el año siguiente
_QUE = {c[0]: c[1] for c in CAMPOS}
DEL_LOCAL = [c[0] for c in CAMPOS if c[3] in (LOCAL, OTRO_LOCAL) and c[0] != "locales"]
_QUE |= {f"{n}.{k}": _QUE[k] for n in LOCALES if n for k in DEL_LOCAL}
# posición de los que van contados tal cual en el registro del 190: (desde, hasta) del total y, a continuación, de los contados enteros
CONTADOS = {"mayores": (241, 241), "mayores_enteros": (242, 242), "mayores75": (243, 243), "mayores75_enteros": (244, 244),
            "hijos33": (229, 230), "hijos33_enteros": (231, 232), "hijos33_ayuda": (233, 234), "hijos33_ayuda_enteros": (235, 236),
            "hijos65": (237, 238), "hijos65_enteros": (239, 240),
            "mayores33": (245, 245), "mayores33_enteros": (246, 246), "mayores33_ayuda": (247, 247), "mayores33_ayuda_enteros": (248, 248),
            "mayores65": (249, 249), "mayores65_enteros": (250, 250)}
# las abreviaturas corrientes de un tipo de vía que no son su código del INE (ese ya vale: «AVDA», «CTRA»)
ABREVIADAS = {"C": "CALLE", "CL": "CALLE", "CLL": "CALLE", "AV": "AVENIDA", "AVD": "AVENIDA", "PZA": "PLAZA", "PZ": "PLAZA", "PL": "PLAZA", "PLZA": "PLAZA", "CRTA": "CARRETERA",
              "PSO": "PASEO", "PO": "PASEO", "PS": "PASEO", "PJE": "PASAJE", "RDA": "RONDA", "CNO": "CAMINO", "CAM": "CAMINO", "CJON": "CALLEJON", "TRV": "TRAVESIA",
              "GLTA": "GLORIETA", "POL": "POLIGONO", "BO": "BARRIO", "BLVD": "BULEVAR", "GV": "GRAN VIA"}
HASTA_190 = {2024: 388, 2025: 394}  # hasta dónde llegaban las casillas del registro de cada año; desde 2026, hasta la 407


@lru_cache(maxsize=1)
def domicilios():
    """{"vias": {nombre: código del INE}, "municipios": {provincia: {código del INE: nombre}}} (`scripts/domicilios.py`)."""
    return json.loads((Path(__file__).parent / "datos" / "domicilios.json").read_text(encoding="utf-8"))


def limpiar(crudo):
    """Lo que llega de la pantalla de un perceptor: solo los datos que hay, como texto; lo que no es una de las opciones, fuera."""
    sale = {}
    for k, v in crudo.items():
        v = " ".join(str(v if v is not None else "").split())[:120]
        if k in _QUE and v and not (isinstance(_QUE[k], dict) and v not in _QUE[k]):
            sale[k] = solo_codigo_nif(v) if _QUE[k] == "nif" else solo_codigo(v)[:20] if k.endswith("catastral") else v
    return sale


def escrito(guardado, nif, año):
    """{dato: valor} de ese NIF para ese año: lo suyo o, si no hay nada, lo del último año anterior (o del primero que haya) sin sus
    importes. `guardado`: {nif: {«2026»: {dato: valor}}}."""
    años = guardado.get(nif) or {}
    if str(año) in años:
        return dict(años[str(año)])
    de = max((a for a in años if int(a) < año), default=min(años, default=None))
    return {k: v for k, v in años[de].items() if k.split(".")[-1] not in DEL_AÑO} if de else {}


def _locales(d):
    return int(d["locales"]) if d.get("locales") in LOCALES and d["locales"] else 1


def _del_local(d, n):
    """Lo escrito del local `n` (desde 2), con los nombres de siempre y lo que es de su dueño."""
    return {k: d[k] for k in ("nombre", "provincia") if k in d} | {k: d[f"{n}.{k}"] for k in DEL_LOCAL if f"{n}.{k}" in d}


def por_local(filas):
    """Las filas del año (con su «escrito»), con una por local en el 180 de quien alquila varios: «local», cuál es. Lo retenido se reparte como lo
    pagado, y el primero se queda con el resto, así que juntas suman lo mismo."""
    sale = []
    for f in filas:
        if f["modelo"] != "180" or (cuantos := _locales(f["escrito"])) == 1:
            sale.append(f)
            continue
        otras = []
        for n in range(2, cuantos + 1):
            d = _del_local(f["escrito"], n)
            importe = cantidad(d.get("pagado")) or 0
            otras.append(f | {"local": n, "escrito": d, "importe": importe, "retencion": centimos(f["retencion"] * importe / f["importe"]) if f["importe"] else 0, "lineas": [],
                              "ya": [x for x in [f["escrito"].get("catastral"), *(o["escrito"].get("catastral") for o in otras)] if x]})
        sale.append(f | {"local": 1, "importe": round(f["importe"] - sum(o["importe"] for o in otras), 2), "retencion": round(f["retencion"] - sum(o["retencion"] for o in otras), 2),
                         "de_mas": sum(o["importe"] for o in otras) > max(f["importe"], 0)})
        sale += otras
    return sale


def llamarlo(f):
    """El nombre de un perceptor y, si se le alquilan varios locales, cuál es."""
    return (f.get("escrito", {}).get("nombre") or f["nombre"] or f["nif"]) + (f" (local {f['local']})" if f.get("local") else "")


def juntar(guardado, llegan, año):
    """Lo guardado, con lo que llega de la pantalla de ese año ({nif: {dato: valor}}, solo de quien se ha tocado)."""
    todos = {nif: dict(x) for nif, x in guardado.items()}
    for nif, crudo in llegan.items():
        nif, d = solo_codigo_nif(nif), limpiar(crudo)
        if nif and d != escrito(guardado, nif, año):
            todos.setdefault(nif, {})[str(año)] = d
    return todos


def elegidas(guardado, año):
    """{nif: la clave del 190 que ha elegido una persona}, para `retenciones.resumen_anual`."""
    return {nif: clave for nif in guardado if (clave := escrito(guardado, nif, año).get("clave"))}


def cual(f):
    """La clave y la subclave de una fila del 190 («A00»), o «180»."""
    return "180" if f["modelo"] == "180" else f["clave"] + f["subclave"]


def es_para(f, para):
    return cual(f).startswith(tuple(para))


def _años(v):
    """«2015, 2019» → [2015, 2019]; None si algo no es un año."""
    sale = [x for x in re.split(r"[\s,;y]+", str(v or "")) if x]
    return sorted(int(x) for x in sale) if all(re.fullmatch(r"(19|20)\d\d", x, re.ASCII) for x in sale) else None


def _hijos(d, año):
    """[(año de nacimiento, si cuenta entero)] de los que dan derecho al mínimo por descendientes, del mayor al menor: de menos de 25 años a
    31 de diciembre, salvo que se diga que alguno tiene una discapacidad (entonces cuentan a cualquier edad, art. 58 de la Ley del IRPF)."""
    todos = [(a, False) for a in _años(d.get("hijos_medias")) or ()] + [(a, True) for a in _años(d.get("hijos_enteros")) or ()]
    alguno = any((d.get(k) or "0").strip("0") for k in ("hijos33", "hijos65"))
    return sorted(x for x in todos if año - x[0] < 25 or alguno)


def catastral_buena(ref):
    """Si es una referencia catastral con sus dos letras de control bien (las dos últimas; se calculan con cada mitad y el número del local)."""
    r, letras, pesos = solo_codigo(ref), "MQWERTYUIOPASDFGHJKLBZX", (13, 15, 12, 5, 4, 17, 9, 21, 3, 7, 1)
    if not re.fullmatch(r"[A-Z0-9Ñ]{14}\d{4}[A-Z]{2}", r):
        return False

    def valor(c):
        return int(c) if c.isdigit() else "ABCDEFGHIJKLMNÑOPQRSTUVWXYZ".index(c) + 1
    return all(letras[sum(valor(c) * p for c, p in zip(mitad + r[14:18], pesos)) % 23] == r[18 + i] for i, mitad in enumerate((r[:7], r[7:14])))


def municipios(provincias):
    """{provincia: [sus municipios]}, para elegirlos en la pantalla."""
    return {p: sorted(domicilios()["municipios"][_ine(p)].values()) for p in provincias if p in PROVINCIAS_190}


def _persona(nif):
    return bool(re.match(r"[\dXYZKLM]", nif))


def faltan(f, d, año):
    """Lo que falta o no puede ser de un perceptor (`f`, de `retenciones.resumen_anual`; `d`, de `escrito` con su provincia): [(dato, frase)]."""
    mal, suya = [], cual(f)
    if f.get("local", 1) > 1:  # lo del dueño ya se mira con el primero
        pagado, n = cantidad(d.get("pagado")), f["local"]
        if not d.get("pagado") or pagado is None or pagado < 0:
            mal.append(("pagado", f"«{d['pagado']}» no es un importe" if d.get("pagado") else "falta lo pagado en el año por este local"))
        mal += faltan_local(d)
        if d.get("inmueble") != "4" and d.get("catastral") in f["ya"]:
            mal.append(("catastral", "la referencia catastral es la de otro de los locales: si es la misma, para el 180 es uno solo"))
        return [(f"{n}.{k}", frase) for k, frase in mal]

    def importe(k):
        v = cantidad(d.get(k))
        if v is None or v < 0:
            mal.append((k, f"«{d[k]}» no es un importe"))
        return v or 0

    if not nif_valido(f["nif"]):
        mal.append(("nif", ("su NIF no está bien escrito" if f["nif"] else "falta su NIF")
                    + (": escríbelo en la línea de su sueldo, en «Trimestre»" if f["clase"] == "trabajo" else ": corrígelo en su factura")))
        if not f["nif"]:  # lo demás se guarda por su NIF: hasta que no lo tenga, no se puede escribir
            return mal
    if f.get("de_mas"):
        mal.append(("2.pagado", "lo pagado por los demás locales es más que todo lo que se le ha pagado"))
    elif f["importe"] < 0 or f["retencion"] < 0:
        mal.append(("importe", "sale en negativo por un abono: Hacienda no lo admite así (si era de una factura del año pasado, mira en las instrucciones del modelo cómo se declara)"))
    if not d.get("nombre") and (not f["nombre"].strip() or _persona(f["nif"]) and "," not in f["nombre"]):  # el de una empresa, el de su factura
        mal.append(("nombre", "faltan sus apellidos y su nombre, en ese orden"))
    if d.get("provincia") not in PROVINCIAS_190:
        mal.append(("provincia", "falta la provincia donde vive o tiene su domicilio"))
    if suya == "180":
        return mal + faltan_local(d)
    if not f["subclave"]:
        mal.append(("clave", f"falta decir por qué se le paga: su retención es del {f['porcentaje']:g} %".replace(".", ",") + ", que no es la de los profesionales ni "
                             "la de los módulos (si es el alquiler del local, pon a ese proveedor el tipo de gasto «Alquileres y renting» y saldrá en el 180)"))
    importe("reducciones")
    if es_para(f, ("A", "E01", "E02")) and not importe("gastos") and not d.get("gastos"):
        mal.append(("gastos", "falta la Seguridad Social que se le ha descontado en el año (está en el resumen anual de sus nóminas; si no se le descuenta nada, 0)"))
    return mal + _faltan_trabajo(f, d, año, importe) if f["clave"] == "A" else mal


def _faltan_trabajo(f, d, año, importe):
    """Lo de un empleado: lo que comunicó en su modelo 145."""
    mal, nace = [], d.get("nace") or ""
    if not re.fullmatch(r"(19|20)\d\d", nace, re.ASCII):
        mal.append(("nace", f"no se entiende «{nace}»: escribe el año en que nació con sus cuatro cifras, como «1990»" if nace else "falta el año en que nació"))
    elif not 14 <= año - int(nace) <= 100:
        mal.append(("nace", f"el año en que nació no puede ser {nace}: en {año} tendría {año - int(nace)} años" if año >= int(nace) else f"el año en que nació no puede ser {nace}"))
    if d.get("situacion") not in SITUACIONES:
        mal.append(("situacion", "falta su situación familiar"))
    if d.get("situacion") == "2" and (not nif_valido(suyo := d.get("conyuge", "")) or suyo == f["nif"]):
        mal.append(("conyuge", "falta el NIF de su cónyuge" if not suyo else "en el NIF de su cónyuge está el suyo" if suyo == f["nif"] else
                    f"el NIF de su cónyuge, «{suyo}», no está bien escrito: su letra no sale"))
    if d.get("contrato") not in CONTRATOS:
        mal.append(("contrato", "falta el tipo de contrato"))
    for k in ("hijos_medias", "hijos_enteros"):
        if (años := _años(d.get(k))) is None or any(a > año for a in años):
            mal.append((k, f"no se entiende «{d[k]}»: escribe el año de nacimiento de cada hijo, como «2015, 2019»"))
    hijos = _hijos(d, año)
    if d.get("situacion") == "1" and not hijos:
        mal.append(("hijos_enteros", "faltan los hijos que viven con él o ella: esa situación familiar es la de quien los tiene"))
    n = {}
    for k, (a, b) in CONTADOS.items():
        n[k] = int(d.get(k) or 0) if re.fullmatch(r"\d*", d.get(k) or "", re.ASCII) else -1
        if not 0 <= n[k] < 10 ** (b - a + 1):
            mal.append((k, f"«{d[k]}» no es un número de personas"))
    if not any(k in CONTADOS for k, _ in mal):
        partes = [(k, k.removesuffix("_enteros")) for k in CONTADOS if k.endswith("_enteros")] + [("hijos33_ayuda", "hijos33"), ("mayores33_ayuda", "mayores33")]
        mal += [(parte, "son más que los de la casilla de la que forman parte") for parte, todo in partes if n[parte] > n[todo]]
        if n["hijos33"] + n["hijos65"] > len(hijos):
            mal.append(("hijos33", "hay más hijos con discapacidad que hijos escritos arriba"))
        if n["mayores33"] + n["mayores65"] > n["mayores"] + n["mayores75"]:
            mal.append(("mayores33", "hay más padres o abuelos con discapacidad que a su cargo"))
    importe("compensatoria"), importe("alimentos")
    if importe("it") > max(f["importe"], 0):
        mal.append(("it", "lo cobrado por estar de baja no puede ser más que todo lo pagado"))
    if importe("it_retencion") > max(f["retencion"], 0):
        mal.append(("it_retencion", "lo retenido mientras estuvo de baja no puede ser más que todo lo retenido"))
    return mal


def errores(año, quien, perceptores):
    """Lo que falta para hacer el fichero, de quien declara y de cada perceptor, en frases. `perceptores`: [(fila, lo escrito)]. Si dos se llaman igual (dos
    sueldos apuntados como «Nómina»), con su NIF."""
    mal, de = errores_declarante(quien), {}
    for f, d in perceptores:
        de.setdefault(llamarlo(f | {"escrito": d}), set()).add(f["nif"])
    for f, d in perceptores:
        if hay := faltan(f, d, año):
            nombre = llamarlo(f | {"escrito": d})
            cual = f" ({f['nif']})" if len(de[nombre]) > 1 and f["nif"] else ""
            mal.append(f"{nombre}{cual}: {'; '.join(x for _, x in hay)}.")
    return mal


def falta_algun_local(d):
    """Si falta algo de la dirección de alguno de los locales que se le alquilan (lo pagado por cada uno, no: hasta fin de año no se sabe)."""
    return any(faltan_local(d if n == 1 else _del_local(d, n)) for n in range(1, _locales(d) + 1))


def faltan_local(d):
    """Lo del local alquilado que falta o no puede ser, para el 180: [(dato, frase)]."""
    mal, ref = [], d.get("catastral", "")
    if d.get("inmueble") not in INMUEBLES:
        mal.append(("inmueble", "falta decir si el local tiene referencia catastral"))
    elif d["inmueble"] != "4" and not ref:
        mal.append(("catastral", "falta la referencia catastral del local"))
    elif d["inmueble"] == "1" and not catastral_buena(ref):
        mal.append(("catastral", "la referencia catastral está mal escrita: sus letras de control no salen"))
    if _via(d) is None:
        mal.append(("via_tipo", f"no se entiende el tipo de vía «{d['via_tipo']}»: elige uno de la lista (calle, plaza, avenida…)" if d.get("via_tipo") else
                    "falta el tipo de vía del local (calle, plaza, avenida…)"))
    if not d.get("via"):
        mal.append(("via", "falta el nombre de la vía del local"))
    if d.get("local_provincia") not in PROVINCIAS_190:
        mal.append(("local_provincia", "falta la provincia del local"))
    elif not _municipio(d)[1]:
        mal.append(("municipio", f"«{d['municipio']}» no es un municipio de {PROVINCIAS_190[d['local_provincia']]}: elígelo en la lista" if d.get("municipio") else
                    "falta el municipio del local"))
    if not re.fullmatch(r"\d{5}", cp := d.get("cp", ""), re.ASCII):
        mal.append(("cp", f"«{cp}» no es un código postal: son cinco cifras" if cp else "falta el código postal del local"))
    elif d.get("local_provincia") in PROVINCIAS_190 and cp[:2] != _ine(d["local_provincia"]):
        mal.append(("cp", f"el código postal del local, {cp}, no es de {PROVINCIAS_190[d['local_provincia']]}"))
    return mal


def _ine(provincia):
    return "38" if provincia == "53" else provincia  # los municipios y los códigos postales de La Palma son de Santa Cruz de Tenerife


def _municipio(d):
    """(nombre, código del INE de cinco cifras) del municipio del local, escrito con su nombre; vacíos si no es de esa provincia."""
    def igual(x):
        return _letras(x, 60).strip()
    prov = _ine(d.get("local_provincia", ""))
    suyos, quiere = domicilios()["municipios"].get(prov, {}), igual(d.get("municipio", ""))
    return next(((n, prov + c) for c, n in suyos.items() if quiere and quiere in (igual(n), *map(igual, n.split("/")))), ("", ""))


def _via(d):
    """El código del INE del tipo de vía, escrito con su nombre, con el código o como se abrevia («C/», «Avda.», «Pº»); None si no se entiende."""
    def igual(x):
        return " ".join(_letras(str(x).replace("º", "o"), 30).replace(".", " ").split())
    v, vias = igual(d.get("via_tipo", "")), domicilios()["vias"]
    v = ABREVIADAS.get(v.replace(" ", ""), v)
    return next((c for n, c in vias.items() if v and v in (igual(n), igual(c))), None)


# ---------------------------------------------------------------- los registros


class _Registro:
    """Un registro de 500 posiciones, en blanco; `pon` escribe entre dos posiciones contadas desde 1, como en los diseños."""

    def __init__(self):
        self.r = [" "] * 500

    def pon(self, desde, hasta, texto):
        assert len(texto) == hasta - desde + 1, (desde, hasta, texto)
        self.r[desde - 1:hasta] = texto

    def numero(self, desde, hasta, n):
        self.pon(desde, hasta, f"{int(n):0{hasta - desde + 1}d}")

    def importe(self, desde, hasta, n):
        self.numero(desde, hasta, round(abs(n) * 100))

    def __str__(self):
        return "".join(self.r)


def _cabecera(modelo, año, quien, filas, sustituye):
    r = _Registro()
    r.pon(1, 17, f"1{modelo}{año}" + quien["nif"].rjust(9, "0"))
    r.pon(18, 57, nombre_oficial(quien["nombre"], quien["nif"]))
    r.pon(58, 67, "T" + nueve_cifras(quien["telefono"]))
    r.pon(68, 107, _letras(quien["contacto"].replace(",", " "), 40))
    r.pon(108, 135, identifica(modelo, año, sustituye))
    r.numero(136, 144, len(filas))
    r.importe(146, 160, sum(f["importe"] for f in filas))
    r.importe(161, 175, sum(f["retencion"] for f in filas))
    if modelo == "190":
        r.pon(176, 225, re.sub(r"[^!-~]", "", quien.get("correo", ""))[:50].ljust(50))
    return str(r)


def _comun(modelo, año, quien, f, d):
    r = _Registro()
    r.pon(1, 26, f"2{modelo}{año}" + quien["nif"].rjust(9, "0") + f["nif"].rjust(9, "0"))
    r.pon(36, 75, nombre_oficial(d.get("nombre") or f["nombre"], f["nif"]))
    r.pon(76, 77, d["provincia"])
    return r


def fichero_190(año, quien, perceptores, sustituye=None):
    """Bytes del fichero. `quien`: lo de `cuentas._declarante`; `perceptores`: [(fila de `resumen_anual`, lo de `escrito`)], sin que falte nada
    (`faltan`); `sustituye`: `anual.identifica`."""
    filas = [_cabecera("190", año, quien, [f for f, _ in perceptores], sustituye)]
    for f, d in perceptores:
        r, trabajo = _comun("190", año, quien, f, d), f["clave"] == "A"

        def importe(k):
            return cantidad(d.get(k)) or 0

        hasta = HASTA_190.get(año, 407) if año >= 2024 else 387
        r.pon(78, 80, cual(f))
        r.numero(82, hasta, 0)  # las casillas de números, a ceros; las de letras que hay entre medias, en blanco
        for a, b in ((108, 108), (158, 166), (255, 255), (282, 282)):
            r.pon(a, b, " " * (b - a + 1))
        it, it_ret = (importe("it"), importe("it_retencion")) if trabajo else (0, 0)
        r.importe(82, 94, f["importe"] - it)
        r.importe(95, 107, f["retencion"] - it_ret)
        r.pon(152, 152, d.get("ceuta") or "0")
        r.importe(171, 183, importe("reducciones"))
        if es_para(f, ("A", "E01", "E02")):
            r.importe(184, 196, importe("gastos"))
        if f["clave"] == "E":  # lo ingresado solo a la Hacienda del Estado
            r.importe(323, 335, f["retencion"])
        if trabajo:
            r.pon(153, 157, d["nace"] + d["situacion"])
            if d["situacion"] == "2":
                r.pon(158, 166, d["conyuge"].rjust(9, "0"))
            r.pon(167, 168, (d.get("discapacidad") or "0") + d["contrato"])
            r.pon(170, 170, d.get("movilidad") or "0")
            r.importe(197, 209, importe("compensatoria"))
            r.importe(210, 222, importe("alimentos"))
            hijos = _hijos(d, año)
            pequeños, otros = [x for x in hijos if año - x[0] < 3], [x for x in hijos if año - x[0] >= 3]
            r.pon(223, 224, f"{min(len(pequeños), 9)}{min(sum(e for _, e in pequeños), 9)}")
            r.pon(225, 228, f"{len(otros):02d}{sum(e for _, e in otros):02d}")
            for k, (a, b) in CONTADOS.items():
                r.numero(a, b, d.get(k) or 0)
            r.pon(251, 253, "".join("1" if entero else "2" for _, entero in hijos[:3]).ljust(3, "0"))
            r.pon(254, 254, d.get("vivienda") or "0")
            r.importe(256, 268, it)
            r.importe(269, 281, it_ret)
        filas.append(str(r))
    return "".join(filas).encode("latin-1")


def fichero_180(año, quien, perceptores, sustituye=None):
    """Bytes del fichero, como `fichero_190`."""
    filas = [_cabecera("180", año, quien, [f for f, _ in perceptores], sustituye)]
    for f, d in perceptores:
        r = _comun("180", año, quien, f, d)
        municipio, codigo = _municipio(d)
        r.pon(78, 78, "1")  # en dinero
        r.importe(80, 92, f["importe"])
        r.importe(93, 96, f["porcentaje"])
        r.importe(97, 109, f["retencion"])
        r.numero(110, 113, 0)
        r.pon(114, 114, d["inmueble"])
        r.pon(115, 134, (d["catastral"] if d["inmueble"] != "4" else "").ljust(20))
        r.pon(135, 139, _via(d).ljust(5))
        r.pon(140, 189, _letras(d["via"], 50))
        numero = re.sub(r"\D", "", d.get("numero", ""))[:5]
        r.pon(190, 192, "S/N" if not numero else "KM." if re.match(r"\s*km", d["numero"], re.I) else "NUM")
        r.numero(193, 197, numero or 0)
        for k, a, b in (("calificador", 198, 200), ("bloque", 201, 203), ("portal", 204, 206), ("escalera", 207, 209), ("planta", 210, 212),
                        ("puerta", 213, 215), ("complemento", 216, 255), ("localidad", 256, 285)):
            r.pon(a, b, _letras(d.get(k, ""), b - a + 1))
        r.pon(286, 315, _letras(municipio.split("/")[0], 30))
        r.pon(316, 327, codigo + d["local_provincia"] + d["cp"])
        filas.append(str(r))
    return "".join(filas).encode("latin-1")
