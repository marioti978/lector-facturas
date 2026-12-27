"""Régimen especial del criterio de caja (arts. 163 decies a 163 sexiesdecies de la Ley del IVA; arts. 61 septies a 61 undecies del
Reglamento).

- Quien está acogido (opción en el 036; hasta 2 millones de volumen de operaciones) declara el IVA de sus ventas cuando las cobra y deduce
  el de sus compras cuando las paga, en proporción a lo cobrado o pagado; lo que no se cobra o paga se devenga el 31 de diciembre del año
  siguiente al de la operación. Solo lo hecho en España con IVA: no las ventas exentas, a otros países de la UE ni con inversión del
  sujeto pasivo, ni las compras en la UE.
- Quien compra a un proveedor acogido (la factura dice «régimen especial del criterio de caja») deduce el IVA cuando paga, aunque él no
  esté acogido (art. 163 terdecies).
- Cobros: en las ventas escritas a mano, su columna «Cobro»; en las emitidas y las recibidas, lo escrito en «Cobros y pagos». Se escribe
  «10/05/2026» (todo ese día) o «10/05/2026: 500; 01/07/2026» (500 y luego el resto), y si se quiere, el medio detrás
  («10/05/2026: 500 transferencia»; si no, «otros medios» en los libros). Los pagos de las recibidas, si no se escribe nada,
  salen del banco (los cargos emparejados con la factura). Una venta sin cobro escrito se da por cobrada el día de la factura, y una
  compra sin pago, por no pagada: ante la duda, el IVA se declara antes y se deduce después. «sin cobrar» (o «sin pagar») dice que no se ha
  cobrado nada: espera a la fecha límite. «15/03/2026 concurso» es el día del auto de concurso del cliente (o del negocio, si es quien no ha
  pagado): lo que faltaba se devenga ese día sin haberse cobrado (art. 163 sexiesdecies), y en los libros va con el medio 03, como la fecha límite.
  «05/11/2026 rectificada», en una compra, el día en que el proveedor recupera el IVA de lo que no se le ha pagado: lo pendiente se deduce ahí, que
  es donde resta su rectificativa (art. 163 quinquiesdecies.Dos). Lo que un cliente no paga nunca, en `impagos`. Lo escrito de cada factura se guarda en
  la hoja del año de esa factura (`repartir`), y es lo que leen ese año y el siguiente.
- Una compra pagada antes de tener la factura se deduce cuando llega (sin factura no se deduce, art. 97 de la Ley del IVA). Un cobro
  de antes del año de la factura cuenta el día de la factura, con aviso: en las cuentas de aquel año la factura no estaba.
- En el 303, el IVA cobrado y el pagado van en sus casillas de siempre en el trimestre del cobro o del pago, y las facturas del trimestre
  (como si no hubiera criterio de caja) en las informativas 62-63 (ventas) y 74-75 (compras). En el 390, lo devengado por los cobros en
  643 a 648, el volumen en 653 (no en 99) y las informativas en 654 a 657.
- Una factura emitida se cobra entera: lo que se escribe es de lo que paga el cliente (`Emision.ingresos`, «cobrar»), también si parte de ella
  va sin IVA, lleva suplidos o descuenta una provisión (`fondos`), y aquí se saca lo que es precio (`_del_precio`).
- El 130 no cambia: el IRPF sigue la fecha de las facturas. En la contabilidad, el IVA de las facturas en criterio de caja espera en la
  4779 y la 4729 hasta el cobro o el pago.

En los libros registro (`libros`), las facturas en criterio de caja llevan la clave 07 y una línea por cada cobro o pago, en el periodo
de su fecha (validaciones 7, 11 y 31 del diseño LSI). No se hace el límite de los 2 millones (se avisa si se pasa)."""

import json
import re

from .importes import eur as _eur

LIMITE = 2_000_000
MARCA = "%criterio de caja%"


# Medio de cobro o pago de los libros registro (validación 31 del diseño LSI): se puede escribir detrás del importe
MEDIOS = {"transferencia": "01", "cheque": "02", "domiciliacion": "05", "domiciliación": "05", "recibo": "05", "efectivo": "04",
          "tarjeta": "04", "otros": "04"}
