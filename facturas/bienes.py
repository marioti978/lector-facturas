"""Bienes de inversión y su amortización, en estimación directa simplificada.

Tabla de amortizaciones simplificada (Orden de 27 de marzo de 1998): coeficiente lineal máximo y periodo máximo. Se reparte por días,
sobre 365, desde que el bien empieza a usarse; así lo hace también Tugesto. Los bienes nuevos de hasta 300 € pueden gastarse de una
vez, con un tope de 25.000 € al año (libertad de amortización de los elementos de escaso valor, art. 12.3.e de la Ley del Impuesto
sobre Sociedades, al que remite la del IRPF).

Cada bien lleva un solo «% al año» para toda su vida. Lo que ya venía amortizado de otra manera (con otro programa, con otro
porcentaje o con la otra tabla) se escribe en «Ya amortizado» con su día: hasta ese día vale lo escrito y desde el siguiente se sigue
con el porcentaje de ahora, sin pasar nunca del valor."""

import re
from datetime import date

from .aduana import coste_de
from .comprobar import fecha_escrita, fecha_iso
from .importes import cantidad, solo_codigo
from .importes import eur as _eur

# clase → (nombre, % máximo, años máximos, código del libro de gastos)
CLASES = {
    "mobiliario": ("Mobiliario, instalaciones y enseres", 10, 20, "G28"),
    "maquinaria": ("Maquinaria", 12, 18, "G29"),
    "vehiculo": ("Vehículos", 16, 14, "G30"),
    "informatica": ("Ordenadores y programas", 26, 10, "G31"),
    "utiles": ("Útiles y herramientas", 30, 8, "G32"),
    "edificio": ("Locales y edificios (sin el suelo)", 3, 68, "G27"),
    "nave": ("Naves y edificios industriales (sin el suelo)", 3, 68, "G27"),
}
# Sociedades y estimación directa normal: la tabla del art. 12.1.a de la Ley del Impuesto sobre Sociedades (coeficiente máximo, periodo
# máximo). Cambia en los ordenadores, los útiles y los edificios que no son industriales (comerciales, de oficinas o de servicios: 2 %
# y 100 años); lo demás, igual que la simplificada.
CLASES_IS = {"informatica": (25, 8), "utiles": (25, 8), "edificio": (2, 100)}


def tabla(tabla_is=False):
    """{clase: (nombre, % máximo, años máximos, código del libro)} de la tabla que toca: la simplificada o la del Impuesto sobre Sociedades."""
    return {k: (v[0], *(CLASES_IS.get(k, v[1:3]) if tabla_is else v[1:3]), v[3]) for k, v in CLASES.items()}
ESCASO, TOPE_ESCASO = 300, 25000
# Por debajo de esto (500.000 pesetas) no es un bien de inversión para el IVA (art. 108.Dos.5.º de la Ley del IVA): se amortiza igual, pero su
# cuota va con las compras corrientes en el 303, el 390 y los libros, y no se regulariza después (arts. 107 a 110)
MINIMO_IVA = 3005.06


def de_inversion(x):
    """Si una línea de gasto es de un bien de inversión también para el IVA («menor»: lo marca `apuntes.de_facturas` por el importe). Los animales
    o los plantones comprados a un ganadero o a un agricultor en su régimen, no: lo que se le paga de más va en su casilla (`agraria`)."""
    return bool(x.get("inversion")) and not x.get("menor") and not x.get("agraria")


# Por qué deja de usarse un bien, con los códigos de «Causa» del libro registro de bienes de inversión (LSI.xlsx, nota 8)
MOTIVOS = {"02": "Vendido", "03": "Roto o tirado", "04": "Anticuado", "05": "Perdido", "06": "Robado", "99": "Ya no se usa"}
# Los que el libro identifica con un código además del nombre (LSI.xlsx, nota 16)
IDENTIFICADOR = {"vehiculo": "la matrícula", "edificio": "la referencia catastral", "nave": "la referencia catastral"}
INMUEBLES = ("edificio", "nave")

