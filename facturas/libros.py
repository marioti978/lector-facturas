"""Los ficheros de un trimestre: los libros registro en el formato de Hacienda y un resumen para revisar.

El diseño es LSI.xlsx (ejercicio 2026, en la sede de la Agencia Tributaria): del 1 de enero al final del trimestre, y lo aceptan el
Pre303, el formulario del 130 y el validador público de libros. Van en dos ficheros, uno de IVA y otro de IRPF, porque en el que junta
los dos el validador rechaza los gastos que no llevan factura (nóminas, cuota de autónomo, amortizaciones)."""
import json
import re
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

from .aduana import es_dua
from .bienes import de_inversion
from .comprobar import CENTIMOS, COMPENSACIONES, DE_RECIBIDA, RETENCIONES, fecha_escrita
from .importes import coma, nif_extranjero, nif_valido, solo_codigo
from .importes import eur as _eur
from .trimestre import casilla_sin_iva
from .version import AVISO

# Columnas del diseño: (título, subtítulo, campo). El título vacío continúa el anterior
COMUNES = (("Autoliquidación", "Ejercicio", "año"), ("", "Periodo", "periodo"), ("Actividad", "Código", "act"), ("", "Tipo", "act_tipo"),
           ("", "Grupo o Epígrafe del IAE", "iae"), ("Tipo de Factura", "", "factura"))
EXPEDIDAS = COMUNES + (
    ("Concepto de Ingreso", "", "concepto"), ("Ingreso Computable", "", "ingreso"), ("Fecha Expedición", "", "fecha"), ("Fecha Operación", "", "operacion"),
    ("Identificación de la Factura", "Serie", ""), ("", "Número", "numero"), ("", "Número-Final", "hasta"), ("NIF Destinatario", "Tipo", "nif_tipo"),
    ("", "Código País", "pais"), ("", "Identificación", "nif"), ("Nombre Destinatario", "", "nombre"), ("Clave de Operación", "", "clave"),
    ("Calificación de la Operación", "", "calificacion"), ("Operación Exenta", "", "exenta"), ("Total Factura", "", "total"),
    ("Base Imponible", "", "base"), ("Tipo de IVA", "", "tipo"), ("Cuota IVA Repercutida", "", "cuota"), ("Tipo de Recargo Eq.", "", "rec_tipo"),
    ("Cuota Recargo Eq.", "", "recargo"), ("Cobro (Operación Criterio de Caja de IVA y/o artículo 7.2.1º de Reglamento del IRPF)", "Fecha", "pago_fecha"),
    ("", "Importe", "pago_importe"), ("", "Medio Utilizado", "pago_medio"), ("", "Identificación Medio Utilizado", ""), ("Tipo Retención del IRPF", "", "ret_tipo"),
    ("Importe Retenido del IRPF", "", "retencion"), ("Registro Acuerdo Facturación", "", ""), ("Inmueble", "Situación", ""),
    ("", "Referencia Catastral", ""), ("Referencia Externa", "", ""))
RECIBIDAS = COMUNES + (
    ("Concepto de Gasto", "", "concepto"), ("Gasto Deducible", "", "gasto"), ("Fecha Expedición", "", "fecha"), ("Fecha Operación", "", ""),
    ("Identificación Factura del Expedidor", "(Serie-Número)", "numero"), ("", "Número-Final", ""), ("Fecha Recepción", "", "recibida"),
    ("Número Recepción", "", "orden"), ("Número Recepción Final", "", ""), ("NIF Expedidor", "Tipo", "nif_tipo"), ("", "Código País", "pais"),
    ("", "Identificación", "nif"), ("Nombre Expedidor", "", "nombre"), ("Clave de Operación", "", "clave"), ("Bien de Inversión", "", "inversion"),
    ("Inversión del Sujeto Pasivo", "", "isp"), ("Deducible en Periodo Posterior", "", "posterior"), ("Periodo Deducción", "Ejercicio", ""),
    ("", "Periodo", ""), ("Total Factura", "", "total"), ("Base Imponible", "", "base"), ("Tipo de IVA", "", "tipo"),
    ("Cuota IVA Soportado", "", "cuota"), ("Cuota Deducible", "", "deducible"), ("Tipo de Recargo Eq.", "", "rec_tipo"),
    ("Cuota Recargo Eq.", "", "recargo"), ("Pago (Operación Criterio de Caja de IVA y/o artículo 7.2.1º de Reglamento del IRPF)", "Fecha", "pago_fecha"),
    ("", "Importe", "pago_importe"), ("", "Medio Utilizado", "pago_medio"), ("", "Identificación Medio Utilizado", ""), ("Tipo Retención del IRPF", "", "ret_tipo"),
    ("Importe Retenido del IRPF", "", "retencion"), ("Registro Acuerdo Facturación", "", ""), ("Inmueble", "Situación", ""),
    ("", "Referencia Catastral", ""), ("Referencia Externa", "", "externa"))
NUMEROS = {"ingreso", "gasto", "total", "base", "tipo", "cuota", "deducible", "ret_tipo", "retencion", "rec_tipo", "recargo", "pago_importe",
           # los del libro de bienes de inversión (`libro_bienes`)
           "valor", "amortizable", "porcentaje", "al_inicio", "amortiza", "al_final", "pendiente", "prorrata_de", "deducible_de", "prorrata", "regulariza"}
FECHAS = {"fecha", "operacion", "recibida", "pago_fecha", "inicio", "baja"}
CABECERA, SUAVE = PatternFill("solid", fgColor="24506B"), PatternFill("solid", fgColor="E8EEF2")


def letra(size=11, **k):
    """La letra de una celda que no lleva la de siempre: sin decir cuál es, cada programa pone la que quiere (LibreOffice, una con remates)."""
    return Font(name="Calibri", size=size, **k)


def para_imprimir(ws, apaisada=False, titulos=None):
    """En A4 y a lo ancho de una hoja: sin decirlo, cada columna que no cabe sale en otra página. `titulos`: las filas que se repiten arriba
    de cada una («1:1»). Los libros registro no pasan por aquí: son para el ordenador de Hacienda, y a lo ancho de una hoja no se leerían."""
    ws.page_setup.orientation = "landscape" if apaisada else "portrait"
    ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 9, 1, 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    if titulos:
        ws.print_title_rows = titulos


# Clave de operación de quien no presenta el 303 por su régimen: con la 01, lo que cobra y paga entraría en el 303 que Hacienda prepara con
# los libros (validaciones 5 y 6 del diseño LSI; pregunta frecuente «Nuevas claves de operación»)
CLAVE_DE_REGIMEN = {"recargo": "18", "agricola": "19"}


def _comun(x, año, iae, act="A03", regimen=""):
    pais = x.get("pais") or "ES"
    ue = nif_extranjero(x["nif"]) and not nif_valido(x["nif"]) and not x.get("particular")
    # 17: ventanilla única; 07: criterio de caja; 02: exportación
    # con inversión del sujeto pasivo (S2), siempre la 01 (validaciones del diseño)
    clave = "17" if x.get("oss") else "01" if x.get("causa") == "S2" else CLAVE_DE_REGIMEN.get(regimen) or (
        "07" if x.get("en_caja") else "02" if x.get("causa") in ("E2", "E3") else "01")
    return {"año": año, "periodo": f"{x['t']}T", "act": act[0], "act_tipo": act[1:], "iae": iae, "numero": x["numero"][:40], "nif": x["nif"],
            # de otro país: con su número de IVA de la Unión, «02»; con otro documento, «04» y el país
            "nif_tipo": "02" if ue else "04" if pais != "ES" and x["nif"] else "", "pais": {"EL": "GR"}.get(pais, pais) if pais != "ES" and x["nif"] and not ue else "",
            "nombre": x["nombre"][:40], "base": x.get("rebaja", x["base"]), "tipo": x["tipo"], "cuota": x["cuota"], "clave": clave,
            # la de una emitida otro día que el de la operación: las dos (art. 63.3 del Reglamento del IVA); el periodo es el de la operación
            "fecha": x.get("expedida") or x["fecha"], "operacion": x["fecha"] if x.get("expedida") else "",
            # a quien cobra la compensación del régimen agrario se le retiene del precio y de ella (consulta V1293-21 de la DGT)
            "retencion": x["retencion"] or "", "ret_tipo": x.get("ret_tipo") or (round(x["retencion"] / abs(x["base"] + (x["cuota"] if x["tipo"] in COMPENSACIONES else 0)) * 100, 2)
                                                                                if x["retencion"] and x["base"] else "")}


