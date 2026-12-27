"""Las cuentas del Plan General de Contabilidad de pymes (RD 1515/2007) que usa el programa, y de qué cuenta es cada cosa.

`CUENTAS`: solo las que salen de lo que ya lleva el programa (facturas, ingresos, gastos sin factura, banco, bienes e IVA), con el nombre
del cuadro de cuentas, abreviado donde es muy largo. El cuadro entero está en `datos/cuentas.json` (de `scripts/cuentas_boe.py`): da nombre a
las que llegan en la apertura traída de otro programa o en un asiento de ajuste."""

import json
import re
from functools import lru_cache
from pathlib import Path

CUENTAS = {
    "100": "Capital social",
    "102": "Capital (del titular)",
    "112": "Reserva legal",
    "113": "Reservas voluntarias",
    "1148": "Reserva de capitalización",
    "1149": "Reserva de nivelación",
    "120": "Remanente",
    "121": "Resultados negativos de ejercicios anteriores",
    "129": "Resultado del ejercicio",
    "170": "Deudas a largo plazo con entidades de crédito",
    "211": "Construcciones",
    "213": "Maquinaria",
    "214": "Utillaje",
    "216": "Mobiliario",
    "217": "Equipos para procesos de información",
    "218": "Elementos de transporte",
    "219": "Otro inmovilizado material",
    "2811": "Amortización acumulada de construcciones",
    "2813": "Amortización acumulada de maquinaria",
    "2814": "Amortización acumulada de utillaje",
    "2816": "Amortización acumulada de mobiliario",
    "2817": "Amortización acumulada de equipos para procesos de información",
    "2818": "Amortización acumulada de elementos de transporte",
    "2819": "Amortización acumulada de otro inmovilizado material",
    "400": "Proveedores",
    "410": "Acreedores por prestaciones de servicios",
    "430": "Clientes",
    "438": "Anticipos de clientes",
    "440": "Deudores",
    "523": "Proveedores de inmovilizado a corto plazo",
    "465": "Remuneraciones pendientes de pago",
    "4700": "Hacienda Pública, deudora por IVA",
    "4709": "Hacienda Pública, deudora por devolución de impuestos",
    "472": "Hacienda Pública, IVA soportado",
    "4729": "IVA soportado pendiente de pago (criterio de caja)",
    "473": "Hacienda Pública, retenciones y pagos a cuenta",
    "4750": "Hacienda Pública, acreedora por IVA",
    "4751": "Hacienda Pública, acreedora por retenciones practicadas",
    "4752": "Hacienda Pública, acreedora por impuesto sobre sociedades",
    "479": "Pasivos por diferencias temporarias imponibles",
    "476": "Organismos de la Seguridad Social, acreedores",
    "477": "Hacienda Pública, IVA repercutido",
    "4779": "IVA repercutido pendiente de cobro (criterio de caja)",
    "4759": "Hacienda Pública, acreedora por el IVA de la ventanilla única (369)",
    "550": "Titular de la explotación",
    "551": "Cuenta corriente con socios y administradores",
    "555": "Partidas pendientes de aplicación",
    "570": "Caja, euros",
    "572": "Bancos, cuentas corrientes",
    "600": "Compras de mercaderías",
    "602": "Compras de otros aprovisionamientos",
    "621": "Arrendamientos y cánones",
    "622": "Reparaciones y conservación",
    "623": "Servicios de profesionales independientes",
    "625": "Primas de seguros",
    "626": "Servicios bancarios y similares",
    "628": "Suministros",
    "629": "Otros servicios",
    "6300": "Impuesto corriente",
    "6301": "Impuesto diferido",
    "631": "Otros tributos",
    "634": "Ajustes negativos en la imposición indirecta",
    "639": "Ajustes positivos en la imposición indirecta",
    "640": "Sueldos y salarios",
    "641": "Indemnizaciones",
    "642": "Seguridad Social a cargo de la empresa",
    "649": "Otros gastos sociales",
    "650": "Pérdidas de créditos comerciales incobrables",
    "662": "Intereses de deudas",
    "678": "Gastos excepcionales (donativos)",
    "681": "Amortización del inmovilizado material",
    "700": "Ventas de mercaderías",
    "705": "Prestaciones de servicios",
}

