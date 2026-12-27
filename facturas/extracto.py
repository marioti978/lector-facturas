"""Lee el extracto que se descarga del banco: Norma 43 (el formato común de los bancos españoles), camt.053 (el XML que lo sustituye), Excel,
CSV o la página web que algunos bancos llaman «.xls». También los de N26, Revolut, Wise, Qonto y PayPal, en español o en inglés."""
import csv
import io
import os
import re
import warnings
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from datetime import date
from html.parser import HTMLParser
from itertools import groupby

from .comprobar import MESES, fecha_escrita
from .importes import cantidad, eur, seguidos

AÑOS = range(2000, 2100)
COLUMNAS = {  # qué es cada columna según su título; el orden decide si hay dos candidatas
    "fecha": ("fecha operacion", "fecha de operacion", "fecha de la operacion", "f. operacion", "fecha operativa", "f. operativa", "fecha contable", "fecha ctble",
              "fecha de finalizacion", "fecha", "booking date", "completed date", "date completed (utc)", "settlement date (local)", "settlement date (utc)",
              "settlement date", "date", "fecha valor", "fecha de valor", "f. valor", "value date", "data operacio", "data", "data valor"),
    # la «Cantidad» de PayPal es de artículos: antes que ella, el bruto
    "importe": ("importe", "importe eur", "importe (eur)", "importe €", "importe (€)", "bruto", "gross", "cantidad (eur)", "cantidad", "import",
                "amount (eur)", "amount", "total amount (incl. vat)", "total amount"),
    "cargo": ("cargo", "cargos", "debe", "gastos", "pagos", "importe cargo", "importe debe", "cargo (eur)", "cargos (eur)", "debe (eur)", "adeudos", "salidas", "debito", "debitos",
              "debit", "carrec", "carrecs", "deure"),
    "abono": ("abono", "abonos", "haber", "ingresos", "importe abono", "importe haber", "abono (eur)", "abonos (eur)", "haber (eur)", "entradas", "credito", "creditos",
              "credit", "abonament", "abonaments", "haver"),
    # el contable es el que deja cada movimiento; el disponible cuenta también lo que está retenido
    "saldo": ("saldo", "saldo eur", "saldo (eur)", "saldo €", "saldo (€)", "saldo contable", "saldo disponible", "disponible", "balance", "running balance"),
    # lo que llevan los bancos de Internet. La comisión va aparte del importe; con ella, el neto
    "moneda": ("payment currency", "divisa", "moneda", "currency"), "estado": ("estado", "state", "status"), "producto": ("producto", "product"),
    "comision": ("comision", "fee"), "neto": ("neto", "net", "total amount"),
    "tipo": ("tipo", "tipo de transaccion", "type", "transaction type", "payment method"),
}
TEXTOS = ("concepto", "movimiento", "descripcion", "detalle", "mas datos", "observaciones", "beneficiario", "ordenante", "concepto ampliado", "informacion adicional",
          "comercio", "referencia", "concepte", "moviment", "mes dades", "remesa", "informacion complementaria", "concepto complementario", "nombre", "referencia de pago",
          "description", "payee", "partner name", "payer name", "payee name", "counterparty name", "merchant", "name", "payment reference", "reference")
TITULOS = {x for nombres in COLUMNAS.values() for x in nombres} | set(TEXTOS)
# Cómo dice un banco en una columna aparte si el importe, que da sin signo, sale o entra. «C» es cargo si la otra es «A», y crédito si es «D»
SIGNOS = tuple({sale: -1, entra: 1} for sale, entra in (
    ("d", "h"), ("debe", "haber"), ("cargo", "abono"), ("c", "a"), ("d", "c"), ("db", "cr"), ("dr", "cr"), ("debito", "credito"), ("adeudo", "abono"), ("gasto", "ingreso"),
    ("reintegro", "ingreso"), ("salida", "entrada"), ("pago", "cobro"), ("pago", "ingreso"), ("carrec", "abonament"), ("debit", "credit"), ("dbit", "crdt"), ("-", "+"), ("-", "")))
# Una columna que solo pone un guion (lo que otras escriben cuando no hay nada) o «pago» en todas las filas no dice el signo, si no lo dice su título
SIN_DECIRLO, DEL_SIGNO = {"-", "", "pago"}, re.compile(r"signo|sentido|[+]|debe|cargo|\bd ?/ ?[hc]\b")
# Lo que pone el banco en un pago, para avisar si entra como dinero cobrado un fichero sin signos ni saldo
UN_PAGO, NO_LO_ES = re.compile(r"\b(recibos?|rebut|adeudos?|cargos?|compras?|comision(es)?|reintegros?|tgss|aeat|impuestos?)\b"), re.compile(r"dev|abon|anul|retro|remesa|cobro|ingreso")
# Lo que aún no ha pasado o se ha deshecho: ni ha salido ni ha entrado dinero
SIN_HACER = re.compile(r"pend|revert|revers|declin|deneg|rechaz|reject|fail|fall|cancel|anulad|processing|procesando|en proceso|en curso|reten|held|on hold|created|cread")
LA_CUENTA = {"", "current", "actual", "corriente", "cuenta corriente", "cuenta"}  # en Revolut, lo que no es un ahorro ni un bolsillo
# Norma 43: el concepto común de cada apunte, para cuando el banco no escribe nada más
COMUNES = {"01": "Reintegro", "02": "Ingreso", "03": "Recibo domiciliado", "04": "Transferencia", "05": "Préstamo o crédito", "06": "Remesa de efectos",
           "07": "Suscripción de valores", "08": "Dividendos o cupones", "09": "Compra o venta de valores", "10": "Cheque gasolina", "11": "Cajero automático",
           "12": "Tarjeta", "13": "Operación con el extranjero", "14": "Devolución o impagado", "15": "Nómina o seguros sociales", "16": "Timbres o corretaje",
           "17": "Intereses, comisiones o gastos", "98": "Anulación o corrección", "99": "Varios"}


