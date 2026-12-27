"""Facturas inventadas con su texto (cabeceras, albaranes, vencimientos, pies y dibujos distintos) y lo que un lector se equivoca al leerlas: el número
del albarán, la fecha del vencimiento, la base por el total… Mal leída, ninguna tendría que pasar sola; bien leída, tendría que pasar casi siempre."""

import copy
import random
import re
from collections import Counter
from datetime import date, timedelta

from .comun import cif, dni

MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
NOMBRES = ["Distribuciones Garrofa", "Suministros Llobera", "Talleres Montcau", "Bebidas del Ter", "Asesoría Puigmal", "Frutas Cadí", "Carnes Moixeró", "Limpiezas Besora",
           "Papelería Rocacorba", "Electricidad Taga", "Inmuebles Balandrau", "Gestoría Costabona", "Vinos Puigsacalm", "Ferretería Bastiments", "Transportes Noufonts"]
PERSONAS = ["Núria Bosc Terradas", "Pau Rius Camprodon", "Elena Marín Vidal", "Iker Solà Prat", "Marta Ruiz Olivé"]
YO, MI_NIF = "Bar Casa Invent", dni(13)
RECARGO = {21: 5.2, 10: 1.4, 4: .5}
CLASES = {"normal": 30, "varias": 20, "recargo": 6, "retencion": 10, "alquiler": 5, "suplidos": 6, "abono": 5, "abono_pos": 3, "saldo": 5, "descuento": 6, "albaranes": 8}
TITULOS = {"abono": ("FACTURA RECTIFICATIVA", "ABONO N.º", "NOTA DE ABONO"), "abono_pos": ("FACTURA RECTIFICATIVA", "NOTA DE ABONO")}
FECHAS = [lambda f: f"{f:%d/%m/%Y}", lambda f: f"{f:%d/%m/%Y}", lambda f: f"{f:%d-%m-%Y}", lambda f: f"{f:%d.%m.%y}", lambda f: f"{f.day} de {MESES[f.month - 1]} de {f.year}",
          lambda f: f"{f:%d/%m/%y}", lambda f: f"{f.day}-{MESES[f.month - 1][:3]}-{f.year}"]


def r2(x):
    return round(x + (1e-9 if x > 0 else -1e-9), 2)


def escrito(v, miles=True):
    s = f"{abs(v):,.2f}".translate(str.maketrans(",.", "_,")).replace("_", "." if miles else "")
    return ("-" if v < 0 else "") + s


def suma(lineas):
    return r2(sum(l["base"] + l["cuota"] for l in lineas))


