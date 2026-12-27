"""Prorrata del IVA (arts. 102 a 110 de la Ley del IVA): quien hace a la vez operaciones que dan derecho a deducir y otras exentas que no
(alquiler de vivienda, sanidad, enseñanza, seguros…) solo deduce una parte del IVA de sus compras.

- Porcentaje (art. 104.Dos): lo que da derecho a deducir entre el total, por cien, redondeado a la unidad superior. Fuera de los dos
  lados, las operaciones no sujetas por los arts. 7 y 14 (N1). Con derecho: las que llevan IVA, las exentas de los arts. 21 a 25
  (E2 a E5) y las no sujetas por reglas de localización (N2), que lo darían hechas aquí (art. 94.Uno.2.º). Sin derecho: las exentas del
  art. 20 (E1) o de otra causa (E6) y las líneas escritas a mano al 0 %, como en el 390 (casilla 105). La venta de un bien de inversión
  o de un inmueble del negocio («no_habitual», `bienes.vendidos`) no cuenta en ningún lado (art. 104.Tres, 3.º y 4.º); las operaciones
  financieras accesorias no se separan: si las hay, se escribe el porcentaje.
- Durante el año se deduce con el provisional: el definitivo del año anterior (art. 105.Dos) o el que se escriba (el primer año, el que
  se propone a Hacienda). En el último periodo se regulariza con el definitivo del año (casilla 44 del 303, 522 del 390).
- Prorrata especial (art. 106): lo comprado solo para lo que da derecho se deduce entero; lo comprado solo para lo exento, nada; lo
  común, con el porcentaje. Es obligatoria si con la general se deduciría un 10 % más (art. 103.Dos.2.º): se avisa.
- Bienes de inversión (arts. 107 a 109): los cuatro años siguientes al de la compra (nueve en los inmuebles), si el definitivo del año se
  aparta más de 10 puntos del del año de la compra, se regulariza una quinta parte (una décima) de la diferencia (casilla 43 del 303,
  63 del 390). El que se vende en ese plazo se regulariza de una vez por los años que le quedan (art. 110, `por_venta`), también sin
  prorrata.

El IVA que no se deduce por la prorrata es gasto en el 130 (y, en un bien de inversión, más valor del bien). Las regularizaciones de
fin de año, gasto o ingreso de ese año (cuentas 634 y 639 del Plan General Contable): en el 130 del 4.º trimestre, casilla 02."""

import re
from decimal import ROUND_CEILING, Decimal

from .bienes import INMUEBLES, MINIMO_IVA, de_inversion
from .importes import eur as _eur

TIPOS = {
    "": "Sin prorrata",
    "general": "General (art. 104)",
    "especial": "Especial (art. 106)",
}
USOS = {
    "": "Común (por el porcentaje)",
    "derecho": "Solo para lo que lleva IVA",
    "exento": "Solo para lo exento",
}
CAMBIOS = {
    "": "Sigue igual",
    "optar": "Optar por la especial",
    "revocar": "Revocar la especial",
}
SIN_DERECHO = {"E1", "E6"}
FUERA = {"N1"}


def operaciones(ingresos):
    """(total, con derecho a deducir) de las ventas e ingresos."""
    total = con = 0.0
    for x in ingresos:
        causa = x.get("causa")
        if causa in FUERA or x.get("no_habitual"):
            continue
        total += x["base"]
        if not (
            causa in SIN_DERECHO or (not causa and not x["cuota"] and not x["tipo"])
        ):
            con += x["base"]
    return round(total, 2), round(con, 2)


def porcentaje(total, con):
    """El de deducción, redondeado a la unidad superior; None si no hay operaciones."""
    if total <= 0:
        return None
    p = (Decimal(str(con)) * 100 / Decimal(str(total))).quantize(
        Decimal(1), rounding=ROUND_CEILING
    )
    return int(min(100, max(0, p)))


def leer_anteriores(texto):
    """«2024: 80; 2025: 75» → {2024: 80, 2025: 75}. ValueError si no se entiende."""
    sale = {}
    for trozo in filter(None, (t.strip() for t in re.split(r"[;\n]", texto or ""))):
        m = re.fullmatch(r"(\d{4})\s*[:=]\s*(\d{1,3})\s*%?", trozo)
        if not m or int(m[2]) > 100:
            raise ValueError(
                f"«{trozo}» no se entiende: escribe el año y su porcentaje definitivo, como «2025: 75»"
            )
        sale[int(m[1])] = int(m[2])
    return sale


