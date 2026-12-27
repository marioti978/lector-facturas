"""Cuentas anuales de una sociedad en el modelo de PYMES del Registro Mercantil, con los códigos de sus casillas, sacadas de la
contabilidad (`partidas`): balance (hojas BP1 y BP2), cuenta de pérdidas y ganancias (PP), propuesta de aplicación del resultado,
borrador de la memoria de pymes y de la certificación del acuerdo de aprobación.

Modelos: Resolución de 19 de mayo de 2026 de la Dirección General de Seguridad Jurídica y Fe Pública (BOE-A-2026-11581), anexo I,
modelo PYMES; los códigos y los cuadres son los de sus hojas y de su anexo III (tests de errores). Lo que no lleva el programa (intangible,
inversiones financieras, provisiones, subvenciones…) sale a cero salvo que esté en la apertura o en un asiento de ajuste.

El depósito digital (fichero DEPOSITO.XBRL con la taxonomía del PGC 2007 del ICAC, DEPOSITO.XML y su ZIP con huella SHA-256) no se
genera aquí todavía: estas cifras, con sus códigos, son las que se pasan al programa de depósito."""

import hashlib
from base64 import b64encode
from collections import defaultdict
from datetime import date

from .bandeja import quieta
from .comprobar import fecha_escrita
from .partidas import _r
from .version import AVISO

# (código, texto, nivel) del modelo; nivel 0 = total o masa, 1 = epígrafe en números romanos, 2 = partida, 3 = subpartida
ACTIVO = [
    ("11000", "A) ACTIVO NO CORRIENTE", 0),
    ("11100", "I. Inmovilizado intangible", 1),
    ("11200", "II. Inmovilizado material", 1),
    ("11300", "III. Inversiones inmobiliarias", 1),
    ("11400", "IV. Inversiones en empresas del grupo y asociadas a largo plazo", 1),
    ("11500", "V. Inversiones financieras a largo plazo", 1),
    ("11600", "VI. Activos por impuesto diferido", 1),
    ("11700", "VII. Deudores comerciales no corrientes", 1),
    ("12000", "B) ACTIVO CORRIENTE", 0),
    ("12200", "I. Existencias", 1),
    ("12300", "II. Deudores comerciales y otras cuentas a cobrar", 1),
    ("12380", "1. Clientes por ventas y prestaciones de servicios", 2),
    ("12381", "a) Clientes por ventas y prestaciones de servicios a largo plazo", 3),
    ("12382", "b) Clientes por ventas y prestaciones de servicios a corto plazo", 3),
    ("12370", "2. Accionistas (socios) por desembolsos exigidos", 2),
    ("12390", "3. Otros deudores", 2),
    ("12400", "III. Inversiones en empresas del grupo y asociadas a corto plazo", 1),
    ("12500", "IV. Inversiones financieras a corto plazo", 1),
    ("12600", "V. Periodificaciones a corto plazo", 1),
    ("12700", "VI. Efectivo y otros activos líquidos equivalentes", 1),
    ("10000", "TOTAL ACTIVO (A + B)", 0),
]
PASIVO = [
    ("20000", "A) PATRIMONIO NETO", 0),
    ("21000", "A-1) Fondos propios", 0),
    ("21100", "I. Capital", 1),
    ("21110", "1. Capital escriturado", 2),
    ("21120", "2. (Capital no exigido)", 2),
    ("21200", "II. Prima de emisión", 1),
    ("21300", "III. Reservas", 1),
    ("21350", "1. Reserva de capitalización", 2),
    ("21360", "2. Otras reservas", 2),
    ("21400", "IV. (Acciones y participaciones en patrimonio propias)", 1),
    ("21500", "V. Resultados de ejercicios anteriores", 1),
    ("21600", "VI. Otras aportaciones de socios", 1),
    ("21700", "VII. Resultado del ejercicio", 1),
    ("21800", "VIII. (Dividendo a cuenta)", 1),
    ("22000", "A-2) Ajustes en patrimonio neto", 0),
    ("23000", "A-3) Subvenciones, donaciones y legados recibidos", 0),
    ("31000", "B) PASIVO NO CORRIENTE", 0),
    ("31100", "I. Provisiones a largo plazo", 1),
    ("31200", "II. Deudas a largo plazo", 1),
    ("31220", "1. Deudas con entidades de crédito", 2),
    ("31230", "2. Acreedores por arrendamiento financiero", 2),
    ("31290", "3. Otras deudas a largo plazo", 2),
    ("31300", "III. Deudas con empresas del grupo y asociadas a largo plazo", 1),
    ("31400", "IV. Pasivos por impuesto diferido", 1),
    ("31500", "V. Periodificaciones a largo plazo", 1),
    ("31600", "VI. Acreedores comerciales no corrientes", 1),
    ("31700", "VII. Deuda con características especiales a largo plazo", 1),
    ("32000", "C) PASIVO CORRIENTE", 0),
    ("32200", "I. Provisiones a corto plazo", 1),
    ("32300", "II. Deudas a corto plazo", 1),
    ("32320", "1. Deudas con entidades de crédito", 2),
    ("32330", "2. Acreedores por arrendamiento financiero", 2),
    ("32390", "3. Otras deudas a corto plazo", 2),
    ("32400", "III. Deudas con empresas del grupo y asociadas a corto plazo", 1),
    ("32500", "IV. Acreedores comerciales y otras cuentas a pagar", 1),
    ("32580", "1. Proveedores", 2),
    ("32581", "a) Proveedores a largo plazo", 3),
    ("32582", "b) Proveedores a corto plazo", 3),
    ("32590", "2. Otros acreedores", 2),
    ("32600", "V. Periodificaciones a corto plazo", 1),
    ("32700", "VI. Deuda con características especiales a corto plazo", 1),
    ("30000", "TOTAL PATRIMONIO NETO Y PASIVO (A + B + C)", 0),
]
PYG = [
    ("40100", "1. Importe neto de la cifra de negocios", 1),
    (
        "40200",
        "2. Variación de existencias de productos terminados y en curso de fabricación",
        1,
    ),
    ("40300", "3. Trabajos realizados por la empresa para su activo", 1),
    ("40400", "4. Aprovisionamientos", 1),
    ("40500", "5. Otros ingresos de explotación", 1),
    ("40600", "6. Gastos de personal", 1),
    ("40700", "7. Otros gastos de explotación", 1),
    ("40800", "8. Amortización del inmovilizado", 1),
    ("40900", "9. Imputación de subvenciones de inmovilizado no financiero y otras", 1),
    ("41000", "10. Excesos de provisiones", 1),
    ("41100", "11. Deterioro y resultado por enajenaciones del inmovilizado", 1),
    ("41300", "12. Otros resultados", 1),
    (
        "49100",
        "A) RESULTADO DE EXPLOTACIÓN (1 + 2 + 3 + 4 + 5 + 6 + 7 + 8 + 9 + 10 + 11 + 12)",
        0,
    ),
    ("41400", "13. Ingresos financieros", 1),
    ("41500", "14. Gastos financieros", 1),
    ("41600", "15. Variación de valor razonable en instrumentos financieros", 1),
    ("41700", "16. Diferencias de cambio", 1),
    (
        "41800",
        "17. Deterioro y resultado por enajenaciones de instrumentos financieros",
        1,
    ),
    ("42100", "18. Otros ingresos y gastos de carácter financiero", 1),
    ("49200", "B) RESULTADO FINANCIERO (13 + 14 + 15 + 16 + 17 + 18)", 0),
    ("49300", "C) RESULTADO ANTES DE IMPUESTOS (A + B)", 0),
    ("41900", "19. Impuestos sobre beneficios", 1),
    ("49500", "D) RESULTADO DEL EJERCICIO (C + 19)", 0),
]

