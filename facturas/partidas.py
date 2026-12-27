"""Contabilidad por partida doble, sacada de lo que ya lleva el programa: cada factura, ingreso, gasto sin factura, movimiento del banco,
amortización y liquidación del IVA da su asiento con las cuentas del PGC de pymes (`pgc.py`). No se escribe nada: se calcula cada vez,
como los libros y los modelos, así que lo que se corrige en una factura se corrige también en el diario.

Para quien está en estimación directa y en el régimen general de IVA o con todo exento (lo de módulos, recargo de equivalencia y agricultura se
lleva por libros registro, que es lo que la ley les pide), y para las sociedades, con su capital, sus socios y su impuesto (`sociedades`).

Se comprueba solo, y lo que no cuadra se dice: cada asiento suma igual al debe y al haber; las ventas son los ingresos del 130; los gastos,
los del 130 sin el de difícil justificación (es fiscal, no contable); y el IVA de cada trimestre, la diferencia (casilla 46) del 303."""

import re
from collections import defaultdict
from datetime import date, timedelta

from . import bienes as inversiones
from . import fondos
from .aduana import coste_de
from .apertura import cotejar
from .atribucion import del_trimestre, llamarlo
from .bandeja import quieta
from .comprobar import fecha_escrita, fecha_iso
from .importes import eur as _eur
from .libros import RESULTADO, actividad
from .pgc import DE_BIEN, DE_ENTRADA, DE_GASTO, DE_SALIDA, POR_TERCERO, PROVEEDOR, de_ventas, nif_de, nombre
from .trimestre import AÑOS, nombre_periodo


class NoSeLleva(Exception):
    """Ese negocio no se lleva por partida doble con este programa (todavía)."""


def _r(n):
    return round(n + 0, 2)


class Diario:
    def __init__(self, año, desde=None):
        """`desde`: el día en que se constituye la sociedad, si es de ese año: antes no hay nada que apuntar."""
        self.año, self.asientos, self.avisos = año, [], []
        self.desde = desde.isoformat() if desde else f"{año}-01-01"
        self.incremento_fp = 0.0  # sociedad: lo que suben los fondos propios al aplicar el resultado del año anterior (reserva de capitalización)
        self.sin_desembolsar = 0.0  # sociedad: lo que los socios aún no han puesto del capital (5580)
        self.dividendo = None  # sociedad: (día en que se acuerda, último para ingresar lo que se retiene, cuánto) del dividendo con el resultado del año anterior

    def de_los_socios(self, n, resto):
        """Las líneas de algo que ponen los socios: antes que nada paga el capital que deben, y lo demás va a la cuenta `resto`."""
        parte = _r(min(n, self.sin_desembolsar))
        self.sin_desembolsar = _r(self.sin_desembolsar - parte)
        return [("5580", 0, parte, ""), (resto, 0, _r(n - parte), "")]

    def asiento(self, fecha, concepto, apuntes, orden=1, origen=""):
        """`apuntes`: [(cuenta, debe, haber, tercero)]; se quitan los vacíos. Un asiento que no cuadra no se pierde: se avisa."""
        lineas = [
            {
                "cuenta": c,
                "nombre": nombre(c),
                "debe": _r(d),
                "haber": _r(h),
                "tercero": t or "",
            }
            for c, d, h, t in apuntes
            if _r(d) or _r(h)
        ]
        if not lineas:
            return
        fecha = max(fecha, self.desde)
        if (
            abs(sum(x["debe"] for x in lineas) - sum(x["haber"] for x in lineas))
            > 0.005
        ):
            self.avisos.append(
                f"El asiento «{concepto}» del {fecha} no cuadra: revísalo."
            )
        self.asientos.append(
            {
                "fecha": fecha,
                "concepto": concepto[:120],
                "origen": origen,
                "orden": orden,
                "apuntes": lineas,
            }
        )


