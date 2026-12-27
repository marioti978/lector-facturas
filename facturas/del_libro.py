"""Las compras del libro de facturas recibidas (o el de gastos) de otro programa.

Quien cambia de programa a mitad de año necesita aquí las facturas de todo el año (las llevan el 390, el 347, los libros y la renta), y volver a leer
cientos de PDF cuesta dinero u horas. Su libro ya dice de cada una quién, cuándo y cuánto: entra como aprobada, con los datos del libro y sin su
documento. Vale el formato de Hacienda, que lo sacan todos los programas, el de Tugesto y cualquier hoja con títulos que se entiendan (`importar`); el
libro del IVA y el del IRPF se completan uno con otro.

El documento se engancha solo si está en la carpeta o cuando llega: el PDF cuyo texto trae el NIF, el número y el total de una (`enganchar`, sin leerlo
nadie) y lo leído o la factura electrónica que dicen lo mismo (`dar_papel`). Desde entonces es como las demás, con el `id` que ya tenía, que es el que
está en los trimestres presentados y en el banco; el de su fichero va en la lectura (`papel`)."""
import hashlib
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .a_la_vez import corta
from .comprobar import TIPOS, fecha_escrita, fecha_impresa
from .importes import coma, eur, importes, nif_extranjero, nif_valido, solo_codigo, solo_codigo_nif
from .texto import capa

MARCA = '%"libro"%'  # lo que lleva la lectura de las que vienen de un libro
_SIN_CASAR = {}  # {(carpeta, id de un PDF sin leer): las que esperaban su documento cuando se miró}. Solo en memoria


# ---------------------------------------------------------------- leer el libro

def _columnas():
    from .importar import COLUMNAS

    return {
        "registro": {"fechacontabilizado", "fecharegistro", "fecharegistrocontable", "fechaderegistro", "fecharecepcion", "fechaderecepcion"},
        "fecha": {"fechadocumento", "fechaexpedicion", "fechafactura", "fechadeexpedicion", "fecha"},
        "numero": COLUMNAS["numero"] | {"nufra", "nfra", "numfra", "numero", "numerofactura", "nfactura", "numerodefactura", "factura", "numeroserie", "serienumero"},
        "nif": COLUMNAS["nif"] | {"nifcif", "nif", "cif", "nifemisor", "nifproveedor", "identificacion"}, "pais": {"codigopais"},
        "nombre": {"nombreorazonsocial", "nombreexpedidor", "nombre", "nombreproveedor", "nombredelproveedor", "proveedor", "razonsocial", "acreedor"},
        "base": {"base", "baseimponible"}, "tipo": COLUMNAS["tipo"] | {"ivaigic", "tipoimpositivo"},
        "cuota": {"cuota", "importeiva", "cuotaiva", "cuotaivasoportada", "cuotaivasoportado", "cuotasoportada"},
        "cuota_deducible": {"cuotadeducible"}, "deducible": {"deducible"}, "recargo": {"cuotarecargoeq", "recargoequivalencia", "totalreceq", "cuotarecargo"},
        "retencion": COLUMNAS["retencion"], "gasto": COLUMNAS["gasto"], "cuenta": COLUMNAS["cuenta"], "concepto": COLUMNAS["concepto"], "clase": COLUMNAS["clase"],
        "clave": {"clavedeoperacion"}, "inversion": {"biendeinversion"}, "isp": {"inversiondelsujetopasivo", "isp"}, "ue": {"intracomunitarias"},
        "importacion": {"importacion"}, "suplido": {"suplido", "suplidos"}, "orden": COLUMNAS["orden"],
        "ejercicio": {"ejercicio"}, "periodo": {"periodo"}, **{c: COLUMNAS[c] for c in ("estado", "texto", "categoria", "total")},
    }


def _del_periodo(ejercicio, periodo):
    """El primer día del trimestre («1T») o del mes («03») en que lo declaró, para el libro que no trae la fecha en que se registró."""
    m = re.fullmatch(r"([1-4])T|(0?[1-9]|1[0-2])", periodo.upper())
    return f"{ejercicio}-{3 * int(m[1]) - 2 if m[1] else int(m[2]):02d}-01" if m and re.fullmatch(r"20\d\d", ejercicio) else ""


def de_la_ue(nif):
    return nif_extranjero(nif) and not nif_valido(nif)


def leer(fichero, notas=None):
    """{"filas": [una por factura], "malas": filas que no se entienden, "sin_numero": cuántas no son de una factura, "aduana": las importaciones que
    hay que poner con su DUA, "dos_veces": las registradas dos veces, "de_gastos": si es el libro de gastos, "nombradas": los DUA de los que ese libro solo
    lleva el IVA que es gasto, "cubre": {(«gastos» o «iva», año, trimestre)} de los que trae algo}. De un libro de varias hojas, las que son de compras; si
    ninguna lo dice, las que tienen sus títulos (`importar._hojas_con`). `notas`: donde se apunta lo que hay que decir (`hoja_propia.Notas`)."""
    from .hoja_propia import Notas
    from .importar import NoSeEntiende, _hojas_con

    sale, notas = {"filas": [], "malas": [], "sin_numero": 0, "aduana": [], "dos_veces": [], "nombradas": [], "de_gastos": False, "cubre": set()}, notas or Notas()
    suyas = ("numero", "base", "nif")
    for titulo, filas, empieza, col, _ in _hojas_con(fichero, "gastos", ((*suyas, "registro"), (*suyas, "fecha")), notas, _columnas(), de_lo_otro=False):
        suyo = _de_la_hoja(filas, empieza, col, titulo, notas)
        sale["filas"] = juntar(sale["filas"], suyo.pop("filas"), None if notas.de_programa else notas.distintas)
        sale["de_gastos"] |= suyo["de_gastos"]
        sale["cubre"] |= {("gastos" if suyo["de_gastos"] else "iva", *_trimestre(dia)) for dia in suyo.pop("dias")}
        suyo.pop("de_gastos")
        for k, v in suyo.items():
            sale[k] += v
    if not sale["filas"] and not sale["aduana"]:
        raise NoSeEntiende("no trae ninguna factura recibida con su número")
    return sale