def _por_cuenta(casillas):
    return {cuenta: casilla for casilla, cuentas in casillas.items() for cuenta in cuentas.split()}


# cuentas del PGC de pymes → casilla del modelo: la columna «N.º cuentas» de los modelos del RD 1515/2007 (BOE-A-2007-19966, tercera parte). Vale
# la más larga que coincida. También las que el programa no usa solo: llegan en la apertura traída de otro programa o en un asiento de ajuste, y
# sin su casilla el balance no cuadraba. Las que dependen del signo del saldo van en DEUDORA_O_ACREEDORA.
DE_CUENTA = _por_cuenta({
    "11100": "20 280 290",
    "11200": "21 23 28 281 291",
    "11300": "22 282 292",
    "11400": "2403 2404 2413 2414 2423 2424 2493 2494 2933 2934 2943 2944 2953 2954",
    "11500": "2405 2415 2425 2495 25 26 2935 2945 2955 296 297 298",
    "11600": "474",
    "12200": "30 31 32 33 34 35 36 39 407",
    "12382": "430 431 432 433 434 435 436 437 490 493",
    "12370": "5580",
    "12390": "44 460 470 471 472 473 544",
    "12400": "5303 5304 5313 5314 5323 5324 5333 5334 5343 5344 5353 5354 5393 5394 5933 5934 5943 5944 5953 5954",
    "12500": "5305 5315 5325 5335 5345 5355 5395 540 541 542 543 545 546 547 548 549 5590 565 566 5935 5945 5955 596 597 598",
    "12600": "480 567",
    "12700": "57",
    "21110": "100 101 102",
    "21120": "103 104",
    "21200": "110",
    "21350": "1148",
    "21360": "112 113 114 119",
    "21400": "108 109",
    "21500": "120 121",
    "21600": "118",
    "21700": "129",
    "21800": "557",
    "23000": "130 131 132",
    "31100": "14",
    "31220": "170 1605",
    "31230": "174 1625",
    "31290": "171 172 173 175 176 177 179 180 185 1615 1635",
    "31300": "1603 1604 1613 1614 1623 1624 1633 1634",
    "31400": "479",
    "31500": "181",
    "32200": "499 529",
    "32320": "520 527 5105",
    "32330": "524 5125",
    "32390": "1034 1044 190 192 194 500 505 506 509 5115 5135 5145 521 522 523 525 526 528 5565 5566 5595 560 561",
    "32400": "5103 5104 5113 5114 5123 5124 5133 5134 5143 5144 5563 5564",
    "32582": "400 401 403 404 405 406",
    "32590": "41 438 465 475 476 477",
    "32600": "485 568",
})
DEUDORA_O_ACREEDORA = {  # (con saldo deudor, con saldo acreedor)
    "550": ("12390", "32390"),
    "551": ("12500", "32390"),
    "5523": ("12400", "32400"),
    "5524": ("12400", "32400"),
    "5525": ("12500", "32390"),
    "555": ("12390", "32390"),  # el modelo solo la prevé acreedora: lo que hay pagado sin explicar, con los demás deudores
}
DE_RESULTADOS = _por_cuenta({
    "40100": "70",
    "40200": "71 6930 7930",
    "40300": "73",
    "40400": "60 61 693 793",  # la 61, variación de existencias de mercaderías y materias primas: dentro de aprovisionamientos
    "40500": "740 747 75",
    "40600": "64",
    "40700": "62 631 634 636 639 65 694 695 794 7954",
    "40800": "68",
    "40900": "746",
    "41000": "795",
    "41100": "670 671 672 690 691 692 770 771 772 790 791 792",
    "41300": "678 778",
    "41400": "760 761 762 769",
    "41500": "660 661 662 664 665 669",
    "41600": "663 763",
    "41700": "668 768",
    "41800": "666 667 673 675 696 697 698 699 766 773 775 796 797 798 799",
    "41900": "630 633 638",
})

