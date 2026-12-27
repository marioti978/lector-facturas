"""El trimestre de una carpeta, de principio a fin: lo usan la pantalla y la orden `trimestre`."""
import re
import threading
from datetime import date

from . import a_la_vez
from . import aduana
from . import atribucion
from . import bienes as inversiones
from . import conviene
from . import donde
from . import empezar
from . import epigrafes
from . import fondos
from . import informativas
from . import inicio
from . import isp
from . import iva_anual
from . import libro_bienes
from . import no_periodica
from . import pagos_130
from . import presentados
from . import rectificar
from . import retenciones as ret
from . import sustitutivas
from . import tardias
from .apertura import cotejar
from .apuntes import GASTOS, NO_PAGADA, OTRO_MAS, SIN_IVA, de_banco, de_facturas, leer, limpiar, negocios, proveedor, trimestre
from .banco import RECIBO_CLIENTE, Banco, es_impuesto, nombrado, palabras, parece, sale_el_numero
from .bandeja import carpeta_privada, quieta
from .comprobar import fecha_escrita
from .emitir import Emision
from .importes import nif_extranjero, nif_valido, seguidos, solo_codigo, solo_codigo_nif
from . import limites
from . import modulos
from . import caja as cajas
from . import oss as ventanilla
from . import preparado
from . import prorrata as prorratas
from . import intracomunitarias as ue
from .intracomunitarias import errores_349, fichero_349 as hacer_349, modelo_349, periodos as periodos_349, titulos as titulos_349
from .libros import IMPORTANTES, RESULTADO, actividad, como, TITULOS_303, _eur, avisos, libros, resumen, titulos_130
from .mensuales import avisos as mensuales
from .no_periodica import TITULOS_309
from .trimestre import AÑOS, calcular, clave_linea, mensuales_303, nombre_periodo, trimestre_de

_turno = threading.Lock()  # la pantalla atiende varias peticiones a la vez


class Viejo(Exception):
    """Se ha cambiado desde otra ventana."""


def por_defecto(hoy=None, b=None):
    """El trimestre que toca: durante el mes siguiente a que acabe uno, ese. El 4.º, hasta el último día de su plazo, que puede pasar a febrero. De la carpeta
    `b`, ninguno de antes de que empezara el negocio."""
    from .resumen import habil

    hoy = hoy or date.today()
    año, t = hoy.year, (hoy.month - 1) // 3 + 1
    if hoy.month % 3 == 1 or hoy <= habil(date(año, 1, 30)):
        año, t = (año - 1, 4) if t == 1 else (año, t - 1)
    if b and (dia := inicio.escrito(b)) and dia <= hoy:
        año, t = max((año, t), (dia.year, trimestre(dia.isoformat())))
    return (año, t) if año in AÑOS else (max(AÑOS), 4) if año > max(AÑOS) else (min(AÑOS), 1)


def año_por_defecto(b, hoy=None):
    """El año que abren «Año» y «Contabilidad» si no se dice otro. Hasta que acaba el plazo de la renta, el anterior si aquí tiene algo: es el que se cierra,
    y el que empieza aún no tiene nada que presentar. El de una sociedad se cierra un mes después: el 200, hasta el 25 de julio, y el depósito de las cuentas,
    un mes desde que se aprueban, que es hasta el 30 de junio (arts. 164 y 279 de la Ley de Sociedades de Capital)."""
    from .resumen import habil, plazo_renta

    hoy = hoy or date.today()
    antes = hoy.year - 1
    con_negocio, sociedad = inicio.primero(antes, inicio.escrito(b)) < 5, (b.hoja(antes).get("datos") or {}).get("forma") == "sociedad"
    en_plazo = hoy <= (habil(date(hoy.year, 7, 30)) if sociedad else plazo_renta(antes))
    return antes if antes in AÑOS and en_plazo and con_negocio and (b.hoja(antes).get("version") or b.cierres.get(antes)) else por_defecto(hoy, b)[0]


def mirar(b, año, t):
    """Lo de `preparar`, para quien solo lo lee: dentro de una función `quieta` se hace una vez aunque lo pidan varios."""
    return b.una_vez(("preparar", año, t), lambda: preparar(b, año, t))


def _repetidos(ingresos, t):
    """Avisos de lo escrito a mano en «Ingresos»: una misma línea dos veces (pegada de Excel dos veces) y un número en dos facturas distintas.
    Varias líneas con el mismo número, día y cliente son una sola factura (con varios tipos de IVA, o por partes)."""
    por_numero = {}
    for x in ingresos:
        if any(c.isdigit() for c in x["numero"]):
            por_numero.setdefault(solo_codigo(x["numero"]), []).append(x)
    dobles, mismos = [], []
    for suyas in por_numero.values():
        if len(suyas) > 1 and any(x["t"] == t for x in suyas):
            if len({(x["fecha"], x["nif"], x["base"], x["tipo"]) for x in suyas}) < len(suyas):
                dobles.append(suyas[0]["numero"])
            elif len({(x["fecha"], x["nif"]) for x in suyas}) > 1:
                mismos.append(suyas[0]["numero"])
    return [("revisa", f"{'Esta factura está' if len(dobles) == 1 else 'Estas facturas están'} dos veces en «Ingresos», con el mismo día e importe: "
                       f"{_lista(dobles)}. Si no son dos ventas, quita una: cuenta dos veces.")] * bool(dobles) + \
           [("revisa", f"{'Un número lo llevan' if len(mismos) == 1 else 'Varios números los llevan'} dos facturas distintas en «Ingresos»: {_lista(mismos)}. "
                       "Cada factura lleva el suyo: mira cuál está mal escrito.")] * bool(mismos)


def _sin_motivo(ingresos, t):
    """Aviso de las ventas escritas a mano sin IVA a clientes de otro país de la UE de las que no se dice por qué: solas cuentan como exentas,
    y lo suyo es la casilla 59 del 303 y el 349."""
    sin = [x for x in ingresos if x["t"] == t and not x["cuota"] and not x.get("causa") and nif_extranjero(x["nif"]) and not nif_valido(x["nif"])]
    quienes = list(dict.fromkeys(" ".join(p for p in (x["nombre"] or x["nif"], x["numero"]) if p) for x in sin))
    return [("antes", f"Ventas sin IVA a clientes de otro país de la UE, sin decir por qué no lo llevan: {_lista(quienes)}. Dilo en «Ingresos», en «Por qué no lleva "
                      "IVA»: la mercancía y los servicios a una empresa de otro país van en la casilla 59 del 303 y en el 349. Si no, cuentan como exentas.")] * bool(sin)


# «Caja de la semana 41», «Ventas de octubre», «Caja del 5 al 10 de octubre»; no «Caja del 5 de octubre», que es de un día, ni «Clases de octubre, Ana»
DE_CAJA = re.compile(r"\b(?:caja|ventas?|tiques?|tickets?|recaudaci[oó]n)\b", re.I)
VARIOS_DIAS = re.compile(r"\b(?:semanas?|semanal|quincena|mensual|trimestre)\b|\bdel? mes\b|\bdel? \d{1,2}\b.*\bal? \d{1,2}\b"
                         r"|(?<!\d )(?<!\d de )\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\b", re.I)


def _por_semanas(ingresos, t):
    """Aviso suave si la caja está apuntada por semanas o por meses, porque lo dice o porque sus fechas van así: las ventas sin el nombre del cliente se resumen por días (arts.
    63.4 del Reglamento del IVA y 2.2 de la Orden HAC/773/2019), y tres meses después ya nadie sabe lo de cada día."""
    de_caja = [x for x in ingresos if x["t"] == t and not x["nif"] and (not x["nombre"] or DE_CAJA.search(x["nombre"]))]
    juntas = list(dict.fromkeys(x["nombre"] for x in de_caja if VARIOS_DIAS.search(x["nombre"])))
    dias = sorted({date.fromisoformat(x["fecha"]) for x in de_caja if not any(c.isdigit() for c in x["numero"])})
    entre = [(z - a).days for a, z in zip(dias, dias[1:])]
    van = len(entre) > 2 and all(6 <= n <= 8 for n in entre) or len(entre) > 1 and all(28 <= n <= 31 for n in entre)
    return [("ojo", "Parece que la caja está apuntada por semanas o por meses" + (f" ({_lista(juntas, 2)})" if juntas else "") + ". Apunta una línea por día, con el total de ese día: en los "
                    "libros, las ventas sin el nombre del cliente se resumen por días (art. 63.4 del Reglamento del IVA).")] * bool(juntas or van)


def _lista(numeros, maximo=8):
    return ", ".join(numeros[:maximo]) + (f" y {len(numeros) - maximo} más" if len(numeros) > maximo else "")


