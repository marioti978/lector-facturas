"""El libro registro de bienes de inversión, en el formato de Hacienda (LSI.xlsx, hoja «BIENES-INVERSIÓN»; preguntas frecuentes de la AEAT,
«Libro registro de bienes de inversión del IVA y del IRPF»). Va en otra pestaña del fichero de cada impuesto (`libros.libros`):

- En el del IRPF, cada bien mientras se amortiza (arts. 4 a 8 de la Orden HAC/773/2019), con una línea por cada trimestre en que se amortiza,
  y su baja, con el día y la causa. Sus cuotas suman lo mismo que las amortizaciones del libro de gastos. En módulos, una línea por bien al
  acabar el año, con el coeficiente de su Orden. Una sociedad no lo lleva: lleva contabilidad.
- En el del IVA, solo los bienes de los que hay que regularizar lo que se dedujo al comprarlos (art. 65 del Reglamento del IVA), en el 4.º
  trimestre: la prorrata del año en que se empezaron a usar, la de este y lo que sale de la diferencia; del que se vende, su factura.

El de otro programa, en el mismo formato, se lee con `leer`, y `traer` pone sus bienes en «Año» con lo que ya llevaban amortizado."""

from datetime import date, timedelta

from . import bienes as inversiones
from .bienes import IDENTIFICADOR, amortizado, trimestre_de
from .importes import cantidad, coma, solo_codigo, solo_codigo_nif

BIENES = (
    ("Autoliquidación", "Ejercicio", "año"), ("", "Periodo", "periodo"), ("Actividad", "Código", "act"), ("", "Tipo", "act_tipo"),
    ("", "Grupo o Epígrafe del IAE", "iae"), ("Tipo de Bien", "", "clase"), ("Descripción del Bien", "Identificador", "identificador"), ("", "Literal", "literal"),
    ("Fecha Inicio Utilización", "", "inicio"), ("Valor Adquisición", "", "valor"), ("Valor Amortizable", "", "amortizable"),
    ("Método de Amortización", "", "metodo"), ("Porcentaje de Amortización", "", "porcentaje"), ("Amortización", "Acumulada al Inicio", "al_inicio"),
    ("", "Cuota Resultante", "amortiza"), ("", "Acumulada al final", "al_final"), ("", "Pendiente", "pendiente"), ("Fecha Expedición", "", "fecha"),
    ("Identificación Factura del Expedidor", "(Serie-Número)", "numero"), ("", "Número-Final", ""), ("Número Recepción", "", ""), ("Número Recepción Final", "", ""),
    ("NIF Expedidor", "Tipo", "nif_tipo"), ("", "Código País", "pais"), ("", "Identificación", "nif"), ("Nombre Expedidor", "", "nombre"),
    ("Año de Inicio Utilización", "Base Imponible", "base"), ("", "Tipo de IVA", "tipo"), ("", "Prorrata Definitiva", "prorrata_de"), ("", "Cuota Deducible", "deducible_de"),
    ("Regularización Anual", "Prorrata Definitiva", "prorrata"), ("", "Cuota Deducible", "deducible"), ("", "Cuota a Regularizar", "regulariza"),
    ("Baja del Bien", "Fecha", "baja"), ("", "Causa", "causa"), ("Identificación de la Factura de Transmisión del Bien", "Serie", ""), ("", "Número", "venta"),
    ("", "Número-Final", ""), ("Registro Acuerdo Facturación", "", ""), ("Referencia Externa", "", "externa"))
# Tipo de bien (nota 2 del diseño)
TIPOS = {"edificio": "12", "nave": "12", "maquinaria": "21", "vehiculo": "22", "informatica": "23", "mobiliario": "24", "utiles": "28"}


# Lo mismo al revés, para leer el de otro programa. Lo que aquí no tiene su clase (terrenos, barcos, ganado, patentes…) la elige una persona
CLASE = {"12": "edificio", "21": "maquinaria", "22": "vehiculo", "23": "informatica", "24": "mobiliario", "25": "mobiliario", "28": "utiles", "29": "mobiliario", "33": "informatica"}
_COLUMNAS = {"ejercicio": {"ejercicio"}, "periodo": {"periodo"}, "clase": {"tipodebien"}, "identificador": {"identificador"}, "literal": {"literal"},
             "inicio": {"fechainicioutilizacion"}, "valor": {"valoradquisicion"}, "amortizable": {"valoramortizable"}, "metodo": {"metododeamortizacion"},
             "porcentaje": {"porcentajedeamortizacion"}, "al_inicio": {"acumuladaalinicio"}, "al_final": {"acumuladaalfinal"}, "numero": {"serienumero"}, "nif": {"identificacion"},
             "baja": {"fecha"}, "causa": {"causa"}, "venta": {"numero"}, "externa": {"referenciaexterna"}}