SUMAS = {  # total = suma de sus partes (anexo III)
    "11000": ["11100", "11200", "11300", "11400", "11500", "11600", "11700"],
    "12380": ["12381", "12382"],
    "12300": ["12380", "12370", "12390"],
    "12000": ["12200", "12300", "12400", "12500", "12600", "12700"],
    "10000": ["11000", "12000"],
    "21100": ["21110", "21120"],
    "21300": ["21350", "21360"],
    "21000": ["21100", "21200", "21300", "21400", "21500", "21600", "21700", "21800"],
    "20000": ["21000", "22000", "23000"],
    "31200": ["31220", "31230", "31290"],
    "31000": ["31100", "31200", "31300", "31400", "31500", "31600", "31700"],
    "32300": ["32320", "32330", "32390"],
    "32580": ["32581", "32582"],
    "32500": ["32580", "32590"],
    "32000": ["32200", "32300", "32400", "32500", "32600", "32700"],
    "30000": ["20000", "31000", "32000"],
    "49100": [
        "40100",
        "40200",
        "40300",
        "40400",
        "40500",
        "40600",
        "40700",
        "40800",
        "40900",
        "41000",
        "41100",
        "41300",
    ],
    "49200": ["41400", "41500", "41600", "41700", "41800", "42100"],
    "49300": ["49100", "49200"],
    "49500": ["49300", "41900"],
}
ORDEN_SUMAS = [
    "11000",
    "12380",
    "12300",
    "12000",
    "10000",
    "21100",
    "21300",
    "21000",
    "20000",
    "31200",
    "31000",
    "32300",
    "32580",
    "32500",
    "32000",
    "30000",
    "49100",
    "49200",
    "49300",
    "49500",
]

MEMORIA = (
    "1. Actividad de la empresa",
    "2. Bases de presentación de las cuentas anuales",
    "3. Aplicación de resultados",
    "4. Normas de registro y valoración",
    "5. Inmovilizado material, intangible e inversiones inmobiliarias",
    "6. Activos financieros",
    "7. Pasivos financieros",
    "8. Fondos propios",
    "9. Situación fiscal",
    "10. Ingresos y gastos",
    "11. Subvenciones, donaciones y legados",
    "12. Operaciones con partes vinculadas",
    "13. Otra información",
)


def _e(n):
    """Importe a la española: 1.234,56."""
    return f"{n + 0:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _casilla(cuenta, saldo):
    """La casilla del modelo de una cuenta con su saldo (deudor positivo), o None si el modelo no la tiene."""
    for largo in (4, 3, 2):
        c = cuenta[:largo]
        if c in DEUDORA_O_ACREEDORA:
            return DEUDORA_O_ACREEDORA[c][0 if saldo > 0 else 1]
        if casilla := (DE_RESULTADOS if c[0] in "67" else DE_CUENTA).get(c):
            return casilla
    return None


def cifras(asientos):
    """{código: importe} del balance y la cuenta de resultados de un año, con los signos del modelo (en el balance, el activo en positivo y
    el pasivo y el patrimonio en positivo; en la cuenta de resultados, haber positivo y debe negativo) y las sumas hechas. Y lo que no ha
    encontrado casilla."""
    saldos = defaultdict(float)
    resultados = defaultdict(float)
    for a in asientos:
        if a["orden"] == 10:  # sin el cierre
            continue
        for x in a["apuntes"]:
            if x["cuenta"][0] in "67":
                if a["orden"] != 9:  # sin la regularización
                    resultados[x["cuenta"]] += x["debe"] - x["haber"]
            else:
                saldos[x["cuenta"]] += x["debe"] - x["haber"]
    c, sin_casilla = defaultdict(float), []
    for cuenta, s in saldos.items():
        s = _r(s)
        if not s:
            continue
        casilla = _casilla(cuenta, s)
        if casilla is None:
            sin_casilla.append(cuenta)
            continue
        c[casilla] += (
            s if casilla[0] == "1" else -s
        )  # el pasivo y el patrimonio, en positivo
    for cuenta, s in resultados.items():
        casilla = _casilla(cuenta, s)
        if casilla is None:
            sin_casilla.append(cuenta)
            continue
        c[casilla] -= s  # haber positivo
    for total in ORDEN_SUMAS:
        c[total] = sum(c[p] for p in SUMAS[total])
    return {k: _r(v) for k, v in c.items()}, sorted(set(sin_casilla))


def _a_la_legal(beneficio, capital, reserva):
    """Lo que de ese beneficio tiene que ir a la reserva legal: el 10 % «en todo caso», hasta que llegue al 20 % del capital (art. 274 de la Ley de Sociedades de Capital), y, en una limitada
    con menos de 3.000 € de capital, el 20 % hasta que los dos sumen 3.000 € (art. 4.1). La que pida más: con 1 € de capital, la segunda (salían 0,20 €); con 2.900 €, pasados los primeros
    100 €, la otra."""
    def van(pct, hasta):
        return _r(min(beneficio * pct / 100, max(0, hasta - reserva)))
    return max(van(10, capital * .2), van(20, 3000 - capital) if 0 < capital < 3000 else 0)


