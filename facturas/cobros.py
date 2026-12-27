"""Quién debe dinero al negocio: qué facturas emitidas se han cobrado, cuáles no y desde cuándo.

- Se sigue el cobro de las facturas completas (un tique se cobra en el momento): su total menos la retención (y más el IVA de la
  ventanilla única), con lo que le quitan o le añaden sus rectificativas. Los honorarios de un despacho se siguen en su pantalla (`honorarios`):
  de aquí solo usan el banco, que casa sus cobros como los demás.
- Está cobrada por lo que dice el banco (`casar`: la entrada que coincide en importe y nombra al cliente o la factura pasa sola; lo demás
  se propone y lo decide una persona), por lo que marca una persona (efectivo, otra cuenta: la tabla `cobros`) y, en el criterio de caja,
  por lo escrito en «Cobros y pagos» del trimestre, que manda sobre lo demás.
- Vence a los días que se dicen en «Datos para emitir». Solo entonces se avisa de las vencidas: quien cobra en el momento no lo dice, y
  no tiene que ir marcando nada. Sin pacto, entre empresas son 30 días (art. 4.1 de la Ley 3/2004).
- El IRPF y, fuera del criterio de caja, el IVA van por la fecha de la factura: nada de esto los cambia."""
import re
import threading
from collections import Counter
from datetime import date, timedelta

from .banco import DE_REMESA, Banco, _juntas, clave, dia, palabras, quien_sale
from .bandeja import quieta
from .comprobar import fecha_escrita, fecha_iso
from .emitir import NoSePuede
from .importes import cantidad, solo_codigo_nif
from .importes import eur as _eur

MEDIOS = {"transferencia": "Transferencia a otra cuenta", "efectivo": "Efectivo", "tarjeta": "Tarjeta", "domiciliacion": "Domiciliación",
          "cheque": "Cheque", "": "Otra forma"}
VENTANA = (-10, 400)  # días desde la factura hasta que entra el dinero: los clientes tardan más en pagar que uno mismo
CERCA = 10  # días entre lo que se marcó a mano y la entrada del banco para tomarlos por el mismo cobro, o desde el cargo de un recibo hasta que lo abona
# lo que en el texto del banco (en mayúsculas y sin signos) puede ser el número de una factura: entero, con el año de su serie («F2026 00012»,
# «2026 12»), o como lo dice la gente («FACTURA 12», «FRA N 12»). Un número suelto no vale: puede ser cualquier cosa. Lo que sigue
# con otro número corto es una fecha
ENTERO = re.compile(r"(?<![A-Z0-9])(?=([A-Z]*)(20[0-9]{2}) ?([0-9]+)(?![0-9])(?! [0-9]{1,2}\b))")
DICHO = re.compile(r"\b(?=(?:FACTURA|FACT|FAC|FRA)S?(?: (?:NUMERO|NUM|NRO|NO|N|DE))* ?(?:([A-Z]+) ?)?([0-9]+)(?![0-9])(?! [0-9]{1,2} (?:20)?[0-9]{2}\b))")
_turno = threading.Lock()


