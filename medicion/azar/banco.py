"""Los extractos del banco de un negocio inventado: lo que pagó y cobró de verdad, escrito como lo da cada banco (Norma 43, camt.053, Excel, CSV o la
tabla en HTML), en trozos que se pisan, en cualquier orden, con o sin el número de la cuenta y el saldo. No puede faltar ni sobrar ningún movimiento, lo
que pasa solo tiene que ser lo que era, el saldo es el del banco, y quitar un extracto y volver a meterlo deja lo mismo."""

import csv
import html
import io
import random
import unicodedata
from collections import Counter
from datetime import date, timedelta

from .comun import fallo
from .mundo import AÑO, Mundo

IBAN = {"A": "ES9121000418450200051332", "B": "ES7921000813610123456789"}
FORMAS = ("n43", "camt", "xlsx", "csv", "html")
# otras maneras de decir lo mismo: el importe sin signo con su columna, lo que entra en el Debe (como en una contabilidad), «Cargo» y «Abono» debajo de «Importe», y un mes en cada hoja
RARAS = ("d y h", "cargo o abono", "debe y haber", "dos filas", "hojas")


def llano(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.upper()) if not unicodedata.combining(c))


def cent(x):
    return round(x * 100)


def numero(iban):
    """El número de la cuenta como lo guarda el programa: banco, oficina y cuenta, sin los dígitos de control."""
    return iban[4:12] + iban[14:]