def _de_la_hoja(filas, empieza, col, titulo, notas):
    from .hoja_propia import ficha
    from .importar import _cuentas_de, _de_compra, _escrito, _fecha, _importe, _por_su_texto, con_retencion, solo_el_total

    def v(fila, campo):
        return fila[col[campo]] if campo in col and col[campo] < len(fila) else None

    def si(x):  # «S» en el formato de Hacienda; en el de Tugesto, el importe
        return str(x or "").strip().upper()[:1] == "S" or isinstance(x, (int, float)) and bool(x)

    sale = {"filas": [], "malas": [], "sin_numero": 0, "aduana": [], "dos_veces": [], "nombradas": [], "de_gastos": False, "dias": set()}
    por, solo_gasto, retiene = {}, [], con_retencion(filas)
    for n, fila in enumerate(filas[empieza:], empieza + 1):
        numero, clase, clave = (_escrito(v(fila, c)) for c in ("numero", "clase", "clave"))
        if not any(x not in (None, "") for x in fila):
            continue
        sale["de_gastos"] |= v(fila, "gasto") not in (None, "")  # en el del IVA de Hacienda, la columna está vacía
        apuntada = _fecha(v(fila, "registro"))
        registro = apuntada or _del_periodo(_escrito(v(fila, "ejercicio")), _escrito(v(fila, "periodo")))
        fecha = _fecha(v(fila, "fecha")) or registro
        sale["dias"] |= {registro or fecha} - {"", None}
        if not numero.strip(" -") or clase.upper() == "SF":
            sale["sin_numero"] += bool(fecha)
            continue
        (base, tipo, cuota, retencion, recargo, calculada), gasto, suplido = _cuentas_de(lambda campo: v(fila, campo)), _importe(v(fila, "gasto")), _importe(v(fila, "suplido"))
        if calculada and "cuota_deducible" in col:  # la hoja de los bienes de Hacienda, que solo dice la parte que se dedujo el año en que se compraron
            cuota = 0
        if not fecha or None in (base, tipo, cuota, recargo, retencion, gasto, suplido):
            sale["malas"].append(n)
            notas.malas[titulo, n] = ficha(titulo, n, fila, col, "compras")
            continue
        nif, nombre = solo_codigo_nif(_escrito(v(fila, "nif"))), re.sub(r"\s+", " ", _escrito(v(fila, "nombre")))
        clave_suya = nif or nombre.upper(), solo_codigo(numero) or numero, fecha
        if not base and not cuota and not suplido:  # el pago de una en criterio de caja va en su propia fila, sin importes; y el IVA que es gasto, también (`libros._con_su_iva`)
            if gasto and clase.upper() == "F5":
                sale["nombradas"].append(clave_suya)
            elif gasto:
                solo_gasto.append((clave_suya, n, _escrito(v(fila, "orden")), gasto))
            elif solo_el_total(lambda campo: v(fila, campo), notas):
                sale["malas"].append(n)
                notas.malas[titulo, n] = ficha(titulo, n, fila, col, "compras", "le falta la base")
            continue
        x = por.setdefault(clave_suya, {
            "nif": nif, "nombre": nombre, "numero": numero, "fecha": fecha, "registro": registro, "apuntada": apuntada or "", "pais": _escrito(v(fila, "pais")).upper(), "fila": n, "lineas": {}, "escritas": [],
            "isp": False, "propio": 0, "inversion": False, "caja": clave == "07", "dua": clase.upper() == "F5" or bool(_importe(v(fila, "importacion"))), "tipos": Counter(),
            # la rectificativa de un proveedor al que no se le ha pagado (R3; R2 en su concurso): quita el IVA y el gasto se queda (`comprobar.solo_iva`)
            "no_pagada": clase.upper() in ("R2", "R3"), "ajeno": False, "declara": False})
        if not tipo and cuota and base:  # la hoja que no trae el tipo
            tipo = min(TIPOS, key=lambda t: abs(t - cuota / base * 100))
        propio = si(v(fila, "isp")) or si(v(fila, "ue")) or clave == "09"  # el IVA que puso quien compra: en la factura no está
        dicho = [_escrito(v(fila, c)) for c in ("texto", "categoria", "concepto", "cuenta", "clase")]
        deducible, orden = v(fila, "cuota_deducible") if "cuota_deducible" in col else v(fila, "deducible"), _escrito(v(fila, "orden"))
        linea = {
            "tipo": 0 if propio else tipo, "base": base, "cuota": 0 if propio else cuota, "recargo": recargo, "retencion": abs(retencion), "suplido": suplido,
            "gasto": gasto if v(fila, "gasto") not in (None, "") else None, "soportado": cuota,
            "deducible": None if deducible in (None, "") else _importe(deducible), "seguro": "cuota_deducible" in col}
        if not orden and (linea, dicho) in x["escritas"]:  # la misma línea otra vez, sin nada que diga que son dos (un número de registro, otro concepto)
            sale["dos_veces"] += [_dicha(x)] * (_dicha(x) not in sale["dos_veces"])
            continue
        x["escritas"].append((linea, dicho))
        x["lineas"].setdefault(orden, []).append(linea)
        x["isp"] |= si(v(fila, "isp"))
        x["no_pagada"] &= not gasto
        # sin IVA de otro país de la UE y sin que el libro diga que lo declara quien compra: lleva el de allí (un hotel), que no se deduce
        x["declara"] |= propio or bool(cuota)
        x["ajeno"] |= de_la_ue(nif) and bool(clave or _escrito(v(fila, "isp")) or "ue" in col)
        x["propio"] = round(x["propio"] + (cuota if propio else 0), 2)
        x["inversion"] |= si(v(fila, "inversion"))
        de_que = _de_compra(_escrito(v(fila, "concepto")), v(fila, "cuenta"), nombre) or not v(fila, "cuenta") and _por_su_texto(" ".join(dicho[:3]))[0]
        x["tipos"][de_que or ""] += abs(base)
    for clave_suya, n, orden, gasto in solo_gasto:
        if clave_suya in por:
            por[clave_suya]["lineas"].setdefault(orden, []).append(dict.fromkeys(("tipo", "base", "cuota", "recargo", "retencion", "suplido", "soportado", "deducible"), 0) | {
                "gasto": gasto, "seguro": True})
        else:
            sale["malas"].append(n)
            notas.malas[titulo, n] = ficha(titulo, n, filas[n - 1], col, "compras")
    for x in por.values():
        x.pop("escritas")
        x["ajeno"] &= not x.pop("declara")
        # la misma factura con dos números de registro: o cada tipo de IVA lleva el suyo, o está dos veces
        distintas = []
        for lineas in x.pop("lineas").values():
            if lineas in distintas:
                sale["dos_veces"].append(_dicha(x))
            else:
                distintas.append(lineas)
        lista = "aduana" if x["dua"] and not _es_dua(x["numero"]) else "filas"
        sale[lista].append(_dicha(x) if lista == "aduana" else _factura(x, [l for ls in distintas for l in ls]) | {"en": {"gastos" if sale["de_gastos"] else "iva"}, "retiene": retiene})
    return sale


