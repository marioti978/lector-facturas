"""Los resúmenes del año: 390 (IVA) y 347 (operaciones con terceros), con los mismos apuntes que el 303 y el 130.

Casillas del 390 según el formulario de la Agencia Tributaria (régimen general, solo territorio común, con la prorrata de `prorrata`, sin
criterio de caja ni grupo de entidades). El 347 sigue el art. 33 del RD 1065/2007: más de 3.005,06 € al año con un mismo NIF, IVA incluido."""

import re

from .bienes import de_inversion
from .importes import eur, nif_extranjero, nif_ue, nif_valido
from .trimestre import Modelo, calcular, casilla_sin_iva
from .version import AVISO

# tipo → (base, cuota). El 2, el 5 y el 7,5 % solo existieron en 2023 y 2024 (alimentos y luz).
DEVENGADO = {
    0: ("700", "701"),
    2: ("667", "668"),
    4: ("01", "02"),
    5: ("702", "703"),
    7.5: ("669", "670"),
    10: ("03", "04"),
    21: ("05", "06"),
}
UE_BIENES = {
    0: ("716", "717"),
    2: ("683", "684"),
    4: ("21", "22"),
    5: ("718", "719"),
    7.5: ("685", "686"),
    10: ("23", "24"),
    21: ("25", "26"),
}
UE_SERVICIOS = {
    0: ("720", "721"),
    2: ("687", "688"),
    4: ("545", "546"),
    5: ("722", "723"),
    7.5: ("689", "690"),
    10: ("547", "548"),
    21: ("551", "552"),
}
CORRIENTES = {
    2: ("695", "696"),
    4: ("190", "191"),
    5: ("724", "725"),
    7.5: ("697", "698"),
    10: ("603", "604"),
    21: ("605", "606"),
}
INVERSION = {
    2: ("749", "750"),
    4: ("196", "197"),
    5: ("728", "729"),
    7.5: ("751", "752"),
    10: ("611", "612"),
    21: ("613", "614"),
}
UE_CORRIENTES = {
    2: ("765", "766"),
    4: ("214", "215"),
    5: ("736", "737"),
    7.5: ("767", "768"),
    10: ("627", "628"),
    21: ("629", "630"),
}
UE_INVERSION = {
    2: ("769", "770"),
    4: ("220", "221"),
    5: ("738", "739"),
    7.5: ("771", "772"),
    10: ("631", "632"),
    21: ("633", "634"),
}
UE_DEDUCIBLE_SERVICIOS = {
    2: ("773", "774"),
    4: ("587", "588"),
    5: ("740", "741"),
    7.5: ("775", "776"),
    10: ("635", "636"),
    21: ("637", "638"),
}
# Lo que pasa por la aduana (`aduana`)
IMPORTACION = {2: ("757", "758"), 4: ("202", "203"), 5: ("732", "733"), 7.5: ("759", "760"), 10: ("619", "620"), 21: ("621", "622")}
IMPORTACION_INVERSION = {2: ("761", "762"), 4: ("208", "209"), 5: ("734", "735"), 7.5: ("763", "764"), 10: ("623", "624"), 21: ("625", "626")}
# grupo → (casillas por tipo, total base, total cuota)
GRUPOS = {
    "importa_corrientes": (IMPORTACION, "52", "53"),
    "importa_inversion": (IMPORTACION_INVERSION, "54", "55"),
    "corrientes": (CORRIENTES, "48", "49"),
    "inversion": (INVERSION, "50", "51"),
    "ue_corrientes": (UE_CORRIENTES, "56", "57"),
    "ue_inversion": (UE_INVERSION, "58", "59"),
    "ue_servicios": (UE_DEDUCIBLE_SERVICIOS, "597", "598"),
}
LIMITE_347 = 3005.06
EFECTIVO_347 = 6000  # lo cobrado en metálico de una misma persona se dice si pasa de aquí (art. 34.1.h)
# Recargo de equivalencia cobrado: tipo → (base, cuota), del 390 presentado de 2025; lo que se devuelve, a 43 y 44, y lo que no se ha cobrado
# (`impagos`), a 45 y 46.
# Régimen especial del criterio de caja: lo devengado por los cobros del año, por tipo (instrucciones del 390, casillas 643 a 648, 708 a 711
# y 675 a 678)
CAJA_390 = {0: ("708", "709"), 2: ("675", "676"), 4: ("643", "644"), 5: ("710", "711"), 7.5: ("677", "678"), 10: ("645", "646"), 21: ("647", "648")}
RECARGO_390 = {0.5: ("35", "36"), 1.4: ("599", "600"), 5.2: ("601", "602"), 1.75: ("41", "42")}
# Volumen de operaciones de las ventas que dicen por qué no llevan IVA (instrucciones del 390 de 2025, apartado 10): la casilla del 303 que
# les toca → la del 390. Las exentas del art. 20 y las de otra causa, a la 105; las no sujetas por los arts. 7 y 14 (N1), a ninguna.
DEL_303 = {"59": "103", "60": "104", "120": "110", "122": "125", "123": "126"}


def volumen_sin_iva(x):
    c = casilla_sin_iva(x)
    return DEL_303[c] if c else "105" if x["causa"] in ("E1", "E6") else None