def expedida(x, año, iae, act="A03", regimen=""):
    """`regimen`: «recargo» o «agricola», el de IVA de quien vende. Sin NIF ni número, la línea es un resumen de ventas (F4), no un tique:
    con «F2», el validador de la AEAT suma todas las que no llevan número y no admite que pasen de 3.000 €."""
    total = round(x["base"] + x["cuota"] + (x.get("recargo") or 0), 2)
    tipo = ("F4" if x["hasta"] or not x["numero"] or abs(total) > 3000 else "F2") if not x["nif"] else "F1"
    if x["base"] < 0:
        tipo = "R4" if x["nif"] else "R5"
    tipo = x.get("solo_iva") or x.get("tipo_factura") or tipo  # la de lo que no se ha cobrado (`impagos`): R2 o R3, con la base que se rebaja y el total de la factura. La de aquí, como en su registro
    if x.get("que_es"):  # una subvención o una indemnización: sin factura, y solo en el libro del IRPF
        return _comun(x, año, iae, act, regimen) | {"factura": "SF", "concepto": x["que_es"], "ingreso": x["ingreso"], "numero": x["numero"][:20], "total": total}
    causa = x.get("causa") or ("E6" if regimen == "agricola" else "E1")  # en agricultura, lo vendido sin compensación no es del art. 20
    fuera = causa[:1] in ("N", "S")  # no sujeta (N1, N2) o con inversión del sujeto pasivo (S2): su calificación; lo demás sin IVA está exento
    return _comun(x, año, iae, act, regimen) | {
        "factura": tipo, "concepto": "I01", "ingreso": x["ingreso"], "nombre": x["nombre"][:40] if x["nif"] else "VENTAS A CONSUMIDOR FINAL",
        "numero": x["numero"][:20], "hasta": x["hasta"][:20], "calificacion": "S1" if x["tipo"] else causa if fuera else "",
        "exenta": "" if x["tipo"] or fuera else causa, "total": total, **({"vendido": True} if x.get("vendido") else {}),
        **({"recargo": x["recargo"], "rec_tipo": x["recargo_tipo"]} if x.get("recargo") else {})}


def recibida(x, año, iae, orden, act="A03", regimen=""):
    """Lo que tiene inversión del sujeto pasivo va con una «S» en su columna y su clave de siempre; lo de otro país de la UE, con la clave
    09 y sin ella (validaciones del diseño). El total es el de la factura, que en las dos no lleva el IVA."""
    comunitaria = x.get("clave") == "09"
    r = _comun(x, año, iae, act, regimen) | {
        "factura": "SF" if x.get("sin_factura") else x.get("solo_iva") or DE_RECIBIDA[bool(x.get("simplificada")), x["base"] < 0], "concepto": x["concepto"] if x["gasto"] else "",
        "gasto": x["gasto"] if x["concepto"] else "", "recibida": x["recibida"], "orden": str(orden), "deducible": x["deducible"],
        "inversion": "S" if de_inversion(x) else "N", "isp": "S" if x.get("clave") == "ISP" else "N", "posterior": "N", "externa": x.get("id", ""),
        "total": x["base"] if x.get("clave") else round(x["base"] + x["cuota"] + (x.get("recargo") or 0), 2)}
    if comunitaria:
        r["clave"] = "09"
    if x.get("agraria"):  # el recibo de una compra a un agricultor (validación 7 del diseño y preguntas frecuentes de la AEAT)
        r |= {"clave": "02", "factura": "F6"}
    if x.get("dua"):  # el documento de una importación: de gasto, solo el arancel (preguntas frecuentes de la AEAT, «¿Cómo se registra una Importación…?»)
        r |= {"factura": "F5", "clave": "01", "coste": x["arancel"]}  # con «F5», el diseño no admite la 18 del recargo ni la 19 del campo
    if x.get("importado"):  # la de lo que se importó: solo en el libro del IRPF y sin IVA, que es el del DUA. Esas preguntas dicen que sin base, pero
        # el validador de la AEAT no admite un gasto mayor que la base (comprobado el 22-dic-2026)
        r |= dict.fromkeys(("tipo", "cuota", "deducible", "total"), "") | {"factura": "F6", "solo_irpf": True}
    if x.get("recargo"):
        r |= {"recargo": x["recargo"], "rec_tipo": round(x["recargo"] / x["base"] * 100, 2) if x["base"] else ""}
    return r


def sin_formulas(wb):
    """Ninguna casilla de un libro del programa es una fórmula. Lo que empieza por «=» es un texto que venía así (el nombre o el número
    que trae la factura de un proveedor, el concepto de un cargo del banco) y se guardaba como fórmula: al abrir el libro, se calculaba."""
    for ws in wb.worksheets:
        for fila in ws.iter_rows():
            for c in fila:
                if c.data_type == "f":
                    c.data_type = "s"
    return wb


def limpia(valores):
    """Una fila para `ws.append`: los textos, sin los caracteres de control que un Excel no admite. Vienen en el nombre o el concepto de
    un PDF y no se ven; con uno, el libro entero se quedaba sin hacer."""
    return [ILLEGAL_CHARACTERS_RE.sub(" ", v) if isinstance(v, str) else v for v in valores]


def _hoja(wb, nombre, columnas, filas):
    ws = wb.create_sheet(nombre)
    ws.append([a or None for a, _, _ in columnas])
    ws.append([b or None for _, b, _ in columnas])
    i = 0
    while i < len(columnas):
        j = i + 1
        while j < len(columnas) and not columnas[j][0]:
            j += 1
        if j - i > 1:
            ws.merge_cells(start_row=1, end_row=1, start_column=i + 1, end_column=j)
        elif not columnas[i][1]:
            ws.merge_cells(start_row=1, end_row=2, start_column=i + 1, end_column=i + 1)
        i = j
    for f in filas:
        ws.append(limpia(_valor(f.get(c), c) for _, _, c in columnas))
        for c, (_, _, campo) in zip(ws[ws.max_row], columnas):
            if campo in NUMEROS:
                c.number_format = "0.00"
            elif campo in FECHAS:
                c.number_format = "dd/mm/yyyy"
            elif c.value is not None and campo != "año":
                c.number_format = "@"
    for i, (_, sub, campo) in enumerate(columnas, 1):
        ws.column_dimensions[get_column_letter(i)].width = 34 if campo in ("nombre", "literal") else 18 if campo in ("numero", "nif", "identificador") else 12
        for r in (1, 2):
            ws.cell(r, i).font, ws.cell(r, i).fill = letra(bold=True, color="FFFFFF"), CABECERA
            ws.cell(r, i).alignment = Alignment(wrap_text=True, horizontal="center", vertical="center")
    ws.row_dimensions[1].height, ws.row_dimensions[2].height = 48, 32
    ws.freeze_panes = "A3"


def _valor(v, campo):
    if v in (None, ""):
        return None
    if campo in FECHAS:
        return date.fromisoformat(v)
    return v