def aplicacion(resultado, capital, reserva_legal=0, negativos=0, capitalizacion=0, nivelacion=0):
    """Propuesta de aplicación del resultado (art. 273 y 274 de la Ley de Sociedades de Capital): con beneficio, primero compensar las pérdidas
    de años anteriores y lo que toca a la reserva legal (`_a_la_legal`); luego la reserva de capitalización que pide el 200
    (art. 25.1.b de la ley del impuesto, cuenta 1148) y la de nivelación (art. 105.3, cuenta 1149); el resto, a reservas voluntarias. Con pérdida, a resultados negativos de ejercicios
    anteriores. [(destino, cuenta, importe)]."""
    if resultado <= 0:
        return (
            [("A resultados negativos de ejercicios anteriores", "121", _r(-resultado))]
            if resultado
            else []
        )
    sale, queda = [], resultado
    if negativos > 0:
        x = _r(min(queda, negativos))
        sale.append(
            ("A compensar resultados negativos de ejercicios anteriores", "121", x)
        )
        queda = _r(queda - x)
    if (x := _a_la_legal(queda, capital, reserva_legal)) > 0:
        sale.append(("A reserva legal", "112", x))
        queda = _r(queda - x)
    if queda > 0 and capitalizacion > 0:
        x = _r(min(queda, capitalizacion))
        sale.append(("A reserva de capitalización (indisponible)", "1148", x))
        queda = _r(queda - x)
    if queda > 0 and nivelacion > 0:
        x = _r(min(queda, nivelacion))
        sale.append(("A reserva de nivelación (indisponible)", "1149", x))
        queda = _r(queda - x)
    if queda > 0:
        sale.append(("A reservas voluntarias", "113", queda))
    return sale


# A dónde puede ir un beneficio, por el orden en que se enseña
DESTINOS = (("121", "A compensar resultados negativos de ejercicios anteriores"), ("112", "A reserva legal"), ("1148", "A reserva de capitalización (indisponible)"),
            ("1149", "A reserva de nivelación (indisponible)"), ("113", "A reservas voluntarias"), ("526", "A dividendos"), ("120", "A remanente"))
RETENCION_DIVIDENDO = 19  # art. 101.4 de la Ley del IRPF


def repartir(escrito, propuesta, resultado):
    """(filas [(destino, cuenta, importe)], lo que se retiene del dividendo, error): cómo se aplica un beneficio. Si se ha escrito lo que acuerda la junta («Aplicación del
    resultado»: {«filas»: {cuenta: importe}, «retencion»: importe, en blanco el 19 %}), eso; si no, la propuesta (`aplicacion`). Si lo escrito ya no suma el resultado porque
    las cuentas han cambiado después, la diferencia va a reservas voluntarias, y se dice."""
    from .importes import cantidad

    if resultado <= 0 or not (escrito or {}).get("filas"):
        return propuesta, 0, ""
    va = {c: _r(cantidad(escrito["filas"].get(c) or "0") or 0) for c, _ in DESTINOS}
    error, dif = "", _r(resultado - sum(va.values()))
    if dif:
        error = (f"El reparto del resultado que está escrito suma {_e(sum(va.values()))} € y el resultado es de {_e(resultado)} €: "
                 + (f"faltan {_e(dif)} € por repartir" if dif > 0 else f"sobran {_e(-dif)} €") + ". Corrígelo en «Aplicación del resultado».")
        va["113"] = _r(va["113"] + dif)
        if va["113"] < 0:
            return propuesta, 0, error
    dado, suya = va["526"], cantidad(escrito["retencion"]) if str(escrito.get("retencion") or "").strip() else None
    return [(t, c, va[c]) for c, t in DESTINOS if va[c]], min(dado, _r(dado * RETENCION_DIVIDENDO / 100) if suya is None else _r(suya)), error


def avisos_reparto(filas, propuesta, c, capital):
    """[texto] de lo que la ley no deja, o pide y no está, en el reparto que se ha escrito. `c`: las casillas del balance."""
    va, pide = ({cuenta: i for _, cuenta, i in x} for x in (filas, propuesta))
    sale = []
    if _r(pide.get("112", 0) - va.get("112", 0)) > 0:
        diezmo = (sum(pide.values()) - pide.get("121", 0)) / 10  # cuál de las dos reglas pide más (`_a_la_legal`)
        cuanto = ("el 20 % del beneficio, hasta que con el capital sume 3.000 €: art. 4.1" if 0 < capital < 3000 and (capital <= 2500 or pide["112"] > diezmo) else
                  "el 10 % del beneficio, hasta que llegue al 20 % del capital: art. 274")
        sale.append(f"A la reserva legal tienen que ir {_e(pide['112'])} € ({cuanto} de la Ley de Sociedades de Capital) y el reparto lleva {_e(va.get('112', 0))} €.")
    if va.get("526") and (queda := _r(c.get("20000", 0) - va["526"])) < capital:
        sale.append(f"Con ese dividendo el patrimonio neto se queda en {_e(queda)} €, menos que el capital ({_e(capital)} €): no se puede repartir (art. 273.2 de la Ley de Sociedades de "
                    "Capital).")
    for cuenta, cual, norma in (("1148", "capitalización", "25.1"), ("1149", "nivelación", "105.3")):
        if _r(pide.get(cuenta, 0) - va.get(cuenta, 0)) > 0:
            sale.append(f"El 200 aplica una reserva de {cual} que pide dotar {_e(pide[cuenta])} € con este resultado (art. {norma} de la Ley del Impuesto sobre Sociedades), y el reparto lleva "
                        f"{_e(va.get(cuenta, 0))} €.")
    return sale


def comprobar(c):
    """Los cuadres del anexo III que dependen de las cifras: activo = patrimonio neto y pasivo, resultado del balance = el de la cuenta de
    resultados, y cada total con sus partes. [texto del error]."""
    errores = []
    if abs(c.get("10000", 0) - c.get("30000", 0)) > 0.005:
        errores.append(
            f"El total activo ({c.get('10000', 0)}) no es igual al total patrimonio neto y pasivo ({c.get('30000', 0)})."
        )
    if abs(c.get("21700", 0) - c.get("49500", 0)) > 0.005:
        errores.append(
            f"El resultado del balance (21700: {c.get('21700', 0)}) no coincide con el de la cuenta de pérdidas y ganancias (49500: {c.get('49500', 0)})."
        )
    for total, partes in SUMAS.items():
        if abs(c.get(total, 0) - sum(c.get(p, 0) for p in partes)) > 0.005:
            errores.append(f"La casilla {total} no es la suma de {', '.join(partes)}.")
    return errores