@quieta
def preparar(b, año, t, devolver=None):
    """`devolver`: si en el último 303 del año se pide la devolución del saldo; sin decirlo, lo que digan los «Datos del año»."""
    if año not in AÑOS or t not in (1, 2, 3, 4):
        raise ValueError(f"solo se pueden preparar trimestres de {min(AÑOS)} a {max(AÑOS)}")
    facturas, cierres, hoja = b.todas(), b.cierres, b.hoja(año)
    hecho = cierres.get(año, {})
    ingresos, otros, tratos, datos, errores = leer(hoja, año)
    datos["inicio"] = min(filter(None, (datos["inicio"], inicio.escrito(b))), default=None)  # es uno para todos los años
    emision = Emision(b)
    solos, avisos_de_antes = _del_año_anterior(b, año, hoja, datos, cierres, emision)
    escritos, propios, trabajo = otros, {}, {}
    if datos["atribucion"]:  # lo que lleva el NIF de uno de los que la forman es suyo, no de la comunidad (`atribucion`)
        propios, trabajo, otros = atribucion.apartar(otros, datos["participes"])
    emitidas = emision.ingresos(año)
    a_mano = {solo_codigo(x["numero"]) for x in ingresos if x["numero"]}
    repetidas = sorted({x["numero"] for x in emitidas if solo_codigo(x["numero"]) in a_mano and x["t"] <= t})
    lineas_repetidas = _repetidos(ingresos, t) + _sin_motivo(ingresos, t) + ([] if datos["modulos"] else _por_semanas(ingresos, t))  # en módulos no hay libro de ventas
    ingresos = ingresos + emitidas
    datos["primero"], choca = inicio.mirar(año, datos, ingresos, otros, hecho)
    hecho = {q: c for q, c in hecho.items() if q >= datos["primero"]}  # de antes de empezar no se presentó nada, aunque quedara marcado con otro
    cargos = Banco(b).cargos(año)
    del_banco = de_banco(cargos)
    enteras = tardias.contadas(cierres)  # la que otro año presentó entera (registrada en enero en otro programa) no es de este
    cerrados = {q: {i for i in c["facturas"] if enteras[i] == (año, q)} for q, c in hecho.items()}
    crudos = b.bienes["lista"]
    bienes, mal_bienes = inversiones.leer(crudos, datos["sociedad"] or datos["normal"])  # las dos, con la tabla del Impuesto sobre Sociedades
    if datos["cese"] and not datos["sociedad"]:  # la sociedad los sigue teniendo
        inversiones.al_cerrar(bienes, datos["cese"])
    ingresos = inversiones.vendidos(ingresos, bienes)  # la venta de un bien del negocio no es un ingreso de la actividad
    for q, c in hecho.items():  # presentado con otro programa: su amortización ya iba en él
        if c.get("externo"):
            cerrados[q] |= {f"amortizacion:{x['id']}:{año}:{q}" for x in bienes}
    dudosas = tardias.sin_saber(b, año, facturas, cierres)  # entraron con su trimestre ya presentado con otro programa: cuentan en él mientras no se diga otra cosa
    for i, (q, dicho) in dudosas.items():
        if dicho != "si":
            cerrados[q].add(i)
    # una parte de la factura, por su nombre: lo que vale en cada una se busca en su texto
    partes, por_marca = tardias.partes_de(b, facturas, tratos)
    pr = prorratas.preparar(b, año, datos)
    de_facturas_ = de_facturas([f for f in facturas if enteras.get(f["id"], (año,))[0] == año], tratos, año, cerrados, partes, datos["recargo"], pr,
                               datos["sin_303"], datos["primero"])
    ya_tardias = tardias.puestas(cierres)
    for x in de_facturas_:
        if x["id"] in ya_tardias:  # su IVA ya fue en un trimestre de otro año: aquí solo queda su gasto
            x["t"] = 5
    entraron_tarde = tardias.de_este_año(dudosas, de_facturas_, inicio.abierto(hecho, datos))
    # las de años anteriores que llegaron con su año presentado: su IVA entra en este (`tardias`)
    de_otro_año = tardias.del_año(b, año, facturas, cierres, datos, pr)
    de_facturas_ = sorted(de_facturas_ + [x for f in de_otro_año for x in f["lineas"]], key=lambda x: (x["t"], x["fecha"], x["nombre"], x["numero"]))
    # un bien escrito a mano sin decir de qué factura es, con la fecha y el valor de una marcada como bien de inversión: es esa (si no, la
    # contabilidad lo tomaría como aportado por el titular o un socio, además de la factura)
    propuestas = inversiones.enlazar(bienes, inversiones.propuestos(de_facturas_, crudos))
    prorratas.de_su_factura(b, año, facturas, bienes)
    amortizaciones = inversiones.de_bienes(bienes, año, cerrados, datos["primero"])
    # lo del año que entra con los cuatro trimestres ya presentados (una factura de diciembre aprobada en febrero, un bien dado de alta al
    # preparar la renta): no va en ningún 303 ni 130 de este año, pero su gasto es de este año y la renta lo cuenta
    tardios = [x for x in de_facturas_ + amortizaciones if x["t"] > 4]
    de_facturas_, amortizaciones = [x for x in de_facturas_ if x["t"] <= 4], [x for x in amortizaciones if x["t"] <= 4]
    gastos = de_facturas_ + otros + del_banco + amortizaciones + tardias.en_su_303(b, año, tardios, hecho, datos, pr)
    regularizacion, por_ventas, bienes_iva = None, [], []  # los bienes de los que se regulariza su IVA, para su libro (`libro_bienes`)
    if pr:
        pr["cerrado"] = not datos["ultimo"]
        prorratas.cerrar(pr, b, año, ingresos, gastos, facturas, bienes, datos["prorratas_anteriores"])
        bienes_iva = pr["bienes"]
        regularizacion = {"43": pr["43"], "44": pr["44"], "apunte": {"fecha": f"{año}-12-31", "numero": "", "nombre": "Regularización de la prorrata",
                                                                     "de": "Prorrata definitiva del año", "sin_factura": True}}
    elif not datos["sin_303"]:  # sin prorrata, lo que se dedujo de un bien que se vende exento de IVA se devuelve en parte (art. 110)
        n, bienes_iva, por_ventas = prorratas.por_venta(b, año, datos["prorratas_anteriores"] or {}, ingresos, facturas, bienes)
        if n:
            regularizacion = {"43": n, "44": 0, "apunte": {"fecha": f"{año}-12-31", "numero": "", "nombre": "Regularización del IVA de los bienes vendidos",
                                                           "de": "Bienes de inversión vendidos", "sin_factura": True}}
    actividad_modulos, se_sabe = None, inicio.se_sabe(b, año, datos, cierres)
    # con la cuenta de la devolución escrita en «Datos del año» (o pedida al hacer el fichero), el último 303 pide la de todo el saldo.
    # Si ese 303 ya está presentado, manda lo que se presentó (su «73»): escribir o quitar la cuenta después no cambia lo declarado
    presentado = (b.meses_303.get(año, {}).get("12") or hecho.get(4) or {}).get("303") or {}
    eligio = bool(rectificar.a_favor(presentado))  # si no quedaba nada a favor, no había nada que elegir
    otra_cosa = eligio and devolver is None and bool(presentado.get("73")) != bool(datos["devolucion"])
    if devolver is None:
        devolver = bool(presentado.get("73")) if eligio else bool(datos["devolucion"])
    if datos["modulos"]:  # módulos: 131 y, en el IVA, 303 del régimen simplificado (o nada, en recargo de equivalencia)
        actividad_modulos = modulos.actividad(año, datos["md"]["epigrafe"])
    caja = None if datos["sin_303"] or datos["simplificado"] else cajas.preparar(
        b, año, datos, ingresos, gastos, facturas, {f["id"]: f"{año}-{3 * f['t'] - 2:02d}-01" for f in de_otro_año if f["que"] == "caja"})
    if actividad_modulos:
        sin_iva = datos["simplificado"] and not actividad_modulos.get("iva")  # comercio al por menor: va en recargo de equivalencia
        modelos = modulos.calcular(año, t, actividad_modulos, datos["md"], ingresos, gastos, bienes, datos["beneficio_anterior"], datos["pendiente"],
                                   simplificado=datos["simplificado"] and not sin_iva, devolver=devolver, vivienda=datos["vivienda"],
                                   regularizacion=regularizacion, presentados={q: (c["303"], c["130"]) for q, c in hecho.items() if c.get("externo")})
        no_toca = {}
    else:
        no_toca = pagos_130.fuera(datos, ingresos, hecho)  # los trimestres en que no hay que presentar el 130, y por qué
        # la compensación de la agricultura es ingreso, como el IVA que se cobra en recargo: ninguno de los dos se declara en un 303
        modelos = calcular(año, t, ingresos, gastos, datos["pendiente"], datos["beneficio_anterior"], {q: (c["303"], c["130"], bool(c.get("externo"))) for q, c in hecho.items()},
                           datos["recargo"] or datos["agricola"], datos["cifra_negocios"], (datos["cuota_referencia"] or 0) if datos["anual"] else None, regularizacion, caja,
                           datos["normal"], devolver, datos["sin_303"], no_toca, pagos_130.agraria(datos), datos["vivienda"], se_sabe,
                           {q for q, c in hecho.items() if c.get("sin_nada")})
    # comunidad de bienes o sociedad civil: el 130 es de cada uno de los que la forman, con su parte; el de aquí, solo para las cuentas
    de_la_entidad = {"ingresos": ingresos, "gastos": gastos, "datos": datos, "regularizacion": regularizacion, "hecho": hecho, "no_toca": no_toca, "se_sabe": se_sabe}
    pagos = atribucion.modelos_130(año, t, datos["participes"], de_la_entidad, propios, trabajo) if datos["atribucion"] and not actividad_modulos else {}
    meses_303 = None  # con el SII obligatorio o el registro de devolución mensual, un 303 cada mes (`apuntes.cada_mes`); el 130 sigue siendo trimestral
    if datos["mensual"]:
        presentados_303 = b.meses_303.get(año, {})
        meses_303 = mensuales_303(t, datos["mensual"], *((caja["ingresos"], caja["gastos"]) if caja else (ingresos, gastos)), datos["pendiente"],
                                  regularizacion, presentados_303, (ingresos, gastos) if caja else None, datos.get("sii_motivo") == "redeme", devolver, inicio.primer_mes(año, datos))
    por_corregir = rectificar.comparar(año, t, {"hecho": hecho, "modelos": modelos, "130s": pagos, "meses_303": meses_303, "gastos": gastos, "tardios": tardios, "datos": datos,
                                                "actividad_modulos": actividad_modulos, "participes": datos["participes"]},
                                       b.meses_303.get(año), b.otros_presentados.get(año))
    ya = _retenciones_4t(b, año) if t == 4 and 4 not in hecho else {}  # el 111 y el 115 del 4T, que se presentan antes que lo demás
    # si no se presenta el 130 (o va por los ingresos, en las actividades del campo), sobra lo que se dice de sus casillas
    sin_casillas = bool(no_toca.get(t)) or datos["sociedad"] or not actividad_modulos and pagos_130.agraria(datos)
    lista = avisos(año, t, facturas, ingresos, gastos, datos, 0 if datos["atribucion"] or sin_casillas else modelos[-1][1]["dificil"], errores,
                   bool(no_toca.get(t)) or datos["sociedad"])
    if hecho.get(t, {}).get("externo"):  # ya está presentado: qué falta aquí lo dice `presentados.avisos`
        from .resumen import SIN_INGRESOS

        lista = [x for x in lista if x[1] != SIN_INGRESOS]
    if t > datos["ultimo"]:  # un trimestre de después de cerrar que hay que presentar igual (`inicio.cerrado`): no tiene por qué haber ventas, ni lo que llegaba cada mes
        from .resumen import SIN_INGRESOS

        lista = [x for x in lista if not x[1].startswith(SIN_INGRESOS)]
    if t not in hecho:  # lo que ha llegado y no está en ninguna cuenta todavía
        from .portal import avisos as de_lo_que_ha_llegado

        lista += de_lo_que_ha_llegado(b)
    lista += rectificar.avisos(por_corregir, t, hecho)
    lista += presentados.avisos(año, t, {"hecho": hecho, "datos": datos, "ingresos": ingresos, "modelos": modelos, "130s": pagos, "no_toca": no_toca,
                                         "participes": datos["participes"], "por_corregir": por_corregir, "de_antes": cierres.get(año - 1, {}).get(4), "gastos": gastos})
    lista += tardias.avisos(de_otro_año, año, t) + (tardias.avisos_de_este_año(entraron_tarde) if t == inicio.abierto(hecho, datos) else [])
    lista += atribucion.avisos_forma(b.negocio.get("nif", ""), hoja["datos"].get("forma", ""))
    lista += [("antes", choca)] * bool(choca) + inicio.avisos(año, t, {"hecho": hecho, "datos": datos, "ingresos": ingresos, "gastos": gastos, "modelos": modelos, "meses_303": meses_303, "caja": caja, "130s": pagos})
    if datos["atribucion"]:
        lista += atribucion.avisos(año, t, b.negocio.get("nif", ""), datos["participes"], de_la_entidad, propios, trabajo,
                                   modelos[-1][1] if actividad_modulos else None)
    # lo que hace falta mirar, siempre; lo que es para saber, solo en el primer trimestre sin presentar
    lista += [(g, x) for g, x in avisos_de_antes if g == "antes" or t == inicio.abierto(hecho, datos)]
    if t == 1 and not hecho and hoja.get("heredada") and not inicio.empieza(año, datos) and (x := _empieza_como(b, año, hoja, datos)):
        lista.append(("ojo", x))
    if otra_cosa and t == 4 and not (datos["sin_303"] or datos["anual"]):
        lista.append(("ojo", "El último 303 del año se marcó como presentado " + ("pidiendo la devolución" if presentado.get("73") else "sin pedir la devolución")
                      + ", y en «Datos del año» " + ("ya no está la cuenta" if presentado.get("73") else "hay ahora una cuenta para pedirla")
                      + ": las cuentas siguen lo presentado. Si no fue así, quita la marca de presentado y vuelve a ponerla."))
    lista += forma_de_antes(b, año, datos)
    lista += _del_banco([c for c in cargos if trimestre(c["fecha"]) == t], [x for x in escritos if x["t"] == t], [x for x in del_banco if x["t"] == t])
    pasado = leer(b.hoja(año - 1), año - 1)
    antes = pasado[1] + de_banco(Banco(b).cargos(año - 1))
    lista += [("ojo", x) for x in ([] if t > datos["ultimo"] else mensuales(año, t, facturas, antes + escritos + del_banco, min(date.today(), datos["cese"] or date.max)))]
    lista += inversiones.avisos(bienes, año, propuestas, [x for x in otros if x["t"] == t]) + inversiones.avisos_bajas(bienes, año, ingresos, datos, t)
    if t == inicio.abierto(hecho, datos):  # lo que trae la apertura escrita en «Contabilidad» y aquí no cuenta: el IVA a compensar, si el primer 303 está sin presentar, y lo que se amortiza
        lista += [("antes" if x["que"] == "iva" else "revisa", x["texto"]) for x in cotejar(año, hoja, datos, bienes, facturas) if x["que"] == "bienes" or x["que"] == "iva" and not hecho]
    lista += _entradas(Banco(b).entradas(año), año, t, ingresos, cargos, pasado[0])
    for x in {x["id"]: x for x in de_facturas_}.values():
        if x["t"] == t and x["id"] in partes and partes[x["id"]] is None:
            lista.append(("antes", f"En la factura {x['numero']} de {x['nombre']} no se encuentra «{por_marca[x['id']]}» con su importe total: "
                                   "no cuenta nada de ella. Mírala o cambia lo que pone en «Solo esta parte»."))
    if repetidas:
        lista.append(("antes", f"Facturas emitidas con el programa que también están escritas a mano en «Ingresos»: {', '.join(repetidas)}. Quítalas de "
                      "«Ingresos»: ya cuentan solas."))
    lista += lineas_repetidas
    lista += [("antes", x) for x in emision.comprobar_cadena()]
    lista += _sin_enviar(emision, año, t, t in hecho)
    if (n := len({x["numero"] for x in emitidas if x["t"] == t})) and emision.de_prueba():
        lista.append(("revisa", f"Lo emitido con el programa en este trimestre ({'una factura' if n == 1 else f'{n} facturas'}) es de prueba: no vale como factura, pero cuenta en "
                      "estos impuestos. Si solo era para probar, anúlalo en «Emitir»; si es de una venta de verdad, el cliente necesita una factura que valga."))
    lista += _avisos_2027(año, t, datos) + _avisos_130(b, año, t, datos, ingresos, hecho, cierres, emision)
    if datos["anual"]:
        pasado = mirar(b, año - 1, 4) if año - 1 in AÑOS else {"ingresos": [], "meses_303": None, "modelos": []}
        serian = [m for _, _, m in pasado["meses_303"]] if pasado["meses_303"] else [m for m, _ in pasado["modelos"]]
        lista += iva_anual.avisos(año, t, datos, hecho, iva_anual.volumen(pasado["ingresos"]), iva_anual.volumen(ingresos),
                                  round(sum(m.get("46", 0) + m.get("58", 0) for m in serian), 2),
                                  *((datos["inicio"].isoformat() if inicio.empieza(año - 1, datos) else "", True) if datos["inicio"] else
                                    (iva_anual.primera_venta(b, año - 1, pasado["ingresos"]),)))
    lista += pr["avisos"] if pr else _sin_prorrata(datos, ingresos, gastos, t) + [x for x in por_ventas if t == 4 or x[0] != "ojo"]
    lista += caja["avisos"] if caja else []
    lista += _avisos_metodo(datos, ingresos, t) + _solo_alquila(datos, gastos)
    lista += fondos.avisos(b, año, t, [f for f in facturas if f["estado"] in ("sola", "aprobada")], t == inicio.abierto(hecho, datos))
    from .almacen import Almacen

    lista += [("ojo", x) for x in Almacen(b).avisos()]
    from .version import caducidad, vale_hasta

    if caduca := caducidad():  # mientras vale no impide nada: se dice con tiempo
        lista.insert(0, ("antes" if date.today() > vale_hasta() else "revisa", caduca))
    if datos.get("sii"):
        from .sii import Suministro

        lista += Suministro(b).avisos(año, {"ingresos": ingresos, "gastos": gastos, "caja": caja, "prorrata": pr, "facturas": facturas,
                                             "bienes": bienes, "datos": datos})
    if datos["recargo"]:
        lista.append(("ojo", "Recargo de equivalencia: por esta actividad no se presenta el 303 ni el 390 (el IVA lo ingresan los proveedores "
                      "con el recargo). En el 130, el IVA que cobras cuenta como ingreso y el que pagas, con el recargo, como gasto."))
        por_factura = {}
        for x in de_facturas_:
            if x["t"] == t:
                por_factura.setdefault(x["id"], []).append(x)
        sin = sorted(f"{v[0]['nombre']} {v[0]['numero']}" for v in por_factura.values()
                     if v[0]["concepto"] == "G01" and not v[0]["clave"] and not v[0].get("dua") and any(y["cuota"] for y in v) and not any(y["recargo"] for y in v))
        if sin:
            lista.append(("antes", "Compras de mercancía sin recargo de equivalencia: " + ", ".join(sin) + ". En recargo, el proveedor tiene que "
                          "cobrarlo en la factura: pídele que la rectifique (y dile que estás en recargo)."))
    if datos["exento"] or datos["agricola"]:
        lista += _avisos_sin_303(datos, ingresos, t)
    m309 = no_periodica.modelos(t, gastos, datos)  # el IVA que declara quien no presenta el 303
    lista += no_periodica.avisos(t, gastos, datos, m309, facturas, rectificar.tardias_declaradas(hecho), {q for q, c in hecho.items() if c.get("externo")})
    lista += isp.avisos(t, gastos, datos["sin_303"], datos["simplificado"]) + aduana.avisos(t, facturas, gastos, datos["sin_303"], datos["recargo"])
    if datos["modulos"]:
        if not actividad_modulos:
            lista.append(("antes", f"Módulos: la actividad «{datos['md']['epigrafe'] or 'sin elegir'}» no está entre las que se calculan para {año} "
                          f"({', '.join(e for e, _ in modulos.actividades(año)) or 'ninguna'}): el 303 y el 130 que salen no valen."))
        else:
            lista += modulos.avisos(año, actividad_modulos, datos["md"], t)
            if datos["simplificado"] and not actividad_modulos.get("iva"):
                lista.append(("antes", f"Módulos: «{actividad_modulos['actividad']}» no tiene módulos de IVA: el comercio al por menor va en recargo de "
                              "equivalencia. Elige ese régimen de IVA en «Datos del año»; mientras, el 303 sale a cero."))
    if datos["modulos"] or datos["agricola"]:
        pasado = mirar(b, año - 1, 4) if año - 1 in AÑOS else None
        lista += limites.avisos(año, t, datos, actividad_modulos, ingresos, gastos, pasado)
    _abonos_ue(b, año, facturas, gastos)
    declarado = _declarado_349(b, emision, año, ingresos, gastos)
    historial = _historial_349(b, año, ingresos, gastos, tardios, {f["suyo"] for f in de_otro_año if f["ue"]})
    m349 = modelo_349(t, ingresos, gastos, declarado=declarado, año=año, historial=historial)
    d349 = []  # [(periodo, meses, marca, modelo)]: las declaraciones del trimestre (una si es trimestral)
    if ue.hay_que_presentar(m349):
        anteriores = _vendido_antes(emision, año, t)
        d349 = [(per, meses, marca, m) for per, meses, marca in periodos_349(t, ingresos, gastos, anteriores)
                if ue.hay_que_presentar(m := modelo_349(t, ingresos, gastos, meses, declarado, año, historial))]  # sin operaciones en un periodo, no hay declaración
        # para saberlo, como lo retenido a otros: tiene su tarjeta y su plazo, y no hay nada que arreglar. Como «antes», el trimestre de quien vende a la UE nunca se podía presentar
        if len(d349) == 1 and d349[0][0].endswith("T"):
            lista.append(("ojo", f"Modelo 349: hay operaciones con empresas de otros países de la UE; el 349 de este trimestre sale abajo ({_eur(m349['total'])}). "
                          "Se presenta del 1 al 20 del mes siguiente (el del 4.º trimestre, hasta el 30 de enero)."))
        else:
            cuales = "; ".join(f"{_nombre_349(per, meses, marca)}: {_eur(m['total'])}" for per, meses, marca, m in d349)
            lista.append(("ojo", f"Modelo 349 mensual (las entregas y los servicios a la UE pasan de 50.000 € en este trimestre o en uno de los "
                          f"cuatro anteriores, art. 81 del Reglamento del IVA): {cuales}. Cada uno se presenta del 1 al 20 del mes siguiente "
                          "(el de julio, hasta el 20 de septiembre; el de diciembre, hasta el 30 de enero)."))
        mal = errores_349(_declarante(b), m349, anteriores)
        for per, meses, marca, m in d349:
            mal += [x for x in errores_349(_declarante(b), m) if x not in mal]
        lista += [("ojo" if t in hecho else "antes", "349: " + x) for x in mal]  # ya presentado, su fichero no hace falta
        if rectifica := {c: (r, m[c]) for _, _, _, m in d349 for c, r in m.rectificaciones.items()}:
            nombres = {c: n for _, _, _, m in d349 for c, n in m.nombres.items()}
            de_quien = {(nombres[r["quien"]], r["quien"]) for r, _ in rectifica.values()}  # con el NIF, si cambia: son dos con el mismo nombre
            varios = {n for n, _ in de_quien if sum(n == o for o, _ in de_quien) > 1}
            lista.append(("ojo", "Modelo 349: rectifica lo declarado en otros periodos: " + "; ".join(
                f"{nombres[r['quien']] or r['quien'][2:]}{' (' + r['quien'] + ')' if nombres[r['quien']] in varios else ''}, {ue.periodo_escrito(r['año'], r['periodo'])}, de {_eur(r['antes'])} a {_eur(queda)}"
                for r, queda in rectifica.values()) + "."))
    lista += [("revisa", texto) for _, _, texto in dichos_349(m349.omitidas, cierres)]
    antes = emision.ingresos(año - 1) + leer(b.hoja(año - 1), año - 1)[0]
    m369 = _modelo_369(año, t, ingresos, antes)
    if m369.toca:
        plazo = f"{ventanilla.plazo(año, t):%d/%m/%Y}"
        if not m369.a_mano:  # de lo escrito a mano no se sabe cuánto es (`oss.avisos`)
            lista.append(("ojo", f"Modelo 369 (ventanilla única de la Unión): {_eur(m369['total'])} de IVA de otros países de la UE, por país y tipo "
                          f"abajo. Se presenta y se paga hasta el {plazo}, aunque caiga en fin de semana o festivo.") if m369.filas or m369.correcciones else
                         ("ojo", f"Modelo 369 (ventanilla única de la Unión): este trimestre no hay ventas por la ventanilla, pero se presenta igual, sin "
                          f"actividad, hasta el {plazo}, mientras no te des de baja en ella (modelo 035)."))
        if not _declarante(b).get("nombre", "").strip():
            lista.append(("antes", "369: falta el nombre del declarante tal como lo tiene Hacienda (en «Año», en «Quién declara»)."))
    lista += ventanilla.avisos(t, ingresos, antes)
    m111, m115 = ret.modelo_111(t, gastos), ret.modelo_115(t, gastos)
    escrito = b.terceros.get("perceptores") or {}
    lista += ret.avisos(año, t, gastos, m111, m115, any(informativas.falta_algun_local(informativas.escrito(escrito, x.get("nif", ""), año))
                                                        for x, _ in m115.lineas.get("02", ())), ya, 4 in hecho)
    if mal_bienes:
        lista.append(("antes", "Hay bienes de inversión con algo mal escrito, que no se amortizan: míralos en «Año»."))
    lista += _otra_tabla(b, año, datos, crudos, bienes, cierres)
    if datos.get("sociedad"):  # una sociedad no presenta el 130 (sus avisos no se hacen): paga el Impuesto sobre Sociedades (202 y 200)
        lista.append(("ojo", "Sociedad: no hay 130. Los pagos fraccionados (202) y el Impuesto sobre Sociedades del año (200) salen en «Contabilidad»."))
    lista.sort(key=lambda x: ("antes", "revisa", "ojo").index(x[0]))
    cerrado = t not in hecho and inicio.cerrado(año, t, {"datos": datos, "ingresos": ingresos, "gastos": gastos, "modelos": modelos, "meses_303": meses_303, "caja": caja})
    datos["sin_ultimo_303"] = t == 4 and cerrado  # y entonces el resumen del año no va en él (`toca_390`)
    if t < datos["primero"]:
        lista = [("ojo", inicio.sin_negocio(año, t, datos))]
    elif cerrado:
        lista = [("ojo", inicio.ya_cerrado(año, t, datos)), *tardias.avisos(de_otro_año, año, t)]  # la factura que llega después de cerrar
    return {"participes": datos["participes"], "propios": propios, "trabajo": trabajo, "130s": pagos, "solos": solos, "devolver": devolver, "meses_303": meses_303, "prorrata": pr, "regularizacion": regularizacion, "caja": caja, "hoja": hoja, "facturas": facturas, "hecho": hecho, "ingresos": ingresos, "gastos": gastos, "tardios": tardios, "de_otro_año": de_otro_año, "entraron_tarde": entraron_tarde, "datos": datos, "errores": errores, "del_banco": del_banco,
            "por_corregir": por_corregir, "faltan_349": historial.faltan(año) if historial else [], "modelos": modelos, "m309": m309, "m349": m349, "d349": d349, "m369": m369, "avisos": lista, "actividad_modulos": actividad_modulos, "bienes": bienes, "bienes_iva": bienes_iva, "errores_bienes": mal_bienes, "propuestas": propuestas,
            "retenciones": [(n, m, titulos) for n, m, titulos in (("111 (retenciones)", m111, ret.TITULOS_111), ("115 (alquiler)", m115, ret.TITULOS_115))
                            if m.lineas]}


def _otra_tabla(b, año, datos, crudos, bienes, cierres):
    """Cada bien lleva un solo porcentaje para toda su vida. Si este año la tabla de amortización es otra que la del anterior (presentado
    aquí: de la simplificada a la del Impuesto sobre Sociedades, o al revés), lo de antes se recalcularía con el máximo de ahora y lo
    deducido en total dejaría de ser el valor: se avisa con lo que llevaba cada bien a 31 de diciembre, para escribirlo."""
    if not cierres.get(año - 1):
        return []
    antes = leer(b.hoja(año - 1), año - 1)[3]
    ahora, antes = bool(datos["sociedad"] or datos["normal"]), bool(antes["sociedad"] or antes["normal"])
    if ahora == antes:
        return []
    fin, entonces = date(año - 1, 12, 31), {x["id"]: x for x in inversiones.leer(crudos, antes)[0]}
    cambian = [(x["nombre"], llevaba) for x in bienes
               if x["id"] in entonces and not (x["ya"] or x["escaso"] or x["pct_escrito"]) and x["desde"] <= fin
               and (llevaba := inversiones.acumulado(entonces[x["id"]], fin)) != inversiones.acumulado(x, fin)]
    if not cambian:
        return []
    nombres = {True: "la del Impuesto sobre Sociedades", False: "la simplificada"}
    return [("antes", f"Este año los bienes se amortizan con otra tabla ({nombres[ahora]}) que en {año - 1} ({nombres[antes]}), y lo de antes se "
                      f"está recalculando con la de ahora. Escribe en «Año», en «Ya amortizado» de cada uno, lo que llevaba el 31-12-{año - 1}: "
                      + "; ".join(f"{n}, {_eur(v)}" for n, v in cambian) + ".")]