def _es_dua(numero):
    from .aduana import es_dua

    return es_dua(numero)


def _dicha(x):
    return f"{x['nombre'] or x['nif']} {x['numero']}".strip()


def _factura(x, lineas):
    """La fila de una factura, de todas sus líneas: sus datos como los de cualquier otra (`datos`) y qué parte del IVA y del gasto se contó."""
    from . import aduana

    iva = {}
    if x["no_pagada"]:  # la base del libro es la de ese IVA, que no se resta
        lineas = [l | {"base": 0} for l in lineas]
    for l in lineas:
        for tipo, base, cuota in ((l["tipo"], l["base"], l["cuota"]), (0, l["suplido"], 0)):
            if base or cuota:
                y = iva.setdefault(tipo, {"tipo": tipo, "base": 0, "cuota": 0})
                y["base"], y["cuota"] = round(y["base"] + base, 2), round(y["cuota"] + cuota, 2)
    bases, cuotas, recargo, retencion, soportado = (round(sum(l[c] for l in lineas), 2) for c in ("base", "cuota", "recargo", "retencion", "soportado"))
    suma = round(bases + cuotas + recargo + sum(l["suplido"] for l in lineas), 2)
    datos = {"emisor": x["nombre"], "nif_emisor": x["nif"], "numero_factura": x["numero"], "fecha": x["fecha"], "iva": list(iva.values()), "recargo": recargo,
             "retencion": retencion, "total": round(suma + (retencion if suma < 0 else -retencion), 2)}
    gastos, deducibles = ([l[c] for l in lineas if l[c] is not None] for c in ("gasto", "deducible"))
    # en una factura de varios tipos, el «Gasto computable» de Tugesto lleva en cada línea el de la factura entera
    gasto = None if not gastos else bases if all(abs(g - bases) < .02 for g in gastos) else round(sum(gastos), 2)
    if x["dua"]:  # el documento de una importación: de gasto, solo el arancel
        datos, gasto = aduana.completo(datos | {"arancel": gasto if gasto and abs(gasto - bases) > .02 else 0}), None
    return {c: x[c] for c in ("fila", "registro", "apuntada", "pais", "isp", "propio", "inversion", "caja", "dua", "ajeno", "no_pagada", "tipos")} | {
            "datos": datos, "bases": bases, "soportado": soportado, "gasto": gasto, "seguro": all(l["seguro"] for l in lineas),
            "deducible": round(sum(deducibles), 2) if soportado and len(deducibles) == len(lineas) else None,
            # para casarla con las de la carpeta (`presentados._casar`)
            "nif": x["nif"], "numero": x["numero"], "documento": x["fecha"], "total": datos["total"]}


def partes(x):
    """({"iva": %, "gasto": %} de lo que se dedujo y se contó de esa factura, como en «Tipo de gasto», None lo que el libro no dice; los euros de IVA que
    ese libro da por no deducidos sin que se sepa). En el de Tugesto, «Deducible» sale a cero también en lo que se dedujo: solo vale si el IVA está en el
    gasto."""
    iva, gasto, duda, deducible, base, cuota, rec = None, None, 0, x["deducible"], x["bases"], x["soportado"], x["datos"]["recargo"]
    con_el_iva = x["gasto"] is not None and bool(cuota) and abs(x["gasto"] - base - cuota) < .05
    if deducible is None and con_el_iva:
        deducible = 0
    if deducible is not None and cuota:
        iva = round(deducible / cuota * 100, 1)
        if not deducible and not x["seguro"] and not con_el_iva:
            iva, duda, deducible = None, cuota, None
    if x["gasto"] is not None and base:
        deducido = cuota if deducible is None else deducible
        gasto = 100 if min(abs(x["gasto"] - base), abs(x["gasto"] - base - cuota + deducido)) < .05 else round(x["gasto"] / base * 100, 1)
        if gasto > (100 if iva is None else iva) and gasto != 100:  # con parte del IVA que no se dedujo (`apuntes.de_facturas`)
            gasto = min(100, round((x["gasto"] + deducido) / (base + cuota + rec) * 100, 1))
    return {"iva": iva, "gasto": gasto}, duda


def _sin_la_prorrata(x, pct, especial):
    """(la factura como si no hubiera prorrata, para qué es lo comprado: `prorrata.USOS`). De lo que le tocaba deducir solo se dedujo el `pct` % y el resto es
    gasto (`apuntes.de_facturas`); en la especial, de lo que es solo para lo que lleva IVA, todo, y de lo que es solo para lo exento, nada."""
    if x["deducible"] is None or not x["soportado"]:
        return x, ""
    p, margen = x["deducible"] / x["soportado"] * 100, .1 + .6 / abs(x["soportado"])  # lo deducible va al céntimo
    uso = "" if not especial else "derecho" if p > pct + margen else "exento" if pct and p < margen else ""
    if uso == "derecho":
        return x, uso
    pleno = x["soportado"] if uso or not pct or p > pct - margen else round(x["deducible"] * 100 / pct, 2)
    return x | {"deducible": pleno, "gasto": None if x["gasto"] is None else round(x["gasto"] - pleno + x["deducible"], 2)}, uso


def _con_su_recargo(x):
    """Lo comprado en la UE por quien está en recargo de equivalencia, para revenderlo, con el recargo que también paga (`apuntes.de_facturas`): el libro no lo
    dice, y sin él la parte que se cuenta como gasto saldría mayor."""
    from .apuntes import RECARGO_UE

    if not x["propio"] or not x["bases"] or max((c for c in x["tipos"] if c), key=x["tipos"].get, default="") != "G01":
        return x
    suyo = x["soportado"] / x["bases"] * 100
    return x | {"datos": x["datos"] | {"recargo": round(x["bases"] * RECARGO_UE[min(RECARGO_UE, key=lambda tipo: abs(tipo - suyo))] / 100, 2)}}


def _parte_de_siempre(xs, cual):
    """(la parte que se cuenta del IVA o del gasto en casi todas las de un proveedor, las que se cuentan de otra manera). Los céntimos no hacen otra parte. La
    que el libro no dice cuenta entera, como aquí: si no, la única que lo dice, por ser distinta, valía por las demás."""
    dicen = [(x, partes(x)[0][cual]) for x in xs]
    if all(p is None for _, p in dicen):
        return 100, []
    dicen = [(x, 100 if p is None else p) for x, p in dicen]

    def igual(x, p, otra):
        return abs(p - otra) * abs(x["soportado"] if cual == "iva" else x["bases"] + x["soportado"]) / 100 < .03 or abs(p - otra) < .15

    # a igualdad, el número más redondo: un 50,1 es un 50 con céntimos y, con prorrata y facturas de dos euros de IVA, un 50,8 también
    hay = {q for _, p in dicen for q in (p, round(p) if abs(p - round(p)) < .6 else p, 5 * round(p / 5), 10 * round(p / 10))}
    mejor = max(hay, key=lambda q: (sum(igual(x, p, q) for x, p in dicen), sum(q % n == 0 for n in (1, 5, 10)), q))
    return mejor, [(x, p) for x, p in dicen if not igual(x, p, mejor)]