class NoSeEntiende(Exception):
    """El mensaje es para quien ha elegido el fichero."""


class NoCasa(NoSeEntiende):
    """Es un extracto, pero sus importes no casan con sus propios saldos."""


def leer(crudo):
    """Lista de {"cuenta", "movimientos": [{"fecha", "texto", "importe"}], "saltadas"}: un fichero puede traer varias cuentas. «saltadas»: las
    filas que no se entienden; «sin_hacer», las pendientes o deshechas; «otras», cuántas van en cada moneda que no es el euro; «notas», lo que
    conviene decir de cómo se ha leído."""
    if crudo[:4] == b"PK\x03\x04":
        cuentas = _libro(_xlsx(crudo))
    elif crudo[:4] == b"\xd0\xcf\x11\xe0":
        cuentas = _libro(_xls(crudo))
    else:
        texto = _texto(crudo)
        if "\0" in texto or crudo[:4] == b"%PDF":
            raise NoSeEntiende("Ese fichero no es un extracto en Norma 43, Excel, CSV o XML (camt.053). En la web del banco, elige uno de esos formatos al descargar.")
        if re.match(r"\s*<", texto):
            cuentas = _camt053(crudo) if es_xml(crudo) else _tabla(_html(texto))
        else:
            cuentas = _norma43(texto.lstrip()) if re.match(r"\s*11\d{18}", texto) else _tabla(_csv(texto))
    malas = [x for c in cuentas for x in c.pop("malas", ())]
    if not any(c["movimientos"] for c in cuentas):
        otras = sum((Counter(c.get("otras")) for c in cuentas), Counter())
        raise NoSeEntiende(f"La cuenta no está en euros ({', '.join(otras)}), y el programa lleva las cuentas en euros." if otras else
                           "No se ha añadido nada: el fichero trae movimientos, pero no se entiende la fecha o el importe de ninguno. El primero pone «" + malas[0]
                           + "». Descárgalo en otro formato del banco (Norma 43, si lo tiene)." if malas else
                           "El fichero se ha leído, pero no trae ningún movimiento.")
    return cuentas


def es_xml(crudo):
    """Si es un extracto en XML (camt), y no una factura electrónica ni otra cosa."""
    return b"BkToCstmr" in crudo[:5000].replace(b"\0", b"")


def _texto(crudo):
    if crudo[:2] in (b"\xff\xfe", b"\xfe\xff"):  # «texto Unicode», como lo guarda Excel
        return crudo.decode("utf-16", "replace")
    try:
        return crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return crudo.decode("cp1252", "replace")


def _norma43(texto):
    cuentas, c = [], None
    try:
        for n, l in enumerate(texto.splitlines(), 1):
            que = l[:2]
            if que == "11":
                c = {"cuenta": l[2:20], "movimientos": [], "saltadas": 0}
                saldo = int(l[33:47]) * {"1": -1, "2": 1}[l[32]] / 100
                if l[47:50] not in ("978", ""):
                    raise NoSeEntiende("La cuenta no está en euros.")
                cuentas.append(c)
            elif que == "22":
                f = date(2000 + int(l[10:12]), int(l[12:14]), int(l[14:16])).isoformat()
                importe = int(l[28:42]) * {"1": -1, "2": 1}[l[27]] / 100
                saldo = round(saldo + importe, 2)
                c["movimientos"].append({"fecha": f, "texto": [], "importe": importe, "saldo": saldo})
                # por si no hay ningún registro 23 detrás: qué clase de apunte es y las referencias, sin los ceros de relleno
                c["movimientos"][-1]["de"] = " ".join([COMUNES.get(l[22:24], ""), *(x for x in (l[52:64].strip(), l[64:80].strip()) if x.strip("0 "))]).strip()
            elif que == "23":
                c["movimientos"][-1]["texto"] += [l[4:42], l[42:80]]
            elif que == "33":  # el banco dice cuánto suma todo: si no sale, falta algo
                for signo, donde in ((-1, 20), (1, 39)):
                    suyos = [m["importe"] for m in c["movimientos"] if m["importe"] * signo > 0]
                    if round(sum(suyos) * signo * 100) != int(l[donde + 5:donde + 19]):
                        raise NoSeEntiende("Los movimientos no suman lo que dice el propio fichero: está incompleto. Vuelve a descargarlo.")
                if round(saldo * 100) != int(l[59:73]) * {"1": -1, "2": 1}[l[58]]:
                    raise NoSeEntiende("El saldo final no cuadra con los movimientos: el fichero está incompleto. Vuelve a descargarlo.")
    except (ValueError, KeyError, TypeError, IndexError):
        raise NoSeEntiende(f"El fichero parece de Norma 43, pero la línea {n} no se entiende. Vuelve a descargarlo.") from None
    for c in cuentas:
        # el que escribe el concepto seguido no usa un campo sin haber llenado el de antes; el que pone una cosa en cada uno (qué es y de quién), sí
        seguido = all(len(a.rstrip()) >= 37 or not z.strip() for m in c["movimientos"] for a, z in zip(m["texto"], m["texto"][1:]))
        for m in c["movimientos"]:
            m["texto"] = _de_corrido(m["texto"], seguido) or m["de"]
            del m["de"]
        c["movimientos"] = [m for m in c["movimientos"] if m["importe"]]
    return cuentas