def _del_año_anterior(b, año, hoja, datos, cierres, emision):
    """({dato: valor}, avisos) de lo que este año depende del anterior. Lo que en «Datos del año» está en blanco y se sabe, por lo que se
    presentó del año anterior, se toma de ahí (y se pone en `datos`); lo escrito manda siempre y, si no es lo presentado, se avisa.

    - El IVA a compensar: si se olvida, el primer 303 paga de más. Del último 303 presentado (el 4.º trimestre o, con el SII, diciembre):
      lo que quedó de periodos previos (87) más lo que dio a compensar ese (71 negativo); si se pidió su devolución, solo lo primero.
    - Con el IVA en declaración anual, la cuota de referencia de los pagos a cuenta (`iva_anual.referencia`).
    - El beneficio, que decide la rebaja de la casilla 13 del 130 y la 09 del 131 (art. 110.3.c del Reglamento del IRPF): el de la renta de aquel
      año (`renta.ganado`; en una comunidad de bienes, el de cada uno, el del 184), también en módulos. El del 130 del 4.º trimestre no lleva la
      factura que llegó tarde ni las existencias. Del año que se presentó con otro programa, el de su último 130, que es lo que consta; y si aquí falta lo
      de algún trimestre de los de antes, también: el 130 va sumando desde enero y lo lleva (`trimestre.lo_que_falta`).
    - En una sociedad, la cifra de negocios, que decide el tipo del impuesto: las ventas de aquí, si los cuatro trimestres se presentaron
      con el programa y el año anterior fue entero (el primero de la sociedad habría que elevarlo al año, art. 101 de la ley)."""
    solos, sale, crudos = {}, [], hoja.get("datos") or {}
    hechos, antes = cierres.get(año - 1, {}), b.hoja(año - 1).get("datos") or {}
    en_blanco = lambda c: not str(crudos.get(c) or "").strip()
    ultimo = (b.meses_303.get(año - 1, {}).get("12") or hechos.get(4) or {}).get("303") or {}
    if "46" in ultimo and not datos["sin_303"]:
        resto, negativo = round(ultimo.get("87", 0), 2), round(max(0, -ultimo.get("71", ultimo["46"])), 2)
        queda, pedida = round(resto + negativo, 2), bool(ultimo.get("73"))  # «a devolver»: se pidió la devolución
        if en_blanco("pendiente"):
            solos["pendiente"] = datos["pendiente"] = resto if pedida else queda
            if datos["pendiente"]:
                sale.append(("ojo", f"El IVA a compensar que venía de {año - 1} ({_eur(datos['pendiente'])}) sale del último 303 que se presentó de ese "
                                    f"año. Si no es así{'' if pedida or not negativo else ' (si pediste su devolución, por ejemplo)'}, escribe lo que "
                                    "quede en «Datos del año»; si no queda nada, un 0."))
        elif not any(abs(datos["pendiente"] - x) < 0.005 for x in ({resto} if pedida else {queda, resto})):
            devolucion = f" (o {_eur(resto)}, si pediste la devolución de ese periodo)" if negativo and not pedida else ""
            como = (f"pidiendo la devolución de {_eur(negativo)} y con {_eur(resto)} a compensar" if pedida and negativo
                    else f"con {_eur(resto if pedida else queda)} a compensar")
            sale.append(("antes", f"El último 303 de {año - 1} se presentó {como}{devolucion}, y en "
                                  f"«Datos del año» de {año} hay {_eur(datos['pendiente'])} como IVA a compensar que venía del año anterior: revísalo, "
                                  "porque de ahí sale lo que se paga en el primer 303."))
    elif "46" not in ultimo and en_blanco("pendiente") and not datos["sin_303"] and not cierres.get(año, {}).get(1) and año - 1 in AÑOS and b.hoja(año - 1)["version"]:
        # hecho aquí y sin marcar como presentado: no se resta (puede que falten facturas de entonces), pero que no se olvide
        p = mirar(b, año - 1, 4)
        ultimo = {} if p["datos"]["sin_303"] else p["meses_303"][-1][2] if p["meses_303"] else p["modelos"][3][0]
        queda = round(ultimo.get("87", 0) + (0 if ultimo.get("73") else max(0, -ultimo.get("71", 0))), 2)
        if queda > 0:
            sale.append(("antes", f"El {'303 de diciembre' if p['meses_303'] else '4.º trimestre'} de {año - 1} no consta como presentado. Con lo apuntado aquí "
                                  f"quedan {_eur(queda)} de IVA a compensar, que este año no se están restando: si ya se presentó, márcalo allí; si se "
                                  "presentó con otro programa, escribe lo que quedó en «Datos del año» (si no quedó nada, un 0)."))
    elif en_blanco("pendiente") and not datos["sin_303"] and (n := round(((cierres.get(año, {}).get(1) or {}).get("303") or {}).get("110", 0), 2)):
        solos["pendiente"] = datos["pendiente"] = n  # sin el año anterior aquí, lo dice el 303 del primer trimestre, presentado con otro programa
    if datos["anual"] and en_blanco("cuota_referencia") and inicio.empieza(año, datos):  # al empezar no hay pagos a cuenta (art. 163 duotricies.Dos de la Ley del IVA)
        solos["cuota_referencia"] = datos["cuota_referencia"] = 0
    elif datos["anual"] and (n := iva_anual.referencia(año, hechos, b.meses_303.get(año - 1, {}), inicio.primero(año - 1, datos["inicio"]))) is not None:
        n = max(0, n)
        if en_blanco("cuota_referencia"):
            solos["cuota_referencia"] = datos["cuota_referencia"] = n
            sale.append(("ojo", f"IVA en declaración anual: la cuota de referencia ({_eur(n)}) sale de sumar lo que dieron los 303 de {año - 1} que se presentaron (casilla 46), y cada "
                                f"pago a cuenta es la cuarta parte: {_eur(round(n / 4, 2))}. Compáralo con lo que enseñe la sede los cinco primeros días de abril: si allí es otro importe, "
                                "escribe aquí, en «Datos del año», ese por cuatro."))
        elif abs(n - (datos["cuota_referencia"] or 0)) > 1:
            sale.append(("ojo", f"IVA en declaración anual: la cuota de referencia escrita ({_eur(datos['cuota_referencia'] or 0)}) no es la suma de lo que dieron los 303 de {año - 1} que "
                                f"se presentaron ({_eur(n)}). Si es lo que enseña la sede, déjala así."))
    cuarto = hechos.get(4) or {}
    beneficio = cuarto.get("130", {}).get("03", cuarto.get("beneficio"))  # sin 130 que presentar, el que se guardó al dar el año por presentado
    de_aqui = cuarto and not cuarto.get("externo") and año - 1 in AÑOS
    if en_blanco("beneficio_anterior") and not datos["sociedad"] and antes.get("forma") not in ("sociedad", "atribucion"):
        from .renta import ganado
        from .trimestre import MINORACION

        # lo que se declaró en el último pago del año, si es de estimación directa: el de módulos no lo dice
        presentado, p = None if antes.get("metodo_irpf") == "modulos" else beneficio, mirar(b, año - 1, 4) if de_aqui else None
        if (beneficio := ganado(b, año - 1, p) if p else presentado) is not None:
            solos["beneficio_anterior"] = datos["beneficio_anterior"] = beneficio
            if (rebaja := next((q for hasta, q in MINORACION if beneficio <= hasta), 0)):
                cambio = ", con lo que ha cambiado después de presentar sus pagos a cuenta" if presentado is not None and abs(beneficio - presentado) > 0.005 else ""
                de = "de su renta, en «Año»" if p and not p["modelos"][3][1].falta else "del pago a cuenta de su 4.º trimestre"
                sale.append(("ojo", f"El beneficio de {año - 1} ({_eur(beneficio)}) sale {de}{cambio}: como no pasa de 12.000 €, cada pago de este año baja {rebaja} €. Si en la "
                                    "renta que se presentó es otro, escríbelo en «Datos del año»."))
    if datos["beneficio_anterior"] is None and not datos["atribucion"] and (baja := presentados.rebaja(cierres.get(año, {}))):
        from .trimestre import MINORACION

        # lo que dice otro 130 de este año: no se sabe lo que se ganó, pero sí de qué cantidad no pasó
        datos["beneficio_anterior"] = next((hasta for hasta, q in MINORACION if q == baja), None)
        sale.append(("ojo", f"Los 130 de este año que se presentaron con otro programa bajan {_eur(baja)} por lo que se ganó el año anterior (casilla 13): los de ahora, lo mismo."))
    if datos["beneficio_anterior"] is None and inicio.empieza(año, datos) and not datos["sociedad"] and not datos["atribucion"]:
        solos["beneficio_anterior"] = datos["beneficio_anterior"] = 0
        sale.append(("ojo", f"Como el negocio empezó el {fecha_escrita(datos['inicio'])}, el año pasado no ganaste nada con él, y cada pago a cuenta de la renta de este año baja 100 € "
                            "(art. 110.3.c del Reglamento del IRPF). Si el año pasado tuviste otro negocio, escribe lo que ganaste en «Datos del año»."))
    if datos["atribucion"] and (de_aqui or antes.get("metodo_irpf") != "modulos"):  # el de cada uno, del suyo
        suyos = {x["clave"]: x for x in datos["participes"] if x["beneficio_anterior"] is None}
        ganado, del_184 = {k: c["03"] for k, c in (cuarto.get("participes") or {}).items() if k in suyos and "03" in c}, False
        if de_aqui and suyos and antes.get("forma") == "atribucion" and (p := mirar(b, año - 1, 4)) and (p["actividad_modulos"] or not p["datos"]["modulos"]):
            if del_184 := not any(4 in m and m[4].falta for m in p["130s"].values()):  # si aquí falta lo de algún trimestre, el del 184 tampoco lo lleva
                ganado = {x["clave"]: x["suyo"] for x in atribucion.del_año(b, año - 1, p)["socios"] if x["clave"] in suyos}
        for k, n in ganado.items():
            suyos[k]["beneficio_anterior"] = n
        if ganado:
            solos["participes"] = ganado
            sale.append(("ojo", f"Lo que ganó cada uno en {año - 1} ({'; '.join(f'{atribucion.llamarlo(suyos[k])}, {_eur(n)}' for k, n in ganado.items())}) sale "
                                f"{'de lo que le toca en el 184 de ese año, en «Año»' if del_184 else 'del pago a cuenta de su 4.º trimestre'}: a quien no pasa de 12.000 €, cada pago "
                                "de este año le baja entre 25 y 100 €. Si tiene otros negocios o en la renta salió otro, escríbelo en «Quiénes la forman»."))
    if datos["sociedad"] and en_blanco("incn_anterior") and antes.get("forma") == "sociedad" and set(hechos) == {1, 2, 3, 4} \
            and not any(c.get("externo") for c in hechos.values()) and not (datos["constitucion"] and datos["constitucion"].year >= año - 1):
        ventas = negocios(inversiones.con_lo_vendido(b, emision.ingresos(año - 1) + leer(b.hoja(año - 1), año - 1)[0]))
        solos["incn_anterior"] = datos["incn_anterior"] = ventas
        sale.append(("ojo", f"La cifra de negocios de {año - 1} ({_eur(ventas)}), que decide el tipo del Impuesto sobre Sociedades, sale de los ingresos "
                            "apuntados aquí ese año. Si fue otra, escríbela en «Datos del año»."))
    return solos, sale


def _empieza_como(b, año, hoja, datos):
    """El aviso de un año que empieza con lo del anterior (`empezar.desde`): dice qué se ha dado por igual. Si alguien ya ha cambiado
    algún dato, los ha mirado: no hace falta."""
    from .apuntes import METODOS_IRPF, REGIMENES_IVA

    crudos, antes, n = hoja["datos"], empezar.desde(b.hoja(año - 1), año - 1)["datos"], len(hoja["tratos"])
    if any((crudos.get(c) or "") != (antes.get(c) or "") for c in (*empezar.DATOS, "sii")):
        return ""
    cosas = [x for x in ("es una sociedad" if datos["sociedad"] else "es una comunidad de bienes o una sociedad civil" if datos["atribucion"] else "",
                         f"epígrafe {crudos['epigrafe']}" if crudos.get("epigrafe") else "",
                         f"régimen de IVA «{REGIMENES_IVA.get(crudos.get('regimen_iva') or '', '')}»",
                         "" if datos["sociedad"] else f"IRPF en «{METODOS_IRPF.get(crudos.get('metodo_irpf') or '', '')}»",
                         {"retencion": "sin presentar el 130 (porque el año anterior llevó retención el 70 % o más)",
                          "aeat": "con el 130 calculado y cobrado por Hacienda"}.get(datos["pagos_130"], ""),
                         f"el tipo de gasto de {n} proveedor{'es' if n > 1 else ''}" if n else "") if x]
    return (f"{año} empieza con los datos de {hoja['heredada']}: {', '.join(cosas[:-1])}{' y ' if cosas[:-1] else ''}{cosas[-1]}. Mira en «Datos del "
            "año» que sigan igual y cambia lo que no.")


def forma_de_antes(b, año, datos):
    """Los datos de cada año se escriben aparte y la forma no se hereda: si el año anterior era de una sociedad y este no lo dice, se
    llevaría como el de un autónomo (130, sin Impuesto sobre Sociedades, el resultado al capital del titular) sin que nadie lo viera."""
    if datos.get("sociedad") or datos.get("atribucion") or (b.hoja(año - 1).get("datos") or {}).get("forma") != "sociedad":
        return []
    return [("antes", f"En «Datos del año» de {año - 1} el negocio es una sociedad y en los de {año} no: {año} se está llevando como el de un "
                      "autónomo (con el 130, sin el Impuesto sobre Sociedades y con el resultado al capital del titular). Los datos de cada año "
                      f"se escriben aparte: si sigue siendo una sociedad, pon en los de {año} la forma, el capital y la fecha de constitución.")]


def _solo_alquila(datos, gastos):
    """Alquilar inmuebles sin nadie contratado para llevarlo no es una actividad económica: ni 130 ni renta de actividades."""
    if datos["sociedad"] or datos["modulos"] or actividad(datos["epigrafe"], datos["actividad"])[0] != "A01" or any(x["concepto"] == "G04" for x in gastos):
        return []
    return [("antes", "Alquiler de inmuebles: para el IRPF solo es una actividad económica si hay una persona contratada a jornada completa para llevarlo (art. 27.2 "
                      "de la Ley del IRPF), y aquí no hay ningún sueldo. Si no la hay, no se presenta el 130"
                      + (" de nadie, y en el 184 va como capital inmobiliario, que aquí no se prepara." if datos["atribucion"] else
                         ", y en la renta va como capital inmobiliario, que aquí no se calcula.") + " El IVA, las retenciones y el 347 valen igual.")]


def _avisos_metodo(datos, ingresos, t):
    """La modalidad de la estimación directa (arts. 28 a 30 del Reglamento del IRPF)."""
    if datos["sociedad"] or datos["modulos"]:
        return []
    if datos["normal"]:
        if datos["actividad"] in ("", "A03") and t == 4:  # empresarial: contabilidad según el Código de Comercio (art. 68.2 del Reglamento)
            return [("ojo", "Estimación directa normal de una actividad empresarial: hay que llevar la contabilidad según el Código de Comercio "
                            "(libro diario, de inventarios y cuentas anuales), la de «Contabilidad». Si es profesional, bastan los libros registro.")]
        return []
    ventas = negocios(ingresos)
    if ventas > 600_000:
        return [("ojo", f"Este año la cifra de negocios pasa de 600.000 € ({_eur(ventas)}): el año que viene no se puede estar en la estimación "
                        "directa simplificada (art. 28.1 del Reglamento del IRPF). Cámbialo a la normal en «Datos del año» del año que viene.")]
    return []


def _modelo_369(año, t, ingresos, antes=()):
    """El 369 del trimestre como los demás modelos (casillas «clase|país|tipo» y «corrige|país|año|trimestre» con la cuota y sus líneas).
    `toca`: si hay que presentarlo, que sin ventas también (`antes`: los ingresos del año anterior). `a_mano`: si hay ventas escritas a mano, de las
    que no se sabe el país ni su IVA."""
    from .trimestre import Modelo

    m, r = Modelo(), ventanilla.modelo_369(t, ingresos)
    for (c, p, tipo), f in r["filas"].items():
        for x in f["lineas"]:
            m.sumar(f"{c}|{p}|{tipo:g}", x, x["iva_oss"])
    for (p, a, q), f in r["correcciones"].items():
        for x in f["lineas"]:
            m.sumar(f"corrige|{p}|{a}|{q}", x, x["iva_oss"])
    m["total"] = r["total"]
    m.filas, m.correcciones, m.resultado = r["filas"], r["correcciones"], r
    m.a_mano = any(x["t"] == t and x.get("oss") == ventanilla.A_MANO for x in ingresos)
    m.toca = bool(m.filas or m.correcciones or m.a_mano) or ventanilla.sin_actividad(t, ingresos, antes)
    return m


def titulos_369(m):
    return [*ventanilla.titulos(m.resultado), ("total", "Total del IVA de otros países a ingresar")]


def _abonos_ue(b, año, facturas, gastos):
    """A cada abono de una compra a la UE le pone en «rectifica» el mes en que se declaró la factura que corrige, para el 349: la de ese
    mismo proveedor cuyo número está en el texto del abono. Si no está o las que nombra son de varios periodos, se queda sin decir."""
    abonos = [x for x in gastos if x.get("clave") == "09" and x["base"] < 0 and x.get("id") and not x.get("sin_factura")]
    if not abonos:
        return
    textos = b.textos([*{x["id"] for x in abonos}])
    for x in abonos:
        texto = textos.get(x["id"], "").upper()
        palabras = {solo_codigo(p) for p in texto.split()}
        cuando = set()
        for f in facturas:
            d = f["datos"]
            numero = str(d.get("numero_factura") or "").strip().upper()
            if f["id"] == x["id"] or f["estado"] not in ("sola", "aprobada") or solo_codigo_nif(d["nif_emisor"]) != x["nif"] or (d["total"] or 0) <= 0 \
                    or not d["fecha"] or d["fecha"] > x["fecha"] or len(solo_codigo(numero)) < 4:
                continue
            if solo_codigo(numero) in palabras or re.search(rf"(?<![A-Z0-9]){re.escape(numero)}(?![A-Z0-9])", texto):
                a = int(d["fecha"][:4])
                lineas = gastos if a == año else mirar(b, a, 4)["gastos"] if a in AÑOS and a < año else ()
                cuando |= {f"{a}-{ue.mes_de(y):02d}" for y in lineas if y.get("id") == f["id"] and y.get("clave") == "09"}
        if len(cuando) == 1:
            x["rectifica"] = cuando.pop()