def del_año(b, año):
    """El definitivo de un año, con lo que hay en la carpeta (ingresos escritos y emitidas); None si no hay nada de ese año."""
    from .apuntes import leer
    from .bienes import con_lo_vendido
    from .emitir import Emision

    ingresos = con_lo_vendido(b, leer(b.hoja(año), año)[0] + Emision(b).ingresos(año))
    return porcentaje(*operaciones(ingresos)) if ingresos else None


def definitiva(b, año, escritos):
    """El definitivo de un año anterior: el escrito en «Datos del año» o, si no, el que sale de la carpeta."""
    return escritos[año] if año in escritos else del_año(b, año)


def preparar(b, año, datos):
    """Lo que hace falta antes de leer las facturas: {tipo, provisional, de_donde} o None sin prorrata."""
    if not datos.get("prorrata"):
        return None
    if datos.get("prorrata_provisional") is not None:
        pct, de = datos["prorrata_provisional"], "escrito en «Datos del año»"
    else:
        pct = definitiva(b, año - 1, datos.get("prorratas_anteriores") or {})
        de = f"el definitivo de {año - 1}"
    return {
        "tipo": datos["prorrata"],
        "provisional": pct,
        "de_donde": de if pct is not None else None,
        "especial": datos["prorrata"] == "especial",
    }


def aplicar(pr, cuota_plena, uso):
    """(deducible, común) de una línea con `cuota_plena` deducible sin prorrata."""
    pct = pr["provisional"] if pr["provisional"] is not None else 100
    if pr["especial"] and uso == "derecho":
        return cuota_plena, False
    if pr["especial"] and uso == "exento":
        return 0, False
    return round(cuota_plena * pct / 100, 2), True


def cerrar(pr, b, año, ingresos, gastos, facturas, bienes, escritos):
    """Con todo el año: definitivo, regularizaciones (43 y 44) y avisos. Rellena `pr` y lo devuelve."""
    pr["total"], pr["con_derecho"] = operaciones(ingresos)
    pr["definitiva"] = porcentaje(pr["total"], pr["con_derecho"])
    pr["avisos"] = []
    definitivo = pr["definitiva"] if pr["definitiva"] is not None else pr["provisional"]
    comunes = [x for x in gastos if x.get("comun")]
    pr["44"] = 0.0
    if definitivo is not None and pr["provisional"] is not None:
        pr["44"] = round(
            sum(
                round(x["pleno"] * definitivo / 100, 2) - x["deducible"]
                for x in comunes
            ),
            2,
        )
    pr["43"], pr["bienes"] = _bienes(pr, b, año, ingresos, facturas, bienes, escritos, definitivo)
    por_ellos, detalle, avisos = por_venta(b, año, escritos, ingresos, facturas, bienes, definitivo or 0)
    pr["43"], pr["bienes"], pr["avisos"] = round(pr["43"] + por_ellos, 2), pr["bienes"] + detalle, pr["avisos"] + avisos
    a = pr["avisos"]
    tipo = "especial" if pr["especial"] else "general"
    if pr["provisional"] is None:
        a.append(
            (
                "antes",
                f"Prorrata {tipo}: falta el porcentaje provisional (el definitivo de {año - 1}). Escríbelo en «Datos del año»; "
                "mientras, se deduce todo el IVA.",
            )
        )
    else:
        texto = f"Prorrata {tipo}: durante el año se deduce el {pr['provisional']} % del IVA de las compras ({pr['de_donde']})"
        if pr["definitiva"] is not None:
            texto += (
                f". Con lo de este año, el definitivo sale del {pr['definitiva']} % ({_eur(pr['con_derecho'])} con derecho a deducir "
                f"de {_eur(pr['total'])})"
            )
            if pr["44"]:
                texto += f": en el 303 del 4.º trimestre se regularizan {_eur(pr['44'])} (casilla 44)"
        a.append(("ojo", texto + "."))
    if pr["especial"] and not any(x.get("uso") for x in gastos):
        a.append(
            (
                "ojo",
                "Prorrata especial: ningún proveedor dice para qué se usa lo que compras (en «Tipo de gasto»): todo va por el porcentaje.",
            )
        )
    if (
        not pr["especial"]
        and definitivo is not None
        and any(x.get("uso") for x in gastos)
    ):
        general = sum(
            round(x["pleno"] * definitivo / 100, 2) for x in gastos if "pleno" in x
        )
        especial = sum(
            x["pleno"]
            if x.get("uso") == "derecho"
            else 0
            if x.get("uso") == "exento"
            else round(x["pleno"] * definitivo / 100, 2)
            for x in gastos
            if "pleno" in x
        )
        if general >= especial * 1.1 and general - especial > 0.005:
            a.append(
                (
                    "antes",
                    f"Con la prorrata general se deducen {_eur(general)} y con la especial {_eur(especial)}: un 10 % o más de "
                    "diferencia hace obligatoria la especial (art. 103.Dos.2.º de la Ley del IVA). Cámbiala en «Datos del año».",
                )
            )
    return pr


