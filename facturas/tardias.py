"""Las facturas que llegan tarde: con los cuatro trimestres de su año ya presentados (una de diciembre que entra en febrero) o con su trimestre
presentado con otro programa.

Las de un año ya presentado:

- Su gasto es de su año: lo cuentan la renta y la contabilidad de ese año (`cuentas.preparar`, «tardios»).
- Su IVA no se pierde: se puede deducir en el periodo en que se recibe la factura o en los siguientes, hasta cuatro años después de nacer
  el derecho (art. 99.Tres y Cuatro de la Ley del IVA). Va al primer trimestre sin presentar, con su base y su cuota y sin gasto, y con él
  lo que se declara cuando la factura se registra: el libro de recibidas (art. 69.3 del Reglamento del IVA) y el 347 (art. 35.1 del RD
  1065/2007). Su retención se ingresa al pagarla (art. 78 del Reglamento del IRPF): va en el 111 o el 115 de ese trimestre. Un abono que
  llega tarde, igual: resta en el periodo en que se recibe (art. 114.Dos de la Ley del IVA).
- Si ese año se presentó con otro programa, no se sabe si la factura ya iba en lo presentado: se pregunta, y mientras no se deduce.
- En el régimen simplificado, los dos años, su IVA se resta en el 303 del 4.º trimestre del año en que se recibe, con el de las demás compras: es cuando se entiende
  soportado (art. 99.Cuatro de la Ley del IVA), y solo se deduce en el último periodo de ese año (Orden de módulos, instrucciones del IVA, 2.2, regla 2.ª). El de un bien de
  inversión va aparte, en el primer trimestre sin presentar.
- El IVA que declara quien compra (en la UE, con inversión del sujeto pasivo) no va aquí: es del periodo en que se devengó (arts. 75 y 76 de la Ley del IVA), con su
  deducción al lado. Cuenta en los modelos y en los libros de su trimestre (`en_su_303`), y `rectificar` prepara su 303 o, si no se presentaba, un 309.
- No se hace solo lo que no es sumar una cuota: esas mismas compras en el simplificado, con la declaración anual o con prorrata, y los cambios de régimen de IVA o de prorrata
  de un año a otro. En el criterio de caja se deduce al pagarla (`caja`), desde que llegó.

Lo que ya fue en un 303 presentado queda apuntado en ese cierre («tardias», aparte de sus «facturas»), y no se mueve más.

Las de este año (`sin_saber`): lo que llega con su trimestre presentado aquí entra entero en el primero abierto. Pero si se presentó con otro
programa puede que ya fuera en él: quien empieza trae los justificantes y luego las facturas de todo el año, y deducirlas ahora sería deducirlas
dos veces. Se pregunta, y mientras nadie diga que no iban, cuentan en su trimestre."""

from . import inicio
from . import prorrata as prorratas
from .apuntes import de_facturas, leer, parte_de, trato_de, trimestre
from .comprobar import fecha_iso
from .importes import eur as _eur
from .importes import seguidos

BUENAS = ("sola", "aprobada")
AÑOS_PARA_DEDUCIR = 4
CON_LINEAS = ("deduce", "regimen", "prorrata", "plazo")  # las que se registran en el trimestre, se deduzca o no su IVA
SE_QUEDAN = (*CON_LINEAS, "caja")  # las que, presentado el trimestre, ya no pasan al siguiente


def contadas(cierres):
    """{id: (año, trimestre)} en que cada factura fue entera (IVA y gasto) en lo presentado, aunque no sea el año de su fecha: el libro de
    otro programa pudo registrar una de diciembre en enero (`presentados.incluidas`). Si está en dos, vale lo presentado con este
    programa y, si no, lo último: contar las dos sería deducirla dos veces."""
    sale = {}
    for a, ts in cierres.items():
        for q, c in ts.items():
            for i in c.get("facturas", ()):
                sale[i] = max(sale.get(i, (False, 0, 0)), (not c.get("externo"), a, q))
    return {i: (a, q) for i, (_, a, q) in sale.items()}