@quieta
def llevar(b, año, con_anterior=True, _hechos=None):
    """{"asientos", "avisos", "comprobaciones", "negocio", "año", "impuesto", "debido", "pendiente", "cotejo"} del año. `impuesto`: el 200 y los 202, si es una
    sociedad. `pendiente`: lo que falta por mirar y puede cambiarlo (`_pendiente`); `cotejo`: lo de la apertura escrita que no ha llegado a donde cuenta (`apertura`).
    `con_anterior`: si el año anterior se lleva aquí, la apertura sale de su cierre (y, en una sociedad, la base de los 202 de su 200).
    `debido`: lo que queda por pagar de cada factura al acabar el año, para el siguiente. `inversiones`: las facturas de bienes de inversión
    ya apuntadas (este año y los anteriores llevados aquí), para no dar de alta otra vez su bien si empieza a usarse un año después. Lo que da se lee, no se
    cambia: dentro de una función `quieta` lo comparten todos los que lo piden."""
    _hechos = b.una_vez("diarios", dict) if _hechos is None else _hechos
    if año in _hechos:
        return _hechos[año]
    from . import sociedades
    from .banco import Banco, es_impuesto
    from .cuentas import forma_de_antes, preparar
    from .resumen import habil

    p = preparar(b, año, 4)
    d = p["datos"]
    if d["recargo"] or d["agricola"] or d["modulos"] or d["simplificado"] or d.get("anual"):
        raise NoSeLleva("La partida doble se hace, de momento, en estimación directa y con el IVA en régimen general (o todo exento); este negocio va por "
                        "libros registro.")
    sociedad = d.get("sociedad", False)
    titular = "551" if sociedad else "550"  # lo que no es del negocio: del socio (sociedad) o del titular (autónomo)
    nace = d["constitucion"] if sociedad and d["constitucion"] and d["constitucion"].year == año else None
    diario = Diario(año, nace)
    diario.avisos += [x for _, x in forma_de_antes(b, año, d)]  # el año anterior era de una sociedad y este no lo dice: se dice aquí también
    bien_de = {x["id"]: x for x in p["bienes"]}
    bien_de_factura = {x["factura"]: x for x in p["bienes"] if x.get("factura")}
    anterior = None
    if con_anterior and (año - 1) in AÑOS and _hay_algo(b, año - 1):
        try:
            anterior = llevar(b, año - 1, True, _hechos)
        except NoSeLleva:
            diario.avisos.append(f"{año - 1} se lleva por libros registro: la apertura de {año} no sale de su cierre.")
    apertura, origen_apertura = _apertura(diario, b, año, p, sociedad, titular, anterior)
    cotejo = cotejar(año, b.hoja(año), d, p["bienes"], p["facturas"], 1 in p["hecho"], bool(anterior and anterior["impuesto"]))
    diario.avisos += [x["texto"] for x in cotejo]

    # facturas recibidas: una por asiento, con todas sus líneas
    # id de factura → [cuenta, lo que se le debe al proveedor por la parte que es del negocio]; las de antes, del cierre anterior
    debido = {i: list(v) for i, v in (anterior or {}).get("debido", {}).items()}
    # id de factura → «NIF Nombre»: su pago va a la cuenta de su proveedor, como la factura; las de años anteriores, si vienen así en la apertura (en la escrita a
    # mano no se sabe cuánto es de cada uno)
    de_quien = dict(anterior["de_quien"]) if anterior and origen_apertura.startswith("Cierre") else {}
    por_factura = defaultdict(list)
    # con lo del año que entró con los cuatro trimestres ya presentados («tardios», con «t» 5): no fue en ningún 303 ni 130, pero es gasto
    # del año. El IVA de esas facturas se queda en la 472, pendiente de deducir: no entra en la liquidación de ningún trimestre. El de las compras a la UE o
    # con inversión del sujeto pasivo, no: se declara en los dos lados en el trimestre de cada una, corrigiendo su 303 (`tardias.en_su_303`) o en un 309
    tardios, en_el_suyo = p.get("tardios") or [], [x for x in p["gastos"] if x.get("en_el_suyo")]
    gastos = [x for x in p["gastos"] if not x.get("de_antes")] + tardios
    en_su_303 = {x["id"] for x in en_el_suyo}
    propias = [x for x in tardios if x.get("clave") and x["cuota"] and x["id"] not in en_su_303]
    iva_propio = _r(sum(x["cuota"] for x in propias))
    if tardios:
        iva_tardio, retenido_tardio, suyo = _r(sum(x["deducible"] for x in tardios if not x.get("clave"))), _r(sum(x["retencion"] for x in tardios)), _r(
            iva_propio + sum(x["cuota"] for x in en_el_suyo))
        diario.avisos.append(f"Gastos de {año} que entraron con los cuatro trimestres ya presentados ({_eur(sum(x['gasto'] for x in tardios))}): "
                             "están en el diario porque son gasto del año, aunque no fueran en ningún modelo del trimestre"
                             + (f". Su IVA ({_eur(iva_tardio)}) queda en la 472 hasta que se deduce, en un 303 del año siguiente" if iva_tardio else "")
                             + (f". El IVA que declaras tú ({_eur(suyo)}) va en el {'309' if d['sin_303'] else '303'} del trimestre de cada una, y aquí cuenta ya como declarado"
                                if suyo else "")
                             + (f". Su retención ({_eur(retenido_tardio)}) queda en la 4751 hasta que se ingresa, con el 111 o el 115 de entonces"
                                if retenido_tardio else "") + ".")
    for x in gastos:
        if x.get("id") and not x.get("sin_factura"):
            por_factura[x["id"]].append(x)
    iva_t = defaultdict(lambda: [0.0, 0.0])  # trimestre → [repercutido, soportado deducible]
    no_deducible = 0.0  # sociedad: lo que es gasto en la contabilidad y no está en los gastos apuntados: la parte de las facturas que no es del negocio, los donativos…
    correcciones = []  # sociedad: (fecha, concepto, importe) de lo que no cuenta en su impuesto: un gasto que no se deduce o, en negativo, un ingreso que no tributa
    donado = 0.0  # sociedad: donativos pagados desde el banco (Ley 49/2002)

    def acreedor_de(x):
        return "523" if x["inversion"] else "400" if x["concepto"] in PROVEEDOR and not x.get("dua") else "410"

    def a_la_agencia(i, x):
        """Lo que pagó en la aduana quien trajo la mercancía y cobra en su factura (`aduana.casar`) se le debe a él, no a la aduana. Si su
        factura es de un año anterior, al pagarla salió contra el titular: entonces no se sabía de qué era."""
        c = x.get("cobrada")
        if not c:
            return []
        debido[i][1] = _r(debido[i][1] - c["importe"])
        quita = (debido[i][0], c["importe"], 0, f"{x['nif']} {x['nombre']}")
        if c["fecha"][:4] < str(año):
            return [quita, (titular, 0, c["importe"], "")]
        suya = debido.setdefault(c["id"], [acreedor_de(por_factura[c["id"]][0]) if c["id"] in por_factura else "410", 0])
        suya[1] += c["importe"]
        de_quien[c["id"]] = f"{c['nif']} {c['nombre']}"
        return [quita, (suya[0], 0, c["importe"], de_quien[c["id"]])]

    for i, lineas in por_factura.items():
        x0 = lineas[0]
        bien = bien_de_factura.get(i)
        cuenta_bien = DE_BIEN[bien["clase"] if bien else ""][0]
        acreedor = debido[i][0] if i in debido else acreedor_de(x0)
        apuntes, al_bien = [], 0.0
        for x in lineas:
            declarada = bool(x.get("clave"))  # el IVA lo declara quien compra (de la UE o con inversión del sujeto pasivo): no se le debe al proveedor
            al_proveedor = coste_de(x) + (0 if declarada else x["cuota"]) + (x.get("recargo") or 0) - x["retencion"]
            haber = al_proveedor + x["retencion"] + (x["cuota"] if declarada else 0)
            resto = _r(haber - x["deducible"] - x["gasto"])  # inversión: el bien; si no, lo que no es del negocio o no se deduce
            gasto = DE_GASTO.get(x["concepto"], "629")
            if x["inversion"]:
                destino, al_bien = cuenta_bien, al_bien + abs(resto)
            elif sociedad and not x.get("solo_iva"):
                destino = gasto
                no_deducible += resto
                correcciones.append((x0["fecha"], f"{x0['nombre']}: lo que no es del negocio o no se deduce", resto))
            else:
                destino = titular
            if x.get("solo_iva"):  # no se le ha pagado: el IVA que no se dedujo se le debe a Hacienda (art. 80.Cinco.5.ª de la Ley del IVA)
                destino = "4750"
            apuntes += [(gasto, x["gasto"], 0, ""), ("4729" if x.get("en_caja") else "472", x["deducible"], 0, ""), (destino, resto, 0, ""),
                        (acreedor, 0, al_proveedor, f"{x['nif']} {x['nombre']}"), ("4751", 0, x["retencion"], ""), ("477", 0, x["cuota"] if declarada else 0, "")]
            if not x.get("en_caja"):
                iva_t[x["t"]][1] += x["deducible"]
            if declarada:
                iva_t[x["t"]][0] += x["cuota"]
            debido.setdefault(i, [acreedor, 0])[1] += al_proveedor
        de_quien[i] = f"{x0['nif']} {x0['nombre']}"
        fecha = x0["fecha"] if x0["fecha"][:4] == str(año) else x0["recibida"]
        diario.asiento(fecha, f"Importación: DUA {x0['numero']}" if x0.get("dua") else f"Factura {x0['numero']} de {x0['nombre']}",
                       _juntar(apuntes + a_la_agencia(i, x0)), origen=x0["de"])
        if x0["inversion"] and not bien and al_bien > .005:
            diario.avisos.append(f"La factura {x0['numero']} de {x0['nombre']} es un bien de inversión sin dar de alta: va a «otro inmovilizado».")
    # las de años anteriores cuyo IVA se deduce en este (`tardias`): si su año se llevó aquí, la factura ya está en su diario y su IVA viene
    # en la 472 de la apertura; la liquidación del trimestre lo saca. Si la apertura no lo trae, se apunta ahora, sin gasto de este año
    apuntadas, de_antes, retenido_antes = set((anterior or {}).get("apuntadas", ())), defaultdict(list), 0.0
    for x in en_el_suyo:  # su asiento es el de la factura, arriba
        iva_t[x["t"]][0] += x["cuota"]
        iva_t[x["t"]][1] += x["deducible"]
    for x in p["gastos"]:
        if x.get("de_antes") and not x.get("en_el_suyo"):
            de_antes[x["id"]].append(x)
            iva_t[x["t"]][1] += x["deducible"]
    trae = apertura.get("472", 0)
    for i, lineas in de_antes.items():
        x0, iva, retencion = lineas[0], _r(sum(x["deducible"] for x in lineas)), _r(sum(x["retencion"] for x in lineas))
        if i in apuntadas and origen_apertura != "Escrita a mano" or iva and trae >= iva - .005:
            trae -= iva
            retenido_antes += retencion
            continue
        total = _r(sum(coste_de(x) + x["cuota"] + (x.get("recargo") or 0) for x in lineas))
        bien, acreedor = bien_de_factura.get(i), acreedor_de(x0)
        contra = DE_BIEN[bien["clase"]][0] if bien and bien["desde"].year == año else "113" if sociedad else "102"
        debido[i], de_quien[i] = [acreedor, total - retencion], f"{x0['nif']} {x0['nombre']}"
        diario.asiento(x0["recibida"], f"Factura {x0['numero']} de {x0['nombre']}, de {x0['de_antes']}", _juntar(
            [("472", iva, 0, ""), (contra, total - iva, 0, ""), (acreedor, 0, total - retencion, de_quien[i]), ("4751", 0, retencion, ""), *a_la_agencia(i, x0)]),
            origen=x0["de"])
        diario.avisos.append(f"La factura {x0['numero']} de {x0['nombre']} es de {x0['de_antes']} y la apertura de {año} no la trae: se apunta en este año con "
                             f"su IVA, y lo demás contra {'las reservas (113)' if contra == '113' else 'el capital del titular (102)' if contra == '102' else 'su bien'}, "
                             "porque no es gasto de este.")
    apuntadas |= set(por_factura) | set(de_antes)
    sin_tipo = sorted({ls[0]["nombre"] for ls in por_factura.values() if not ls[0]["concepto"] and not ls[0]["inversion"]})
    if sin_tipo:
        diario.avisos.append(f"Proveedores sin tipo de gasto, que van a «otros servicios» (629): {', '.join(sin_tipo)}. Ponlo en «Trimestre».")

    # regularización de la prorrata (43 y 44 del 303 del 4.º trimestre): ajuste positivo (639) o negativo (634) en la imposición indirecta
    reg = p.get("regularizacion") or {}
    if n := _r(reg.get("43", 0) + reg.get("44", 0)):
        apuntes = [("472", n, 0, ""), ("639", 0, n, "")] if n > 0 else [("634", -n, 0, ""), ("472", 0, -n, "")]
        diario.asiento(f"{año}-12-31", "Regularización de la prorrata del IVA" if p.get("prorrata") else reg["apunte"]["nombre"], apuntes, origen=reg["apunte"]["de"])
        iva_t[4][1] += n

    banco = Banco(b)
    movimientos, emitidas, sale = (banco.emparejado()[k] for k in ("movimientos", "emitidas", "sale"))
    del_año = [m for m in movimientos if m["fecha"][:4] == str(año) and m["id"] in sale]
    # los intereses escritos a mano van dentro de las cuotas del préstamo que salen del banco (y que van enteras a la 170): si las hay, contra ella
    de_intereses = "170" if any(sale[m["id"]].get("gasto") == "prestamo" for m in del_año) else "410"

    # gastos sin factura: los escritos a mano, los del banco y las amortizaciones
    for x in gastos:
        if not x.get("sin_factura"):
            continue
        cuenta = DE_GASTO.get(x["concepto"], "629")
        if x.get("no_deduce"):
            correcciones.append((x["fecha"], x["nombre"], x["gasto"]))
        if str(x.get("id", "")).startswith("amortizacion:"):
            b_ = bien_de.get(x.get("bien"))
            diario.asiento(x["fecha"], x["nombre"], [("681", x["gasto"], 0, ""), (DE_BIEN[b_["clase"] if b_ else ""][1], 0, x["gasto"], "")], origen=x["de"])
        elif x.get("banco"):
            diario.asiento(x["fecha"], f"{x['nombre']} (banco)", [(cuenta, x["gasto"], 0, ""), ("572", 0, x["gasto"], "")], origen=x["banco"])
        else:
            # lo que no ha pagado un cliente (G34) deja de debérselo al negocio
            pendiente = {"G04": "465", "G07": "465", "G05": "476", "G34": "430", "G23": de_intereses}.get(x["concepto"], "410")
            # el mismo cliente que en sus facturas, si se escribe su NIF: así la deuda se quita de su cuenta
            quien = f"{x.get('nif_perceptor') or ''} {x['nombre']}".strip() if pendiente == "430" else x["nombre"]
            suya = x.get("ss") or 0  # la Seguridad Social del trabajador, que se le descuenta y se paga con la de la empresa
            diario.asiento(x["fecha"], x["nombre"], [(cuenta, x["gasto"], 0, ""), ("4751", 0, x["retencion"], ""), ("476", 0, suya, ""),
                                                     (pendiente, 0, x["gasto"] - x["retencion"] - suya, quien)], origen=x["de"])

    # asientos de ajuste escritos a mano (o propuestos por el agente y aceptados): periodificaciones, provisiones, correcciones…
    ajustes, errores_ajustes = leer_ajustes(b.hoja(año).get("ajustes") or [], año)

    # ingresos: los escritos a mano y las facturas emitidas (las de los bienes del negocio que se venden, aparte: no son ventas suyas)
    _bajas(diario, p, ajustes, sociedad, titular)
    ventas = de_ventas(d["epigrafe"], actividad(d["epigrafe"], d["actividad"])[0])
    for x in p["ingresos"]:
        rec = x.get("recargo") or 0
        if x.get("vendido"):
            iva_t[x["t"]][0] += 0 if x.get("en_caja") else x["cuota"] + rec
            continue
        oss = x.get("iva_oss") or 0  # ventanilla única: el IVA del país del comprador, que se paga con el 369 (4759)
        cliente = "430" if x.get("nif") else "570"
        cuenta = {"I03": "740", "I04": "746", "I07": "778"}.get(x.get("que_es"), ventas)  # lo que no es una venta: subvenciones e indemnizaciones
        diario.asiento(x["fecha"], f"Ingreso {x['numero'] or ''} {x['nombre'] or ''}".strip(),
                       [(cliente, x["base"] + x["cuota"] + rec + oss - x["retencion"], 0, f"{x['nif']} {x['nombre']}" if x.get("nif") else ""),
                        ("473", x["retencion"], 0, ""), (cuenta, 0, x["ingreso"], ""), ("4779" if x.get("en_caja") else "477", 0, x["cuota"] + rec, ""),
                        ("4759", 0, oss, "")],
                       origen=x["de"])
        if not x.get("en_caja"):
            iva_t[x["t"]][0] += x["cuota"] + rec

    # criterio de caja: el IVA de las facturas espera en la 4779 y la 4729 hasta que se cobra o se paga (o se devenga sin cobrar)
    for x in (p.get("caja") or {}).get("piezas", []):
        if x["venta"]:
            n = _r(x["cuota"] + (x.get("recargo") or 0))
            apuntes, iva_t[x["t"]][0] = [("4779", n, 0, ""), ("477", 0, n, "")], iva_t[x["t"]][0] + n
        else:
            n = _r(x["deducible"])
            apuntes, iva_t[x["t"]][1] = [("472", n, 0, ""), ("4729", 0, n, "")], iva_t[x["t"]][1] + n
        if n:
            diario.asiento(x["fecha"], f"IVA {'cobrado' if x['venta'] else 'pagado'} (criterio de caja) {x['numero'] or ''} {x['nombre'] or ''}".strip(),
                           apuntes, origen=x["de"])

    diario.avisos += [f"{x} No cuenta hasta que se corrija." for x in errores_ajustes]
    for x in ajustes:
        diario.asiento(x["fecha"], x["concepto"], [(c, d_, h, "") for c, d_, h in x["apuntes"]], orden=7, origen=AJUSTE)
        if sociedad and x["no_deduce"]:  # lo que mueve el resultado, sin las cuentas del propio impuesto
            correcciones.append((x["fecha"], x["concepto"], _r(sum(d_ - h for c, d_, h in x["apuntes"] if c[0] in "67" and c[:3] not in ("630", "633", "638")))))

    # sociedad: los pagos fraccionados del 202, con lo que sale del 200 del año anterior si se hizo aquí
    pagos = todos = []
    if sociedad:
        base_anterior = base_abril = None
        if anterior and anterior["impuesto"]:
            previo = anterior["impuesto"]["200"]
            base_anterior = _r(previo.get("liquida", previo["integra"]) - previo["retenciones"])  # art. 40.2: menos deducciones y bonificaciones
            base_abril = anterior["impuesto"]["base_202"]
        marcas = b.otros_presentados.get(año) or {}
        hechos = {c[4:]: x for c, x in sociedades.declarados(marcas).items() if c != "200"}  # lo que se pagó al presentarlo, aunque ahora saliera otra cosa
        bases = sociedades.bases_202(año, d, base_anterior, base_abril)
        no_se_sabe = [] if sociedades.por_403(d) else [k for k, base in bases.items() if base is None]
        sin_base = [k for k in no_se_sabe if k not in hechos]
        if sin_base:
            diario.avisos.append(sociedades.falta_base_202(año, sin_base))
        if sociedades.por_403(d):
            ahora = sociedades.pagos_403(año, d, _acumulado_403(diario, año, correcciones, p["bienes"]), {k: x["Pago"] for k, x in hechos.items()})
        else:
            ahora = sociedades.pagos_202(año, d, base_anterior, base_abril)
        todos = [(k, habil(f), hechos.get(k, {}).get("Base", base), hechos.get(k, {}).get("Pago", pago)) for k, f, base, pago in ahora]  # el mismo día que en «Inicio»
        pagos = [x for x in todos if x[3] > 0]
        for periodo, fecha, _, pago in pagos:
            diario.asiento(fecha.isoformat(), f"Pago fraccionado del Impuesto sobre Sociedades ({periodo})", [("473", pago, 0, ""), ("572", 0, pago, "")],
                           origen=f"Modelo 202 {periodo}")
        if sociedades.por_403(d):
            tramos = sociedades.porcentajes_403(año, d)
            diario.avisos.append("202 por la base de los 3, 9 y 11 primeros meses (art. 40.3), al " + " y ".join(f"{p} %" for _, p in tramos)
                                 + (" y con el pago mínimo del 23 % del resultado contable (DA 14.ª)" if (d.get("incn_anterior") or 0)
                                    >= sociedades.LIMITE_MINIMO_202 else "") + ".")
            if len(tramos) > 1:
                diario.avisos.append("202 de microempresa por el art. 40.3: el tramo de 50.000 € se aplica entero en cada pago; no se ha encontrado norma "
                                     "que lo reparta por meses. Compruébalo antes de pagarlo.")

    # el banco: pagos, cobros y lo que aún no se sabe qué es
    cliente_de = {f["id"]: f["tercero"] for f in emitidas}
    de_un_cliente = _quien_paga(p["ingresos"], diario)
    sin_aplicar = 0
    quedan = {"traspaso": 0, "impuestos": 0}  # lo que ya se ha dicho qué es y aun así no tiene a dónde ir
    año_de = {m["id"]: m["fecha"][:4] for m in movimientos}
    # lo de cada declaración con Hacienda: lo de este año, lo del anterior que se paga en este y lo que se ha corregido en este
    declarado, corregido = _declarado(b, año, p)
    de_antes_, corregido_antes = _declarado(b, año - 1, _hechos.get(("p", año - 1)), " del año anterior")
    corregido = [y for y in corregido + corregido_antes if y["dia"][:4] == str(año)]
    # la retención de las facturas de otro año viene en la 4751 de la apertura, pero no se paga en enero: va con las de su trimestre
    por_casar = _esperados(año, apertura | {"4751": apertura.get("4751", 0) + retenido_antes}, declarado + de_antes_, corregido, p, pagos)
    if diario.dividendo:
        dia, vence, n = diario.dividendo
        por_casar.append((_meses(dia, vence), n, "4751", "retención de los dividendos (123)"))
    # lo que Hacienda tiene que devolver del IVA del año anterior y de lo corregido: entra contra la 4709, no contra la 4700
    por_cobrar = [n for n in (_r(apertura.get("4709", 0)), *(x["devolver"] for x in de_antes_ if x["t"] == 4), *(y["devolver"] for y in corregido)) if n > 0]
    casados = 0
    for m in sorted(del_año, key=lambda m: (m["fecha"], m["id"])):
        s, n = sale[m["id"]], abs(m["importe"])
        if m["importe"] < 0:
            if s["estado"] == "factura":
                apuntes = []
                for f, pagado in s["facturas"].items():
                    if f not in debido:  # una factura de otro año: su deuda no está en este diario
                        apuntes.append(("555", pagado, 0, ""))
                        continue
                    cuenta, falta = debido[f]
                    parte = min(pagado, max(0, falta))
                    debido[f][1] -= parte
                    apuntes += [(cuenta, parte, 0, de_quien.get(f, "")), (titular, pagado - parte, 0, "")]  # lo que no es del negocio
                ajuste = _r(n - sum(a[1] for a in apuntes))  # si lo pagado no coincide con las facturas (dado por bueno con diferencia)
                apuntes += [("555", max(0, ajuste), max(0, -ajuste), ""), ("572", 0, n, "")]
                diario.asiento(m["fecha"], f"Pago: {m['texto']}", _juntar(apuntes), origen="Extracto del banco")
            elif s["estado"] == "no_lleva":
                if s.get("gasto") in DE_GASTO and s.get("gasto"):
                    continue  # ya es un gasto sin factura del banco
                if s.get("gasto") == "traspaso" and s.get("con"):  # las dos cuentas son la 572; a caballo de dos años, a 31 de diciembre está en camino (555)
                    diario.asiento(m["fecha"], f"Traspaso entre cuentas del negocio: {m['texto']}", [("572" if año_de[s["con"]] == str(año) else "555", n, 0, ""), ("572", 0, n, "")],
                                   origen="Extracto del banco")
                    continue
                casa = _casar(por_casar, m, n) if s.get("gasto") in (None, "", "impuestos") else None
                if casa:
                    casados += 1
                    if casa[2]:  # el 202 ya tiene su asiento con el banco
                        diario.asiento(m["fecha"], f"Pago: {casa[3]} ({m['texto']})", [(casa[2], n, 0, ""), ("572", 0, n, "")], origen="Extracto del banco")
                    continue
                del_titular = s.get("gasto") == "personal" or s.get("gasto") == "impuestos" and not sociedad and es_impuesto(m["texto"]) in DEL_TITULAR
                cuenta = titular if del_titular else DE_SALIDA.get(s.get("gasto"), "555")
                if cuenta == "465" and SEGURIDAD_SOCIAL.search(m["texto"].upper()):  # antes iban juntas, y se sigue sabiendo cuál es
                    cuenta = "476"
                if s.get("gasto") in NO_SE_DEDUCE:  # en una sociedad, un gasto que no baja su impuesto; de un autónomo es suyo, que en sus libros no están
                    cuenta = titular if not sociedad else "629" if s["gasto"] == "compra" else "678"
                    if sociedad:
                        no_deducible, donado = no_deducible + n, donado + n * (s["gasto"] == "donativo")
                        correcciones.append((m["fecha"], f"{NO_SE_DEDUCE[s['gasto']]}: {m['texto']}", n))
                if s.get("gasto") in quedan and cuenta == "555":
                    quedan[s["gasto"]] += 1
                else:
                    sin_aplicar += cuenta == "555"
                diario.asiento(m["fecha"], f"Pago: {m['texto']}", [(cuenta, n, 0, s.get("tercero", "")), ("572", 0, n, "")], origen="Extracto del banco")
            else:  # «mirar»: nadie sabe aún qué es; si es de Hacienda o la Seguridad Social y casa con un pago debido, es ese
                casa = _casar(por_casar, m, n) if IMPUESTOS.search(m["texto"].upper()) else None
                if casa:
                    casados += 1
                    if casa[2]:
                        diario.asiento(m["fecha"], f"Pago: {casa[3]} ({m['texto']})", [(casa[2], n, 0, ""), ("572", 0, n, "")], origen="Extracto del banco")
                    continue
                sin_aplicar += 1
                diario.asiento(m["fecha"], f"Cargo sin explicar: {m['texto']}", [("555", n, 0, ""), ("572", 0, n, "")], origen="Extracto del banco")
        else:
            if s.get("clase") == "propio" and s.get("con"):  # un traspaso: si es del mismo año, su asiento va con el cargo de la otra cuenta
                if año_de[s["con"]] != str(año):
                    diario.asiento(m["fecha"], f"Traspaso entre cuentas del negocio: {m['texto']}", [("572", n, 0, ""), ("555", 0, n, "")], origen="Extracto del banco")
                continue
            cuenta = titular if s.get("clase") == "propio" else DE_ENTRADA.get(s.get("clase", ""), "555")
            if s.get("clase") == "hacienda" and (esa := next((x for x in por_cobrar if abs(x - n) < .01), None)):
                por_cobrar.remove(esa)
                cuenta = "4709"
            sin_aplicar += cuenta == "555"
            cobra = [(cuenta, 0, cobrado, cliente_de.get(i, "")) for i, cobrado in (s.get("cobra") or s.get("reparto") or {}).items()]  # de cada factura, a su cliente
            resto = _r(n - sum(c[2] for c in cobra))
            if sociedad and s.get("clase") in ("propio", "capital"):
                cobra, resto = diario.de_los_socios(n, cuenta), 0
            if resto:  # lo que entró de más es de ese cliente; lo de las facturas que se escriben a mano, de quien se sepa que es
                quien = cobra[0][3] if cobra else de_un_cliente(m) if cuenta == "430" else s.get("tercero", "")
                cobra.append((cuenta, max(0, -resto), max(0, resto), quien))
            diario.asiento(m["fecha"], f"Cobro: {m['texto']}", _juntar([("572", n, 0, ""), *cobra]), origen="Extracto del banco")
    # lo que con una declaración corregida pasa a estar pagado de más (o deja de estarlo): lo debe Hacienda hasta que lo devuelve
    for y in corregido:
        if y["de_mas"] and y["cuenta"] != titular:
            diario.asiento(y["dia"], f"Corrección del {y['dicho']}", [("4709", max(0, y["de_mas"]), max(0, -y["de_mas"]), ""),
                           (y["cuenta"], max(0, -y["de_mas"]), max(0, y["de_mas"]), "")], orden=8, origen=f"Modelo {y['dicho']}")
    # lo que se cobró sin pasar por ese banco, marcado en «Emitir»: en caja (el datáfono sale luego de ella) o en otra cuenta del titular
    if emitidas:
        from .cobros import MEDIOS, a_mano

        for fecha, cobrado, medio, tercero, numero in a_mano(b):
            if fecha[:4] == str(año):
                cuenta = "570" if medio in ("efectivo", "tarjeta") else "555" if sociedad else titular
                sin_aplicar += cuenta == "555"
                diario.asiento(fecha, f"Cobro de la {numero} ({MEDIOS[medio].lower()})",
                               [(cuenta, max(0, cobrado), max(0, -cobrado), ""), ("430", max(0, -cobrado), max(0, cobrado), tercero)], origen="Cobros de las emitidas")
    # provisiones de fondos y suplidos: lo que no está en ese banco y lo que va en las facturas
    for fecha, concepto, apuntes in fondos.asientos(b, año, "555" if sociedad else titular):
        sin_aplicar += any(a[0] == "555" for a in apuntes)
        diario.asiento(fecha, concepto, apuntes, origen="Provisiones de fondos y suplidos")
    if casados:
        diario.avisos.append(("Un cargo del banco se ha tomado como el pago de un impuesto o de la Seguridad Social porque coincide" if casados == 1 else
                              f"{casados} cargos del banco se han tomado como el pago de un impuesto o de la Seguridad Social porque coinciden")
                             + " en importe y mes con lo que tocaba pagar: compruébalo en el diario.")
    saldo = _saldos(diario.asientos)
    if sin_aplicar and saldo.get("555"):  # lo que ya se ha llevado a su cuenta con un asiento de ajuste no espera a nadie
        diario.avisos.append(("Un movimiento del banco va a «partidas pendientes de aplicación» (555) hasta que se diga qué es" if sin_aplicar == 1 else
                              f"{sin_aplicar} movimientos del banco van a «partidas pendientes de aplicación» (555) hasta que se diga qué son")
                             + " en «Banco» (un pago de impuestos, un traspaso a otra cuenta del negocio, lo que se saca para uno…).")
    if x := quedan["traspaso"]:
        diario.avisos.append(("Un traspaso a otra cuenta del negocio está" if x == 1 else f"{x} traspasos a otra cuenta del negocio están")
                             + " en la 555 porque no hay extracto de esa cuenta donde se vea entrar: añádelo en «Banco».")
    if x := quedan["impuestos"]:
        diario.avisos.append(("Un pago de impuestos del banco está" if x == 1 else f"{x} pagos de impuestos del banco están")
                             + " en la 555 porque no es el importe de ninguna declaración de esas fechas: puede ser un recargo, un aplazamiento o una de otro año.")
    if (de_mas := saldo.get("476", 0)) > 1 and (deben := -saldo.get("465", 0)) > 1:
        diario.avisos.append(f"A la Seguridad Social se le han pagado {_eur(de_mas)} más de lo apuntado (476) y a los empleados se les deben {_eur(deben)} (465): falta la "
                             "parte que pagan ellos y se les descuenta de la nómina. Escríbela en cada una, en «Gastos sin factura».")
    if diario.sin_desembolsar > .005:  # art. 78 de la Ley de Sociedades de Capital: en una limitada, todo al constituirla
        diario.avisos.append(f"No consta que los socios hayan puesto {_eur(diario.sin_desembolsar)} del capital: los deben a la sociedad (cuenta 5580). Si ya están en el banco, "
                             "di en «Banco» que esa entrada es la aportación de capital; si pusieron otra cosa (una máquina, un vehículo), dala de alta en «Bienes de inversión».")

    # existencias (`almacen`): al cierre, las iniciales salen a gastos y las finales entran (variación de existencias, 610)
    from .almacen import Almacen

    var = Almacen(b).variacion(año)
    if var:
        abiertas = _r(apertura.get("300", 0))  # las iniciales que salen son las que abrió el año (escritas, del cierre anterior o del almacén)
        if abs(abiertas - var["inicial"]) > .005:
            diario.avisos.append(f"Las existencias iniciales del almacén o de «Datos del año» ({_eur(var['inicial'])}) no son las de la apertura "
                                 f"({_eur(abiertas)}, cuenta 300): se toman las de la apertura. Revisa una de las dos.")
        if abiertas:
            diario.asiento(f"{año}-12-31", "Existencias iniciales a variación", [("610", abiertas, 0, ""), ("300", 0, abiertas, "")],
                           orden=7, origen="Almacén")
        if var["final"]:
            diario.asiento(f"{año}-12-31", f"Existencias finales ({var['de']})", [("300", var["final"], 0, ""), ("610", 0, var["final"], "")],
                           orden=7, origen="Almacén")
    # liquidación del IVA de cada trimestre
    # lo que sale a compensar va a Hacienda deudora (4700) y, cuando se compensa en un 303 siguiente (casilla 78), sale de ella. Si en el
    # 4.º se pide la devolución, todo el saldo (lo que venía en la 4700 y lo que salga ahora) pasa a la 4709: ya no se compensa, se cobra
    for t in (1, 2, 3, 4):
        rep, sop = map(_r, iva_t[t])
        compensado = _r(p["modelos"][t - 1][0].get("78", 0))
        if rep or sop or compensado:
            dif = _r(rep - sop)
            hacienda = [("4750", 0, max(0, _r(dif - compensado)), ""), ("4700", max(0, -dif), compensado, "")]
            if t == 4 and p.get("devolver") and compensado > dif:
                hacienda = [("4700", 0, compensado, ""), ("4709", _r(compensado - dif), 0, "")]
            diario.asiento(inversiones.fin_trimestre(año, t).isoformat(), f"Liquidación del IVA del {t}T", [("477", rep, 0, ""), ("472", 0, sop, ""), *hacienda],
                           orden=8, origen=f"Modelo {'309' if d['sin_303'] else '303'} del {t}T")
    if iva_propio:
        deducido = _r(sum(x["deducible"] for x in propias))
        diario.asiento(f"{año}-12-31", "IVA que declara quien compra, de lo que llegó con el año presentado", [
            ("477", iva_propio, 0, ""), ("472", 0, deducido, ""), ("4750", 0, _r(iva_propio - deducido), "")], orden=8,
            origen="Modelo 309 de su trimestre" if d["sin_303"] else "Rectificativa del 303 de su trimestre")

    # sociedad: el Impuesto sobre Sociedades del año (borrador del 200)
    impuesto = None
    if sociedad:
        antes = _r(sum(x["haber"] - x["debe"] for a in diario.asientos for x in a["apuntes"] if x["cuenta"][0] in "67"))
        retenciones = _r(sum(x["debe"] - x["haber"] for a in diario.asientos for x in a["apuntes"] if x["cuenta"] == "473" and not a["origen"].startswith("Modelo 202")))
        if anterior and anterior["impuesto"]:  # lo que no se ha escrito y quedó del 200 del año anterior hecho aquí
            previo = anterior["impuesto"]["200"]
            for dato, quedo in (("bases_negativas", "quedan"), ("capitalizacion_pendiente", "capitalizacion_queda"),
                                ("deducciones_pendientes", "deducciones_quedan"), ("donativos_pendientes", "donativos_quedan"),
                                ("donativos_base_pendiente", "donativos_base_queda")):
                if d.get(dato) is None and previo.get(quedo):
                    d = d | {dato: previo[quedo]}
            if d.get("nivelacion_pendiente") is None and previo.get("nivelacion_pendientes"):
                d = d | {"nivelacion_pendientes": previo["nivelacion_pendientes"]}
        if d.get("donativos") is None and donado:  # lo pagado desde el banco como donativo, si no se ha escrito otra cosa
            d = d | {"donativos": _r(donado)}
        por_concepto = defaultdict(float)
        for _, que, n in correcciones:
            por_concepto[que] += n
        aumentos, disminuciones = ([[que, _r(n * signo)] for que, n in por_concepto.items() if _r(n * signo) > 0] for signo in (1, -1))
        m200 = sociedades.modelo_200(año, d, antes, _r(sum(n for _, n in aumentos)), retenciones, _r(sum(x[3] for x in pagos)), _r(diario.incremento_fp),
                                     _r(sum(n for _, n in disminuciones)))
        m200 |= {"aumentos": aumentos, "disminuciones": disminuciones}
        dif = m200["diferencial"]
        diario.asiento(f"{año}-12-31", "Impuesto sobre Sociedades del año", [("6300", m200["liquida"], 0, ""), ("473", 0, _r(retenciones + m200["pagos"]), ""),
                       ("4752", 0, max(0, dif), ""), ("4709", max(0, -dif), 0, "")], orden=8, origen="Modelo 200")
        if m200["diferido"] or m200["diferido_liberado"]:  # reserva de nivelación: el impuesto diferido (pasivo 479 y gasto 6301)
            neto = _r(m200["diferido"] - m200["diferido_liberado"])
            diario.asiento(f"{año}-12-31", "Impuesto diferido de la reserva de nivelación", [("6301", max(0, neto), max(0, -neto), ""),
                           ("479", max(0, -neto), max(0, neto), "")], orden=8, origen="Modelo 200")
        diario.avisos += m200["avisos"]
        impuesto = {"200": m200, "pagos_202": [{"periodo": a, "fecha": f.isoformat(), "base": c, "pago": e} | (
                                                {"falta": True} if a in sin_base else {"base_ahora": base, "ahora": pago} if a in hechos and a not in no_se_sabe else {})
                                               for (a, f, c, e), (_, _, base, pago) in zip(todos, ahora)],
                    "no_deducible": _r(sum(n for _, n in aumentos)), "por_403": sociedades.por_403(d), "casillas_202": sociedades.casillas_202(año, d), "base_202": bases["2P"]}  # `base_202`: la de abril del año que viene
        impuesto["cambiados"] = sociedades.cambiados(marcas, impuesto)
        diario.avisos[:0] = [sociedades.aviso_cambiado(x, año) for x in impuesto["cambiados"]]
        if anterior and anterior["impuesto"] and any(x["clave"] == "200" for x in anterior["impuesto"]["cambiados"]) and origen_apertura.startswith("Cierre"):
            diario.avisos.insert(0, f"La apertura sale del cierre de {año - 1}, que ha cambiado después de presentar su 200: míralo en la contabilidad de {año - 1}.")
        if d.get("capital") is None:
            diario.avisos.append("Falta el capital social en «Datos del año»: " + (
                "el asiento de constitución no lo lleva, y lo que hayan puesto los socios sale como una deuda con ellos (551)." if nace else
                "el asiento de apertura lo deja todo en resultados de años anteriores."))

    # en una caja no puede haber menos que nada: el banco ha recibido más de lo que se ha apuntado como vendido
    if (caja := _r(sum(x["debe"] - x["haber"] for a in diario.asientos for x in a["apuntes"] if x["cuenta"] == "570"))) < -1:
        diario.avisos.append(f"La caja (570) acaba el año con {_eur(-caja)} menos que cero: por el banco ha entrado más, con tarjeta o ingresado en efectivo, que las ventas "
                             "apuntadas sin NIF del cliente. Faltan ventas por apuntar, o una de esas entradas no es de ventas: míralas en «Banco».")
    _regularizar(diario, año)
    _cerrar(diario, año)
    diario.asientos.sort(key=lambda a: (a["fecha"], a["orden"]))
    for n, a in enumerate(diario.asientos, 1):
        a["n"] = n
    debido = {i: v for i, v in debido.items() if v[1] > .005}
    r = {"asientos": diario.asientos, "avisos": diario.avisos, "comprobaciones": _comprobar(diario, p, iva_t, sociedad, _r(no_deducible), impuesto),
         "negocio": b.negocio, "año": año, "impuesto": impuesto, "apertura": origen_apertura, "debido": debido, "de_quien": {i: de_quien[i] for i in debido if i in de_quien}}
    huecos = [banco.dicho(h) for h in banco.huecos() if h["desde"][:4] <= str(año) <= h["hasta"][:4]]
    r["pendiente"], r["cotejo"] = _pendiente(b, año, p, [(m["fecha"], sale[m["id"]]["estado"]) for m in del_año], saldo, huecos), cotejo
    # para el año siguiente: las facturas de bienes de inversión que ya están apuntadas
    r["apuntadas"] = apuntadas  # y las que ya están en un diario, por si su IVA se deduce en otro año
    r["inversiones"] = sorted({i for i, ls in por_factura.items() if ls[0]["inversion"]} | set((anterior or {}).get("inversiones", ())))
    _hechos[año], _hechos["p", año] = r, p
    return r


