"""«Paso a paso»: el inicio de quien acaba de empezar (`niveles`). Una cifra, una fecha y lo que falta, por orden.

No calcula ni decide nada: es «Para decidir» (`para_decidir.ver`) contado de otra forma. Lo próximo que hay que pagar a Hacienda con su
fecha; lo que espera a una persona, agrupado en pocos pasos y de lo más grave a lo menos (lo que impide presentar no se pliega ni se
resume); al final, preparar el trimestre. Lo que es solo «para saber», aparte. Pantalla `/resumen` con ese nivel y `/api/pasos`."""

from datetime import date

from .importes import eur, seguidos
from .niveles import aviso, nombres

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
SE_PAGAN = ("303", "309", "130", "131", "111", "115", "202", "200", "369", "100", "102")  # los demás son informativos (390, 190, 180, 184, 347, 349)
TRIMESTRES = ("enero a marzo", "abril a junio", "julio a septiembre", "octubre a diciembre")
MUCHOS = 6  # avisos del trimestre que salen uno a uno; los demás, juntos al final
IGUAL = {"303", "130", "131", "200", "369"}  # los que se presentan aunque no salga nada que pagar
JUNTOS = 31  # días: lo que hay que pagar detrás de lo primero, si es en ese tiempo, se suma en la tarjeta


def dia(s):
    """«2027-02-01» → «1 de febrero» (con el año si no es el de la fecha anterior no hace falta: va siempre cerca)."""
    d = date.fromisoformat(s)
    return f"{d.day} de {MESES[d.month - 1]}"


def _periodo(p):
    """De cuándo es, para decirlo detrás de «los impuestos» o «lo»: «de octubre a diciembre de 2026», «del año 2026»."""
    if p.get("mes"):
        return f"de {p['mes']} de {p['año']}"
    return f"de {TRIMESTRES[p['t'] - 1]} de {p['año']}" if p.get("t") else f"del año {p['año']}"


def _periodos(trimestres):
    """Lo mismo, de varios trimestres: si van seguidos, de una vez («de enero a septiembre de 2026», «de octubre de 2025 a marzo de 2026»)."""
    (año, t), (ultimo_año, ultimo) = trimestres[0], trimestres[-1]
    if 4 * (ultimo_año - año) + ultimo - t == len(trimestres) - 1:
        return (f"de {TRIMESTRES[t - 1].split(' a ')[0]}{f' de {año}' if año != ultimo_año else ''} a {TRIMESTRES[ultimo - 1].split(' a ')[1]} de {ultimo_año}")
    return seguidos([_periodo({"año": a, "t": t}) for a, t in trimestres])


def _nombres(p):
    """Los modelos de un plazo, cada uno con su nombre llano y el número detrás, para ir seguidos en una frase («IVA» y el «Impuesto sobre Sociedades» se
    quedan; «Lo retenido», en minúscula)."""
    suyos = [(m, n.replace("del trimestre", "del mes") if p.get("mes") else n or "modelo " + m) for m, n in nombres(p["modelos"], p.get("iva_del_año")).items()]
    if p.get("pago"):  # de los tres a cuenta de una sociedad, cuál es
        suyos = [(m, n.replace("Pago", p["pago"], 1) if m == "202" else n) for m, n in suyos]
    return [f"{n if n[:2].isupper() or n.startswith('Impuesto sobre') else n[0].lower() + n[1:]} ({m})" for m, n in suyos]


def _sin_apuntar(p):
    """Si es solo el 111 o el 115 de un trimestre en que no hay nada apuntado con retención: lo normal es que no toque (`resumen.que_toca`)."""
    return {*p["modelos"]} <= {*(p.get("sin_retener") or ())}


def _cargo(c):
    """Lo que Hacienda cobra en la cuenta sin que se presente nada (`resumen.que_toca`)."""
    que = c["texto"][0].lower() + c["texto"][1:]
    return f"El {dia(c['fecha'])}, Hacienda cobra en tu cuenta {eur(c['importe']) + f' ({que})' if c['importe'] else f'el {que}, si sale algo'}: no tienes que presentar nada."