def _clave(x):
    return x["nif"] or x["datos"]["emisor"].upper(), solo_codigo(x["numero"]) or x["numero"], x["documento"]


def _trimestre(dia):
    return int(dia[:4]), (int(dia[5:7]) + 2) // 3


def juntar(unas, otras, distintas=None):
    """Las facturas de dos libros (el del IVA y el del IRPF, o dos trimestres), cada una una vez: de la que está en los dos, lo que uno no dice lo pone el
    otro. Con todos juntos, `por_donde_estan`. `distintas`: ahí se apunta la que en dos libros del mismo impuesto (o en dos hojas) es de otro importe, que es la del primero."""
    from .aduana import completo

    if not unas or not otras:
        return unas or otras
    sale = {_clave(x): x for x in unas}
    for x in otras:
        y = sale.setdefault(_clave(x), x)
        if y is not x:
            if distintas is not None and x["en"] == y["en"] and abs(x["total"] - y["total"]) > .02:
                distintas.append(f"{_dicha({'nombre': y['datos']['emisor'], 'nif': y['nif'], 'numero': y['numero']})}: {eur(y['total'])} y {eur(x['total'])}")
            # manda el del IVA, se deje antes o después: el de gastos no dice que el IVA lo puso quien compra, y parecería que lo cobró el proveedor
            if (x["propio"] or x["isp"]) and not (y["propio"] or y["isp"]) or "iva" in x["en"] and "iva" not in y["en"] and not (y["propio"] or y["isp"]):
                x, y = y, x
                sale[_clave(y)] = y
            y["en"], y["retiene"] = y["en"] | x["en"], y["retiene"] or x["retiene"]
            if x["apuntada"] and not y["apuntada"]:  # el de gastos de Hacienda solo dice el trimestre
                y["registro"] = y["apuntada"] = x["apuntada"]
            if y["dua"] and x["datos"].get("arancel") and not y["datos"].get("arancel"):  # el del IVA no dice cuánto era de aranceles
                y["datos"] = completo(y["datos"] | {"arancel": x["datos"]["arancel"]})  # siempre otro: el de antes es el del fichero que se dejó
                y["total"] = y["datos"]["total"]
            for c in ("gasto", "registro", "pais", "deducible"):
                y[c] = x[c] if y[c] in (None, "") else y[c]
            for c in ("isp", "inversion", "caja", "ajeno"):
                y[c] |= x[c]
            y["tipos"] = y["tipos"] + x["tipos"]
            if x["datos"]["retencion"] and not y["datos"]["retencion"]:  # el libro del IVA de Hacienda no la lleva
                signo = -1 if y["datos"]["total"] < 0 else 1
                y["datos"] = y["datos"] | {"retencion": x["datos"]["retencion"], "total": round(y["datos"]["total"] - signo * x["datos"]["retencion"], 2)}
                y["total"] = y["datos"]["total"]
    return list(sale.values())


def por_donde_estan(filas, nombradas=(), cubre=()):
    """Lo que dice que una factura esté en un libro y en el otro del mismo trimestre no. La que está en el del IVA y no en el de gastos es un bien de
    inversión: su gasto es la amortización. Y la de otro país de la UE que está en el de gastos y no en el del IVA lleva el IVA de allí: si lo declarara
    quien compra, estaría. Si de esa se deduce el IVA, llegó cuando ya no cabía en ningún 303 de ese año («sin_declarar»). `nombradas`: los DUA que el de
    gastos nombra solo por su IVA; `cubre`: de qué trimestres trae algo cada libro (`leer`)."""
    hay, sale = {*cubre}, []
    for x in filas:
        q = _trimestre(x["registro"] or x["documento"])
        # el documento de una importación solo está en el de gastos si tiene arancel o si su IVA no se deduce entero
        con_iva_de_gasto = x["dua"] and x["soportado"] and x["deducible"] is not None and abs(x["soportado"] - x["deducible"]) > .005
        falta = "gastos" not in x["en"] and ("gastos", *q) in hay and not x["no_pagada"] and (not x["dua"] or con_iva_de_gasto and _clave(x) not in nombradas)
        solo_gasto = "iva" not in x["en"] and ("iva", *q) in hay
        fuera = solo_gasto and de_la_ue(x["nif"]) and not x["soportado"]
        sale.append(x | {"inversion": x["inversion"] or bool(falta), "ajeno": x["ajeno"] or fuera, "sin_declarar": bool(solo_gasto and x["soportado"] and x["deducible"])})
    return sale


# ---------------------------------------------------------------- meterlas en la carpeta

def _de_un_libro(b):
    """{id: (su lectura, si sigue como vino: nadie ha corregido sus datos ni la ha vuelto a dar por buena)} de las que vinieron de un libro y están aprobadas."""
    with b._db() as db:
        filas = db.execute("SELECT id, lectura, datos FROM facturas WHERE lectura LIKE ? AND estado = 'aprobada'", (MARCA,)).fetchall()
    sale = {}
    for r in filas:
        l, d = json.loads(r["lectura"]), json.loads(r["datos"])
        if suyo := l.get("libro"):
            sale[r["id"]] = l, not l.get("mirada") and (corta(d) == suyo["huella"] if "huella" in suyo else d == l.get("leido"))
    return sale