CAMPOS = (
    "id",
    "nombre",
    "clase",
    "fecha",
    "valor",
    "porcentaje",
    "afecto",
    "escaso",
    "baja",
    "factura",
    "amortizado",
    "amortizado_el",
)
# Lo que solo se guarda si se escribe: por qué se da de baja, con qué factura se vendió (o varias, con comas) y la matrícula o la referencia catastral
OPCIONALES = ("motivo", "venta", "identificador")


def limpiar(crudo):
    """Lo que llega de la pantalla, como texto: se guarda tal cual lo escribió la persona."""

    def texto(v):
        if not isinstance(v, (str, int, float, bool)):
            raise ValueError("se esperaba texto")
        return str(v).strip()[:200]

    return [
        {c: texto(b.get(c, "")) for c in CAMPOS} | {c: v for c in OPCIONALES if (v := texto(b.get(c, "")))}
        for b in crudo
        if any(texto(b.get(c, "")) for c in ("nombre", "valor", "fecha"))
    ]


def leer(lista, sociedad=False):
    """(bienes, errores). Un bien mal escrito no se amortiza y sale en `errores`, nunca como cero. `sociedad`: con la tabla del Impuesto
    sobre Sociedades (una sociedad o un autónomo en estimación directa normal, art. 30 del Reglamento del IRPF)."""
    bienes, errores = [], []
    for i, r in enumerate(lista):
        mal = []

        def numero(c, falta=None):
            if not r.get(c):
                return falta
            n = cantidad(r[c])
            if n is None:
                mal.append((c, f"«{r[c]}» no es un número"))
            return n

        def dia(c, obligatoria):
            if f := fecha_iso(r.get(c)):
                return date.fromisoformat(f)
            if r.get(c) or obligatoria:
                mal.append(
                    (c, "falta la fecha" if not r.get(c) else "la fecha no se entiende")
                )

        clase = r.get("clase")
        if clase not in CLASES:
            mal.append(("clase", "elige qué es"))
        valor, desde, hasta = numero("valor"), dia("fecha", True), dia("baja", False)
        if valor is None and not any(c == "valor" for c, _ in mal):
            mal.append(("valor", "falta el valor"))
        elif valor is not None and valor <= 0:
            mal.append(("valor", "tiene que ser más que cero"))
        escaso = r.get("escaso") in ("1", "true", "True", "sí")
        if escaso and valor and valor > ESCASO:
            mal.append(
                ("escaso", f"solo los de {ESCASO} € o menos se gastan de una vez")
            )
        maximo, años = CLASES.get(clase, ("", 100, 1, ""))[1:3]
        if sociedad and clase in CLASES_IS:
            maximo, años = CLASES_IS[clase]
        pct = numero("porcentaje", maximo)
        if (
            pct is not None
            and not 100 / años - 0.005 <= pct <= maximo
            and clase in CLASES
        ):
            mal.append(
                (
                    "porcentaje",
                    f"para «{CLASES[clase][0].lower()}», entre {100 / años:.2f} y {maximo} %".replace(
                        ".", ","
                    ),
                )
            )
        afecto = numero("afecto", 100)
        if afecto is not None and not 0 <= afecto <= 100:
            mal.append(("afecto", "tiene que ser de 0 a 100"))
        if desde and hasta and hasta < desde:
            mal.append(("baja", "es anterior a la fecha de compra"))
        # lo que ya llevaba amortizado un día (de otro programa, con otro porcentaje o con la otra tabla)
        ya, ya_el = numero("amortizado"), dia("amortizado_el", False)
        if ya is not None or ya_el:
            if ya is None and not any(c == "amortizado" for c, _ in mal):
                mal.append(("amortizado", "falta lo que llevaba amortizado ese día"))
            elif ya is not None and (ya < 0 or valor and ya > valor):
                mal.append(("amortizado", "tiene que ser de 0 al valor del bien"))
            if not ya_el and not any(c == "amortizado_el" for c, _ in mal):
                mal.append(("amortizado_el", "falta el día hasta el que llevaba amortizado eso"))
            elif ya_el and desde and ya_el < desde:
                mal.append(("amortizado_el", "es anterior a la fecha en que empieza a usarse"))
            if escaso:
                mal.append(("amortizado", "no va con «De una vez»: o se gasta entero al comprarlo o ya venía amortizado"))
        motivo, venta = r.get("motivo") or "", tuple(filter(None, (solo_codigo(x) for x in re.split(r"[,;]", r.get("venta") or ""))))
        if motivo and motivo not in MOTIVOS:
            mal.append(("motivo", "elige por qué se da de baja"))
        elif venta and motivo not in ("", "02", "99"):  # con la 99, la factura del autoconsumo de quien se lo queda
            mal.append(("motivo", "tiene factura de venta: la razón es «Vendido»"))
        if (motivo or venta) and not hasta and not any(c == "baja" for c, _ in mal):
            mal.append(("baja", "falta el día en que se fue"))
        errores += [
            {"lista": "bienes", "fila": i, "campo": c, "texto": t, "grave": True}
            for c, t in mal
        ]
        if not mal:
            bienes.append(
                {
                    "id": r.get("id") or str(i),
                    "nombre": r.get("nombre") or CLASES[clase][0],
                    "clase": clase,
                    "desde": desde,
                    "hasta": hasta,
                    "valor": valor,
                    "porcentaje": pct,
                    "afecto": afecto,
                    "escaso": escaso,
                    "factura": r.get("factura", ""),
                    "ya": (ya, ya_el) if ya is not None and ya_el else None,
                    "pct_escrito": bool(r.get("porcentaje")),
                    "motivo": motivo or ("02" if venta else ""),
                    "venta": venta,
                    "venta_escrita": r.get("venta") or "",
                    "identificador": re.sub(r"[^A-Z0-9]", "", (r.get("identificador") or "").upper()),
                }
            )
    return bienes, errores


