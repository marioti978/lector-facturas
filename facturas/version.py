"""La versión del programa y lo que cambia en cada una.

Es una sola para todo: va en cada registro VERI*FACTU (bloque SistemaInformatico), en la declaración responsable, en los ficheros para
la sede de la AEAT y en el registro de fallos. Cada versión que emite facturas lleva su propia declaración responsable (art. 13 del
RD 1007/2023): al subir la versión, la de la anterior deja de valer y hay que suscribir otra antes de emitir en producción.

Para sacar una versión: añadir arriba de `CAMBIOS` su número, la fecha y lo que cambia contado para quien usa el programa (qué hace
ahora, no cómo está hecho). El número es «mayor.menor»: menor para mejoras y arreglos; mayor si quien lo usa tiene que hacer algo
(por ejemplo, un formato de datos que la versión anterior ya no abre)."""

import json
import os
import re
from pathlib import Path
from . import privado

NOMBRE, CODIGO = (
    "Asiento",
    "AS",
)  # nombre del sistema informático y su código en la declaración y en los registros

# cómo se llama al programa desde un terminal: en Windows, con el instalador, «Asiento.cmd»
ORDEN = "Asiento.cmd" if os.name == "nt" else "python -m facturas"

# Lo que dice el programa de todo lo que saca (Excel, pantallas, órdenes): la misma frase en todas partes. Las pantallas la llevan
# escrita en su HTML (las pruebas comprueban que es esta). No va en lo que es de otros: los ficheros para la sede, la factura emitida,
# la declaración responsable, el depósito ni el portal del cliente (allí el que aconseja es el despacho).
AVISO = "Borrador para revisar: no es asesoría fiscal ni contable, y el programa no presenta nada."

