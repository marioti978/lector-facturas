"""Presupuestos y facturas que se repiten, antes de emitir.

- Presupuesto: los mismos datos que una factura (`Emision.emitir`), con su número (P2026-00001), su fecha y hasta cuándo vale; se
  comprueba como la factura que saldría (`Emision.calcular`), aunque del cliente solo pide el nombre, y sale en PDF sin QR. Se marca aceptado o rechazado y, al hacer la
  operación, una persona lo pasa a factura: se emite con VERI*FACTU como cualquier otra y el presupuesto queda «facturado» con su número.
  No es un documento fiscal: se puede cambiar o borrar mientras no esté facturado.
- Factura que se repite (una cuota, un alquiler, una iguala): los datos de la factura, cada cuánto (mensual, trimestral o anual) y desde
  y hasta cuándo. Cada periodo empezado y sin facturar sale «por emitir», con el periodo en el concepto y, si ya acabó, su último día
  como fecha de la operación (como los honorarios del despacho). Nada se emite solo: emitir es de una persona.
- Los suplidos y las provisiones de fondos del cliente (`fondos`) no se guardan en ellos: al facturar un presupuesto se dice si van los
  pendientes, y a la que se repite se le puede pedir que lleve siempre lo que haya pendiente («fondos»: «todos»).

Tablas `presupuestos`, `recurrentes` y `recurrentes_emitidas` (se pueden cambiar y entran en las copias; lo emitido está en `emitidas`).
Por eso lo que ya está facturado no lo dicen ellas, que vuelven atrás al volver a una copia, sino la propia factura emitida, que lleva
de qué presupuesto o de qué periodo salió (`Emision.emitir(origen=)`): ni se factura dos veces ni, si la factura se anula, se queda sin
poder facturarse otra vez. De las facturas de antes, que no lo llevan, vale lo apuntado en las tablas."""

import json
import re
import threading
from datetime import date, timedelta

from .a_la_vez import corta, sigue_igual
from .comprobar import fecha_iso
from .emitir import Emision, NoSePuede, documento
from .honorarios import PERIODOS, _limites, _periodo, _siguiente, nombre_periodo

VALIDEZ = 30  # días que vale un presupuesto si no se dice otra cosa
_turno = threading.Lock()  # la pantalla atiende varias peticiones a la vez: no se emite dos veces lo mismo
ESTADOS = {
    "pendiente": "Pendiente",
    "aceptado": "Aceptado",
    "rechazado": "Rechazado",
    "facturado": "Facturado",
}