# Lo que cada impuesto deja en blanco (validaciones 12 y 14 del diseño)
DE_IRPF = {"concepto", "ingreso", "gasto", "retencion", "ret_tipo"}
# Lo que en una línea de cobro o pago (criterio de caja) no se repite: los importes van una sola vez, en las líneas de la factura
DE_LA_FACTURA = {"ingreso", "gasto", "total", "base", "tipo", "cuota", "deducible", "ret_tipo", "retencion", "rec_tipo", "recargo"}
DE_IVA = {"recibida", "clave", "inversion", "isp", "posterior", "calificacion", "exenta"}


EPIGRAFES = json.loads((Path(__file__).parent / "datos" / "epigrafes.json").read_text(encoding="utf-8"))


def actividad(epigrafe, elegida=""):
    """(código y tipo de actividad de los libros, aviso o None). Sale de la tabla de epígrafes de la AEAT; si el número es de varias
    actividades (el 011 es ganadería, biólogos y directores de cine), hay que elegirla."""
    from .apuntes import ACTIVIDADES

    opciones = EPIGRAFES.get(epigrafe, [])
    nombres = "; ".join(f"{ACTIVIDADES.get(c, c).lower()}: {n}" for c, n in opciones)
    if elegida:
        if opciones and elegida not in {c for c, _ in opciones}:
            return elegida, ("ojo", f"El epígrafe {epigrafe} no es de una actividad «{ACTIVIDADES[elegida].lower()}» en la tabla de Hacienda ({nombres}): "
                                    "mira el tipo de actividad en «Datos del año».")
        return elegida, None
    if len(opciones) == 1:
        return opciones[0][0], None
    if opciones:
        return "A03", ("antes", f"El epígrafe {epigrafe} es de varias actividades ({nombres}): elige cuál en «Datos del año», «Tipo de actividad». "
                                "Mientras, los libros la toman como empresarial.")
    from .epigrafes import a_medias, escrito

    if suyos := a_medias(epigrafe):
        return "A03", ("revisa", f"Al epígrafe {epigrafe} le falta la última cifra: {suyos}. Escríbelo entero en «Datos del año». Mientras, los libros lo toman como actividad empresarial (A03).")
    return "A03", ("revisa", f"El epígrafe {escrito(epigrafe)} no está en la tabla de Hacienda: míralo en el alta (modelo 036 o 037). Mientras, los libros lo toman como actividad empresarial (A03). Si es "
                             "profesional, elígelo en «Datos del año», «Tipo de actividad».")


def _con_su_iva(filas, campo, concepto):
    """El IVA que es gasto porque no se deduce (`campo` «gasto», concepto G25) o ingreso porque no se declara (recargo de equivalencia, o la
    compensación en agricultura: «ingreso», I05) va en el libro del IRPF en una segunda línea del mismo asiento: en cada línea el gasto o el
    ingreso no puede pasar de la base (validaciones 9 y 13 del diseño; pregunta frecuente «¿Cómo se registra un gasto de un obligado
    tributario acogido al régimen especial de recargo de equivalencia…?»). De ahí salen las casillas 0205 y 0176 de la renta."""
    sale = []
    for x in filas:
        n, base = x[campo], x.get("coste", x["base"])  # de un DUA, su arancel: la base es la mercancía, que ya es gasto con su factura
        if not isinstance(n, (int, float)) or not isinstance(base, (int, float)) or abs(n) <= abs(base) + 0.005 or base * n < 0:
            sale.append(x)
            continue
        sale += [x | {campo: base}] if base else []  # sin arancel, un DUA solo trae el IVA
        sale.append({k: v for k, v in x.items() if k not in ("base", "tipo", "cuota", "deducible", "rec_tipo", "recargo", "retencion", "ret_tipo", "total")}
                    | {"concepto": concepto, campo: round(n - base, 2)})
    return sale


def _ajuste(nombre, n, año, iae, act, orden):
    """La línea de lo que la prorrata definitiva cambia al acabar el año (validación 2 del diseño de recibidas): `n`, lo que se deduce de más
    (o de menos, en negativo), que deja de ser gasto (o pasa a serlo)."""
    return {"año": año, "periodo": "4T", "act": act[0], "act_tipo": act[1:], "iae": iae, "factura": "SF", "nombre": nombre, "numero": "", "nif": "",
            "fecha": f"{año}-12-31", "recibida": f"{año}-12-31", "orden": str(orden), "concepto": "G25", "gasto": -n, "deducible": n, "clave": "01",
            "inversion": "N", "isp": "N", "posterior": "N"}


def nombre_de(año, negocio, letra):
    """El nombre que tiene que llevar el libro para importarlo en la AEAT: ejercicio, NIF, «C» (IVA) o «D» (IRPF) y el nombre."""
    nombre = re.sub(r"[^\w .-]", "", negocio["nombre"]).strip()
    return f"{año}{negocio['nif']}{letra}{nombre}.xlsx"


def libros(carpeta, negocio, año, t, ingresos, gastos, iae, act="A03", caja=None, tardios=(), regimen="", regularizacion=None, bienes=((), ())):
    """Escribe los libros registro y devuelve los dos ficheros. Los nombres también los fija Hacienda. `caja` (de `caja.preparar`): en el
    libro del IVA, las facturas en criterio de caja llevan la clave 07 y una línea por cada cobro o pago hasta el final del trimestre.
    `tardios` (de `cuentas.preparar`): los gastos del año que entraron con sus cuatro trimestres ya presentados; la renta los cuenta y
    van en el libro del IRPF, en el 4.º. En el del IVA van en el año en que se deducen, sin gasto (`tardias`). `regimen`: «recargo» o
    «agricola» (`CLAVE_DE_REGIMEN`): el IVA o la compensación que cobra es también ingreso, como en el 130. `regularizacion`: la de la
    prorrata, en el 4.º (la 44 del 303, en los dos libros; la 43, la de los bienes de inversión, solo en el del IRPF: en el diseño no está).
    `bienes`: las líneas del libro de bienes de inversión del IVA y las del de IRPF (`libro_bienes`): si las hay, en otra pestaña."""
    from .libro_bienes import BIENES

    if regimen:
        from .apuntes import con_su_iva

        ingresos = con_su_iva(ingresos)
    ventas = [expedida(x, año, iae, act, regimen) for x in ingresos if x["t"] <= t]
    facturas, sin_factura, ordenes = [], [], {}
    titular = {"nif": negocio["nif"], "nombre": negocio["nombre"]}  # quien importa: es «el proveedor» de su DUA
    gastos, tardios = ([x | titular if x.get("dua") else x for x in v] for v in (gastos, tardios))
    bienes = tuple([x | titular if es_dua(x.get("numero")) else x for x in v] for v in bienes)
    for x in (x for x in gastos if x["t"] <= t):
        if x.get("sin_factura"):
            sin_factura.append(recibida(x, año, iae, len(sin_factura) + 1, act, regimen))
        else:
            facturas.append(recibida(x, año, iae, ordenes.setdefault(x["id"], len(ordenes) + 1), act, regimen))
    ventas_iva, facturas_iva = _con_cobros([x for x in ventas if x["factura"] != "SF"], [x for x in facturas if not x.get("solo_irpf")], ordenes, caja, año, t, iae, act)
    for x in (x | {"t": 4} for x in (tardios if t == 4 else ())):
        if x.get("sin_factura"):
            sin_factura.append(recibida(x, año, iae, len(sin_factura) + 1, act, regimen))
        else:
            facturas = [*facturas, recibida(x, año, iae, ordenes.setdefault(x["id"], len(ordenes) + 1), act, regimen)]
    for nombre, n in (("AJUSTE PRORRATA DEFINITIVA", (regularizacion or {}).get("44")),
                      ("REGULARIZACION DE BIENES DE INVERSION", (regularizacion or {}).get("43"))) if t == 4 else ():
        if n:
            sin_factura.append(_ajuste(nombre, n, año, iae, act, len(sin_factura) + 1))
            if nombre.startswith("AJUSTE"):
                facturas_iva = [*facturas_iva, _ajuste(nombre, n, año, iae, act, 1)]
    sale = []
    for letra, hojas, fuera in (
            ("C", (("EXPEDIDAS", EXPEDIDAS, ventas_iva), ("RECIBIDAS", RECIBIDAS, facturas_iva)), DE_IRPF),
            # la venta de un bien no es ingreso de la actividad, y la que solo recupera el IVA de lo no cobrado no cambia lo vendido
            ("D", (("INGRESOS", EXPEDIDAS, _con_su_iva([x for x in ventas if not x.get("vendido") and x["factura"] not in ("R2", "R3")], "ingreso", "I05")),
                   ("GASTOS", RECIBIDAS, _con_su_iva([x for x in facturas if x["concepto"]], "gasto", "G25") + sin_factura)), DE_IVA)):
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for nombre, columnas, filas in hojas:
            _hoja(wb, nombre, columnas, [{k: v for k, v in x.items() if k not in fuera} for x in filas])
        if suyos := bienes[letra == "D"]:
            _hoja(wb, "BIENES-INVERSIÓN", BIENES, [{"año": año, "act": act[0], "act_tipo": act[1:], "iae": iae} | x for x in suyos])
        sale.append(carpeta / nombre_de(año, negocio, letra))
        sin_formulas(wb).save(sale[-1])
    return sale