# (versión, fecha, [cambios]), de la más nueva a la más vieja
CAMBIOS = (
    (
        "1.0",
        "2026-12-24",
        (
            "Antes de abrir tus carpetas con esta versión, actualiza todos los ordenadores que las usen: las que se abren con ella ya no las abre la 0.3. De "
            "cada una se guarda antes una copia.",
            "Cuatro negocios inventados, con todo puesto hasta hoy, para ver el programa y probar lo que quieras sin miedo: están en la página de entrada, y se "
            "pueden empezar de cero.",
            "Tu Excel entra como lo llevas: en una hoja o en varias, con los ingresos y los gastos juntos o separados, y el IVA en euros o en tanto por ciento. "
            "También lo de Contasimple. Al acabar se dice qué no se ha podido traer y por qué, y todo se puede deshacer.",
            "Dos personas pueden trabajar a la vez en el mismo negocio, también desde dos ordenadores. Si tocan lo mismo, se dice quién lo cambió, cuándo y qué "
            "pone ahora, y se elige: nada se pisa sin preguntar.",
            "Cada aviso lleva a donde se arregla. Lo que preparas para presentar queda dicho debajo de su botón, con lo que le faltaba, y avisa si después "
            "cambia algo. El 390, el 347, la renta y los demás resúmenes se marcan como presentados uno a uno, y quitar una marca avisa de lo que se perdería.",
            "Si el negocio empieza o cierra a mitad de año, escribe el día una vez y no se te pide nada de antes ni de después, salvo lo que hay que presentar "
            "igual. Tu actividad se busca por su oficio. Un tique sin tu NIF cuenta como gasto entero, sin restar su IVA.",
            "Banco: un fichero que no cuadra con sus propios saldos no entra, y se dice en qué movimiento falla. Los pagos a Hacienda se reconocen, y un recibo "
            "devuelto o un traspaso entre tus cuentas se anula solo con su otro movimiento. Lo que decides se puede deshacer.",
            "Emitir: cada cliente sale con su IVA de siempre, los precios se pueden escribir con el IVA incluido y el programa pregunta antes de emitir algo "
            "raro. La numeración sigue a la que traías, y una factura hecha con otro programa también se rectifica aquí. El certificado para enviar a Hacienda "
            "es el fichero .p12 o .pfx de siempre.",
            "Al leer facturas también se para la que lleva el NIF de un proveedor que ya conoces y el nombre de otra empresa, o al revés, y la que tiene mal "
            "leída una cifra del número.",
            "Contabilidad: cada apartado se guarda por su cuenta, y arriba sale lo que falta por mirar. El diario se ve en pantalla, con buscador, y hay una "
            "lista de lo que falta para cerrar el año. En una sociedad, el reparto que acuerda la junta llega a todos los papeles, la certificación sale entera "
            "y, si cambia algo de un 200 ya presentado, se dice qué.",
            "Despachos: las personas, los clientes y la marca se llevan desde la página de entrada. Subir la cuota de un cliente no toca los meses atrasados. "
            "El abono de una remesa y los recibos devueltos se dicen una vez, en el banco o en los honorarios. Lo que un cliente manda por su portal se cuenta "
            "hasta que se lee.",
            "Más seguro: la carpeta de quien deja de ser cliente solo la abre un titular, un fichero que se corta mientras se manda no entra a medias y el "
            "asistente de IA ya no recibe datos de salud.",
            "Se maneja mejor con el teclado y con un lector de pantalla. En el móvil, las fotos de una factura de varias hojas no se pierden si se cierra la "
            "página.",
        ),
    ),
    (
        "0.3",
        "2026-12-24",
        (
            "Cuatro maneras de verlo, según lo que sepas: «Paso a paso», «Sencillo», «Completo» y «Profesional». Cambia lo que se ve y cómo se dice, "
            "nunca las cuentas ni los avisos. Se elige la primera vez y se cambia cuando quieras.",
            "«Para decidir»: en una sola lista, todo lo que espera a una persona, de lo más urgente a lo menos. Con Ctrl + K, en cualquier pantalla, "
            "se busca una factura o se va a otra pantalla. Y un aspecto nuevo, de día y de noche.",
            "Empezar es más fácil: la carpeta se elige en una lista, las facturas se añaden o se arrastran a la pantalla, y también se mandan fotos "
            "desde el móvil, en la misma wifi, con un código QR. Hay instalador para Windows.",
            "Leer facturas sin gastar nada: las que llevan texto se leen sin ningún modelo de IA cuando los datos están claros. Lo que falta por leer "
            "se lee desde «Facturas». Un PDF con varias facturas se separa, y se comprueban más cosas antes de dar una por buena.",
            "Si antes lo llevaba otro programa o una gestoría, «Venir de otro programa» trae lo ya presentado y los libros, y dice si cuadran antes de "
            "guardar nada. Un año nuevo empieza con los datos del negocio del anterior.",
            "Corregir lo ya presentado: si algo cambia después, el programa dice qué declaración hay que corregir y cómo, y prepara su fichero. En el "
            "349, un NIF o un importe cambiado se rectifica en el siguiente, pero solo de lo que marques como presentado desde esta versión. Las "
            "facturas que llegan tarde van al trimestre que les toca.",
            "Más casos en los impuestos: importaciones, inversión del sujeto pasivo, compras a agricultores, negocios exentos y agrícolas, comunidades "
            "de bienes y sociedades civiles (modelo 184), el modelo 309 y la declaración anual del IVA que empieza en 2027. En módulos, avisa de los "
            "límites y compara con la estimación directa.",
            "Ficheros para la sede también del 309, el 390, el 190 y el 180, este con varios locales del mismo dueño. El 347 separa lo que va "
            "en líneas aparte, como el alquiler del local o el efectivo.",
            "Plazos: el 111 y el 115 del 4.º trimestre vencen el 20 de enero, no el 30 como decía la versión anterior. Lo vencido sin marcar como "
            "presentado sale en rojo, y los plazos se pueden llevar a tu calendario.",
            "Cobros: lo que te debe cada cliente, con lo que ya entró en el banco y un recordatorio para copiar. Si un cliente no paga, la factura "
            "que recupera el IVA, también en el criterio de caja. Y las provisiones de fondos y los suplidos, aparte de tus ingresos.",
            "Banco: extractos de N26, Revolut, Wise, Qonto y PayPal, y aviso si faltan movimientos. Bienes de inversión: su libro y su venta. El SII, "
            "también para quien lo lleva porque quiere.",
            "«Tamaño», al pie del menú: la letra, las casillas y los botones, más grandes o más pequeños, en todas las pantallas a la vez; sin elegir, "
            "según tu monitor. En uno ancho se ve más de una vez (los modelos, de dos en dos) y, en el móvil, cada línea de una tabla va en su ficha.",
            "Si los datos de una carpeta se estropean, el programa recupera lo que se puede leer y completa lo demás con la última copia buena.",
            "Cada versión vale seis meses. Un mes antes lo avisa; después no saca ficheros para la sede ni manda nada por el SII hasta que la "
            "actualices. Los borradores y emitir facturas siguen.",
        ),
    ),
    (
        "0.2",
        "2026-12-20",
        (
            "El programa se llama Asiento (código AS en los registros VERI*FACTU y en la declaración responsable). Por dentro y en el "
            "terminal sigue siendo «python -m facturas».",
        ),
    ),
    (
        "0.1",
        "2026-12-19",
        (
            "Facturas recibidas: lectura de PDF, escaneos y factura electrónica (Facturae, UBL, CII y Factur-X), comprobación y revisión "
            "por una persona; lo aprobado enseña a la ficha de cada proveedor. Los PDF y escaneos, con la API de Claude o, sin que "
            "salgan del ordenador, con un modelo local de Ollama.",
            "Impuestos en borrador: 303, 130 o 131, 111, 115 y 349 de cada trimestre, y 390, 347, 190 y 180 del año, con los libros "
            "registro en el formato de Hacienda; ficheros del 303, 130, 111 y 115 para importar en la sede y su validación con la AEAT. "
            "Nada se presenta. Quien lleva el SII manda sus facturas expedidas y recibidas a la AEAT con «python -m facturas sii» (altas, "
            "cambios y bajas, con su plazo) y tiene su 303 de cada mes, con el resumen del año en el de diciembre.",
            "Estimación directa normal y simplificada, recargo de equivalencia, módulos (estimación objetiva e IVA simplificado), prorrata del IVA (general y especial, con la "
            "regularización del 4.º trimestre y de los bienes de inversión), criterio de caja (IVA al cobrar y al pagar) y las reglas de "
            "2027 del RDL 43/2026.",
            "Bienes de inversión y su amortización, banco (extracto y conciliación) y tesorería. Almacén: artículos para emitir, existencias a "
            "precio medio y su valor al cierre en la contabilidad y en la renta.",
            "Renta (modelo 100) de autónomos: el apartado de la actividad con sus casillas, retenciones y pagos del 130, y una estimación de "
            "la cuota con las escalas estatal y de cada comunidad de régimen común, planes de pensiones, donativos, maternidad, familia numerosa, "
            "tributación conjunta y las deducciones autonómicas que se pueden calcular (las demás de la comunidad, en una lista).",
            "Emitir facturas con VERI*FACTU: numeración por serie, registros encadenados, PDF con QR, retención de IRPF, presupuestos que se pasan a factura, facturas que se repiten cada mes, trimestre o año, ventas por la ventanilla única de la UE (369), anular y rectificar, y envío a la "
            "AEAT con el certificado del negocio. Las completas, también en Facturae 3.2.2 firmada (para FACe y otras empresas) y en UBL para la solución pública de "
            "facturación electrónica de la AEAT (enviar, cobro, impago y anular; de momento, en su entorno de pruebas). Las que llegan por la SPFE se "
            "consultan, se descargan a «Facturas» y se comunica su pago o su rechazo («Recibidas por la SPFE»).",
            "Contabilidad por partida doble, sociedades (borradores del 200 y del 202), cuentas anuales de pymes y su depósito digital.",
            "Despacho: clientes, usuarios, tablero por urgencia, portal del cliente, agente de IA por MCP que solo propone y cierre del año; "
            "los honorarios de cada cliente, facturados desde la carpeta del despacho y cobrados por remesa SEPA, con lo que falta por cobrar.",
            "Copias de los datos, formato con migraciones, registro de fallos sin datos de clientes y puerta del programa sin terminal.",
        ),
    ),
)

