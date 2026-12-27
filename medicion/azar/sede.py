"""Los ficheros para la sede de muchos negocios inventados, los justos para que entre todos rellenen todo lo que el programa sabe rellenar. Son los
que se mandan al servicio de validación de la AEAT (`scripts/servalidos.py preparar CARPETA --al-azar 300`): lo que su formulario no admite no
lo puede decir ninguna comprobación de aquí."""

import multiprocessing
import random
from collections import Counter

from .comun import aparte
from .corregir import Presentado, cambia, corrige
from .mundo import SIGNOS, Mundo, montar


def _lleva(modelo, año, texto):
    """Sus casillas con importe (y su signo) y lo que marca."""
    from facturas import ficheros_aeat as F

    campos, casillas = F.leer(texto, modelo, año)
    marcas = {(modelo, *k, v.strip()) for k, v in campos.items() if len(v.strip()) in (1, 2) and v.strip() not in ("0", "00")}
    return marcas | {(modelo, k, v > 0) for k, v in casillas.items() if v}


def ficheros(semilla):
    """[{caso, modelo, año, periodo, nombre, texto, lleva}] de un negocio."""
    from facturas import ficheros_aeat as F

    with aparte() as d:
        m = montar(semilla, d / "carpeta")
        hechos = [(*F.partes_clave(clave, t), texto) for t in range(1, 5) for clave, texto in F.hacer(m.b, m.año, t)[0].items()]
        del_año, _ = F.hacer_anual(m.b, m.año)
        sale = []
        for modelo, periodo, quien, texto in hechos + ([("390", "0A", "", del_año)] if del_año else []):
            sale.append({"caso": f"azar-{semilla}-{m.clase}", "modelo": modelo, "año": m.año, "periodo": periodo, "texto": texto,
                         "nombre": f"{m.año}_{periodo}_{modelo}{f'_{quien}' if quien else ''}.txt", "lleva": _lleva(modelo, m.año, texto)})
        return sale


def correcciones(semilla):
    """Los de corregir lo ya presentado (`corregir`): las rectificativas del 303 y las complementarias de los demás."""
    with aparte() as d:
        m, r, hechos = Mundo(semilla, d / "carpeta").crear(0).declara(), random.Random(f"sede {semilla}"), []
        p = Presentado(m.b, {m.año: (hasta := r.choice([2, 3, 4]))})
        for _ in range(5):
            cambia(m, r, hasta)
        m.guarda()
        corrige(p, r, p.hoy(), Counter(), hechos)
        return [{"caso": f"corregir-{semilla}-{m.clase}", "modelo": x["modelo"], "año": año, "periodo": x["periodo"], "nombre": nombre, "texto": texto,
                 "lleva": _lleva(x["modelo"], año, texto) | {(x["modelo"], x["clase"], *(s[k] > 0 for k in ("pagar", "devolver", "compensar")))}}
                for año, x, s, nombre, texto in hechos]


VUELTAS = ("todo el año", "de temporada", "a medias")