def _con_cobros(ventas, facturas, ordenes, caja, año, t, iae, act):
    """Los libros del IVA con el criterio de caja (validaciones 7, 11 y 31 del diseño LSI): las líneas de cada factura en criterio de caja,
    con la clave 07, y una línea por cobro o pago con su fecha, importe y medio en el periodo de esa fecha. Una factura del año anterior
    entra entera, con sus cobros, si alguno es de este año (el ejemplo de la validación 12).

    El pago de una compra hecho antes de tener la factura va con el día en que la factura entra, que es cuando se deduce
    (`caja.preparar`): el validador de la AEAT no admite una línea de pago con otro ejercicio que el del libro ni con un periodo que no
    sea el de su fecha (comprobado el 22-dic-2026), y con la fecha de verdad el libro y el 303 dirían cosas distintas."""
    if not caja:
        return ventas, facturas
    fin = f"{año}-{3 * t:02d}-31"
    ventas, facturas = list(ventas), list(facturas)
    for g in sorted(caja["grupos"].values(), key=lambda g: (g["fecha"], g["nombre"])):
        llega = "" if g["venta"] else g["lineas"][0].get("recibida") or ""
        cobros = [c for c in ((max(f, llega), n, m) for f, n, m in g.get("cobros", [])) if c[0] <= fin]
        if g["este"] and g["lineas"][0]["t"] > t or not g["este"] and not any(c[0][:4] == str(año) for c in cobros):
            continue
        orden = ordenes.setdefault(g.get("id"), len(ordenes) + 1) if not g["venta"] else None
        lineas = [] if g["este"] else [expedida(x, int(x["fecha"][:4]), iae, act) if g["venta"] else recibida(x, int(x["recibida"][:4]), iae, orden, act)
                                       for x in g["lineas"]]
        primera = lineas[0] if lineas else (expedida(g["lineas"][0], año, iae, act) if g["venta"] else recibida(g["lineas"][0], año, iae, orden, act))
        # de un tique (F2) o su rectificativa (R5), con la cuota a cero: sin ella, el validador de la AEAT falla y no da por bueno el libro
        tique = {"cuota": 0} if primera["factura"] in ("F2", "R5") else {}
        cobro = [{k: v for k, v in primera.items() if k not in DE_LA_FACTURA} | tique
                 | {"año": int(f[:4]), "periodo": f"{(int(f[5:7]) - 1) // 3 + 1}T", "clave": "07", "pago_fecha": f, "pago_importe": n, "pago_medio": m}
                 for f, n, m in cobros]
        (ventas if g["venta"] else facturas).extend(lineas + cobro)
    return ventas, facturas


# ---------------------------------------------------------------- lo que no cuadra

COMIDA_AL_DIA = 26.67  # sin dormir fuera y en España (art. 9.A.3.a.2.º del Reglamento del IRPF)
# Lo que se retiene: `RETENCIONES` y, si el dinero es de Ceuta o Melilla, el 60 % menos del 15, del 7 y del 19 % (arts. 95.1, 100 y 101 del Reglamento del IRPF)
TANTOS_RETENIDOS = (*RETENCIONES, 6, 2.8, 7.6)
FINANCIERA = re.compile(r"(?i)\bbanc|bank|caixa\b|\bcaja\b|kutxa|financ|cr[eé]dito|recuperaci[oó]n de activos|pr[eé]stamo|leasing")
SEGURO = re.compile(r"(?i)segur|p[oó]liza")


