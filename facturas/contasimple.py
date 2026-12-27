"""La «Exportación avanzada» de Contasimple (Facturación › Exportar), puesta como un libro de los que ya se leen (`importar`, `del_libro`).

Su Excel lleva cada factura en varias filas: «Cabecera», con los totales, la retención y la cuenta; una «Detalle» por concepto, con su tipo de IVA, y una «Cobro»
(o «Pago») por cada uno. Leído como un libro cualquiera salía mal sin que se notara: las cabeceras tienen fecha, número y base, y su IVA se perdía entero.
Las hojas son «Facturas Emitidas», «Facturas Recibidas», «Bienes Inversión» y «Gastos» (lo que se apunta sin factura, con el IVA dentro). Los porcentajes van en
tanto por uno y las fechas, a veces, con su hora. Cada factura lleva los datos de quien la da y los de quien la recibe, en ese orden y con los mismos títulos.

Sus libros registro (Facturación › Exportar › libros de registro) van en el formato de Hacienda y no pasan por aquí, salvo los del «formato antiguo», que aún se pueden
sacar (`_antiguos`): una línea por factura y tipo, con el IVA y la base que se deducen y no los de la factura.

Los títulos son los de una exportación de verdad de 2025 y los de las capturas de la ayuda de Contasimple; aquí no hay datos de nadie."""
import re

from .comprobar import TIPOS

_SUYOS = {"numreg", "numero", "fecha"}  # los títulos con que se reconoce una hoja suya, además del que dice de qué es
_ANTIGUOS = _SUYOS | {"baseimponibleimputable", "tipoimpuesto", "impuestoimputable"}
RECARGO = {21: 5.2, 10: 1.4, 5: .62, 4: .5}
SIN_NIF = "00000000X"  # el de «Clientes varios», a quien pone lo vendido sin saber a quién
# Cada columna de la hoja que sale: sus títulos, en dos filas como en el libro de Hacienda, y si es solo de las compras (en una de ventas no van: dirían que lo es)
COLUMNAS = {
    "fecha": ("Fecha expedición", "", False), "numero": ("Identificación de la factura", "Número factura", False), "nif": ("NIF", "", False), "nombre": ("Nombre", "", False),
    "base": ("Base imponible", "", False), "tipo": ("Tipo de IVA", "", False), "cuota": ("Cuota IVA", "", False), "recargo": ("Cuota recargo", "", False),
    "retencion": ("Importe retención", "", False), "calificacion": ("Calificación de la operación", "", False), "exenta": ("Operación exenta", "", False),
    "clase": ("Tipo de factura", "", False), "clave": ("Clave de operación", "", False), "cuenta": ("Cuenta", "", True), "deducible": ("Cuota deducible", "", True),
    "gasto": ("Gasto deducible", "", True), "isp": ("Inversión del sujeto pasivo", "", True), "ue": ("Intracomunitarias", "", True), "importacion": ("Importación", "", True),
    "suplido": ("Suplidos", "", True), "inversion": ("Bien de inversión", "", True), "cobrado_el": ("Cobro o pago", "Fecha", False), "cobrado": ("", "Importe", False),
    "medio": ("", "Medio", False), "estado": ("Estado", "", False)}
MEDIOS = (("transf", "01"), ("cheque", "02"), ("domicili", "05"), ("recibo", "05"))
TITULO, DEBAJO = 0, 1


def _titulos(cual, ventas):
    return [None if ventas and solo_compras else x[cual] or None for *x, solo_compras in COLUMNAS.values()]


def _fila(x):
    return [x.get(c) for c in COLUMNAS]


def traducir(hojas):
    """Las mismas hojas, con las que son de esa exportación en forma de libro. Cada factura queda en las filas que ocupaba, que son las que se dicen si algo no
    se entiende; lo apuntado sin factura, que en su Excel va aparte, detrás de las compras."""
    if any(_ANTIGUOS <= _nombres(fila) for _, filas in hojas for fila in filas):
        return [x for titulo, filas in hojas for x in _antiguos(titulo, filas)]
    sale, sueltos = [], []
    for titulo, filas in hojas:
        if (nueva := _hoja(titulo, filas)) and nueva[-1] and nueva[-1][[*COLUMNAS].index("clase")] == "SF":
            sueltos.append((titulo, nueva))
        else:
            sale.append((titulo, nueva or filas, bool(nueva)))
    for titulo, filas in sueltos:
        if compras := next((x for t, x, suya in sale if suya and _titulos(TITULO, False) in x and not t.lower().startswith("bien")), None):
            compras += filas[_empieza(filas):]
        else:
            sale.append((titulo, filas, True))
    suyas = [x for x in sale if x[2]]  # con alguna suya, lo que no lo es son otras cosas de su exportación: clientes, presupuestos, albaranes, amortizaciones…
    return [(titulo, filas) for titulo, filas, _ in suyas or sale]


