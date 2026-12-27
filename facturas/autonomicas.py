"""Deducciones autonómicas del IRPF (las de las 15 comunidades de régimen común), con las reglas de `datos/renta/autonomicas_<año>.json`.

Ese fichero sale del «Manual práctico de Renta. Parte 2. Deducciones autonómicas» de la AEAT: por comunidad, las deducciones que se pueden
calcular con lo que el programa sabe de la persona («calculadas»: por cada hijo nacido, un importe fijo, por persona a cargo o un
porcentaje de un gasto, con sus límites de renta, edad o discapacidad) y las demás («no_calculadas»: piden datos que aquí no están, como
una inversión o vivir en un municipio pequeño), que se enseñan para que una persona las mire y las escriba ya calculadas. Cada una lleva
su norma y la página del manual de donde sale, y su «duda» si algo no se puede saber del todo (incompatibilidades, convivencia…).

Las cifras son las del manual del año que dice el fichero; los cambios de las leyes de cada comunidad para el año siguiente se ven al
salir el manual nuevo."""

import json
from pathlib import Path

from .importes import coma
from .importes import eur as _eur

DATOS = Path(__file__).parent / "datos" / "renta"
GASTOS = {
    "alquiler": "alquiler de la vivienda habitual",
    "guarderia": "guardería o escuela infantil",
    "educativos": "gastos educativos",
    "donativos_autonomicos": "donativos a fines de la comunidad",
}
TIPOS = {"por_hijo_nacido", "fijo", "por_persona", "porcentaje"}
QUIEN = {
    "hijo_menor",
    "hijo",
    "hijo_discapacidad",
    "ascendiente_65",
    "ascendiente_75",
    "ascendiente_discapacidad",
}


def reglas(año):
    """{comunidad: {"calculadas": [...], "no_calculadas": [...]}} y de qué manual salen, o None si no están para ese año (ni el anterior)."""
    for a in (año, año - 1):
        f = DATOS / f"autonomicas_{a}.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    return None


def comprobar(todas):
    """Errores de forma del fichero de reglas (para las pruebas): [texto]."""
    mal = []
    for cc, x in todas["comunidades"].items():
        ids = set()
        for r in x["calculadas"]:
            donde = f"{cc}/{r.get('id')}"
            if r.get("id") in ids:
                mal.append(f"{donde}: id repetido")
            ids.add(r.get("id"))
            if r.get("tipo") not in TIPOS:
                mal.append(f"{donde}: tipo «{r.get('tipo')}»")
            if not str(r.get("fuente", "")).startswith(
                "https://sede.agenciatributaria.gob.es/"
            ):
                mal.append(f"{donde}: sin fuente del manual")
            if r.get("tipo") == "porcentaje" and (
                r.get("gasto") not in GASTOS
                or not isinstance(r.get("pct"), (int, float))
            ):
                mal.append(f"{donde}: porcentaje sin gasto o pct")
            if r.get("tipo") == "por_persona" and r.get("quien") not in QUIEN:
                mal.append(f"{donde}: quien «{r.get('quien')}»")
            if (
                r.get("tipo") in ("por_hijo_nacido", "por_persona") and not r.get("importes_parto")
                and not isinstance(r.get("importe"), (int, float))
                and not isinstance(r.get("importes"), list)
                and not (r.get("condiciones") or {}).get("tramos_base") and not (r.get("condiciones") or {}).get("tramos_tope_por_hijo")
            ):
                mal.append(f"{donde}: sin importe")
            if (
                r.get("tipo") == "fijo"
                and not isinstance(r.get("importe"), (int, float))
                and not isinstance(r.get("importes"), dict)
                and not (r.get("condiciones") or {}).get("tramos_base") and not (r.get("condiciones") or {}).get("tramos_tope_por_hijo")
            ):
                mal.append(f"{donde}: sin importe")
        for r in x["no_calculadas"]:
            if not r.get("nombre") or not str(r.get("fuente", "")).startswith(
                "https://"
            ):
                mal.append(f"{cc}: no calculada sin nombre o fuente")
    return mal


def _base(c, cond):
    """La base que dice la deducción para sus límites de renta (algunas restan el mínimo personal y familiar: autonómico, 0520, o
    estatal, 0519)."""
    g = lambda k: c.get(k, 0) or 0  # noqa: E731
    return {"imponible": g("0435") + g("0460"), "imponible_general": g("0435"), "liquidable": g("0500") + g("0510"),
            "liquidable_general": g("0500"), "imponible_menos_minimo": g("0435") + g("0460") - g("0520"),
            "liquidable_menos_minimo": g("0500") + g("0510") - g("0520"),
            "imponible_general_menos_minimo_estatal": g("0435") - g("0519")}[cond.get("base", "imponible")]


def _por_tramos(tramos, base):
    for hasta, v in tramos:
        if hasta is None or base <= hasta:
            return v
    return 0


def _hijos_menores(d, año, edad_max, edad_min=0):
    return sum(1 for a, _ in d["hijos"] if edad_min <= año - a <= edad_max)