def avisos(año, t, facturas, ingresos, gastos, datos, dificil=0, errores=(), sin_130=False):
    """(gravedad, texto): «antes» hay que mirarlo antes de presentar; «ojo» conviene saberlo. `sin_130`: no hay que presentar el 130."""
    a, del_año = [], [f for f in facturas if (f["datos"].get("fecha") or "")[:4] in ("", str(año))]
    fin = f"{año}-{3 * t:02d}-31"
    pendientes = [f for f in del_año if f["estado"] == "revisar" and (f["datos"].get("fecha") or "") <= fin]
    if pendientes:
        a.append(("antes", f"Facturas sin revisar, que no están en las cuentas ({len(pendientes)}): " + _lista(f["fichero"] for f in pendientes)))
    buenas = [f for f in facturas if f["estado"] in ("sola", "aprobada")]
    sin_fecha = [f["fichero"] for f in buenas if not f["datos"].get("fecha")]
    if sin_fecha:
        a.append(("antes", f"Facturas aprobadas sin fecha, que no están en ningún trimestre ({len(sin_fecha)}): " + _lista(sin_fecha)))
    del_trimestre = {x["id"] for x in gastos if x["t"] == t and "id" in x}
    if distintas := [f"{f['datos']['emisor']} {f['datos']['numero_factura']}".strip() for f in buenas if f.get("no_cuadra") and f["id"] in del_trimestre]:
        a.append(("revisa", f"El documento de {'una compra' if len(distintas) == 1 else 'unas compras'} no dice el mismo total que el libro del otro programa ({len(distintas)}): {_lista(distintas)}. "
                            "Cuentan con el del libro. Ábrelas en «Facturas», mira el papel y apruébalas con el que sea."))
    conceptos = {x["id"]: x["concepto"] for x in gastos if x["t"] == t and "id" in x and not x.get("de_antes")}
    declaradas = {x["id"] for x in gastos if x.get("clave") and "id" in x}  # sin IVA porque lo declara quien compra: ese sí se deduce
    sin_iva = [f["fichero"] for f in buenas if f["id"] in conceptos and not f["datos"]["iva"] and not f["datos"].get("tique") and f["id"] not in declaradas]
    financieras = [f["fichero"] for f in buenas if f["fichero"] in sin_iva and conceptos.get(f["id"]) not in ("G20", "G24")
                   and (conceptos.get(f["id"]) == "G23" or FINANCIERA.search(f"{f['datos']['emisor']} {f['fichero']}") and not SEGURO.search(f["fichero"]))]
    if financieras:
        a.append(("antes", f"Recibos de un banco o una financiera ({len(financieras)}): {_lista(financieras)}. Si son cuotas de un préstamo, "
                  "solo son gasto los intereses: escribe en «Gasto %» la parte de intereses, o apártalos y apunta los intereses en «Gastos sin factura»."))
        sin_iva = [x for x in sin_iva if x not in financieras]
    if sin_iva:
        a.append(("antes", f"Facturas aprobadas sin desglose de IVA, de las que no se deduce nada ({len(sin_iva)}): {_lista(sin_iva)}. Si es un tique, ábrela y márcalo: cuenta como gasto, y no hace falta más. Si es una "
                  "factura, pide que te la hagan con el IVA aparte."))
    for q in sorted({e["t"] for e in errores if e["grave"] and 0 < e["t"] <= t}):
        a.append(("antes", f"Hay líneas del {q}T con algo mal escrito y no están en las cuentas."))
    de_quienes = [e for e in errores if e.get("lista") == "participes"]
    if any(not e["t"] and e not in de_quienes for e in errores):
        a.append(("antes", "Hay algo mal escrito en «Tipo de gasto de cada proveedor» o en «Datos del año» (está señalado en su casilla)."))
    if any(e["campo"] not in ("nif", "parte") for e in de_quienes):  # lo del NIF y lo de las partes lo dice `atribucion.avisos`
        a.append(("antes", "Hay una fecha o un importe mal escrito en «Datos del año», en «Quiénes la forman»: hasta corregirlo no cuenta."))
    # con las de otro año que entran en este trimestre (`tardias`): de esas aquí solo cuentan la base y la cuota
    todos_mios = [x for x in gastos if x["t"] == t]
    mios = [x for x in todos_mios if not x.get("de_antes")]
    ventas = [x for x in ingresos if x["t"] == t]
    if (raras := sorted({x["de"] for x in todos_mios if x.get("raro")})) and not datos.get("sin_303"):
        a.append(("antes", f"Facturas con un tipo de IVA que no es de aquí ({len(raras)}): {_lista(raras)}. Si es IGIC o IVA de otro país, no se "
                  "deduce: pon «IVA %» a 0 en el tipo de gasto de ese proveedor. Si está mal leída, corrígela en «Facturas». Tal como está, el "
                  "303 la deduce y el resumen del año no tiene casilla para ella."))
    if no_pagadas := [x for x in todos_mios if x.get("solo_iva")]:
        quitan = -sum(x["deducible"] for x in no_pagadas if not x.get("en_caja"))  # en el criterio de caja no se había deducido
        deben = -sum(x["cuota"] - x["deducible"] for x in no_pagadas)
        a.append(("antes", f"Un proveedor ha recuperado el IVA de lo que no se le ha pagado ({_lista({_quien(x) for x in no_pagadas})}). "
                  + (f"Se restan {_eur(quitan)} de lo que se deduce en este trimestre. " if quitan > 0 else "")
                  + (f"Los {_eur(deben)} que no se dedujeron se le deben a Hacienda (art. 80.Cinco.5.ª de la Ley del IVA): van en la casilla 76 del 303, que "
                     "aquí no se rellena. " if deben > .005 else "")
                  + "Comunícaselo a Hacienda con el modelo 952 antes de que acabe el plazo del IVA de este trimestre (art. 24.2.b del Reglamento del IVA)."))
    if recuperadas := [x for x in ventas if x.get("solo_iva")]:
        a.append(("ojo", f"Este trimestre recuperas {_eur(-sum(x['cuota'] + (x.get('recargo') or 0) for x in recuperadas))} de IVA de facturas que no te han pagado "
                  f"({_lista({x['numero'] or x['nombre'] for x in recuperadas})}): la venta sigue contando. Hay que comunicárselo a Hacienda con el modelo 952 en el mes "
                  "siguiente a cada factura rectificativa (art. 24.2.a del Reglamento del IVA)."))
    if (tiques := sorted({x["de"] for x in mios if x.get("tique")})) and not datos.get("sin_303"):  # quien no presenta el 303 no deduce el de ninguna
        suyo = sum(x["cuota"] for x in mios if x.get("tique"))
        a.append(("ojo", f"Tiques sin tu NIF o sin el IVA aparte ({len(tiques)}): {_lista(tiques)}. Cuentan como gasto, y su IVA{f' ({_eur(suyo)})' if suyo else ''} no se deduce: hace falta una factura, o un tique que "
                  "lleve tu NIF, tu domicilio y el IVA aparte (arts. 97.Uno de la Ley del IVA y 7.2 del Reglamento de facturación)."))
    if ajenas := sorted({x["de"] for x in mios if x.get("ajeno")}):
        a.append(("ojo", f"Facturas de proveedores de otros países con su IVA ({len(ajenas)}): {_lista(ajenas)}. Ese IVA no se deduce en el 303 "
                  "(se le pide a ese país, modelo 360): aquí todo lo pagado cuenta como gasto."))
    if de_aqui := sorted({x["de"] for x in mios if x["deducible"] and not x.get("clave") and not x.get("dua") and nif_extranjero(x["nif"]) and not nif_valido(x["nif"])}):
        a.append(("ojo", f"Facturas con el IVA de aquí y el NIF de otro país ({len(de_aqui)}): {_lista(de_aqui)}. Se deducen, pero con el NIF español de quien vende, "
                  "que tiene que estar en la factura (art. 6.1.d del Reglamento de facturación): ponlo en «Facturas» o, si no lo lleva, pide una que lo lleve."))
    if not ventas and not any(e["lista"] == "ingresos" and e["t"] == t for e in errores):
        md = datos["md"] if datos.get("modulos") else {}
        if md and not md.get("sin_datos_base"):  # en módulos solo cuenta lo que hayan retenido
            from .limites import _redondo, topes
            from .modulos import parte

            tope = topes(año + 1)
            if parte(año, t, md) and (not md.get("temporada") or md.get(f"dias{t}")):  # si no se abrió, no hay nada que apuntar
                a.append(("ojo", "No hay ningún ingreso apuntado en este trimestre. En módulos lo que se cobra no cambia lo que se paga (solo se restan las retenciones), pero "
                          f"apúntalo: quien en un año vende más de {_redondo(tope['ventas'])}, o factura más de {_redondo(tope['negocios'])} a otros negocios, no puede seguir "
                          "en módulos."))
        else:
            a.append(("antes", "No hay ningún ingreso apuntado en este trimestre."))
    fuera = sorted({x["numero"] for x in ventas if x.get("causa") and not x.get("que_es") and not x["cuota"] and not casilla_sin_iva(x)})
    if fuera and not datos.get("sin_303"):
        a.append(("ojo", f"Ventas exentas o no sujetas que no van en ninguna casilla del 303 (no cambian el resultado): {_lista(fuera)}."))
    sin_tipo = sorted({x["nombre"] for x in mios if not x["concepto"] and not x.get("inversion")})
    if sin_tipo:
        a.append(("antes", "Falta decir qué tipo de gasto es: " + _lista(sin_tipo)))
    for que, xs in (("compras", todos_mios), ("ventas", ventas)):
        a += _el_iva_no_sale(que, [x for x in xs if not x.get("solo_iva") and abs(x["base"] * x["tipo"] / 100 - x["cuota"]) > CENTIMOS])
    if raras := _retenido_raro(ventas):
        a.append(("revisa", f"Lo retenido en {'una venta' if len(raras) == 1 else f'{len(raras)} ventas'} no es ninguno de los porcentajes que se retienen (15, 7, 19, 24, 2 o 1 %): {_lista(raras)}. "
                            "Mira en «Ingresos» si «Retención» lleva el porcentaje en lugar de los euros."))
    a += [("antes", m) for m in _repetidas(gastos, t)]
    numeros = {}
    for x in ingresos:
        if x["numero"]:
            numeros.setdefault((solo_codigo(x["numero"]), x["tipo"]), []).append(x)
    for xs in numeros.values():
        if len(xs) > 1 and any(x["t"] == t for x in xs):
            a.append(("antes", f"El ingreso {xs[0]['numero']} está apuntado {len(xs)} veces al {coma(xs[0]['tipo'])} %."))
    if any(x.get("recargo") for x in todos_mios) and not datos.get("recargo"):  # en recargo de equivalencia es lo normal
        a.append(("antes", "Hay facturas con recargo de equivalencia: " + _lista({x["nombre"] for x in todos_mios if x.get("recargo")}) +
                  ". Su IVA no se ha deducido; si el negocio no está en ese régimen, pide al proveedor que las corrija."))
    if not datos["epigrafe"]:
        if not datos.get("actividad", "").startswith("B"):  # las agrícolas, forestales y pesqueras no están en el IAE: van sin epígrafe
            a.append(("antes", "Falta el epígrafe del IAE: sin él, Hacienda no acepta los libros."))
    else:
        a += [x for x in [actividad(datos["epigrafe"], datos.get("actividad", ""))[1]] if x]
    if datos["beneficio_anterior"] is None and not datos.get("atribucion") and not sin_130:  # en una comunidad de bienes, el de cada uno (`atribucion`)
        a.append(("ojo", "No se ha escrito el beneficio del año anterior. Si fue de 12.000 € o menos, el "
                         f"{'131 baja entre 25 y 100 € (casilla 09)' if datos.get('modulos') else '130 baja entre 25 y 100 € (casilla 13)'}. Si has empezado este año, escribe en "
                         "«Datos del año» qué día."))
    if dificil:
        a.append(("ojo", f"La casilla 02 del 130 lleva {_eur(dificil)} de gastos de difícil justificación. No salen de los libros: si los importas en "
                  "Hacienda, súmalos a mano."))
        if (año, t) == (2026, 4):
            a.append(("ojo", "Ese importe es ya el 10 % con tope de 3.000 € (Real Decreto-ley 43/2026), que cuenta para todo el año; en los "
                      "trimestres anteriores era el 5 % con tope de 2.000 €. Por eso este pago sale más bajo."))
    comidas = {}  # art. 30.2.5.ª.c de la Ley del IRPF, con los límites del art. 9.A.3.a de su Reglamento
    for x in mios:
        if x["concepto"] == "G11" and not (datos.get("modulos") or datos.get("sociedad")):
            comidas[x["fecha"]] = round(comidas.get(x["fecha"], 0) + x["gasto"], 2)
    if pasan := [f"{fecha_escrita(dia)}, {_eur(n)}" for dia, n in sorted(comidas.items()) if n > COMIDA_AL_DIA]:
        a.append(("revisa", f"Comidas tuyas que pasan de lo que se deduce al día ({_eur(COMIDA_AL_DIA)} en España y 48,08 € en el extranjero; 53,34 € y 91,35 € si "
                            f"duermes fuera): {'; '.join(pasan[:6])}{f' y {len(pasan) - 6} días más' if len(pasan) > 6 else ''}. Lo que pasa no es gasto: baja el "
                            "«Gasto %» de ese proveedor en «Tipo de gasto» o apunta a mano solo lo que cuenta. Tienen que ser en un bar, un restaurante o un "
                            "hotel y pagadas con tarjeta."))
    tarde = {x["id"]: x for x in mios if x.get("tarde")}
    if tarde:
        a.append(("ojo", f"Gastos de un trimestre ya presentado, que cuentan en este ({len(tarde)}): " + _lista(_quien(x) for x in tarde.values())))
    if any(x.get("clave") == "09" for x in mios) and not datos.get("sin_303"):  # sin 303 va en el 309, que tiene su aviso (`no_periodica`)
        a.append(("ojo", "Hay compras a otro país de la UE: " + _lista({x["nombre"] for x in mios if x.get("clave") == "09"}) +
                  ". Se declara su IVA en los dos lados (y van al 349)."))
    return a