class Bancos:
    """`cuentas`: {letra: movimientos de verdad}, cada uno con «de» (las facturas que paga), «cobra» (la emitida que cobra), «fondo» (la provisión o el
    suplido que es) o «clase» (lo demás)."""

    def __init__(self, semilla, carpeta, clase=None):
        self.m = Mundo(semilla, carpeta, clase=clase).crear()
        self.b, self.r = self.m.b, random.Random(semilla * 7919 + 1)
        self.dudas, self.dicho, self.fichero = 0, [], {}
        self.cuentas = {"A": [*self._pagos(), *self._cobros(), *self._lo_demas(), *self._fondos()]}
        self._otra_cuenta()
        self._lo_que_se_anula()
        for l in self.cuentas.values():
            l[:] = [x for x in l if x["importe"]]
            self.r.shuffle(l)
            l.sort(key=lambda x: x["fecha"])
            s = round(self.r.uniform(0, 20000), 2)
            for x in l:
                s = x["saldo"] = round(s + x["importe"], 2)

    # --- lo que pasó de verdad
    def _pagos(self):
        from facturas.aduana import por_pagar

        r, por, sale, self.facturas = self.r, {}, [], {}
        for x in self.b.todas():
            if x["estado"] == "aprobada" and (total := por_pagar(x)):  # el DUA que adelantó la agencia, no: se le paga a ella
                self.facturas[x["id"]] = {"id": x["id"], "total": total} | {k: x["datos"][k] for k in ("emisor", "nif_emisor", "numero_factura", "fecha")}
        for f in self.facturas.values():
            if f["total"] > 0:
                por.setdefault(f["nif_emisor"], []).append(f)
            elif r.random() < .5:
                sale.append({"fecha": f["fecha"], "importe": -f["total"], "texto": f"ABONO {llano(f['emisor'])}", "de": [f["id"]]})
        for nif, suyas in por.items():
            n = llano(suyas[0]["emisor"])
            corto = n[:r.choice([12, 16, 40])]
            como = r.choice([lambda f: f"RECIBO {n}", lambda f: f"TRANSFERENCIA A FAVOR DE {n}", lambda f: f"TRANSF. {n} FRA {f['numero_factura']}", lambda f: f"COMPRA TARJ. 1234XXXX {corto}",
                             lambda f: f"ADEUDO {nif} CORE", lambda f: f"PAGO FACTURA {f['numero_factura']}", lambda f: "TRANSFERENCIA",
                             lambda f: f"{corto} {f['fecha'][8:]}{f['fecha'][5:7]} OPERACION 99{r.randrange(10**6)}"])
            suyas.sort(key=lambda f: f["fecha"])
            while suyas:
                que = r.random()
                juntas = suyas[:r.choice([2, 3]) if que < .1 else 1]
                del suyas[:len(juntas)]
                if .1 < que < .2:
                    continue  # sin pagar
                d = date.fromisoformat(max(f["fecha"] for f in juntas)) + timedelta(days=r.choice([0, 0, 1, 2, 30, r.randrange(-5, 70)]))
                if d.year == AÑO:
                    sale.append({"fecha": d.isoformat(), "importe": -round(sum(f["total"] for f in juntas), 2), "texto": como(juntas[-1]), "de": sorted(f["id"] for f in juntas)})
        return sale

    def _cobros(self):
        from facturas.banco import Banco

        r, sale = self.r, []
        self.emitidas = {f["id"]: f for f in Banco(self.b).emitidas()}
        for f in self.emitidas.values():
            d, n = date.fromisoformat(f["fecha"]) + timedelta(days=r.randrange(0, 60)), llano(f["nombre"])
            if f["falta"] > 0 and r.random() < .8 and d.year == AÑO:
                sale.append({"fecha": d.isoformat(), "importe": f["falta"], "cobra": f["id"], "texto": r.choice([f"TRANSFERENCIA DE {n}", f"ABONO TRANSF {n[:14]}", f"PAGO FRA {f['id']}", "TRANSFERENCIA RECIBIDA"])})
        return sale

    def _lo_demas(self):
        r, sale = self.r, []
        for t in range(1, 13):
            ultimo, un_dia = (date(AÑO + (t == 12), t % 12 + 1, 1) - timedelta(days=1)).isoformat(), lambda t=t: f"{AÑO}-{t:02d}-{r.randrange(1, 28):02d}"
            sale += [{"fecha": ultimo, "importe": -round(r.uniform(200, 320), 2) if r.random() < .3 else -230.15, "texto": "TGSS. COTIZACION 005 R.E.AUTONOMOS", "clase": "G45"},
                     {"fecha": ultimo, "importe": -r.choice([12, 5, 5]), "texto": "COMISION MANTENIMIENTO CUENTA", "clase": "G24"}]
            sale += [{"fecha": un_dia(), "importe": round(r.uniform(20, 900), 2), "clase": "venta", "texto": r.choice(["LIQ TPV COMERCIO 0001", "ABONO TARJETAS 3344", "INGRESO EFECTIVO EN CAJERO", "BIZUM DE MARIA"])}
                     for _ in range(r.randrange(0, 5))]
            if r.random() < .5:
                sale.append({"fecha": un_dia(), "importe": -round(r.uniform(5, 300), 2), "texto": r.choice(["CAJERO 4B", "COMPRA SUPERMERCADO", "RECIBO GIMNASIO", "", "TRANSFERENCIA"]), "clase": ""})
        return sale

    def _fondos(self):
        """Lo que adelantan los clientes y lo que se paga por ellos: casi siempre ese día o al siguiente, con el nombre de alguien o sin él."""
        from facturas import fondos

        r, sale, self.apuntado = random.Random(f"banco {self.m.semilla}"), [], {x["id"]: x for x in fondos.todo(self.b)}
        for x in fondos.esperados(self.b):
            d, n = date.fromisoformat(x["fecha"]) + timedelta(days=r.choice([0, 0, 0, 1, 1, 3, 9, 15])), llano(r.choice(x["nombres"]))
            if r.random() < .85 and d.year == AÑO:
                sale.append({"fecha": d.isoformat(), "importe": x["importe"], "fondo": x["id"], "clase": x["clase"],
                             "texto": r.choice([f"TRANSFERENCIA {'DE' if x['importe'] > 0 else 'A FAVOR DE'} {n}", f"TRANSF {n[:16]}", "TASA MOD 696" if x["importe"] < 0 else "TRANSFERENCIA RECIBIDA"])})
        return sale

    def _otra_cuenta(self):
        """A veces hay otra, con algo que es igual y del mismo día en las dos (la comisión)."""
        r = self.r
        if r.random() < .4:
            self.cuentas["B"] = [{k: x[k] for k in ("fecha", "importe", "texto", "clase")} for x in self.cuentas["A"] if x["texto"].startswith("COMISION") and r.random() < .8]
            self.cuentas["B"] += [{"fecha": f"{AÑO}-{r.randrange(1, 13):02d}-{r.randrange(1, 28):02d}", "importe": round(r.uniform(-500, 700), 2), "texto": r.choice(["TRASPASO PROPIO", "RECIBO GIMNASIO", "LIQ TPV 2"]), "clase": ""}
                                  for _ in range(r.randrange(5, 40))]

    def _lo_que_se_anula(self):
        """El dinero que pasa de una cuenta a la otra, y los recibos que el banco devuelve y vuelve a cobrar."""
        r = random.Random(f"se anula {self.m.semilla}")
        for _ in range(r.randrange(0, 6) if "B" in self.cuentas else 0):
            n, d, (de, a) = round(r.uniform(50, 3000), 2), date(AÑO, r.randrange(1, 13), r.randrange(1, 26)), r.choice([("A", "B"), ("B", "A")])
            self.cuentas[de].append({"fecha": d.isoformat(), "importe": -n, "clase": "traspaso", "texto": r.choice(["TRASPASO PROPIO", "TRASPASO A MI CUENTA", "TRANSFERENCIA PROPIA"])})
            self.cuentas[a].append({"fecha": (d + timedelta(days=r.choice([0, 0, 1, 3]))).isoformat(), "importe": n, "clase": "traspaso", "texto": "TRASPASO PROPIO"})
        for x in [x for x in self.cuentas["A"] if x["importe"] < 0 and x["texto"].startswith("RECIBO ") and x.get("de") and r.random() < .1]:
            antes = date.fromisoformat(x["fecha"]) - timedelta(days=r.randrange(4, 9))
            if antes.year == AÑO:
                self.cuentas["A"] += [{"fecha": antes.isoformat(), "importe": x["importe"], "clase": "devuelto", "texto": x["texto"]},
                                      {"fecha": (antes + timedelta(days=2)).isoformat(), "importe": -x["importe"], "clase": "devuelto", "texto": f"DEVOLUCION {x['texto']}"}]

    # --- cómo lo da el banco
    def trozos(self, k):
        """El año como se descarga: por días seguidos que a veces se pisan, y a veces con el último día a medias."""
        r, l, sale, i = self.r, self.cuentas[k], [], 0
        while i < len(l):
            j, a = min(len(l), i + r.randrange(8, 90)), max(0, i - r.choice([0, 0, 3, 12]))
            if r.random() < .7:  # hasta el final de ese día
                while j < len(l) and l[j]["fecha"] == l[j - 1]["fecha"]:
                    j += 1
            while a and l[a - 1]["fecha"] == l[a]["fecha"]:  # se empieza por el principio de un día
                a -= 1
            sale.append(l[a:j])
            i = j
        return sale

    def escribir(self, k, trozo, forma, con_saldo=True, con_cuenta=True, al_reves=False):
        """(contenido, extensión) de ese trozo. Sin saldo o sin cuenta, solo en las tablas: los otros dos formatos los llevan siempre."""
        iban, antes = IBAN[k], round(trozo[0]["saldo"] - trozo[0]["importe"], 2)
        if forma == "n43":
            return n43(iban, trozo, antes), "txt"
        if forma == "camt":
            return camt(iban, trozo, antes), "xml"
        cabecera = [[f"Cuenta: {' '.join(iban[i:i + 4] for i in range(0, 24, 4))}"], []] if con_cuenta else []
        if forma in RARAS:
            return self._raro(cabecera, trozo[::-1] if al_reves else trozo, forma)
        cabecera.append(["Fecha operación", "Concepto", "Importe"] + ["Saldo"] * con_saldo)
        filas = [[x["fecha"], x["texto"], x["importe"]] + [x["saldo"]] * con_saldo for x in (trozo[::-1] if al_reves else trozo)]
        if forma == "xlsx":
            import openpyxl

            w, s = openpyxl.Workbook(), io.BytesIO()
            for f in [*cabecera, *([date.fromisoformat(f[0]), *f[1:]] for f in filas)]:
                w.active.append(f)
            w.save(s)
            return s.getvalue(), "xlsx"
        filas = [["/".join(reversed(f[0].split("-"))), f[1], *(f"{n:,.2f}".translate(str.maketrans(",.", ".,")) for n in f[2:])] for f in filas]
        if forma == "html":
            celdas = ("".join(f"<td>{html.escape(str(c))}</td>" for c in f) for f in cabecera + filas)
            return ("<html><table>" + "".join(f"<tr>{f}</tr>" for f in celdas) + "</table></html>").encode(), "xls"
        s = io.StringIO()
        csv.writer(s, delimiter=";").writerows(cabecera + filas)
        return s.getvalue().encode(self.r.choice(["utf-8-sig", "cp1252"])), "csv"

    @staticmethod
    def _raro(cabecera, trozo, forma):
        import openpyxl

        if forma in ("d y h", "cargo o abono"):
            sale, entra = ("D", "H") if forma == "d y h" else ("Cargo", "Abono")
            filas = [[x["fecha"], x["texto"], f"{abs(x['importe']):.2f}", sale if x["importe"] < 0 else entra, f"{x['saldo']:.2f}"] for x in trozo]
            s = io.StringIO()
            csv.writer(s, delimiter=";").writerows([*cabecera, ["Fecha", "Concepto", "Importe", "D/H" if forma == "d y h" else "Tipo", "Saldo"], *filas])
            return s.getvalue().encode(), "csv"
        if forma == "debe y haber":
            titulos = ["Debe", "Haber"] if len(trozo) > 2 else ["Abono", "Cargo"]  # con dos no se ve que van al revés
            filas = [[x["fecha"], x["texto"], *((f"{x['importe']:.2f}", "") if x["importe"] > 0 else ("", f"{-x['importe']:.2f}")), f"{x['saldo']:.2f}"] for x in trozo]
            s = io.StringIO()
            csv.writer(s, delimiter=";").writerows([*cabecera, ["Fecha", "Concepto", *titulos, "Saldo"], *filas])
            return s.getvalue().encode(), "csv"
        w, s = openpyxl.Workbook(), io.BytesIO()
        w.remove(w.active)
        fila = lambda x: [date.fromisoformat(x["fecha"]), date.fromisoformat(x["fecha"]), x["texto"], *((abs(x["importe"]), None) if x["importe"] < 0 else (None, x["importe"])), x["saldo"]]
        for mes in dict.fromkeys(x["fecha"][:7] if forma == "hojas" else "" for x in trozo):
            h = w.create_sheet(mes or "Movimientos")
            for f in [*cabecera, ["Fecha", None, "Concepto", "Importe", None, "Saldo"], ["Operación", "Valor", None, "Cargo", "Abono", None],
                      *(fila(x) for x in trozo if x["fecha"].startswith(mes))]:
                h.append(f)
        w.save(s)
        return s.getvalue(), "xlsx"

    def meter(self, banco, k, trozo, **como):
        """Mete un trozo y contesta, si pregunta de qué cuenta es, como quien lo sabe."""
        from facturas.banco import Duda

        crudo, ext = self.escribir(k, trozo, **como)
        nombre = f"{k}{self.r.randrange(10**6)}.{ext}"
        self.fichero[nombre] = trozo
        try:
            return banco.meter(nombre, crudo)
        except Duda as e:
            self.dudas += 1
            self.dicho.append(f"{nombre}: {e}")
            with banco.b._db() as db:  # el nombre de los ficheros de cada cuenta dice cuál es de verdad
                de = {c: {x["fichero"][0] for x in db.execute("SELECT fichero FROM extractos WHERE cuenta = ?", (c,))} for c, _ in e.cuentas}
            buena = next((c for c, letras in de.items() if letras == {k}), None)
            return banco.meter(nombre, crudo, misma=buena if len(e.cuentas) > 1 and buena is not None else buena is not None)