NO_SE_COBRA = "03"  # se devenga sin cobrarse: la fecha límite (31-12 del año siguiente) o el concurso (preguntas frecuentes del SII sobre la caja)
SIN_COBRARSE = ("concurso", "rectificada")  # detrás de una fecha: ese día se devenga (o se deduce) lo que falta
NADA = re.compile(r"(?:sin|no) (?:cobrar|cobrad[ao]|pagar|pagad[ao])", re.I)


def leer_cobros(texto, total):
    """[(fecha ISO, importe, medio)] de «10/05/2026: 500 transferencia; 01/07/2026» (el último sin importe es lo que queda; el medio, si
    no se dice, «04», otros; la fecha, como en todas las pantallas: `comprobar.fecha_iso`). «sin cobrar», solo o al final, no añade nada: [] si
    no se ha cobrado nada. Con «concurso» o «rectificada» va lo que faltaba ese día, con el medio `NO_SE_COBRA`. ValueError si no se entiende."""
    from .comprobar import fecha_iso
    from .importes import cantidad

    sale, hasta = [], 0.0
    trozos = [t.strip() for t in re.split(r"[;\n]", texto or "") if t.strip()]
    if trozos and NADA.fullmatch(" ".join(trozos[-1].split())):
        trozos.pop()
        falta = True
    else:
        falta = False
    forzado = ""
    for i, trozo in enumerate(trozos):
        m = re.fullmatch(r"(\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4})\s*(?:[:=]\s*([^A-Za-zÁÉÍÓÚáéíóúñ]*?))?\s*([A-Za-zÁÉÍÓÚáéíóúñ]+)?", trozo)
        if not m:
            raise ValueError(f"«{trozo}» no se entiende: escribe la fecha y, si no es todo, el importe, como «10/05/2026: 500»")
        f = fecha_iso(m[1])
        if not f:
            raise ValueError(f"«{m[1]}» no es una fecha")
        medio = "04"
        if m[3] and m[3].lower() in SIN_COBRARSE:
            if forzado or (m[2] or "").strip():
                raise ValueError(f"«{m[3].lower()}» va una sola vez y sin importe: es todo lo que faltaba ese día")
            forzado = f
            continue
        if m[3]:
            medio = MEDIOS.get(m[3].lower())
            if not medio:
                raise ValueError(f"«{m[3]}» no es un medio de cobro o pago: transferencia, cheque, domiciliación o efectivo")
        if m[2] and m[2].strip():
            n = cantidad(m[2].strip())
            if n is None:
                raise ValueError(f"«{m[2].strip()}» no es un importe")
            n = abs(n) * (-1 if total < 0 else 1)
        elif i == len(trozos) - 1 and not falta:
            n = round(total - hasta, 2)
        else:
            raise ValueError("solo el último cobro puede ir sin importe (es lo que queda)")
        sale.append((f, n, medio))
        hasta = round(hasta + n, 2)
    if forzado and (n := round(total - sum(x[1] for x in sale if x[0] <= forzado), 2)):
        sale.append((forzado, n, NO_SE_COBRA))
    return sale


def fracciones(cobros, total, limite):
    """[(fecha, parte acumulada de 0 a 1)]: cada cobro hasta `limite` y, si no llega al total, el resto ese día."""
    sale, hecho = [], 0.0
    if not total:
        return [(limite, 1.0)]
    for f, n, *_ in sorted(cobros):
        if f > limite:
            break
        hecho = min(1.0, hecho + n / total)
        sale.append((f, hecho))
        if hecho >= 1 - 1e-9:
            return sale
    return sale + [(limite, 1.0)]


def _trozos(x, partes, campos):
    """La línea `x` partida según `partes`: [(fecha, {campo: importe})], con el redondeo acumulado para que sumen lo mismo."""
    sale, antes = [], 0.0
    for f, hasta in partes:
        sale.append(
            (
                f,
                {
                    c: round(
                        round((x.get(c) or 0) * hasta, 2)
                        - round((x.get(c) or 0) * antes, 2),
                        2,
                    )
                    for c in campos
                },
            )
        )
        antes = hasta
    return sale


