"""Impuesto sobre Sociedades de una sociedad pequeña: borrador del 200 (anual) y de los pagos fraccionados del 202.

Tipos de gravamen (Ley 27/2014, art. 29, y su disposición transitoria cuadragésima cuarta, según la Ley 7/2024), comprobados en el manual
de Sociedades 2025 de la Agencia Tributaria (cuadro de tipos, actualizado el 2-jun-2026):

- Cifra de negocios del año anterior de menos de 1 millón (microempresa): hasta 50.000 € de base, 21 % (2025), 19 % (2026), 17 % (2027 y
  siguientes); el resto, 22 %, 21 % y 20 %. En el primer ejercicio de una sociedad constituida ese año, el tramo es 50.000 € por los días
  que dura entre 365 (art. 29.1); en los 202 del art. 40.3 sigue entero.
- Reducida dimensión (art. 101: menos de 10 millones): 24 % (2025), 23 % (2026), 22 % (2027), 21 % (2028) y 20 % después.
- Nueva creación, el primer periodo con base positiva y el siguiente: 15 %. Entidad patrimonial: 25 %, sin tipos reducidos. General: 25 %.

Base imponible: resultado contable antes del impuesto, más los gastos que no son deducibles (art. 15: la parte de las facturas que no es del
negocio, los donativos, las multas y lo que se marque «no se deduce» en un gasto sin factura o en un asiento de ajuste), menos los ingresos
que no tributan (un ajuste con esa marca que sube el resultado) y menos las bases negativas de años anteriores, con el límite del 70 % de la
base previa salvo el primer millón (art. 26); sin límite en los tres primeros años desde la constitución. Las diferencias que no pasan por la
contabilidad (la libertad de amortización, por ejemplo) no se llevan: piden su impuesto diferido.

Reserva de capitalización (art. 25, en su redacción para periodos desde 2025, leída en el BOE el 19-dic-2026): si se pide, reduce la base
el 20 % del incremento de los fondos propios (23 %, 26,5 % o 30 % si la plantilla media sube del 2 al 5 %, del 5 al 10 % o más del 10 %),
con el límite del 20 % de la base previa (25 % con cifra de negocios de menos de 1 millón); lo que no cabe se aplica en los 2 años
siguientes. Obliga a dotar una reserva indisponible (1148; el PGC no le da cuenta propia) por el importe de la reducción y a mantener el incremento 3 años. El límite del
70 % de la compensación de bases negativas se mide sobre la base previa a la reserva (art. 26.1).

Cuota: la íntegra, menos las bonificaciones y las deducciones escritas en «Datos del año»; las deducciones, con el límite conjunto del 25 %
de la cuota íntegra menos las bonificaciones (art. 39.1); lo que no cabe queda para años siguientes. No se calcula cada deducción (I+D,
donativos, empleo…): se escribe su importe.

Pagos fraccionados, modalidad del art. 40.3 (obligatoria desde 6 millones de cifra de negocios, o por opción en el 036): la base imponible
de los 3, 9 u 11 primeros meses por 5/7 del tipo redondeado por defecto (17 % al 25 %, 16 % al 23 %…), menos retenciones y pagos
anteriores del año. Con la escala de las microempresas, cada tramo con su porcentaje (casillas 20 a 25 del 202) y el tramo de 50.000 €
entero: no se ha encontrado norma que lo reparta por meses, y se avisa. Desde 10 millones (DA 14.ª), 19/20 del tipo redondeado por
exceso (24 %) y nunca menos del 23 % del resultado contable positivo de esos meses, menos los pagos anteriores.

Pagos fraccionados (art. 40.2, cifra de negocios de menos de 6 millones): el 18 % de la cuota íntegra del último 200 vencido menos sus
deducciones, bonificaciones, retenciones e ingresos a cuenta. En abril vale el 200 de hace dos años (el del año anterior aún no ha vencido);
en octubre y diciembre, el del año anterior: la base de abril es, así, la de octubre y diciembre del año anterior. La que hace falta y no se sabe se
dice (`bases_202`), en vez de dar el pago por cero. Plazos: del 1 al 20 de abril, octubre y diciembre; el 200, del 1 al 25 de julio del año
siguiente (ejercicio igual al año natural)."""

from datetime import date

from .importes import eur as _eur