def n43(iban, trozo, antes):
    def dia(f):
        return f[2:4] + f[5:7] + f[8:]

    def signo(n):
        return "1" if n < 0 else "2"
    cuenta, sale, entra = iban[4:12] + iban[14:24], [x for x in trozo if x["importe"] < 0], [x for x in trozo if x["importe"] > 0]
    s = [f"11{cuenta}{dia(trozo[0]['fecha'])}{dia(trozo[-1]['fecha'])}{signo(antes)}{abs(cent(antes)):014d}9783{'NEGOCIO INVENTADO':<26}   "]
    for x in trozo:
        s.append(f"22    {iban[8:12]}{dia(x['fecha'])}{dia(x['fecha'])}04000{signo(x['importe'])}{abs(cent(x['importe'])):014d}{'0' * 38}")
        s += [f"230{i // 76 + 1}{x['texto'][i:i + 38]:<38}{x['texto'][i + 38:i + 76]:<38}" for i in range(0, len(x["texto"]), 76)]
    fin = trozo[-1]["saldo"]
    s.append(f"33{cuenta}{len(sale):05d}{-sum(cent(x['importe']) for x in sale):014d}{len(entra):05d}{sum(cent(x['importe']) for x in entra):014d}{signo(fin)}{abs(cent(fin)):014d}978    ")
    return "\r\n".join([*s, f"88{'9' * 18}{len(s):06d}{' ' * 54}"]).encode("latin-1")


