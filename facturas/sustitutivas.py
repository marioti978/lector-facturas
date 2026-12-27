"""Cambiar lo que se presenta una vez al año: el 390, el 190, el 180, el 184, el 347 y la renta.

Al marcarlos como presentados se guarda lo que decían (`foto`), en su marca (`cuentas.presentar_aparte`): del 190, el 180, el 184 y el 347, de cada uno su nombre y sus
importes (no los demás datos de los trabajadores, que son personales); del 390, sus casillas. El 390 se daba antes por presentado con la marca del 4.º trimestre, y en las
carpetas de entonces sigue así, en su cierre (`con_el_trimestre`). Lo que después sale distinto (`comparar`) se dice y se ayuda a cambiarlo. Con ellos no se paga nada: no hay complementarias ni recargos, sino que lo nuevo sustituye a lo de antes.

Cómo se cambia lo dice la ayuda técnica de la AEAT («Cómo modificar una declaración informativa», 17-12-2026) y depende de por dónde se presentó, porque las dos vías se
excluyen («formulario» y «fichero»):

- en el formulario de la sede: se carga allí lo presentado y se cambian sus líneas. Aquí se dice cuáles son; no hace falta ningún fichero.
- con un fichero («presentación mediante fichero» o TGVI online): con otro entero, con la «S» de sustitutiva, un número que no se haya usado y el de la que sustituye
  (`anual.identifica`). Antes de presentarlo hay que dar de baja la anterior («Baja de declaración por sustitución»): si no, lo rechaza.

El 390 se cambia con otro entero, marcado como declaración sustitutiva y con el número del anterior (instrucciones del modelo, apartado 2).

De la renta (100) se guarda lo principal (`de_la_renta`), porque lo de aquí es una estimación. Con ella sí se paga: se corrige con una autoliquidación rectificativa (art. 67 bis del
Reglamento del IRPF), que se hace en la sede modificando la que se presentó («Modificación de una declaración de Renta ya presentada», vista el 24-12-2026). No lleva fichero.

Va detrás de lo que tiene que sumar lo mismo (`rectificar`): el 390, de los 303 de ese año; el 190, de los 111; el 180, de los 115 («espera»). Si se presentó ya con el cambio
(se tocó a mano en la sede), se dice («igual») y vale lo de ahora. Sin hacer: el 390 «por rectificación de cuotas en concurso» y las complementarias que solo añaden líneas
(la sustitutiva vale para todo). Lo que se marcó antes de que se guardara la foto no se puede comparar, pero sí cambiar."""

import re
from datetime import date

from .importes import eur, seguidos
from .informativas import cual, llamarlo
from .rectificar import CENTIMO, NoSePuede, dicho

INFORMATIVAS = ("190", "180", "184", "347")
MODELOS = ("390", *INFORMATIVAS, "100")
# lo que tiene que estar corregido antes, porque el del año suma lo mismo
ANTES = {"390": "303", "190": "111", "180": "115"}
VIAS = ("formulario", "fichero")


# ---------------------------------------------------------------- lo que decía