MICRO = {2025: (21, 22), 2026: (19, 21)}  # desde 2027, 17 y 20 (art. 29.1)
REDUCIDA = {2025: 24, 2026: 23, 2027: 22, 2028: 21}  # desde 2029, 20
TRAMO_MICRO = 50000
PAGO_202 = 18
LIMITE_202 = 6_000_000  # desde ahí, modalidad del art. 40.3 (no se calcula aquí)


def _r(n):
    return round(n + 0, 2)


def tipo(año, d, base):
    """(cuota íntegra, explicación del tipo aplicado)."""
    if base <= 0:
        return 0.0, "sin base positiva"
    if d.get("patrimonial"):
        return _r(base * 0.25), "entidad patrimonial: 25 %"
    if d.get("nueva_creacion"):
        return _r(base * 0.15), "nueva creación: 15 %"
    incn = d.get("incn_anterior")
    if incn is None:
        return (
            _r(base * 0.25),
            "25 % (falta la cifra de negocios del año anterior para aplicar un tipo reducido)",
        )
    if incn < 1_000_000:
        a, b = MICRO.get(año, (17, 20))
        tramo, hasta = TRAMO_MICRO, "50.000 €"
        nace = d.get("constitucion")
        if nace and nace.year == año and (dias := (date(año, 12, 31) - nace).days + 1) < 365:
            # art. 29.1: en un periodo de menos de un año, el tramo es 50.000 € por sus días entre 365 (el primer ejercicio de la sociedad)
            tramo = _r(TRAMO_MICRO * dias / 365)
            hasta = f"{_eur(tramo)} (50.000 € por los {dias} días del primer ejercicio entre 365)"
        return _r(
            min(base, tramo) * a / 100 + max(0, base - tramo) * b / 100
        ), f"microempresa: {a} % hasta {hasta} y {b} % el resto"
    if incn < 10_000_000:
        t = REDUCIDA.get(año, 20)
        return _r(base * t / 100), f"reducida dimensión: {t} %"
    return _r(base * 0.25), "tipo general: 25 %"


LIMITE_DEDUCCIONES = 25  # art. 39.1: % de la cuota íntegra menos bonificaciones


def porcentaje_capitalizacion(d):
    """(porcentaje del incremento de fondos propios, explicación) según lo que sube la plantilla media (art. 25.1)."""
    ahora, antes = d.get("plantilla"), d.get("plantilla_antes")
    if not ahora or not antes:
        return 20, "20 % (sin datos de plantilla media)"
    sube = round((ahora - antes) / antes * 100, 6)  # «un mínimo de un 2 por ciento sin superar un 5»; «entre un 5 y un 10»; «superior a un 10»
    if sube > 10:
        return 30, f"30 % (la plantilla media sube un {sube:.1f} %)"
    if sube > 5:
        return 26.5, f"26,5 % (la plantilla media sube un {sube:.1f} %)"
    if sube >= 2:
        return 23, f"23 % (la plantilla media sube un {sube:.1f} %)"
    return 20, "20 %"


def capitalizacion(d, previa, incremento):
    """Reserva de capitalización: {"derecho" (de este año), "aplica", "queda" (para los 2 años siguientes), "texto"}."""
    pendiente = d.get("capitalizacion_pendiente") or 0
    if not d.get("capitalizacion") or (incremento <= 0 and not pendiente):
        return {"derecho": 0, "aplica": 0, "queda": _r(pendiente), "texto": ""}
    pct, como = porcentaje_capitalizacion(d)
    derecho = _r(max(0, incremento) * pct / 100)
    tope_pct = 25 if (d.get("incn_anterior") is not None and d["incn_anterior"] < 1_000_000) else 20
    tope = _r(max(0, previa) * tope_pct / 100)
    aplica = _r(min(derecho + pendiente, tope))
    return {"derecho": derecho, "aplica": aplica, "queda": _r(derecho + pendiente - aplica),
            "texto": f"{como} de {_eur(max(0, incremento))} de incremento de fondos propios, con el límite del {tope_pct} % de la base previa"}


NIVELACION_TOPE = 1_000_000  # art. 105.1