def puestas(cierres):
    """{id: (año, trimestre)} de las que llegaron tarde y ya fueron en un trimestre presentado de otro año."""
    return {i: (a, q) for a, ts in cierres.items() for q, c in ts.items() for i in c.get("tardias", ())}


def destinos(facturas, cierres, dia=None, sin_negocio=()):
    """{id: (su año, año y trimestre en que entra)} de las facturas buenas que llegaron con los cuatro trimestres de su año presentados, o de un año en el
    que todavía no había negocio (`dia`, cuándo empezó, y `sin_negocio`, los años de antes: `inicio`)."""
    enteras, ya, sale = contadas(cierres), puestas(cierres), {}
    for f in facturas:
        fecha = f["datos"].get("fecha") or ""
        if f["estado"] not in BUENAS or f["id"] in enteras or not fecha[:4].isdigit():
            continue
        suyo = int(fecha[:4])
        previa = suyo in sin_negocio
        if f["id"] not in ya and 4 not in cierres.get(suyo, {}) and not previa or fecha_iso(fecha) != fecha:
            continue
        a = dia.year if previa else suyo + 1
        while f["id"] not in ya and 4 in cierres.get(a, {}):
            a += 1
        sale[f["id"]] = (suyo, *ya.get(f["id"], (a, max(max(cierres.get(a, {}), default=0) + 1, inicio.primero(a, dia)))))
    return sale


def sin_saber(b, año, facturas, cierres):
    """{id: (trimestre, lo dicho: «si», no iba; «no», ya iba; «», nada)} de las facturas de `año` que entraron con su trimestre ya presentado con otro
    programa. Con el libro de aquel programa (`presentados.incluidas`) no hay que preguntar: la que no trae entra ahora. Con los cuatro presentados,
    solo las que ya iban: por lo demás se pregunta en el año siguiente (`del_año`)."""
    from .trimestre import AÑOS

    fuera = {q: bool(c.get("incluidas_de")) for q, c in cierres.get(año, {}).items() if c.get("externo")}
    if not fuera:
        return {}
    enteras, ya, dicho, sale = contadas(cierres), puestas(cierres), {}, {}
    for a in AÑOS:
        if a >= año:
            dicho |= b.hoja(a).get("tardias") or {}
    for f in facturas:
        fecha, que = f["datos"].get("fecha") or "", dicho.get(f["id"], "")
        if f["estado"] not in BUENAS or f["id"] in enteras or f["id"] in ya or fecha[:4] != str(año) or fecha_iso(fecha) != fecha:
            continue
        q = trimestre(fecha)
        if q in fuera and (que == "no" or 4 not in cierres[año] and (que or not fuera[q])):
            sale[f["id"]] = q, que
    return sale


def de_este_año(dudosas, lineas, abierto):
    """Las de `sin_saber`, como las de `del_año`: [{id, de, quien, fecha, suyo, trimestre, t, que, iva, gasto, dicho}]. `lineas`: las de sus facturas."""
    por = {}
    for x in lineas:
        if x["id"] in dudosas:
            por.setdefault(x["id"], []).append(x)
    return sorted(({"id": i, "de": xs[0]["de"], "quien": f"{xs[0]['nombre']} {xs[0]['numero']}".strip(), "fecha": xs[0]["fecha"], "suyo": int(xs[0]["fecha"][:4]),
                    "trimestre": dudosas[i][0], "t": abierto, "que": {"": "falta", "no": "no", "si": "deduce"}[dudosas[i][1]], "dicho": dudosas[i][1],
                    "iva": round(sum(x["deducible"] for x in xs), 2), "gasto": round(sum(x["gasto"] for x in xs), 2)} for i, xs in por.items()),
                  key=lambda x: (x["fecha"], x["quien"]))


def _se_rectifica(datos, pr, cierre):
    """Si una compra de esas se puede poner sola en el 303 de su trimestre: el de su `cierre`, presentado con este programa. En los demás casos cambian también otras cuentas (la
    del año en módulos, la prorrata definitiva) o no se sabe qué se presentó: se dice, y nada más."""
    return bool(cierre) and not cierre.get("externo") and not (datos["sin_303"] or datos["simplificado"] or datos["anual"] or pr)


