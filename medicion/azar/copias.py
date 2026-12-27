"""Copias y vuelta atrás con negocios al azar: se hace una copia, se cambia de todo y se vuelve. Todo tiene que quedar como estaba, salvo lo que no se
puede deshacer (lo emitido y lo enviado: `copias.INTOCABLES` y `copias.PROPIOS`), y deshacer la vuelta tiene que dejarlo como estaba antes de volver.
La entrega de los datos lleva cada fila de cada tabla."""

import csv
import io
import json
import random
import re
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing

from .comun import cif, fallo
from .mundo import AÑO, Mundo
from .negocios import Visto

EXTRACTO = b"Fecha;Concepto;Importe;Saldo\n05/01/2026;LUZ;-10,00;990,00\n09/01/2026;ABONO TPV;300,00;1.290,00\n"
CLIENTE = {"nombre": "Hotel Ficticio SL", "nif": cif("B", 31001), "direccion": "Calle Falsa 3, 08001 Barcelona"}


def foto(b, con_lo_emitido=False):
    """Todo lo que hay guardado de un cliente: {tabla o fichero: lo que lleva}."""
    from facturas import copias

    with closing(sqlite3.connect(b.datos / "facturas.db")) as db:
        tablas = [t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'") if not t.startswith("sqlite_") and (con_lo_emitido or t not in copias.INTOCABLES)]
        sale = {t: filas for t in tablas if (filas := sorted(map(repr, db.execute(f'SELECT * FROM "{t}"'))))}
    # el número de versión no vuelve al de entonces: si no, una ventana que seguía abierta guardaría encima (`copias._con_otra_version`)
    return sale | {f.name: {k: v for k, v in x.items() if k != "version"} if isinstance(x := json.loads(f.read_text()), dict) else x
                   for f in b.datos.glob("*.json") if f.name not in copias.PROPIOS}


def recibos(b):
    """{compra: si está anulado} de los recibos hechos a agricultores: no vuelven atrás, y sus compras van con ellos."""
    from facturas import agrarios

    with b._db() as db:
        return {x["factura"]: x["anulado"] for x in agrarios._todos(db)}


def sin_las_de(foto, compras):
    return foto | {"facturas": [x for x in foto.get("facturas", []) if not any(repr(i) in x for i in compras)]}


def sobran(b):
    """Las compras de recibos anulados que alguien ha vuelto a aprobar. El programa avisa de que las aparte, y al volver a una copia las aparta él."""
    with b._db() as db:
        return {r["id"] for r in db.execute("SELECT id FROM facturas WHERE estado != 'apartada'")} & {i for i, anulado in recibos(b).items() if anulado}


def distinto(antes, ahora):
    return [f"{k}: {str(antes.get(k))[:150]} → {str(ahora.get(k))[:150]}" for k in sorted({*antes, *ahora}) if antes.get(k) != ahora.get(k)]


class Cambios:
    """Lo que se le hace a un negocio entre la copia y la vuelta."""

    def __init__(self, m, carpeta):
        from facturas.banco import Banco

        self.m, self.b, self.r, self.d, self.banco = m, m.b, m.r, carpeta, Banco(m.b)

    def decidir_una_factura(self):
        x = self.r.choice(self.b.todas())
        self.b.decidir(x["id"], "apartada") if x["estado"] == "aprobada" else self.b.decidir(x["id"], "aprobada", json.loads(json.dumps(x["datos"])))

    def escribir(self):
        t = self.r.randrange(1, 5)
        self.m.venta(t)
        self.m.compra(t)
        self.m.guarda()

    def presentar(self):
        from facturas import cuentas

        if hechos := self.b.cierres.get(AÑO):
            cuentas.deshacer_presentado(self.b, AÑO, max(hechos))
        else:
            cuentas.presentar(self.b, AÑO, self.r.randrange(1, 5))

    def presentar_aparte(self):
        from facturas import cuentas

        cuentas.presentar_aparte(self.b, AÑO, [self.r.choice(["347", "190", "349 01"])])

    def meter_un_extracto(self):
        r = self.r
        linea = f"{r.randrange(10, 28)}/0{r.randrange(2, 9)}/{AÑO};COSA {r.random()};-10,00;{r.randrange(100, 999)},00\n"
        self.banco.meter(f"mas-{r.random()}.csv", ("Fecha;Concepto;Importe;Saldo\n" + linea).encode(), misma=True)

    def quitar_un_extracto(self):
        if hay := self.banco.ver()["extractos"]:
            self.banco.quitar(hay[0]["id"])

    def emitir(self):
        self.m.emite(4)

    def apuntar_fondos(self):
        from datetime import date

        self.m.fondos(date(AÑO, 12, 30))

    def hacer_un_recibo(self):
        self.m.recibos(4)

    def anular_un_recibo(self):
        from facturas import agrarios

        vivos = [x["numserie"] for x in agrarios.ver(self.b)["filas"] if not x["anulado"]]
        agrarios.anular(self.b, self.r.choice(vivos))

    def cambiar_el_nombre(self):
        self.b.negocio = {**self.b.negocio, "nombre": f"Otro nombre {self.r.random()}"}

    def hacer_un_presupuesto(self):
        from facturas.presupuestos import Presupuestos

        Presupuestos(self.b).crear({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "a", "precio": "10", "tipo": 21}]})

    def quitar_los_bienes(self):
        from facturas import cuentas

        cuentas.guardar_bienes(self.b, self.b.bienes["version"], [])

    def entregar(self):
        from facturas import conservar

        conservar.entregar(self.b, self.d / f"otra-{self.r.random()}.zip")


