"""Servidor MCP del despacho: el agente de IA del contable (Claude, ChatGPT, Copilot… cualquiera que hable MCP) consulta la cartera.

Lectura: lista de clientes, tablero, resumen de un cliente, facturas por estado y su texto, banco por explicar, borrador del trimestre y
de dónde sale cada casilla. Propuestas (`propuestas.py`): qué haría con una factura dudosa o un movimiento del banco; no cambian nada hasta
que una persona las acepta en la pantalla. Nunca aprueba, presenta, emite ni lee facturas nuevas con la API (eso gasta).
Cada llamada queda en el registro del despacho (`Despacho.apuntar`), y cada propuesta, con su sesión y conversación, en la del cliente.

Va por stdio (JSON-RPC, un mensaje por línea), como piden los agentes de escritorio: `python -m facturas mcp`. Sin dependencias.
Lo que devuelve sale hacia el proveedor de IA que use el contable: eso lo decide el despacho al conectarlo."""

import json
import re
import sys
import uuid
from contextlib import redirect_stdout
from datetime import date

from .despacho import PERMISOS, Despacho
from .trimestre import AÑOS
from .version import AVISO, VERSION

NOMBRE = "asiento"
PROTOCOLOS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

GUIA = """Programa de facturas, libros e impuestos de un despacho.
Para empezar, `revision_cartera` (qué mirar hoy, de lo más urgente a lo menos), `tablero` (toda la cartera: próximo plazo y lo
pendiente) o `listar_clientes`. Cada cliente se nombra por su `clave`.
`para_decidir` da, de un cliente, la misma cola de lo que espera a una persona que ve el contable en su pantalla.
`borrador_trimestre` da las casillas de los modelos (303 o 309, 130 o 131, 111, 115, 349, 369) de un trimestre; `explicar_casilla` lista las
facturas y apuntes que forman una casilla, para justificar cada cifra. `facturas` lista las facturas recibidas por estado
(«revisar» son las que debe decidir una persona, con sus motivos) y `texto_factura` su texto; `banco_pendiente`, los movimientos sin explicar.
Para ayudar a revisar, `proponer_factura` y `proponer_banco` dejan una PROPUESTA con su motivo: no cambia nada hasta que una persona la acepta
en la pantalla «Propuestas». `contabilidad` da la partida doble del año (balance, pérdidas y ganancias, sumas y saldos, mayor, diario y si cuadra con los modelos).
`renta` da la renta (modelo 100) de un autónomo: su actividad con las casillas y una estimación de la cuota.
`cierre_anual` da la lista de lo que hay que tener hecho para cerrar un año; `proponer_memoria` propone el texto de un apartado de
la memoria de una sociedad, `proponer_ajuste` un asiento de ajuste en la contabilidad y `proponer_dato` un dato del año. `pendiente_libros` dice qué falta en los libros de un año, y `proponer_libros` propone un gasto sin
factura, el tipo de gasto de un proveedor o el alta de un bien de inversión, también pendiente hasta que una persona lo acepta.
Mira con `propuestas` cuáles se aceptaron o rechazaron (con la nota de la persona) y aprende de ellas; retira las tuyas que ya no valgan con `retirar_propuesta`. Propón solo lo que puedas justificar con el texto de la factura o del banco; si dudas,
dilo en el motivo. Si te dan un identificador de la conversación, pásalo en `conversacion`.
En la contabilidad, 1148 es la reserva de capitalización (art. 25 de la ley del Impuesto sobre Sociedades) y 1149 la de nivelación (art.
105 de la misma ley), las dos indisponibles; 555 son partidas pendientes de aplicación (cargos del banco que nadie ha explicado).
Son borradores: los presenta el contable. Aprobar facturas, marcar un trimestre como presentado o emitir facturas solo se hace en la
pantalla del programa, por una persona. Nada de esto es asesoría fiscal. Los importes van en euros."""

CLIENTE = {"type": "string", "description": "clave del cliente, de listar_clientes"}
FECHA = {"type": "string", "description": "AAAA-MM-DD; por defecto, hoy"}
PERIODO = {
    "año": {"type": "integer", "description": f"ejercicio ({min(AÑOS)}-{max(AÑOS)})"},
    "trimestre": {"type": "integer", "minimum": 1, "maximum": 4},
}
SOLO_LEER = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