def _vendido_antes(emision, año, t):
    """Lo vendido a la UE en los cuatro trimestres anteriores, para el límite de 50.000 € (solo sale de lo emitido)."""
    de_antes, de_este = emision.ingresos(año - 1), emision.ingresos(año)
    return [modelo_349(q, de_este, [])["vendido"] for q in range(1, t)] + [modelo_349(q, de_antes, [])["vendido"] for q in range(t, 5)]


def _agrupar(omitidas):
    """{(año, periodo, si se presentó): [«Conservas Lda, FT 7 (100,00 €)»]} de lo que no iba en un 349 ya presentado."""
    sale = {}
    for p, hubo, quien, x in omitidas:
        sale.setdefault((p["año"], p["periodo"], hubo), []).append(f"{x.get('nombre') or quien[2:]}, {x.get('numero') or 'sin número'} ({_eur(x['base'])})")
    return sale


def dichos_349(faltan, cierres):
    """[(año, trimestre, texto)] de lo que tenía que haber ido en los 349 ya presentados (`intracomunitarias.Historial.faltan`): uno por periodo."""
    sale = []
    for (de, per, hubo), suyas in _agrupar(faltan).items():
        cual, q = f"{'el del ' if per.endswith('T') else 'el de '}{ue.periodo_escrito(de, per).removeprefix('el ')}", trimestre_de(per)
        donde = f": en el {q}T de {de}, en «Corregir lo presentado»" if q in cierres.get(de, {}) else " en la web de Hacienda"  # el de un mes de un trimestre sin cerrar
        sale.append((de, q, f"Modelo 349: en {cual}, ya presentado, no iba {'; '.join(suyas)}. Si no se declaró, se presenta una complementaria de aquel periodo, solo con "
                            f"eso{donde}." if hubo else
                            f"Modelo 349: {cual} no se presentó, y ahora hay algo que va en él: {'; '.join(suyas)}. Se presenta fuera de plazo{donde}."))
    return sale


def _lineas_de_cada_año(b, año, ingresos, gastos):
    def lineas(a):
        if a == año:
            return ingresos, gastos
        p = mirar(b, a, 4) if a in AÑOS and a < año else None
        return (p["ingresos"], p["gastos"]) if p else ((), ())
    return lineas


def _historial_349(b, año, ingresos, gastos, tardios, con_tardias):
    """Lo que se guardó de los 349 al darlos por presentados, y los periodos en que no lo hubo; None si no hay nada que mirar. `tardios`: lo de este año que
    llegó con sus cuatro trimestres presentados; `con_tardias`: los años de antes de los que ha llegado así alguna compra de las que van en el 349."""
    fotos, sin, cerrado, sus_lineas = [], [], 0, _lineas_de_cada_año(b, año, ingresos, gastos)
    for a, c in b.cierres.items():
        for q, x in c.items():
            if a <= año:
                fotos, cerrado = fotos + [f for f in x.get("349", ()) if not f.get("de_antes")], max(cerrado, a * 12 + 3 * q)
                sin += [f for f in x.get("349", ()) if f.get("de_antes")]
    for a, marcas in b.otros_presentados.items():
        for c, x in marcas.items():
            if a <= año and c.startswith("349 "):
                cerrado = max(cerrado, a * 12 + int(c[4:]))
                if isinstance(x, dict) and not any((f["año"], f["periodo"]) == (a, x["349"]["periodo"]) for f in fotos):
                    fotos.append(x["349"])
    for a in {año, *con_tardias} & {*b.cierres}:
        for q, x in b.cierres[a].items():
            if not x.get("externo"):  # de lo presentado con otro programa no se sabe
                sin += ue.sin_349(a, q, fotos + sin, "349" not in x)

    def lineas(a):  # con lo que llegó con su año presentado, en el trimestre de su fecha: tenía que haber ido en él
        de_ventas, de_compras = sus_lineas(a)
        tarde = tardios if a == año else mirar(b, a, 4)["tardios"] if a in con_tardias else ()
        return de_ventas, [*de_compras, *(x | {"t": trimestre(x["fecha"])} for x in tarde if x.get("clave") == "09")]
    return ue.Historial(fotos, cerrado, lineas, sin) if fotos or sin else None


def _fotos_349(b, año, t, p):
    """Lo que dicen los 349 de ese trimestre, para guardarlo al presentarlo; el del mes que ya se marcó aparte, como era entonces."""
    marcas, sale = b.otros_presentados.get(año, {}), []
    for per, _, _, m in p["d349"]:
        ya = marcas.get(f"349 {per}")
        sale.append(ya["349"] if isinstance(ya, dict) else ue.foto(año, per, m))
    return sale


def _declarado_349(b, emision, año, ingresos, gastos):
    """Lo que se había declarado en un 349 de antes, para rectificarlo (`modelo_349`)."""
    lineas = _lineas_de_cada_año(b, año, ingresos, gastos)

    def declarado(quien, de, desde):
        a, mes = de
        q, suyas = (mes - 1) // 3 + 1, lineas(a)
        periodo, meses, _ = next(x for x in periodos_349(q, *suyas, _vendido_antes(emision, a, q)) if mes in x[1])
        m = modelo_349(q, *suyas, meses)
        if quien not in m.operadores:
            return None
        base = m[quien]
        for otro in range(a, año + 1):  # lo que ya se rectificó de aquel periodo en los de después
            for t in (1, 2, 3, 4):
                for k, x in ue.operaciones(t, *lineas(otro)):
                    r, suyo = ue.rectificada(x), (otro, ue.mes_de(x))
                    if r and r[0] == a and r[1] in meses and suyo < (año, desde) and not (otro == a and suyo[1] in meses) and ue.quien_es(k, x) == quien:
                        base = round(base + x["base"], 2)
        return periodo, base

    return declarado


def _nombre_349(periodo, meses, marca):
    if periodo.endswith("T"):
        return f"el del {periodo[0]}.{'er' if periodo[0] in '13' else 'º'} trimestre"
    return f"el de {_meses_349(meses, marca)}"


def _meses_349(meses, marca):
    from .honorarios import MESES

    return f"{MESES[meses[1] - 1]} con {MESES[meses[0] - 1]} (marca X)" if marca else MESES[meses[0] - 1]


def _sin_prorrata(datos, ingresos, gastos, t):
    """Ventas exentas sin derecho a deducir y se deduce todo: puede tocar la prorrata."""
    if datos["sin_303"] or datos["simplificado"] or datos["modulos"]:
        return []
    total, con = prorratas.operaciones([x for x in ingresos if x["t"] <= t])
    if total - con < 0.005 or not any(x["deducible"] for x in gastos if x["t"] <= t):
        return []
    pct = prorratas.porcentaje(total, con)  # None si lo devuelto pasa de lo vendido
    return [("ojo", f"Hay {_eur(round(total - con, 2))} de ventas o ingresos exentos sin derecho a deducir (o escritos al 0 %) y se deduce todo el IVA de "
                    f"las compras. Si son de la actividad y no algo accesorio, toca la prorrata (arts. 102 a 106 de la Ley del IVA)" +
                    (f": con lo de este año se deduciría el {pct} %" if pct is not None else "") + ". Se elige en «Datos del año»." +
                    (" Si todo lo que haces está exento, elige en «Régimen de IVA» el de sin IVA: no se presenta el 303." if not con else ""))]


def _avisos_sin_303(datos, ingresos, t):
    """Quien solo hace operaciones exentas (sanidad, enseñanza, seguros…) y quien está en el régimen de la agricultura, la ganadería y la pesca: no
    presentan el 303 ni el 390 (art. 71 del Reglamento del IVA; art. 129 de la Ley), y el IVA que pagan es un gasto más."""
    mios, a = [x for x in ingresos if x["t"] <= t], []
    if datos["agricola"]:
        a.append(("ojo", "Régimen de la agricultura, la ganadería y la pesca: no se presenta el 303 ni el 390. La compensación que cobras (el 12 % o el 10,5 %) cuenta "
                         "como ingreso, y el IVA que pagas, como gasto."))
        a.append(("ojo", "Régimen de la agricultura: aquí tu renta va en estimación directa (con el 130). Si es porque has renunciado a los módulos de la renta o al régimen "
                         "simplificado del IVA, no puedes estar en él: el IVA te toca en el general (art. 124.Dos de la Ley del IVA). Y si tu renta va por los módulos del campo, "
                         "lo que se presenta es el 131 agrario, que aquí no se hace."))
    else:
        a.append(("ojo", "Todo lo que haces está exento de IVA: no se presenta el 303 ni el 390 (art. 71 del Reglamento del IVA), y el IVA que pagas en tus compras no se "
                         "deduce: cuenta como gasto."))
        con_iva = [x for x in mios if x["cuota"]]
        if con_iva:
            a.append(("antes", f"Hay ventas con IVA ({_eur(sum(x['base'] for x in con_iva))} de base) y en «Datos del año» pone que todo está exento: con una sola que lo lleve hay "
                               "que presentar el 303, y se deduce solo una parte del IVA de las compras (prorrata). Si es así, cambia el régimen de IVA al general y elige "
                               "la prorrata."))
        elif fuera := sorted({x["numero"] or x["nombre"] for x in mios if x.get("causa") in ("E2", "E3", "E4", "E5", "N2", "S2") or x.get("oss")}):
            a.append(("antes", f"Hay ventas sin IVA por ser a otro país o porque lo declara el cliente ({_lista(fuera)}), y no por estar exentas aquí: con ellas "
                               "sí hay que presentar el 303. Cambia el régimen de IVA al general en «Datos del año»."))
    return a


def _avisos_130(b, año, t, datos, ingresos, hecho, cierres, emision):
    """Si toca o no presentar el 130 (`pagos_130`), y lo de las actividades del campo, que lo pagan por lo que cobran."""
    if datos["sociedad"] or datos["modulos"]:
        return []
    de_antes = cierres.get(año - 1, {})
    vendido = inversiones.con_lo_vendido(b, emision.ingresos(año - 1) + leer(b.hoja(año - 1), año - 1)[0]) if pagos_130.por_retencion(datos) else []
    a = pagos_130.avisos(año, t, datos, ingresos, hecho, pagos_130.del_año_anterior(datos, vendido, de_antes, inicio.primero(año - 1, datos["inicio"])))
    if pagos_130.agraria(datos) and t == inicio.abierto(hecho, datos):
        a.append(("ojo", "Actividad agrícola, ganadera, forestal o pesquera: el 130 es el 2 % de lo que se cobra en el trimestre, no el 20 % de lo que se gana (apartado II del "
                         "modelo). Las subvenciones de capital y las indemnizaciones no cuentan: si has apuntado alguna en «Ingresos», dilo en «Por qué no lleva IVA»."))
        if not datos["sin_303"]:
            a.append(("revisa", "En el IVA, una actividad del campo va normalmente en su régimen especial (sin 303 y cobrando una compensación del 12 % o el 10,5 %), si no se ha "
                                "renunciado a él. Aquí está puesto el general: compruébalo, y cámbialo en «Datos del año» si no es así."))
    return a


def _avisos_2027(año, t, datos):
    """Lo que cambia con el Real Decreto-ley 43/2026: el 130 de 2027 y la reducción de módulos de 2026 (el IVA en declaración anual, en `iva_anual`)."""
    from .trimestre import RDL_43_2026, porcentaje_130

    a = []
    if not RDL_43_2026:
        return a
    if año >= 2027 and not datos["modulos"] and not datos["sociedad"]:
        que, cifra = datos["pagos_130"], datos["cifra_negocios"]
        tope = {"exento": 85000, "aeat": 250000}.get(que)
        if tope and cifra is not None and cifra >= tope:
            a.append(("antes", f"130: lo que pone en «Datos del año» ({'que no te toca' if que == 'exento' else 'que lo calcula Hacienda'}) solo vale si la cifra "
                      f"de negocios del último año declarado fue de menos de {_eur(tope)}, y ahí pone {_eur(cifra)}. Corrige una de las dos cosas."))
        elif que == "exento":
            a.append(("ojo", "130: has dicho que no estás obligado a los pagos fraccionados (cifra de negocios de menos de 85.000 € el último año "
                      "declarado y una renta a devolver de al menos lo pagado en el 130). No se presenta (Real Decreto-ley 43/2026)."))
        elif que == "aeat":
            a.append(("ojo", "130: Hacienda calcula los pagos fraccionados (el 25 % del rendimiento del año de referencia por tu tipo medio) y los "
                      "cobra domiciliados. No se presenta el 130; lo que te cobre, escríbelo en «Renta» al acabar el año. Hay que haberlo pedido en la "
                      + ("declaración censal (modelo 036), que para 2027 se presenta en marzo." if año == 2027 else
                         "declaración censal (modelo 036), en diciembre del año anterior.")))
        # el último declarado al hacer el primer pago del año es el de hace dos: sin negocio entonces, es el 19 % sin más (art. 101.11.a de la Ley del IRPF)
        elif cifra is None and que in ("", "toca") and not pagos_130.agraria(datos) and not (datos["inicio"] and datos["inicio"].year > año - 2):
            a.append(("ojo", f"130 de {año}: se paga el {porcentaje_130(año)} % porque falta la cifra de negocios del último año declarado en la renta "
                      "(en «Datos del año»); con 250.000 € o más, sería el 20 % (Real Decreto-ley 43/2026)."))
    if (año, t) == (2026, 4) and datos["modulos"]:
        a.append(("ojo", "Módulos: en el 4.º trimestre de 2026 la reducción general es del 10 % y no del 5 % (Real Decreto-ley 43/2026)."))
    return a


def _del_banco(cargos, lineas_a_mano, lineas_del_banco):
    """Lo que el extracto dice de este trimestre, con los gastos sin factura escritos a mano y los que salen de él."""
    a, hay = [], {c["gasto"] for c in cargos if c["estado"] == "no_lleva"}
    a_mano, del_banco = ({x["concepto"] for x in l} for l in (lineas_a_mano, lineas_del_banco))
    for c in sorted(a_mano & del_banco):
        mias, suyas = ([x for x in l if x["concepto"] == c] for l in (lineas_a_mano, lineas_del_banco))
        escrito, pagado = (sum(x["gasto"] for x in l) for l in (mias, suyas))
        # el mismo gasto: lo mismo en el mismo mes, o en una línea lo de todo el trimestre. La cuota de autónomo de un mes es una sola, aunque no se escriba al céntimo
        if abs(escrito - pagado) < .01 or any((c in ("G45", "G46") or abs(x["gasto"] - y["gasto"]) < .01) and x["fecha"][:7] == y["fecha"][:7] for x in mias for y in suyas):
            a.append(("antes", f"«{GASTOS[c]}» está escrito a mano y también viene del banco: comprueba que no cuente dos veces."))
        else:
            a.append(("ojo", f"«{GASTOS[c]}» está escrito a mano ({_eur(escrito)}) y también viene del banco ({_eur(pagado)}): cuentan los dos, que no son del mismo importe."))
    # lo que alguien dijo que era un gasto antes de que el programa lo mirara (`Banco.no_lleva`) sigue contando, y lo cambia quien lo dijo
    if mal := [c for c in cargos if c["estado"] == "no_lleva" and c["gasto"][:1] == "G" and es_impuesto(c["texto"])]:
        cuales = list(dict.fromkeys(es_impuesto(c["texto"]) for c in mal))
        a.append(("antes", f"En «Banco» se dijo que {'un pago a Hacienda es un gasto' if len(mal) == 1 else 'unos pagos a Hacienda son gastos'} del negocio "
                  f"({'modelo' if len(cuales) == 1 else 'modelos'} {', '.join(cuales)}; {_eur(sum(c['importe'] for c in mal))}), y no lo {'es' if len(mal) == 1 else 'son'}: el IVA, el IRPF y las "
                  "retenciones que se pagan no se descuentan, y así sale menos beneficio del que hay. Deshazlo allí y di que son impuestos."))
    if puede := [c["importe"] for c in cargos if c["estado"] == "no_lleva" and c["gasto"][:1] == "G" and parece(c["texto"]) == "impuestos" and not es_impuesto(c["texto"])]:
        a.append(("ojo", f"En «Banco», {'un pago a Hacienda cuenta' if len(puede) == 1 else f'{len(puede)} pagos a Hacienda cuentan'} como gasto del negocio ({_eur(sum(puede))}). Una tasa o "
                  "un tributo del local sí lo son; el IVA, el IRPF, las retenciones y los recargos, no: si es eso, deshazlo allí y di que son impuestos."))
    if hay & {"nomina", "seguros"} and not a_mano & {"G04", "G05"}:
        a.append(("antes", "En el banco hay nóminas o seguros sociales y aquí no hay ningún sueldo. Escribe el bruto y la Seguridad Social de la empresa, "
                  "que están en el resumen de nóminas: lo que sale del banco es otra cantidad."))
    if "prestamo" in hay and "G23" not in a_mano | del_banco:
        a.append(("ojo", "En el banco hay cuotas de un préstamo. Solo son gasto los intereses: si es del negocio, escríbelos en «Gastos sin factura»."))
    sin = [c["importe"] for c in cargos if c["estado"] == "mirar"]
    if sin:
        a.append(("ojo", f"En el banco hay cargos de este trimestre sin explicar ({len(sin)}, {_eur(sum(sin))}): puede faltar alguna factura."))
    return a


def _de_otro_trimestre(entradas, t, ingresos, antes):
    """Cuánto de esas entradas cobra facturas que no son del trimestre `t`, que ya están apuntadas en el suyo. De las emitidas aquí se sabe («cobra»); de las escritas a mano
    (`antes`: las del año anterior), si es lo mismo y el banco nombra su número, o al cliente y no hay en este trimestre otra suya por lo mismo."""
    def por_factura(lineas):  # una factura con varios tipos de IVA va en varias líneas
        sale = {}
        for x in lineas:
            if not x.get("emitida"):
                k = (x["numero"], x["nombre"], x["fecha"])
                sale[k] = round(sale.get(k, 0) + x["base"] + x["cuota"] + (x.get("recargo") or 0) - (x.get("retencion") or 0), 2)
        return sale

    numeros, suma = {x["numero"] for x in ingresos if x["t"] == t}, 0
    de_este, otras = por_factura(x for x in ingresos if x["t"] == t), por_factura((*(x for x in ingresos if x["t"] != t), *antes))
    for e in entradas:
        if e.get("cobra"):
            suma += sum(n for i, n in e["cobra"].items() if i not in numeros)
            continue
        texto = palabras(e.get("texto", ""))
        iguales = [k for k, n in otras.items() if abs(n - e["importe"]) < .01]
        es = [k for k in iguales if sale_el_numero(k[0], texto)] or [
            k for k in iguales if nombrado(k[1], texto) and not any(abs(n - e["importe"]) < .01 and nombrado(o[1], texto) for o, n in de_este.items())]
        if es:
            suma += otras.pop(es[0])
    return round(suma, 2)