TITULOS_390 = (
    ("700", "Régimen ordinario al 0 %: base"),
    ("01", "Régimen ordinario al 4 %: base"),
    ("02", "Cuota al 4 %"),
    ("702", "Al 5 %: base"),
    ("703", "Cuota al 5 %"),
    ("03", "Régimen ordinario al 10 %: base"),
    ("04", "Cuota al 10 %"),
    ("05", "Régimen ordinario al 21 %: base"),
    ("06", "Cuota al 21 %"),
    ("643", "Criterio de caja, cobrado al 4 %: base"),
    ("644", "Cuota"),
    ("645", "Criterio de caja, cobrado al 10 %: base"),
    ("646", "Cuota"),
    ("647", "Criterio de caja, cobrado al 21 %: base"),
    ("648", "Cuota"),
    ("21", "Compras de bienes en la UE al 4 %: base"),
    ("22", "Cuota"),
    ("23", "Compras de bienes en la UE al 10 %: base"),
    ("24", "Cuota"),
    ("25", "Compras de bienes en la UE al 21 %: base"),
    ("26", "Cuota"),
    ("545", "Servicios de la UE al 4 %: base"),
    ("546", "Cuota"),
    ("547", "Servicios de la UE al 10 %: base"),
    ("548", "Cuota"),
    ("551", "Servicios de la UE al 21 %: base"),
    ("552", "Cuota"),
    ("27", "Inversión del sujeto pasivo: base"),
    ("28", "Cuota"),
    ("29", "Modificación de bases"),
    ("30", "Modificación de cuotas"),
    ("31", "Modificación de bases por concurso o impago"),
    ("32", "Modificación de cuotas por concurso o impago"),
    ("33", "Total bases"),
    ("34", "Total cuotas devengadas"),
    ("35", "Recargo de equivalencia al 0,5 %: base"),
    ("36", "Recargo"),
    ("599", "Recargo de equivalencia al 1,4 %: base"),
    ("600", "Recargo"),
    ("601", "Recargo de equivalencia al 5,2 %: base"),
    ("602", "Recargo"),
    ("43", "Recargo de equivalencia devuelto: base"),
    ("44", "Recargo"),
    ("45", "Recargo por concurso o impago: base"),
    ("46", "Recargo"),
    ("47", "Total cuotas devengadas y recargo"),
    ("190", "Deducible, compras corrientes al 4 %: base"),
    ("191", "Cuota"),
    ("603", "Compras corrientes al 10 %: base"),
    ("604", "Cuota"),
    ("605", "Compras corrientes al 21 %: base"),
    ("606", "Cuota"),
    ("48", "Total compras corrientes: base"),
    ("49", "Total cuota deducible corriente"),
    ("611", "Bienes de inversión al 10 %: base"),
    ("612", "Cuota"),
    ("613", "Bienes de inversión al 21 %: base"),
    ("614", "Cuota"),
    ("50", "Total bienes de inversión: base"),
    ("51", "Cuota deducible"),
    ("202", "Importaciones de bienes corrientes al 4 %: base"),
    ("203", "Cuota"),
    ("619", "Importaciones de bienes corrientes al 10 %: base"),
    ("620", "Cuota"),
    ("621", "Importaciones de bienes corrientes al 21 %: base"),
    ("622", "Cuota"),
    ("52", "Total importaciones de bienes corrientes: base"),
    ("53", "Cuota deducible"),
    ("623", "Importaciones de bienes de inversión al 10 %: base"),
    ("624", "Cuota"),
    ("625", "Importaciones de bienes de inversión al 21 %: base"),
    ("626", "Cuota"),
    ("54", "Total importaciones de bienes de inversión: base"),
    ("55", "Cuota deducible"),
    ("627", "Bienes de la UE al 10 %: base"),
    ("628", "Cuota"),
    ("629", "Bienes de la UE al 21 %: base"),
    ("630", "Cuota"),
    ("56", "Total bienes corrientes de la UE: base"),
    ("57", "Cuota deducible"),
    ("633", "Bienes de inversión de la UE al 21 %: base"),
    ("634", "Cuota"),
    ("58", "Total bienes de inversión de la UE: base"),
    ("59", "Cuota"),
    ("635", "Servicios de la UE al 10 %: base"),
    ("636", "Cuota"),
    ("637", "Servicios de la UE al 21 %: base"),
    ("638", "Cuota"),
    ("597", "Total servicios de la UE: base"),
    ("598", "Cuota deducible"),
    ("60", "Compensaciones pagadas a agricultores, ganaderos o pescadores: base"),
    ("61", "Compensación que se deduce"),
    ("639", "Rectificación de deducciones: base"),
    ("62", "Cuota"),
    ("63", "Regularización de bienes de inversión (prorrata)"),
    ("522", "Regularización por la prorrata definitiva"),
    ("64", "Suma de deducciones"),
    ("65", "Resultado del régimen general"),
    ("84", "Suma de resultados"),
    ("85", "Compensación de cuotas del ejercicio anterior"),
    ("86", "Resultado de la liquidación"),
    ("95", "Total a ingresar en los 303 del año"),
    ("97", "Último 303: a compensar"),
    ("98", "Último 303: a devolver"),
    ("662", "A compensar de trimestres anteriores de este año, sin aplicar"),
    ("99", "Volumen: operaciones en régimen general"),
    ("653", "Volumen: operaciones en criterio de caja (por la fecha de las facturas)"),
    ("103", "Volumen: entregas intracomunitarias de bienes y servicios"),
    ("104", "Volumen: exportaciones y otras exentas con derecho a deducción"),
    ("105", "Volumen: operaciones exentas sin derecho a deducción"),
    ("110", "Volumen: no sujetas por reglas de localización"),
    ("125", "Volumen: ventas en las que el IVA lo declara quien compra (inversión del sujeto pasivo)"),
    ("126", "Volumen: no sujetas por localización acogidas a la ventanilla única (OSS)"),
    ("106", "…menos los inmuebles del negocio que se han vendido"),
    ("107", "…menos los bienes de inversión que se han vendido"),
    ("108", "Total volumen de operaciones"),
    ("230", "Adquisiciones interiores exentas"),
    ("231", "Importaciones exentas"),
    ("232", "Bases del IVA soportado no deducible"),
    ("523", "Servicios de otros países en los que el IVA lo declaras tú"),
    ("654", "Criterio de caja: ventas del año por la fecha de las facturas, base"),
    ("655", "Cuota"),
    ("656", "Criterio de caja: compras del año por la fecha de las facturas, base"),
    ("657", "Cuota"),
    ("115", "Prorrata: importe de las operaciones"),
    ("116", "Prorrata: operaciones con derecho a deducir"),
)
IMPORTANTES_390 = {"47", "64", "86", "95", "108"}