def _proximo(p, hoy, cargos=()):
    importes = [(m, i) for m, i in p.get("importes") or () if m in SE_PAGAN]
    que = [f"{x} de cada uno" if p.get("entre") and x.endswith(("(130)", "(131)")) else x for x in _nombres(p)]
    # con el 347 o el 190 no se paga nada: no son «los impuestos» de nadie
    son = "Son los impuestos" if {*p["modelos"]} & {*SE_PAGAN} else "No se paga nada. Es lo que hay que contarle a Hacienda"
    a_cero = bool(importes) and not any(i > 0 or i < 0 and m not in ("130", "131") for m, i in importes)
    return {
        "fecha": p["fecha"],
        "dia": dia(p["fecha"]),
        "dias": (date.fromisoformat(p["fecha"]) - hoy).days,
        "periodo": _periodo(p),
        "enlace": p["enlace"],
        "que": que,
        "dicho": f"{son} {_periodo(p)}: {seguidos(que)}." + (" No hay nada apuntado de esos meses: si no has pagado nada con retención, no se presenta." if _sin_apuntar(p) else ""),
        "a_pagar": round(sum(i for _, i in importes if i > 0), 2),
        "a_favor": round(-sum(i for m, i in importes if i < 0 and m not in ("130", "131")), 2),  # un pago a cuenta en negativo no lo devuelve nadie
        "con_cifras": bool(importes),
        "a_cero": ("igual" if IGUAL & {*p["modelos"]} or p.get("negativas") else "nada") if a_cero else "",
        "impiden": 0 if _sin_apuntar(p) else p.get("antes") or 0,  # de lo que no toca no se dice que falte algo
        "falta": p.get("falta") or "",
        "domiciliar": dia(p["domiciliar"]) if p.get("domiciliar") else "",
        "cargos": [_cargo(c) for c in cargos if c["fecha"] == p["fecha"]],
        "marcar": next((a["datos"] for a in p.get("acciones", ()) if a["accion"] == "presentado"), None),  # lo que no se marca con su trimestre
    }


def vencido(c):
    """(título, explicación) de lo que ya venció y no consta como presentado, para los pasos y para «Para decidir»."""
    suyo = any(a["accion"] == "presentado" for a in c.get("acciones", ()))  # si tiene su propio plazo, se marca aquí mismo
    varios, los = c.get("varios"), "los" if c.get("varios") else "lo"
    return (f"Presenta lo {_periodos(varios) if varios else _periodo(c)}" + (f": {seguidos(_nombres(c))}" if suyo else ""),
            (f"Los plazos acabaron (el último, el {dia(c['fecha'])}) y no constan como presentados. " if varios else
             f"El plazo acabó el {dia(c['fecha'])} y no consta como presentado. ")
            + (f"No se sabe cuánto era: {c['falta']}. " if c.get("falta") else "")
            + (f"{'De alguno' if varios else 'De esos meses'} no hay nada apuntado: si el negocio ya había cerrado, di qué día en «Datos del año» y no se te pide más. "
               if c.get("sin_nada") else "")
            + (f"Ya habías cerrado el negocio, pero el IVA de esos meses hay que presentarlo igual: {c['cerro']}. " if c.get("cerro") and not varios else "")
            + (f"Si {los} presentó tu gestoría u otro programa, trae los justificantes. " if c.get("otro") else "")
            + f"Si ya {los} presentaste{' tú' if c.get('otro') else ''}, márca{los} {'aquí' if suyo else 'allí'}; si no, presénta{los} cuanto antes: "
              "Hacienda cobra un recargo o una multa por el retraso."
            + (f" En el banco se ve pagado {c['pagado']}: lo más probable es que eso ya esté presentado." if c.get("pagado") else ""))


def _despues(proximo, plazos, hoy):
    """Lo que hay que pagar detrás de lo primero en las semanas siguientes: en enero la cifra grande era la del 111 y el 115, que vencen el 20, y los
    del IVA y la renta, diez días después, no salían en ningún sitio. {a_pagar, dia (del último)} o None."""
    otros = [x for x in (_proximo(c, hoy) for c in plazos) if x["a_pagar"] and x["dias"] - proximo["dias"] <= JUNTOS]
    return {"a_pagar": round(sum(x["a_pagar"] for x in otros), 2), "dia": otros[-1]["dia"], "mismo": otros[-1]["fecha"] == proximo["fecha"]} if otros else None


def _luego(c, hoy):
    """Una línea de «Más adelante»: hasta cuándo, cuánto y qué."""
    x = _proximo(c, hoy)
    cuanto = (f"unos {eur(x['a_pagar'])}" if x["a_pagar"] else f"{eur(x['a_favor'])} a tu favor" if x["a_favor"] else "no sale nada que pagar" if x["con_cifras"] else
              "no se paga nada" if not {*c["modelos"]} & {*SE_PAGAN} else "")
    return f"Hasta el {x['dia']}{f', {cuanto}' if cuanto else ''}: {seguidos(x['que'])}{', si has pagado algo con retención: no hay nada apuntado' if _sin_apuntar(c) else ''}."


def plazo(c):
    """Qué hay que presentar y hasta cuándo: «IVA del trimestre (303) e IRPF a cuenta (130), de enero a marzo de 2027: hasta el 20 de abril»."""
    que = seguidos(_nombres(c))
    return f"{que[0].upper()}{que[1:]}, {_periodo(c)}: hasta el {dia(c['fecha'])}"