def _repetidas(gastos, t):
    """Mismo proveedor y mismo importe en pocos días, aunque cambie el número: así se cuela una factura dos veces. Todas las de un grupo, en una línea: siete abonos iguales del
    mismo día eran veintiún avisos, de dos en dos."""
    por = {}
    for x in gastos:
        if not x.get("sin_factura"):
            p = por.setdefault(x["id"], {**x, "total": 0})
            p["total"] = round(p["total"] + x["base"] + x["cuota"], 2)
    grupos, ultimo = [], {}
    for x in sorted((x for x in por.values() if x["total"]), key=lambda x: x["fecha"]):
        g = ultimo.get((x["nif"], x["total"]))
        if g is None or (date.fromisoformat(x["fecha"]) - date.fromisoformat(g[-1]["fecha"])).days > 7:
            grupos.append(g := [])
            ultimo[x["nif"], x["total"]] = g
        g.append(x)
    sale = []
    for g in (g for g in grupos if len(g) > 1 and any(x["t"] == t for x in g)):
        x, y = g[0], g[-1]
        if len(g) == 2:
            sale.append(f"¿Repetida? {x['nombre']}: {x['numero']} ({fecha_escrita(x['fecha'])}) y {y['numero']} ({fecha_escrita(y['fecha'])}), las dos de {_eur(x['total'])}.")
        else:
            cuando = f"todas del {fecha_escrita(x['fecha'])}" if x["fecha"] == y["fecha"] else f"entre el {fecha_escrita(x['fecha'])} y el {fecha_escrita(y['fecha'])}"
            numeros = [z["numero"] or "sin número" for z in g]
            sale.append(f"¿Repetidas? {x['nombre']}: {len(g)} facturas de {_eur(x['total'])} cada una, {cuando} ({', '.join(numeros[:8])}{f' y {len(numeros) - 8} más' if len(numeros) > 8 else ''}).")
    return sale


def _quien(x):
    return f"{x['nombre'] or 'sin nombre'} {x['numero']}".strip()


def _el_iva_no_sale(que, xs):
    """El aviso de las compras o las ventas cuya cuota no es la de su base y su tipo: uno por línea o, si son muchas por lo mismo (un libro de mil filas mal entendido), uno solo."""
    a = []
    for a_cero in (True, False):
        suyas = [x for x in xs if (not x["cuota"]) == a_cero]
        if len(suyas) < 4:
            a += [("antes", f"El IVA no sale: {_quien(x)}, base {_eur(x['base'])} al {coma(x['tipo'])} % y cuota {_eur(x['cuota'])}.") for x in suyas]
        else:
            como = "Llevan su tipo de IVA y la cuota a cero" if a_cero else "La cuota no es la de su base y su tipo"
            donde = ("borra la cuota en «Ingresos», y sale sola" if a_cero else "corrígelas en «Ingresos»") if que == "ventas" else "corrígelas en «Facturas»"
            a.append(("antes", f"El IVA no sale en {len(suyas)} {que}: {_lista((_quien(x) for x in suyas), 5)}. {como}: {donde}. Si vinieron de un libro, puedes volver a traerlo."))
    return a


def _retenido_raro(ventas):
    """Las ventas apuntadas (no las emitidas aquí, que dicen su porcentaje) en que lo retenido no es ninguno de los que hay, sobre toda la factura, sobre lo que lleva IVA (los suplidos van sin
    retención), con la compensación de un agricultor o sobre una de sus líneas. Con lo que baila cada línea por el redondeo."""
    por = {}
    for x in ventas:
        if not x.get("emitida") and not x.get("solo_iva"):
            por.setdefault((x["fecha"], solo_codigo(x["numero"]) or x["nombre"]), []).append(x)
    raras = []
    for xs in por.values():
        retenido = abs(sum(x["retencion"] for x in xs))
        bases = [sum(x["base"] for x in xs), sum(x["base"] for x in xs if x["tipo"]), sum(x["base"] + x["cuota"] for x in xs), *(x["base"] for x in xs)]
        if retenido and not any(abs(abs(b) * n / 100 - retenido) < .02 + .005 * len(xs) for b in bases for n in TANTOS_RETENIDOS):
            raras.append(_quien(xs[0]))
    return raras