def _nombres(fila):
    from .importar import _nombre

    return {_nombre(x) for x in fila}


def _antiguos(titulo, filas):
    """Los libros del IVA en su formato antiguo: cada uno en su hoja, o uno detrás de otro. En las compras dice la parte que se deduce («% Imputación») y, ya con ella, la base y el
    IVA: la factura es lo que sale al deshacerla. No dice de qué es cada gasto ni la parte que cuenta en la renta."""
    from .importar import _nombre

    empiezan = [i for i, fila in enumerate(filas) if _ANTIGUOS <= _nombres(fila)]
    sale = []
    for i, hasta in zip(empiezan, [*empiezan[1:], len(filas)]):
        col, encima = {}, " ".join(str(x) for fila in filas[max(0, i - 8):i] for x in fila if x not in (None, "")).lower()
        for j, n in enumerate(_nombre(x) for x in filas[i]):
            col.setdefault(n, []).append(j)
        ventas = "criteriodecaja" not in col
        de_inversion = "amortizaci" in encima[encima.rfind("libro de"):] or _nombre(titulo).startswith("bien")
        baja = i == 0  # los títulos van arriba, en dos filas, y cada factura en la suya
        nuevas = [_titulos(TITULO, ventas), _titulos(DEBAJO, ventas)] + [[]] * (hasta + baja - 2)
        for k, fila in enumerate(filas[i + 1:hasta], i + 1 + baja):
            if _v(fila, col, "fecha") in (None, "") or not (parte := _parte(_v(fila, col, "imputacion"))):
                continue  # el cuadro del final, con los totales; o algo que no se deduce nada: no dice de cuánto era
            operacion, base, cuota = _nombre(_v(fila, col, "tipooperacion")), _n(_v(fila, col, "baseimponibleimputable")), _n(_v(fila, col, "impuestoimputable"))
            nif, de = str(_v(fila, col, "nif") or "").strip(), str(_v(fila, col, "tipoimpuesto") or "")
            tipo = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*%?\s*(?:i\.?\s*v\.?\s*a\.?|i\.?\s*g\.?\s*i\.?\s*c\.?|i\.?\s*p\.?\s*s\.?\s*i\.?)?\s*", de, re.I)
            x = {"fecha": _v(fila, col, "fecha"), "numero": _v(fila, col, "numero"), "nif": "" if nif == SIN_NIF else nif, "nombre": _v(fila, col, "nombreorazonsocial"),
                 "base": round(base / parte, 2), "tipo": tipo[1] if tipo else de or 0, "cuota": round(cuota / parte, 2)} | _de_la_operacion(operacion, "", ventas)
            if not ventas:
                x |= {"deducible": cuota, "inversion": "S" * de_inversion, "clave": "07" * _nombre(_v(fila, col, "criteriodecaja")).startswith("s")}
            nuevas[k] = _fila(x)
        sale.append(("Facturas emitidas" if ventas else "Bienes de inversión" if de_inversion else "Facturas recibidas", nuevas))
    return sale or [(titulo, filas)]


def _de_la_operacion(operacion, cuenta, ventas):
    """Lo que dice su «Tipo operación». En lo vendido, por qué no lleva IVA: a la UE, mercancía (E5) o, si se vende como un servicio, no sujeta (N2)."""
    if not ventas:
        return {"isp": "S" * ("inversion" in operacion), "ue": "S" * ("intrac" in operacion)}
    causa = "N2" if "intrac" in operacion and cuenta.startswith("705") else "E5" if "intrac" in operacion else "E2" if "exporta" in operacion else \
        "S2" if "inversion" in operacion else "N1" if "nosujeta" in operacion else "E1" if "exenta" in operacion else ""
    return {"calificacion" if causa[:1] in ("N", "S") else "exenta": causa}