def puede_nivelacion(d):
    """Art. 105.1: entidades de reducida dimensión que tributan al tipo del primer párrafo del art. 29.1, que es el general (25 %) o la
    escala de las de menos de 1 millón. Las de 1 a 10 millones tributan por otro párrafo (el de reducida dimensión) y las de nueva
    creación, también: con la redacción vigente, solo pueden las de menos de 1 millón."""
    incn = d.get("incn_anterior")
    return incn is not None and incn < 1_000_000 and not d.get("patrimonial") and not d.get("nueva_creacion")


def nivelacion(año, d, base):
    """Reserva de nivelación (art. 105): {"minora", "adicion", "liberado", "pendientes" [[año, importe, pasivo]] para los siguientes, "avisos"}.
    La minoración, hasta el 10 % de la base positiva (como mucho 1 millón); lo minorado se suma en los 5 años siguientes cuando haya base
    negativa, hasta ella, y lo que quede, en el quinto. «pasivo»: el impuesto diferido que se apuntó por esa minoración (cuenta 479); al
    sumarse, se libera en proporción («liberado»). Lo escrito a mano no trae pasivo."""
    pendientes = [[int(x[0]), _r(x[1]), _r(x[2]) if len(x) > 2 and x[2] is not None else None]
                  for x in (d.get("nivelacion_pendientes") or []) if x[1]]
    if d.get("nivelacion_pendiente"):  # escrito a mano: un importe y el año en que se minoró
        pendientes.append([int(d.get("nivelacion_año") or año - 1), _r(d["nivelacion_pendiente"]), None])
    pendientes.sort(key=lambda x: x[0])
    avisos, minora, adicion, liberado = [], 0.0, 0.0, 0.0

    def sumar(x, n):
        nonlocal adicion, liberado
        if x[2] is not None and x[1]:
            parte = _r(x[2] * n / x[1])
            x[2], liberado = _r(x[2] - parte), _r(liberado + parte)
        x[1], adicion = _r(x[1] - n), _r(adicion + n)

    if base < 0:  # se suma lo de años anteriores hasta la base negativa, empezando por lo más antiguo
        falta = -base
        for x in pendientes:
            n = _r(min(x[1], falta))
            if n:
                sumar(x, n)
                falta = _r(falta - n)
    for x in pendientes:  # en el quinto año, todo lo que quede
        if año - x[0] >= 5 and x[1]:
            sumar(x, x[1])
    if d.get("nivelacion"):
        if not puede_nivelacion(d):
            avisos.append("Reserva de nivelación pedida, pero solo pueden aplicarla las de reducida dimensión al tipo general o a la escala de "
                          "menos de 1 millón (art. 105.1, que remite al primer párrafo del art. 29.1): no se aplica.")
        elif base > 0:
            minora = _r(min(base * 0.10, NIVELACION_TOPE))
            pendientes.append([año, minora, None])  # el pasivo lo pone `modelo_200`, que sabe la cuota
            avisos.append(f"Reserva de nivelación: hay que dotar una reserva indisponible de {_eur(minora)} (cuenta 1149) con el resultado de este "
                          "año; lo minorado se sumará a la base en los 5 años siguientes si hay base negativa y, si no, en el quinto.")
    if adicion:
        avisos.append(f"Reserva de nivelación: se suman {_eur(adicion)} minorados en años anteriores; esa parte de la reserva deja de ser indisponible.")
    if adicion and any(x[2] is None for x in pendientes if x[0] < año) and not liberado:
        avisos.append("Reserva de nivelación de años no llevados aquí: si se apuntó impuesto diferido (479), hay que liberar su parte con un ajuste.")
    return {"minora": minora, "adicion": adicion, "liberado": liberado, "pendientes": [x for x in pendientes if x[1]], "avisos": avisos}