def de_la_orden(x):
    """(actividad de la Orden de módulos, año, vuelta, vez): su 131 y, si tiene módulos de IVA, sus 303 a cuenta y el del 4.º trimestre, que liquida el año. Sus tablas
    aquí salen del BOE; las que lleva el formulario de Hacienda, y sus cuentas, tienen que dar lo mismo. `vuelta`: abierta todo el año, de temporada o empezada
    o dejada a mitad de año. `vez`: otra, con otros números."""
    from facturas import ficheros_aeat as F
    from facturas import modulos

    epigrafe, año, vuelta, vez = x
    a = modulos.actividad(año, epigrafe)

    def escrito(cuenta):
        return {s: f"{n:g}".replace(".", ",") for s, n in cuenta.items()}
    with aparte() as d:
        m = Mundo(f"{epigrafe} {vuelta} {vez}", d / "carpeta", año=año, clase="modulos" if a.get("iva") else "modulos_recargo", con_fondos=False)
        r = m.r
        enero = {s: next((r.choice(hay[1:]) for parte, hay in SIGNOS if parte in s), 1) for s in modulos.signos(a)}
        for s in enero:  # el titular solo o con su cónyuge a media jornada; y algo que no sea un número redondo
            if "no asalariado" in s:
                enero[s] = r.choice([1, 1.25])
            elif s in ("potencia electrica", "carga vehiculos", "superficie local"):
                enero[s] += r.choice([.15, .35, .5])
            elif s == "superficie horno":
                enero[s] = r.choice([0, 2.5, 4.68, 6])
        if "personal empleado reparacion" in enero:  # parte de los que hay
            enero["personal empleado reparacion"] = min(enero["personal empleado reparacion"], enero["personal asalariado"] + 1)
        m.datos, m.bienes = {"metodo_irpf": "modulos", "epigrafe": "", "regimen_iva": m.datos["regimen_iva"]}, []
        transporte = r.choice(["un_vehiculo", "tractocamiones", "un_tractocamion", ""]) if epigrafe.startswith(("722", "757")) else ""
        vehiculos = "1" if transporte.startswith("un_") or epigrafe.startswith("721") else r.choice(["2", "3"]) if transporte or epigrafe.startswith(("722", "757")) else r.choice(["0", "1"])
        m.modulos = {"epigrafe": epigrafe, "poblacion": r.choice(["1500", "4000", "20000", "150000"]), "un_local": r.choice(["si", ""]), "vehiculo": r.choice(["si", ""]),
                     "transporte": transporte, "vehiculos": vehiculos, "personas": r.choice(["", "1", "3"])}
        if modulos.comisiones(a):
            m.modulos |= {f"comisiones{t}": r.choice(["0", "120,55", "500", "1033,33"]) for t in (1, 2, 3, 4)}
        horas, asalariados = {}, modulos.asalariadas(a, enero)
        if vuelta and r.random() < .5:  # quién trabaja sin sueldo, por sus horas
            horas = {"horas_titular": 1800, "horas_conyuge": r.choice([0, 700, 1800]), "titular_discapacidad": r.random() < .5}
        media, trimestres = {s: n * r.choice([1, .5]) for s, n in enero.items()}, (1, 4)
        if VUELTAS[vuelta] == "de temporada":
            dias, antes, capacidad = r.choice([(0, 40, 90, 20), (0, 20, 25, 0), (30, 60, 60, 30)]), r.choice([55, 110, 170]), "6x4, 3x2"
            m.modulos |= {"temporada": str(sum(dias)), "dias_antes": str(antes), **{f"dias{t}": str(n) for t, n in enumerate(dias, 1)}}
            enero = {s: round(n * antes / 365, 2) if any(p in s for p in ("personal", "superficie", "maquinas")) else n for s, n in enero.items()}
            horas, asalariados = {}, modulos.asalariadas(a, enero)
            if "mesas" in enero:
                m.modulos["mesas_capacidad"] = capacidad
                enero["mesas"] = modulos.mesas({"mesas_capacidad": [(6, 4), (3, 2)], "dias_antes": antes, "temporada": sum(dias)})
            media, trimestres = {}, (2, 4)
        elif VUELTAS[vuelta] == "a medias":
            m.modulos |= r.choice([{"alta": f"{año}-05-12"}, {"baja": f"{año}-08-20"}, {"alta": f"{año}-02-03", "baja": f"{año}-10-30"}, {"inicio": str(año - 1)}])
            media, trimestres = {}, (2, 3, 4)
        if horas:
            enero["personal no asalariado"] = modulos.no_asalariados(horas, asalariados)
            m.modulos |= {k: ("si" if v else "") if v is True or v is False else str(v) for k, v in horas.items()}
        m.modulos |= {"enero": escrito(enero), "media": escrito(media)}
        m.guarda()
        m.declara()
        sale = []
        for t in trimestres:
            textos, problemas = F.hacer(m.b, año, t)
            for clave, texto in textos.items():
                modelo, periodo, _ = F.partes_clave(clave, t)
                if modelo in ("131", "303"):
                    sale.append({"caso": f"orden-{epigrafe[:30]}-{vuelta}".replace("/", "-"), "modelo": modelo, "año": año, "periodo": periodo, "texto": texto,
                                 "nombre": f"{año}_{periodo}_{modelo}.txt", "lleva": _lleva(modelo, año, texto)})
            sale += [{"caso": f"{epigrafe[:30]}, {VUELTAS[vuelta]}, {t}.º trimestre", "problema": p} for p in problemas if "Hechos, pero hay" not in p]
        return sale


def todas_las_actividades(año, vez=0, procesos=6):
    """(ficheros, problemas) de todas las actividades de la Orden de ese año, de las tres maneras."""
    from facturas import modulos

    with multiprocessing.Pool(procesos) as p:
        todos = [x for xs in p.imap(de_la_orden, [(e, año, v, vez) for e, _ in modulos.actividades(año) for v in range(len(VUELTAS))], chunksize=2) for x in xs]
    return [x for x in todos if "texto" in x], [f"{x['caso']}: {x['problema']}" for x in todos if "problema" in x]


def _de(x):
    hacer, semilla = x
    return hacer(semilla)


def los_justos(cuantos, tope=130, desde=1, procesos=6):
    """De los de `cuantos` negocios, primero el que más cosas rellena, luego el que más añade… hasta que ninguno añade nada (o van `tope`)."""
    with multiprocessing.Pool(procesos) as p:
        todos = [x for xs in p.imap_unordered(_de, [(que, s) for s in range(desde, desde + cuantos) for que in (ficheros, correcciones)], chunksize=2) for x in xs]
    todos.sort(key=lambda x: (x["caso"], x["nombre"]))
    sale, vistas = [], set()
    while todos and len(sale) < tope:
        x = max(todos, key=lambda x: len(x["lleva"] - vistas))
        if not x["lleva"] - vistas:
            break
        sale.append(x)
        vistas |= x["lleva"]
        todos.remove(x)
    return sale, len(set().union(*(x["lleva"] for x in todos)) - vistas)