def _pendiente(b, año, p, estados, saldo, huecos):
    """[{«texto», «donde»}]: lo que falta por mirar de ese año y puede cambiar sus cuentas. Que cuadren con los modelos no lo dice: lo que falta, falta en los dos
    sitios. Lo enseñan la pantalla y el Excel, y el depósito no se da por hecho con algo de esto sin confirmarlo (`deposito.preparar`). `estados`: (día, estado) de
    cada movimiento del banco de ese año; `huecos`: los de sus extractos, ya dichos."""
    from .libros import _lista

    sale = []

    def di(texto, donde):
        sale.append({"texto": texto, "donde": donde})

    if revisar := [f["fichero"] for f in p["facturas"] if f["estado"] == "revisar" and (f["datos"].get("fecha") or "")[:4] in (str(año), "")]:
        di(f"Facturas sin revisar, que no están en las cuentas ({len(revisar)}): {_lista(revisar)}.", "/")
    if sin_leer := b.una_vez("sin leer", lambda: sum(1 for _ in b.nuevas())):
        di(f"Hay {sin_leer} ficheros sin leer en la carpeta: si son facturas de {año}, no están en las cuentas." if sin_leer > 1 else
           f"Hay un fichero sin leer en la carpeta: si es una factura de {año}, no está en las cuentas.", "/")
    if sin_decir := sum(e in ("mirar", "cobro") for _, e in estados):
        di(f"Hay {sin_decir} movimientos del banco de {año} sin decir qué son." if sin_decir > 1 else f"Hay un movimiento del banco de {año} sin decir qué es.", "/banco")
    ultimo = max((dia for dia, _ in estados), default="")
    if not estados and any(abs(saldo.get(c, 0)) > .005 for c in POR_TERCERO):
        di(f"No hay ningún extracto del banco de {año}: lo comprado y lo vendido sale como si no se hubiera pagado ni cobrado nada.", "/banco")
    elif estados and date.today().year > año and ultimo[5:] < "12-20":
        di(f"El último movimiento del banco es del {fecha_escrita(ultimo)}: falta el extracto hasta el final del año.", "/banco")
    for x in huecos:
        di(f"Al extracto del banco le faltan movimientos: {x}. Descarga esos días y añádelos: mientras, la cuenta del banco (572) no acaba con lo que hay de verdad.", "/banco")
    return sale


