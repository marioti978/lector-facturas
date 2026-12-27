"""Dos personas (o dos ventanas) con lo mismo delante: que la segunda no pise lo de la primera sin saberlo.

La pantalla manda, con lo que guarda, lo que tenía delante cuando la persona lo tocó («visto»), y aquí se compara con lo que hay ahora:

- Una factura o un movimiento del banco: su `marca`, que solo cambia cuando alguien decide. Repasar las reglas, volver a leer una factura o lo que el banco
  empareja solo no es decidir. Si ya es otra, no se guarda (`Cambiada`) y se dice quién lo decidió, cuándo y qué puso.
- Lo escrito a mano de un año (`juntar`): cada uno cambia solo lo que ha tocado, así que dos personas en trimestres distintos no se estorban. Si han tocado
  las dos lo mismo (las líneas de un trimestre, un dato del año, un proveedor), `Choca`, y decide la segunda en su pantalla.
- Lo que se abre con «Cambiar» y se guarda entero (un artículo, un presupuesto, los honorarios de un cliente, una persona del despacho), y lo que se hace con ello sin
  vuelta atrás (facturarlo): su «marca», que es la huella de lo que tiene (`corta`). Si ya es otra, `Otra`: la página se pone al día y se vuelve a pedir.

Quien no manda nada (una orden, el agente, otra versión de la página) guarda como siempre."""

import hashlib
import json
from datetime import datetime, timezone

DIFERENTE = {"emisor": "otro proveedor", "nif_emisor": "otro NIF", "numero_factura": "otro número", "fecha": "otra fecha", "iva": "otro desglose de IVA",
             "arancel": "otros aranceles", "recargo": "otro recargo", "retencion": "otra retención", "total": "otro total", "tique": "otra respuesta a si es un tique"}
HECHO = {"aprobada": ("la aprobó", "La aprobaste", "Se aprobó"), "apartada": ("la apartó", "La apartaste", "Se apartó"),
         "revisar": ("la dejó otra vez por revisar", "La dejaste otra vez por revisar", "Se dejó otra vez por revisar")}
POR_TRIMESTRE, POR_CLAVE = ("ingresos", "otros"), ("datos", "tratos", "modulos")
PARTES = {"ingresos": "«Ingresos» de este trimestre", "otros": "«Gastos sin factura» de este trimestre", "participes": "«Quiénes la forman»", "datos": "«Datos del año»",
          "tratos": "«Tipo de gasto»", "modulos": "«Módulos»", "caja": "«Cobros y pagos»", "tardias": "«Facturas que llegaron tarde»", "renta": "los datos de la renta",
          "declarante": "«Quién declara»", "provincias": "las provincias del 347", "locales": "los alquileres del 347", "perceptores": "las fichas del 190 y el 180"}


def corta(x):
    """La huella de algo guardado, en corto; vacía si no hay nada."""
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()[:16] if x else ""


def marca(r):
    """La de una factura (su fila de la base). Vacía mientras nadie la haya decidido, aunque entretanto pase sola o se lea otra vez."""
    if r["estado"] in ("revisar", "sola"):
        return corta(["revisar", r["decidida"]]) if r["decidida"] else ""  # la que se recuperó también la decidió alguien
    return corta([r["estado"], r["decidida"], r["datos"] if r["estado"] == "aprobada" else ""])


class Cambiada(Exception):
    """Lo que se iba a guardar lo ha decidido otra persona (o la misma, en otra ventana) desde que se abrió la página. `quien`: su clave en el despacho, o «»;
    `cuando`: como lo guarda la base; `ahora`: lo que puso."""

    def __init__(self, quien, cuando, ahora):
        super().__init__("Se ha decidido en otra ventana.")
        self.quien, self.cuando, self.ahora = quien or "", cuando or "", ahora


class Choca(Exception):
    """Han tocado lo mismo dos personas: `partes`, [(parte, clave o «»)] (`PARTES`); `quien` y `cuando`, de la última que lo cambió, si se sabe; `ahora`, de lo
    del año, lo que hay en cada una."""

    def __init__(self, partes, quien="", cuando="", ahora=()):
        super().__init__("Se ha cambiado en otra ventana.")
        self.partes, self.quien, self.cuando, self.ahora = partes, quien, cuando, list(ahora)


class Otra(Exception):
    """Lo que se iba a cambiar o a facturar ya no es como lo enseñaba la página. No se ha hecho nada. El mensaje es para la persona."""


