"""La pantalla de inicio: qué toca presentar pronto, cuánto saldrá y qué queda por mirar, con un enlace a cada sitio.

Los plazos son los generales de la Agencia Tributaria para un autónomo en estimación directa con IVA trimestral. Si el último día cae en
sábado, domingo o festivo nacional, pasa al siguiente hábil; los festivos de cada comunidad o municipio no se miran, y se dice."""

from datetime import date, timedelta

from .apuntes import leer
from .atribucion import a_pagar, del_trimestre
from .bandeja import quieta
from .comprobar import fecha_escrita
from .importes import seguidos
from .libros import _eur
from .sii import _pascua, festivos
from .trimestre import AÑOS

HORIZONTE = 75  # días hacia delante que se miran
HACIA_ATRAS = 120  # y hacia atrás, para lo vencido sin marcar que tiene su propio plazo (el trimestre se mira desde el año anterior)
VENCIDAS = "facturas emitidas vencidas sin cobrar"  # para saberlo: ni impide presentar nada ni es algo que decidir
RECUPERAR = "facturas sin cobrar de las que puedes recuperar el IVA"
HUECOS = "huecos en los extractos del banco"
SIN_LEER = "facturas sin leer en la carpeta"
EXTRACTOS = "extractos recibidos sin añadir en «Banco»"
POR_CORREGIR = "declaraciones presentadas que ahora salen distintas"
SIN_INGRESOS = "No hay ningún ingreso apuntado en este trimestre."  # el aviso de `libros.avisos`: mientras el trimestre no acabe, no impide nada
FALTAN_INGRESOS = "Al banco han entrado "  # y el de `cuentas._entradas`
RETENCIONES = ("111", "115")
SE_DOMICILIAN = ("303", "309", "130", "131", *RETENCIONES, "202", "200", "100")  # el 369 no se puede
SIN_BASE_202 = "falta su base, en «Datos del año» (un 0, si no hubo cuota)"  # de un pago a cuenta de una sociedad: por qué no se dice cuánto es


def habil(d):
    """Un sábado, un domingo o un festivo nacional pasan al siguiente día hábil."""
    while d.weekday() >= 5 or d in festivos(d.year):
        d += timedelta(days=1)
    return d


def plazo_retenciones(año, t):
    """Último día del 111 y el 115: el 20 del mes siguiente, también el del 4.º trimestre (art. 108.1 del Reglamento del IRPF), que vence
    diez días antes que el 303 y el 130."""
    return habil(date(año + (t == 4), 3 * t % 12 + 1, 20))