def en_su_303(b, año, tardios, hecho, datos, pr):
    """Las compras de `año` en las que el IVA lo declara quien compra y que llegaron con él ya presentado (de `tardios`), en el trimestre de su fecha y solo con su IVA: el gasto ya
    cuenta en la renta. No, las que alguien ha dicho que ya están rectificadas, salvo que lo estén aquí."""
    from .rectificar import tardias_declaradas
    from .trimestre import AÑOS

    suyas = [(x, q) for x in tardios if x.get("clave") and x["cuota"] and _se_rectifica(datos, pr, hecho.get(q := trimestre(x["fecha"])))]
    if not suyas:
        return []
    dicho, ya = {}, tardias_declaradas(hecho)
    for a in AÑOS:
        if a > año:
            dicho |= b.hoja(a).get("tardias") or {}
    return [x | {"t": q, "recibida": x["fecha"], "gasto": 0, "retencion": 0, "de_antes": año, "tarde": False, "en_el_suyo": True} for x, q in suyas
            if dicho.get(x["id"]) != "no" or x["id"] in ya]


def partes_de(b, facturas, tratos):
    """({id: lo que vale la parte del negocio}, {id: su nombre}) de las facturas en las que solo cuenta una parte, dicha por su nombre."""
    marcas = {f["id"]: m for f in facturas if "nif_emisor" in f["datos"] and isinstance(m := trato_de(f["datos"], tratos).get("base"), str)}
    textos = b.textos(marcas)
    return {i: parte_de(textos.get(i, ""), m) for i, m in marcas.items()}, marcas