def foto(a, modelo):
    """Lo que dice ahora ese modelo, para guardarlo al presentarlo: {casilla: importe}, el 390; [{«clave», «quien», «que», «importes»: {qué: importe}}], los
    demás. `a`: lo de `cuentas.anual`."""
    if modelo == "390":
        return {c: round(n, 2) for c, n in sorted(a["390"].items()) if re.fullmatch(r"\d+", c) and abs(n) > CENTIMO}
    sale = []

    def fila(clave, quien, que, importes):
        clave = "|".join(clave)
        if n := sum(f["clave"].partition("#")[0] == clave for f in sale):
            clave = f"{clave}#{n + 1}"
        sale.append({"clave": clave, "quien": quien, "que": que, "importes": {k: round(n, 2) for k, n in importes.items() if abs(n or 0) > CENTIMO}})

    if modelo == "184":
        if r := a["184"]:
            fila(("",), "Lo de todos", "", {"Lo ganado": r["neto"], "Ventas y otros ingresos": r["ingresos"], "Gastos": r["gastos"]}
                 | {que.capitalize() if "gastos" in que else f"Gastos de {que}": n for que, n in r["detalle"].items()} | {"Cifra de negocios": r["cifra"], "Retenciones": r["retenciones"]})
            for x in r["socios"]:
                fila((x["nif"] or x["nombre"],), x["nombre"] or x["nif"], "", {"Le toca": x["importe"], "Difícil justificación": x["dificil"],
                                                                              "Rendimiento previo": x["previo"], "Retenciones": x["retencion"], "Su parte, en %": x["parte"]})
    elif modelo == "347":
        for d in a["347"]:
            aparte = "local" if d["local"] else "caja" if d["caja"] else "isp" if d["isp"] else ""
            que = ("compras" if d["clave"] == "A" else "ventas") + {"local": ", alquiler del local", "caja": ", criterio de caja", "isp": ", el IVA lo declaras tú"}.get(aparte, "")
            fila((d["quien"], d["clave"], aparte), d["nombre"], que,
                 {"Total del año": d["total"]} | ({} if d["anual"] else {f"{q}.º trimestre": n for q, n in enumerate(d["trimestres"], 1)})
                 | {"Cobrado o pagado en el año": d["cobrado"] if d["caja"] else 0, "En efectivo": d["metalico"]}
                 | {f"Venta de inmuebles, {q}.º trimestre": n for q, n in enumerate(d["inmuebles"], 1)})
    else:
        for f in a["190"]:
            if f["modelo"] == modelo:
                fila((f["nif"] or f["nombre"], cual(f)), llamarlo(f), "alquiler" if modelo == "180" else
                     f"{'sueldo' if f['clase'] == 'trabajo' else 'profesional o actividad'}, clave {cual(f)}", {"Pagado": f["importe"], "Retenciones": f["retencion"]})
    return sale


# De la renta, lo que decide lo que se paga: qué es y cómo se dice en una frase. El resultado es el de aquí, que no sabe todo lo que se declaró
_RENTA = {"neto": ("Rendimiento neto de la actividad", "el rendimiento neto"), "retenciones": ("Retenciones de los clientes", "las retenciones"),
          "pagos": ("Pagos a cuenta (130 o 131)", "los pagos a cuenta"), "resultado": ("Resultado, según la estimación de aquí", "el resultado")}  # en negativo, a devolver


def de_la_renta(b, año, p):
    """Lo principal de la renta de ese año, para guardarlo al presentarla: {«neto», «retenciones», «pagos», «resultado»: [casilla, importe], «version»: la del programa}. Sin
    la comunidad autónoma no hay resultado; y nada, si aquí falta lo de algún trimestre que presentó otro programa: al traerlo no es que haya cambiado. `p`: lo de
    `cuentas.preparar` del 4.º trimestre."""
    from . import renta
    from .version import VERSION

    if p["modelos"][3][1].falta:
        return {}
    try:
        r = b.una_vez(("renta", año), lambda: renta.calcular(b, año, p))
    except ValueError:  # en módulos sin la actividad elegida, o de un año sin sus reglas
        return {}
    c, act = r["cuota"] or {}, r.get("d1") or r["d2"]
    sale = {"neto": ["1479" if r["modulos"] else "0224", act["1479" if r["modulos"] else "0224"]],
            "retenciones": ["0599", round(sum(x.get("retencion") or 0 for x in p["ingresos"]), 2)], "pagos": ["0604", c.get("0604", renta._pagos(p)[0])]}
    return sale | ({"resultado": ["0670", c["0670"]]} if c else {}) | {"version": VERSION}


def _de_ahora(b, año, a, modelo):
    return de_la_renta(b, año, a["preparado"]) if modelo == "100" else foto(a, modelo)


def _titulos_390():
    """{casilla: qué es}, cada una entendible sola: «Compras corrientes al 21 %: cuota»."""
    from .anual import TITULOS_390

    sale, de = {}, ""
    for c, texto in TITULOS_390:
        if m := re.fullmatch(r"(.+[:,] )base", texto):
            de = m[1]
        # lo que va detrás de una base es suyo: «Cuota», «Cuota al 21 %», «Recargo»…
        sale[c] = de + texto.partition(" al ")[0].lower() if re.match(r"(Cuota|Recargo|Compensación que)\b(?!.*:)", texto) else texto
    return sale


