"""El almacén: artículos (para elegirlos al emitir y llevar sus existencias), entradas y salidas, valor a precio medio ponderado y las
existencias al cierre de cada año, que van a la contabilidad (cuentas 300 y 610) y a la renta (casillas 0177 y 0182).

- Artículo: código, nombre, precio de venta sin IVA, IVA, mínimo y si se lleva su stock.
- Entradas: las compras (fecha, artículo, cantidad y coste sin IVA por unidad), escritas a mano o desde una factura recibida; también
  el inventario inicial y los ajustes por recuento (cantidad negativa: mermas, roturas).
- Salidas: las ventas emitidas con el programa cuyas líneas llevan el código del artículo (no se guardan aparte: salen de lo emitido).
- Valor: precio medio ponderado de cada artículo (cada entrada recalcula el coste medio; las salidas salen a ese coste).
- Existencias al cierre: las del almacén o, si se escribe en «Datos del año» lo contado a 31 de diciembre, eso (manda lo escrito).

Tablas `almacen_articulos` y `almacen_movimientos` (se pueden cambiar y entran en las copias)."""

import re
from datetime import date, timedelta

from .a_la_vez import corta, sigue_igual
from .comprobar import fecha_escrita
from .importes import cantidad, coma

IVA = {"21", "10", "4", "0:E1", "0:E2", "0:E3", "0:E4", "0:E5", "0:E6", "0:N1", "0:N2", "0:S2"}


class NoSe(ValueError):
    """Lo que no se puede hacer, dicho para una persona."""