def ver(b, hoy=None):
    from .para_decidir import FALTA_NOMBRE
    from .para_decidir import ver as para_decidir
    from .resumen import SIN_LEER

    hoy = hoy or date.today()
    d = para_decidir(b, hoy)
    cosas = d["cosas"]
    plazos = sorted((c for c in cosas if c["tipo"] == "plazo" and not c.get("vencido")), key=lambda c: (c["fecha"], not c.get("t")))
    proximo = _proximo(plazos[0], hoy, d["cargos"]) if plazos else None
    if proximo:
        proximo["despues"] = _despues(proximo, plazos[1:], hoy)

    pasos, grupos, de_mas = [], {}, 0
    for c in cosas:
        if c.get("vencido"):  # algo cuyo plazo ya pasó y no consta como presentado: se dice siempre, y no se pliega
            suyo = next((a["datos"] for a in c.get("acciones", ()) if a["accion"] == "presentado"), None)
            titulo, detalle = vencido(c)
            pasos.append({"tipo": "vencido", "n": 1, "grave": True, "enlace": c["enlace"], "titulo": titulo, "detalle": detalle,
                          "boton": "Verlos" if c.get("varios") else "Verlo", "marcar": suyo,
                          "otro": c.get("otro") and {"enlace": c["otro"]["enlace"], "texto": "Traer los justificantes"}})
            continue
        if c["tipo"] == "plazo" or (c["tipo"] in ("aviso", "otro") and c["gravedad"] == "ojo"):
            continue
        if c["id"].endswith(SIN_LEER):  # tiene su propio paso, el primero
            continue
        if c["tipo"] in ("factura", "banco", "agente"):
            if c["tipo"] not in grupos:
                grupos[c["tipo"]] = {"tipo": c["tipo"], "n": 0, "grave": False, "enlace": c["enlace"].split("#")[0], "ejemplos": []}
                pasos.append(grupos[c["tipo"]])
            g = grupos[c["tipo"]]
            g["n"] += 1
            g["grave"] = g["grave"] or c["gravedad"] == "antes"
            if len(g["ejemplos"]) < 2:
                g["ejemplos"].append(c["titulo"])
        elif c["tipo"] == "aviso" and sum(x["tipo"] == "aviso" for x in pasos) >= MUCHOS and c["gravedad"] != "antes":
            de_mas += 1  # lo grave sale siempre, uno a uno
        else:
            pasos.append({"tipo": "corregir" if c.get("corregir") else "nombre" if c["id"] == FALTA_NOMBRE else c["tipo"], "n": 1, "grave": c["gravedad"] == "antes", "enlace": c["enlace"],
                          "titulo": aviso(c["titulo"]) if c["tipo"] in ("aviso", "otro") else c["titulo"], "motivos": c.get("motivos") or []})
    for x in pasos:
        x.update(_dicho(x))
        x.pop("ejemplos", None)
        x.pop("motivos", None)
    sin_leer = sum(1 for _ in b.nuevas())  # lo que llegó del móvil o se dejó en la carpeta: lo primero, porque sin leer no cuenta
    if sin_leer:
        una = sin_leer == 1
        pasos.insert(0, {"tipo": "leer", "n": sin_leer, "grave": False, "enlace": "/",
                         "titulo": "Lee una factura que ha llegado" if una else f"Lee {sin_leer} facturas que han llegado",
                         "detalle": ("Está en la carpeta, pero el programa aún no la ha leído. Se lee" if una else
                                     "Están en la carpeta, pero el programa aún no las ha leído. Se leen") + " con un botón, en «Facturas».",
                         "boton": "Ir a leerla" if una else "Ir a leerlas"})
    elif not b.cierres and b.vacia():  # quien empieza no sabe que lo que compra también va aquí
        pasos.append({"tipo": "anadir", "n": 1, "grave": False, "enlace": "/#anadir", "titulo": "Añade las facturas de lo que compras para el negocio",
                      "detalle": "Casi siempre bajan lo que pagas a Hacienda. Se eligen con un botón, se arrastran o se les hace una foto con el móvil.",
                      "boton": "Añadirlas"})
    if de_mas:
        pasos.append({"tipo": "aviso", "n": de_mas, "grave": False, "enlace": proximo["enlace"] if proximo else "/trimestre",
                      "titulo": f"Mira {de_mas} avisos más del trimestre", "detalle": "No impiden presentarlo, pero conviene leerlos.", "boton": "Verlos"})
    if proximo and (faltan := plazos[0].get("faltan")):  # lo del año: lo de quien declara y lo de cada uno
        pasos.append({"tipo": "datos", "n": 1, "grave": False, "enlace": plazos[0]["enlace"], "titulo": f"Escribe los datos que faltan para lo {proximo['periodo']}",
                      "detalle": f"Hacen falta para esto: {seguidos(_nombres(plazos[0] | {'modelos': faltan}))}. Se escriben una vez: el año que viene ya están.", "boton": "Escribirlos"})
    if proximo:
        pasos.append({"tipo": "preparar", "n": 1, "grave": False, "enlace": proximo["enlace"],
                      "titulo": f"Prepara lo {proximo['periodo']}",
                      "detalle": ("Cuando esté lo anterior. " if pasos else "") + "Verás las cuentas y qué hay que presentar en la web de Hacienda.",
                      # con algo que lo impide, primero eso; lo demás puede no quitarse nunca (hay avisos que solo piden mirarlo), y sin botón no se llegaba al final
                      "boton": "" if any(x["grave"] for x in pasos) else "Prepararlo"})
    for i, x in enumerate(pasos):
        x["ahora"] = i == 0
    saber = [c for c in cosas if c["tipo"] in ("aviso", "otro") and c["gravedad"] == "ojo"]
    # lo de una sociedad con sus cuentas: con este nivel no ve «Contabilidad», y el plazo le corre igual
    con_sus_cuentas = [(x["fecha"], f"Hasta el {dia(x['fecha'])}: {x['que'][0].lower()}{x['que'][1:]} de {x['año']}, que no es de Hacienda: pregúntalo en tu gestoría.")
                       for x in d.get("mercantiles", ())]
    return {
        "negocio": d["negocio"],
        "hoy": d["hoy"],
        "proximo": proximo,
        "venir": not b.cierres,  # aún no hay ningún trimestre presentado: puede que lo llevara otro programa o una gestoría
        "pasos": pasos,
        "luego": [texto for _, texto in sorted([*((c["fecha"], _luego(c, hoy)) for c in plazos[1:]),
                                                *((c["fecha"], _cargo(c)) for c in d["cargos"] if not proximo or c["fecha"] != proximo["fecha"]), *con_sus_cuentas], key=lambda x: x[0])],
        "para_saber": [aviso(c["titulo"]) for c in saber],
        "para_saber_donde": [c.get("donde") if c["tipo"] == "aviso" else {"enlace": c["enlace"], "texto": "Ir allí"} for c in saber],
    }