def _sin_enviar(emision, año, t, presentado):
    """Aviso de lo emitido que no se ha mandado a la AEAT. Solo es cosa del trimestre de esas facturas: un tique de enero impedía presentar el 4.º del año anterior."""
    if not (registros := emision.pendientes()):
        return []
    n, suyas = len(registros), {r["numserie"] for r in registros}  # la que se emite y se anula lleva dos
    cuando = {f["numserie"]: f.get("fecha_operacion") or f["fecha"] for f in emision.todas()}
    aqui = any(d[:4] == str(año) and trimestre(d) == t for i in suyas if (d := cuando.get(i)))
    if presentado and not aqui:
        return []
    que = "Hay un registro de facturas emitidas sin enviar a la AEAT" if n == 1 else f"Hay {n} registros de facturas emitidas sin enviar a la AEAT{de_cuantas(n, len(suyas))}"
    return [("antes" if aqui else "ojo", f"{que}: con VERI*FACTU se envían en cuanto se emiten."
             + ("" if aqui else f" {'No es' if n == 1 else 'No son'} de este trimestre: no {'impide' if n == 1 else 'impiden'} presentarlo."))]


def de_cuantas(registros, facturas):
    return "" if registros == facturas else ", de una factura" if facturas == 1 else f", de {facturas} facturas"


