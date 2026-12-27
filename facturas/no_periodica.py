"""Modelo 309, la autoliquidación «no periódica» del IVA: la de quien no presenta el 303 y compra algo cuyo IVA tiene que declarar él.

La presenta, solo por los trimestres en que pasa, quien está en recargo de equivalencia, quien solo hace operaciones exentas (sanidad,
enseñanza…) y quien está en el régimen de la agricultura, la ganadería y la pesca (art. 71.8.4.º del Reglamento del IVA; Orden
HAC/3625/2003). Son las líneas con «clave» de `apuntes.de_facturas`, y dos cosas distintas («hecho imponible» en el impreso):

- «ue» (1): la mercancía y los bienes comprados a una empresa de otro país de la UE.
- «isp» (3): lo demás que llega sin IVA porque lo declara quien compra (art. 84.Uno.2.º de la Ley del IVA): servicios de quien no está aquí,
  también los de la UE, obras, chatarra…

El impreso y el diseño de registro solo dejan marcar una de las dos: si en un trimestre las hay de las dos clases, salen dos declaraciones. En
recargo, lo comprado para revender lleva además el recargo (arts. 156 y 157 de la ley); lo de uso propio y los servicios, no. No se deduce nada:
se paga todo, y ya cuenta como gasto en la compra. Se presenta y se paga en el plazo del 303 del trimestre.

Lo que llega con su trimestre ya presentado no va en el siguiente, sino en otro 309 de aquel (complementaria, si ya hubo uno): se avisa y se
prepara en ese trimestre, en «Corregir lo presentado» (`rectificar`). El que sale negativo por un abono no se hace: la casilla 24 no lo admite.

Los exentos y los agricultores no declaran aquí los bienes de la UE mientras no pasan de 10.000 € al año (art. 14 de la ley): les cobran el IVA del
otro país, que es más gasto (`comprobar.de_fuera`). En recargo no hay ese límite. Sin hacer: medios de transporte nuevos, la venta de inmuebles
y el reintegro de compensaciones."""

from .anual import son_bienes
from .apuntes import RECARGO_UE, trimestre
from .importes import eur as _eur
from .trimestre import Modelo

LIMITE = 10000  # art. 14.Dos de la Ley del IVA
HECHOS = {"ue": ("1", "compras de bienes a otros países de la UE"),
          "isp": ("3", "servicios de fuera y demás compras con inversión del sujeto pasivo")}
IVA = {4: ("01", "02", "03"), 10: ("04", "05", "06"), 21: ("07", "08", "09")}  # tipo → base, tipo y cuota
RECARGO = {0.5: ("10", "11", "12"), 1.4: ("13", "14", "15"), 5.2: ("16", "17", "18")}  # sin orden fijo en el impreso: de menor a mayor
CUOTAS = [x[2] for x in (*IVA.values(), *RECARGO.values())]
TITULOS_309 = (("01", "Compras al 4 %: base"), ("03", "IVA"), ("04", "Compras al 10 %: base"), ("06", "IVA"), ("07", "Compras al 21 %: base"), ("09", "IVA"),
               ("10", "Recargo de equivalencia al 0,5 %: base"), ("12", "Recargo"), ("13", "Recargo de equivalencia al 1,4 %: base"), ("15", "Recargo"),
               ("16", "Recargo de equivalencia al 5,2 %: base"), ("18", "Recargo"), ("22", "Total de las cuotas"), ("24", "Resultado: a ingresar"))


def situacion(datos):
    """La casilla de «Situación tributaria» del impreso."""
    return "1" if datos["agricola"] else "2" if datos["recargo"] else "3"


def _hecho(x):
    return "ue" if x["clave"] == "09" and son_bienes(x) else "isp"


def _mias(t, gastos):
    return [x for x in gastos if x["t"] == t and x.get("clave") and x["cuota"] and not x.get("de_antes")]


def modelos(t, gastos, datos):
    """Las declaraciones del trimestre `t`: un `Modelo` por cada clase de compra, con `hecho` («ue» o «isp») y `situacion`. Ninguna, si se
    presenta el 303."""
    sale = {}
    for x in _mias(t, gastos) if datos["sin_303"] else ():
        if x.get("tarde"):
            continue
        m = sale.setdefault(_hecho(x), Modelo())
        base, _, cuota = IVA[x["tipo"]]
        m.sumar(base, x, x["base"]), m.sumar(cuota, x, x["cuota"])
        if x.get("recargo_propio"):
            base, _, cuota = RECARGO[RECARGO_UE[x["tipo"]]]
            m.sumar(base, x, x["base"]), m.sumar(cuota, x, x["recargo_propio"])
    for hecho, m in sale.items():
        m.hecho, m.situacion = hecho, situacion(datos)
        m["22"] = m["24"] = m.suma(*CUOTAS)
    return [sale[h] for h in HECHOS if any(sale.get(h, {}).values())]  # comprado y devuelto entero en el mismo trimestre: nada que declarar


def de_que(x):
    """«ue» o «isp»: en cuál de las dos declaraciones va esa compra."""
    return _hecho(x)


def con_lo_tardio(t, gastos, datos):
    """Las declaraciones del trimestre `t`, ya presentado, con lo suyo que llegó después (que en `gastos` está en el que seguía abierto), y esas compras."""
    if not datos["sin_303"]:
        return [], []
    tarde = [x for x in gastos if x["t"] > t and x.get("tarde") and trimestre(x["fecha"]) == t and x.get("clave") and x["cuota"] and not x.get("de_antes")]
    return modelos(t, gastos + [x | {"t": t, "tarde": False} for x in tarde], datos), tarde


