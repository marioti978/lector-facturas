"""Las facturas que un cliente no paga: cuándo y cómo se recupera el IVA que el negocio ya ha ingresado por ellas.

- Se hace una factura rectificativa que solo baja el IVA: base 0 y la cuota en negativo (preguntas frecuentes del SII, 2.9, ejemplo 3), «R3» si
  no paga (art. 80.Cuatro de la Ley del IVA) o «R2» si está en concurso de acreedores (art. 80.Tres). Resta en el 303 del trimestre en que se
  hace. La venta no cambia, y el cliente la sigue debiendo entera: en la renta y en la contabilidad, lo que se da por perdido es un gasto
  que se apunta a mano («Clientes que no han pagado», G34).
- En el 303, el 390 y el libro registro va con la base de lo que no se ha cobrado, también en negativo («rebaja»): lo que se modifica es
  la base imponible (art. 80, e instrucciones de la 14 y la 15), y el validador de libros de la AEAT no admite una cuota sin su base.
- Si no paga: desde que pasan seis meses de la operación hasta que hace año y medio. Son seis meses o un año sin cobrar, a elegir, y otros
  seis para hacerla (quien vendió más de 6.010.121,04 € el año anterior, siempre un año). Hay que habérselo reclamado de una forma que se pueda probar.
- Si está en concurso: hasta tres meses después de que salga en el BOE (el mes que tienen los acreedores para presentarse y dos más).
- Si pagó una parte, solo el IVA de lo que falta (art. 80.Cinco.4.ª).
- En el criterio de caja (`caja`), el IVA de lo no cobrado no se paga hasta el 31 de diciembre del año siguiente, y ese día ya se da por incobrable: se
  recupera desde entonces hasta el 30 de junio (art. 80.Cuatro, A.1.ª y B). Lo cobrado es lo escrito en «Cobros y pagos», y tiene que haber algo («sin
  cobrar»): sin nada escrito, su IVA se declaró como cobrado. En el concurso del cliente se devenga el día del auto (art. 163 sexiesdecies), que se
  escribe allí («15/03/2026 concurso»), y luego se recupera como las demás. La rectificativa resta el día en que se hace, sin esperar a ningún cobro.
- No se hace la de un cliente que no está en España ni la de quien no declara el IVA de cada venta (recargo de equivalencia, módulos). Que el crédito no
  esté asegurado ni avalado y que el cliente no sea de la familia ni del grupo lo dice quien la hace: aquí no se sabe.
- Después hay un mes para comunicárselo a Hacienda (modelo 952), y la factura se le manda al cliente guardando la prueba (art. 24 del Reglamento
  del IVA). Volver a subir el IVA (un particular que acaba pagando, un acuerdo de pago) no se hace aquí."""
from calendar import monthrange
from datetime import date, timedelta

from .bandeja import quieta
from .comprobar import fecha_escrita, fecha_iso
from .emitir import SOLO_IVA, Emision, NoSePuede, la_de_aqui
from .importes import cantidad, centimos

GRANDE = 6_010_121.04
CUANDO = {"R2": "por concurso de acreedores del cliente", "R3": "por impago"}


def _meses(dia, n):
    año, mes = divmod(dia.year * 12 + dia.month - 1 + n, 12)
    return date(año, mes + 1, min(dia.day, monthrange(año, mes + 1)[1]))


def _operacion(f):
    return date.fromisoformat(f.get("fecha_operacion") or f["fecha"])


def plazo(f, vendido=None, caja=False):
    """(primer día, último día) en que se puede hacer la de una factura que no se cobra. `vendido`: lo que se vendió el año anterior; `caja`: va por
    el criterio de caja."""
    if caja:
        limite = date(_operacion(f).year + 1, 12, 31)
        return limite, _meses(limite, 6)
    return _meses(_operacion(f), 12 if (vendido or 0) > GRANDE else 6) + timedelta(days=1), _meses(_operacion(f), 18)


def _vendido(b, año):
    return cantidad(str(b.hoja(año)["datos"].get("cifra_negocios") or ""))


def _suyas(f, todas):
    """La factura y las rectificativas que tiene (y las de estas), sin las anuladas."""
    suyas = {f["numserie"]: f}
    for x in sorted((x for x in todas if x["tipo"].startswith("R") and not x["anulada"]), key=lambda x: (x["fecha"], x["numserie"])):
        if any(la_de_aqui(r, suyas) for r in x.get("rectificadas") or ()):
            suyas[x["numserie"]] = x
    return [*suyas.values()]


