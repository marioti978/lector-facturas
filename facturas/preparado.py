"""Lo que se preparó para presentar («Preparar los Excel», en «Trimestre» y en «Año», y el botón de cada resumen del año): qué día, cada fichero con lo que
sale en él y lo que faltaba. Se queda a la vista debajo del botón: antes lo decía un aviso que se iba a los pocos segundos.

Va en `.facturas/preparado.json`, {«2026/4», «2026», «2026/347»…: {"cuando", "huella", "ficheros", "faltan"}}, con una huella de lo que llevan: si después cambia
algo (una factura que llega, un dato corregido), los ficheros de la carpeta ya no son los que hay que presentar, y se dice. Los de la sede entran en ella tal como
saldrían ahora; los Excel, con lo que se escribe en ellos, menos sus avisos. Lo que no va en ninguno (el teléfono, en un 303) no la cambia. No es un dato del negocio:
volver a una copia no lo toca (`copias.PROPIOS`), porque los ficheros siguen siendo los que son, y si no se entiende es como si no estuviera."""

import hashlib
import json
import re
from datetime import datetime

from .importes import eur
from .libros import RESULTADO

FICHERO = "preparado.json"
# los de la sede: «2026_4T_303.txt», «2026_05_303.txt» (un mes), «2026_4T_130_00000001R.txt» (de uno de varios), «2026_4T.349» y «2026_347.347»
DE_LA_SEDE = re.compile(r"\d{4}_(?:(\d\d|0A|[1-4]T)_(\d{3})(?:_(\w+))?\.txt|(\d\d|[1-4]T)\.(349|369)|(1[89]0|184|347)\.\6)")
LIBROS = {"C": "libro del IVA", "D": "libro del IRPF"}
ANTES = re.compile(r"(?:Hechos|390 hecho), pero hay|390: hay trimestres sin marcar")  # lo que solo importa mientras no está presentado
CABECERA = 328  # lo primero del fichero de un modelo dice con qué versión del programa se hizo: no es de las cuentas
# lo que los libros llevan de cada apunte (`libros.expedida` y `recibida`)
DE_CADA_LINEA = ("t", "fecha", "numero", "hasta", "nif", "nombre", "base", "tipo", "cuota", "recargo", "recargo_tipo", "retencion", "ret_tipo", "deducible", "gasto", "ingreso", "concepto",
                 "clave", "causa", "pais", "recibida", "expedida", "que_es", "solo_iva", "particular", "importado", "en_caja", "agraria", "rebaja", "dua", "arancel", "coste", "vendido")