def _de_corrido(campos, seguido=True):
    """El concepto de un movimiento de Norma 43, que va en campos de 38 letras. Hay bancos que lo escriben `seguido` y parten la palabra donde cae («DISTR» e «IBUCIONES»), y
    el programa ya no sabía de quién era: si el campo llega lleno a su última letra y el siguiente empieza por otra (o cifra con cifra), es la misma palabra."""
    sale = ""
    for antes, x in zip([""] + campos, campos):
        a, z = antes[37:38], x[:1]
        sale += x if seguido and (a.isalpha() and z.isalpha() or a.isdigit() and z.isdigit()) else " " + x
    return " ".join(sale.split())


def _camt053(crudo):
    """El extracto en XML de la ISO 20022: una cuenta por `Stmt`, con sus apuntes contabilizados y el saldo de antes y de después."""
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)", crudo.replace(b"\0", b"")):  # un extracto no los lleva y sirven para colgar el programa
        raise NoSeEntiende("Ese fichero no es un extracto del banco.")
    try:
        raiz = ET.fromstring(crudo)
    except (ET.ParseError, LookupError, ValueError):
        raise NoSeEntiende("El extracto está cortado o roto. Vuelve a descargarlo.") from None
    for e in raiz.iter():
        if isinstance(e.tag, str):
            e.tag = e.tag.rsplit("}", 1)[-1]
    try:
        return [_extracto_iso(e) for e in raiz.iter() if e.tag in ("Stmt", "Rpt")]
    except (AttributeError, KeyError, TypeError, ValueError):
        raise NoSeEntiende("Al extracto en XML le falta algo que tenía que llevar. Vuelve a descargarlo.") from None


def _extracto_iso(stmt):
    def con_signo(e):
        if not re.fullmatch(r"\d{1,13}(\.\d{0,5})?", n := e.findtext("Amt").strip(), re.ASCII):
            raise ValueError(n)
        return round(float(n) * {"CRDT": 1, "DBIT": -1}[e.findtext("CdtDbtInd").strip()], 2)

    iban = re.sub(r"\s", "", stmt.findtext("Acct/Id/IBAN") or stmt.findtext("Acct/Id/Othr/Id") or "")
    saldos = {(x.findtext("Tp/CdOrPrtry/Cd") or ""): x for x in stmt.findall("Bal")}
    monedas = {x.get("Ccy") for x in stmt.iterfind("Ntry/Amt")} | {x.find("Amt").get("Ccy") for x in saldos.values()}
    c = {"cuenta": iban[4:12] + iban[14:] if re.fullmatch(r"ES\d{22}", iban) else iban, "movimientos": [], "saltadas": 0, "sin_hacer": 0, "otras": {}}
    if monedas - {"EUR", None}:
        return c | {"otras": Counter(x.find("Amt").get("Ccy") for x in stmt.findall("Ntry"))}
    for n in stmt.findall("Ntry"):
        if (n.findtext("Sts/Cd") or n.findtext("Sts") or "BOOK").strip() != "BOOK":
            c["sin_hacer"] += 1
            continue
        fecha = next((f for x in ("BookgDt", "ValDt") for y in ("Dt", "DtTm") if (f := _fecha(n.findtext(f"{x}/{y}")))), "")
        importe = con_signo(n)
        quien = "Cdtr" if importe < 0 else "Dbtr"  # el otro: a quien se paga o quien paga
        textos = [n.findtext("AddtlNtryInf")]
        for t in n.findall("NtryDtls/TxDtls")[:3]:
            textos += [t.findtext(f"RltdPties/{quien}/Nm") or t.findtext(f"RltdPties/{quien}/Pty/Nm"), *(x.text for x in t.findall("RmtInf/Ustrd")),
                       *(x.text for x in t.findall("RmtInf/Strd/CdtrRefInf/Ref")), t.findtext("AddtlTxInf")]
        if not fecha:
            c["saltadas"] += 1
        elif importe:
            c["movimientos"].append({"fecha": fecha, "texto": " | ".join(dict.fromkeys(" ".join(x.split()) for x in textos if x and x.strip())), "importe": importe})
    c["movimientos"].sort(key=lambda m: m["fecha"])
    antes, despues = (next((con_signo(saldos[k]) for k in ks if k in saldos), None) for ks in (("OPBD", "PRCD"), ("CLBD",)))
    if antes is not None:
        for m in c["movimientos"]:
            antes = m["saldo"] = round(antes + m["importe"], 2)
        if despues is not None and antes != despues and not c["saltadas"]:
            raise NoSeEntiende("El saldo final no cuadra con los movimientos: el fichero está incompleto. Vuelve a descargarlo.")
    return c


class _Tablas(HTMLParser):
    """Las filas de las tablas de una página web, o del Excel en XML de 2003: muchos bancos llaman «.xls» a una cosa o a la otra."""

    def __init__(self):
        super().__init__()
        self.filas, self.celda = [[]], None

    def handle_starttag(self, etiqueta, atributos):
        def cuantas(que):
            n = (dict(atributos).get(que) or "")[:2]
            return int(n) if re.fullmatch(r"\d+", n, re.ASCII) else 0
        if etiqueta in ("tr", "row"):
            if len(self.filas) < MAX_FILAS:
                self.filas.append([])
            self.celda = None
        elif etiqueta in ("td", "th", "cell"):
            fila, self.celda = self.filas[-1], None
            if len(fila) >= MAX_COLUMNAS:  # una página hecha para colgar el programa: la manda un cliente por el portal, y se lee al llegar
                return
            fila += [""] * (cuantas("ss:index") - 1 - len(fila))  # el Excel en XML se salta las celdas vacías y dice por cuál va
            self.celda = len(fila)
            fila += [""] * max(1, cuantas("colspan"), cuantas("ss:mergeacross") + 1)
        elif etiqueta == "br":
            self.handle_data(" ")

    def handle_endtag(self, etiqueta):
        if etiqueta in ("td", "th", "tr", "table", "cell", "row"):
            self.celda = None

    def handle_data(self, texto):
        if self.celda is not None and len(self.filas[-1][self.celda]) < MAX_LETRAS:
            self.filas[-1][self.celda] += texto


