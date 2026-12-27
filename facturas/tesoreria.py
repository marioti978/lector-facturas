"""Previsión de tesorería: cuánto dinero habrá en el banco los próximos meses.

Parte del último saldo del extracto (o del que escriba la persona), suma lo que suele entrar y salir cada mes según el propio extracto
y resta los impuestos en su fecha, con lo que ya se sabe de cada trimestre. Es una estimación y se dice de dónde sale cada cifra."""

from calendar import monthrange
from datetime import date, timedelta

from . import rectificar
from .banco import IMPUESTOS, Banco, palabras
from .bandeja import quieta
from .comprobar import fecha_escrita, fecha_iso
from .importes import cantidad, seguidos
from .inicio import cerrado
from .libros import RESULTADO, _eur
from .mensuales import MESES
from .resumen import RETENCIONES, habil, plazo_retenciones
from .trimestre import AÑOS

HISTORIA = 3  # meses enteros que se miran hacia atrás
HABITUALES = (
    "venta",
    "cliente",
    "cliente_antes",
    "otro",
)  # lo que entra cada mes; los traspasos, préstamos y devoluciones, no
ORILLA = 7  # días: con movimientos en la primera y en la última semana de un mes, el extracto lo cubre entero


def plazo(año, t, modelo=""):
    """Último día para presentar y pagar los trimestrales: el 20 del mes siguiente; el 4.º, el 30 de enero, menos el 111 y el 115, que también
    vencen el 20. Si cae en sábado, domingo o festivo nacional, el siguiente hábil, como en «Inicio» (`resumen.habil`)."""
    if modelo in RETENCIONES:
        return plazo_retenciones(año, t)
    return habil(date(año + 1, 1, 30) if t == 4 else date(año, 3 * t + 1, 20))


def fecha_de_saldo(fecha, hoy=None):
    """Si `fecha` (AAAA-MM-DD) vale como fecha de un saldo escrito a mano: existe, no es posterior a hoy ni de otro siglo (con el año
    9999 o el 1 no hay plazos que calcular, y la pantalla dejaba de abrirse)."""
    return bool(fecha) and fecha_iso(fecha) == fecha and "2000-01-01" <= fecha <= (hoy or date.today()).isoformat()


def guardar(b, escrito):
    """Cambia, de lo escrito a mano, solo lo que se manda, que es lo que se ha tocado: el saldo de una pestaña de ayer pisaba el de hoy."""
    from .cuentas import _turno

    with _turno, b.turno():
        b.tesoreria = b.tesoreria | escrito


def _mes(d):
    return d.year * 12 + d.month - 1