def _del_precio(cobros, g):
    """Lo cobrado de una factura, en lo que toca a su precio. Si lleva suplidos o descuenta una provisión (`fondos`), lo que se cobra no es el precio: lo
    que la provisión ya paga de él cuenta el día de la factura, y cada cobro, por la parte que es precio."""
    debe, precio, ya = g.get("debe", g["total"]), g["total"], g.get("ya", 0)
    if not debe or not ya and abs(debe - precio) < 0.005:
        return cobros
    sale, llevo, hasta = ([(g["fecha"], ya, "04")] if ya else []), 0.0, 0.0
    for f, n, medio in cobros:
        hasta += n
        parte = round((precio - ya) * hasta / debe, 2)
        sale.append((f, round(parte - llevo, 2), medio))
        llevo = parte
    return sale


def _de_la_factura(hechos, g):
    """Esos cobros o pagos, dichos sobre el total que lleva la factura en los libros y en el SII, que no resta la retención del IRPF: lo que se
    retiene también es precio cobrado. Hacienda calcula con ellos el 303 («base imponible × importe del cobro ÷ total de la factura»): con los
    890 € que llegan de una de 1.040 € con 150 € de retención, le salía cobrada a medias. Igual si solo una parte de la factura es del negocio."""
    total = round(sum(x["base"] + x["cuota"] + (x.get("recargo") or 0) for x in g["lineas"]), 2)
    if not g["total"] or abs(total - g["total"]) < 0.005:
        return hechos
    sale, antes, llevo = [], 0.0, 0.0
    for f, n, medio in hechos:
        antes += n
        hasta = round(total * antes / g["total"], 2)
        sale.append((f, round(hasta - llevo, 2), medio))
        llevo = hasta
    return sale


def _trimestre(f):
    return (int(f[5:7]) - 1) // 3 + 1


def proveedores_en_caja(b):
    """Ids de las facturas recibidas que dicen «criterio de caja» (en su texto o, las electrónicas, en lo leído de ellas)."""
    with b._db() as db:
        return {r["id"] for r in db.execute("SELECT id FROM facturas WHERE texto LIKE ? OR lectura LIKE ?", (MARCA, MARCA))}


def _cobros_escritos(b, año):
    """Lo escrito en «Cobros y pagos», por hoja: {año: {clave: texto}} de ese año, el anterior y el siguiente. Lo de cada factura está
    en la hoja de su año; lo escrito con versiones anteriores, que lo guardaban en el año de la pantalla, puede estar en la de otro."""
    return {a: b.hoja(a).get("caja") or {} for a in (año - 1, año, año + 1)}


def _años(b, claves):
    """{clave: año de su factura} de las claves de «Cobros y pagos» («emitida:<número>» o «recibida:<id>»). El año es el de la fecha
    con que la factura entra en las cuentas (como en `preparar`); la que no se encuentra no sale."""
    sale = {}
    with b._db() as db:
        for c in claves:
            r = db.execute("SELECT datos FROM facturas WHERE id = ?", (c[9:],)).fetchone() if c.startswith("recibida:") else None
            if r and (fecha := json.loads(r["datos"]).get("fecha")):
                sale[c] = int(fecha[:4])
    if any(c.startswith("emitida:") for c in claves):
        from .emitir import Emision

        for f in Emision(b).todas():
            if f"emitida:{f['numserie']}" in claves:
                sale[f"emitida:{f['numserie']}"] = int((f.get("fecha_operacion") or f["fecha"])[:4])
    return sale


def escritos(b, año, claves):
    """{clave: texto} de lo que hay ahora en «Cobros y pagos» de esas facturas, como lo enseña la pantalla de `año`: lo de la hoja del año de cada una y, si ahí no hay
    nada, lo que haya en otra (`preparar`)."""
    if not claves:
        return {}
    hojas, casas = _cobros_escritos(b, año), _años(b, claves)
    dicho = {c: (hojas.get(casas.get(c, año)) or {}).get(c) or next((h[c] for _, h in sorted(hojas.items(), reverse=True) if h.get(c)), "") for c in claves}
    return {c: x for c, x in dicho.items() if x}


