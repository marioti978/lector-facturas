"""De dónde salen los apuntes de un año: las facturas de la bandeja y lo que se escribe a mano (ingresos, gastos sin factura y
cómo se trata a cada proveedor)."""
import re
from datetime import date

from . import aduana, inicio, isp
from .bienes import MINIMO_IVA
from .comprobar import COMPENSACIONES as DE_AGRICULTOR
from .comprobar import SIMPLIFICADA, de_fuera, fecha_iso, solo_iva, tipos_raros
from .importes import cantidad, centimos, coma, eur, iban_valido, nif_extranjero, nif_ue, nif_valido, solo_codigo, solo_codigo_nif
from .oss import A_MANO
from .prorrata import CAMBIOS, TIPOS as PRORRATAS, USOS, aplicar as aplicar_prorrata, leer_anteriores

# Códigos de los libros registro de Hacienda. INV es nuestro: bien de inversión, cuyo gasto entra por amortización
# Los tipos de gasto, con el código de los libros registro (LSI.xlsx, nota 11); su casilla de la renta, en `renta.CASILLA_GASTO`
GASTOS = {"G01": "Compra de mercancía", "G03": "Otros consumos", "G04": "Sueldos", "G05": "Seguridad Social de empleados",
          "G07": "Indemnizaciones a empleados", "G08": "Dietas y viajes de empleados", "G10": "Otros gastos de personal",
          "G45": "Cuota de autónomo", "G47": "Autónomos: regularización que pagas", "G48": "Autónomos: regularización que te devuelven (resta)",
          "G46": "Mutualidad (en vez de autónomos)", "G11": "Comidas tuyas por el trabajo (con límite)", "G12": "Alquileres y renting",
          "G44": "Comunidad de propietarios", "G13": "Reparaciones",
          "G14": "Luz", "G15": "Agua", "G16": "Gas", "G17": "Teléfono e internet", "G18": "Otros suministros",
          "G19": "Gestoría, abogado y otros profesionales", "G20": "Seguros", "G22": "Otros servicios", "G23": "Intereses",
          "G24": "Comisiones del banco", "G26": "Tasas e impuestos", "G34": "Clientes que no han pagado (a los seis meses)",
          "G28": "Amortización de mobiliario e instalaciones", "G29": "Amortización de maquinaria", "G30": "Amortización de vehículos",
          "G31": "Amortización de informática", "G32": "Amortización de útiles y herramientas", "G27": "Amortización de locales y naves",
          "G37": "Otros gastos deducibles", "INV": "Bien de inversión (se amortiza)"}
INGRESO = ("fecha", "numero", "hasta", "nif", "nombre", "base", "tipo", "cuota", "retencion")
OTRO = ("fecha", "concepto", "nombre", "importe", "nif", "retencion")  # NIF y retención: de quien cobra un sueldo
# si se escribe: la Seguridad Social que paga el trabajador, que se le descuenta del sueldo (`partidas`), y, en una sociedad, el gasto que no se deduce (`sociedades`)
OTRO_MAS = ("ss", "no_deduce")
DATOS = ("epigrafe", "actividad", "pendiente", "beneficio_anterior", "regimen_iva", "metodo_irpf", "cifra_negocios", "cuota_referencia",
         # el día en que empezó el negocio (`inicio`)
         "inicio",
         # si se presenta el pago a cuenta de la renta (`pagos_130`) y si se paga un préstamo por la vivienda habitual, comprada antes de 2013
         "pagos_130", "vivienda",
         # la cuenta (IBAN) en la que se pide la devolución del IVA al acabar el año; vacía, lo que quede se deja a compensar
         "devolucion",
         # prorrata del IVA (`prorrata`)
         "prorrata", "prorrata_provisional", "prorratas_anteriores", "prorrata_cambio",
         # criterio de caja (`caja`)
         "criterio_caja",
         # Suministro Inmediato de Información (`sii`): mes desde el que se lleva y si las ventas al extranjero con IVA son entregas de bienes
         "sii", "sii_entregas", "sii_motivo",
         # existencias contadas a 31 de diciembre (`almacen`): mandan sobre las del almacén
         "existencias_finales",
         # el último día del negocio, si ha cerrado: de después no hay nada que presentar (`resumen.que_toca`)
         "cese",
         # sociedades (forma = «sociedad»): datos para el Impuesto sobre Sociedades (200 y 202) y la contabilidad
         "forma", "capital", "constitucion", "incn_anterior", "patrimonial", "nueva_creacion", "bases_negativas", "base_202_1p", "base_202",
         "modalidad_202", "capitalizacion", "incremento_fp", "plantilla", "plantilla_antes", "capitalizacion_pendiente", "bonificaciones",
         "deducciones", "deducciones_pendientes", "nivelacion", "nivelacion_pendiente", "nivelacion_año", "discapacidad_33", "discapacidad_65",
         "donativos", "donativos_recurrentes", "donativos_pendientes", "donativos_base_pendiente")
FORMAS = {"": "Autónomo (persona física)", "sociedad": "Sociedad (SL, SA, cooperativa…)",
          "atribucion": "Comunidad de bienes o sociedad civil (atribución de rentas)"}
REGIMENES_IVA = {"": "General", "recargo": "Recargo de equivalencia (comercio minorista)", "simplificado": "Simplificado (módulos)",
                 "exento": "Sin IVA: todo lo que hago está exento (sanidad, enseñanza, seguros…)",
                 "agricola": "Agricultura, ganadería y pesca (se cobra la compensación)",
                 "anual": "En una sola declaración al año (pequeños empresarios, desde 2027)"}
# Los que no presentan el 303 ni el 390 y no deducen el IVA que pagan (art. 71 del Reglamento del IVA; arts. 124 a 134 y 148 a 163 de la Ley)
SIN_303 = ("recargo", "exento", "agricola")
# Los tipos de «Ingresos»; en agricultura, ganadería y pesca, la compensación que paga quien compra (art. 130.Cinco de la Ley del IVA)
TIPOS_IVA, COMPENSACIONES = (0, 4, 10, 21), (0, 10.5, 12)
# Por qué no lleva IVA un ingreso escrito a mano: las causas de `verifactu.CAUSAS`, dichas para una persona (sin decirlo, está exento por el
# art. 20), y lo que no es una venta, con su código de los libros (`NO_ES_VENTA`): no va en el 303 ni en el 390, pero es ingreso en la renta
SIN_IVA = {"": "Está exento (sanidad, enseñanza, seguros, vivienda…)", "E5": "Mercancía a una empresa de otro país de la UE",
           "N2": "Servicio a un cliente de otro país", "E2": "Exportación: mercancía fuera de la UE",
           "S2": "El IVA lo declara el cliente (inversión del sujeto pasivo)", "I03": "Es una subvención para los gastos del negocio",
           "I04": "Es una subvención para comprar bienes (la parte de este trimestre)", "I07": "Es una indemnización u otro ingreso que no es una venta",
           "N1": "No está sujeto (arts. 7 y 14 de la Ley del IVA)", "E3": "Asimilado a una exportación (art. 22)",
           "E4": "Régimen aduanero o fiscal (arts. 23 y 24)", "E6": "Está exento por otra causa",
           "OSS": "A particulares de otros países de la UE, por la ventanilla única (su IVA va en el 369)"}
