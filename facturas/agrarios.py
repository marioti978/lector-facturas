"""El recibo de una compra a un agricultor, un ganadero, un pescador o quien explota un monte, si está en su régimen especial del IVA.

- Quien vende no hace factura: el recibo lo hace quien compra (art. 16.1 del Reglamento de facturación), con su propia numeración (`SERIE`), el
  precio, la compensación que se paga con él (el 12 % en lo agrícola y lo forestal, el 10,5 % en lo ganadero y la pesca; art. 130.Cinco de la Ley
  del IVA) y la firma de quien vende. Sin él la compensación no se deduce (art. 134.Tres). No es una factura y no lleva registro VERI*FACTU
  (preguntas frecuentes de la AEAT).
- A quien vende y es una persona, o una comunidad de bienes, se le retiene el 2 % (el 1 % en el engorde de porcino y la avicultura; en la pesca, nada)
  del precio más la compensación (arts. 95.4 y 95.5 del Reglamento del IRPF, 89.2 de su Ley y consulta V1293-21 de la DGT).
- La compensación no se le paga a quien vende a otro agricultor de su mismo régimen ni a quien solo hace operaciones exentas (art. 130.Tres): si el
  negocio es uno de ellos, aquí no se hace el recibo.
- Lo hecho queda en la tabla `recibos_campo`, que no vuelve atrás con las copias: el papel ya lo tiene quien vende. Su PDF entra en la carpeta como una
  compra ya aprobada (`meter`), y de ahí van solos el 303 (42), el 390, los libros, el 111 y el gasto. El que está mal se anula, o se hace otro
  que lo rectifica con lo que cambia, en negativo lo que se quita."""

import hashlib
import json
from datetime import date

from .comprobar import fecha_escrita, fecha_iso
from .emitir import Emision, NoSePuede, _numero, _renglones, _texto, en_pdf, exacto, renglon
from .importes import DEMASIADO, centimos, coma, nif_valido, solo_codigo_nif
from .importes import eur as _eur
from .retenciones import SE_RETIENE

SERIE = "RA"
# qué se compra: cómo se dice, la compensación y lo que se retiene si quien vende es una persona o una comunidad de bienes
CLASES = {
    "agricola": ("Agrícola: fruta, verdura, aceituna, uva, cereal…", 12, 2),
    "forestal": ("Forestal: madera, leña, corcho…", 12, 2),
    "ganadera": ("Ganadera: leche, lana, miel, ganado…", 10.5, 2),
    "engorde": ("Engorde de cerdos y avicultura: pollos, huevos…", 10.5, 1),
    "pesca": ("Pesca y marisco", 10.5, 0),
}
EXPLOTACION = {"agricola": "agrícola", "forestal": "forestal", "ganadera": "ganadera", "engorde": "ganadera", "pesca": "pesquera"}
RETENCIONES = (0, 1, 2)
NO_TOCA = {
    "agricola": "Este negocio está en el régimen de la agricultura, la ganadería y la pesca: entre agricultores de ese régimen no se paga compensación",
    "exento": "Este negocio solo hace operaciones exentas: a quien le vende un agricultor no se le paga compensación",
}