def repartir(b, año, aqui, escrito, vistas):
    """Guarda lo que la pantalla de `año` manda de «Cobros y pagos»: `vistas`, las claves de las facturas que enseña, y `escrito`,
    {clave: texto} de las que tienen algo. Lo de cada factura va a la hoja del año de esa factura y se quita de las otras: la del año
    anterior que se cobra este sale en las dos pantallas, y los dos años tienen que leer lo mismo (antes cada pantalla lo guardaba en
    su año y cada año calculaba con lo suyo). Si el año de la factura no se lleva en el programa (nada guardado en su hoja), se queda
    en la de `año`: no se estrena un año por esto. `aqui`: lo que tiene la hoja de `año`. Devuelve lo que le queda; las hojas de los
    años de al lado que cambian se guardan aquí, con una versión más (quien las tenga abiertas tendrá que recargar)."""
    vistas = {str(k).strip()[:80] for k in vistas}
    aqui, casas = dict(aqui), _años(b, vistas)
    lado = {a: b.hoja(a) for a in (año - 1, año + 1)}
    hojas = {año: aqui} | {a: dict(h.get("caja") or {}) for a, h in lado.items()}
    cambiadas = set()
    for clave in sorted(vistas):
        casa = casas.get(clave, año)
        if casa not in hojas or (casa != año and not lado[casa]["version"]):
            casa = año
        for a, suya in hojas.items():
            texto = escrito.get(clave, "") if a == casa else ""
            if suya.get(clave, "") != texto:
                suya.pop(clave, None)
                if texto:
                    suya[clave] = texto
                cambiadas.add(a)
    for a in sorted(cambiadas - {año}):
        b.guardar_hoja(a, lado[a] | {"caja": hojas[a], "version": lado[a]["version"] + 1})
    return aqui