NO_ES_VENTA = ("I03", "I04", "I07")
# Lo que va con IVA y en negativo es una devolución o un descuento, o la rectificativa de una factura que no se cobra (`impagos`): recupera el IVA y
# la venta no cambia. El programa hace la de lo que se emite con él; la que se ha hecho con otro se escribe así
NO_PAGADA = {"": "Es una devolución o un descuento", "R3": "El cliente no ha pagado: solo recupera el IVA",
             "R2": "El cliente está en concurso de acreedores: solo recupera el IVA"}


def cada_mes(crudos):
    """El mes desde el que se presenta un 303 cada mes, con los «Datos del año» como se guardan; None si no. Es lo de quien lleva el SII por obligación
    (más de 6 millones, grupo de IVA) o está en la devolución mensual; quien lo lleva porque quiere sigue con su 303 de cada trimestre (art. 71.3 del
    Reglamento del IVA; pregunta 1.6 de la AEAT sobre el SII)."""
    mes = str(crudos.get("sii") or "")
    if crudos.get("regimen_iva") or crudos.get("sii_motivo") == "voluntario" or not (mes.isdigit() and 1 <= int(mes) <= 12):
        return None  # con otro régimen de IVA no hay 303 o es de cada trimestre
    return int(mes)


def negocios(ingresos):
    """La cifra de negocios de esos ingresos: las ventas y los servicios, sin subvenciones ni indemnizaciones."""
    return round(sum(x["ingreso"] for x in ingresos if not x.get("que_es")), 2)


def con_su_iva(ingresos):
    """Los ingresos de quien no declara el IVA que cobra (recargo de equivalencia, con el recargo si el cliente es otra tienda) o cobra la compensación
    de la agricultura: es más ingreso. Lo de un bien vendido no: todo lo que se cobra por él cuenta en su ganancia (`bienes.ventas`). Ni la que solo
    baja el IVA de lo que no se ha cobrado (`impagos`; de cuando lo declaraba): no cambia lo vendido, y en el libro del IRPF no va."""
    return [x if x.get("vendido") or x.get("solo_iva") else x | {"ingreso": round(x["ingreso"] + x["cuota"] + (x.get("recargo") or 0), 2)} for x in ingresos]


# Código y tipo de actividad de los libros registro (nota 16 del diseño de registro de la AEAT, LSI.xlsx)
ACTIVIDADES = {"A03": "Empresarial", "A05": "Profesional", "A04": "Profesional artística o deportiva", "A01": "Arrendamiento de inmuebles",
               "A02": "Ganadería independiente", "B01": "Agrícola", "B02": "Ganadera dependiente", "B03": "Forestal",
               "B04": "Producción de mejillón en batea", "B05": "Pesquera", "B06": "Otra no sujeta al IAE"}
METODOS_IRPF = {"": "Estimación directa simplificada", "normal": "Estimación directa normal", "modulos": "Estimación objetiva (módulos)"}


# Recargo de equivalencia por tipo de IVA (art. 161 de la Ley del IVA): el que paga un minorista en recargo por lo que compra en la UE
RECARGO_UE = {21: 5.2, 10: 1.4, 4: 0.5}


def trimestre(fecha):
    return (int(fecha[5:7]) - 1) // 3 + 1


def limpiar(crudo):
    """Solo los campos conocidos y como texto: lo que manda el navegador se guarda tal cual lo escribió la persona."""
    def texto(v):
        if not isinstance(v, (str, int, float)):
            raise ValueError("se esperaba texto")
        return str(v).strip()[:200]

    def filas(x, campos, opcional=()):
        sale = []
        for r in x:
            f = {c: texto(r.get(c, "")) for c in campos}
            f |= {c: texto(r[c]) for c in opcional if texto(r.get(c, ""))}  # solo si se ha escrito: lo de antes sigue igual
            f["fecha"] = fecha_iso(f["fecha"]) or f["fecha"]  # también la escrita «30/04/2026»
            if any(v for c, v in f.items() if c not in ("tipo", "concepto")):
                sale.append(f)
        return sale
    caja, dichas = crudo.get("caja") or {}, crudo.get("tardias") or {}
    if not isinstance(caja, dict):
        raise ValueError("se esperaban los cobros y pagos")
    if not isinstance(dichas, dict) or any(v not in ("", "si", "no", "nada") for v in dichas.values()):
        raise ValueError("se esperaba lo dicho de las facturas de otro año")
    from . import atribucion

    # «total»: lo cobrado con el IVA dentro, de la línea en que la pantalla no ha podido separarlo (`leer`)
    return {"ingresos": filas(crudo["ingresos"], INGRESO, ("cobro", "causa", "recargo", "total")), "otros": filas(crudo["otros"], OTRO, OTRO_MAS),
            "caja": {texto(k)[:80]: texto(v) for k, v in list(caja.items())[:2000] if texto(v)},
            "tardias": {texto(k)[:80]: v for k, v in list(dichas.items())[:2000]},
            "tratos": {texto(k): {c: texto(v.get(c, "")) for c in ("concepto", "iva", "gasto", "base")}
                       | {c: u for c in ("uso", "isp", "pais") if (u := texto(v.get(c, "")))} for k, v in crudo["tratos"].items()},
            "datos": {c: texto(crudo["datos"].get(c, "")) for c in DATOS}, "modulos": _limpiar_modulos(crudo.get("modulos") or {}, texto),
            "participes": atribucion.limpiar(crudo.get("participes") or [], texto)}


def _limpiar_modulos(crudo, texto):
    """Los datos de módulos tal cual: los de la actividad y las unidades de cada signo a 1 de enero y de media en el año."""
    from .modulos import DATOS as CAMPOS

    if not isinstance(crudo, dict):
        raise ValueError("se esperaban los datos de módulos")
    sale = {c: texto(crudo.get(c, "")) for c in CAMPOS}
    for k in ("enero", "media"):
        x = crudo.get(k) or {}
        if not isinstance(x, dict):
            raise ValueError("se esperaban las unidades de los módulos")
        sale[k] = {texto(s)[:80]: texto(v) for s, v in list(x.items())[:40] if texto(v)}
    return sale