def sigue_igual(visto, marca, que, sigue="Ya sale aquí como está ahora: míralo y, si hace falta, vuelve a hacerlo."):
    """Lanza `Otra` si la «marca» de lo que enseñaba la página (`visto`) no es la que tiene ahora. `que`: cómo se llama («El presupuesto P2026-00001»); `sigue`: qué hacer. Lo que se
    guarda entero desde una página de hace un rato se llevaba por delante lo que otra persona hubiera cambiado mientras: el precio de un artículo, la cuenta de un cliente."""
    if visto is not None and visto != marca:
        raise Otra(f"{que} se ha cambiado en otra ventana después de abrir esta página, y no se ha hecho nada. {sigue}")


def cuando(texto, ahora=None):
    """«hoy a las 10:25», «ayer a las 18:02» o «el 05/01/2027 a las 9:10», de un momento guardado: el de la base, que es el de Greenwich, o uno con su desfase.
    «» si no se sabe."""
    try:
        m = datetime.fromisoformat(texto)
    except (TypeError, ValueError):
        return ""
    m, hoy = (m if m.tzinfo else m.replace(tzinfo=timezone.utc)).astimezone(), (ahora or datetime.now()).date()
    dias = (hoy - m.date()).days
    return ("hoy" if dias == 0 else "ayer" if dias == 1 else f"el {m:%d/%m/%Y}") + f" a la{'s' * (m.hour != 1)} {m.hour}:{m:%M}"


def seguidos(xs):
    return ", ".join(xs[:-1]) + " y " + xs[-1] if len(xs) > 1 else "".join(xs)


def quien_y_cuando(e, yo, nombre, formas):
    """«Eva la aprobó hoy a las 10:25». `formas`: cómo se dice de otra persona, de uno mismo y sin saber quién; `nombre(clave)`: el de esa persona."""
    otra, uno, nadie = formas
    quien = f"{nombre(e.quien)} {otra}" if e.quien and e.quien != yo else f"{uno} tú, en otra ventana," if e.quien else f"{nadie} en otra ventana"
    return f"{quien} {cuando(e.cuando)}".strip().rstrip(",")


def de_factura(e, datos, yo, nombre):
    """Lo que se le dice a quien iba a decidir una factura que ya ha decidido otra persona. `datos`: los que mandaba, si la aprobaba."""
    suyos = e.ahora["datos"]
    otros = [x for k, x in DIFERENTE.items() if datos and e.ahora["estado"] == "aprobada" and _igual(k, datos.get(k), suyos.get(k)) is False]
    return (quien_y_cuando(e, yo, nombre, HECHO["revisar" if e.ahora["estado"] == "sola" else e.ahora["estado"]]) + (f", con {seguidos(otros)}" if otros else "")
            + ". No se ha guardado nada de lo tuyo: míralo antes.")


def de_la_hoja(e, yo, nombre):
    """Lo que se le dice a quien estaba escribiendo lo mismo que ha cambiado otra persona (`Choca`)."""
    return (f"{quien_y_cuando(e, yo, nombre, ('cambió', 'Cambiaste', 'Se cambió'))} lo mismo que estabas escribiendo: {seguidos(list(dict.fromkeys(PARTES[k] for k, _ in e.partes)))}. "
            "Lo tuyo no se ha guardado.")


def _igual(k, uno, otro):
    if k == "iva":
        return [[x.get(c) or 0 for c in ("tipo", "base", "cuota")] for x in uno or []] == [[x.get(c) or 0 for c in ("tipo", "base", "cuota")] for x in otro or []]
    return (uno or 0) == (otro or 0)


def cambia(antes, ahora):
    """Los nombres de los campos que cambian entre los datos de una factura y los que se aprueban: para el registro, que no lleva lo que dicen."""
    return [k for k in DIFERENTE if not _igual(k, antes.get(k), ahora.get(k))]


# --- lo escrito a mano de un año ---

def limpio(x):
    """Lo mismo, sin lo que está en blanco: lo que nunca se ha escrito y lo que se ha dejado vacío son lo mismo."""
    if isinstance(x, dict):
        return {k: y for k, v in x.items() if (y := limpio(v)) not in ("", None, {}, [])}
    return [limpio(v) for v in x] if isinstance(x, list) else x


