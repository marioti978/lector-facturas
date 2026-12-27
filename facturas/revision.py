"""Revisión de un cliente para el tablero del despacho: lo que hay que mirar, por orden de urgencia, sin abrirlo.

Une lo que ya sabe el programa en un solo sitio: plazos que vencen con avisos de «Antes de presentar» sin resolver, lo que falta por
revisar, lo que no cuadra (la contabilidad con los modelos, un trimestre presentado que ya no sale igual), lo que el cliente no contesta y
lo que convendría pedirle. Cada alerta: {"gravedad": "urgente" | "revisa" | "para_saber", "texto", "donde"} (la pantalla del cliente donde
se arregla). No cambia nada; el tablero la guarda con el resto de la fila del cliente, un día."""

from datetime import date, datetime, timedelta

from .comprobar import fecha_escrita
from .importes import eur as _eur
from .importes import seguidos
from .resumen import EXTRACTOS, HUECOS, POR_CORREGIR, SIN_LEER

ORDEN = {"urgente": 0, "revisa": 1, "para_saber": 2}
PLAZO_CERCA = 15  # días: un plazo con avisos sin resolver es urgente
CONTESTA = 14  # días sin respuesta del cliente a una petición del portal


def _dias(fecha, hoy):
    return (date.fromisoformat(fecha) - hoy).days


UNO = {"cargos del banco sin explicar": "cargo del banco sin explicar", "problemas en la cadena de facturas emitidas": "problema en la cadena de facturas emitidas",
       "registros de facturas emitidas sin enviar a la AEAT": "registro de factura emitida sin enviar a la AEAT",
       "facturas recibidas por revisar": "factura recibida por revisar", "entradas de dinero sin decir qué son": "entrada de dinero sin decir qué es",
       HUECOS: "hueco en los extractos del banco: faltan movimientos",
       SIN_LEER: "factura sin leer en la carpeta", EXTRACTOS: "extracto recibido sin añadir en «Banco»",
       "respuestas del cliente en el portal por mirar": "respuesta del cliente en el portal por mirar",
       "propuestas del agente de IA por decidir": "propuesta del agente de IA por decidir"}


def _uno(texto):
    return UNO.get(texto, texto)


