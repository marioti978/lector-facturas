"""Para decidir: todo lo que espera a una persona en un cliente, en una sola cola y de lo más grave a lo menos.

Junta lo que hoy está repartido por las pantallas: facturas por revisar, cargos y entradas del banco sin explicar, propuestas del agente,
avisos del trimestre que toca presentar, plazos y lo demás del inicio. Cada cosa dice qué es, por qué está aquí, qué se propone (del
agente, de la segunda lectura o del emparejamiento del banco) y qué se puede hacer con ella. No decide nada: lo que se acepta va por las
mismas rutas que en cada pantalla.

Es la misma función para la pantalla (`/decidir`, `/api/decidir`), el agente (herramienta `para_decidir` del MCP) y la orden
(`python -m facturas decidir <carpeta>`): primera pieza de la capa única de acciones."""

from datetime import date

from .bandeja import quieta
from .comprobar import fecha_escrita
from .importes import seguidos
from .resumen import EXTRACTOS, POR_CORREGIR, SIN_INGRESOS, SIN_LEER, VENCIDAS, fin_de

GRAVEDADES = ("antes", "revisa", "ojo")
YA, PRONTO = 3, 7  # días que quedan de un plazo: con tres o menos va lo primero, y con una semana, entre lo que hay que revisar
FALTA_NOMBRE = "falta:nombre"  # el id de esa cosa
SIN_NOMBRE = "Falta el nombre de quien declara como lo tiene Hacienda, con los apellidos aparte: sin él no se pueden hacer los ficheros de los modelos."
CON_FICHERO = {"303", "309", "130", "131", "111", "115", "390"}  # los que lo llevan
TIPOS = {
    "factura": "Factura dudosa",
    "banco": "Banco",
    "agente": "Propuesta del agente",
    "aviso": "Aviso del trimestre",
    "plazo": "Plazo",
    "otro": "Pendiente",
}
CAMPOS = {
    "emisor": "Proveedor",
    "nif_emisor": "NIF",
    "numero_factura": "Número",
    "fecha": "Fecha",
    "total": "Total",
    "retencion": "Retención",
    "recargo": "Recargo",
}
# lo del inicio que aquí ya sale cosa a cosa
YA_SALEN = (
    "facturas recibidas por revisar",
    "cargos del banco sin explicar",
    "entradas de dinero sin decir qué son",
    "propuestas del agente de IA por decidir",
    POR_CORREGIR,
)
RETENCIONES = "Este trimestre toca ingresar retenciones"
# y los avisos del trimestre que solo cuentan lo que aquí sale uno a uno
UNO_A_UNO = ("Facturas sin revisar", "En el banco hay cargos de este trimestre sin explicar", "En el banco hay entradas de dinero de este trimestre sin decir")


def _trimestre(fecha):
    try:
        d = date.fromisoformat(fecha)
    except (TypeError, ValueError):
        return None
    return d.year, (d.month - 1) // 3 + 1


def _euros(n):
    return f"{float(n):,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _cambios(antes, despues):
    sale = [
        {"campo": CAMPOS[k], "antes": antes.get(k), "despues": despues.get(k)}
        for k in CAMPOS
        if antes.get(k) != despues.get(k)
    ]

    def iva(d):  # «1.000,00 al 10 %»: 10 y 10.0 son lo mismo
        partes = [
            f"{_euros(x.get('base') or 0)} al {str(float(x.get('tipo') or 0)).removesuffix('.0').replace('.', ',')} %"
            for x in d.get("iva") or []
        ]
        return " + ".join(partes) or "sin IVA"

    if iva(antes) != iva(despues):
        sale.append({"campo": "IVA", "antes": iva(antes), "despues": iva(despues)})
    if bool(antes.get("tique")) != bool(despues.get("tique")):
        sale.append({"campo": "Tique sin tu NIF: su IVA no se resta", **{k: "sí" if d.get("tique") else "no" for k, d in (("antes", antes), ("despues", despues))}})
    return sale


