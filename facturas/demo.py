"""Negocios inventados con todo puesto, para ver el programa y tocarlo sin miedo. La puerta los ofrece («Verlo con datos inventados») y la orden `ejemplo
--negocio` los deja en la carpeta que se diga.

Cada uno es una carpeta como las demás, con lo de este año (en el primer semestre, también el pasado) hasta hoy: los trimestres que ya vencieron, presentados;
el que toca, a medias, con facturas por mirar y sin leer, cargos del banco por explicar y cosas por decidir. En «Para probar», dentro de su carpeta, hay ficheros
para añadirlos a mano. Todo se hace con las mismas funciones que usan las pantallas. Nada sale del ordenador: lo emitido va en el entorno de pruebas y la
respuesta de la AEAT es de mentira, y lo dice (`_acepta`).

Los nombres son inventados a la vista y los NIF valen, pero no son de nadie. El mismo negocio con el mismo día sale siempre igual."""
import hashlib
import json
import random
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from . import carpetas, cuentas, privado
from .almacen import Almacen
from .banco import Banco
from .bandeja import Bandeja
from .ejemplo import factura
from .emitir import Emision
from .leer import normalizar
from .presupuestos import Presupuestos
from .texto import leer_texto

MARCA = "demo.json"  # en los datos de la carpeta: qué negocio inventado es. Sin ella no se borra nada
PROBAR = "Para probar"
IBAN = "ES9121000418450200051332"  # el de muestra, que sale en todos los manuales
RECARGO = {21: 5.2, 10: 1.4, 4: .5}
NEGOCIOS = {
    "bar": ("Cafetería de Ejemplo", "00071001T", "Una cafetería con una empleada",
            "Autónoma: compras de todo tipo, nómina, local alquilado, caja de cada día y banco. Es el más completo."),
    "estudio": ("Marta Ejemplo Soler", "00072001B", "Una diseñadora que factura a empresas",
                "Autónoma: emite con retención, hace presupuestos, tiene una factura que se repite cada mes, un cliente en Francia y otro que no paga."),
    "tienda": ("Mercería de Ejemplo", "00073001E", "Una tienda en recargo de equivalencia",
               "Autónomo que no declara el IVA de lo que vende, solo el pago a cuenta de la renta: se ve un programa más corto."),
    "taller": ("Taller de Ejemplo SL", "B00740019", "Un taller, sociedad limitada",
               "Dos empleados, almacén de recambios, contabilidad, cuentas anuales e impuesto de sociedades."),
}
# Lo que se compra a menudo: (nombre, NIF, tipo de gasto, cómo sale en un pago con tarjeta)
BEBIDAS = ("Bebidas de Cuento SL", "B00710020", "G01", "")
CAFES = ("Cafés Imaginarios SL", "B00710038", "G01", "")
OBRADOR = ("Obrador Inventado SL", "B00710046", "G01", "")
MAYORISTA = ("Mayorista de Fábula SA", "A00710053", "G01", "CASH FABULA GIRONA")
LUZ = ("Luz Imaginaria SA", "A00710061", "G14", "")
AGUA = ("Aguas de Mentira SA", "A00710079", "G15", "")
TELEFONO = ("Telefonía Ficticia SA", "A00710087", "G17", "")
CASERO = ("Pedro Ficticio Gómez", "00071009P", "G12", "")
GESTORA = ("Ana Inventada Ruiz", "00071010D", "G19", "")
SEGUROS = ("Seguros Inventados SA", "A00710111", "G20", "")
HOSTELERIA = ("Hostelería Imaginaria SL", "B00710129", "INV", "")
FRUTERIA = ("Frutería de Mentira SL", "B00710137", "G01", "")


def raiz():
    """Donde se dejan los que abre la puerta: a la vista, junto a las carpetas de verdad."""
    return carpetas.raiz() / "Ejemplos"


def cual(carpeta):
    """Qué negocio inventado es una carpeta («?» si es uno y no se sabe cuál), o «» si es de alguien."""
    f = Path(carpeta) / ".facturas" / MARCA
    try:
        return str(json.loads(f.read_text(encoding="utf-8")).get("negocio") or "?") if f.is_file() else ""
    except (OSError, ValueError, AttributeError):
        return "?"


def lista():
    """[{clave, titulo, que, hecho}] para la puerta: cada negocio y el despacho que los lleva."""
    return [{"clave": k, "titulo": titulo, "que": que, "hecho": cual(raiz() / nombre) == k} for k, (nombre, _, titulo, que) in NEGOCIOS.items()] + [
        {"clave": "despacho", "titulo": "Un despacho que lleva a estos cuatro", "que": "Sus clientes, con lo que hay que mirar en cada uno, el portal para pedirles papeles y lo que propone el agente de IA.", "hecho": True}]


def despacho():
    """La lista de clientes (`despacho.json`) de un despacho inventado que lleva los cuatro, que se hacen si no lo están."""
    from .despacho import Despacho

    d = Despacho(raiz() / "Despacho de Ejemplo" / "despacho.json")
    for clave in NEGOCIOS:
        if d.cliente_de(carpeta := dejar(clave)) is None:
            d.alta(clave, carpeta)
    _propone_el_agente(raiz() / NEGOCIOS["bar"][0])
    return d.fichero


def _propone_el_agente(carpeta):
    """Lo que habría propuesto en la cafetería un agente de IA conectado al despacho (`mcp`), para ver cómo se decide. Una vez: ni lo ya decidido vuelve, ni se propone lo que ya no está."""
    from .propuestas import NoSePuede, Propuestas

    b = Bandeja(carpeta)
    p, facturas = Propuestas(b), {f["fichero"]: f["id"] for f in b.todas()}
    if p.ver():
        return
    arreglo, cargo = facturas.get("IMG-reparacion.pdf"), {m["texto"].split(" | ")[-1]: m["id"] for m in Banco(b).ver()["movimientos"] if m["estado"] == "mirar"}
    with b._db() as db:
        numero = re.search(r"Número: (\S+)|$", (db.execute("SELECT texto FROM facturas WHERE id = ?", (arreglo,)).fetchone() or [""])[0])[1]
    for tipo, objetivo, datos, motivo in (
            ("factura_aprobar", numero and arreglo, {"datos": {"numero_factura": numero, "iva": [{"tipo": 21, "base": 207.35, "cuota": 43.54}], "total": 250.89}},
             f"Se había leído solo la suma de los dos conceptos. Al pie salen 43,54 € de IVA y un total de 250,89 €, y arriba, el número: {numero}."),
            ("factura_apartar", facturas.get("factura (1).pdf"), {}, "Es la misma factura que ya estaba, descargada otra vez: el mismo número, la misma fecha y el mismo importe."),
            ("banco_sin_factura", cargo.get("GIMNASIO INVENTADO CUOTA"), {"gasto": "personal"}, "Es la cuota de un gimnasio: no parece un gasto de la cafetería.")):
        try:
            p.proponer(tipo, objetivo, datos, motivo, "agente:de ejemplo")
        except NoSePuede:  # quien lo estaba probando ya lo ha resuelto
            pass