def _con_lo_de_antes(fila, aqui, lectura):
    """(la fila de un libro con lo que no dice y dijo el que trajo antes esa factura, por qué no se puede poner en su lugar o «»). Como al juntarlos (`juntar`): el del IVA no lleva lo
    retenido, y el del IRPF no dice si el IVA lo puso quien compra. Con solo uno de los dos, una factura igual parecía otra, y al cambiarla se perdía lo que ya se sabía."""
    from .aduana import completo

    def iva(datos, c):
        return round(sum(l[c] for l in datos.get("iva") or ()), 2)
    d, antes, signo = fila["datos"], lectura["libro"], -1 if fila["datos"]["total"] < 0 else 1
    # el IVA que puso quien compra, que aquí va sin él y el del IRPF da como si lo hubiera cobrado el proveedor
    lo_puso = abs(iva(d, "cuota")) > abs(iva(aqui, "cuota")) + .02 and any(l["base"] and not l["tipo"] for l in aqui.get("iva") or ())
    en = {*(antes.get("en") or ({"iva"} if lo_puso else fila["en"]))}  # las de una versión anterior no dicen de qué libro son
    x = fila | {"apuntada": fila["apuntada"] or antes.get("registro") or "", "en": fila["en"] | en}
    if x["dua"]:  # del documento de una importación, el del IVA no dice cuánto era de aranceles, y el del IRPF no dice otra cosa
        return x | {"datos": completo((d if "iva" in fila["en"] else aqui) | {"arancel": d.get("arancel") or aqui.get("arancel") or 0})}, ""
    if "iva" not in fila["en"]:
        dichas = lectura.get("mencion") or []
        x |= {"isp": "inversión del sujeto pasivo" in dichas, "caja": "criterio de caja" in dichas, "ajeno": bool(antes.get("ajeno"))}
        if lo_puso and "iva" in en:
            if abs(iva(d, "base") - iva(aqui, "base")) >= .02:
                return x, "hace falta también el libro del IVA"
            suma = iva(aqui, "base") + iva(aqui, "cuota") + (aqui.get("recargo") or 0)
            d = d | {"iva": aqui["iva"], "recargo": aqui.get("recargo") or 0, "total": round(suma - signo * d["retencion"], 2)}
    if not x["retiene"] and not d["retencion"] and (ret := aqui.get("retencion") or 0):
        d = d | {"retencion": ret, "total": round(d["total"] - signo * ret, 2)}
    return x | {"datos": d}, ""


def comparar(b, filas):
    """{id de la factura: (la fila del libro, la factura, en qué no dicen lo mismo o «», por qué no se puede poner lo del libro en su lugar o «», la fila con lo que se pondría)} de las que
    ya están en la carpeta. Se puede en la que vino de un libro y nadie ha tocado después, si no va en un trimestre presentado con este programa."""
    # lo que un libro no dice no es decir otra cosa, tampoco en la que se leyó de su documento
    from .presentados import _casar

    facturas = [f for f in b.todas() if f["estado"] != "apartada"]
    por, de_libro = {f["id"]: f for f in facturas}, _de_un_libro(b)
    suyas = {i for i, (_, como_vino) in de_libro.items() if como_vino}
    de_quien, casan = {}, {}  # las de cada proveedor, con las suyas: con miles, todas con todas tardaba segundos
    for n, xs in enumerate(([f for f in facturas if not f.get("dua")], [x for x in filas if not x["dua"]])):
        for x in xs:
            de_quien.setdefault(x["nif"] if n else solo_codigo_nif(x["datos"].get("nif_emisor") or ""), ([], []))[n].append(x)
    for suyas_, del_libro in de_quien.values():
        casan |= _casar(del_libro, suyas_)
    # el de una importación, por su número: no lleva el NIF de nadie, y el libro pone el de quien importa
    duas = {solo_codigo(f["datos"].get("numero_factura")): i for i, f in por.items() if f.get("dua")}
    casan |= {duas.pop(n): x for x in filas if x["dua"] and (n := solo_codigo(x["numero"])) in duas}
    ya = {id(x) for x in casan.values()}
    # al libro se le ha corregido el NIF de una que trajo antes: es la misma, y no otra
    otras = {(solo_codigo(f["datos"]["numero_factura"]), f["datos"]["fecha"], round(f["datos"]["total"], 2)): i for i, f in por.items() if i in suyas and i not in casan and f["datos"]["numero_factura"]}
    for x in filas:
        if id(x) not in ya and (i := otras.pop((solo_codigo(x["numero"]), x["documento"], round(x["total"], 2)), None)):
            casan[i] = x
    presentadas = {i for ts in b.cierres.values() for c in ts.values() if not c.get("externo") for i in (*c.get("facturas", ()), *c.get("tardias", ()))}
    sale = {}
    for i, x in casan.items():
        aqui = por[i]["datos"]
        entera, falta = _con_lo_de_antes(x, aqui, de_libro.get(i, ({"libro": {}},))[0]) if por[i]["estado"] == "aprobada" else (x, "")
        por_que = "ya va en un trimestre presentado" if i in presentadas else falta if i in suyas else "la has revisado tú" if i in de_libro else "sale de su documento"
        sale[i] = x, por[i], _en_que(aqui, entera["datos"], i in de_libro), por_que, entera
    return sale


def _en_que(aqui, libro, entero):
    """En qué no dicen lo mismo de una factura la carpeta y el libro: «aquí 121,00 € y en el libro 176,00 €», o «». `entero`: también lo que no cambia el total ni la fecha."""
    a, z = aqui.get("total") or 0, libro["total"]
    if abs(a - z) >= .02:
        return "aquí " + (eur(a) if a else "sin total") + f" y en el libro {eur(z)}"
    if aqui.get("fecha") and aqui["fecha"] != libro["fecha"]:
        return f"aquí del {fecha_escrita(aqui['fecha'])} y en el libro del {fecha_escrita(libro['fecha'])}"
    if not entero:
        return ""
    if solo_codigo_nif(aqui.get("nif_emisor")) != solo_codigo_nif(libro["nif_emisor"]):
        return f"aquí con el NIF {aqui.get('nif_emisor') or 'en blanco'} y en el libro {libro['nif_emisor'] or 'en blanco'}"
    a, z = (round(sum(l["cuota"] for l in d.get("iva") or ()), 2) for d in (aqui, libro))
    if abs(a - z) >= .02:
        return f"aquí {eur(a)} de IVA y en el libro {eur(z)}"
    return "" if _desglose(aqui) == _desglose(libro) else "otro desglose de IVA"


def _desglose(d):
    return sorted((l["tipo"], round(l["base"], 2), round(l["cuota"], 2)) for l in d.get("iva") or ()), round(d.get("recargo") or 0, 2), round(d.get("retencion") or 0, 2)


def _como_se_guarda(x, libro):
    """(el nombre con que sale una que viene de un libro, su lectura)."""
    d = x["datos"]
    nombre = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", f"{d['emisor'][:60]} {d['numero_factura'][:40]}".strip()) + " (del libro)"
    dice = [t for t, si in (("inversión del sujeto pasivo", x["isp"]), ("criterio de caja", x["caja"])) if si]  # como lo diría la factura: de ahí lo saca `isp` y `caja`
    return nombre, {"leido": d, "visto": True, "coste": 0, "libro": {"fichero": x.get("libro") or libro, "fila": x["fila"], "registro": x["apuntada"], "huella": corta(d),
                                                                     "en": sorted(x["en"]), **({"ajeno": True} if x["ajeno"] else {})}, **({"mencion": dice} if dice else {})}