def _lista(nombres, maximo=8):
    n = sorted(set(nombres))
    return ", ".join(n[:maximo]) + (f" y {len(n) - maximo} más" if len(n) > maximo else "")


# ---------------------------------------------------------------- el resumen

TITULOS_303 = (("01", "Ventas al 4 %: base"), ("03", "IVA"), ("04", "Ventas al 10 %: base"), ("06", "IVA"), ("07", "Ventas al 21 %: base"),
               ("09", "IVA"), ("10", "Compras a otros países de la UE: base"), ("11", "IVA"),
               ("12", "Otras compras en las que el IVA lo declaras tú: base"), ("13", "IVA"), ("14", "Abonos a clientes: base"), ("15", "IVA"),
               ("168", "Recargo de equivalencia al 0,5 %: base"), ("170", "Recargo"), ("19", "Recargo de equivalencia al 1,4 %: base"),
               ("21", "Recargo"), ("22", "Recargo de equivalencia al 5,2 %: base"), ("24", "Recargo"), ("25", "Recargo devuelto: base"),
               ("26", "Recargo"), ("pago", "Pago a cuenta: la cuarta parte del IVA del año anterior (declaración anual)"), ("27", "Total IVA cobrado"), ("28", "Compras y gastos: base"), ("29", "IVA que se deduce"), ("30", "Bienes de inversión: base"),
               ("31", "IVA que se deduce"), ("32", "Importaciones (lo que pasó por la aduana): base"), ("33", "IVA que se deduce"),
               ("34", "Importaciones de bienes de inversión: base"), ("35", "IVA que se deduce"), ("36", "Compras a otros países de la UE: base"), ("37", "IVA que se deduce"),
               ("38", "Bienes de inversión de la UE: base"), ("39", "IVA que se deduce"), ("40", "Abonos de proveedores: base"),
               ("41", "IVA que se deduce"), ("42", "Compensaciones pagadas a agricultores, ganaderos o pescadores"),
               ("43", "Regularización de bienes de inversión (prorrata)"),
               ("44", "Regularización por la prorrata definitiva del año"), ("45", "Total IVA que se deduce"), ("46", "Diferencia"), ("110", "A compensar de trimestres anteriores"),
               ("78", "Lo que se compensa ahora"), ("87", "Queda para después"), ("pagos", "Pagos a cuenta del año (declaración anual)"), ("71", "Resultado"),
               ("59", "Información adicional: ventas sin IVA a empresas de otros países de la UE"),
               ("60", "Información adicional: exportaciones y operaciones asimiladas"),
               ("120", "Información adicional: no sujetas por reglas de localización"),
               ("122", "Información adicional: ventas en las que el IVA lo declara quien compra (inversión del sujeto pasivo)"),
               ("123", "Información adicional: ventas a particulares de la UE por la ventanilla única (OSS)"),
               ("62", "Información adicional: ventas en criterio de caja, por la fecha de la factura: base"), ("63", "IVA"),
               ("74", "Información adicional: compras en criterio de caja, por la fecha de la factura: base"), ("75", "IVA"))
TITULOS_130 = (("01", "Ingresos desde enero"), ("02", "Gastos desde enero"), ("dificil", "…de ellos, gastos de difícil justificación"), ("03", "Beneficio"),
               ("04", "Pago a cuenta del beneficio (20 %; 19 % desde 2027 si la cifra de negocios no llega a 250.000 €)"), ("05", "Pagado en los trimestres anteriores"), ("06", "Retenciones que han hecho los clientes"),
               ("07", "Pago del trimestre"), ("13", "Rebaja por beneficio bajo el año anterior"), ("14", "Diferencia"),
               ("15", "Resultados negativos de trimestres anteriores"), ("16", "Rebaja por el préstamo de la vivienda habitual (comprada antes de 2013)"),
               ("19", "Resultado"))
# El de las actividades agrícolas, ganaderas, forestales y pesqueras (apartado II)
TITULOS_130_CAMPO = (("08", "Ingresos del trimestre"), ("09", "Pago a cuenta: el 2 % de los ingresos"), ("10", "Retenciones que han hecho los clientes en el trimestre"),
                     ("11", "Pago del trimestre"), *TITULOS_130[8:])


def titulos_130(m):
    """Las casillas que se enseñan de un 130: las de su apartado o, si no hay que presentarlo (`pagos_130`), lo ganado en el año."""
    if m.no_toca:
        return TITULOS_130[:4]
    return TITULOS_130_CAMPO if m.agraria else TITULOS_130


def _dificil(m):
    parte, tope = getattr(m, "regla_dificil", (5, 2000))
    previo = m.get("01", 0) - (m.get("02", 0) - m.get("dificil", 0))
    cuenta = f"El {parte} % del beneficio antes de ellos (01 menos los demás gastos: {_eur(previo).removesuffix(' €')})"
    return cuenta + (f", con el tope de {_eur(tope)} al año" if round(previo * parte / 100, 2) > tope else "")


def como(modelo, c, m):
    """De dónde sale una casilla que no viene de facturas sino de otras casillas: la cuenta con sus cifras, o None."""
    def n(k):
        return _eur(m.get(k, 0)).removesuffix(" €")

    def suma(*ks):
        hay = [k for k in ks if m.get(k)]
        return " + ".join(f"{k} ({n(k)})" for k in hay) if hay else "nada"

    def resta(a, *bs):
        return f"{a} ({n(a)}) − " + " − ".join(f"{b} ({n(b)})" for b in bs)

    pct = getattr(m, "pct", 20)
    f = {
        "303": {
            "27": lambda: "Suma del IVA cobrado y del que declaras tú: " + suma("03", "06", "09", "11", "13", "15", "158", "170", "21", "24", "26"),
            "45": lambda: "Suma del IVA que se deduce: " + suma("29", "31", "33", "35", "37", "39", "41", "42", "43", "44"),
            "44": lambda: "El IVA de las compras comunes del año por el porcentaje definitivo de prorrata menos lo deducido con el provisional",
            "43": lambda: ("De cada bien de inversión de los años anteriores (cuatro; nueve en inmuebles), una quinta parte (una décima) de su IVA "
                           "por la diferencia entre el porcentaje definitivo de este año y el del año de la compra, si pasa de 10 puntos"),
            "46": lambda: resta("27", "45"),
            "78": lambda: ("Se pide la devolución, que es de todo el saldo: todo lo de 110" if m.get("73")
                           else "Lo que se puede compensar ahora: lo menor entre 110 y 46 (si 46 es positiva)"),
            "87": lambda: resta("110", "78"),
            "71": lambda: resta("46", "78") + (f" − los pagos a cuenta ({n('pagos')})" if m.get("pagos") else ""),
            "pago": lambda: "La cuarta parte de la cuota de referencia: lo que salió de IVA el año anterior",
            "pagos": lambda: "Lo que cobró Hacienda el 20 de abril, de julio y de octubre",
        },
        "130": {
            "02": lambda: f"Gastos con factura o sin ella desde enero ({_eur(m.get('02', 0) - m.get('dificil', 0)).removesuffix(' €')}) más los de "
                          f"difícil justificación ({n('dificil')})",
            "dificil": lambda: _dificil(m),
            "03": lambda: resta("01", "02"),
            "04": lambda: f"El {pct} % de 03 ({n('03')}), si es positivo",
            "07": lambda: resta("04", "05", "06"),
            "09": lambda: f"El 2 % de 08 ({n('08')})",
            "11": lambda: resta("09", "10"),
            "14": lambda: f"{'11' if m.agraria else '07'}, si es positiva ({n('12')}), − 13 ({n('13')})",
            "16": lambda: (f"El 2 % de {'08' if m.agraria else '03'}, sin pasar de 660,14 € "
                           f"{'al año' if m.agraria else 'cada trimestre'} ni de lo que hay que pagar"),
            "19": lambda: resta("14", "15", *(["16"] if m.get("16") else [])),
        },
        "309": {
            "22": lambda: "Suma de " + suma("03", "06", "09", "12", "15", "18"),
            "24": lambda: f"Todo lo de 22 ({n('22')}): en este modelo no se deduce nada",
        },
        "131": {
            "04": lambda: f"El 2 % de 03 ({n('03')}): sin ningún dato-base, el pago es el 2 % de las ventas o ingresos del trimestre",
        },
    }.get(modelo, {})
    return f[c]() if c in f else None