def leer(hoja, año):
    """(ingresos, gastos sin factura, tratos, datos, errores). Una línea que no se entiende no cuenta y sale en `errores`, nunca como cero."""
    errores = []

    def lector(lista, t, i, fila):
        def mal(campo, texto, grave=True):
            errores.append({"lista": lista, "t": t, "fila": i, "campo": campo, "texto": texto, "grave": grave})

        def numero(campo, falta=None):
            if not fila[campo]:
                if falta is None:
                    mal(campo, "falta el importe" if campo != "tipo" else "falta el tipo de IVA")
                return falta or 0
            n = cantidad(fila[campo])
            if n is None:
                mal(campo, f"«{fila[campo]}» no es un número")
            return n or 0

        def dia():
            f = fecha_iso(fila["fecha"])
            if not f:
                return mal("fecha", "la fecha no se entiende" if fila["fecha"] else "falta la fecha")
            if (int(f[:4]), trimestre(f)) != (año, t):
                return mal("fecha", f"no es del {t}T de {año}")
            return f
        return mal, numero, dia

    def buena(antes):
        return not any(e["grave"] for e in errores[antes:])

    ingresos, otros, tratos = [], [], {}
    del_campo, exento = (hoja["datos"].get("regimen_iva") == x for x in ("agricola", "exento"))
    for t, filas in ((int(t), x) for t, x in hoja["ingresos"].items()):
        for i, r in enumerate(filas):
            antes, junto = len(errores), "" if r["base"] else r.get("total", "")  # con el IVA dentro y sin separar: falta el tipo, o no es un número. Se guarda como se escribió, y se dice
            if junto and (r["tipo"] == "0" or exento and not r["tipo"]):  # sin IVA que separar, lo cobrado es la base: contaba cero sin decirlo
                r, junto = r | {"base": junto}, ""
            mal, numero, dia = lector("ingresos", t, i, r)
            fecha, base, tipo = dia(), numero("base", 0 if junto else None), numero("tipo", 0 if exento else None)  # si todo está exento, sin escribirlo es el 0
            if junto and (cantidad(junto) is None or r["tipo"]):
                mal("total", f"«{junto}» no es un número" if cantidad(junto) is None else "falta el importe sin el IVA")
            if r["tipo"] and tipo not in (COMPENSACIONES if del_campo else TIPOS_IVA):
                mal("tipo", "la compensación es 12 o 10,5 (o 0, si no la hay)" if del_campo else "el IVA es 0, 4, 10 o 21")
            cuota = numero("cuota", centimos(base * tipo / 100))  # como la calcula la pantalla al escribir la línea
            if any(e["campo"] in ("base", "tipo", "cuota") for e in errores[antes:]):
                pass  # no se entiende, y ya está dicho
            elif cuota and not tipo:  # ninguna casilla del 303 es para eso: con la línea dentro, la pantalla no se podía ni abrir
                mal("cuota", "con el 0 % no hay cuota: escribe el tipo de IVA que lleva o quita la cuota")
            elif cuota and base and (cuota < 0) != (base < 0):
                mal("cuota", "la base y la cuota tienen que llevar el mismo signo")
            elif abs(cuota - base * tipo / 100) > max(1, abs(base) * .005) and r["cuota"]:  # un resumen de muchos tiques puede bailar unos céntimos
                mal("cuota", f"no es el {coma(tipo)} % de la base ({eur(centimos(base * tipo / 100))})", grave=False)
            recargo, suyo = numero("recargo", 0) if r.get("recargo") else 0, RECARGO_UE.get(tipo)  # el de equivalencia, si el cliente es un comerciante que está en él
            if recargo and hoja["datos"].get("regimen_iva") in SIN_303:
                mal("recargo", "quien está en este régimen de IVA no cobra recargo de equivalencia")
            elif recargo and not suyo:
                mal("recargo", "el recargo va con el IVA: el 5,2 % con el 21, el 1,4 % con el 10 y el 0,5 % con el 4")
            elif recargo and base and (recargo < 0) != (base < 0):
                mal("recargo", "la base y el recargo tienen que llevar el mismo signo")
            elif recargo:
                suyo = min((suyo, 1.75) if tipo == 21 else (suyo,), key=lambda p: abs(recargo - base * p / 100))  # el tabaco lleva el suyo
                if abs(recargo - base * suyo / 100) > max(1, abs(base) * .005):
                    mal("recargo", f"no es el {coma(suyo)} % de la base ({eur(centimos(base * suyo / 100))})", grave=False)
            retencion = abs(numero("retencion", 0)) * (-1 if base < 0 else 1)  # en una rectificativa, la retención también se devuelve
            nif = solo_codigo_nif(r["nif"])
            causa = r.get("causa", "")  # por qué no lleva IVA (las de `verifactu.CAUSAS`), que dice su casilla; sin decirlo, está exenta
            if nif and not nif_valido(nif) and not nif_extranjero(nif) and causa not in ("N2", "E2"):  # el de un cliente de fuera de la UE no es de los de aquí
                mal("nif", "el NIF no es válido", grave=False)
            no_pagada = causa if causa in ("R2", "R3") else ""
            if causa and causa not in SIN_IVA and not no_pagada:
                mal("causa", "ese motivo no se conoce")
            elif no_pagada and (hoja["datos"].get("regimen_iva") in (*SIN_303, "simplificado") or not tipo or not cuota or cuota > 0 or base > 0):
                mal("causa", "quien está en este régimen de IVA no recupera el de lo que no le pagan" if hoja["datos"].get("regimen_iva") in (*SIN_303, "simplificado") else
                    "para recuperar el IVA de una factura que no se ha cobrado, la base y la cuota van en negativo, con su % de IVA")
            elif no_pagada:
                pass
            elif causa and (tipo or cuota):
                mal("causa", "esta línea lleva IVA: no tiene motivo para no llevarlo", grave=False)
                causa = ""
            elif causa == "S2" and not nif_valido(nif):
                mal("nif", "si el IVA lo declara el cliente, hace falta su NIF", grave=False)
            elif causa == "E5" and not nif_extranjero(nif):
                mal("nif", "una venta a una empresa de otro país de la UE necesita su número de IVA", grave=False)
            pais = nif_ue(nif) if causa and not nif_valido(nif) else None  # del prefijo de su número de IVA
            que_es, causa = (causa, "N1") if causa in NO_ES_VENTA else ("", causa)  # para el IVA, no sujeto: no hay venta
            por_oss, causa = causa == "OSS", "" if no_pagada else "N2" if causa == "OSS" else causa
            if no_pagada and buena(antes):  # la venta y lo que se le retuvo se quedan como estaban
                rebaja, base, retencion = base or round(cuota / tipo * 100, 2), 0.0, 0
            if buena(antes):
                ingresos.append({"t": t, "fecha": fecha, "numero": r["numero"], "hasta": r["hasta"], "nif": nif, "nombre": r["nombre"], "base": base,
                                 "tipo": tipo, "cuota": cuota, "ingreso": base, "retencion": retencion, "de": f"Ingresos del {t}T, línea {i + 1}",
                                 **({"cobro": r["cobro"]} if r.get("cobro") else {}), **({"causa": causa} if causa else {}), **({"que_es": que_es} if que_es else {}),
                                 **({"recargo": recargo, "recargo_tipo": suyo} if recargo else {}),
                                 **({"solo_iva": no_pagada, "rebaja": rebaja} if no_pagada else {}), **({"oss": A_MANO} if por_oss else {}),
                                 **({"pais": pais[0]} if pais and (pais[0] in isp.PAISES or nif_extranjero(nif)) else {})})
    for t, filas in ((int(t), x) for t, x in hoja["otros"].items()):
        for i, r in enumerate(filas):
            antes = len(errores)
            mal, numero, dia = lector("otros", t, i, r)
            fecha, n, c = dia(), numero("importe"), r["concepto"]
            retencion, nif = abs(numero("retencion", 0)) if r.get("retencion") else 0, solo_codigo_nif(r.get("nif", ""))
            if c not in GASTOS or c == "INV":
                mal("concepto", "falta el tipo de gasto")
            if c == "G48" and n:  # lo que devuelve la Seguridad Social resta, se escriba como se escriba
                n = -abs(n)
            if nif and not nif_valido(nif) and not nif_extranjero(nif):
                mal("nif", "el NIF no es válido", grave=False)
            ss = abs(numero("ss", 0)) if r.get("ss") else 0
            if ss and c not in ("G04", "G07"):
                mal("ss", "esto es lo que se le descuenta a un trabajador de su sueldo: va en la línea del sueldo")
            elif ss and ss + retencion > n + .005:
                mal("ss", "con la retención, pasa del sueldo")
            if buena(antes):
                otros.append({"t": t, "fecha": fecha, "recibida": fecha, "numero": "", "nif": "", "nombre": r["nombre"] or GASTOS[c], "base": n, "tipo": 0,
                              "cuota": 0, "deducible": 0, "gasto": n, "retencion": retencion, "concepto": c, "sin_factura": True,
                              "nif_perceptor": nif, "de": f"Gastos sin factura del {t}T, línea {i + 1}", **({"ss": ss} if ss else {}),
                              **({"no_deduce": True} if r.get("no_deduce") == "si" and hoja["datos"].get("forma") == "sociedad" else {})})
    for clave, r in hoja["tratos"].items():
        partes = {}
        for c in ("iva", "gasto"):
            partes[c] = cantidad(r[c]) if r[c] else 100
            if partes[c] is None or not 0 <= partes[c] <= 100:
                errores.append({"lista": "tratos", "t": 0, "fila": clave, "campo": c, "texto": "tiene que ser un número de 0 a 100", "grave": True})
                partes[c] = 0  # ante la duda no se deduce
        # solo una parte de la factura es del negocio (por ejemplo, la fibra del bar y no los móviles de casa)
        # o el nombre de esa parte tal cual sale en la factura (un recibo con varios seguros: «SEGUROS NEGOCIO»)
        partes["base"] = cantidad(r["base"]) if r.get("base") else None
        if r.get("base") and partes["base"] is None and len(re.findall(r"[^\W\d_]", r["base"])) >= 4:
            partes["base"] = r["base"].strip()
        elif r.get("base") and (partes["base"] is None or partes["base"] <= 0):
            errores.append({"lista": "tratos", "t": 0, "fila": clave, "campo": "base", "texto": "tiene que ser un importe mayor que cero o el nombre de "
                            "la parte tal cual sale en la factura", "grave": True})
            partes["base"] = 0  # ante la duda no se deduce
        nif, _, numero = clave.partition("|")
        uso = r.get("uso", "")
        if uso not in USOS:
            errores.append({"lista": "tratos", "t": 0, "fila": clave, "campo": "uso", "texto": "ese uso no se conoce", "grave": True})
            uso = ""
        propio, pais = r.get("isp", ""), r.get("pais", "").upper()  # si el IVA lo declara quien compra (`isp`), y de qué país es quien no es de la UE
        if propio not in isp.OPCIONES:
            errores.append({"lista": "tratos", "t": 0, "fila": clave, "campo": "isp", "texto": "ese tipo de IVA no se conoce", "grave": True})
            propio = ""
        if pais and (falla := _pais_de_fuera(pais)):
            errores.append({"lista": "tratos", "t": 0, "fila": clave, "campo": "pais", "texto": falla, "grave": True})
            pais = ""
        tratos[nif, numero] = {"concepto": r["concepto"] if r["concepto"] in GASTOS else "", **partes, "uso": uso, **({"isp": propio} if propio else {}), **({"pais": pais} if pais else {})}
    crudos = {c: hoja["datos"].get(c, "") for c in DATOS}
    datos = {"epigrafe": re.sub(r"\D", "", crudos["epigrafe"])[:4], "recargo": crudos["regimen_iva"] == "recargo",
             "simplificado": crudos["regimen_iva"] == "simplificado", "modulos": crudos["metodo_irpf"] == "modulos",
             "normal": crudos["metodo_irpf"] == "normal", "exento": crudos["regimen_iva"] == "exento", "agricola": crudos["regimen_iva"] == "agricola",
             "sin_303": crudos["regimen_iva"] in SIN_303}
    datos["anual"] = crudos["regimen_iva"] == "anual"
    datos["actividad"] = crudos["actividad"] if crudos["actividad"] in ACTIVIDADES else ""
    if crudos["actividad"] and not datos["actividad"]:
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "actividad", "texto": "ese tipo de actividad no se conoce", "grave": True})
    from .trimestre import RDL_43_2026

    if datos["anual"] and (año < 2027 or not RDL_43_2026):
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "regimen_iva", "texto": "la declaración anual del IVA empieza en 2027", "grave": True})
        datos["anual"] = False
    for c in ("cifra_negocios", "cuota_referencia"):
        datos[c] = cantidad(crudos[c]) if crudos[c] else None
        if crudos[c] and datos[c] is None:
            errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": c, "texto": f"«{crudos[c]}» no es un número", "grave": True})
    _leer_prorrata(crudos, datos, errores)
    datos["criterio_caja"] = crudos["criterio_caja"] == "si"
    datos["sii"] = int(crudos["sii"]) if crudos["sii"].isdigit() and 1 <= int(crudos["sii"]) <= 12 else None
    datos["sii_motivo"] = crudos["sii_motivo"] if crudos["sii_motivo"] in ("", "redeme", "voluntario") else ""
    datos["sii_entregas"] = crudos["sii_entregas"] == "si"
    datos["mensual"] = cada_mes(crudos)
    if crudos["sii"] and not datos["sii"]:
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "sii", "texto": "tiene que ser el mes (1 a 12) desde el que se lleva el SII",
                        "grave": True})
    if datos["criterio_caja"] and (datos["sin_303"] or datos["simplificado"]):
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "criterio_caja", "grave": True,
                        "texto": "el criterio de caja se calcula aquí solo en el régimen general del IVA"})
        datos["criterio_caja"] = False
    if crudos["metodo_irpf"] not in METODOS_IRPF:
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "metodo_irpf", "texto": "ese método no se conoce", "grave": True})
    if datos["modulos"] != datos["simplificado"] and not (datos["modulos"] and datos["recargo"]):
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "regimen_iva", "grave": True,
                        "texto": "en módulos el IVA es el simplificado (o el recargo de equivalencia, en el comercio); el simplificado va con módulos"})
        datos["modulos"] = datos["simplificado"] = False  # ante la duda, como estaba
    datos["md"] = _leer_modulos(hoja.get("modulos") or {}, errores, año) if datos["modulos"] else None
    # en módulos, la actividad elegida ya dice el epígrafe (si es uno solo: «642.1, 2, 3 y 4» no se sabe cuál)
    if not datos["epigrafe"] and datos["md"] and (m := re.fullmatch(r"(\d{3})\.(\d)(?: \(.*\))?", datos["md"]["epigrafe"], re.S)):
        datos["epigrafe"] = m[1] + m[2]
    if crudos["regimen_iva"] not in REGIMENES_IVA:
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "regimen_iva", "texto": "ese régimen de IVA no se conoce", "grave": True})
    datos["sociedad"], datos["atribucion"] = crudos["forma"] == "sociedad", crudos["forma"] == "atribucion"
    datos["participes"] = []
    if datos["atribucion"]:  # comunidad de bienes o sociedad civil: el 130 y la renta son de cada uno de los que la forman (`atribucion`)
        from . import atribucion

        datos["participes"], mal = atribucion.leer(hoja.get("participes") or [], año)
        errores += mal
    if crudos["forma"] not in FORMAS:
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "forma", "texto": "esa forma no se conoce", "grave": True})
    if datos["sociedad"] and (datos["modulos"] or datos["recargo"] or datos["agricola"]):
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "forma", "grave": True,
                        "texto": "una sociedad no puede estar en módulos, en recargo de equivalencia ni en el régimen de la agricultura (son de personas físicas)"})
    _leer_pagos(crudos, datos, errores, año)
    datos["patrimonial"], datos["nueva_creacion"] = crudos["patrimonial"] == "si", crudos["nueva_creacion"] == "si"
    datos["capitalizacion"], datos["modalidad_202"] = crudos["capitalizacion"] == "si", "403" if crudos["modalidad_202"] == "403" else ""
    datos["nivelacion"] = crudos["nivelacion"] == "si"
    for c in ("capital", "incn_anterior", "bases_negativas", "base_202_1p", "base_202", "incremento_fp", "plantilla", "plantilla_antes",
              "capitalizacion_pendiente", "bonificaciones", "deducciones", "deducciones_pendientes", "nivelacion_pendiente", "nivelacion_año",
              "discapacidad_33", "discapacidad_65", "donativos", "donativos_recurrentes", "donativos_pendientes", "donativos_base_pendiente"):
        datos[c] = cantidad(crudos[c]) if crudos[c] else None
        if crudos[c] and datos[c] is None:
            errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": c, "texto": f"«{crudos[c]}» no es un número", "grave": True})
    creada = fecha_iso(crudos["constitucion"])
    datos["constitucion"] = date.fromisoformat(creada) if creada else None
    for c in ("constitucion", "inicio"):
        if crudos[c] and not fecha_iso(crudos[c]):
            errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": c, "texto": "la fecha no se entiende", "grave": True})
    datos["inicio"] = inicio.de_la_hoja(hoja)
    datos["primero"] = inicio.primero(año, datos["inicio"])
    if datos["md"] and not datos["md"]["alta"] and datos["inicio"] and datos["inicio"].year == año:  # en módulos, el trimestre en que se empieza paga por sus días
        datos["md"]["alta"] = datos["inicio"]
    # la devolución del IVA al acabar el año (art. 115.Uno de la Ley del IVA): con la cuenta escrita se pide; sin ella, se compensa
    datos["devolucion"] = re.sub(r"\s", "", crudos["devolucion"]).upper()
    if datos["devolucion"] and not iban_valido(datos["devolucion"]):
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "devolucion", "grave": True,
                        "texto": "la cuenta de la devolución tiene que ser un IBAN con sus dígitos de control (ES y 22 cifras, en España)"})
        datos["devolucion"] = ""
    ultimo, md = fecha_iso(crudos["cese"]), datos["md"] or {}
    datos["cese"] = date.fromisoformat(ultimo) if ultimo else md.get("baja")  # en módulos se dice allí, que cambia lo que se paga
    if crudos["cese"] and not ultimo:
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "cese", "texto": "la fecha no se entiende", "grave": True})
    if datos["cese"] and md.get("alta") and md["alta"] > datos["cese"]:  # cerró y ha vuelto a abrir
        datos["cese"] = None
    elif datos["cese"] and datos["inicio"] and datos["inicio"] > datos["cese"]:  # con las dos no había nada que presentar, ni de antes ni de después
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": "cese", "texto": "es de antes del día en que empezó el negocio: corrige uno de los dos", "grave": True})
        datos["cese"] = None
    datos["ultimo"] = inicio.ultimo(año, datos["cese"])
    if md and not datos["ultimo"]:  # cerró antes de este año: con las unidades que ya tuviera escritas salía en la renta un rendimiento de módulos que no hubo
        md |= {"enero": {}, "media": {}, "temporada": None}
    for c, falta in (("pendiente", 0), ("beneficio_anterior", None)):
        datos[c] = cantidad(crudos[c]) if crudos[c] else falta
        if crudos[c] and datos[c] is None:
            errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": c, "texto": f"«{crudos[c]}» no es un número", "grave": True})
            datos[c] = falta
    # importes que se escriben sin signo: con un «-» delante (las bases negativas, lo que quedó a compensar) se ignoraban sin decir nada
    # o, peor, se sumaban al revés. No se adivina lo que se quiso decir: se avisa y no cuentan
    for c, falta in SIN_SIGNO.items():
        if (datos.get(c) or 0) < 0:
            errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": c, "grave": True,
                            "texto": f"«{crudos[c]}» va en negativo, y este importe se escribe sin signo: no se cuenta hasta corregirlo"})
            datos[c] = falta
    return ingresos, otros, tratos, datos, errores


