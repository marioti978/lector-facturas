"""Enlace con otros programas de contabilidad, para un despacho que se pasa a este o que sigue llevando a alguien en otro.

Hacia fuera, el diario del año (el de `partidas`) con subcuentas de los dígitos del otro programa:

- Sage 50: el «formato estándar» de su importador de asientos (boletín «Importador de asientos Sage 50c»): texto, una línea por apunte,
  campos separados por «|», importes con punto decimal y sin separador de miles, fecha dd/mm/aa, y el nombre de la cuenta para que la
  cree si no existe. No lleva los registros de IVA: ese importador exige que la factura ya exista en Sage para tocarlos.
- Excel con columnas claras (asiento, fecha, subcuenta, nombre, NIF, concepto, debe, haber) para el importador de datos de a3 y de otros
  que leen hojas de cálculo. El fichero de enlace de a3 (SUENLACE.DAT) no se hace: su diseño no es público.

Sale lo que es del año (apertura y operaciones); la regularización y el cierre no, porque el otro programa los hace al cerrar.

Cada proveedor o cliente tiene su subcuenta: la cuenta del plan, ceros y un número que se le da la primera vez y se guarda en
`.facturas/subcuentas.json`, para que salga igual todos los años.

Hacia dentro, los saldos de un balance de sumas y saldos de otro programa, para la apertura: cada subcuenta va a su cuenta del plan y
lo que fuera de gastos e ingresos (un balance antes de cerrar), a resultados (129). No se guarda solo: lo revisa y guarda una persona."""

import re
from collections import defaultdict
from datetime import date

import openpyxl

from .importes import DEMASIADO, cantidad
from .pgc import CUENTAS, POR_TERCERO, nif_de as _nif, nombre as nombre_de_cuenta
from .version import AVISO
from . import extracto, privado

DIGITOS = 8


class NoSeEntiende(ValueError):
    pass


def _nombre_tercero(tercero):
    return (
        tercero.split(" ", 1)[1].strip()
        if _nif(tercero) and " " in tercero
        else tercero
    )


class Subcuentas:
    """Cuenta del plan (y tercero) → subcuenta de `digitos` cifras. Los números nuevos se guardan con `guardar()`."""

    def __init__(self, b, digitos=DIGITOS):
        if not 4 <= digitos <= 12:
            raise ValueError("las subcuentas tienen de 4 a 12 cifras")
        self.b, self.digitos = b, digitos
        guardado = b.subcuentas
        self.numeros = dict(guardado.get("terceros") or {})
        self.nombres = {}
        self._cambio = False

    def de(self, cuenta, tercero=""):
        nif = _nif(tercero) if cuenta in POR_TERCERO else ""
        if not nif:
            return cuenta.ljust(self.digitos, "0")[: self.digitos]
        if nif not in self.numeros:
            self.numeros[nif] = max(self.numeros.values(), default=0) + 1
            self._cambio = True
        n = str(self.numeros[nif])
        if len(cuenta) + len(n) > self.digitos:
            raise ValueError(
                f"con {self.digitos} cifras no caben más de {10 ** (self.digitos - len(cuenta)) - 1} proveedores y clientes"
            )
        sub = cuenta + n.rjust(self.digitos - len(cuenta), "0")
        self.nombres[sub] = (_nombre_tercero(tercero), nif)
        return sub

    def nombre(self, sub, cuenta):
        return self.nombres.get(sub, (nombre_de_cuenta(cuenta), ""))[0]

    def guardar(self):
        if self._cambio:
            self.b.subcuentas = {"terceros": self.numeros}
            self._cambio = False