@quieta
def preparar(b, año):
    """Todo lo de las cuentas anuales de `año` de una sociedad: {"actual", "anterior", "aplicacion", "reparto", "memoria", "errores", "avisos", "pendiente", "datos"}.
    `aplicacion`: el reparto del resultado que va a la memoria, a la certificación y al depósito; `reparto`: de dónde sale, para escribirlo. `pendiente`: lo que falta por
    mirar y puede cambiar las cuentas o el depósito ([{«texto», «donde»}]). `datos`: los del depósito y lo que se certifica (`deposito.leer_datos`). `memoria`: el borrador
    del programa; `memoria_final`: con lo que ha escrito en ella una persona."""
    from . import partidas as P

    r = P.llevar(b, año)
    if not r["impuesto"]:
        raise P.NoSeLleva(
            "Las cuentas anuales para el Registro Mercantil son de las sociedades mercantiles: este cliente no lo es (en «Datos del año», «Forma»)."
        )
    actual, sin = cifras(r["asientos"])
    anterior = None
    if r["apertura"].startswith("Cierre de"):
        anterior, _ = cifras(P.llevar(b, año - 1)["asientos"])
    elif r["apertura"] == "Escrita a mano" and b.hoja(año).get("pyg_anterior"):  # se llevó con otro programa: su balance es la apertura, y sus resultados están escritos con ella
        anterior, _ = cifras([{"orden": 1, "apuntes": [{"cuenta": c, "debe": max(0, v), "haber": max(0, -v)} for c, v in
                                                       (*P.leer_apertura(b.hoja(año)["apertura"])[0], *P.leer_apertura(b.hoja(año)["pyg_anterior"], "67")[0])]}])
    d = b.hoja(año).get("datos", {})
    from .deposito import leer_datos, memoria_de
    from .importes import cantidad

    capital = cantidad(d.get("capital") or "0") or 0
    saldos = {
        s["cuenta"]: s["acreedor"] - s["deudor"]
        for s in P.sumas_y_saldos(r["asientos"], antes_de_cerrar=False)
    }
    propuesta = aplicacion(
        actual.get("49500", 0), capital, saldos.get("112", 0), -saldos.get("121", 0),
        ((r.get("impuesto") or {}).get("200") or {}).get("capitalizacion", 0),
        ((r.get("impuesto") or {}).get("200") or {}).get("nivelacion", 0),
    )
    resultado, escrito = actual.get("49500", 0), b.hoja(año).get("aplicacion") or {}
    filas, retencion, descuadre = repartir(escrito, propuesta, resultado)
    reparto = {"resultado": resultado, "filas": filas, "propuesta": propuesta, "escrito": bool(escrito.get("filas")), "retencion": retencion, "error": descuadre,
               "avisos": avisos_reparto(filas, propuesta, actual, capital) if escrito.get("filas") and resultado > 0 else []}
    avisos, aqui = list(r["avisos"]), f"/contabilidad#{año}"
    malas = [c["que"] for c in r["comprobaciones"] if not c["cuadra"]]
    pendiente = [*r["pendiente"], *([{"texto": f"La contabilidad no cuadra con los modelos: {'; '.join(malas)}.", "donde": f"{aqui}/cuadres"}] if malas else []),
                 *({"texto": x["texto"], "donde": f"{aqui}/apertura"} for x in r["cotejo"]), *({"texto": x, "donde": f"{aqui}/reparto"} for x in reparto["avisos"])]
    sin_anterior = ""
    if anterior is None and not str(d.get("constitucion") or "").startswith(str(año)):
        sin_anterior = (f"Falta la columna de {año - 1}, que va en cada partida al lado de la de {año} (regla 1 de las normas comunes a las cuentas anuales del plan de pymes): tráela con la apertura, "
                        f"del balance de sumas y saldos del otro programa antes de cerrar {año - 1}. Si la sociedad es de {año}, escribe su fecha de constitución en «Datos del año».")
        pendiente.append({"texto": sin_anterior, "donde": f"{aqui}/apertura"})
    if sin:
        avisos.append(f"Cuentas sin casilla en el modelo de pymes: {', '.join(sin)}. Revísalas antes de presentar.")
    if not capital:
        avisos.append("Falta el capital social en «Datos del año».")
    if actual.get("12700", 0) < 0:
        avisos.append("El efectivo sale negativo: falta el extracto del banco, su saldo de apertura o algún cobro. No se puede presentar así.")
    borrador = memoria(b, año, r, actual, filas, anterior is not None)
    return {
        "negocio": b.negocio,
        "año": año,
        "actual": actual,
        "anterior": anterior,
        "sin_anterior": sin_anterior,
        "aplicacion": filas,
        "reparto": reparto,
        "errores": comprobar(actual) + [descuadre] * bool(descuadre),
        "avisos": avisos,
        "pendiente": pendiente,
        "memoria": borrador,
        "memoria_final": memoria_de(b.hoja(año), borrador)[0],
        "datos": leer_datos(b.hoja(año).get("deposito"), año)[0],
        "impuesto": r["impuesto"],
        "constitucion": str(d.get("constitucion") or ""),  # el primer ejercicio empieza ese día (fechas del depósito)
    }


def _demas(c, casillas):
    """« Fianzas…: 300,00 €.» de esas casillas que no van a cero, con el nombre que tienen en el modelo."""
    nombres = {k: t.split(" ", 1)[1] for k, t, _ in (*ACTIVO, *PASIVO, *PYG)}
    return "".join(f" {nombres[k]}: {_e(c[k])} €." for k in casillas.split() if c.get(k))