def solo_lo_tocado(ahora, llega, visto):
    """De los apartados de «Año» que son casillas sueltas ({parte: {casilla: valor}}): `ahora`, con las que dice `visto` (lo que había en ellas al tocarlas) como
    llegan. `Choca`, si entretanto otra persona ha puesto otra cosa en alguna."""
    de = {k: dict(visto.get(k) or {}) for k in ahora}
    if choca := [(k, c) for k in de for c, habia in de[k].items()
                 if (limpio(ahora[k].get(c)) or None) not in (limpio(habia) or None, limpio(llega[k].get(c)) or None)]:
        raise Choca(choca, ahora=[(k, c, ahora[k].get(c)) for k, c in choca])
    return {k: ahora[k] | {c: llega[k].get(c, "") for c in de[k]} for k in ahora}  # la que no llega es que se ha dejado en blanco


def apuntar(antes, hoja, quien):
    """Quién y cuándo cambió por última vez cada parte de la hoja de un año, {parte: [quién, cuándo]}, con lo que cambia de `antes` a `hoja`: solo sirve para
    decírselo a quien la tenga abierta. De lo que se cambia sin saber quién (una orden, un programa sin personas) no se guarda nada."""
    sale = dict(hoja.get("tocado") or {})
    suyas = {f"{k}/{t}" for k in POR_TRIMESTRE for t in {**(antes.get(k) or {}), **(hoja.get(k) or {})} if (antes.get(k) or {}).get(t) != (hoja.get(k) or {}).get(t)}
    suyas |= {k for k in PARTES if k not in POR_TRIMESTRE and antes.get(k) != hoja.get(k)}
    for k in suyas:
        sale.pop(k, None)
        if quien:
            sale[k] = [quien, datetime.now().astimezone().isoformat(timespec="seconds")]
    return sale


def marcas(hoja, t):
    """La huella de cada lista de la hoja que la pantalla enseña entera: la devuelve si la toca."""
    return {k: corta(hoja[k].get(str(t)) or []) for k in POR_TRIMESTRE} | {"participes": corta(hoja.get("participes") or [])}


def juntar(hoja, t, nuevo, visto, cobros=None):
    """Lo que hay que guardar cuando la pantalla dice qué ha tocado: `nuevo` (`apuntes.limpiar`) con lo de `hoja` en todo lo demás. `visto`: de cada lista tocada,
    su huella (`marcas`); de lo demás, lo que había en cada casilla tocada. `cobros`: lo que hay ahora en «Cobros y pagos» de las facturas que enseña (`caja.escritos`)."""
    choca, sale = [], dict(nuevo)
    for k in (*POR_TRIMESTRE, "participes"):
        ahora = (hoja[k].get(str(t)) if k in POR_TRIMESTRE else hoja.get(k)) or []
        if k not in visto:
            sale[k] = ahora
        elif visto[k] != corta(ahora) and limpio(ahora) != limpio(nuevo[k]):
            choca.append((k, ""))

    def por_clave(k, ahora):
        """Las casillas tocadas de `k`, sobre lo que hay `ahora`. La que la pantalla ya no trae se quita."""
        juntas = dict(ahora)
        for c, habia in (visto.get(k) or {}).items():
            vieja = "|" + c.split("|", 1)[1] if k == "tratos" and c.startswith("@") and "|" in c else ""  # lo de una factura sin NIF se guardaba solo con su número
            suyo = limpio(juntas.get(c, juntas.get(vieja) if vieja else None)) or None
            # de una factura que llegó tarde, lo que se enseña puede estar dicho en la hoja de otro año: que en esta no haya nada no es que alguien lo haya cambiado
            if suyo not in (limpio(habia) or None, limpio(nuevo[k].get(c)) or None) and not (k == "tardias" and suyo is None):
                choca.append((k, c))
            juntas.pop(vieja, None)
            juntas.pop(c, None)
            if c in nuevo[k]:
                juntas[c] = nuevo[k][c]
        return juntas

    for k in POR_CLAVE:
        ahora = (nuevo[k] if k == "modulos" and not hoja.get(k) else hoja.get(k)) or {}
        sale[k] = por_clave(k, dict.fromkeys(nuevo[k], "") | ahora if k == "datos" else ahora)  # los datos, con todos sus campos, como los da `limpiar`: quien va detrás cuenta con ellos
    dichas = por_clave("tardias", hoja.get("tardias") or {})
    sale |= {"tardias": {c: dichas[c] for c in visto.get("tardias") or {} if c in dichas}, "caja": por_clave("caja", cobros or {})}
    if choca:
        quienes = sorted((x for k, _ in choca if (x := (hoja.get("tocado") or {}).get(f"{k}/{t}" if k in POR_TRIMESTRE else k))), key=lambda x: x[1])
        raise Choca(choca, *(quienes[-1] if quienes else ()))
    return sale