def _tipo(x):
    t = x["tipo"]
    return int(t) if float(t).is_integer() else t


def son_bienes(x, ue_bienes=()):
    """Una compra a otro país de la UE es de bienes si es mercancía, consumo o bien de inversión, o si se dice de su NIF."""
    return x["nif"] in ue_bienes or x.get("concepto") in ("G01", "G03") or bool(x.get("inversion"))


def _par(tabla, x, m):
    """Las casillas (base, cuota) de esa línea por su tipo, o None si el 390 no tiene casilla para él (IGIC, IVA de otro país, un tipo
    mal leído): la línea se queda fuera de las casillas y apuntada en `m.sin_casilla`, que da un aviso. Antes era un error que no
    dejaba abrir «Año», «Inicio» ni el cierre."""
    par = tabla.get(_tipo(x))
    if not par and x["base"]:  # tipo mal apuntado: manda la cuota
        par = tabla.get(round(x["cuota"] / x["base"] * 100))
    if not par:
        m.sin_casilla.append((x["tipo"], x.get("de") or x.get("numero") or x.get("nombre") or ""))
    return par


def modelo_390(
    año, ingresos, gastos, pendiente=0, beneficio_anterior=None, ue_bienes=(), prorrata=None, regularizacion=None, caja=None,
    devolver=False, presentados=None
):
    """`pendiente`: IVA a compensar que venía del año anterior. `ue_bienes`: NIF de la UE que venden bienes; los demás se toman como
    servicios (lo normal en un negocio pequeño: anuncios, programas), y se avisa. `prorrata` y `regularizacion`: los de
    `cuentas.preparar` (lo deducible de cada compra ya va con el porcentaje provisional). `caja` (de `caja.preparar`): el IVA va por lo
    cobrado y pagado en el año (lo de las ventas propias en criterio de caja, en 643 a 648) y el volumen, por las facturas (653).
    `devolver`: en el último 303 se pidió la devolución (de todo el saldo: va en la 98, y no queda nada en la 97 ni en la 662).
    `presentados`: {trimestre: casillas del 303} de los ya presentados. Lo ingresado y lo compensado en el año (85, 95, 97, 98 y 662) es lo que se
    declaró, y no lo que saldría ahora: quien presentó un trimestre sin restar lo que tenía a compensar pagó ese trimestre."""
    m = Modelo()
    m.sin_casilla = []  # (tipo, de qué factura): lo que no cabe en ninguna casilla por su tipo de IVA
    for x in caja["ingresos"] if caja else ingresos:
        if x.get("recargo"):
            par = ("45", "46") if x.get("solo_iva") else ("43", "44") if x["recargo"] < 0 else RECARGO_390.get(x.get("recargo_tipo"))
            if not par:
                raise ValueError(f"no hay casilla en el 390 para un recargo del {x.get('recargo_tipo')} %")
            m.sumar(par[0], x, x.get("rebaja", x["base"])), m.sumar(par[1], x, x["recargo"])
        if x.get("causa") and not x["cuota"]:  # emitida exenta o no sujeta: no es régimen ordinario al 0 %
            continue
        if año >= 2025 and not x["tipo"] and not x["cuota"]:
            continue  # escrita a mano al 0 %: desde 2025 no hay tipo del 0 %, es exenta (va al volumen, casilla 105) y no a la 700 ni a la 33
        if x["cuota"] < 0:  # lo que no se ha cobrado (`impagos`), por impago o por concurso, va aparte
            base, cuota = ("31", "32") if x.get("solo_iva") else ("29", "30")
            m.sumar(base, x, x.get("rebaja", x["base"])), m.sumar(cuota, x, x["cuota"])
        elif par := _par(CAJA_390 if x.get("caja") and x.get("propia") else DEVENGADO, x, m):
            m.sumar(par[0], x, x["base"]), m.sumar(par[1], x, x["cuota"])
    for x in ingresos:  # volumen de operaciones: por la fecha de las facturas
        # un inmueble (106) o un bien de inversión (107) del negocio que se vende: va en la casilla que le toca y se quita del total (108)
        if x.get("no_habitual") and x.get("causa") != "N1":
            m.sumar(x["no_habitual"], x, x["base"])
        if x.get("causa") and not x["cuota"]:
            if c := volumen_sin_iva(x):
                m.sumar(c, x, x["base"])
        elif x.get("en_caja"):
            m.sumar("653", x, x["base"])
        elif x["tipo"]:
            m.sumar("99", x, x["base"])
        else:
            m.sumar("105", x, x["base"])
    if caja:
        for de, c in (("62", "654"), ("63", "655"), ("74", "656"), ("75", "657")):
            if caja["año"][de]:
                m[c] = caja["año"][de]
    for x in caja["gastos"] if caja else gastos:
        ue = x.get("clave") == "09"
        if x.get("clave") and x["cuota"]:
            if x["cuota"] < 0:
                par = ("29", "30")
            elif ue:
                par = _par(UE_BIENES if son_bienes(x, ue_bienes) else UE_SERVICIOS, x, m)
            else:
                par = ("27", "28")
            if par:
                m.sumar(par[0], x, x["base"]), m.sumar(par[1], x, x["cuota"])
        if x["deducible"]:
            if x.get("agraria"):  # la compensación de un agricultor
                m.sumar("60", x, x["base"]), m.sumar("61", x, x["deducible"])
            elif x["cuota"] < 0:
                m.sumar("639", x, x.get("rebaja", x["base"])), m.sumar("62", x, x["deducible"])
            else:
                grupo = ("ue_" if ue else "importa_" if x.get("dua") else "") + (
                    "inversion" if de_inversion(x) else "corrientes"
                )
                if ue and not son_bienes(x, ue_bienes):
                    grupo = "ue_servicios"
                tabla, total_base, total_cuota = GRUPOS[grupo]
                if par := _par(tabla, x, m):
                    m.sumar(par[0], x, x["base"]), m.sumar(par[1], x, x["deducible"])
                    (
                        m.sumar(total_base, x, x["base"]),
                        m.sumar(total_cuota, x, x["deducible"]),
                    )
        if x.get("sin_factura"):
            continue
        # los que se entienden prestados aquí y los presta alguien de fuera (en el ejemplo del Manual del IVA de la AEAT, los de la 551)
        if x.get("clave") and x["cuota"] and not son_bienes(x, ue_bienes) and (ue or not nif_valido(x["nif"]) or x["nif"].startswith("N")):
            m.sumar("523", x, x["base"])
        if not x["cuota"] and not ue and not nif_extranjero(x["nif"]) and not x.get("pais") and not x.get("tique"):  # un tique lleva el IVA dentro: no es algo exento
            m.sumar("231" if x.get("dua") else "230", x, x["base"])
        elif x["cuota"] and round(x["cuota"] - x["deducible"], 2):
            m.sumar("232", x, round(x["base"] * (1 - x["deducible"] / x["cuota"]), 2))
    m["33"] = m.suma(
        *(c for t in (DEVENGADO, CAJA_390, UE_BIENES, UE_SERVICIOS) for c, _ in t.values()),
        "27",
        "29",
        "31",
    )
    m["34"] = m.suma(
        *(c for t in (DEVENGADO, CAJA_390, UE_BIENES, UE_SERVICIOS) for _, c in t.values()),
        "28",
        "30",
        "32",
    )
    m["47"] = m.suma("34", *(c for _, c in RECARGO_390.values()), "44", "46")
    for c, de in (("63", "43"), ("522", "44")):
        if (regularizacion or {}).get(de):
            m.sumar(c, regularizacion["apunte"], regularizacion[de])
    if prorrata and prorrata.get("definitiva") is not None:
        m["115"], m["116"] = prorrata["total"], prorrata["con_derecho"]
        m.prorrata = ("E" if prorrata["especial"] else "G", prorrata["definitiva"])  # casillas 117 y 118
    m["64"] = m.suma("49", "51", "53", "55", "57", "59", "598", "61", "62", "63", "522")
    m["65"] = m["84"] = round(m["47"] - m["64"], 2)
    m["108"] = round(m.suma("99", "653", "103", "104", "105", "110", "125", "126") - m.suma("106", "107"), 2)
    # Lo que dijeron los cuatro 303: lo a ingresar y lo que queda para el año siguiente
    hechos = {q: c for q, c in (presentados or {}).items() if "71" in c}
    pendiente = hechos.get(1, {}).get("110", pendiente)
    trimestres = [
        iva | {c: hechos[q][c] for c in ("71", "78", "87", "110") if c in hechos.get(q, {})}
        for q, (iva, _) in enumerate(calcular(año, 4, ingresos, gastos, pendiente, beneficio_anterior, {q: (c, {}, False) for q, c in hechos.items()},
                                              regularizacion=regularizacion, caja=caja, devolver=devolver), 1)
    ]
    m["95"] = round(sum(max(0, x["71"]) for x in trimestres), 2)
    m["85"] = min(
        round(pendiente, 2), round(sum(x["78"] for x in trimestres), 2)
    )  # lo de antes se gasta primero
    # Lo que queda a compensar al acabar el año va en tres sitios (instrucciones del 390, apartado 9): lo que dio el último 303 (97; 98 si
    # se pidió la devolución); lo de trimestres anteriores de este mismo año que no se ha aplicado (662), y lo que venía de años anteriores
    # y sigue sin aplicar, que no va en el 390 (pasa tal cual a la casilla 110 del primer 303 del año siguiente).
    ultimo = trimestres[-1]
    m["98" if devolver else "97"] = round(max(0, -ultimo["71"]), 2)
    m["98" if not devolver else "97"] = 0
    m["662"] = max(0, round(ultimo["87"] - (round(pendiente, 2) - m["85"]), 2))
    m["86"] = round(m["84"] - m["85"], 2)
    m.trimestres = trimestres
    return m