def _cumple(cond, d, edad):
    """True si la persona cumple los requisitos personales; None si falta la edad para saberlo."""
    if ("edad_max" in cond or "edad_min" in cond) and edad is None:
        return None
    if edad is not None and (("edad_max" in cond and edad > cond["edad_max"]) or ("edad_min" in cond and edad < cond["edad_min"])):
        return False
    if cond.get("discapacidad_min") and int(d.get("discapacidad") or 0) < cond["discapacidad_min"]:
        return False
    if cond.get("familia_numerosa") and not d.get("familia_numerosa"):
        return False
    if cond.get("hijos_exactos") is not None and len(d["hijos"]) != cond["hijos_exactos"]:
        return False
    if cond.get("monoparental") and not ((d.get("monoparental") or d.get("conjunta") == "monoparental") and d["hijos"]):
        return False
    return True


def _una(r, d, c, año, conjunta, edad):
    """(importe, cómo sale) de una deducción calculada, o None si no toca; "edad" si falta la edad para saberlo."""
    cond = r.get("condiciones") or {}
    base = _base(c, cond)
    limite = cond.get("base_max_conjunta") if conjunta and cond.get("base_max_conjunta") is not None else cond.get("base_max_individual")
    if limite is not None and base > limite:
        return None
    # requisitos personales: los de la deducción o los de alguna de sus «alternativas» (menor de 36 años, o con discapacidad, o…)
    opciones = [cond | alt for alt in cond["alternativas"]] if cond.get("alternativas") else [cond]
    cumple = [_cumple(o, d, edad) for o in opciones]
    if not any(cumple):
        return "edad" if None in cumple else None
    tramos = cond.get("tramos_base_conjunta") if conjunta and cond.get("tramos_base_conjunta") else cond.get("tramos_base")
    valor = _por_tramos(tramos, base) if tramos else None
    uno = r["importe_conjunta"] if conjunta and r.get("importe_conjunta") is not None else r.get("importe", 0)
    if r.get("importe_monoparental") is not None and d.get("monoparental") and d["hijos"]:  # el progenitor de una familia monoparental
        uno = r["importe_monoparental"]
    importe, como, de_hijos = 0.0, "", False
    if r["tipo"] == "por_hijo_nacido":
        de_hijos = True
        todos = sorted(d["hijos"], key=lambda h: (h[0], h[1] or 0))
        siguientes = int(r.get("años_siguientes") or 0)
        for i, (a, mes) in enumerate(todos, 1):
            if not año - siguientes <= a <= año:
                continue
            lista = r.get("importes_siguientes") if a < año and r.get("importes_siguientes") else r.get("importes")
            v = valor
            if a < año and cond.get("tramos_base_siguientes"):  # los años siguientes, con sus propios tramos
                v = _por_tramos(cond["tramos_base_siguientes"], base)
            v = v[min(i, len(v)) - 1] if isinstance(v, list) else v
            n = v if v is not None else (lista[min(i, len(lista)) - 1] if lista else uno)
            if r.get("extra_multiple") and a == año and mes and sum(1 for h in todos if h == (a, mes)) > 1:
                n += r["extra_multiple"]
            importe += n
        como = "por los hijos nacidos o adoptados " + (f"este año y los {siguientes} anteriores" if siguientes else "este año")
        if r.get("importes_parto"):  # por parto según cuántos hijos (1, 2, 3 o más), no por hijo
            partos = {}
            for a, mes in todos:
                if a == año:
                    partos[(a, mes)] = partos.get((a, mes), 0) + 1
            tabla = r["importes_parto"]
            importe = sum(tabla[min(n, len(tabla)) - 1] if mes else tabla[0] * n for (a, mes), n in partos.items())
            como = "por cada parto o adopción de este año, según cuántos hijos"
    elif r["tipo"] == "fijo":
        importe = r["importes"].get(d.get("familia_numerosa") or "", 0) if isinstance(r.get("importes"), dict) else (valor if valor is not None else uno)
        de_hijos = bool(cond.get("familia_numerosa"))
    elif r["tipo"] == "por_persona":
        cuantos = {"hijo_menor": _hijos_menores(d, año, r.get("edad_hijo_max", 17), r.get("edad_hijo_min", 0)), "hijo": len(d["hijos"]),
                   "hijo_discapacidad": d["hijos_discapacidad"], "ascendiente_65": d["ascendientes_65"] + d["ascendientes_75"],
                   "ascendiente_75": d["ascendientes_75"], "ascendiente_discapacidad": d["ascendientes_discapacidad"]}
        quienes = r["quien"] if isinstance(r["quien"], list) else [r["quien"]]
        n = sum(cuantos[q] for q in quienes)
        cada = valor if valor is not None else uno
        importe, de_hijos = n * cada, all(q.startswith("hijo") for q in quienes)
        como = f"{n} × {_eur(cada)}" if n else ""
    else:  # porcentaje de un gasto
        gasto = d.get(r["gasto"]) or 0
        pct = valor if valor is not None else r["pct"]
        importe = gasto * pct / 100
        tope = r.get("tope_conjunta") if conjunta and r.get("tope_conjunta") is not None else r.get("tope")
        hijos = _hijos_menores(d, año, r.get("hijos_edad_max", 17), r.get("hijos_edad_min", 0))
        por_hijo = r.get("tope_por_hijo")
        tt = cond.get("tramos_tope_por_hijo_conjunta") if conjunta and cond.get("tramos_tope_por_hijo_conjunta") else cond.get("tramos_tope_por_hijo")
        if tt:  # el tope por hijo baja con la renta
            por_hijo = _por_tramos(tt, base)
        if r.get("tope_por_hijo_familia_numerosa") and d.get("familia_numerosa"):  # el de las familias numerosas no depende de la renta
            por_hijo = r["tope_por_hijo_familia_numerosa"]["conjunta" if conjunta else "individual"]
        if por_hijo is not None:
            tope = por_hijo * hijos
        if r.get("tope_dos_hijos") and hijos >= 2:
            tope = r["tope_dos_hijos"]
        if tope is not None:
            importe = min(importe, tope)
        como = f"{coma(pct)} % de {_eur(gasto)}" + (f", hasta {_eur(tope)}" if tope is not None else "")
        de_hijos = r["gasto"] in ("guarderia", "educativos")
    if r["tipo"] != "porcentaje":
        tope = r.get("tope_conjunta") if conjunta and r.get("tope_conjunta") is not None else r.get("tope")
        if tope is not None:
            importe = min(importe, tope)
    desde = cond.get("rebaja_desde_conjunta") if conjunta and cond.get("rebaja_desde_conjunta") is not None else cond.get("rebaja_desde")
    if desde is not None and limite is not None and desde < base <= limite:  # baja en línea recta hasta el límite de renta
        importe *= (limite - base) / (limite - desde)
        como = (como + "; " if como else "") + f"rebajada por la renta (entre {_eur(desde)} y {_eur(limite)})"
    if r.get("compartida") and de_hijos and d.get("hijos_compartidos"):
        importe /= 2
        como = (como + "; " if como else "") + "a medias con el otro progenitor"
    return round(importe, 2), como