def meter(b, filas, libro, sustituir=False):
    """Mete en la carpeta las facturas del libro que no están. `libro`: cómo se llama. `sustituir`: de las que están y dicen otra cosa, pone lo del libro en las que se puede (`comparar`).
    Da {"traidas": ids, "estaban": cuántas había ya, "confirmadas": las que esperaban a que alguien las mirara y dicen lo mismo que el libro, "cambiadas": las que ahora llevan lo del
    libro, "distintas": [las que dicen otra cosa y se quedan como están], "cambiables": en cuántas de esas se podría poner lo del libro, "sobran": [las que vinieron de un libro como este, y
    este no las trae], "apartadas": cuántas vinieron de un libro y alguien apartó, "fuera": las de años que aquí no se llevan}."""
    from .trimestre import AÑOS

    informe = {"traidas": [], "estaban": 0, "confirmadas": [], "cambiadas": [], "distintas": [], "cambiables": 0, "sobran": [], "apartadas": 0, "fuera": 0}
    ya, cambian = comparar(b, filas), []
    if sustituir:  # se quitó de aquel libro, o se corrigió su número: se queda, y se dice
        trae = {(_trimestre(x["registro"] or x["documento"]), en) for x in filas for en in x["en"]}
        informe["sobran"] = [f"{_dicha({'nombre': d['emisor'], 'nif': d['nif_emisor'], 'numero': d['numero_factura']})}, {eur(d['total'])}" for i, (l, como_vino) in _de_un_libro(b).items()
                             if como_vino and i not in ya for d in [l["leido"]] if any((_trimestre(l["libro"]["registro"] or d["fecha"]), en) in trae for en in l["libro"].get("en", ()))]
    for i, (x, f, dice, por_que, entera) in ya.items():
        suyo, d = f["datos"], x["datos"]
        x["id"] = i
        informe["estaban"] += 1
        if sustituir and not por_que and (dice or any(suyo.get(c) != d[c] for c in ("emisor", "numero_factura"))):
            cambian.append((i, entera))
        elif dice:
            informe["cambiables"] += not por_que
            informe["distintas"].append(f"{_dicha({'nombre': suyo.get('emisor') or d['emisor'], 'nif': '', 'numero': suyo.get('numero_factura') or d['numero_factura']})}: {dice}"
                                        + (f" ({por_que})" if sustituir else ""))
        elif f["estado"] == "revisar":
            b.decidir(i, "aprobada", d)
            informe["confirmadas"].append(i)
    ya = {id(x) for x, *_ in ya.values()}
    with b._db() as db:
        apartadas = {(solo_codigo_nif(d["nif_emisor"]) or d["emisor"].upper(), solo_codigo(d["numero_factura"]) or d["numero_factura"], d["fecha"])
                     for r in db.execute("SELECT datos FROM facturas WHERE lectura LIKE ? AND estado = 'apartada'", (MARCA,)) for d in [json.loads(r["datos"])]}
    nuevas = []
    for x in filas:
        d = x["datos"]
        if id(x) in ya:
            continue
        if _clave(x) in apartadas:  # vino de un libro y una persona dijo que no: con otro total sería otro id, y volvía a entrar
            informe["apartadas"] += 1
            continue
        if int(d["fecha"][:4]) not in AÑOS and int((x["registro"] or d["fecha"])[:4]) not in AÑOS:
            informe["fuera"] += 1
            continue
        i = hashlib.sha256("|".join(("libro", x["nif"] or d["emisor"].upper(), solo_codigo(d["numero_factura"]) or d["numero_factura"], d["fecha"], f"{d['total']:.2f}")).encode()).hexdigest()[:24]
        x["id"] = i
        nombre, lectura = _como_se_guarda(x, libro)
        nuevas.append((i, nombre, "", json.dumps(lectura), json.dumps(d)))
    with b._db() as db:
        db.execute("BEGIN IMMEDIATE")
        for x in nuevas:
            if db.execute("""INSERT OR IGNORE INTO facturas (id, fichero, texto, lectura, datos, motivos, estado, coste, decidida)
                             VALUES (?, ?, ?, ?, ?, '[]', 'aprobada', 0, CURRENT_TIMESTAMP)""", x).rowcount:
                informe["traidas"].append(x[0])
        for i, x in cambian:
            _poner_lo_del_libro(db, i, x, libro)
            informe["cambiadas"].append(i)
        db.execute("COMMIT")
    if informe["traidas"] or cambian:
        b.repasar()  # las que esperaban y son una de estas se notan ahora como repetidas
    return informe


def _poner_lo_del_libro(db, i, x, libro):
    """Los datos del libro en una que ya había venido de otro. Si tiene su documento, sigue con él, y se vuelve a mirar si dice el mismo total."""
    from .bandeja import otro_total_en_el_papel

    r = db.execute("SELECT fichero, texto, lectura FROM facturas WHERE id = ?", (i,)).fetchone()
    antes, (nombre, lectura) = json.loads(r["lectura"]), _como_se_guarda(x, libro)
    if antes.get("papel"):
        nombre, lectura = r["fichero"], {k: v for k, v in antes.items() if k not in ("no_cuadra", "mencion")} | {k: lectura[k] for k in ("libro", "mencion") if k in lectura}
        if not antes.get("escaneo") and otro_total_en_el_papel(x["datos"], r["texto"] or ""):
            lectura["no_cuadra"] = True
    db.execute("UPDATE facturas SET fichero = ?, lectura = ?, datos = ?, decidida = CURRENT_TIMESTAMP WHERE id = ?", (nombre, json.dumps(lectura), json.dumps(x["datos"]), i))


def poner_pagos(b, filas, pagos):
    """Cuándo se pagó cada una de las que ya están en la carpeta, si van por el criterio de caja (`importar.leer_cobros`), en «Cobros y pagos». Lo ya escrito
    no se toca. Cuántas."""
    from .caja import repartir
    from .cuentas import _turno
    from .importar import cobro_escrito

    por, cuantas = {}, 0
    for x in filas:
        suyos, d = pagos.get((x["nif"] or x["datos"]["emisor"].upper(), solo_codigo(x["numero"]) or x["numero"], x["documento"])), x["datos"]
        if suyos and x.get("id") and (texto := cobro_escrito(suyos, round(d["total"] + d["retencion"] * (-1 if d["total"] < 0 else 1), 2), d["total"])):
            por.setdefault(int(max(suyos)[0][:4]), {})[f"recibida:{x['id']}"] = texto
    with _turno, b.turno():
        for año, suyos in sorted(por.items()):
            ya = {k for a in (año - 1, año, año + 1) for k in b.hoja(a).get("caja") or {}}
            if nuevos := {k: v for k, v in suyos.items() if k not in ya}:
                hoja = b.hoja(año)
                b.guardar_hoja(año, hoja | {"caja": repartir(b, año, hoja.get("caja") or {}, nuevos, nuevos), "version": hoja["version"] + 1})
                cuantas += len(nuevos)
    return cuantas