def avisos_390(m, gastos, ue_bienes=()):
    a = []
    if fuera := sorted({f"{d} ({f'{t:g}'.replace('.', ',')} %)" for t, d in getattr(m, "sin_casilla", ())}):
        a.append(f"Facturas con un tipo de IVA que no tiene casilla en el 390 ({len(fuera)}): {', '.join(fuera[:6])}{'…' if len(fuera) > 6 else ''}. "
                 "No están en este resumen, y por eso no cuadrará con los trimestres. Si es IGIC o IVA de otro país, no se deduce (pon «IVA %» "
                 "a 0 en el tipo de gasto de ese proveedor, en «Trimestre»); si está mal leída, corrígela en «Facturas».")
    if getattr(m, "prorrata", None):
        tipo, pct = m.prorrata
        a.append(f"Prorrata {'especial' if tipo == 'E' else 'general'}: en el apartado 12 del 390 va la actividad con su código CNAE, las casillas "
                 f"115 y 116, el tipo «{tipo}» (117) y el {pct} % definitivo (118).")
    if abs(m["86"] - (m["95"] - m["97"] - m["98"] - m["662"])) > 0.05:
        a.append(
            "La liquidación del año no cuadra con la suma de los cuatro 303 (casilla 86 frente a 95 menos 97, 98 y 662): revisa si se "
            "añadió algo a un trimestre ya presentado o si en alguno no se restó lo que quedaba a compensar."
        )
    ue = sorted(
        {
            x["nombre"]
            for x in gastos
            if x.get("clave") == "09" and not son_bienes(x, ue_bienes)
        }
    )
    if ue:
        a.append(
            f"Compras en otro país de la UE tomadas como servicios, no como bienes: {', '.join(ue)}. Si alguna fue de mercancía, ponle "
            "«Compra de mercancía» u «Otros consumos» como tipo de gasto y pasará a bienes."
        )
    if any(not x.get("causa") for x, _ in m.lineas.get("105", ())):
        a.append(
            "Hay ingresos sin IVA: se han puesto como exentos (casilla 105). Si alguno no lo es, díselo a quien presente el 390."
        )
    return a