def acumulado(b, hasta):
    """Lo amortizado desde el principio hasta el día `hasta` incluido, redondeado: así la suma de los trimestres sale exacta."""
    fin = min(hasta, b["hasta"]) if b["hasta"] else hasta
    if fin < b["desde"]:
        return 0
    if b["escaso"]:
        return b["valor"]
    dias = (fin - b["desde"]).days + 1
    if b.get("ya"):
        ya, el = b["ya"]
        if fin <= el:  # hasta ese día, lo escrito, repartido por igual desde que empezó a usarse (son años ya declarados)
            return round(ya * dias / ((el - b["desde"]).days + 1), 2)
        return min(b["valor"], round(ya + b["valor"] * b["porcentaje"] / 100 * (fin - el).days / 365, 2))
    return min(b["valor"], round(b["valor"] * b["porcentaje"] / 100 * dias / 365, 2))


def fin_trimestre(año, t):
    return date(año, 3 * t, 31 if t in (1, 4) else 30)


def trimestre_de(dia):
    return dia.year, (dia.month + 2) // 3


def cuotas(b, año):
    """Lo que toca cada trimestre de ese año (sin aplicar el % de uso en el negocio)."""
    antes = acumulado(b, date(año - 1, 12, 31))
    sale = []
    for t in (1, 2, 3, 4):
        hasta = acumulado(b, fin_trimestre(año, t))
        sale.append(round(hasta - antes, 2))
        antes = hasta
    return sale