def donativos(d, base, cuota):
    """Donativos a entidades de la Ley 49/2002 (art. 20): el 40 % de lo donado (50 % lo que se repite al menos 3 años con la misma entidad
    y por igual o más), con la base hasta el 15 % de la base imponible y la deducción hasta lo que quede de cuota. Lo que no cabe, 10 años."""
    donado = (d.get("donativos") or 0) + (d.get("donativos_base_pendiente") or 0)
    if not donado and not d.get("donativos_pendientes"):
        return {"aplica": 0, "quedan": 0, "base_queda": 0, "texto": "", "avisos": []}
    tope = _r(max(0, base) * 0.15)
    base_ded = _r(min(donado, tope))
    repetido = min(d.get("donativos_recurrentes") or 0, base_ded)
    deduccion = _r(repetido * 0.50 + (base_ded - repetido) * 0.40 + (d.get("donativos_pendientes") or 0))
    aplica = _r(min(deduccion, cuota))
    sale = {"aplica": aplica, "quedan": _r(deduccion - aplica), "base_queda": _r(donado - base_ded), "avisos": [],
            "texto": f"40 % (50 % lo repetido) de {_eur(base_ded)}, con la base hasta el 15 % de la base imponible"}
    if sale["quedan"] or sale["base_queda"]:
        sale["avisos"].append(f"Donativos: quedan {_eur(sale['quedan'])} de deducción y {_eur(sale['base_queda'])} de base para los 10 años siguientes.")
    return sale


# La casilla de cada renglón del borrador, por cómo empieza, en el modelo 200 de 2025, el último que hay (Manual práctico de Sociedades 2025 de la Agencia Tributaria, capítulos 5 y 6,
# edición del 26-ago-2026). Las bonificaciones y las demás deducciones tienen cada una la suya, y aquí van juntas: sin número
CASILLAS_200 = (("Resultado contable", "00501"), ("Aumentos", "00417"), ("Disminuciones", "00418"), ("Base imponible previa", "00550"), ("Reserva de capitalización", "01032"),
                ("Compensación de bases negativas", "00547"), ("Reserva de nivelación: minoración", "01034"), ("Reserva de nivelación: se suma", "01033"), ("Base imponible", "00552"),
                ("Cuota íntegra", "00562"), ("Donativos", "00565"), ("Cuota líquida", "00592"), ("Retenciones", "01785 a 01799"), ("Pagos fraccionados", "00601, 00603 y 00605"),
                ("Resultado: ", "00621"))


def casilla_200(renglon, con_nivelacion=False):
    """La casilla del 200 de ese renglón del borrador, o «». Con reserva de nivelación, la base es la de después de ella."""
    casilla = next((c for empieza, c in CASILLAS_200 if renglon.startswith(empieza)), "")
    return "01330" if casilla == "00552" and con_nivelacion else casilla