def es_alquiler(x):
    from .retenciones import ALQUILER

    return x.get("concepto") == ALQUILER


def _con_quien(x, clave):
    """Con quién es una operación, para el 347: {quien (por lo que se junta), nif, operador, pais}; None si no va en él: sin identificar, lo que
    va al 349 (la mercancía y los servicios con empresas de otro país de la UE), lo de la ventanilla única (369) y lo que se importa o se
    exporta (art. 33.2.g). Lo demás de alguien de fuera sí va, con su país: los servicios de quien no es de la UE o a quien no es de la UE,
    o los de una empresa de la UE que no pasan por el 349 (un hotel de París, o alojar aquí a los de una empresa francesa)."""
    nif, causa = x.get("nif") or "", x.get("causa")
    if (causa == "E2" or x.get("que_es") == "I07" or x.get("oss")) if clave == "B" else (x.get("sin_factura") or x.get("clave") not in ("", None, "ISP")):
        return None  # una indemnización (I07) no es una operación; una subvención recibida, sí (art. 33.1)
    if nif_valido(nif):
        return {"quien": nif, "nif": nif, "operador": "", "pais": ""}
    if clave == "A" and x.get("clave") != "ISP" and not x.get("ajeno"):  # mercancía que pasa por la aduana, o de quien no se sabe de dónde es (lo avisa el trimestre)
        return None
    if nif_extranjero(nif) and not x.get("particular"):
        pais, numero = nif_ue(nif)
        return None if clave == "B" and causa in ("E5", "N2") else {"quien": pais + numero, "nif": "", "operador": pais + numero, "pais": "GR" if pais == "EL" else pais}
    pais = x.get("pais") or ""
    return {"quien": nif or x["nombre"], "nif": "", "operador": "", "pais": pais} if pais not in ("", "ES") or x.get("clave") == "ISP" else None


def modelo_347(ingresos, gastos, propio="", locales=(), caja=None, sin_compras=False, efectivo=None):
    """[{nif, nombre, clave, local, caja, isp, pais, operador, total, trimestres: [4], anual, cobrado, metalico}]. Clave A: compras; B: ventas.
    Fuera: sin identificar, lo del 349 (`_con_quien`), los gastos sin factura, las operaciones con retención (ya van en el 190 o el 180; art.
    33.2.i del RD 1065/2007) y el NIF `propio`. El límite de 3.005,06 € se mira con todo lo de cada uno junto, pero va en líneas aparte (art. 34.1):

    - el alquiler del local del negocio («local»; `locales`: los NIF de quien lo alquila);
    - las compras en las que el IVA lo declara quien compra («isp»), sin ese IVA (art. 34.2.b);
    - lo que va por el criterio de caja («caja»; `caja`: lo de `caja.preparar`): el año entero, sin trimestres, y además lo cobrado o pagado
      en el año («cobrado», con lo de las facturas del año anterior si ya pasaban del límite entonces, como en el ejemplo de la AEAT). Quien
      está acogido lo da todo por años («anual»; art. 33.1).

    `sin_compras`: quien va en módulos y en recargo de equivalencia no declara lo que compra, solo aquello de lo que emite factura (art.
    32.b). `efectivo`: {nif: importe} de lo cobrado en metálico; se dice si pasa de 6.000 € («metalico»)."""
    suma, todo = {}, [("A", x) for x in ([] if sin_compras else gastos)] + [("B", x) for x in ingresos]
    cobros = [(clave, x) for clave, lista in (("A", "gastos"), ("B", "ingresos")) for x in (caja or {}).get(lista, ()) if x.get("caja")]

    def factura(clave, x):  # la retención va solo en la primera línea de la factura (una por tipo de IVA), pero es de toda ella
        return clave, x.get("id") or ((x["numero"], x.get("nif")) if x.get("numero") else id(x))

    retenidas = {factura(clave, x) for clave, x in todo + cobros if x.get("retencion")}
    for clave, x in todo + cobros:
        quien = _con_quien(x, clave)
        if not quien or (propio and quien["nif"] == propio) or factura(clave, x) in retenidas:
            continue
        local, suyo = clave == "A" and quien["nif"] in locales and es_alquiler(x), x.get("clave") == "ISP"
        de_caja = bool(x.get("en_caja") or x.get("caja"))
        d = suma.setdefault((quien["quien"], clave, local, de_caja, suyo), quien | {
            "nombre": x["nombre"], "clave": clave, "local": local, "caja": de_caja, "isp": suyo, "alquiler": False, "trimestres": [0] * 4,
            "inmuebles": [0] * 4, "cobrado": 0, "metalico": 0, "lineas": []})
        d["alquiler"] = d["alquiler"] or (clave == "A" and es_alquiler(x))
        total = x["base"] + (0 if suyo else x["cuota"]) + (x.get("recargo") or 0)
        if x.get("caja"):  # un cobro o un pago: lo que se declara es la factura, y esto, además
            d["cobrado"] = round(d["cobrado"] + total, 2)
            continue
        d["trimestres"][x["t"] - 1] += total
        if x.get("no_habitual") == "106" and x.get("causa") != "N1":  # la venta de un inmueble: está en el total y, además, se dice aparte
            d["inmuebles"][x["t"] - 1] = round(d["inmuebles"][x["t"] - 1] + total, 2)
        d["lineas"].append((x, round(total, 2)))
    por_años = bool(caja) and (caja["propio"] or any(x.get("propia") for _, x in cobros))
    junto = {}
    for d in suma.values():
        d["trimestres"] = [round(n, 2) for n in d["trimestres"]]
        d["total"], d["anual"] = round(sum(d["trimestres"]), 2), por_años or d["caja"]
        if d["anual"]:
            d["trimestres"] = [0] * 4
        junto[d["quien"], d["clave"]] = round(junto.get((d["quien"], d["clave"]), 0) + d["total"], 2)
    antes = {(d["quien"], d["clave"]) for d in modelo_347(*caja["antes"], propio, locales)} if cobros and caja.get("antes") else ()
    hay = [d for d in suma.values() if abs(junto[d["quien"], d["clave"]]) > LIMITE_347 or d["cobrado"] and (d["quien"], d["clave"]) in antes]
    hay.sort(key=lambda d: (d["clave"], -junto[d["quien"], d["clave"]], d["quien"], d["local"], d["caja"], d["isp"]))
    for nif, n in (efectivo or {}).items():
        if n > EFECTIVO_347 and (suya := next((d for d in hay if d["clave"] == "B" and d["nif"] == nif), None)):
            suya["metalico"] = round(n, 2)
    return hay