def _pais_de_fuera(pais):
    """Lo que está mal en el país escrito de un proveedor de fuera de la UE, o «»."""
    from .verifactu import PAISES, UE

    if pais in UE | {"ES"}:
        return "es para los de fuera de la Unión Europea: a los demás se les reconoce por el NIF de sus facturas"
    return "" if pais in PAISES else "son las dos letras del país, como US (Estados Unidos), GB (Reino Unido) o CH (Suiza)"


def _leer_pagos(crudos, datos, errores, año):
    """Si se presenta el 130 (`pagos_130`) y la rebaja por el préstamo de la vivienda. Lo que no puede ser no cuenta: se presenta."""
    from . import pagos_130 as pagos
    from .trimestre import RDL_43_2026

    def mal(campo, texto):
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": campo, "texto": texto, "grave": True})

    que = crudos["pagos_130"]
    datos["pagos_130"] = que if que in pagos.OPCIONES else ""
    if que and not datos["pagos_130"]:
        mal("pagos_130", "esa respuesta no se conoce")
    datos["vivienda"] = crudos["vivienda"] == "si" and not datos["sociedad"] and not datos["atribucion"]
    if datos["sociedad"] or datos["modulos"]:
        return
    if que in ("retencion", "empiezo") and not pagos.por_retencion(datos):
        mal("pagos_130", "eso es de los profesionales y de las actividades del campo: elige la tuya en «Tipo de actividad» (o su epígrafe)")
        datos["pagos_130"] = ""
    elif que in ("exento", "aeat") and (año < 2027 or not RDL_43_2026 or datos["atribucion"] or pagos.agraria(datos)):
        mal("pagos_130", "eso es de cada uno de los que la forman" if datos["atribucion"] else
            "eso no es para las actividades del campo" if pagos.agraria(datos) and año >= 2027 and RDL_43_2026 else "eso empieza en 2027")
        datos["pagos_130"] = ""


