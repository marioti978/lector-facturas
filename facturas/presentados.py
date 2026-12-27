"""Trimestres presentados con otro programa (o por la gestoría): se leen las casillas del justificante de Hacienda (el PDF de la
presentación del 303, el 130, el 111 o el 115) y se guardan como presentadas. Así lo que se arrastra (el 130 resta lo pagado antes, el
303 lo que quedó a compensar) sale de lo que de verdad se presentó, lo que llegue después va al primer trimestre abierto, y el 190 y el
180 del año se comparan con lo que se ingresó.

La sede deja descargar también el fichero de cada declaración presentada (.txt, el mismo formato que hace este programa): vale igual, y es por donde se leen
el 131 y el 303 del régimen simplificado (`leer_fichero`), que del PDF no salen. En el cierre, el 131 va en el sitio del 130, como en los de aquí."""

import re
import subprocess

from . import inicio
from .importes import solo_codigo_nif


MODELOS = ("303", "130", "131", "111", "115")
EN_PDF = ("303", "130", "111", "115")
TXT = "deja el fichero de la declaración (.txt), que se descarga en el mismo sitio de la sede que el PDF"


class NoSeEntiende(ValueError):
    pass


def de_otro(b):
    """Si lo que falta por marcar puede haberlo presentado otro programa: con este no se ha dado aún ningún trimestre por presentado."""
    return all(c.get("externo") for ts in b.cierres.values() for c in ts.values())


def leer_justificante(pdf, nombre=""):
    """{"modelo", "año", "t", "nif", "casillas", "justificante"} del PDF que da la sede al presentar uno de MODELOS: dónde está o lo que lleva dentro."""
    crudo = pdf if isinstance(pdf, bytes) else None
    nombre = nombre or str(pdf)
    try:
        texto = subprocess.run(
            ["pdftotext", "-layout", "-" if crudo is not None else str(pdf), "-"],
            input=crudo,
            capture_output=True,
            check=True,
        ).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.CalledProcessError) as e:
        raise NoSeEntiende(f"{nombre}: no se puede leer ({e})") from None
    return de_texto(texto, nombre)


BORRADOR = re.compile(r"\bborrador\b|no\s+v[áa]lid[oa]\s+para\s+(?:su\s+)?presentaci[óo]n|sin\s+validez", re.I)


def de_texto(texto, de=""):
    modelo = re.search(rf"Modelo\s+({'|'.join(EN_PDF)})\b", texto)
    cuando = re.search(r"Ejercicio[ .]*(\d{4})\s+Per[ií]odo[ .]*([1-4])T", texto)
    nif = re.search(r"\bNIF\b(?:\s+Presentador:)?\s+([0-9A-Z]{9})\b", texto)
    if not modelo or not cuando:
        otro = re.search(r"Modelo\s+(\d{3})\b", texto)
        raise NoSeEntiende(
            f"{de}: no trae texto (es una foto o un escaneo). Hace falta el PDF que da la sede al presentar" if len(texto.split()) < 5 else
            f"{de}: es del modelo 131, que en PDF no se lee: {TXT}" if otro and not modelo and otro[1] == "131" else
            f"{de}: es del modelo {otro[1]}, y aquí se leen los del 303, el 130, el 111 y el 115 de cada trimestre" if otro and not modelo else
            f"{de}: no parece el justificante trimestral de un 303, un 130, un 111 o un 115"
        )
    numero = re.search(r"N[úu]mero (?:de )?justificante:?\s*(\d{13})", texto)
    if not numero and (BORRADOR.search(texto) or not re.search(r"presentaci[óo]n realizada|informaci[óo]n de la presentaci[óo]n", texto, re.I)):
        raise NoSeEntiende(f"{de}: es un borrador del {modelo[1]} del {cuando[2]}T de {cuando[1]}, o no dice que se presentara: le falta el número de justificante. Si ya está "
                           "presentado, trae el que da la sede de Hacienda al presentarlo")
    casillas = {
        c: float(v.replace(".", "").replace(",", "."))
        for c, v in re.findall(r"(?<![\d.,])(\d{2,3})\s+(-?[\d.]+,\d\d)(?!\d)", texto)
    }
    if modelo[1] == "303":
        if "46" not in casillas:
            raise NoSeEntiende(f"{de}: no encuentro el resultado (casilla 46). Si es del régimen simplificado (módulos), {TXT}")
        casillas["27"] = round(
            casillas.get("45", 0) + casillas["46"], 2
        )  # en el PDF, el 27 queda lejos de su importe
        for c in ("71", "78", "87", "110"):
            casillas.setdefault(c, 0)
    elif modelo[1] in ("111", "115"):
        # el número de perceptores va sin decimales, delante de lo pagado
        casillas |= {c: int(n) for c, n in re.findall(r"(?<![\d.,])(01|07)\s+(\d+)\s+(?:02|08)\s", texto)}
        resultado = "30" if modelo[1] == "111" else "05"
        if resultado not in casillas:
            raise NoSeEntiende(f"{de}: no encuentro el resultado (casilla {resultado})")
    else:
        if "19" not in casillas and "17" not in casillas:
            raise NoSeEntiende(f"{de}: no encuentro el resultado (casilla 19)")
        casillas.setdefault("19", casillas.get("17", 0))
        for c in ("05", "06", "07", "15", "16"):
            casillas.setdefault(c, 0)
    return {
        "modelo": modelo[1],
        "año": int(cuando[1]),
        "t": int(cuando[2]),
        "nif": solo_codigo_nif(nif[1]) if nif else "",
        "casillas": casillas,
        "justificante": numero[1] if numero else "",
    }