def leer(fichero):
    """Los bienes del libro de otro programa, como se escriben en «Año» (`bienes.CAMPOS`), y con qué factura se compraron («compra»: su NIF y su número).
    De cada uno, lo de su última línea; lo que llevaba amortizado, solo si no es lo que sale aquí con su porcentaje (`_lo_que_llevaba`). Una lista vacía si
    no los trae."""
    from .importar import NoSeEntiende, _cabecera, _fecha, _hojas_de, _importe

    por = {}
    for _, filas in _hojas_de(fichero, "gastos"):
        try:
            empieza, col = _cabecera(filas, ("inicio", "valor", "clase"), _COLUMNAS)
        except NoSeEntiende:
            continue
        for fila in filas[empieza:]:
            x = {c: fila[i] if i < len(fila) else None for c, i in col.items()}
            inicio, valor = _fecha(x["inicio"]), _importe(x["valor"])
            if not inicio or not valor:  # en el del IVA solo está lo que se regulariza
                continue
            x |= {"inicio": inicio, "valor": valor, "hasta": _fin_de(x.get("ejercicio"), x.get("periodo"))}
            clave = str(x.get("externa") or "") or (str(x.get("literal") or x.get("identificador") or ""), inicio, valor)
            por.setdefault(clave, []).append(x)
    return [_como_se_escribe(sorted(xs, key=lambda x: x["hasta"] or date.min), _importe, _fecha) for xs in por.values()]


