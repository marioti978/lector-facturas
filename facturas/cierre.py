"""El cierre del año de un cliente, como lista de comprobaciones: qué está bien, qué falta y dónde se arregla. La enseñan la pantalla
«Contabilidad» y la orden `cierre`, y la usa el agente de IA (`cierre_anual` en el MCP, para preparar el cierre con el contable). No cambia nada.

Cada punto: {"que", "estado": "bien" | "falta" | "no_aplica" | "saber", "detalle", "donde"}; «saber» es lo que hay que hacer y aquí no se puede
comprobar si está hecho. Lo de las sociedades (200, cuentas anuales, memoria, depósito y sus plazos mercantiles), solo en sociedades; la
contabilidad, solo si el cliente se lleva por partida doble."""

from datetime import date, timedelta

from .bandeja import quieta
from .comprobar import fecha_escrita
from .importes import eur as _eur
from .importes import seguidos
from .resumen import habil
from .trimestre import AÑOS


def _punto(que, bien, detalle="", donde="", aplica=True):
    return {
        "que": que,
        "estado": "no_aplica" if not aplica else "bien" if bien else "falta",
        "detalle": detalle,
        "donde": donde,
    }


def _saber(que, detalle, donde):
    return {"que": que, "estado": "saber", "detalle": detalle, "donde": donde}