VERSION, FECHA = CAMBIOS[0][0], CAMBIOS[0][1]

# Cuánto vale una versión: las normas, los modelos y sus diseños cambian (cada año y a veces a mitad), y un programa de escritorio no se
# actualiza solo. Pasado ese tiempo no saca nada para la sede ni manda nada a la AEAT (los borradores en pantalla y en Excel, sí, con el
# aviso); emitir facturas sigue (un negocio no puede quedarse sin facturar), con el aviso. Se avisa un mes antes.
MESES_DE_VALIDEZ = 6
AVISO_DIAS = 30


class Caducada(Exception):
    """Esta versión ya no vale para sacar ficheros para la sede ni mandar nada a la AEAT."""


def vale_hasta(fecha=None):
    """El último día en que vale la versión de esa fecha (la de esta, si no se dice): seis meses después, el mismo día o el último del mes."""
    import calendar
    from datetime import date

    d = date.fromisoformat(fecha or FECHA)
    m = d.month - 1 + MESES_DE_VALIDEZ
    año, mes = d.year + m // 12, m % 12 + 1
    return date(año, mes, min(d.day, calendar.monthrange(año, mes)[1]))


def caducidad(hoy=None):
    """None si queda más de un mes; si no, el aviso: lo que queda o que ya no vale."""
    from datetime import date

    hoy = hoy or date.today()
    fin = vale_hasta()
    if hoy > fin:
        return (f"Esta versión de {NOMBRE} ({VERSION}) caducó el {fin:%d-%m-%Y}: puede que no lleve los cambios de las normas o de los "
                "modelos desde entonces. Hasta que la actualices no saca ficheros para la sede ni manda nada a la AEAT; los borradores y "
                "emitir facturas siguen, pero revísalos con más cuidado.")
    if (fin - hoy).days <= AVISO_DIAS:
        return (f"Esta versión de {NOMBRE} ({VERSION}) vale hasta el {fin:%d-%m-%Y}: actualízala antes. Después no sacará ficheros "
                "para la sede ni mandará nada a la AEAT.")
    return None