def apuntes(r, subcuentas):
    """[(número de asiento, fecha, subcuenta, nombre, NIF, concepto, debe, haber, cuenta)] del diario `r` (de `partidas.llevar`), sin la
    regularización ni el cierre. Un importe negativo pasa al otro lado, que es como lo esperan los otros programas."""
    sale, n = [], 0
    for a in r["asientos"]:
        if (
            a["orden"] >= 9
        ):  # regularización (9) y cierre (10): los hace el otro programa
            continue
        n += 1
        for x in a["apuntes"]:
            sub = subcuentas.de(x["cuenta"], x["tercero"])
            debe, haber = x["debe"], x["haber"]
            if debe < 0 or haber < 0:
                debe, haber = max(0, debe) - min(0, haber), max(0, haber) - min(0, debe)
            sale.append(
                (
                    n,
                    a["fecha"],
                    sub,
                    subcuentas.nombre(sub, x["cuenta"]),
                    subcuentas.nombres.get(sub, ("", ""))[1],
                    a["concepto"],
                    round(debe, 2),
                    round(haber, 2),
                    x["cuenta"],
                )
            )
    return sale


def _limpio(texto, largo):
    return re.sub(r"[|\r\n\t]+", " ", str(texto)).strip()[:largo]


def sage50(filas):
    """Bytes del fichero para el importador de asientos de Sage 50 (formato estándar, 9 campos)."""
    lineas = []
    for n, fecha, sub, nombre, _, concepto, debe, haber, _ in filas:
        f = date.fromisoformat(fecha).strftime("%d/%m/%y")
        for lado, importe in (("D", debe), ("H", haber)):
            if importe:
                lineas.append(
                    "|".join(
                        (
                            str(n),
                            f,
                            sub,
                            _limpio(concepto, 50),
                            lado,
                            f"{importe:.2f}",
                            "",
                            "",
                            _limpio(nombre, 50),
                        )
                    )
                )
    return "".join(x + "\r\n" for x in lineas).encode("cp1252", errors="replace")


def excel(f, filas, negocio, año, digitos):
    from .libros import limpia, sin_formulas

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Diario"
    ws.append(
        [
            "Asiento",
            "Fecha",
            "Subcuenta",
            "Nombre de la subcuenta",
            "NIF",
            "Concepto",
            "Debe",
            "Haber",
            "Cuenta del plan",
        ]
    )
    for n, fecha, sub, nombre, nif, concepto, debe, haber, cuenta in filas:
        ws.append(limpia([n, date.fromisoformat(fecha), sub, nombre, nif, concepto, debe or None, haber or None, cuenta]))
        ws.cell(ws.max_row, 2).number_format = "dd/mm/yyyy"
        for c in (7, 8):
            ws.cell(ws.max_row, c).number_format = "#,##0.00"
    for c, ancho in zip("ABCDEFGHI", (9, 11, 13, 40, 13, 50, 13, 13, 10)):
        ws.column_dimensions[c].width = ancho
    ws.freeze_panes = "A2"
    s = wb.create_sheet("Subcuentas")
    s.append(["Subcuenta", "Nombre", "NIF"])
    for sub, nombre, nif in sorted({(x[2], x[3], x[4]) for x in filas}):
        s.append(limpia([sub, nombre, nif]))
    for c, ancho in zip("ABC", (13, 50, 13)):
        s.column_dimensions[c].width = ancho
    n = wb.create_sheet("Léeme")
    for t in (
        f"{negocio}: diario de {año} con subcuentas de {digitos} cifras.",
        "Sin la regularización ni el cierre: los hace el programa de destino al cerrar el año.",
        "Cada asiento cuadra (debe = haber). Las subcuentas de proveedores y clientes llevan su NIF en la hoja «Subcuentas».",
        "Sale de las facturas, ingresos, gastos, banco y bienes del programa.",
        AVISO,
    ):
        n.append(limpia([t]))
    n.column_dimensions["A"].width = 110
    sin_formulas(wb).save(f)  # un concepto o un nombre que empiece por «=» es texto, no una fórmula
    return f


def exportar(b, año, formato, digitos=DIGITOS):
    """Escribe el fichero en `<carpeta>/trimestres` y devuelve (fichero, número de asientos, número de apuntes)."""
    from .partidas import llevar

    r = llevar(b, año)
    with b.turno():  # dos que exportan a la vez le daban el mismo número a dos proveedores nuevos
        return _exportar(b, año, formato, digitos, r)