def es_fichero(crudo):
    """Si es el fichero de una declaración: empieza por «<T», el modelo, un cero, el año y el periodo."""
    return bool(re.match(rb"(?:\xef\xbb\xbf)?\s*<T\d{3}0\d{4}\w\w0000>", crudo[:40]))


def leer_fichero(crudo, nombre=""):
    """Lo mismo que `leer_justificante`, del fichero de la declaración (.txt) que la sede deja descargar de lo ya presentado. No lleva número de justificante."""
    from .ficheros_aeat import NoSeHace, diseño, leer

    try:
        texto = crudo.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        texto = crudo.decode("latin-1").strip()
    modelo, año, periodo = texto[2:5], int(texto[6:10]), texto[10:12]
    if modelo not in MODELOS:
        raise NoSeEntiende(f"{nombre}: es del modelo {modelo}, y aquí se leen los del 303, el 130, el 131, el 111 y el 115 de cada trimestre")
    if not re.fullmatch("[1-4]T", periodo):
        raise NoSeEntiende(f"{nombre}: es del {modelo} de un mes, y aquí se leen los de cada trimestre")
    try:
        campos, casillas = leer(texto, modelo, año)
        portada = diseño(modelo, año)["paginas"][1]
        if modelo in ("111", "115"):  # su diseño no numera (bien) las casillas: van por orden desde el campo 12, como se escriben (`ficheros_aeat.m111`)
            suyos = [c for c in portada["campos"] if 12 <= int(c["n"]) < (42 if modelo == "111" else 17)]
            dicen = [(c, campos.get((portada["hoja"], c["n"]), "").strip()) for c in suyos]
            casillas = {f"{i:02d}": int(v.lstrip("N")) * (-1 if v.startswith("N") else 1) / (100 if "decimal" in (c["contenido"] + c["desc"]).lower() else 1)
                        for i, (c, v) in enumerate(dicen, 1) if v}
    except NoSeHace:
        raise NoSeEntiende(f"{nombre}: es del {modelo} de {año}, y ese formato aquí no se conoce. Deja el PDF") from None
    except ValueError:
        raise NoSeEntiende(f"{nombre}: el fichero está cortado o cambiado") from None
    resultado = {"303": "71", "130": "19", "131": "15", "111": "30", "115": "05"}[modelo]
    if resultado not in casillas:
        raise NoSeEntiende(f"{nombre}: no encuentro el resultado (casilla {resultado}): el fichero está cortado o cambiado")
    if modelo == "131":
        casillas |= {"13": casillas.get("13", 0), "19": casillas["15"]}  # «19»: el resultado, con el nombre que tiene en el 130 (`modulos.calcular`)
    elif modelo == "303":
        for c in ("46", "78", "87", "110"):
            casillas.setdefault(c, 0)
        tipo = next((campos.get((portada["hoja"], c["n"]), "") for c in portada["campos"] if (c["pos"], c["lon"]) == ("13", "1")), "").strip()
        if tipo in ("D", "V", "X") and casillas["71"] < 0:  # se pidió la devolución (en su cuenta, en la corriente tributaria o en una de fuera): no queda a compensar
            casillas["73"] = round(-casillas["71"], 2)
    nif = next((campos.get((portada["hoja"], c["n"]), "") for c in portada["campos"] if (c["pos"], c["lon"]) == ("14", "9")), "")
    return {"modelo": modelo, "año": año, "t": int(periodo[0]), "nif": solo_codigo_nif(nif), "casillas": {c: v for c, v in casillas.items() if c}, "justificante": ""}


def de_fichero(ruta):
    """Lo de un fichero del disco: el PDF de la presentación o el .txt de la declaración."""
    try:
        with open(ruta, "rb") as f:
            crudo = f.read()
    except OSError as e:
        raise NoSeEntiende(f"{ruta}: {'no existe' if isinstance(e, FileNotFoundError) else f'no se puede leer ({e.strerror})'}") from None
    return leer_fichero(crudo, str(ruta)) if es_fichero(crudo) else leer_justificante(crudo, str(ruta))


def _sitio(modelo):
    """Dónde se guarda en el cierre: el 131 de módulos, en el del 130."""
    return "130" if modelo == "131" else modelo


def guardados(c):
    """{modelo: casillas} de lo que se sabe de un trimestre presentado con otro programa, cada uno con su nombre."""
    de_modulos = "131" in (c.get("justificantes") or {})
    return {m: c[_sitio(m)] for m in MODELOS if c.get(_sitio(m)) and (m not in ("130", "131") or (m == "131") == de_modulos)}