def de_bienes(bienes, año, cerrados, primero=1):
    """Líneas de gasto de las amortizaciones del año. `cerrados`: {trimestre: ids} de lo ya presentado. `primero`: el trimestre en que empezó el
    negocio (`inicio`), donde va lo de antes.

    Lo de un trimestre ya presentado sin esa amortización pasa al primero que siga abierto: el 130 suma desde enero. Con los cuatro
    presentados (un bien que se da de alta después, al preparar la renta) ya no cabe en ningún 130, pero es gasto del año: sale con «t» 5 y
    `cuentas.preparar` lo aparta en «tardios», que cuentan en la renta y en la contabilidad."""
    abierto = max(cerrados, default=0) + 1
    lineas = []
    for b in bienes:
        nombre, _, _, codigo = CLASES[b["clase"]]
        for q, n in enumerate(cuotas(b, año), 1):
            gasto = round(n * b["afecto"] / 100, 2)
            if not gasto:
                continue
            ident = f"amortizacion:{b['id']}:{año}:{q}"
            ya = next((c for c, ids in cerrados.items() if ident in ids), None)
            t = ya or max(q, abierto, primero)
            fin = fin_trimestre(año, t if t <= 4 else q)  # el día en que se vende o se tira, si es de ese trimestre: después ya no está
            fecha = (b["hasta"] if b["hasta"] and trimestre_de(b["hasta"]) == (fin.year, (fin.month + 2) // 3) else fin).isoformat()
            lineas.append(
                {
                    "t": t,
                    "fecha": fecha,
                    "recibida": fecha,
                    "numero": "",
                    "nif": "",
                    "nombre": f"Amortización: {b['nombre']}"[:60],
                    "base": gasto,
                    "tipo": 0,
                    "cuota": 0,
                    "deducible": 0,
                    "gasto": gasto,
                    "retencion": 0,
                    "concepto": codigo,
                    "sin_factura": True,
                    "id": ident,
                    "de": "Bienes de inversión",
                    "tarde": t != max(q, primero),
                    "bien": b["id"],
                }
            )
    return lineas


def propuestos(gastos, bienes_crudos):
    """Facturas marcadas como bien de inversión que aún no están en la lista: {factura, nombre, fecha, valor}.

    El valor es la base más el IVA que no se deduce (todo, en recargo de equivalencia) y el recargo, que también son coste del bien."""
    ya = {b.get("factura") for b in bienes_crudos}
    sale = {}
    for x in gastos:
        if x.get("inversion") and x.get("id") and x["id"] not in ya:
            p = sale.setdefault(
                x["id"],
                {
                    "factura": x["id"],
                    "nombre": f"Aranceles del DUA {x['numero']}" if x.get("dua") else x["nombre"],
                    "fecha": x["fecha"],
                    "valor": 0,
                    "de": x["de"],
                },
            )
            p["valor"] = round(p["valor"] + coste_de(x) + x["cuota"] - x["deducible"] + (x.get("recargo") or 0), 2)  # el recargo nunca se deduce
    return [p for p in sale.values() if p["valor"]]  # el DUA de una máquina sin aranceles no añade nada a lo que costó: solo trae su IVA


def enlazar(bienes, propuestas):
    """Los bienes sin factura que coinciden en fecha y valor con una factura propuesta pasan a ser de esa factura (solo en memoria).
    Devuelve las propuestas que quedan."""
    quedan = list(propuestas)
    for x in bienes:
        if x.get("factura"):
            continue
        p = next((p for p in quedan if p["fecha"] == x["desde"].isoformat() and abs(p["valor"] - x["valor"]) < 0.01), None)
        if p:
            x["factura"] = p["factura"]
            quedan.remove(p)
    return quedan


def con_lo_vendido(b, ingresos):
    """Los ingresos de un año que se leen solos (los del anterior, para su prorrata o su cifra de negocios), con la venta de los bienes marcada."""
    return vendidos(ingresos, leer(b.bienes["lista"])[0])


def vendidos(ingresos, bienes):
    """Los ingresos, con la venta de los bienes del negocio marcada. La factura con la que se vendió uno la dice «Año»; lo que se saca con ella
    no es un ingreso de la actividad (art. 28.2 de la Ley del IRPF: es una ganancia o una pérdida patrimonial; en una sociedad, un resultado
    aparte), así que esas líneas llevan «vendido» (los bienes que salen) y su «ingreso» es cero: ni el 130, ni el libro de ingresos ni la cifra
    de negocios las cuentan. Su IVA es el de cualquier venta. «no_habitual»: la casilla del 390 que las saca del volumen de operaciones y,
    con él, de la prorrata (arts. 121.Tres y 104.Tres de la Ley del IVA): 106 los inmuebles y 107 los bienes de inversión."""
    por_numero = {}
    for b in bienes:
        for n in b["venta"] if b["hasta"] else ():
            por_numero.setdefault((b["hasta"].year, n), []).append(b)
    sale = []
    for x in ingresos:
        suyos = por_numero.get((int(x["fecha"][:4]), solo_codigo(x["numero"]))) if x["numero"] else None
        sale.append(x if not suyos else x | {
            "vendido": [b["id"] for b in suyos], "ingreso": 0,
            "no_habitual": "106" if any(b["clase"] in INMUEBLES for b in suyos) else "107" if any(b["valor"] >= MINIMO_IVA for b in suyos) else ""})
    return sale


def ventas(ingresos, bienes, datos):
    """[{bienes, bienes_id, numeros, fecha, causa, precio, cuota, neto, gana}] de lo que se ha vendido en esos ingresos (los de `vendidos`), por
    facturas: lo cobrado (con el IVA, si no se declara: recargo de equivalencia, agricultura o todo exento) menos lo que valía ese día, que es
    su valor sin lo amortizado (art. 37.1.n de la Ley del IRPF y art. 40.2 de su Reglamento). `gana` es None si no se puede saber (un
    inmueble: aquí no está lo que costó el suelo) o si no la hay (lo que se queda el titular, motivo 99: art. 28.3 de la Ley del IRPF)."""
    con_iva, sociedad = datos["sin_303"], datos["sociedad"]
    if datos["modulos"]:
        from .modulos import con_su_tabla

        bienes = con_su_tabla(bienes)
    por_id, sale = {b["id"]: b for b in bienes}, {}
    for x in ingresos:
        if x.get("vendido"):
            v = sale.setdefault(tuple(x["vendido"]), {"bienes_id": x["vendido"], "bienes": [por_id[i] for i in x["vendido"]], "numeros": [], "fecha": x["fecha"],
                                                      "precio": 0, "cuota": 0, "causa": x.get("causa") or ""})
            v["precio"] = round(v["precio"] + x["base"] + (x["cuota"] if con_iva else 0), 2)
            v["cuota"] = round(v["cuota"] + x["cuota"], 2)
            v["fecha"] = min(v["fecha"], x["fecha"])
            v["numeros"] += [x["numero"]] if x["numero"] not in v["numeros"] else []
    for v in sale.values():
        v["neto"] = round(sum(neto(b) for b in v["bienes"]), 2)
        v["gana"] = None if any(b["clase"] in INMUEBLES or b["motivo"] == "99" and not sociedad for b in v["bienes"]) else round(v["precio"] - v["neto"], 2)
    return list(sale.values())


def amortizado(b, hasta=None):
    """Lo que de verdad ha sido gasto del negocio hasta ese día (el último de un trimestre, o el de la baja): lo amortizado por su % de uso,
    redondeado trimestre a trimestre como se apunta (así la cuenta de su amortización acumulada queda a cero al sacarlo)."""
    fin = hasta or b["hasta"]
    return round(sum(round(n * b["afecto"] / 100, 2) for a in range(b["desde"].year, fin.year + 1) for q, n in enumerate(cuotas(b, a), 1)
                     if (a, q) <= trimestre_de(fin)), 2)


def neto(b, hasta=None):
    """Lo que le queda por amortizar al negocio ese día: su valor en los libros."""
    return round(b["valor"] - amortizado(b, hasta), 2)


def al_cerrar(bienes, dia):
    """Los que siguen en la lista con el negocio cerrado ese día (`inicio`) ya no son de la actividad (art. 22 del Reglamento del IRPF): se seguían amortizando, también los años de después, y
    bajaban lo ganado. Mientras no se diga qué ha sido de cada uno, que lo pregunta `avisos_bajas`, se dan por salidos al acabar ese trimestre: con el día justo, quien lo escribe después de
    presentarlo tendría que corregirlo."""
    for x in bienes:
        if not x["hasta"]:
            x["hasta"], x["cerro"] = fin_trimestre(dia.year, (dia.month + 2) // 3), dia


def avisos_bajas(bienes, año, ingresos, datos, t=None):
    """[(gravedad, texto)] de los bienes que se dieron de baja en ese trimestre (o en el año): lo que falta por decir de cada uno y lo que pasa
    con él en los impuestos, que depende de por qué se fue. `ingresos`: los de `vendidos`."""
    a, hechas = [], set()
    if al_cierre := [x for x in bienes if x.get("cerro") and x["hasta"].year == año and t in (None, trimestre_de(x["hasta"])[1])]:
        a.append(("revisa", f"El negocio cerró el {fecha_escrita(al_cierre[0]['cerro'])} y no se ha dicho qué ha sido de sus bienes ({', '.join(x['nombre'] for x in al_cierre)}). Dilo en «Año», "
                            "con el día y la razón de cada uno. " + ("" if datos["sin_303"] else "Si te los quedas y se dedujo su IVA, lo llevan por lo que valen hoy (arts. 9.1.º y 79.Tres de la "
                            "Ley del IVA): haz la factura y escribe allí su número. ") + "Después de ese trimestre ya no se amortizan."))
    por_id = {i: v for v in ventas(ingresos, bienes, datos) for i in v["bienes_id"]}
    for x in bienes:
        if not x["hasta"] or x["hasta"].year != año or t not in (None, trimestre_de(x["hasta"])[1]):
            continue
        if x.get("cerro"):
            continue
        que, v = f"«{x['nombre']}»", por_id.get(x["id"])
        if v:
            if id(v) not in hechas:  # varios en la misma factura: se dice una vez
                a += _avisos_venta(v, año, datos)
            hechas.add(id(v))
        elif x["venta"]:
            a.append(("antes", f"Factura de venta que no está entre los ingresos de {año}: {x['venta_escrita']}, la de {que}. Emítela o escríbela en «Ingresos», para que cuente su IVA, "
                               "o corrige el número en «Año»."))
        elif x["motivo"] == "02":
            a.append(("antes", f"Bien vendido sin el número de su factura: {que}. Escríbelo en «Año»: sin él, lo cobrado cuenta como una venta más del negocio."))
        elif not x["motivo"]:
            a.append(("revisa", f"Bien dado de baja sin decir por qué: {que}. Dilo en «Año» (y, si se vendió, el número de la factura): en los impuestos no es lo mismo venderlo que "
                                "tirarlo."))
        elif x["motivo"] == "99":
            a.append(("ojo", f"Bien que ya no se usa en el negocio: {que}. " + (
                "Mientras sea de la sociedad sigue en su balance; si se da o se vende a alguien, también a un socio, hace falta una factura con su IVA: escribe su número en «Año»."
                if datos["sociedad"] else
                "No es una ganancia ni una pérdida (art. 28.3 de la Ley del IRPF)." if datos["sin_303"] else
                "Si se dedujo su IVA al comprarlo, quedárselo lleva IVA por lo que vale hoy (arts. 9.1.º y 79.Tres de la Ley del IVA): haz la factura y escribe su número en «Año».")))
        else:
            queda = neto(x)
            a.append(("ojo", f"Bien que ya no está: {que} ({MOTIVOS[x['motivo']].lower()}). Guarda lo que lo demuestre (la denuncia, el parte del seguro, el recibo del punto limpio)"
                      + ("" if datos["sin_303"] else ": sin ello, Hacienda puede pedir parte del IVA que se dedujo (art. 107.Seis de la Ley del IVA)") + "." + (
                          "" if not queda else f" Lo que le quedaba por amortizar ({_eur(queda)}) " + (
                              "es una pérdida del año (cuenta 671)." if datos["sociedad"] else
                              "no es un gasto del negocio, sino una pérdida patrimonial, que aquí no se cuenta: díselo a quien haga la renta."))))
    return a


def _avisos_venta(v, año, datos):
    """Lo que hay que saber de una venta (una de `ventas`): qué se gana o se pierde y dónde va; y, si no lleva IVA, si tenía que llevarlo."""
    x, sociedad, a = v["bienes"][0], datos["sociedad"], []
    de = " y ".join(f"«{b['nombre']}»" for b in v["bienes"]) + f" (factura {', '.join(v['numeros'])})"
    inmueble = any(b["clase"] in INMUEBLES for b in v["bienes"])
    if x["motivo"] == "99" and not sociedad:
        a.append(("ojo", f"Bien que se queda quien lleva el negocio: {de}. Se paga su IVA, pero no es una venta: ni un ingreso del negocio ni una ganancia (art. 28.3 de la Ley del IRPF)."))
    elif inmueble:
        a.append(("revisa", f"Venta de un inmueble del negocio: {de}. Lo que se gana depende de lo que costó el suelo, que aquí no está: "
                  + ("sácalos de sus cuentas con un asiento de ajuste, en «Contabilidad»." if sociedad else
                     "calcúlalo aparte para la renta (es una ganancia patrimonial: no va en el pago a cuenta, y «Renta» no la suma).")
                  + (" Si lleva IVA, ese sí se declara, con un 303 que aquí no se prepara (arts. 129.Uno y 154.Dos de la Ley del IVA)." if datos["recargo"] or datos["agricola"] else "")))
    else:
        gana = v["gana"] >= 0
        a.append(("ojo", f"Venta de un bien del negocio: {de}. Valía {_eur(v['neto'])} (lo que costó menos lo ya amortizado) y se vende por {_eur(v['precio'])}"
                  + (", IVA incluido" if datos["sin_303"] and v["cuota"] else "") + f". Lo que se {'gana' if gana else 'pierde'}, {_eur(abs(v['gana']))}, " + (
                      f"va al resultado del año (cuenta {'771' if gana else '671'}) y al Impuesto sobre Sociedades." if sociedad else
                      "no es del negocio: ni va en el pago a cuenta ni en el 184 de aquí; cada uno declara su parte en su renta, como ganancia o pérdida patrimonial." if datos["atribucion"] else
                      "no va en el pago a cuenta: es una ganancia patrimonial, que «Renta» ya suma (sin restar lo que costara venderlo)." if gana else
                      "no va en el pago a cuenta: es una pérdida patrimonial, que en la renta solo se resta de otras ganancias.")))
    # un bien de inversión lleva IVA mientras se regulariza el de su compra, aunque se usara para algo exento (en recargo y en la agricultura, no se declara)
    if not v["cuota"] and v["causa"] in ("", "E1") and not inmueble and not datos["recargo"] and not datos["agricola"] and any(
            b["valor"] >= MINIMO_IVA and b["desde"].year + 4 >= año for b in v["bienes"]):
        a.append(("antes", f"Venta sin IVA de un bien de inversión: {de}. Se vende antes de los cinco años en que se regulariza el de su compra, y entonces lo lleva aunque se usara para algo "
                           "exento (art. 20.Uno.24.º de la Ley del IVA). " + (
                               "Por esa venta hay que presentar un 303, que aquí no se prepara, y en él se deduce la parte del IVA de la compra que toca a los años que quedan (art. 110)."
                               if datos["exento"] else "Haz la factura con su IVA.")))
    return a


def avisos(bienes, año, propuestas, otros):
    """`otros`: los gastos escritos a mano, por si las amortizaciones ya estaban ahí."""
    a = []
    if propuestas:
        a.append(
            (
                "antes",
                f"Bienes de inversión sin dar de alta, que aún no se amortizan ({len(propuestas)}): "
                + ", ".join(sorted({p["nombre"] for p in propuestas}))
                + ". Añádelos en «Año».",
            )
        )
    a_mano = sorted(
        {x["t"] for x in otros if x["concepto"] in {c[3] for c in CLASES.values()}}
    )
    if a_mano and bienes:
        a.append(
            (
                "antes",
                "Hay amortizaciones escritas a mano en «Gastos sin factura» y también bienes en la lista, que se amortizan "
                "solos: comprueba que no cuenten dos veces.",
            )
        )
    escaso = sum(b["valor"] for b in bienes if b["escaso"] and b["desde"].year == año)
    if escaso > TOPE_ESCASO:
        a.append(
            (
                "antes",
                f"Los bienes de hasta {ESCASO} € gastados de una vez pasan de {TOPE_ESCASO:,} € este año: el resto tiene que amortizarse.".replace(
                    ",", "."
                ),
            )
        )
    return a
