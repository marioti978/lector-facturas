"""El Excel de la contabilidad del año: comprobaciones, balance, pérdidas y ganancias, sumas y saldos, diario y mayor."""

from datetime import date

import openpyxl
from openpyxl.styles import Alignment

from .libros import CABECERA, SUAVE, letra, limpia, para_imprimir, sin_formulas
from .partidas import balance, mayor, pyg, sumas_y_saldos
from .version import AVISO

EUROS = "#,##0.00"


def _hoja(wb, titulo, anchos, primera=False, apaisada=False):
    ws = wb.active if primera else wb.create_sheet(titulo)
    ws.title = titulo
    for i, a in enumerate(anchos):
        ws.column_dimensions[chr(65 + i)].width = a
    para_imprimir(ws, apaisada)
    return ws


def _alto(texto, ancho):
    """Alto de fila (pt) para que `texto` quepa en una columna de `ancho` al partirse en líneas."""
    lineas = sum(max(1, -(-len(trozo) // max(1, int(ancho) - 1))) for trozo in str(texto).split("\n"))
    return lineas * 15.5 + 6


def _dia(iso):
    """Una fecha de las de aquí (AAAA-MM-DD) como fecha de Excel: escrita como texto no se podía ordenar ni filtrar."""
    return date.fromisoformat(iso)


def _fila(ws, *v, negrita=False, cabecera=False, suave=False, enteros=()):
    """Añade una fila. `enteros`: las columnas (0, 1…) cuyo número no es un importe: el del asiento salía «1,00»."""
    ws.append(limpia(v))
    if not v:  # una en blanco no es la última con algo: se volvería a dar formato a la de antes
        return
    alto = 0
    for c in ws[ws.max_row]:
        ancho = ws.column_dimensions[c.column_letter].width or 10
        largo = isinstance(c.value, str) and len(c.value) > ancho - 1
        c.alignment = Alignment(vertical="top", wrap_text=largo)
        if largo:
            alto = max(alto, _alto(c.value, ancho))
        if isinstance(c.value, (int, float)):
            c.number_format = "0" if c.column - 1 in enteros else EUROS
        elif isinstance(c.value, date):
            c.number_format = "dd/mm/yyyy"
        if negrita or cabecera:
            c.font = letra(bold=True, color="FFFFFF" if cabecera else None)
        if cabecera:
            c.fill = CABECERA
        elif suave:
            c.fill = SUAVE
    if alto:
        ws.row_dimensions[ws.max_row].height = alto


def _pies(wb):
    """«Pestaña X de N» al final de cada hoja, como en los demás Excel de la casa."""
    for i, ws in enumerate(wb.worksheets, 1):
        ws.append([])
        ws.append([f"Pestaña {i} de {len(wb.worksheets)}"])
        ws.cell(ws.max_row, 1).font = letra(size=9, color="555555")


def excel(f, r):
    asientos, año, nombre = r["asientos"], r["año"], r["negocio"].get("nombre", "")
    wb = openpyxl.Workbook()

    ws = _hoja(wb, "Comprobaciones", (70, 16, 16, 10), primera=True)
    _fila(ws, f"{nombre}: contabilidad de {año}", negrita=True)
    _fila(
        ws,
        f"Sale de las facturas, ingresos, gastos, banco y bienes del programa. {AVISO}",
    )
    _fila(ws)
    _fila(ws, "Qué se compara", "Contabilidad", "Modelos", "Cuadra", cabecera=True)
    for c in r["comprobaciones"]:
        _fila(
            ws, c["que"], c["contabilidad"], c["modelos"], "sí" if c["cuadra"] else "NO"
        )
    _fila(ws)
    if r["pendiente"]:
        _fila(ws, "Falta por mirar, y puede cambiar estas cuentas", negrita=True, suave=True)
        for x in r["pendiente"]:
            _fila(ws, x["texto"])
        _fila(ws)
    _fila(ws, "Avisos", negrita=True, suave=True)
    for a in r["avisos"] or ["Ninguno."]:
        _fila(ws, a)

    ws = _hoja(wb, "Balance", (12, 60, 16))
    b = balance(asientos)
    for lado, titulo, total in (
        ("activo", "ACTIVO", b["total_activo"]),
        ("pasivo", "PATRIMONIO NETO Y PASIVO", b["total_pasivo"]),
    ):
        _fila(ws, None, f"{titulo} a 31 de diciembre de {año}", None, cabecera=True)
        for masa, filas, suma in b[lado]:
            _fila(ws, None, masa, suma, negrita=True, suave=True)
            for c, n, importe in filas:
                _fila(ws, c, n, importe)
        _fila(ws, None, f"Total {titulo.lower()}", total, negrita=True)
        _fila(ws)

    ws = _hoja(wb, "Pérdidas y ganancias", (74, 18))
    filas, resultado = pyg(asientos)
    _fila(ws, f"Cuenta de pérdidas y ganancias de {año}", "Importe", cabecera=True)
    for t, importe in filas:
        _fila(ws, t, importe)
    _fila(ws, "Resultado del ejercicio", resultado, negrita=True, suave=True)

    if r.get("impuesto"):
        ws = _hoja(wb, "Sociedades", (60, 16, 16, 21))
        m, (de_la_base, del_pago) = r["impuesto"]["200"], r["impuesto"]["casillas_202"]
        _fila(ws, f"Impuesto sobre Sociedades de {año} (borrador del 200)", "Importe", "", "Casilla (de 2025)", cabecera=True)
        for (t, importe), casilla in zip(m["filas"], m["casillas"], strict=True):
            _fila(ws, t, importe, None, casilla or None)
            for que, n in m["aumentos"] if t.startswith("Aumentos") else m["disminuciones"] if t.startswith("Disminuciones") else ():
                _fila(ws, f"      {que}", None, n)  # de qué sale, en la columna de al lado: no se suma dos veces
        _fila(ws, "Se presenta del 1 al 25 de julio del año siguiente.")
        _fila(ws)
        _fila(ws, "Pago fraccionado (202, art. 40.3: por la base de los 3, 9 y 11 primeros meses)" if r["impuesto"].get("por_403")
              else "Pago fraccionado (202, art. 40.2: 18 % de la base)", "Hasta el", f"Base [{de_la_base}]", f"Pago [{del_pago}]", cabecera=True)
        for x in r["impuesto"]["pagos_202"]:
            _fila(ws, x["periodo"], _dia(x["fecha"]), *(("falta su base", None) if x.get("falta") else (x["base"], x["pago"])))

    ws = _hoja(wb, "Sumas y saldos", (8, 48, 15, 15, 15, 15))
    _fila(
        ws,
        "Cuenta",
        "Nombre",
        "Debe",
        "Haber",
        "Saldo deudor",
        "Saldo acreedor",
        cabecera=True,
    )
    ss = sumas_y_saldos(asientos)
    for s in ss:
        _fila(
            ws,
            s["cuenta"],
            s["nombre"],
            s["debe"],
            s["haber"],
            s["deudor"],
            s["acreedor"],
        )
    _fila(
        ws,
        None,
        "Sumas (antes de la regularización)",
        *(
            round(sum(s[k] for s in ss), 2)
            for k in ("debe", "haber", "deudor", "acreedor")
        ),
        negrita=True,
        suave=True,
    )
    ws.freeze_panes, ws.print_title_rows = "A2", "1:1"

    # el número, la fecha y el concepto, en cada línea: con ellos solo en la primera, un filtro por fechas o por cuenta no dejaba saber de qué asiento era cada una
    ws = _hoja(wb, "Diario", (9, 11, 42, 8, 34, 30, 13, 13), apaisada=True)
    _fila(ws, "Asiento", "Fecha", "Concepto", "Cuenta", "Nombre de la cuenta", "Tercero", "Debe", "Haber", cabecera=True)
    for a in asientos:
        for x in a["apuntes"]:
            _fila(ws, a["n"], _dia(a["fecha"]), a["concepto"], x["cuenta"], x["nombre"], x["tercero"] or None, x["debe"] or None, x["haber"] or None, enteros=(0,),
                  suave=a["n"] % 2 == 0)
    ws.freeze_panes, ws.print_title_rows, ws.auto_filter.ref = "A2", "1:1", f"A1:H{ws.max_row}"

    ws = _hoja(wb, "Mayor", (9, 11, 44, 30, 14, 14, 14))
    for c, m in mayor(asientos).items():
        _fila(ws, c, None, m["nombre"], None, None, None, None, cabecera=True)
        _fila(
            ws,
            "Asiento",
            "Fecha",
            "Concepto",
            "Tercero",
            "Debe",
            "Haber",
            "Saldo",
            negrita=True,
            suave=True,
        )
        for x in m["apuntes"]:
            _fila(
                ws,
                x["n"],
                _dia(x["fecha"]),
                x["concepto"],
                x["tercero"] or None,
                x["debe"] or None,
                x["haber"] or None,
                x["saldo"],
                enteros=(0,),
            )
        _fila(ws)
    _pies(wb)
    sin_formulas(wb).save(f)  # un concepto que empiece por «=» (el número de una factura, el texto de un cargo) es texto, no una fórmula
    return f
