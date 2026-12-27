"""Provisiones de fondos y suplidos: el dinero de los clientes que pasa por quien les lleva un asunto (abogados, gestorías, procuradores…).

- Una provisión es lo que un cliente adelanta para los gastos de su asunto; un suplido, un gasto suyo que se paga por su encargo y con la
  factura a su nombre (una tasa, un registro). Ni una es ingreso ni el otro es gasto, y no llevan IVA (art. 78.Tres.3.º de la Ley del IVA):
  no van al 303, al 130, al 347 ni al registro VERI*FACTU (preguntas frecuentes de la AEAT), y sí en la factura del cliente, entre su total
  y lo que se paga. Un adelanto de los propios honorarios no es una provisión: lleva IVA el día en que se cobra, con su factura (art. 75.Dos).
- Cada una se apunta una vez (tabla `fondos`) y de ahí sale todo: lo que está pendiente de cada cliente, lo que se pone en su factura completa
  (`para_factura`), el libro que la ley pide a los profesionales en estimación directa (`libro`; art. 6.3 de la Orden HAC/773/2019) y la
  contabilidad (`asientos`: 440 lo pagado por ellos, 438 lo que adelantaron).
- Lo que va en una factura lo dice la propia factura, que no se cambia: si se anula, vuelve a quedar pendiente sin tocar nada. Un suplido se
  cobra entero; de una provisión se descuenta hasta lo que hay que pagar, y el resto queda para la siguiente o se devuelve (`cerrar`).
- En el banco (`casar` y `solos`, dentro de `banco.emparejar`): el cargo o la entrada del mismo importe y de esos días que nombra al cliente o
  a quien cobró pasa solo, y también el que no nombra a nadie si no puede ser otro; lo demás lo dice una persona, y aquí se avisa de lo que
  falta por apuntar."""

import json
import secrets
from collections import defaultdict
from datetime import date

from .a_la_vez import corta, sigue_igual
from .comprobar import fecha_escrita, fecha_iso
from .emitir import NoSePuede, _texto
from .emitir import preparar_db as _emitidas
from .importes import DEMASIADO, cantidad, iva_ue_valido, nif_valido, solo_codigo_nif
from .importes import eur as _eur

CLASES = {"suplido": "Suplido", "provision": "Provisión de fondos"}
MEDIOS = {"banco": "Por el banco", "efectivo": "En efectivo", "otra": "Con otra cuenta o tarjeta"}
CUENTA = {"suplido": "440", "provision": "438"}  # la clase es también la del movimiento en el banco (`banco.SIN_FACTURA` y `ENTRADAS`)
DICHO, CERCA, PEGADO = 45, 10, 3  # días entre lo apuntado y el movimiento del banco: si una persona dice lo que es, con su nombre, y sin él si no puede ser otro