@quieta
def lista(b, año):
    from . import conviene, limites, rectificar, sociedades, sustitutivas
    from .atribucion import errores_184, llamarlo
    from .banco import Banco
    from .cuentas import anual
    from .anual import errores_declarante
    from .cuentas import _declarante, _errores_347, con_fichero_390, por_el_sii
    from .informativas import faltan
    from .inicio import por_marcar
    from .ficheros_aeat import arrendador_urbano, hacer_anual
    from .partidas import NoSeLleva, llevar

    a = anual(b, año)
    p = a["preparado"]
    d = p["datos"]
    sale, trimestre, del_anual, aqui = [], f"/trimestre#{año}/4", f"/anual#{año}", f"/contabilidad#{año}"
    try:
        r, sin_llevar = llevar(b, año), ""
    except NoSeLleva as e:
        r, sin_llevar = None, str(e)
    cotejo = {x["que"]: x["texto"] for x in (r or {}).get("cotejo", ())}  # lo de la apertura escrita que no ha llegado a «Datos del año» o a los bienes
    presentados = sorted(p["hecho"])
    sale.append(
        _punto(
            "Los cuatro trimestres, presentados",
            not por_marcar(año, p),
            f"consta{'n' * (len(presentados) > 1)} {seguidos([f'el {t}T' for t in presentados])}" if presentados else "no consta ninguno",
            trimestre,
        )
    )
    por_corregir, del_todo = rectificar.pendientes(b, año), [x for x in a["sustituir"] if x["filas"]]
    mal = [f"{rectificar.dicho(x)}: {rectificar.cuanto(x)}" for x in por_corregir] + [f"{sustitutivas.nombre(x['modelo'])}: {sustitutivas.cambian(x)}" for x in del_todo]
    por_corregir += (del_349 := [x for t in presentados for x in rectificar.del_349(b, año, t, p)])
    mal += [f"{rectificar.dicho(x)}: {'no se presentó, y hay algo que va en él' if x['clase'] == 'nueva' else 'se presentó sin algo que iba en él'}" for x in del_349]
    sale.append(
        _punto(
            "Lo presentado dice lo mismo que las cuentas de ahora",
            not mal,
            "; ".join(mal[:4]) + ("; y más" if len(mal) > 4 else ""),
            rectificar.enlace(año, por_corregir[0]["t"]) if por_corregir else sustitutivas.enlace(año) if del_todo else trimestre,
            aplica=any(not c.get("externo") for c in p["hecho"].values()) or any(not x["sin_foto"] for x in a["sustituir"]),
        )
    )
    pasan = limites.pasan(año, 4, d, p["actividad_modulos"], p["ingresos"], p["gastos"] + p["tardios"], d["agricola"]) if d["modulos"] or d["agricola"] else ([], [], [])
    sale.append(
        _punto(
            "Se puede seguir en el régimen de la agricultura el año que viene" if d["agricola"] else "Se puede seguir en módulos el año que viene",
            not (pasan[0] or pasan[2]),
            "; ".join(pasan[0] + pasan[2]) or conviene.en_una_linea(conviene.comparar(b, año, p)),
            trimestre if pasan[0] or pasan[2] else f"/anual#{año}/conviene",
            aplica=bool(d["modulos"] or d["agricola"]),
        )
    )
    revisar = [  # la que no se pudo leer no tiene fecha: puede ser de este año
        f
        for f in p["facturas"]
        if f["estado"] == "revisar" and (f["datos"].get("fecha") or "")[:4] in (str(año), "")
    ]
    sin_leer = sum(1 for _ in b.nuevas())
    sale.append(
        _punto(
            "Facturas del año revisadas",
            not revisar and not sin_leer,
            "; ".join(f"{n} {que}" for n, que in ((len(revisar), "por revisar"), (sin_leer, "sin leer en la carpeta")) if n),
            "/",
        )
    )
    banco = Banco(b)
    del_año = [m for m in banco.ver()["movimientos"] if m["fecha"][:4] == str(año)]
    mirar = [m for m in del_año if m["estado"] in ("mirar", "cobro")]
    sale.append(
        _punto(
            "Movimientos del banco del año explicados",
            bool(del_año) and not mirar,
            f"no hay ningún extracto con movimientos de {año}" if not del_año else f"{len(mirar)} sin explicar" if mirar else "",
            "/banco",
            aplica=bool(del_año) or bool(d.get("sociedad")),  # una sociedad presenta su balance: sin el banco, todo sale por cobrar y por pagar
        )
    )
    # un extracto que acaba en noviembre, o al que le falta un mes, no deja nada sin explicar: hay que decirlo aparte
    huecos = [banco.dicho(h) for h in banco.huecos() if h["desde"][:4] <= str(año) <= h["hasta"][:4]]
    ultimo = max((m["fecha"] for m in del_año), default="")
    sale.append(
        _punto(
            "Extracto del banco de todo el año, sin huecos",
            not huecos and ultimo[5:] >= "12-20",
            "; ".join([*huecos[:3], *(["y más"] if len(huecos) > 3 else []), *([f"el último movimiento es del {fecha_escrita(ultimo)}"] if "" < ultimo[5:] < "12-20" else [])]),
            "/banco",
            aplica=bool(del_año),
        )
    )
    sin_tipo = sorted(
        {
            f["datos"].get("emisor", "")
            for f in p["facturas"]
            if f["estado"] in ("sola", "aprobada")
            and (f["datos"].get("fecha") or "")[:4] == str(año)
            and not any(
                x.get("concepto") or x.get("inversion") for x in (*p["gastos"], *p["tardios"]) if x.get("id") == f["id"]
            )
        }
    )
    sale.append(
        _punto(
            "Cada proveedor con su tipo de gasto",
            not sin_tipo,
            ", ".join(sin_tipo[:5]) + (" y más" if len(sin_tipo) > 5 else ""),
            f"{trimestre}/tratos",
        )
    )
    n = len(p["propuestas"])
    sin_alta = f"{n} facturas de bienes sin dar de alta (sin alta no se amortizan)" if n > 1 else "1 factura de un bien sin dar de alta (sin alta no se amortiza)" if n else ""
    sale.append(
        _punto(
            "Bienes de inversión dados de alta",
            not n and "bienes" not in cotejo,
            ". ".join(x for x in (sin_alta, cotejo.get("bienes", "")) if x),
            f"{del_anual}/bienes",
        )
    )
    graves = [x for g, x in a["graves"] if g == "antes"]
    sale.append(
        _punto(
            "Sin avisos de «Antes de presentar» en el año",
            not graves,
            " ".join(f"{x.rstrip('.')}." for x in graves[:3]) + (f" Y {len(graves) - 3} más." if len(graves) > 3 else ""),
            del_anual,
        )
    )
    sii = "con el SII no se presenta" if por_el_sii(d) else ""
    if not d["sin_303"] and not d.get("simplificado"):
        sin_390 = ("" if d["sin_ultimo_303"] else  # cerró antes: el resumen del año no va en ningún 303 (`cuentas.toca_390`)
                   f"{sii}: el resumen del año va en el 303 {'de diciembre' if p['meses_303'] else 'del 4.º trimestre'}" if sii else
                   "quien solo alquila inmuebles urbanos no lo presenta: el resumen del año va en el 303 del 4.º trimestre" if arrendador_urbano(d) else "")
        texto, problemas = ("", []) if sin_390 else hacer_anual(b, año)  # sin su fichero (falta el nombre ante Hacienda, el CNAE…) no está preparado
        sale.append(
            _punto(
                "390 preparado",
                texto is not None,
                sin_390 or f"resultado del año: {_eur(a['390'].get('86', 0))}"
                + ("; no se puede hacer su fichero: " + "; ".join(x.removeprefix("390: ") for x in problemas) if texto is None else ""),
                f"{del_anual}/86" if texto is not None else f"{del_anual}/quien",
                aplica=not sin_390,
            )
        )
    errores_347 = _errores_347(b, a["347"])
    sale.append(
        _punto(
            "347 listo para el fichero",
            not errores_347,
            sii or (" ".join(errores_347) if a["347"] else "nadie pasa de 3.005,06 €"),
            f"{del_anual}/m347",
            aplica=bool(a["347"]) and not sii,
        )
    )
    # solo de quién y cuántos: qué falta de un empleado (su cónyuge, sus hijos) es asunto suyo, y esto lo lee también el agente de IA
    sin = [f"{f['nombre'] or f['nif']} ({n})" for f in a["190"] if (n := len(faltan(f, f["escrito"], año)))]
    mal = (errores_declarante(_declarante(b)) if a["190"] else []) + ([f"Faltan datos de {', '.join(sin[:5])}{' y más' if len(sin) > 5 else ''}."] if sin else [])
    sale.append(
        _punto(
            "190 y 180 listos para el fichero",
            not mal,
            " ".join(mal) if a["190"] else "no hay sueldos, profesionales ni alquileres con retención",
            f"{del_anual}/m190",
            aplica=bool(a["190"]),
        )
    )
    if d.get("atribucion"):  # comunidad de bienes: el 184, con lo de cada uno
        mal = [a["sin_184"]] if a["sin_184"] else errores_184(_declarante(b), a["184"])
        sale.append(
            _punto(
                "184 listo para el fichero",
                not mal,
                " ".join(mal) or "; ".join(f"{llamarlo(x)}, {_eur(x['importe'])}" for x in a["184"]["socios"]),
                f"{del_anual}/m184",
            )
        )
    con_390 = con_fichero_390(d)
    del_año = [*(["390"] if con_390 else []), *sorted({f["modelo"] for f in a["190"]}, reverse=True), *(["184"] if d.get("atribucion") else []),
               *(["347"] if a["347"] and not sii else [])]
    marcados = {*b.otros_presentados.get(año, {}), *(["390"] if sustitutivas.con_el_trimestre(b, año) else [])}
    sin_marcar = [m for m in del_año if m not in marcados]
    sale.append(
        _punto(
            f"{'390, ' if con_390 else ''}190, 180{', 184' if d.get('atribucion') else ''} y 347, presentados",
            not sin_marcar,
            f"sin marcar en «Inicio» como presentado: {', '.join(sin_marcar)}" if sin_marcar else "" if del_año else "no hay ninguno que presentar",
            "/resumen",
            aplica=bool(del_año),
        )
    )
    if r is None:
        sale.append(
            _punto(
                "Contabilidad por partida doble",
                True,
                sin_llevar,
                aqui,
                aplica=False,
            )
        )
        return sale
    malas = [c["que"] for c in r["comprobaciones"] if not c["cuadra"]]
    sale.append(
        _punto(
            "La contabilidad cuadra con los modelos",
            not malas,
            "; ".join(malas),
            f"{aqui}/cuadres",
        )
    )
    de_antes = [cotejo[k] for k in ("iva", "bases", "capital") if k in cotejo]
    sale.append(
        _punto(
            "Apertura del año",
            not r["apertura"].startswith("Bienes") and not de_antes,
            f"sale de: {r['apertura']}"
            + (
                "; sin el balance del año anterior, escríbela o trae los saldos del otro programa"
                if r["apertura"].startswith("Bienes")
                else ""
            )
            + "".join(f". {x}" for x in de_antes),
            f"{aqui}/apertura",
            # solo a quien tiene que llevar contabilidad (una sociedad, o un empresario en estimación directa normal: art. 68.2 del Reglamento del IRPF) o la ha
            # escrito: a los demás autónomos les bastan los libros registro
            aplica=bool(d.get("sociedad") or (d["normal"] and d["actividad"] in ("", "A03")) or b.hoja(año).get("apertura")),
        )
    )
    if not d.get("sociedad"):
        return sale
    from .cuentas_anuales import preparar
    from .deposito import NO_NEGATIVOS, falta_memoria, leer_datos

    m200, marca = r["impuesto"]["200"], (b.otros_presentados.get(año) or {}).get("200")
    cambiado = [sociedades.aviso_cambiado(x, año) for x in r["impuesto"]["cambiados"] if x["clave"] == "200"]
    sale.append(
        _punto(
            "Borrador del 200",
            not cambiado,
            " ".join(cambiado) or f"base {_eur(m200['base'])}, cuota líquida {_eur(m200.get('liquida', m200['integra']))}, resultado {_eur(m200['diferencial'])}"
            + ("; presentado" if marca else f"; se presenta hasta el {fecha_escrita(habil(date(año + 1, 7, 25)))}"),
            f"{aqui}/impuesto",
        )
    )
    sale.append(
        _saber(
            "Con los socios y los administradores: lo que aquí no se hace",
            f"si se han repartido beneficios o pagado intereses, la retención va en el 123 y, en enero, en el 193; y en noviembre de {año + 1}, el 232, si las operaciones con "
            "ellos o con sus empresas pasan de los límites (en la ayuda, «Contabilidad y sociedades»)",
            "/ayuda#con-los-socios",
        )
    )
    for falta, que in (
        ("incn_anterior", "la cifra de negocios del año anterior (decide el tipo)"),
        ("capital", "el capital social"),
    ):
        if falta == "incn_anterior" and (d.get("patrimonial") or d.get("nueva_creacion")):  # tienen su tipo sin ella (`sociedades`)
            continue
        if d.get(falta) is None:
            sale.append(_punto(f"Dato del año: {que}", False, "", f"{trimestre}/datos-{falta}"))
    ca = preparar(b, año)
    mal = list(ca["errores"])
    if negativas := sorted({c for x in (ca["actual"], ca["anterior"] or {}) for c in NO_NEGATIVOS if x.get(c, 0) < 0}):  # el depósito no las admite
        mal.append(f"casillas que no pueden ser negativas ({', '.join(negativas)}): el efectivo negativo suele ser falta del extracto del banco o de "
                   "su saldo de apertura")
    sale.append(
        _punto(
            "Cuentas anuales que cuadran (anexo III)",
            not mal,
            "; ".join(mal),
            f"{aqui}/cuentas-anuales",
        )
    )
    sale.append(
        _punto(
            f"Las cifras de {año - 1} al lado de las de {año}",
            not ca["sin_anterior"],
            ca["sin_anterior"],
            f"{aqui}/apertura",
            aplica=bool(ca["anterior"] or ca["sin_anterior"]),
        )
    )
    reparto = ca["reparto"]
    sale.append(
        _punto(
            "Reparto del resultado",
            not reparto["avisos"],
            " ".join(reparto["avisos"]) or "; ".join(f"{t.lower()}, {_eur(i)}" for t, _, i in ca["aplicacion"]) + ("" if reparto["escrito"] else " (el que se propone: si la junta acuerda otro, escríbelo)"),
            f"{aqui}/reparto",
            aplica=reparto["resultado"] > 0,
        )
    )
    hoja = b.hoja(año)
    falta = falta_memoria(hoja, [list(x) for x in ca["memoria"]])  # con huecos, o con cifras de unas cuentas que han cambiado después, el depósito no se deja hacer
    sale.append(
        _punto(
            "Memoria sin huecos",
            not falta,
            "; ".join(x.removeprefix("Memoria: ") for x in falta),
            f"{aqui}/deposito",
        )
    )
    datos, falta = leer_datos(hoja.get("deposito"), año)
    sale.append(
        _punto(
            "Datos del depósito en el Registro Mercantil",
            not falta,
            "; ".join(falta[:4]) + (" y más" if len(falta) > 4 else ""),
            f"{aqui}/deposito",
        )
    )
    return sale + [_saber(que, como, donde) for _, que, como, donde in mercantiles(año, datos)]