def del_año(b, año, facturas, cierres, datos, pr):
    """Las que entran en `año` ([{id, de, quien, fecha, suyo, t, que, iva, retencion, lineas}]), por trimestre y fecha. `datos` y `pr`: los
    de ese año (`apuntes.leer`, `prorrata.preparar`). `que`:

    - «deduce»: su IVA se suma en el trimestre `t` o, en el simplificado, en el 4.º («en»).
    - «regimen», «prorrata», «plazo»: no se suma, por eso; se registra igual, con su retención. En los dos primeros hay que mirarlo, hasta que alguien dice que ya está («nada»).
    - «caja»: la lleva el criterio de caja, que la deduce al pagarla.
    - «ue»: compra en la UE o con inversión del sujeto pasivo; hay que rectificar su periodo. «falta»: nadie ha dicho si ya iba en lo que presentó otro programa. «no»: una
      persona ha dicho que ya está declarada. De estas tres no sale ninguna línea."""
    antes_de = inicio.años_sin_negocio(b)
    van = {i: d for i, d in destinos(facturas, cierres, inicio.escrito(b), antes_de).items() if d[1] == año}
    if not van:
        return []
    from .caja import proveedores_en_caja
    from .rectificar import tardias_declaradas

    en_caja, ya, sale = proveedores_en_caja(b), puestas(cierres), []
    cerro = bool(datos["simplificado"] and datos["cese"] and datos["cese"].year < año)  # con el negocio cerrado no hay otra liquidación del año en la que restarlo
    for suyo in sorted({d[0] for d in van.values()}):
        suyas = [f for f in facturas if van.get(f["id"], (0,))[0] == suyo]
        hoja = b.hoja(suyo)
        _, _, tratos, antes, _ = leer(hoja, suyo)  # como en las cuentas de su año: así lo que aquí se deduce es lo que allí no fue gasto
        pr_antes, dicho, declaradas = prorratas.preparar(b, suyo, antes), dict(hoja.get("tardias") or {}), tardias_declaradas(cierres.get(suyo, {}))
        suyas = [f for f in suyas if dicho.get(f["id"]) != "no"]  # las que ya se dijo, en su año, que iban en lo presentado (`sin_saber`)
        for a in range(suyo + 1, año + 1):
            dicho |= b.hoja(a).get("tardias") or {}
        por = {}
        for x in de_facturas(suyas, tratos, suyo, {q: () for q in (1, 2, 3, 4)}, partes_de(b, suyas, tratos)[0], antes["recargo"], pr_antes,
                              antes["sin_303"]):
            por.setdefault(x["id"], []).append(x)
        for i, xs in por.items():
            t, x0 = van[i][2], xs[0]
            iva, retencion = round(sum(x["deducible"] for x in xs), 2), round(sum(x["retencion"] for x in xs), 2)
            en = 4 if antes["simplificado"] and datos["simplificado"] and not x0.get("inversion") else t
            ue = any(x["clave"] for x in xs)
            # presentado el trimestre de su fecha con otro programa (o sin él entre lo presentado): no se sabe si iba, salvo que ya haya entrado
            previa = suyo in antes_de  # de antes de empezar no se presentó nada
            cierre = cierres.get(suyo, {}).get(trimestre(x0["fecha"])) or {"externo": not previa}
            otro = i not in ya and bool(cierre.get("externo"))
            if dicho.get(i) == "no" or i in declaradas:
                que = "no"
            elif ue:
                que = "ue"
            elif otro and dicho.get(i) != "si" and (iva or retencion):
                que = "falta"
            elif not iva:
                que = "deduce"
            elif (antes["criterio_caja"] or i in en_caja) and not (x0.get("agraria") or x0.get("dua")):  # estas van siempre por su fecha (`caja.preparar`)
                que = "caja"
            elif antes["simplificado"] != datos["simplificado"] or datos["sin_303"] or cerro:
                que = "regimen"
            elif bool(pr) != bool(pr_antes):
                que = "prorrata"
            elif (año - AÑOS_PARA_DEDUCIR, f"{3 * en:02d}-31") > (suyo, x0["fecha"][5:]):  # se ejerce al presentar, acabado el trimestre
                que = "plazo"
            else:
                que = "deduce"
            quita = {} if que == "deduce" else {"deducible": 0, **({"pleno": 0, "comun": False} if "pleno" in x0 else {})}
            lineas = [x | {"t": t, "recibida": f"{año}-{3 * t - 2:02d}-01", "gasto": 0, "de_antes": suyo, "tarde": False, **quita} for x in xs]
            sale.append({"id": i, "de": x0["de"], "quien": f"{x0['nombre']} {x0['numero']}".strip(), "fecha": x0["fecha"], "suyo": suyo, "t": t, "en": en,
                         "que": que, "cuenta": donde_cuenta(antes), "iva": iva, "retencion": retencion, "ue": ue, "externo": otro, "dicho": dicho.get(i, ""), "previa": previa, "cerro": cerro,
                         "por_309": round(sum(x["cuota"] + x.get("recargo_propio", 0) for x in xs), 2) if ue and antes["sin_303"] else 0,
                         "casillas": _las_del_303(xs, antes["simplificado"]) if ue and not antes["sin_303"] else {},
                         "declarada": i in declaradas, "se_prepara": "309" in cierre if antes["sin_303"] else ue and _se_rectifica(antes, pr_antes, cierre),
                         "lineas": lineas if que in CON_LINEAS else []})
    return sorted(sale, key=lambda x: (x["t"], x["fecha"], x["quien"]))


def _las_del_303(xs, simplificado):
    """{casilla: importe} de lo que una compra cuyo IVA declara quien compra pone en el 303 de su trimestre: esa rectificativa aquí no se prepara, pero se dice qué lleva."""
    from .modulos import _declarada
    from .trimestre import Modelo, modelo_303

    if simplificado:  # su deducción va en la liquidación del año
        m = Modelo()
        for x in xs:
            m.sumar(_declarada(x), x, x["cuota"])
    else:
        m = modelo_303(1, (), [x | {"t": 1} for x in xs])
    return {c: n for c, n in m.items() if n and c not in ("27", "45", "46", "110", "78", "87", "71")}