def camt(iban, trozo, antes):
    def importe(n):
        return f'<Amt Ccy="EUR">{abs(n):.2f}</Amt><CdtDbtInd>{"CRDT" if n >= 0 else "DBIT"}</CdtDbtInd>'
    saldos = "".join(f"<Bal><Tp><CdOrPrtry><Cd>{que}</Cd></CdOrPrtry></Tp>{importe(n)}</Bal>" for que, n in (("OPBD", antes), ("CLBD", trozo[-1]["saldo"])))
    lineas = "".join(f"<Ntry>{importe(x['importe'])}<Sts>BOOK</Sts><BookgDt><Dt>{x['fecha']}</Dt></BookgDt><AddtlNtryInf>{html.escape(x['texto'])}</AddtlNtryInf></Ntry>" for x in trozo)
    return ('<?xml version="1.0" encoding="UTF-8"?><Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
            f"<Acct><Id><IBAN>{iban}</IBAN></Id></Acct>{saldos}{lineas}</Stmt></BkToCstmrStmt></Document>").encode()


def revisar(semilla, carpeta, solo=(), clase=None):
    from facturas.banco import Banco

    w = Bancos(semilla, carpeta / "carpeta", clase)
    banco, notas, mal = Banco(w.b), Counter(), []
    trozos = [(k, t) for k in w.cuentas for t in w.trozos(k)]
    w.r.shuffle(trozos)
    de = {}
    for x in (x for l in w.cuentas.values() for x in l):
        de.setdefault((x["fecha"], cent(x["importe"])), []).append(x)
    for hacer in (todos_los_formatos, ni_falta_ni_sobra, cada_extracto_en_su_cuenta, lo_que_pasa_solo, el_saldo, quitar_y_volver_a_meter, con_la_fecha_valor, decidirlo_todo,
                  la_contabilidad_acaba_como_el_banco, nada_se_rompe):
        try:
            mal += [(hacer.__name__, str(x)) for x in hacer(w, banco, trozos, de, notas) or () if not solo or hacer.__name__ in solo]
        except Exception as e:
            mal.append((f"{hacer.__name__} falla", fallo(e)))
    notas["preguntas"] += w.dudas
    return w.m.clase, mal, notas