def _bajas(diario, p, ajustes, sociedad, titular):
    """Los bienes que salen del negocio este año: la factura con la que se vende cada uno y, con ella, su valor y lo amortizado fuera de sus
    cuentas; la diferencia, a la 771 o a la 671. Lo que se rompe, se pierde o lo roban, a la 671; lo que se queda el titular, contra la suya, sin
    resultado. Lo que no se sabe (por qué se fue, o lo que costó el suelo de un inmueble) se dice, y lo apunta una persona con un ajuste."""
    def fuera(x):  # ya lo ha sacado alguien con un asiento de ajuste
        return any(c.startswith(DE_BIEN[x["clase"]][0]) and h >= x["valor"] - .01 for a in ajustes for c, _, h in a["apuntes"])

    def sale(bienes):  # lo que se quita de sus cuentas: la amortización al debe y el valor al haber
        return [a for x in bienes for a in ((DE_BIEN[x["clase"]][1], inversiones.amortizado(x), 0, x["nombre"]), (DE_BIEN[x["clase"]][0], 0, x["valor"], x["nombre"]))]

    facturas, vendidos = defaultdict(list), set()
    for x in p["ingresos"]:
        if x.get("vendido"):
            facturas[tuple(x["vendido"]), x["numero"]].append(x)
    ventas = {tuple(v["bienes_id"]): v for v in inversiones.ventas(p["ingresos"], p["bienes"], p["datos"])}
    for (ids, numero), lineas in sorted(facturas.items(), key=lambda f: f[1][0]["fecha"]):
        v, x0 = ventas[ids], lineas[0]
        nombres = ", ".join(x["nombre"] for x in v["bienes"])
        base, cuota = _r(sum(x["base"] for x in lineas)), _r(sum(x["cuota"] + (x.get("recargo") or 0) for x in lineas))
        iva = [("4779" if x0.get("en_caja") else "477", 0, cuota, "")]
        if v["bienes"][0]["motivo"] == "99" and not sociedad:  # se lo queda el titular: su IVA lo paga él, y no hay cobro ni resultado
            apuntes = iva + [(titular, cuota, 0, "")]
            if ids not in vendidos and not any(map(fuera, v["bienes"])):
                apuntes += sale(v["bienes"]) + [(titular, v["neto"], 0, "")]
        else:
            retenido = _r(sum(x["retencion"] for x in lineas))
            apuntes = [("430" if x0.get("nif") else "570", base + cuota - retenido, 0, f"{x0['nif']} {x0['nombre']}" if x0.get("nif") else ""),
                       ("473", retenido, 0, ""), *iva]
            if v["gana"] is None:  # un inmueble: lo cobrado espera en la 555 a que se saque con él el suelo
                resultado = [("555", 0, base, "")]
            else:
                sacar = ids not in vendidos and not any(map(fuera, v["bienes"]))
                apuntes += sale(v["bienes"]) if sacar else []
                n = _r(base - (v["neto"] if sacar else 0))
                resultado = [("771" if v["gana"] >= 0 else "671", max(0, -n), max(0, n), "")]
            apuntes += resultado
        diario.asiento(x0["fecha"], f"Venta de {nombres} (factura {numero})" if v["bienes"][0]["motivo"] != "99" or sociedad else f"{nombres}: se lo queda el titular (factura {numero})",
                       _juntar(apuntes), origen=x0["de"])
        vendidos |= {ids}
    con_factura = {i for ids in vendidos for i in ids}
    for x in p["bienes"]:
        if not x["hasta"] or x["hasta"].year != diario.año or fuera(x):
            continue
        cuenta, amortizacion = DE_BIEN[x["clase"]]
        el_dia, motivo = f"«{x['nombre']}» se dio de baja el {fecha_escrita(x.get('cerro') or x['hasta'])}", x["motivo"]
        if x["id"] in con_factura:
            if x["clase"] in inversiones.INMUEBLES and (motivo != "99" or sociedad):
                diario.avisos.append(f"Venta de «{x['nombre']}»: lo cobrado, sin el IVA, está en la 555, porque aquí no consta lo que costó el suelo. Sácalo con un asiento de ajuste: "
                                     f"la 555 al debe por lo cobrado y la {amortizacion} por lo amortizado ({_eur(inversiones.amortizado(x))}); la {cuenta} al haber por {_eur(x['valor'])} y la 210 "
                                     "por el suelo; y la diferencia, a pérdida (671) o a beneficio (771).")
        elif motivo in ("03", "04", "05", "06") or motivo == "99" and not sociedad:
            contra = titular if motivo == "99" else "671"
            diario.asiento(x["hasta"].isoformat(), f"Baja de {x['nombre']}: {inversiones.MOTIVOS[motivo].lower()}", _juntar(sale([x]) + [(contra, inversiones.neto(x), 0, "")]),
                           origen="Bienes de inversión")
        elif motivo == "99":
            diario.avisos.append(f"El bien {el_dia} porque ya no se usa, pero sigue siendo de la sociedad: sigue en su balance (cuenta {cuenta}, con su amortización en la "
                                 f"{amortizacion}) hasta que se venda o se tire.")
        else:
            falta = "falta la factura con la que se vendió" if motivo == "02" else "no dice por qué"
            diario.avisos.append(f"El bien {el_dia} y {falta}: deja de amortizarse, pero sigue en el balance (cuenta {cuenta}, con su amortización acumulada en la "
                                 f"{amortizacion}). Dilo en «Año» y su baja se apunta sola.")