def _fin_de(ejercicio, periodo):
    """El último día del trimestre («3T»), del mes («09») o del año («0A») de una línea del libro."""
    año, p = str(ejercicio or "").split(".")[0], str(periodo or "").strip().upper()
    if not (año.isdigit() and len(año) == 4):
        return None
    mes = 12 if p in ("", "0A") else 3 * int(p[0]) if p[1:] == "T" and p[0] in "1234" else int(p) if p.isdigit() and 0 < int(p) < 13 else 0
    return date(int(año) + mes // 12, mes % 12 + 1, 1) - timedelta(days=1) if mes else None


def _como_se_escribe(xs, _importe, _fecha):
    x = xs[-1]

    def texto(c):
        v = x.get(c)
        return str(int(v) if isinstance(v, float) and v.is_integer() else "" if v is None else v).strip()

    vale, pct, metodo, causa = _importe(x.get("amortizable")) or x["valor"], _importe(x.get("porcentaje")) or 0, texto("metodo").zfill(2), texto("causa").zfill(2)
    pct = round(pct * 100, 2) if 0 < pct < 1 else pct  # una celda con formato de porcentaje guarda 0,12 por «12 %»
    del_libro, clase, baja = pct, CLASE.get(texto("clase"), ""), _fecha(x.get("baja"))
    if clase and not any(100 / t[clase][2] - .005 <= pct <= t[clase][1] for t in (inversiones.tabla(), inversiones.tabla(True))):
        pct = 0  # el de la Orden de módulos, por ejemplo: aquí lo pone el programa
    r = {c: "" for c in inversiones.CAMPOS} | {
        "nombre": texto("literal") or texto("identificador"), "clase": clase, "fecha": x["inicio"], "valor": coma(x["valor"]), "porcentaje": coma(pct) if pct else "",
        "afecto": coma(round(vale / x["valor"] * 100, 2)) if 0 < vale < x["valor"] else "100", "escaso": "1" if metodo == "06" and x["valor"] <= inversiones.ESCASO else "",
        "identificador": texto("identificador") if clase in IDENTIFICADOR else ""}
    if baja and causa != "01":  # «01» es que ya está amortizado del todo, no que se haya ido. El libro pone el primer día que ya no cuenta
        r |= {"baja": (date.fromisoformat(baja) - timedelta(days=1)).isoformat(), "motivo": causa if causa in inversiones.MOTIVOS else "99", "venta": texto("venta")}
    if not r["escaso"]:
        uso = vale / x["valor"]
        lineas = [(y["hasta"], round(n / uso, 2)) for y in xs if y["hasta"] and (n := _importe(y.get("al_final"))) is not None and str(y.get("al_final") or "").strip()]
        r |= _lo_que_llevaba(r, del_libro, lineas, xs[0], round((_importe(xs[0].get("al_inicio")) or 0) / uso, 2))
    return r | {"compra": (solo_codigo_nif(texto("nif")), solo_codigo(texto("numero")))}


def _lo_que_llevaba(r, pct, lineas, primera, al_inicio):
    """{"amortizado", "amortizado_el"} del bien `r` si lo que dice el libro (`lineas`: [(día, amortizado hasta ese día)]) no es lo que sale aquí con su porcentaje.
    Lo que llevaba el día antes de la primera línea, que es de donde sigue lo de este año; si esa línea trae también lo de los trimestres de antes, a 31 de
    diciembre; y si con ninguno se llega a lo del libro, lo que llevaba al acabar."""
    def se_aparta(dicho):
        """Cuánto se aparta de las líneas del libro el bien así escrito, con el porcentaje de allí; del todo, si no se puede leer."""
        leido = inversiones.leer([r | dicho])[0] or inversiones.leer([r | dicho], sociedad=True)[0]
        if not leido:
            return float("inf")
        return round(sum(abs(inversiones.acumulado(leido[0] | {"porcentaje": pct or leido[0]["porcentaje"]}, dia) - n) for dia, n in lineas), 0)

    if not lineas or se_aparta({}) <= .5 * len(lineas):
        return {}
    fin, inicio = primera["hasta"], date.fromisoformat(r["fecha"])
    p = str(primera.get("periodo") or "").strip().upper()
    antes = date(fin.year, fin.month - (3 if p[1:] == "T" else 1 if p.isdigit() and int(p) else 12) + 1, 1) - timedelta(days=1)
    dias = [(d, al_inicio) for d in dict.fromkeys((antes, date(fin.year - 1, 12, 31))) if al_inicio and d >= inicio] + [lineas[-1]]
    return min(({"amortizado": coma(min(n, cantidad(r["valor"]))), "amortizado_el": d.isoformat()} for d, n in dias), key=se_aparta)


def traer(b, lista):
    """Pone en «Año» los bienes de `leer` que no están (por el día y el valor, o el nombre y el valor), cada uno con su factura si está en la carpeta. Cuántos."""
    from secrets import token_hex

    from .cuentas import _turno

    facturas = {(solo_codigo_nif(f["datos"].get("nif_emisor")), solo_codigo(f["datos"].get("numero_factura"))): f["id"] for f in b.todas() if f["estado"] != "apartada"}
    with _turno, b.turno():
        ya = b.bienes
        estan = {(x[c], x["valor"]) for x in ya["lista"] for c in ("fecha", "nombre")}
        nuevos = [{k: v for k, v in x.items() if k != "compra" and (v or k in inversiones.CAMPOS)} | {"id": token_hex(4), "factura": facturas.get(x["compra"], "") if all(x["compra"]) else ""}
                  for x in lista if not {(x["fecha"], x["valor"]), (x["nombre"], x["valor"])} & estan]
        if nuevos:
            b.bienes = {"version": ya["version"] + 1, "lista": [*ya["lista"], *nuevos]}
    return len(nuevos)


def _compra(factura, tratos):
    """La factura con la que se compró, si está en la carpeta: {fecha, numero, nif, nif_tipo, pais, nombre}."""
    from .apuntes import trato_de
    from .libros import _comun

    if not factura:
        return {}
    d = factura["datos"]
    x = {"t": 1, "numero": d.get("numero_factura") or "", "nif": d.get("nif_emisor") or "", "nombre": d.get("emisor") or "", "fecha": d.get("fecha") or "",
         "base": 0, "tipo": 0, "cuota": 0, "retencion": 0, "pais": trato_de(d, tratos).get("pais") or ""}
    return {k: v for k, v in _comun(x, 0, "").items() if k in ("fecha", "numero", "nif", "nif_tipo", "pais", "nombre")}


def _baja(x, vendido):
    """Su baja: el primer día que ya no cuenta (nota 18 del diseño), por qué y la factura con la que se vendió, como está en el de expedidas."""
    return {"baja": (x["hasta"] + timedelta(days=1)).isoformat(), "causa": x["motivo"], "venta": vendido.get(x["id"], "")[:20]}


def lineas_irpf(p, año, t):
    """Las del libro del IRPF hasta ese trimestre, bien a bien: solo los trimestres en que se amortiza o se va."""
    from .modulos import con_su_tabla

    de_modulos = bool(p["actividad_modulos"])
    if p["datos"]["sociedad"] or de_modulos and t < 4:
        return []
    cuotas, vendido, facturas = {}, _vendido(p), {f["id"]: f for f in p["facturas"]}
    for x in [*p["gastos"], *(p["tardios"] if t == 4 else ())]:
        if x.get("bien"):
            clave = x["bien"], min(x["t"], 4)
            cuotas[clave] = round(cuotas.get(clave, 0) + x["gasto"], 2)
    sale = []
    for x in con_su_tabla(p["bienes"]) if de_modulos else p["bienes"]:
        va = amortizado(x, date(año - 1, 12, 31))  # lo que llevaba al empezar el año
        vale = round(x["valor"] * x["afecto"] / 100, 2)  # lo que se amortiza es la parte que se usa en el negocio
        se_va = x["hasta"] and x["hasta"].year == año and trimestre_de(x["hasta"])[1]
        fijo = {"clase": TIPOS[x["clase"]], "identificador": x["identificador"], "literal": x["nombre"], "inicio": x["desde"].isoformat(), "valor": x["valor"],
                "amortizable": vale, "metodo": "06" if x["escaso"] else "01", "porcentaje": "" if x["escaso"] else x["porcentaje"], "externa": x["id"],
                **_compra(facturas.get(x["factura"]), p["hoja"]["tratos"])}
        for periodo, q in (("0A", 4),) if de_modulos else ((f"{q}T", q) for q in range(1, t + 1)):
            cuota = round(amortizado(x, date(año, 12, 31)) - va, 2) if de_modulos else cuotas.get((x["id"], q), 0)
            de_baja = bool(se_va) if de_modulos else se_va == q
            if not cuota and not de_baja:
                continue
            fin = round(va + cuota, 2)
            sale.append(fijo | {"periodo": periodo, "al_inicio": va, "amortiza": cuota, "al_final": fin, "pendiente": round(vale - fin, 2)}
                        | (_baja(x, vendido) if de_baja else {}))
            va = fin
    return sale


def avisos(p, año):
    """[(gravedad, texto)] de lo que el del IRPF pide de cada bien (art. 4.3 de la Orden HAC/773/2019) y no está: con qué factura se compró, y la
    matrícula o la referencia catastral."""
    faltan, por_id = {}, {x["id"]: x for x in p["bienes"]}
    for x in {x["externa"]: x for x in lineas_irpf(p, año, 4)}.values():
        clase = por_id[x["externa"]]["clase"]
        if clase in IDENTIFICADOR and not x["identificador"]:
            faltan.setdefault(IDENTIFICADOR[clase], []).append(x["literal"])
        if not x.get("numero"):
            faltan.setdefault("la factura de compra", []).append(x["literal"])
    if not faltan:
        return []
    return [("ojo", "Al libro de bienes de inversión le falta: " + "; ".join(f"{que} de {', '.join(cuales)}" for que, cuales in faltan.items())
             + ". La matrícula y la referencia catastral se escriben con el bien, en «Año»; una factura de compra se encuentra sola si está en la "
             "carpeta con las demás (coinciden el día y el importe).")]


def _vendido(p):
    """{bien: número de la factura con la que se vendió} este año."""
    return {i: x["numero"] for x in reversed(p["ingresos"]) for i in x.get("vendido") or ()}


def lineas_iva(p, año, t):
    """Las del libro del IVA: lo que se regulariza al acabar el año (`prorrata`), con una línea por cada tipo de IVA de la compra (nota 10)."""
    if t < 4:
        return []
    por_id, vendido, facturas, sale = {x["id"]: x for x in p["bienes"]}, _vendido(p), {f["id"]: f for f in p["facturas"]}, []
    for r in p["bienes_iva"]:
        x, queda = por_id.get(r["bien"]) or {}, r["importe"]
        entero = sum(c for _, _, c in r["lineas"])
        for i, (base, tipo, cuota) in enumerate(r["lineas"], 1):
            suyo = round(queda, 2) if i == len(r["lineas"]) else round(r["importe"] * cuota / entero, 2)
            queda -= suyo
            sale.append({"periodo": "4T", "clase": TIPOS.get(x.get("clase"), "29"), "inicio": x["desde"].isoformat() if x else r["fecha"], "base": base, "tipo": tipo,
                         "prorrata_de": r["antes"], "deducible_de": round(cuota * r["antes"] / 100, 2), "prorrata": r["ahora"], "deducible": round(cuota * r["ahora"] / 100, 2),
                         "regulariza": suyo, "externa": r["factura_id"], **_compra(facturas.get(r["factura_id"]), p["hoja"]["tratos"]),
                         **({k: v for k, v in _baja(x, vendido).items() if k != "causa"} if x and x["hasta"] and x["hasta"].year == año else {})})
    return sale