def _hay(banco):
    with banco.b._db() as db:
        return Counter((x["fecha"], cent(x["importe"])) for x in db.execute("SELECT fecha, importe FROM movimientos"))


def _cambia(antes, ahora):
    return f"faltan {list((antes - ahora).items())[:4]}, sobran {list((ahora - antes).items())[:4]}"


def todos_los_formatos(w, banco, trozos, de, notas):
    """El mismo trozo dice lo mismo en todos."""
    from facturas import extracto

    t = w.trozos("A")[0]
    debe = sorted((x["fecha"], cent(x["importe"]), cent(x["saldo"])) for x in t)
    for forma, al_reves in ((f, x) for f in FORMAS + RARAS for x in (False, True)):
        c = extracto.leer(w.escribir("A", t, forma, al_reves=al_reves)[0])
        hay = sorted((x["fecha"], cent(x["importe"]), cent(x["saldo"])) for x in c[0]["movimientos"])
        if len(c) != 1 or hay != debe or c[0]["saltadas"] or c[0]["cuenta"] != numero(IBAN["A"]):
            yield f"{forma}: {len(hay)} de {len(debe)}; {[x for x in debe if x not in hay][:3]} {c[0]['cuenta']}"


def ni_falta_ni_sobra(w, banco, trozos, de, notas):
    r = w.r
    siempre = r.choice([None, "n43", "csv", "xlsx"])
    for k, t in trozos:
        con_cuenta = r.random() < .7  # de dos cuentas de las que no se sabe ni el número ni el saldo no hay forma de decir cuál es cada una
        con_saldo = r.random() < .8 or not con_cuenta and "B" in w.cuentas
        w.meter(banco, k, t, forma=siempre or r.choice(FORMAS + RARAS), con_saldo=con_saldo, con_cuenta=con_cuenta, al_reves=r.random() < .5)
    notas["extractos"] += len(trozos)
    if h := banco.huecos():
        yield f"huecos: {h} {w.dicho}"
    if (hay := _hay(banco)) != (debe := Counter({k: len(xs) for k, xs in de.items()})):
        yield f"{_cambia(debe, hay)} {w.dicho[-3:]}"