def _filas(modelo, antes, ahora):
    """Lo que cambia: [{«quien», «que», «hacer»: «cambiar» | «añadir» | «quitar», «cambios»: [{«que», «era», «es»}]}]."""
    if modelo == "100":
        cambian = [k for k in _RENTA if k in antes and k in ahora and abs(antes[k][1] - ahora[k][1]) > CENTIMO]
        if cambian == ["resultado"] and antes.get("version") != ahora["version"]:
            return []  # con otra versión del programa pueden ser otras las tablas de la cuota: aquí no ha cambiado nada
        return [{"quien": _RENTA[k][0], "que": f"casilla {ahora[k][0]}", "hacer": "cambiar", "cambios": [{"que": "", "era": antes[k][1], "es": ahora[k][1]}]} for k in cambian]
    if modelo == "390":
        titulos = _titulos_390()
        antes, ahora = ({c: {"quien": titulos.get(c, ""), "que": f"casilla {c}", "importes": {"": n}} for c, n in x.items()} for x in (antes, ahora))
    else:
        antes, ahora = ({f["clave"]: f for f in x} for x in (antes, ahora))
    sale = []
    for k in [*antes, *(k for k in ahora if k not in antes)]:
        era, es = antes.get(k, {}).get("importes", {}), ahora.get(k, {}).get("importes", {})
        cambios = [{"que": q, "era": era.get(q, 0), "es": es.get(q, 0)} for q in {**era, **es} if abs(era.get(q, 0) - es.get(q, 0)) > CENTIMO]
        if cambios:
            f = ahora.get(k) or antes[k]
            sale.append({"quien": f["quien"], "que": f["que"], "cambios": cambios,
                         "hacer": "cambiar" if modelo == "390" or k in antes and k in ahora else "añadir" if k in ahora else "quitar"})
    return sorted(sale, key=lambda f: int(f["que"].split()[1])) if modelo == "390" else sale


# ---------------------------------------------------------------- qué ha cambiado


def con_el_trimestre(b, año):
    """Si el 390 de ese año se dio por presentado con la marca del 4.º trimestre: lo hacían las versiones de antes, y lo que presentó otro programa va así. Desde
    que lleva la suya, el cierre lo dice («390»: False)."""
    cierre = (b.cierres.get(año) or {}).get(4)
    return cierre is not None and cierre.get("390") is not False


def consta_390(b, año):
    return "390" in (b.otros_presentados.get(año) or {}) or con_el_trimestre(b, año)


FALTA_390 = "El 390 no consta como presentado: su fichero sí es para presentarlo. Después se marca con su botón."  # de los que se preparan con el 4.º trimestre ya presentado


def declarado_390(b, año):
    """Las casillas del 390 que consta como presentado, o None si no consta o no se guardaron."""
    marca = (b.otros_presentados.get(año) or {}).get("390") or ((b.cierres.get(año) or {}).get(4) or {}).get("390")
    return marca.get("declarado") if isinstance(marca, dict) else None


def _presentados(b, año, datos):
    """{modelo: {«dia», «declarado», «corregido»}} de lo del año que consta como presentado. «declarado»: None, si se marcó antes de que se guardara."""
    from .cuentas import con_fichero_390

    marcas, cierre = dict(b.otros_presentados.get(año) or {}), (b.cierres.get(año) or {}).get(4) or {}
    if not con_fichero_390(datos):
        marcas.pop("390", None)
    elif "390" not in marcas and con_el_trimestre(b, año) and not cierre.get("externo"):  # el que se presentó con otro programa no se sabe qué decía
        marcas["390"] = cierre.get("390") or {}
    return {m: {"dia": "", "declarado": None, "corregido": []} | (marcas[m] if isinstance(marcas[m], dict) else {"dia": marcas[m]}) for m in MODELOS if m in marcas}


def comparar(b, año, a):
    """[{«modelo», «dia», «filas»: lo que cambia, «sin_foto», «nadie»: ahora no hay a quién declarar, «espera»: lo que hay que corregir antes, «corregido»}] de lo del
    año que ya se presentó. `a`: lo de `cuentas.anual`."""
    p, sale = a["preparado"], []
    for modelo, x in _presentados(b, año, p["datos"]).items():
        ahora = _de_ahora(b, año, a, modelo)
        if modelo != "390" and not ahora and not x["declarado"] and not x["corregido"]:  # ni entonces ni ahora: no hay nada que cambiar
            continue
        antes = next((y for y in p["por_corregir"] if y["modelo"] == ANTES.get(modelo) and y["clase"] not in ("sola", "externo")), None)
        sale.append({"modelo": modelo, "dia": x["dia"], "sin_foto": x["declarado"] is None or modelo == "100" and not x["declarado"], "nadie": not ahora and modelo not in ("390", "100"), "corregido": x["corregido"], "preparado": x.get("por_presentar") or {},
                     "filas": [] if x["declarado"] is None else _filas(modelo, x["declarado"], ahora),
                     "espera": f"{dicho(antes)} de {año}" if antes else ""})
    return sale