def de_su_factura(b, año, facturas, bienes):
    """Los bienes de años anteriores escritos a mano sin decir con qué factura se compraron pasan a ser de la que coincide en día y valor (solo en
    memoria; los de este año, en `bienes.enlazar`). Sin ella, el IVA de un local se regularizaba en cinco años y no en diez, y el de lo que se
    vende no se podía regularizar."""
    from .apuntes import de_facturas, leer
    from .bienes import enlazar, propuestos

    for antes in sorted({x["desde"].year for x in bienes if not x.get("factura") and x["desde"].year < año}):
        if suyas := [f for f in facturas if (f["datos"].get("fecha") or "")[:4] == str(antes)]:
            _, _, tratos, datos, _ = leer(b.hoja(antes), antes)
            enlazar(bienes, propuestos(de_facturas(suyas, tratos, antes, {}, None, datos["recargo"], preparar(b, antes, datos), datos["sin_303"]), bienes))


def compras(b, desde, hasta, facturas, bienes):
    """Los bienes de inversión con IVA deducible comprados en esos años: [{año, lineas (en ellas, «deducible» es todo el IVA que se puede deducir,
    sin la prorrata), bien (o {}), hasta (el último año en que se regulariza: el cuarto después de empezar a usarlo, o el noveno en los
    inmuebles; art. 107.Uno y Tres), uso (si se compró con la prorrata especial para un solo uso), prorrata (la de ese año)}]."""
    from .aduana import comprado_con
    from .apuntes import de_facturas, leer, trato_de

    clase, sale = {x.get("factura"): x for x in bienes if x.get("factura")}, []
    for año in range(desde, hasta + 1):
        _, _, tratos, datos, _ = leer(b.hoja(año), año)
        por_factura = {}
        for x in de_facturas(facturas, tratos, año, {}, None, datos["recargo"], sin_303=datos["sin_303"]):
            if de_inversion(x) and x["deducible"]:
                por_factura.setdefault(x["id"], []).append(x)
        for i, ls in por_factura.items():
            bien = (comprado_con(ls, bienes, facturas) if ls[0].get("dua") else None) or clase.get(i) or {}
            uso = datos["prorrata"] == "especial" and trato_de({"nif_emisor": ls[0]["nif"], "emisor": ls[0]["nombre"], "numero_factura": ls[0]["numero"]}, tratos).get("uso")
            empieza = max(año, bien["desde"].year) if bien else año
            sale.append({"año": año, "lineas": ls, "bien": bien, "hasta": empieza + (9 if bien.get("clase") in INMUEBLES else 4), "uso": uso or "", "prorrata": datos["prorrata"]})
    return sale