def preparar_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS cobros (n INTEGER PRIMARY KEY AUTOINCREMENT, numserie TEXT NOT NULL, fecha TEXT, importe REAL,
        medio TEXT, creado TEXT DEFAULT CURRENT_TIMESTAMP)""")


# ------------------------------------------------------------ las facturas y lo que ya se sabe de su cobro
def facturas(b):
    """[{id (el número), fecha, vence, nif, nombre, total, falta, caja, parte, marcas: [(n, fecha, importe)], cobros: [{fecha, importe, medio, de, n}]}]
    de las facturas cuyo cobro se sigue, de la más nueva a la más vieja. `total` es lo que paga el cliente (sin la retención, con los suplidos y
    sin la provisión que se le descuenta); `falta` es sin contar el banco; `caja`, si su año va por el criterio de caja; `marcas`, lo marcado a
    mano que pudo entrar en el banco (lo de efectivo no); `parte`, la del precio que no estaba ya pagada con su provisión de fondos (`impagos`);
    `escrito`, si en «Cobros y pagos» de la caja pone algo que se entiende, y `devengada`, el día del concurso del cliente si lo pone. Las de `honorarios`
    solo salen para el banco, si esta carpeta es la del despacho: con `falta` a cero la que allí consta como cobrada, y sin `vence`, que no se avisan aquí."""
    from .caja import NO_SE_COBRA, leer_cobros
    from .emitir import SOLO_IVA, Emision, la_de_aqui
    from .fondos import ya_pagado
    from .honorarios import del_despacho

    e = Emision(b)
    todas = {f["numserie"]: f for f in e.todas() if not f["anulada"]}

    def raiz(f):  # la factura que se rectificó, aunque sea la rectificativa de otra rectificativa
        vistas = set()
        while f and f["tipo"].startswith("R") and f["numserie"] not in vistas:
            vistas.add(f["numserie"])
            f = next((la_de_aqui(r, todas) for r in f.get("rectificadas") or []), None)
        return f

    total, precio = {}, {}
    honorarios = {n for n, f in todas.items() if "honorarios" in (f.get("origen") or {})}
    h = del_despacho(b) if honorarios else None
    (cobradas, con_remesa), en_remesa = (h.cobradas(), h.en_remesas()) if h else (({}, ()), {})
    recibos, devueltos = Counter(x["remesa"] for x in en_remesa.values()), {}
    for x in h.recibos() if h else ():
        if x["devuelto"]:
            devueltos.setdefault(x["factura"], []).append(x["cargo"])
    for f in todas.values():
        if f["tipo"] in SOLO_IVA:  # recuperar el IVA (`impagos`) no quita nada de lo que debe el cliente (art. 80.Cuatro.C de la Ley del IVA)
            continue
        if (de := raiz(f)) and de["tipo"] == "F1" and (h or de["numserie"] not in honorarios):
            n = de["numserie"]
            total[n] = round(total.get(n, 0) + f.get("a_pagar", f["total"]), 2)
            precio[n] = precio.get(n, 0) + f["total"] + f.get("iva_oss", 0) - (f.get("retencion") or {}).get("importe", 0)
    if not total:  # sin mirar los ajustes: la primera vez que se leen se guarda el número de la instalación, y esto solo mira
        return []
    plazo, hojas, a_mano = e.ajustes.get("plazo"), {}, {}
    with b._db() as db:
        preparar_db(db)
        for r in db.execute("SELECT * FROM cobros ORDER BY fecha, n"):
            a_mano.setdefault(r["numserie"], []).append(dict(r))
    sale = []
    for n, debe in total.items():
        f, c = todas[n], todas[n].get("destinatario") or {}
        if n in honorarios:
            sale.append({"id": n, "fecha": f["fecha"], "vence": "", "nif": solo_codigo_nif(c.get("nif")), "nombre": c.get("nombre", ""), "tercero": f"{c.get('nif', '')} {c.get('nombre', '')}".strip(),
                         "total": debe, "cobros": [], "caja": False, "falta": 0 if n in cobradas else debe, "parte": 1, "escrito": False, "devengada": "", "honorarios": True,
                         "marcas": [(f"honorarios {n}", cobradas[n], debe)] if n in cobradas and n not in con_remesa else [],
                         "en_remesa": en_remesa.get(n, {}).get("remesa", ""), "cargo": en_remesa.get(n, {}).get("cargo", ""), "recibos": recibos[en_remesa.get(n, {}).get("remesa", "")],
                         "devueltos": devueltos.get(n, ())})
            continue
        año = int((f.get("fecha_operacion") or f["fecha"])[:4])
        if año not in hojas:
            hojas[año] = b.hoja(año)
        escrito = (hojas[año].get("caja") or {}).get(f"emitida:{n}")
        cobros = [{"fecha": x["fecha"], "importe": x["importe"], "medio": x["medio"], "de": "mano", "n": x["n"]} for x in a_mano.get(n, ())]
        devengada = ""
        if escrito:  # criterio de caja: lo que cuenta para el IVA es lo escrito en el trimestre
            try:
                leidos = leer_cobros(escrito, debe)
                cobros = [{"fecha": d, "importe": i, "medio": "", "de": "trimestre"} for d, i, medio in leidos if medio != NO_SE_COBRA]
                devengada = next((d for d, _, medio in leidos if medio == NO_SE_COBRA), "")
            except ValueError:  # mal escrito: el trimestre lo avisa
                escrito = None
        sale.append({
            "id": n, "fecha": f["fecha"], "vence": f.get("vence") or (_mas(f["fecha"], plazo) if isinstance(plazo, int) else ""),
            "nif": solo_codigo_nif(c.get("nif")), "nombre": c.get("nombre", ""), "tercero": f"{c.get('nif', '')} {c.get('nombre', '')}".strip(),
            "total": debe, "cobros": cobros, "caja": (hojas[año].get("datos") or {}).get("criterio_caja") == "si",
            "falta": round(debe - sum(x["importe"] for x in cobros), 2), "parte": max(0, 1 - ya_pagado(f) / precio[n]) if precio[n] > 0 else 1,
            "escrito": bool(escrito), "devengada": devengada,
            "marcas": [] if escrito else [(x["n"], x["fecha"], x["importe"]) for x in a_mano.get(n, ()) if x["medio"] != "efectivo"]})
    return sale


def en_efectivo(b, año):
    """{NIF: importe} de lo cobrado en efectivo de las facturas emitidas ese año: el 347 lo pide si de uno pasa de 6.000 €."""
    suma = {}
    for f in facturas(b):
        n = sum(x["importe"] for x in f["cobros"] if x["medio"] == "efectivo")
        if n and f["fecha"][:4] == str(año):
            suma[f["nif"]] = round(suma.get(f["nif"], 0) + n, 2)
    return suma


def _mas(fecha, dias):
    return (date.fromisoformat(fecha) + timedelta(days=dias)).isoformat()


def _dias(a, b):
    return dia(a) - dia(b)


def cliente(f):
    return f["nif"] or f["nombre"]


# ------------------------------------------------------------ el banco
def _partes(numserie):
    serie, _, n = numserie.partition("-")
    return serie[:-4], serie[-4:], int(n)


def nombradas(dicho, por_numero):
    """Los números de las facturas que nombra el texto del banco (palabras en mayúsculas). `por_numero`: {el suyo, sin serie: [facturas]}."""
    dice = [(x[1], x[2], int(x[3])) for x in ENTERO.finditer(dicho)] + [(x[1] or "", "", int(x[2])) for x in DICHO.finditer(dicho)]
    return {i for letras, año, n in dice for i in por_numero.get(n, ()) if letras in ("", _partes(i)[0]) and año in ("", _partes(i)[1])}


def casar(entradas, emitidas, falta, alias):
    """De las entradas de dinero sin decidir y las facturas emitidas: ({movimiento: {numserie: importe}} de las que pasan solas, {movimiento:
    [[numserie…]…]} con lo que se propone, {movimiento: nombre del cliente}, {marcas a mano que el banco ya trae}). `falta`: lo que
    queda por cobrar de cada una (se le resta lo que se casa). `alias`: {lo que se repite en el texto: clientes}, de lo ya decidido.

    Pasa sola la que tiene el importe exacto de lo que queda y además nombra la factura o al cliente; con varias iguales (una cuota cada
    mes), la más antigua. Si el texto nombra una factura, solo puede ser esa. La de unos honorarios, solo si la nombra: con la misma cuota cada mes, el
    nombre no dice cuál se paga, y se propone; y la que no nombra a nadie no se propone, que suele ser el abono de una remesa. Lo que abona el banco de los
    recibos de una remesa lo dice siempre una persona (`Banco.abono`, `Banco.cobrar`)."""
    nombres, visto, parejas, solas, ya, dichas = {}, {}, [], {}, {}, set()
    por_numero, de_cliente, orden = {}, {}, {}  # índices: con miles de facturas no se pueden mirar todas en cada entrada
    for i, f in enumerate(emitidas):
        nombres.setdefault(cliente(f), f["nombre"])
        por_numero.setdefault(_partes(f["id"])[2], []).append(f["id"])
        de_cliente.setdefault(cliente(f), []).append(f)
        orden[f["id"]] = i
    con_nif, sale_en = [p for p in nombres if re.fullmatch(r"[A-Z0-9]{9,14}", p)], quien_sale(nombres)

    def vale(m, f):
        return VENTANA[0] <= _dias(m["fecha"], f["fecha"]) <= VENTANA[1] and f["id"] not in (m["decision"] or {}).get("rechazadas", ())

    for m in entradas:
        t = palabras(m["texto"])
        junto = "".join(t)
        numeros = [emitidas[i] for i in sorted(orden[n] for n in nombradas(" ".join(t), por_numero))]
        quien = {p for p in con_nif if p in junto} or alias.get(clave(m["texto"]), set()) or sale_en(t)
        suyas = numeros or sorted((f for p in quien for f in de_cliente.get(p, ())), key=lambda f: orden[f["id"]])
        # lo que pone el banco que es de un recibo no es una transferencia: ni el de uno que ya devolvieron paga nada, ni el único de una remesa es otra cosa que su abono
        recibos = {f["id"]: f["recibos"] for f in suyas if f.get("en_remesa") and m["fecha"] >= f["cargo"]} if (de_recibo := DE_REMESA.search(" ".join(t))) else {}
        suyas = [f for f in suyas if vale(m, f) and recibos.get(f["id"]) != 1 and not (de_recibo and any(0 <= _dias(m["fecha"], c) <= CERCA for c in f.get("devueltos", ())))]
        visto[m["id"]] = (numeros, quien, suyas)
        if (m["decision"] or {}).get("mirar"):  # alguien ha deshecho lo que pasó solo: que lo diga
            continue
        for f in suyas:
            if abs(falta[f["id"]] - m["importe"]) < .005 and (numeros and f["id"] not in recibos or not f.get("honorarios")):
                parejas.append((not numeros, f["fecha"], m["fecha"], str(m["id"]), m, f, None))
            for marca in f["marcas"]:
                if abs(marca[2] - m["importe"]) < .005 and abs(_dias(m["fecha"], marca[1])) <= CERCA:
                    parejas.append((not numeros, f["fecha"], m["fecha"], str(m["id"]), m, f, marca[0]))
        if len(numeros) > 1 and len(suyas) == len(numeros) and abs(sum(falta[f["id"]] for f in suyas) - m["importe"]) < .005 and not recibos:
            solas[m["id"]] = {f["id"]: falta[f["id"]] for f in suyas}  # «facturas 12 y factura 13», y suman lo mismo
            for f in suyas:
                falta[f["id"]] = 0
    for *_, m, f, marca in sorted(parejas, key=lambda p: p[:4]):
        if m["id"] in solas or marca in dichas:
            continue
        if marca is None and abs(falta[f["id"]] - m["importe"]) >= .005:
            continue
        solas[m["id"]] = {f["id"]: m["importe"]}
        if marca is None:
            falta[f["id"]] = 0
        else:
            dichas.add(marca)
    opciones, por_importe = {}, {}
    for f in emitidas:
        if falta[f["id"]] > 0 and not f.get("honorarios"):
            por_importe.setdefault(round(falta[f["id"]] * 100), []).append(f)
    for m in entradas:
        numeros, quien, suyas = visto[m["id"]]
        if m["id"] in solas:
            continue
        debe = round(m["importe"] * 100)
        quedan = [f for f in suyas if falta[f["id"]] > 0] if numeros or quien else [f for f in por_importe.get(debe, ()) if vale(m, f)]
        quedan.sort(key=lambda f: (f["fecha"], f["id"]))
        una = [[f["id"]] for f in quedan if round(falta[f["id"]] * 100) == debe]
        if not una and (numeros or quien):
            una = _juntas(quedan, falta, {f["id"]: cliente(f) for f in quedan}, debe)
            if not una and quedan and falta[quedan[0]["id"]] > m["importe"]:  # menos de lo que debe: a cuenta de la más antigua
                una = [[quedan[0]["id"]]]
        opciones[m["id"]] = una[:3]
        ya[m["id"]] = " o ".join(sorted(nombres[p] for p in quien or {cliente(f) for f in numeros})[:2])
    return solas, opciones, ya, dichas


# ------------------------------------------------------------ cómo está cada una
@quieta
def ver(b, hoy=None):
    """[{id, fecha, vence, nif, nombre, total, falta, caja, cobros, estado, dias}] de las que se siguen, de la más nueva a la más vieja. `estado`:
    «cobrada», «parte», «pendiente» o «devolver» (se cobró y una rectificativa la bajó); `dias`: los que lleva vencida (0 si no)."""
    hoy = (hoy or date.today()).isoformat()
    emitidas, sale = [f for f in Banco(b).emitidas() if not f.get("honorarios")], []
    del_banco, dichas = Banco(b).cobradas() if emitidas else ({}, set())
    for f in emitidas:
        cobros = [x for x in f["cobros"] if x.get("n") not in dichas]
        if not f["escrito"]:
            cobros += [{"fecha": d, "importe": n, "medio": "", "de": "banco", "movimiento": m} for d, n, m in del_banco.get(f["id"], ())]
        falta = round(f["total"] - sum(x["importe"] for x in cobros), 2)
        estado = "cobrada" if abs(falta) < .005 else "devolver" if falta < 0 else "parte" if cobros else "pendiente"
        sale.append({k: f[k] for k in ("id", "fecha", "vence", "nif", "nombre", "total", "caja", "parte", "escrito", "devengada")}
                    | {"falta": falta, "cobros": sorted(cobros, key=lambda x: x["fecha"]), "estado": estado,
                       "dias": max(0, _dias(hoy, f["vence"])) if f["vence"] and falta > 0 else 0})
    return sale


def vencidas(b, hoy=None):
    """Las que ya tenían que estar cobradas y no lo están (enteras)."""
    return [x for x in ver(b, hoy) if x["dias"]]


def para_caja(b):
    """{número de factura: lo que se sabe cobrado, escrito como en «Cobros y pagos»}: en el criterio de caja el IVA va por lo escrito allí, y
    esto se propone para no volver a teclearlo (`cuentas.ver`)."""
    dicho = {"transferencia": "transferencia", "domiciliacion": "recibo", "cheque": "cheque", "efectivo": "efectivo", "tarjeta": "tarjeta"}
    sale = {}
    for x in ver(b):
        if x["cobros"] and not x["escrito"]:
            sale[x["id"]] = "; ".join(
                f"{fecha_escrita(c['fecha'])}: {c['importe']:.2f}".replace(".", ",") + (f" {m}" if (m := "transferencia" if c["de"] == "banco" else dicho.get(c["medio"], "")) else "")
                for c in x["cobros"])
    return sale


@quieta
def a_mano(b):
    """[(fecha, importe, medio, tercero, número)] de lo marcado a mano que no ha llegado al banco, para la contabilidad."""
    terceros = {f["id"]: f["tercero"] for f in Banco(b).emitidas()}
    return [(c["fecha"], c["importe"], c["medio"], terceros[x["id"]], x["id"]) for x in ver(b) for c in x["cobros"] if c["de"] == "mano"]


# ------------------------------------------------------------ lo que marca una persona
def apuntar(b, numserie, fecha, importe=None, medio="", hoy=None):
    """Una persona dice que se ha cobrado (toda o una parte) ese día, de una forma que no sale en el banco."""
    cuando, hoy = fecha_iso(fecha), (hoy or date.today()).isoformat()
    if not cuando or cuando > hoy:
        raise NoSePuede("Escribe el día en que se cobró (no puede ser un día que no ha llegado).")
    if medio not in MEDIOS:
        raise NoSePuede("Esa forma de cobro no se conoce.")
    with _turno:
        f = next((x for x in ver(b) if x["id"] == numserie), None)
        if not f:
            raise NoSePuede("Esa factura no se sigue aquí: es un tique, está anulada o no existe.")
        if any(c["de"] == "trimestre" for c in f["cobros"]):
            raise NoSePuede("Su cobro está escrito en «Cobros y pagos» del trimestre, y es lo que cuenta para el IVA: cámbialo allí.")
        if abs(f["falta"]) < .005:
            raise NoSePuede("Esa factura ya está cobrada entera.")
        n = f["falta"] if importe in (None, "") else cantidad(str(importe))
        if n is None or not n or (n > 0) != (f["falta"] > 0) or abs(n) > abs(f["falta"]) + .005:
            raise NoSePuede(f"El importe tiene que ser de hasta {_eur(f['falta'])}, que es lo que queda.")
        with b._db() as db:
            preparar_db(db)
            db.execute("INSERT INTO cobros (numserie, fecha, importe, medio) VALUES (?,?,?,?)", (numserie, cuando, round(n, 2), medio))


def quitar(b, n):
    with _turno, b._db() as db:
        preparar_db(db)
        if not db.execute("DELETE FROM cobros WHERE n = ?", (n,)).rowcount:
            raise NoSePuede("Ese cobro ya no está.")


def cobradas_hasta(b, fecha):
    """Da por cobradas, cada una el día de su factura, todas las que quedan de esa fecha o de antes: para empezar a seguir los cobros sin
    repasar lo viejo una a una. Las del criterio de caja no: el día del cobro decide en qué trimestre va su IVA. Devuelve cuántas."""
    hasta = fecha_iso(fecha)
    if not hasta:
        raise NoSePuede("Escribe hasta qué día.")
    with _turno:
        quedan = [x for x in ver(b) if x["falta"] > 0 and x["fecha"] <= hasta and not x["caja"] and not any(c["de"] == "trimestre" for c in x["cobros"])]
        with b._db() as db:
            preparar_db(db)
            db.executemany("INSERT INTO cobros (numserie, fecha, importe, medio) VALUES (?,?,?,'')", [(x["id"], x["fecha"], x["falta"]) for x in quedan])
    return len(quedan)


def recordatorio(b, numserie, hoy=None):
    """El texto para pedir el pago de una factura, para copiarlo en un correo o un mensaje. No se envía."""
    from .emitir import Emision

    f = next((x for x in ver(b, hoy) if x["id"] == numserie and x["falta"] > 0), None)
    if not f:
        raise NoSePuede("De esa factura no queda nada por cobrar.")
    iban = Emision(b).ajustes.get("iban") or ""
    parte = f"De la factura {f['id']}, del {fecha_escrita(f['fecha'])}, quedan por pagar {_eur(f['falta'])} de {_eur(f['total'])}" if f["estado"] == "parte" else \
        f"No nos consta el pago de la factura {f['id']}, del {fecha_escrita(f['fecha'])}, de {_eur(f['total'])}"
    vence = f", que {'venció' if f['dias'] else 'vence'} el {fecha_escrita(f['vence'])}" if f["vence"] else ""
    return "\n\n".join(x for x in (
        "Hola:", f"{parte}{vence}. ¿Puedes decirnos cuándo se va a pagar? Si ya está pagada, dinos qué día y no hagas caso de este mensaje.",
        f"Se paga por transferencia a la cuenta {' '.join(iban[i:i + 4] for i in range(0, len(iban), 4))}, con el número de la factura en el concepto." if iban else "",
        "Gracias.\n" + b.negocio["nombre"]) if x)