def _leer(b):
    try:
        x = json.loads((b.datos / FICHERO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return x if isinstance(x, dict) and all(isinstance(y, dict) and {"cuando", "huella", "ficheros", "faltan"} <= y.keys() for y in x.values()) else {}


def _huella(*cosas):
    return hashlib.sha256(json.dumps(cosas, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:20]


def _c(m):
    return sorted((str(k), v) for k, v in m.items())


def _caducada():
    from .version import Caducada, comprobar

    try:
        comprobar()
    except Caducada:
        return True
    return False


def _del_trimestre(b, año, t, p):
    """Lo que llevan los ficheros de un trimestre: los de la sede y, de los Excel, las casillas, las líneas de los libros hasta él, los cobros y pagos y los bienes. Con la
    versión caducada, los de la sede no se pueden hacer y no se sabe: «»."""
    from . import ficheros_aeat, libro_bienes, oss
    from .cuentas import _declarante, con_fichero_390
    from .intracomunitarias import fichero_349
    from .libros import actividad

    if _caducada():
        return ""
    b.una_vez(("preparar", año, t), lambda: p)  # el 390 sale de las mismas cuentas
    sede, quien, avisos = ficheros_aeat._hacer(b, año, t, p=p)[0], _declarante(b), [x for _, x in p["avisos"]]
    if t == 4 and con_fichero_390(p["datos"]):
        sede["390"] = ficheros_aeat._hacer_anual(b, año)[0] or ""
    sede = {k: x[CABECERA:] for k, x in sede.items()}
    if not any(x.startswith("349: ") for x in avisos):
        sede |= {f"349:{per}": fichero_349(año, t, quien, m, per, marca).decode("latin-1") for per, _, marca, m in p["d349"]}
    if p["m369"].toca and not any(x.startswith("369: ") for x in avisos):
        sede["369"] = oss.fichero_369(año, t, quien, p["m369"].resultado).decode("latin-1")
    datos = p["datos"]  # el 130 de una sociedad o el de una comunidad de bienes entera no se presenta
    modelos = [[_c(m) for m in p["modelos"][t - 1][:1 if datos["sociedad"] or datos["atribucion"] else 2]], {k: _c(x[t]) for k, x in p["130s"].items() if t in x}, [_c(m) for m in p["m309"]], _c(p["m369"]),
               [[per, _c(m)] for per, meses, m in p["meses_303"] or () if (meses[0] - 1) // 3 + 1 == t], [[per, _c(m)] for per, _, _, m in p["d349"]],
               [[n, _c(m)] for n, m, _ in p["retenciones"]]]
    # lo que no va en ningún libro (`cuentas.los_libros`): en módulos, lo que se amortiza, que va solo en el de bienes; en una sociedad, lo que no lleva factura ni retención
    lineas = [[x.get(k) for k in DE_CADA_LINEA] for x in [*p["ingresos"], *p["gastos"], *(p["tardios"] if t == 4 else ())]
              if (x["t"] <= t or t == 4) and not (p["actividad_modulos"] and x.get("bien") or datos["sociedad"] and x.get("sin_factura") and not x.get("retencion"))]
    bienes = [libro_bienes.lineas_iva(p, año, t), libro_bienes.lineas_irpf(p, año, t)]
    return _huella(sede, modelos, lineas, bienes, p["hoja"].get("caja") or {}, p["regularizacion"], datos["epigrafe"], actividad(datos["epigrafe"], datos["actividad"])[0], b.negocio)


def _del_año(b, año, a, modelo=""):
    """Lo mismo, del año: del Excel y el 390 o, con `modelo`, del fichero de ese resumen."""
    from . import anual, atribucion, ficheros_aeat, fondos, informativas
    from .cuentas import _bienes_del_año, _declarante, faltan_del_año, sin_390

    if _caducada():
        return ""
    if modelo:
        hacer = {"347": anual.fichero_347, "190": informativas.fichero_190, "180": informativas.fichero_180, "184": atribucion.fichero_184}[modelo]
        lista = a[modelo] if modelo in ("347", "184") else [(x, x["escrito"]) for x in a["190"] if x["modelo"] == modelo]
        try:
            return _huella(hacer(año, _declarante(b), lista, None).decode("latin-1") if lista and not faltan_del_año(b, año, a, [modelo]) else "")
        except ficheros_aeat.NoSeHace:
            return _huella("")

    def de_donde(lineas):
        return [[n, x.get("fecha"), x.get("numero"), x["nombre"]] for x, n in lineas]
    p, de_varios = a["preparado"], a["184"]
    if de_varios:
        de_varios = de_varios | {"socios": [{k: v for k, v in x.items() if k not in ("domicilio", "provincia")} for x in de_varios["socios"]]}  # van en el 184, no en el Excel
    return _huella((ficheros_aeat._hacer_anual(b, año, a=a)[0] or "")[CABECERA:], b.negocio, _c(a["390"]), {c: de_donde(x) for c, x in a["390"].lineas.items()},
                   [[{k: v for k, v in x.items() if k not in ("provincia", "propuesta", "lineas")}, de_donde(x["lineas"])] for x in a["347"]],
                   [[x["modelo"], x["clave"], x["subclave"], x["nif"], informativas.llamarlo(x), x["importe"], x["retencion"], de_donde(x["lineas"])] for x in a["190"]],
                   de_varios, atribucion.presentados(p), _bienes_del_año(p["bienes"], año, bool(p["actividad_modulos"])), bool(sin_390(p["datos"])), fondos.libro(b, año))


def _casillas(p, t, modelo, periodo, quien):
    """Las de la declaración de ese fichero."""
    iva, irpf = p["modelos"][t - 1]
    suyas = {"303": iva, "130": p["130s"].get(quien, {}).get(t, {}) if quien else irpf, "131": irpf, "309": next((m for m in p["m309"] if m.hecho == quien), {}),
             "349": next((m for per, _, _, m in p["d349"] if per == periodo), {}), "369": p["m369"]}
    if modelo == "303":
        return next((m for per, _, m in p["meses_303"] or () if per == periodo), iva)
    return suyas.get(modelo) or next((m for n, m, _ in p["retenciones"] if n.startswith(modelo)), {})


def _lo_que_sale(modelo, m):
    n = 0 if modelo == "349" else m.get(RESULTADO[modelo], 0)
    return ("informativo: no se paga nada" if modelo == "349" else f"{eur(n)} a pagar" if n > 0 else
            f"{eur(-n)} {'a devolver' if m.get('73') else 'a compensar'}" if modelo == "303" and n < 0 else "nada que pagar")


def _fila(nombre, sale, quienes):
    """Un fichero, para la pantalla: el modelo que es, de qué (un mes, uno de `quienes`: {clave: cómo se llama}) y lo que sale en él (`sale(modelo, periodo, quien)`), o qué
    Excel es."""
    from .no_periodica import HECHOS
    from .trimestre import nombre_periodo

    if not (m := DE_LA_SEDE.fullmatch(nombre)):
        return {"fichero": nombre, "que": LIBROS.get(nombre[13:14], "") if nombre[:4].isdigit() else "resumen" if nombre.startswith(("Año ", "1T", "2T", "3T", "4T")) else ""}
    periodo, modelo, quien = m[1] or m[4] or "", m[2] or m[5] or m[6], m[3] or ""
    return {"fichero": nombre, "modelo": modelo, "de": HECHOS[quien][1] if quien in HECHOS else quienes.get(quien, quien) or (nombre_periodo(periodo) if periodo.isdigit() else ""),
            "sale": sale(modelo, periodo, quien)}


def _apuntar(b, clave, huella, hechos, sale, faltan, quienes=None):
    suyo = {"cuando": datetime.now().astimezone().isoformat(), "huella": huella, "ficheros": [_fila(f.name, sale, quienes or {}) for f in hechos if f], "faltan": list(faltan)}
    with b.turno():
        b._escribir(FICHERO, _leer(b) | {clave: suyo})


def del_trimestre(b, año, t, p, hechos):
    """Apunta lo que acaba de preparar `cuentas.ficheros`."""
    from .atribucion import llamarlo

    def sale(modelo, periodo, quien):
        # el 390, que se prepara con el 4.º trimestre, tampoco se paga
        return "informativo: no se paga nada" if modelo == "390" or modelo not in RESULTADO else _lo_que_sale(modelo, _casillas(p, t, modelo, periodo, quien))
    _apuntar(b, f"{año}/{t}", _del_trimestre(b, año, t, p), hechos, sale, p["problemas_aeat"], {x["clave"]: llamarlo(x) for x in p["participes"]})


def del_año(b, año, a, hechos, modelo="", faltan=()):
    """Apunta lo que acaban de preparar `cuentas.ficheros_anual` o, con `modelo`, `cuentas.fichero_informativa`."""
    from .cuentas import con_fichero_390

    if not modelo and not con_fichero_390(a["preparado"]["datos"]):  # que no haya 390 que presentar no es algo que falte
        faltan = [x for x in faltan if not x.startswith("390: ")]
    def sale(cual, *_):
        if cual == "390":
            return "informativo: no se paga nada"
        n = len(a["184"]["socios"]) if cual == "184" else len(a["347"]) if cual == "347" else sum(x["modelo"] == cual for x in a["190"])
        return f"{n} declarado{'s' if n != 1 else ''}"
    _apuntar(b, f"{año}/{modelo}" if modelo else str(año), _del_año(b, año, a, modelo), hechos, sale, faltan)


def _ver(b, x, huella, año, t, p, presentado):
    from . import donde
    from .niveles import MODELOS, aviso
    from .sustitutivas import FALTA_390, consta_390

    carpeta = b.carpeta / "trimestres"
    filas = [f | {"esta": (carpeta / f["fichero"]).is_file()} | ({"llano": MODELOS.get(f["modelo"], "")} if "modelo" in f else {}) for f in x["ficheros"]]
    if not any(f["esta"] for f in filas):  # se ha vaciado la carpeta: es como si no se hubiera preparado
        return None
    viejo = bool(huella) and x["huella"] != huella
    return {"cuando": x["cuando"], "viejo": viejo, "presentado": presentado, "carpeta": str(carpeta), "ficheros": filas,
            # lo que faltaba entonces puede estar ya: se vuelve a decir al prepararlos otra vez. Y lo que había que mirar antes de presentarlo, después sobra
            "faltan": [] if viejo else [{"texto": f, "llano": aviso(f), "donde": donde.de(f, año, t, p)} for f in x["faltan"]
                                                 if not (presentado and ANTES.match(f) or f == FALTA_390 and consta_390(b, año))]}


def ver_trimestre(b, año, t, p):
    """Para la pantalla: lo que se preparó de ese trimestre y si las cuentas siguen siendo aquellas. None si no hay nada. Los libros llevan el mismo nombre todo el
    año: si después se preparó otro trimestre, los de la carpeta son los de ese (`libros_de`)."""
    todo = _leer(b)
    if not (x := todo.get(f"{año}/{t}")) or not (v := _ver(b, x, _del_trimestre(b, año, t, p), año, t, p, t in p["hecho"])):
        return None
    ultimo = max((q for q in (1, 2, 3, 4) if f"{año}/{q}" in todo), key=lambda q: (todo[f"{año}/{q}"]["cuando"], q == t))
    return v | {"libros_de": ultimo if ultimo != t else 0}


def ver_año(b, año, a):
    """{"": lo del Excel del año y el 390, «347», «190»…: lo de cada resumen} de lo que se preparó."""
    todo, hechos = _leer(b), {x["modelo"] for x in a["sustituir"]}
    return {m: v for m in ("", "347", "190", "180", "184") if (x := todo.get(f"{año}/{m}" if m else str(año)))
            and (v := _ver(b, x, _del_año(b, año, a, m), año, 0, a["preparado"], (m or "390") in hechos))}