# datos del año que son importes sin signo, con lo que valen si no se escriben
SIN_SIGNO = {"pendiente": 0, "cifra_negocios": None, "cuota_referencia": None, "capital": None, "incn_anterior": None, "bases_negativas": None,
             "plantilla": None, "plantilla_antes": None, "capitalizacion_pendiente": None, "bonificaciones": None, "deducciones": None,
             "deducciones_pendientes": None, "nivelacion_pendiente": None, "discapacidad_33": None, "discapacidad_65": None, "donativos": None,
             "donativos_recurrentes": None, "donativos_pendientes": None, "donativos_base_pendiente": None}


def _leer_prorrata(crudos, datos, errores):
    def mal(campo, texto):
        errores.append({"lista": "datos", "t": 0, "fila": 0, "campo": campo, "texto": texto, "grave": True})

    datos["prorrata"] = crudos["prorrata"] if crudos["prorrata"] in PRORRATAS else ""
    if crudos["prorrata"] not in PRORRATAS:
        mal("prorrata", "esa prorrata no se conoce")
    datos["prorrata_cambio"] = crudos["prorrata_cambio"] if crudos["prorrata_cambio"] in CAMBIOS else ""
    datos["prorrata_provisional"] = None
    if v := crudos["prorrata_provisional"]:
        n = cantidad(v.rstrip("% "))
        if n is None or not 0 <= n <= 100 or n != int(n):
            mal("prorrata_provisional", "tiene que ser un número entero de 0 a 100")
        else:
            datos["prorrata_provisional"] = int(n)
    try:
        datos["prorratas_anteriores"] = leer_anteriores(crudos["prorratas_anteriores"])
    except ValueError as e:
        mal("prorratas_anteriores", str(e))
        datos["prorratas_anteriores"] = {}
    if datos["prorrata"] and (crudos["regimen_iva"] in ("simplificado", *SIN_303) or crudos["metodo_irpf"] == "modulos"):
        mal("prorrata", "la prorrata se calcula aquí solo en el régimen general del IVA")
        datos["prorrata"] = ""