def a_pagar(mods):
    """Lo que se paga entre todas: las negativas no se presentan."""
    return round(sum(max(0, m["24"]) for m in mods), 2)


def tipos(m):
    """{casilla: porcentaje} de las líneas que llevan algo."""
    return {pct: float(n) for tabla in (IVA, RECARGO) for n, (base, pct, _) in tabla.items() if m.get(base)}


def avisos(t, gastos, datos, mods, facturas=(), declaradas=(), fuera=()):
    """[(gravedad, texto)] del trimestre `t`. `declaradas`: las que llegaron tarde y ya se han declarado en el suyo (`rectificar`); `fuera`: los trimestres
    presentados con otro programa, que aquí no se corrigen."""
    if not datos["sin_303"]:
        return []
    a, mias, pagan = [], _mias(t, gastos), [m for m in mods if m["24"] > 0]
    if pagan:
        y_recargo = " (con el recargo de equivalencia de lo que es para revender)" if any(m.get(c[2]) for m in pagan for c in RECARGO.values()) else ""
        a.append(("revisa", f"Modelo 309: el IVA de {_lista(_quien(x) for x in mias if not x.get('tarde'))} lo declaras tú. Son {_eur(a_pagar(pagan))}{y_recargo}: se "
                            "presenta y se paga aparte, en el mismo plazo que lo demás del trimestre. Mira que el tipo de IVA sea el suyo: si no se dice otro en "
                            "«Tipo de gasto», va al 21 %."
                            + (" Son dos declaraciones (" + " y ".join(f"{HECHOS[m.hecho][1]}, {_eur(m['24'])}" for m in pagan)
                               + "): el impreso no deja marcar las dos cosas en una." if len(pagan) > 1 else "")))
    for m in mods:
        if m["24"] <= 0:
            a.append(("antes", f"El 309 de {HECHOS[m.hecho][1]} sale a {_eur(m['24'])} por un abono, y Hacienda no admite uno que no salga a pagar: no se presenta. Si el "
                               "abono es de una compra de otro trimestre, pide en la sede que rectifiquen el 309 de aquel."))
    tarde = {}
    for x in mias:
        if x.get("tarde") and x["id"] not in declaradas:
            tarde.setdefault(trimestre(x["fecha"]), []).append(x)
    for q, xs in sorted(tarde.items()):
        suyo = _eur(sum(x["cuota"] + x.get("recargo_propio", 0) for x in xs))
        a.append(("antes", f"Compras del {q}T, que ya está presentado, en las que el IVA lo declaras tú ({_lista(_quien(x) for x in xs)}): su IVA, {suyo}, va en "
                           f"un 309 del {q}T, no en el de ahora. " + (
                               "Ese trimestre se presentó con otro programa y no se sabe si ya iban en él: si no, preséntalo en la sede, con todo lo de aquel trimestre y, si ya "
                               "hubo uno, como complementaria." if q in fuera else
                               f"Se prepara en el {q}T, en «Corregir lo presentado»: con todo lo de aquel trimestre y, si ya hubo uno, como complementaria.")))
    return a + ([] if datos["recargo"] else _limite(t, gastos, facturas))


def _limite(t, gastos, facturas):
    """Los bienes comprados en la UE por quien no los declara aquí hasta los 10.000 € al año: si se ha pasado y le siguen cobrando el IVA de fuera,
    o si no se ha pasado y le venden sin él."""
    con_el_suyo = {x["id"]: x for x in gastos if x["t"] <= t and x.get("ajeno") and son_bienes(x)}
    declaradas = [x for x in gastos if x["t"] <= t and x.get("clave") == "09" and son_bienes(x)]
    # sin el IVA de fuera, que en su línea ya va dentro de la base
    total = sum(l["base"] for f in facturas if f["id"] in con_el_suyo for l in f["datos"]["iva"]) + sum(x["base"] for x in declaradas)
    if total > LIMITE:
        if ahora := [x for x in con_el_suyo.values() if x["t"] == t]:
            return [("revisa", "Las compras de bienes a otros países de la UE pasan este año de 10.000 €: desde ahí su IVA se declara aquí, con el 309, y el proveedor no "
                               f"tiene que cobrar el de su país ({_lista(_quien(x) for x in ahora)}). Dale tu NIF-IVA (se pide con el 036) y que te haga la factura sin él "
                               "(art. 14 de la Ley del IVA).")]
    elif ahora := [x for x in declaradas if x["t"] == t]:
        return [("ojo", "Los bienes de la UE no se declaran aquí mientras no pasen de 10.000 € al año (art. 14 de la Ley del IVA): el proveedor cobra el IVA de su país. "
                        f"Estas compras han venido sin él ({_lista(_quien(x) for x in ahora)}) y van en el 309: al presentarlo eliges declararlas aquí todas, este año y "
                        "los dos siguientes.")]
    return []


def _quien(x):
    return f"{x['nombre'] or 'sin nombre'} {x['numero']}".strip()


def _lista(nombres, maximo=8):
    n = sorted(set(nombres))
    return ", ".join(n[:maximo]) + (f" y {len(n) - maximo} más" if len(n) > maximo else "")