def _casillas(xs):
    """«En el del 4T, suma 2.000,00 € en las casillas 10 y 36 y 420,00 € en las 11 y 37.»"""
    sale = []
    for q in sorted({trimestre(x["fecha"]) for x in xs}):
        suma, por = {}, {}
        for x in xs:
            if trimestre(x["fecha"]) == q:
                for c, n in x["casillas"].items():
                    suma[c] = round(suma.get(c, 0) + n, 2)
        for c in sorted(suma):
            por.setdefault(suma[c], []).append(c)
        partes = [f"{_eur(n)} en la{'s' * (len(cs) > 1)}{' casilla' + 's' * (len(cs) > 1) if not i else ''} {seguidos(cs)}" for i, (n, cs) in enumerate(por.items())]
        sale.append(f"En el del {q}T, suma {seguidos(partes)}.")
    return " ".join(sale)


def donde(b, año, facturas, cierres):
    """De las facturas de `año` que llegaron con él ya presentado, en qué año y trimestre entran: lo de `del_año`, con «a», ese año."""
    from .trimestre import AÑOS

    sale = []
    for a in sorted({d[1] for d in destinos(facturas, cierres, inicio.escrito(b), inicio.años_sin_negocio(b)).values() if d[0] == año} & set(AÑOS)):
        datos = leer(b.hoja(a), a)[3]
        sale += [x | {"a": a} for x in del_año(b, a, facturas, cierres, datos, prorratas.preparar(b, a, datos)) if x["suyo"] == año]
    return sale


def donde_cuenta(datos):
    """Dónde cuenta el gasto de ese año. «»: en módulos, que de lo que se gasta solo miran la amortización (Orden de módulos, anexo II, instrucciones del IRPF, 2.2.b)."""
    return "" if datos["modulos"] else "el Impuesto sobre Sociedades" if datos["sociedad"] else "la renta"


def aviso_de_su_año(b, año, tarde, facturas, cierres, datos=None):
    """[(gravedad, texto)] para el año de las facturas. `tarde`: sus líneas («tardios» de `cuentas.preparar`): su gasto cuenta en la renta y en
    la contabilidad de ese año, pero no están en ningún modelo suyo. Dice dónde entra cada cosa. `datos`: los de ese año."""
    from .cuentas import sin_390

    cuenta, sin_303 = donde_cuenta(datos) if datos else "la renta", bool(datos and datos["sin_303"])
    entran, a = donde(b, año, facturas, cierres), []
    en_su_303_ = {x["id"] for x in entran if x["ue"] and x["se_prepara"] and not x["por_309"] and (x["que"] == "ue" or x["declarada"])}  # están en él y en este 390: lo que
    entran = [x for x in entran if x["id"] not in en_su_303_]  # hay que corregir ya se dice (`rectificar`, `sustitutivas`)
    tarde = [x for x in tarde if x.get("id") and not x.get("sin_factura") and x["id"] not in en_su_303_]
    if not tarde:
        return []
    a.append((f"Compras de {año}, de antes de empezar" if any(x["previa"] for x in entran) else f"Facturas de {año} que entraron con los cuatro trimestres ya presentados")
             + f" ({_lista(tarde)}): " + (f"su gasto cuenta en {cuenta}, pero" if cuenta else "en módulos lo que se gasta no cambia la renta (solo la amortización de lo que dura años), y")
             + " no están en " + ("" if sin_303 else f"ningún 303 de {año}{'' if datos and sin_390(datos) else ' (ni en este 390)'} ni en ") + "el 347 de aquí, que las pide en el trimestre en que se registran.")
    for (año_, t) in sorted({(x["a"], x["t"]) for x in entran}):
        suyas = [x for x in entran if (x["a"], x["t"]) == (año_, t)]
        retencion = sum(x["retencion"] for x in suyas if x["que"] in CON_LINEAS)
        for en in sorted({x["en"] for x in suyas}):
            if iva := sum(x["iva"] for x in suyas if x["que"] in ("deduce", "caja") and x["en"] == en):
                a.append(f"Su IVA ({_eur(iva)}) se deduce en el {en}T de {año_}.")
        if retencion:
            a.append(f"Su retención ({_eur(retencion)}) va en el 111 o el 115 del {t}T de {año_}.")
        if faltan := [x for x in suyas if x["que"] == "falta"]:
            a.append(f"De {_lista(faltan)} falta decir si ya iban en lo que se presentó con otro programa: en «Facturas que llegaron tarde» del {t}T de {año_}.")
        if por_309 := [x for x in suyas if x["que"] == "ue" and x["por_309"]]:
            a.append(f"El IVA de {_lista(por_309)} ({_eur(sum(x['por_309'] for x in por_309))}) va en un modelo 309 de su trimestre: el {t}T de {año_} dice cómo.")
        if otras := [x for x in suyas if x["que"] in ("ue", "regimen", "prorrata", "plazo") and x["iva"]]:
            a.append(f"El IVA de {_lista(otras)} ({_eur(sum(x['iva'] for x in otras))}) no se deduce solo: el {t}T de {año_} dice por qué.")
    if not entran and (iva := sum(x["deducible"] for x in tarde)):  # entran en un año que esta versión aún no lleva
        a.append(f"Su IVA ({_eur(iva)}) se podrá deducir en el primer trimestre sin presentar.")
    pendiente = any(x["que"] not in ("deduce", "caja", "no") and x["dicho"] != "nada" for x in entran)
    return [("revisa" if pendiente else "ojo", " ".join(a))]