# tipo de gasto del programa (código de los libros de Hacienda) → cuenta de gasto
DE_GASTO = {
    "G01": "600",
    "G03": "602",
    "G04": "640",
    "G05": "642",
    "G45": "642",
    "G46": "642",
    "G47": "642",
    "G48": "642",
    "G07": "641",
    "G08": "629",
    "G10": "649",
    "G11": "629",
    "G12": "621",
    "G13": "622",
    "G14": "628",
    "G15": "628",
    "G16": "628",
    "G17": "629",
    "G18": "628",
    "G19": "623",
    "G20": "625",
    "G22": "629",
    "G44": "629",
    "G23": "662",
    "G24": "626",
    "G26": "631",
    "G28": "681",
    "G29": "681",
    "G30": "681",
    "G31": "681",
    "G32": "681",
    "G27": "681",
    "G34": "650",
    "G37": "629",
    "": "629",
}
# los de mercadería y aprovisionamientos se deben a «proveedores»; los demás, a «acreedores»
PROVEEDOR = {"G01", "G03"}
# las cuentas que se llevan por cada proveedor o cliente: también al cerrar el año y al abrir el siguiente, y con su subcuenta en otro programa (`enlace`)
POR_TERCERO = {"400", "410", "430", "438", "440", "523"}


def nif_de(tercero):
    """El NIF de un tercero «B00001156 Nombre SL» (como lo apunta `partidas`), o «» si no lo lleva."""
    primero = (tercero or "").split(" ", 1)[0]
    return primero if re.fullmatch(r"[A-Z0-9]{8,14}", primero) and any(c.isdigit() for c in primero) else ""


def de_ventas(epigrafe, codigo):
    """La cuenta de lo que cobra: la de servicios para profesionales, artistas y quien alquila locales (`codigo`, el de los libros) y, entre
    las actividades empresariales, para el hospedaje, las reparaciones, el transporte y los demás servicios (IAE 68, 69 y divisiones 7 a 9)."""
    return "705" if codigo in ("A01", "A04", "A05") or codigo == "A03" and epigrafe.startswith(("68", "69", "7", "8", "9")) else "700"


# clase de bien (bienes.CLASES) → (cuenta del bien, cuenta de su amortización acumulada)
DE_BIEN = {
    "edificio": ("211", "2811"),
    "nave": ("211", "2811"),
    "maquinaria": ("213", "2813"),
    "utiles": ("214", "2814"),
    "mobiliario": ("216", "2816"),
    "informatica": ("217", "2817"),
    "vehiculo": ("218", "2818"),
    "": ("219", "2819"),
}

# qué es una entrada de dinero (banco.ENTRADAS) → cuenta de la que sale
DE_ENTRADA = {
    "venta": "570",
    "cliente": "430",
    "cliente_antes": "430",
    "devolucion": "400",
    "hacienda": "4700",
    "propio": "550",
    "prestamo": "170",
    "otro": "555",
    "provision": "438",
    "suplido": "440",
    "capital": "100",
}
# y a qué cuenta va un cargo que no lleva factura (banco.SIN_FACTURA) y no es un gasto
DE_SALIDA = {
    "nomina": "465",
    "seguros": "476",
    "prestamo": "170",
    "socio": "551",
    "dividendo": "526",
    "devuelto": "400",
    "recibo_cliente": "430",
    "suplido": "440",
    "provision": "438",
}


@lru_cache(maxsize=1)
def _cuadro():
    return json.loads((Path(__file__).parent / "datos" / "cuentas.json").read_text(encoding="utf-8"))


def nombre(cuenta):
    """El de la cuenta o, si es una subcuenta, el de la cuenta de la que cuelga («4800001», «Gastos anticipados»). Si no es de ninguna, su número."""
    return next((n for largo in range(len(cuenta), 2, -1) if (n := CUENTAS.get(cuenta[:largo]) or _cuadro().get(cuenta[:largo]))), cuenta)


def existe(cuenta):
    """Si es una cuenta del plan, o una subcuenta de una de ellas."""
    return nombre(cuenta) != cuenta


def plan():
    """{cuenta: nombre} de las que se pueden escribir en un asiento, por orden: las del plan de pymes (grupos 1 a 7), con el nombre que se les da aquí."""
    return dict(sorted((c, n) for c, n in {**_cuadro(), **CUENTAS}.items() if c[0] in "1234567" and len(c) > 2))


def grupo(cuenta):
    return cuenta[0]