def _de_propuesta(p):
    """Lo que propone el agente, para enseñarlo en su cosa."""
    d = p["datos"]
    x = {
        "quien": p["quien"],
        "texto": p["que"],
        "porque": [p["motivo"]] if p.get("motivo") else [],
        "propuesta": p["id"],
        "avisos": p.get("avisos", []),
        "cambios": [],
        "tipo": p["tipo"],  # lo que se acepta, para enseñarlo entero (`detallePropuesta`, en `comun.js`)
        "objetivo": p["objetivo"],
        "datos": d,
    }
    if p["tipo"] == "factura_aprobar":
        x["cambios"] = _cambios(d.get("antes", {}), d.get("datos", {}))
    return x


def _quedan(dias):
    return "Vence hoy" if not dias else "Vence mañana" if dias == 1 else f"Quedan {dias} días"


def _a_donde(t, enlace):
    return ("Ver el trimestre" if t or enlace.startswith("/trimestre") else "Ver la contabilidad" if enlace.startswith("/contabilidad") else "Ver la renta" if enlace.endswith("/renta") else
            "Ver el año")


def _llano(c):
    """(título, explicación) de una cosa con palabras de todos los días, para los niveles llanos (`niveles`): los mismos que en su pantalla."""
    from . import pasos
    from .niveles import aviso

    if c["tipo"] == "plazo":
        return pasos.vencido(c) if c.get("vencido") else (pasos.plazo(c), "")
    return aviso(c["titulo"]) if c["tipo"] in ("aviso", "otro") else c["titulo"], ""