def revisar(semilla, carpeta, solo=(), clase=None):
    from facturas import agrarios, conservar, copias
    from facturas.emitir import Emision

    m, mal, notas = Mundo(semilla, carpeta / "carpeta", clase=clase), [], Counter()
    m.crear()
    m.declara()
    b, m.r = m.b, random.Random(semilla * 7 + 1)
    c = Cambios(m, carpeta)
    if m.r.random() < .7:
        c.banco.meter("enero.csv", EXTRACTO)
    antes, numeros, de_antes = foto(b), Visto(m).numeros(), recibos(b)
    copia = copias.hacer(b, "prueba")
    cosas = [k for k in vars(Cambios) if not k.startswith("_")]
    for k in m.r.choices(cosas, k=m.r.randrange(3, 10)):
        try:
            getattr(c, k)()
            notas[k] += 1
        except Exception as e:  # lo que el programa no deja hacer con este negocio (emitir otra vez el mismo número, presentar lo presentado…)
            notas[f"{k}, no: {str(e)[:80]}"] += 1
    medio, de_mas = foto(b, True), sobran(b)
    otra = copias.volver(b, copia)
    movidos = {i for i, anulado in recibos(b).items() if de_antes.get(i, "nuevo") != anulado}
    mal += [("al volver a la copia", x) for x in distinto(sin_las_de(antes, movidos), sin_las_de(foto(b), movidos))]
    mal += [("al volver, recibos", f"{x['numserie']}: {x['aviso']}") for x in agrarios.ver(b)["filas"] if x["aviso"]]
    if roto := Emision(b).comprobar_cadena():
        mal.append(("cadena VERI*FACTU", roto))
    if not movidos and not {"emitir", "apuntar_fondos"} & {*notas}:
        try:
            mal += [("al volver, otras cuentas", f"{k}: {numeros.get(k)} → {v}") for k, v in Visto(m).numeros().items() if abs(v - numeros.get(k, 0)) > .001]
        except Exception as e:
            mal.append(("al volver, sin cuentas", fallo(e)))
    copias.volver(b, otra)
    mal += [("al deshacer la vuelta", x) for x in distinto(sin_las_de(medio, de_mas), sin_las_de(foto(b, True), de_mas))]
    conservar.entregar(b, entrega := carpeta / "entrega.zip")
    with zipfile.ZipFile(entrega) as z:
        for tabla, filas in ((k, x) for k, x in medio.items() if not k.endswith(".json")):
            suyo = next((n for n in z.namelist() if re.search(rf"(^|/){tabla}\.csv$", n)), None)
            hay = suyo and sum(1 for _ in csv.reader(io.StringIO(z.read(suyo).decode("utf-8-sig")), delimiter=";")) - 1
            if hay != len(filas):
                mal.append(("entrega", f"{tabla}: {len(filas)} filas y en el ZIP {hay}"))
    return m.clase, mal, notas