def _lista(xs):
    xs = sorted({x["de"] for x in xs})
    return ", ".join(xs[:6]) + (f" y {len(xs) - 6} más" if len(xs) > 6 else "")


def avisos(tardias, año, t):
    """Lo que hay que saber de ellas en el trimestre en que entran."""
    a, mias = [], [x for x in tardias if x["t"] == t]
    for suyo in sorted({x["suyo"] for x in mias}):
        def son(*que):
            return [x for x in mias if x["suyo"] == suyo and x["que"] in que]

        def iva(xs):
            return _eur(sum(x["iva"] for x in xs))

        if xs := son("falta"):
            a.append(("antes", f"Facturas de {suyo} que llegaron después de presentarlo con otro programa ({len(xs)}): {_lista(xs)}. Di en «Facturas que "
                      f"llegaron tarde» si ya iban en lo que se presentó. Si no iban, su IVA ({iva(xs)}) se deduce en este trimestre; mientras no se diga, no."))
        if xs := [x for x in son("deduce") if x["en"] != t]:
            a.append(("ojo", f"Facturas de {suyo} que llegaron con ese año ya presentado ({len(xs)}): {_lista(xs)}. Su IVA ({iva(xs)}) se resta en el 303 del 4.º trimestre de {año}, con el "
                      "de las compras de este año: en el régimen simplificado va en el último del año en que se recibe la factura (art. 99.Cuatro de la Ley del IVA y regla 2.ª de la "
                      f"Orden de módulos). Si ya la tenías en {suyo}, no: hay que rectificar el 303 del 4.º trimestre de {suyo}, y decirlo en «Facturas que llegaron tarde»."))
        if xs := [x for x in son("deduce") if x["en"] == t]:
            con_iva, retenido = [x for x in xs if x["iva"]], sum(x["retencion"] for x in xs)
            previas = xs[0]["previa"]
            a.append(("ojo", (f"Compras de {suyo}, de antes de empezar" if previas else f"Facturas de {suyo} que llegaron con ese año ya presentado") + f" ({len(xs)}): {_lista(xs)}. "
                      + (f"Su IVA ({iva(xs)}) se deduce en este trimestre (art. {'111' if previas else '99.Tres'} de la Ley del IVA). " if con_iva else "")
                      + (f"Su gasto es de {suyo} y cuenta en {xs[0]['cuenta']} y en la contabilidad de ese año, no aquí." if xs[0]["cuenta"] else
                         f"Lo que se gastó en {suyo} no cambia la renta: iba por módulos.")
                      + (f" Su retención ({_eur(retenido)}) va en el 111 o el 115 de este trimestre: se ingresa al pagarlas." if retenido else "")))
        if xs := son("caja"):
            a.append(("ojo", f"Facturas de {suyo} en criterio de caja que llegaron con ese año ya presentado ({len(xs)}): {_lista(xs)}. Su IVA ({iva(xs)}) "
                      "se deduce cuando se pagan; si ya estaban pagadas, en este trimestre."))
        for sin_303, aqui in ((s, h) for s in (False, True) for h in (True, False)):  # aquel año, y si se prepara en «Corregir lo presentado»
            if xs := [x for x in son("ue") if bool(x["por_309"]) == sin_303 and bool(x["se_prepara"]) == aqui]:
                # el 349 lleva su propio aviso (`cuentas.preparar`), salvo si aquel trimestre se presentó con otro programa
                mas = ["el 390, si ya se presentó"] * (not sin_303 and any("10" in x["casillas"] or "12" in x["casillas"] for x in xs)) + ["el 349, si son de la UE"] * any(x["externo"] for x in xs)
                mas = f" (y {seguidos(mas)})" if mas else ""
                a.append(("ojo" if aqui else "antes", f"Compras de {suyo} en las que el IVA lo declaras tú (a otros países o con inversión del sujeto pasivo) que llegaron con ese "
                          f"año ya presentado ({len(xs)}): {_lista(xs)}. "
                          + (f"Su IVA, {_eur(sum(x['por_309'] for x in xs))}, va en un modelo 309 del trimestre de cada una: "
                             + (f"se prepara en ese trimestre de {suyo}, en «Corregir lo presentado»" if aqui else
                                "preséntalo cuanto antes en la sede, con todo lo de aquel trimestre y, si ya hubo uno, marcado como complementaria y con lo que se "
                                "pagó en la casilla 23") if sin_303 else
                             "Su IVA se declara, en los dos lados, en el periodo en que se devengó: "
                             + (f"la rectificativa del 303 de entonces se prepara en ese trimestre de {suyo}, en «Corregir lo presentado»" if aqui else "rectifica el 303 de entonces"))
                          + f"{mas}. " + ("" if sin_303 or aqui else f"Esa rectificativa aquí no se prepara: hazla en la sede. {_casillas(xs)} ")
                          + "Aquí no se suma nada; " + ("si ya está hecho en la sede" if aqui else "cuando esté hecho") + ", dilo en «Facturas que llegaron tarde»."))
        for que, por in (("regimen", f"el régimen de IVA de {suyo} o el de {año} no es el general"),
                         ("prorrata", f"solo hay prorrata en uno de los dos años, {suyo} o {año}")):
            if xs := [x for x in son(que) if x["dicho"] != "nada"]:
                if que == "regimen" and xs[0]["cerro"]:
                    por = "el negocio ya había cerrado y no hay otra declaración del IVA de fin de año, que es donde se resta en módulos"
                a.append(("antes", f"Facturas de {suyo} que llegaron con ese año ya presentado ({len(xs)}): {_lista(xs)}. Su IVA ({iva(xs)}) no se deduce "
                          f"aquí, porque {por}: mira si se puede deducir y dónde. Cuando esté visto, dilo en «Facturas que llegaron tarde» y no se avisa más."))
        if xs := son("plazo"):
            a.append(("ojo", f"Facturas de {suyo} ({len(xs)}): {_lista(xs)}. Han pasado más de cuatro años y su IVA ({iva(xs)}) ya no se puede deducir "
                      "(art. 99.Tres de la Ley del IVA)."))
    return a