def _grupo(r):
    """Las deducciones del mismo grupo cuentan lo mismo (los mismos hijos nacidos, el mismo gasto): de ellas se toma la mayor."""
    return "hijos_nacidos" if r["tipo"] == "por_hijo_nacido" else f"gasto:{r['gasto']}" if r["tipo"] == "porcentaje" else None


def aplicar(todas, comunidad, d, c, año, quitar=()):
    """Las deducciones calculadas de `comunidad` que tocan: ([{id, nombre, norma, fuente, importe, como, duda}], avisos).
    `d`: los datos de la persona (`renta.leer`); `c`: las casillas de la base (0435, 0460, 0500, 0510); `quitar`: ids que la persona
    quita (por ejemplo, por una incompatibilidad con otra que prefiere).

    Varias deducciones sobre el mismo gasto o los mismos hijos nacidos (alquiler general y de familia numerosa, nacimiento y adopción…)
    no se suman: se toma la mayor y se avisa, porque el programa no sabe a qué parte del gasto o a qué hijo toca cada una."""
    x = (todas or {}).get("comunidades", {}).get(comunidad)
    if not x:
        return [], []
    conjunta = bool(d["conjunta"])
    edad = año - d["nacimiento"] if d.get("nacimiento") else None
    salen, avisos = [], []
    for r in x["calculadas"]:
        if r["id"] in quitar:
            continue
        hecho = _una(r, d, c, año, conjunta, edad)
        if hecho == "edad":
            avisos.append(f"{r['nombre']}: depende de la edad; escribe el año de nacimiento.")
        elif hecho and hecho[0] > 0:
            salen.append({"id": r["id"], "nombre": r["nombre"], "norma": r.get("norma", ""), "fuente": r["fuente"], "importe": hecho[0],
                          "como": hecho[1], "duda": r.get("duda", ""), "grupo": _grupo(r)})
    sale, vistos = [], {}
    for y in sorted(salen, key=lambda y: -y["importe"]):
        if y["grupo"] and y["grupo"] in vistos:
            avisos.append(f"«{y['nombre']}» ({_eur(y['importe'])}) cuenta lo mismo que «{vistos[y['grupo']]}»: se toma solo la mayor. Si te tocan "
                          "las dos por partes distintas, quita una y escribe lo que corresponda en «Otras deducciones».")
            continue
        if y["grupo"]:
            vistos[y["grupo"]] = y["nombre"]
        sale.append({k: v for k, v in y.items() if k != "grupo"})
    orden = [r["id"] for r in x["calculadas"]]
    return sorted(sale, key=lambda y: orden.index(y["id"])), avisos


def no_calculadas(todas, comunidad):
    x = (todas or {}).get("comunidades", {}).get(comunidad)
    return list(x["no_calculadas"]) if x else []