def no_es_el_suyo(j, datos):
    """Por qué ese pago a cuenta del IRPF no puede ser del negocio que dicen sus «Datos del año», o «»: el 131 es de módulos y el 130, de los demás."""
    if j["modelo"] not in ("130", "131") or (j["modelo"] == "131") == (datos.get("metodo_irpf") == "modulos"):
        return ""
    return (f"El {j['t']}T de {j['año']} se presentó por módulos (modelo 131) y en «Datos del año» el IRPF no va por módulos" if j["modelo"] == "131" else
            f"El {j['t']}T de {j['año']} se presentó en estimación directa (modelo 130) y en «Datos del año» el IRPF va por módulos") + ": corrige lo que no sea."


def _de_uno(b, j):
    """El NIF de quien presentó ese 130, si es uno de los que forman la comunidad de bienes (cada uno presenta el suyo); si no, «»."""
    hoja = b.hoja(j["año"])
    if j["modelo"] != "130" or hoja["datos"].get("forma") != "atribucion":
        return ""
    return j["nif"] if j["nif"] in {solo_codigo_nif(x.get("nif", "")) for x in hoja.get("participes") or []} else ""


def _lo_guardado(c, cual):
    modelo, _, nif = cual.partition(" ")
    return (c.get("participes") or {}).get(nif) if nif else c.get(_sitio(modelo))


def _guardar(c, cual, j):
    """`cual`: «303» o, el de uno de los que forman una comunidad de bienes, «130 NIF»."""
    modelo, _, nif = cual.partition(" ")
    if nif:
        c.setdefault("participes", {})[nif] = dict(j["casillas"])
    else:
        c[_sitio(modelo)] = dict(j["casillas"])
    c.setdefault("justificantes", {})[cual] = j["justificante"]


def marcar(b, justificantes):
    """Guarda como presentados los trimestres de esos justificantes, y los de antes de ese año. Lo que ya está en la carpeta con fecha de ese
    trimestre se da por incluido (aunque aún esté por revisar); lo que llegue luego irá al primer trimestre abierto. Devuelve [(año, t, modelos)].

    Del modelo que viene sin justificante no se sabe qué se presentó: se guarda sin casillas, y lo que se arrastra de él (lo pagado
    antes en el 130, lo que quedó a compensar en el 303) se calcula cada vez con lo que haya en la carpeta. Antes se guardaba como
    presentado lo que el programa calculara en ese momento (ceros, con la carpeta recién empezada) y de ahí salía para siempre. Su
    justificante se puede pasar después: completa el trimestre."""
    from .cuentas import _turno

    por, hechos = por_trimestres(b, justificantes), []
    with _turno, b.turno():
        cierres = b.cierres
        for (año, t), modelos in sorted(por.items()):
            ya = cierres.get(año, {}).get(t)
            if ya is not None:
                # solo se completa lo que se dio por presentado sin el justificante de ese modelo; lo demás no se pisa
                if not ya.get("externo") or any(_lo_guardado(ya, m) for m in modelos):
                    raise NoSeEntiende(f"El {t}T {año} ya está marcado como presentado.")
                for m, j in modelos.items():
                    _guardar(ya, m, j)
                hechos.append((año, t, sorted({*guardados(ya), *(["130"] if ya.get("participes") else [])})))
                continue
            nuevo = cierres.setdefault(año, {})[t] = {"facturas": _de_ese(b, año, t), "externo": True, "303": {}, "130": {}}
            for m, j in modelos.items():
                _guardar(nuevo, m, j)
            hechos.append((año, t, sorted({m.partition(" ")[0] for m in modelos})))
        # quien ha presentado un trimestre ha presentado los de antes de ese año, aunque no traiga sus justificantes (como `cuentas.presentar`): si no,
        # quedaban como vencidos, y lo que llegara tarde de ellos iba a un trimestre que ya no se presenta. Los de antes de empezar el negocio, no
        for año, t in sorted(por):
            for q in range(inicio.primero(año, inicio.escrito(b)), t):
                if q not in cierres[año]:
                    cierres[año][q] = {"facturas": _de_ese(b, año, q), "externo": True, "303": {}, "130": {}}
                    hechos.append((año, q, []))
        b.cierres = cierres
    return sorted(hechos)