def preparar_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS almacen_articulos (codigo TEXT PRIMARY KEY, nombre TEXT, precio REAL, iva TEXT, minimo REAL,
        stock INTEGER, activo INTEGER)""")
    db.execute("""CREATE TABLE IF NOT EXISTS almacen_movimientos (n INTEGER PRIMARY KEY, fecha TEXT, codigo TEXT, cantidad REAL, coste REAL,
        clase TEXT, nota TEXT, factura TEXT)""")


def _num(v, que, falta=None, positivo=False):
    if v in (None, ""):
        if falta is None:
            raise NoSe(f"Falta {que}.")
        return falta
    n = cantidad(v, 8)  # unidades y costes, con sus decimales (0,125 kg; 1,459 €/l)
    if n is None:
        raise NoSe(f"«{v}» no es un número ({que}).")
    if positivo and n <= 0:
        raise NoSe(f"{que[0].upper()}{que[1:]} tiene que ser más que cero.")
    return float(n)


def _codigo(c):
    c = str(c or "").strip().upper()[:30]
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._/-]*", c):
        raise NoSe(
            "El código del artículo: letras, cifras, puntos, guiones o barras, sin espacios."
        )
    return c


def _fecha(f):
    from .comprobar import fecha_iso

    if not (dia := fecha_iso(f)):
        raise NoSe("La fecha no se entiende: escríbela como 10/05/2026.")
    return dia


class Almacen:
    def __init__(self, bandeja):
        self.b = bandeja
        with bandeja._db() as db:
            preparar_db(db)

    # ------------------------------------------------------------------------------------------------- artículos
    def articulos(self, todos=False):
        with self.b._db() as db:
            filas = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM almacen_articulos ORDER BY nombre COLLATE NOCASE, codigo"
                )
            ]
        for r in filas:
            r["marca"] = corta(r)
            r["stock"], r["activo"] = bool(r["stock"]), bool(r["activo"])
        return filas if todos else [r for r in filas if r["activo"]]

    def poner(self, crudo, viejo=None, visto=None):
        """Crea o cambia un artículo. `viejo`: el código que tenía el que se cambia (ponerle otro, solo si aún no tiene movimientos ni ventas). Sin él es uno nuevo, y su código
        no puede ser el de otro: lo sustituía sin decirlo, y sus unidades y su coste pasaban a ser del nuevo. `visto`: su «marca» en la página (`a_la_vez.sigue_igual`)."""
        codigo = _codigo(crudo.get("codigo"))
        nombre = str(crudo.get("nombre") or "").strip()[:200]
        if not nombre:
            raise NoSe("Falta el nombre del artículo.")
        iva = str(crudo.get("iva") or "21").strip()
        if iva not in IVA:
            raise NoSe("El IVA del artículo: 21, 10, 4 o 0 con su causa (como «0:E1»).")
        fila = (
            codigo,
            nombre,
            _num(crudo.get("precio"), "el precio", 0.0),
            iva,
            _num(crudo.get("minimo"), "el mínimo", 0.0),
            int(bool(crudo.get("stock", True))),
            int(bool(crudo.get("activo", True))),
        )
        viejo = _codigo(viejo) if viejo else None
        with self.b._db() as db:
            usado = viejo and viejo != codigo and self._usado(db, viejo)
            db.execute("BEGIN IMMEDIATE")  # lo que se mira no cambia antes de guardarlo; si algo no vale, se cierra sin haber tocado nada
            if viejo and (era := db.execute("SELECT * FROM almacen_articulos WHERE codigo = ?", (viejo,)).fetchone()):
                sigue_igual(visto, corta(dict(era)), f"El artículo «{era['nombre']}»")
            if not viejo and (ya := db.execute("SELECT nombre, activo FROM almacen_articulos WHERE codigo = ?", (codigo,)).fetchone()):
                raise NoSe(f"Ya hay un artículo con el código {codigo}: «{ya['nombre']}»" + ("" if ya["activo"] else ", que ya no se usa") + ". Para cambiarlo, pulsa «Cambiar» en la "
                           "lista; si es otro, ponle otro código.")
            if viejo and viejo != codigo:
                if usado:
                    raise NoSe(
                        "Ese artículo ya tiene entradas o ventas: no se le cambia el código (crea otro y deja este sin activar)."
                    )
                if db.execute(
                    "SELECT 1 FROM almacen_articulos WHERE codigo = ?", (codigo,)
                ).fetchone():
                    raise NoSe(f"Ya hay un artículo con el código {codigo}.")
                db.execute("DELETE FROM almacen_articulos WHERE codigo = ?", (viejo,))
            db.execute(
                "INSERT OR REPLACE INTO almacen_articulos (codigo, nombre, precio, iva, minimo, stock, activo) VALUES (?,?,?,?,?,?,?)",
                fila,
            )
            db.execute("COMMIT")
        return codigo

    def _usado(self, db, codigo):
        if db.execute(
            "SELECT 1 FROM almacen_movimientos WHERE codigo = ?", (codigo,)
        ).fetchone():
            return True
        return any(
            codigo in {l.get("codigo") for l in f["lineas"]} for f in self._emitidas()
        )

    def quitar(self, codigo):
        """Lo borra si no tiene entradas ni ventas; si las tiene, lo deja sin activar (no sale para elegir, pero su historia queda)."""
        codigo = _codigo(codigo)
        with self.b._db() as db:
            if self._usado(db, codigo):
                db.execute(
                    "UPDATE almacen_articulos SET activo = 0 WHERE codigo = ?", (codigo,)
                )
                return "desactivado"
            db.execute("DELETE FROM almacen_articulos WHERE codigo = ?", (codigo,))
            return "borrado"

    # ------------------------------------------------------------------------------------------------- entradas
    def entrada(self, crudo, hoy=None):
        """Una compra, el inventario inicial o un ajuste: {fecha, codigo, cantidad, coste (por unidad, sin IVA), clase, nota, factura}. `hoy`: si se da, no se admite nada
        de un día que no ha llegado (un año mal escrito se guardaba, no salía en ningún sitio y sumaba solo al llegar ese día)."""
        codigo = _codigo(crudo.get("codigo"))
        clase = crudo.get("clase") or "compra"
        if clase not in ("compra", "inicial", "ajuste"):
            raise NoSe("Una entrada es una compra, el inventario inicial o un ajuste.")
        n = _num(crudo.get("cantidad"), "la cantidad")
        if clase != "ajuste" and n <= 0:
            raise NoSe(
                "La cantidad tiene que ser más que cero (para quitar mercancía, un ajuste en negativo)."
            )
        if not n:
            raise NoSe("La cantidad no puede ser cero.")
        coste = _num(
            crudo.get("coste"),
            "el coste por unidad",
            0.0 if clase == "ajuste" else None,
        )
        if coste < 0:
            raise NoSe("El coste no puede ser negativo.")
        fecha = _fecha(crudo.get("fecha"))
        if hoy and fecha > (hoy + timedelta(days=clase == "inicial")).isoformat():  # lo contado el 31 de diciembre es el inventario inicial del 1 de enero
            raise NoSe(f"El {fecha_escrita(fecha)} todavía no ha llegado: mira si el año está bien.")
        with self.b._db() as db:
            if not db.execute(
                "SELECT 1 FROM almacen_articulos WHERE codigo = ?", (codigo,)
            ).fetchone():
                raise NoSe(f"No hay ningún artículo {codigo}: créalo antes.")
            return db.execute(
                "INSERT INTO almacen_movimientos (fecha, codigo, cantidad, coste, clase, nota, factura) VALUES (?,?,?,?,?,?,?)",
                (
                    fecha,
                    codigo,
                    n,
                    coste,
                    clase,
                    str(crudo.get("nota") or "")[:200],
                    str(crudo.get("factura") or "")[:40],
                ),
            ).lastrowid

    def borrar_entrada(self, n):
        with self.b._db() as db:
            if not db.execute(
                "DELETE FROM almacen_movimientos WHERE n = ?", (int(n),)
            ).rowcount:
                raise NoSe("Esa entrada no existe.")

    # ------------------------------------------------------------------------------------------------- existencias
    def _emitidas(self):
        from .emitir import Emision

        return [f for f in Emision(self.b).todas() if not f["anulada"]]

    def movimientos(self, hasta=None):
        """[{fecha, codigo, cantidad (+ entra, − sale), coste (de las entradas), clase, nota, origen}] en orden, hasta esa fecha incluida.
        Las ventas salen de las facturas emitidas con el programa (sus líneas con código); una rectificativa en negativo devuelve."""
        with self.b._db() as db:
            filas = [
                dict(r) | {"origen": r["factura"] or ""}
                for r in db.execute("SELECT * FROM almacen_movimientos")
            ]
        for f in self._emitidas():
            for l in f["lineas"]:
                # en una rectificativa solo mueve lo devuelto, escrito en cantidad negativa; una corrección de precio (cantidad positiva y
                # precio negativo) no toca las existencias
                if l.get("codigo") and (not f["tipo"].startswith("R") or l["cantidad"] < 0):
                    filas.append(
                        {
                            "n": None,
                            "fecha": f.get("fecha_operacion") or f["fecha"],
                            "codigo": l["codigo"],
                            "cantidad": -l["cantidad"],
                            "coste": None,
                            "clase": "venta",
                            "nota": l["concepto"],
                            "origen": f["numserie"],
                        }
                    )
        if hasta:  # el inventario inicial del día siguiente es lo que había al cerrar (el del 1 de enero es el del 31 de diciembre)
            manana = (date.fromisoformat(hasta) + timedelta(days=1)).isoformat()
            filas = [x for x in filas if x["fecha"] <= hasta or (x["clase"] == "inicial" and x["fecha"] == manana)]
        orden = {"inicial": 0, "compra": 1, "ajuste": 2, "venta": 3}
        return sorted(filas, key=lambda x: (x["fecha"], orden[x["clase"]], x["n"] or 0))

    def existencias(self, hasta=None):
        """{codigo: {nombre, unidades, coste_medio, valor, minimo, bajo, negativo}} de los artículos que llevan stock, a esa fecha."""
        arts = {a["codigo"]: a for a in self.articulos(todos=True) if a["stock"]}
        st = {
            c: {
                "nombre": a["nombre"],
                "unidades": 0.0,
                "coste_medio": 0.0,
                "valor": 0.0,
                "minimo": a["minimo"],
                "activo": a["activo"],
            }
            for c, a in arts.items()
        }
        for m in self.movimientos(hasta):
            x = st.get(m["codigo"])
            if x is None:
                continue
            if m["clase"] == "inicial":  # un recuento: lo que hay ese día es eso (no se suma a lo de antes)
                x["unidades"], x["coste_medio"] = m["cantidad"], m["coste"]
            elif m["clase"] == "compra" or (m["clase"] == "ajuste" and m["cantidad"] > 0 and m["coste"]):
                nuevo = x["unidades"] + m["cantidad"]
                if x["unidades"] <= 0:  # sin existencias (o vendido de más): lo que queda vale lo que costó la compra
                    x["coste_medio"] = m["coste"]
                elif nuevo > 0:  # precio medio ponderado: (lo que había a su coste + lo que entra a su coste) / unidades
                    x["coste_medio"] = (x["unidades"] * x["coste_medio"] + m["cantidad"] * m["coste"]) / nuevo
                x["unidades"] = nuevo
            else:  # ventas y ajustes sin coste: salen (o vuelven) al coste medio
                x["unidades"] += m["cantidad"]
        for x in st.values():
            x["unidades"] = round(x["unidades"], 3)
            # el valor, con el coste medio entero: redondeado antes a cuatro decimales, con muchas unidades de poco precio se iban euros
            x["valor"] = round(max(0, x["unidades"]) * x["coste_medio"], 2)
            x["coste_medio"] = round(x["coste_medio"], 4)
            x["negativo"] = x["unidades"] < 0
            x["bajo"] = (
                x["activo"] and x["minimo"] > 0 and 0 <= x["unidades"] <= x["minimo"]
            )
        return st

    def valor(self, hasta):
        return round(sum(x["valor"] for x in self.existencias(hasta).values()), 2)

    def cierre(self, año):
        """(existencias finales del año, de dónde salen) a 31 de diciembre: lo escrito en «Datos del año» o, si no, el almacén; None si no
        hay ni lo uno ni lo otro (sin existencias que llevar)."""
        escrito = str(
            self.b.hoja(año)["datos"].get("existencias_finales", "") or ""
        ).strip()
        if escrito:
            n = cantidad(escrito)
            if n is not None:
                return round(n, 2), "escritas en «Datos del año»"
        hasta = f"{año}-12-31"
        # del almacén solo si se llevaba ese año (algo apuntado o vendido hasta su 31 de diciembre, o su recuento del 1 de enero siguiente)
        if any(a["stock"] for a in self.articulos(todos=True)) and self.movimientos(hasta):
            return self.valor(hasta), "del almacén, a precio medio"
        return None, ""

    def variacion(self, año):
        """{inicial, final, variacion (final − inicial), de, de_inicial} del año, o None si no se llevan existencias."""
        final, de = self.cierre(año)
        if final is None:
            return None
        if de.startswith("del almacén") and not any(m["fecha"][:4] == str(año) for m in self.movimientos(f"{año}-12-31")):
            return None  # el almacén empieza con el recuento del 1 de enero siguiente: ese año no se llevaba, no hay variación
        inicial, de_ini = self.cierre(año - 1)
        return {
            "inicial": inicial or 0.0,
            "final": final,
            "variacion": round(final - (inicial or 0.0), 2),
            "de": de,
            "de_inicial": de_ini or "sin existencias el año anterior",
        }

    def avisos(self, hoy=None):
        hoy = (hoy or date.today()).isoformat()
        st = self.existencias(hoy)
        sale = [
            f"Almacén: {x['nombre']} se ha vendido más de lo que entró ({coma(x['unidades'])} unidades): falta apuntar una compra o el "
            "inventario inicial."
            for x in st.values()
            if x["negativo"]
        ]
        bajos = [x["nombre"] for x in st.values() if x["bajo"]]
        if bajos:
            sale.append(
                "Almacén: en el mínimo o por debajo: "
                + ", ".join(bajos[:8])
                + ("…" if len(bajos) > 8 else "")
                + "."
            )
        return sale

    def para_emitir(self):
        """Los artículos activos para elegirlos al hacer una factura: {codigo, nombre, precio, tipo, causa}."""
        sale = []
        for a in self.articulos():
            tipo, _, causa = a["iva"].partition(":")
            sale.append(
                {
                    "codigo": a["codigo"],
                    "nombre": a["nombre"],
                    "precio": a["precio"],
                    "tipo": tipo,
                    **({"causa": causa} if causa else {}),
                }
            )
        return sale


def resumen_json(a, hoy=None):
    """Para la pantalla «Almacén». En los movimientos van también los de un día que no ha llegado («aun_no»), que no cuentan: si no se ven, no se pueden borrar."""
    hoy = (hoy or date.today()).isoformat()
    return {
        "articulos": a.articulos(todos=True),
        "existencias": a.existencias(hoy),
        "movimientos": [m | {"aun_no": True} if m["fecha"] > hoy else m for m in a.movimientos()[-200:][::-1]],
        "valor": a.valor(hoy),
        "avisos": a.avisos(),
    }