@quieta
def ver(b, hoy=None):
    from .banco import ENTRADAS, SIN_FACTURA, Banco
    from .cuentas import año_por_defecto, dichos_349, falta_nombre, mirar
    from .propuestas import Propuestas, dicho
    from . import donde, inicio, rectificar, sociedades, sustitutivas
    from .presentados import VENIR
    from .resumen import plazo_retenciones, ver as resumen
    from .revision import juntos
    from .trimestre import AÑOS

    hoy = hoy or date.today()
    r = resumen(b, hoy=hoy)
    cosas = []
    abiertos = {
        (p["año"], p["t"]) for p in r["plazos"] if p["t"] and not p["presentado"]
    }

    pendientes = [p for p in Propuestas(b).ver("pendiente") if p.get("sigue_igual")]
    de_factura = {
        p["objetivo"]: p
        for p in reversed(pendientes)
        if p["tipo"].startswith("factura_")
    }  # la más nueva manda
    de_banco = {
        p["objetivo"]: p for p in reversed(pendientes) if p["tipo"].startswith("banco_")
    }
    usadas = set()

    # 1. Facturas por revisar
    for f in b.todas():
        if f["estado"] != "revisar":
            continue
        d = f["datos"]
        x = {
            "id": f"factura:{f['id']}",
            "tipo": "factura",
            "objetivo": f["id"],
            "gravedad": "antes" if _trimestre(d.get("fecha")) in abiertos else "revisa",
            "titulo": " · ".join(
                s
                for s in (
                    d.get("emisor") or f["fichero"].rsplit("/", 1)[-1],
                    d.get("numero_factura"),
                    fecha_escrita(d.get("fecha") or ""),
                )
                if s
            ),
            "importe": d.get("total"),
            "fecha": d.get("fecha") or "",
            "motivos": [m["texto"] for m in f["motivos"]],
            "marca": f.get("marca", ""),  # la pantalla la devuelve al decidir, por si entretanto lo ha hecho otra persona (`a_la_vez`)
            "datos": d,
            "enlace": f"/#{f['id']}",
            "enlace_texto": "Ver la factura",
            "propone": None,
            "acciones": [{"accion": "apartar", "texto": "Apartar"}],
        }
        p = de_factura.get(f["id"])
        if p:
            usadas.add(p["id"])
            x["propone"] = _de_propuesta(p)
            x["acciones"] = [
                {"accion": "aceptar_propuesta", "texto": "Aceptar"},
                {"accion": "rechazar_propuesta", "texto": "Rechazar"},
            ]
        elif f["otra_lectura"]:
            otra = d | f["otra_lectura"]
            x["propone"] = {
                "quien": "segunda lectura",
                "texto": "Otra lectura de la misma factura dice otra cosa en "
                + ", ".join(CAMPOS.get(k, k).lower() for k in f["otra_lectura"])
                + ".",
                "cambios": _cambios(d, otra),
                "porque": ["Leída otra vez con la imagen realzada"],
                "propuesta": None,
                "avisos": [],
            }
            x["acciones"] = [
                {
                    "accion": "aprobar",
                    "texto": "Aprobar con la otra lectura",
                    "datos": otra,
                },
                *x["acciones"],
            ]
        cosas.append(x)

    # 2. Banco: cargos sin explicar y entradas sin clasificar
    v = Banco(b).ver()
    facturas_banco = v["facturas"]
    for m in v["movimientos"]:
        if m["estado"] not in ("mirar", "cobro"):
            continue
        x = {
            "id": f"banco:{m['id']}",
            "tipo": "banco",
            "objetivo": m["id"],
            "gravedad": "revisa",
            "titulo": f"{'Cargo' if m['importe'] < 0 else 'Entrada'} del {fecha_escrita(m['fecha'])} «{m['texto']}»",
            "importe": m["importe"],
            "fecha": m["fecha"],
            "marca": m.get("marca", ""),
            "motivos": [],
            "enlace": f"/banco#mov-{m['id']}",
            "enlace_texto": "Ver en el banco",
            "propone": None,
            "acciones": [],
        }
        p = de_banco.get(str(m["id"]))
        if p:
            usadas.add(p["id"])
            x["propone"] = _de_propuesta(p)
            x["acciones"] = [
                {"accion": "aceptar_propuesta", "texto": "Aceptar"},
                {"accion": "rechazar_propuesta", "texto": "Rechazar"},
            ]
        elif m["estado"] == "mirar" and m.get("opciones"):
            ids = m["opciones"][0]
            fs = [facturas_banco[i] for i in ids if i in facturas_banco]
            x["propone"] = {
                "quien": "emparejamiento del banco",
                "texto": "Paga "
                + " y ".join(
                    f"la factura {f['numero'] or 'sin número'} de {f['nombre']}, del {fecha_escrita(f['fecha'])} ({_euros(f['total'])} €)"
                    for f in fs
                )
                + ".",
                "cambios": [],
                "porque": [
                    "Mismo importe"
                    + (f", y el cargo nombra a {m['quien']}" if m.get("quien") else "")
                ],
                "propuesta": None,
                "avisos": [],
            }
            x["acciones"] = [
                {"accion": "casar", "texto": "Casar", "datos": {"facturas": ids}}
            ]
            if len(m["opciones"]) > 1:
                x["motivos"].append(
                    f"Hay {len(m['opciones'])} formas de casarlo: la primera es la más cercana en fechas."
                )
        elif any(r["nombra"] for r in m.get("recibos", ())):  # de las remesas de honorarios de un despacho: de cuál es se dice en «Banco»
            x["motivos"].append("Parece un recibo de una de tus remesas que ha devuelto el banco: di cuál en «Banco».")
        elif m["estado"] == "mirar" and "propuesta" in m:
            x["propone"] = {
                "quien": "banco",
                "texto": f"Es el pago del {m['impuesto']['que']}: no es un gasto del negocio." if m.get("impuesto") else f"Es «{SIN_FACTURA[m['propuesta']]}».",
                "cambios": [],
                "porque": ["Es el importe que sale aquí en esa declaración" if m.get("impuesto") else
                           f"Lo dijiste de otro cargo igual, pero {m['quien']} tiene facturas aquí y puede que falte la suya" if m["como_otro"] and m["quien"] else
                           "Lo dijiste de otro cargo igual" if m["como_otro"] else "Por el texto del movimiento"],
                "propuesta": None,
                "avisos": [],
            }
            x["acciones"] = [{"accion": "no_lleva", "texto": "Sí, es eso", "datos": {"gasto": m["propuesta"]}}]
        elif m["estado"] == "mirar":
            x["motivos"].append(
                (f"Nombra una factura de {m['quien']} que "
                 + {"descartada": "has descartado", "aparte": "está marcada como pagada de otra forma", "pagada": "ya está pagada"}.get(m["porque"], "es de otro importe") if m.get("nombra") else
                 "No casa con ninguna factura" + (f" de {m['quien']}" if m.get("quien") else ""))
                + "."
            )
        elif m.get("opciones"):  # el cobro de una factura emitida
            ids = m["opciones"][0]
            suman = sum(v["emitidas"][i]["falta"] for i in ids)
            x["propone"] = {
                "quien": "emparejamiento del banco",
                "texto": "Cobra " + " y ".join(f"la factura {i} de {v['emitidas'][i]['nombre']} ({_euros(v['emitidas'][i]['falta'])} € sin cobrar)" for i in ids) + ".",
                "cambios": [],
                "porque": [("Mismo importe" if abs(suman - m["importe"]) < 0.005 else "Es una parte de lo que falta")
                           + (f", y la entrada nombra a {m['quien']}" if m.get("quien") else "")],
                "propuesta": None,
                "avisos": [],
            }
            x["acciones"] = [{"accion": "cobrar", "texto": "Es esa" if len(ids) == 1 else "Son esas", "datos": {"facturas": ids}}]
            if len(m["opciones"]) > 1:
                x["motivos"].append(f"Hay {len(m['opciones'])} facturas que pueden ser: esta es la más antigua.")
        elif m.get("abono"):
            x["motivos"].append(f"Parece el abono de la remesa {m['abono']['remesa']}: dilo en «Banco».")
        elif m.get("propuesta"):
            x["propone"] = {
                "quien": "banco",
                "texto": f"Es «{ENTRADAS[m['propuesta']]}».",
                "cambios": [],
                "porque": [
                    f"Viene de {m['quien']}"
                    if m.get("quien")
                    else "Por el texto del movimiento"
                ],
                "propuesta": None,
                "avisos": [],
            }
            x["acciones"] = [
                {
                    "accion": "entrada",
                    "texto": "Sí, es eso",
                    "datos": {"clase": m["propuesta"]},
                }
            ]
        else:
            x["motivos"].append("Entrada de dinero sin decir qué es.")
        cosas.append(x)

    # 3. Las demás propuestas del agente (libros, datos del año, memoria, ajustes…)
    for p in pendientes:
        if p["id"] in usadas:
            continue
        cosas.append(
            {
                "id": f"propuesta:{p['id']}",
                "tipo": "agente",
                "objetivo": p["id"],
                "gravedad": "revisa",
                "titulo": dicho(p),
                "importe": None,
                "fecha": (p.get("creada") or "")[:10],
                "motivos": [],
                "enlace": "/propuestas",
                "enlace_texto": "Ver en Propuestas",
                "propone": _de_propuesta(p),
                "acciones": [
                    {"accion": "aceptar_propuesta", "texto": "Aceptar"},
                    {"accion": "rechazar_propuesta", "texto": "Rechazar"},
                ],
            }
        )

    # 4. Avisos del trimestre que toca presentar (el primero abierto; de un año que esta versión aún no lleva no hay cuentas que mirar) y lo ya
    # presentado que ahora sale distinto: lo de ese año va entre sus avisos; lo del anterior, o si no hay ninguno abierto, aparte
    por_corregir = rectificar.de_estos_años(b, hoy)

    def aviso(año, t, g, texto, p=None, enlace=""):  # sin trimestre, de lo que se presenta una vez al año
        q, traer = rectificar.en_que_trimestre(texto) if t else 0, VENIR in texto
        suyo = donde.de(texto, año, t, p) if p else None  # el sitio donde se arregla
        aqui = suyo or {"enlace": f"/trimestre#{año}/{t}", "texto": "Ver el trimestre"}
        cosas.append(
            {
                "id": f"aviso:{año}-{t}:{len(cosas)}",
                "tipo": "aviso",
                "objetivo": f"{año}/{t}",
                "gravedad": g if g in GRAVEDADES else "revisa",
                "titulo": texto,
                "importe": None,
                "fecha": "",
                "corregir": bool(q or not t),
                "motivos": [],
                "enlace": "/venir" if traer else rectificar.enlace_del_aviso(texto, año) if q else aqui["enlace"] if t else enlace or sustitutivas.enlace(año),
                "enlace_texto": "Ir a traerlo" if traer else "Ir a corregirlo" if q or not t else aqui["texto"],
                "donde": suyo,
                "propone": None,
                "acciones": [],
            }
        )

    for año, t in sorted(a for a in abiertos if a[0] in AÑOS)[:1]:
        p = mirar(b, año, t)
        for g, texto in p["avisos"]:
            if t == 4 and hoy > plazo_retenciones(año, t) and texto.startswith(RETENCIONES):  # abajo salen vencidas, y esto seguía diciendo hasta cuándo se presentan
                continue
            # las que hay que revisar y lo del banco ya salen uno a uno; y lo emitido en otro trimestre que está sin mandar a la AEAT, abajo, que lleva a donde se manda
            # las que hay que rectificar, con lo que hay que corregir
            if not texto.startswith(UNO_A_UNO) and not (g == "ojo" and ("sin enviar a la AEAT" in texto or "se prepara en ese trimestre de" in texto)):
                # con el trimestre a medias, que aún no haya ingresos se recuerda, pero no va por delante de lo que sí corre prisa
                sin_acabar = hoy <= fin_de(año, t)
                aviso(año, t, "revisa" if sin_acabar and texto.startswith(SIN_INGRESOS) else g, texto, p)
                if texto.startswith(SIN_INGRESOS) and not sin_acabar and inicio.puede_ser_de_antes(b, año, t, p):
                    cosas[-1]["motivos"] = [inicio.AUN_NO]
        if falta_nombre(b, p["datos"]) and any((x["año"], x["t"]) == (año, t) and CON_FICHERO & {*x["modelos"]} for x in r["plazos"]):
            cosas.append(
                {
                    "id": FALTA_NOMBRE,
                    "tipo": "otro",
                    "objetivo": "nombre",
                    "gravedad": "revisa",
                    "titulo": SIN_NOMBRE,
                    "importe": None,
                    "fecha": "",
                    "motivos": [],
                    "enlace": f"/anual#{año_por_defecto(b, hoy)}/quien",
                    "enlace_texto": "Ir a escribirlo",
                    "propone": None,
                    "acciones": [],
                }
            )
        por_corregir[año] = [x for x in por_corregir.get(año, ()) if x["t"] > t]
    for año, xs in por_corregir.items():
        for t, texto in rectificar.dichos(xs, año):
            aviso(año, t, "antes", texto)
    dichas = {c["titulo"] for c in cosas}
    for año in sorted({a for a, _, _ in rectificar.faltan_349(b, hoy)}):  # lo dice el primer trimestre sin presentar, que con uno vencido no es el que toca: dejaba de salir
        for _, t, texto in dichos_349(mirar(b, año, max(b.cierres[año]))["faltan_349"], b.cierres):
            if t in b.cierres[año] and texto not in dichas:
                aviso(año, t, "revisa", texto)
    for año, xs in sustitutivas.de_estos_años(b, hoy).items():
        for g, texto in sustitutivas.avisos(xs, año):
            aviso(año, 0, g, texto)
    for año, xs in sociedades.de_estos_años(b, hoy).items():
        for x in xs:
            aviso(año, 0, "antes" if x["es"] > x["era"] else "revisa", sociedades.aviso_cambiado(x, año), enlace=sociedades.enlace(año))

    def marcar(año, claves):  # lo que tiene su propio plazo se marca desde aquí (`cuentas.presentar_aparte`); el trimestre, en su pantalla
        return [{"accion": "presentado", "texto": "Marcar como presentado" if len(claves) == 1 else "Marcar como presentados",
                 "datos": {"año": año, "claves": claves}}] if claves else []

    # 5. Lo que ya venció y no consta como presentado (`revision.vencidos`): antes solo se veía en el tablero del despacho
    for v in juntos(r["vencidos"]):
        año, t = v["año"], v["t"]
        cosas.append(
            {
                "id": f"vencido:{año}-{t}" + "".join(f":{c}" for c in v["aparte"]),
                "tipo": "plazo",
                "objetivo": v["enlace"],
                "gravedad": "antes",
                "titulo": v["texto"],
                "importe": None,
                "fecha": v["fecha"],
                "vencido": True,
                "rotulo": "Vencido",
                "año": año,
                "t": t,
                "mes": v.get("mes", ""),
                "pago": v.get("pago", ""),
                "falta": v.get("falta", ""),
                "modelos": v.get("modelos", []),
                "motivos": [],
                "enlace": v["enlace"],
                "enlace_texto": "Verlos y marcarlos" if v.get("varios") else _a_donde(t, v["enlace"]),
                "varios": v.get("varios", []),
                "pagado": v.get("pagado", ""),
                "sin_nada": v.get("sin_nada", False),
                "cerro": v.get("cerro", ""),
                "otro": {"enlace": "/venir", "texto": f"{'Los presentó' if v.get('varios') else 'Lo presentó'} otro programa o la gestoría"} if v.get("venir") else None,
                "propone": None,
                "acciones": marcar(año, v["aparte"]),
            }
        )

    # 5 bis. Plazos sin presentar
    for p in r["plazos"]:
        if p["presentado"] or not p["modelos"]:  # sin modelos: solo lo que ese día cobra Hacienda en la cuenta (`cargos`)
            continue
        periodo = f"de {p['mes']}" if p.get("mes") else f"del {p['t']}T de {p['año']}" if p["t"] else f"({p['pago']}) de {p['año']}" if p.get("pago") else \
            f"del año {p['año']}"
        importes = [] if p.get("cuantos") else [(m, i) for m, i in p["importes"]]
        dias = (date.fromisoformat(p["fecha"]) - hoy).days
        # quien paga por el banco lo tiene que presentar unos días antes
        pronto = dias <= PRONTO or bool(p.get("domiciliar")) and (date.fromisoformat(p["domiciliar"]) - hoy).days <= YA
        sin_apuntar = {*p["modelos"]} <= {*p.get("sin_retener", ())}  # solo el 111 o el 115, y no se ha pagado nada con retención: lo normal es que no toque
        cosas.append(
            {
                "id": f"plazo:{p['fecha']}:{'-'.join(p['modelos'])}",
                "tipo": "plazo",
                "objetivo": p["enlace"],
                "gravedad": "ojo" if sin_apuntar else "antes" if dias <= YA else "revisa" if pronto else "ojo",
                "rotulo": _quedan(dias),
                "dias": dias,
                "titulo": (f"Renta de {p['año']} (modelo 100)" if p["modelos"] == ["100"] else f"Segundo pago de la renta de {p['año']} (modelo 102)"
                           if p["modelos"] == ["102"] else f"{', '.join(p['modelos'])} {periodo}")
                + f": hasta el {fecha_escrita(p['fecha'])}",
                "importe": None,
                "fecha": p["fecha"],
                "importes": importes,
                "modelos": list(p["modelos"]),
                "entre": p.get("entre", 0),  # comunidad de bienes: entre cuántos se paga el 130
                "antes": p.get("antes") or 0,
                "año": p["año"],
                "t": p["t"],
                "mes": p.get("mes") or "",
                "pago": p.get("pago") or "",
                "falta": p.get("falta") or "",  # por qué no hay cifra
                "sin_retener": p.get("sin_retener", []),
                "negativas": p.get("negativas", []),
                "iva_del_año": p.get("iva_del_año", False),
                "domiciliar": p.get("domiciliar", ""),
                "motivos": ["No hay nada apuntado de esos meses: si no se ha pagado nada con retención, no se presenta."]
                if sin_apuntar
                else ["1 aviso que impide presentar" if p["antes"] == 1 else f"{p['antes']} avisos que impiden presentar"]
                if p.get("antes")
                else ["Las reglas de ese año todavía no están en esta versión del programa: no se puede calcular."]
                if p["año"] not in AÑOS
                else [f"Sin cifra todavía: {p['falta']}."]
                if p.get("falta")
                else [f"Faltan datos para {'el fichero' if len(p['faltan']) == 1 else 'los ficheros'} del {seguidos(p['faltan'])}."]
                if p.get("faltan")
                else [],
                "faltan": p.get("faltan", []),
                "enlace": p["enlace"],
                "enlace_texto": _a_donde(p["t"], p["enlace"]),
                "propone": None,
                "acciones": marcar(p["año"], [c for m, c in p.get("aparte", {}).items() if m not in p["hechos"]]),
            }
        )

    # 6. Lo demás del inicio, menos lo que ya dice un aviso del trimestre (los registros sin enviar a la AEAT salían dos veces). Lo que ha llegado y está
    # sin leer o sin añadir, al revés: aquí lleva a donde se hace, y no al trimestre
    cosas = [c for c in cosas if not (c["tipo"] == "aviso" and c["titulo"].startswith(("Facturas sin leer", "Extractos recibidos")))]
    avisado = " ".join(c["titulo"] for c in cosas if c["tipo"] == "aviso")
    for c in r["pendiente"]:
        if c["texto"] in YA_SALEN or c["dicho"] in avisado or (c["texto"].endswith("sin enviar a la AEAT") and "sin enviar a la AEAT" in avisado):
            continue
        cosas.append(
            {
                "id": f"otro:{c['enlace']}:{c['texto']}",
                "tipo": "otro",
                "objetivo": c["enlace"],
                "gravedad": "antes" if "cadena" in c["texto"] or c["texto"] in (SIN_LEER, EXTRACTOS) and abiertos else "ojo" if c["texto"] == VENCIDAS else "revisa",
                "titulo": c["dicho"],
                "importe": None,
                "fecha": "",
                "motivos": [],
                "enlace": c["enlace"],
                "enlace_texto": "Ir allí",
                "propone": None,
                "acciones": [],
            }
        )

    for c in cosas:
        llano, explica = _llano(c)
        if llano != c["titulo"]:
            c["llano"] = llano
        if explica:
            c["explica"] = explica
    orden = list(TIPOS)
    cosas.sort(
        key=lambda x: (
            not x.get("vencido"),  # lo primero, aunque el trimestre abierto tenga avisos: ese aún está a tiempo
            not (x["tipo"] == "plazo" and x["gravedad"] == "antes"),  # y lo que vence hoy o en pocos días: salía el último y en gris
            GRAVEDADES.index(x["gravedad"]),
            orden.index(x["tipo"]),
            x["fecha"] or "9999",
        )
    )
    cuenta = {t: sum(x["tipo"] == t for x in cosas) for t in TIPOS}
    return {
        "negocio": r["negocio"],
        "hoy": hoy.isoformat(),
        "cosas": cosas,
        # lo que cobra Hacienda en la cuenta sin que se presente nada: no hay nada que decidir, pero conviene saberlo (`resumen.que_toca`)
        "cargos": [{"fecha": p["fecha"], **c} for p in r["plazos"] for c in p.get("cargos", ())],
        "mercantiles": r["mercantiles"],  # ni lo de una sociedad con sus cuentas (`cierre.proximos`)
        "cuenta": cuenta,
        "tipos": TIPOS,
        "graves": sum(x["gravedad"] == "antes" for x in cosas),
    }