def proximos(b, hoy, hasta):
    """[{«fecha», «año», «que», «enlace»}]: los de `mercantiles` que vencen entre esos dos días, si el negocio es una sociedad con algo de ese año. Los enseñan «Inicio» y el
    calendario. Aprobarlas ya no sale si en los datos del depósito consta el día en que se aprobaron."""
    from .deposito import leer_datos

    sale = []
    for año in range(hoy.year - 1, hasta.year):
        hoja = b.hoja(año)
        if año not in AÑOS or (hoja.get("datos") or {}).get("forma") != "sociedad" or not (hoja.get("version") or b.cierres.get(año)) or str(hoja["datos"].get("constitucion") or "")[:4] > str(año):
            continue
        datos = leer_datos(hoja.get("deposito"), año)[0]
        sale += [{"fecha": f.isoformat(), "año": año, "que": que, "enlace": donde} for f, que, _, donde in mercantiles(año, datos)
                 if hoy <= f <= hasta and not (que == "Aprobar las cuentas" and "" < datos["junta_fecha"] <= hoy.isoformat())]
    return sale


def mercantiles(año, datos=None):
    """[(día, qué, cómo, dónde)] de lo que una sociedad tiene que hacer con las cuentas de ese año fuera de Hacienda, con su plazo, que se cuenta desde el 31 de diciembre. `datos`: los del
    depósito, por si ya se sabe qué día se aprobaron. No se marcan como hechos: aquí no hay de dónde saberlo."""
    aprobadas = (datos or {}).get("junta_fecha") or ""
    un_mes = _mes_despues(date.fromisoformat(aprobadas or f"{año + 1}-06-30"))
    dep, dicho = f"/contabilidad#{año}/deposito", lambda f: f"hasta el {fecha_escrita(f)}"
    return [(f, que, f"{dicho(f)}{como}", donde) for f, que, como, donde in (
        (date(año + 1, 3, 31), "Formular las cuentas", ", y firmarlas todos los administradores (art. 253 de la Ley de Sociedades de Capital)", f"/contabilidad#{año}/cuentas-anuales"),
        (date(año + 1, 4, 30), "Legalizar los libros", " en el Registro Mercantil: diario, inventarios y cuentas anuales, y actas y socios (art. 18 de la Ley 14/2013). El diario y las cuentas "
         "salen de aquí en Excel; la legalización, no", "/ayuda#los-libros-de-la-sociedad"),
        (date(año + 1, 6, 30), "Aprobar las cuentas", " en junta general (art. 164 de la Ley de Sociedades de Capital)" + (f": consta que se aprobaron el {fecha_escrita(aprobadas)}" if aprobadas else ""), dep),
        (un_mes, "Depositar las cuentas", " en el Registro Mercantil: un mes desde que se aprueban (art. 279 de la Ley de Sociedades de Capital)", dep))]


def _mes_despues(dia):
    """El mismo día del mes siguiente o, si no lo tiene, el último."""
    siguiente = (dia.replace(day=1) + timedelta(days=32)).replace(day=1)
    return min(siguiente + timedelta(days=dia.day - 1), (siguiente + timedelta(days=32)).replace(day=1) - timedelta(days=1))