def preparar_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS recibos_campo (numserie TEXT PRIMARY KEY, serie TEXT NOT NULL, numero INTEGER NOT NULL, fecha TEXT NOT NULL,
        datos TEXT NOT NULL, factura TEXT NOT NULL, fichero TEXT NOT NULL, anulado TEXT, creado TEXT DEFAULT CURRENT_TIMESTAMP)""")


def _hay(db):
    """Si se ha hecho alguno: la tabla solo se crea con el primero (crearla vacía contaría como un cambio en los datos ya entregados al cliente)."""
    return db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recibos_campo'").fetchone()


def _todos(db):
    if not _hay(db):
        return []
    return [json.loads(r["datos"]) | {k: r[k] for k in ("factura", "fichero", "anulado")} for r in db.execute("SELECT * FROM recibos_campo ORDER BY rowid")]


# ------------------------------------------------------------ hacerlo
def _negocio(b):
    e = Emision(b)
    return {k: e.emisor()[k] for k in ("nombre", "nif")} | {"direccion": e.ajustes["direccion"]}


def que_falta(b):
    """Lo que impide hacerlos, dicho para una persona; vacía si se puede."""
    n, falta = _negocio(b), []
    if not n["nombre"] or not nif_valido(solo_codigo_nif(n["nif"])):
        falta.append("Falta el nombre o el NIF del negocio, que se escriben en «Inicio», en «El negocio».")
    if not n["direccion"]:
        falta.append("Falta la dirección del negocio, que va en el recibo: escríbela en «Datos para emitir».")
    return falta


def no_toca(b, año=None):
    """Por qué este negocio no paga la compensación, o «»."""
    no = NO_TOCA.get(b.hoja(año or date.today().year)["datos"].get("regimen_iva"))
    return f"{no} (art. 130.Tres de la Ley del IVA)." if no else ""


def _dia(texto, que):
    fecha = fecha_iso(texto)
    if not fecha:
        raise NoSePuede(f"Escribe {que}.")
    return fecha


def _linea(l):
    if not isinstance(l, dict):
        raise NoSePuede("Una línea del recibo no se entiende.")
    cuanto, precio = _numero(l.get("cantidad"), 1.0, 8), _numero(l.get("precio"), decimales=8)
    concepto = _texto(l.get("concepto") or "", 200)
    if not concepto:
        raise NoSePuede("Di qué se compra en cada línea: el recibo tiene que describirlo.")
    return {"concepto": concepto, "cantidad": cuanto, "precio": precio, "importe": centimos(cuanto * precio)}


def calcular(b, datos, hoy=None):
    """El recibo sin número, con lo que hay que pagar. `datos`: {vendedor: {nombre, nif, direccion}, clase (`CLASES`), fecha (la del recibo), entrega (el
    día en que se entregó), lugar, lineas: [{concepto, cantidad, precio}], retencion (0, 1 o 2; sin decir, la que toca), rectifica: su número}."""
    hoy = hoy or date.today()
    fecha = _dia(datos.get("fecha") or hoy.isoformat(), "la fecha del recibo")
    entrega = _dia(datos.get("entrega") or fecha, "qué día se entregó")
    if fecha > hoy.isoformat():
        raise NoSePuede("La fecha del recibo no puede ser un día que no ha llegado.")
    if entrega > fecha:
        raise NoSePuede("La entrega no puede ser después de la fecha del recibo.")
    if no := no_toca(b, int(fecha[:4])):
        raise NoSePuede(no)
    if falta := que_falta(b):
        raise NoSePuede(" ".join(falta))
    clase = str(datos.get("clase") or "")
    if clase not in CLASES:
        raise NoSePuede("Di qué clase de producto es: de eso depende la compensación.")
    v = datos.get("vendedor") if isinstance(datos.get("vendedor"), dict) else {}
    vendedor = {"nombre": _texto(v.get("nombre") or "", 120), "nif": solo_codigo_nif(v.get("nif")), "direccion": _texto(v.get("direccion") or "", 200)}
    if not vendedor["nombre"] or not vendedor["direccion"]:
        raise NoSePuede("El recibo tiene que llevar el nombre y el domicilio de quien vende.")
    negocio = _negocio(b)
    if not nif_valido(vendedor["nif"]):
        raise NoSePuede("El NIF de quien vende no es bueno: compruébalo.")
    if vendedor["nif"] == solo_codigo_nif(negocio["nif"]):
        raise NoSePuede("El NIF de quien vende es el del propio negocio.")
    lugar = _texto(datos.get("lugar") or "", 120)
    if not lugar:
        raise NoSePuede("Di dónde se entregó: el recibo tiene que llevar el lugar y el día.")
    escritas = datos.get("lineas") if isinstance(datos.get("lineas"), list) else []
    lineas = [_linea(l) for l in escritas if not isinstance(l, dict) or any(str(l.get(k) or "").strip() for k in ("concepto", "precio"))]
    if not lineas:
        raise NoSePuede("El recibo no tiene ninguna línea.")
    base = round(sum(l["importe"] for l in lineas), 2)
    if not base or abs(base) >= DEMASIADO:
        raise NoSePuede("Escribe el precio." if not base else "Ese importe no puede ser.")
    rectifica = str(datos.get("rectifica") or "")
    if base < 0 and not rectifica:
        raise NoSePuede("Un recibo en negativo tiene que decir cuál rectifica: búscalo en la lista y pulsa «Rectificar».")
    tipo, que_toca = CLASES[clase][1], CLASES[clase][2] if SE_RETIENE.match(vendedor["nif"]) else 0
    pct = que_toca if datos.get("retencion") in (None, "") else _numero(datos["retencion"])
    if pct not in RETENCIONES:
        raise NoSePuede("La retención es del 2 %, del 1 % (engorde de porcino y avicultura) o ninguna.")
    compensacion = centimos(base * tipo / 100)
    total = round(base + compensacion, 2)
    retencion = centimos(total * pct / 100)
    return {"fecha": fecha, "entrega": entrega, "lugar": lugar, "clase": clase, "vendedor": vendedor, "lineas": lineas, "base": base, "tipo": tipo,
            "compensacion": compensacion, "total": total, "retencion": {"tipo": int(pct), "importe": retencion}, "a_pagar": round(total - retencion, 2),
            **({"rectifica": rectifica} if rectifica else {}), "negocio": negocio}


def hacer(b, datos, hoy=None):
    """Numera el recibo, lo guarda y deja su PDF en la carpeta como una compra aprobada. Lo devuelve."""
    r = calcular(b, datos, hoy)
    serie = SERIE + r["fecha"][:4]
    with b._db() as db:
        preparar_db(db)
        db.execute("BEGIN IMMEDIATE")
        try:
            if r.get("rectifica"):
                otro = next((x for x in _todos(db) if x["numserie"] == r["rectifica"]), None)
                if not otro or otro["anulado"]:
                    raise NoSePuede("El recibo que rectifica no está o está anulado.")
                if otro["vendedor"]["nif"] != r["vendedor"]["nif"]:
                    raise NoSePuede(f"El {otro['numserie']} es de otro vendedor.")
                r["rectifica"] = {"numserie": otro["numserie"], "fecha": otro["fecha"]}
            ultimo = db.execute("SELECT numero, fecha FROM recibos_campo WHERE serie = ? ORDER BY numero DESC LIMIT 1", (serie,)).fetchone()
            if ultimo and ultimo["fecha"] > r["fecha"]:
                raise NoSePuede(f"El último recibo es del {fecha_escrita(ultimo['fecha'])}: no puede ir uno anterior detrás.")
            numero = (ultimo["numero"] if ultimo else 0) + 1
            r = {"numserie": f"{serie}-{numero:05d}", **r}
            i = hashlib.sha256(documento(r)).hexdigest()[:24]  # el de `bandeja` para un fichero con ese contenido
            db.execute("INSERT INTO recibos_campo (numserie, serie, numero, fecha, datos, factura, fichero) VALUES (?,?,?,?,?,?,?)",
                       (r["numserie"], serie, numero, r["fecha"], json.dumps(r, ensure_ascii=False), i, f"Recibo {r['numserie']}.pdf"))
            db.execute("COMMIT")
        except BaseException:
            db.rollback()
            raise
    meter(b)
    return r


def compra(r):
    """Los datos de la compra, como los de cualquier factura recibida."""
    return {"emisor": r["vendedor"]["nombre"], "nif_emisor": r["vendedor"]["nif"], "numero_factura": r["numserie"], "fecha": r["fecha"],
            "iva": [{"tipo": r["tipo"], "base": r["base"], "cuota": r["compensacion"]}], "recargo": 0, "retencion": r["retencion"]["importe"],
            "total": r["a_pagar"]}


def meter(b):
    """Pone en la carpeta y entre las compras los que falten: el recién hecho o, si se ha vuelto a una copia de antes, los que ya estaban hechos. Dice cuántos."""
    from .bandeja import donde_esta
    from .texto import leer_texto

    with b._db() as db:
        if not _hay(db):
            return 0
        faltan = [r for r in _todos(db) if not r["anulado"] and not db.execute("SELECT 1 FROM facturas WHERE id = ?", (r["factura"],)).fetchone()]
    for r in faltan:
        i, f = r["factura"], donde_esta(b.carpeta, r["factura"], {r["factura"]: r["fichero"]})
        if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest()[:24] != i:  # no está, o el que se llama así es otro
            crudo = documento(r)
            i, f = hashlib.sha256(crudo).hexdigest()[:24], b.meter_fichero(r["fichero"], crudo)
        lectura = {"leido": compra(r), "visto": True, "coste": 0, "recibo": r["clase"], "paginas": 1}
        with b._db() as db:
            if i != r["factura"]:  # esta versión lo dibuja de otra manera que la que lo hizo
                db.execute("UPDATE recibos_campo SET factura = ? WHERE numserie = ?", (i, r["numserie"]))
            db.execute("""INSERT OR IGNORE INTO facturas (id, fichero, texto, lectura, datos, motivos, estado, coste, decidida)
                VALUES (?, ?, ?, ?, ?, '[]', 'aprobada', 0, CURRENT_TIMESTAMP)""",
                       (i, f.name, leer_texto(f)[0], json.dumps(lectura), json.dumps(compra(r))))
    if faltan:
        b.repasar()
    return len(faltan)


def al_volver(b):
    """Después de volver a una copia: los recibos hechos desde entonces siguen hechos y los anulados, anulados; sus compras, como estaban."""
    meter(b)
    with b._db() as db:
        if not _hay(db):
            return
        sobran = [r["factura"] for r in db.execute("""SELECT factura FROM recibos_campo JOIN facturas ON facturas.id = factura
            WHERE anulado IS NOT NULL AND estado != 'apartada'""")]
    for i in sobran:
        b.decidir(i, "apartada")


def anular(b, numserie, hoy=None):
    """El que se hizo mal y no vale: su número queda usado y su compra, apartada."""
    with b._db() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            todos = _todos(db)
            r = next((x for x in todos if x["numserie"] == str(numserie)), None)
            if not r or r["anulado"]:
                raise NoSePuede("Ese recibo no está o ya está anulado.")
            if otro := next((x for x in todos if not x["anulado"] and (x.get("rectifica") or {}).get("numserie") == r["numserie"]), None):
                raise NoSePuede(f"Lo rectifica el {otro['numserie']}: anula antes ese.")
            t = (int(r["fecha"][5:7]) + 2) // 3
            if t in b.cierres.get(int(r["fecha"][:4]), {}):
                raise NoSePuede(f"El {t}T de {r['fecha'][:4]}, el de su fecha, ya está presentado: haz otro que lo rectifique, con lo que sobra en negativo.")
            db.execute("UPDATE recibos_campo SET anulado = ? WHERE numserie = ?", ((hoy or date.today()).isoformat(), r["numserie"]))
            estado = db.execute("SELECT estado FROM facturas WHERE id = ?", (r["factura"],)).fetchone()
            db.execute("COMMIT")
        except BaseException:
            db.rollback()
            raise
    if estado and estado["estado"] != "apartada":
        b.decidir(r["factura"], "apartada")


def _como_esta(r, estado, datos):
    """Lo que hay que saber si su compra no es la del recibo: alguien la ha apartado o la ha cambiado en «Facturas»."""
    suya = compra(r)
    if r["anulado"]:
        return "Su compra cuenta otra vez en los impuestos: apártala en «Facturas»." if estado in ("aprobada", "sola") else ""
    if estado not in ("aprobada", "sola"):
        return f"Su compra está {'apartada' if estado == 'apartada' else 'por revisar'} en «Facturas»: no cuenta en los impuestos."
    igual = all(datos.get(k) == suya[k] for k in ("numero_factura", "nif_emisor", "fecha", "iva", "total")) and abs(datos.get("retencion") or 0) == abs(suya["retencion"])
    return "" if igual else "Su compra se ha cambiado en «Facturas»: ya no dice lo mismo que el recibo."


def ver(b):
    """Lo que enseña «Emitir»: los hechos, del último al primero, los vendedores que ya se conocen y lo que falta para hacer otro."""
    with b._db() as db:
        if not _hay(db):
            todos, compras = [], {}
        else:
            todos = _todos(db)
            compras = {r["id"]: (r["estado"], json.loads(r["datos"])) for r in db.execute(
                "SELECT id, estado, datos FROM facturas WHERE id IN (SELECT factura FROM recibos_campo)")}
    filas, conocidos = [], {}
    for r in reversed(todos):
        aviso = _como_esta(r, *compras.get(r["factura"], ("", {})))
        filas.append({k: r[k] for k in ("numserie", "fecha", "entrega", "lugar", "clase", "vendedor", "lineas", "base", "tipo", "compensacion", "total",
                                        "retencion", "a_pagar", "anulado")} | {"rectifica": (r.get("rectifica") or {}).get("numserie", ""), "aviso": aviso})
        if not r["anulado"]:
            conocidos.setdefault(r["vendedor"]["nif"], r["vendedor"] | {"clase": r["clase"], "lugar": r["lugar"], "retencion": r["retencion"]["tipo"]})
    return {"filas": filas, "vendedores": sorted(conocidos.values(), key=lambda v: v["nombre"].lower()), "falta": que_falta(b),
            "no_toca": no_toca(b), "clases": [{"clave": k, "texto": t, "tipo": pct, "retencion": ret} for k, (t, pct, ret) in CLASES.items()]}


def pdf(b, numserie):
    with b._db() as db:
        r = next((x for x in _todos(db) if x["numserie"] == numserie), None)
    if not r:
        raise NoSePuede("Ese recibo no está.")
    return documento(r)


# ------------------------------------------------------------ el papel
def documento(r):
    """El recibo en PDF (A4), con lo que pide el art. 16.1 del Reglamento de facturación y el sitio para la firma de quien vende."""
    hojas, pie = [[]], 60

    def escribe(x, y, tam, s, negrita=False):
        hojas[-1].append(renglon(x, y, tam, s, negrita))

    def parrafo(x, y, tam, s, hasta, negrita=False):
        for i, t in enumerate(_renglones(s, hasta - x, tam, negrita)):
            y -= tam + 3 if i else 0
            escribe(x, y, tam, t, negrita)
        return y

    def columnas(y):
        for x, t in ((50, "Concepto"), (330, "Cantidad"), (410, "Precio"), (490, "Importe")):
            escribe(x, y, 9, t, True)

    def otra_hoja():
        hojas.append([])
        return 842 - 60

    n, v = r["negocio"], r["vendedor"]
    y = parrafo(50, 842 - 60, 13, "RECIBO DE COMPRA EN EL RÉGIMEN ESPECIAL DE LA AGRICULTURA, GANADERÍA Y PESCA", 545, True) - 30
    escribe(50, y, 9, "Quien compra y expide el recibo", True)
    escribe(360, y, 9, f"Número: {r['numserie']}", True)
    escribe(360, y - 13, 9, f"Fecha: {fecha_escrita(r['fecha'])}")
    escribe(360, y - 26, 9, f"Día de la entrega: {fecha_escrita(r['entrega'])}")
    if r.get("rectifica"):
        escribe(360, y - 39, 9, f"Rectifica el {r['rectifica']['numserie']} del {fecha_escrita(r['rectifica']['fecha'])}")
    abajo = y - 52
    y = parrafo(50, y - 14, 11, n["nombre"], 345, True)
    escribe(50, y - 13, 9, f"NIF {n['nif']}")
    y = min(parrafo(50, y - 26, 9, n["direccion"], 345), abajo) - 24
    escribe(50, y, 9, "Quien vende", True)
    y = parrafo(50, y - 14, 11, v["nombre"], 545, True)
    escribe(50, y - 13, 9, f"NIF {v['nif']}")
    y = parrafo(50, y - 26, 9, v["direccion"], 545)
    y = parrafo(50, y - 14, 9, f"Titular de una explotación {EXPLOTACION[r['clase']]}, acogido al régimen especial de la agricultura, ganadería y pesca del IVA.", 545)
    y = parrafo(50, y - 14, 9, f"Lugar de la entrega: {r['lugar']}", 545) - 24
    columnas(y)
    for l in r["lineas"]:
        concepto = _renglones(l["concepto"], 272, 9)
        if y - 14 - 11 * (len(concepto) - 1) < pie:
            y = otra_hoja()
            columnas(y)
        y -= 14
        for x, t in ((50, concepto[0]), (330, exacto(l["cantidad"], 0)), (410, exacto(l["precio"]) + " €"), (490, _eur(l["importe"]))):
            escribe(x, y, 9, t)
        for t in concepto[1:]:
            y -= 11
            escribe(50, y, 9, t)
    if y - 190 < pie:  # las cuentas y la firma, juntas
        y = otra_hoja() + 24
    y -= 26
    ret = r["retencion"]
    for t, importe in (("Precio, sin la compensación", r["base"]), (f"Compensación del {coma(r['tipo'])} % (art. 130 de la Ley del IVA)", r["compensacion"])):
        escribe(230, y, 9, t), escribe(490, y, 9, _eur(importe))
        y -= 14
    escribe(230, y, 9, "Total", True), escribe(490, y, 9, _eur(r["total"]), True)
    y -= 14
    if ret["tipo"]:
        escribe(230, y, 9, f"Retención de IRPF del {ret['tipo']} %"), escribe(490, y, 9, _eur(-ret["importe"]))
        y -= 14
    escribe(230, y - 6, 12, "A PAGAR", True), escribe(490, y - 6, 12, _eur(r["a_pagar"]), True)
    y -= 46
    escribe(50, y, 9, "Firma del titular de la explotación:", True)
    y = parrafo(50, y - 80, 8, "Se firman dos ejemplares: el original lo guarda quien compra y la copia es para quien vende (arts. 16.1 y 19 del Reglamento por el "
                "que se regulan las obligaciones de facturación, Real Decreto 1619/2012).", 545)
    return en_pdf(hojas, f"Recibo {r['numserie']}")