def alertas(b, hoy=None, resumen=None):
    """[alerta], de la más urgente a la menos. `resumen`: lo de `resumen.ver` si ya está hecho (el tablero lo tiene)."""
    from .portal import Portal, sugerencias
    from .resumen import ver

    hoy = hoy or date.today()
    r = resumen or ver(b, hoy=hoy)
    sale = []

    def alerta(gravedad, texto, donde):
        sale.append({"gravedad": gravedad, "texto": texto, "donde": donde})

    pendiente = {c["texto"]: c["n"] for c in r["pendiente"]}
    for v in juntos(r["vencidos"]):
        alerta("urgente", v["texto"], v["enlace"])
    for p in r["plazos"]:
        faltan = [m for m in p["aparte"] if m not in p["hechos"]] if "aparte" in p else p["modelos"]  # lo del año, si hay a quién declarar
        if p.get("presentado") or not faltan:
            continue
        dias = _dias(p["fecha"], hoy)
        que = "/".join(faltan) + (f" de {p['mes']}" if p.get("mes") else f" del {p['t']}T" if p.get("t") else f" ({p['periodo']}) de {p['año']}" if faltan == ["202"]
                                  else f" de {p['año']}")
        que = f"La renta de {p['año']}" if faltan == ["100"] else que
        pagar = 0 if p.get("cuantos") else sum(i for m, i in p["importes"] if i > 0 and m != "390")  # con el 390 no se paga nada
        cuando = "hoy" if dias == 0 else f"en {dias} días" if dias > 1 else "mañana"
        if p.get("antes") and dias <= PLAZO_CERCA:
            alerta(
                "urgente",
                f"{que} vence {cuando} ({fecha_escrita(p['fecha'])}) con {p['antes']} {'aviso' if p['antes'] == 1 else 'avisos'} de «Antes de presentar» sin resolver.",
                p.get("enlace", "/"),
            )
        elif dias <= PLAZO_CERCA and (n := pendiente.get("facturas recibidas por revisar")):
            alerta(
                "urgente",
                f"{que} vence {cuando} y hay {n} {'factura' if n == 1 else 'facturas'} por revisar.",
                "/",
            )
        elif dias <= 7:
            alerta(
                "revisa",
                f"{que} vence {cuando}"
                + (f": {_eur(pagar)} a pagar." if pagar else "."),
                p.get("enlace", "/"),
            )
    if x := next((c for c in r["pendiente"] if c["texto"] == POR_CORREGIR), None):  # cada mes que pasa sube el recargo
        alerta("revisa", x["dicho"] + ".", x["enlace"])
    for texto, donde in (
        ("cargos del banco sin explicar", "/banco"),
        ("problemas en la cadena de facturas emitidas", "/emitir"),
        ("registros de facturas emitidas sin enviar a la AEAT", "/emitir"),
    ):
        if n := pendiente.get(texto):
            alerta(
                "urgente" if "cadena" in texto or "AEAT" in texto else "revisa",
                f"{n} {_uno(texto) if n == 1 else texto}.",
                donde,
            )
    for texto, donde in (
        ("facturas recibidas por revisar", "/"),
        ("entradas de dinero sin decir qué son", "/banco#cobro"),
        (HUECOS, "/banco"),
        (SIN_LEER, "/"),
        (EXTRACTOS, "/banco"),
        ("respuestas del cliente en el portal por mirar", "/portal"),
        ("propuestas del agente de IA por decidir", "/propuestas"),
    ):
        if (n := pendiente.get(texto)) and not any(texto in a["texto"] for a in sale):
            alerta(
                "revisa"
                if "respuestas" in texto or "propuestas" in texto or texto in (HUECOS, SIN_LEER, EXTRACTOS)
                else "para_saber",
                f"{n} {_uno(texto) if n == 1 else texto}.",
                donde,
            )
    # el cliente que no contesta, y lo que convendría pedirle
    viejas = []
    for x in Portal(b).sin_contestar():
        creada = datetime.fromisoformat(x["creada"]).date()
        if (hoy - creada).days >= CONTESTA:
            viejas.append(x["texto"])
    if viejas:
        alerta(
            "revisa",
            f"El cliente lleva {CONTESTA} días o más sin contestar {len(viejas)} {'petición' if len(viejas) == 1 else 'peticiones'} del "
            f"portal: «{viejas[0][:80]}»" + (" y más." if len(viejas) > 1 else "."),
            "/portal",
        )
    if n := len(sugerencias(b, hoy=hoy)):
        alerta(
            "para_saber",
            f"Hay {n} {'cosa' if n == 1 else 'cosas'} que convendría pedir al cliente (facturas que faltan, cargos sin factura o "
            "extracto atrasado).",
            "/portal",
        )
    alerta_spfe(b, hoy, alerta)
    alerta_contabilidad(b, hoy, alerta)
    return sorted(sale, key=lambda a: ORDEN[a["gravedad"]])


PLAZO_PAGO = 60  # días: lo más que permite pactar la Ley 3/2004 (art. 4) para pagar una factura


def alerta_spfe(b, hoy, alerta):
    """Las facturas recibidas por la SPFE sin descargar, y las que siguen sin pago ni rechazo comunicado: quien recibe la factura tiene
    que comunicarlo (RD 238/2026). Pasado el plazo máximo de pago, lo normal es que ya se haya pagado sin comunicarlo."""
    from .buzon_spfe import Buzon

    facturas = Buzon(b).facturas()
    if not facturas:
        return
    if n := sum(1 for x in facturas if not x["fichero"]):
        alerta("para_saber", f"{n} {'factura llegada' if n == 1 else 'facturas llegadas'} por la SPFE sin descargar.", "/spfe")
    sin = [x for x in facturas if not x["estado"]]
    viejas = [x for x in sin if (hoy - date.fromisoformat(x["fecha"])).days > PLAZO_PAGO]
    if viejas:
        alerta("revisa", f"{len(viejas)} {'factura recibida' if len(viejas) == 1 else 'facturas recibidas'} por la SPFE de hace más de "
               f"{PLAZO_PAGO} días sin pago ni rechazo comunicado: si ya se {'pagó' if len(viejas) == 1 else 'pagaron'}, hay que comunicarlo.",
               "/spfe")
    elif sin:
        alerta("para_saber", f"{len(sin)} {'factura recibida' if len(sin) == 1 else 'facturas recibidas'} por la SPFE sin pago ni rechazo "
               "comunicado todavía.", "/spfe")