def comprobar(hoy=None):
    """Lanza Caducada si la versión ya no vale (antes de sacar un fichero para la sede o mandar algo a la AEAT)."""
    from datetime import date

    hoy = hoy or date.today()
    if hoy > vale_hasta():
        raise Caducada(caducidad(hoy))


def _clave(v):
    return tuple(int(x) for x in v.split("."))


def valida(v):
    return bool(re.fullmatch(r"\d+\.\d+", str(v)))


def novedades(desde=None):
    """[(versión, fecha, cambios)] de las versiones posteriores a `desde` (todas si no se dice), de la más nueva a la más vieja."""
    if not desde or not valida(desde):
        return list(CAMBIOS)
    return [c for c in CAMBIOS if _clave(c[0]) > _clave(desde)]


def por_ver():
    """Lo nuevo desde la última versión abierta en este ordenador, para enseñarlo una vez en la puerta del programa. La primera vez
    que se abre no hay novedades (todo es nuevo). Se apunta en `<máquina>/version.json` (FACTURAS_MAQUINA o ~/.local/state/facturas)."""
    f = Path(os.environ.get("FACTURAS_MAQUINA") or Path.home() / ".local/state/facturas") / "version.json"
    try:
        vista = json.loads(f.read_text()).get("version")
    except (OSError, ValueError, AttributeError):
        vista = None
    if vista == VERSION:
        return []
    try:
        privado.carpeta(f.parent)
        privado.sustituir(f, json.dumps({"version": VERSION}))
    except OSError:
        return []  # sin poder apuntarlo, saldría cada vez: mejor no enseñarlo
    return novedades(vista) if vista and valida(vista) else []