IMPUESTOS = re.compile(r"AEAT|AGENCIA TRIB|HACIENDA|IMPUESTO|TRIBUT|TGSS|SEG(URIDAD)?\.? ?SOC|MOD(ELO)?\.? ?(303|111|115|130|200|202)")
# lo que se paga y no baja el Impuesto sobre Sociedades: un donativo (art. 15.e de su ley, y da la deducción de la Ley 49/2002), una multa o un recargo (art. 15.c) y una compra que no
# se justifica con su factura (art. 106.4 de la Ley General Tributaria)
NO_SE_DEDUCE = {"donativo": "Donativo", "multa": "Multa, sanción o recargo", "compra": "Compra sin factura"}
SEGURIDAD_SOCIAL = re.compile(r"TGSS|TESORERIA GENERAL|SEG(URIDAD)?\.? ?SOC")
DEL_TITULAR = ("100", "102", "130", "131", "714")  # la renta, sus pagos a cuenta y el patrimonio los paga la persona, y no el negocio


def _quien_paga(ingresos, diario):
    """De un cobro del banco que nadie ha casado con una factura emitida aquí, de qué cliente es («NIF Nombre»): el único al que nombra su texto o, si no nombra a
    ninguno, el único con una factura de ese importe de antes de ese día. «», si no se sabe. Se pregunta por orden de fecha: la factura que se cobra ya no vale para
    otro cobro. Las ventas escritas a mano iban a la cuenta de cada cliente y sus cobros a una de todos, y el saldo de ninguno valía."""
    from .banco import palabras, quien_sale

    clientes, facturas = {}, defaultdict(float)
    for a in diario.asientos:
        for x in a["apuntes"]:
            if x["cuenta"] == "430" and (nif := nif_de(x["tercero"])):
                clientes.setdefault(nif, x["tercero"])
                if a["orden"] == 0:  # lo que ya debía al empezar el año
                    facturas[nif, "", a["fecha"]] += x["debe"] - x["haber"]
    for x in ingresos:
        if x.get("nif"):
            facturas[x["nif"], x["numero"], x["fecha"]] += x["base"] + x["cuota"] + (x.get("recargo") or 0) + (x.get("iva_oss") or 0) - x["retencion"]
    nombrados = quien_sale({nif: t.removeprefix(nif).strip() for nif, t in clientes.items()})

    def de(m):
        suyas = [k for k, n in facturas.items() if k[2] <= m["fecha"] and abs(n - m["importe"]) < .005]
        quienes = nombrados(palabras(m["texto"])) or {nif for nif, _, _ in suyas}
        if len(quienes) != 1:
            return ""
        nif, = quienes
        if esa := next((k for k in suyas if k[0] == nif), None):
            del facturas[esa]
        return clientes.get(nif, "")

    return de


def _acumulado_403(diario, año, correcciones, bienes=()):
    """{periodo: (base previa, retenciones, resultado contable)} de los 3, 9 y 11 primeros meses: resultado antes del impuesto (grupos 6 y 7)
    más lo no deducible (`correcciones`: (fecha, concepto, importe)), las retenciones que han hecho los clientes y el resultado solo, hasta el último día de esos
    meses. La amortización va en el diario por trimestres: para los 11 meses se resta además la de octubre y noviembre, por días."""
    from .sociedades import CORTES_403

    sale = {}
    for periodo, _, meses in CORTES_403:
        fin_d = date(año, meses + 1, 1) - timedelta(days=1)
        fin = fin_d.isoformat()
        resultado = sum(x["haber"] - x["debe"] for a in diario.asientos if a["fecha"] <= fin for x in a["apuntes"] if x["cuenta"][0] in "67")
        if meses % 3:  # a mitad de trimestre: lo amortizado desde que empezó
            desde = date(año, meses - meses % 3 + 1, 1) - timedelta(days=1)  # el último día del trimestre anterior
            resultado -= sum(round((inversiones.acumulado(x, fin_d) - inversiones.acumulado(x, desde)) * x["afecto"] / 100, 2) for x in bienes)
        retenciones = sum(x["debe"] - x["haber"] for a in diario.asientos if a["fecha"] <= fin and not a["origen"].startswith("Modelo 202")
                          for x in a["apuntes"] if x["cuenta"] == "473")
        sale[periodo] = (_r(resultado + sum(n for f, _, n in correcciones if f <= fin)), _r(retenciones), _r(resultado))
    return sale


def _hay_algo(b, año):
    """Si ese año se ha llevado con el programa: algo escrito a mano para él o trimestres suyos presentados con él. Unas facturas o un extracto
    que caen en ese año no bastan (llegan facturas de diciembre en enero, y un extracto puede empezar antes), ni los justificantes de lo que se
    presentó con otro programa (`presentados`): su cierre saldría sin nada, y con él la apertura del siguiente."""
    return b.hoja(año).get("version", 0) > 0 or any(not c.get("externo") for c in (b.cierres.get(año) or {}).values())