def _de(n):
    return date(n // 12, n % 12 + 1, 1)


def historia(movimientos, sale, hasta):
    """Media de entradas y salidas habituales por mes, con los últimos meses enteros del extracto (hasta el día del saldo)."""
    dias = sorted(d for m in movimientos if (d := date.fromisoformat(m["fecha"])) <= hasta)
    # un mes cuenta si el extracto lo cubre entero, también el primero y el último: antes hacían falta movimientos del anterior y del siguiente
    enteros = [
        n
        for n in sorted({_mes(d) for d in dias})
        if dias[0] < _de(n) + timedelta(days=ORILLA) and dias[-1] >= _de(n + 1) - timedelta(days=ORILLA)
    ][-HISTORIA:]
    if not enteros:
        return None
    entra = sale_ = personal = 0
    for m in movimientos:
        if _mes(date.fromisoformat(m["fecha"])) not in enteros:
            continue
        s = sale.get(m["id"], {})
        if s.get("con") or s.get("gasto") in ("devuelto", "impuestos"):  # el dinero no se ha ido (a otra cuenta de aquí, o lo devolvió el banco), o son los de abajo
            continue
        if m["importe"] > 0 and (
            s.get("clase") in HABITUALES
            or s.get("estado") == "cobro"
            and s.get("propuesta") in ("venta", "cliente")
        ):
            entra += m["importe"]
        elif m["importe"] < 0 and not IMPUESTOS.search(" ".join(palabras(m["texto"]))):
            if s.get("estado") == "no_lleva" and s.get("gasto") in ("", "personal", "traspaso"):
                personal -= m["importe"]
            else:
                sale_ -= m["importe"]
    n = len(enteros)
    return {
        "meses": [f"{MESES[_de(x).month - 1]} de {_de(x).year}" for x in enteros],
        "entradas": round(entra / n, 2),
        "salidas": round(sale_ / n, 2),
        "personal": round(personal / n, 2),
    }


def _liquidaciones(b, año, t):
    """Lo que se declara de un trimestre, con lo apuntado hasta ahora: [{modelo, desde, meses, vence, de, sale, resta, hay, fijo, cierto, texto}].
    Se paga `sale - resta`: `resta` es lo que se compensa de antes, que no crece con los días. `hay`: si lo apuntado ya dice algo (ventas,
    en el IVA y el pago a cuenta). `fijo`: no depende de los días que lleve el periodo (módulos, los pagos a cuenta de 2027 y el 309, que es
    de las compras que haya). Una sociedad no tiene 130 (su impuesto, el 202 y el 200, va aparte) y quien lleva el SII, un 303 por mes. Con el IVA en
    declaración anual (`iva_anual`), lo que cobra Hacienda de enero a septiembre y, en el 4.º trimestre, el año entero menos eso. De lo que ya consta como presentado, lo que
    se presentó: es lo que se cobra, aunque después haya entrado algo o lo presentara otro programa y aquí no esté."""
    from . import iva_anual
    from .cuentas import mirar
    from .no_periodica import a_pagar
    from .oss import plazo as plazo_369
    from .resumen import plazo_303_mensual
    from .trimestre import mes_de, nombre_periodo

    x, sale = mirar(b, año, t), []
    (iva, irpf), modulos, del_trimestre = x["modelos"][-1], x["actividad_modulos"], tuple(range(3 * t - 2, 3 * t + 1))
    if t < x["datos"]["primero"]:  # todavía no había negocio (`inicio`)
        return []
    con_ventas = {mes_de(i) for i in x["ingresos"] if i["t"] == t}
    cierre, aparte = x["hecho"].get(t) or {}, b.otros_presentados.get(año, {}) if t == 4 else {}

    def consta(que, ahora, c=cierre):
        return rectificar.suyas(c, que) or ahora

    def va(modelo, importe, meses=del_trimestre, vence=None, de=f"del {t}T de {año}", resta=0, hay=None, fijo=False, texto=""):
        sale.append({"modelo": modelo, "desde": año * 12 + meses[0] - 1, "meses": len(meses), "vence": vence or plazo(año, t, modelo), "de": de, "sale": importe + resta,
                     "resta": resta, "hay": bool(con_ventas & set(meses)) if hay is None else hay, "fijo": fijo, "cierto": fijo and modelo != "309" and not (modelo == "303" and t == 4),
                     "texto": texto or f"Modelo {modelo} {de}"})

    for per, meses, m in x["meses_303"] or [(f"{t}T", del_trimestre, iva)]:
        if (meses[0] - 1) // 3 + 1 == t:
            m = m if "pago" in m else consta("303", m, b.meses_303.get(año, {}).get(per) or {} if x["meses_303"] else cierre)
            suyo = {} if per.endswith("T") else {"vence": plazo_303_mensual(año, int(per)), "de": f"de {nombre_periodo(per)} de {año}"}
            if "pago" in m:
                suyo = {"texto": f"{iva_anual.PAGO}, que cobra Hacienda en tu cuenta", "hay": True}
            elif "pagos" in m:
                meses, suyo = tuple(range(1, 13)), {"de": f"de todo {año}", "hay": bool(x["ingresos"])}
            va("303", m["71"], meses, resta=round(m.get("78", 0) + m.get("pagos", 0), 2), fijo=bool(modulos) or "pago" in m, **suyo)
    # en una comunidad de bienes lo paga cada uno, de lo suyo; y hay quien no tiene que presentarlo (`pagos_130`)
    if not x["datos"].get("sociedad") and not x["datos"].get("atribucion") and (cierre.get("130") or not irpf.no_toca):
        de_modulos = modulos or "131" in (cierre.get("justificantes") or {})
        va("131" if de_modulos else "130", consta("130", irpf).get("19", 0), fijo=bool(modulos) and not irpf.get("04"))
    de_ahora = {n[:3]: m for n, m, _ in x["retenciones"]}
    for modelo in RETENCIONES:
        marca = aparte.get(f"{modelo} 4T")
        if any((m := consta(modelo, de_ahora.get(modelo) or {}, marca if isinstance(marca, dict) and not cierre else cierre)).values()):
            va(modelo, m.get(RESULTADO[modelo], 0), hay=True)
    if (n := round(sum(max(0, m.get("24", 0)) for m in cierre["309"].values()), 2) if "309" in cierre else a_pagar(x["m309"])) > 0:
        va("309", n, hay=True, fijo=True)
    va("369", x["m369"]["total"], vence=plazo_369(año, t), hay=bool(x["m369"]["total"]))
    return sale


def impuestos(b, desde, hasta, hoy=None):
    """[{fecha, texto, importe, estimado, como}] de lo que se paga a Hacienda entre `desde` (el día del saldo) y `hasta`. De un periodo que
    a `hoy` (el día de verdad, no el del saldo) no ha acabado se estira lo que va apuntado. Con el periodo recién empezado o sin ventas eso
    no dice nada: una factura del día 2 salía por cuarenta, y quien apunta las ventas al acabar el trimestre no tenía impuestos en la
    previsión; entonces se cuenta lo que salió en el anterior (`como`). Las nóminas y el alquiler, siempre: son los mismos cada trimestre."""
    from .apuntes import cada_mes
    from .cuentas import mirar
    from .oss import plazo as plazo_369
    from .resumen import _renta, _sociedades, plazo_303_mensual, que_toca

    sale, avisos = [], []
    hoy = hoy or desde

    def paga(modelo, n, cuando, de, estimado=False, como="", texto=""):
        if n > 0 and desde <= cuando <= hasta:
            sale.append({"fecha": cuando.isoformat(), "texto": texto or f"Modelo {modelo} {de}", "importe": round(n, 2), "estimado": estimado, "como": como})

    for año in range(desde.year - 1, hasta.year + 1):
        mensual = año in AÑOS and cada_mes(b.hoja(año)["datos"])
        for t in (1, 2, 3, 4):
            # el de la ventanilla única vence después que los demás; las retenciones del 4.º trimestre, antes; y quien presenta un 303 cada mes, cada uno en su plazo
            vencen = [plazo(año, t), plazo_retenciones(año, t), plazo_369(año, t), *(plazo_303_mensual(año, m) for m in range(3 * t - 2, 3 * t + 1) if mensual)]
            if not any(desde <= x <= hasta for x in vencen):
                continue
            if año not in AÑOS:
                avisos.append(
                    f"Los impuestos del {t}T de {año} no se pueden calcular todavía: no están las reglas de ese año."
                )
                continue
            if t not in (p := mirar(b, año, t))["hecho"] and cerrado(año, t, p) and not p["modelos"][-1][0].get("pago"):  # si no, se contaba «como el del» último que estuvo abierto
                continue
            suyas, antes = _liquidaciones(b, año, t), []
            if desde <= plazo(año, t) <= hasta and (sin := que_toca(b, año, t).get("sin_justificante")):
                avisos.append(f"No está el justificante del {seguidos(sin)} del {t}T de {año}, que se presentó con otro programa: aquí se cuenta lo que sale con lo apuntado, que puede no ser lo que "
                              "se cobre. Tráelo, en «Venir de otro programa».")
            if desde <= plazo(año, t) <= hasta and mirar(b, año, t)["modelos"][-1][1].no_toca == "aeat" and not any("lo calcula Hacienda" in x for x in avisos):
                avisos.append("El pago a cuenta de la renta (130) lo calcula Hacienda y lo cobra en tu cuenta el último día de cada plazo: aquí no se cuenta, réstalo.")
            if _de(año * 12 + 3 * t) > hoy:  # aún no ha acabado
                a, q = (año, t - 1) if t > 1 else (año - 1, 4)
                antes = _liquidaciones(b, a, q) if a in AÑOS else []
                # las nóminas y el alquiler que aún no están apuntados, si los hubo el trimestre anterior
                hay = {x["modelo"] for x in suyas}
                suyas += [x | {"desde": año * 12 + 3 * t - 3, "vence": plazo(año, t, x["modelo"]), "de": f"del {t}T de {año}", "sale": 0,
                               "texto": f"Modelo {x['modelo']} del {t}T de {año}"}
                          for x in antes if x["modelo"] in ("111", "115") and x["modelo"] not in hay]
            for x in suyas:
                n, inicio, fin, como = x["sale"] - x["resta"], _de(x["desde"]), _de(x["desde"] + x["meses"]), ""
                if hoy < fin and not (x["fijo"] and (x["sale"] or x["modelo"] == "303")):  # el 131 de un año sin unidades escritas, como el último
                    parte = max(0, (hoy - inicio).days) / (fin - inicio).days
                    previo = max((y for y in antes + suyas if (y["modelo"], y["meses"]) == (x["modelo"], x["meses"]) and _de(y["desde"] + y["meses"]) <= hoy),
                                 key=lambda y: y["desde"], default=None)
                    if previo and x["modelo"] in ("111", "115"):
                        n, como = max((n, ""), (previo["sale"], previo["de"]))
                    elif previo and (parte < 1 / 3 or not x["hay"] or x["fijo"]):
                        n, como = previo["sale"] - x["resta"], previo["de"]
                    else:
                        n = x["sale"] / parte - x["resta"] if parte else 0
                paga(x["modelo"], n, x["vence"], x["de"], hoy < fin and (not x["cierto"] or bool(como)), como and f"como el {como}", x["texto"])
    for x in _sociedades(b, desde, hasta):  # el 202 y el 200, con lo que sale hoy de la contabilidad
        for modelo, n in x["importes"]:
            paga(modelo, n, date.fromisoformat(x["fecha"]), f"({x['pago']}) de {x['año']}" if modelo == "202" else f"de {x['año']}")
        if x.get("falta"):
            avisos.append(f"El 202 ({x['pago']}) de {x['año']}, del {fecha_escrita(x['fecha'])}, no se cuenta: {x['falta']}.")
    for x in _renta(b, desde, hasta):
        (modelo,), año, dia, n = x["modelos"], x["año"], fecha_escrita(x["fecha"]), x["total"]
        if modelo == "102":  # el segundo pago
            paga(modelo, x["importes"][0][1], date.fromisoformat(x["fecha"]), f"de {año}", True)
        elif "100" in b.otros_presentados.get(año, {}):  # se pudo pagar al presentarla, desde abril: contarla otra vez la restaría dos veces
            avisos.append(f"La renta de {año} está marcada como presentada y aquí no se cuenta: si sale a pagar y está domiciliada, se cobra hacia el {dia}.")
        elif n is None:
            avisos.append(f"La renta de {año} se presenta hasta el {dia} y aquí no se cuenta: {x['falta']}.")
        elif n < 0:
            avisos.append(f"La renta de {año} sale a devolver ({_eur(-n)}, con lo escrito en «Renta»): no se suma, porque no se sabe qué día la pagará Hacienda.")
        elif n:
            paga(modelo, x["importes"][0][1], date.fromisoformat(x["fecha"]), f"de {año}", True)
            avisos.append(f"La renta de {año} ({_eur(n)}, con lo escrito en «Renta») se cuenta " + (
                f"en dos veces: el 60 % el {dia} y lo demás el 5 de noviembre." if x["partes"] == 2 else f"entera el {dia}: si la pagas en dos veces, dilo allí."))
    return sorted(sale, key=lambda x: x["fecha"]), avisos


def _vencido(b, desde, hoy):
    """(de qué trimestres, cuánto) se debe de los que vencieron antes del día del saldo, no constan como presentados y no se ven pagados en el banco."""
    from .partidas import pagadas_en_el_banco
    from .revision import vencidos

    suyos = [v for v in vencidos(b, hoy) if v.get("entero")]
    if not suyos:
        return [], 0
    pagado, de, debe = pagadas_en_el_banco(b), [], 0
    for v in suyos:
        clave = lambda x: f"{x['modelo']} {v['t']}T" if x["meses"] > 1 else f"{x['modelo']} {x['desde'] % 12 + 1:02d}"  # como en `partidas._declarado`
        if (n := sum(max(0, x["sale"] - x["resta"]) for x in _liquidaciones(b, v["año"], v["t"]) if x["vence"] < desde and (v["año"], clave(x)) not in pagado)) > 0:
            de.append(f"{v['t']}T de {v['año']}")
            debe += n
    return de, round(debe, 2)


@quieta
def prevision(b, hoy=None, meses=3, a_mano=None):
    """`a_mano`: {"saldo", "fecha", "colchon"} escritos por la persona; el saldo vale si es más reciente que el del extracto."""
    hoy, a_mano = hoy or date.today(), a_mano or {}
    banco = Banco(b)
    movimientos, sale = (banco.emparejado()[k] for k in ("movimientos", "sale"))
    avisos = []
    # lo que deben los clientes, si se ha dicho a cuántos días pagan (si no, no se sabe si se cobró en el momento): se dice, pero no se suma,
    # porque lo que entra cada mes ya sale de la media
    quedan = [f for f in banco.ver()["emitidas"].values() if f["falta"] > 0 and f["vence"]]
    por_cobrar = {"n": len(quedan), "importe": round(sum(f["falta"] for f in quedan), 2),
                  "vencido": round(sum(f["falta"] for f in quedan if f["vence"] < hoy.isoformat()), 2)}
    saldo, fecha, de = None, None, ""
    if s := banco.saldo():
        saldo, fecha, de = s[0], s[1], "extracto"
    dicho, suya = str(a_mano.get("saldo") or "").strip(), a_mano.get("fecha") or ""
    escrito = cantidad(dicho)
    if escrito is None or dicho and not suya:  # guardados antes de que se comprobaran
        avisos.append("El saldo escrito a mano no se usa: " + ("no se entiende. Escríbelo como 9.500,00." if escrito is None else "le falta la fecha, y sin ella no se sabe de cuándo es."))
    elif suya and not fecha_de_saldo(suya, hoy):  # «2026-02-30»
        avisos.append("La fecha del saldo escrito a mano no vale (no existe o es posterior a hoy): ese saldo no se usa.")
    elif suya and dicho and (not fecha or suya >= fecha):
        saldo, fecha, de = escrito, suya, "a mano"
    if de == "extracto" and len(cuentas := banco.saldos()) > 1:  # se suma lo de todas: que se vea de dónde sale
        avisos.append(f"El saldo suma el de las {len(cuentas)} cuentas de los extractos, cada una en su último día con saldo ("
                      + "; ".join(f"{_eur(x['saldo'])} el {fecha_escrita(x['fecha'])}" for x in cuentas)
                      + "). Si alguna ya no es del negocio o le falta un extracto reciente, escribe el saldo a mano.")
    colchon = cantidad(a_mano.get("colchon") or "") or 0
    if saldo is None:
        return {
            "saldo": None,
            "por_cobrar": por_cobrar,
            "avisos": [
                *avisos,
                "Para la previsión hace falta el saldo: añade un extracto del banco que lo traiga, o escríbelo aquí."
            ],
            "meses": [],
        }
    if (hoy - date.fromisoformat(fecha)).days > 10:
        avisos.append(
            f"El saldo es del {fecha_escrita(fecha)}: lo que ha pasado desde entonces no se ve. Añade un extracto más reciente."
        )
    base = historia(movimientos, sale, date.fromisoformat(fecha))
    if not base:
        avisos.append(
            "El extracto no cubre ningún mes entero: no se sabe lo que suele entrar y salir. Solo se cuentan los impuestos."
        )
        base = {"meses": [], "entradas": 0, "salidas": 0, "personal": 0}
    desde = date.fromisoformat(fecha)
    ultimo = _de(_mes(desde) + meses)
    hasta = date(ultimo.year, ultimo.month, monthrange(ultimo.year, ultimo.month)[1])
    pagos, mas = impuestos(b, desde, hasta, hoy)
    avisos += mas
    trimestres, debe = _vencido(b, desde, hoy)
    if debe:
        avisos.append(f"Aquí no se cuentan {_eur(debe)} de impuestos {seguidos([f'del {x}' for x in trimestres])}: vencieron, no constan como presentados y no se ven pagados en el "
                      "banco. Si los debes, réstalos.")
    if rectificar.de_estos_años(b, hoy):  # no se sabe cuándo se corregirá, ni si se corregirá el dato
        avisos.append("Hay declaraciones presentadas que ahora salen distintas: lo que haya que pagar (o devuelvan) al corregirlas no se cuenta. Se ven en «Trimestre», en "
                      "«Corregir lo presentado».")
    if (b.hoja(desde.year).get("datos") or {}).get("forma") == "atribucion":
        avisos.append("El pago a cuenta de la renta (130) no se cuenta: lo paga cada uno de los que forman la comunidad, de lo suyo. Si sale de esta cuenta, réstalo.")
    filas, actual = [], saldo
    for k in range(meses + 1):
        inicio = _de(_mes(desde) + k)
        dias = monthrange(inicio.year, inicio.month)[1]
        parte = (
            (dias - desde.day) / dias if k == 0 else 1
        )  # del primer mes, lo que queda
        suyos = [x for x in pagos if x["fecha"][:7] == inicio.isoformat()[:7]]
        entra, sale_, propio = (round(base[k] * parte, 2) for k in ("entradas", "salidas", "personal"))
        actual = round(actual + entra - sale_ - propio - sum(x["importe"] for x in suyos), 2)
        filas.append(
            {
                "mes": f"{MESES[inicio.month - 1]} de {inicio.year}",
                "entradas": entra,
                "salidas": sale_,
                "personal": propio,
                "impuestos": suyos,
                "saldo": actual,
                "parte": round(parte, 2),
            }
        )
        if actual < 0:
            avisos.append(
                f"En {filas[-1]['mes']} el saldo puede quedar en negativo ({_eur(actual)})."
            )
        elif actual < colchon:
            avisos.append(
                f"En {filas[-1]['mes']} el saldo baja de lo que quieres tener de reserva."
            )
    return {
        "saldo": saldo,
        "por_cobrar": por_cobrar,
        "fecha": fecha,
        "de": de,
        "colchon": colchon,
        "base": base,
        "meses": filas,
        "avisos": avisos,
    }