def avisos_de_este_año(lista):
    """De las de `de_este_año`, si falta decir de alguna si ya iba en lo que se presentó con otro programa."""
    faltan = [x for x in lista if x["que"] == "falta"]
    if not faltan:
        return []
    n, iva = len(faltan), sum(x["iva"] for x in faltan)
    return [("antes", (f"Una factura de un trimestre que se presentó con otro programa ha entrado después: {_lista(faltan)}. No se sabe si ya iba" if n == 1 else
                       f"Facturas de trimestres que se presentaron con otro programa que han entrado después ({n}): {_lista(faltan)}. No se sabe si ya iban")
             + " en lo que se presentó y, mientras no se diga, se da por hecho que sí. Dilo en «Facturas que llegaron tarde»: "
             + f"si no {'iba' if n == 1 else 'iban'}, " + (f"su IVA ({_eur(iva)}) y su gasto cuentan" if iva else "su gasto cuenta") + " en este trimestre.")]


def opciones(x):
    """Lo que una persona puede decir de una: [(valor, texto)]. El primero es lo que se hace mientras no diga nada."""
    if x.get("trimestre"):
        return [("", "Sin decir (como si ya iba)"), ("no", "Ya iba en lo presentado"), ("si", "No iba: cuenta ahora")]
    if x["declarada"]:
        return [("", "Ya está declarada en el 309 de su trimestre" if x["por_309"] else "Ya está en el 303 corregido de su trimestre")]
    if x["ue"]:
        return [("", "Falta declararla en un 309 de su trimestre"), ("no", "Ya está declarada")] if x["por_309"] else [
            ("", "Falta rectificar el 303 de su trimestre"), ("no", "Ya está rectificado")]
    if x["externo"]:
        return [("", "Sin decir (no se deduce)"), ("si", "No iba en lo presentado: deducir aquí su IVA"), ("no", "Ya iba en lo presentado")]
    aqui = {"deduce": "Entra en este trimestre" if x["en"] == x["t"] else "Su IVA se resta en el 4.º trimestre", "caja": "Se deduce al pagarla"}.get(x["que"], "Su IVA no se deduce aquí")
    return [("", "Entra en este trimestre" if x["que"] == "no" else aqui), *([("nada", "No se deduce: ya está visto")] if x["que"] in ("regimen", "prorrata") else []),
            ("no", "Ya está declarada en otro sitio")]