class Factura:
    """`bien`: lo que dice de verdad; `texto`: el papel; `errores()`: las lecturas equivocadas que se pueden hacer de ella."""

    def __init__(self, semilla):
        self.r = r = random.Random(semilla)
        persona = r.random() < .25
        self.nombre = r.choice(PERSONAS) if persona else r.choice(NOMBRES) + r.choice([" SL", ", S.L.", " S.A.", " SLU", ""])
        self.nif = dni(r.randrange(20_000_000, 80_000_000)) if persona else cif(r.choice("AB"), r.randrange(10_000, 99_999))
        self.tercero = (r.choice([n for n in NOMBRES if n[:9] not in self.nombre]) + " SA", cif("A", r.randrange(100, 9_999)))
        self.fecha = date(2026, 1, 1) + timedelta(days=r.randrange(500))
        n, f = r.randrange(1, 9_999), self.fecha
        self.numero = r.choice([f"F-{n:04d}", f"{f.year}/{n:05d}", f"A{f:%y}{n:06d}", f"{r.randrange(1, 99):02d} {n:06d}", f"FV{f:%y}-{n}", f"{n}", f"{f:%y%m}{n:05d}", f"F{f.year}-{n:05d}", f"{n}/{f:%y}"])
        self.albaran = r.choice([f"{r.randrange(10_000, 99_999)}", f"AL-{r.randrange(100, 9_999)}", f"{f:%y}/{r.randrange(100, 9_999)}"])
        self.pedido, self.cliente, self.contrato = f"P{r.randrange(1_000, 99_999)}", f"{r.randrange(100, 99_999):06d}", f"{r.randrange(10**8, 10**9)}"
        self.del_albaran, self.vence = f - timedelta(days=r.randrange(1, 40)), f + timedelta(days=r.choice([7, 15, 30, 60, 90]))
        self.clase = r.choices([*CLASES], [*CLASES.values()])[0]
        self.dia = r.choice(FECHAS)
        self.nombra = None
        # otra factura que se nombra en esta: la que rectifica un abono (la ley obliga a decirla) o la que quedó por pagar
        if self.clase.startswith("abono") and r.random() < .75 or self.clase == "saldo" and r.random() < .5:
            otro = re.sub(r"\d+$", lambda m: f"{max(1, int(m[0]) - r.randrange(1, 400)):0{len(m[0])}d}", self.numero)
            self.nombra = (otro if otro != self.numero else f"{otro}1", f - timedelta(days=r.randrange(1, 300)))
            self.numero = "R" * (self.clase != "saldo" and r.random() < .5) + self.numero
        self._cuentas()
        self.texto = "\n".join([*self._cabecera(), *self._conceptos(), *self._pie()])

    def _importe(self):
        r = self.r
        return r2(r.choice([r.uniform(3, 90), r.uniform(20, 900), r.uniform(500, 9_000)]))

    def _cuentas(self):
        r, clase = self.r, self.clase
        tipos = {"varias": lambda: r.sample([21, 10, 4], r.choice([2, 3])), "recargo": lambda: r.sample([21, 10, 4], r.choice([1, 2])), "normal": lambda: [r.choice([21, 21, 10, 4])]}
        self.partes, self.dto, self.bruta, lineas = [], 0, 0, []
        for t in tipos.get(clase, lambda: [21] if clase in ("retencion", "alquiler", "suplidos", "abono_pos") else [r.choice([21, 10])])():
            base = self._importe()
            if clase == "albaranes":
                self.partes = [self._importe() for _ in range(r.randrange(2, 5))]
                base = r2(sum(self.partes))
            elif clase == "descuento":
                self.bruta, self.dto = base, r.choice([2, 5, 10])
                base = r2(base - r2(base * self.dto / 100))
            lineas.append({"tipo": t, "base": base, "cuota": r2(base * t / 100)})
        self.recargos = [(RECARGO[l["tipo"]], r2(l["base"] * RECARGO[l["tipo"]] / 100)) for l in lineas] if clase == "recargo" else []
        self.tanto = {"retencion": r.choice([15, 15, 7]), "alquiler": 19, "suplidos": r.choice([0, 15])}.get(clase, 0)
        retencion, recargo = r2(lineas[0]["base"] * self.tanto / 100), r2(sum(n for _, n in self.recargos))
        self.suplido = r2(r.uniform(5, 200)) if clase == "suplidos" else 0
        lineas += [{"tipo": 0, "base": self.suplido, "cuota": 0}] if self.suplido else []
        if clase.startswith("abono"):
            lineas = [{**l, "base": -l["base"], "cuota": -l["cuota"]} for l in lineas]
        self.anterior = r2(r.uniform(10, 400)) if clase == "saldo" else 0
        self.bien = {"emisor": self.nombre, "nif_emisor": self.nif, "numero_factura": self.numero, "fecha": self.fecha.isoformat(), "iva": lineas, "recargo": recargo,
                     "retencion": retencion, "total": r2(suma(lineas) + recargo - retencion)}
        miles = r.random() < .85
        self.n = (lambda x: escrito(abs(x), miles)) if clase == "abono_pos" else lambda x: escrito(x, miles)  # hay abonos que van en positivo

    def _cabecera(self):
        r = self.r
        l = [self.nombre + " " * r.randrange(8, 40) + r.choice(TITULOS.get(self.clase, ("FACTURA",))),
             r.choice(["C/ Major 12", "Av. del Port, 3", "Pol. Ind. Nord, nave 7"]) + "  17001 Girona",
             f"{r.choice(['NIF', 'CIF', 'N.I.F.:', 'C.I.F.'])} {self.nif}   Tel. 972 {r.randrange(100, 999)} {r.randrange(100, 999)}", ""]
        cliente, como = [f"Cliente: {YO}", "C/ Nova 1, 17002 Girona", f"NIF: {MI_NIF}", ""], r.randrange(3)
        self.vence_abajo = como == 0 and r.random() < .7
        if como == 0:
            l += [f"Factura n.º: {self.numero}", f"Fecha: {self.dia(self.fecha)}", f"N.º de cliente: {self.cliente}", "", *cliente]
        elif como == 1:
            l += [f"{'Número':<18}{'Fecha':<27}{'Cliente':<15}Vencimiento", f"{self.numero:<18}{self.dia(self.fecha):<27}{self.cliente:<15}{self.dia(self.vence)}", "", *cliente]
        else:
            derecha = [f"Nº Factura  {self.numero}", f"Fecha factura  {self.dia(self.fecha)}", f"Fecha vencimiento  {self.dia(self.vence)}", ""]
            l += [a.ljust(50) + b for a, b in zip(cliente, derecha)]
        self.con_albaran = self.clase != "albaranes" and r.random() < .5
        self.con_pedido, self.con_contrato = r.random() < .3, r.random() < .15
        if self.con_albaran:
            l.append(r.choice([f"Albarán {self.albaran} de {self.dia(self.del_albaran)}", f"Albarán n.º {self.albaran}   Fecha albarán {self.dia(self.del_albaran)}"]))
        if self.nombra and self.clase != "saldo":
            n, su_dia = self.nombra[0], self.dia(self.nombra[1])
            l += r.choice([[f"Rectifica la factura {n} de fecha {su_dia}"], [f"Factura rectificada: {n}    Fecha: {su_dia}"], [f"Abono de la factura {n} del {su_dia}"], [f"Factura original n.º {n}, de {su_dia}"],
                           [f"{'Factura rectificada':<27}Fecha", f"{n:<27}{su_dia}"], [f"Motivo: devolución. Anula la fra. {n} ({su_dia})"]])
        return l + [f"Su pedido: {self.pedido}"] * self.con_pedido + [f"Contrato: {self.contrato}"] * self.con_contrato

    def _conceptos(self):
        r, n, l = self.r, self.n, ["", "Concepto                      Cantidad     Precio      Importe"]
        for k, p in enumerate(self.partes):
            l += [f"Albarán {int(re.sub(r'[^0-9]', '', self.albaran)) + k} de {self.dia(self.del_albaran + timedelta(days=k))}",
                  f"  Género variado               1     {n(p)}      {n(p)}", f"  Suma albarán                                {n(p)}"]
        for x in self.bien["iva"] if not self.partes else ():
            b, q = self.bruta or x["base"], r.choice([1, 1, 2, 4])
            if q > 1 and abs(b * 100) % q < .001:
                l.append(f"Material a cuatro      {q}      {n(b / q)}      {n(b)}")
            else:
                que = r.choice(["Género variado", "Servicios del mes", "Material", "Mano de obra"]) if x["tipo"] else "Suplido: tasa pagada en su nombre"
                l.append(f"{que}       1       {n(b)}      {n(b)}")
        if self.dto:
            l += [f"Suma                                      {n(self.bruta)}", f"Dto. {self.dto} %                                 -{n(r2(self.bruta * self.dto / 100))}"]
        return [*l, ""]

    def _pie(self):
        r, n, v, l = self.r, self.n, self.bien, []
        e, con_iva = r.choice([" €", "€", " EUR", ""]), [x for x in v["iva"] if x["tipo"]]
        if r.random() < .5:
            l.append("Base imponible      % IVA      Cuota IVA" + ("     % R.E.    Recargo" if self.recargos else ""))
            for k, x in enumerate(con_iva):
                l.append(f"{n(x['base']):>12}      {x['tipo']},00      {n(x['cuota'])}" + (f"      {escrito(self.recargos[k][0])}      {n(self.recargos[k][1])}" if self.recargos else ""))
        else:
            for k, x in enumerate(con_iva):
                l += [f"Base imponible {x['tipo']} %    {n(x['base'])}{e}", f"IVA {x['tipo']} %    {n(x['cuota'])}{e}"]
                l += [f"Recargo de equivalencia {escrito(self.recargos[k][0])} %   {n(self.recargos[k][1])}{e}"] if self.recargos else []
        l += [f"Suplidos (no sujetos)     {n(self.suplido)}{e}"] if self.suplido else []
        bruto = r2(v["total"] + v["retencion"])
        if v["retencion"]:
            l += r.choice([[f"Total factura     {n(bruto)}{e}", f"Retención IRPF {self.tanto} %    -{n(v['retencion'])}{e}", f"Total a pagar     {n(v['total'])}{e}"],
                           [f"IRPF {self.tanto} %    -{n(v['retencion'])}{e}", f"TOTAL     {n(v['total'])}{e}"],
                           ["Importe bruto     % Ret.     Retención IRPF     Líquido", f"{n(bruto)}      {self.tanto},00      {n(v['retencion'])}      {n(v['total'])}"]])
        elif self.anterior:
            de = r.choice(["Factura pendiente {} de {}", "Pendiente de pago, fra. {} de {}", "Fra. anterior {} de {}"]).format(self.nombra[0], self.dia(self.nombra[1])) if self.nombra else "Saldo anterior"
            l += [f"Total factura     {n(v['total'])}{e}", f"{de}     {n(self.anterior)}{e}", f"Total a pagar     {n(r2(v['total'] + self.anterior))}{e}"]
        else:
            l.append(f"{r.choice(['TOTAL', 'Total factura', 'TOTAL FACTURA', 'Importe total', 'Total €', 'TOTAL A PAGAR'])}     {n(v['total'])}{e}")
        l += [f"Vencimiento: {self.dia(self.vence)}"] if self.vence_abajo else []
        l.append(r.choice(["Forma de pago: recibo domiciliado", "Transferencia a ES91 2100 0418 4502 0005 1332", "Contado"]))
        self.con_tercero = r.random() < .3
        if self.con_tercero:
            l.append(r.choice(["Transporte: {} CIF {}", "Responsable del tratamiento de datos: {}, {}"]).format(*self.tercero))
        return [*l, r.choice(["Inscrita en el Registro Mercantil de Girona, tomo 123, folio 45", "Gracias por su confianza", "Página 1 de 1"])]

    def errores(self):
        """[(qué se lee mal, la lectura)] de los que caben en esta factura."""
        r, v = self.r, self.bien
        iva, con_iva, sale = v["iva"], [x for x in v["iva"] if x["tipo"]], []
        uno, trozos = con_iva[0], re.split(r"[-/ ]", self.numero)

        def mal(que, si=True, **cambios):
            if si:
                sale.append((que, copy.deepcopy(v) | copy.deepcopy(cambios)))

        def otra_cifra(s, i):
            return s[:i] + str((int(s[i]) + r.randrange(1, 9)) % 10) + s[i + 1:]
        mal("número: el del albarán", self.con_albaran, numero_factura=self.albaran)
        mal("número: el del pedido", self.con_pedido, numero_factura=self.pedido)
        mal("número: el del cliente", numero_factura=self.cliente)
        mal("número: el del contrato", self.con_contrato, numero_factura=self.contrato)
        mal("número: solo el final", len(trozos) > 1, numero_factura=trozos[-1])
        mal("número: solo el principio", len(trozos) > 1, numero_factura=trozos[0])
        mal("número: sin la última cifra", len(self.numero) > 2, numero_factura=self.numero[:-1])
        mal("número: una cifra mal", numero_factura=otra_cifra(self.numero, r.choice([i for i, c in enumerate(self.numero) if c.isdigit()])))
        mal("número: vacío", numero_factura="")
        suya, su_fecha = self.nombra or ("", self.fecha)
        mal("número: el de otra factura que nombra", suya, numero_factura=suya)
        mal("fecha: la de otra factura que nombra", suya, fecha=su_fecha.isoformat())
        mal("número y fecha: los de otra factura que nombra", suya, numero_factura=suya, fecha=su_fecha.isoformat())
        mal("fecha: la del vencimiento", fecha=self.vence.isoformat())
        mal("fecha: la del albarán", self.con_albaran, fecha=self.del_albaran.isoformat())
        mal("fecha: día y mes al revés", self.fecha.day <= 12 and self.fecha.day != self.fecha.month, fecha=f"{self.fecha.year}-{self.fecha.day:02d}-{self.fecha.month:02d}")
        mal("fecha: otro año", self.fecha.month != 2, fecha=f"{self.fecha.year - 1}-{self.fecha:%m-%d}")
        mal("fecha: otro día", fecha=(self.fecha + timedelta(days=r.choice([-10, -1, 1, 10, 20]))).isoformat())
        mal("NIF: el del cliente", nif_emisor=MI_NIF)
        mal("NIF: el de otro que sale", self.con_tercero, nif_emisor=self.tercero[1])
        mal("NIF: una cifra mal", nif_emisor=otra_cifra(self.nif, r.randrange(1, 8)))
        mal("NIF: vacío", nif_emisor="")
        mal("proveedor: el cliente", emisor=YO)
        mal("proveedor: vacío", emisor="")
        mal("proveedor: otro que sale", self.con_tercero, emisor=self.tercero[0])
        mal("proveedor y NIF: otro que sale", self.con_tercero, emisor=self.tercero[0], nif_emisor=self.tercero[1])
        mal("total: la base", total=uno["base"])
        mal("total: la cuota", total=uno["cuota"])
        mal("total: con lo anterior", self.anterior, total=r2(v["total"] + self.anterior))
        mal("total: sin los céntimos", v["total"] != int(v["total"]), total=float(int(v["total"])))
        recargo = r2(sum(n for _, n in self.recargos[:-1])) if self.recargos else v["recargo"]
        mal("IVA: falta una línea y el total es el de las otras", len(iva) > 1, iva=iva[:-1], recargo=recargo, total=r2(suma(iva[:-1]) + recargo - v["retencion"]))
        mal("IVA: falta una línea, con su total", len(iva) > 1, iva=iva[:-1])
        mal("IVA: otro tipo", iva=[{**uno, "tipo": {21: 10, 10: 21, 4: 10}[uno["tipo"]]}, *iva[1:]])
        mal("IVA: todo en una línea del 21", len(iva) > 1, iva=[{"tipo": 21, "base": r2(sum(x["base"] for x in iva)), "cuota": r2(sum(x["cuota"] for x in iva))}])
        mal("IVA: sin líneas", iva=[])
        mal("IVA: base y cuota al revés", iva=[{**uno, "base": uno["cuota"], "cuota": uno["base"]}, *iva[1:]])
        mal("IVA: sin IVA, el total de base", iva=[{"tipo": 0, "base": v["total"], "cuota": 0}])
        for que, base, si in (("un albarán en vez de la factura", self.partes and self.partes[0], self.partes), ("antes del descuento", self.bruta, self.dto)):
            linea = {"tipo": uno["tipo"], "base": base, "cuota": r2((base or 0) * uno["tipo"] / 100)}
            mal(que, si, iva=[linea], total=r2(suma([linea]) if si else 0))
            mal(f"{que}, el total sin IVA", self.partes and si, iva=[linea], total=base)
        mal("retención: no leída, el total de antes", v["retencion"], retencion=0, total=r2(v["total"] + v["retencion"]))
        mal("retención: no leída, lo que se paga", v["retencion"], retencion=0)
        mal("retención: el tanto por ciento", v["retencion"], retencion=float(self.tanto))
        mal("retención: el tanto por ciento, y el total de antes", v["retencion"], retencion=float(self.tanto), total=r2(v["total"] + v["retencion"]))
        mal("recargo: no leído", self.recargos, recargo=0)
        mal("recargo: no leído, el total sin él", self.recargos, recargo=0, total=suma(iva))
        al_reves = [{**x, "base": -x["base"], "cuota": -x["cuota"]} for x in iva]
        mal("signo: un abono en positivo" if v["total"] < 0 else "signo: en negativo", iva=al_reves, total=-v["total"])
        mal("signo: de un abono, solo el total", v["total"] < 0, total=-v["total"])
        mal("importes: el punto de los miles por coma", v["total"] > 1000, total=r2(v["total"] / 1000), iva=[{**x, "base": r2(x["base"] / 1000), "cuota": r2(x["cuota"] / 1000)} for x in iva])
        return sale