def preparar_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS fondos (id TEXT PRIMARY KEY, clase TEXT NOT NULL, fecha TEXT NOT NULL, importe REAL NOT NULL, nif TEXT,
        nombre TEXT, concepto TEXT, tercero TEXT, nif_tercero TEXT, medio TEXT, fin TEXT, fin_importe REAL, fin_medio TEXT,
        creado TEXT DEFAULT CURRENT_TIMESTAMP)""")


# ------------------------------------------------------------ lo que hay
def _en_facturas(db):
    """{id: [{numserie, fecha, importe}]} de lo que va en las facturas emitidas que no están anuladas."""
    fuera = {r["numserie"] for r in db.execute("SELECT numserie FROM registros WHERE clase = 'anulacion' AND estado != 'Incorrecto'")}
    sale = defaultdict(list)
    for r in db.execute("SELECT numserie, fecha, datos FROM emitidas WHERE datos LIKE '%\"fondos\"%' ORDER BY id"):
        if r["numserie"] not in fuera:
            f = json.loads(r["datos"]).get("fondos") or {}
            for x in (*f.get("suplidos", ()), *f.get("provisiones", ())):
                sale[x["id"]].append({"numserie": r["numserie"], "fecha": r["fecha"], "importe": x["importe"]})
    return sale


def _todo(db):
    _emitidas(db)
    preparar_db(db)
    van, sale = _en_facturas(db), []
    for r in db.execute("SELECT * FROM fondos ORDER BY fecha, creado, id"):
        x = dict(r) | {"facturas": van.get(r["id"], [])}
        x["queda"] = round(x["importe"] - sum(f["importe"] for f in x["facturas"]) - (x["fin_importe"] or 0), 2)
        sale.append(x | {"marca": corta(x)})
    return sale


def todo(b):
    """Lo apuntado, por fechas: las columnas de la tabla, «facturas» (en cuáles va y con cuánto), «queda» (lo pendiente) y su «marca» (`a_la_vez`)."""
    def hacer():
        with b._db() as db:
            return _todo(db)
    return b.una_vez("fondos", hacer)


def pendiente(b):
    return [x for x in todo(b) if x["queda"] > 0]


def dicho(x):
    """«Tasa judicial, a Tesoro Público» o «Provisión de fondos del 03/02/2026»."""
    if x["clase"] == "suplido":
        return ", a ".join(t for t in (x["concepto"], x["tercero"]) if t)
    return f"Provisión de fondos del {fecha_escrita(x['fecha'])}" + (f": {x['concepto']}" if x["concepto"] else "")


def _es(x):
    return f"El suplido «{x['concepto']}»" if x["clase"] == "suplido" else f"La provisión del {fecha_escrita(x['fecha'])}"


# ------------------------------------------------------------ apuntar, cerrar y quitar
def _nif(texto, de_quien, conocidos=()):
    nif = solo_codigo_nif(texto)
    if nif and not (nif_valido(nif) or iva_ue_valido(nif) or nif in conocidos):
        raise NoSePuede(f"El NIF {de_quien} no es bueno: compruébalo.")
    return nif


def _dia(texto, hoy, que):
    fecha = fecha_iso(texto)
    if not fecha or fecha > (hoy or date.today()).isoformat():
        raise NoSePuede(f"Escribe el día {que} (no puede ser un día que no ha llegado).")
    return fecha


def _medio(texto):
    if texto not in MEDIOS:
        raise NoSePuede("Di cómo se pagó: por el banco, en efectivo o con otra cuenta o tarjeta.")
    return texto


def _leer(db, datos, hoy):
    clase = str(datos.get("clase") or "")
    if clase not in CLASES:
        raise NoSePuede("Di si es una provisión de fondos o un suplido.")
    fecha = _dia(datos.get("fecha"), hoy, "en que se pagó" if clase == "suplido" else "en que la cobraste")
    importe = cantidad(str(datos.get("importe") or ""))
    if not importe or not 0 < importe < DEMASIADO:
        raise NoSePuede("Escribe el importe, sin signo.")
    nombre = _texto(datos.get("nombre") or "", 120)
    conocidos = {solo_codigo_nif((json.loads(r["datos"]).get("destinatario") or {}).get("nif")) for r in db.execute("SELECT datos FROM emitidas")}
    nif = _nif(datos.get("nif"), "del cliente", conocidos)
    if not nombre or not nif:
        raise NoSePuede("Escribe el nombre y el NIF del cliente: así va en su factura.")
    concepto, tercero = _texto(datos.get("concepto") or "", 200), _texto(datos.get("tercero") or "", 120)
    if clase == "suplido" and not (concepto and tercero):
        raise NoSePuede("De un suplido hay que decir qué se pagó y a quién.")
    return {"clase": clase, "fecha": fecha, "importe": round(importe, 2), "nif": nif, "nombre": nombre, "concepto": concepto,
            "tercero": tercero if clase == "suplido" else "", "nif_tercero": _nif(datos.get("nif_tercero"), "de quien lo cobró") if clase == "suplido" else "",
            "medio": _medio(str(datos.get("medio") or "banco"))}


def _uno(db, ident, visto=None):
    """`visto`: su «marca» en la página; si ya es otra, `a_la_vez.Otra`."""
    x = next((x for x in _todo(db) if x["id"] == str(ident)), None)
    if not x:
        raise NoSePuede("Eso ya no está apuntado.")
    sigue_igual(visto, x["marca"], _es(x))
    return x


def _escribiendo(f):
    """Con la base cerrada para los demás: lo que se mira antes de guardar no puede cambiar en medio (una factura que lo lleva)."""
    def g(b, *a, **k):
        with b._db() as db:
            _emitidas(db)
            preparar_db(db)
            db.execute("BEGIN IMMEDIATE")
            try:
                sale = f(db, *a, **k)
                db.execute("COMMIT")
            except BaseException:
                db.rollback()
                raise
        return sale
    g.__doc__, g.__name__ = f.__doc__, f.__name__
    return g


@_escribiendo
def apuntar(db, datos, hoy=None):
    """Apunta una provisión o un suplido: {clase, fecha, importe, nombre y nif (del cliente), concepto, tercero y nif_tercero (a quién se pagó el
    suplido), medio}. Devuelve su id."""
    x = _leer(db, datos, hoy) | {"id": secrets.token_hex(6)}
    db.execute(f"INSERT INTO fondos ({', '.join(x)}) VALUES ({', '.join('?' * len(x))})", tuple(x.values()))
    return x["id"]


@_escribiendo
def cambiar(db, ident, datos, hoy=None, visto=None):
    """Corrige lo apuntado. De lo que ya va en una factura, solo a quién se pagó y su NIF, que es lo que pide el libro."""
    x = _uno(db, ident, visto)
    n = _leer(db, datos, hoy)
    if (x["facturas"] or x["fin"]) and any(n[k] != x[k] for k in ("clase", "fecha", "importe", "nif", "concepto")):
        raise NoSePuede(f"{_es(x)} ya va en la factura {x['facturas'][0]['numserie']}: solo se puede corregir a quién se pagó y cómo." if x["facturas"] else
                        f"{_es(x)} está cerrado sin factura: vuelve a abrirlo antes de cambiarlo.")
    db.execute(f"UPDATE fondos SET {', '.join(f'{k} = ?' for k in n)} WHERE id = ?", (*n.values(), x["id"]))


@_escribiendo
def quitar(db, ident, visto=None):
    x = _uno(db, ident, visto)
    if x["facturas"]:
        raise NoSePuede(f"{_es(x)} va en la factura {x['facturas'][0]['numserie']}, que ya no se cambia: si está mal, anula la factura.")
    db.execute("DELETE FROM fondos WHERE id = ?", (x["id"],))


@_escribiendo
def cerrar(db, ident, fecha, medio="banco", hoy=None, visto=None):
    """Lo que queda se acaba sin factura: la provisión que sobra se devuelve al cliente; el suplido, lo paga con un recibo."""
    x = _uno(db, ident, visto)
    if x["queda"] <= 0:
        raise NoSePuede(f"De {_es(x)[0].lower() + _es(x)[1:]} ya no queda nada.")
    dia = _dia(fecha, hoy, "en que se cobró" if x["clase"] == "suplido" else "en que se devolvió")
    if dia < x["fecha"]:
        raise NoSePuede("No puede ser antes del día en que se apuntó.")
    db.execute("UPDATE fondos SET fin = ?, fin_importe = ?, fin_medio = ? WHERE id = ?", (dia, x["queda"], _medio(medio), x["id"]))


@_escribiendo
def reabrir(db, ident):
    x = _uno(db, ident)
    db.execute("UPDATE fondos SET fin = NULL, fin_importe = NULL, fin_medio = NULL WHERE id = ?", (x["id"],))


# ------------------------------------------------------------ en la factura
def para_factura(db, pedido, nif, hasta):
    """Lo que lleva la factura de ese cliente: {suplidos: [{id, fecha, importe, concepto, tercero, nif}], provisiones: [{id, fecha, importe}]}, o {}
    si no hay nada. `pedido`: los id de lo que ha marcado una persona, o «todos» (lo pendiente del cliente). `hasta`: lo que se paga
    por la factura sin esto; las provisiones, de la más vieja a la más nueva, descuentan como mucho eso y los suplidos."""
    suyo = {x["id"]: x for x in _todo(db) if x["queda"] > 0 and x["nif"] == nif}
    if pedido != "todos":
        pedido = list(dict.fromkeys(map(str, pedido if isinstance(pedido, (list, tuple)) else [])))
        if not set(pedido) <= set(suyo):
            raise NoSePuede("Alguna de las provisiones o suplidos marcados ya no está pendiente o es de otro cliente: vuelve a mirarlo.")
        suyo = {i: x for i, x in suyo.items() if i in pedido}
    suplidos = [{"id": x["id"], "fecha": x["fecha"], "importe": x["queda"], "concepto": x["concepto"], "tercero": x["tercero"], "nif": x["nif_tercero"]}
                for x in suyo.values() if x["clase"] == "suplido"]
    debe, provisiones = round(hasta + sum(x["importe"] for x in suplidos), 2), []
    for x in suyo.values():
        if x["clase"] == "provision" and (n := round(min(x["queda"], debe), 2)) > 0:
            provisiones.append({"id": x["id"], "fecha": x["fecha"], "importe": n})
            debe = round(debe - n, 2)
    return ({"suplidos": suplidos} if suplidos else {}) | ({"provisiones": provisiones} if provisiones else {})


def sigue_pendiente(db, fondos):
    """Al numerar la factura, con la base cerrada: que nada de eso haya ido en otra mientras tanto."""
    queda = {x["id"]: x["queda"] for x in _todo(db)}
    if any(x["importe"] > queda.get(x["id"], 0) + .005 for x in (*fondos.get("suplidos", ()), *fondos.get("provisiones", ()))):
        raise NoSePuede("Alguna de esas provisiones o suplidos acaba de ir en otra factura: vuelve a mirar lo que queda.")


def sumas(f):
    """(suplidos, provisión descontada) de una factura."""
    x = f.get("fondos") or {}
    return tuple(round(sum(y["importe"] for y in x.get(k, ())), 2) for k in ("suplidos", "provisiones"))


def ya_pagado(f):
    """Lo que la provisión paga de la propia factura, después de los suplidos: es precio cobrado el día en que se descuenta."""
    suplidos, provision = sumas(f)
    return max(0, round(provision - suplidos, 2))


# ------------------------------------------------------------ el libro
CABECERAS = (("Número de anotación", 12), ("Naturaleza", 21), ("Fecha", 12), ("Importe", 13), ("Quién pagó la provisión o cobró el suplido", 38), ("NIF", 14),
             ("Número de la factura", 26), ("Cliente", 34), ("Concepto", 60))


def libro(b, año):
    """Las líneas del «libro registro de provisiones de fondos y suplidos» de ese año (art. 6.3 de la Orden HAC/773/2019), por fechas: [{n,
    naturaleza, fecha, importe, nombre, nif, factura, cliente, concepto}]. `nombre` y `nif`, los de quien pagó la provisión (el cliente) o cobró el suplido.
    Lo que se cierra sin factura lleva su propio número, seguido; lo que se devuelve de una provisión, otra línea en negativo."""
    lineas, sin_factura = [], 0
    for x in todo(b):
        propio = ""
        if x["fin"]:
            sin_factura += x["fin"][:4] == str(año)
            propio = f"Sin factura {sin_factura}/{año}" if x["fin"][:4] == str(año) else "Sin factura"
        comun = {"naturaleza": CLASES[x["clase"]], "cliente": x["nombre"], "nombre": x["tercero"] or x["nombre"], "nif": x["nif_tercero"] if x["clase"] == "suplido" else x["nif"]}
        if x["fecha"][:4] == str(año):
            lineas.append(comun | {"fecha": x["fecha"], "importe": x["importe"], "concepto": x["concepto"],
                                   "factura": ", ".join([f["numserie"] for f in x["facturas"]] + ([propio] if propio else []))})
        if x["clase"] == "provision" and (x["fin"] or "")[:4] == str(año):
            lineas.append(comun | {"fecha": x["fin"], "importe": -x["fin_importe"], "factura": propio,
                                   "concepto": f"Devuelto al cliente de la provisión del {fecha_escrita(x['fecha'])}"})
    lineas.sort(key=lambda x: x["fecha"])
    return [{"n": i} | x for i, x in enumerate(lineas, 1)]


def fichero(b, año, salida):
    """El libro de ese año en la carpeta `salida`; None si no hay nada que poner (ni uno de antes que haya que poner al día)."""
    f = salida / f"Provisiones y suplidos {año}.xlsx"
    if not libro(b, año) and not f.exists():
        return None
    escribir(b, año, f)
    return f


def escribir(b, año, f):
    """El libro en Excel. `f`: el fichero o dónde se escribe. El formato común de Hacienda no tiene hoja para este libro: lleva lo que pide la Orden."""
    import openpyxl
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter

    from .libros import CABECERA, letra, limpia, para_imprimir, sin_formulas

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Provisiones y suplidos"
    ws.append([c for c, _ in CABECERAS])
    for i, (_, ancho) in enumerate(CABECERAS, 1):
        c = ws.cell(1, i)
        c.font, c.fill, c.alignment = letra(bold=True, color="FFFFFF"), CABECERA, Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.row_dimensions[1].height = 37
    for x in libro(b, año):
        ws.append(limpia([x["n"], x["naturaleza"], date.fromisoformat(x["fecha"]), x["importe"], x["nombre"], x["nif"], x["factura"], x["cliente"], x["concepto"]]))
        for c in ws[ws.max_row]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(ws.max_row, 3).number_format, ws.cell(ws.max_row, 4).number_format = "dd/mm/yyyy", "#,##0.00"
        renglones = max(-(-len(str(c.value or "")) // (ancho - 2)) for c, (_, ancho) in zip(ws[ws.max_row], CABECERAS) if not isinstance(c.value, date))
        ws.row_dimensions[ws.max_row].height = 15.5 * renglones + 6
    ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions
    para_imprimir(ws, apaisada=True, titulos="1:1")
    sin_formulas(wb).save(f)


# ------------------------------------------------------------ el banco
def esperados(b):
    """Lo que tiene que salir en el extracto: [{id, clase, fecha, importe (con el signo del banco), nombres, nifs, dicho}]."""
    sale = []
    for x in todo(b):
        signo = 1 if x["clase"] == "provision" else -1
        comun = {"id": x["id"], "clase": x["clase"], "nombres": [n for n in (x["nombre"], x["tercero"]) if n], "nifs": [n for n in (x["nif"], x["nif_tercero"]) if n],
                 "tercero": f"{x['nif']} {x['nombre']}", "dicho": f"{x['nombre']}: {dicho(x)}"}
        if x["medio"] == "banco":
            sale.append(comun | {"fecha": x["fecha"], "importe": signo * x["importe"]})
        if x["fin"] and x["fin_medio"] == "banco":
            sale.append(comun | {"fecha": x["fin"], "importe": -signo * x["fin_importe"]})
    return sale


def _lejos(m, x):
    from .banco import dia

    return abs(dia(m["fecha"]) - dia(x["fecha"]))


def casar(dichos, libres, esperan):
    """{movimiento: lo apuntado que es} de los movimientos que alguien ha dicho que son una provisión o un suplido (`dichos`: [(movimiento, clase)]) y de
    los que nadie ha decidido (`libres`) y nombran al cliente o a quien cobró. Con el mismo importe, y a `DICHO` o `CERCA` días como mucho."""
    from .banco import palabras, quien_sale

    por_importe, sale, hechos, parejas = defaultdict(list), {}, set(), []
    for k, x in enumerate(esperan):
        por_importe[round(x["importe"] * 100)].append((k, x))
    for m, clase in dichos:
        parejas += [(0, _lejos(m, x), m["fecha"], str(m["id"]), k) for k, x in por_importe.get(round(m["importe"] * 100), ()) if x["clase"] == clase and _lejos(m, x) <= DICHO]
    for m in libres:
        if cerca := [(k, x) for k, x in por_importe.get(round(m["importe"] * 100), ()) if _lejos(m, x) <= CERCA]:
            t = palabras(m["texto"])
            junto = "".join(t)
            parejas += [(1, _lejos(m, x), m["fecha"], str(m["id"]), k) for k, x in cerca
                        if any(n in junto for n in x["nifs"]) or quien_sale(dict(enumerate(x["nombres"])))(t)]
    por = {str(m["id"]): m["id"] for m in (*(m for m, _ in dichos), *libres)}
    for *_, i, k in sorted(parejas):  # primero lo dicho por una persona y lo más cerca en días
        if por[i] not in sale and k not in hechos:
            sale[por[i]] = esperan[k]
            hechos.add(k)
    return sale


def solos(libres, esperan):
    """Lo mismo, de los movimientos que no nombran a nadie: el que es del mismo importe y de esos días (`PEGADO`), si no puede ser otra cosa apuntada ni
    hay otro igual."""
    sale = {}
    for x in esperan:
        iguales = [m for m in libres if round(m["importe"] * 100) == round(x["importe"] * 100) and _lejos(m, x) <= PEGADO]
        if len(iguales) == 1 and sum(1 for y in esperan if round(y["importe"] * 100) == round(x["importe"] * 100) and _lejos(iguales[0], y) <= PEGADO) == 1:
            sale[iguales[0]["id"]] = x
    return sale


def sin_apuntar(b):
    """Lo que en el banco se ha dicho que es una provisión o un suplido y no está apuntado aquí: [{movimiento, clase, fecha, importe, texto}]."""
    from .banco import Banco

    e = Banco(b).emparejado()
    sale = []
    for m in e["movimientos"]:
        s = e["sale"].get(m["id"]) or {}
        clase = s.get("gasto") if s.get("estado") == "no_lleva" else s.get("clase")
        # la devolución de una provisión y el suplido que se cobra sin factura cierran algo ya apuntado: no se apuntan aparte
        if clase in CLASES and not s.get("fondo") and (m["importe"] > 0) == (clase == "provision"):
            sale.append({"movimiento": m["id"], "clase": clase, "fecha": m["fecha"], "importe": abs(m["importe"]), "texto": m["texto"]})
    return sale


# ------------------------------------------------------------ la contabilidad
def asientos(b, año, otra):
    """[(fecha, concepto, [(cuenta, debe, haber, tercero)])] del año de lo que no está en el banco (que ya tiene su asiento) y de lo que va en las
    facturas: lo que se pagó por un cliente se le debe (440) hasta que pasa a su factura (430), y lo que adelantó (438) la paga. `otra`: la
    cuenta de lo pagado con una cuenta que aquí no está."""
    from .banco import Banco

    en_el_banco = {(s["fondo"], m["importe"] > 0) for e in [Banco(b).emparejado()] for m in e["movimientos"] if (s := e["sale"].get(m["id"]) or {}).get("fondo")}
    sale = []
    for x in todo(b):
        cuenta, quien, entra = CUENTA[x["clase"]], f"{x['nif']} {x['nombre']}", x["clase"] == "provision"
        for fecha, importe, medio, dentro, que in ((x["fecha"], x["importe"], x["medio"], entra, CLASES[x["clase"]]),
                                                   (x["fin"], x["fin_importe"], x["fin_medio"], not entra, "Devolución de una provisión" if entra else "Suplido cobrado sin factura")):
            if fecha and fecha[:4] == str(año) and (x["id"], dentro) not in en_el_banco:
                contra = "570" if medio == "efectivo" else otra
                sale.append((fecha, f"{que}: {x['nombre']}" + (f", {x['concepto']}" if x["concepto"] else ""),
                             [(contra, importe, 0, ""), (cuenta, 0, importe, quien)] if dentro else [(cuenta, importe, 0, quien), (contra, 0, importe, "")]))
        for f in x["facturas"]:
            if f["fecha"][:4] == str(año):
                sale.append((f["fecha"], f"{'Provisión descontada' if entra else 'Suplido'} en la {f['numserie']}",
                             [("438", f["importe"], 0, quien), ("430", 0, f["importe"], quien)] if entra else [("430", f["importe"], 0, quien), ("440", 0, f["importe"], quien)]))
    return sale


def al_empezar(b, año):
    """[(cuenta, debe, haber, tercero)] de lo que venía pendiente de antes de ese año, para abrir una contabilidad que no se llevaba."""
    sale, antes = [], str(año)
    for x in todo(b):
        if x["fecha"][:4] >= antes:
            continue
        queda = round(x["importe"] - sum(f["importe"] for f in x["facturas"] if f["fecha"][:4] < antes) - (x["fin_importe"] if x["fin"] and x["fin"][:4] < antes else 0), 2)
        if queda:
            sale.append((CUENTA[x["clase"]], *((queda, 0) if x["clase"] == "suplido" else (0, queda)), f"{x['nif']} {x['nombre']}"))
    return sale


# ------------------------------------------------------------ avisos
def avisos(b, año, t, facturas, abierto=True, hoy=None):
    """[(gravedad, texto)] de lo apuntado en ese trimestre: el suplido que además está de gasto, lo del banco sin apuntar y lo que le falta al libro;
    y, en el que está `abierto` (el primero sin presentar), lo pagado por clientes que hace tiempo que no se cobra. `facturas`: las aprobadas."""
    def es_de(fecha):
        return fecha[:4] == str(año) and (int(fecha[5:7]) + 2) // 3 == t

    hoy, sale, suyo = hoy or date.today(), [], [x for x in todo(b) if x["clase"] == "suplido" and es_de(x["fecha"])]
    por_nif = defaultdict(list)
    if any(x["nif_tercero"] for x in suyo):
        for f in facturas:
            por_nif[solo_codigo_nif(f["datos"].get("nif_emisor"))].append(f["datos"])
    for x in suyo:
        for d in por_nif[x["nif_tercero"]] if x["nif_tercero"] else ():
            if abs((d.get("total") or 0) - x["importe"]) < .005 and (dia := fecha_iso(d.get("fecha"))) and abs((date.fromisoformat(dia) - date.fromisoformat(x["fecha"])).days) <= 31:
                sale.append(("revisa", f"El suplido de {_eur(x['importe'])} a {x['tercero']} ({fecha_escrita(x['fecha'])}) está también entre tus gastos, con la factura "
                             f"{d.get('numero_factura') or 'sin número'}. Lo que pagas por un cliente lleva la factura a su nombre y no es gasto tuyo: aparta la factura o, si el "
                             "gasto es tuyo, quita el suplido."))
                break
    if n := [x for x in sin_apuntar(b) if es_de(x["fecha"])]:
        sale.append(("ojo", ("Un movimiento del banco es una provisión o un suplido que no está apuntado" if len(n) == 1 else
                             f"{len(n)} movimientos del banco son provisiones o suplidos que no están apuntados") + ": di de qué cliente en «Emitir», «Provisiones de fondos y "
                     "suplidos», para que vaya a su factura y al libro."))
    viejos = [x for x in pendiente(b) if x["clase"] == "suplido" and (hoy - date.fromisoformat(x["fecha"])).days > 90] if abierto else []
    if viejos:
        sale.append(("ojo", f"Has pagado {_eur(sum(x['queda'] for x in viejos))} por clientes hace más de tres meses y no {'está' if len(viejos) == 1 else 'están'} en ninguna factura "
                     f"({', '.join(dict.fromkeys(x['nombre'] for x in viejos))}): márcalo al emitir la siguiente."))
    if sin := sorted({x["tercero"] for x in suyo if not x["nif_tercero"]}):
        sale.append(("ojo", f"Al libro de provisiones y suplidos le falta el NIF de quien cobró ({', '.join(sin[:5])}{' y otros' if len(sin) > 5 else ''}): escríbelo en «Emitir»."))
    return sale


# ------------------------------------------------------------ la pantalla
def ver(b):
    """Para «Emitir»: {filas, sin_apuntar, medios, años (los que tienen libro)}."""
    filas = todo(b)
    return {"filas": [{k: x[k] for k in ("id", "clase", "fecha", "importe", "nif", "nombre", "concepto", "tercero", "nif_tercero", "medio", "fin", "fin_importe", "queda", "marca")}
                      | {"facturas": [f["numserie"] for f in x["facturas"]], "dicho": dicho(x)} for x in reversed(filas)],
            "sin_apuntar": sin_apuntar(b), "medios": [[k, v] for k, v in MEDIOS.items()],
            "años": sorted({x["fecha"][:4] for x in filas} | {x["fin"][:4] for x in filas if x["fin"]}, reverse=True)}