def cambian(x):
    """«cambian 2 líneas»."""
    n, que = len(x["filas"]), "casilla" if x["modelo"] == "390" else "línea"
    if x["modelo"] == "100":
        cuales = [corto for titulo, corto in _RENTA.values() if any(f["quien"] == titulo for f in x["filas"])]
        return f"cambia{'n' * (n > 1 or cuales[0].startswith(('las', 'los')))} {seguidos(cuales)}"
    return f"cambia una {que}" if n == 1 else f"cambian {n} {que}s"


def nombre(modelo):
    """Cómo se dice en una frase: «390 de 2026», «renta de 2026»."""
    return "renta" if modelo == "100" else modelo


def _dice(f, cuando):
    n = f["cambios"][0][cuando]
    return f"{eur(abs(n))} {'a devolver' if n < 0 else 'a pagar'}" if f["quien"] == _RENTA["resultado"][0] else eur(n)


def avisos(lista, año):
    """[(gravedad, texto)] de lo de `comparar`: uno solo, con todo lo del año, y otro de la renta, con la que sí se paga."""
    mal, sale = [x for x in lista if x["filas"] and x["modelo"] != "100"], []
    if mal:
        cuales = seguidos([f"el {x['modelo']} ({cambian(x)})" for x in mal])
        dice = f"El {mal[0]['modelo']} de {año} ya se presentó y ahora no sale igual: {cambian(mal[0])}. " if len(mal) == 1 else f"De lo del año {año} ya presentado, ahora no salen igual {cuales}. "
        sale.append(("revisa", f"{dice}Algo se ha tocado después. Si lo de ahora es lo bueno, hay que cambiarlo también en Hacienda: en «Año» ({año}), en «Corregir lo presentado»."))
    for x in lista:
        if x["modelo"] == "100" and x["filas"]:
            sale.append(("revisa", f"La renta de {año} ya se presentó y ahora sale otra cosa: " + "; ".join(
                f"{f['quien'].lower()}, {_dice(f, 'era')} al presentarla y {_dice(f, 'es')} ahora" for f in x["filas"])
                + f". Si lo de ahora es lo bueno, hay que rectificarla: en «Año» ({año}), en «Corregir lo presentado»."))
    return sale


def enlace(año):
    return f"/anual#{año}/corregir"


def pendientes(b, año):
    """Lo de ese año que ya se presentó y ahora sale distinto. Las cuentas del año solo se hacen si hay algo con que comparar."""
    from .cuentas import mirar_anual

    marcas = b.otros_presentados.get(año) or {}
    if not ((b.cierres.get(año) or {}).get(4) or {}).get("390") and not any(isinstance(marcas.get(m), dict) for m in MODELOS):
        return []
    return [x for x in mirar_anual(b, año)["sustituir"] if x["filas"]]


def de_estos_años(b, hoy):
    """{año: [lo de `pendientes`]} de los dos años anteriores (lo de uno se presenta al siguiente), sin los que no tienen nada."""
    from .trimestre import AÑOS

    return {año: x for año in (hoy.year - 2, hoy.year - 1, hoy.year) if año in AÑOS and (x := pendientes(b, año))}


# ---------------------------------------------------------------- el fichero, y darlo por presentado


def numeros(año, x):
    """(el número que lleva en su fichero la que se presentó, si se hizo con este programa; el de la siguiente). Cada una, uno distinto (`anual.identifica`)."""
    n = 1 + sum(y["clase"] == "sustitutiva" for y in x["corregido"])
    return f"{x['modelo']}{año}{n:06d}", f"{x['modelo']}{año}{n + 1:06d}"


def _hallar(b, año, modelo):
    from .cuentas import anual

    x = next((x for x in anual(b, año)["sustituir"] if x["modelo"] == modelo), None)
    if x is None:
        raise NoSePuede(f"El {modelo} de {año} no consta como presentado: el que hay que presentar es el normal. Recarga la página.")
    if x["espera"]:
        raise NoSePuede(f"Corrige antes el {x['espera']}: el {modelo} tiene que sumar lo mismo.")
    return x


def ruta(b, año, modelo):
    """El fichero para la sede. Con otro nombre que el normal, para que no se confundan."""
    return b.carpeta / "trimestres" / (f"{año}_0A_390_sustitutiva.txt" if modelo == "390" else f"{año}_{modelo}_sustitutiva.{modelo}")