def dejar(clave, de_nuevo=False, hoy=None):
    """La carpeta de ese negocio inventado, hecha si no lo estaba. `de_nuevo`: se borra lo que se haya tocado en ella y vuelve a empezar."""
    if clave not in NEGOCIOS:
        raise ValueError("Ese ejemplo no existe.")
    carpeta = raiz() / NEGOCIOS[clave][0]
    if cual(carpeta) == clave and not de_nuevo:
        return carpeta
    if carpeta.exists():
        borrar(carpeta)
    return crear(clave, carpeta, hoy)


def borrar(carpeta):
    """Borra la carpeta de un negocio inventado, o una vacía. Ninguna otra."""
    if not cual(carpeta) and any(Path(carpeta).iterdir()):
        raise ValueError(f"En {carpeta} hay algo que no es del ejemplo y no se borra: cámbiala de sitio o de nombre y vuelve a intentarlo.")
    try:
        shutil.rmtree(carpeta)
    except OSError as e:
        raise ValueError(f"No se ha podido borrar el ejemplo de antes ({e.strerror}): cierra lo que tengas abierto de {carpeta} y vuelve a intentarlo.") from None


def crear(clave, carpeta, hoy=None):
    """Monta ese negocio en `carpeta`, que no puede tener nada. Se hace al lado y se pone en su sitio al acabar: a medias no se queda."""
    carpeta = Path(carpeta)
    if carpeta.exists() and any(carpeta.iterdir()):
        raise ValueError(f"{carpeta} no está vacía: elige otra para el ejemplo.")
    nombre, nif, _, _ = NEGOCIOS[clave]
    obra = carpeta.with_name(f".{carpeta.name}.haciendo")
    if obra.exists():
        shutil.rmtree(obra)
    privado.carpeta(obra)
    try:
        n = _Negocio(obra, nombre, nif, hoy or date.today())
        {"bar": _bar, "estudio": _estudio, "tienda": _tienda, "taller": _taller}[clave](n)
        n.terminar()
        n.b._escribir(MARCA, {"negocio": clave, "hecho": n.hoy.isoformat()})
        if carpeta.exists():
            carpeta.rmdir()
        obra.rename(carpeta)
    except BaseException:
        shutil.rmtree(obra, ignore_errors=True)
        raise
    return carpeta


def _r2(n):
    return round(n + 1e-9, 2)


def _eur(n):
    return f"{n:,.2f}".translate(str.maketrans(",.", ".,"))


def _fin(año, t):
    """El último día de un trimestre."""
    return date(año + (t == 4), 3 * t % 12 + 1, 1) - timedelta(days=1)


