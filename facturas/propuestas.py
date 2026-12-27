"""Propuestas del agente de IA: el agente dice qué haría con una factura dudosa o con un movimiento del banco, y una persona lo acepta o lo
rechaza en la pantalla (`/propuestas`). Hasta entonces no cambia nada.

Al aceptar se hace con las mismas funciones que usa la pantalla (`Bandeja.decidir`, `Banco.unir`…), y antes se comprueba que lo propuesto
sigue en el mismo estado que cuando se propuso: si alguien lo ha decidido o cambiado entretanto, la propuesta caduca y no se aplica.
Cada propuesta guarda quién la hizo (agente y sesión), la conversación que el agente diga, el motivo, y quién y cuándo la decidió."""

import hashlib
import json
import re
import threading
from contextlib import contextmanager

from . import privado
from .banco import ENTRADAS, RECIBO_CLIENTE, SIN_FACTURA, Banco, NoEsGasto, es_impuesto
from .bandeja import corregir
from .propuestas_libros import LIBROS, Invalida

TIPOS = {
    "factura_aprobar": "Aprobar la factura con estos datos",
    "factura_apartar": "Apartar la factura (no es una factura de gasto del negocio)",
    "banco_unir": "El cargo paga estas facturas",
    "banco_entrada": "La entrada de dinero es",
    "banco_sin_factura": "El cargo no lleva factura",
    **LIBROS,
}
ESTADOS = ("pendiente", "aceptada", "rechazada", "retirada", "caducada")
MAX_MOTIVO = 1000
_turno = threading.Lock()  # la pantalla atiende varias peticiones a la vez: las propuestas se deciden de una en una


class NoSePuede(Exception):
    """Lo propuesto no vale (no existe, ya está decidido, faltan datos…). El texto es para quien propone."""


def _limpio(x):
    """Lo mismo, con un espacio donde haya un carácter de control: no se ve, y un Excel no lo admite. Con uno en un gasto o en un asiento
    aceptados, ya no se podían preparar los libros del trimestre ni exportar la contabilidad."""
    if isinstance(x, str):
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", x)
    if isinstance(x, dict):
        return {k: _limpio(v) for k, v in x.items()}
    return [_limpio(v) for v in x] if isinstance(x, list) else x


def dicho(p):
    """Lo que se propone, en concreto y en una línea: en una lista, dos «Poner un dato del año» no se distinguían, y se aceptaba un gasto sin ver de cuánto era."""
    d, f = p["datos"], p["datos"].get("fila") or {}
    corto = lambda t: t if len(t) <= 90 else t[:89].rstrip() + "…"
    return {
        "gasto_sin_factura": lambda: f"Gasto sin factura: {f.get('nombre') or d['texto_concepto']}, {f['importe']} €",
        "dato_anio": lambda: f"{d['texto_campo']} de {d['año']}: {d['valor'] or 'en blanco'}",
        "peticion_cliente": lambda: f"Pedir al cliente: «{corto(d['texto'])}»",
        "tipo_proveedor": lambda: f"Tipo de gasto de {d['nombre']}: {d['texto_concepto']}",
        "bien_alta": lambda: f"Dar de alta un bien: {f['nombre']}, {f['valor']} €",
        "ajuste": lambda: f"Asiento de ajuste: {f['concepto']}",
        "memoria": lambda: f"Memoria de {d['año']}, «{d['apartado']}»",
    }.get(p["tipo"], lambda: p["que"])()