def _bienes(pr, b, año, ingresos, facturas, bienes, escritos, definitivo):
    """Regularización de los bienes de inversión de años anteriores: (importe, [detalle]). Avisa de lo que no se puede calcular.

    No se regulariza por el porcentaje lo que ya salió (su entrega se regulariza de una vez, art. 110: `por_venta`) ni, comprado con la
    prorrata especial, lo de un solo uso: de eso se dedujo todo o nada (art. 106.Uno), no el porcentaje del año. Lo que se rompe, se
    pierde o lo roban no se regulariza después, pero sí el año en que pasa (art. 107.Seis). Ni nada, por el porcentaje, los años de después de
    cerrar (`cerrado`): lo que se venda entonces, sí."""
    if definitivo is None or pr.get("cerrado"):
        return 0.0, []
    vendido = {i for x in ingresos for i in x.get("vendido") or ()}
    total, detalle, sin_dato = 0.0, [], set()
    for c in compras(b, año - 10, año - 1, facturas, bienes):
        antes, ls, bien, uso = c["año"], c["lineas"], c["bien"], c["uso"]
        if año > c["hasta"]:
            continue
        baja = str(bien.get("hasta") or "")[:4]  # el bien leído (`bienes.leer`) lleva la baja en «hasta»
        if baja and baja < str(año) or bien.get("id") in vendido:
            continue  # salió un año anterior (se regularizó entonces, y ya no hay más) o se vende en este
        if baja == str(año) and bien["motivo"] not in ("03", "04", "05", "06"):
            pr["avisos"].append(
                (
                    "antes",
                    f"El bien de la factura {ls[0]['numero']} de {ls[0]['nombre']} se dio de baja dentro del plazo de "
                    "regularización: su venta o entrega se regulariza de una vez (art. 110 de la Ley del IVA). Di en «Año» por qué "
                    "se fue y, si se vendió, el número de su factura.",
                )
            )
            continue
        if uso:
            if not pr["especial"]:
                pr["avisos"].append(
                    (
                        "antes",
                        f"El bien de la factura {ls[0]['numero']} de {ls[0]['nombre']} se compró en {antes} con la prorrata especial y "
                        f"para un solo uso (de su IVA se dedujo {'todo' if uso == 'derecho' else 'nada'}), y este año la prorrata es la "
                        "general: si hay que regularizarlo (arts. 107 a 109 de la Ley del IVA), se hace a mano.",
                    )
                )
            continue
        pct = definitiva(b, antes, escritos)
        if pct is None:
            sin_dato.add(antes)
            continue
        if abs(definitivo - pct) <= 10:
            continue
        cuota = round(sum(x["deducible"] for x in ls), 2)
        importe = round(cuota * (definitivo - pct) / 100 / (10 if bien.get("clase") in INMUEBLES else 5), 2)
        total += importe
        detalle.append(
            {
                "factura": ls[0]["numero"],
                "nombre": ls[0]["nombre"],
                "fecha": ls[0]["fecha"],
                "año": antes,
                "cuota": cuota,
                "antes": pct,
                "ahora": definitivo,
                "importe": importe,
                "de": ls[0]["de"],
                **_para_el_libro(ls, bien),
            }
        )
    for antes in sorted(sin_dato):
        pr["avisos"].append(
            (
                "antes",
                f"Hay bienes de inversión comprados en {antes} y no se sabe su prorrata definitiva: escríbela en «Datos del "
                "año» (prorratas de años anteriores) para regularizar su IVA (casilla 43).",
            )
        )
    return round(total, 2), detalle


def _para_el_libro(ls, bien, parte=1):
    """Lo que pide además el libro de bienes de inversión (`libro_bienes`): de qué bien y de qué factura es, y por tipos de IVA, la base y lo
    deducible sin la prorrata. `parte`: la de ese bien, si en la factura hay varios."""
    por_tipo = {}
    for x in ls:
        t = por_tipo.setdefault(x["tipo"], [0, 0])
        t[0], t[1] = t[0] + x["base"] * parte, t[1] + x["deducible"] * parte
    return {"bien": bien.get("id"), "factura_id": ls[0]["id"], "lineas": [(round(n, 2), tipo, round(c, 2)) for tipo, (n, c) in sorted(por_tipo.items())]}