HERRAMIENTAS = [
    {
        "name": "listar_clientes",
        "title": "Clientes del despacho",
        "description": "Clientes del despacho con su clave, nombre y NIF.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "tablero",
        "title": "Tablero de la cartera",
        "description": "Por cada cliente: el próximo plazo (modelos e importes que saldrían) y lo que queda por mirar (facturas por revisar, banco sin explicar…).",
        "inputSchema": {"type": "object", "properties": {"fecha": FECHA}},
    },
    {
        "name": "revision_cartera",
        "title": "Qué mirar hoy en la cartera",
        "description": "Los clientes con algo que mirar, de lo más urgente a lo menos: plazos que vencen con avisos sin resolver, facturas y banco por revisar, "
                       "la contabilidad que no cuadra, peticiones al cliente sin contestar y lo que convendría pedirle. Cada alerta con su gravedad "
                       "(urgente, revisa, para_saber) y la pantalla donde se arregla.",
        "inputSchema": {"type": "object", "properties": {"fecha": FECHA, "todas": {"type": "boolean", "default": False,
                                                                                     "description": "también las alertas «para_saber»"}}},
    },
    {
        "name": "resumen_cliente",
        "title": "Resumen de un cliente",
        "description": "Plazos de los próximos dos meses y medio de un cliente, con lo que saldrá de cada modelo, y lo pendiente.",
        "inputSchema": {
            "type": "object",
            "properties": {"cliente": CLIENTE, "fecha": FECHA},
            "required": ["cliente"],
        },
    },
    {
        "name": "para_decidir",
        "title": "Lo que espera a una persona en un cliente",
        "description": "La misma cola que ve el contable en la pantalla «Para decidir», de lo más grave a lo menos: facturas por "
        "revisar, cargos y entradas del banco sin explicar, propuestas pendientes, avisos del trimestre que toca, plazos y lo demás. "
        "Cada cosa dice por qué está ahí, qué se propone y quién lo propone. Úsala para saber dónde ayudar con proponer_factura o proponer_banco.",
        "inputSchema": {
            "type": "object",
            "properties": {"cliente": CLIENTE, "fecha": FECHA},
            "required": ["cliente"],
        },
    },
    {
        "name": "facturas",
        "title": "Facturas recibidas",
        "description": "Facturas recibidas de un cliente en un estado: «revisar» (las decide una persona; con motivos), «sola» (pasó sola), «aprobada» o «apartada».",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cliente": CLIENTE,
                "estado": {
                    "type": "string",
                    "enum": ["revisar", "sola", "aprobada", "apartada"],
                    "default": "revisar",
                },
                "limite": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 50,
                },
            },
            "required": ["cliente"],
        },
    },
    {
        "name": "borrador_trimestre",
        "title": "Borrador del trimestre",
        "description": "Casillas de los modelos de un trimestre (303 o, si no lo presenta, 309; 130 o 131, 111, 115, 349, 369; en el 4.º, lo principal del 390), avisos de lo que no cuadra y si ya está presentado; y, "
        "de lo ya presentado que ahora sale distinto, qué cambia y cómo se corrige (rectificativa, complementaria o solicitud).",
        "inputSchema": {
            "type": "object",
            "properties": {"cliente": CLIENTE, **PERIODO},
            "required": ["cliente", "año", "trimestre"],
        },
    },
    {
        "name": "explicar_casilla",
        "title": "De dónde sale una casilla",
        "description": "Facturas y apuntes que forman una casilla de un modelo del trimestre, con su importe: la justificación de la cifra.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cliente": CLIENTE,
                **PERIODO,
                "modelo": {
                    "type": "string",
                    "description": "303, 309, 130, 131, 111, 115, 349 o 369",
                },
                "casilla": {
                    "type": "string",
                    "description": "número de casilla, por ejemplo 28 o 07",
                },
                "periodo": {
                    "type": "string",
                    "description": "solo si ese modelo es mensual (SII, 349): el mes, por ejemplo abril",
                },
                "de": {
                    "type": "string",
                    "description": "si hay varios de ese modelo (el 130 de cada uno de los que forman una comunidad de bienes, el 309 de cada clase de compra): cuál, como sale en borrador_trimestre",
                },
            },
            "required": ["cliente", "año", "trimestre", "modelo", "casilla"],
        },
    },
]
RENOMBRE = {"año": "anio"}  # nombre por dentro → nombre en el esquema que ve el agente
MOTIVO = {"type": "string", "description": "por qué lo propones, para la persona que decide (con lo que lo justifica)"}
CONVERSACION = {"type": "string", "description": "identificador de la conversación o tarea, si lo tienes, para poder rastrear la propuesta"}
PROPONER = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}
HERRAMIENTAS += [
    {"name": "portal_cliente", "title": "Portal del cliente",
     "description": "Lo pedido al cliente por su portal (pendiente, contestado o cerrado, con sus respuestas), lo último que ha mandado y lo que el programa "
                    "sugiere pedirle (facturas de cada mes que faltan, cargos del banco sin factura, extracto atrasado).",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE}, "required": ["cliente"]}},
    {"name": "proponer_peticion", "title": "Proponer pedir algo al cliente",
     "description": "Deja una propuesta de petición al cliente por su portal (texto para el cliente, claro y en su idioma). No se le pide nada hasta que una "
                    "persona del despacho la acepta.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "texto": {"type": "string", "minLength": 3, "maxLength": 500,
                                                                                     "description": "como mucho 500 caracteres: si hay más que pedir, varias peticiones"},
                                                      "motivo": MOTIVO, "conversacion": CONVERSACION},
                     "required": ["cliente", "texto", "motivo"]}},
    {"name": "contabilidad", "title": "Contabilidad por partida doble",
     "description": "La contabilidad del año, sacada de lo que ya lleva el programa (PGC de pymes): «comprobaciones» (si cuadra con el 303 y el 130, y avisos), "
                    "«balance», «pyg» (pérdidas y ganancias), «sumas» (sumas y saldos), «mayor» de una cuenta (con su saldo), «diario» (los asientos; con límite) "
                    "«impuesto» (sociedades: borrador del 200 y pagos fraccionados del 202) o «cuentas_anuales» (sociedades: modelo de pymes del Registro "
                    "Mercantil con los códigos de sus casillas, aplicación del resultado y la memoria, con lo que ya ha escrito una persona). "
                    "Solo estimación directa y régimen general de IVA.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "año": PERIODO["año"],
                                                      "que": {"type": "string", "enum": ["comprobaciones", "balance", "pyg", "sumas", "mayor", "diario", "impuesto", "cuentas_anuales", "deposito"]},
                                                      "cuenta": {"type": "string", "description": "con «mayor»: la cuenta, por ejemplo 572 o 410"},
                                                      "desde": {"type": "integer", "description": "con «diario»: primer asiento", "default": 1},
                                                      "limite": {"type": "integer", "minimum": 1, "maximum": 300, "default": 100}},
                     "required": ["cliente", "año", "que"]}},
    {"name": "pendiente_libros", "title": "Lo pendiente en los libros del año",
     "description": "De un año: proveedores con facturas y sin tipo de gasto, facturas marcadas como bien de inversión sin dar de alta, los gastos sin factura "
                    "ya apuntados por trimestre (a mano y desde el banco), los trimestres presentados, y los tipos de gasto y clases de bien que se pueden proponer.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "año": PERIODO["año"]}, "required": ["cliente", "año"]}},
    {"name": "proponer_libros", "title": "Proponer un apunte en los libros",
     "description": "Deja una propuesta para los libros: «gasto_sin_factura» (fecha, concepto, nombre, importe; nif y retención si es un sueldo), "
                    "«tipo_proveedor» (año, nif, concepto) o «alta_bien» (nombre, clase, fecha en que se empieza a usar; factura si sale de una, "
                    "y entonces el valor sin IVA se toma de ella; si no, valor; "
                    "porcentaje, afecto y escaso si no son los de siempre; identificador si es un vehículo o un inmueble). No cambia nada hasta que una persona la acepta. No apuntes a mano lo que ya "
                    "entra solo (facturas, cargos del banco marcados sin factura, amortizaciones de los bienes dados de alta).",
     "inputSchema": {"type": "object", "properties": {
         "cliente": CLIENTE, "accion": {"type": "string", "enum": ["gasto_sin_factura", "tipo_proveedor", "alta_bien"]},
         "fecha": {"type": "string", "description": "AAAA-MM-DD: del gasto, o en que el bien se empieza a usar"},
         "concepto": {"type": "string", "description": "código del tipo de gasto (de pendiente_libros)"},
         "nombre": {"type": "string"}, "importe": {"type": "number"}, "nif": {"type": "string"}, "retencion": {"type": "number"},
         "año": {"type": "integer"}, "clase": {"type": "string", "description": "clase del bien (de pendiente_libros)"}, "valor": {"type": "number"},
         "factura": {"type": "string", "description": "id de la factura del bien, si la hay"}, "porcentaje": {"type": "number"},
         "afecto": {"type": "number", "description": "% que se usa para el negocio (100 por defecto)"}, "escaso": {"type": "boolean"},
         "identificador": {"type": "string", "description": "la matrícula de un vehículo o la referencia catastral de un inmueble: las pide el libro de bienes de inversión"},
         "motivo": MOTIVO, "conversacion": CONVERSACION}, "required": ["cliente", "accion", "motivo"]}},
    {"name": "renta", "title": "Renta (modelo 100) de un autónomo",
     "description": "El apartado de la actividad del modelo 100 de un autónomo con sus casillas (estimación directa o módulos, reducciones del "
                    "art. 32), retenciones y pagos del 130, y una estimación de la cuota con lo escrito en la pantalla «Año» > «Renta» (comunidad, "
                    "familia, otras rentas, planes, donativos, maternidad, familia numerosa, conjunta). Si falta la comunidad, solo la actividad. "
                    "Úsalo para preparar la renta con el contable; se presenta en Renta WEB.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "año": PERIODO["año"]}, "required": ["cliente", "año"]}},
    {"name": "cierre_anual", "title": "Lista del cierre del año",
     "description": "Lo que hay que tener hecho para cerrar el año de un cliente, punto por punto (bien, falta o no aplica) con el detalle y la pantalla "
                    "donde se arregla: trimestres presentados, facturas y banco revisados, tipos de gasto, bienes, avisos, 390, 347, 190 y 180, si la contabilidad "
                    "cuadra y, en sociedades, el 200, las cuentas anuales, la memoria y el depósito. Úsalo para preparar el cierre con el contable.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "año": PERIODO["año"]}, "required": ["cliente", "año"]}},
    {"name": "proponer_memoria", "title": "Proponer el texto de un apartado de la memoria",
     "description": "Deja una propuesta con el texto entero de un apartado de la memoria de las cuentas anuales de una sociedad (por ejemplo, para "
                    "completar lo que va entre corchetes con lo que sepas por las facturas, el banco o la contabilidad). Mira antes el borrador con "
                    "contabilidad «cuentas_anuales». No usa datos que no tengas: si falta algo, déjalo entre corchetes. No cambia nada hasta que una "
                    "persona la acepta.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "año": PERIODO["año"],
                                                      "apartado": {"type": "string", "description": "el título del apartado, tal cual (por ejemplo «12. Operaciones con partes vinculadas»)"},
                                                      "texto": {"type": "string", "minLength": 10, "maxLength": 20000}, "motivo": MOTIVO, "conversacion": CONVERSACION},
                     "required": ["cliente", "año", "apartado", "texto", "motivo"]}},
    {"name": "proponer_ajuste", "title": "Proponer un asiento de ajuste en la contabilidad",
     "description": "Deja una propuesta de asiento de ajuste del año (periodificación, provisión, corrección de un error…): fecha AAAA-MM-DD del año, "
                    "concepto y líneas [{cuenta, debe, haber}] del Plan General de Contabilidad de pymes (grupos 1 a 7) que cuadren. Antes mira la "
                    "contabilidad («mayor», «sumas») para no repetir lo que ya sale solo de facturas, banco y bienes. En un autónomo, lo que mueve el "
                    "resultado no entra en los libros ni en el 130. En una sociedad entra en el 200, salvo con «no_deduce» (una multa o un recargo, art. 15 de la ley del "
                    "impuesto). No cambia nada hasta que una persona la acepta.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "año": PERIODO["año"], "fecha": {"type": "string"}, "concepto": {"type": "string"},
                                                      "apuntes": {"type": "array", "items": {"type": "object", "properties": {
                                                          "cuenta": {"type": "string"}, "debe": {"type": "number"}, "haber": {"type": "number"}}}},
                                                      "no_deduce": {"type": "boolean", "description": "en una sociedad: el gasto no se deduce en su impuesto (o el ingreso no tributa)"},
                                                      "motivo": MOTIVO, "conversacion": CONVERSACION},
                     "required": ["cliente", "año", "fecha", "concepto", "apuntes", "motivo"]}},
    {"name": "proponer_dato", "title": "Proponer un dato del año",
     "description": "Deja una propuesta para un dato de «Datos del año» de un cliente: epigrafe, inicio y constitucion (AAAA-MM-DD), capital, incn_anterior, "
                    "bases_negativas, plantilla, plantilla_antes, beneficio_anterior, pendiente, incremento_fp, bonificaciones, deducciones o donativos. "
                    "Solo si lo sabes por un documento o por la contabilidad; dilo en el motivo. No cambia nada hasta que una persona la acepta.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "año": PERIODO["año"], "campo": {"type": "string"}, "valor": {"type": "string"},
                                                      "motivo": MOTIVO, "conversacion": CONVERSACION},
                     "required": ["cliente", "año", "campo", "valor", "motivo"]}},
    {"name": "texto_factura", "title": "Texto de una factura",
     "description": "El texto leído de una factura recibida (del PDF o del escaneo), para comprobar sus datos antes de proponer nada.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "factura_id": {"type": "string"}}, "required": ["cliente", "factura_id"]}},
    {"name": "banco_pendiente", "title": "Banco por explicar",
     "description": "Movimientos del banco que nadie ha decidido: cargos sin factura clara («mirar», con hasta 3 opciones de facturas que suman el cargo) y entradas de dinero sin clasificar («cobro»). "
                    "De una entrada que puede ser el cobro de facturas que ha emitido el cliente, cuáles. También las clases de entrada y los tipos de "
                    "cargo sin factura que se pueden proponer.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "limite": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100}}, "required": ["cliente"]}},
    {"name": "cobros_pendientes", "title": "Facturas emitidas sin cobrar",
     "description": "Las facturas que ha emitido el cliente y de las que le deben algo (sin tiques ni honorarios), de la más antigua a la más nueva: a quién, "
                    "total (menos la retención y con sus rectificativas), lo que falta, lo cobrado hasta ahora, cuándo vence y los días que lleva vencida. "
                    "Cuenta lo del banco y lo marcado a mano. Sin plazo de cobro en «Datos para emitir» no se sabe cuáles están vencidas ni si se cobraron en el momento. "
                    "«recuperar_iva»: el IVA que se puede recuperar si sigue sin pagar, entre qué días («desde» y «hasta»; «puede»: ya hoy) o con qué "
                    "rectificativa se recuperó («hecha») y hasta qué día hay que comunicarlo a Hacienda («avisar»). La hace una persona en «Emitir».",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "limite": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100}}, "required": ["cliente"]}},
    {"name": "proponer_factura", "title": "Proponer qué hacer con una factura",
     "description": "Deja una propuesta para una factura por revisar: «aprobar» con los datos corregidos (solo los campos que cambian: emisor, nif_emisor, numero_factura, "
                    "fecha AAAA-MM-DD, iva [{base, tipo, cuota}], recargo, retencion, total y tique: true si es un tique o una factura simplificada sin el NIF del negocio, de la que no se "
                    "deduce el IVA) o «apartar» (no es un gasto del negocio). No cambia nada hasta que una persona la acepta. "
                    "El documento de una importación (DUA; su número es el MRN) lleva en «arancel» lo que se paga con él sin el IVA y no lleva NIF ni total.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "factura_id": {"type": "string"}, "accion": {"type": "string", "enum": ["aprobar", "apartar"]},
                                                      "datos": {"type": "object", "description": "con «aprobar»: los campos corregidos"}, "motivo": MOTIVO, "conversacion": CONVERSACION},
                     "required": ["cliente", "factura_id", "accion", "motivo"]}},
    {"name": "proponer_banco", "title": "Proponer qué es un movimiento del banco",
     "description": "Deja una propuesta para un movimiento de banco_pendiente: «unir» (el cargo paga estas facturas), «entrada» (qué es una entrada de dinero, con su clase) "
                    "o «sin_factura» (el cargo no lleva factura, con su tipo de gasto). No cambia nada hasta que una persona la acepta.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "movimiento_id": {"type": "integer"}, "accion": {"type": "string", "enum": ["unir", "entrada", "sin_factura"]},
                                                      "facturas": {"type": "array", "items": {"type": "string"}, "description": "con «unir»: ids de las facturas; con «entrada» y clase «cliente»: "
                                                                                                                       "números de las facturas emitidas que cobra (de cobros_pendientes)"},
                                                      "clase": {"type": "string", "description": "con «entrada»: una clave de «clases_entrada» de banco_pendiente (venta, cliente, cliente_antes, hacienda, propio…)"},
                                                      "gasto": {"type": "string", "description": "con «sin_factura»: una clave de «tipos_sin_factura» de banco_pendiente (G45, G24, nomina, seguros, impuestos, traspaso, personal o, "
                                                                                 "en una sociedad, socio…). El pago de un impuesto (303, 130, 111…) es «impuestos», nunca un gasto"},
                                                      "motivo": MOTIVO, "conversacion": CONVERSACION},
                     "required": ["cliente", "movimiento_id", "accion", "motivo"]}},
    {"name": "propuestas", "title": "Propuestas y lo que se decidió",
     "description": "Las propuestas de un cliente (por defecto, todas las recientes) con su estado: pendiente, aceptada, rechazada (con la nota de la persona), retirada o caducada.",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "estado": {"type": "string", "enum": ["pendiente", "aceptada", "rechazada", "retirada", "caducada"]},
                                                      "limite": {"type": "integer", "minimum": 1, "maximum": 500, "default": 50}}, "required": ["cliente"]}},
    {"name": "retirar_propuesta", "title": "Retirar una propuesta",
     "description": "Retira una propuesta aún pendiente (por ejemplo, si te has equivocado).",
     "inputSchema": {"type": "object", "properties": {"cliente": CLIENTE, "id": {"type": "integer"}}, "required": ["cliente", "id"]}},
]
for h in HERRAMIENTAS:
    h["annotations"] = PROPONER if h["name"].startswith("proponer_") or h["name"] == "retirar_propuesta" else SOLO_LEER
    # los nombres de los parámetros, solo con letras sin tilde, cifras y _.- (lo exige la API de los modelos: con «año», el agente no ve la
    # herramienta). Por dentro se sigue llamando «año»: ver `atender`.
    esquema = h["inputSchema"]
    esquema["properties"] = {RENOMBRE.get(k, k): v for k, v in esquema.get("properties", {}).items()}
    if "required" in esquema:
        esquema["required"] = [RENOMBRE.get(k, k) for k in esquema["required"]]