def cada_extracto_en_su_cuenta(w, banco, trozos, de, notas):
    """Dos cuentas no acaban en una ni una en dos, se sepa sin preguntar o contestando. El nombre de cada fichero dice de cuál es de verdad."""
    cuentas = {}
    for e in banco.ver()["extractos"]:
        cuentas.setdefault(e["cuenta"], set()).add(e["fichero"][0])
    for c, letras in cuentas.items():
        if len(letras) > 1:
            yield f"dos cuentas en «{c}» {w.dicho}"
    for k in w.cuentas:
        if len(donde := [c for c, letras in cuentas.items() if k in letras]) > 1:
            yield f"la {k} en {donde} {w.dicho}"


def lo_que_pasa_solo(w, banco, trozos, de, notas):
    v = banco.ver()
    for m in v["movimientos"]:
        xs = de.get((m["fecha"], cent(m["importe"])), ())
        cosa = f"{m['fecha']} {m['importe']} «{m['texto']}»"
        if xs and m["estado"] == "factura" and not m["persona"]:
            suyas, nif = set(m["facturas"]), lambda ids: {w.facturas[i]["nif_emisor"] for i in ids}
            if any(suyas <= set(x.get("de") or ()) for x in xs):
                notas["pagos que casan solos"] += 1
            elif any(x.get("de") and nif(x["de"]) == nif(suyas) for x in xs):
                notas["pagos que casan con otra igual del mismo proveedor"] += 1
            else:
                yield f"{cosa} con {suyas} y era {[x.get('de') for x in xs]}"
        elif xs and m["estado"] == "entrada" and m.get("cobra"):
            suyas, nif = set(m["cobra"]), lambda ids: {w.emitidas[i]["nif"] for i in ids}
            if any(suyas == {x.get("cobra")} for x in xs):
                notas["cobros que casan solos"] += 1
            elif any(x.get("cobra") and nif([x["cobra"]]) == nif(suyas) for x in xs):
                notas["cobros que casan con otra igual del mismo cliente"] += 1
            else:
                yield f"{cosa} con {suyas} y era {[x.get('cobra') for x in xs]}"
        elif xs and m.get("fondo") and not m["persona"]:
            if any(m["fondo"] == x.get("fondo") for x in xs):
                notas["provisiones y suplidos que casan solos"] += 1
            else:
                yield f"{cosa} con {w.apuntado[m['fondo']]} y era {xs}"
        elif xs and m.get("con"):
            if any(x.get("clase") in ("traspaso", "devuelto") for x in xs):
                notas["traspasos y recibos devueltos que se anulan"] += 1
            else:
                yield f"{cosa} se anula con otro y era {xs}"
        notas["movimientos por mirar"] += m["estado"] == "mirar"
    yield from _lo_que_falta(v)


def _lo_que_falta(v):
    for i, f in v["facturas"].items():
        if f["falta"] * f["total"] < -.01 or abs(f["falta"]) > abs(f["total"]) + .005:
            yield f"de {i} faltan {f['falta']} de {f['total']}"


def el_saldo(w, banco, trozos, de, notas):
    con, hay = {numero(IBAN[k]): l for k, l in w.cuentas.items() if l}, banco.saldos()
    if len(hay) > len(con):
        yield f"cuentas de más: {[x['cuenta'] for x in hay]} {w.dicho}"
    for x in hay:
        ese_dia = [y for y in con.get(x["cuenta"], ()) if y["fecha"] == x["fecha"]]
        if x["cuenta"] in con and cent(x["saldo"]) not in {cent(y["saldo"]) for y in ese_dia}:
            yield f"{x} y es {ese_dia[-1:]}"


def quitar_y_volver_a_meter(w, banco, trozos, de, notas):
    antes, hay = _hay(banco), banco.ver()["extractos"]
    if not hay:
        return
    e = w.r.choice(hay)
    with banco.b._db() as db:
        suyos, = db.execute("SELECT COUNT(*) FROM movimientos WHERE extracto = ?", (e["id"],)).fetchone()
    banco.quitar(e["id"])
    if (faltan := sum((antes - _hay(banco)).values())) > suyos:
        yield f"al quitar {suyos} faltan {faltan}"
    w.meter(banco, e["fichero"][0], w.fichero[e["fichero"]], forma="n43")
    if (ahora := _hay(banco)) != antes:
        yield f"{_cambia(antes, ahora)} {w.dicho[-2:]}"