def poner_tratos(b, año, filas):
    """Lo que el libro dice de cada proveedor de `año`, en «Tipo de gasto»: su tipo (el de más importe), la parte del IVA o del gasto que se cuenta si es
    siempre la misma, y los bienes de inversión, factura a factura. Lo ya escrito no se toca. Da {"tipos": cuántos, "partes": [quién], "bienes": cuántos,
    "prorrata": % si se dedujo de todo la misma parte, "sin_deducir": euros de IVA que ese libro da por no deducidos}."""
    from .apuntes import SIN_303, leer as de_la_hoja, proveedor
    from .cuentas import _turno
    from .prorrata import preparar

    informe = {"tipos": 0, "partes": [], "bienes": 0, "prorrata": 0, "sin_deducir": round(sum(partes(x)[1] for x in filas), 2)}
    de = {}
    for x in filas:
        if int((x["registro"] or x["documento"])[:4]) == año or int(x["documento"][:4]) == año:
            de.setdefault(proveedor(x["datos"]), []).append(x)
    # con prorrata, de casi todo se dedujo la misma parte y de nada más que eso: lo demás es lo que además se usa a medias
    unica, otras = _parte_de_siempre([x for xs in de.values() for x in xs], "iva")
    pr = preparar(b, año, de_la_hoja(b.hoja(año), año)[3])
    if not pr and 0 < unica < 99.5 and len(de) > 2 and not any(p > unica + .6 for _, p in otras):
        informe["prorrata"] = unica
    pct, especial = (unica if not pr or pr["provisional"] is None else pr["provisional"]), bool(pr and pr["especial"])
    with _turno, b.turno():
        hoja = b.hoja(año)
        tratos, no_deduce, en_recargo = dict(hoja["tratos"]), hoja["datos"].get("regimen_iva") in SIN_303, hoja["datos"].get("regimen_iva") == "recargo"

        def poner(clave, **que):
            suyo = {"concepto": "", "iva": "", "gasto": "", "base": ""} | (tratos.get(clave) or {})
            nuevo = {k: v for k, v in que.items() if v and not suyo.get(k)}
            if nuevo:
                tratos[clave] = suyo | nuevo
            return nuevo

        for quien, xs in de.items():
            if not quien:
                continue
            for x in xs:
                if x["inversion"]:
                    y, uso = _sin_la_prorrata(x, pct, especial) if pr or informe["prorrata"] else (x, "")
                    p = 100 if no_deduce else partes(y)[0]["iva"]
                    informe["bienes"] += "concepto" in poner(f"{quien}|{solo_codigo(x['numero'])}", concepto="INV", uso=uso, iva="" if p is None or p >= 99.5 else coma(p))
            corrientes, usos = [_con_su_recargo(x) if en_recargo else x for x in xs if not x["inversion"] and not x["dua"]], {}
            if pr or informe["prorrata"]:
                sueltas = [_sin_la_prorrata(x, pct, especial) for x in corrientes]
                corrientes, usos = [x for x, _ in sueltas], {x["numero"]: uso for x, uso in sueltas}
            tipos = sum((x["tipos"] for x in corrientes), Counter())
            tipos.pop("", None)
            mejor = max(tipos, key=tipos.get) if tipos else ""
            pais = next((x["pais"] for x in xs if x["pais"] and x["pais"] != "ES" and not nif_valido(x["nif"]) and not nif_extranjero(x["nif"])), "")
            siempre, uso = {}, max(sorted({*usos.values()}), key=[*usos.values()].count, default="")
            aparte = {numero: {"uso": u} for numero, u in usos.items() if u != uso}  # la que se contó de otra manera, por su número
            for c in ("iva", "gasto"):
                siempre[c], distintas = _parte_de_siempre(corrientes, c) if not (c == "iva" and no_deduce) else (100, [])
                for x, p in distintas:
                    aparte.setdefault(x["numero"], {})[c] = p
            dicho = {c: coma(p) if p < 99.5 else "" for c, p in siempre.items()}
            hecho = poner(quien, concepto=mejor, pais=pais, uso=uso, **dicho)
            informe["tipos"] += "concepto" in hecho
            for numero, p in aparte.items():
                hecho |= poner(f"{quien}|{solo_codigo(numero)}", concepto=mejor, pais=pais, uso=p.pop("uso", uso),
                               **{c: coma(n) for c, n in (siempre | p).items() if n < 99.5 or c in p})
            if "iva" in hecho or "gasto" in hecho:
                informe["partes"].append(xs[0]["datos"]["emisor"])
        if tratos != hoja["tratos"]:
            b.guardar_hoja(año, hoja | {"tratos": tratos, "version": hoja["version"] + 1})
    return informe


# ---------------------------------------------------------------- su documento

def sin_papel(db):
    """[(id, datos)] de las que vinieron de un libro y aún no tienen su documento."""
    return [(r["id"], json.loads(r["datos"])) for r in db.execute("SELECT id, datos, lectura FROM facturas WHERE lectura LIKE ? AND estado = 'aprobada'", (MARCA,))
            if (l := json.loads(r["lectura"])).get("libro") and not l.get("papel")]


def papeles(db):
    """Los ficheros que ya son el documento de una de ellas: {el de la factura: el del fichero}."""
    return {r["id"]: l["papel"] for r in db.execute("SELECT id, lectura FROM facturas WHERE lectura LIKE '%\"papel\"%'") if (l := json.loads(r["lectura"])).get("papel")}


def _con_numero(n, texto):
    """Si ese número (`solo_codigo`) está en el texto, aunque el libro y la factura no lo separen igual («46-006420» y «46006420»): 2 si está suelto y 1 si
    lleva algo más pegado con un guion («X24098267-2»), que puede ser la serie o que sea otra factura."""
    m = [(texto[max(0, x.start() - 2):x.start()], texto[x.end():x.end() + 2])
         for x in re.finditer(r"(?<![A-Z0-9])0*" + r"[^A-Z0-9\n]{0,3}".join(n) + r"(?![A-Z0-9])", texto)] if n else []
    return max((1 if re.search(r"[A-Z0-9][-/.]$", a) or re.match(r"[-/.][A-Z0-9]", z) else 2 for a, z in m), default=0)