def modelo_200(año, d, resultado_antes, no_deducibles, retenciones, pagos, incremento_fp=0, no_tributan=0):
    """El borrador del 200: lista de (concepto, importe), con sus «casillas», y los totales que hacen falta para el asiento. `no_deducibles` y `no_tributan`: lo que se
    suma al resultado y lo que se le resta (los gastos del art. 15 y los ingresos que no cuentan)."""
    previa = _r(resultado_antes + no_deducibles - no_tributan)
    incremento = d["incremento_fp"] if d.get("incremento_fp") is not None else incremento_fp
    cap = capitalizacion(d, previa, incremento)
    pendientes = d.get("bases_negativas") or 0
    joven = d.get("constitucion") and (año - d["constitucion"].year) < 3
    limite = previa if joven else max(1_000_000, previa * 0.7)  # sobre la base previa a la reserva de capitalización (art. 26.1)
    compensa = _r(max(0, min(pendientes, previa - cap["aplica"], limite)))
    base = _r(previa - cap["aplica"] - compensa)
    niv = nivelacion(año, d, base)
    base = _r(base - niv["minora"] + niv["adicion"])
    integra, como = tipo(año, d, base)
    diferido = 0.0
    if niv["minora"]:  # impuesto diferido (PGC de pymes, norma 15.ª): lo que la minoración ahorra hoy se pagará al sumarse a la base
        diferido = _r(tipo(año, d, base + niv["minora"])[0] - integra)
        niv["pendientes"][-1][2] = diferido
    bonificaciones = _r(min(d.get("bonificaciones") or 0, integra))
    tope = _r(max(0, integra - bonificaciones) * LIMITE_DEDUCCIONES / 100)
    discapacidad = _r(9000 * (d.get("discapacidad_33") or 0) + 12000 * (d.get("discapacidad_65") or 0))  # art. 38
    pedidas = _r((d.get("deducciones") or 0) + (d.get("deducciones_pendientes") or 0) + discapacidad)
    deducciones = _r(min(pedidas, tope))
    don = donativos(d, base, max(0, integra - bonificaciones - deducciones))
    liquida = _r(max(0, integra - bonificaciones - deducciones - don["aplica"]))
    diferencial = _r(liquida - retenciones - pagos)
    filas = [
        ("Resultado contable antes del impuesto", resultado_antes),
        ("Aumentos: gastos no deducibles", no_deducibles),
        *([("Disminuciones: ingresos que no tributan", -no_tributan)] if no_tributan else []),
        ("Base imponible previa", previa),
        *([(f"Reserva de capitalización ({cap['texto']})", -cap["aplica"])] if cap["aplica"] else []),
        ("Compensación de bases negativas de años anteriores", -compensa),
        *([("Reserva de nivelación: minoración (10 % de la base, art. 105)", -niv["minora"])] if niv["minora"] else []),
        *([("Reserva de nivelación: se suma la de años anteriores", niv["adicion"])] if niv["adicion"] else []),
        ("Base imponible", base),
        (f"Cuota íntegra ({como})", integra),
        *([("Bonificaciones", _r(-bonificaciones))] if bonificaciones else []),
        *([(f"Deducciones (límite del {LIMITE_DEDUCCIONES} % de la cuota íntegra menos bonificaciones: {_eur(tope)})", _r(-deducciones))] if pedidas else []),
        *([(f"Donativos a entidades de la Ley 49/2002 ({don['texto']})", _r(-don["aplica"]))] if don["aplica"] else []),
        *([("Cuota líquida", liquida)] if bonificaciones or pedidas or don["aplica"] else []),
        ("Retenciones e ingresos a cuenta", -retenciones),
        ("Pagos fraccionados (202)", -pagos),
        (
            "Resultado: "
            + (
                "a ingresar"
                if diferencial > 0
                else "a devolver"
                if diferencial < 0
                else "cero"
            ),
            diferencial,
        ),
    ]
    avisos = list(niv["avisos"]) + list(don["avisos"])
    if base < 0:
        avisos.append(
            f"La base imponible sale negativa ({_eur(-base)}): se podrá compensar en los años siguientes."
        )
    if pendientes and compensa < pendientes:
        avisos.append(
            f"Quedan {_eur(pendientes - compensa)} de bases negativas para años siguientes."
        )
    if d.get("incn_anterior") is None and not d.get("patrimonial") and not d.get("nueva_creacion"):  # esas dos tienen su tipo sin ella
        avisos.append(
            "Falta la cifra de negocios del año anterior: sin ella se aplica el 25 %. Escríbela en «Datos del año»."
        )
    if cap["aplica"]:
        avisos.append(f"Reserva de capitalización: al aplicar el resultado hay que dotar una reserva indisponible de {_eur(cap['aplica'])} (cuenta 1148) "
                      "y mantener el incremento de fondos propios 3 años; si no, se regulariza con intereses.")
    if cap["queda"]:
        avisos.append(f"Reserva de capitalización: {_eur(cap['queda'])} no caben este año; se pueden aplicar en los 2 siguientes (escríbelo en «Datos del año»).")
    if pedidas > deducciones:
        avisos.append(f"Deducciones: {_eur(pedidas - deducciones)} no caben este año por el límite del {LIMITE_DEDUCCIONES} %; quedan para los siguientes "
                      "(el plazo depende de cada deducción).")
    if d.get("capitalizacion") and incremento <= 0 and not d.get("capitalizacion_pendiente"):
        avisos.append("Reserva de capitalización pedida, pero los fondos propios no suben (o falta el incremento en «Datos del año»): no reduce nada.")
    return {
        "filas": filas,
        "casillas": [casilla_200(t, bool(niv["minora"] or niv["adicion"])) for t, _ in filas],
        "antes": resultado_antes,
        "base": base,
        "integra": integra,
        "bonificaciones": bonificaciones,
        "deducciones": deducciones,
        "deducciones_quedan": _r(pedidas - deducciones),
        "liquida": liquida,
        "capitalizacion": cap["aplica"],
        "capitalizacion_queda": cap["queda"],
        "nivelacion": niv["minora"],
        "nivelacion_adicion": niv["adicion"],
        "nivelacion_pendientes": niv["pendientes"],
        "diferido": diferido,  # cargo a 6301 y abono a 479 este año
        "diferido_liberado": niv["liberado"],  # cargo a 479 y abono a 6301 al sumarse lo minorado
        "donativos": don["aplica"],
        "donativos_quedan": don["quedan"],
        "donativos_base_queda": don["base_queda"],
        "diferencial": diferencial,
        "retenciones": retenciones,
        "pagos": pagos,
        "compensa": compensa,
        "quedan": _r(pendientes - compensa + max(0, -base)),  # bases negativas para los años siguientes
        "avisos": avisos,
    }