def _declarado(b, año, p=None, cual=""):
    """Lo de cada declaración de ese año con Hacienda, para casarlo con el banco: ([{«t», «meses» (en los que se paga), «pagar», «devolver», «cuenta», «que»}] con
    lo que se presentó o, si aún no se ha presentado, con lo que sale ahora; [{«dia», «pagar», «devolver», «de_mas», «cuenta», «dicho»}] con lo de corregirlas
    después). Sin `p` (un año que no se lleva aquí), solo lo presentado. `cual`: cómo se dice de qué año es."""
    from . import no_periodica, rectificar

    hecho, por_mes, marcas = b.cierres.get(año) or {}, b.meses_303.get(año) or {}, b.otros_presentados.get(año) or {}
    datos, titular = (p or {}).get("datos") or {}, "551" if ((p or {}).get("datos") or {}).get("sociedad") else "550"
    hay = []  # (trimestre, qué, periodo, de quién, su cierre, sus casillas de ahora, cuenta, cómo se dice)
    for t in (1, 2, 3, 4):
        c, (iva, irpf) = hecho.get(t) or {}, p["modelos"][t - 1] if p else ({}, {})
        if datos.get("sin_303"):  # el IVA de lo que compra en otro país de la UE o con inversión del sujeto pasivo, en el 309: uno por cada clase
            suyos = {m.hecho: m for m in no_periodica.modelos(t, p["gastos"], datos)}
            hay += [(t, f"309:{h}", f"{t}T", de, c, suyos.get(h, {}), "4750", f"IVA del {t}T{cual} (309)") for h, (_, de) in no_periodica.HECHOS.items()]
        elif p and p["meses_303"]:  # con el SII, uno por mes
            hay += [(t, f"303:{per}", per, "", por_mes.get(per) or {}, m, "4750", f"IVA {'del ' + per if per.endswith('T') else 'de ' + nombre_periodo(per)}{cual}")
                    for per, meses, m in p["meses_303"] if (meses[0] - 1) // 3 + 1 == t]
        else:
            hay.append((t, "303", f"{t}T", "", c, iva, "4750", f"IVA del {t}T{cual}"))
        for modelo, hacer in rectificar.RETENCIONES:
            marca = marcas.get(f"{modelo} 4T") if t == 4 and not c else None
            hay.append((t, modelo, f"{t}T", "", marca if isinstance(marca, dict) else c, hacer(t, p["gastos"]) if p else {}, "4751",
                        f"retenciones del {t}T{cual} ({modelo})"))
        if p and p["130s"]:  # comunidad de bienes: cada uno paga el suyo; si salió de la cuenta de la comunidad, es algo que se lleva él
            hay += [(t, f"130:{x['clave']}", f"{t}T", llamarlo(x), c, m, titular, f"130 del {t}T{cual} de {llamarlo(x)}") for x, m in del_trimestre(p, t)]
        elif not datos.get("sociedad"):
            hay.append((t, "130", f"{t}T", "", c, {} if getattr(irpf, "no_toca", "") else irpf, titular, f"130 del {t}T{cual} (IRPF del titular)"))
    sale, despues = [], []
    for t, que, periodo, de, c, ahora, cuenta, dicho in hay:
        modelo = que.partition(":")[0]
        d = rectificar.dinero(c, que) if rectificar.suyas(c, que) or any(y["que"] == que for y in c.get("corregido") or ()) else {
            "pagar": max(0, _r(ahora.get(RESULTADO[modelo]) or 0)), "devolver": 0, "despues": []}
        ultimo = rectificar.ultimo_dia(año, {"modelo": modelo, "t": t, "periodo": periodo})
        desde = date(año, 3 * t if periodo.endswith("T") else int(periodo), 28) + timedelta(days=4)  # el mes siguiente a lo que se declara
        sale.append({"t": t, "meses": _meses(desde, ultimo), "pagar": d["pagar"], "devolver": d["devolver"], "cuenta": cuenta, "que": dicho, "clave": f"{modelo} {periodo}",
                     "de": f"{modelo} {'del ' + periodo if periodo.endswith('T') else 'de ' + nombre_periodo(periodo)} de {año}" + (f" ({de})" if de else "")})
        despues += [y | {"cuenta": cuenta, "dicho": rectificar.dicho({"modelo": modelo, "periodo": periodo, "de": de}) + f" de {año}"} for y in d["despues"]]
    return sale, despues


def _meses(desde, hasta):
    """Los meses («AAAA-MM») entre esos dos días, con los dos."""
    a, z = (12 * f.year + f.month - 1 for f in (desde, hasta))
    return tuple(f"{n // 12}-{n % 12 + 1:02d}" for n in range(a, z + 1))


def _esperados(año, apertura, declarado, corregido, p, pagos):
    """Los pagos de impuestos y Seguridad Social que tocan este año: [(meses «AAAA-MM», importe, cuenta, qué[, «303 3T»])]. Con cuenta None, el pago ya
    tiene su asiento (el 202) y el cargo del banco solo se quita de lo pendiente. `declarado` y `corregido`: lo de `_declarado`, también lo del año
    anterior: lo que no se sabe de él sale de la apertura."""
    from .oss import modelo_369

    sale = [((f.isoformat()[:7],), pago, None, f"202 {periodo}") for periodo, f, _, pago in pagos]
    del_año = [x for x in declarado if x["pagar"] > 0 and any(m[:4] == str(año) for m in x["meses"])]
    de_enero = {x["cuenta"] for x in del_año if x["meses"][0] == f"{año}-01"}
    meses = {"4750": ("01", "IVA del 4T del año anterior"), "4751": ("01", "retenciones del 4T del año anterior"),
             "4759": ("01", "IVA de otros países de la UE (369) del 4T del año anterior"),
             "476": ("01", "Seguridad Social de diciembre"), "4752": ("07", "Impuesto sobre Sociedades del año anterior")}
    for c, (mes, que) in meses.items():
        if c not in de_enero and (n := _r(-apertura.get(c, 0))) > 0:
            sale.append(((f"{año}-{mes}",), n, c, que))
    # lo que se paga es lo que salió al presentarlo; al corregirlo, la diferencia, el día en que se presenta (se apunta aquí ese día o algo después)
    sale += [(x["meses"], x["pagar"], x["cuenta"], x["que"], x["clave"]) for x in del_año]
    for y in corregido:
        if y["pagar"] > 0:
            dia = date.fromisoformat(y["dia"])
            sale.append((_meses(dia.replace(day=1) - timedelta(days=1), dia), y["pagar"], y["cuenta"], f"corrección del {y['dicho']}"))
    for t in (1, 2, 3):
        if (n := modelo_369(t, p["ingresos"])["total"]) > 0:
            sale.append(((f"{año}-{3 * t + 1:02d}",), n, "4759", f"IVA de otros países de la UE (369) del {t}T"))
    return sale


def consta(b, año, t, clave):
    """Si esa declaración («303 3T», «303 07», «111 4T») consta como presentada: con su trimestre, con su mes o aparte."""
    modelo, _, periodo = clave.partition(" ")
    return bool(t in (b.cierres.get(año) or {}) or clave in (b.otros_presentados.get(año) or {}) or modelo == "303" and periodo in (b.meses_303.get(año) or {}))


def pagos_de_declaraciones(b, cargos):
    """{id: {«que»: «303 del 3T de 2026», «año», «t», «clave»}} de los cargos del banco que son el pago de una declaración, por lo mismo que en el diario: el importe y el mes; y
    el que se pagó después de su plazo, si el banco dice de qué modelo es. `cargos`: los que hay, también los ya decididos, para no dar dos veces la misma."""
    from .banco import es_impuesto
    from .cuentas import mirar

    sale, de_cada = {}, {}
    for tarde in (False, True):
        for m in sorted(cargos, key=lambda m: (m["fecha"], str(m["id"]))):
            if m["id"] in sale or tarde and not es_impuesto(m["texto"]):
                continue
            for año in (int(m["fecha"][:4]), int(m["fecha"][:4]) - 1):
                if año not in de_cada:
                    de_cada[año] = [x for x in _declarado(b, año, mirar(b, año, 4) if año in AÑOS else None)[0] if x["pagar"] > 0]
                # del que se pagó tarde, el último que había vencido: el alquiler y las nóminas salen a lo mismo todos los trimestres
                x = next((x for x in de_cada[año][::-1 if tarde else 1] if abs(x["pagar"] + m["importe"]) < .01 and (
                    m["fecha"][:7] in x["meses"] or tarde and x["clave"].startswith(es_impuesto(m["texto"])) and x["meses"][-1] < m["fecha"][:7])), None)
                if x:
                    de_cada[año].remove(x)
                    sale[m["id"]] = {"que": x["de"], "año": año, "t": x["t"], "clave": x["clave"]}
                    break
    return sale


def pagadas_en_el_banco(b):
    """{(año, «303 3T»)} de las declaraciones cuyo pago se ve en el banco."""
    from .banco import Banco

    banco = Banco(b)
    return {(x["año"], x["clave"]) for x in banco.impuestos(banco.emparejado()["movimientos"]).values()}


def _casar(esperados, m, n):
    """De los pagos de `_esperados`, el que es ese cargo por su importe y su mes, que ya no se espera más; y el que se pagó después de su plazo, si el banco dice de qué modelo es,
    como en `pagos_de_declaraciones`."""
    from .banco import es_impuesto

    casa, modelo = next((c for c in esperados if m["fecha"][:7] in c[0] and abs(c[1] - n) < .01), None), es_impuesto(m["texto"])
    if not casa and modelo:
        casa = max((c for c in esperados if c[4:] and c[4].startswith(modelo) and c[0][-1] < m["fecha"][:7] and abs(c[1] - n) < .01), key=lambda c: c[0][-1], default=None)
    if casa:
        esperados.remove(casa)
    return casa


def _saldos(asientos):
    """{cuenta: saldo deudor} de lo que no está a cero, sin el asiento de cierre."""
    suma = defaultdict(float)
    for a in asientos:
        for x in a["apuntes"] if a["orden"] != 10 else ():
            suma[x["cuenta"]] += x["debe"] - x["haber"]
    return {c: n for c, v in suma.items() if (n := _r(v))}


def _de_cada_uno(asientos):
    """[(cuenta, «NIF Nombre» o «», saldo deudor)] sin el asiento de cierre: las de proveedores y clientes, lo de cada uno (por su NIF; lo de quien no se sabe,
    junto). El año se cierra y se abre así, para que en otro programa la cuenta de cada uno siga con lo suyo."""
    suma, quien = defaultdict(float), {}
    for a in asientos:
        for x in a["apuntes"] if a["orden"] != 10 else ():
            clave = x["cuenta"], nif_de(x["tercero"]) if x["cuenta"] in POR_TERCERO else ""
            suma[clave] += x["debe"] - x["haber"]
            if clave[1]:
                quien[clave] = x["tercero"]
    return [(c, quien.get((c, nif), ""), n) for (c, nif), v in sorted(suma.items()) if (n := _r(v))]


def _cerrar(diario, año):
    """Asiento de cierre: deja a cero todas las cuentas que quedan con saldo (las del balance)."""
    apuntes = [(c, max(0, -v), max(0, v), quien) for c, quien, v in _de_cada_uno(diario.asientos)]
    diario.asiento(f"{año}-12-31", "Asiento de cierre", apuntes, orden=10, origen="Cierre del año")


def _juntar(apuntes):
    """Une los apuntes de la misma cuenta y tercero en un asiento (una factura con varios tipos de IVA da una línea por cuenta)."""
    suma = {}
    for c, d, h, t in apuntes:
        x = suma.setdefault((c, t), [0, 0])
        x[0] += d
        x[1] += h
    sale = []
    for (c, t), (d, h) in suma.items():
        neto = _r(d - h)
        sale.append((c, max(0, neto), max(0, -neto), t))
    return sale


def _apertura(diario, b, año, p, sociedad=False, titular="550", anterior=None):
    """El asiento del 1 de enero. Devuelve ({cuenta: saldo} de lo abierto (deudor, positivo), de dónde sale).

    Por orden: la apertura escrita a mano en «Contabilidad» (para empezar con el balance de otro programa); el cierre del año anterior,
    si se llevó aquí (el resultado pasa a capital del titular o, en una sociedad, a donde diga su reparto, menos el dividendo, que espera al
    día de la junta: `_dividendo`); o, si no, lo que se sabe: los bienes de antes con lo ya amortizado y el saldo del banco del extracto, contra
    capital. En la sociedad que se constituye este año no hay nada que abrir: es el asiento de su constitución, ese día, con el capital que deben
    los socios (5580) hasta que lo ponen (`Diario.de_los_socios`)."""
    from .banco import Banco

    inicio, nace, dado = date(año, 1, 1), diario.desde != f"{año}-01-01", None
    movs = [m for m in Banco(b)._todo()[0] if m["fecha"][:4] == str(año)]
    antes = Banco(b).antes_de(año)  # el saldo de antes del primer movimiento del año, de cada cuenta (con dos, la apertura era la de una sola)
    banco = _r(sum(antes.values())) if antes else None
    escrita, errores = leer_apertura(b.hoja(año).get("apertura") or [])
    diario.avisos += [f"{x} No cuenta hasta que se corrija." for x in errores]
    apuntes, origen = [], ""
    if escrita:
        # el balance de otro programa trae el resultado del año anterior en la 129, que aquí es la del resultado de este año: como al abrir
        # desde el cierre hecho aquí, se aplica (sociedad) o pasa al capital del titular
        if (de_antes := _r(sum(v for c, v in escrita if c[:3] == "129"))):
            resultado, escrita = -de_antes, [(c, v) for c, v in escrita if c[:3] != "129"]
            if sociedad:
                from .cuentas_anuales import aplicacion

                legal, negativos = -_r(sum(v for c, v in escrita if c[:3] == "112")), _r(sum(v for c, v in escrita if c[:3] == "121"))
                for _, destino, importe in aplicacion(resultado, p["datos"].get("capital") or 0, legal, negativos):
                    escrita.append((destino, -importe if resultado > 0 else importe))
                    if destino != "112":  # art. 25.2: la reserva legal no cuenta como fondos propios
                        diario.incremento_fp += importe if resultado > 0 else -importe
            else:
                escrita.append(("102", de_antes))
            diario.avisos.append(f"La apertura trae en la 129 el resultado de {año - 1} ({_eur(abs(de_antes))} de {'beneficio' if resultado > 0 else 'pérdida'}), "
                                 "y la 129 es la del resultado de este año: "
                                 + ("se ha aplicado como propone la ley (pérdidas de años anteriores, reserva legal y reservas voluntarias; una pérdida, a "
                                    "resultados negativos). Si la junta lo aplicó de otra forma, escribe la apertura con esas cuentas y sin la 129."
                                    if sociedad else "pasa al capital del titular (102)."))
        apuntes, origen = [(c, max(0, v), max(0, -v), "") for c, v in escrita], "Escrita a mano"
        diario.sin_desembolsar = max(0, _r(sum(v for c, v in escrita if c == "5580")))
        if (dif := _r(sum(v for _, v in escrita))):
            diario.avisos.append(f"La apertura escrita no cuadra ({descuadre(dif)}): la diferencia va a la 555.")
            apuntes.append(("555", max(0, -dif), max(0, dif), ""))
    elif anterior and not nace:
        origen, saldos = f"Cierre de {año - 1}", _saldos(anterior["asientos"])
        for c, quien, v in _de_cada_uno(anterior["asientos"]):
            if c[0] in "67":
                continue
            if c == "129" and sociedad:  # el resultado, aplicado como se ha escrito en las cuentas de ese año o, si no, como se propone
                from .cuentas_anuales import aplicacion, repartir

                resultado = -v
                previo = (anterior.get("impuesto") or {}).get("200") or {}
                propuesta = aplicacion(resultado, p["datos"].get("capital") or 0, -saldos.get("112", 0), saldos.get("121", 0), previo.get("capitalizacion", 0), previo.get("nivelacion", 0))
                filas, retencion, _ = repartir(b.hoja(año - 1).get("aplicacion"), propuesta, resultado)
                for _, destino, importe in filas:
                    if destino == "526":  # hasta que lo acuerda la junta no se debe: se queda en la 129, y ese día pasa a la cuenta de los socios
                        dado = (importe, retencion)
                        destino = "129"
                    elif destino not in ("112", "1149"):  # art. 25.2: la reserva legal y la de nivelación no cuentan como fondos propios
                        diario.incremento_fp += importe if resultado > 0 else -importe
                    apuntes.append((destino, 0, importe, "") if resultado > 0 else (destino, importe, 0, ""))
                continue
            if c in ("129", "550") and not sociedad:  # el resultado y lo que se llevó el titular, a su capital
                c = "102"
            apuntes.append((c, max(0, v), max(0, -v), quien))
        diario.sin_desembolsar = max(0, saldos.get("5580", 0))
    else:
        origen = "Bienes de inversión y banco"
        for x in p["bienes"]:
            if x["desde"] < inicio and not (x["hasta"] and x["hasta"] < inicio):
                cuenta, amort = DE_BIEN[x["clase"]]
                apuntes += [(cuenta, x["valor"], 0, x["nombre"]), (amort, 0, inversiones.amortizado(x, date(año - 1, 12, 31)), x["nombre"])]
        if banco is not None:
            apuntes.append(("572", max(0, banco), max(0, -banco), ""))
        elif movs and not nace:
            diario.avisos.append("El extracto no trae saldos: el banco empieza el año a cero y su saldo final no será el real.")
        from .almacen import Almacen

        inicial, _ = Almacen(b).cierre(año - 1)
        if inicial:  # las existencias contadas (o del almacén) a 31 de diciembre del año anterior
            apuntes.append(("300", inicial, 0, ""))
        apuntes += fondos.al_empezar(b, año)
        if p["datos"].get("pendiente"):  # el IVA a compensar que venía del año anterior: Hacienda deudora
            apuntes.append(("4700", p["datos"]["pendiente"], 0, ""))
        # y lo último del año anterior, si se dio por presentado aquí: lo que salió a pagar se debía a 1 de enero (y lo pedido, se esperaba)
        apuntes += [(x["cuenta"], 0, x["pagar"], "") for x in _declarado(b, año - 1)[0] if x["t"] == 4 and x["cuenta"] in ("4750", "4751")]
        apuntes += [("4709", x["devolver"], 0, "") for x in _declarado(b, año - 1)[0] if x["t"] == 4]
        neto = _r(sum(a[1] - a[2] for a in apuntes))
        if sociedad:
            capital = p["datos"].get("capital") or 0
            if (creada := p["datos"].get("constitucion")) and creada.year > año:  # todavía no existía
                capital = 0
            resto = _r(neto - capital)
            if nace:  # lo que ya estaba en el banco lo han puesto ellos
                origen, diario.sin_desembolsar = "Constitución de la sociedad", max(0, -resto)
                apuntes += [("100", 0, capital, ""), ("551", 0, max(0, resto), ""), ("5580", max(0, -resto), 0, "")]
            else:
                apuntes += [("100", 0, capital, ""), ("120", 0, max(0, resto), ""), ("121", max(0, -resto), 0, "")]
        else:
            apuntes.append(("102", max(0, -neto), max(0, neto), ""))
    apuntes, abierto = _juntar(apuntes), defaultdict(float)
    for c, d, h, _ in apuntes:
        abierto[c] = _r(abierto[c] + d - h)
    if (escrita or origen.startswith("Cierre")) and banco is not None and abs(abierto.get("572", 0) - banco) > .005:
        diario.avisos.append(f"El banco abre con {_eur(abierto.get('572', 0))} según {origen.lower()}, pero el extracto dice {_eur(banco)}: revisa la apertura "
                             "o el extracto.")
    diario.asiento(diario.desde, "Asiento de apertura" if escrita or not nace else origen, apuntes, orden=0, origen=origen)
    if dado:
        _dividendo(diario, b, año, *dado)
    # bienes dados de alta este año sin factura del año: los aporta el titular o un socio. Si su factura se apuntó en un año anterior llevado
    # aquí, el bien ya viene en la apertura (comprado en diciembre y en uso desde enero): no se da de alta otra vez
    facturas_año = {x["id"] for x in p["gastos"] + p.get("tardios", []) if x.get("inversion")} | set((anterior or {}).get("inversiones", ()))
    if escrita:  # la apertura escrita es el balance a 1 de enero de otro programa: lleva ya lo facturado antes de este año
        facturas_año |= {f["id"] for f in b.todas() if (f["datos"].get("fecha") or "9") < str(año)}
    for x in p["bienes"]:
        if x["desde"].year == año and x.get("factura") not in facturas_año:
            cuenta = DE_BIEN[x["clase"]][0]
            pone = diario.de_los_socios(x["valor"], titular) if sociedad else [(titular, 0, x["valor"], "")]
            diario.asiento(x["desde"].isoformat(), f"Alta del bien {x['nombre']}", [(cuenta, x["valor"], 0, x["nombre"]), *pone], origen="Bienes de inversión")
    return dict(abierto), origen


def _dividendo(diario, b, año, importe, retencion):
    """El dividendo que la junta acuerda este año con el resultado del anterior: ese día se debe a los socios (526) y se retiene su IRPF (4751), que se ingresa con el modelo 123.
    El día es el que se ha escrito para certificar las cuentas; si no, el último para aprobarlas (30 de junio, art. 164 de la Ley de Sociedades de Capital)."""
    from .resumen import habil

    dia = fecha_iso((b.hoja(año - 1).get("deposito") or {}).get("junta_fecha")) or ""
    dia = dia if dia[:4] == str(año) else f"{año}-06-30"
    diario.asiento(dia, f"Dividendo con el resultado de {año - 1}", [("129", importe, 0, ""), ("526", 0, _r(importe - retencion), ""), ("4751", 0, retencion, "")], origen="Junta general")
    if retencion:
        t = (int(dia[5:7]) + 2) // 3
        vence = habil(date(año + (t == 4), 3 * t % 12 + 1, 20))
        diario.dividendo = (date.fromisoformat(dia), vence, retencion)
        diario.avisos.append(f"Del dividendo de {_eur(importe)} se retienen {_eur(retencion)} a los socios: se ingresan con el modelo 123 hasta el {fecha_escrita(vence)} y se dice de quién son en el "
                             f"193, en enero de {año + 1}. Esos dos modelos no se hacen aquí.")


AJUSTE = "Ajuste escrito a mano"


def leer_ajustes(filas, año):
    """Los asientos de ajuste del año ([{id, fecha, concepto, apuntes: [{cuenta, debe, haber}], no_deduce: «si»}], como se guardan) que se entienden y cuadran:
    [{id, fecha, concepto, apuntes: [(cuenta, debe, haber)], no_deduce}], y los errores de los que no (no cuentan). `no_deduce`, en una sociedad: lo que mueve del
    resultado no cuenta en su impuesto (una multa, art. 15.c de la ley)."""
    sale, errores = [], []
    for i, f in enumerate(filas, 1):
        fecha, concepto = str(f.get("fecha", "")), str(f.get("concepto", "")).strip()[:120] or "Ajuste"
        mal = "" if fecha[:4] == str(año) and fecha_iso(fecha) == fecha else f"la fecha tiene que ser un día de {año}" if fecha else "falta la fecha"
        apuntes = []
        for x in f.get("apuntes") or []:
            c, (d, h, que) = str(x.get("cuenta", "")).strip(), _linea(x, "1234567")
            if not que and (d < 0 or h < 0):
                que = f"los importes van sin signo (si en la {c} es al revés, escríbelo en la otra columna)"
            mal = mal or que
            if not que and (d or h):
                apuntes.append((c, _r(d), _r(h)))
        if not mal and len(apuntes) < 2:
            mal = "hacen falta dos líneas con importe"
        if mal:
            errores.append(f"El ajuste {i} («{concepto}») no se entiende: {mal}.")
        elif abs(dif := _r(sum(d - h for _, d, h in apuntes))) > .005:
            errores.append(f"El ajuste {i} («{concepto}») no cuadra: {descuadre(dif)}.")
        else:
            sale.append({"id": str(f.get("id", "")), "fecha": fecha, "concepto": concepto, "apuntes": apuntes, "no_deduce": f.get("no_deduce") == "si"})
    return sale, errores


def _linea(x, grupos):
    """(debe, haber, por qué no se entiende o «») de una línea escrita a mano ({cuenta, debe, haber}), con una cuenta de esos grupos («12345»)."""
    from .importes import cantidad

    c = str(x.get("cuenta", "")).strip()
    d, h = (cantidad(x.get(k) or "0") for k in ("debe", "haber"))
    if not re.fullmatch(rf"[{grupos}]\d{{2,9}}", c):
        return d, h, f"«{c}» no es una cuenta de los grupos {grupos[0]} {'y' if len(grupos) == 2 else 'a'} {grupos[-1]}, con tres cifras o más" if c else "hay un importe sin su cuenta"
    return d, h, next((f"«{x[k]}», en la {c}, no es un importe" for k, n in (("debe", d), ("haber", h)) if n is None), "")


def descuadre(dif):
    """Lo que falta para que cuadre, dicho: `dif`, el debe menos el haber."""
    return f"faltan {_eur(abs(dif))} al {'haber' if dif > 0 else 'debe'}"


def leer_apertura(filas, grupos="12345"):
    """[(cuenta, saldo deudor positivo)] de lo escrito a mano ({cuenta, debe, haber}), y los errores. `grupos` «67»: los gastos e ingresos del año anterior, que van con
    la apertura cuando se llevó con otro programa, para la columna de ese año de las cuentas anuales."""
    sale, errores = [], []
    for i, f in enumerate(filas, 1):
        c = str(f.get("cuenta", "")).strip()
        if not c and not f.get("debe") and not f.get("haber"):
            continue
        d, h, mal = _linea(f, grupos)
        if mal:
            errores.append(f"La línea {i} de {'la apertura' if grupos == '12345' else 'los gastos e ingresos del año anterior'} no se entiende: {mal}.")
            continue
        sale.append((c, _r(d - h)))
    return sale, errores


def _regularizar(diario, año):
    """Gastos e ingresos a resultados (129), el 31 de diciembre."""
    saldos = defaultdict(float)
    for a in diario.asientos:
        for x in a["apuntes"]:
            if x["cuenta"][0] in "67":
                saldos[x["cuenta"]] += x["debe"] - x["haber"]
    apuntes = [
        (c, max(0, -s), max(0, s), "") for c, s in sorted(saldos.items()) if _r(s)
    ]
    resultado = _r(sum(saldos.values()))  # positivo: pérdidas
    apuntes.append(("129", max(0, resultado), max(0, -resultado), ""))
    diario.asiento(
        f"{año}-12-31",
        "Regularización: gastos e ingresos a resultados",
        apuntes,
        orden=9,
        origen="Cierre del año",
    )


def a_dia(asientos, dia):
    """El diario hasta ese día como si se cerrara entonces, con los gastos e ingresos llevados a resultados: para un balance y unos resultados a mitad de año. Lo que se apunta al
    acabarlo (el impuesto de una sociedad, las existencias) no está."""
    diario = Diario(int(dia[:4]))
    diario.asientos = [a for a in asientos if a["fecha"] <= dia and a["orden"] < 9]
    _regularizar(diario, diario.año)
    return diario.asientos


def _comprobar(diario, p, iva_t, sociedad=False, no_deducible=0, impuesto=None):
    """[(qué, lo de la contabilidad, lo de los modelos, si cuadra)]."""
    gasto = ingreso = cuota = 0.0
    hay_bajas = False
    for a in diario.asientos:
        if a["orden"] == 9 or a["origen"] in (AJUSTE, "Almacén"):  # los ajustes a mano y las existencias no están en los libros ni en el 130
            continue
        for x in a["apuntes"]:
            if x["cuenta"] in ("671", "771"):  # lo que se gana o se pierde con un bien del negocio que sale: no es de la actividad (`_bajas`)
                hay_bajas = True
            elif x["cuenta"] == "6300":
                cuota += x["debe"] - x["haber"]
            elif x["cuenta"] == "6301":  # el impuesto diferido no es un gasto de los libros
                continue
            elif x["cuenta"][0] == "6":
                gasto += x["debe"] - x["haber"]
            elif x["cuenta"][0] == "7":
                ingreso += x["haber"] - x["debe"]
    # lo que entró con los cuatro trimestres presentados es gasto del año y está en el diario, pero no en el 130 ni en los gastos del trimestre
    tardio = _r(sum(x["gasto"] for x in p.get("tardios") or []))
    y_tardio = " más lo que entró con los cuatro trimestres presentados" if tardio else ""
    sin_bajas = ", sin el resultado de los bienes que salen (671 y 771)" if hay_bajas else ""
    if sociedad:
        reg = p.get("regularizacion") or {}  # la regularización de la prorrata (639 o 634) no es un gasto apuntado: en el autónomo va en el 130
        prorrata = _r(reg.get("43", 0) + reg.get("44", 0))
        sale = [("Ventas (7) y los ingresos apuntados" + sin_bajas, _r(ingreso), _r(sum(x["ingreso"] for x in p["ingresos"]))),
                ("Gastos (6, sin el impuesto) y los gastos apuntados más lo no deducible" + y_tardio + sin_bajas, _r(gasto),
                 _r(sum(x["gasto"] for x in p["gastos"]) + no_deducible - prorrata + tardio)),
                ("Impuesto sobre Sociedades (6300) y cuota líquida del 200", _r(cuota), impuesto["200"]["liquida"])]
    else:
        iva, irpf = p["modelos"][-1]
        falta = getattr(irpf, "falta", None) or {}  # lo que declaró otro programa y no está en la carpeta: el 130 lo suma, y el diario no lo tiene
        if falta:
            diario.avisos.append(f"Faltan los apuntes de lo que se presentó con otro programa hasta el {falta['hasta']}T: aquí no hay {_eur(falta['01'])} de ventas ni {_eur(falta['02'])} de "
                                 "gastos que sí se declararon. Tráelo de los libros de aquel programa, en «Venir de otro programa».")
        sin_falta = ", sin lo que falta de lo presentado con otro programa" if falta else ""
        sale = [("Ventas (7) e ingresos del 130 (casilla 01)" + sin_bajas + sin_falta, _r(ingreso), _r(irpf["01"] - falta.get("01", 0))),
                ("Gastos (6) y gastos del 130 (casilla 02) sin el de difícil justificación" + y_tardio + sin_bajas + sin_falta, _r(gasto),
                 _r(irpf["02"] - irpf["dificil"] + tardio - falta.get("02", 0)))]
    for t in (1, 2, 3, 4):
        rep, sop = iva_t[t]
        if p["datos"]["sin_303"]:  # quien solo hace cosas exentas no presenta el 303: el IVA de lo que compra en otro país de la UE o con
            # inversión del sujeto pasivo (y el de un bien que venda) se declara con el 309
            suyo = _r(sum(x["cuota"] for x in p["gastos"] if x["t"] == t and x.get("clave")) + sum(x["cuota"] for x in p["ingresos"] if x["t"] == t))
            if suyo or _r(rep - sop):
                sale.append((f"IVA del {t}T que no va en un 303, sino en el 309", _r(rep - sop), suyo))
            continue
        sale.append((f"IVA del {t}T y diferencia del 303 (casilla 46)", _r(rep - sop), p["modelos"][t - 1][0]["46"]))
    resultado_ajustes = _r(sum(x["haber"] - x["debe"] for a in diario.asientos if a["origen"] == AJUSTE for x in a["apuntes"] if x["cuenta"][0] in "67"))
    if resultado_ajustes:
        diario.avisos.append(f"Los asientos de ajuste escritos a mano mueven el resultado en {_eur(resultado_ajustes)}"
                             + (": entran en el 200." if sociedad else ": no están en los libros ni en el 130 (si son gasto o ingreso del año, apúntalos también allí)."))
    debe = _r(sum(x["debe"] for a in diario.asientos for x in a["apuntes"]))
    haber = _r(sum(x["haber"] for a in diario.asientos for x in a["apuntes"]))
    sale.append(("Sumas del diario: debe y haber", debe, haber))
    return [{"que": q, "contabilidad": c, "modelos": m, "cuadra": abs(c - m) <= .01} for q, c, m in sale]


# --- libros que salen del diario ---


def mayor(asientos, con_cierre=False):
    """{cuenta: {"nombre", "apuntes": [{n, fecha, concepto, tercero, debe, haber, saldo}]}} con el saldo acumulado; sin el asiento de cierre,
    salvo que se pida, para que se vea con qué saldo acaba cada cuenta."""
    sale = {}
    for a in asientos:
        if a["orden"] == 10 and not con_cierre:
            continue
        for x in a["apuntes"]:
            c = sale.setdefault(
                x["cuenta"], {"nombre": x["nombre"], "apuntes": [], "saldo": 0.0}
            )
            c["saldo"] = _r(c["saldo"] + x["debe"] - x["haber"])
            c["apuntes"].append(
                {
                    "n": a["n"],
                    "fecha": a["fecha"],
                    "concepto": a["concepto"],
                    "tercero": x["tercero"],
                    "debe": x["debe"],
                    "haber": x["haber"],
                    "saldo": c["saldo"],
                }
            )
    return dict(sorted(sale.items()))


def sumas_y_saldos(asientos, antes_de_cerrar=True):
    """[{cuenta, nombre, debe, haber, deudor, acreedor}]. Por defecto sin la regularización, para ver los gastos e ingresos."""
    suma = {}
    for a in asientos:
        if a["orden"] == 10 or (antes_de_cerrar and a["orden"] == 9):
            continue
        for x in a["apuntes"]:
            s = suma.setdefault(
                x["cuenta"],
                {
                    "cuenta": x["cuenta"],
                    "nombre": x["nombre"],
                    "debe": 0.0,
                    "haber": 0.0,
                },
            )
            s["debe"] += x["debe"]
            s["haber"] += x["haber"]
    sale = []
    for c in sorted(suma):
        s = suma[c]
        neto = _r(s["debe"] - s["haber"])
        sale.append(
            s
            | {
                "debe": _r(s["debe"]),
                "haber": _r(s["haber"]),
                "deudor": max(0, neto),
                "acreedor": max(0, -neto),
            }
        )
    return sale


def _por_casillas(saldos, lineas):
    """[(casilla, partida, [(cuenta, nombre, saldo deudor)])] de esas cuentas ({cuenta: (nombre, saldo deudor)}), cada una en la casilla del modelo de cuentas anuales
    que le toca (`cuentas_anuales.DE_CUENTA`), por el orden de `lineas`, las del modelo; y las que no tienen casilla. Con listas propias, el balance de arriba y el de
    las cuentas anuales de la misma página daban dos totales. `lineas` va hasta los números romanos: lo de una casilla de más abajo se junta en el suyo."""
    from .cuentas_anuales import SUMAS, _casilla

    de = {c: total for total, partes in SUMAS.items() for c in partes}  # casilla → la de la que cuelga
    salen, sueltas = {c: [] for c, _ in lineas}, []
    for cuenta, (n, s) in saldos.items():
        casilla = "titular" if cuenta == "550" and "titular" in salen else _casilla(cuenta, s)
        while casilla and casilla not in salen:
            casilla = de.get(casilla)
        (salen[casilla] if casilla else sueltas).append((cuenta, n, s))
    return [(c, texto, salen[c]) for c, texto in lineas if salen[c]], sueltas


MASAS = {"11000": "A) Activo no corriente", "12000": "B) Activo corriente", "21000": "A) Patrimonio neto", "31000": "B) Pasivo no corriente", "32000": "C) Pasivo corriente"}


def balance(asientos):
    """{"activo": [(masa, [(cuenta, nombre, importe)], total)], "pasivo": [...], "total_activo", "total_pasivo"} al cierre, con las partidas del balance de las cuentas
    anuales de pymes y las cuentas de cada una. La cuenta corriente del titular (550) es suya: va con su capital, al que pasa al empezar el año (102)."""
    from .cuentas_anuales import ACTIVO, PASIVO

    saldos = {s["cuenta"]: (s["nombre"], n) for s in sumas_y_saldos(asientos, antes_de_cerrar=False) if (n := _r(s["debe"] - s["haber"]))}
    lineas, masa = [], ""
    for c, texto, nivel in ACTIVO + PASIVO:
        masa = MASAS.get(c, masa)
        if nivel == 1 or c in ("22000", "23000"):  # los números romanos, y los dos apartados del patrimonio que no los llevan
            lineas.append((c, f"{masa}: {texto}"))
        if c == "21100":
            lineas.append(("titular", f"{masa}: cuenta corriente del titular"))
    juntas, sueltas = _por_casillas(saldos, lineas)
    lados = {"activo": [], "pasivo": []}
    for casilla, texto, cuentas in juntas:
        lado = "activo" if casilla[0] == "1" else "pasivo"
        filas = [(c, n, _r(s if lado == "activo" else -s)) for c, n, s in cuentas]
        lados[lado].append((texto, filas, _r(sum(x[2] for x in filas))))
    for c, n, s in sueltas:  # sin casilla en el modelo: al lado que diga su saldo
        lados["activo" if s > 0 else "pasivo"].append((nombre(c), [(c, n, abs(s))], abs(s)))
    return {
        "activo": lados["activo"],
        "pasivo": lados["pasivo"],
        "total_activo": _r(sum(m[2] for m in lados["activo"])),
        "total_pasivo": _r(sum(m[2] for m in lados["pasivo"])),
    }


SIN_PARTIDA = "Otros gastos e ingresos (cuentas sin partida aquí)"


def pyg(asientos):
    """[(partida, importe con su signo: ingresos +, gastos −)], resultado: las mismas partidas que la cuenta de resultados de las cuentas anuales de pymes."""
    from .cuentas_anuales import PYG

    saldos = {s["cuenta"]: (s["nombre"], _r(s["debe"] - s["haber"])) for s in sumas_y_saldos(asientos) if s["cuenta"][0] in "67"}
    juntas, sueltas = _por_casillas(saldos, [(c, texto) for c, texto, nivel in PYG if nivel == 1])
    # lo que no tiene partida en el modelo va junto: el resultado es siempre el de la regularización (129)
    filas = [(texto, _r(-sum(s for _, _, s in cuentas))) for _, texto, cuentas in [*juntas, ("", SIN_PARTIDA, sueltas)]]
    return [f for f in filas if f[1]], _r(sum(f[1] for f in filas))