def _leer_modulos(crudo, errores, año):
    """Los datos de módulos con números; lo que no se entiende sale en `errores`."""
    def mal(campo, texto):
        errores.append({"lista": "modulos", "t": 0, "fila": 0, "campo": campo, "texto": texto, "grave": True})

    md = {"epigrafe": crudo.get("epigrafe", ""), "un_local": crudo.get("un_local") == "si", "vehiculo": crudo.get("vehiculo") == "si",
          "madrid_barcelona": crudo.get("madrid_barcelona") == "si",
          "sin_datos_base": crudo.get("sin_datos_base") == "si", "transporte": crudo.get("transporte", "")}
    md["titular_discapacidad"] = crudo.get("titular_discapacidad") == "si"
    md["mesas_capacidad"] = []  # «6x4, 2x2»: 6 mesas de 4 plazas y 2 de 2 (regla 8.ª del anexo II de la Orden)
    for trozo in filter(None, (x.strip() for x in str(crudo.get("mesas_capacidad", "")).split(","))):
        m = re.fullmatch(r"(\d+)\s*[x×]\s*(\d+)", trozo)
        if not m or not int(m[1]) or not 0 < int(m[2]) < 100:
            mal("mesas_capacidad", f"«{trozo}» no se entiende: escribe cuántas mesas y de cuántas plazas, como «6x4, 2x2»")
            continue
        md["mesas_capacidad"].append((int(m[1]), int(m[2])))
    for c in ("poblacion", "temporada", "inicio", "asalariados_antes", "amortizacion", "empleo", "personas", "personas_antes", "dias_antes", "dias1", "dias2", "dias3", "dias4",
              "horas_titular", "horas_conyuge", "horas_hijos", "vehiculos", "comisiones1", "comisiones2", "comisiones3", "comisiones4"):
        v = crudo.get(c, "")
        md[c] = cantidad(v) if v else None
        if v and (md[c] is None or md[c] < 0):
            mal(c, f"«{v}» no es un número" if md[c] is None else "tiene que ir sin signo")
            md[c] = None
    for c in ("alta", "baja"):  # empezar o cesar a mitad de año
        md[c] = None
        if v := crudo.get(c, ""):
            if not (dia := fecha_iso(v)):
                mal(c, f"«{v}» no es una fecha")
                continue
            md[c] = date.fromisoformat(dia)
            if md[c].year != año:
                mal(c, f"tiene que ser de {año}")
                md[c] = None
    if md["alta"] and md["baja"] and md["baja"] < md["alta"]:
        mal("baja", "es anterior al alta")
        md["baja"] = None
    for k in ("enero", "media"):
        md[k] = {}
        for s, v in (crudo.get(k) or {}).items():
            n = cantidad(v)
            if n is None or n < 0:
                mal(f"{k}:{s}", f"«{v}» no es un número")
            else:
                md[k][s] = n
    return md