def memoria(b, año, r, c, propuesta, con_anterior):
    """Borrador de la memoria de pymes: [(apartado, texto)]. Lo que el programa sabe va escrito; lo demás, marcado con [completar]. `con_anterior`: si las
    cuentas llevan al lado las del año anterior."""
    from . import bienes as inversiones

    n = b.negocio
    d = b.hoja(año).get("datos", {})
    dep = b.hoja(año).get("deposito") or {}
    empleados = "[completar]"
    if dep.get("fijos") and dep.get("no_fijos"):  # lo que se ha escrito en los datos del depósito
        empleados = f"{dep['fijos']} con contrato fijo y {dep['no_fijos']} no fijo"
    bienes, _ = inversiones.leer(b.bienes["lista"], sociedad=True)
    m200 = r["impuesto"]["200"]
    lineas_bienes = []
    fin = date(año, 12, 31)

    def de_baja(x):
        return f" ({inversiones.MOTIVOS[x['motivo']].lower()})" if x["motivo"] else ""

    def de_que(t):  # los gastos que no se deducen y los ingresos que no tributan, uno a uno
        de = m200["aumentos"] if t.startswith("Aumentos") else m200["disminuciones"] if t.startswith("Disminuciones") else []
        return " (" + "; ".join(f"{que}: {_e(n)} €" for que, n in de) + ")" if de else ""

    for x in bienes:
        if x["desde"] > fin or (x["hasta"] and x["hasta"].year < año):
            continue  # comprado después, o dado de baja en un año anterior: no es del inmovilizado de este ejercicio
        ya = inversiones.acumulado(x, fin)
        lineas_bienes.append(
            f"{x['nombre']}: valor {_e(x['valor'])} €, en uso desde el {fecha_escrita(x['desde'])}, amortizado al {x['porcentaje']} % anual; "
            f"amortización acumulada a 31-12-{año}: {_e(ya)} €." + (f" Dado de baja el {fecha_escrita(x['hasta'])}{de_baja(x)}." if x["hasta"] and x["hasta"] <= fin else "")
        )
    texto = {
        "1. Actividad de la empresa": f"{n.get('nombre', '')} (NIF {n.get('nif', '')}), constituida el {fecha_escrita(d.get('constitucion') or '[completar]')}, con domicilio en "
        f"{', '.join(x for x in (dep.get('domicilio'), dep.get('cp'), dep.get('municipio')) if x) or '[completar]'}. Actividad principal: "
        f"{dep.get('actividad') or '[completar]'} (CNAE {dep.get('cnae') or '[completar]'}).",
        "2. Bases de presentación de las cuentas anuales": "Las cuentas anuales se han formulado a partir de los registros contables de la sociedad, aplicando el "
        "Plan General de Contabilidad de Pequeñas y Medianas Empresas (Real Decreto 1515/2007), para mostrar la imagen fiel del "
        "patrimonio, de la situación financiera y de los resultados. Se presentan en euros. "
        + (
            "Se comparan con las del ejercicio anterior."
            if con_anterior
            else "Es el primer ejercicio de la sociedad: no hay uno anterior con el que compararlas."
            if str(d.get("constitucion") or "").startswith(str(año))
            else "[completar: comparación con el ejercicio anterior, si se llevó con otro programa]"
        ),
        "3. Aplicación de resultados": "Propuesta de aplicación del resultado del ejercicio ("
        + f"{_e(c.get('49500', 0))} €): "
        + (
            "; ".join(f"{t}: {_e(i)} €" for t, _, i in propuesta)
            or "no hay resultado que aplicar"
        )
        + ".",
        "4. Normas de registro y valoración": "Inmovilizado material: a su precio de adquisición, amortizado linealmente según la tabla de coeficientes del "
        "Impuesto sobre Sociedades. Créditos y débitos comerciales: por su valor nominal. Impuesto sobre beneficios: impuesto "
        "corriente del ejercicio" + (", más el diferido de la reserva de nivelación (pasivo por diferencias temporarias imponibles, que se "
        "revierte al sumarse a la base lo minorado)" if c.get("31400") or m200.get("diferido") or m200.get("diferido_liberado") else "")
        + ". Ingresos y gastos: por el principio de devengo. [revisar y completar]",
        "5. Inmovilizado material, intangible e inversiones inmobiliarias": " ".join(
            lineas_bienes
        )
        or ("[completar: el inmovilizado, que no está en «Bienes de inversión».]" + _demas(c, "11100 11200 11300") if any(c.get(k) for k in ("11100", "11200", "11300"))
            else "La sociedad no tiene inmovilizado."),
        "6. Activos financieros": f"Clientes a corto plazo: {_e(c.get('12382', 0))} €. Otros deudores: {_e(c.get('12390', 0))} €. Efectivo: {_e(c.get('12700', 0))} €."
        + _demas(c, "11400 11500 12370 12400 12500"),
        "7. Pasivos financieros": f"Deudas con entidades de crédito a largo plazo: {_e(c.get('31220', 0))} €. Proveedores: {_e(c.get('32582', 0))} €. "
        f"Otros acreedores (Hacienda, Seguridad Social, personal y acreedores por servicios): {_e(c.get('32590', 0))} €."
        + _demas(c, "31230 31290 31300 32320 32330 32390 32400") + " "
        "[completar: vencimientos y garantías, si hay deudas a largo plazo]",
        "8. Fondos propios": f"Capital social escriturado: {_e(c.get('21110', 0))} €, [completar: número y valor nominal de las participaciones].",
        "9. Situación fiscal": "Conciliación del resultado contable con la base imponible del Impuesto sobre Sociedades: "
        + "; ".join(f"{t}: {_e(i)} €" + de_que(t) for t, i in m200["filas"][: next((n + 1 for n, (t, _) in enumerate(m200["filas"]) if t == "Base imponible"), 5)])
        + f". Cuota íntegra: {_e(m200['integra'])} €"
        + (f"; cuota líquida (tras bonificaciones y deducciones): {_e(m200['liquida'])} €" if m200.get("liquida", m200["integra"]) != m200["integra"] else "")
        + "."
        + (f" Reserva de capitalización dotada con el resultado: {_e(m200['capitalizacion'])} € (indisponible 3 años, art. 25 de la ley del impuesto)."
           if m200.get("capitalizacion") else "")
        + (f" Reserva de nivelación dotada con el resultado: {_e(m200['nivelacion'])} € (art. 105)." if m200.get("nivelacion") else ""),
        "10. Ingresos y gastos": f"Aprovisionamientos: {_e(-c.get('40400', 0))} €. Gastos de personal: {_e(-c.get('40600', 0))} € [completar: desglose de "
        f"sueldos y cargas sociales]. Otros gastos de explotación: {_e(-c.get('40700', 0))} €.",
        "11. Subvenciones, donaciones y legados": "[completar: de quién y para qué son.]" + _demas(c, "23000 40900") if c.get("23000") or c.get("40900")
        else "La sociedad no ha recibido subvenciones, donaciones ni legados. [revisar]",
        "12. Operaciones con partes vinculadas": "[completar: operaciones con socios y administradores, y retribuciones del órgano de administración]",
        "13. Otra información": f"Número medio de personas empleadas: {empleados}. Período medio de pago a proveedores: {dep['pmp'] + ' días' if dep.get('pmp') else '[completar]'}.",
    }
    return [(t, texto[t]) for t in MEMORIA]