def preparar(b, año, datos, ingresos, gastos, facturas, llegaron=None):
    """`llegaron`: {id: día} de las facturas del año anterior que entraron con ese año ya presentado (`tardias`): si ya estaban pagadas, su
    IVA se deduce desde ese día. None si nada va por criterio de caja este año ni el anterior. Si no, {ingresos, gastos} para el IVA (las líneas en criterio de caja
    cambiadas por lo cobrado o pagado este año), {info: {t: {62, 63, 74, 75}}}, 653-657, piezas y avisos. Marca con «en_caja» las líneas
    de `ingresos` y `gastos` que van por caja."""
    from .apuntes import de_facturas, leer
    from .emitir import Emision
    from . import prorrata as prorratas

    en_caja_prov = proveedores_en_caja(b)
    hoja_antes = b.hoja(año - 1)
    antes_ing, _, tratos_antes, datos_antes, _ = leer(hoja_antes, año - 1)
    if not (datos["criterio_caja"] or datos_antes["criterio_caja"] or en_caja_prov):
        return None
    antes_ing = antes_ing + Emision(b).ingresos(año - 1)
    antes_gas = de_facturas(
        facturas,
        tratos_antes,
        año - 1,
        {},
        None,
        datos_antes["recargo"],
        prorratas.preparar(b, año - 1, datos_antes),
        datos_antes["sin_303"],
    )
    antes_gas = [x | {"recibida": max(x["recibida"], (llegaron or {}).get(x["id"], ""))} for x in antes_gas]
    propio = {año: datos["criterio_caja"], año - 1: datos_antes["criterio_caja"]}
    escritos = _cobros_escritos(b, año)
    total_factura = {f["id"]: f["datos"]["total"] or 0 for f in facturas}
    banco = None
    avisos, sin_cobro, sin_pago, mal, de_antes, distintos = [], [], [], [], [], {}

    def escrito(k, x):
        """Lo escrito en «Cobros y pagos» de una factura: lo de la hoja de su año; si ahí no hay nada, lo que haya en otra."""
        casa = int(x["fecha"][:4])
        suyo = (escritos.get(casa) or {}).get(k)
        otros = [(a, h[k]) for a, h in sorted(escritos.items(), reverse=True) if a != casa and h.get(k)]
        if suyo and (otro := next(((a, t) for a, t in otros if t != suyo), None)):
            distintos[k] = (casa, suyo, *otro)
        return suyo or (otros[0][1] if otros else "")

    def venta(x):
        # la rectificativa de lo que no se ha cobrado (`impagos`) baja el IVA el día en que se hace
        return propio.get(int(x["fecha"][:4])) and x["cuota"] and not x.get("causa") and not x.get("solo_iva")

    def compra(x):
        return (
            x.get("id")
            and not x.get("solo_iva")  # la del proveedor al que no se le ha pagado resta el día en que se recibe
            and not x.get("sin_factura")
            and x["cuota"]
            and not x.get("tique")  # su IVA no se deduce, se pague cuando se pague
            and not x.get("clave")
            and not x.get("agraria")  # la compensación se paga al recibir los productos (art. 48.2 del Reglamento del IVA)
            and not x.get("dua")  # las importaciones quedan fuera (art. 163 duodecies.Dos.e de la ley)
            and (propio.get(int(x["fecha"][:4])) or x["id"] in en_caja_prov)
        )

    # cada factura (o línea escrita a mano) en criterio de caja: sus líneas, lo cobrado o pagado y el total
    grupos = {}
    for lista, de_este in ((ingresos, True), (antes_ing, False)):
        for x in lista:
            if venta(x):
                x["en_caja"] = True
                k = f"emitida:{x['numero']}" if x.get("emitida") else f"ingreso:{id(x)}"
                g = grupos.setdefault(
                    k,
                    {
                        "lineas": [],
                        "venta": True,
                        "este": de_este,
                        "texto": x.get("cobro", "")
                        if not x.get("emitida")
                        else escrito(k, x),
                        "nombre": f"{x['nombre'] or 'sin nombre'} {x['numero']}".strip(),
                        "total": 0.0,
                        "fecha": x["fecha"],
                    },
                )
                g["lineas"].append(x)
                if c := x.get("cobrar"):  # una emitida: la factura entera, que puede llevar también algo sin IVA, suplidos o una provisión descontada
                    g["total"], g["debe"], g["ya"] = c["precio"], c["debe"], c["ya"]
                    continue
                g["total"] = round(
                    g["total"]
                    + x["base"]
                    + x["cuota"]
                    + (x.get("recargo") or 0)
                    - (x.get("retencion") or 0),
                    2,
                )
    for lista, de_este in ((gastos, True), (antes_gas, False)):
        for x in lista:
            if compra(x):
                x["en_caja"] = True
                k = f"recibida:{x['id']}"
                g = grupos.setdefault(
                    k,
                    {
                        "lineas": [],
                        "venta": False,
                        "este": de_este,
                        "texto": escrito(k, x),
                        "id": x["id"],
                        "nombre": f"{x['nombre']} {x['numero']}".strip(),
                        "total": total_factura.get(x["id"], 0),
                        "fecha": x["fecha"],
                    },
                )
                g["lineas"].append(x)
    iva_ing = [x for x in ingresos if not x.get("en_caja")]
    iva_gas = [x for x in gastos if not x.get("en_caja")]
    piezas = []
    for k, g in grupos.items():
        limite = f"{int(g['fecha'][:4]) + 1}-12-31"
        try:
            cobros = _del_precio(leer_cobros(g["texto"], g.get("debe", g["total"])), g) if g["texto"] else None
        except ValueError as e:
            mal.append(f"{g['nombre']}: {e}")
            cobros = None
        if cobros is None and not g["venta"]:
            if banco is None:
                from .banco import Banco

                banco = Banco(b).pagos()
            cobros = [(f, n, "04") for f, n in banco.get(g["id"], [])] or None
            g["banco"] = bool(cobros)
        if cobros is None:
            if g["venta"]:
                cobros = [(g["fecha"], g["total"], "04")]
                if g["este"] and g.get("debe", 1):  # si la provisión la paga entera, no hay nada que cobrar
                    sin_cobro.append(g["nombre"])
            else:
                cobros = []
                sin_pago.append(g["nombre"])
        if g["venta"] and any(c[0] < g["fecha"][:4] for c in cobros):
            # cobrado antes del año de la factura: en las cuentas de aquel año la factura no estaba; cuenta el día de la factura, con aviso
            cobros = [(g["fecha"] if f < g["fecha"][:4] else f, n, medio) for f, n, medio in cobros]
            if g["este"]:
                de_antes.append(g["nombre"])
        if forzado := next((c[0] for c in cobros if c[2] == NO_SE_COBRA), None):  # lo que se cobra después ya no cambia ningún IVA
            cobros = [c for c in cobros if c[0] <= forzado]
        partes = fracciones(cobros, g["total"], limite)
        g["partes"] = partes
        # para los libros registro: cada cobro o pago hasta la fecha límite y, si no llega, lo que queda ese día («no se cobra»)
        hechos = [c for c in sorted(cobros) if c[0] <= limite]
        if partes[-1][0] == limite and (resto := round(g["total"] - sum(c[1] for c in hechos), 2)):
            hechos.append((limite, resto, NO_SE_COBRA))
        g["cobros"] = _de_la_factura(hechos, g)
        no_cobrado = {f for f, _, medio in hechos if medio == NO_SE_COBRA}
        for x in g["lineas"]:
            for f, n in _trozos(x, partes, ("base", "cuota", "deducible", "recargo")):
                # una compra pagada antes de tener la factura se deduce cuando llega (art. 97 de la Ley del IVA): en su trimestre o,
                # si llegó con ese ya presentado, en el que entra (`recibida`, de `apuntes.de_facturas`)
                cuando = f if g["venta"] else max(f, x.get("recibida") or f)
                if cuando[:4] != str(año) or not (n["cuota"] or n["base"]):
                    continue
                p = (
                    x
                    | n
                    | {
                        "t": _trimestre(cuando),
                        "fecha": cuando,
                        "caja": True,
                        "propia": bool(propio.get(int(x["fecha"][:4]))),
                        "venta": g["venta"],
                        "de": f"{x['de']} ({'cobro' if g['venta'] else 'pago'} del {f[8:10]}/{f[5:7]}/{f[:4]})"
                        if f != limite and f not in no_cobrado
                        else f"{x['de']} (sin {'cobrar' if g['venta'] else 'pagar'} el {f[8:10]}/{f[5:7]}/{f[:4]}: se devenga)",
                    }
                )
                p.pop("en_caja", None)
                piezas.append(p)
                (iva_ing if g["venta"] else iva_gas).append(p)
    info = {t: {"62": 0.0, "63": 0.0, "74": 0.0, "75": 0.0} for t in (1, 2, 3, 4)}
    for x in ingresos:
        if x.get("en_caja"):
            i = info[x["t"]]
            i["62"], i["63"] = (
                round(i["62"] + x["base"], 2),
                round(i["63"] + x["cuota"], 2),
            )
    for x in gastos:
        if x.get("en_caja"):
            i = info[x["t"]]
            i["74"], i["75"] = (
                round(i["74"] + x["base"], 2),
                round(i["75"] + x["cuota"], 2),
            )
    año_ = {
        c: round(sum(info[t][c] for t in info), 2) for c in ("62", "63", "74", "75")
    }
    if sin_cobro:
        avisos.append(
            (
                "ojo",
                f"Criterio de caja: {_lista(sin_cobro)} sin fecha de cobro: se dan por cobradas el día de la factura. Si alguna no "
                "se ha cobrado, escribe cuándo (y cuánto), o «sin cobrar», en «Cobros y pagos» o en la columna «Cobro» de «Ingresos».",
            )
        )
    for x in gastos:
        # quien está en la caja no ha deducido aún lo que no ha pagado: el derecho nace con la rectificativa, y las dos cosas van en el mismo 303
        if not x.get("solo_iva") or x.get("de_antes"):
            continue
        suyas = [g["nombre"] for g in grupos.values() if not g["venta"] and g["lineas"][0]["nif"] == x["nif"] and g["partes"][-1][0] > x["fecha"]
                 and (len(g["partes"]) < 2 or g["partes"][-2][1] < 1 - 1e-9) and g["partes"][-1][0][5:] == "12-31"]
        if suyas:
            avisos.append(
                (
                    "antes",
                    f"Criterio de caja: {x['nombre']} ha recuperado el IVA de lo que no se le ha pagado ({x['numero']}) y aquí hay facturas suyas sin "
                    f"pagar, con su IVA sin deducir: {_lista(suyas)}. En la que sea, escribe «{x['fecha'][8:10]}/{x['fecha'][5:7]}/{x['fecha'][:4]} "
                    "rectificada» en «Cobros y pagos»: se deduce ese día, que es cuando resta (art. 163 quinquiesdecies.Dos de la Ley del IVA).",
                )
            )
    if sin_pago:
        avisos.append(
            (
                "ojo",
                f"Criterio de caja: {_lista(sin_pago)} sin pago en el banco ni escrito: su IVA no se deduce hasta que se pague "
                "(o el 31 de diciembre del año siguiente). Si ya se pagaron en efectivo, escríbelo en «Cobros y pagos».",
            )
        )
    if de_antes:
        avisos.append(
            (
                "antes",
                f"Criterio de caja: {_lista(de_antes)} con un cobro de antes del año de la factura, que en las cuentas de aquel año no "
                "está: se cuenta el día de la factura. Si la fecha está mal, corrígela; si fue un anticipo, su IVA se debía al cobrarlo "
                "(art. 75.Dos de la Ley del IVA), con su propia factura.",
            )
        )
    for k, (casa, suyo, otro, texto) in distintos.items():
        avisos.append(
            (
                "antes",
                f"Criterio de caja: de {grupos[k]['nombre']} hay escritos dos cobros o pagos distintos, «{suyo}» en {casa} y «{texto}» "
                f"en {otro}: se usa el de {casa}, el año de la factura. Deja el bueno en «Cobros y pagos» de {casa}: al guardar queda uno solo.",
            )
        )
    if mal:
        avisos.append(
            (
                "antes",
                "Criterio de caja, cobros o pagos que no se entienden (cuentan como no escritos): "
                + "; ".join(mal[:6])
                + ".",
            )
        )
    if datos["criterio_caja"]:
        # también lo exento (art. 121.Uno), pero no lo que se saca por los bienes de inversión y los inmuebles del negocio, como en el 390
        volumen = sum(x["base"] for x in ingresos if x.get("causa") != "N1" and not x.get("no_habitual"))
        if volumen > LIMITE:
            avisos.append(
                (
                    "antes",
                    f"Criterio de caja: el volumen de operaciones del año pasa de 2.000.000 € ({_eur(volumen)}): el año que viene "
                    "no se puede aplicar (art. 163 decies de la Ley del IVA).",
                )
            )
    if datos.get("prorrata"):
        avisos.append(
            (
                "ojo",
                "Prorrata con criterio de caja: la regularización del 4.º trimestre se calcula con las facturas del año, no con lo "
                "pagado. Revísala.",
            )
        )
    destinatario = any(
        x.get("en_caja") and x["id"] in en_caja_prov for x in gastos if x.get("id")
    )
    return {
        "ingresos": iva_ing,
        "gastos": iva_gas,
        "antes": (antes_ing, antes_gas),
        "info": info,
        "año": año_,
        "piezas": piezas,
        "avisos": avisos,
        "propio": datos["criterio_caja"],
        "destinatario": destinatario,
        "653": round(sum(x["base"] for x in ingresos if x.get("en_caja")), 2),
        "grupos": grupos,
    }


def pendientes(p, año):
    """Para «Cobros y pagos»: las facturas en criterio de caja de este año y las del anterior que no se acabaron de cobrar o pagar en él."""
    from .comprobar import fecha_escrita

    sale = []
    for k, g in (p or {}).get("grupos", {}).items():
        if k.startswith("ingreso:"):
            continue  # las escritas a mano llevan el cobro en su fila
        hecho_antes = max((h for f, h in g["partes"] if f[:4] < str(año)), default=0)
        if not g["este"] and hecho_antes >= 1 - 1e-9 or not g.get("debe", 1):
            continue
        sale.append(
            {
                "clave": k,
                "texto": g["nombre"],
                "fecha": g["fecha"],
                "total": g.get("debe", g["total"]),
                "venta": g["venta"],
                "valor": g["texto"],
                "banco": "; ".join(f"{fecha_escrita(f)}: {h:.0%}" for f, h in g["partes"]) if g.get("banco") else "",
            }
        )
    return sorted(sale, key=lambda x: (not x["venta"], x["fecha"], x["texto"]))


def _lista(nombres, maximo=6):
    n = sorted(set(nombres))
    return ", ".join(n[:maximo]) + (
        f" y {len(n) - maximo} más" if len(n) > maximo else ""
    )