def de_banco(cargos):
    """Gastos sin factura que una persona ha reconocido en el extracto."""
    return [{"t": trimestre(c["fecha"]), "fecha": c["fecha"], "recibida": c["fecha"], "numero": "", "nif": "", "nombre": GASTOS[c["gasto"]], "base": c["importe"],
             "tipo": 0, "cuota": 0, "deducible": 0, "gasto": c["importe"], "retencion": 0, "concepto": c["gasto"], "sin_factura": True, "banco": c["texto"],
             "de": "Extracto del banco"} for c in cargos if c["estado"] == "no_lleva" and c["gasto"] in GASTOS]


def proveedor(d):
    """La clave de un proveedor en «Tipo de gasto»: su NIF o, si la factura no lo trae (uno de fuera de la UE, un recibo), su nombre tras «@».
    Antes todos los que no lo traían compartían una, vacía, que la pantalla no dejaba escribir."""
    return solo_codigo_nif(d.get("nif_emisor")) or (f"@{n[:60]}" if (n := solo_codigo(d.get("emisor"))) else "")


def claves_de(d):
    """[(proveedor, número)] en las que puede estar lo que se ha dicho de una factura: lo suyo manda sobre lo de su proveedor. La de una
    factura sin NIF era antes solo su número."""
    quien, numero = proveedor(d), solo_codigo(d.get("numero_factura"))
    return [(quien, numero), *([("", numero)] if quien.startswith("@") else []), (quien, "")]


def trato_de(d, tratos):
    """`tratos`: {(proveedor, número o «»): …}."""
    return next((x for k in claves_de(d) if (x := tratos.get(k))), None) or {"concepto": "", "iva": 100, "gasto": 100, "uso": ""}


def parte_de(texto, marca):
    """El «importe total» de la parte de la factura que empieza por `marca` (None si no está): en «SEGUROS NEGOCIO … IMPORT TOTAL 58,85», 58,85."""
    t, m = re.sub(r"[ \t]+", " ", texto or ""), re.sub(r"\s+", " ", marca.strip())
    i = t.upper().find(m.upper())
    if i < 0 or not m:
        return None
    resto = t[i + len(m):]
    x = re.search(r"(?i)\bimporte?\s+total\b\D{0,20}?(-?\d[\d.]*,\d{2})", resto) or re.search(r"(?i)\btotal\b[^\n\d]{0,40}(-?\d[\d.]*,\d{2})", resto)
    return cantidad(x[1]) if x else None