def _baja(suyas, parte):
    """Lo que baja el IVA, por tipo: la `parte` sin cobrar (de 0 a 1) del que se cobró en la factura, con lo que quitaron o pusieron sus rectificativas."""
    por = {}
    for x in (x for f in suyas for x in f["desglose"] if x["tipo"] and not x.get("oss")):
        y = por.setdefault(x["tipo"], {"base": 0, "cuota": 0, "recargo": 0})
        y["base"], y["cuota"], y["recargo"] = y["base"] + x["base"], y["cuota"] + x["cuota"], y["recargo"] + x.get("cuota_recargo", 0)
        y["tipo_recargo"] = y.get("tipo_recargo") or x.get("recargo")
    return [{"tipo": t, "base": 0.0, "cuota": -centimos(x["cuota"] * parte), "rebaja": -centimos(x["base"] * parte),
             **({"recargo": x["tipo_recargo"], "cuota_recargo": -centimos(x["recargo"] * parte)} if x["tipo_recargo"] else {})}
            for t, x in sorted(por.items()) if centimos(x["cuota"] * parte) > 0]


def _suma(baja):
    return round(-sum(x["cuota"] + x.get("cuota_recargo", 0) for x in baja), 2)


def _no(b, f, hoy):
    """Por qué el IVA de esa factura no se recupera aquí, o «»."""
    if f["tipo"] != "F1" or not f.get("destinatario"):
        return "Solo se recupera el IVA de una factura completa, con los datos del cliente."
    if f["destinatario"].get("pais", "ES") != "ES":
        return "El IVA de lo que no paga un cliente que no está en España no se recupera así (art. 80.Cinco.2.ª de la Ley del IVA)."
    # en una sola declaración al año (`iva_anual`), las reglas son las de siempre
    if f.get("regimen") not in (None, "", "07") or any(b.hoja(año)["datos"].get("regimen_iva") not in (None, "", "anual") for año in {_operacion(f).year, hoy.year}):
        return "Quien no declara el IVA de cada venta (recargo de equivalencia, módulos, exento, agricultura) no lo recupera con una rectificativa."
    return ""


@quieta
def ver(b, hoy=None, todas=None, cobros=None):
    """{número: {iva, base, desde, hasta, puede}} de las facturas a las que les queda algo por cobrar: el IVA que se recupera si el cliente no paga
    y entre qué días (`puede`: hoy es uno de ellos; por concurso del cliente, también fuera de ese plazo). De las que ya lo tienen recuperado,
    {iva, base, hecha, fecha, avisar, concurso}: con qué factura y hasta qué día hay que comunicarlo. En el criterio de caja, además, `caja`, y `escribir` si
    antes hay que decir en «Cobros y pagos» lo que se ha cobrado; con el concurso escrito, `devengada`, y ya no es por no pagar. `todas` y `cobros`: lo de
    `Emision.todas` y `cobros.ver`, si ya se tiene."""
    from .cobros import ver as cobrado

    hoy, sale = hoy or date.today(), {}
    todas = Emision(b).todas() if todas is None else todas
    por, vendido = {f["numserie"]: f for f in todas}, _vendido(b, hoy.year)
    for c in cobrado(b, hoy) if cobros is None else cobros:
        f = por.get(c["id"])
        if not f or c["total"] <= 0 or not any(x["tipo"] for x in f["desglose"]) or _no(b, f, hoy):
            continue
        suyas = _suyas(f, todas)
        parte = max(0, min(1, c["falta"] / c["total"])) * c["parte"]
        base = centimos(sum(x["base"] for s in suyas for x in s["desglose"]) * parte)
        if hecha := next((x for x in suyas if x["tipo"] in SOLO_IVA), None):
            sale[c["id"]] = {"iva": -hecha["total"], "base": base, "hecha": hecha["numserie"], "fecha": hecha["fecha"], "puede": False,
                             "concurso": hecha["tipo"] == "R2", "avisar": _meses(date.fromisoformat(hecha["fecha"]), 1).isoformat()}
            continue
        desde, hasta = plazo(f, vendido, c["caja"])
        if iva := _suma(_baja(suyas, parte)):
            sale[c["id"]] = {"iva": iva, "base": base, "desde": desde.isoformat(), "hasta": hasta.isoformat(), "puede": desde <= hoy <= hasta and not c["devengada"],
                             **({"caja": True, "escribir": not c["escrito"], "devengada": c["devengada"]} if c["caja"] else {})}
    return sale