def _exportar(b, año, formato, digitos, r):
    from .bandeja import carpeta_privada

    subs = Subcuentas(b, digitos)
    filas = apuntes(r, subs)
    salida = b.carpeta / "trimestres"
    carpeta_privada(salida)
    if formato == "sage50":
        f = salida / f"Diario {año} para Sage 50.txt"
        privado.sustituir(f, sage50(filas))
    elif formato == "excel":
        f = excel(
            salida / f"Diario {año} para otros programas.xlsx",
            filas,
            b.negocio.get("nombre", ""),
            año,
            digitos,
        )
    else:
        raise ValueError(formato)
    subs.guardar()  # solo si todo salió bien: una subcuenta nueva queda para siempre
    return f, len({x[0] for x in filas}), len(filas)


# ---------------------------------------------------------------- saldos de otro programa, para la apertura


def _llano(v):
    import unicodedata

    s = (
        unicodedata.normalize("NFKD", str(v or ""))
        .encode("ascii", "ignore")
        .decode()
        .lower()
    )
    return re.sub(r"[^a-z]", "", s)


def _numero(v):
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        if isinstance(v, bool) or not abs(v) < DEMASIADO:
            raise NoSeEntiende(f"«{v}» no es un importe")
        return float(v)
    s = str(v).strip().replace("€", "").replace(" ", "")
    if s in ("", "-"):
        return 0.0
    negativo = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    n = float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s) else cantidad(s)  # 1234.56 (CSV con punto)
    if n is None or not abs(n) < DEMASIADO:
        raise NoSeEntiende(f"«{v}» no es un importe")
    return -n if negativo else n


def _filas(nombre, contenido):
    if nombre.lower().endswith((".xlsx", ".xlsm")):
        return extracto.excel(contenido)[0][1]
    if nombre.lower().endswith((".csv", ".txt")):
        texto = (
            contenido.decode("utf-8-sig")
            if _utf8(contenido)
            else contenido.decode("cp1252")
        )
        separador = max(";,\t", key=lambda c: texto[:2000].count(c))
        return extracto.filas_csv(texto, separador)
    raise NoSeEntiende("tiene que ser un Excel (.xlsx) o un CSV")


def _utf8(b):
    try:
        b.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _cuenta_del_plan(sub):
    """La cuenta del plan de una subcuenta: el principio más largo que es una cuenta conocida («40000012» → «400»). Con cuatro cifras las que
    las necesitan para saber en qué casilla de las cuentas anuales van («1605», «5525»)."""
    from .cuentas_anuales import DE_CUENTA, DEUDORA_O_ACREEDORA

    for largo in range(min(len(sub), 5), 2, -1):
        c = sub[:largo]
        if c in CUENTAS or largo == 4 and (c in DE_CUENTA or c in DEUDORA_O_ACREEDORA):
            return c
    return sub[:3]


def leer_saldos(nombre, contenido):
    """(filas de la apertura, avisos): lo de `leer_balance`, sin los gastos e ingresos."""
    apertura, _, avisos = leer_balance(nombre, contenido)
    return apertura, avisos


