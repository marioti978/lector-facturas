"""El 303 y el 130 que salen de los libros registro, casilla a casilla, con las reglas con que Hacienda los calcula al importarlos en el Pre303 y
en el 130 («CALCULO_CASILLAS_IVA_PRE303-LSI.xlsx» y «Traslado_Libros_a_Casillas_130.xlsx», enlazados desde los libros registro de la sede). Lo
que sale tiene que ser lo del trimestre: si no, los libros llevan mal una clave, un tipo de factura o una fecha, aunque el validador los dé
por buenos. Lo usa `medicion.casos` con cada perfil."""

from collections import Counter, defaultdict

import openpyxl

CORRIENTES = {"01", "03", "05", "09", "11", "12", "13", "15"}  # claves que cuentan como régimen general en lo vendido
POR_TIPO = {0: ("150", "152"), 2: ("165", "167"), 4: ("01", "03"), 5: ("153", "155"), 7.5: ("165", "167"), 10: ("04", "06"), 21: ("07", "09")}
POR_RECARGO = {0.5: ("16", "18"), 1.4: ("19", "21"), 5.2: ("22", "24"), 1.75: ("156", "158")}
VENTA, COMPRA = {"F1", "F2", "F4"}, {"F1", "F3", "F4", "F5", "F6"}  # «F5»: el documento de una importación


def _filas(fichero, hoja):
    """Cada fila con sus columnas por el título que llevan («Clave de Operación», «NIF Destinatario Tipo»…)."""
    libro = openpyxl.load_workbook(fichero, read_only=True, data_only=True)
    filas = iter([*libro[hoja].iter_rows(values_only=True)])
    libro.close()  # en Windows, abierto no se puede ni rehacer ni borrar
    arriba, abajo, titulos, ultimo = next(filas), next(filas), [], ""
    for a, b in zip(arriba, abajo):
        ultimo = a or ultimo
        titulos.append(" ".join(x for x in (ultimo.split(" (")[0], b) if x))
    return [dict(zip(titulos, f)) for f in filas]


def _trimestre(fecha):
    return (fecha.month - 1) // 3 + 1


def del_303(fichero, t):
    m = defaultdict(float)

    def suma(par, base, cuota):
        m[par[0]] += base or 0
        m[par[1]] += cuota or 0

    def en_caja(filas):
        """Lo que se cobra o se paga en el trimestre de cada factura en criterio de caja: [(parte de la factura, sus líneas)]."""
        por = defaultdict(lambda: ([], []))
        for x in filas:
            nif = x.get("NIF Destinatario Identificación") or x.get("NIF Expedidor Identificación")
            numero = x.get("Identificación de la Factura Número") or x.get("Identificación Factura del Expedidor (Serie-Número)")
            por[nif, numero][1 if x.get("Cobro Importe") is not None or x.get("Pago Importe") is not None else 0].append(x)
        for lineas, cobros in por.values():
            total = sum(x["Total Factura"] or 0 for x in lineas)
            for c in cobros:
                if c["Autoliquidación Periodo"] == f"{t}T" and total:
                    yield (c.get("Cobro Importe") if c.get("Cobro Importe") is not None else c.get("Pago Importe")) / total, lineas

    ventas, compras = _filas(fichero, "EXPEDIDAS"), _filas(fichero, "RECIBIDAS")
    for x in ventas:
        clave, tipo, base, cuota = x["Clave de Operación"], x["Tipo de Factura"], x["Base Imponible"] or 0, x["Cuota IVA Repercutida"] or 0
        if x["Autoliquidación Periodo"] != f"{t}T" or clave == "07":
            continue
        que, exenta, de_la_ue = x["Calificación de la Operación"], x["Operación Exenta"], x["NIF Destinatario Tipo"] == "02"
        menos = tipo not in VENTA or cuota < 0
        if que == "S1" and clave in CORRIENTES:
            suma(("14", "15") if menos else POR_TIPO[x["Tipo de IVA"]], base, cuota)
            if x["Tipo de Recargo Eq."] is not None:
                suma(("25", "26") if menos else POR_RECARGO[x["Tipo de Recargo Eq."]], base, x["Cuota Recargo Eq."])
        elif exenta == "E5" and clave in ("01", "15") and de_la_ue or que == "N2" and clave in CORRIENTES and de_la_ue:
            m["59"] += base
        elif exenta in ("E2", "E3", "E4") and clave in ("01", "02", "05"):
            m["60"] += base
        elif que == "N2" and clave in CORRIENTES | {"08"}:
            m["120"] += base
        elif que == "S2":
            m["122"] += base
        elif que == "N2" and clave == "17":
            m["123"] += base
    for parte, lineas in en_caja([x for x in ventas if x["Clave de Operación"] == "07"]):
        for x in lineas:
            menos = x["Tipo de Factura"] not in VENTA or (x["Cuota IVA Repercutida"] or 0) < 0
            suma(("14", "15") if menos else POR_TIPO[x["Tipo de IVA"]], (x["Base Imponible"] or 0) * parte, (x["Cuota IVA Repercutida"] or 0) * parte)
            if x["Tipo de Recargo Eq."] is not None:  # la hoja de Hacienda no dice nada del recargo de lo que se cobra: se saca igual que su IVA
                suma(("25", "26") if menos else POR_RECARGO[x["Tipo de Recargo Eq."]], (x["Base Imponible"] or 0) * parte, (x["Cuota Recargo Eq."] or 0) * parte)
    for x in compras:
        clave, tipo = x["Clave de Operación"], x["Tipo de Factura"]
        base, cuota, deducible = x["Base Imponible"] or 0, x["Cuota IVA Soportado"] or 0, x["Cuota Deducible"] or 0
        if clave == "07" or _trimestre(x["Fecha Recepción"]) != t:
            continue
        if tipo == "SF":  # el ajuste de la prorrata definitiva
            m["44"] += deducible
            continue
        pasivo, menos = x["Inversión del Sujeto Pasivo"] == "S", tipo not in COMPRA or cuota < 0
        if cuota and (clave == "09" or pasivo):
            suma(("14", "15") if menos else ("12", "13") if pasivo else ("10", "11"), base, cuota)
        if clave == "02":
            m["42"] += deducible
        elif deducible:
            bien = x["Bien de Inversión"] == "S"
            suma(("40", "41") if menos else (("38", "39") if bien else ("36", "37")) if clave == "09" else (("34", "35") if bien else ("32", "33")) if tipo == "F5"
                 else ("30", "31") if bien else ("28", "29"), base, deducible)
    for parte, lineas in en_caja([x for x in compras if x["Clave de Operación"] == "07"]):
        for x in lineas:
            menos, bien = x["Tipo de Factura"] not in COMPRA or (x["Cuota Deducible"] or 0) < 0, x["Bien de Inversión"] == "S"
            if x["Cuota Deducible"]:
                suma(("40", "41") if menos else ("30", "31") if bien else ("28", "29"), (x["Base Imponible"] or 0) * parte, x["Cuota Deducible"] * parte)
    return {k: round(v, 2) for k, v in m.items() if round(v, 2)}