def dicho_347(d):
    """Por qué una línea va aparte o qué más dice, para el Excel."""
    return ", ".join(t for si, t in ((d.get("local"), "alquiler del local"), (d.get("caja"), "criterio de caja"), (d.get("isp"), "el IVA lo declaras tú"),
                                     (d.get("pais"), f"de otro país: {d.get('pais')}"), (d.get("metalico"), f"en efectivo, {eur(d.get('metalico') or 0)}"),
                                     (any(d.get("inmuebles") or ()), f"venta de inmuebles, {eur(sum(d.get('inmuebles') or ()))}")) if si)


def avisos_347(lista, ingresos, gastos, decididos=()):
    """`decididos`: los NIF de los que alguien ya ha dicho si el alquiler es del local del negocio o no."""
    a = []
    dudas = sorted({d["nombre"] for d in lista if d["clave"] == "A" and d["alquiler"] and not d["local"] and d["nif"] not in decididos})
    if dudas:
        a.append(f"Alquileres sin retención en el 347: {', '.join(dudas)}. Si es el local del negocio, márcalo en su fila: va en una línea "
                 "aparte, como arrendamiento de local de negocio.")
    sin_nif = round(
        sum(
            x["base"] + x["cuota"]
            for x in ingresos
            if not x.get("nif")
            and x.get("hasta") == ""
            and abs(x["base"] + x["cuota"]) > LIMITE_347
        ),
        2,
    )
    if sin_nif:
        a.append(
            "Hay ingresos de más de 3.005,06 € sin NIF del cliente: si es una sola persona o empresa, hace falta su NIF para el 347."
        )
    lejos = {}  # servicios a alguien de fuera del que no se sabe el país (el número escrito no empieza por sus dos letras)
    for x in ingresos:
        if x.get("causa") == "N2" and not x.get("oss") and not nif_valido(x.get("nif") or "") and not nif_extranjero(x.get("nif") or "") and not x.get("pais"):
            quien = x["nombre"] or x.get("nif") or x["numero"]
            lejos[quien] = lejos.get(quien, 0) + x["base"]
    if sin_pais := sorted(q for q, n in lejos.items() if abs(n) > LIMITE_347):
        a.append(f"Para el 347 falta el país de {', '.join(sin_pais)}: en «Ingresos», escribe su número con las dos letras del país delante (CH de Suiza, US de Estados Unidos…).")
    cerca = sorted(
        {x["nombre"] for x in gastos if x.get("retencion") and not x.get("sin_factura")}
    )
    if cerca:
        a.append(
            f"Fuera del 347 por llevar retención (van en el 190 o el 180): {', '.join(cerca)}."
        )
    return a