def leer_balance(nombre, contenido):
    """(filas de la apertura [{cuenta, debe, haber}] como las escribe una persona, las de gastos e ingresos si no estaba cerrado, avisos). Columnas que
    entiende: cuenta o subcuenta, y saldo deudor y acreedor, o un saldo con signo, o (si no hay saldos) debe y haber, de los que sale la diferencia."""
    filas = _filas(nombre, contenido)
    for i, fila in enumerate(filas[:30]):
        cols = {_llano(v): j for j, v in enumerate(fila) if _llano(v)}
        cuenta = next(
            (
                cols[k]
                for k in (
                    "subcuenta",
                    "cuenta",
                    "codigo",
                    "codigocuenta",
                    "cuentacontable",
                )
                if k in cols
            ),
            None,
        )
        deudor = next(
            (cols[k] for k in cols if k.startswith(("saldodeudor", "saldosdeudor")) or k == "deudor"),
            None,
        )
        acreedor = next(
            (cols[k] for k in cols if k.startswith(("saldoacreedor", "saldosacreedor")) or k == "acreedor"),
            None,
        )
        # el saldo con signo: «Saldo», o el del final si el listado trae también el de antes («Saldo anterior, Debe, Haber, Saldo final»)
        saldo = next((cols[k] for k in ("saldo", "saldofinal", "saldoactual", "saldoacumulado") if k in cols), None)
        debe, haber = (
            cols.get("debe", cols.get("sumadebe", cols.get("sumasdebe"))),
            cols.get("haber", cols.get("sumahaber", cols.get("sumashaber"))),
        )
        if cuenta is not None and (
            (deudor is not None and acreedor is not None)
            or saldo is not None
            or (debe is not None and haber is not None)
        ):
            break
    else:
        raise NoSeEntiende(
            "no encuentro la fila de títulos: hace falta la cuenta (o subcuenta) y sus saldos (deudor y acreedor, o saldo)"
        )

    def valor(fila, j):
        return fila[j] if j is not None and j < len(fila) else None

    leidas = []
    for n, fila in enumerate(filas[i + 1 :], i + 2):
        sub = re.sub(r"[\s.]", "", str(valor(fila, cuenta) or ""))
        if re.fullmatch(
            r"\d{3,12}", sub
        ):  # títulos, totales y grupos sin número, fuera
            leidas.append((n, sub, fila))
    # un listado con cuentas y sus subcuentas a la vez: la cuenta es la suma de sus subcuentas y contaría dos veces
    codigos = {sub for _, sub, _ in leidas}
    padres = {c for c in codigos if any(o != c and o.startswith(c) for o in codigos)}
    por, gastos, avisos, sumadas = defaultdict(float), defaultdict(float), [], 0
    if (deudor is None or acreedor is None) and saldo is None and (otras := [str(filas[i][j]).strip() for k, j in cols.items() if k.startswith("saldo")]):
        avisos.append(f"El saldo de cada cuenta se ha sacado de su debe menos su haber, porque no se entiende ninguna columna de saldos "
                      f"({', '.join(otras)}): si esas sumas son solo las del año, falta lo que venía de antes. Compruébalo antes de guardar.")
    for n, sub, fila in leidas:
        if sub in padres:
            continue
        try:
            if deudor is not None and acreedor is not None:
                s = _numero(valor(fila, deudor)) - _numero(valor(fila, acreedor))
            elif saldo is not None:
                s = _numero(valor(fila, saldo))
            else:
                s = _numero(valor(fila, debe)) - _numero(valor(fila, haber))
        except NoSeEntiende as e:
            raise NoSeEntiende(f"fila {n}: {e}") from None
        sumadas += 1
        if sub[0] in "67":
            gastos[_cuenta_del_plan(sub)] += s
        elif sub[0] in "12345":
            por[_cuenta_del_plan(sub)] += s
        elif round(s, 2):
            avisos.append(f"La cuenta {sub} (grupos 8 o 9) no va a la apertura.")
    if resultado := round(sum(gastos.values()), 2):
        por["129"] += resultado
        avisos.append(
            "El balance trae gastos e ingresos (no estaba cerrado): su diferencia va a resultados (129). Mira que lleve ya lo del final del año: la "
            "amortización, las existencias y, en una sociedad, su impuesto."
        )
    total = round(sum(por.values()), 2)
    if not sumadas:
        raise NoSeEntiende("no hay ninguna cuenta con número")
    if total:
        avisos.append(
            f"Los saldos no cuadran: el debe y el haber se diferencian en {_es(abs(total))} €. ¿Falta alguna cuenta? "
            "No guardes la apertura así."
        )
    sale, de_resultados = (
        [
            {
                "cuenta": c,
                "debe": _es(s) if s > 0 else "",
                "haber": _es(-s) if s < 0 else "",
            }
            for c, s in sorted(x.items())
            if round(s, 2)
        ]
        for x in (por, gastos)
    )
    return sale, de_resultados, avisos


def _es(n):
    return f"{n:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