def por_venta(b, año, escritos, ingresos, facturas, bienes, definitivo=None):
    """(importe, [detalle], avisos) de los bienes de inversión que se venden este año antes de acabar el periodo en que se regularizan: se hace
    de una vez, por los años que quedan contando el de la venta (art. 110 de la Ley del IVA; el ejemplo del Manual del IVA está en las pruebas).

    Vendido con IVA (o sin él pero con derecho a deducir: al extranjero, o si lo declara quien compra), es como si esos años se usara solo
    para lo que da derecho: se deduce lo que faltaba, sin pasar del IVA de la venta. Vendido exento, como si se usara solo para lo exento: se
    devuelve lo que se dedujo de esos años, y esto también sin prorrata (art. 110.Dos). `definitivo`: el porcentaje de este año, si la hay."""
    suyas = {}
    for x in ingresos:
        for i in x.get("vendido") or ():
            suyas.setdefault(i, []).append(x)
    salen = [x for x in bienes if x["id"] in suyas and x["valor"] >= MINIMO_IVA]
    if not salen:
        return 0.0, [], []
    compradas = {c["bien"].get("factura") or c["lineas"][0]["id"]: c for c in compras(b, año - 10, año, facturas, bienes)}
    total, detalle, avisos, tope, de_aqui = 0.0, [], [], {}, {f["id"] for f in facturas}
    for bien in salen:
        lineas, partes = suyas[bien["id"]], 10 if bien["clase"] in INMUEBLES else 5
        if lineas[0].get("causa") == "N1":  # con el negocio entero: quien compra sigue en su lugar (arts. 7.1.º y 110.Cuatro)
            continue
        clave, sin_iva = tuple(lineas[0]["vendido"]), not any(x["cuota"] for x in lineas)
        con_derecho = not sin_iva or lineas[0].get("causa") in ("S2", "E2", "E3", "E4", "E5", "N2")
        # lo que como mucho se deduce: el IVA de la venta o, si no lo lleva y da derecho, el que llevaría
        tope.setdefault(clave, round(sum(x["base"] * .21 if sin_iva else x["cuota"] for x in lineas), 2))
        if bien["factura"] not in compradas:
            # si la factura está aquí y no sale, es que no se dedujo nada o que ya pasaron esos años
            if bien["desde"].year + partes > año and (definitivo is not None or not con_derecho) and bien["factura"] not in de_aqui:
                avisos.append(("antes", f"Bien vendido antes de que acaben los {partes} años en que se regulariza su IVA (art. 110 de la Ley del IVA): «{bien['nombre']}», y aquí no está la "
                                        "factura con la que se compró. Si se dedujo su IVA, " + ("puede faltar por deducir una parte" if con_derecho else "hay que devolver la de los años que quedan")
                                        + ", en la casilla 43 del último 303 del año: calcúlalo a mano."))
            continue
        c = compradas[bien["factura"]]
        antes, ls, uso = c["año"], c["lineas"], c["uso"]
        quedan = min(partes, c["hasta"] + 1 - año)  # el de la venta cuenta entero; si se vende sin haberlo usado, todos (art. 110.Tres)
        if quedan <= 0:
            continue
        pct = {"derecho": 100, "exento": 0}[uso] if uso else 100 if not c["prorrata"] else definitivo if antes == año else definitiva(b, antes, escritos)
        if pct is None:
            avisos.append(("antes", f"Hay bienes de inversión comprados en {antes} y no se sabe su prorrata definitiva: escríbela en «Datos del "
                                    "año» (prorratas de años anteriores) para regularizar su IVA (casilla 43)."))
            continue
        juntos = sum(x["valor"] for x in bienes if x["factura"] == bien["factura"])  # varios bienes en una factura: a cada uno, su parte
        cuota = round(sum(x["deducible"] for x in ls) * bien["valor"] / juntos, 2)
        falta = cuota * ((100 if con_derecho else 0) - pct) / 100 * quedan / partes
        importe = round(min(falta, max(0, tope[clave])) if con_derecho else falta, 2)
        if con_derecho:
            tope[clave] = round(tope[clave] - importe, 2)
        if not importe:
            continue
        total += importe
        numero = next(x["numero"] for x in lineas)
        detalle.append({"factura": ls[0]["numero"], "nombre": ls[0]["nombre"], "fecha": ls[0]["fecha"], "año": antes, "cuota": cuota, "antes": pct,
                        "ahora": 100 if con_derecho else 0, "importe": importe, "de": ls[0]["de"], "venta": numero,
                        **_para_el_libro(ls, bien, bien["valor"] / juntos)})
        avisos.append(("ojo", f"Bien vendido {'con' if not sin_iva else 'sin'} IVA cuando quedaban {quedan} de los {partes} años en que se regulariza el de su compra: «{bien['nombre']}». "
                              f"{'Se deducen' if importe > 0 else 'Se devuelven'} de una vez {_eur(abs(importe))}, en la casilla 43 del último 303 del año (art. 110 de la Ley del IVA)."))
    return round(total, 2), detalle, avisos