def resumen_anual(f, negocio, año, m, terceros, lista, bienes=(), perceptores=(), de_varios=None, pagos=None, sin_390=False):
    """Excel con el 390, el 347 y de dónde sale cada cifra. En una comunidad de bienes, también lo que le toca a cada uno (`de_varios`:
    `atribucion.del_año`; `pagos`: el 130 de cada uno, por trimestres). `sin_390`: no lo presenta (el porqué va en los avisos)."""
    from datetime import date

    import openpyxl
    from openpyxl.styles import Alignment

    from .libros import CABECERA, SUAVE, _eur, letra, limpia, para_imprimir, sin_formulas

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resumen" if sin_390 else "390"
    for c, ancho in zip("ABC", (10, 62, 18)):
        ws.column_dimensions[c].width = ancho

    def fila(hoja, *v, negrita=False, fondo=None, color=None):
        hoja.append(limpia(v))
        for c in hoja[hoja.max_row]:
            c.font, c.alignment, c.number_format = letra(bold=negrita, color=color), Alignment(wrap_text=True, vertical="top"), "#,##0.00"
            if fondo:
                c.fill = fondo

    def ancha(texto, **k):
        fila(ws, texto, **k)
        ws.merge_cells(start_row=ws.max_row, end_row=ws.max_row, start_column=1, end_column=3)
        ws.row_dimensions[ws.max_row].height = 15 * -(-len(texto) // 88) + 2

    ancha(f"{negocio['nombre']}, resumen del año {año}", negrita=True)
    ancha(f"{AVISO} Vale para el territorio común (no para Canarias, Ceuta, Melilla, el País Vasco ni Navarra).")
    fila(ws)
    ancha("Conviene saberlo", negrita=True, fondo=SUAVE)
    for x in lista or ["Nada."]:
        ancha(x)
    if not sin_390:
        fila(ws)
        fila(ws, "Casilla", "Modelo 390 (resumen anual del IVA)", "Importe", negrita=True, fondo=CABECERA, color="FFFFFF")
        for c, texto in TITULOS_390:
            if m.get(c) or c in IMPORTANTES_390:
                fila(ws, c, texto, m.get(c, 0), negrita=c in IMPORTANTES_390)

    ws = wb.create_sheet("347")
    de_caja = any(d["caja"] for d in terceros)
    fila(ws, "NIF", "Nombre", "Clave", "1T", "2T", "3T", "4T", "Total del año", *(["Cobrado o pagado en el año"] if de_caja else []), negrita=True, fondo=CABECERA, color="FFFFFF")
    for d in terceros:
        fila(ws, d["nif"] or d["operador"], d["nombre"] + (f" ({dicho})" if (dicho := dicho_347(d)) else ""), d["clave"], *([None] * 4 if d["anual"] else d["trimestres"]), d["total"],
             *([d["cobrado"] if d["caja"] else None] if de_caja else []))
    if not terceros:
        fila(ws, None, "Nadie pasa de 3.005,06 € en el año: no hace falta presentar el 347.")
    for c, ancho in zip("ABCDEFGHI", (15, 44, 7, 12, 12, 12, 12, 14, 14)):
        ws.column_dimensions[c].width = ancho
    ws.freeze_panes = "A2"

    from .informativas import llamarlo

    ws = wb.create_sheet("190 y 180")
    fila(ws, "Modelo", "Clave", "NIF", "Nombre", "Pagado en el año", "Retenciones", negrita=True, fondo=CABECERA, color="FFFFFF")
    for x in perceptores:
        fila(ws, x["modelo"], x["clave"] + x["subclave"].replace("00", ""), x["nif"], llamarlo(x), x["importe"], x["retencion"])
    if not perceptores:
        fila(ws, None, None, None, "No hay sueldos, profesionales ni alquileres con retención este año.")
    for c, ancho in zip("ABCDEF", (8, 7, 13, 40, 16, 14)):
        ws.column_dimensions[c].width = ancho
    ws.freeze_panes = "A2"

    if de_varios:
        from .atribucion import llamarlo

        ws = wb.create_sheet("Partícipes")
        fila(ws, "NIF", "Nombre", "Su parte (%)", "Días del año", "Lo que le toca", "De eso, por trabajar en ella", "Gastos de difícil justificación",
             "En su renta, antes de lo que ha pagado él solo", "Lo que ha pagado él solo", "Le queda", "Retenciones", "Pagos a cuenta (130)", negrita=True, fondo=CABECERA, color="FFFFFF")
        for x in de_varios["socios"]:
            fila(ws, x["nif"], llamarlo(x), x["parte"], x["dias"], x["atribuido"], x["trabajo"], x["dificil"], x["importe"], x["propios"], x["suyo"], x["retencion"],
                 round(sum(max(0, m["19"]) for m in (pagos or {}).get(x["clave"], {}).values()), 2))
        fila(ws)
        for x in (f"{negocio['nombre']} ({negocio.get('nif', '')}), año {año}: ha ganado {_eur(de_varios['neto'])}. Lo de cada uno va en su renta, en el régimen de "
                  "atribución de rentas (actividades económicas).", "Esta hoja vale para decírselo a cada uno por escrito (art. 90.3 de la Ley del IRPF)."):
            fila(ws, None, x)
            ws.merge_cells(start_row=ws.max_row, end_row=ws.max_row, start_column=2, end_column=12)
        for c, ancho in zip("ABCDEFGHIJKL", (13, 40, 10, 9, 14, 14, 14, 16, 14, 14, 13, 14)):
            ws.column_dimensions[c].width = ancho
        ws.freeze_panes = "A2"

    ws = wb.create_sheet("Amortizaciones")
    fila(ws, "Bien", "Tipo", "Desde", "Valor", "% al año", "% de uso", "1T", "2T", "3T", "4T", "Gasto del año", "Amortizado", "Queda",
         negrita=True, fondo=CABECERA, color="FFFFFF")
    for x in bienes:
        fila(ws, x["nombre"], x["clase"], date.fromisoformat(x["desde"]), x["valor"], x["porcentaje"], x["afecto"], *x["trimestres"], x["gasto"],
             x["acumulado"], x["pendiente"])
        ws.cell(ws.max_row, 3).number_format = "dd/mm/yyyy"
    if not bienes:
        fila(ws, "No hay bienes de inversión que amortizar este año.")
    for c, ancho in zip("ABCDEFGHIJKLM", (34, 30, 11, 12, 9, 9, 10, 10, 10, 10, 13, 12, 12)):
        ws.column_dimensions[c].width = ancho
    ws.freeze_panes = "A2"

    ws = wb.create_sheet("De dónde sale")
    fila(ws, "Modelo", "Casilla o NIF", "Importe", "Fecha", "Número", "Nombre", "Está en", negrita=True, fondo=CABECERA, color="FFFFFF")
    for modelo, partes in (("390", ((c, m.lineas[c]) for c in sorted(m.lineas))), ("347", ((d["quien"], d["lineas"]) for d in terceros)),
                          ("190/180", ((x["nif"] or x["nombre"], x["lineas"]) for x in perceptores))):
        for clave, lineas in partes:
            for x, importe in lineas:
                ws.append(limpia([modelo, clave, importe, date.fromisoformat(x["fecha"]) if x.get("fecha") else None, x.get("numero", ""), x["nombre"], x.get("de", "")]))
                ws.cell(ws.max_row, 3).number_format, ws.cell(ws.max_row, 4).number_format = "#,##0.00", "dd/mm/yyyy"
                ws.cell(ws.max_row, 4).alignment = Alignment(horizontal="center")
    for c, ancho in zip("ABCDEFG", (9, 13, 14, 12, 22, 40, 44)):
        ws.column_dimensions[c].width = ancho
    ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions
    for ws in wb.worksheets:  # la primera es un texto; las demás, tablas anchas (la de «Partícipes» se le da a cada uno)
        para_imprimir(ws, apaisada=ws is not wb.worksheets[0], titulos=None if ws is wb.worksheets[0] else "1:1")
    sin_formulas(wb).save(f)  # el nombre de un proveedor que empiece por «=» es texto, no una fórmula


# ---------------------------------------------------------------- el fichero del 347 para la sede de Hacienda
# Diseño de registro de la Orden del modelo 347 (registros de 500 posiciones): tipo 1, el declarante; tipo 2, cada declarado.

def _letras(texto, largo):
    """Mayúsculas sin tildes (salvo Ñ y Ç), sin símbolos raros, a la izquierda y rellenas de espacios."""
    import unicodedata

    t = "".join(c if c in "ÑÇ" else unicodedata.normalize("NFD", c)[0] for c in str(texto).upper())
    t = " ".join(re.sub(r"[^A-Z0-9ÑÇ &,.\-]", " ", t).split())
    return t[:largo].ljust(largo)


def nombre_oficial(nombre, nif, largo=40):
    """Un nombre como lo piden los ficheros: el de una persona, apellidos y nombre sin la coma de en medio («Apellidos, Nombre»)."""
    return _letras(str(nombre).replace(",", " ") if re.match(r"[\dXYZKLM]", nif) else nombre, largo)


def nueve_cifras(telefono):
    """Un teléfono de España como lo piden los ficheros, sin el «+34» de delante; vacío si no tiene nueve cifras."""
    n = re.sub(r"^(00)?34(?=\d{9}$)", "", re.sub(r"\D", "", str(telefono or "")))
    return n if len(n) == 9 else ""


def _cifra(n, largo=15):
    """Signo (espacio o N) y el importe en céntimos con ceros delante."""
    return ("N" if n < 0 else " ") + f"{round(abs(n) * 100):0{largo}d}"


def identifica(modelo, año, sustituye=None):
    """Las posiciones 108 a 135 de quien declara, iguales en el 347, el 190, el 180 y el 184: el número de la declaración (uno distinto por cada una de ese modelo y
    año) y, en la que sustituye a otra (`sustituye`: su número y el de la otra), la «S» y el número de la otra."""
    numero, anterior = sustituye or (f"{modelo}{año}000001", "")
    return f"{numero} {'S' if anterior else ' '}{anterior or '0' * 13}"


def fichero_347(año, declarante, terceros, sustituye=None):
    """Bytes del fichero. `declarante`: {nif, nombre, telefono, contacto}; `terceros`: lo de `modelo_347` con su `provincia`; `sustituye`: `identifica`."""
    nif = declarante["nif"]
    cab = ("1347" + str(año) + nif.ljust(9) + nombre_oficial(declarante["nombre"], nif) + "T" + nueve_cifras(declarante["telefono"])
           + _letras(declarante["contacto"].replace(",", " "), 40) + identifica("347", año, sustituye) + f"{len(terceros):09d}" + _cifra(sum(d["total"] for d in terceros))
           + "0" * 9 + _cifra(0)).ljust(500)
    filas = [cab]
    for d in terceros:
        de_inmuebles = d.get("inmuebles") or [0] * 4  # por años, solo el total: los trimestres van a cero
        trimestres = "".join(_cifra(n) + _cifra(0 if d.get("anual") else i) for n, i in zip(d["trimestres"], de_inmuebles))
        metalico, pais = d.get("metalico") or 0, d.get("pais") or ""
        r = ("2347" + str(año) + nif.ljust(9) + d["nif"].ljust(9) + " " * 9 + nombre_oficial(d["nombre"], d["nif"]) + "D" + ("99" if pais else d["provincia"]) + pais.ljust(2)
             + " " + d["clave"] + _cifra(d["total"]) + " " + ("X" if d.get("local") else " ") + _cifra(metalico)[1:] + _cifra(sum(de_inmuebles)) + (str(año) if metalico else "0000") + trimestres
             + (d.get("operador") or "").ljust(17) + ("X" if d.get("caja") else " ") + ("X" if d.get("isp") else " ") + " " + _cifra(d.get("cobrado") or 0) + "0" * 6)
        filas.append(r.ljust(500))
    assert all(len(f) == 500 for f in filas)
    return "".join(filas).encode("latin-1")


def errores_declarante(declarante):
    """Lo que falta de quien declara para los ficheros del 347, el 190 y el 180."""
    mal = []
    if not nif_valido(declarante.get("nif", "")):
        mal.append("El NIF del negocio no es válido.")
    if not declarante.get("nombre", "").strip():
        mal.append("Falta el nombre del declarante tal como lo tiene Hacienda (en una persona: apellidos y nombre).")
    if not nueve_cifras(declarante.get("telefono")):
        mal.append("Falta un teléfono de contacto de 9 cifras.")
    if not declarante.get("contacto", "").strip():
        mal.append("Falta la persona de contacto.")
    return mal


def errores_347(declarante, terceros):
    """Lo que falta para poder hacer el fichero."""
    from .terceros import PROVINCIAS

    mal = errores_declarante(declarante)
    sin = list(dict.fromkeys(d["nombre"] for d in terceros if d["nif"] and d.get("provincia") not in PROVINCIAS))  # un NIF puede ir en dos líneas
    if sin:
        mal.append("Falta la provincia de: " + ", ".join(sin) + ".")
    if sin := list(dict.fromkeys(d["nombre"] for d in terceros if not d["nif"] and not d.get("pais"))):
        mal.append(f"Falta el país de: {', '.join(sin)}. No tiene NIF español: escribe de dónde es en «Tipo de gasto» del trimestre.")
    return mal