def _html(texto):
    t = _Tablas()
    t.feed(texto)
    if not _titulos(t.filas):
        if not re.search(r"<(html|table|\w+:workbook|workbook)\b", texto, re.I):
            raise NoSeEntiende("Ese fichero no es un extracto del banco. Si es una factura electrónica, añádela en «Facturas».")
        raise NoSeEntiende("Ese fichero es una página web, aunque no lo parezca por el nombre. Ábrelo con Excel, guárdalo como .xlsx y vuelve a elegirlo.")
    return t.filas


MAX_FILAS, MAX_COLUMNAS = 100_000, 500  # de un Excel: ningún extracto ni ningún libro llega
MAX_LETRAS = 5000  # en una casilla de una página web
MAX_ABIERTO = 300_000_000  # bytes de lo que lleva dentro un Excel, que va comprimido


def _vacia(v):
    return v is None or isinstance(v, str) and not v.strip()


def excel(crudo):
    """[(título, filas)] de las hojas de un .xlsx, lo que ocupan de verdad. Lo que dice la hoja que ocupa no siempre lo es (hay programas que ponen «A1», y no
    se leía nada más), y basta una celda perdida en la última esquina, que son 17.000 millones, para dejar el ordenador sin memoria."""
    import openpyxl

    with zipfile.ZipFile(io.BytesIO(crudo)) as z:
        if sum(x.file_size for x in z.infolist()) > MAX_ABIERTO:  # unos kilobytes pueden llevar gigas: uno así, mandado por el portal, dejaba sin memoria a quien lo añadía
            raise NoSeEntiende("Ese Excel es demasiado grande.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sale = []
        for h in openpyxl.load_workbook(io.BytesIO(crudo), data_only=True, read_only=True).worksheets:
            h.reset_dimensions()
            filas = []
            for fila in h.iter_rows(max_row=MAX_FILAS, values_only=True):
                ancho = min(len(fila), MAX_COLUMNAS)
                while ancho and _vacia(fila[ancho - 1]):
                    ancho -= 1
                filas.append(list(fila[:ancho]))
            while filas and not filas[-1]:
                filas.pop()
            ancho = max(map(len, filas), default=0)
            sale.append((h.title, [x + [None] * (ancho - len(x)) for x in filas]))
        return sale


def _xlsx(crudo):
    try:
        return excel(crudo)
    except Exception:
        raise NoSeEntiende("No se puede abrir ese Excel. Vuelve a descargarlo.") from None


def _xls(crudo):
    import xlrd

    try:
        with open(os.devnull, "w") as nada:
            w = xlrd.open_workbook(file_contents=crudo, logfile=nada)
        return [(h.name, [[xlrd.xldate_as_datetime(x.value, w.datemode) if x.ctype == 3 else x.value for x in h.row(i)] for i in range(h.nrows)]) for h in w.sheets()]
    except Exception:
        raise NoSeEntiende("No se puede abrir ese Excel. Vuelve a descargarlo.") from None


def _libro(hojas):
    """Las cuentas de todas las hojas que traen movimientos: hay quien los guarda con un mes en cada una, y solo se leía la primera sin decirlo. Las que son de la misma
    cuenta y de otros días van seguidas, como un solo extracto (si no dicen cuál, cuando el saldo de una sigue al de la otra); de las demás, ya mirará `Banco` si son lo
    mismo. La que no se entiende no impide añadir las otras: puede ser un resumen que se ha hecho la persona."""
    con = [(titulo, filas) for titulo, filas in hojas if _titulos(filas)]
    if len(con) < 2:
        return _tabla((con or hojas or [("", [])])[0][1])
    sale, leidas, mal = [], [], []
    for titulo, filas in con:
        try:
            suyas = _tabla(filas)
        except NoSeEntiende as e:
            mal.append(f"En la hoja «{titulo}», {str(e)[0].lower()}{str(e)[1:]}")
            continue
        leidas += [titulo] * any(c["movimientos"] for c in suyas)
        for c in suyas:
            dias = {m["fecha"] for m in c["movimientos"]}
            for x in sale:
                otros = {m["fecha"] for m in x["movimientos"]}
                if x["cuenta"] == c["cuenta"] and (not dias or not otros or (max(otros) < min(dias) or max(dias) < min(otros)) and (
                        c["cuenta"] or saltos(x["movimientos"] + c["movimientos"])[0] <= saltos(x["movimientos"])[0] + saltos(c["movimientos"])[0])):
                    for k, v in c.items():
                        x[k] = v if k == "cuenta" else x[k] + v if k in x else v
                    break
            else:
                sale.append(c)
    if not leidas and mal:
        raise NoSeEntiende(mal[0])
    if len(leidas) > 1:  # que se vea si alguna no era del banco
        mal.append(f"Se han leído {len(leidas)} hojas del Excel: " + (seguidos([f"«{t}»" for t in leidas]) if len(leidas) < 5 else f"de «{leidas[0]}» a «{leidas[-1]}»") + ".")
    sale[0].setdefault("notas", []).extend(mal)
    return sale


def filas_csv(texto, separador):
    """Las filas de un CSV, del banco o de otro programa. El que guarda el Excel de un Mac acaba los renglones con un «\\r», que Python no admite. Y unas
    comillas que se abren y no se cierran (un concepto cortado a los treinta caracteres) se tragan los renglones de debajo sin decir nada: si uno a uno
    salen más filas enteras, es eso y no una casilla con varios renglones."""
    csv.field_size_limit(2**31 - 1)  # si no, con 131.072 letras en una casilla falla (las que se tragan unas comillas sin cerrar). Vale para todo el programa
    lee = lambda renglones, **mas: list(csv.reader(renglones, delimiter=separador, **mas))
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")
    filas = lee(io.StringIO(texto))
    if not any("\n" in v for x in filas for v in x):
        return filas
    sueltas = [x for r in texto.split("\n") for x in lee([r], **({"quoting": csv.QUOTE_NONE} if r.count('"') % 2 else {})) or [[]]]
    ancho = Counter(len(x) for x in sueltas if len(x) > 1).most_common(1)
    enteras = lambda filas: sum(len(x) == ancho[0][0] for x in filas) if ancho else 0
    return sueltas if enteras(sueltas) > enteras(filas) else filas


def _csv(texto):
    """El separador bueno es el que deja encontrar los títulos."""
    for s in ";\t,|":
        filas = filas_csv(texto, s)
        if _titulos(filas):
            return filas
    return []


def _llano(v):
    return " ".join(str(v or "").lower().translate(str.maketrans("áàéèíïóòúüç", "aaeeiioouuc")).split()).rstrip(":")


def _en_dos_filas(arriba, abajo):
    """Los títulos partidos en dos filas («Fecha | | Importe |» y debajo «Operación | Valor | Cargo | Abono»), en una; None si la de abajo no es de títulos. Con los de
    arriba solos, los pagos entraban como dinero cobrado y lo cobrado desaparecía."""
    suyos = [_llano(v) for v in abajo]
    if not any(suyos) or any(re.search(r"\d", x) for x in suyos):
        return None
    sale, encima = [], ""
    for i in range(max(len(arriba), len(suyos))):
        a, x = _llano(arriba[i]) if i < len(arriba) else "", suyos[i] if i < len(suyos) else ""
        encima = a or encima  # una casilla combinada deja en blanco las que tapa
        sale.append(next((t for t in (f"{encima} {x}", x) if t in TITULOS), a or x) if x else a)
    return sale


def _titulos(filas):
    """(la última fila de los títulos, {qué: columna}, columnas de texto, los títulos) o None."""
    def leidos(n, t):
        t = t or []
        c = {que: next(t.index(x) for x in nombres if x in t) for que, nombres in COLUMNAS.items() if any(x in t for x in nombres)}
        textos = [i for i, x in enumerate(t) if x in TEXTOS]
        return (n, c, textos, t) if "fecha" in c and textos and ("importe" in c or "cargo" in c and "abono" in c) else None

    en_dos = lambda n: leidos(n + 1, _en_dos_filas(filas[n], filas[n + 1])) if n + 1 < len(filas) else None
    for n, fila in enumerate(filas[:40]):
        if dos := en_dos(n):  # la de arriba puede ser cualquier cosa (el nombre del banco, una en blanco) y los títulos seguir en la siguiente
            return en_dos(n + 1) or dos
        if una := leidos(n, [_llano(v) for v in fila]):
            return una
    return None


def _mes_delante(filas, i):
    """Si las fechas de esa columna van con el mes delante, como en Estados Unidos: alguna no puede leerse de otra manera (11/16/2026) y ninguna lo desmiente. Leídas del revés,
    las que se podían entraban con otra fecha y las demás se perdían."""
    dichas = [m for f in filas if i < len(f) and (m := re.match(r"(\d{1,2})[/.-](\d{1,2})[/.-]\d", str(f[i] or "").strip()))]
    return any(int(m[2]) > 12 for m in dichas) and all(int(m[1]) <= 12 for m in dichas)


def _fecha(v, mes_delante=False):
    if isinstance(v, date):
        return v.isoformat()[:10] if v.year in AÑOS else ""
    s = str(v or "").strip()
    m = re.match(r"(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})(?!\d)", s)
    a, mes, d = m.groups() if m else (0, 0, 0)
    if not m:
        m = re.match(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?!\d)", s)
        if m:
            d, mes, a = (m[2], m[1], m[3]) if mes_delante else m.groups()
        elif m := re.match(r"(\d{1,2})[ /.-]+(?:de )?([a-z]+)[ /.-]+(?:de )?(\d{4}|\d{2})(?!\d)", _llano(s)):  # «2 nov 2026», «02-nov-26», «2 de noviembre de 2026»
            d, mes, a = m[1], next((n for n, x in enumerate(MESES, 1) if re.match(x, m[2])), 0), m[3]
        else:
            return ""
    try:
        f = date(int(a) + (2000 if len(str(a)) == 2 else 0), int(mes), int(d))
    except ValueError:
        return ""
    return f.isoformat() if f.year in AÑOS else ""


def _importe(v):
    if isinstance(v, (int, float)):
        return cantidad(v)
    s = str(v or "").replace("−", "-").replace("\xa0", " ").strip()
    # hay bancos que ponen el signo detrás («700,00-»), un menos entre paréntesis («(700,00)») o un guion donde no hay importe
    s = re.sub(r"^\(([\d., ]+(?:€|EUR)?)\)$", r"-\1", re.sub(r"^([\d., ]+)([+-])\s*(€|EUR)?$", r"\2\1", s))
    return 0 if re.fullmatch("[-–—]+", s) else cantidad(s.lstrip("+").strip())


def _lado(v):
    """«Cargos» y «cargo» dicen lo mismo."""
    return re.sub(r"(?<=[a-z]{3})s$", "", _llano(v))


def _signo_aparte(filas, c, titulos, mes_delante=False):
    """(columna, {lo que pone: -1 o 1}) de la que dice si cada importe sale o entra, si van todos sin signo; None si no la hay. Sin mirarla, todo lo pagado contaba como cobrado."""
    con = [f for f in filas if max(c["importe"], c["fecha"]) < len(f) and _fecha(f[c["fecha"]], mes_delante) and _importe(f[c["importe"]])]
    if any(_con_su_signo(f[c["importe"]]) for f in con):
        return None
    for i in range(max(map(len, con), default=0)):
        pone = {_lado(f[i]) if i < len(f) else "" for f in con}
        if i in (c["fecha"], c["importe"], c.get("saldo")) or pone <= SIN_DECIRLO and not DEL_SIGNO.search(titulos[i] if i < len(titulos) else ""):
            continue
        sirven = [s for s in SIGNOS if pone <= s.keys()]
        if sirven and all(s[x] == sirven[0][x] for s in sirven for x in pone):
            return i, sirven[0]
    return None


def _con_su_signo(v):
    """Si ese importe dice si sale o entra: va en negativo o con un «+» delante o detrás."""
    return (_importe(v) or 0) < 0 or bool(re.search(r"^\+|\+\s*(€|EUR)?$", str(v or "").strip()))


def _por_dias(movimientos):
    """[(día, lo que suma, los saldos que trae)], en céntimos, del más antiguo al más nuevo."""
    dias = {}
    for m in movimientos:
        d = dias.setdefault(m["fecha"], [0, set()])
        d[0] += round(m["importe"] * 100)
        d[1] |= {round(m["saldo"] * 100)} if m.get("saldo") is not None else set()
    return [(dia, *d) for dia, d in sorted(dias.items())]


def al_acabar_el_dia(movimientos):
    """[(día, lo que suma, el saldo que deja o None)], en céntimos, si el banco da un solo saldo al día (en todas sus filas o en una); si no, nada."""
    dias = _por_dias(movimientos)
    return [(dia, suma, next(iter(s), None)) for dia, suma, s in dias] if len(dias) < len(movimientos) and all(len(s) < 2 for *_, s in dias) else []


def saltos(movimientos):
    """(en cuántos pasos de uno a otro el saldo no cambia lo que dice el importe, de cuántos). Da igual en qué orden vengan los de un mismo día. Los bancos que dan un solo
    saldo al día se miran por días enteros, y una columna con el mismo saldo en todos (el de hoy) no dice nada."""
    cent = lambda n: round(n * 100)
    con = [m for m in movimientos if m.get("saldo") is not None]
    if len({cent(m["saldo"]) for m in con}) < 2:
        return 0, 0
    uno_a_uno = max(0, sum((Counter(cent(m["saldo"] - m["importe"]) for m in con) - Counter(cent(m["saldo"]) for m in con)).values()) - 1)
    fallan = pasos = van = 0
    antes = None  # con cuánto puede haber acabado el último día que trae saldo: no se sabe cuál de los suyos es el último
    for _, suma, suyos in _por_dias(movimientos):
        van += suma
        if suyos:
            if antes is not None:
                siguen = {s for s in suyos if s - van in antes}
                fallan, pasos, suyos = fallan + (not siguen), pasos + 1, siguen or suyos
            antes, van = suyos, 0
    return (fallan, pasos) if al_acabar_el_dia(movimientos) or pasos > 2 and fallan * (len(con) - 1) < uno_a_uno * pasos else (uno_a_uno, len(con) - 1)


def no_casan(fallan, pasos):
    """Si son demasiados los pasos en que el saldo no sigue (`saltos`): unos pocos son días que faltan, y ya los dice `Banco.huecos`; más, que algo está mal leído."""
    return fallan > 1 and fallan * 3 > pasos or fallan + 1 > max(5, (pasos + 1) // 10)


def _ordenes(movimientos):
    """[[(movimiento, su importe, lo que cambia el saldo con él)]], en céntimos, en las maneras en que pueden ir del más antiguo al más nuevo: como están, del revés, y con lo de cada
    día en el otro orden que los días, que hay quien los da así."""
    cent = lambda n: round(n * 100)
    por_dia = [m for _, dia in groupby(movimientos, key=lambda m: m["fecha"]) for m in [*dia][::-1]]
    return [[(m, cent(m["importe"]), cent(m["saldo"]) - cent(a["saldo"])) for a, m in zip(l, l[1:])]
            for l in (movimientos, movimientos[::-1], por_dia, por_dia[::-1]) if l[0]["fecha"] <= l[-1]["fecha"]]


def al_contrario(movimientos):
    """Si el saldo dice lo contrario de lo que se leyó: baja, y justo en eso, con varios que entraron como cobros (o al revés). Que falten movimientos no da eso."""
    con = [m for m in movimientos if m["saldo"] is not None]
    return bool(con) and max(sum(-n == cambia for _, n, cambia in l) for l in _ordenes(con)) > 1


def _por_los_saldos(movimientos, sin_signo):
    """(Los movimientos con el signo que dicen los saldos, lo que hay que decir) si con el signo que traen no van de uno a otro y con el de los saldos sí, y todos: si falta
    alguno, un signo mal leído no se distingue de un hueco (la cuenta de ahorro a la que le falta un mes). Si no, None. O van todos al revés (el Debe y el Haber de una
    contabilidad) o, si el fichero los trae `sin_signo`, cada uno entra o sale según suba o baje lo que había; del más antiguo no lo dice nadie, y se queda fuera."""
    if len(movimientos) < 2 or any(m["saldo"] is None or m["comision"] or m["neto"] is not None for m in movimientos):
        return None
    ordenes = _ordenes(movimientos)
    if any(all(n == cambia for _, n, cambia in l) for l in ordenes):
        return None
    if not sin_signo and any(len(l) > 1 and all(-n == cambia for _, n, cambia in l) for l in ordenes):
        return [m | {"importe": -m["importe"]} for m in movimientos], "El fichero escribe al revés lo que sale y lo que entra: se ha sabido por el saldo que deja cada uno."
    if sin_signo and (bueno := next((l for l in ordenes if all(abs(n) == abs(cambia) for _, n, cambia in l)), None)):
        de = {id(m): cambia / 100 for m, _, cambia in bueno}
        el = next(m for m in movimientos if id(m) not in de)
        return [m | {"importe": de[id(m)]} for m in movimientos if id(m) in de], (
            f"El fichero no dice qué importes salen y cuáles entran: se ha sabido por el saldo que deja cada uno. Del más antiguo (el {fecha_escrita(el['fecha'])}, "
            f"«{el['texto'][:60]}», de {eur(abs(el['importe']))}) no se puede saber, y no se ha añadido: descarga el extracto desde unos días antes y añádelo también.")
    return None


def _algo_sale(movimientos):
    """Si, con todos los importes entrando, algún día el saldo sube menos de lo que suman: algo de eso salió, o falta un pago. Lo que no se ve de lo que entra solo lo sube más."""
    antes, van = None, 0
    for _, suma, suyos in _por_dias(movimientos):
        van += suma
        if suyos:
            if antes is not None and max(suyos) - van < antes:
                return True
            antes, van = min(suyos), 0
    return False


def _donde_no_casa(movimientos):
    """El primer sitio en que se ve, para que quien ha elegido el fichero lo pueda mirar."""
    con = [m for m in movimientos if m["saldo"] is not None]
    mal = min(([(a, m) for a, m in zip(l, l[1:]) if round(a["saldo"] + m["importe"] - m["saldo"], 2)] for l in (con, con[::-1])), key=len)
    if not mal:
        return ""
    a, m = mal[0]
    return f" (el {fecha_escrita(m['fecha'])}, «{m['texto'][:60]}» es de {eur(m['importe'])} y el saldo pasa de {eur(a['saldo'])} a {eur(m['saldo'])})"


def _tabla(filas):
    """[{"cuenta", "movimientos", …}]: una, o más si el fichero dice de qué producto es cada fila (los ahorros y bolsillos de Revolut, que
    llevan su propio saldo)."""
    donde = _titulos(filas)
    if not donde:
        raise NoSeEntiende("No encuentro las columnas de fecha, concepto e importe. Descarga el extracto en Excel, CSV o Norma 43, sin cambiar los títulos.")
    n, c, textos, titulos = donde
    arriba = " ".join(str(v or "") for f in filas[:n] for v in f)
    # el IBAN o el número de cuenta, con espacios, guiones o puntos entre sus partes («ES00-1111-2222-00-3333334444» no se reconocía, y el
    # mismo extracto en otro formato entraba como si fuera de otra cuenta)
    m = re.search(r"(?:ES\d\d[ \xa0.-]?)?(\d{4})[ \xa0.-]?(\d{4})[ \xa0.-]?(\d\d)[ \xa0.-]?(\d{2})[ \xa0.-]?(\d{4})[ \xa0.-]?(\d{4})(?!\d)", arriba)
    cuenta = m[1] + m[2] + m[4] + m[5] + m[6] if m else ""  # sin los dígitos de control, como en Norma 43
    en_euros = "importe" in c and re.search(r"eur|€", titulos[c["importe"]])  # lo dice el título: la moneda es la de lo que se compró
    al_acabar = re.search(r"complet|finaliz|settle", titulos[c["fecha"]])  # el día en que se hizo: en blanco, no se ha hecho
    mes_delante = _mes_delante(filas[n + 1:], c["fecha"])
    aparte = _signo_aparte(filas[n + 1:], c, titulos, mes_delante) if "importe" in c else None
    sin_signo = "importe" in c and not aparte and not any(_con_su_signo(f[c["importe"]]) for f in filas[n + 1:] if c["importe"] < len(f))
    cuentas = {}
    for f in filas[n + 1:]:
        def de(que):
            return f[c[que]] if que in c and c[que] < len(f) else None

        def numero(que):  # una casilla de saldo en blanco (un apunte pendiente) no es un saldo de cero: no se sabe
            return _importe(de(que)) if str(de(que) if de(que) is not None else "").strip() else None
        if "importe" in c:
            crudos, importe = [de("importe")], _importe(de("importe"))
            if aparte and importe is not None:
                signo = aparte[1].get(_lado(f[aparte[0]]) if aparte[0] < len(f) else "")
                importe = signo and signo * importe
        else:  # unos bancos ponen los cargos en negativo y otros no
            crudos, (cargo, abono) = [de("cargo"), de("abono")], (_importe(de("cargo")), _importe(de("abono")))
            importe = None if cargo is None or abono is None else round(abs(abono) - abs(cargo), 2)
        fecha = _fecha(de("fecha"), mes_delante)
        texto = " | ".join(dict.fromkeys(" ".join(str(f[i]).split()) for i in textos if i < len(f) and str(f[i] or "").strip()))
        if not any(str(x if x is not None else "").strip() for x in crudos):
            if not fecha or numero("saldo") is None or "saldo" in _llano(texto):
                continue  # filas vacías o de adorno, o la del saldo anterior
            importe = None  # con su fecha y su saldo es un movimiento, y su importe no se ha encontrado
        producto = " ".join(str(de("producto") or "").split())
        suya = "" if _llano(producto) in LA_CUENTA else producto
        x = cuentas.setdefault(suya, {"cuenta": suya or cuenta, "movimientos": [], "saltadas": 0, "sin_hacer": 0, "otras": Counter()})
        moneda = str(de("moneda") or "").strip().upper()
        pendiente = bool(SIN_HACER.match(_llano(de("estado"))) or al_acabar and not str(de("fecha") or "").strip())
        if re.fullmatch(r"[A-Z]{3}", moneda) and moneda != "EUR" and not en_euros:
            x["otras"][moneda] += 1
        elif pendiente and (not fecha or numero("saldo") is None):
            x["sin_hacer"] += 1
        elif not fecha or importe is None:
            x["saltadas"] += 1
            x.setdefault("malas", [" | ".join(" ".join(str(v).split()) for v in f if not _vacia(v))[:200]])
        else:
            x["movimientos"].append({"fecha": fecha, "texto": texto or " ".join(str(de("tipo") or "").split()), "importe": importe, "saldo": numero("saldo"),
                                     "comision": numero("comision") or 0, "neto": numero("neto"), "pendiente": pendiente})
    for x in cuentas.values():
        leidos = x["movimientos"]
        x["movimientos"], quietas = _apuntes(leidos, "saldo" in c)
        fallan, pasos = saltos(x["movimientos"])
        if (fallan or sin_signo) and (dicho := _por_los_saldos(leidos, sin_signo)):
            con_signo, nota = dicho
            (x["movimientos"], quietas), x["notas"] = _apuntes(con_signo, True), [nota]
        elif pasos and sin_signo and _algo_sale(x["movimientos"]):
            raise NoCasa("No se ha añadido nada: ese fichero no dice qué importes salen y cuáles entran, y por el saldo tampoco se sabe, porque no va seguido de un movimiento al "
                         "siguiente (puede que falten algunos). Descárgalo entero, o en otro formato del banco (Norma 43, si lo tiene).")
        elif no_casan(fallan, pasos):
            raise NoCasa(f"No se ha añadido nada: los importes de ese fichero no casan con su columna del saldo{_donde_no_casa(x['movimientos'])}. O le faltan movimientos, "
                         "si está filtrado o le has quitado filas, o el programa no entiende sus columnas. Descárgalo entero, o en otro formato del banco (Norma 43, si lo "
                         "tiene). Si esa columna es otra cosa y no el saldo que queda tras cada movimiento, bórrala y vuelve a añadirlo.")
        elif sin_signo and not pasos and (pago := next((t for m in x["movimientos"] if UN_PAGO.search(t := _llano(m["texto"])) and not NO_LO_ES.search(t)), "")):
            x["notas"] = [f"Todo lo de ese fichero entra como dinero cobrado, también «{next(m['texto'] for m in x['movimientos'] if _llano(m['texto']) == pago)[:60]}»: no dice qué "
                          "importes salen, y por el saldo no se puede saber. Si eso es un pago, quita el extracto y descárgalo en otro formato del banco (Norma 43, si lo tiene)."]
        x["sin_hacer"] += quietas
    return list(cuentas.values()) or [{"cuenta": cuenta, "movimientos": [], "saltadas": 0}]


def _apuntes(filas, con_saldo):
    """(Los movimientos de una cuenta, cuántas filas pendientes no han llegado a mover el saldo). La comisión que va en su columna es otro
    movimiento: el pago de una factura sigue siendo de lo que dice la factura. Casi todos la escriben para restarla, pero hay quien la pone
    en negativo y quien ya la ha contado en el importe: lo dicen el neto o los saldos."""
    def pasos(l):
        return [(a, m) for a, m in zip(l, l[1:]) if a["saldo"] is not None and m["saldo"] is not None]

    def casan(l, comision):
        return sum(round(m["saldo"] - a["saldo"] - m["importe"] - comision(m), 2) == 0 for a, m in pasos(l))

    formas = (lambda m: -abs(m["comision"]), lambda m: m["comision"], lambda m: 0)
    orden, comision = max(((l, f) for l in (filas, filas[::-1]) for f in formas), key=lambda x: casan(*x))
    quietas, sale, fuera = {id(m) for a, m in pasos(orden) if a["saldo"] == m["saldo"]}, [], 0
    for m in filas:
        if m["pendiente"] and id(m) in quietas:
            fuera += 1
            continue
        menos, saldo = round(m["neto"] - m["importe"], 2) if m["neto"] is not None else comision(m), m["saldo"]
        for texto, importe, queda in ((m["texto"], m["importe"], saldo if saldo is None else round(saldo - menos, 2)),
                                      ("Comisión del banco" if m["importe"] else f"Comisión del banco | {m['texto']}", menos, saldo)):
            if importe:
                sale.append({"fecha": m["fecha"], "texto": texto, "importe": importe} | ({"saldo": queda} if con_saldo else {}))
    return sale, fuera