def bases_202(año, d, base_anterior=None, base_abril=None):
    """{periodo: base} de los pagos del art. 40.2; None, si hace falta y no se sabe. Lo escrito en «Datos del año» manda; si no, lo que se sabe de aquí:
    `base_anterior`, la que sale del 200 del año anterior, y `base_abril`, la que tuvo ese año en octubre y diciembre, que es la del 200 de hace dos.
    De antes de que la sociedad existiera no hay 200, y de antes de empezar («Empecé el…», `inicio`) no hubo cuota: ese pago es cero."""
    nace = max((d[c].year for c in ("constitucion", "inicio") if d.get(c)), default=0)

    def base(escrita, sabida, del_200):
        return escrita if escrita is not None else sabida if sabida is not None else 0 if nace > del_200 else None

    una = base(d.get("base_202"), base_anterior, año - 1)
    return {"1P": base(d.get("base_202_1p"), base_abril, año - 2), "2P": una, "3P": una}


def pagos_202(año, d, base_anterior=None, base_abril=None):
    """[(periodo, fecha límite, base, pago)] de los tres pagos del año, con sus bases (`bases_202`); la que no se sabe, a cero."""
    if por_403(d):
        return []
    bases = bases_202(año, d, base_anterior, base_abril)
    return [(p, date(año, mes, 20), _r(bases[p] or 0), _r(max(0, bases[p] or 0) * PAGO_202 / 100)) for p, mes in (("1P", 4), ("2P", 10), ("3P", 12))]


def casillas_202(año, d):
    """Las casillas del 202 donde van la base y lo que se paga (el mismo manual, capítulo 15): por el art. 40.2, 01 y 03; por el 40.3, la base en la 16 o, con los dos
    porcentajes de la escala de las microempresas, en la 19."""
    return ("16" if len(porcentajes_403(año, d)) == 1 else "19", "34") if por_403(d) else ("01", "03")


def falta_base_202(año, periodos):
    """El aviso de las bases del 202 que no se saben (`periodos`), o «»."""
    if not periodos:
        return ""
    de_abril, de_otoño = "1P" in periodos, "2P" in periodos or "3P" in periodos
    cuales = " y ".join([f"la del 202 de abril, del 200 de {año - 2}"] * de_abril + [f"la de los de octubre y diciembre, del 200 de {año - 1}"] * de_otoño)
    return (f"No se sabe la base de los pagos fraccionados de {año}: falta {cuales} (la cuota íntegra menos las deducciones y lo retenido). Escríbela en «Datos del "
            "año», o un 0 si no hubo cuota: mientras, esos pagos no se cuentan.")


def nombre_202(periodo):
    """«1P» → «1.er pago», como se dice en una frase (en el impreso, 1P, 2P y 3P)."""
    return {"1P": "1.er pago", "2P": "2.º pago", "3P": "3.er pago"}[periodo]


LIMITE_MINIMO_202 = 10_000_000  # desde aquí, 19/20 del tipo y pago mínimo (DA 14.ª)
CORTES_403 = (("1P", 4, 3), ("2P", 10, 9), ("3P", 12, 11))  # periodo, mes del pago, meses de base


def por_403(d):
    """¿Los 202 van por la base del periodo (art. 40.3)? Obligatorio desde 6 millones; si no, por opción en el 036."""
    return d.get("modalidad_202") == "403" or (d.get("incn_anterior") or 0) >= LIMITE_202


MINIMO_202 = 23  # DA 14.ª, 1.a: % del resultado contable positivo (25 % para el tipo del art. 29.6, que aquí no se lleva)