def _numero(modelo, escrito, x):
    n = re.sub(r"\D", "", str(escrito or ""))
    if n and n in {y["justificante"] for y in x["corregido"]}:
        raise NoSePuede("Ese es el número de uno que ya se cambió por otro: hace falta el del último que se presentó.")
    if len(n) != 13 or not n.startswith(modelo):
        raise NoSePuede(f"Falta el número de justificante de lo que presentaste: son 13 cifras y empieza por {modelo}.")
    return n


def fichero(b, año, modelo, justificante=""):
    """Escribe el fichero que sustituye al que se presentó: (ruta, [lo que hay que mirar])."""
    from .cuentas import fichero_informativa
    from .ficheros_aeat import escribir_anual

    x = _hallar(b, año, modelo)
    if modelo == "100":
        raise NoSePuede("La renta no lleva fichero: se modifica en la web de Hacienda la que se presentó.")
    if x["nadie"]:
        raise NoSePuede(f"Con lo de ahora no hay a quién declarar en el {modelo} de {año}: no hay fichero que hacer.")
    anterior = _numero(modelo, justificante, x)
    if modelo == "390":
        f, mal = escribir_anual(b, año, {"sustituye": anterior})
        if not f:
            raise NoSePuede("No se puede hacer el fichero. " + " ".join(mal))
        _preparado(b, año, modelo, anterior)
        return f, mal
    nuevo = numeros(año, x)[1]
    if nuevo == anterior:  # se presentó con otro programa, y con el número que tocaba ahora
        nuevo = f"{modelo}{año}{int(nuevo[7:]) + 1:06d}"
    f, mal = fichero_informativa(b, año, modelo, (nuevo, anterior))
    if mal:
        raise NoSePuede("No se puede hacer el fichero. " + " ".join(mal))
    _preparado(b, año, modelo, anterior)
    return f, []


def _preparado(b, año, modelo, anterior):
    """Guarda con qué número se ha hecho el fichero, hasta que se diga que está presentado: al recargar la página se perdía."""
    from . import cuentas

    with cuentas._turno, b.turno():
        c, guardar = _abrir(b, año, modelo)
        c["por_presentar"] = {"justificante": anterior} | ({} if modelo == "390" else {"via": "fichero"})
        guardar()


def de_mas(b, año):
    """Los ficheros sustitutivos de ese año que ya no tocan: de lo que no consta como presentado."""
    from .cuentas import mirar_anual

    suyos = {x["modelo"] for x in mirar_anual(b, año)["sustituir"]}
    return {f for m in MODELOS if m not in suyos and (f := ruta(b, año, m)).is_file()}


def _abrir(b, año, modelo):
    """(todo lo presentado de su clase, lo de ese modelo, cómo se guarda)."""
    if modelo == "390" and "390" not in (b.otros_presentados.get(año) or {}) and con_el_trimestre(b, año):
        todo = b.cierres
        return todo[año][4].setdefault("390", {}), lambda: setattr(b, "cierres", todo)
    todo = b.otros_presentados
    if not isinstance(todo[año][modelo], dict):  # marcado antes de que se guardara lo que decía
        todo[año][modelo] = {"dia": todo[año][modelo]}
    return todo[año][modelo], lambda: setattr(b, "otros_presentados", todo)


def presentada(b, año, modelo, via="", justificante="", hoy=None, igual=False, copia=lambda: None):
    """Ya está cambiado en Hacienda: desde ahora, lo presentado es lo de ahora. `igual`: no se ha cambiado nada; lo que se presentó entonces ya decía lo de ahora."""
    from . import cuentas

    with cuentas._turno, b.turno():
        x = _hallar(b, año, modelo)
        sustituye, via, justificante = "", via or x["preparado"].get("via", ""), justificante or x["preparado"].get("justificante", "")
        if not igual and not x["nadie"] and modelo != "100":
            if modelo != "390" and via not in VIAS:
                raise NoSePuede("Falta decir cómo se presentó: en el formulario de la sede o con un fichero.")
            sustituye = _numero(modelo, justificante, x) if modelo == "390" or via == "fichero" else ""
        copia()
        c, guardar = _abrir(b, año, modelo)
        c.pop("por_presentar", None)
        apunte = {"clase": "igual" if igual else "baja" if x["nadie"] else "sustitutiva" if sustituye else "rectificada" if modelo == "100" else "cambiada",
                  "dia": (hoy or date.today()).isoformat(), "justificante": sustituye, "antes": c.get("declarado")}
        c["declarado"] = _de_ahora(b, año, cuentas.anual(b, año), modelo)
        c.setdefault("corregido", []).append(apunte)
        guardar()
        return apunte | {"modelo": modelo, "filas": len(x["filas"])}