def fin_de(año, t):
    """El último día de ese trimestre."""
    return date(año + t // 4, 3 * t % 12 + 1, 1) - timedelta(days=1)


def plazo_renta(año):
    """Último día de la renta de ese año: el 30 de junio del siguiente. Su segundo pago, si se parte en dos, el 5 de noviembre."""
    return habil(date(año + 1, 6, 30))


def para_domiciliar(ultimo):
    """Último día para presentar algo con el pago domiciliado: tres días hábiles antes de que acabe el plazo. Sale lo mismo que en la tabla
    de la AEAT («Plazos de presentación de autoliquidaciones con domiciliación bancaria», calendario de 2027), que mira también los festivos
    de Madrid: de los que no son nacionales, el único que puede caer en esos días es el Jueves Santo."""
    d, quedan = ultimo, 3
    while quedan:
        d -= timedelta(days=1)
        quedan -= habil(d) == d and d != _pascua(d.year) - timedelta(days=3)
    return d


def plazos(desde, hasta):
    """[(fecha, año, trimestre o 0 si es del año, [modelos])] cuyo último día cae entre `desde` y `hasta`, en orden. El 111 y el 115 del 4.º
    trimestre no van con él: vencen antes (`_retenciones`)."""
    sale = []
    for año in range(desde.year - 1, hasta.year + 1):
        for t in (1, 2, 3):
            sale.append(
                (habil(date(año, 3 * t + 1, 20)), año, t, ["303", "130", "111", "115"])
            )
        sale.append((habil(date(año + 1, 1, 30)), año, 4, ["303", "130"]))
        sale.append((habil(date(año + 1, 1, 30)), año, 0, ["390"]))  # vence con él, pero lleva su propia marca
        sale.append((habil(date(año + 1, 1, 31)), año, 0, ["190", "180"]))
        fin_febrero = date(año + 1, 3, 1) - timedelta(days=1)
        sale.append((habil(fin_febrero), año, 0, ["347"]))
    return sorted((x for x in sale if desde <= x[0] <= hasta), key=lambda x: (x[0], x[2] == 0, x[1]))  # los trimestrales, antes


@quieta
def que_toca(b, año, t, modelos=("303", "130", "111", "115"), hoy=None):
    """Lo que hay que presentar de un trimestre: {modelos, importes, presentado, antes…}. El 111 y el 115, si ha habido retenciones en el año
    o en lo presentado el anterior: quien no paga nóminas, profesionales ni alquiler no los presenta. En `sin_retener`, de cuáles no hay nada apuntado
    en él; en `negativas`, los que salen a cero y se presentan igual. `modelos`: de cuáles se pregunta. En `cargos`, lo que ese día cobra Hacienda sin presentar nada. `hoy`: mientras el trimestre no acabe, que aún no tenga ingresos no impide nada."""
    from . import inicio, iva_anual
    from . import retenciones as ret
    from .cuentas import mirar
    from .no_periodica import a_pagar as a_pagar_309

    p = mirar(b, año, t)
    if t < p["datos"]["primero"]:  # todavía no había negocio (`inicio`)
        return {"modelos": [], "importes": [], "presentado": False, "antes": 0}
    (iva, irpf), datos, x = p["modelos"][-1], p["datos"], {}
    if t not in p["hecho"] and inicio.cerrado(año, t, p):
        # en declaración anual, los tres pagos a cuenta son del año entero (art. 163 duotricies.Dos de la Ley del IVA), y en la de enero se restan los tres: se cobran también después de cerrar
        cobra = [{"texto": iva_anual.PAGO, "importe": iva["pago"]}] if iva.get("pago") and "303" in modelos else []
        return {"modelos": [], "importes": [], "presentado": False, "antes": 0, **({"cargos": cobra} if cobra else {})}
    x["importes"] = [
        ("303", iva["71"]),
        # en una comunidad de bienes, lo que pagan entre todos (`entre`): cada uno presenta el suyo
        ("131" if p["actividad_modulos"] else "130", a_pagar(p, t) if p["130s"] else irpf["19"]),
        *((n[:3], m["30" if n.startswith("111") else "05"]) for n, m, _ in p["retenciones"]),
    ]
    solo_retenciones = "303" not in modelos  # las del 4.º trimestre
    sobran = {"303"} if datos["sin_303"] else set()  # recargo de equivalencia, todo exento o el régimen de la agricultura
    if p["actividad_modulos"]:  # módulos: 131 en vez del 130
        modelos = [{"130": "131"}.get(m, m) for m in modelos]
    elif datos["sociedad"] or irpf.no_toca:  # el Impuesto sobre Sociedades va aparte; y hay quien no presenta el 130 (`pagos_130`)
        sobran.add("130")
    de_antes, cerro = b.cierres.get(año - 1, {}).values(), t > datos["ultimo"]  # después de cerrar puede quedar un 303 (`inicio.cerrado`): lo demás, solo si lleva algo
    if cerro and not irpf["19"]:
        sobran.add("131")
    if cerro and not inicio.lleva_iva(año, t, p):
        sobran.add("303")
    for modelo, hacer in (("111", ret.modelo_111), ("115", ret.modelo_115)):
        if not hacer(t, p["gastos"]).lineas if cerro else not any(hacer(q, p["gastos"]).lineas for q in (1, 2, 3, 4)) and not any(any((c.get(modelo) or {}).values()) for c in de_antes):
            sobran.add(modelo)
    # lo que cobra Hacienda en la cuenta, sin que se presente nada: el IVA a cuenta de la declaración anual y el 130 de quien ha pedido que se lo calcule
    cargos = []
    if datos["anual"] and "303" in modelos:
        if t < 4:
            sobran.add("303")
            cargos += [{"texto": iva_anual.PAGO, "importe": iva["pago"]}] if iva["pago"] else []
        else:
            x["iva_del_año"] = True  # ese 303 es el de todo el año
    if irpf.no_toca == "aeat" and not solo_retenciones:
        cargos.append({"texto": "Pago a cuenta de la renta", "importe": None})  # cuánto, lo dice Hacienda
    if cargos:
        x["cargos"] = cargos
    x["modelos"], x["importes"] = [m for m in modelos if m not in sobran], [i for i in x["importes"] if i[0] in modelos and i[0] not in sobran]
    if datos["atribucion"] and not irpf.no_toca and not solo_retenciones:
        x["entre"] = len(p["participes"]) if p["actividad_modulos"] else len(del_trimestre(p, t))
        if not x["entre"]:  # sin saber quiénes la forman no hay 130 de nadie
            x["importes"] = [i for i in x["importes"] if i[0] not in ("130", "131")]
    if p["meses_303"]:  # el 303 de cada mes tiene su plazo (`_sii`)
        de_antes = next((m for per, meses, m in p["meses_303"] if per == f"{t}T" and not inicio.mes_fuera(año, meses, p)), None)  # los meses de antes de entrar en el SII
        x["modelos"] = [m for m in x["modelos"] if m != "303" or de_antes is not None]
        x["importes"] = [(n, de_antes["71"]) if n == "303" else (n, v) for n, v in x["importes"] if n != "303" or de_antes is not None]
    if not solo_retenciones and (n := a_pagar_309(p["m309"])) > 0:  # quien no presenta el 303 y ha comprado algo cuyo IVA declara él
        x["modelos"], x["importes"] = ["309", *x["modelos"]], [("309", n), *x["importes"]]
        x["declaraciones_309"] = sum(m["24"] > 0 for m in p["m309"])
    # el 349 del trimestre o, si es mensual, el de su último mes, que vence el mismo día y se marca con él (los otros, en `_ue`)
    if not solo_retenciones and (ultimo := next((m for _, meses, _, m in p["d349"] if 3 * t in meses), None)):
        x["modelos"] = [*x["modelos"], "349"]
        x["operadores_349"] = _empresas(ultimo)  # no tiene importe: se dice con cuántas empresas
    x |= _como_consta(b, año, t, p, x, modelos)
    # si no se ha pagado nada de lo que lleva retención, no se presentan (art. 108.1 del Reglamento del IRPF). Puede que falte por apuntar, así que salen, pero se dice
    if t not in p["hecho"] and (sin := [m for m in x["modelos"] if m in RETENCIONES and m not in dict(x["importes"])]):
        x["sin_retener"] = sin
    # y si se ha pagado y no había nada que retener, por su cuantía (un sueldo bajo), sí: es la declaración negativa (el mismo artículo)
    if negativas := [n[:3] for n, m, _ in p["retenciones"] if n[:3] in x["modelos"] and dict(x["importes"]).get(n[:3]) == 0 and m["02"] + m.get("08", 0) > 0]:
        x["negativas"] = negativas
    # mientras el trimestre no acabe, que aún no haya ingresos no impide nada; y los que falten por apuntar no cambian lo que se ha retenido a otros
    no_impiden = ((SIN_INGRESOS,) if hoy and hoy <= fin_de(año, t) else ()) + ((SIN_INGRESOS, FALTAN_INGRESOS) if solo_retenciones else ())
    return x | {"presentado": t in p["hecho"], "antes": sum(g == "antes" and not a.startswith(no_impiden) for g, a in p["avisos"])}


ORDEN = ("309", "303", "130", "131", *RETENCIONES, "349")


def _como_consta(b, año, t, p, x, modelos):
    """{modelos, importes…} de los de un trimestre (`x`, de `modelos`) que ya constan como presentados, con lo que se presentó. Con lo que entraba después, la cifra cambiaba sola y
    seguía diciendo «presentado»; y de lo que presentó otro programa salía lo que hay aquí, que puede no ser nada. En `sin_justificante`, de cuáles no se sabe cuánto fue."""
    from .rectificar import salio

    c, datos, dice = p["hecho"].get(t) or {}, p["datos"], {}
    de_modulos = p["actividad_modulos"] or "131" in (c.get("justificantes") or {})  # recién traído de otro programa, puede que aquí no esté aún la actividad
    marcas = b.otros_presentados.get(año, {}) if t == 4 and not c else {}  # el 111 y el 115 del 4.º, que se presentan antes de cerrarlo
    for m in RETENCIONES:
        if m in modelos:
            dice[m] = salio(marca if isinstance(marca := marcas.get(f"{m} 4T"), dict) else c, m)
    if "303" in modelos and not (datos["anual"] and t < 4):  # el pago a cuenta de la declaración anual no se presenta; y con el SII, cada mes el suyo (`_sii`)
        dice["303"] = salio(b.meses_303.get(año, {}).get(f"{t}T", {}) if p["meses_303"] else c, "303")
    if "303" in modelos and not datos["sociedad"]:
        suyos = [n for k in c.get("participes") or () if (n := salio(c, f"130:{k}")) is not None]  # en una comunidad de bienes, el de cada uno: si falta alguno, no se sabe
        todos = round(sum(n for n in suyos if n > 0), 2) or round(sum(suyos), 2)
        dice["131" if de_modulos else "130"] = salio(c, "131" if de_modulos else "130") if not suyos else todos if not c.get("externo") or len(suyos) >= x.get("entre", 0) else None
    if "303" in modelos and "309" in c:
        suyos = [n for k in c["309"] if (n := salio(c, f"309:{k}") or 0) > 0]
        dice["309"] = round(sum(suyos), 2)
    dice, externo, hay = {m: n for m, n in dice.items() if n is not None}, bool(c.get("externo")), dict(x["importes"])
    if not dice and not externo:
        return {}
    importes = dice if externo else hay | {m: n for m, n in dice.items() if n or m in hay}
    sobra = {m for m in ("309",) if not dice.get(m)} | {m for m, n in (("130", "131"), ("131", "130")) if n in dice}
    son = [m for m in ORDEN if m in x["modelos"] and m not in sobra or m in dice and (dice[m] or externo)]
    return {"modelos": son, "importes": [(m, importes[m]) for m in son if m in importes], **({"declaraciones_309": len(suyos)} if dice.get("309") else {}),
            **({"externo": True, "sin_justificante": [m for m in son if m not in dice and m != "349"]} if externo else {})}


@quieta
def proximos(b, hoy, hasta):
    """Lo que hay que presentar desde hoy hasta ese día, en orden: lo de cada trimestre (`que_toca`), el 303 de cada mes y lo que tiene su propio
    plazo. En `domiciliar`, hasta cuándo se puede domiciliar lo que sale a pagar."""
    sale = []
    for fecha, año, t, modelos in plazos(hoy, hasta):
        if not t:  # lo del año, en `con_su_plazo`
            continue
        x = {
            "fecha": fecha.isoformat(),
            "año": año,
            "t": t,
            "modelos": modelos,
            "importes": [],
            "enlace": f"/trimestre#{año}/{t}",
            "presentado": False,
        }
        if año in AÑOS:
            x |= que_toca(b, año, t, modelos, hoy)
        if x["modelos"] or x.get("cargos"):  # hay quien no presenta nada un trimestre: todo exento de IVA y con retención lo que cobra
            sale.append(x)
    sale += _sii(b, hoy, hasta) + con_su_plazo(b, hoy, hoy, hasta)
    sale.sort(key=lambda x: x["fecha"])
    for x in sale:  # quien paga por el banco lo presenta unos días antes: después ya no se puede domiciliar
        antes = para_domiciliar(date.fromisoformat(x["fecha"]))
        if not x["presentado"] and antes >= hoy and any(i > 0 and m in SE_DOMICILIAN and m not in x.get("hechos", ()) for m, i in x["importes"]):
            x["domiciliar"] = antes.isoformat()
    return sale


@quieta
def ver(b, hoy=None):
    from .banco import Banco
    from .emitir import Emision
    from .revision import vencidos

    from .cierre import proximos as mercantiles
    from .niveles import aviso

    hoy, cosas = hoy or date.today(), []

    def cosa(n, texto, enlace, una=None, y=""):
        """`texto` es también la clave con que otros la buscan (`revision`, `para_decidir`): no cambia. `dicho` es como se enseña: con
        su número, en singular si es una sola (`una`), o la frase sola si ya es una frase entera; `y`, lo que se le añade detrás."""
        if n:
            dicho = (texto if texto[0].isupper() else f"1 {una}" if n == 1 and una else f"{n} {texto}") + y
            cosas.append({"n": n, "texto": texto, "dicho": dicho, "llano": aviso(dicho), "enlace": enlace})

    from . import rectificar, sociedades, sustitutivas
    from .version import caducidad

    if caducidad(hoy):
        cosa(1, caducidad(hoy), "/ayuda#actualizar")
    por = [(rectificar.enlace(año, x["t"]), f"{rectificar.dicho(x)} de {año}") for año, xs in rectificar.de_estos_años(b, hoy).items() for x in xs]
    por += [(sociedades.enlace(año), sociedades.dicho(x["clave"], año)) for año, xs in sociedades.de_estos_años(b, hoy).items() for x in xs]
    por += [(rectificar.enlace(año, t), f"{dicho} de {año}") for año, t, dicho in rectificar.faltan_349(b, hoy)]
    if por := por + [(sustitutivas.enlace(año), f"{sustitutivas.nombre(x['modelo'])} de {año}") for año, xs in sustitutivas.de_estos_años(b, hoy).items() for x in xs]:
        cosa(len(por), POR_CORREGIR, por[0][0], "declaración presentada que ahora sale distinta", f": {por[0][1]}" + (" y más" if len(por) > 1 else ""))
    facturas = b.todas()
    cosa(
        sum(f["estado"] == "revisar" for f in facturas),
        "facturas recibidas por revisar",
        "/",
        "factura recibida por revisar",
    )
    cosa(len(b.una_vez("por_leer", b.por_leer)), SIN_LEER, "/", "factura sin leer en la carpeta")
    banco = Banco(b).ver()
    cosa(len(banco["recibidos"]), EXTRACTOS, "/banco", "extracto recibido sin añadir en «Banco»")
    movimientos = banco["movimientos"]
    cosa(
        sum(m["estado"] == "mirar" for m in movimientos),
        "cargos del banco sin explicar",
        "/banco",
        "cargo del banco sin explicar",
    )
    cosa(
        sum(m["estado"] == "cobro" for m in movimientos),
        "entradas de dinero sin decir qué son",
        "/banco#cobro",
        "entrada de dinero sin decir qué es",
    )
    if huecos := banco["huecos"]:
        cosa(len(huecos), HUECOS, "/banco", "hueco en los extractos del banco",
             f": faltan movimientos, porque {huecos[0]}" + (", y más" if len(huecos) > 1 else "") + ". Descarga esos días y añádelos.")
    cosa(sum(x["mal"] == "signo" for x in banco["extractos"]), "extractos del banco que se leyeron mal, con pagos como si fueran cobros: en «Banco», quítalos y vuelve a añadirlos",
         "/banco", "extracto del banco que se leyó mal, con pagos como si fueran cobros: en «Banco», quítalo y vuelve a añadirlo")
    from .propuestas import Propuestas
    from .portal import Portal

    portal = Portal(b).leer()
    cosa(sum(p["estado"] == "respondida" for p in portal["peticiones"]), "respuestas del cliente en el portal por mirar", "/portal",
         "respuesta del cliente en el portal por mirar")

    cosa(Propuestas(b).pendientes(), "propuestas del agente de IA por decidir", "/propuestas", "propuesta del agente de IA por decidir")
    from .cuentas import de_cuantas

    e = Emision(b)
    registros = e.pendientes()
    cosa(
        len(registros),
        "registros de facturas emitidas sin enviar a la AEAT",
        "/emitir",
        "registro de facturas emitidas sin enviar a la AEAT",
        de_cuantas(len(registros), len({r["numserie"] for r in registros})),
    )
    cosa(
        len(e.comprobar_cadena()),
        "problemas en la cadena de facturas emitidas",
        "/emitir",
        "problema en la cadena de facturas emitidas",
    )
    # solo si se ha dicho a cuántos días se cobran («Datos para emitir»): quien cobra en el momento no va marcando nada
    vencidas = [f for f in banco["emitidas"].values() if f["falta"] > 0 and f["vence"] and f["vence"] < hoy.isoformat()]
    if vencidas:
        from . import impagos

        iva = impagos.ver(b, hoy, cobros=vencidas)
        # la que ya tiene su IVA recuperado se da por perdida: no se recuerda más
        vencidas = [f["falta"] for f in vencidas if "hecha" not in iva.get(f["id"], ())]
        cosa(len(vencidas), VENCIDAS, "/emitir#cobros", "factura emitida vencida sin cobrar", f" ({_eur(sum(vencidas))})")
        se_puede = [x for x in iva.values() if x["puede"]]
        if se_puede:
            cosa(len(se_puede), RECUPERAR, "/emitir#cobros", "factura sin cobrar de la que puedes recuperar el IVA",
                 f" ({_eur(sum(x['iva'] for x in se_puede))}; {'hasta' if len(se_puede) == 1 else 'la primera, hasta'} el "
                 f"{fecha_escrita(min(x['hasta'] for x in se_puede))})")
    from .presupuestos import Presupuestos

    pr = Presupuestos(b)
    cosa(len(pr.por_emitir(hoy)), "facturas que se repiten por emitir", "/emitir", "factura que se repite por emitir")
    cosa(sum(x["estado"] == "aceptado" for x in pr.todos(hoy)), "presupuestos aceptados sin facturar", "/emitir",
         "presupuesto aceptado sin facturar")
    return {
        "negocio": b.negocio["nombre"],
        "hoy": hoy.isoformat(),
        "plazos": proximos(b, hoy, hoy + timedelta(days=HORIZONTE)),
        "mercantiles": mercantiles(b, hoy, hoy + timedelta(days=HORIZONTE)),  # lo de una sociedad con sus cuentas, que no se presenta a Hacienda
        "vencidos": _con_lo_pagado(b, vencidos(b, hoy)),
        "marcados": _marcados(b, hoy),
        "venir": not b.cierres,  # no hay ningún trimestre presentado, ni aquí ni en otro programa: puede que falte traerlos (`venir`)
        "pendiente": cosas,
        "nota": "Si el último día es festivo en tu comunidad o municipio, el plazo pasa al siguiente día hábil.",
    }


def _con_lo_pagado(b, vencidos):
    """Los mismos, con lo que se ve pagado en el banco de los trimestres enteros («pagado»): seguía pidiendo presentar cuanto antes lo que ya se había pagado."""
    from .partidas import pagadas_en_el_banco

    pagadas = pagadas_en_el_banco(b) if any(v.get("entero") for v in vencidos) else ()
    for v in vencidos:
        if v.get("entero") and (suyas := sorted({c.partition(" ")[0] for año, c in pagadas if año == v["año"] and c.endswith(f" {v['t']}T")}, reverse=True)):
            v["pagado"] = f"lo del {v['t']}T de {v['año']} ({seguidos(suyas)})"
            v["texto"] += f" En el banco se ve pagado {v['pagado']}."
    return vencidos


def plazo_303_mensual(año, mes):
    """Último día del 303 mensual de quien lleva el SII (art. 71.4 del Reglamento del IVA): el 30 del mes siguiente; el de enero, el
    último día de febrero; el de diciembre, el 30 de enero."""
    if mes == 1:
        return habil(date(año, 3, 1) - timedelta(days=1))
    if mes == 12:
        return habil(date(año + 1, 1, 30))
    return habil(date(año, mes + 1, 30))


def _sii(b, hoy, hasta):
    """Los 303 mensuales cuyo plazo cae entre esos dos días."""
    from .apuntes import cada_mes
    from .cuentas import mirar
    from .inicio import mes_fuera
    from .rectificar import salio
    from .trimestre import nombre_periodo

    sale = []
    for año in range(hoy.year - 1, hasta.year + 1):
        if año not in AÑOS or not cada_mes(b.hoja(año)["datos"]):
            continue
        meses = [m for m in range(1, 13) if hoy <= plazo_303_mensual(año, m) <= hasta]
        if not meses:
            continue
        t = (max(meses) - 1) // 3 + 1
        p = mirar(b, año, t)
        for per, de, m in p["meses_303"] or ():
            q = (de[0] - 1) // 3 + 1
            if per.endswith("T") or int(per) not in meses or q < p["datos"]["primero"] or per not in b.meses_303.get(año, {}) and mes_fuera(año, de, p):
                continue
            dijo = salio(b.meses_303.get(año, {}).get(per) or {}, "303")  # lo que se presentó, si ya consta
            sale.append({"fecha": plazo_303_mensual(año, int(per)).isoformat(), "año": año, "t": q, "mes": nombre_periodo(per), "modelos": ["303"],
                         "importes": [("303", m["71"] if dijo is None else dijo)], "enlace": f"/trimestre#{año}/{q}", "presentado": per in b.meses_303.get(año, {}),
                         "antes": sum(g == "antes" for g, _ in p["avisos"])})
    return sale


def plazo_349(año, mes):
    """Último día del 349 de un mes: el 20 del siguiente; el de julio, el 20 de septiembre; el de diciembre, el 30 de enero (art. 81.3 del
    Reglamento del IVA)."""
    return habil(date(año + 1, 1, 30) if mes == 12 else date(año, 9 if mes == 7 else mes + 1, 20))


def _empresas(m):
    """De cuántas empresas lleva algo un 349: cada una puede estar en varias claves («E FR…» y «S FR…»), y es una."""
    return len({c[2:] for c in (*m.operadores, *(r["quien"] for r in m.rectificaciones.values()), *(c for c, _ in m.sin_saber))})


def con_su_plazo(b, hoy, desde, hasta, solo=""):
    """Lo que no se marca como presentado con el trimestre, si vence entre esos dos días: el 390, el 190, el 180, el 184 y el 347, el 111 y el 115 del
    4.º trimestre, el 349 de un mes, el 369, la renta, el 202 y el 200. `aparte`: {modelo: clave con que se marca
    (`cuentas.presentar_aparte`)} de los que tienen algo que presentar; `hechos`: los ya marcados. `solo`: ese resumen del año, y nada más."""
    marcados = b.otros_presentados
    sale = _del_año(b, hoy, desde, hasta, solo)
    if not solo:
        sale = _retenciones(b, hoy, desde, hasta) + sale + _ue(b, hoy, desde, hasta) + _renta(b, desde, hasta) + _sociedades(b, desde, hasta)
    for x in sale:
        periodo, cuanto, suyos = x.pop("clave", ""), dict(x["importes"]), marcados.get(x["año"], {})
        # sin nadie que declarar o sin nada que pagar no se presentan (menos las `negativas`); del que no se sabe cuánto es (`falta`), no se puede decir
        x["aparte"] = {} if x["presentado"] else {m: f"{m} {periodo}".strip() for m in x["modelos"] if m != "102" and (
            m not in ("190", "180", "347", "202", *RETENCIONES) or (cuanto.get(m) or 0) > 0 or x.get("falta") or m in x.get("negativas", ()))}
        x["hechos"] = [m for m, c in x["aparte"].items() if c in suyos]
        x["presentado"] = x["presentado"] or bool(x["aparte"]) and len(x["hechos"]) == len(x["aparte"])
    return sale


def _marcados(b, hoy):
    """Lo de este año y el anterior que se marcó como presentado aparte: lo ya vencido no sale en los plazos, y una marca puesta por error
    tiene que poder quitarse."""
    from .sociedades import nombre_202
    from .trimestre import nombre_periodo

    def de(clave):
        modelo, _, periodo = clave.partition(" ")
        if modelo == "100":
            return "renta (100) de"
        if modelo == "202":
            return f"202 ({nombre_202(periodo)}) de"
        return f"{modelo} de {nombre_periodo(periodo)} de" if periodo.isdigit() else f"{modelo} del {periodo} de" if periodo.endswith("T") else f"{clave} de"

    dias = {año: {c: m["dia"] if isinstance(m, dict) else m for c, m in x.items()} for año, x in b.otros_presentados.items()}  # el 111 lleva también sus casillas
    return [{"año": año, "clave": c, "texto": f"{de(c)} {año}", "cuando": dia} for año, x in sorted(dias.items(), reverse=True) if año >= hoy.year - 1
            for c, dia in sorted(x.items(), key=lambda y: y[1], reverse=True)]


def _retenciones(b, hoy, desde, hasta):
    """El 111 y el 115 del 4.º trimestre, que vencen el 20 de enero. Aquí salían con el 303 y el 130, hasta el 30: con recargo."""
    sale = []
    for año in range(desde.year - 1, hasta.year + 1):
        fecha = plazo_retenciones(año, 4)
        if not desde <= fecha <= hasta:
            continue
        x = {"fecha": fecha.isoformat(), "año": año, "t": 4, "modelos": list(RETENCIONES), "importes": [], "enlace": f"/trimestre#{año}/4", "presentado": False,
             "clave": "4T"} | (que_toca(b, año, 4, RETENCIONES, hoy) if año in AÑOS else {})
        if x["modelos"]:
            sale.append(x)
    return sale


def _renta(b, desde, hasta):
    """La renta (modelo 100) de un autónomo, con lo que saldría según «Renta» en «Año» (`renta.estimada`), si se puede decir. Si allí pone que
    se paga en dos veces, el 60 % con ella y el resto el 5 de noviembre (el 102, que no se marca: lo normal es que esté domiciliado)."""
    from .renta import estimada

    sale = []
    for año in range(desde.year - 1, hasta.year + 1):
        dias = (("100", plazo_renta(año)), ("102", habil(date(año + 1, 11, 5))))
        if año not in AÑOS or not any(desde <= dia <= hasta for _, dia in dias) or not (r := estimada(b, año)):
            continue
        total, falta = r["importe"], r["falta"]
        marca = b.otros_presentados.get(año, {}).get("100")  # ya presentada, lo que salía entonces: si ahora sale otra cosa, se avisa aparte (`sustitutivas`)
        if isinstance(marca, dict) and (dijo := (marca.get("declarado") or {}).get("resultado")):
            total = dijo[1]
        partes = {"100": total}
        if r["dos_veces"] and (total or 0) > 0:
            partes = {"100": round(total * .6, 2), "102": round(total - round(total * .6, 2), 2)}
        for modelo, dia in dias:
            if modelo in partes and desde <= dia <= hasta:
                sale.append({"fecha": dia.isoformat(), "año": año, "t": 0, "modelos": [modelo], "importes": [(modelo, partes[modelo])] if total is not None else [],
                             "enlace": f"/anual#{año}/renta", "presentado": False, "falta": falta, "total": total, "partes": len(partes)})
    return sale


def _del_año(b, hoy, desde, hasta, solo=""):
    """El 390, y el 190, el 180, el 184 y el 347, con cuántos declarados llevan; en `faltan`, de cuáles faltan datos para hacer su fichero. Con el SII no hay 347, ni,
    acabado el año, si nadie pasa de 3.005,06 € (art. 33.1 del RD 1065/2007): se pedía hasta marzo, y en «Año» ponía que no hacía falta presentarlo."""
    from .cuentas import con_fichero_390, faltan_del_año, mirar_anual, por_el_sii, toca_390
    from .inicio import año_cerrado, nada_que_presentar
    from .sustitutivas import con_el_trimestre, declarado_390

    sale = []
    for fecha, año, t, modelos in plazos(desde, hasta):
        if t or solo and modelos != [solo]:
            continue
        x = {"fecha": fecha.isoformat(), "año": año, "t": 0, "modelos": modelos, "importes": [], "enlace": f"/anual#{año}", "presentado": False}
        if año in AÑOS:
            a = mirar_anual(b, año)
            p = a["preparado"]
            if p["datos"]["primero"] > 4 or año_cerrado(año, p):  # ese año todavía no había negocio, o ya no (`inicio`)
                continue
            if "390" in modelos:
                if toca_390(p["datos"]):
                    dijo = declarado_390(b, año)  # el que ya consta, con lo que decía: si ahora sale otra cosa, se avisa aparte
                    sale.append(x | {"importes": [("390", a["390"]["86"] if dijo is None else dijo.get("86", 0))], "presentado": con_el_trimestre(b, año)}
                                | ({"enlace": f"/trimestre#{año}/4/390"} if con_fichero_390(p["datos"]) and not nada_que_presentar(año, 4, p) else {}))
                continue
            if "347" in modelos and (por_el_sii(p["datos"]) or not a["347"] and hoy.year > año):
                continue
            x["importes"] = [("347", len(a["347"]))] if "347" in modelos else [(m, sum(f["modelo"] == m for f in a["190"])) for m in modelos]
            if "190" in modelos:  # sin retenciones en el año ni en lo presentado el anterior no hay 190 ni 180, como el 111 y el 115
                de_antes = {anual for c in b.cierres.get(año - 1, {}).values() for m, anual in (("111", "190"), ("115", "180")) if any((c.get(m) or {}).values())}
                x["importes"] = [(m, n) for m, n in x["importes"] if n or m in de_antes]
                if a["preparado"]["datos"]["atribucion"]:  # comunidad de bienes: el 184, el mismo día
                    x["importes"].append(("184", len(a["preparado"]["participes"])))
                x["modelos"] = [m for m, _ in x["importes"]]
            x["cuantos"] = True  # aquí son declarados, no euros
            x["enlace"] += "/m347" if "347" in modelos else "/m190" if any(n and m != "184" for m, n in x["importes"]) else "/m184" if x["modelos"] else ""
            if hoy.year > año:  # antes de acabarlo, lo de cada uno en el año aún no se sabe
                x["faltan"] = faltan_del_año(b, año, a, x["modelos"])
        if x["modelos"]:
            sale.append(x)
    return sale


def _ue(b, hoy, desde, hasta):
    """De quien vende a otros países de la UE, los plazos que no son los del trimestre: el 349 de cada mes, si le toca mensual, y el 369 de
    la ventanilla única, que se presenta y se paga hasta el último día del mes siguiente."""
    from .cuentas import mirar
    from .emitir import Emision
    from .intracomunitarias import clave_venta
    from .oss import plazo
    from .trimestre import nombre_periodo

    e, sale = Emision(b), []
    for año in (hoy.year - 1, hoy.year):
        if año not in AÑOS:
            continue
        ventas = [x for a in (año - 1, año) for x in e.ingresos(a) + leer(b.hoja(a), a)[0]]
        a_empresas, ventanilla = any(clave_venta(x) for x in ventas), any(x.get("oss") for x in ventas)
        for t in (1, 2, 3, 4):
            if date(año, 3 * t - 2, 1) > hoy:  # aún no ha empezado
                continue
            meses = [m for m in (3 * t - 2, 3 * t - 1) if desde <= plazo_349(año, m) <= hasta] if a_empresas else []
            con_369 = ventanilla and desde <= plazo(año, t) <= hasta
            if not meses and not con_369:
                continue
            p = mirar(b, año, t)
            comun = {"año": año, "t": t, "enlace": f"/trimestre#{año}/{t}"}
            for per, _, _, m in p["d349"]:
                if not per.endswith("T") and int(per) in meses:  # si el trimestre ya está presentado, los meses también
                    sale.append(comun | {"fecha": plazo_349(año, int(per)).isoformat(), "mes": nombre_periodo(per), "modelos": ["349"], "importes": [], "clave": per,
                                         "presentado": t in p["hecho"], "operadores_349": _empresas(m), "antes": sum(x.startswith("349: ") for _, x in p["avisos"])})
            if con_369 and p["m369"].toca:  # vence diez días después que el trimestre: que este esté presentado no dice nada de él
                sale.append(comun | {"fecha": plazo(año, t).isoformat(), "modelos": ["369"], "importes": [] if p["m369"].a_mano else [("369", p["m369"]["total"])], "clave": f"{t}T",
                                     "presentado": False, "antes": sum(x.startswith("369: ") for _, x in p["avisos"])})
    return sale


def _sociedades(b, desde, hasta):
    """Los plazos del Impuesto sobre Sociedades (202 y 200) de una sociedad, con lo que saldría según su contabilidad; de lo que consta como presentado, lo que
    decía entonces y, si ahora sería otra cosa, cuánto («cambia»)."""
    from .partidas import NoSeLleva, llevar
    from .sociedades import declarados, enlace, nombre_202, plazos as de_sociedades

    sale, hechos = [], {}

    def impuesto(año):
        if año not in hechos:
            try:
                hechos[año] = llevar(b, año)["impuesto"] if año in AÑOS and b.hoja(año).get("datos", {}).get("forma") == "sociedad" else None
            except NoSeLleva:
                hechos[año] = None
        return hechos[año]

    for año in range(desde.year, hasta.year + 1):
        for fecha, modelo, periodo in de_sociedades(año):
            fecha = habil(fecha)
            if not desde <= fecha <= hasta:
                continue
            de = año - 1 if modelo == "200" else año
            imp = impuesto(de)
            if imp is None:
                continue
            falta, clave = "", "200" if modelo == "200" else f"202 {periodo}"
            if modelo == "200":
                importe = declarados(b.otros_presentados.get(de) or {}).get(clave, {}).get("Resultado", imp["200"]["diferencial"])
            else:
                pago = next((x for x in imp["pagos_202"] if x["periodo"] == periodo), {"pago": 0})
                importe, falta = pago["pago"], SIN_BASE_202 if pago.get("falta") else ""
            cambia = next((x["es"] for x in imp["cambiados"] if x["clave"] == clave), None)
            sale.append({"fecha": fecha.isoformat(), "año": de, "t": 0, "modelos": [modelo], "importes": [] if falta else [(modelo, importe)],
                         "enlace": f"/trimestre#{de}/1/datos-base_202{'_1p' * (periodo == '1P')}" if falta else enlace(de),  # si no se sabe, a donde se escribe
                         "presentado": False, "periodo": periodo, "clave": periodo if modelo == "202" else "",
                         "pago": nombre_202(periodo) if modelo == "202" else "", **({"falta": falta} if falta else {}), **({} if cambia is None else {"cambia": cambia})})
    return sale