def del_130(fichero, t):
    m, trimestres = defaultdict(float), {f"{q}T" for q in range(1, t + 1)}
    for x in _filas(fichero, "INGRESOS"):
        if x["Tipo de Factura"] in ("F3", "DV", "AJ") or x["Autoliquidación Periodo"] not in trimestres:
            continue
        if x["Actividad Código"] == "A":
            m["01"] += x["Ingreso Computable"] or 0
            m["06"] += x["Importe Retenido del IRPF"] or 0
        elif x["Autoliquidación Periodo"] == f"{t}T":
            m["08"] += x["Ingreso Computable"] or 0
            m["10"] += x["Importe Retenido del IRPF"] or 0
    for x in _filas(fichero, "GASTOS"):
        if x["Tipo de Factura"] != "F3" and x["Autoliquidación Periodo"] in trimestres and x["Actividad Código"] == "A":
            m["02"] += x["Gasto Deducible"] or 0
    return {k: round(v, 2) for k, v in m.items() if round(v, 2)}


DEL_303 = [*(c for par in (*POR_TIPO.values(), *POR_RECARGO.values()) for c in par), "10", "11", "12", "13", "14", "15", "25", "26", *map(str, range(28, 43)),
           "44", "59", "60", "120", "122", "123"]


def comparar(b, año, p):
    """[(clave, lo del modelo, lo que sale de los libros, None)] de los cuatro trimestres. `p`: lo que da `cuentas.preparar` del 4.º."""
    from facturas.cuentas import ficheros

    _, hechos = ficheros(b, año, 4)
    c, d = (next((f for f in hechos if f.name[:5 + len(b.negocio["nif"])].endswith(letra)), None) for letra in "CD")
    sale, del_año = [], Counter()
    for t in range(1, 5):
        iva, irpf = p["modelos"][t - 1][:2]
        hay = {} if p["datos"]["simplificado"] else del_303(c, t)
        if p["datos"]["anual"]:  # una sola declaración: la de enero, con lo de los cuatro trimestres
            del_año.update(hay)
            hay = {k: round(v, 2) for k, v in del_año.items()}
        if not p["datos"]["simplificado"] and (t == 4 or not p["datos"]["anual"]):  # en el simplificado, el IVA sale de los módulos y no de las facturas
            quiere = {} if p["datos"]["sin_303"] else iva
            if p["datos"]["sin_303"]:  # lo comprado en la Unión o con inversión del sujeto pasivo va en su línea, pero se declara con el 309 (y la 123, con el 369)
                hay = {k: v for k, v in hay.items() if k not in ("10", "11", "12", "13", "14", "15", "59", "60", "120", "122", "123")}
            sale += [(f"libros.303.{t}T.{k}", round(quiere.get(k, 0), 2), hay.get(k, 0), None) for k in dict.fromkeys(DEL_303) if quiere.get(k) or hay.get(k)]
        if d and not p["datos"]["modulos"] and not p["datos"].get("sociedad"):
            hay = del_130(d, t)
            # lo que entró con los cuatro trimestres presentados es gasto del año: está en el libro y no en el 130
            tarde = sum(x["gasto"] for x in p["tardios"]) if t == 4 else 0
            quiere = {k: irpf.get(k, 0) for k in ("08", "10")} if irpf.agraria else {
                "01": irpf["01"], "02": irpf["02"] - irpf["dificil"] + tarde, "06": irpf["06"]}
            sale += [(f"libros.130.{t}T.{k}", round(v, 2), hay.get(k, 0), None) for k, v in quiere.items() if v or hay.get(k)]
    return sale