def por_trimestres(b, justificantes, datos=None):
    """{(año, t): {«303», o «130 NIF» el de uno de los que forman una comunidad: su justificante}}, si todos son de este negocio y hay uno de cada.
    `datos`: {año: los «Datos del año»} de los que aún no están escritos (`venir`)."""
    from .cuentas import AÑOS

    propio = solo_codigo_nif(b.negocio.get("nif", ""))
    por = {}
    for j in justificantes:
        suyo = _de_uno(b, j) if j["año"] in AÑOS else ""
        suyos = (datos or {}).get(j["año"]) or (b.hoja(j["año"])["datos"] if j["año"] in AÑOS else {})
        if propio and j["nif"] and j["nif"] != propio and not suyo:
            raise NoSeEntiende(
                f"El {f'justificante {n}' if (n := j['justificante']) else '{modelo} del {t}T de {año}'.format(**j)} es de {j['nif']}, no de {propio}."
                + (" Si es de uno de los que forman la comunidad, escríbelo antes en «Datos del año», en «Quiénes la forman»."
                   if j["modelo"] == "130" and suyos.get("forma") == "atribucion" else "")
            )
        if j["año"] not in AÑOS:
            raise NoSeEntiende(
                f"El año {j['año']} no se puede llevar con este programa."
            )
        if mal := no_es_el_suyo(j, suyos):
            raise NoSeEntiende(mal)
        cual = f"130 {suyo}" if suyo else j["modelo"]
        if cual in por.setdefault((j["año"], j["t"]), {}):
            raise NoSeEntiende(
                f"Hay dos justificantes del {j['modelo']} del {j['t']}T {j['año']}: deja solo el último."
            )
        por[j["año"], j["t"]][cual] = j
    return por