def de_facturas(facturas, tratos, año, cerrados, partes=None, recargo=False, prorrata=None, sin_303=False, primero=1):
    """Líneas de gasto de las facturas dadas por buenas. `cerrados`: {trimestre: ids} de lo ya presentado ese año. `sin_303`: el negocio
    no deduce IVA (recargo de equivalencia, solo operaciones exentas o el régimen de la agricultura): lo pagado de IVA es más gasto (Manual
    de Renta, gastos deducibles). `recargo`: es por estar en recargo, y lo comprado en la UE lleva también el suyo.

    `prorrata` (de `prorrata.preparar`): se deduce la parte del IVA que dice el porcentaje provisional (o toda o nada, en la especial,
    según el uso de lo comprado); lo que no se deduce es gasto. Cada línea lleva entonces «pleno» (lo deducible sin prorrata), «uso» y
    «comun» (va por el porcentaje y se regulariza a fin de año).

    Una factura va al trimestre de su fecha; si ese ya se presentó sin ella, al primero que siga abierto. Con los cuatro presentados
    ya no va en ningún modelo de ese año, pero su gasto sigue siendo de él: sale con «t» 5 y `cuentas.preparar` la aparta en «tardios»
    (la renta y la contabilidad la cuentan; los trimestres y el 390, no). Las de antes de empezar el negocio («previa»), en el `primero` que tuvo (`inicio`)."""
    abierto = max(cerrados, default=0) + 1
    lineas = []
    for f in facturas:
        d = f["datos"]
        if f["estado"] not in ("sola", "aprobada") or not d.get("fecha") or fecha_iso(d["fecha"]) != d["fecha"]:  # sin una fecha de verdad no es de ningún trimestre
            continue
        suyo = int(d["fecha"][:4]), trimestre(d["fecha"])
        ya = next((q for q, ids in cerrados.items() if f["id"] in ids), None)
        if ya:
            t = ya
        elif suyo[0] != año:
            continue
        else:
            t = max(suyo[1], abierto, primero)
        nif = solo_codigo_nif(d["nif_emisor"])
        trato = trato_de(d, tratos)
        dua = bool(f.get("dua"))  # el documento de una importación (`aduana`): su gasto es solo el arancel, que va con lo que se ha comprado
        if (dua or f.get("recibo")) and not trato["concepto"]:  # y lo comprado a un agricultor con el recibo hecho aquí (`agrarios`), mientras no se diga otra cosa
            trato = {**trato, "concepto": "G01"}
        # un tique sin el NIF del negocio: su IVA no se deduce y es más gasto (`comprobar.es_tique`)
        tique = bool(d.get("tique")) and not dua and (nif_valido(nif) or not nif_extranjero(nif))
        if tique:
            trato = {**trato, "iva": 0}
        inversion = trato["concepto"] == "INV"
        retencion = abs(d["retencion"] or 0) * (-1 if (d["total"] or 0) < 0 else 1)  # la de un abono resta
        raros = tipos_raros(d)  # con cuota a un tipo que no es del IVA de aquí (IGIC, mal leída…): lo avisa el trimestre
        desglose = d["iva"] or [{"tipo": 0, "base": d["total"] + retencion, "cuota": 0}]
        if f.get("suplido"):  # lo que la agencia de transporte pagó en la aduana y cobra aquí: está en el DUA
            desglose = aduana.sin_lo_adelantado(desglose, f["suplido"]["importe"])
        toda = sum(l["base"] for l in desglose) if d["iva"] else 0
        if isinstance(trato.get("base"), str):  # por el nombre de la parte: `partes` lleva lo que vale en cada factura
            hay = (partes or {}).get(f["id"])
            parte = min(1, hay / abs(d["total"])) if hay and d["total"] else 0  # si no se encuentra, no se deduce: lo avisa el trimestre
            desglose = [{**l, "base": round(l["base"] * parte, 2), "cuota": round(l["cuota"] * parte, 2)} for l in desglose]
        elif trato.get("base") is not None and (suma := sum(l["base"] for l in desglose)) > 0:
            parte = min(1, trato["base"] / suma)
            desglose = [{**l, "base": (b := round(l["base"] * parte, 2)), "cuota": round(b * l["tipo"] / 100 if l["tipo"] else l["cuota"] * parte, 2)}
                        for l in desglose]
        comunitaria = nif_extranjero(nif) and not nif_valido(nif) and not any(l["cuota"] for l in desglose) and trato.get("isp") != "no" and not f.get("ajeno")
        # lo que llega sin IVA y lo declara quien compra (`isp`): lo de la UE y lo que tiene inversión del sujeto pasivo, a este tipo
        propio = 0 if dua or tique else isp.tipo(f, trato, comunitaria, inversion or trato["concepto"] in ("G01", "G03"))
        pais = trato.get("pais", "") if isp.de_fuera_de_la_ue(nif) and not dua else ""
        # la factura de lo que ha pasado por la aduana: su IVA está en el DUA, y ella no va al libro del IVA ni al SII
        importado = bool(pais) and not propio and trato.get("isp") != "no" and not any(l["cuota"] for l in desglose)
        # de un proveedor de otro país y con cuota: es el IVA de ese país, que aquí no se deduce (art. 92.Uno de la Ley del IVA; se le
        # pide a ese país): no va al 303 y todo lo pagado es coste
        ajeno = de_fuera(d) or bool(f.get("ajeno"))
        if ajeno:
            desglose = [{**l, "base": round(l["base"] + l["cuota"], 2), "tipo": 0, "cuota": 0} for l in desglose]
        # poca cosa para ser un bien de inversión en el IVA: se amortiza igual, pero su cuota es de compras corrientes
        menor = inversion and abs(sum(l["base"] for l in desglose)) < MINIMO_IVA - .005
        rec = round((d["recargo"] or 0) * (sum(l["base"] for l in desglose) / toda if toda else 1), 2)  # el de la parte que cuenta
        for i, l in enumerate(desglose):
            mio = bool(propio) and (comunitaria or not l["tipo"] and not l["cuota"])
            tipo, cuota = (propio, round(l["base"] * propio / 100, 2)) if mio else (l["tipo"], l["cuota"])
            # con recargo de equivalencia el IVA no se deduce: es más gasto
            deducible = 0 if d["recargo"] or recargo or sin_303 else round(cuota * trato["iva"] / 100, 2)
            pleno, comun = deducible, False
            if prorrata and deducible:
                deducible, comun = aplicar_prorrata(prorrata, pleno, trato.get("uso", ""))
            arancel = d["arancel"] if dua and i == 0 else 0
            pagado = (arancel if dua else l["base"]) + (cuota + (rec if i == 0 else 0) if (recargo or sin_303) and not mio else 0)
            rec_propio = 0
            if (recargo or sin_303) and mio:  # el IVA de una compra en la UE (o con inversión del sujeto pasivo) se paga con el 309 y no se deduce: es coste
                # y con él el recargo, pero solo de lo que se compra para revender (arts. 156 y 157.3.º de la ley): ni de los servicios ni de lo de uso propio
                rec_propio = round(l["base"] * RECARGO_UE.get(tipo, 0) / 100, 2) if recargo and trato["concepto"] == "G01" else 0
                pagado = round(l["base"] + cuota + rec_propio, 2)
            gasto = 0 if inversion else round(pagado * trato["gasto"] / 100, 2)
            # el IVA que no se deduce de lo que sí es gasto (un tique sin el NIF, por ejemplo) también es gasto, como en los bienes: forma parte de lo que
            # cuesta (norma 12.ª del Plan General de Contabilidad). De lo que se usa a medias en el negocio, solo si se deduce menos IVA que gasto. El de una
            # factura con recargo de equivalencia a quien no está en él, no: está mal cobrado y el proveedor tiene que corregirla (lo avisa el trimestre)
            if not inversion and not (recargo or sin_303 or d["recargo"]) and trato["gasto"] > trato["iva"]:
                gasto = round(gasto + (cuota - pleno) * (trato["gasto"] - trato["iva"]) / (100 - trato["iva"]), 2)
            if not inversion and pleno != deducible:  # el IVA que la prorrata no deja deducir es gasto de la actividad
                gasto = round(gasto + pleno - deducible, 2)
            no_pagada = solo_iva(d) and bool(cuota)  # se devuelve lo deducido y se debe lo que no se dedujo: el gasto no cambia
            if no_pagada:
                gasto = 0
            extra = {"pleno": pleno, "uso": trato.get("uso", ""), "comun": comun} if prorrata else {}
            lineas.append({"t": t, "fecha": d["fecha"], "recibida": max(d["fecha"], f"{año}-{3 * min(t, 4) - 2:02d}-01"), "numero": d["numero_factura"].strip(),
                           "nif": nif, "nombre": d["emisor"].strip(), "base": l["base"], "tipo": tipo, "cuota": cuota, "deducible": deducible,
                           "gasto": gasto, "retencion": retencion if i == 0 else 0, **extra,
                           "concepto": "" if inversion else trato["concepto"], "inversion": inversion, "clave": "09" if comunitaria else "ISP" if mio else "",
                           "isp": trato.get("isp") or ("pais" if pais else "texto" if f.get("isp") else ""), **({"pais": pais} if pais else {}),
                           "recargo": rec if i == 0 else 0, "parte": trato.get("base") is not None, "id": f["id"], "de": f["fichero"], "tarde": t != max(suyo[1], primero),
                           **({"previa": True} if suyo[0] == año and suyo[1] < primero else {}),
                           **({"ajeno": True} if ajeno else {}), **({"tique": True, "simplificada": abs(d["total"] or 0) <= SIMPLIFICADA} if tique else {}), **({"raro": True} if tipo in raros else {}), **({"menor": True} if menor else {}),
                           # la compensación de un agricultor, un ganadero o un pescador: se deduce en su propia casilla (la 42)
                           **({"agraria": True} if tipo in DE_AGRICULTOR and cuota and not mio else {}), **({"recibo": f["recibo"]} if f.get("recibo") else {}),
                           # «cobrada»: en qué factura cobró la agencia lo que pagó en la aduana (`aduana.casar`)
                           **({"dua": True, "arancel": arancel} if dua else {}), **({"cobrada": f["cobrada"]} if f.get("cobrada") and i == 0 else {}),
                           **({"importado": True} if importado else {}), **({"recargo_propio": rec_propio} if rec_propio else {}),
                           # de una factura que no se ha pagado: «rebaja» es la base de ese IVA (como en `impagos`)
                           **({"solo_iva": "R3", "rebaja": round(cuota / tipo * 100, 2)} if no_pagada else {})})
    return sorted(lineas, key=lambda x: (x["t"], x["fecha"], x["nombre"], x["numero"]))