def _de_quien_es(texto, faltan, iguales=None):
    """La única de las que faltan que ese texto nombra. Lo que más dice es su número, con el NIF de quien la emite y su total o su fecha (los tres, si es tan
    corto que sale en cualquier sitio; y sin el NIF, que a veces solo está en el logotipo, su total y su fecha). Si el libro lo apuntó de otra manera, el NIF,
    el total y la fecha, siempre que ese proveedor no tenga otra de lo mismo (`iguales`: {(nif, total): cuántas}): las cuotas de cada mes se parecen
    demasiado. Si puede ser de dos, de ninguna."""
    arriba, por_numero, por_total = texto.upper(), [], []
    junto, hay = re.sub(r"[^A-Z0-9]+", "", arriba), {abs(n) for n in importes(texto)}
    for i, d in faltan:
        nif, n = solo_codigo_nif(d["nif_emisor"]), solo_codigo(d["numero_factura"])
        suyo, total = bool(nif) and nif in junto, abs(d["total"]) in hay
        if suyo + total == 0:
            continue
        sale = _con_numero(n, arriba) if n in junto else 0
        if not sale and not (suyo and total):
            continue
        fecha, largo = fecha_impresa(d["fecha"], texto), len(n) > 4 and sum(c.isdigit() for c in n) > 3
        if sale and (suyo + total + fecha > 1 if largo and (sale > 1 or total) else suyo and total and fecha):
            por_numero.append(i)
        elif suyo and total and fecha and (iguales or {}).get((nif, abs(d["total"])), 1) == 1:
            por_total.append(i)
    unas = por_numero or por_total
    return unas[0] if len(unas) == 1 else ""


def _iguales(db):
    """{(nif, total): cuántas facturas aprobadas hay de ese proveedor y ese importe}."""
    return Counter((solo_codigo_nif(d.get("nif_emisor")), abs(d.get("total") or 0)) for r in db.execute("SELECT datos FROM facturas WHERE estado = 'aprobada'")
                   for d in [json.loads(r["datos"])])


def enganchar(b):
    """Da su documento a las que vinieron de un libro, de los PDF de la carpeta que nadie ha leído todavía. Cuántas."""
    from .bandeja import FORMATOS

    with b._db() as db:
        faltan = sin_papel(db)
        iguales = _iguales(db) if faltan else {}
    if not faltan:
        return 0
    marca = hash(tuple(sorted(i for i, _ in faltan)))
    hay = [(i, f) for i, f in b._sin_leer(FORMATOS) if f.suffix.lower() == ".pdf" and _SIN_CASAR.get((b.carpeta, i)) != marca]
    hechas = 0
    with ThreadPoolExecutor(6) as hilos:
        for (i, f), texto in zip(hay, hilos.map(lambda x: capa(x[1]), hay)):
            if texto and (de := _de_quien_es(texto, faltan, iguales)):
                poner_papel(b, de, i, f, texto)
                faltan = [x for x in faltan if x[0] != de]
                hechas += 1
            else:
                _SIN_CASAR[b.carpeta, i] = marca
    return hechas


def dar_papel(b, i, fichero, texto, lectura):
    """Lo mismo con uno que se acaba de leer (o una factura electrónica): si dice lo que una de las que esperan, es la suya y no entra otra vez."""
    from .cuadrar import arreglar

    with b._db() as db:
        faltan = sin_papel(db)
    if not faltan or not lectura.get("leido"):
        return False
    d = lectura["leido"] if lectura.get("electronica") else arreglar(lectura["leido"], texto, solo_codigo_nif(b.negocio["nif"]))
    if not (suya := la_misma(d, faltan)):
        return False
    poner_papel(b, suya, i, fichero, texto, lectura)
    return True


def la_misma(d, faltan):
    """La única de `faltan` ([(id, datos)]) que es la factura `d`, o «»: el NIF, el total y el número (escrito igual o con la serie de más) o, si no, la fecha."""
    from .bandeja import _parecidos

    suyas = {True: [], False: []}
    for j, x in faltan:
        if solo_codigo_nif(x["nif_emisor"]) != solo_codigo_nif(d.get("nif_emisor")) or abs((d.get("total") or 0) - x["total"]) >= .02:
            continue
        misma, suyo, numero = d.get("fecha") == x["fecha"], d.get("numero_factura"), x["numero_factura"]
        if solo_codigo(suyo) == solo_codigo(numero) and (misma or len(solo_codigo(numero)) > 4) or misma and _parecidos(suyo, numero):
            suyas[True].append(j)
        elif misma:
            suyas[False].append(j)
    unas = suyas[True] or suyas[False]
    return unas[0] if len(unas) == 1 else ""


def con_su_papel(lectura, i, otra=None):
    """La lectura de una que vino de un libro cuando el fichero `i` pasa a ser su documento, con lo que se leyó de él (`otra`)."""
    return {**lectura, **(otra or {}), "libro": lectura["libro"], "papel": i, **({"mencion": lectura["mencion"]} if lectura.get("mencion") else {})}


def poner_papel(b, factura, i, fichero, texto, lectura=None):
    """El fichero `i` pasa a ser el documento de la factura. Sus datos siguen siendo los del libro: es lo que se declaró. Si el papel dice otro total, se apunta (`no_cuadra`) hasta
    que alguien la mire: es el único momento en que se puede ver una errata del libro."""
    from .bandeja import otro_total_en_el_papel

    with b._db() as db:
        db.execute("BEGIN IMMEDIATE")
        r = db.execute("SELECT datos, lectura, coste FROM facturas WHERE id = ?", (factura,)).fetchone()
        nueva = con_su_papel(json.loads(r["lectura"]), i, lectura)
        if not (lectura or {}).get("escaneo") and otro_total_en_el_papel(json.loads(r["datos"]), texto):
            nueva["no_cuadra"] = True
        db.execute("UPDATE facturas SET fichero = ?, texto = ?, lectura = ?, coste = ? WHERE id = ?",
                   (getattr(fichero, "name", str(fichero)), texto, json.dumps(nueva), (r["coste"] or 0) + (lectura or {}).get("coste", 0), factura))
        db.execute("COMMIT")


def hoja(b, i):
    """Lo que dice el libro de una que no tiene su documento, para enseñarlo en su sitio; None si no es de esas."""
    with b._db() as db:
        r = db.execute("SELECT lectura FROM facturas WHERE id = ?", (i,)).fetchone()
    l = json.loads(r["lectura"]) if r else {}
    return {"leido": l["leido"], "de": l["libro"]["fichero"], "fila": l["libro"]["fila"], "registro": l["libro"]["registro"]} if l.get("libro") and not l.get("papel") else None