def ver(tardias, t):
    """Las del trimestre `t` para la pantalla. La que ya está resuelta («no») sigue saliendo mientras es del año anterior, por si se quiere
    cambiar lo dicho."""
    return [{k: x[k] for k in ("id", "de", "quien", "fecha", "suyo", "iva", "que", "dicho")} | {"opciones": opciones(x), "trimestre": x.get("trimestre", 0)}
            for x in tardias if x["t"] == t]


def por_trimestres(lista, p):
    """[{trimestre, n, texto}] de las que falta por decir: cuántas hay de cada trimestre y, si se sabe lo que se dedujo en él, si con ellas sale lo mismo
    (es que ya iban). `p`: lo que lleva `cuentas.preparar`; las que faltan por decir ya cuentan allí en su trimestre."""
    sale, datos = [], p["datos"]
    for q in sorted({x["trimestre"] for x in lista if x["que"] == "falta"}):
        suyas = [x for x in lista if x["trimestre"] == q and x["que"] == "falta"]
        iva, presentado, aqui = sum(x["iva"] for x in suyas), (p["hecho"].get(q) or {}).get("303") or {}, p["modelos"][q - 1][0].get("45", 0)
        texto = f"{q}.º trimestre: {len(suyas)} factura{'s' * (len(suyas) > 1)}" + (f", con {_eur(iva)} de IVA. " if iva else ". ")
        if iva and "45" in presentado and not (datos["sin_303"] or datos["modulos"] or p["caja"] or p["prorrata"]):
            cuadra = abs(presentado["45"] - aqui) <= max(1, presentado["45"] * .005)
            texto += (f"En lo presentado se dedujeron {_eur(presentado['45'])} y aquí, contándola{'s' * (len(suyas) > 1)}, salen {_eur(aqui)}: "
                      + (f"parece que ya iba{'n' * (len(suyas) > 1)}." if cuadra else "no es lo mismo, así que mira cuáles no iban." if aqui > presentado["45"] else
                         "aún falta alguna aquí."))
        sale.append({"trimestre": q, "n": len(suyas), "texto": texto})
    return sale