class Problema(Exception):
    """Un error que el agente debe ver y puede corregir (cliente que no existe, trimestre fuera de rango…)."""


# la clase de cada argumento según el esquema de su herramienta; donde va un texto o un número se admite el otro (un importe «1.234,56»)
_CLASES = {"string": ((str, int, float), "un texto"), "integer": (int, "un número entero"), "number": ((int, float, str), "un número"),
           "boolean": (bool, "true o false"), "object": (dict, "un objeto"), "array": (list, "una lista")}


def _desorbitado(v):
    """Si lleva un número que no es una cifra de nadie: infinito, «no es un número» o de un billón para arriba (no se puede redondear)."""
    if isinstance(v, (dict, list)):
        return any(_desorbitado(x) for x in (v.values() if isinstance(v, dict) else v))
    return isinstance(v, (int, float)) and not abs(v) < 1e12


def _mal_tipo(nombre, args):
    """«» si cada argumento es de la clase que dice el esquema (texto, número, lista…); si no, el error para el agente. Una lista donde va
    un texto, o un texto donde va un entero, acababa en un fallo del programa en vez de en un error que el agente puede corregir."""
    propiedades = next(h for h in HERRAMIENTAS if h["name"] == nombre)["inputSchema"]["properties"]
    for k, v in args.items():
        fuera = RENOMBRE.get(k, k)
        esquema = propiedades.get(fuera) or {}
        clase, se_espera = _CLASES.get(esquema.get("type"), (object, ""))
        if not isinstance(v, clase) or (isinstance(v, bool) and clase not in (bool, object)) or (clase is int and abs(v) >= 2 ** 63):
            return f"El argumento «{fuera}» tiene que ser {se_espera}."
        if k == "limite" and not esquema["minimum"] <= v <= esquema["maximum"]:  # con -1 salían todas menos la última
            return f"El argumento «{fuera}» va de {esquema['minimum']} a {esquema['maximum']}."
        if _desorbitado(v):
            return f"El argumento «{fuera}» lleva un número que no puede ser un importe."
        try:
            json.dumps(v, ensure_ascii=False).encode("utf-8")
        except UnicodeEncodeError:  # medio emoji suelto: no se puede guardar en la base ni en un fichero
            return f"El argumento «{fuera}» lleva un carácter suelto que no se puede escribir (un emoji a medias): quítalo."
    return ""