def _dicho(x):
    """El título, la explicación y el botón de un paso, con palabras de todos los días."""
    n, una = x["n"], x["n"] == 1
    if x["tipo"] == "vencido":  # ya lo lleva dicho
        return {}
    if x["tipo"] == "factura":
        return {"titulo": "Mira una factura de gastos" if una else f"Mira {n} facturas de gastos",
                "detalle": (f"El programa {'la' if una else 'las'} ha leído, pero duda de algún dato. Hasta entonces no cuenta{'' if una else 'n'}"
                            + (", y pagarías de más." if x["grave"] else ".")),
                "boton": "Mirarla" if una else "Mirarlas"}
    if x["tipo"] == "banco":
        return {"titulo": "Di qué es un movimiento del banco" if una else f"Di qué son {n} movimientos del banco",
                "detalle": "; ".join(x["ejemplos"]) + ("…" if n > len(x["ejemplos"]) else "."), "boton": "Verlo" if una else "Verlos"}
    if x["tipo"] == "agente":
        return {"titulo": "Decide una propuesta del asistente" if una else f"Decide {n} propuestas del asistente",
                "detalle": "Nada se aplica hasta que tú lo aceptas.", "boton": "Verla" if una else "Verlas"}
    if x["tipo"] == "corregir":  # `rectificar`, el impuesto de una sociedad y, con lo demás del año, `sustitutivas`
        if "No se paga nada" in x["titulo"] or "Lo que sale es lo mismo" in x["titulo"]:  # ya lo dice: detrás no va «si sale a pagar»
            return {"detalle": "Es para que Hacienda tenga lo mismo que tú.", "boton": "Corregirlo"}
        dice = x["titulo"].lower()
        se_paga = x["enlace"].startswith(("/trimestre", "/contabilidad")) and "modelo 349" not in dice or "la renta" in dice
        return {"detalle": "Cuanto antes: si sale a pagar, el recargo sube cada mes." if se_paga else
                "Con esto no se paga nada: es para que Hacienda tenga lo mismo que tú.", "boton": "Corregirlo"}
    if x["tipo"] == "nombre":  # `para_decidir.SIN_NOMBRE`
        return {"titulo": "Escribe tus apellidos y tu nombre como los tiene Hacienda", "detalle": "Hacen falta para preparar lo que hay que presentar.", "boton": "Escribirlos"}
    return {"detalle": " ".join(["Impide presentar el trimestre."] * (x["grave"] and x["tipo"] == "aviso") + x.get("motivos", [])),
            "boton": "Arreglarlo" if x["tipo"] == "aviso" else "Ir allí"}