def porcentajes_403(año, d):
    """[(hasta, porcentaje)] de los tramos: uno solo, o los dos de la escala de las microempresas. 5/7 del tipo, redondeado por defecto;
    desde 10 millones, 19/20 del tipo redondeado por exceso (DA 14.ª, 1.b)."""
    import math

    def p(t):
        return math.floor(t * 5 / 7)

    incn = d.get("incn_anterior")
    if (incn or 0) >= LIMITE_MINIMO_202:
        return [(None, math.ceil(25 * 19 / 20))]
    if d.get("patrimonial"):
        return [(None, p(25))]
    if d.get("nueva_creacion"):  # antes que la cifra de negocios, como en `tipo`: su 15 % no depende de ella (el primer año no la hay)
        return [(None, p(15))]
    if incn is None:
        return [(None, p(25))]
    if incn < 1_000_000:
        a, b = MICRO.get(año, (17, 20))
        return [(TRAMO_MICRO, p(a)), (None, p(b))]
    if incn < 10_000_000:
        return [(None, p(REDUCIDA.get(año, 20)))]
    return [(None, p(25))]


def pagos_403(año, d, acumulado, hechos=None):
    """[(periodo, fecha límite, base, pago)] por la base de los 3, 9 y 11 primeros meses. `acumulado`: {periodo: (base previa, retenciones)},
    con la base previa (resultado antes del impuesto más lo no deducible) y las retenciones de esos meses. Se compensan las bases
    negativas con el mismo límite que en el 200. `hechos`: {periodo: lo que se pagó de verdad} de los ya presentados, que es lo que restan los siguientes."""
    grande = (d.get("incn_anterior") or 0) >= LIMITE_MINIMO_202
    tramos, pendientes = porcentajes_403(año, d), d.get("bases_negativas") or 0
    joven = d.get("constitucion") and (año - d["constitucion"].year) < 3
    sale, pagado = [], 0.0
    for periodo, mes, _ in CORTES_403:
        previa, retenciones, *resto = acumulado.get(periodo, (0, 0))
        contable = resto[0] if resto else previa  # resultado de la cuenta de pérdidas y ganancias de esos meses (pago mínimo)
        limite = previa if joven else max(1_000_000, previa * 0.7)
        base = _r(previa - max(0, min(pendientes, previa, limite)))
        if d.get("nivelacion") and puede_nivelacion(d) and base > 0:  # art. 105.4: también en los pagos fraccionados
            base = _r(base - min(base * 0.10, NIVELACION_TOPE))
        cuota, desde = 0.0, 0.0
        for hasta, pct in tramos:
            parte = max(0, min(base, hasta if hasta is not None else base) - desde)
            cuota += parte * pct / 100
            desde = hasta or 0
        pago = _r(max(0, cuota - retenciones - pagado))
        if grande:  # DA 14.ª: no menos del 23 % del resultado contable positivo de esos meses, menos los pagos anteriores
            pago = max(pago, _r(max(0, contable * MINIMO_202 / 100 - pagado)))
        pagado = _r(pagado + (hechos or {}).get(periodo, pago))
        sale.append((periodo, date(año, mes, 20), base, pago))
    return sale


# ---------------------------------------------------------------- lo que decían al presentarlos

DEL_200 = (("Resultado contable antes del impuesto", "antes"), ("Base imponible", "base"), ("Cuota íntegra", "integra"), ("Cuota líquida", "liquida"),
           ("Retenciones e ingresos a cuenta", "retenciones"), ("Pagos fraccionados (202)", "pagos"), ("Resultado", "diferencial"))


def foto(impuesto, clave):
    """Lo que dicen ahora el 200 («200») o un pago a cuenta («202 1P»), para guardarlo al presentarlo (`cuentas.presentar_aparte`): {qué: importe}. Nada, si no se
    sabe (falta la base de ese pago). `impuesto`: el de `partidas.llevar`."""
    if clave == "200":
        return {que: _r(impuesto["200"][k]) for que, k in DEL_200}
    x = next(x for x in impuesto["pagos_202"] if x["periodo"] == clave[4:])
    return None if x.get("falta") else {"Base": x.get("base_ahora", x["base"]), "Pago": x.get("ahora", x["pago"])}


def declarados(marcas):
    """{clave: lo que decía} del 200 y los 202 que constan como presentados, menos los que se marcaron antes de que se guardara. `marcas`: las de ese año en
    `Bandeja.otros_presentados`."""
    return {c: m["declarado"] for c, m in marcas.items() if (c == "200" or c.startswith("202 ")) and isinstance(m, dict) and m.get("declarado")}