IMPORTANTES = {"303": {"27", "45", "71"}, "130": {"03", "08", "19"}, "131": {"01", "13"}, "111": {"28", "30"}, "115": {"03", "05"}, "349": {"total"},
               "369": {"total"}, "309": {"22", "24"}}
# la casilla que dice cuánto sale: no siempre es la última (detrás del 71 van las informativas: ventas a la UE, exportaciones, caja…)
RESULTADO = {"303": "71", "130": "19", "131": "13", "111": "30", "115": "05", "349": "total", "369": "total", "309": "24", "390": "86"}


def resumen(f, negocio, año, t, iva, irpf, lista, retenciones=(), sin_303=False, modulos=False, sociedad=False, otros=(), cada_uno=None):
    """`retenciones`: [(nombre, modelo, títulos)] del 111 y el 115, si hay algo que ingresar. `otros`: [(nombre, modelo, títulos, qué se hace
    con ellos)] del 309, el 349 y el 369. `cada_uno`: [(nombre, su 130)] de los que forman una comunidad de bienes, en lugar del de `irpf`. `sin_303`: no
    lo presenta (recargo de equivalencia, todo exento o el régimen de la agricultura)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resumen"
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 12, 62, 18

    def fila(*v, negrita=False, fondo=None, color=None, alto=None):
        ws.append(limpia(v))
        for c in ws[ws.max_row]:
            c.font, c.alignment = letra(bold=negrita, color=color), Alignment(wrap_text=True, vertical="top")
            c.number_format = "#,##0.00"
            if fondo:
                c.fill = fondo
        if alto:
            ws.row_dimensions[ws.max_row].height = alto

    def ancha(texto, **k):
        fila(texto, None, None, alto=15 * -(-len(texto) // 88) + 2, **k)
        ws.merge_cells(start_row=ws.max_row, end_row=ws.max_row, start_column=1, end_column=3)

    ancha(f"{negocio['nombre']}, {t}.º trimestre de {año}", negrita=True)
    ancha(f"{AVISO} Vale para régimen general, recargo de equivalencia, simplificado (módulos), de la agricultura o sin IVA (todo exento), "
          "y para estimación directa u objetiva (módulos), con prorrata y criterio de caja.")
    for gravedad, titulo in (("antes", "Mirar antes de presentar"), ("revisa", "Revisar"), ("ojo", "Conviene saberlo")):
        textos = [x for g, x in lista if g == gravedad]
        if textos or gravedad == "antes":
            fila(None)
            ancha(titulo, negrita=True, fondo=SUAVE)
            for x in textos or ["Nada."]:
                ancha(x)
    # lo negativo queda a compensar, salvo que se pida su devolución (en el 4.º trimestre, con la cuenta escrita en «Datos del año»)
    fin = ("a ingresar" if iva["71"] > 0 else "sin actividad que pagar" if not iva["71"] else "a devolver" if iva.get("73")
           else "a compensar" + (" (o a devolver, con la cuenta de la devolución escrita en «Datos del año»)" if t == 4 else ""))
    if "pago" in iva:  # IVA en declaración anual, de enero a septiembre
        from .iva_anual import tarjeta

        fin = tarjeta(año, t, iva["pago"], iva)["cobra"]
    if modulos:
        from .modulos import TITULOS_131, TITULOS_303S

        modelos = [*([] if sin_303 else [("303 (IVA, régimen simplificado)", iva, TITULOS_303S, fin)]),
                   ("131 (IRPF, módulos)", irpf, TITULOS_131, "a ingresar" if irpf["13"] > 0 else "nada que pagar")]
    else:
        modelos = [*([] if sin_303 else [("303 (IVA, pago a cuenta de la declaración anual)", iva, [x for x in TITULOS_303 if x[0] == "pago"], fin)] if "pago" in iva else
                     [("303 (IVA de todo el año)" if "pagos" in iva else "303 (IVA)", iva, TITULOS_303, fin)]),
                   ("130 (IRPF)", irpf, titulos_130(irpf), "no hay que presentarlo; esto es lo ganado en el año" if irpf.no_toca else "a ingresar" if irpf["19"] > 0 else "nada que pagar")]
    if sociedad or cada_uno is not None and not (modulos or irpf.no_toca):  # sin 130: el Impuesto sobre Sociedades va en el Excel de la contabilidad
        modelos = [x for x in modelos if not x[0].startswith("130")]
        modelos += [(f"130 (IRPF) de {n}", m, titulos_130(m), "a ingresar" if m["19"] > 0 else "nada que pagar") for n, m in cada_uno or ()]
    modelos += [(n, m, titulos, "a ingresar") for n, m, titulos in retenciones]
    for nombre, m, titulos, que in [*modelos, *otros]:
        fila(None)
        fila("Casilla", f"Modelo {nombre}: {que}", "Importe", negrita=True, fondo=CABECERA, color="FFFFFF")
        importantes = IMPORTANTES[nombre[:3]]
        for c, texto in titulos:
            if m.get(c) or c in importantes or c in getattr(m, "rectificaciones", ()):
                casilla = c[0] if nombre.startswith("349") and c != "total" else c if c[:1].isdigit() else None  # en el 349, la clave
                fila(casilla, texto, m.get(c, 0), negrita=c in importantes)
    para_imprimir(ws)

    ws = wb.create_sheet("De dónde sale")
    ws.append(["Modelo", "Casilla", "Importe", "Fecha", "Número", "Nombre", "Está en"])
    de_irpf = () if sociedad else [(f"130 de {n}", m) for n, m in cada_uno] if cada_uno is not None and not irpf.no_toca else \
        [("131" if modulos else "130 (no se presenta)" if irpf.no_toca else "130", irpf)]
    for modelo, m in (("303", iva), *de_irpf, *((n[:3], m) for n, m, _ in retenciones), *((n[:3], m) for n, m, _, _ in otros)):
        for c in sorted(m.lineas):
            if m.agraria and not m.no_toca and c in ("01", "02", "06"):
                continue  # lo ganado en el año no va en el 130 de las actividades del campo
            for x, importe in m.lineas[c]:
                ws.append(limpia([modelo, c, importe, date.fromisoformat(x["fecha"]), x["numero"], x["nombre"], x["de"]]))
                ws.cell(ws.max_row, 3).number_format, ws.cell(ws.max_row, 4).number_format = "#,##0.00", "dd/mm/yyyy"
                ws.cell(ws.max_row, 4).alignment = Alignment(horizontal="center")
    for c in ws[1]:
        c.font, c.fill = letra(bold=True, color="FFFFFF"), CABECERA
    for c, ancho in zip("ABCDEFG", (9, 9, 14, 12, 22, 40, 44)):
        ws.column_dimensions[c].width = ancho
    ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions
    para_imprimir(ws, apaisada=True, titulos="1:1")
    sin_formulas(wb).save(f)