def preparar_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS presupuestos (numero TEXT PRIMARY KEY, año INTEGER, n INTEGER, fecha TEXT, validez TEXT,
        datos TEXT, estado TEXT, factura TEXT, cambiado TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS recurrentes (id INTEGER PRIMARY KEY, nombre TEXT, datos TEXT, periodo TEXT, desde TEXT,
        hasta TEXT, activa INTEGER, con_periodo INTEGER)""")
    db.execute(
        "CREATE TABLE IF NOT EXISTS recurrentes_emitidas (id INTEGER, periodo TEXT, numserie TEXT, PRIMARY KEY (id, periodo))"
    )


def _limpio(datos, se_repite=False):
    """Lo que se guarda de los datos de una factura: sin fecha de la operación (la pone el día en que se emite) ni rectificativa. De los
    suplidos y las provisiones, solo que la que se repite lleve los que haya pendientes."""
    if not isinstance(datos, dict):
        raise NoSePuede("Los datos de la factura no se entienden.")
    return {
        k: v
        for k, v in datos.items()
        if k in ("tipo", "cliente", "lineas", "con_iva", "retencion", "oss", "descripcion") or se_repite and k == "fondos" and v == "todos"
    }


# el formulario se queda como estaba: lo de la otra ventana se ve entero volviendo a pulsar «Cambiar»
CAMBIADO = "En la lista de abajo ya está como queda ahora, y con «Cambiar» se ve entero. Si lo bueno es lo que has escrito aquí, guárdalo otra vez."


def _marca(r):
    """La «marca» de un presupuesto o de una que se repite (`a_la_vez.sigue_igual`): la de lo que dice, y no de lo que se haya emitido con ella."""
    return corta([json.loads(r["datos"]) if isinstance(r["datos"], str) else r["datos"], *(r[k] for k in ("validez", "estado", "nombre", "periodo", "desde", "hasta", "activa", "con_periodo") if k in r)])


def _con_iva(f):
    """Lo que suma una factura con su IVA: por la ventanilla única, el del otro país va aparte de su total."""
    return round(f["total"] + f.get("iva_oss", 0), 2)


def _fecha(texto, que):
    if not (dia := fecha_iso(texto)):
        raise NoSePuede(f"La fecha {que} no se entiende: escríbela como 10/05/2026.")
    return date.fromisoformat(dia)


class Presupuestos:
    def __init__(self, bandeja):
        self.b = bandeja
        with bandeja._db() as db:
            preparar_db(db)

    @property
    def _e(self):
        return Emision(self.b)

    # ------------------------------------------------------------------------------------------------- presupuestos
    def todos(self, hoy=None):
        """[{numero, fecha, validez, estado, factura, cliente, total, caducado, datos, falta}], del más nuevo al más viejo. `total`: con el IVA, también el
        de la ventanilla única. `falta`: por qué aún no se puede facturar («»: se puede)."""
        hoy = (hoy or date.today()).isoformat()
        with self.b._db() as db:
            filas = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM presupuestos ORDER BY año DESC, n DESC"
                )
            ]
        sale = []
        for r in self._al_dia(filas):
            d = json.loads(r["datos"])
            try:
                total = _con_iva(self._e.calcular(d, presupuesto=True))
            except NoSePuede:
                total = None
            falta = ""
            if r["estado"] in ("pendiente", "aceptado"):
                try:
                    self._e.calcular(d)
                except NoSePuede as x:
                    falta = str(x)
            sale.append(
                {
                    "numero": r["numero"],
                    "fecha": r["fecha"],
                    "validez": r["validez"],
                    "estado": r["estado"],
                    "factura": r["factura"] or "",
                    "cliente": (d.get("cliente") or {}).get("nombre", "")
                    if d.get("tipo", "F1") == "F1"
                    else "",
                    "total": total,
                    "caducado": r["estado"] in ("pendiente", "aceptado")
                    and r["validez"] < hoy,
                    "datos": d,
                    "falta": falta,
                    "marca": _marca(r),
                }
            )
        return sale

    def _uno(self, numero, visto=None, *sigue):
        """`visto`: su «marca» en la página; si ya es otra, `a_la_vez.Otra`. `sigue`: lo que se dice entonces."""
        with self.b._db() as db:
            r = db.execute(
                "SELECT * FROM presupuestos WHERE numero = ?", (numero,)
            ).fetchone()
        if not r:
            raise NoSePuede("Ese presupuesto no existe.")
        r = self._al_dia([dict(r)])[0]
        sigue_igual(visto, _marca(r), f"El presupuesto {numero}", *sigue)
        return r

    def _al_dia(self, filas):
        """Pone a cada presupuesto su estado de verdad. «Facturado» lo dice la factura emitida, que lleva de qué presupuesto salió; en
        las de antes, que no lo llevan, lo apuntado en la tabla. Si esa factura se anuló, vuelve a estar aceptado y se puede facturar."""
        e = self._e
        de = {o["presupuesto"]: n for o, n in e.origenes() if "presupuesto" in o}
        anuladas = {f["numserie"] for f in e.todas() if f["anulada"]}
        for r in filas:
            factura = de.get(r["numero"]) or (r["factura"] if r["estado"] == "facturado" and r["factura"] not in anuladas else "")
            r["estado"], r["factura"] = "facturado" if factura else "aceptado" if r["estado"] == "facturado" else r["estado"], factura
        return filas

    def _bueno(self, datos, hoy):
        """Los datos de un presupuesto, como se guardan, si salen: como la factura, menos lo del cliente que se pide al facturarlo."""
        datos = _limpio(datos)
        f = self._e.calcular(datos, hoy, presupuesto=True)
        if sin := next((n for n, l in enumerate(f["lineas"], 1) if not l["concepto"]), 0):
            raise NoSePuede(f"Escribe el concepto de la línea {sin}: el presupuesto tiene que decir qué se ofrece.")
        return datos

    def crear(self, datos, validez=None, hoy=None):
        """Lo guarda con el número siguiente del año. `validez`: fecha hasta la que vale (por defecto, 30 días)."""
        hoy = hoy or date.today()
        datos = self._bueno(datos, hoy)
        hasta = (
            _fecha(validez, "de validez") if validez else hoy + timedelta(days=VALIDEZ)
        )
        if hasta < hoy:
            raise NoSePuede("Un presupuesto no puede valer hasta un día que ya pasó.")
        # un número que ya lleva una factura emitida no se da a otro presupuesto (el suyo puede no estar tras volver a una copia)
        usados = [int(m[1]) for o, _ in self._e.origenes(anuladas=True)
                  if (m := re.fullmatch(rf"P{hoy.year}-(\d+)", str(o.get("presupuesto", ""))))]
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                n = max(
                    [
                        db.execute(
                            "SELECT MAX(n) FROM presupuestos WHERE año = ?", (hoy.year,)
                        ).fetchone()[0]
                        or 0,
                        *usados,
                    ]
                ) + 1
                numero = f"P{hoy.year}-{n:05d}"
                db.execute(
                    "INSERT INTO presupuestos (numero, año, n, fecha, validez, datos, estado, factura, cambiado) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        numero,
                        hoy.year,
                        n,
                        hoy.isoformat(),
                        hasta.isoformat(),
                        json.dumps(datos, ensure_ascii=False),
                        "pendiente",
                        "",
                        hoy.isoformat(),
                    ),
                )
                db.execute("COMMIT")
            except BaseException:
                db.rollback()
                raise
        return numero

    def cambiar(self, numero, datos, validez=None, hoy=None, visto=None):
        hoy = hoy or date.today()
        r = self._uno(numero, visto, CAMBIADO)
        if r["estado"] == "facturado":
            raise NoSePuede("Ese presupuesto ya está facturado: no se cambia.")
        datos = self._bueno(datos, hoy)
        hasta = _fecha(validez, "de validez").isoformat() if validez else r["validez"]
        with self.b._db() as db:
            db.execute(
                "UPDATE presupuestos SET datos = ?, validez = ?, cambiado = ? WHERE numero = ?",
                (json.dumps(datos, ensure_ascii=False), hasta, hoy.isoformat(), numero),
            )

    def marcar(self, numero, estado, visto=None):
        """Aceptado, rechazado o otra vez pendiente (lo facturado no se toca)."""
        if estado not in ("pendiente", "aceptado", "rechazado"):
            raise NoSePuede("Un presupuesto está pendiente, aceptado o rechazado.")
        if self._uno(numero, visto)["estado"] == "facturado":
            raise NoSePuede("Ese presupuesto ya está facturado.")
        with self.b._db() as db:
            db.execute(
                "UPDATE presupuestos SET estado = ? WHERE numero = ?", (estado, numero)
            )

    def borrar(self, numero, visto=None):
        if self._uno(numero, visto)["estado"] == "facturado":
            raise NoSePuede(
                "Un presupuesto facturado no se borra: dice de qué presupuesto salió la factura."
            )
        with self.b._db() as db:
            db.execute("DELETE FROM presupuestos WHERE numero = ?", (numero,))

    def por_facturar(self, numero, fecha_operacion="", con_fondos=False, visto=None):
        """Los datos (los de `Emision.emitir`) de la factura de un presupuesto, si se puede facturar."""
        r = self._uno(numero, visto)
        if r["estado"] == "facturado":
            raise NoSePuede(f"Ese presupuesto ya está facturado en la {r['factura']}.")
        if r["estado"] == "rechazado":
            raise NoSePuede("Ese presupuesto está rechazado: márcalo como aceptado antes de facturarlo.")
        return json.loads(r["datos"]) | ({"fecha_operacion": fecha_operacion} if fecha_operacion else {}) | ({"fondos": "todos"} if con_fondos else {})

    def facturar(self, numero, fecha_operacion="", hoy=None, con_fondos=False, visto=None):
        """Emite la factura del presupuesto (con VERI*FACTU, como cualquier otra). Devuelve la factura. `con_fondos`: con los suplidos y las
        provisiones que el cliente tenga pendientes."""
        with _turno:
            f = self._e.emitir(self.por_facturar(numero, fecha_operacion, con_fondos, visto), hoy, origen={"presupuesto": numero})
            with self.b._db() as db:
                db.execute(
                    "UPDATE presupuestos SET estado = 'facturado', factura = ? WHERE numero = ?",
                    (f["numserie"], numero),
                )
            return f

    def pdf(self, numero, hoy=None):
        r = self._uno(numero)
        e = self._e
        f = e.calcular(json.loads(r["datos"]), hoy, presupuesto=True)
        return documento(
            f,
            e.emisor(),
            e.ajustes,
            {"numero": r["numero"], "fecha": r["fecha"], "validez": r["validez"]},
        )

    # ------------------------------------------------------------------------------------------------- facturas que se repiten
    def recurrentes(self):
        """[{id, nombre, periodo, desde, hasta, activa, con_periodo, datos, emitidas: {periodo: numserie}, marca}]."""
        with self.b._db() as db:
            filas = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM recurrentes ORDER BY nombre COLLATE NOCASE, id"
                )
            ]
            hechas = [dict(r) for r in db.execute("SELECT * FROM recurrentes_emitidas")]
        e = self._e
        anuladas = {f["numserie"] for f in e.todas() if f["anulada"]}
        de = [(o, n) for o, n in e.origenes() if "recurrente" in o]
        for r in filas:
            r["marca"] = _marca(r)
            r["datos"], r["activa"], r["con_periodo"] = (
                json.loads(r["datos"]),
                bool(r["activa"]),
                bool(r["con_periodo"]),
            )
            # lo dice la propia factura, que lleva de cuál y de qué periodo salió (en las de antes, la tabla); una anulada no cuenta
            r["emitidas"] = {
                h["periodo"]: h["numserie"] for h in hechas if h["id"] == r["id"] and h["numserie"] not in anuladas
            } | {o["periodo"]: n for o, n in de if o["recurrente"] == r["id"]}
        return filas

    def _ha_emitido(self, db, ident):
        """Si de esa ya salió alguna factura, aunque después se anulase: lo dice la tabla o la propia factura."""
        return bool(db.execute("SELECT 1 FROM recurrentes_emitidas WHERE id = ?", (int(ident),)).fetchone()) or any(
            o.get("recurrente") == int(ident) for o, _ in self._e._con_origen(db, anuladas=True))

    def poner_recurrente(
        self,
        nombre,
        datos,
        periodo,
        desde,
        hasta="",
        activa=True,
        con_periodo=True,
        ident=None,
        hoy=None,
        visto=None,
    ):
        """Crea (sin `ident`) o cambia una factura que se repite. Devuelve su id. `visto`: su «marca» en la página."""
        nombre = str(nombre or "").strip()[:80]
        if not nombre:
            raise NoSePuede(
                "Ponle un nombre (por ejemplo, «Cuota de mantenimiento de Hotel Ficticio»)."
            )
        if periodo not in PERIODOS:
            raise NoSePuede("Cada cuánto: mensual, trimestral o anual.")
        d0, d1 = _fecha(desde, "de inicio"), (_fecha(hasta, "final") if hasta else None)
        if d1 and d1 < d0:
            raise NoSePuede("La fecha final es anterior a la de inicio.")
        datos = _limpio(datos, se_repite=True)
        self._e.calcular(datos, hoy)
        fila = (
            nombre,
            json.dumps(datos, ensure_ascii=False),
            periodo,
            d0.isoformat(),
            d1.isoformat() if d1 else "",
            int(bool(activa)),
            int(bool(con_periodo)),
        )
        with self.b._db() as db:
            if ident is not None:  # con algo ya emitido, cada cuánto y desde cuándo no cambian: los periodos emitidos dejarían de casar
                viejo = db.execute("SELECT * FROM recurrentes WHERE id = ?", (int(ident),)).fetchone()
                if viejo:
                    sigue_igual(visto, _marca(dict(viejo)), f"«{viejo['nombre']}»", CAMBIADO)
                if viejo and (viejo["periodo"] != periodo or viejo["desde"] != d0.isoformat()) and self._ha_emitido(db, ident):
                    raise NoSePuede("Ya se ha emitido alguna: cada cuánto y desde cuándo no se cambian (pon una fecha final a esta y crea otra).")
            if ident is None:
                # su número no es el de otra que ya emitió (puede no estar tras volver a una copia): heredaría sus periodos facturados
                usado = max((o["recurrente"] for o, _ in self._e._con_origen(db, anuladas=True) if "recurrente" in o), default=0)
                ultimo = db.execute("SELECT MAX(id) FROM recurrentes").fetchone()[0] or 0
                return db.execute(
                    "INSERT INTO recurrentes (id, nombre, datos, periodo, desde, hasta, activa, con_periodo) VALUES (?,?,?,?,?,?,?,?)",
                    (usado + 1 if usado >= ultimo else None, *fila),  # sin número, el siguiente de la tabla
                ).lastrowid
            if not db.execute(
                "UPDATE recurrentes SET nombre = ?, datos = ?, periodo = ?, desde = ?, hasta = ?, activa = ?, con_periodo = ? "
                "WHERE id = ?",
                (*fila, int(ident)),
            ).rowcount:
                raise NoSePuede("Esa factura que se repite no existe.")
            return int(ident)

    def quitar_recurrente(self, ident, visto=None):
        """La borra si nunca se emitió; si no, la deja sin activar (lo emitido sigue diciendo de dónde salió)."""
        with self.b._db() as db:
            if r := db.execute("SELECT * FROM recurrentes WHERE id = ?", (int(ident),)).fetchone():
                sigue_igual(visto, _marca(dict(r)), f"«{r['nombre']}»")
            if self._ha_emitido(db, ident):
                db.execute(
                    "UPDATE recurrentes SET activa = 0 WHERE id = ?", (int(ident),)
                )
                return "desactivada"
            db.execute("DELETE FROM recurrentes WHERE id = ?", (int(ident),))
            return "borrada"

    def por_emitir(self, hoy=None):
        """[{id, nombre, periodo, texto, total, datos (listos para emitir), falta, raro (`Emision.raro`), marca (la suya)}]: cada periodo ya empezado y sin factura, de las activas."""
        hoy = hoy or date.today()
        e, sale = self._e, []
        for r in self.recurrentes():
            if not r["activa"]:
                continue
            desde, hasta = (
                date.fromisoformat(r["desde"]),
                date.fromisoformat(r["hasta"]) if r["hasta"] else None,
            )
            k = _periodo(desde, r["periodo"])
            while _limites(k)[0] <= hoy and (not hasta or _limites(k)[0] <= hasta):
                if k not in r["emitidas"]:
                    inicio, fin = _limites(k)
                    d = json.loads(json.dumps(r["datos"]))
                    if r["con_periodo"]:
                        for l in d.get("lineas", []):
                            if str(l.get("concepto", "")).strip():
                                l["concepto"] = f"{l['concepto']}, {nombre_periodo(k)}"
                    if fin < hoy:
                        d["fecha_operacion"] = fin.isoformat()
                    if d.get("fondos") and any(x["id"] == r["id"] for x in sale):  # lo pendiente va en la primera
                        d.pop("fondos")
                    try:
                        f, falta = e.calcular(d, hoy), ""
                    except NoSePuede as x:
                        f, falta = {"total": None}, str(x)
                    sale.append(
                        {
                            "id": r["id"],
                            "nombre": r["nombre"],
                            "periodo": k,
                            "texto": nombre_periodo(k),
                            "total": None if falta else _con_iva(f),
                            **({"a_pagar": f["a_pagar"]} if f.get("fondos") else {}),
                            "datos": d,
                            "falta": falta,
                            "raro": [] if falta else e.raro(f),
                            "marca": r["marca"],
                        }
                    )
                k = _siguiente(k, r["periodo"])
        return sale

    def emitir_recurrentes(self, cuales, hoy=None, vistas=None):
        """Emite las de `cuales` [(id, periodo)]. Devuelve [(id, periodo, numserie o lo que ha fallado)]. `vistas`: {id: su «marca» en la página}; con una sola que ya sea otra no se
        emite ninguna: lo que se ha pedido es el total que se veía."""
        with _turno:
            pendientes = {(x["id"], x["periodo"]): x for x in self.por_emitir(hoy)}
            for ident, periodo in cuales:
                if x := pendientes.get((int(ident), periodo)):
                    sigue_igual((vistas or {}).get(int(ident)), x["marca"], f"«{x['nombre']}»")
            e, sale = self._e, []
            for ident, periodo in cuales:
                x = pendientes.pop((int(ident), periodo), None)  # una vez cada uno, aunque venga repetido
                if not x:
                    sale.append(
                        (
                            ident,
                            periodo,
                            "no está por emitir (ya emitida o fuera de fechas)",
                        )
                    )
                    continue
                try:
                    f = e.emitir(x["datos"], hoy, origen={"recurrente": int(ident), "periodo": periodo})
                except NoSePuede as err:
                    sale.append((ident, periodo, str(err)))
                    continue
                with self.b._db() as db:  # «OR REPLACE»: el periodo de una factura anulada se emite otra vez
                    db.execute(
                        "INSERT OR REPLACE INTO recurrentes_emitidas (id, periodo, numserie) VALUES (?,?,?)",
                        (int(ident), periodo, f["numserie"]),
                    )
                sale.append((ident, periodo, f["numserie"]))
            return sale