def con_la_fecha_valor(w, banco, trozos, de, notas):
    """El mismo extracto con cada movimiento unos días después no añade nada."""
    r, (k, trozo) = random.Random(f"valor {w.m.semilla}"), w.r.choice(trozos)
    valor = [x | {"fecha": (date.fromisoformat(x["fecha"]) + timedelta(days=r.randrange(0, 4))).isoformat()} for x in trozo]
    antes = _hay(banco)
    banco.meter("valor.csv", w.escribir(k, valor, "csv")[0], misma=True)
    if (ahora := _hay(banco)) != antes:
        yield f"{_cambia(antes, ahora)}"


def decidirlo_todo(w, banco, trozos, de, notas):
    """Una persona contesta a todo lo que queda, y luego deshace una cosa y la vuelve a decir."""
    from facturas.banco import Banco

    for _ in range(400):
        v = banco.ver()
        x = next((m for m in v["movimientos"] if m["estado"] in ("mirar", "cobro")), None)
        if not x:
            break
        reales = de.get((x["fecha"], cent(x["importe"]))) or [{"texto": ""}]
        real = next((y for y in reales if y["texto"][:10] == x["texto"][:10]), reales[0])
        libres = [i for i in real.get("de") or () if abs(v["facturas"][i]["falta"]) > .005]
        if libres and len(libres) == len(real["de"]):
            if not banco.unir(x["id"], libres):  # alguna ya se la llevó otro cargo igual
                banco.unir(x["id"], libres, True)
        elif real.get("cobra") and v["emitidas"].get(real["cobra"], {}).get("falta", 0) > 0:
            banco.cobrar(x["id"], [real["cobra"]], True)
        elif x["importe"] < 0:
            banco.no_lleva(x["id"], real.get("clase") if real.get("clase") in ("G45", "G24", "suplido", "provision") else "")
        else:
            banco.entrada(x["id"], real["clase"] if real.get("clase") in ("venta", "suplido", "provision") else "otro")
    else:
        yield f"no se acaba nunca: {x}"
    v = banco.ver()
    yield from _lo_que_falta(v)
    if dichos := [m for m in v["movimientos"] if m["estado"] == "factura" and m["persona"]]:
        m = w.r.choice(dichos)
        como = lambda: next(y for y in Banco(w.b).ver()["movimientos"] if y["id"] == m["id"])  # noqa: E731
        banco.deshacer(m["id"])
        if como()["persona"]:
            yield f"deshecho y sigue: {como()}"
        banco.unir(m["id"], list(m["facturas"]), True)
        if sorted(como()["facturas"]) != sorted(m["facturas"]):
            yield f"vuelto a decir y no es lo mismo: {m['facturas']} y {como()['facturas']}"


def la_contabilidad_acaba_como_el_banco(w, banco, trozos, de, notas):
    from facturas import partidas

    try:
        d = partidas.llevar(w.b, AÑO)
    except partidas.NoSeLleva:
        return
    for a in d["asientos"]:
        if abs(round(sum(x["debe"] - x["haber"] for x in a["apuntes"]), 2)) > .001:
            yield f"no cuadra: {a}"
    yield from (str(c) for c in d["comprobaciones"] if not c["cuadra"])
    suya = [x for x in partidas.sumas_y_saldos(d["asientos"]) if x["cuenta"].startswith("572")]
    con = [l for l in w.cuentas.values() if l]
    tiene, acaba = round(sum(x["debe"] - x["haber"] for x in suya), 2), round(sum(l[-1]["saldo"] for l in con), 2)
    if suya and len(banco.saldos()) == len(con) and cent(tiene) != cent(acaba):
        yield f"la 572 acaba con {tiene} y el banco con {acaba}"


def nada_se_rompe(w, banco, trozos, de, notas):
    import json

    from facturas import cobros, para_decidir, resumen, tesoreria

    for f in (tesoreria.prevision, resumen.ver, para_decidir.ver, cobros.ver):
        json.dumps(f(w.b, date(AÑO, 12, 31)), allow_nan=False)