# lo que dice algo de la salud de alguien (art. 9 del RGPD) o cuándo nació un hijo suyo: lo que ve el agente va a su proveedor de IA, y para la cuenta le basta con el importe
PERSONAL = re.compile(r"discapaci|enferm|cel[ií]ac|esclerosis|\bELA\b|personas dependientes|hijo (?:de|nacido en) \d", re.I)


def _sin_lo_personal(v):
    """La renta (`renta.vista`) como la ve el agente: del mínimo personal y familiar, solo cuánto suma."""
    dichos = {k: [x for x in v[k] if not PERSONAL.search(x if k == "avisos" else f"{x.get('campo')} {x['texto']}")] for k in ("avisos", "errores")}
    if callados := len(v["avisos"]) + len(v["errores"]) - len(dichos["avisos"]) - len(dichos["errores"]):
        dichos["avisos"].append(f"Algo que mirar en sus datos personales ({callados}): lo ve una persona en «Año», en «Renta».")
    return v | dichos | {"minimo": {k: {"total": x["total"]} for k, x in (v["minimo"] or {}).items()},
                         "autonomicas": [{"nombre": "Una por sus circunstancias personales", "importe": x.get("importe")} if PERSONAL.search(x["nombre"]) else x for x in v["autonomicas"]]}


def _fecha(a):
    try:
        d = date.fromisoformat(a["fecha"]) if a.get("fecha") else None
    except (ValueError, TypeError):  # también un número donde va la fecha
        raise Problema("La fecha va como AAAA-MM-DD.") from None
    if d and not min(AÑOS) <= d.year <= max(AÑOS) + 1:  # el año que viene, por los plazos del último
        raise Problema(f"La fecha va de {min(AÑOS)} a {max(AÑOS) + 1}.")
    return d


def _periodo(a):
    año, t = a.get("año"), a.get("trimestre")
    if año not in AÑOS or t not in (1, 2, 3, 4):
        raise Problema(
            f"El año va de {min(AÑOS)} a {max(AÑOS)} y el trimestre de 1 a 4."
        )
    return año, t