def _empieza(filas):
    """La fila en que empiezan los datos, detrás de las dos de títulos."""
    return filas.index(_titulos(DEBAJO, False)) + 1


def _hoja(titulo, filas):
    from .importar import _nombre

    if re.search("presupuest|albaran|proforma", _nombre(titulo)):  # van en filas como las facturas, y no lo son
        return None
    for i, fila in enumerate(filas[:10]):
        nombres = [_nombre(x) for x in fila]
        if _SUYOS <= {*nombres} and ({"baseimponible", "totalfactura"} <= {*nombres} or {"concepto", "importe", "imputable"} <= {*nombres}):
            break
    else:
        return None
    col = {}
    for j, n in enumerate(nombres):
        col.setdefault(n, []).append(j)
    ventas = "tipoingreso" in col
    empieza = max(i, 1)  # hacen falta dos filas de títulos
    cabecera = [[]] * (empieza - 1) + [_titulos(TITULO, ventas), _titulos(DEBAJO, ventas)]
    datos = filas[i + 1:]
    if "totalfactura" not in col:
        return cabecera + [x for x in (_gasto(fila, col) for fila in datos) if x]
    return cabecera + _facturas(datos, col, ventas, not ventas and _nombre(titulo).startswith("bien"))


def _v(fila, col, nombre, cual=0):
    j = col.get(nombre, [])
    return fila[j[cual]] if cual < len(j) and j[cual] < len(fila) else None


def _n(v):
    from .importar import _importe

    return _importe(v) or 0


def _vacia(fila):
    return not any(v not in (None, "") for v in fila) or str(fila[0] or "").strip().upper() == "TOTAL"


def _gasto(fila, col):
    """Lo apuntado sin factura. Su «Importe» lleva dentro el IVA, que sin factura no se deduce."""
    if _vacia(fila):
        return []
    importe, parte = _v(fila, col, "importe"), _parte(_v(fila, col, "imputable"))
    return _fila({"fecha": _v(fila, col, "fecha"), "numero": _v(fila, col, "numero"), "nif": _v(fila, col, "nif"), "base": importe, "clase": "SF", "cuenta": _v(fila, col, "tipogasto"),
                  "nombre": " ".join(dict.fromkeys(str(_v(fila, col, c) or "").strip() for c in ("concepto", "nombreorazonsocial"))).strip(),
                  "gasto": importe if parte == 1 else round(_n(importe) * parte, 2)})


def _parte(v):
    """Un tanto por uno; vacío, entero."""
    n = _n(v) if v not in (None, "") else 1
    return n / 100 if n > 1 else n


def _facturas(filas, col, ventas, de_inversion):
    """Una línea por factura y tipo de IVA, y otra por cada cobro o pago de las que van por el criterio de caja."""
    sale, suyas = [[]] * len(filas), []
    for j, fila in enumerate(filas):
        clase = str(_v(fila, col, "tipolinea") or "cabecera").strip().lower()
        if _vacia(fila):
            continue
        if clase == "cabecera" or not suyas:
            suyas.append((j, fila, [], []))
        elif clase == "detalle":
            suyas[-1][2].append(fila)
        else:
            suyas[-1][3].append(fila)
    detras = []
    for j, fila, detalles, cobros in suyas:
        for k, linea in enumerate(_lineas(fila, detalles, cobros, col, ventas, de_inversion)):
            if k <= len(detalles) + len(cobros):
                sale[j + k] = linea
            else:
                detras.append(linea)
    return sale + detras