def igual(a, b):
    """¿Dicen lo mismo dos lecturas? El número y el nombre, como los compara el programa."""
    from facturas.fichas import _nombre
    from facturas.importes import solo_codigo, solo_codigo_nif

    def llano(d):
        return (_nombre(d["emisor"]), solo_codigo_nif(d["nif_emisor"]), solo_codigo(d["numero_factura"]), d["fecha"],
                sorted((l["tipo"], round(l["base"], 2), round(l["cuota"], 2)) for l in d["iva"]), *(round(d[k] or 0, 2) for k in ("recargo", "retencion", "total")))
    return llano(a) == llano(b)


def revisar(semilla, carpeta, solo=(), clase=None):
    """Lo que no cuadra: las que, mal leídas, pasarían solas. En las notas, de cada error, cuántas se arreglan al leer y cuántas quedan mal."""
    from facturas import comprobar, reconocer
    from facturas.cuadrar import arreglar
    from facturas.fichas import Fichas

    f, mal, notas, conocido = Factura(semilla), [], Counter(), Fichas()
    conocido.aprender(f.bien)  # sin su texto: nada se da por preguntado ya
    sin_su_nif = f.texto.replace(f.nif, "")  # lo lleva solo en el logotipo, que no se lee

    def motivos(lectura, fichas=None, texto=f.texto):
        d = arreglar(copy.deepcopy(lectura), texto, MI_NIF)
        d = fichas.completar(d, YO) if fichas else d
        return d, comprobar.motivos(d, texto, MI_NIF, fichas=fichas, propio=YO)
    comprobar.hoy, hoy = (lambda: "2027-12-31"), comprobar.hoy
    try:
        d, m = motivos(f.bien)
        notas["bien leídas"] += 1
        notas["bien leídas que irían a revisión"] += bool(m)
        for x in m:
            notas[f"bien leída, pero ({f.clase}): " + re.sub(r"\d[\d.,]*", "9", x)[:110]] += 1
        if not igual(d, f.bien):
            mal.append(("bien leída y cambiada al arreglarla", f"{f.bien} → {d}"))
        for que, lectura in f.errores():
            if solo and que not in solo or igual(lectura, f.bien):
                continue
            d, m = motivos(lectura)
            if igual(d, f.bien):
                notas["mal leídas y arregladas"] += 1
                continue
            notas["mal leídas"] += 1
            # del que ya se conoce se pregunta menos: se colaba el nombre de otro con su NIF y, si el suyo no se lee, el NIF de otro con su nombre (con los dos de otro, es como uno nuevo)
            for de, d, m in (("", d, m), (", de un proveedor conocido", *motivos(lectura, conocido)),
                             (", de un proveedor conocido con su NIF en el logotipo", *(motivos(lectura, conocido, sin_su_nif) if que != "proveedor y NIF: otro que sale" else (d, "no")))):
                if not m and not igual(d, f.bien):
                    mal.append((que + de, f"pasaría sola: {[d[k] for k in ('emisor', 'nif_emisor', 'numero_factura', 'fecha', 'total')]} y era "
                                f"{[f.bien[k] for k in ('emisor', 'nif_emisor', 'numero_factura', 'fecha', 'total')]}"))
        if not solo or "reglas" in solo:  # sin ningún modelo, de un proveedor que ya se conoce (de uno nuevo no pasa ninguna sola)
            fichas = Fichas()
            fichas.aprender(f.bien, f.texto if semilla % 2 else "")
            l = reconocer.leer(f.texto, MI_NIF, YO, fichas)
            d = fichas.completar(arreglar(l, f.texto, MI_NIF), YO) if l else None
            m = comprobar.motivos(d, f.texto, MI_NIF, fichas=fichas, propio=YO, reglas=True) if d else ["no se pudo leer"]
            notas["leídas sin modelo"] += 1
            notas["leídas sin modelo que pasarían solas"] += not m
            if not m and not igual(d, f.bien):
                mal.append(("reglas", f"sin modelo, pasaría sola: {d} y era {f.bien}"))
    finally:
        comprobar.hoy = hoy
    return f.clase, mal, notas