CARGOS = {  # quién puede certificar (art. 109 del Reglamento del Registro Mercantil)
    "administrador": "que tiene el cargo de administrador único de",
    "solidario": "que tiene el cargo de administrador solidario de",
    "mancomunados": "que tienen los cargos de administradores mancomunados de",
    "secretario": "que tiene el cargo de secretario del consejo de administración de",
    "socio": "socio único de",
}


def certificacion(r, d=None, huella=""):
    """La certificación del acuerdo que aprueba las cuentas y aplica el resultado, por extracto y con lo que piden los arts. 97 a 99, 109, 112 y 366 del Reglamento del Registro
    Mercantil. `d`: los datos del depósito (`deposito.leer_datos`), con lo que se certifica (`deposito.JUNTA`); lo que no está sale entre corchetes, y así solo va en el Excel.
    La reformulación del Real Decreto-ley 4/2025, que la Resolución de los modelos manda decir a quien la usó, solo era para las cuentas de 2024."""
    from .deposito import JUNTA

    n, año, d = r["negocio"], r["año"], d or {}

    def dato(k):
        texto, que = next((texto, que) for c, texto, que, _ in JUNTA if c == k)
        return f"[{texto[0].lower()}{texto[1:]}]" if not d.get(k) else fecha_escrita(d[k]) if que == "fecha" else d[k]

    quien, varios, unico = dato("certifica"), d.get("cargo") == "mancomunados", d.get("junta") == "unico"
    del_dia = f"Que el {dato('junta_fecha')}, en {dato('junta_lugar')}, "
    asunto = f"la aprobación de las cuentas del ejercicio {año} y la aplicación de su resultado"
    if unico:
        como, firma = {"el": ("personalmente", "su firma"), "representante": ("por medio de un representante", "la firma de este")}.get(
            d.get("decidio"), ("[personalmente o por medio de un representante]", "su firma"))
        reunion = del_dia + (f"el socio único de la sociedad, que ejerce las competencias de la junta general (artículo 15 de la Ley de Sociedades de Capital), decidió, {como}, sobre {asunto}, "
                             f"y así consta en un acta que lleva {firma}.")
    elif d.get("junta") == "convocada":
        lista = {"acta": "al principio del acta", "anejo": "en una hoja aparte, unida al acta", "fichero": "en un fichero"}.get(d.get("lista"), "[al principio del acta, en una hoja aparte o en un fichero]")
        reunion = del_dia + (f"se celebró la junta general de socios, con {asunto} en el orden del día. Se convocó así: {dato('convocatoria').rstrip('.')}. El texto de la convocatoria es este: "
                             f"«{dato('convocatoria_texto').strip('«»')}». Se hizo la lista de asistentes, que está {lista}: entre presentes y representados sumaban el {dato('asistencia')} % del capital social.")
    else:
        reunion = del_dia + ("se celebró la junta general de socios " + ("con carácter universal, con todo el capital presente o representado" if d.get("junta") else "[universal o convocada]")
                             + f" y con {asunto} en el orden del día. En el acta figuran el nombre y la firma de los asistentes, socios o representantes de socios.")
    votada = "" if unico else {"unanimidad": " por unanimidad", "mayoria": f" por mayoría, con el voto a favor del {dato('a_favor')} % del capital social,"}.get(d.get("votos"), " por [unanimidad o mayoría]")
    reparto = "; ".join(f"{t[0].lower()}{t[1:]}, {_e(i)} €" for t, _, i in r["aplicacion"]) or "no hay resultado que aplicar"
    firman = ", ".join(d.get("administradores") or []) or "[sus nombres]"
    puntos = [
        reunion,
        f"Que se aprobaron{votada} las cuentas anuales del ejercicio {año}, cerrado el 31/12/{año}: balance, cuenta de pérdidas y ganancias y memoria. Las formularon los administradores en el modelo "
        "de pymes porque la sociedad cumple las condiciones del artículo 2 del Plan General de Contabilidad de Pequeñas y Medianas Empresas (Real Decreto 1515/2007).",
        f"Que se aprobó también la aplicación del resultado del ejercicio, de {_e(r['actual'].get('49500', 0))} €: {reparto}.",
        "Que esas cuentas son las que se presentan para su depósito" + (f", identificadas con la huella digital SHA-256 {huella}" if huella else "")
        + f", y que están firmadas por todos los administradores: {firman}.",
        "Que la sociedad no está obligada a auditar sus cuentas (artículo 263 de la Ley de Sociedades de Capital) ni se ha nombrado un auditor a petición de la minoría." if d.get("auditoria") == "no"
        else "[Si la sociedad audita sus cuentas.]",
        *([] if unico else ["Que el acta la aprobó la propia junta al acabar la reunión, ese mismo día." if d.get("acta") == "junta" else
                            f"Que el acta la aprobaron, el {dato('acta_fecha')}, el presidente de la junta y dos socios interventores." if d.get("acta") else "[Cómo se aprobó el acta.]"]),
    ]
    presidente = f", con el visto bueno de su presidente, {dato('presidente')}" if d.get("cargo") == "secretario" else ""
    return "\n\n".join([
        f"{quien}, {CARGOS.get(d.get('cargo'), '[su cargo] de')} {n.get('nombre', '')}, con NIF {n.get('nif', '')}, {'CERTIFICAN' if varios else 'CERTIFICA'}{presidente}:",
        *(f"{i}. {x}" for i, x in enumerate(puntos, 1)),
        f"Y para que conste, se expide esta certificación en {dato('junta_lugar')}, el {dato('expedida')}.",
        f"{'Firman' if varios else 'Firma'}: {quien}" + (f"\n\nVisto bueno del presidente: {dato('presidente')}" if presidente else ""),
    ])