def recuperar(b, numserie, motivo="impago", reclamada=False, libre=False, boe="", hoy=None):
    """Emite la rectificativa que recupera el IVA de lo que queda por cobrar de `numserie`. `motivo`: «impago», y entonces `reclamada` dice que se
    ha pedido el pago de una forma que se puede probar, o «concurso», y entonces `boe` es el día en que salió en el BOE. `libre`: el crédito
    no está asegurado ni avalado y el cliente no es de la familia ni del grupo."""
    from .cobros import ver as cobrado

    hoy, e = hoy or date.today(), Emision(b)
    todas = e.todas()
    f = next((x for x in todas if x["numserie"] == numserie), None)
    if not f or f["anulada"]:
        raise NoSePuede("Esa factura no existe o está anulada.")
    if no := _no(b, f, hoy):
        raise NoSePuede(no)
    suyas = _suyas(f, todas)
    if ya := next((x["numserie"] for x in suyas if x["tipo"] in SOLO_IVA), None):
        raise NoSePuede(f"El IVA de esa factura ya se ha recuperado con la {ya}.")
    c = next((x for x in cobrado(b, hoy) if x["id"] == numserie), None)
    if not c or c["falta"] <= 0 or c["total"] <= 0:
        raise NoSePuede("De esa factura no queda nada por cobrar, o su cobro no se sigue aquí.")
    if c["caja"] and not c["escrito"]:
        raise NoSePuede("Esa factura va por el criterio de caja y en «Cobros y pagos» no pone nada: su IVA se declara como cobrado el día de la factura. "
                        "Escribe allí lo que se ha cobrado, o «sin cobrar».")
    if motivo == "concurso":
        salio = fecha_iso(boe)
        if not salio or salio > hoy.isoformat():
            raise NoSePuede("Escribe el día en que el concurso del cliente salió en el BOE.")
        if salio < _operacion(f).isoformat():
            raise NoSePuede("Ese concurso es de antes de la factura: así solo se recupera el IVA de lo que se le vendió antes de declararlo (art. 80.Tres de la "
                            "Ley del IVA). Si es por no pagar, elige la otra opción.")
        if c["caja"] and not "" < c["devengada"] <= hoy.isoformat() and salio <= plazo(f, caja=True)[0].isoformat():
            raise NoSePuede("Esa factura va por el criterio de caja: su IVA se debe desde el día del auto de concurso del cliente (art. 163 sexiesdecies de la "
                            "Ley del IVA). Escríbelo antes en «Cobros y pagos», como «15/03/2026 concurso».")
        if hoy > (fin := _meses(date.fromisoformat(salio), 3)):
            raise NoSePuede(f"El plazo acabó el {fecha_escrita(fin.isoformat())}: son tres meses desde que sale en el BOE (art. 80.Tres de la Ley del IVA).")
    elif motivo == "impago":
        if c["devengada"]:
            raise NoSePuede("En «Cobros y pagos» pone que ese cliente está en concurso: después del auto, su IVA se recupera por el concurso y no por no pagar "
                            "(art. 80.Cinco.3.ª de la Ley del IVA).")
        desde, hasta = plazo(f, _vendido(b, hoy.year), c["caja"])
        if not desde <= hoy <= hasta:
            raise NoSePuede(f"El IVA de esa factura se puede recuperar desde el {fecha_escrita(desde.isoformat())} hasta el {fecha_escrita(hasta.isoformat())} "
                            "(art. 80.Cuatro de la Ley del IVA).")
        if not reclamada:
            raise NoSePuede("Antes hay que reclamarle el pago de una forma que se pueda probar: burofax, notario o juzgado (art. 80.Cuatro de la Ley del IVA).")
    else:
        raise NoSePuede("Di si no ha pagado o si está en concurso de acreedores.")
    if not libre:
        raise NoSePuede("Si la deuda está asegurada o avalada, o el cliente es de la familia o del mismo grupo, el IVA no se recupera (art. 80.Cinco de la Ley "
                        "del IVA): marca que no es así.")
    baja = _baja(suyas, min(1, c["falta"] / c["total"]) * c["parte"])
    if not baja:
        raise NoSePuede("Esa factura no lleva IVA que recuperar.")
    tipo = "R2" if motivo == "concurso" else "R3"
    return e.emitir({"tipo": tipo, "cliente": f["destinatario"], "desglose": baja,
                     "lineas": [{"concepto": f"IVA sin cobrar de la factura {numserie}", "cantidad": 1, "precio": 0, "tipo": x["tipo"]} for x in baja],
                     "descripcion": f"Modificación de la base imponible de la {numserie} {CUANDO[tipo]}",
                     "rectifica": {"numserie": numserie, "fecha": f["fecha"]}}, hoy, origen={"impago": numserie})