def _de_ese(b, año, t):
    """Las facturas de la carpeta con fecha de ese trimestre, también las que están por revisar."""
    return sorted({f["id"] for f in b.todas() if f["estado"] != "apartada" and (f["datos"].get("fecha") or "")[:4] == str(año)
                   and (int(f["datos"]["fecha"][5:7]) - 1) // 3 + 1 == t})


# ---------------------------------------------------------------- lo que falta aquí de ellos

VENIR = "«Venir de otro programa»"  # la página: los avisos que la nombran llevan a ella (`para_decidir`, y `avisoLi` en `comun.js`)
DONDE = f"tráelo de los libros de aquel programa, en {VENIR}"


CASI = 1  # euros: cada programa redondea a su manera, y por unos céntimos no hay nada que mirar


def avisos(año, t, p):
    """[(gravedad, texto)] para el trimestre `t`, de los que se presentaron con otro programa. `p`: lo que lleva `cuentas.preparar`. Una sola línea por
    cosa: con tres trimestres y dos modelos salían seis casi iguales, y ninguna decía lo que hay que hacer."""
    from .importes import eur
    from .pagos_130 import agraria
    from .pasos import seguidos

    fuera = {q: c for q, c in sorted(p["hecho"].items()) if c.get("externo") and q <= t}
    if not fuera:
        return []
    a, datos, faltan, abierto = [], p["datos"], _faltan(t, p), t not in p["hecho"]
    for quien, falta in faltan if abierto else ():
        que = seguidos([f"{eur(falta[c])} de {x}" for c, x in (("01", "ventas"), ("02", "gastos"), ("06", "retenciones de los clientes")) if falta[c] > 0])
        a.append(("revisa", f"De lo presentado con otro programa hasta el {falta['hasta']}T, aquí faltan {que}{f' ({quien})' if quien else ''}. El 130, que suma desde "
                            f"enero, parte de lo que dice su justificante. Pero el 390, el 347, los libros y la renta de {año} solo llevan lo que hay aquí: {DONDE}."))
    # sin justificante y sin nada suyo aquí, no se sabe lo que se arrastra. El 130 que sí lo tiene lleva dentro lo de los anteriores
    sabido = max((q for q, c in fuera.items() if q < t and _con_130(c)), default=0)
    vacios = [q for q in fuera if q < t and not any(x["t"] == q for x in p["ingresos"])]
    if abierto and (sin := [q for q in vacios if q > sabido]) and not (datos["sociedad"] or datos["modulos"] or agraria(datos) or p["no_toca"].get(t)):
        a.append(("antes", f"El {seguidos([f'{q}T' for q in sin])} de {año} se {'presentó' if len(sin) == 1 else 'presentaron'} con otro programa y aquí no hay ni ventas "
                           f"suyas ni el justificante de su 130. El de ahora suma desde enero y resta lo ya pagado: sin eso sale mal. Trae el justificante{' del último' if sin[1:] else ''}, "
                           "en «Venir de otro programa»."))
    if abierto and not p["no_toca"].get(t) and (sin := [(q, n) for q, n in sin_su_130(p, t) if q not in vacios]):
        a.append(("revisa", f"No está el justificante del 130 del {seguidos([f'{q}T' for q, _ in sin])} de {año}, que se {'presentó' if len(sin) == 1 else 'presentaron'} con otro programa. "
                            f"El de ahora resta {eur(round(sum(n for _, n in sin), 2))}, lo que sale aquí para {'él' if len(sin) == 1 else 'ellos'}. Si se pagó otra cosa, trae su justificante en "
                            "«Venir de otro programa»; si no había que presentarlo, dilo en «Datos del año», en «Pago a cuenta de la renta»."))
    anterior = max((q for q in p["hecho"] if q < t), default=0)
    if abierto and anterior in vacios and not fuera[anterior].get("303") and not (datos["sin_303"] or datos["simplificado"] or datos["anual"]):
        a.append(("antes", f"Falta el justificante del 303 del {anterior}T de {año}, que se presentó con otro programa: sin él no se sabe si quedó IVA a compensar. Tráelo, en "
                           "«Venir de otro programa»."))
    if t in fuera and not datos["modulos"] and not any(x["t"] == t for x in p["ingresos"]) and (fuera[t].get("303") or {}).get("27", 1):
        a.append(("revisa", f"Aquí no hay ninguna venta del {t}T de {año}, que se presentó con otro programa. Para seguir vale lo presentado, pero el 390, el 347, los libros y la renta de "
                            f"{año} tienen que llevar lo de todo el año: {DONDE}."))
    # al abrir uno presentado, lo suyo; en el que está por presentar, lo de todos
    a += [x for q, x in _arrastres(año, p["hecho"], p.get("de_antes")) + _sin_sueldos(año, p) if q == t or abierto and t == max(p["hecho"]) + 1]
    otras = [x for x in p["por_corregir"] if x["clase"] == "externo" and abs(x["era"] - x["es"]) > CASI]
    if otras and not faltan:  # si falta aquí lo suyo, ya se sabe que no van a salir igual
        cuales = [distinto(x) for x in otras]
        a.append(("ojo", f"Lo que se presentó con otro programa no sale igual con lo que hay en esta carpeta: {'; '.join(cuales[:8])}{f'; y {len(cuales) - 8} más' if len(cuales) > 8 else ''}. "
                         "Para seguir vale lo presentado; la diferencia es lo que falta aquí (facturas por revisar o sin documento) o un error de entonces."))
    return a


DE_JUSTIFICANTE = "Es lo que se presentó con el otro programa, según su justificante."


def como_salio(modelo, n, devuelve=False):
    """«786,06 € a pagar»."""
    from .importes import eur

    return f"{eur(n)} a pagar" if n > 0 else f"{eur(-n)} {'a devolver' if devuelve else 'a compensar'}" if modelo == "303" and n < 0 else "sin nada que pagar"


def dicho(t, c, participes=()):
    """Lo que se presentó de un trimestre con otro programa, en una frase, para la página del trimestre: aquí puede no haber nada suyo, y no salía en ningún sitio."""
    from .atribucion import llamarlo
    from .rectificar import salio

    quienes = {x["clave"]: llamarlo(x) for x in participes}
    suyos = [(m, m, "") for m in guardados(c)] + [("130", f"130:{k}", f" de {quienes.get(k, k)}") for k in c.get("participes") or ()]
    if not suyos:
        return (f"El {t}T se dio por presentado con otro programa sin ningún justificante suyo: no se sabe lo que se declaró. Si lo tienes, tráelo en {VENIR}.")
    son = [f"{m}{de}, {como_salio(m, salio(c, que) or 0, c.get('303', {}).get('73'))}" for m, que, de in suyos]
    return f"El {t}T se presentó con otro programa: {'; '.join(son)}. Para seguir vale eso, aunque aquí salga otra cosa."


def distinto(x, año=""):
    """«303 del 3T, 786,06 € presentado y 0,00 € aquí», de uno de los que se presentaron con otro programa y aquí no salen igual (`rectificar.comparar`)."""
    from .importes import eur

    return (f"{x['modelo']} del {x['t']}T{f' de {año}' if año else ''}{' de ' + x['de'] if x['de'] else ''}, {eur(x['era'])} presentado y {eur(x['es'])} aquí"
            + (", antes de restar lo que venía a compensar" if x["sin_compensar"] else ""))


def _arrastres(año, hecho, de_antes=None):
    """[(trimestre, (gravedad, texto))] de lo presentado que no sigue de lo anterior: el IVA a compensar que dice un 303 (casilla 110) tiene que ser lo que
    dejó el trimestre de antes, y lo ya pagado que resta un 130 (casilla 05), lo que se pagó en los de antes. Solo entre los que se tiene el justificante, y
    si alguno se presentó con otro programa: los de este salen encadenados. `de_antes`: el cierre del 4.º trimestre del año anterior."""
    from .importes import eur

    sale, todos, de_mas = [], {0: de_antes or {}, **hecho}, 0
    for t, c in sorted(hecho.items()):
        antes = todos.get(t - 1) or {}
        era, es = antes.get("303") or {}, c.get("303") or {}
        if (c.get("externo") or antes.get("externo")) and "71" in era and "110" in es:
            resto, negativo = era.get("87", 0), max(0, -era["71"])
            dejo = round(resto + (0 if era.get("73") else negativo), 2)
            cual, suyo = f"el del {t - 1}T" if t > 1 else f"el del 4T de {año - 1}", f"El 303 del {t}T de {año}"
            # el último del año pudo pedir la devolución de lo suyo, y el PDF no lo dice
            if dejo - es["110"] > CASI and not (t == 1 and abs(resto - es["110"]) <= CASI):
                sale.append((t, ("revisa", f"{suyo} se presentó sin todo el IVA a compensar que quedaba: {cual} dejó {eur(dejo)} y en su casilla 110 hay {eur(es['110'])}. Si no se "
                                           "pidió su devolución ni se ha restado en otro, sigue siendo tuyo: se puede compensar en un 303 posterior mientras no pasen cuatro años desde "
                                           "que se presentó el que lo dejó (art. 99.cinco de la Ley del IVA). Pregúntalo a quien los presentó.")))
            elif es["110"] - dejo > CASI:
                sale.append((t, ("revisa", f"{suyo} se presentó con más IVA a compensar del que quedaba: {cual} dejó {eur(dejo)} y en su casilla 110 hay {eur(es['110'])}. "
                                           "Mira si falta el justificante de una rectificativa; si no, ese 303 hay que corregirlo.")))
        pagos = [guardados(todos[q]).get("130") or {} for q in range(1, t) if q in hecho]
        este = guardados(c).get("130") or {}
        if (c.get("externo") or any(hecho[q].get("externo") for q in range(1, t) if q in hecho)) and len(pagos) == t - 1 > 0 and "01" in este and all("01" in x for x in pagos):
            pagado = round(sum(max(0, x.get("07", 0)) - x.get("16", 0) for x in pagos), 2)
            antes_, de_mas = de_mas, round(este.get("05", 0) - pagado, 2)
            if abs(mas := de_mas) > CASI and abs(mas - antes_) > CASI:  # si es la misma del trimestre de antes, ya está dicho
                sale.append((t, ("ojo", f"El 130 del {t}T de {año} resta {eur(este.get('05', 0))} por lo ya pagado ese año (casilla 05), y en {'el justificante' if t == 2 else 'los justificantes'} "
                                        f"de antes hay {eur(pagado)}: se pagaron {eur(abs(mas))} de {'menos' if mas > 0 else 'más'}, si no hubo otra declaración de esos trimestres. "
                                        "En la renta del año se arregla solo: allí se resta lo que de verdad se pagó.")))
    return sale


def _sin_sueldos(año, p):
    """[(trimestre, (gravedad, texto))] de los que se presentaron con otro programa y cuyo 111 declaró unos sueldos que aquí no están apuntados: es un gasto que falta, y
    Hacienda no lo dice. De los trimestres de los que aquí hay algo: si no hay nada, ya se avisa de que falta todo. Lo que baila de un mes a otro (se declaran al pagarlos)
    no cuenta: tiene que faltar al menos la cuarta parte."""
    from .retenciones import modelo_111

    hay = {x["t"] for x in (*p["ingresos"], *p["gastos"])}
    dicen = {q: (c["111"].get("02", 0) + c["111"].get("05", 0), modelo_111(q, p["gastos"]).get("02", 0)) for q, c in sorted(p["hecho"].items()) if q in hay and c.get("externo") and c.get("111")}
    return [(q, ("revisa", texto)) for q, (declarado, aqui) in dicen.items() if (texto := faltan_sueldos(año, q, declarado, aqui))]


def faltan_sueldos(año, t, declarado, hay):
    from .importes import eur

    if declarado - hay < max(CASI, declarado / 4):
        return ""
    return (f"El 111 del {t}T de {año} declaró {eur(declarado)} de sueldos y en los gastos de ese trimestre {f'solo hay {eur(hay)}' if hay else 'no hay ninguno'}. Si faltan, escríbelos en "
            "«Gastos sin factura» de su trimestre: sin ellos, el beneficio del año sale de más, y con él lo que se paga.")


def avisos_de_lo_que_se_arrastra(año, hecho, de_antes=None):
    """[(gravedad, texto)]: lo de `_arrastres`, para el resumen del año y para «Venir de otro programa»."""
    return [x for _, x in _arrastres(año, hecho, de_antes)]


def sin_su_130(p, t):
    """[(trimestre, euros)] de los que se presentaron con otro programa sin que se sepa qué 130, y que el del trimestre `t` da por pagados: lo que sale aquí
    para ellos. Si el justificante de uno posterior lo dice (su casilla 05), se sabe."""
    from .pagos_130 import agraria

    if p["datos"]["sociedad"] or p["datos"]["modulos"] or agraria(p["datos"]):
        return []
    fuera = {q: c for q, c in p["hecho"].items() if c.get("externo") and q < t}
    sabido = max((q for q, c in fuera.items() if _con_130(c)), default=0)
    sale = []
    for q in sorted(q for q in fuera if q > sabido and not getattr(p["modelos"][q - 1][1], "no_toca", "")):
        suyos = [m[q] for m in p["130s"].values() if q in m] or [p["modelos"][q - 1][1]]
        if (n := round(sum(max(0, m.get("07", 0)) - m.get("16", 0) for m in suyos), 2)) > 0:
            sale.append((q, n))
    return sale


def _con_130(c):
    return any("01" in x for x in (c.get("130") or {}, *(c.get("participes") or {}).values()))


def rebaja(hecho):
    """Los euros que bajan los 130 de ese año presentados con otro programa por lo que se ganó el anterior (casilla 13), si alguno los lleva: es lo
    mismo en los cuatro."""
    return next((n for c in hecho.values() if c.get("externo") for x in (c.get("130") or {}, *(c.get("participes") or {}).values()) if (n := x.get("13"))), 0)


def _faltan(t, p):
    """[(de quién, lo declarado que no está aquí)] en los 130 del trimestre `t` (`trimestre.lo_que_falta`): el del negocio o los de quienes forman la comunidad."""
    from .atribucion import llamarlo

    suyos = [(llamarlo(x), p["130s"].get(x["clave"], {}).get(t)) for x in p["participes"]]
    return [(quien, m.falta) for quien, m in [("", p["modelos"][t - 1][1]), *suyos] if m is not None and getattr(m, "falta", None)]


def avisos_del_año(año, p):
    """[(gravedad, texto)] para el resumen del año: con lo de esos trimestres sin traer, el 390, el 347, los libros y la renta salen de menos."""
    from .importes import eur
    from .pasos import seguidos

    def cuanto(c):  # en una comunidad de bienes, entre todos
        return round(sum(max(0, falta[c]) for _, falta in faltan), 2)

    sueldos = [x for _, x in _sin_sueldos(año, p)]
    if not (faltan := _faltan(4, p)):
        return sueldos
    fuera = [q for q, c in sorted(p["hecho"].items()) if c.get("externo")]
    que = seguidos([f"{eur(n)} de {x}" for c, x in (("01", "ventas"), ("02", "gastos"), ("06", "retenciones de los clientes")) if (n := cuanto(c))])
    return [("antes", f"El {seguidos([f'{q}T' for q in fuera])} de {año} se {'presentó' if len(fuera) == 1 else 'presentaron'} con otro programa y aquí faltan {que} de lo que se "
                      f"declaró. El 390, el 347, los libros y la renta tienen que llevar lo de todo el año: {DONDE}.")] + sueldos


# ---------------------------------------------------------------- qué facturas entraron de verdad en lo presentado con otro programa

def leer_recibidas(fichero):
    """Las facturas del libro de recibidas de otro programa (`del_libro.leer`, que entiende el de Hacienda, el de Tugesto o cualquier hoja por sus títulos).
    Hace falta que diga cuándo se apuntó cada una: es la fecha que decide en qué trimestre se dedujo."""
    from .del_libro import leer
    from .importar import NoSeEntiende as NoEsUnLibro

    try:
        filas = [x for x in leer(fichero)["filas"] if x["apuntada"]]
    except NoEsUnLibro as e:
        raise NoSeEntiende(f"{getattr(fichero, 'name', fichero)}: {e}") from None
    if filas:
        return filas
    # el libro de gastos del IRPF trae la columna, pero en blanco: no era «ninguna factura está en el libro»
    raise NoSeEntiende("Ese libro no trae ninguna factura con su fecha de registro (o de recepción), que es la que dice en qué trimestre entró: "
                       "hace falta el libro de facturas recibidas del IVA.")


def _casar(filas, facturas):
    """{id de factura: fila del libro}. Primero, las que llevan el mismo número; después, las que lo llevan escrito de otra forma (el otro
    programa le pone delante la serie o el año: uno es el final del otro, por partes enteras); y si el número no casa, por NIF, fecha de
    la factura y total. Cada factura, con una fila como mucho.

    Antes bastaba con que el número de la factura fuera el final del del libro letra a letra, y se tomaba la primera que saliera: la
    fila «2026/11» se llevaba la factura «1» (y la «11» se quedaba sin fila). Y el mismo número en una factura de otro año y de otro
    importe (hay quien vuelve a empezar la numeración cada año) no es la misma factura; entre varias, la de fecha más cercana."""
    from datetime import date

    from .bandeja import _trozos as trozos
    from .importes import solo_codigo

    libres, sale = {f["id"]: f for f in facturas}, {}

    def num(f):
        return solo_codigo(f["datos"].get("numero_factura"))

    def total(f):
        try:
            return float(f["datos"].get("total") or 0)
        except (TypeError, ValueError):
            return 0.0

    def del_proveedor(fila):
        return [f for f in libres.values() if solo_codigo_nif(f["datos"].get("nif_emisor") or "") == fila["nif"]]

    def es_otra(fila, f):
        suya, del_libro = (f["datos"].get("fecha") or "")[:4], (fila["documento"] or "")[:4]
        return bool(suya and del_libro and suya != del_libro and abs(total(f) - fila["total"]) >= 0.02)

    def lejos(fila, f):
        try:
            return abs((date.fromisoformat(f["datos"].get("fecha") or "") - date.fromisoformat(fila["documento"] or fila["registro"])).days)
        except ValueError:
            return 10 ** 6

    def acaba_igual(fila, f):
        corto, largo = sorted((trozos(fila["numero"]), trozos(f["datos"].get("numero_factura"))), key=len)
        return bool(corto) and len(corto) < len(largo) and largo[-len(corto):] == corto

    def tomar(fila, candidatas):
        if not candidatas:
            return False
        f = min(candidatas, key=lambda f: lejos(fila, f))
        sale[f["id"]] = fila
        del libres[f["id"]]
        return True

    sin_numero = []
    for fila in filas:  # primero, todas las que llevan el mismo número: que no se las lleve otra fila que solo acaba igual
        n = solo_codigo(fila["numero"])
        if not (n and tomar(fila, [f for f in del_proveedor(fila) if num(f) == n and not es_otra(fila, f)])):
            sin_numero.append(fila)
    for fila in sin_numero:
        n = solo_codigo(fila["numero"])
        acaban = [f for f in del_proveedor(fila) if len(n) >= 5 and num(f) and acaba_igual(fila, f) and not es_otra(fila, f)]
        if len(acaban) == 1 and tomar(fila, acaban):  # si son varias, no se sabe cuál: por fecha y total
            continue
        if fila["documento"]:
            tomar(fila, [f for f in del_proveedor(fila) if f["datos"].get("fecha") == fila["documento"] and abs(total(f) - fila["total"]) < 0.02])
    return sale


def incluidas(b, fichero, año, filas=None):
    """Con el libro de recibidas del programa con el que se presentaron los trimestres de `año`, decide qué facturas entraron de verdad
    en cada uno (por su fecha de registro, no la de la factura) y lo guarda en los trimestres presentados con otro programa. Lo que el
    libro registra en un trimestre aún abierto irá a ese; lo que no casa con el libro se queda donde estaba (y se dice cuántas son). Devuelve un resumen: {t: {"antes", "ahora", "entran",
    "salen"}} y las filas del libro de esos trimestres que no están en la carpeta.

    Una factura va en un solo trimestre presentado. La que el libro registra en un trimestre de este año y estaba en uno de otro año
    (una de diciembre registrada en enero) sale de aquel si se dio por presentado con otro programa: estaba allí solo por su fecha
    (`de_otros` en el resumen). Si aquel se presentó con este programa, se queda allí y no entra aquí (`ya_presentadas`). Antes quedaba
    en los dos, y su gasto y su IVA contaban en los dos años.

    `filas`: las del libro, si ya se han leído (`del_libro.leer`)."""
    from .cuentas import _turno

    filas = [x for x in (leer_recibidas(fichero) if filas is None else filas) if x["registro"][:4] == str(año)]
    if not filas:
        raise NoSeEntiende(f"El libro no trae facturas registradas en {año}.")
    with _turno, b.turno():
        cierres = b.cierres
        externos = {t: c for t, c in cierres.get(año, {}).items() if c.get("externo")}
        if not externos:
            raise NoSeEntiende(f"No hay trimestres de {año} presentados con otro programa.")
        facturas = [f for f in b.todas() if f["estado"] != "apartada"]
        casadas = _casar(filas, facturas)
        # dónde está ya cada factura, fuera de los trimestres de este año presentados con otro programa (que son los que se rehacen)
        # («tardias»: su IVA ya se dedujo allí, porque llegó con su año presentado)
        en_otro = {i: (a, q) for a, ts in cierres.items() for q, c in ts.items() if a != año or q not in externos
                   for i in (*c.get("facturas", []), *c.get("tardias", []))}
        fijas = {i for i in casadas if i in en_otro and not cierres[en_otro[i][0]][en_otro[i][1]].get("externo")}  # presentadas con este programa
        resumen = {}
        for t, c in sorted(externos.items()):
            antes = c.get("facturas", [])
            suyas = {i for i, fila in casadas.items() if (int(fila["registro"][5:7]) - 1) // 3 + 1 == t}
            # las que casan, al trimestre en que el otro programa las registró; las que no casan (el libro las apunta de otra forma, o no
            # están), se quedan donde estaban: moverlas a un trimestre abierto podría deducirlas dos veces
            ahora = sorted(suyas - fijas | {i for i in antes if i not in casadas})
            resumen[t] = {"antes": len(antes), "ahora": len(ahora), "entran": sorted(set(ahora) - set(antes)), "salen": sorted(set(antes) - set(ahora)),
                          "ids": ahora, "de_otros": sorted(i for i in suyas - fijas if i in en_otro), "ya_presentadas": sorted(suyas & fijas)}
            c["facturas"], c["incluidas_de"] = ahora, str(fichero.name if hasattr(fichero, "name") else fichero)
        for i in {i for r in resumen.values() for i in r["de_otros"]}:  # salen del trimestre de otro año en que se daban por presentadas
            de = cierres[en_otro[i][0]][en_otro[i][1]]
            de["facturas"] = [x for x in de["facturas"] if x != i]
        b.cierres = cierres
    presentadas = {i for r in resumen.values() for i in r["ids"]} | fijas
    for r in resumen.values():  # las que salen y no entran en otro presentado: van al primer trimestre abierto
        r["abiertas"] = [i for i in r.pop("salen") if i not in presentadas]
        r["salen"] = r["abiertas"]
    for t, r in resumen.items():
        r["sin_casar"] = sum(1 for i in externos[t]["facturas"] if i not in casadas)
    sin = [x for x in filas if x not in casadas.values() and (int(x["registro"][5:7]) - 1) // 3 + 1 in externos]
    return resumen, sin