def huella(fichero):
    """Huella digital del ZIP del depósito: SHA-256 en Base64 (anexo II)."""
    return b64encode(hashlib.sha256(open(fichero, "rb").read()).digest()).decode()


def excel(f, ca):
    """Las cuentas anuales en Excel: balance y cuenta de resultados con sus códigos, aplicación, memoria, certificación y cuadres."""
    import openpyxl

    from .libros import letra, sin_formulas
    from .partidas_excel import _fila, _hoja, _pies

    año, nombre, nif = ca["año"], ca["negocio"].get("nombre", ""), ca["negocio"].get("nif", "")
    antes = ca["anterior"] or {}
    wb = openpyxl.Workbook()
    ws = _hoja(wb, "Comprobaciones", (100,), primera=True)
    _fila(ws, f"{nombre} (NIF {nif}): cuentas anuales de {año}, modelo de PYMES", negrita=True)
    _fila(ws, f"{AVISO} Para la junta y el depósito en el Registro Mercantil (modelos de la Resolución de 19 de mayo de 2026, "
              "BOE-A-2026-11581). Los códigos son los de las casillas del modelo.")
    _fila(ws)
    _fila(ws, "Cuadres del modelo (anexo III)", cabecera=True)
    for e in ca["errores"] or ["Todo cuadra: activo = patrimonio neto y pasivo, el resultado del balance es el de la cuenta de resultados y cada total "
                               "es la suma de sus partes."]:
        _fila(ws, e)
    _fila(ws)
    if ca["pendiente"]:
        _fila(ws, "Falta por mirar, y puede cambiar estas cuentas", cabecera=True)
        for x in ca["pendiente"]:
            _fila(ws, x["texto"])
        _fila(ws)
    _fila(ws, "Avisos", cabecera=True)
    for a in ca["avisos"] or ["Ninguno."]:
        _fila(ws, a)

    for titulo, lineas in (("Balance", [("ACTIVO", None, 0)] + ACTIVO + [("PATRIMONIO NETO Y PASIVO", None, 0)] + PASIVO), ("Pérdidas y ganancias", PYG)):
        ws = _hoja(wb, titulo, (9, 70, 16, 16))
        _fila(ws, "Código", titulo.upper() if titulo == "Balance" else "(DEBE) / HABER", f"Ejercicio {año}", f"Ejercicio {año - 1}", cabecera=True)
        for linea in lineas:
            if linea[1] is None:
                _fila(ws, None, linea[0], None, None, negrita=True, suave=True)
                continue
            codigo, texto, nivel = linea
            _fila(ws, codigo, texto, ca["actual"].get(codigo, 0), antes.get(codigo) if ca["anterior"] else None, negrita=nivel == 0)
            ws.cell(ws.max_row, 2).font = letra(bold=nivel <= 1, italic=nivel == 3)

    ws = _hoja(wb, "Aplicación del resultado", (60, 9, 16))
    _fila(ws, "Base de reparto", None, "Importe", cabecera=True)
    _fila(ws, "Pérdidas y ganancias del ejercicio", None, ca["actual"].get("49500", 0))
    _fila(ws)
    _fila(ws, "Aplicación" if ca["reparto"]["escrito"] else "Aplicación (propuesta)", "Cuenta", "Importe", cabecera=True)
    for t, cuenta, importe in ca["aplicacion"]:
        _fila(ws, t, cuenta, importe)
    if ca["reparto"]["retencion"]:
        _fila(ws, "Del dividendo se retiene a los socios (modelo 123)", "4751", ca["reparto"]["retencion"])

    ws = _hoja(wb, "Memoria", (30, 100))
    _fila(ws, "Apartado", "Texto (lo que va entre corchetes, completarlo)", cabecera=True)
    for t, texto in ca["memoria_final"]:
        _fila(ws, t, texto)

    ws = _hoja(wb, "Certificación", (110,))
    for parrafo in certificacion(ca, ca["datos"]).split("\n\n"):
        _fila(ws, parrafo)
    _pies(wb)
    sin_formulas(wb).save(f)  # lo escrito en la memoria que empiece por «=» es texto, no una fórmula
    return f