def _tarde(a_pagar):
    """El recargo es de lo que sale a pagar (art. 27 de la Ley General Tributaria): de un trimestre a compensar o a cero no hay."""
    return " (con recargo)" if a_pagar else ""


def juntos(vencidos):
    """Lo mismo, con los trimestres enteros en una sola línea (y «varios»: cuáles) si son más de uno: quien empieza con el año a medias los
    tiene todos sin marcar, y salían tres avisos iguales por cada cliente."""
    enteros = [v for v in vencidos if v.get("entero")]
    if len(enteros) < 2:
        return vencidos
    def cuales(xs):
        return seguidos([f"el {v['t']}T de {v['año']}" if v is xs[-1] or v["año"] != sig["año"] else f"el {v['t']}T" for v, sig in zip(xs, xs[1:] + xs[-1:])])

    dichos, nada = cuales(enteros), [v for v in enteros if v.get("sin_nada")]
    pagado = seguidos([v["pagado"] for v in enteros if v.get("pagado")])
    return [enteros[0] | {"fecha": enteros[-1]["fecha"], "varios": [(v["año"], v["t"]) for v in enteros], "sin_nada": bool(nada), "pagado": pagado,
                          "texto": f"{dichos[0].upper() + dichos[1:]} vencieron (el último, el {fecha_escrita(enteros[-1]['fecha'])}) y no constan como presentados: si ya se "
                                   f"presentaron, márcalos; si no, hay que presentarlos cuanto antes{_tarde(any(v.get('a_pagar') for v in enteros))}."
                                   + (f" En el banco se ve pagado {pagado}." if pagado else "")
                                   + (f" {'En ninguno' if len(nada) == len(enteros) else f'En {cuales(nada)} no'} hay nada apuntado: {SIN_NADA}" if nada else "")},
            *(v for v in vencidos if not v.get("entero"))]


SIN_NADA = "si el negocio sigue abierto, hay que presentar igual; si cerró, di qué día en «Datos del año»."