def cambiados(marcas, impuesto):
    """[{«clave», «dia», «era», «es»: lo que sale a pagar, «filas»: [[qué, era, es]]}] de lo presentado que ahora saldría distinto. De un pago a cuenta, solo si
    cambia lo que se paga."""
    sale = []
    for clave, era in sorted(declarados(marcas).items()):
        es, ultimo = foto(impuesto, clave) or {}, "Resultado" if clave == "200" else "Pago"
        filas = [[k, era.get(k, 0), es.get(k, 0)] for k in {**era, **es} if abs(era.get(k, 0) - es.get(k, 0)) > .005]
        if filas and (clave == "200" or filas[-1][0] == ultimo):
            sale.append({"clave": clave, "dia": marcas[clave]["dia"], "era": era.get(ultimo, 0), "es": es.get(ultimo, 0), "filas": filas})
    return sale


def de_estos_años(b, hoy):
    """{año: lo de `cambiados`} de este año y los dos anteriores, si hay algo que presentar por ello (`se_corrige`): de lo demás no espera nada nadie, y se dice en la
    contabilidad. La contabilidad solo se hace si hay algo presentado con que comparar."""
    from .trimestre import AÑOS

    return {año: x for año in range(hoy.year - 2, hoy.year + 1) if año in AÑOS and (x := [x for x in cambiados_de(b, año) if se_corrige(x)])}


def cambiados_de(b, año):
    """Todo lo de `cambiados` de ese año."""
    from .partidas import NoSeLleva, llevar

    if not declarados(b.otros_presentados.get(año) or {}):
        return []
    try:
        impuesto = llevar(b, año)["impuesto"]
    except NoSeLleva:
        return []
    return impuesto["cambiados"] if impuesto else []


def enlace(año):
    return f"/contabilidad#{año}/impuesto"


def dicho(clave, año):
    """«200» → «200 de 2026»; «202 1P» → «202 de 2026 (1.er pago)»."""
    return f"200 de {año}" if clave == "200" else f"202 de {año} ({nombre_202(clave[4:])})"


def se_corrige(x):
    """Si con uno de `cambiados` hay algo que presentar. De un pago a cuenta que ahora sería menor, nada: lo que se pagó es lo que se resta en el 200."""
    return x["clave"] == "200" or x["es"] > x["era"]


def que_hacer(x):
    """Qué se hace con uno de `cambiados`. El 200 se corrige con una autoliquidación rectificativa (art. 59 bis del Reglamento del Impuesto, desde los periodos de
    2024); de un pago a cuenta solo se presenta lo que falte, con un 202 complementario que resta lo que se pagó (casillas 02 y 31: Manual práctico de Sociedades 2025, capítulo
    15): lo pagado de más ya se resta en el 200, que descuenta lo que se pagó."""
    if x["clave"] == "200":
        return ("Si lo de ahora es lo bueno, se corrige en la sede, en el mismo modelo 200, marcado como autoliquidación rectificativa y con el número de justificante del que "
                "se presentó. Si las cuentas del año ya están aprobadas no se tocan: el error se apunta en el año en que se descubre, contra reservas (norma 21.ª del Plan "
                "de pymes).")
    return ("Se paga la diferencia con otro 202, marcado como complementario, con el número de justificante del que se presentó." if x["es"] > x["era"] else
            "No hay que presentar nada: lo pagado de más se resta en el 200.")


def aviso_cambiado(x, año):
    def eu(n):
        return f"{_eur(abs(n))} {'a devolver' if n < 0 else 'a pagar'}"
    igual = abs(x["era"] - x["es"]) <= .005
    return (f"El {dicho(x['clave'], año)} consta como presentado con {eu(x['era'])}, y con lo que hay ahora " + (
        "su base ya no es la misma: " + ", ".join(f"{q.lower()}, {_eur(a)} y ahora {_eur(z)}" for q, a, z in x["filas"][:1]) if igual else f"saldrían {eu(x['es'])}")
            + ". Algo se ha tocado después. " + que_hacer(x))


def plazos(año):
    """[(fecha límite, modelo, periodo)] del Impuesto sobre Sociedades que vencen en `año`."""
    return [
        (date(año, 4, 20), "202", "1P"),
        (date(año, 7, 25), "200", str(año - 1)),
        (date(año, 10, 20), "202", "2P"),
        (date(año, 12, 20), "202", "3P"),
    ]