def deshacer(b, año, modelo, copia=lambda: None):
    """Quita el último cambio de ese modelo: vuelve a valer lo que se presentó antes."""
    from . import cuentas

    with cuentas._turno, b.turno():
        try:
            c, guardar = _abrir(b, año, modelo)
            suya = c["corregido"][-1]
        except (KeyError, IndexError):
            raise NoSePuede("Ese cambio ya no está. Recarga la página.") from None
        copia()
        c["declarado"] = suya["antes"]
        if suya["antes"] is None:
            del c["declarado"]
        c["corregido"].pop()
        if not c["corregido"]:
            del c["corregido"]
        if not c:  # el 390 que iba con el 4.º trimestre
            todo = b.cierres
            del todo[año][4]["390"]
            b.cierres = todo
        else:
            guardar()


# ---------------------------------------------------------------- para la pantalla y la terminal

_HECHO = {"sustitutiva": "con otro, que sustituye al {n}", "cambiada": "en el formulario de la sede", "baja": "dado de baja", "igual": "lo presentado ya llevaba el cambio",
          "rectificada": "con una autoliquidación rectificativa"}
# qué se hace en la sede en cada caso, con los nombres que tiene allí cada cosa (ayuda técnica de la AEAT)
_PASOS = {
    "formulario": ("En la sede, entra en el formulario del {modelo} de {año} y elige «Cargar la declaración presentada».",
                   "Cambia, añade o quita sus líneas.",
                   "Pulsa «Validar» y, si no da errores, «Firmar y Enviar»."),
    "fichero": ("En la sede, en «Presentación mediante fichero» del {modelo}, pulsa «Leer fichero» y elige el que se ha hecho. Mira que no dé errores, pero no lo presentes todavía.",
                "Da de baja el que presentaste: en «Consultas y bajas de declaraciones», pulsa su número y, en «Servicios disponibles», «Baja de declaración por sustitución».",
                "Vuelve al fichero y pulsa «Presentar registros correctos»."),
    "390": ("En la sede, importa el fichero en el formulario del 390 de {año}.",
            "Comprueba que sale marcado como declaración sustitutiva y con el número del anterior, y preséntalo."),
    "100": ("En la sede, entra en la renta de {año} y, en «Servicios disponibles», pulsa «Modificar declaración» y «Modificar declaración presentada».",
            "Cambia lo de la actividad, con las casillas de «Renta», más abajo en esta página. Hacienda calcula la diferencia con lo que se presentó.",
            "Pulsa «Presentar declaración»: es una autoliquidación rectificativa, se pague más o menos. Si sale a pagar más y ya ha acabado el plazo, llevará un recargo."),
    "nadie": ("En la sede, en «Consultas y bajas de declaraciones», pulsa su número y dalo de baja; si se presentó en el formulario, también vale borrar allí sus líneas.",),
}


def ver(lista, año):
    """Lo de `comparar`, para enseñarlo: cada modelo, con lo que cambia, lo que hay que hacer (según por dónde se presentó) y lo que ya se cambió."""
    from .niveles import MODELOS as llanos

    sale = []
    for x in lista:
        m = x["modelo"]
        vias = ("nadie",) if x["nadie"] else (m,) if m in ("390", "100") else VIAS
        sale.append({k: x[k] for k in ("modelo", "dia", "filas", "sin_foto", "nadie", "espera")} | {
            "cambian": cambian(x) if x["filas"] else "", "llano": llanos.get(m, ""), "dicho": f"{'la' if m == '100' else 'el'} {nombre(m)}", "numero": "" if m in ("390", "100") else numeros(año, x)[0], "preparado": x["preparado"],
            "ultimo": next((y["dia"] for y in reversed(x["corregido"]) if y["clase"] == "sustitutiva"), ""),
            "pasos": {v: [y.format(modelo=m, año=año) for y in _PASOS[v]] for v in vias},
            "hechos": [{"dia": y["dia"], "como": _HECHO[y["clase"]].format(n=y["justificante"])} for y in reversed(x["corregido"])]})
    return sale