def _id(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()[:24]


def _banco_csv(filas, saldo):
    """El extracto como lo da un banco, y el saldo con que acaba. En cada texto, lo de detrás de la raya va en «Más datos»."""
    lineas = [f"Cuenta;{' '.join(IBAN[i:i + 4] for i in range(0, 24, 4))}", "", "Fecha;Fecha valor;Movimiento;Más datos;Importe;Saldo"]
    for dia, texto, importe in filas:
        saldo, (que, _, mas) = _r2(saldo + importe), texto.partition(" | ")
        lineas.append(f"{dia:%d/%m/%Y};{dia:%d/%m/%Y};{que};{mas};{_eur(importe)};{_eur(saldo)}")
    return "\n".join(lineas) + "\n", saldo


def _acepta(contenido, *a, **k):
    """Lo que contestaría la AEAT si hubiera certificado: aquí no se manda nada."""
    from . import verifactu as vf

    def suyo(e):
        return e.tag.rsplit("}", 1)[-1]

    lineas = []
    for r in vf.leer(contenido if isinstance(contenido, str) else contenido.decode()).iter():
        if suyo(r) in ("RegistroAlta", "RegistroAnulacion"):
            numserie = next(e.text for e in r.iter() if suyo(e) in ("NumSerieFactura", "NumSerieFacturaAnulada"))
            lineas.append(f"<RespuestaLinea><IDFactura><NumSerieFactura>{numserie}</NumSerieFactura></IDFactura><Operacion><TipoOperacion>{suyo(r)[8:]}</TipoOperacion>"
                          "</Operacion><EstadoRegistro>Correcto</EstadoRegistro></RespuestaLinea>")
    return ("<Envelope><Body><RespuestaRegFactuSistemaFacturacion><CSV>EJEMPLO-SIN-ENVIAR</CSV><TiempoEsperaEnvio>0</TiempoEsperaEnvio><EstadoEnvio>Correcto</EstadoEnvio>"
            + "".join(lineas) + "</RespuestaRegFactuSistemaFacturacion></Body></Envelope>").encode()


class _Emision(Emision):
    """Emite lo del ejemplo aunque esta copia del programa no lleve los datos de quien lo fabrica, que van en cada registro."""

    def que_falta(self):
        return []

    def sistema(self):
        s = super().sistema()
        return s if s["NIF"] else s | {"NombreRazon": "Programa de ejemplo", "NIF": "00000002W"}


class _Negocio:
    """Lo que hacen todos: se apunta cada cosa con su día (la de después de hoy no cuenta) y `terminar` la mete como lo haría una persona, trimestre a
    trimestre."""

    def __init__(self, carpeta, nombre, nif, hoy):
        self.carpeta, self.nombre, self.nif, self.hoy = Path(carpeta), nombre, nif, hoy
        self.b, self.r = Bandeja(self.carpeta), random.Random(nif)
        Emision(self.b).poner_negocio(nombre, nif)
        self.datos, self.tratos, self.bienes, self.renta, self.hoja = {}, {}, [], {}, {}
        self.declarante = {"telefono": "600000000", "contacto": nombre}  # quién declara, para los ficheros de Hacienda («Año»)
        self.recibidas, self.ingresos, self.otros, self.emite, self.movs, self.que, self.al_final = [], {}, {}, [], [], {}, []
        self.saldo = 6000.0
        self.abierto = cuentas.por_defecto(hoy)
        self.fin = min(hoy, _fin(*self.abierto))  # hasta donde llega el trimestre que toca
        primero = max(min(cuentas.AÑOS), min(self.abierto[0], hoy.year - (hoy.month <= 6)))
        self.meses = [date(a, m, 1) for a in range(primero, hoy.year + 1) for m in range(1, 13) if date(a, m, 1) <= hoy]
        self.años = sorted({m.year for m in self.meses})

    def cae(self, dia):
        return self.meses[0] <= dia <= self.hoy

    def semanas(self):
        """Los domingos, que es cuando se cuenta la caja."""
        d = self.meses[0] + timedelta(days=6 - self.meses[0].weekday())
        while d <= self.hoy:
            yield d
            d += timedelta(days=7)

    # --- lo que se apunta
    def compra(self, de, numero, dia, lineas, retencion=0, recargo=False, paga="recibo", dias=6, estado="aprobada", escaneo=False, mal=None, mal2=None, fichero=""):
        """La factura de un proveedor: su PDF en la carpeta, leída y aprobada. `lineas`: [(concepto, base, tipo de IVA)]; `retencion`, en %; `paga`: cómo sale
        del banco («recibo», «tarjeta», «transferencia» o «», en efectivo) y a cuántos `dias`. `estado`: «revisar» la deja por mirar y «sin leer», sin leer;
        `mal` y `mal2`: lo que cada una de las dos lecturas de un escaneo ha entendido de otra manera."""
        if not self.cae(dia):
            return None
        emisor, nif, concepto, tarjeta = de
        grupos = {}
        for _, base, tipo in lineas:
            grupos[tipo] = _r2(grupos.get(tipo, 0) + base)
        iva = [(t, b, _r2(b * t / 100)) for t, b in grupos.items()]
        neto, mas = _r2(sum(grupos.values())), _r2(sum(b * RECARGO.get(t, 0) / 100 for t, b in grupos.items())) if recargo else 0
        retenido = _r2(neto * retencion / 100)
        total = _r2(neto + sum(c for *_, c in iva) + mas - retenido)
        f = self.carpeta / (fichero or f"{dia:%Y-%m-%d} {carpetas.limpio(emisor)} {carpetas.limpio(numero.replace('/', '-'))}.pdf")
        aparte = [(f"Retención IRPF {retencion:g} %", f"-{_eur(retenido)}")] * bool(retencion) + [("Recargo de equivalencia", _eur(mas))] * bool(mas)
        dice = (emisor, nif, numero, f"{dia:%d/%m/%Y}", [(c, _eur(x)) for c, x, _ in lineas], [(t, _eur(b), _eur(c)) for t, b, c in iva if t], _eur(total))
        resto = {"cliente": {"nombre": self.nombre, "nif": self.nif}, "mas": aparte, "pie": "" if any(grupos) else "Operación exenta de IVA (art. 20 de la Ley del IVA)"}
        factura(f, *dice, **resto)
        texto = leer_texto(f)[0] if escaneo else None  # lo que lee el OCR de un escaneo, sin esperar a que lo lea
        if escaneo:
            factura(f, *dice, escaneo=True, **resto)
        self.tratos.setdefault(nif, {"concepto": concepto, "iva": "100", "gasto": "100", "base": ""})
        if estado != "sin leer":
            bien = {"emisor": emisor, "nif_emisor": nif, "numero_factura": numero, "fecha": dia.isoformat(), "recargo": mas, "retencion": retenido, "total": total,
                    "iva": [{"tipo": t, "base": b, "cuota": c} for t, b, c in iva]}
            leida = {"leido": bien | (mal or {}), "visto": escaneo, "escaneo": escaneo, "coste": 0, "contraste": bien | (mal2 or {}) if escaneo else None}
            self.recibidas.append((f, texto, leida, bien if estado == "aprobada" else None, dia))
        if paga:
            como = {"recibo": f"RECIBO | {emisor.upper()} {nif}", "tarjeta": f"COMPRA TARJ. 4021 | {tarjeta or emisor.upper()}",
                    "transferencia": f"TRANSFERENCIA A FAVOR DE | {emisor.upper()} {numero}"}
            self.mov(dia + timedelta(days=dias), como[paga], -total)
        return f

    def mov(self, dia, texto, importe, que=None):
        """Un movimiento del banco. `que`: lo que dice de él la persona, si el programa no lo sabe solo (`banco.SIN_FACTURA` o `banco.ENTRADAS`)."""
        if self.cae(dia) and importe:
            self.movs.append((dia, texto, _r2(importe)))
            if que is not None:
                self.que[re.sub(r"\W+", " ", texto).strip()] = que

    def vende(self, dia, numero, nombre, base, tipo=10):
        if self.cae(dia):
            self.ingresos.setdefault((dia.year, (dia.month + 2) // 3), []).append({
                "fecha": dia.isoformat(), "numero": numero, "nif": "", "nombre": nombre, "base": _eur(base), "tipo": str(tipo), "cuota": _eur(_r2(base * tipo / 100)), "retencion": ""})

    def caja(self, ultimo, serie, base, partes, nombre="Caja del día", tipo=10):
        """Lo cobrado en una semana, repartido entre los días en que abre (`partes`, hasta `ultimo`): una línea por día, como van en los libros (art. 63.4 del Reglamento del IVA). Con
        una por semana, los ejemplos enseñaban a hacer lo que el programa avisa de que no se haga."""
        azar, queda = random.Random(f"{serie}{ultimo}"), base  # el suyo: lo demás del negocio sale igual
        for quedan, parte in zip(range(len(partes) - 1, -1, -1), partes):
            dia, suyo = ultimo - timedelta(days=quedan), _r2(base * parte / sum(partes) * azar.uniform(.94, 1.06)) if quedan else queda
            if suyo:
                self.vende(dia, f"{serie}{dia:%y%m%d}", nombre, suyo, tipo)
            queda = _r2(queda - suyo)

    def gasto(self, dia, concepto, nombre, importe, nif="", retencion=0, ss=0):
        if self.cae(dia):
            self.otros.setdefault((dia.year, (dia.month + 2) // 3), []).append({
                "fecha": dia.isoformat(), "concepto": concepto, "nombre": nombre, "importe": _eur(importe), "nif": nif, "retencion": _eur(retencion) if retencion else "",
                **({"ss": _eur(ss)} if ss else {})})

    def factura(self, dia, cliente, lineas, cobra=None, **mas):
        """Una que emite el negocio, el día que toca. `cobra`: a cuántos días la paga el cliente por el banco."""
        if self.cae(dia):
            self.emite.append((dia, {"tipo": "F1", "cliente": cliente, "lineas": lineas} | mas, cobra))

    def bien(self, f, nombre, clase, dia, valor, porcentaje):
        """Lo comprado que se amortiza, con su factura si está en la carpeta."""
        if f or dia < self.meses[0]:
            self.bienes.append({"nombre": nombre, "clase": clase, "fecha": dia.isoformat(), "valor": str(valor), "porcentaje": str(porcentaje), "afecto": "100",
                                **({"factura": _id(f)} if f else {})})

    def suelta(self, nombre, *a, **k):
        """Una factura para añadirla a mano: queda en «Para probar», sin meter."""
        if f := self.compra(*a, **k, estado="sin leer", paga="", fichero=nombre):
            privado.carpeta(self.carpeta / PROBAR)
            f.rename(self.carpeta / PROBAR / nombre)

    # --- meterlo
    def terminar(self):
        self._recibir()
        if self.bienes:
            cuentas.guardar_bienes(self.b, self.b.bienes["version"], self.bienes)
        self._emitir()
        corte, hechos = self.fin - timedelta(days=12), 0  # el extracto se queda corto: el resto, para añadirlo a mano
        for año, t in ((a, t) for a in self.años for t in (1, 2, 3, 4) if (a, t) <= (self.hoy.year, (self.hoy.month + 2) // 3)):
            self._apuntar(año, t)
            hechos = self._extracto(hechos, min(corte, _fin(año, t)), f"extracto {t}T {año}.csv", (año, t) < self.abierto)
            if (año, t) < self.abierto:
                cuentas.presentar(self.b, año, t, con_390=True)
                self._impuestos(año, t)
        self._lo_vencido()
        for hacer in self.al_final:
            hacer()
        if resto := sorted(self.movs[hechos:], key=lambda x: x[0]):
            privado.carpeta(self.carpeta / PROBAR)
            privado.escribir(self.carpeta / PROBAR / "Extracto del banco, los últimos días.csv", _banco_csv(resto, self.saldo)[0].encode())
        self.b.repasar()

    def como_de_otro(self):
        """Los libros y las declaraciones de los trimestres presentados, como los daría otro programa: para probar «Venir de otro programa» en un negocio nuevo."""
        año, t = max(((a, max(ts)) for a, ts in self.b.cierres.items() if ts), default=(0, 0))
        hechos = [f for q in range(1, t + 1) for f in cuentas.ficheros(self.b, año, q)[1]
                  if f.suffix == ".txt" and "_0A_" not in f.name or q == t and f.name.startswith(f"{año}{self.nif}")]  # del año entero, solo sus libros
        if not hechos:
            return
        d = privado.carpeta(self.carpeta / PROBAR / "Para «Venir de otro programa»")
        for f in hechos:
            shutil.copyfile(f, d / f.name)
        shutil.rmtree(self.carpeta / "trimestres")

    def _recibir(self):
        """Las facturas recibidas, de una vez (como `del_libro.meter`): aprobarlas una a una es volver a comprobar todas las demás con cada una."""
        with ThreadPoolExecutor(6) as a_la_vez:
            textos = list(a_la_vez.map(lambda x: leer_texto(x[0])[0] if x[1] is None else x[1], self.recibidas))
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            for (f, _, leida, buena, dia), texto in zip(self.recibidas, textos):
                leida = leida | {k: normalizar(leida[k] | {c: str(leida[k][c]) for c in ("total", "recargo", "retencion")}) for k in ("leido", "contraste") if leida[k]}
                db.execute("INSERT INTO facturas (id, fichero, texto, lectura, datos, motivos, estado, coste, decidida) VALUES (?, ?, ?, ?, ?, '[]', ?, 0, ?)",
                           (_id(f), f.name, texto, json.dumps(leida), json.dumps(buena or {}), "aprobada" if buena else "revisar", f"{dia} 18:00:00" if buena else None))
            db.execute("COMMIT")
        self.b.repasar()

    def _emitir(self):
        e = _Emision(self.b)
        for dia, datos, cobra in sorted(self.emite, key=lambda x: x[0]):
            f = e.emitir(datos, dia)
            if cobra is not None:
                self.mov(dia + timedelta(days=cobra), f"TRANSFERENCIA DE | {f['destinatario']['nombre'].upper()} FRA {f['numserie']}", f.get("a_pagar", f["total"]))
        if self.emite:
            e.enviar("", "", mandar=_acepta)

    def _apuntar(self, año, t):
        h, primero = self.b.hoja(año), año == self.años[0]
        cuentas.guardar(self.b, año, t, h["version"], {
            **{c: sorted(x.get((año, t), []), key=lambda y: y["fecha"]) for c, x in (("ingresos", self.ingresos), ("otros", self.otros))},
            "tratos": h["tratos"] | self.tratos, "datos": h["datos"] | (self.datos if primero else {}), "modulos": {}})
        if t > 1:
            return
        if self.hoja and primero:
            h = self.b.hoja(año)
            self.b.guardar_hoja(año, h | self.hoja | {"version": h["version"] + 1})
        if self.renta:
            cuentas.guardar_renta(self.b, año, self.b.hoja(año)["version"], self.renta)

    def _extracto(self, hechos, hasta, nombre, cerrado):
        """Los movimientos hasta ese día, como un fichero del banco, y lo que dice la persona de los que el programa no sabe; en un trimestre ya presentado no
        queda ninguno. Devuelve por cuál se va."""
        self.movs[hechos:] = sorted(self.movs[hechos:], key=lambda x: x[0])
        filas = [x for x in self.movs[hechos:] if x[0] <= hasta]
        if not filas:
            return hechos
        crudo, self.saldo = _banco_csv(filas, self.saldo)
        banco = Banco(self.b)
        banco.meter(nombre, crudo.encode(), misma=True)
        for _ in range(2):  # lo que se dice de uno se aprende: a la segunda ya quedan pocos
            for m in banco.ver()["movimientos"]:
                que = self.que.get(re.sub(r"\W+", " ", m["texto"]).strip())
                if m["estado"] == "mirar" and que is not None:
                    banco.no_lleva(m["id"], que)
                elif m["estado"] == "cobro" and que is not None:
                    banco.entrada(m["id"], que)
                elif cerrado and m["estado"] == "mirar" and m["opciones"]:
                    banco.unir(m["id"], m["opciones"][0])
        return hechos + len(filas)

    def _impuestos(self, año, t):
        """Lo que se paga de ese trimestre, que sale del banco cuando vence."""
        from .libros import RESULTADO

        for m in ("303", *(() if self.datos.get("forma") else ("130",)), "111", "115"):  # una sociedad no paga el 130, sino los 202 (`_taller`)
            if (n := (self.b.cierres[año][t].get(m) or {}).get(RESULTADO[m]) or 0) > 0:
                self.mov(date(año + (t == 4), 3 * t % 12 + 1, 30 if t == 4 and m in ("303", "130") else 20), f"IMPUESTOS AEAT | MODELO {m}", -n, "impuestos")

    def _lo_vencido(self):
        """Lo que tiene su propio plazo y ya pasó (el 190, el 347, la renta…): también se presentó. Y quién declara, que va en esos ficheros."""
        from .resumen import con_su_plazo

        cuentas.guardar_terceros(self.b, self.b.terceros["version"], {}, self.declarante)
        for x in con_su_plazo(self.b, self.hoy, self.meses[0], self.hoy - timedelta(days=1)):  # desde el primer día: `revision.vencidos` no mira más allá de cuatro meses
            if x["año"] in self.años and (faltan := [c for m, c in x["aparte"].items() if m not in x["hechos"]]):
                cuentas.presentar_aparte(self.b, x["año"], faltan, hoy=min(self.hoy, date.fromisoformat(x["fecha"])))


# ---------------------------------------------------------------------------------------------------------------------- los negocios

def _nomina(n, m, nombre, nif, bruto, retiene, seguros):
    """El sueldo de un mes (dos en junio y en diciembre), los seguros sociales y lo que sale del banco: el neto y, al mes siguiente, la Seguridad Social."""
    dia, suya = m.replace(day=28), _r2(bruto * .0648)
    pagas = ["Nómina de"] + ["Paga extra de"] * (m.month in (6, 12))
    for que in pagas:
        # lo que paga el trabajador a la Seguridad Social solo se escribe en la sociedad, que es la que lleva contabilidad
        n.gasto(dia, "G04", f"{que} {nombre}", bruto, nif, _r2(bruto * retiene / 100), suya if que == pagas[0] and n.datos.get("forma") else 0)
    n.gasto(dia, "G05", "Seguridad Social de la empresa", seguros)
    n.mov(dia, f"TRANSFERENCIA A FAVOR DE | {nombre.upper()} NOMINA", -_r2(len(pagas) * bruto * (1 - retiene / 100) - suya), "nomina")
    n.mov((m + timedelta(days=32)).replace(day=28), "TGSS COTIZACION | REGIMEN GENERAL", -_r2(seguros + suya), "seguros")


def _autonomo(n, m, cuota):
    n.gasto(m.replace(day=28), "G45", "Cuota de autónomo", cuota)
    n.mov(m.replace(day=28), "TGSS CUOTA AUTONOMOS | REGIMEN 0521", -cuota, "")  # ya está escrita en «Gastos sin factura»


def _bar(n):
    r, d, a = n.r, n.fin, f"{n.fin:%y}"
    n.datos, n.renta = {"epigrafe": "673.2", "beneficio_anterior": "21.500"}, {"comunidad": "cataluña", "nacimiento": "1984", "hijos": "2017"}
    n.declarante |= {"nombre": "EJEMPLO GARCIA, LAURA", "cnae": "5630"}
    Emision(n.b).ajustes = {"direccion": "Plaza Inventada, 3, 17001 Girona", "hosteleria": True, "plazo": "15", "iban": IBAN}
    eventos = {"nombre": "Eventos Ficticios SL", "nif": "B00710145", "direccion": "Calle Imaginaria, 12, 17001 Girona"}
    for k, dom in enumerate(n.semanas(), 1):
        base = _r2(2550 * {1: .88, 2: .9, 7: 1.12, 8: 1.18, 12: 1.1}.get(dom.month, 1) * r.uniform(.93, 1.07))
        n.caja(dom, "Z-", base, (11, 12, 13, 18, 25, 21))  # cierra los lunes
        n.mov(dom + timedelta(days=1), "LIQUIDACION TPV | COMERCIO 0071", _r2(base * 1.1 * .72))
        if k % 2 == 0:
            n.mov(dom + timedelta(days=2), "INGRESO EFECTIVO | CAJERO", round(base * 1.1 * .5 / 50) * 50, "venta")
    for k, m in enumerate(n.meses, 1):
        am = f"{m:%y%m}"
        for q, dia in enumerate((5, 19), 1):
            n.compra(BEBIDAS, f"BC-{am}{q}", m.replace(day=dia), [("Cerveza y refrescos", _r2(r.uniform(330, 460)), 21), ("Agua y zumos", _r2(r.uniform(90, 150)), 10)], dias=10)
            n.compra(MAYORISTA, f"F{m:%y}/{k * 2 + q - 2:05d}", m.replace(day=dia + 3), [
                ("Comida", _r2(r.uniform(380, 520)), 10), ("Aceite de oliva y pan de molde", _r2(r.uniform(60, 90)), 4), ("Limpieza y papel", _r2(r.uniform(25, 60)), 21)], paga="tarjeta", dias=0)
        n.compra(CAFES, f"CI{m:%y}-{k:03d}", m.replace(day=12), [("Café en grano, 24 kg", _r2(r.uniform(380, 440)), 10)], dias=15)
        n.compra(OBRADOR, f"{am}-118", (m + timedelta(days=32)).replace(day=1) - timedelta(days=2), [("Bollería del mes", _r2(r.uniform(250, 320)), 10), ("Pan del mes", _r2(r.uniform(110, 150)), 4)])
        n.compra(FRUTERIA, f"FM-{m:%y}-{k:02d}", m.replace(day=25), [("Fruta y verdura del mes", _r2(r.uniform(120, 190)), 4)], dias=4)
        n.compra(LUZ, f"LI{am}00417", m.replace(day=15), [("Electricidad del mes", _r2(r.uniform(270, 390)), 21)], dias=9)
        n.compra(TELEFONO, f"TF{m:%y-%m}-5512", m.replace(day=3), [("Fibra y móvil", 45, 21)], dias=4)
        n.compra(CASERO, f"ALQ {m:%m}/{m.year}", m, [("Alquiler del local", 950, 21)], retencion=19, paga="transferencia", dias=2)
        n.compra(GESTORA, f"{m.year}-{k:03d}", m.replace(day=26), [("Asesoría del mes", 75, 21)], retencion=15, dias=5)
        if m.month in (2, 5, 8, 11):
            n.compra(AGUA, f"AM{am}-90021", m.replace(day=9), [("Agua, tres meses", _r2(r.uniform(70, 110)), 10)], dias=12)
        if m.month == 3:
            n.compra(SEGUROS, f"P-{m.year}-33871", m.replace(day=10), [("Seguro del local, un año", 412.30, 0)])
        if m.month in (4, 10):
            n.factura(m.replace(day=17), eventos, [{"concepto": "Desayuno para 60 personas", "cantidad": "60", "precio": "8,50", "tipo": 10}], cobra=11)
        n.mov(m.replace(day=28), "COMISION TPV | SERVICIO MENSUAL", -18, "G24")
        _nomina(n, m, "Lucía Inventada Sanz", "00071015Z", 1450, 4, 470)
        _autonomo(n, m, 310)
    n.bien(None, "Barra, mesas y sillas", "mobiliario", date(n.años[0] - 2, 9, 1), 7200, 10)
    dia = date(n.años[0], 5, 6)
    n.bien(n.compra(HOSTELERIA, "HI-0452", dia, [("Cafetera de dos grupos", 3400, 21)], paga="transferencia", dias=3), "Cafetera de dos grupos", "maquinaria", dia, 3400, 12)
    # lo que queda por mirar: un escaneo que las dos lecturas no entienden igual, un proveedor nuevo, una mal leída, la misma dos veces y lo que no es una factura
    n.compra(BEBIDAS, f"BC-{d:%y%m}8", d - timedelta(days=4), [("Cerveza y refrescos", 388.40, 21), ("Agua y zumos", 96, 10)], estado="revisar", escaneo=True, mal={"numero_factura": f"BC-{d:%y%m}3"},
             fichero="escaneo bebidas.pdf", dias=9)
    n.compra(("Vinos de Fantasía SL", "B00720128", "G01", "VINOS FANTASIA"), f"VF/{a}/0093", d - timedelta(days=6), [("Vino de la casa, 5 cajas", 214.50, 21)], estado="revisar",
             mal={"nif_emisor": ""}, paga="tarjeta", dias=0, fichero="vinos.pdf")
    n.compra(("Reparaciones de Cuento SL", "B00720037", "G13", ""), f"R-{a}118", d - timedelta(days=9), [("Arreglo del lavavajillas", 145, 21), ("Piezas", 62.35, 21)], estado="revisar",
             mal={"numero_factura": "", "iva": [], "total": 207.35}, fichero="IMG-reparacion.pdf", dias=3)
    f = n.carpeta / "descarga de un portal.pdf"
    f.write_text("<!doctype html><title>Inicia sesión para ver tu factura</title>", encoding="utf-8")
    n.recibidas.append((f, "", {"leido": None, "contraste": None, "visto": False, "coste": 0}, None, d))
    de_ayer = max((x for x in n.recibidas if x[3] and x[3]["emisor"] == MAYORISTA[0] and x[4] <= d), key=lambda x: x[4])
    otra = n.carpeta / "factura (1).pdf"
    otra.write_bytes(de_ayer[0].read_bytes() + b"\n%\n")  # descargada otra vez: el fichero no es idéntico y la factura sí
    n.recibidas.append((otra, None, de_ayer[2], None, de_ayer[4]))
    # dos que acaban de llegar, sin leer, y en el banco cargos que hay que explicar
    n.compra(LUZ, f"LI{d:%y%m}00998", d - timedelta(days=2), [("Regularización de la potencia", 48.20, 21)], estado="sin leer", fichero="factura luz.pdf", dias=9)
    n.compra(TELEFONO, f"TF{d:%y-%m}-5790", d - timedelta(days=1), [("Llamadas al extranjero", 6.30, 21)], estado="sin leer", fichero="telefono.pdf", dias=5)
    for hace, texto, importe in ((15, "COMPRA TARJ. 4021 | FERRETERIA SIN FACTURA", -48.90), (17, "RECIBO | GIMNASIO INVENTADO CUOTA", -39.90), (21, "COMISION MANTENIMIENTO CUENTA", -12),
                                 (24, "TRANSFERENCIA DE | JUAN IMAGINARIO", 150)):
        n.mov(d - timedelta(days=hace), texto, importe)
    n.suelta("Factura para añadir.pdf", CAFES, f"CI{a}-901", d - timedelta(days=1), [("Café molido, 6 kg", 108, 10)])
    n.suelta("Otra, de alguien nuevo.pdf", ("Toldos Imaginarios SL", "B00720045", "G13", ""), f"T-{d.year}-77", d - timedelta(days=2), [("Lona nueva para el toldo", 260, 21)])


def _estudio(n):
    d = n.fin
    n.datos, n.renta = {"epigrafe": "322", "beneficio_anterior": "26.000"}, {"comunidad": "madrid", "nacimiento": "1990"}
    n.declarante |= {"nombre": "EJEMPLO SOLER, MARTA", "cnae": "7410"}
    Emision(n.b).ajustes = {"direccion": "Calle Inventada, 25, 28004 Madrid", "plazo": "30", "iban": IBAN}
    hotel = {"nombre": "Hotel Ficticio SL", "nif": "B00720029", "direccion": "Paseo Imaginario, 1, 28013 Madrid"}
    editorial = {"nombre": "Editorial de Cuento SA", "nif": "A00720060", "direccion": "Calle de Mentira, 40, 08002 Barcelona"}
    clinica = {"nombre": "Clínica Imaginaria SL", "nif": "B00720052", "direccion": "Avenida Inventada, 9, 28020 Madrid"}
    moroso = {"nombre": "Promotora de Fábula SA", "nif": "A00720078", "direccion": "Calle Nunca Jamás, 3, 28001 Madrid"}
    francia = {"nombre": "Meubles Imaginaires SARL", "nif": "FR05987654321", "pais": "FR", "direccion": "12 rue Inventée, 75001 Paris"}
    carla = {"nombre": "Carla Imaginaria Soler", "nif": "00072010C", "direccion": "Calle Real de Mentira, 7, 28005 Madrid"}
    software, coworking = ("Software Imaginario Ltd", "IE1234567T", "G22", "SOFTWARE IMAGINARIO LTD"), ("Coworking Ficticio SL", "B00720128", "G12", "")
    cuota = {"concepto": "Mantenimiento de la web y las redes", "cantidad": "1", "precio": "350", "tipo": 21}
    for k, m in enumerate(n.meses, 1):
        n.compra(coworking, f"CF-{m:%y%m}", m, [("Mesa fija y sala de reuniones", 230, 21)], dias=4)
        n.compra(TELEFONO, f"TF{m:%y-%m}-8817", m.replace(day=3), [("Fibra y móvil", 48, 21)], dias=4)
        n.compra(software, f"INV-{m:%Y%m}", m.replace(day=6), [("Programas de diseño, suscripción", 62.50, 0)], paga="tarjeta", dias=0)
        if m.month % 2:
            n.compra(("Trenes de Fábula SA", "A00740050", "G22", "TRENES DE FABULA"), f"T{m:%y%m}-4471", m.replace(day=18), [("Billete de ida y vuelta a Barcelona", 98.18, 10)], paga="tarjeta", dias=0)
        if m.month % 3 == 0:
            n.compra(GESTORA, f"{m.year}-E{m.month // 3}", m.replace(day=25), [("Asesoría del trimestre", 120, 21)], retencion=15, dias=6)
        if m.month == 2:
            n.compra(SEGUROS, f"RC-{m.year}-1180", m.replace(day=14), [("Seguro de responsabilidad civil", 186, 0)])
        _autonomo(n, m, 294)
        if m != n.meses[-1]:  # la del último mes se deja sin hacer: sale en «Facturas que se repiten», por emitir
            n.factura(m.replace(day=2), hotel, [cuota | {"concepto": f"{cuota['concepto']}, {m:%m/%Y}"}], cobra=12, retencion="15")
        n.factura(m.replace(day=9), editorial, [{"concepto": "Diseño de cubiertas", "cantidad": str(1 + k % 3), "precio": "420", "tipo": 21}], cobra=29, retencion="15")
        if m.month % 2 == 0:
            n.factura(m.replace(day=16), clinica, [{"concepto": "Campaña y folletos", "cantidad": "1", "precio": _eur(n.r.choice([950, 1200, 1450, 1800])), "tipo": 21}], cobra=26, retencion="15")
        n.factura(m.replace(day=20), francia, [{"concepto": "Catálogo por entregas", "cantidad": "1", "precio": "1400", "tipo": 0, "causa": "N2"}], cobra=20)
        if m.month % 3 == 0:
            n.factura(m.replace(day=22), carla, [{"concepto": "Ilustración a medida", "cantidad": "1", "precio": "280", "tipo": 21}], cobra=1)
    n.factura(d - timedelta(days=75), moroso, [{"concepto": "Imagen de la promoción", "cantidad": "1", "precio": "1950", "tipo": 21}], retencion="15")  # y no la paga
    dia = date(n.años[0], 4, 21)
    n.bien(n.compra(("Ordenadores de Cuento SA", "A00740225", "INV", ""), "OC-20418", dia, [("Portátil para diseño", 1890, 21)], paga="tarjeta", dias=0), "Portátil", "informatica", dia, 1890, 26)
    n.compra(("Imprenta de Mentira SL", "B00720045", "G22", "IMPRENTA MENTIRA"), f"IM-{d:%y}0318", d - timedelta(days=5), [("500 folletos", 175, 21), ("Diseño de la troquelada", 40, 21)],
             estado="revisar", mal={"nif_emisor": "", "total": 260.51}, fichero="imprenta.pdf")
    n.compra(TELEFONO, f"TF{d:%y-%m}-8899", d - timedelta(days=3), [("Datos en el extranjero", 14.05, 21)], estado="sin leer", fichero="telefono viaje.pdf")
    n.mov(d - timedelta(days=16), "COMPRA TARJ. 7710 | LIBRERIA SIN FACTURA", -36.40)
    n.mov(d - timedelta(days=19), "COMISION MANTENIMIENTO CUENTA", -10)
    n.suelta("Factura para añadir.pdf", coworking, f"CF-{d:%y%m}B", d - timedelta(days=1), [("Sala de reuniones, medio día", 60, 21)])

    def lo_demas():
        p, con = Presupuestos(n.b), {"tipo": "F1", "retencion": "15"}
        p.crear(con | {"cliente": clinica, "lineas": [{"concepto": "Web nueva, con fotos y textos", "cantidad": "1", "precio": "2400", "tipo": 21}]}, hoy=n.hoy)
        p.marcar(p.crear(con | {"cliente": editorial, "lineas": [{"concepto": "Cubiertas de una colección", "cantidad": "10", "precio": "390", "tipo": 21}]}, hoy=n.hoy), "aceptado")
        p.poner_recurrente("Mantenimiento de Hotel Ficticio", con | {"cliente": hotel, "lineas": [cuota]}, "mensual", n.meses[-1].isoformat(), hoy=n.hoy)
    n.al_final += [lo_demas, n.como_de_otro]


def _tienda(n):
    d = n.fin
    n.datos, n.renta = {"epigrafe": "651.1", "regimen_iva": "recargo", "beneficio_anterior": "17.800"}, {"comunidad": "andalucia", "nacimiento": "1968"}
    n.declarante |= {"nombre": "EJEMPLO PEREZ, JUAN", "cnae": "4751"}
    hilos, lanas = ("Hilos de Fábula SL", "B00730028", "G01", ""), ("Lanas Inventadas SL", "B00730036", "G01", "")
    for k, dom in enumerate(n.semanas(), 1):
        base = _r2(1180 * {1: 1.05, 8: .7, 11: 1.15, 12: 1.4}.get(dom.month, 1) * n.r.uniform(.9, 1.1))
        n.caja(dom - timedelta(days=1), "C", base, (15, 15, 16, 16, 18, 20), tipo=21)  # de lunes a sábado
        n.mov(dom + timedelta(days=1), "ABONO TPV | COMERCIO 0073", _r2(base * 1.21 * .6))
        if k % 2 == 0:
            n.mov(dom + timedelta(days=2), "INGRESO EFECTIVO | OFICINA", round(base * 1.21 * .7 / 50) * 50, "venta")
    for k, m in enumerate(n.meses, 1):
        n.compra(hilos, f"HF-{m:%y%m}", m.replace(day=6), [("Hilos, botones y cremalleras", _r2(n.r.uniform(520, 760)), 21)], recargo=True, dias=20)
        n.compra(lanas, f"L{m:%y}/{k:04d}", m.replace(day=14), [("Lanas y algodones", _r2(n.r.uniform(600, 900)), 21)], recargo=True, dias=25)
        n.compra(LUZ, f"LI{m:%y%m}00733", m.replace(day=15), [("Electricidad del mes", _r2(n.r.uniform(60, 95)), 21)], dias=9)
        n.compra(("Rosa Ficticia López", "00073009F", "G12", ""), f"{m:%m}/{m.year}", m, [("Alquiler del local", 620, 21)], retencion=19, paga="transferencia", dias=2)
        n.compra(TELEFONO, f"TF{m:%y-%m}-7301", m.replace(day=3), [("Fibra y datáfono", 39, 21)], dias=4)
        if m.month % 3 == 0:
            n.compra(("Asesores Ficticios SL", "B00730044", "G19", ""), f"AF{m:%y}-{m.month // 3}", m.replace(day=26), [("Asesoría del trimestre", 110, 21)], dias=6)
        _autonomo(n, m, 294)
    n.compra(hilos, f"HF-{d:%y%m}B", d - timedelta(days=5), [("Cintas y encajes", 186, 21)], estado="revisar", fichero="hilos sin recargo.pdf")  # el proveedor se lo ha olvidado
    n.compra(LUZ, f"LI{d:%y%m}00990", d - timedelta(days=3), [("Cambio de tarifa", 12.10, 21)], estado="sin leer", fichero="factura luz.pdf")
    n.mov(d - timedelta(days=18), "COMPRA TARJ. 5530 | PAPELERIA SIN FACTURA", -21.75)
    n.suelta("Factura para añadir.pdf", lanas, f"L{d:%y}/0777", d - timedelta(days=1), [("Agujas y madejas", 142, 21)], recargo=True)


def _taller(n):
    año, d = n.años[0], n.fin
    n.declarante |= {"nombre": n.nombre.upper(), "cnae": "4520"}
    n.datos = {"epigrafe": "691.2", "forma": "sociedad", "capital": "3.000", "constitucion": f"{año - 6}-03-01", "incn_anterior": "210.000", "base_202_1p": "9.000", "base_202": "11.500"}
    # el balance con que empieza, que cuadra: el banco, las existencias y los elevadores con tres años amortizados
    n.hoja = {"apertura": [{"cuenta": c, "debe": str(x)} for c, x in (("572", 6000), ("300", 3500), ("213", 18000))]
              + [{"cuenta": c, "haber": str(x)} for c, x in (("2813", 6480), ("100", 3000), ("112", 600), ("113", 17420))]}
    Emision(n.b).ajustes = {"direccion": "Polígono Inventado, nave 7, 46980 Paterna", "plazo": "30", "iban": IBAN}
    n.bien(None, "Elevadores de dos columnas", "maquinaria", date(año - 3, 1, 1), 18000, 12)
    for dia, base in ((date(año, 4, 20), 9000), (date(año, 10, 20), 11500), (date(año, 12, 21), 11500), (date(año + 1, 4, 20), 11500)):  # los pagos a cuenta de su impuesto
        n.mov(dia, "IMPUESTOS AEAT | MODELO 202", -_r2(base * .18), "")
    recambios = ("Recambios de Mentira SL", "B00740027", "G01", "")
    flota = {"nombre": "Flota Imaginaria SL", "nif": "B00740035", "direccion": "Calle del Garaje, 2, 46001 Valencia"}
    reparto = {"nombre": "Repartos de Fábula SL", "nif": "B00740043", "direccion": "Avenida Fingida, 18, 46015 Valencia"}
    a = Almacen(n.b)
    piezas = {"FIL-ACE": ("Filtro de aceite", "12,50", 5, 6), "ACE-5W30": ("Aceite 5W30, litro", "9,80", 4, 20), "PAS-DEL": ("Juego de pastillas de freno", "58", 31, 12), "NEU-205": ("Neumático 205/55 R16", "82", 54, 12)}
    for codigo, (nombre, precio, coste, minimo) in piezas.items():
        a.poner({"codigo": codigo, "nombre": nombre, "precio": precio, "iva": "21", "minimo": str(minimo)})
        a.entrada({"codigo": codigo, "fecha": f"{año}-01-01", "cantidad": str(minimo * (4 if minimo != 12 else 3)), "coste": str(coste), "clase": "inicial"})

    def linea(codigo, cantidad):
        return {"codigo": codigo, "concepto": piezas[codigo][0], "cantidad": str(cantidad), "precio": piezas[codigo][1], "tipo": 21}

    for k, m in enumerate(n.meses, 1):
        numero, dia = f"RM{m:%y}-{k:04d}", m.replace(day=7)
        n.compra(recambios, numero, dia, [("Filtros, aceite, pastillas y neumáticos", _r2(n.r.uniform(1900, 2500)), 21)], dias=28)
        for codigo, cuantas in (("FIL-ACE", 5), ("ACE-5W30", 20), ("PAS-DEL", 2), ("NEU-205", 4)):
            if n.cae(dia):
                a.entrada({"codigo": codigo, "fecha": dia.isoformat(), "cantidad": str(cuantas), "coste": f"{piezas[codigo][2] * n.r.uniform(.97, 1.06):.2f}".replace(".", ","), "nota": numero})
        n.compra(("Antonio Ficticio Ruiz", "00074009H", "G12", ""), f"NAVE {m:%m}/{m.year}", m, [("Alquiler de la nave", 1100, 21)], retencion=19, paga="transferencia", dias=2)
        n.compra(LUZ, f"LI{m:%y%m}00740", m.replace(day=15), [("Electricidad del mes", _r2(n.r.uniform(210, 290)), 21)], dias=9)
        n.compra(TELEFONO, f"TF{m:%y-%m}-7440", m.replace(day=3), [("Fibra y móviles", 72, 21)], dias=4)
        if m.month % 3 == 0:
            n.compra(("Asesores Ficticios SL", "B00730044", "G19", ""), f"AF{m:%y}-S{m.month // 3}", m.replace(day=26), [("Contabilidad e impuestos del trimestre", 390, 21)], dias=6)
        for quien in (("Laura Inventada Gil", "00074015R"), ("Pedro Ficticio Mora", "00074016W")):
            _nomina(n, m, *quien, 1900, 12, 610)
        n.factura(m.replace(day=11), flota, [linea("FIL-ACE", 4), linea("ACE-5W30", 18), {"concepto": "Mano de obra: revisión de cuatro furgonetas", "cantidad": "16", "precio": "46", "tipo": 21}], cobra=27)
        n.factura(m.replace(day=21), reparto, [linea("NEU-205", 4), linea("PAS-DEL", 2), {"concepto": "Mano de obra", "cantidad": "7,5", "precio": "46", "tipo": 21}], cobra=29)
        for dom in (6, 13, 20, 27):
            base = _r2(n.r.uniform(2100, 2750))
            n.caja(m.replace(day=dom), "M", base, (21, 18, 20, 19, 22), "Reparaciones del día, a particulares", 21)
            n.mov(m.replace(day=dom + 1), "ABONO TPV | COMERCIO 0074", _r2(base * 1.21))
    n.compra(("Pinturas de Cuento SL", "B00740217", "G01", ""), f"PC-{d:%y}144", d - timedelta(days=5), [("Pintura y masilla", 238.60, 21)], estado="revisar", mal={"numero_factura": "", "total": 238.60},
             fichero="pinturas.pdf")
    n.compra(LUZ, f"LI{d:%y%m}00991", d - timedelta(days=2), [("Aumento de potencia", 61.40, 21)], estado="sin leer", fichero="factura luz.pdf")
    n.mov(d - timedelta(days=17), "RECIBO | ASOCIACION INVENTADA DE TALLERES", -45)
    n.mov(d - timedelta(days=20), "COMISION MANTENIMIENTO CUENTA", -15)
    n.suelta("Factura para añadir.pdf", recambios, f"RM{d:%y}-9001", d - timedelta(days=1), [("Escobillas limpiaparabrisas", 64, 21)])