def _entradas(entradas, año, t, ingresos, cargos=(), antes=()):
    """Lo que entra en el banco frente a los ingresos apuntados. Solo si el extracto cubre el trimestre entero, que se ve por todos sus movimientos."""
    desde, hasta = f"{año}-{3 * t - 2:02d}-01", date(año + t // 4, 3 * t % 12 + 1, 1).isoformat()
    del_t = [x for x in entradas if desde <= x["fecha"] < hasta]
    a, dias = [], [x["fecha"] for x in (*entradas, *cargos) if desde <= x["fecha"] < hasta]
    if not del_t or min(dias) > f"{año}-{3 * t - 2:02d}-07" or max(dias) < f"{año}-{3 * t:02d}-24":
        return a
    ventas, suyas = [x for x in del_t if x["clase"] in ("venta", "cliente")], {x["numero"] for x in ingresos if x["t"] == t}
    banco = round(sum(x["importe"] for x in ventas) - _de_otro_trimestre(ventas, t, ingresos, antes)  # y lo que se cobró de estas y el banco ha devuelto
                  - sum(x["importe"] for x in cargos if x.get("gasto") == RECIBO_CLIENTE and desde <= x["fecha"] < hasta and (not x.get("recibo") or x["recibo"] in suyas)), 2)
    apuntado = round(sum(x["base"] + x["cuota"] + (x.get("recargo") or 0) + (x.get("iva_oss") or 0) for x in ingresos if x["t"] == t), 2)
    # con la factura se cobran también los suplidos, que no son ingreso
    suplidos = {x["numero"]: x["cobrar"]["debe"] - x["cobrar"]["precio"] for x in ingresos if x["t"] == t and x.get("cobrar")}
    apuntado = round(apuntado + sum(max(0, n) for n in suplidos.values()), 2)
    if banco > apuntado * 1.01 + 1:
        a.append(("antes", f"Al banco han entrado {_eur(banco)} de ventas y cobros a clientes este trimestre, y los ingresos apuntados suman {_eur(apuntado)} "
                  "con IVA. Si falta algún ingreso, apúntalo: el banco informa a Hacienda de los cobros con tarjeta (modelo 170). Y si alguno cobra una factura de otro "
                  "trimestre, dilo en «Banco»."))
    sin = [x["importe"] for x in del_t if not x["clase"]]
    if sin:
        a.append(("ojo", f"En el banco hay entradas de dinero de este trimestre sin decir qué son ({len(sin)}, {_eur(sum(sin))}): míralas en «Banco»."))
    return a


def _con_cobros(b, filas):
    """«Cobros y pagos» con lo que se sabe cobrado (`cobros`) de las emitidas que no tienen nada escrito, para ponerlo de una vez. No de las
    de un trimestre (o un mes) ya presentado: se declararon como cobradas el día de la factura, y con otra fecha su IVA se declararía dos veces."""
    if not any(x["venta"] and not x["valor"] for x in filas):
        return filas
    from .cobros import para_caja

    sabido, cierres, meses = para_caja(b), b.cierres, b.meses_303
    for x in filas:
        año, mes = int(x["fecha"][:4]), int(x["fecha"][5:7])
        if x["venta"] and not x["valor"] and (mes - 1) // 3 + 1 not in cierres.get(año, {}) and f"{mes:02d}" not in meses.get(año, {}):
            x["cobrado"] = sabido.get(x["clave"].removeprefix("emitida:"), "")
    return filas


def _llano(aviso):
    from .niveles import aviso as llano

    return llano(aviso)


def _tipo_de_siempre(b, hoja, año, t):
    """El IVA con que empieza una línea de «Ingresos»: el de la última escrita ese año o, si no hay ninguna, el de lo que se emite (`Emision.tipo_de_siempre`)."""
    escritas = [r["tipo"] for q in range(t, 0, -1) for r in reversed(hoja["ingresos"].get(str(q), [])) if r.get("tipo")]
    return escritas[0] if escritas else Emision(b).tipo_de_siempre(hoy=date(año, 12, 31)).partition(":")[0]


def _nombre_llano(modelo):
    from .niveles import MODELOS

    return MODELOS.get(modelo, "")


def _frase_390():
    from .niveles import frase

    return frase("390", {}, 0)


def _segun_su_justificante(c, modelo, x):
    """Lo que cambia en la tarjeta de un modelo que se presentó con otro programa: sale lo que se presentó, que es lo que la persona conoce, y se dice lo que saldría con lo de aquí."""
    n = rectificar.salio(c, f"130:{x['quien']}" if x.get("quien") else modelo)
    if n is None:
        return {"nota": "No está su justificante, y no se sabe cuánto se presentó: esto es lo que sale con lo que hay aquí."}
    aqui = x["resultado"]
    saldria = presentados.como_salio(modelo, aqui, x.get("devuelve"))
    dice = " Con lo que hay aquí sale lo mismo." if abs(aqui - n) <= presentados.CASI else f" Con lo que hay aquí {'saldrían ' + saldria if saldria[0].isdigit() else 'no saldría nada que pagar'}."
    suyo = {"devuelve": bool(c["303"].get("73")), "saldo": 0 if c["303"].get("73") else rectificar.a_favor(c["303"])} if modelo == "303" and x.get("cierra") else {}
    return {"resultado": n, "frase": "", "nota": presentados.DE_JUSTIFICANTE + dice} | suyo


@quieta
def ver(b, año, t):
    """Lo que enseña la pantalla."""
    from .anual import IMPORTANTES_390, TITULOS_390
    from .importar import tipo_que_parece
    from .resumen import SIN_INGRESOS
    from .terceros import PROVINCIAS
    from .trimestre import RDL_43_2026

    p = preparar(b, año, t)
    hoja, (iva, irpf) = p["hoja"], p["modelos"][-1]
    mod = p["actividad_modulos"]
    m390 = _el_390(p, año) if t == 4 and con_fichero_390(p["datos"]) else None  # vence con el 4.º trimestre
    proveedores, sueltas, tratos = {}, [], dict(hoja["tratos"])
    for x in p["facturas"]:
        d = x["datos"]
        if x["estado"] in ("sola", "aprobada") and d["fecha"][:4] == str(año):
            quien, numero = proveedor(d), solo_codigo(d["numero_factura"])
            # `sin_iva`: alguna factura suya llega sin IVA; `fuera`: no es de aquí ni de la UE (o no lo dice): se puede poner su país; `propio`: ese
            # IVA lo declara el negocio sin que nadie diga nada (de la UE, o lo pone la factura); `mirar`: puede que le toque, y no se sabe
            y = proveedores.setdefault(quien, {"nif": quien, "nombre": d["emisor"], "sin_iva": False, "fuera": False, "propio": False, "mirar": False,
                                             # los aranceles y lo de un recibo a un agricultor, mientras no se diga otra cosa, son compra de mercancía
                                             **({"concepto": "G01"} if x.get("dua") or x.get("recibo") else {})})
            if not (tratos.get(quien) or {}).get("concepto") and (d.get("retencion") or "parece" not in y):  # sin decir: lo que parece, para proponerlo
                y["parece"] = tipo_que_parece(d) or y.get("parece", "")
            if not x.get("dua") and not d.get("tique") and any(not l["tipo"] and not l["cuota"] for l in d["iva"] or [{"tipo": 0, "cuota": 0}]):
                fuera = isp.de_fuera_de_la_ue(solo_codigo_nif(d["nif_emisor"]))
                de_la_ue = nif_extranjero(d["nif_emisor"]) and not nif_valido(d["nif_emisor"])
                y["sin_iva"], y["fuera"], y["propio"] = True, y["fuera"] or fuera, y["propio"] or bool(de_la_ue or x.get("isp"))
                y["mirar"] |= fuera and (tratos.get(quien) or {}).get("concepto") not in isp.SIN_IVA_SIEMPRE
            sueltas.append({"clave": f"{quien}|{numero}", "texto": f"{d['emisor']}, {d['numero_factura']}"})
            if quien.startswith("@") and f"|{numero}" in tratos:  # lo de una factura sin NIF se guardaba antes solo con su número
                tratos.setdefault(f"{quien}|{numero}", tratos.pop(f"|{numero}"))

    hechos_303, aparte = b.meses_303.get(año, {}), b.otros_presentados.get(año, {})

    def suyo(modelo):  # los del 4.º trimestre con su propia marca: el 111 y el 115, que vencen antes que lo demás, mientras no se cierre; el 390, siempre
        from .tesoreria import plazo

        if t != 4 or 4 in p["hecho"] and modelo != "390":
            return {}
        marca = aparte.get(clave := modelo if modelo == "390" else f"{modelo} 4T")
        if modelo == "390" and not marca and sustitutivas.con_el_trimestre(b, año):
            return {"con_el_trimestre": True}
        return {"clave": clave, "hasta": plazo(año, 4, modelo).isoformat(), "antes": modelo != "390", "presentado": marca["dia"] if isinstance(marca, dict) else marca or ""}

    cierre = p["hecho"].get(t) or {}
    fuera = cierre if cierre.get("externo") else None  # se presentó con otro programa: de lo que haya justificante, eso es lo que salió, aunque aquí no haya nada suyo

    def llano(modelos):  # cada modelo, también con palabras de todos los días (para los niveles llanos)
        from . import niveles
        from .trimestre import Modelo

        hay = {x["nombre"] for x, _ in modelos}
        for modelo in presentados.guardados(fuera) if fuera else ():  # aquí no hay nada de él
            if modelo not in hay and not (modelo in ("130", "131") and hay & {"130", "131"}):
                modelos.append(({"nombre": modelo, "casillas": []}, Modelo()))
        for x, m in modelos:
            modelo = x["nombre"]
            x["resultado"] = 0 if x.get("no_toca") else m.get(RESULTADO[modelo], 0)
            x["llano"] = niveles.nombres([modelo], p["datos"]["anual"])[modelo]
            x["frase"] = niveles.frase(modelo, m, x["resultado"], simplificado=bool(mod), de=x.get("de", ""), sin_303=p["datos"]["sin_303"])
            if fuera and modelo in presentados.MODELOS and not (x.get("no_toca") or x.get("cobra")):
                x |= _segun_su_justificante(fuera, modelo, x)
        return [x for x, _ in modelos]

    def saldo(m):  # lo que deja a compensar un 303: nada, si se pide su devolución
        return 0 if m.get("73") else rectificar.a_favor(m)

    def casillas(modelo, m, titulos, suyas=None):
        suyas = suyas or IMPORTANTES[modelo]
        return [{"casilla": c, "texto": texto, "importe": m.get(c, 0), "importante": c in suyas, "como": como(modelo, c, m),
                 "lineas": [{"fecha": x["fecha"], "numero": x["numero"], "nombre": x["nombre"], "importe": n, "id": "" if x.get("sin_factura") else x.get("id", ""), "de": x["de"]}
                            for x, n in m.lineas.get(c, ())]} for c, texto in titulos if m.get(c) or c in suyas or c in getattr(m, "rectificaciones", ())]
    a_que, mal = epigrafes.mirar(hoja["datos"].get("epigrafe"), p["datos"]["actividad"])  # lo que dice de su casilla: a qué se dedica, o por qué no vale
    sin_empezar = t < p["datos"]["primero"] or t not in p["hecho"] and inicio.cerrado(año, t, p)  # de antes de que empezara el negocio, o de después de cerrar: ni modelos ni marca
    return {"negocio": b.negocio["nombre"], "año": año, "t": t, "años": list(AÑOS), "rdl_43_2026": RDL_43_2026, "version": hoja["version"], "presentados": sorted(p["hecho"]),
            "sin_empezar": sin_empezar,
            "venir": t not in p["hecho"] and not sin_empezar and presentados.de_otro(b),  # si pudo presentarlo otro programa (`venir`)
            "ingresos": hoja["ingresos"].get(str(t), []), "tipo_de_siempre": _tipo_de_siempre(b, hoja, año, t), "otros": hoja["otros"].get(str(t), []), "del_banco": [{"fecha": x["fecha"], "tipo": GASTOS[x["concepto"]], "texto": x["banco"], "importe": x["gasto"]} for x in p["del_banco"] if x["t"] == t],
            # los del trimestre anterior, para copiarlos: en el 1.º, los del 4.º del año pasado
            "otros_antes": (hoja if t > 1 else b.hoja(año - 1))["otros"].get(str(t - 1 or 4), []),
            "tratos": tratos, "datos": hoja["datos"], "solos": p["solos"], "modulos": hoja.get("modulos") or {},
            "participes": hoja.get("participes") or [], "provincias": PROVINCIAS, "opciones_130": pagos_130.opciones(año, p["datos"]),
            # las columnas que la pantalla esconde mientras están vacías y este negocio sí usa: en otro trimestre, o por el SII
            "usadas": sorted({k for h in (hoja, b.hoja(año - 1)) for suyas in h["ingresos"].values() for r in suyas for k in ("hasta", "retencion", "causa", "recargo") if r.get(k)}
                             | {k for h in (hoja, b.hoja(año - 1)) for suyas in h["otros"].values() for r in suyas for k in OTRO_MAS if r.get(k)}
                             | ({"hasta"} if p["datos"].get("sii") else set())),
            "unidades_antes": empezar.unidades_de_antes(b.hoja(año - 1)) if p["datos"]["modulos"] else {},
            "actividades_modulos": modulos.para_elegir(año), "a_que": a_que,
            "errores": [e for e in p["errores"] if e["t"] in (0, t)] + [{"lista": "datos", "t": 0, "fila": 0, "campo": "epigrafe", "texto": mal, "grave": False}] * bool(mal),
            "proveedores": sorted(proveedores.values(), key=lambda x: x["nombre"].lower()), "isp": list(isp.OPCIONES.items()), "paises": isp.PAISES,
            "marcas": a_la_vez.marcas(hoja, t),  # con lo que devuelve la pantalla al guardar una lista, por si entretanto la ha cambiado otra persona
            "sueltas": sorted(sueltas, key=lambda x: x["texto"].lower()), "tipos": GASTOS, "usos": prorratas.USOS, "sin_iva": list(SIN_IVA.items()), "no_pagada": list(NO_PAGADA.items()),
            "caja": _con_cobros(b, cajas.pendientes(p["caja"], año)),
            "tardias": tardias.ver(p["entraron_tarde"] + p["de_otro_año"], t), "tardias_por": tardias.por_trimestres([x for x in p["entraron_tarde"] if x["t"] == t], p),
            "corregir": rectificar.ver(b, año, t, p), "de_otro": presentados.dicho(t, fuera, p["participes"]) if fuera else "", "preparado": preparado.ver_trimestre(b, año, t, p), "falta_nombre": falta_nombre(b, p["datos"]),
            "avisos": [{"antes": g == "antes", "gravedad": g, "texto": x, "llano": _llano(x), "donde": donde.de(x, año, t, p),
                        **({"si_no": {"texto": inicio.AUN_NO, "donde": donde.de(inicio.AUN_NO, año, t, p)}} if x.startswith(SIN_INGRESOS) and inicio.puede_ser_de_antes(b, año, t, p) else {})}
                       for g, x in p["avisos"]],
            "modelos": [] if sin_empezar else llano([*([] if p["datos"]["sin_303"] or t not in p["hecho"] and not inicio.lleva_iva(año, t, p) else
                          # SII: el 303 de cada mes del trimestre, que se marca aparte; el de antes de entrar es el del trimestre y va con su marca
                          # `devuelve`: se pide la devolución del saldo; `cierra`: es el último del año, en el que se puede pedir;
                          # `saldo`: lo que queda a favor para el año siguiente si no se pide
                          [({"nombre": "303", **({} if per.endswith("T") else {"periodo": nombre_periodo(per), "codigo": per, "presentado": per in hechos_303,
                                                                               "ultimo": per == max(hechos_303, key=_orden_periodo, default=None)}),
                             "casillas": casillas("303", m, TITULOS_303),
                             "devuelve": bool(m.get("73")), "cierra": 12 in meses, "saldo": saldo(m) if 12 in meses else 0}, m)
                           for per, meses, m in p["meses_303"] if (meses[0] - 1) // 3 + 1 == t and (per in hechos_303 or not inicio.mes_fuera(año, meses, p))] if p["meses_303"] else
                          # IVA en declaración anual: hasta octubre no se presenta, lo cobra Hacienda
                          [({"nombre": "303", "casillas": casillas("303", iva, [x for x in TITULOS_303 if x[0] == "pago"]), "devuelve": False, "cierra": False, "saldo": 0,
                             **iva_anual.tarjeta(año, t, iva["pago"], mirar(b, año, 4)["modelos"][3][0])}, iva)] if "pago" in iva else
                          [({"nombre": "303", "casillas": casillas("303", iva, modulos.TITULOS_303S if mod else TITULOS_303),
                             "devuelve": bool(iva.get("73")), "cierra": t == 4, "saldo": saldo(iva) if t == 4 else 0}, iva)]),
                        # el IVA que declara quien no presenta el 303: una declaración por cada clase de compra (`orden`, para distinguirlas en la pantalla)
                        *(({"nombre": "309", "de": no_periodica.HECHOS[m.hecho][1], "orden": i, "casillas": casillas("309", m, TITULOS_309)}, m) for i, m in enumerate(p["m309"])),
                        *([] if p["datos"].get("sociedad") else
                          [({"nombre": "131", "casillas": casillas("131", irpf, modulos.TITULOS_131)}, irpf)] if mod else
                          # si no hay que presentarlo (`pagos_130`), por qué y lo ganado en el año
                          [({"nombre": "130", "no_toca": pagos_130.POR_QUE[irpf.no_toca], "casillas": casillas("130", irpf, titulos_130(irpf))}, irpf)] if irpf.no_toca else
                          # comunidad de bienes: uno por cada uno de los que la forman (`orden`, para distinguirlos en la pantalla)
                          [({"nombre": "130", "de": atribucion.llamarlo(x), "quien": x["clave"], "orden": i, "casillas": casillas("130", m, titulos_130(m))}, m)
                           for i, (x, m) in enumerate(atribucion.del_trimestre(p, t))]
                          if p["datos"].get("atribucion") else
                          [({"nombre": "130", "casillas": casillas("130", irpf, titulos_130(irpf))}, irpf)]),
                        *(({"nombre": n[:3], "casillas": casillas(n[:3], m, titulos), **suyo(n[:3])}, m) for n, m, titulos in p["retenciones"]),
                        # si es mensual, uno por declaración (`codigo` es de los que se marcan como presentados por separado: el 303)
                        *(({"nombre": "349", **({} if per.endswith("T") else {"periodo": _meses_349(meses, marca)}), "casillas": casillas("349", m, titulos_349(m))}, m)
                          for per, meses, marca, m in p["d349"]),
                        *([({"nombre": "369", "casillas": casillas("369", p["m369"], titulos_369(p["m369"]))}, p["m369"])] if p["m369"].toca and not p["m369"].a_mano else []),
                        # del 390, lo principal: entero está en «Año»
                        *([({"nombre": "390", "casillas": casillas("390", m390, [x for x in TITULOS_390 if x[0] in IMPORTANTES_390], IMPORTANTES_390), "entero": f"/anual#{año}/86",
                             **suyo("390")}, m390)] if m390 else [])])}


def guardar(b, año, t, version, crudo):
    """Lo escrito a mano de un trimestre y del año. Con `visto` (la pantalla dice qué ha tocado y qué había) se cambia solo eso, y si alguien ha tocado lo mismo entretanto,
    `a_la_vez.Choca`; sin él (una orden, importar un libro), todo, si nadie ha guardado nada en ese año desde la versión `version`."""
    nuevo, visto = limpiar(crudo), crudo.get("visto")
    if año not in AÑOS or t not in (1, 2, 3, 4):
        raise ValueError(t)
    with _turno, b.turno():
        hoja = b.hoja(año)
        dia, cerro = hoja["datos"].get("inicio", ""), inicio.dia_de_cierre(hoja)
        if visto is not None:
            nuevo, version = a_la_vez.juntar(hoja, t, nuevo, visto, cajas.escritos(b, año, [str(k).strip()[:80] for k in list(crudo.get("caja") or ())[:2000]])), hoja["version"]
        if hoja["version"] != version:
            raise Viejo
        for k in ("ingresos", "otros"):
            hoja[k][str(t)] = nuevo[k]
        # «Cobros y pagos»: lo de cada factura que enseña la pantalla va a la hoja del año de esa factura (`caja.repartir`); lo que no
        # manda la pantalla (órdenes, importar) se queda
        caja = {"caja": cajas.repartir(b, año, hoja.get("caja") or {}, nuevo["caja"], list(crudo["caja"] or ())[:2000])} if "caja" in crudo else {}
        # «Facturas que llegaron tarde»: lo dicho de las que enseña la pantalla; lo de las demás se queda
        dichas = {i: x for i, x in ((hoja.pop("tardias", None) or {}) | nuevo["tardias"]).items() if x}
        quienes = {"participes": nuevo["participes"]} if "participes" in crudo and (nuevo["participes"] or hoja.get("participes")) else {}
        b.guardar_hoja(año, hoja | {"tratos": nuevo["tratos"], "datos": nuevo["datos"], "modulos": nuevo["modulos"], "version": version + 1} | caja
                       | ({"tardias": dichas} if dichas else {}) | quienes)
        inicio.en_todos(b, año, dia, nuevo["datos"]["inicio"])
        inicio.cierre_en_los_demas(b, año, cerro, inicio.dia_de_cierre(nuevo))


def los_libros(b, p, año, t, salida):
    """Escribe en `salida` los libros registro hasta ese trimestre (el del IVA y, si no es una sociedad, el del IRPF). `p`: lo de `preparar`."""
    # en módulos se amortiza con la tabla de su Orden, al acabar el año: va solo en el libro de bienes, no en el de gastos
    gastos, tardios = ([x for x in p[k] if not (p["actividad_modulos"] and x.get("bien"))] for k in ("gastos", "tardios"))
    iva, irpf = libros(salida, b.negocio, año, t, p["ingresos"], gastos, p["datos"]["epigrafe"], actividad(p["datos"]["epigrafe"], p["datos"]["actividad"])[0],
                     p["caja"], tardios, "recargo" if p["datos"]["recargo"] else "agricola" if p["datos"]["agricola"] else "", p["regularizacion"],
                     (libro_bienes.lineas_iva(p, año, t), libro_bienes.lineas_irpf(p, año, t)))
    if p["datos"].get("sociedad"):  # una sociedad no lleva libros del IRPF: lleva contabilidad (los de IVA, sí)
        irpf.unlink(missing_ok=True)
    return [iva] if p["datos"].get("sociedad") else [iva, irpf]


def ficheros(b, año, t):
    """Escribe el resumen y los libros en la carpeta `trimestres`."""
    p = preparar(b, año, t)
    if nada := inicio.nada_que_presentar(año, t, p):
        p["problemas_aeat"] = [nada]
        return p, []
    salida = b.carpeta / "trimestres"
    carpeta_privada(salida)
    f = salida / f"{t}T {año}.xlsx"
    avisos_ = p["avisos"]
    if p["meses_303"]:  # SII: lo que se presenta son los 303 de cada mes; aquí el del trimestre es solo su suma
        mes = "; ".join(f"{nombre_periodo(per)}: {_eur(m['71'])}" for per, de, m in p["meses_303"] if (de[0] - 1) // 3 + 1 == t)
        avisos_ = [("antes", f"SII: el 303 es mensual ({mes}); el «303» de este resumen es la suma del trimestre y no se presenta. Los de "
                    "cada mes, en «trimestres/<año>_<mes>_303.txt».")] + avisos_
    resumen(f, b.negocio, año, t, *p["modelos"][-1], avisos_, p["retenciones"], p["datos"]["sin_303"], bool(p["actividad_modulos"]),
            sociedad=p["datos"].get("sociedad", False), cada_uno=None if not p["datos"].get("atribucion") or p["actividad_modulos"] else
            [(atribucion.llamarlo(x), m) for x, m in atribucion.del_trimestre(p, t)], otros=[
                *((f"309 ({no_periodica.HECHOS[m.hecho][1]})", m, TITULOS_309, "a ingresar" if m["24"] > 0 else "no se presenta") for m in p["m309"]),
                *((f"349 ({'operaciones con la UE' if per.endswith('T') else _meses_349(meses, marca)})", m, titulos_349(m), "informativa, no se paga nada")
                  for per, meses, marca, m in p["d349"]),
                *([("369 (ventanilla única de la UE)", p["m369"], titulos_369(p["m369"]), "a ingresar" if p["m369"]["total"] else "nada que pagar")]
                  if p["m369"].toca and not p["m369"].a_mano else [])])
    hechos = [f, *los_libros(b, p, año, t, salida)]
    from .version import Caducada, comprobar

    try:
        comprobar()
        para_sede = True
    except Caducada:  # sin ficheros para la sede: el aviso ya va en los del trimestre
        para_sede = False
    if para_sede and not any(x.startswith("349: ") for _, x in p["avisos"]):  # los ficheros, solo si no falta nada
        for per, _, marca, m in p["d349"]:
            g = salida / f"{año}_{per}.349"
            g.write_bytes(hacer_349(año, t, _declarante(b), m, per, marca))
            hechos.append(g)
    if para_sede and p["m369"].toca and not any(x.startswith("369: ") for _, x in p["avisos"]):  # ventanilla única, para importarlo en la sede
        g = salida / f"{año}_{t}T.369"
        g.write_bytes(ventanilla.fichero_369(año, t, _declarante(b), p["m369"].resultado))
        hechos.append(g)
    from . import ficheros_aeat  # los de los modelos, para importarlos en la sede (y comprobarlos antes con la AEAT)

    aeat, p["problemas_aeat"] = ficheros_aeat.escribir(b, año, t)
    hechos += [f for _, f in aeat]
    if t == 4 and con_fichero_390(p["datos"]):  # el resumen del año vence el mismo día. Lo que ya se ha dicho de los demás no se repite
        del_año, mal = ficheros_aeat.escribir_anual(b, año)
        hechos += [del_año] if del_año else []
        p["problemas_aeat"] += [x for x in mal if x.removeprefix("390: ") not in p["problemas_aeat"] and not (aeat and x.startswith("390 hecho, pero"))]
        if del_año and t in p["hecho"] and not sustitutivas.consta_390(b, año):  # los demás son ya para comprobar, y el suyo no
            p["problemas_aeat"].insert(1 + next((i for i, x in enumerate(p["problemas_aeat"]) if x.startswith("El 4T ya está presentado")), -1), sustitutivas.FALTA_390)
    if para_sede:  # un 349 o un 369 de una preparación anterior que ahora no sale (falta algo, o ya no hay operaciones) no se queda
        periodos = [f"{t}T", *(f"{m:02d}" for m in range(3 * t - 2, 3 * t + 1))]
        posibles = {salida / f"{año}_{per}.349" for per in periodos} | {salida / f"{año}_{t}T.369"}
        posibles |= {f for f in rectificar.de_mas(b, año, t) if f.suffix == ".349"}  # ni el de lo que le faltaba a uno presentado, si ya no le falta
        p["problemas_aeat"] += ficheros_aeat._quitar_viejos(posibles - set(hechos))
    preparado.del_trimestre(b, año, t, p, hechos)
    return p, hechos


def _lineas_de(m):
    """Las claves de los apuntes que lleva un 303 mensual: lo que entró en él se queda en él (`trimestre.mensuales_303`)."""
    return sorted({clave_linea(l) for c in m.lineas.values() for l, _ in c if isinstance(l, dict) and "fecha" in l})


def presentar_mes(b, año, periodo):
    """El 303 de un mes (SII) ya está presentado: se guarda lo que llevaba y lo que llegue tarde irá al mes siguiente. Hay que ir por
    orden: los meses de antes, también."""
    with _turno, b.turno():
        p = preparar(b, año, trimestre_de(periodo))
        todos = b.meses_303
        hechos = todos.setdefault(año, {})
        for per, meses, m in p["meses_303"] or ():
            if per in hechos or trimestre_de(per) < p["datos"]["primero"] or per != periodo and inicio.mes_fuera(año, meses, p):
                continue
            hechos[per] = {"lineas": _lineas_de(m), "303": dict(m)}
            if per == periodo:
                break
        else:
            if periodo not in hechos:
                raise ValueError(periodo)
        b.meses_303 = todos


def deshacer_mes(b, año, periodo):
    """Solo el último presentado: los siguientes se calcularon contando con él."""
    with _turno, b.turno():
        todos = b.meses_303
        hechos = todos.get(año, {})
        if not hechos or periodo != max(hechos, key=_orden_periodo):
            raise ValueError(periodo)
        rectificar.sin_corregir(hechos[periodo], f"El 303 de {nombre_periodo(periodo)}")
        del hechos[periodo]
        b.meses_303 = todos


# Lo que tiene su propio plazo y no se marca con el trimestre, con su periodo si no es del año entero
APARTE = re.compile(r"390|190|180|184|347|100|200|11[15] 4T|202 [123]P|349 (?:0[1-9]|1[0-2])|369 [1-4]T")


def presentar_aparte(b, año, claves, si=True, hoy=None, de_nuevo=False):
    """Da por presentado (o le quita la marca a) algo con su propio plazo. Solo es la marca y su día: no cambia ninguna cuenta. Con el 111 y el
    115 del 4.º trimestre, que se presentan antes de cerrarlo, se guarda también lo que llevaban: una factura con retención que llegue
    después ya no va en ellos, y `preparar` lo avisa. Con el 390, el 190, el 180, el 184 y el 347, lo que decían, y con la renta, lo principal, por si luego
    cambia (`sustitutivas`); con el 200 y los 202, también (`sociedades.foto`). `de_nuevo`: esos dos ya están corregidos en la sede, y lo presentado es lo de ahora."""
    if año not in AÑOS or not claves or not all(isinstance(c, str) and APARTE.fullmatch(c) for c in claves):
        raise ValueError(claves)
    with _turno, b.turno():
        todos = b.otros_presentados
        del_año = todos.setdefault(año, {})
        for c in sorted(claves, key="200".__eq__):  # el 200, detrás de los 202 que resta
            if si:
                dia = (hoy or date.today()).isoformat()
                if c.endswith(" 4T") and c[:3] in RETENCIONES and c not in del_año:
                    del_año[c] = {"dia": dia, "casillas": dict(RETENCIONES[c[:3]](4, mirar(b, año, 4)["gastos"]))}
                elif c == "390" and sustitutivas.con_el_trimestre(b, año):
                    continue  # ya consta, en el cierre del 4.º trimestre
                elif c == "100" and c not in del_año:
                    del_año[c] = {"dia": dia, "declarado": sustitutivas.de_la_renta(b, año, mirar(b, año, 4))}
                elif c in sustitutivas.MODELOS and c not in del_año and año in AÑOS:
                    del_año[c] = {"dia": dia, "declarado": sustitutivas.foto(mirar_anual(b, año), c)}
                elif c.startswith("349 ") and c not in del_año and (
                        suyo := next((m for per, _, _, m in mirar(b, año, trimestre_de(c[4:]))["d349"] if per == c[4:]), None)):
                    del_año[c] = {"dia": dia, "349": ue.foto(año, c[4:], suyo)}
                elif (c == "200" or c.startswith("202 ")) and (c not in del_año or de_nuevo) and (suyo := _del_impuesto(b, año, c)):
                    antes = [{"dia": x["dia"], "declarado": x.get("declarado")}, *x.get("antes", ())] if isinstance(x := del_año.get(c), dict) else []
                    del_año[c] = {"dia": dia, "declarado": suyo} | ({"antes": antes} if antes else {})
                    b.otros_presentados = todos  # el siguiente cuenta ya con él
                del_año.setdefault(c, dia)
            else:
                _sin_corregir_aparte(del_año.pop(c, None), c, año)
        b.otros_presentados = {a: x for a, x in todos.items() if x}


def _sin_corregir_aparte(marca, clave, año):
    if isinstance(marca, dict):
        rectificar.sin_corregir(marca, f"El {clave[:3]} del 4.º trimestre" if " " in clave else f"La renta de {año}" if clave == "100" else f"El {clave} de {año}")


def _del_impuesto(b, año, clave):
    """Lo que dicen ahora el 200 o un 202 de una sociedad (`sociedades.foto`); nada, si no hay contabilidad de la que sacarlo."""
    from . import sociedades
    from .partidas import NoSeLleva, llevar

    try:
        impuesto = llevar(b, año)["impuesto"]
    except NoSeLleva:
        return None
    return impuesto and sociedades.foto(impuesto, clave)


RETENCIONES = {"111": ret.modelo_111, "115": ret.modelo_115}


def _retenciones_4t(b, año):
    """{«111» | «115»: sus casillas} de lo que se dio por presentado del 4.º trimestre sin cerrarlo (`presentar_aparte`)."""
    marcas = b.otros_presentados.get(año, {})
    return {m: marcas[f"{m} 4T"]["casillas"] for m in RETENCIONES if isinstance(marcas.get(f"{m} 4T"), dict)}


def _orden_periodo(per):
    return 3 * int(per[0]) - 2 if per.endswith("T") else int(per)


def presentar(b, año, t, con_390=False):
    """Guarda lo presentado: lo que llegue tarde irá al trimestre siguiente y, si algo cambia, se avisará. El 390 vence con el 4.º trimestre y lleva su propia
    marca (`presentar_aparte`): con `con_390`, se pone también. Antes se daba por presentado con el trimestre, aunque nadie lo hubiera nombrado."""
    with _turno, b.turno():
        p, ya = preparar(b, año, t), _retenciones_4t(b, año) if t == 4 else {}
        primero = p["datos"]["primero"]
        if nada := inicio.nada_que_presentar(año, t, p):
            raise rectificar.NoSePuede(nada)
        # lo que ya se corrigió de esos dos antes de cerrar el trimestre (`rectificar`)
        corregido = [y | {"aparte": True} for m in ya for y in b.otros_presentados[año][f"{m} 4T"].get("corregido", ())]
        fotos = {q: _fotos_349(b, año, q, p if q == t else preparar(b, año, q)) for q in range(primero, t + 1) if q not in p["hecho"]}
        for q in range(primero, t + 1):  # los anteriores también: si no, lo suyo se iría al siguiente. Los de antes de empezar (`inicio`), no
            de_otro = sorted(f["id"] for f in p["de_otro_año"] if f["t"] == q and f["que"] in tardias.SE_QUEDAN)
            irpf, cada_uno = p["modelos"][q - 1][1], {k: v[q] for k, v in p["130s"].items() if q in v}
            no_toca = irpf.no_toca  # sin 130 que presentar: se guarda por qué y, para el año siguiente, lo ganado
            sin_nada = q < t and all(m.sin_saber for m in [*cada_uno.values()] or [irpf])  # marcado con otro y sin nada dentro: su 130 no consta (`trimestre.no_consta`)
            del_130 = ({"sin_130": no_toca} | ({"beneficios": {k: m["03"] for k, m in cada_uno.items()}} if cada_uno else {"beneficio": irpf["03"]}) if no_toca
                       else {"participes": {k: dict(m) for k, m in cada_uno.items()}} if p["130s"] else {})
            p["hecho"].setdefault(q, {"facturas": sorted({x["id"] for x in p["gastos"] if x["t"] == q and "id" in x and not x.get("de_antes")}),
                                      "303": dict(p["modelos"][q - 1][0]), "130": {} if p["130s"] or no_toca else dict(irpf),
                                      **{m: ya[m] if q == 4 and m in ya else dict(hacer(q, p["gastos"])) for m, hacer in RETENCIONES.items()}}
                                     | del_130 | ({"sin_nada": True} if sin_nada else {}) | ({"tardias": de_otro} if de_otro else {}) | ({"corregido": corregido} if q == 4 and corregido else {})
                                     | ({"390": False} if q == 4 else {})
                                     | ({"309": {m.hecho: dict(m) for m in no_periodica.modelos(q, p["gastos"], p["datos"])}} if p["datos"]["sin_303"] else {})
                                     | {"349": fotos.get(q, [])})
        b.cierres = b.cierres | {año: p["hecho"]}
    if p["meses_303"]:  # SII: los 303 de los meses del trimestre, también presentados
        ultimo = [per for per, meses, _ in p["meses_303"] if (meses[0] - 1) // 3 + 1 == t][-1]
        if ultimo not in b.meses_303.get(año, {}):
            presentar_mes(b, año, ultimo)
    if con_390 and t == 4 and con_fichero_390(p["datos"]):
        presentar_aparte(b, año, ["390"])


def antes_de_marcar(b, año, t, periodo=""):
    """Lo que se pregunta antes de dar por presentado un trimestre (o el 303 de un mes, `periodo`), o None: {«textos», «opciones»: [{«texto», «con_390», «dicho»: lo que se
    dice después}], «antes»: los que se marcarían con él, «falta_390»}. Con un trimestre se marcan los de antes, y con ellos se iba su aviso de vencidos sin que nadie lo supiera."""
    p = mirar(b, año, t)
    if inicio.nada_que_presentar(año, t, p):  # no se puede marcar, y lo dice `presentar`
        return None
    if periodo:
        hechos = b.meses_303.get(año, {})
        antes = [f"{'del' if per.endswith('T') else 'de'} {nombre_periodo(per)}" for per, meses, _ in p["meses_303"] or ()
                 if per not in hechos and _orden_periodo(per) < _orden_periodo(periodo) and (meses[0] - 1) // 3 + 1 >= p["datos"]["primero"] and not inicio.mes_fuera(año, meses, p)]
        cuales, todos = f"{'Los' if antes[1:] else 'El'} 303 {seguidos(antes)}", f"los 303 {seguidos([*antes, f'de {nombre_periodo(periodo)}'])}"
    else:
        antes = [f"el {q}T" for q in inicio.por_marcar(año, p) if q < t]
        vacio = max((q for q in inicio.por_marcar(año, p) if q < t and inicio.puede_ser_de_antes(b, año, q, p)), default=0)
        cuales, todos = f"E{seguidos(antes)[1:]}", seguidos([*antes, f"el {t}T"])
    falta_390 = not periodo and t == 4 and con_fichero_390(p["datos"]) and not sustitutivas.consta_390(b, año)
    textos, desde_ahora = [], f"Lo que llegue tarde irá al {'mes' if periodo else 'trimestre'} siguiente, y si algo cambia se avisará."
    if antes:
        textos.append(f"{cuales} de {año} " + ("no constan como presentados y se marcarán también, con lo que sale ahora para ellos. Si alguno no se ha presentado, déjalo como está: "
                      if antes[1:] else "no consta como presentado y se marcará también, con lo que sale ahora para él. Si no se ha presentado, déjalo como está: ")
                      + "dejaría de avisarse de que venció.")
        if not periodo and vacio:  # a quien empezó en octubre le proponía marcar de enero a septiembre, y no se le decía cómo contestar que aún no tenía el negocio
            textos.append(f"Si el negocio empezó después del {vacio}T, escribe antes en «Datos del año» qué día: de lo de antes no hay nada que presentar ni que marcar.")
    if falta_390:
        textos.append("El 390, el resumen del IVA del año, vence el mismo día y se marca aparte. ¿Se ha presentado también?")
    marcar = "Marcarlos todos" if antes[1:] else "Marcar los dos"
    opciones = [{"texto": marcar, "dicho": f"Marcados {todos} de {año}. {desde_ahora}"}] if not falta_390 else [
        {"texto": f"{marcar if antes else 'Sí'}, también el 390", "con_390": True, "dicho": f"Marcados {todos} de {año} y el 390. {desde_ahora}"},
        {"texto": f"{marcar}, menos el 390" if antes else "El 390, todavía no", "con_390": False,
         "dicho": f"Marcado{'s' * bool(antes)} {todos} de {año}. El 390 queda por marcar: tiene su botón, y sale en «Inicio». {desde_ahora}"}]
    return {"textos": textos, "opciones": opciones, "antes": antes, "falta_390": falta_390} if textos else None


@quieta
def antes_de_quitar(b, año, t, periodo=""):
    """Lo mismo, antes de quitar la marca: con ella se va lo que se presentó de verdad, que es lo que dice qué hay que corregir. `corregir`: es lo que hay que hacer."""
    p, cierre = mirar(b, año, t), b.cierres.get(año, {}).get(t) or {}
    rectificar.sin_corregir(b.meses_303.get(año, {}).get(periodo) or {} if periodo else cierre, f"El 303 de {nombre_periodo(periodo)}" if periodo else "Este trimestre")
    mal = [rectificar.cual(x) for x in p["por_corregir"] if x["t"] == t and x["clase"] != "externo" and (not periodo or x["periodo"] == periodo)]
    mal += [] if periodo else [f"el {rectificar.dicho(x)} ({'no se presentó' if x['clase'] == 'nueva' else 'le falta algo'})" for x in rectificar.del_349(b, año, t, p)]
    if t == 4 and not periodo and cierre.get("390"):  # el de las carpetas de antes, que va con el trimestre
        mal += [f"el 390 ({sustitutivas.cambian(x)})" for x in sustitutivas.pendientes(b, año) if x["modelo"] == "390"]
    if mal:
        return _al_quitar(_se_pierde(mal), rectificar.enlace(año, t))
    if texto := "" if periodo else _se_pierde_349(b, cierre.get("349") or ()):
        return _al_quitar(texto)
    traido = [] if periodo or not cierre.get("externo") else [f"el {m}" for m in presentados.guardados(cierre)] + ["el 130 de cada uno"] * bool(cierre.get("participes"))
    return _al_quitar(
        f"El {t}T se presentó con otro programa. Al quitar la marca se pierde lo que dice{'n' * (len(traido) > 1)} su{'s' * (len(traido) > 1)} justificante{'s' * (len(traido) > 1)} "
        f"({seguidos(traido)}): para volver a marcarlo habría que traerlo otra vez.") if traido else None


def _al_quitar(texto, corregir=""):
    return {"textos": [texto], "opciones": [{"texto": "Quitar la marca de todos modos", "dicho": "Marca quitada."}], "corregir": corregir}


def _se_pierde(mal, hacer="ya no se avisará de que hay que corregirlo. Si está presentado en Hacienda, déjala y corrígelo en «Corregir lo presentado»"):
    return (f"Con lo que hay ahora no sale{'n' * (len(mal) > 1)} como se present{'aron' if len(mal) > 1 else 'ó'} {seguidos(mal)}. Al quitar la marca se pierde lo que se presentó y, al volver a ponerla, "
            f"se da por presentado lo de ahora: {hacer}.")


def _se_pierde_349(b, fotos):
    """Lo mismo de los 349 (`fotos`: lo que decían): lo que cambia de uno ya presentado lo rectifica solo el siguiente, y sale de ellas."""
    def sumas(f):
        return {q: n for q, o in f["operadores"].items() if abs(n := round(sum(o["lineas"].values()), 2)) > .005}

    def ahora(f):
        p = mirar(b, f["año"], t := trimestre_de(f["periodo"]))
        return ue.foto(f["año"], f["periodo"], modelo_349(t, p["ingresos"], p["gastos"], f["meses"]))
    mal = [f"el 349 {'del' if f['periodo'].endswith('T') else 'de'} {nombre_periodo(f['periodo'])}" for f in fotos if sumas(f) != sumas(ahora(f))]
    return mal and _se_pierde(mal, "lo que ha cambiado ya no se rectificará. Si está presentado en Hacienda, déjala: lo rectifica el siguiente 349")


@quieta
def antes_de_quitar_aparte(b, año, claves):
    """Lo mismo, de lo que lleva su propia marca (`presentar_aparte`): también guarda lo que decía, y con ella se iba lo que había que corregir."""
    from . import sociedades

    marcas, claves = b.otros_presentados.get(año, {}), [c for c in claves if isinstance(c, str)]  # las que no valgan las dice `presentar_aparte`
    for c in claves:
        _sin_corregir_aparte(marcas.get(c), c, año)
    mal = [(f"{'la' if x['modelo'] == '100' else 'el'} {sustitutivas.nombre(x['modelo'])} ({sustitutivas.cambian(x)})", sustitutivas.enlace(año))
           for x in sustitutivas.pendientes(b, año) if x["modelo"] in claves and x["modelo"] in marcas]
    mal += [(rectificar.cual(x), rectificar.enlace(año, 4)) for x in rectificar.pendientes(b, año) if x["aparte"] and f"{x['modelo']} 4T" in claves]
    if {*sociedades.declarados(marcas)} & {*claves}:
        mal += [(f"el {sociedades.dicho(x['clave'], año)}", sociedades.enlace(año)) for x in sociedades.cambiados_de(b, año) if x["clave"] in claves]
    if mal:
        suyos, enlace = [x for x, _ in mal], mal[0][1]
        en_la_contabilidad = ["ya no se avisará de que hay que corregirlo. Si está presentado en Hacienda, déjala y corrígelo"] * enlace.startswith("/contabilidad")
        return _al_quitar(_se_pierde(suyos, *en_la_contabilidad), enlace)
    texto = _se_pierde_349(b, [marcas[c]["349"] for c in claves if c.startswith("349 ") and isinstance(marcas.get(c), dict)])
    return _al_quitar(texto) if texto else None


def deshacer_presentado(b, año, t):
    """Solo el último: los siguientes se calcularon contando con este."""
    with _turno, b.turno():
        c, todos = b.cierres, b.meses_303
        if t != max(c.get(año, {}), default=0):
            raise ValueError(t)
        # SII: los 303 de los meses de ese trimestre, que se marcaron con él, tampoco
        suyos = [p for p in todos.get(año, {}) if 3 * t - 2 <= _orden_periodo(p) <= 3 * t]
        for x in (c[año][t], *(todos[año][p] for p in suyos)):
            rectificar.sin_corregir(x)
        rectificar.sin_corregir(c[año][t].get("390") or {}, f"El 390 de {año}")
        del c[año][t]
        b.cierres = c
        for per in suyos:
            del todos[año][per]
        if suyos:
            b.meses_303 = todos


def mirar_anual(b, año):
    """Lo de `anual`, para quien solo lo lee (como `mirar`)."""
    return b.una_vez(("anual", año), lambda: anual(b, año))


def _el_390(p, año):
    """El 390 con los apuntes de los cuatro trimestres (`p`: lo de `preparar` del 4.º)."""
    from .anual import modelo_390

    nada = p["datos"]["sin_303"] or p["datos"]["simplificado"]  # en recargo de equivalencia, sin IVA o en el simplificado no hay 390: sale a cero
    # con la declaración anual (`iva_anual`), lo que se guarda al marcar un trimestre es su pago a cuenta, que no dice lo que se ha compensado
    sin_ellos = nada or p["datos"]["anual"]
    return modelo_390(año, [] if nada else p["ingresos"], [] if nada else p["gastos"], 0 if nada else p["datos"]["pendiente"], p["datos"]["beneficio_anterior"],
                      prorrata=None if nada else p["prorrata"], regularizacion=None if nada else p["regularizacion"], caja=None if nada else p["caja"],
                      devolver=p["devolver"], presentados=None if sin_ellos else {q: c["303"] for q, c in p["hecho"].items() if c.get("303")})


@quieta
def anual(b, año, devolver=False):
    """El 390 y el 347 del año, con los mismos apuntes que los cuatro trimestres. `devolver`: en el último 303 se pidió la devolución
    (también si lo dice la cuenta de la devolución de «Datos del año»)."""
    from .anual import avisos_347, avisos_390, modelo_347
    from .cobros import en_efectivo

    p = preparar(b, año, 4, devolver=True) if devolver else mirar(b, año, 4)
    recargo, m = p["datos"]["sin_303"] or p["datos"]["simplificado"], _el_390(p, año)
    locales = b.terceros.get("locales") or {}  # NIF → True si su alquiler es el del local del negocio, False si no
    terceros = modelo_347(p["ingresos"], p["gastos"], solo_codigo_nif(b.negocio["nif"]), {n for n, si in locales.items() if si}, p["caja"],
                          p["datos"]["modulos"] and p["datos"]["sin_303"], en_efectivo(b, año))
    # cada aviso con su gravedad, como en el trimestre: lo que impide presentar, lo que hay que revisar y lo que es para saber
    graves = [("antes", x.replace("en este trimestre", "en el 4.º trimestre")) for g, x in p["avisos"] if g == "antes" and not x.startswith(("349: ", "Modelo 349"))]
    por_que = _con_lo_presentado(p, a_cero=recargo or p["datos"]["anual"]), presentados.avisos_de_lo_que_se_arrastra(año, p["hecho"], b.cierres.get(año - 1, {}).get(4))
    por_un_303 = any(x["modelo"] == "303" and x["clase"] != "externo" for x in p["por_corregir"])  # hasta que se corrija, no puede cuadrar: ya se dice cuál es
    graves += [("revisa", x) for x in avisos_390(m, p["gastos"]) + avisos_347(terceros, p["ingresos"], p["gastos"], set(locales))
               if not ((any(por_que) or por_un_303) and x.startswith("La liquidación del año no cuadra"))]  # estos ya dicen por qué
    if quedan := len(inicio.por_marcar(año, p)):
        graves.append(("ojo", f"Hay {quedan} trimestres sin marcar como presentados." if quedan > 1 else "Hay un trimestre sin marcar como presentado."))
    if p["datos"]["sin_ultimo_303"] and toca_390(p["datos"]) and not toca_390(p["datos"] | {"sin_ultimo_303": False}):
        graves.append(("revisa", f"El 390 de {año} hay que presentarlo: como el negocio cerró el {fecha_escrita(p['datos']['cese'])}, no hay un último 303 del año en el que dar ese resumen, y "
                       "solo por eso no lo presenta quien lleva el SII o solo alquila inmuebles urbanos (art. 1.3 de la Orden EHA/3111/2009)."
                       + ("" if con_fichero_390(p["datos"]) else " Su fichero aquí no se prepara: hazlo en la sede.")))
    elif por_el_sii(p["datos"]):
        graves.append(("ojo", "SII: no se presentan el 390 ni el 347 (art. 71.7 del Reglamento del IVA y art. 32.1.d del Reglamento de gestión). "
                       f"Lo de aquí sirve para revisar; el resumen del año va en la página 4 del 303 {'de diciembre' if p['meses_303'] else 'del 4.º trimestre'}."))
    if p["datos"]["anual"]:
        graves.append(("ojo", "IVA en declaración anual: el resumen del año ya es la declaración de enero, y falta la Orden que diga si además hay que presentar el 390. "
                       "Lo de aquí sirve para revisar: su fichero no se prepara."))
    if recargo:
        graves.append(("ojo", sin_390(p["datos"]) + "."))
    elif not por_el_sii(p["datos"]):
        from .ficheros_aeat import arrendador_urbano

        if arrendador_urbano(p["datos"]):
            if not p["datos"]["sin_ultimo_303"]:
                graves.append(("ojo", "Solo alquiler de inmuebles urbanos: no se presenta el 390 (instrucciones del 390); el resumen del año va "
                               "en el 303 del 4.º trimestre, y su fichero ya lo lleva. Lo de aquí sirve para revisar."))
            if any(d["clave"] == "B" for d in terceros):
                graves.append(("revisa", "El 347 de quien alquila un local de negocio lleva además los datos del inmueble (referencia catastral y dirección), y el "
                               "fichero de aquí no los trae: complétalo en la sede al importarlo."))
    from .terceros import propuestas

    escritas, propuestas_ = b.terceros["provincias"], propuestas(b.para_provincias())
    for d in terceros:
        d["provincia"] = "99" if d["pais"] else escritas.get(d["nif"]) or propuestas_.get(d["nif"], "")
        d["propuesta"] = bool(d["nif"]) and d["nif"] not in escritas and bool(d["provincia"])
    guardado = b.terceros.get("perceptores") or {}
    perceptores = ret.resumen_anual(p["gastos"], informativas.elegidas(guardado, año))
    for f in perceptores:
        f["escrito"] = informativas.escrito(guardado, f["nif"], año)
        if not f["escrito"].get("provincia") and (prov := escritas.get(f["nif"]) or propuestas_.get(f["nif"], "")):
            f["escrito"]["provincia"] = prov
    perceptores = informativas.por_local(perceptores)
    graves += tardias.aviso_de_su_año(b, año, p["tardios"], p["facturas"], b.cierres, p["datos"])
    # los del 4.º trimestre que hay que resolver ya están arriba (los de `preparar`)
    graves += [x for x in inversiones.avisos_bajas(p["bienes"], año, p["ingresos"], p["datos"]) if ("antes", x[1]) not in graves]
    graves += libro_bienes.avisos(p, año)
    graves += [("revisa", x["texto"]) for x in cotejar(año, p["hoja"], p["datos"], p["bienes"], p["facturas"]) if x["que"] == "bienes"]
    if any(f["modelo"] == "190" and not f["nif"] for f in perceptores):
        graves.append(("revisa", "Para el 190 falta el NIF de algún trabajador: escríbelo en la línea de su sueldo."))
    graves += presentados.avisos_del_año(año, p) + [("revisa", x) for x in por_que[0]] + por_que[1]
    de_varios, sin_184 = None, ""
    if p["datos"]["atribucion"]:  # comunidad de bienes: el 184, con lo que ha ganado y lo que le toca a cada uno
        try:
            de_varios = atribucion.del_año(b, año, p)
            graves += atribucion.avisos_184(año, de_varios)
        except ValueError as e:
            sin_184 = f"No se puede preparar: {e}."
    a = {"390": m, "347": terceros, "190": perceptores, "184": de_varios, "sin_184": sin_184, "preparado": p}
    a["sustituir"] = sustitutivas.comparar(b, año, a)  # lo que ya se presentó, y si ahora sale distinto
    graves += sustitutivas.avisos(a["sustituir"], año)
    graves.sort(key=lambda x: ("antes", "revisa", "ojo").index(x[0]))
    return a | {"avisos": [x for _, x in graves], "graves": graves}


def por_el_sii(datos):
    """Si no hay 390 ni 347 porque se lleva el SII, también si se entró a mitad de año (preguntas 1.18 y 1.20 de la AEAT)."""
    return bool(datos["sii"]) and not (datos["sin_303"] or datos["simplificado"])


def sin_390(datos):
    """Por qué no se presenta el 390, o nada si se presenta (lo del SII y lo de quien solo alquila va aparte)."""
    return ("Recargo de equivalencia: por esta actividad no se presenta el 390" if datos["recargo"] else
            "Todo lo que haces está exento de IVA: no se presenta el 390 (art. 71.7 del Reglamento del IVA)" if datos["exento"] else
            "Régimen de la agricultura, la ganadería y la pesca: no se presenta el 390" if datos["agricola"] else
            "Régimen simplificado con declaraciones trimestrales: no se presenta el 390 (instrucciones del 390)" if datos["simplificado"] else "")


def toca_390(datos):
    """Si hay que presentar el 390. Con el IVA en declaración anual, de momento sí (`iva_anual`). Quien lleva el SII y quien solo alquila inmuebles urbanos dan ese resumen en su último 303
    del año: si cerraron antes y ya no les toca, sí (art. 1.3 de la Orden EHA/3111/2009)."""
    from .ficheros_aeat import arrendador_urbano

    return not (sin_390(datos) or (por_el_sii(datos) or arrendador_urbano(datos)) and not datos.get("sin_ultimo_303"))


def con_fichero_390(datos):
    """Si se prepara el fichero del 390 (`ficheros_aeat.hacer_anual`). De quien ha cerrado presentando un 303 cada mes, no: lleva las devoluciones de cada mes (casilla 96)."""
    return toca_390(datos) and not datos["anual"] and not datos["mensual"]


def _con_lo_presentado(p, a_cero=False):
    """El 390 tiene que sumar lo mismo que los cuatro 303, el 190, que los 111, y el 180, que los 115: Hacienda los compara. Aquí, los trimestres
    presentados con otro programa de los que hay justificante (`presentados`); los de este, si algo cambia después, ya tienen su aviso (`preparar`).
    `a_cero`: este negocio no presenta el 390."""
    from .libros import _eur

    sale, del_303 = [], (("303", "390", "46", lambda q, _: p["modelos"][q - 1][0], "ventas o facturas"),)
    for trimestral, anual_, casilla, hacer, que in (*(() if a_cero or por_el_sii(p["datos"]) else del_303),
                                                    ("111", "190", "30", ret.modelo_111, "nóminas o facturas de profesionales"),
                                                    ("115", "180", "05", ret.modelo_115, "facturas del alquiler")):
        hay = {q: (c[trimestral].get(casilla, 0), hacer(q, p["gastos"])[casilla]) for q, c in sorted(p["hecho"].items()) if c.get(trimestral) and c.get("externo")}
        if mal := [q for q, (era, es) in hay.items() if abs(era - es) > presentados.CASI]:
            def de_la_46(q):  # el 390 suma los resultados de cada trimestre, y lo que la persona conoce es lo que salió después de compensar
                c = p["hecho"][q][trimestral]
                return ", antes de restar lo que venía a compensar" if casilla == "46" and abs(c.get("71", c.get("46", 0)) - c.get("46", 0)) > .005 else ""
            sale.append(f"El {anual_} no sale igual que los {trimestral} presentados ({', '.join(f'{q}T: {_eur(hay[q][0])} presentado{de_la_46(q)}, {_eur(hay[q][1])} aquí' for q in mal)}). "
                        f"Hacienda los compara: mira si faltan aquí {que}, o si hay que rectificar el {trimestral}.")
    return sale


def ficheros_anual(b, año):
    """Escribe el resumen del año, el libro de provisiones y suplidos si hay (`a["libro_fondos"]`) y, si hay 390 que presentar, su fichero para
    la sede (`a["fichero_390"]`; si no se puede o no toca, `a["problemas_aeat"]` dice por qué)."""
    from . import ficheros_aeat
    from .anual import resumen_anual

    a = anual(b, año)
    salida = b.carpeta / "trimestres"
    carpeta_privada(salida)
    f = salida / f"Año {año}.xlsx"
    resumen_anual(f, b.negocio, año, a["390"], a["347"], a["avisos"],
                  _bienes_del_año(a["preparado"]["bienes"], año, bool(a["preparado"]["actividad_modulos"])), a["190"], a["184"], atribucion.presentados(a["preparado"]),
                  bool(sin_390(a["preparado"]["datos"])))
    a["libro_fondos"] = fondos.fichero(b, año, salida)
    a["fichero_390"], a["problemas_aeat"] = ficheros_aeat.escribir_anual(b, año)
    if a["fichero_390"] and any(x["modelo"] == "390" and x["filas"] for x in a["sustituir"]):
        a["problemas_aeat"].insert(0, f"El 390 de {año} ya consta como presentado: para cambiarlo hace falta el sustitutivo, en «Corregir lo presentado».")
    a["problemas_aeat"] += ficheros_aeat._quitar_viejos(sustitutivas.de_mas(b, año))
    preparado.del_año(b, año, a, [f, a["libro_fondos"], a["fichero_390"]], faltan=a["problemas_aeat"])
    return a, f


def _bienes_del_año(bienes, año, de_modulos=False):
    """La amortización de cada bien ese año, por trimestres. `de_modulos`: con el coeficiente máximo de la Orden de módulos, que es con
    el que se resta en la renta de quien va en módulos (no con la tabla de estimación directa, ni de una vez)."""
    sale = []
    for x in modulos.con_su_tabla(bienes) if de_modulos else bienes:
        c = inversiones.cuotas(x, año)
        fin = inversiones.acumulado(x, date(año, 12, 31))
        if fin or x["desde"].year <= año:
            sale.append({"id": x["id"], "nombre": x["nombre"], "clase": inversiones.CLASES[x["clase"]][0], "desde": x["desde"].isoformat(), "valor": x["valor"],
                         "porcentaje": 100 if x["escaso"] else x["porcentaje"], "afecto": x["afecto"], "trimestres": c, "año": round(sum(c), 2),
                         "gasto": round(sum(c) * x["afecto"] / 100, 2), "acumulado": fin, "pendiente": round(x["valor"] - fin, 2)})
    return sale


def _para_vender(ingresos):
    """[{numero, quien}] de las facturas de venta del año, las últimas primero: para decir con cuál se vendió un bien."""
    sale = {x["numero"]: " · ".join(t for t in (x["nombre"] or x["nif"] or "", fecha_escrita(x["fecha"])) if t) for x in ingresos if x["numero"] and x["base"] > 0}
    return [{"numero": n, "quien": q} for n, q in reversed(sale.items())]


@quieta
def ver_anual(b, año):
    """Lo que enseña la pantalla del año."""
    from .anual import IMPORTANTES_390, TITULOS_390
    from .terceros import PROVINCIAS

    a, crudos = anual(b, año), b.bienes
    p, m = a["preparado"], a["390"]

    def lineas(c):
        return [{"fecha": x.get("fecha", ""), "numero": x.get("numero", ""), "nombre": x["nombre"], "importe": n, "de": x.get("de", ""),
                 "id": "" if x.get("sin_factura") else x.get("id", "")} for x, n in m.lineas.get(c, ())]
    return {"negocio": b.negocio["nombre"], "año": año, "años": list(AÑOS), "version": crudos["version"], "avisos": a["avisos"], "graves": a["graves"],
            "graves_llanos": [_llano(x) for _, x in a["graves"]], "graves_donde": [donde.de(x, año, 0, p) for _, x in a["graves"]], "llano": _nombre_llano("390"), "frase": _frase_390(), "sin390": (sin := sin_390(p["datos"])) and sin + ".",
            "sin390_llano": sin and _llano(sin + "."), "fichero_390": con_fichero_390(p["datos"]),
            "casillas": [{"casilla": c, "texto": t, "importe": m.get(c, 0), "importante": c in IMPORTANTES_390, "lineas": lineas(c)}
                         for c, t in TITULOS_390 if m.get(c) or c in IMPORTANTES_390],
            "sustituir": sustitutivas.ver(a["sustituir"], año), "preparado": preparado.ver_año(b, año, a), "falta_nombre": falta_nombre(b, p["datos"]),
            "terceros": [{k: d[k] for k in ("nif", "operador", "pais", "nombre", "clave", "local", "caja", "isp", "alquiler", "trimestres", "anual", "total", "cobrado",
                                            "metalico", "provincia", "propuesta")} for d in a["347"]],
            "locales": b.terceros.get("locales") or {},
            "provincias": PROVINCIAS,
            "terceros_version": b.terceros["version"], "declarante": _declarante(b), "errores_347": _errores_347(b, a["347"]),
            "sociedad": bool(p["datos"].get("sociedad")), "atribucion": bool(p["datos"].get("atribucion")), "con_prorrata": bool(p.get("prorrata")), **_participes(b, a),
            **_perceptores(b, año, a),
            "bienes": crudos["lista"], "amortizacion": _bienes_del_año(p["bienes"], año, bool(p["actividad_modulos"])), "errores": p["errores_bienes"], "propuestas": p["propuestas"],
            "clases": {k: {"nombre": v[0], "maximo": v[1], "minimo": round(100 / v[2], 2), "identificador": inversiones.IDENTIFICADOR.get(k, "")}
                       for k, v in inversiones.tabla(p["datos"]["sociedad"] or p["datos"]["normal"]).items()},
            "motivos": inversiones.MOTIVOS, "ventas": _para_vender(p["ingresos"]),
            "escaso": inversiones.ESCASO, "hoja_version": b.hoja(año)["version"], "renta_version": a_la_vez.corta(b.hoja(año).get("renta") or {}), "conviene": conviene.comparar(b, año, p), **_renta(b, año, p)}


def _participes(b, a):
    """Lo del 184 para la pantalla del año: {de_varios: lo ganado y lo de cada uno, sin_184: por qué no se puede, errores_184: lo que falta}."""
    from .niveles import frase

    r = a["184"]
    return {"sin_184": a["sin_184"], "errores_184": atribucion.errores_184(_declarante(b), r) if r else [], "frase_184": frase("184", {}, 0),
            "de_varios": r and {k: v for k, v in r.items() if k != "socios"} | {
                "regimen": atribucion.REGIMENES[r["regimen"]], "socios": [{k: v for k, v in x.items() if k not in ("domicilio", "provincia")} for x in r["socios"]]}}


def _renta(b, año, p):
    """La renta del año para la pantalla: {renta} o, si no se puede, {renta: None, sin_renta: por qué}."""
    from . import renta

    if p["datos"].get("sociedad"):
        return {"renta": None, "sin_renta": "Es una sociedad: no hace la renta, sino el Impuesto sobre Sociedades (en «Contabilidad»)."}
    if p["datos"].get("atribucion"):
        return {"renta": None, "sin_renta": "Una comunidad de bienes o una sociedad civil no hace la renta: lo que gana lo declara cada uno en la suya, en el apartado del "
                                            "régimen de atribución de rentas. Lo que le toca a cada uno está arriba, en el modelo 184."}
    try:
        return {"renta": renta.vista(renta.calcular(b, año, p))}
    except ValueError as e:
        return {"renta": None, "sin_renta": f"No se puede preparar: {e}."}


def guardar_renta(b, año, version, crudo, visto=None):
    """`version`: la huella de lo que había en la renta (`renta_version`), que con la de toda la hoja no se podía guardar si alguien escribía en un trimestre; o esa.
    `visto`: {casilla: lo que había} de las que se han tocado; entonces solo cambian esas (`a_la_vez.solo_lo_tocado`)."""
    from . import renta

    datos = renta.limpiar(crudo)
    with _turno, b.turno():
        hoja = b.hoja(año)
        if visto is not None:
            try:
                datos = renta.limpiar(a_la_vez.solo_lo_tocado({"renta": hoja.get("renta") or {}}, {"renta": datos}, {"renta": visto})["renta"])
            except a_la_vez.Choca as e:
                e.quien, e.cuando = (hoja.get("tocado") or {}).get("renta") or ("", "")
                raise
        elif version not in (hoja["version"], a_la_vez.corta(hoja.get("renta") or {})):
            raise Viejo
        b.guardar_hoja(año, hoja | {"renta": datos, "version": hoja["version"] + 1})


def guardar_bienes(b, version, crudo):
    """La lista entera, si sigue siendo la de esa versión. Devuelve la de lo guardado: lo que se lea después para contestar puede ser ya de otra persona."""
    import secrets

    lista = inversiones.limpiar(crudo)
    for x in lista:
        x["id"] = x["id"] or secrets.token_hex(4)
    with _turno, b.turno():
        if b.bienes["version"] != version:
            raise Viejo
        b.bienes = {"version": version + 1, "lista": lista}
        return b.bienes["version"]


def _declarante(b):
    """Quién declara, para los ficheros de la sede: el NIF del negocio y lo escrito en «Año»; el nombre, si no se ha escrito, el del
    negocio. El representante legal de una sociedad, para el 390; el correo, para el 190 y el 180."""
    d = b.terceros["declarante"]
    return {"nif": solo_codigo_nif(b.negocio["nif"]), "nombre": d.get("nombre") or b.negocio["nombre"], "telefono": d.get("telefono", ""),
            "contacto": d.get("contacto", ""), "correo": d.get("correo", ""), "representante": d.get("representante", ""),
            "nif_representante": solo_codigo_nif(d.get("nif_representante", "")), "cnae": "".join(c for c in d.get("cnae", "") if c.isdigit())[:4]}


def _errores_347(b, terceros):
    from .anual import errores_347

    return errores_347(_declarante(b), terceros) if terceros else []


def _perceptores(b, año, a):
    """Lo del 190 y el 180 para la pantalla: cada perceptor con lo escrito de él y lo que le falta, y las casillas que hay que enseñar."""
    alquiler = [f for f in a["190"] if f["modelo"] == "180"]
    return {"perceptores": [{k: f[k] for k in ("modelo", "clave", "subclave", "clase", "de_oficio", "nif", "nombre", "importe", "retencion", "escrito")}
                            | {"cual": informativas.cual(f), "local": f.get("local", 0), "faltan": informativas.faltan(f, f["escrito"], año)} for f in a["190"]],
            "campos": [{"dato": dato, "que": "opciones" if isinstance(que, dict) else que, "opciones": sorted(que.items()) if isinstance(que, dict) else [],
                        "texto": texto, "para": para, "raro": raro} for dato, que, texto, para, raro in informativas.CAMPOS] if a["190"] else [],
            "municipios": informativas.municipios({f["escrito"].get("local_provincia") for f in alquiler}),
            "vias": sorted(x.capitalize() for x in informativas.domicilios()["vias"]) if alquiler else [],
            "errores_190": _errores_informativa(b, año, a, "190"), "errores_180": _errores_informativa(b, año, a, "180")}


def faltan_del_año(b, año, a, modelos):
    """De esos modelos del año (`a`, de `anual`), los que aún no se pueden hacer porque faltan datos: los de quien declara o los de cada uno."""
    return [m for m in modelos if (_errores_347(b, a["347"]) if m == "347" else _errores_informativa(b, año, a, m) if m in ("190", "180") else
                                   a["184"] and atribucion.errores_184(_declarante(b), a["184"]))]


def falta_nombre(b, datos):
    """Si no se sabe cómo se llama quien declara, con los apellidos aparte: sin eso no sale ningún fichero de los modelos de una persona (`ficheros_aeat._nombre`)."""
    from .ficheros_aeat import NoSeHace, _nombre

    try:
        _nombre(_declarante(b), bool(datos.get("sociedad") or datos.get("atribucion")))
    except NoSeHace:
        return True
    return False


def _errores_informativa(b, año, a, modelo):
    """Lo que falta para el fichero del 190 o del 180; vacía si no hay a quién declarar."""
    suyos = [(f, f["escrito"]) for f in a["190"] if f["modelo"] == modelo]
    return informativas.errores(año, _declarante(b), suyos) if suyos else []


def guardar_terceros(b, version, provincias, declarante, locales=None, perceptores=None, año=None, visto=None):
    """`locales`: {NIF: True o False}, si el alquiler de ese proveedor es el del local del negocio; sin él, se deja lo que hubiera.
    `perceptores`: {NIF: {dato: valor}}, lo del 190 y el 180 de quien sale en la pantalla de ese `año` (`informativas.juntar`).
    `provincias`: {NIF: código}, las de los que salen en la pantalla de ese año. Las demás se quedan como estaban (son de todos los
    años: antes, guardar el teléfono desde otro año borraba las de este); la que llega vacía se quita.
    `visto`: {parte: {casilla: lo que había}} de lo que se ha tocado (de un perceptor, «NIF|dato»); entonces solo cambia eso, y no estorba lo que otra persona escriba en lo demás."""
    from .terceros import PROVINCIAS

    limpio = {solo_codigo_nif(k): str(v) for k, v in provincias.items()}
    quien = {k: str(declarante.get(k, ""))[:60].strip() for k in ("nombre", "telefono", "contacto", "correo", "representante", "nif_representante", "cnae")}
    with _turno, b.turno():
        antes = b.terceros
        if visto is not None:
            suyas = {n: informativas.escrito(antes.get("perceptores") or {}, n, año) for n in {c.partition("|")[0] for c in visto.get("perceptores") or {}}}
            sueltas = lambda fichas: {f"{n}|{k}": v for n, x in fichas.items() for k, v in x.items()}  # noqa: E731
            try:
                juntos = a_la_vez.solo_lo_tocado(
                    {"declarante": _declarante(b), "provincias": antes.get("provincias") or {}, "locales": antes.get("locales") or {}, "perceptores": sueltas(suyas)},
                    {"declarante": quien, "provincias": limpio, "locales": locales or {}, "perceptores": sueltas({n: informativas.limpiar(x) for n, x in (perceptores or {}).items()})}, visto)
            except a_la_vez.Choca as e:
                e.quien, e.cuando = (antes.get("tocado") or {}).get(e.partes[0][0]) or ("", "")
                raise
            quien = (antes.get("declarante") or {}) | {k: quien[k] for k in visto.get("declarante") or {} if k in quien}  # sin el nombre del negocio, que solo sale mientras falta el suyo
            limpio, locales = juntos["provincias"], juntos["locales"]
            perceptores = {n: {c.partition("|")[2]: v for c, v in juntos["perceptores"].items() if c.startswith(f"{n}|")} for n in suyas}
        elif antes["version"] != version:
            raise Viejo
        version = antes["version"]
        juntas = {k: v for k, v in ((antes.get("provincias") or {}) | limpio).items() if v in PROVINCIAS}
        nuevo = {"version": version + 1, "provincias": juntas, "declarante": quien, "locales": antes.get("locales") or {}}
        if locales is not None:
            nuevo["locales"] = {solo_codigo_nif(k): bool(v) for k, v in locales.items() if isinstance(v, bool)}
        if suyos := informativas.juntar(antes.get("perceptores") or {}, perceptores or {}, año):
            nuevo["perceptores"] = suyos
        if (b.persona or antes.get("tocado")) and (tocado := a_la_vez.apuntar(antes, nuevo | {"tocado": antes.get("tocado")}, b.persona)):
            nuevo["tocado"] = tocado  # quién y cuándo cambió cada parte, como en la hoja del año
        b.terceros = nuevo


def fichero_informativa(b, año, modelo, sustituye=None):
    """Escribe el fichero del 347, del 190, del 180 o del 184 para la sede de Hacienda. Devuelve (fichero, errores): con errores no hay fichero. `sustituye`:
    (su número, el de la que se presentó), si es el de una sustitutiva (`sustitutivas.fichero`)."""
    from . import ficheros_aeat
    from .anual import errores_347, fichero_347
    from .version import Caducada, comprobar

    try:
        comprobar()
    except Caducada as e:
        return None, [str(e)]
    a = anual(b, año)
    quien = _declarante(b)
    if modelo == "184":
        lista, mal, hacer = a["184"], atribucion.errores_184(quien, a["184"]) if a["184"] else [], atribucion.fichero_184
        nadie = f"184: {a['sin_184'] or 'solo lo presentan las comunidades de bienes y las sociedades civiles.'}"
    elif modelo == "347":
        lista, mal, hacer = a["347"], errores_347(quien, a["347"]), fichero_347
        nadie = "Nadie pasa de 3.005,06 € este año: no hay 347 que presentar."
    else:
        lista, mal = [(f, f["escrito"]) for f in a["190"] if f["modelo"] == modelo], _errores_informativa(b, año, a, modelo)
        hacer = informativas.fichero_190 if modelo == "190" else informativas.fichero_180
        nadie = ("No hay sueldos ni profesionales con retención" if modelo == "190" else "No hay alquileres con retención") + f" este año: no hay {modelo} que presentar."
    salida = b.carpeta / "trimestres"
    f = sustitutivas.ruta(b, año, modelo) if sustituye else salida / f"{año}_{modelo}.{modelo}"
    if mal or not lista:  # el de una preparación anterior ya no corresponde: no se queda en la carpeta
        return None, (mal if lista else [nadie]) + ficheros_aeat._quitar_viejos({f})
    try:
        contenido = hacer(año, quien, lista, sustituye)
    except ficheros_aeat.NoSeHace as e:
        return None, [f"{modelo}: {e}"] + ficheros_aeat._quitar_viejos({f})
    carpeta_privada(salida)
    f.write_bytes(contenido)
    if not sustituye:
        preparado.del_año(b, año, a, [f], modelo)
    return f, []