class Propuestas:
    def __init__(self, bandeja):
        self.b = bandeja
        with bandeja._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS propuestas (id INTEGER PRIMARY KEY AUTOINCREMENT, tipo TEXT, objetivo TEXT, datos TEXT,
                motivo TEXT, quien TEXT, sesion TEXT, conversacion TEXT, huella TEXT, estado TEXT DEFAULT 'pendiente',
                creada TEXT DEFAULT CURRENT_TIMESTAMP, decidida TEXT, decidida_por TEXT, nota TEXT)""")

    @contextmanager
    def _de_una_en_una(self):
        """Las propuestas de una carpeta se deciden de una en una, también entre programas: la pantalla y el agente (que retira las
        suyas desde otro proceso) o dos ventanas abiertas con la misma carpeta. Sin esto, dos podían aplicar la misma a la vez, y una
        retirada mientras se aplicaba quedaba hecha y «retirada»."""
        f = self.b.datos / "propuestas.lock"
        privado.crear_vacio(f)
        with _turno, open(f, "r+") as cerrojo:
            try:
                privado.tomar(cerrojo)
            except OSError:  # una carpeta donde el sistema no da cerrojos (algunas de red): queda el turno de este programa
                pass
            yield

    # --- el estado actual de lo que se propone cambiar ---

    def _factura(self, i):
        f = next((x for x in self.b.todas() if x["id"] == i), None)
        if f is None:
            raise NoSePuede(f"No hay ninguna factura {i}.")
        return f

    def _movimiento(self, i):
        e = Banco(self.b).emparejado()
        m = next((x for x in e["movimientos"] if x["id"] == i), None)
        if m is None:
            raise NoSePuede(f"No hay ningún movimiento {i} en el banco.")
        return m, e["sale"].get(i, {}), e["facturas"], e["falta"]

    def _por_cobrar(self, s):
        """{número: {fecha, nombre, total, falta}} de las facturas emitidas, con lo que falta por cobrar sin contar lo que el programa le ha dado
        solo a esta entrada (`s`)."""
        suyas = s.get("cobra", {})
        return {i: f | {"falta": round(f["falta"] + suyas.get(i, 0), 2)} for i, f in Banco(self.b).ver()["emitidas"].items()}

    def _huella(self, tipo, objetivo, datos):
        """Lo que tiene que seguir igual hasta que se decida: lo que se va a cambiar y aquello en lo que se apoya la propuesta."""
        if tipo in LIBROS:
            from .propuestas_libros import ahora

            ahora = ahora(self.b, tipo, objetivo, datos)
        elif tipo.startswith("factura_"):
            f = self._factura(objetivo)
            ahora = [f["estado"], f["datos"]]
        else:
            m, s, _, falta = self._movimiento(int(objetivo))
            suyas = s.get("facturas", {})  # las que el programa le ha dado solo a este cargo: para él siguen por pagar
            # si cada factura sigue ahí y con algo por pagar (cuánto, no: otro cargo puede pagar otra parte; si no suman, `unir` avisa)
            queda = {f["id"]: f["id"] in falta and bool(round(falta[f["id"]] + suyas.get(f["id"], 0), 2)) for f in datos.get("facturas", [])}
            if cobra := datos.get("cobra"):
                por_cobrar = self._por_cobrar(s)
                queda |= {f["id"]: por_cobrar.get(f["id"], {}).get("falta", 0) > 0 for f in cobra}
            # lo que el programa ha explicado solo entretanto, si es otra cosa que lo propuesto. Lo mismo no: al aceptar una, aprende y
            # explica así los movimientos iguales, y sus propuestas siguen valiendo
            otra = {k: s[k] for k in ("clase", "gasto") if k in s and s[k] != datos.get(k)}
            suyas = suyas or s.get("cobra", {})
            if suyas and set(suyas) != set(queda):
                otra["facturas"] = suyas
            ahora = [m["decision"], m["importe"], m["fecha"], otra, queda]
        return hashlib.sha256(
            json.dumps(ahora, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:24]

    def _como_esta(self, r, datos):
        """(si lo propuesto sigue como cuando se propuso, los avisos de ahora). Lo que ya ni se puede proponer (el cliente ha dejado de ser
        una sociedad, el apartado de la memoria no está) ha cambiado: no puede dejar sin ver ni decidir las demás."""
        try:
            if self._huella(r["tipo"], r["objetivo"], datos) == r["huella"]:
                return True, self._avisos(r["tipo"], r["objetivo"], datos)
        except (NoSePuede, Invalida, LookupError, ValueError):
            pass
        return False, []

    # --- proponer (el agente) ---

    def proponer(
        self, tipo, objetivo, datos, motivo, quien, sesion="", conversacion=""
    ):
        """Guarda una propuesta pendiente y devuelve su id y lo que la persona verá. Si ya había otra pendiente del mismo objetivo, la sustituye."""
        motivo = _limpio(str(motivo or "")).strip()
        if not motivo:
            raise NoSePuede(
                "Hace falta el motivo: la persona que decide debe saber por qué lo propones."
            )
        with self._de_una_en_una():  # si la de antes se está aceptando, espera: quedaba hecha y «sustituida por otra»
            return self._proponer(tipo, objetivo, _limpio(datos or {}), motivo, quien, sesion, conversacion)

    def _proponer(self, tipo, objetivo, datos, motivo, quien, sesion, conversacion):
        try:
            objetivo, datos, avisos = self._validar(tipo, objetivo, datos)
        except OverflowError:
            raise NoSePuede("Algún importe es un número desorbitado.") from None
        huella = self._huella(tipo, objetivo, datos)
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE propuestas SET estado = 'retirada', decidida = CURRENT_TIMESTAMP, decidida_por = ?, nota = 'sustituida por otra' "
                "WHERE objetivo = ? AND substr(tipo, 1, 6) = ? AND estado = 'pendiente'",
                (quien, str(objetivo), tipo[:6]),
            )
            i = db.execute(
                "INSERT INTO propuestas (tipo, objetivo, datos, motivo, quien, sesion, conversacion, huella) VALUES (?,?,?,?,?,?,?,?)",
                (
                    tipo,
                    str(objetivo),
                    json.dumps(datos, ensure_ascii=False),
                    motivo[:MAX_MOTIVO],
                    quien,
                    sesion[:100],
                    str(conversacion or "")[:200],
                    huella,
                ),
            ).lastrowid
            db.execute("COMMIT")
        return {
            "id": i,
            "estado": "pendiente",
            "avisos": avisos,
            "nota": "Queda pendiente: no cambia nada hasta que una persona la acepte en la pantalla «Propuestas».",
        }

    def _validar(self, tipo, objetivo, datos):
        """(objetivo, datos limpios, avisos) o NoSePuede."""
        if tipo not in TIPOS:
            raise NoSePuede(f"Tipo desconocido: {tipo}")
        if tipo in LIBROS:
            from .propuestas_libros import validar

            try:
                objetivo, datos, avisos = validar(self.b, tipo, datos)
            except Invalida as e:
                raise NoSePuede(str(e)) from None
            return objetivo, datos | {"avisos": avisos}, avisos
        if tipo.startswith("factura_"):
            f = self._factura(str(objetivo))
            if f["estado"] != "revisar":
                raise NoSePuede(
                    f"La factura ya está «{f['estado']}»: solo se proponen las que están por revisar."
                )
            if tipo == "factura_apartar":
                return f["id"], {}, []
            if not isinstance(datos.get("datos"), dict):
                raise NoSePuede(
                    "Para aprobar hacen falta los datos de la factura (emisor, nif_emisor, numero_factura, fecha, iva, total…)."
                )
            try:
                d, avisos, suma = corregir(
                    {**f["datos"], **datos["datos"]}, self.b.negocio["nif"]
                )
            except (ValueError, TypeError, KeyError, AttributeError) as e:
                raise NoSePuede(f"Los datos no se entienden: {e}") from None
            avisos = [
                a["texto"] if isinstance(a, dict) else str(a) for a in avisos
            ] + self.b.repetida(f["id"], d) + self.b.segun_el_papel(f["id"], d)
            return f["id"], {"datos": d, "antes": f["datos"], "suma": suma}, avisos
        try:
            objetivo = int(objetivo)
        except (TypeError, ValueError):
            raise NoSePuede(
                "El movimiento del banco se indica por su número (id)."
            ) from None
        m, s, facturas, falta = self._movimiento(objetivo)
        if s.get("persona"):
            raise NoSePuede("Ese movimiento ya lo ha decidido una persona.")
        base = {"movimiento": {k: m[k] for k in ("fecha", "texto", "importe")}}
        if tipo == "banco_unir":
            ids = [str(x) for x in datos.get("facturas") or []]
            if m["importe"] >= 0:
                raise NoSePuede("Solo los cargos (importes negativos) pagan facturas.")
            conocidas = {f["id"]: f for f in facturas}
            if not ids or not set(ids) <= set(conocidas):
                raise NoSePuede(
                    "Indica las facturas (ids de facturas aprobadas o que pasaron solas) que paga el cargo."
                )
            suma = round(sum(falta[i] for i in dict.fromkeys(ids)), 2)
            avisos = (
                []
                if abs(suma + m["importe"]) <= 0.005
                else [f"Las facturas suman {suma} y el cargo es de {-m['importe']}."]
            )
            return (
                objetivo,
                base
                | {
                    "facturas": [
                        {
                            k: conocidas[i][k]
                            for k in ("id", "fecha", "nombre", "numero", "total")
                        }
                        for i in dict.fromkeys(ids)
                    ],
                    "con_diferencia": bool(avisos),
                },
                avisos,
            )
        if tipo == "banco_entrada":
            if m["importe"] <= 0:
                raise NoSePuede(
                    "Solo las entradas de dinero (importes positivos) se clasifican así."
                )
            clase, numeros = datos.get("clase"), [str(x) for x in dict.fromkeys(datos.get("facturas") or [])]
            if clase not in ENTRADAS:
                raise NoSePuede(f"Clase: {', '.join(ENTRADAS)}.")
            if numeros and clase != "cliente":
                raise NoSePuede("Solo la entrada de un cliente («cliente») cobra facturas emitidas.")
            if clase == "cliente" and s.get("cobra") and not numeros:  # al aceptarla, esa factura volvía a estar sin cobrar
                raise NoSePuede(f"El programa ya sabe qué es: el cobro de la {', la '.join(s['cobra'])}. Si cobra otra, di cuál en «facturas».")
            por_cobrar = self._por_cobrar(s)
            if not set(numeros) <= {i for i, f in por_cobrar.items() if f["falta"] > 0}:
                raise NoSePuede("Indica las facturas emitidas que cobra por su número (las de «cobros_pendientes»).")
            datos = base | {"clase": clase, "texto_clase": ENTRADAS[clase], "sin_decir": clase == "cliente" and bool(s.get("opciones")) and not numeros,
                            "cobra": [{k: por_cobrar[i][k] for k in ("id", "fecha", "nombre", "total", "falta")} for i in numeros]}
            datos["con_diferencia"] = bool(numeros) and abs(sum(f["falta"] for f in datos["cobra"]) - m["importe"]) > 0.005
            return objetivo, datos, self._avisos(tipo, objetivo, datos)
        if m["importe"] >= 0:
            raise NoSePuede(
                "Solo los cargos (importes negativos) se dicen sin factura."
            )
        gasto = datos.get("gasto", "")
        if gasto not in SIN_FACTURA or gasto == RECIBO_CLIENTE:  # de qué recibo es lo dice una persona, en «Banco»
            raise NoSePuede(
                f"Tipo de cargo sin factura: {', '.join(repr(k) for k in SIN_FACTURA if k != RECIBO_CLIENTE)}."
            )
        if gasto[:1] == "G" and es_impuesto(m["texto"]):
            raise NoSePuede(f"Es el pago de un impuesto (modelo {es_impuesto(m['texto'])}), no un gasto: «impuestos».")
        return objetivo, base | {"gasto": gasto, "texto_gasto": SIN_FACTURA[gasto]}, []

    def retirar(self, i, quien):
        """El agente retira una propuesta suya aún pendiente (no mientras una persona la está aceptando: espera a que acabe)."""
        with self._de_una_en_una(), self.b._db() as db:
            hecho = db.execute(
                "UPDATE propuestas SET estado = 'retirada', decidida = CURRENT_TIMESTAMP, decidida_por = ? "
                "WHERE id = ? AND estado = 'pendiente' AND quien = ?",
                (quien, i, quien),
            ).rowcount
        if not hecho:
            raise NoSePuede(f"No hay ninguna propuesta {i} pendiente hecha por ti.")

    # --- ver ---

    def ver(self, estado=None, limite=200):
        with self.b._db() as db:
            filas = db.execute(
                "SELECT * FROM propuestas"
                + (" WHERE estado = ?" if estado else "")
                + " ORDER BY id DESC LIMIT ?",
                (estado, limite) if estado else (limite,),
            ).fetchall()
        sale = []
        for r in filas:
            x = {k: r[k] for k in r.keys() if k not in ("datos", "huella")} | {
                "datos": json.loads(r["datos"]),
                "que": TIPOS[r["tipo"]],
            }
            if r["estado"] == "pendiente":
                x["sigue_igual"], x["avisos"] = self._como_esta(r, x["datos"])
            sale.append(x)
        return sale

    def pendientes(self):
        """Cuántas esperan a una persona. Las que ya no valen, porque cambió lo propuesto, no: se contaban en «Inicio» y en la puerta, y al ir a decidirlas no estaban."""
        if not self._pendientes():
            return 0
        return sum(p.get("sigue_igual", False) for p in self.ver("pendiente"))

    def _pendientes(self):
        with self.b._db() as db:
            return db.execute(
                "SELECT COUNT(*) FROM propuestas WHERE estado = 'pendiente'"
            ).fetchone()[0]

    # --- decidir (una persona, en la pantalla) ---

    def _pendiente(self, i):
        with self.b._db() as db:
            r = db.execute("SELECT * FROM propuestas WHERE id = ?", (i,)).fetchone()
        if r is None or r["estado"] != "pendiente":
            raise NoSePuede("Esa propuesta ya no está pendiente.")
        return r

    def _cerrar(self, i, estado, nota="", por=None):
        """`por`: quién decide (la clave del usuario, si el despacho tiene usuarios)."""
        with self.b._db() as db:
            db.execute(
                "UPDATE propuestas SET estado = ?, decidida = CURRENT_TIMESTAMP, decidida_por = ?, nota = ? WHERE id = ? AND estado = 'pendiente'",
                (estado, f"persona:{por}" if por else "persona", str(nota or "")[:500], i),
            )

    def _avisos(self, tipo, objetivo, datos):
        """Lo que hay que mirar antes de aceptar, calculado ahora (las reglas o las otras facturas pueden haber cambiado)."""
        if tipo == "factura_aprobar":
            d, avisos, _ = corregir(datos["datos"], self.b.negocio["nif"])
            return [a["texto"] if isinstance(a, dict) else str(a) for a in avisos] + self.b.repetida(objetivo, d) + self.b.segun_el_papel(objetivo, d)
        if tipo == "memoria":  # los suyos salen del propio texto
            return datos.get("avisos", [])
        if tipo in LIBROS:
            from .propuestas_libros import validar

            return validar(self.b, tipo, {**datos, **(datos.get("fila") or {})})[2]
        if tipo == "banco_unir" and datos["con_diferencia"]:
            return ["Las facturas no suman lo mismo que el cargo."]
        if tipo == "banco_entrada" and datos.get("con_diferencia"):
            return ["Las facturas no suman lo que ha entrado: se reparte de la más antigua a la más nueva, y lo que falte sigue por cobrar."]
        if tipo == "banco_entrada" and datos.get("sin_decir"):
            return ["No dice qué facturas cobra: las de ese cliente seguirán por cobrar."]
        return []

    def aceptar(self, i, con_avisos=False, por=None, antes=None):
        """Aplica la propuesta. Devuelve {"hecho": True} o {"avisos": [...]} si hay algo que mirar y no se ha dicho que se acepta igual.
        Si lo propuesto ha cambiado desde entonces, la deja caducada y lanza NoSePuede. `antes`: lo que hay que hacer justo antes de
        aplicarla y solo si se va a aplicar (la copia de los datos que hace la pantalla)."""
        with self._de_una_en_una():  # dos clics seguidos, dos pestañas o dos programas no la aplican dos veces
            return self._aceptar(i, con_avisos, por, antes)

    def _aceptar(self, i, con_avisos, por, antes):
        r = self._pendiente(i)
        datos = json.loads(r["datos"])
        igual, avisos = self._como_esta(r, datos)
        if not igual:
            self._cerrar(i, "caducada", "lo propuesto cambió antes de decidirlo", por)
            raise NoSePuede(
                "Lo propuesto ha cambiado desde que se propuso (alguien lo decidió o cambió): la propuesta queda caducada."
            )
        if avisos and not con_avisos:
            return {"avisos": avisos}
        if antes:
            antes()
        if r["tipo"] in LIBROS:
            from .propuestas_libros import aplicar

            try:
                aplicar(self.b, r["tipo"], datos)
            except Invalida as e:
                raise NoSePuede(str(e)) from None
        elif r["tipo"] == "factura_aprobar":
            self.b.decidir(r["objetivo"], "aprobada", corregir(datos["datos"], self.b.negocio["nif"])[0])
        elif r["tipo"] == "factura_apartar":
            self.b.decidir(r["objetivo"], "apartada")
        elif r["tipo"] == "banco_unir":
            if not Banco(self.b).unir(
                int(r["objetivo"]),
                [f["id"] for f in datos["facturas"]],
                con_diferencia=con_avisos,
            ):
                return {"avisos": ["Las facturas no suman lo mismo que el cargo."]}
        elif r["tipo"] == "banco_entrada" and datos.get("cobra"):
            if not Banco(self.b).cobrar(int(r["objetivo"]), [f["id"] for f in datos["cobra"]], con_diferencia=con_avisos):
                return {"avisos": ["Las facturas no suman lo que ha entrado."]}
        elif r["tipo"] == "banco_entrada":
            Banco(self.b).entrada(int(r["objetivo"]), datos["clase"])
        else:
            try:
                Banco(self.b).no_lleva(int(r["objetivo"]), datos["gasto"])
            except NoEsGasto as e:
                raise NoSePuede(str(e)) from None
        self._cerrar(i, "aceptada", por=por)
        return {"hecho": True}

    def rechazar(self, i, nota="", por=None):
        with self._de_una_en_una():  # no mientras se está aplicando: quedaría hecha y «rechazada»
            self._pendiente(i)
            self._cerrar(i, "rechazada", nota, por)