def _por_tipos(fila, detalles, col):
    """{tipo de IVA: [base, cuota]}: de los conceptos o, si no se pidió el detalle, de las columnas «Total 21% IVA». Ahí falta la base de cada tipo: sale de su cuota,
    y lo que no llega a la de la factura no llevaba IVA."""
    base, por = _n(_v(fila, col, "baseimponible")), {}
    for d in detalles:
        tipo = _n(_v(d, col, "tipoiva"))
        x = por.setdefault(round(tipo * 100, 2) if abs(tipo) < 1 else tipo, [0, 0])
        x[0], x[1] = x[0] + _n(_v(d, col, "bitotallinea")), x[1] + _n(_v(d, col, "totalivalinea"))
    if not por:
        for nombre, js in col.items():
            if (m := re.fullmatch(r"total(\d+)iva", nombre)) and (cuota := _n(fila[js[0]] if js[0] < len(fila) else 0)):
                tipo = next((t for t in TIPOS if f"{t:g}".replace(".", "") == m[1]), 0)
                por[tipo] = [round(cuota * 100 / tipo, 2) if tipo else 0, cuota]
        falta = round(base - sum(b for b, _ in por.values()), 2)
        if por and abs(falta) <= max(.5, abs(base) * .001):  # lo que sobra o falta es del redondeo de las cuotas
            por[max(por, key=lambda t: abs(por[t][0]))][0] += falta
        elif falta or not por:
            por.setdefault(0, [0, 0])[0] += falta
    return {t: (round(b, 2), round(c, 2)) for t, (b, c) in por.items()}


def _lineas(fila, detalles, cobros, col, ventas, de_inversion):
    from .importar import _nombre

    def v(nombre, cual=0):
        return _v(fila, col, nombre, cual)

    otro = 1 if ventas else 0  # con quién es: en lo emitido, el segundo (quien la recibe); en lo recibido, el primero
    operacion, cuenta = _nombre(v("tipooperacion")), str(v("tipoingreso" if ventas else "tipogasto") or "").strip()
    nif = str(v("nif", otro) or "").strip()
    comun = {"fecha": v("fecha"), "numero": v("numero"), "nif": "" if nif == SIN_NIF else nif, "nombre": v("nombreorazonsocial", otro), "estado": v("estado")}
    comun |= _de_la_operacion(operacion, cuenta, ventas) | ({} if ventas else {"cuenta": cuenta, "inversion": "S" * de_inversion})
    caja = _nombre(v("criteriodecaja")).startswith("s")
    if caja:
        comun["clave"] = "07"
    gasto = _parte(v("imputacion"))
    del_iva = gasto if v("imputacionaiva") in (None, "") else _parte(v("imputacionaiva"))  # sin decir otra, la del gasto vale para las dos cosas
    lineas = [comun | {"base": base, "tipo": tipo, "cuota": cuota} | ({} if ventas else {"deducible": round(cuota * del_iva, 2), "gasto": round(base * gasto, 2)})
              for tipo, (base, cuota) in sorted(_por_tipos(fila, detalles, col).items(), reverse=True)]
    lineas[0]["retencion"] = abs(_n(v("totalret")))
    # lo que hay de más en el total no tiene su columna: el recargo de equivalencia, si es lo que suma, o lo que el proveedor ha pagado por el negocio
    if v("totalfactura") not in (None, "") and abs(resto := round(_n(v("totalfactura")) + _n(v("totalret")) - sum(x["base"] + x["cuota"] for x in lineas), 2)) > .02:
        recargos = [round(x["base"] * RECARGO.get(x["tipo"], 0) / 100, 2) for x in lineas]
        if abs(sum(recargos) - resto) < .05:
            for x, n in zip(lineas, recargos):
                x["recargo"] = n
        elif not ventas:
            lineas[0]["suplido"] = resto
    if "importacion" in operacion and not ventas:  # su IVA se paga en la aduana y es de otro documento, el DUA; lo del proveedor es solo su precio
        dua = next((fila[js[0]] for n, js in col.items() if n.startswith("numeroduah7") and js[0] < len(fila) and fila[js[0]]), None)
        lineas = [x | {"numero": dua or f"{comun['numero']} (aduana)", "clase": "F5", "gasto": 0, "importacion": x["base"]} for x in lineas if x["cuota"]] + [
            comun | {"base": sum(x["base"] for x in lineas), "tipo": 0, "cuota": 0, "gasto": sum(x["gasto"] for x in lineas)}]
    if caja:
        for c in cobros:
            medio = _nombre(_v(c, col, "metododepago")) + _nombre(_v(c, col, "tipodemetododepago"))
            lineas.append(comun | {"cobrado_el": _v(c, col, "fechapago"), "cobrado": _v(c, col, "importe"), "medio": next((m for trozo, m in MEDIOS if trozo in medio), "04")})
    return [_fila(x) for x in lineas]