class Servidor:
    def __init__(self, despacho=None, usuario=None):
        """`usuario`: en un despacho con usuarios, de quién es este agente; solo ve y propone en lo que esa persona puede."""
        self.despacho = despacho or Despacho()
        self.usuario = usuario
        self.quien = "agente"
        self.sesion = uuid.uuid4().hex[:12]

    @property
    def puede_proponer(self):
        usuarios = self.despacho.usuarios()
        if not usuarios:  # como `Despacho.puede`: el que se abrió con su usuario ya no es nadie si se quitaron todos
            return self.usuario is None
        u = usuarios.get(self.usuario or "")
        return u is not None and "proponer" in PERMISOS[u["rol"]]

    def _herramientas(self):
        return [h for h in HERRAMIENTAS if self.puede_proponer or h["annotations"]["readOnlyHint"]]

    def _bandeja(self, a, que="ver"):
        cliente = a.get("cliente", "")
        if not self.despacho.puede(self.usuario, cliente, "ver"):  # lo que no puede ver no existe para él
            raise Problema(f"No hay ningún cliente «{cliente}». Mira listar_clientes.")
        if not self.despacho.puede(self.usuario, cliente, que):
            raise Problema(f"Tu usuario no puede {'proponer' if que == 'proponer' else que} en el cliente «{cliente}».")
        try:
            return self.despacho.bandeja(cliente)
        except KeyError:
            raise Problema(
                f"No hay ningún cliente «{a.get('cliente', '')}». Mira listar_clientes."
            ) from None
        except ValueError as e:
            raise Problema(str(e)) from None

    def _cartera(self):
        """(se puede ver, usuario para filtrar): con usuarios en el despacho, solo lo de quien es el agente; sin él, nada."""
        usuarios = self.despacho.usuarios()
        if not usuarios:
            return self.usuario is None, None
        return self.usuario in usuarios, self.usuario

    def listar_clientes(self, a):
        puede, usuario = self._cartera()
        return {
            "clientes": [
                {k: c[k] for k in ("clave", "nombre", "nif", "existe")}
                for c in (self.despacho.clientes(usuario) if puede else [])
            ]
        }

    def tablero(self, a):
        puede, usuario = self._cartera()
        return {
            "hoy": (_fecha(a) or date.today()).isoformat(),
            "clientes": self.despacho.tablero(hoy=_fecha(a), usuario=usuario) if puede else [],
        }

    def revision_cartera(self, a):
        from .revision import urgencia

        puede, usuario = self._cartera()
        filas = self.despacho.tablero(hoy=_fecha(a), usuario=usuario) if puede else []
        sale = []
        for f in sorted(filas, key=urgencia):
            alertas = [x for x in f.get("alertas", []) if a.get("todas") or x["gravedad"] != "para_saber"]
            if alertas or "error" in f:
                sale.append({"cliente": f["clave"], "nombre": f["nombre"], **({"error": f["error"]} if "error" in f else {}), "alertas": alertas})
        return {"hoy": (_fecha(a) or date.today()).isoformat(), "clientes": sale, "sin_nada": len(filas) - len(sale)}

    def para_decidir(self, a):
        from .para_decidir import ver

        r = ver(self._bandeja(a), hoy=_fecha(a))
        for c in r["cosas"]:  # al agente, sin lo que solo sirve a la pantalla
            for k in ("enlace", "enlace_texto", "donde", "datos", "llano", "explica", "marca"):  # «marca»: la devuelve la pantalla al decidir (`a_la_vez`)
                c.pop(k, None)
            for x in c["acciones"]:
                x.pop("datos", None)
        return r

    def resumen_cliente(self, a):
        from .resumen import ver
        from .revision import juntos

        r = ver(self._bandeja(a), hoy=_fecha(a))
        for p in r["plazos"]:
            for k in ("enlace", "aparte", "hechos"):
                p.pop(k, None)
            p["importes"] = [{"modelo": m, "importe": i} for m, i in p["importes"]]
            if cargos := p.pop("cargos", None):
                p["cobra_hacienda_en_la_cuenta_sin_presentar_nada"] = cargos
        r.pop("venir")
        r["vencidos"] = [v["texto"] for v in juntos(r["vencidos"])]
        r["marcados"] = [f"{m['texto']}, marcado como presentado el {m['cuando']}" for m in r["marcados"]]
        for c in r["pendiente"]:
            c.pop("enlace", None)
        return r

    def facturas(self, a):
        estado, limite = a.get("estado", "revisar"), a.get("limite", 50)
        if estado not in ("revisar", "sola", "aprobada", "apartada"):
            raise Problema("Estado: revisar, sola, aprobada o apartada.")
        todas = [f for f in self._bandeja(a).todas() if f["estado"] == estado]
        return {
            "estado": estado,
            "total": len(todas),
            "facturas": [
                {
                    "id": f["id"],
                    "fichero": f["fichero"].rsplit("/", 1)[-1],
                    **{
                        k: f["datos"].get(k)
                        for k in (
                            "emisor",
                            "nif_emisor",
                            "numero_factura",
                            "fecha",
                            "total",
                            "iva",
                            "retencion",
                            "recargo",
                            *(("arancel",) if f.get("dua") else ()),
                        )
                    },
                    "motivos": [m["texto"] for m in f["motivos"]],
                    "otra_lectura": f["otra_lectura"],
                }
                for f in todas[:limite]
            ],
        }

    def _trimestre(self, a):
        from .cuentas import ver

        año, t = _periodo(a)
        return ver(self._bandeja(a), año, t)

    def borrador_trimestre(self, a):
        v = self._trimestre(a)
        return {
            "negocio": v["negocio"],
            "año": v["año"],
            "trimestre": v["t"],
            "presentado": v["t"] in v["presentados"],
            **({"con_otro_programa": v["de_otro"]} if v["de_otro"] else {}),  # las casillas de abajo son lo que sale aquí, que puede no ser nada
            "modelos": [
                {
                    "modelo": m["nombre"],
                    **({"periodo": m["periodo"]} if m.get("periodo") else {}),  # el 303 del SII y el 349, si son mensuales
                    **({"de": m["de"]} if m.get("de") else {}),  # en una comunidad de bienes, el 130 de cada uno de los que la forman
                    **({"no_se_presenta": m["no_toca"]} if m.get("no_toca") else {}),  # las casillas son entonces lo ganado en el año
                    **({"no_se_presenta": f"{m['titulo']}, {m['cobra']}", "declaracion_de_enero": m["nota"]} if m.get("cobra") else {}),  # IVA en declaración anual
                    "casillas": [
                        {
                            "casilla": c["casilla"],
                            "texto": c["texto"],
                            "importe": c["importe"],
                            "apuntes": len(c["lineas"]),
                        }
                        for c in m["casillas"]
                    ],
                }
                for m in v["modelos"]
            ],
            "avisos": v["avisos"],
            # lo ya presentado que ahora sale distinto (`rectificar`): lo corrige una persona, en «Trimestre»
            "por_corregir": [
                {"declaracion": x["dicho"], **({"que_falta": x["dice"]} if x.get("dice") else {"presentado": x["era"], "ahora": x["es"]}), "como": x["que_hacer"], "cambia": x["cambia"], "notas": x["notas"],
                 **({"antes_hay_que_corregir": x["espera"]} if x["espera"] else {}),
                 **({} if x["clase"] == "sola" else {  # en las demás, lo que sale; si depende de que haya llegado una devolución, de las dos maneras
                     "sale": [{**({"si_ya_llego_la_devolucion": k == "si"} if k else {}), **{y: c[y] for y in ("pagar", "devolver", "compensar", "recargo") if c[y]}}
                              for k, c in x["casos"].items()]})}
                for x in v["corregir"]["por"]
            ],
            "corregido": [{"declaracion": x["dicho"], "dia": x["dia"], "como": x["como"]} for x in v["corregir"]["hechas"]],
            "otros_trimestres_por_corregir": v["corregir"]["otros"],
            "errores": v["errores"],
            "nota": f"{AVISO} Lo presenta el contable. Las casillas sin importe y no principales no salen.",
        }

    def explicar_casilla(self, a):
        v = self._trimestre(a)
        modelo, casilla = str(a.get("modelo", "")), str(a.get("casilla", "")).strip()
        suyos = [x for x in v["modelos"] if x["nombre"] == modelo]
        if not suyos:
            raise Problema(
                f"Este trimestre no tiene modelo {modelo}; tiene {', '.join(dict.fromkeys(x['nombre'] for x in v['modelos']))}."
            )
        if de := str(a.get("periodo", "")).strip().lower():
            if not (dichos := [x for x in suyos if x.get("periodo", "").lower().startswith(de)]):
                raise Problema(f"No hay {modelo} de ese periodo; hay de {', '.join(x.get('periodo') or 'todo el trimestre' for x in suyos)}.")
            suyos = dichos
        if de := str(a.get("de", "")).strip().lower():
            if not (dichos := [x for x in suyos if de in x.get("de", "").lower()]):
                raise Problema(f"No hay {modelo} de esa persona; hay de {', '.join(x.get('de') or 'todo el negocio' for x in suyos)}.")
            suyos = dichos
        con = [(x, c) for x in suyos for c in x["casillas"] if c["casilla"] in (casilla, casilla.zfill(2))]
        m, c = con[0] if con else (suyos[0], None)
        if c is None:
            return {
                "modelo": modelo,
                "casilla": casilla,
                "importe": 0,
                "apuntes": [],
                "nota": "La casilla no tiene importe este trimestre.",
            }
        return {
            "modelo": modelo,
            **({"periodo": m["periodo"]} if m.get("periodo") else {}),
            **({"de": m["de"]} if m.get("de") else {}),
            **({"nota": f"También la tiene el de {', '.join(x.get('de') or x['periodo'] for x, _ in con[1:])}: pídelo con {'«de»' if m.get('de') else '«periodo»'}."} if len(con) > 1 else {}),
            "casilla": c["casilla"],
            "texto": c["texto"],
            "importe": c["importe"],
            "apuntes": [
                {
                    "fecha": x["fecha"],
                    "numero": x["numero"],
                    "nombre": x["nombre"],
                    "importe": x["importe"],
                    "factura_id": x["id"],
                    "origen": x["de"],
                }
                for x in c["lineas"]
            ],
            "suma_apuntes": round(sum(x["importe"] for x in c["lineas"]), 2),
            **({"como_sale": c["como"]} if c.get("como") else {}),  # la cuenta, si sale de otras casillas (lo mismo que la pantalla)
        }

    def texto_factura(self, a):
        b = self._bandeja(a)
        i = str(a.get("factura_id", ""))
        textos = b.textos([i])
        if i not in textos:
            raise Problema(f"No hay ninguna factura {i}.")
        return {"factura_id": i, "texto": textos[i][:60000] or "(sin texto: es una imagen sin leer o una factura electrónica)"}

    def banco_pendiente(self, a):
        from .banco import ENTRADAS, RECIBO_CLIENTE, SIN_FACTURA, Banco

        v = Banco(self._bandeja(a)).ver()
        sin = [m for m in v["movimientos"] if m["estado"] in ("mirar", "cobro") and not m.get("persona")]
        facturas, emitidas = v["facturas"], v["emitidas"]

        def opcion(m, i):  # la de una entrada es una factura emitida, por su número
            if m["importe"] > 0:
                return {"numero": i, **{k: emitidas[i][k] for k in ("fecha", "nombre", "total")}, "falta_por_cobrar": emitidas[i]["falta"]}
            return {"factura_id": i, **{k: facturas[i][k] for k in ("fecha", "nombre", "numero", "total")}, "falta_por_pagar": facturas[i]["falta"]}

        return {"total": len(sin), "movimientos": [
            {"id": m["id"], "fecha": m["fecha"], "texto": m["texto"], "importe": m["importe"], "estado": m["estado"], "quien": m.get("quien", ""),
             "opciones": [[opcion(m, i) for i in o] for o in m.get("opciones", [])], "parece": m.get("propuesta", ""),
             **({"impuesto": m["impuesto"]["que"]} if m.get("impuesto") else {})}
            for m in sin[:a.get("limite", 100)]],
            "clases_entrada": ENTRADAS, "tipos_sin_factura": {k: x for k, x in SIN_FACTURA.items() if k != RECIBO_CLIENTE},
            "facturas_sin_pago": len(v["sin_pago"])}

    def cobros_pendientes(self, a):
        from . import cobros, impagos

        b = self._bandeja(a)
        deben = [x for x in reversed(cobros.ver(b)) if x["falta"] > 0]
        iva = impagos.ver(b, cobros=deben)
        return {"total": len(deben), "por_cobrar": round(sum(x["falta"] for x in deben), 2), "vencidas": sum(x["dias"] > 0 for x in deben),
                "facturas": [{"numero": x["id"], "fecha": x["fecha"], "vence": x["vence"] or None, "dias_vencida": x["dias"], "a_quien": x["nombre"], "nif": x["nif"],
                              "total": x["total"], "falta": x["falta"], "cobros": [{k: c[k] for k in ("fecha", "importe", "medio", "de")} for c in x["cobros"]],
                              "recuperar_iva": iva.get(x["id"])}
                             for x in deben[:a.get("limite", 100)]]}

    def _propuestas(self, a, que="ver"):
        from .propuestas import Propuestas

        return Propuestas(self._bandeja(a, que))

    def _proponer(self, a, tipo, objetivo, datos):
        from .propuestas import NoSePuede

        try:
            return self._propuestas(a, "proponer").proponer(tipo, objetivo, datos, a.get("motivo"), self.quien, self.sesion, a.get("conversacion", ""))
        except NoSePuede as e:
            raise Problema(str(e)) from None

    def proponer_factura(self, a):
        accion = a.get("accion")
        if accion not in ("aprobar", "apartar"):
            raise Problema("Acción: aprobar o apartar.")
        return self._proponer(a, f"factura_{accion}", str(a.get("factura_id", "")), {"datos": a.get("datos")} if accion == "aprobar" else {})

    def proponer_banco(self, a):
        tipo = {"unir": "banco_unir", "entrada": "banco_entrada", "sin_factura": "banco_sin_factura"}.get(a.get("accion"))
        if tipo is None:
            raise Problema("Acción: unir, entrada o sin_factura.")
        return self._proponer(a, tipo, a.get("movimiento_id"), {k: a[k] for k in ("facturas", "clase", "gasto") if k in a})

    def portal_cliente(self, a):
        from .portal import Portal, sugerencias

        b = self._bandeja(a)
        d = Portal(b).leer()
        return {"enlace_activo": bool(d.get("enlace")), "peticiones": d["peticiones"][::-1][:50], "subidas": d["subidas"][::-1][:30],
                "sugerencias": sugerencias(b)}

    def proponer_peticion(self, a):
        return self._proponer(a, "peticion_cliente", None, {"texto": a.get("texto")})

    def contabilidad(self, a):
        from . import partidas as P

        año, que = a.get("año"), a.get("que")
        if año not in AÑOS:
            raise Problema(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
        try:
            r = P.llevar(self._bandeja(a), año)
        except P.NoSeLleva as e:
            raise Problema(str(e)) from None
        asientos = r["asientos"]
        if que == "comprobaciones":
            return {"asientos": len(asientos), "comprobaciones": r["comprobaciones"], "pendiente": [x["texto"] for x in r["pendiente"]], "avisos": r["avisos"]}
        if que == "balance":
            b = P.balance(asientos)
            lado = lambda x: [{"masa": m, "total": t, "cuentas": [{"cuenta": c, "nombre": n, "importe": i} for c, n, i in f]} for m, f, t in x]  # noqa: E731
            return {"activo": lado(b["activo"]), "patrimonio_neto_y_pasivo": lado(b["pasivo"]), "total_activo": b["total_activo"], "total_pasivo": b["total_pasivo"]}
        if que == "pyg":
            filas, resultado = P.pyg(asientos)
            return {"partidas": [{"partida": t, "importe": i} for t, i in filas], "resultado": resultado}
        if que == "sumas":
            return {"cuentas": P.sumas_y_saldos(asientos)}
        if que == "mayor":
            m = P.mayor(asientos)
            cuenta = str(a.get("cuenta", ""))
            if cuenta not in m:
                raise Problema(f"La cuenta {cuenta} no tiene movimientos; tienen: {', '.join(m)}.")
            return {"cuenta": cuenta, **m[cuenta], "apuntes": m[cuenta]["apuntes"][-a.get("limite", 100):]}
        if que == "deposito":
            from .contable import NoVale, deposito

            try:
                falta = deposito(self._bandeja(a), año)["falta"]
            except NoVale as e:
                raise Problema(str(e)) from None
            return {"falta": falta, "listo": not falta,
                    "nota": "El depósito (ZIP y certificación) lo prepara una persona en la pantalla «Contabilidad»; se presenta en la sede del Colegio de Registradores."}
        if que == "cuentas_anuales":
            from .cuentas_anuales import ACTIVO, PASIVO, PYG, preparar

            try:
                ca = preparar(self._bandeja(a), año)
            except P.NoSeLleva as e:  # un autónomo no tiene cuentas anuales: que el agente lo sepa, no un fallo del programa
                raise Problema(str(e)) from None
            linea = lambda c, t: {"codigo": c, "partida": t, "ejercicio": ca["actual"].get(c, 0), "anterior": (ca["anterior"] or {}).get(c)}  # noqa: E731
            return {"modelo": "PYMES (Resolución de 19 de mayo de 2026)", "balance": [linea(c, t) for c, t, _ in ACTIVO + PASIVO],
                    "perdidas_y_ganancias": [linea(c, t) for c, t, _ in PYG], "aplicacion": ca["aplicacion"], "memoria": ca["memoria_final"],
                    "cuadres": ca["errores"] or ["todo cuadra"], "avisos": ca["avisos"]}
        if que == "impuesto":
            if not r["impuesto"]:
                raise Problema("Este cliente no es una sociedad: su impuesto es el IRPF (130), en borrador_trimestre.")
            return r["impuesto"]
        if que == "diario":
            desde = max(1, int(a.get("desde", 1)))
            return {"total": len(asientos), "asientos": asientos[desde - 1:desde - 1 + a.get("limite", 100)]}
        raise Problema("Qué: comprobaciones, balance, pyg, sumas, mayor o diario.")

    def pendiente_libros(self, a):
        from . import bienes as inversiones
        from .apuntes import GASTOS, proveedor
        from .cuentas import preparar

        año = a.get("año")
        if año not in AÑOS:
            raise Problema(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
        b = self._bandeja(a)
        p = preparar(b, año, 4)
        tratos = p["hoja"]["tratos"]
        proveedores = {}
        for f in p["facturas"]:
            d = f["datos"]
            nif = proveedor(d)  # sin NIF, su nombre tras «@»
            if f["estado"] in ("sola", "aprobada") and (d.get("fecha") or "")[:4] == str(año) and nif and not (tratos.get(nif) or {}).get("concepto"):
                x = proveedores.setdefault(nif, {"nif": nif, "nombre": d.get("emisor", ""), "facturas": 0, "total": 0})
                x["facturas"] += 1
                x["total"] = round(x["total"] + (d.get("total") or 0), 2)
        otros = p["hoja"]["otros"]
        return {"año": año, "presentados": sorted(p["hecho"]),
                "proveedores_sin_tipo": sorted(proveedores.values(), key=lambda x: -x["total"]),
                "bienes_sin_alta": [{k: x[k] for k in ("factura", "nombre", "fecha", "valor")} for x in p["propuestas"]],
                "gastos_sin_factura": {t: {"a_mano": otros.get(str(t), []),
                                           "del_banco": [{"fecha": x["fecha"], "concepto": x["concepto"], "importe": x["gasto"], "texto": x["banco"]} for x in p["del_banco"] if x["t"] == t]}
                                       for t in (1, 2, 3, 4)},
                "bienes_dados_de_alta": len(b.bienes["lista"]),
                "tipos_de_gasto": GASTOS, "clases_de_bien": {k: f"{v[0]} (hasta {v[1]} % al año)" for k, v in inversiones.CLASES.items()}}

    def proponer_libros(self, a):
        tipo = {"gasto_sin_factura": "gasto_sin_factura", "tipo_proveedor": "tipo_proveedor", "alta_bien": "bien_alta"}.get(a.get("accion"))
        if tipo is None:
            raise Problema("Acción: gasto_sin_factura, tipo_proveedor o alta_bien.")
        campos = {"gasto_sin_factura": ("fecha", "concepto", "nombre", "importe", "nif", "retencion"), "tipo_proveedor": ("año", "nif", "concepto"),
                  "bien_alta": ("nombre", "clase", "fecha", "valor", "factura", "porcentaje", "afecto", "escaso", "identificador")}[tipo]
        return self._proponer(a, tipo, None, {k: a[k] for k in campos if k in a})

    def renta(self, a):
        from . import renta

        año = a.get("año")
        if año not in AÑOS:
            raise Problema(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
        try:
            v = _sin_lo_personal(renta.vista(renta.calcular(self._bandeja(a), año)))
        except ValueError as e:
            raise Problema(str(e)) from None
        # las deducciones autonómicas que se calculan con los datos de «Renta» ya restan de la cuota: van con su norma, y las demás de
        # la comunidad, en una lista para mirar (antes la nota decía «sin deducciones autonómicas» y la cuota las llevaba)
        return {"año": año, "actividad": v["actividad"], "cuota": v["cuota"], "faltan": v["faltan"], "avisos": v["avisos"],
                "errores": v["errores"], "minimo": v["minimo"], "autonomicas": v["autonomicas"], "no_calculadas": v["no_calculadas"],
                "nota": f"{AVISO} Estimación: con las deducciones autonómicas que se calculan con los datos de «Renta» («autonomicas», ya "
                        "restadas de la cuota); las de «no_calculadas» hay que mirarlas a mano. Las casillas son las del modelo de 2025. Los "
                        "datos personales los escribe una persona en «Año» > «Renta»."}

    def cierre_anual(self, a):
        from .cierre import lista
        from .partidas import NoSeLleva

        año = a.get("año")
        if año not in AÑOS:
            raise Problema(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
        try:
            puntos = lista(self._bandeja(a), año)
        except NoSeLleva as e:
            raise Problema(str(e)) from None
        return {"año": año, "faltan": sum(x["estado"] == "falta" for x in puntos), "puntos": puntos,
                "nota": "Es una lista para el contable: lo que falta se arregla en la pantalla que dice «donde»; lo de estado «saber» hay que hacerlo, y aquí no se puede comprobar si está hecho. "
                        "La memoria se puede proponer con proponer_memoria."}

    def proponer_ajuste(self, a):
        return self._proponer(a, "ajuste", None, {k: a.get(k) for k in ("año", "fecha", "concepto", "apuntes", "no_deduce")})

    def proponer_dato(self, a):
        return self._proponer(a, "dato_anio", None, {k: a.get(k) for k in ("año", "campo", "valor")})

    def proponer_memoria(self, a):
        return self._proponer(a, "memoria", None, {k: a.get(k) for k in ("año", "apartado", "texto")})

    def propuestas(self, a):
        estado = a.get("estado")
        if estado not in (None, "pendiente", "aceptada", "rechazada", "retirada", "caducada"):
            raise Problema("Estado: pendiente, aceptada, rechazada, retirada o caducada.")
        return {"propuestas": [{k: x[k] for k in ("id", "tipo", "que", "objetivo", "estado", "motivo", "quien", "creada", "decidida", "decidida_por", "nota", "sigue_igual") if k in x}
                               for x in self._propuestas(a).ver(estado, a.get("limite", 50))]}

    def retirar_propuesta(self, a):
        from .propuestas import NoSePuede

        try:
            self._propuestas(a, "proponer").retirar(int(a.get("id", 0)), self.quien)
        except (NoSePuede, ValueError, TypeError) as e:
            raise Problema(str(e) or "Indica el id de la propuesta.") from None
        return {"id": a["id"], "estado": "retirada"}

    # --- protocolo ---

    def atender(self, msg):
        """Un mensaje JSON-RPC; devuelve la respuesta o None si era una notificación."""
        metodo, ident, p = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if ident is None:
            return None
        if not isinstance(p, dict):  # un mensaje mal formado se contesta con su error; no puede tirar el servidor
            return _mal(ident, -32602, "Los parámetros van en un objeto.")
        if metodo == "initialize":
            info = p.get("clientInfo") if isinstance(p.get("clientInfo"), dict) else {}
            self.quien = f"agente:{str(info.get('name', '?'))[:60]}" + (f"@{self.usuario}" if self.usuario else "")
            pedida = p.get("protocolVersion")
            self.despacho.apuntar(self.quien, "conectar")
            return _bien(
                ident,
                {
                    "protocolVersion": pedida
                    if pedida in PROTOCOLOS
                    else PROTOCOLOS[0],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": NOMBRE,
                        "title": "Facturas del despacho",
                        "version": VERSION,
                    },
                    "instructions": GUIA,
                },
            )
        if metodo == "ping":
            return _bien(ident, {})
        if metodo == "tools/list":
            return _bien(ident, {"tools": self._herramientas()})
        if metodo == "tools/call":
            nombre, args = p.get("name"), p.get("arguments") or {}
            if not isinstance(args, dict):
                return _mal(ident, -32602, "Los argumentos van en un objeto.")
            # también queda en el registro: un intento de lo que no le toca
            if not isinstance(nombre, str) or nombre not in {h["name"] for h in self._herramientas()}:
                self.despacho.apuntar(self.quien, str(nombre)[:60], str(args.get("cliente", ""))[:60], {}, "rechazado")
                return _mal(ident, -32602, f"Herramienta desconocida: {str(nombre)[:60]}")
            for dentro, fuera in RENOMBRE.items():  # el agente manda «anio»; por dentro es «año» (también se acepta tal cual)
                if fuera in args and dentro not in args:
                    args[dentro] = args.pop(fuera)
            args = {k: v for k, v in args.items() if v is not None}  # un argumento a null es como no mandarlo
            if mal := _mal_tipo(nombre, args):
                self.despacho.apuntar(self.quien, nombre, str(args.get("cliente", ""))[:60], {}, "rechazado")
                return _mal(ident, -32602, mal)
            cliente = str(args.get("cliente", ""))[:60]
            detalle = {k: v[:200] if isinstance(v, str) else v for k, v in args.items()
                       if k in ("año", "trimestre", "modelo", "casilla", "estado", "factura_id", "movimiento_id", "accion", "id", "conversacion")}
            try:
                with redirect_stdout(
                    sys.stderr
                ):  # nada de lo que imprima el programa debe colarse en el canal del protocolo
                    r = getattr(self, nombre)(args)
            except Problema as e:
                self.despacho.apuntar(
                    self.quien, nombre, cliente, detalle, "rechazado"
                )
                return _bien(
                    ident,
                    {"content": [{"type": "text", "text": str(e)}], "isError": True},
                )
            except Exception as e:
                from . import fallos

                if not (dicho := fallos.del_ordenador(e, nombres=False)):
                    fallos.apuntar(e, f"mcp {nombre}")
                self.despacho.apuntar(
                    self.quien,
                    nombre,
                    cliente,
                    detalle,
                    f"fallo: {type(e).__name__}",
                )
                return _bien(
                    ident,
                    {
                        "content": [
                            {
                                "type": "text",
                                # sin el mensaje: puede llevar rutas o datos de clientes, y esto sale hacia el proveedor de IA
                                "text": dicho or f"Fallo del programa ({type(e).__name__}). Queda apuntado para soporte.",
                            }
                        ],
                        "isError": True,
                    },
                )
            self.despacho.apuntar(self.quien, nombre, cliente, detalle)
            texto = json.dumps(r, ensure_ascii=False, default=str)
            return _bien(
                ident,
                {
                    "content": [{"type": "text", "text": texto}],
                    "structuredContent": json.loads(texto),
                    "isError": False,
                },
            )
        return _mal(ident, -32601, f"Método no admitido: {metodo}")

    def correr(self, entrada=None, salida=None):
        # el protocolo va en UTF-8, también donde la consola no lo es (Windows); unos bytes que no lo son no pueden cortar la lectura
        if entrada is None and hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        if salida is None and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        entrada, salida = entrada or sys.stdin, salida or sys.stdout
        for linea in entrada:
            if not linea.strip():
                continue
            try:
                msg = json.loads(linea)
            except (ValueError, RecursionError):  # también un número de miles de cifras o miles de niveles
                r = _mal(None, -32700, "JSON no válido")
            else:
                r = (
                    self._atender_sin_caer(msg)
                    if isinstance(msg, dict)
                    else _mal(None, -32600, "Se espera un objeto JSON-RPC")
                )
            if r is not None:
                # un carácter suelto que no se puede escribir (medio emoji que mandó el agente) va escapado: sigue siendo JSON
                salida.write(json.dumps(r, ensure_ascii=False).encode("utf-8", "backslashreplace").decode("utf-8") + "\n")
                salida.flush()

    def _atender_sin_caer(self, msg):
        """`atender`, sin que nada de lo que mande el agente pueda parar el servidor: lo no previsto se apunta y se contesta con su error."""
        try:
            return self.atender(msg)
        except Exception as e:  # noqa: BLE001
            from . import fallos

            fallos.apuntar(e, "mcp mensaje")
            return None if msg.get("id") is None else _mal(msg.get("id"), -32603, f"Fallo del programa ({type(e).__name__}). Queda apuntado para soporte.")


def _bien(ident, resultado):
    return {"jsonrpc": "2.0", "id": ident, "result": resultado}


def _mal(ident, codigo, texto):
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": codigo, "message": texto}}