def vencidos(b, hoy):
    """[{texto, enlace, fecha, año, t, aparte: [claves]}]. Trimestres de este año y el anterior cuyo plazo ya pasó y no constan como
    presentados, si tienen algo apuntado (lo vio la prueba con un agente de verdad: solo se miraban los plazos que vienen) o si el negocio ya
    venía de antes («sin_nada»): quien no trae los papeles también tiene que presentarlo, y al día siguiente de vencer desaparecía. De quien lleva
    el SII, también los 303 de cada mes de un trimestre que no sale entero (aún no ha vencido, o no lleva nada más): los de un mismo trimestre, en un solo aviso. Y lo que tiene
    su propio plazo (`resumen.con_su_plazo`), con las claves para marcarlo. «venir»: aquí no se ha presentado aún ningún trimestre con este
    programa, y puede que lo hiciera otro (`venir`)."""
    from collections import Counter
    from datetime import timedelta

    from .apuntes import cada_mes
    from .cuentas import mirar
    from .emitir import Emision
    from .inicio import mes_fuera, por_que_queda
    from .presentados import de_otro
    from .resumen import HACIA_ATRAS, con_su_plazo, plazo_303_mensual, plazos, que_toca
    from .trimestre import AÑOS, nombre_periodo, periodos_303

    sale, cierres = [], b.cierres

    def vencido(fecha, año, t, texto, **k):
        sale.append({"fecha": fecha.isoformat(), "año": año, "t": t, "texto": texto, "enlace": f"/trimestre#{año}/{t}", "aparte": []} | k)

    recibidas, emitidas = ([(int(x[:4]), int(x[5:7])) for x in fechas if x[:4].isdigit()] for fechas in (  # (año, mes); con solo ventas también hay que presentar
        [f["datos"].get("fecha") or "" for f in b.todas() if f["estado"] != "apartada"], [f["fecha"] for f in Emision(b).todas() if not f["anulada"]]))
    con_algo, compras = {*recibidas, *emitidas}, Counter((a, (m + 2) // 3) for a, m in recibidas)
    # los trimestres en que se ve que había negocio: con ventas, algo escrito, algo presentado o varias facturas recibidas. Una suelta no lo dice: puede ser de antes de
    # empezar, o llevar mal la fecha
    con_negocio = {(a, (m + 2) // 3) for a, m in emitidas} | {(a, int(t)) for a in AÑOS for k in ("ingresos", "otros") for t, x in b.hoja(a)[k].items() if x}
    con_negocio |= {(a, t) for a, ts in cierres.items() for t in ts} | {k for k, n in compras.items() if n > 2}
    con_algo_suyo, primero = con_negocio | {*compras}, min(con_negocio, default=(9999, 1))
    for año in (hoy.year - 1, hoy.year):
        if año not in AÑOS:
            continue
        hoja, pasados = b.hoja(año), set(cierres.get(año, {}))
        for fecha, a, t, modelos in plazos(date(año, 4, 1), hoy - timedelta(days=1)):
            if a != año or not t or t in pasados:
                continue
            hay = (año, t) in con_algo_suyo
            # hay quien un trimestre no tiene nada que presentar. Y entonces quedan los 303 de sus meses, si es de los que presentan uno cada mes: desaparecían a los diez días de vencer
            if (hay or primero <= (año, t)) and (x := que_toca(b, año, t, modelos))["modelos"]:
                pasados.add(t)
                a_pagar = any(n > 0 and m != "390" for m, n in x["importes"])
                p = mirar(b, año, t)
                cerro, nada = "" if t < 4 else por_que_queda(año, p), not hay and not p["datos"]["cese"]  # si ya se sabe qué día cerró, no se pregunta otra vez
                vencido(fecha, año, t, f"El {t}T de {año} venció el {fecha_escrita(fecha)} y no consta como presentado: si ya se presentó, márcalo; si no, "
                                       f"hay que presentarlo cuanto antes{_tarde(a_pagar)}." + (f" El negocio ya había cerrado, pero este 303 hay que presentarlo: {cerro}." if cerro else
                                                                                               "" if hay else f" No hay nada apuntado de esos meses: {SIN_NADA if nada else 'hay que presentarlo igual.'}"),
                        entero=True, a_pagar=a_pagar, venir=de_otro(b), sin_nada=nada, cerro=cerro)
        if not (desde := cada_mes(hoja["datos"])):
            continue
        sin = {}
        for periodo, suyos in periodos_303(4, desde):
            mes, t = suyos[0], (suyos[0] - 1) // 3 + 1
            hay = bool((año, mes) in con_algo or hoja["ingresos"].get(str(t)))
            if t not in pasados and not periodo.endswith("T") and plazo_303_mensual(año, mes) < hoy and periodo not in b.meses_303.get(año, {}) and (hay or primero <= (año, t)):
                p = mirar(b, año, t)
                if t < p["datos"]["primero"] or mes_fuera(año, suyos, p):
                    continue
                sale_ = next((m["71"] for per, _, m in p["meses_303"] or () if per == periodo), 0)
                sin.setdefault(t, []).append((nombre_periodo(periodo), plazo_303_mensual(año, mes), sale_ > 0, hay))
        for t, meses in sin.items():
            hay = any(x[3] for x in meses)
            vencido(meses[-1][1], año, t, (f"El 303 de {meses[0][0]} de {año} venció el {fecha_escrita(meses[0][1])} y no consta como presentado: si ya se "
                                           "presentó, márcalo; si no, hay que presentarlo" if len(meses) == 1 else
                                           f"Los 303 de {seguidos([x[0] for x in meses])} de {año} vencieron (el último, el {fecha_escrita(meses[-1][1])}) y no "
                                           "constan como presentados: si ya se presentaron, márcalos; si no, hay que presentarlos")
                    + f" cuanto antes{_tarde(any(x[2] for x in meses))}." + ("" if hay else f" No hay nada apuntado de {'ese mes' if len(meses) == 1 else 'esos meses'}: {SIN_NADA}"), sin_nada=not hay)
    atras, enero = hoy - timedelta(days=HACIA_ATRAS), date(hoy.year, 1, 1)
    suyos = con_su_plazo(b, hoy, enero, atras - timedelta(days=1), solo="390") if enero < atras else []  # el 390 se recuerda todo el año, como su trimestre: en junio dejaba de decirse
    for x in suyos + con_su_plazo(b, hoy, atras, hoy - timedelta(days=1)):
        faltan = [m for m in x["aparte"] if m not in x["hechos"]]
        # el 390 se dice cuando ya se ha marcado el 4.º trimestre, que mientras ya sale él, y si ese año hubo algo
        if not faltan or faltan == ["390"] and (any((v["año"], v["t"]) == (x["año"], 4) and v.get("entero") for v in sale) or not any(a == x["año"] for a, _ in con_algo_suyo)):
            continue
        # el 202 del que no se sabe la base, si consta que entonces ya había negocio: a la sociedad que acababa de entrar en el programa era lo primero que le salía, y en rojo
        if faltan == ["202"] and x.get("falta") and not any(k < (x["año"], (int(x["fecha"][5:7]) + 2) // 3) for k in con_algo_suyo):
            continue
        de = f"de {x['mes']} de {x['año']}" if x.get("mes") else f"del {x['t']}T de {x['año']}" if x["t"] else \
            f"({x['pago']}) de {x['año']}" if "202" in faltan else f"de {x['año']}"
        uno, sin_base = len(faltan) == 1, x.get("falta", "") if faltan == ["202"] else ""  # de un 202 cuya base no se sabe (`resumen.SIN_BASE_202`)
        vencido(date.fromisoformat(x["fecha"]), x["año"], x["t"],
                (f"La renta {de} (modelo 100) venció el {fecha_escrita(x['fecha'])} y no consta como presentada: si ya se presentó, márcala; si no, hay que presentarla"
                 if faltan == ["100"] else
                 f"El 202 {de} venció el {fecha_escrita(x['fecha'])} y aquí no se sabe si había que pagarlo: {sin_base}. Si ya se presentó, márcalo; si no, y salía algo, "
                 "hay que presentarlo" if sin_base else
                 f"El {faltan[0]} {de} venció el {fecha_escrita(x['fecha'])} y no consta como presentado: si ya se presentó, márcalo; si no, hay que presentarlo" if uno else
                 f"El {' y el '.join(faltan)} {de} vencieron el {fecha_escrita(x['fecha'])} y no constan como presentados: si ya se presentaron, márcalos; si no, "
                 "hay que presentarlos") + " cuanto antes.",
                enlace=x["enlace"], aparte=[x["aparte"][m] for m in faltan], modelos=faltan, mes=x.get("mes", ""), pago=x.get("pago", ""), falta=sin_base)
    return sale


def alerta_contabilidad(b, hoy, alerta):
    """Si el cliente se lleva por partida doble, que el año en curso (o el anterior, en enero) cuadre con los modelos."""
    from .partidas import NoSeLleva, llevar
    from .trimestre import AÑOS

    año = (hoy - timedelta(days=31)).year
    if año not in AÑOS:
        return
    try:
        r = llevar(b, año)
    except NoSeLleva:
        return
    except Exception:  # noqa: BLE001 (una contabilidad que no se puede hacer no tapa las demás alertas)
        alerta(
            "revisa",
            f"La contabilidad de {año} no se puede preparar: ábrela para ver por qué.",
            "/contabilidad",
        )
        return
    malas = [c["que"] for c in r["comprobaciones"] if not c["cuadra"]]
    if malas:
        alerta(
            "revisa",
            f"La contabilidad de {año} no cuadra: {'; '.join(malas[:2])}"
            + (" y más." if len(malas) > 2 else "."),
            "/contabilidad",
        )


def urgencia(fila):
    """Para ordenar el tablero: los clientes con algo urgente primero; luego los que tienen algo que revisar; dentro, por número de alertas."""
    if "error" in fila:
        return (0, 0, fila.get("clave", ""))
    graves = [ORDEN[a["gravedad"]] for a in fila.get("alertas", [])]
    return (1 + min(graves, default=3), -len([g for g in graves if g < 2]), fila.get("clave", ""))
