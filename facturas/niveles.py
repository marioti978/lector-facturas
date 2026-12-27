"""Niveles de uso: el mismo programa para quien empieza y para un despacho.

El nivel cambia qué se ve, cómo se dice y cuánta guía hay; nunca las cuentas, los avisos ni lo que le toca al cliente por su régimen
(eso sigue saliendo de `/api/perfil`: el nivel solo recorta sobre eso). No es un permiso (eso son los usuarios del despacho) ni cierra
nada: Ctrl + K y un enlace directo llegan a todo, y una pantalla donde hay algo esperando a una persona no se quita del menú.

Es de la persona, no de la carpeta: en un despacho con usuarios va en cada usuario (`despacho.json`); si no, en este ordenador
(`<máquina>/nivel.json`). Hasta que alguien elige, «profesional»: todo a la vista, como siempre.

Aquí está todo lo que se dice de dos formas: el menú (`MENU`), los modelos (`MODELOS`, `frase`) y los avisos corrientes (`AVISOS`).
La primera vez, fuera de un despacho, la puerta hace dos preguntas y propone uno (`proponer`). Maqueta en `docs/maquetas/niveles/`."""

import json
import os
import re
from pathlib import Path

from . import privado
from .iva_anual import DEL_AÑO

NIVELES = (("paso", "Paso a paso"), ("sencillo", "Sencillo"), ("completo", "Completo"), ("profesional", "Profesional"))
CLAVES = tuple(k for k, _ in NIVELES)
SIN_ELEGIR = "profesional"
LLANOS = ("paso", "sencillo")  # los que dicen las cosas sin jerga

# Cada sección del menú (las de `SECCIONES` en web/comun.js): desde qué nivel sale y cómo se llama en los niveles llanos.
MENU = {
    "/resumen": ("paso", ""),
    "/decidir": ("sencillo", ""),
    "/": ("paso", "Gastos y facturas"),
    "/banco": ("sencillo", ""),
    "/emitir": ("paso", "Hacer una factura"),
    "/almacen": ("completo", ""),
    "/spfe": ("profesional", ""),
    "/trimestre": ("paso", "Impuestos del trimestre"),
    "/anual": ("sencillo", "Impuestos del año"),
    "/sii": ("profesional", ""),
    "/tesoreria": ("sencillo", "Dinero que entra y sale"),
    "/contabilidad": ("completo", ""),
    "/propuestas": ("profesional", ""),
    "/portal": ("profesional", ""),
    "/honorarios": ("profesional", ""),
}


# Lo que además se llama de otra manera en esos niveles: las partes del trimestre y del año (`PARTES_LLANAS`, en web/comun.js), los botones y las pestañas de «Facturas»
PARTES = {"Datos del año": "Datos de tu negocio", "Ingresos": "Lo que has cobrado", "Quién declara": "Tu nombre para Hacienda", "Bienes de inversión": "Compras que duran años",
          "Modelo 347": "Clientes y proveedores (347)", "Modelos 190 y 180": "Lo retenido (190 y 180)", "Renta": "Tu renta"}
BOTONES = {"Preparar los Excel": "Preparar lo que hay que presentar", "Por revisar": "Por mirar", "Pasan solas": "Leídas sin dudas", "Aprobadas": "Dadas por buenas", "Apartadas": "No eran facturas"}
SECCIONES = {"Facturas": "/", "Emitir": "/emitir", "Trimestre": "/trimestre", "Año": "/anual", "Tesorería": "/tesoreria"}
# y lo que nombra la ayuda de dentro de cada pantalla (allí, `data-llano` o su guion): una prueba mira que no falte ninguno
DE_LA_AYUDA = {"Régimen de IVA": "Cómo pagas el IVA", "Pago a cuenta de la renta (130)": "¿Te toca hacer cada trimestre el pago a cuenta de la renta (130)?", "Por mirar": "Pagos por mirar",
               "Facturas sin pago": "Facturas sin pagar", "Reserva que quieres tener siempre": "Lo mínimo que quieres tener siempre", "Lleva más de una factura…": "Aquí hay más de una factura…",
               "Preparar el Excel del año y el fichero del 390": "Preparar los resúmenes del año"}


def con_sus_nombres(html, nivel):
    """La ayuda con los nombres que ve en el menú y en los botones quien la abre: en «paso a paso» hablaba de «Trimestre» y «Preparar los Excel», que ahí no están."""
    if nivel not in LLANOS:
        return html
    nombres = PARTES | BOTONES | DE_LA_AYUDA | {nombre: MENU[ruta][1] for nombre, ruta in SECCIONES.items()}
    return re.sub("«([^«»<>]+)»", lambda m: f"«{nombres.get(' '.join(m[1].split()), m[1])}»", html)


# Cada modelo, con palabras de todos los días (en los niveles llanos va delante y el número detrás)
MODELOS = {
    "303": "IVA del trimestre",
    "130": "IRPF a cuenta",
    "131": "IRPF a cuenta, por módulos",
    "111": "Lo retenido en nóminas y a profesionales",
    "115": "Lo retenido del alquiler",
    "390": "Resumen del IVA del año",
    "190": "Resumen de lo retenido en el año",
    "180": "Resumen del alquiler del año",
    "347": "Clientes y proveedores de más de 3.005,06 €",
    "349": "Compras y ventas a empresas de la UE",
    "369": "IVA de otros países de la UE",
    "309": "IVA de compras que llegan sin él",
    "184": "Lo que ha ganado la comunidad y lo de cada uno",
    "100": "Declaración de la renta",
    "102": "Segundo pago de la renta",
    "202": "Pago a cuenta del Impuesto sobre Sociedades",
    "200": "Impuesto sobre Sociedades",
}


def nombres(modelos, iva_del_año=False):
    """{modelo: su nombre llano}. `iva_del_año`: ese 303 es el de todo el año (`iva_anual`)."""
    return {m: DEL_AÑO if m == "303" and iva_del_año else MODELOS.get(m, "") for m in modelos}


def _eur(n):
    return f"{float(n):,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _cobrado_y_gastado(m, sin_303):
    """«1.000,00 € sin IVA y has gastado 200,00 €», del 130. Lo de difícil justificación va aparte: a quien no tenía ni un gasto le decía que había gastado 624,63 €. `sin_303`: quien no
    declara el IVA que cobra (o no lo cobra) cuenta lo cobrado entero."""
    aparte = m.get("dificil", 0)
    return (f"{_eur(m.get('01', 0))} €{'' if sin_303 else ' sin IVA'}{',' if aparte else ' y'} has gastado {_eur(round(m.get('02', 0) - aparte, 2))} €"
            + (f" y Hacienda te descuenta otros {_eur(aparte)} € sin tener que justificarlos" if aparte else ""))


def frase(modelo, m, final, simplificado=False, de="", sin_303=False):
    """Un modelo del trimestre contado sin casillas: de dónde sale lo que se paga. `m`: sus casillas; `final`: su resultado; `de`: quién lo
    presenta, si es uno de los que forman una comunidad de bienes; `sin_303`: el negocio no declara el IVA que cobra."""
    if modelo == "303" and "pago" in m:
        from .iva_anual import frase as del_pago

        return del_pago(m, final)
    if modelo == "303" and not simplificado:
        cobrado, pagado = m.get("27", 0), m.get("45", 0)
        s = (f"{'En todo el año has' if 'pagos' in m else 'Has'} cobrado {_eur(cobrado)} € de IVA a tus clientes y has pagado {_eur(pagado)} € de IVA en tus compras y gastos.")
        if suyo := round(m.get("11", 0) + m.get("13", 0), 2):  # de una compra a la UE no se ha cobrado ni pagado: se declara en los dos lados
            s = (f"Has cobrado {_eur(cobrado - suyo)} € de IVA a tus clientes. Lo que compras sin IVA a otros países de la UE lo declaras tú: "
                 f"{_eur(suyo)} € que se suman y, en lo que se puede, también se restan. En total se restan {_eur(pagado)} € por tus compras y gastos.")
        pedida = " Se pide que Hacienda te lo devuelva en tu cuenta." if m.get("73") else ""
        if m.get("pagos"):  # la declaración de todo el año (`iva_anual`)
            queda = f"quedan {_eur(final)} € a pagar" if final > 0 else f"quedan {_eur(-final)} € a tu favor" if final < 0 else "no queda nada que pagar"
            return s + f" Restando los {_eur(m['pagos'])} € que ya te cobró Hacienda en abril, julio y octubre{' y lo que venía de antes' if m.get('78') else ''}, {queda}." + pedida
        if abs(round(cobrado - pagado, 2) - final) >= 0.005:  # compensación de antes, regularizaciones…
            return s + f" Con lo que venía de trimestres anteriores y los ajustes, queda en {_eur(abs(final))} € {'a pagar' if final > 0 else 'a tu favor' if final < 0 else ''}".rstrip() + "." + pedida
        return s + (" La diferencia es lo que le pagas a Hacienda." if final > 0 else " Se resta más IVA del que se suma: la diferencia queda a tu favor." + pedida
                    if final < 0 else " Sale a cero.")
    if modelo == "303":
        return "En módulos, el IVA sale de los datos de tu actividad (personal, mesas, potencia…) y no de lo que has cobrado."
    if modelo == "130" and getattr(m, "no_toca", "") == "cerrado":
        return "Es un adelanto de la renta mientras hay negocio: como ya habías cerrado, este trimestre no toca."
    if modelo == "130" and getattr(m, "no_toca", ""):
        ganado = m.get("03", 0)
        return (f"Desde enero has cobrado {_cobrado_y_gastado(m, sin_303)}: llevas "
                f"{'ganado' if ganado >= 0 else 'perdido'} {_eur(abs(ganado))} €. Este pago es un adelanto de la renta, y a ti no te toca hacerlo: "
                + ("te lo cobra Hacienda en tu cuenta, sin que presentes nada." if m.no_toca == "aeat" else
                   "lo que tus clientes te retienen en cada factura ya hace de adelanto." if m.no_toca in ("retencion", "empiezo") else
                   "con lo que ganas, Hacienda te lo tendría que devolver luego."))
    if modelo == "130" and getattr(m, "agraria", False):
        return (f"{f'A {de} le tocan' if de else 'Has cobrado'} {_eur(m.get('08', 0))} € este trimestre. En las actividades del campo, el adelanto de la renta es el 2 % de lo que "
                "se cobra, menos lo que ya han retenido los que compran.")
    if modelo == "130" and de:
        ganado, aparte = m.get("03", 0), m.get("dificil", 0)
        return (f"Desde enero, a {de} le tocan {_eur(m.get('01', 0))} € de lo cobrado{'' if sin_303 else ' sin IVA'} y {_eur(round(m.get('02', 0) - aparte, 2))} € de lo gastado"
                f"{f', y Hacienda le descuenta otros {_eur(aparte)} € sin tener que justificarlos' if aparte else ''}: lleva "
                f"{'ganados' if ganado >= 0 else 'perdidos'} {_eur(abs(ganado))} €. Este pago no es del negocio, sino suyo, con su NIF: un adelanto de su renta, "
                "menos lo que ya adelantó en los trimestres anteriores y su parte de lo que os retuvieron los clientes.")
    if modelo == "130":
        ganado = m.get("03", 0)
        return (f"Desde enero has cobrado {_cobrado_y_gastado(m, sin_303)}: llevas "
                f"{'ganado' if ganado >= 0 else 'perdido'} {_eur(abs(ganado))} €. Este pago es un adelanto de tu renta: una parte de lo ganado, "
                "menos lo que ya adelantaste en los trimestres anteriores y lo que te retuvieron tus clientes.")
    if modelo == "309":  # `no_periodica`: lo de quien no presenta el 303
        viene = ("Lo que compras a otros países de la UE te lo venden sin IVA" if m.hecho == "ue" else
                 "Hay cosas que te cobran sin IVA porque lo tienes que declarar tú (un programa o un servicio de otro país, una obra…)")
        return (f"{viene}. Ese IVA{', con el recargo de equivalencia,' if m.suma('12', '15', '18') else ''} se lo pagas tú a Hacienda: {_eur(final)} €. "
                "Como tu negocio no descuenta el IVA, es una parte más de lo que te ha costado la compra.")
    return {
        "131": "En módulos, este pago sale de los datos de tu actividad (personal, mesas, potencia…) y no de lo que has ganado.",
        "111": "Lo que descontaste al pagar nóminas y facturas de profesionales: ahora se lo ingresas a Hacienda.",
        "115": "Lo que descontaste al pagar el alquiler del local: ahora se lo ingresas a Hacienda.",
        "349": "Dice a Hacienda con qué empresas de otros países de la UE has comprado o vendido. No se paga nada.",
        "390": "Es el resumen de los cuatro trimestres del IVA. Con él no se paga nada: repite lo que ya declaraste en cada uno.",
        "184": "Dice a Hacienda cuánto ha ganado el negocio en el año y qué parte le toca a cada uno de los que lo forman. No se paga nada.",
        "369": "El IVA de otros países de la UE que has cobrado a particulares de allí: se ingresa aquí y Hacienda lo reparte.",
    }.get(modelo, "")


# Los avisos que ve casi todo el que empieza, dichos sin jerga: (cómo se reconoce el de siempre, cómo se dice, un ejemplo del de siempre).
# Los demás se quedan como están: mejor exacto que mal traducido. El ejemplo sirve de prueba: si el aviso cambia en el programa, falla.
AVISOS = (
    (r"Esta versión de .*? caducó el (\d\d)-(\d\d)-(\d{4}): .*",
     r"Este programa es de una versión que valía hasta el \1/\2/\3: desde entonces pueden haber cambiado las normas de Hacienda. Hasta que lo actualices no prepara lo que hay que "
     r"presentar. Puedes seguir apuntando y haciendo facturas.",
     "Esta versión de Asiento (0.3) caducó el 24-06-2027: puede que no lleve los cambios de las normas o de los modelos desde entonces."),
    (r"Esta versión de .*? vale hasta el (\d\d)-(\d\d)-(\d{4}): .*",
     r"Actualiza el programa antes del \1/\2/\3: las normas de Hacienda cambian, y pasado ese día esta versión ya no prepara lo que hay que presentar.",
     "Esta versión de Asiento (0.3) vale hasta el 24-06-2027: actualízala antes."),
    (r"Facturas sin revisar, que no están en las cuentas \((\d+)\): (.*)",
     r"Hay facturas de gastos sin mirar (\1): todavía no cuentan, y pagarías de más. Son: \2",
     "Facturas sin revisar, que no están en las cuentas (2): luz.pdf, agua.pdf"),
    # lo que ha llegado y aún no cuenta: en el trimestre y, contado, en «Para decidir»
    (r"Facturas sin leer en la carpeta \((\d+)\): (.*)\. Hasta que se lean, .*",
     r"Hay facturas que el programa aún no ha leído (\1): \2. Se leen con un botón, en «Facturas»; hasta entonces no cuentan, y pagarías de más.",
     "Facturas sin leer en la carpeta (2): luz.pdf, agua.pdf. Hasta que se lean, en «Facturas», no están en las cuentas."),
    (r"Extractos recibidos sin añadir en «Banco» \((\d+)\): (.*)\. Hasta que se añadan .*",
     r"Han llegado movimientos del banco que están sin añadir (\1): \2. Se añaden con un botón, en «Banco»: así se ve si falta alguna factura.",
     "Extractos recibidos sin añadir en «Banco» (1): movimientos.csv. Hasta que se añadan no se ve si falta alguna factura."),
    (r"1 factura sin leer en la carpeta", "Hay una factura que el programa aún no ha leído", "1 factura sin leer en la carpeta"),
    (r"(\d+) facturas sin leer en la carpeta", r"Hay \1 facturas que el programa aún no ha leído", "2 facturas sin leer en la carpeta"),
    (r"1 extracto recibido sin añadir en «Banco»", "Han llegado movimientos del banco: añádelos en «Banco»", "1 extracto recibido sin añadir en «Banco»"),
    (r"(\d+) extractos recibidos sin añadir en «Banco»", r"Han llegado \1 ficheros con movimientos del banco: añádelos en «Banco»", "2 extractos recibidos sin añadir en «Banco»"),
    (r"No hay ningún ingreso apuntado en este trimestre\. En módulos lo que se cobra .*? más de (\S+ €), o factura más de (\S+ €) a otros negocios.*",
     r"No has apuntado nada de lo que has cobrado este trimestre. En módulos pagas lo mismo, pero apúntalo: quien en un año vende más de \1, o más de \2 a otros negocios, tiene que "
     r"salir de módulos.",
     "No hay ningún ingreso apuntado en este trimestre. En módulos lo que se cobra no cambia lo que se paga (solo se restan las retenciones), pero apúntalo: quien en un año vende "
     "más de 250.000 €, o factura más de 125.000 € a otros negocios, no puede seguir en módulos."),
    (r"No hay ningún ingreso apuntado en (este|el 4\.º) trimestre\.",
     r"Todavía no has apuntado nada de lo que has cobrado \1 trimestre.",
     "No hay ningún ingreso apuntado en este trimestre."),
    (r"Falta el epígrafe del IAE: sin él, Hacienda no acepta los libros\.",
     "Falta el número de tu actividad (el epígrafe del IAE: está en tu alta, el modelo 036 o 037). Escríbelo en «Datos de tu negocio»; si no lo tienes a mano, escribe ahí a qué te dedicas y "
     "elígelo.",
     "Falta el epígrafe del IAE: sin él, Hacienda no acepta los libros."),
    (r"No se ha escrito el beneficio del año anterior\. .*",
     "Si el año pasado ganaste 12.000 € o menos con el negocio, escríbelo en «Datos de tu negocio»: pagarás entre 25 y 100 € menos de IRPF. Si has empezado este año, "
     "escribe ahí qué día.",
     "No se ha escrito el beneficio del año anterior. Si fue de 12.000 € o menos, el 130 baja entre 25 y 100 € (casilla 13). Si has empezado este año, escribe en «Datos del "
     "año» qué día."),
    (r"Parece que la caja está apuntada por semanas o por meses.*",
     "Parece que apuntas la caja por semanas o por meses. Mejor una línea por día, con lo que has cobrado ese día: así van los libros que Hacienda puede pedirte, y más adelante ya no "
     "tendrás lo de cada día.",
     "Parece que la caja está apuntada por semanas o por meses (Caja de la semana 41). Apunta una línea por día, con el total de ese día: en los libros, las ventas sin el nombre del "
     "cliente se resumen por días (art. 63.4 del Reglamento del IVA)."),
    # desde cuándo hay negocio (`inicio`)
    (r"En «Datos del año» pone que el negocio empezó el ([\d/]+): el (\d)T de (\d{4}) es de antes, y no hay nada que presentar\.",
     r"Empezaste con el negocio el \1 (lo pone en «Datos de tu negocio»): de antes no hay nada que presentar.",
     "En «Datos del año» pone que el negocio empezó el 05/10/2026: el 3T de 2026 es de antes, y no hay nada que presentar."),
    (r"En «Datos del año» pone que el negocio cerró el ([\d/]+): el (\d)T de (\d{4}) es de después, y no hay nada que presentar\.",
     r"Cerraste el negocio el \1 (lo pone en «Datos de tu negocio»): de después no hay nada que presentar.",
     "En «Datos del año» pone que el negocio cerró el 15/06/2027: el 3T de 2027 es de después, y no hay nada que presentar."),
    (r"En «Datos del año» pone que el negocio cerró el ([\d/]+), y hay ventas de después: .*",
     r"En «Datos de tu negocio» pone que cerraste el \1, y hay ventas de después. Si sigues con él, quita ese día.",
     "En «Datos del año» pone que el negocio cerró el 15/06/2027, y hay ventas de después: si sigue abierto, quita ese día."),
    (r"El negocio cerró el ([\d/]+) y quedan ([\d.,]+ €) de IVA a tu favor\. .*",
     r"Cerraste el negocio el \1 y Hacienda te debe \2 de IVA. Solo te los devuelve si se los pides ahora, en el IVA del último trimestre del año: escribe en «Datos de tu negocio» en qué cuenta "
     r"los quieres.",
     "El negocio cerró el 15/08/2026 y quedan 2.940,00 € de IVA a tu favor. Este 303, el último del año, es el único en el que se puede pedir que te los devuelvan (art. 115.Uno de la Ley "
     "del IVA), y después ya no habrá otro donde restarlos: escribe en «Datos del año» la cuenta de la devolución."),
    (r"El negocio cerró el ([\d/]+), pero este 303 hay que presentarlo: en él se pide la devolución de los ([\d.,]+ €) de IVA .*",
     r"Cerraste el negocio el \1, pero el IVA del último trimestre hay que presentarlo igual: con él pides que te devuelvan los \2 que te debe Hacienda.",
     "El negocio cerró el 15/08/2026, pero este 303 hay que presentarlo: en él se pide la devolución de los 2.940,00 € de IVA que quedan a tu favor."),
    (r"El negocio cerró el ([\d/]+), pero este 303 hay que presentarlo: lleva el IVA de todo el año\.",
     r"Cerraste el negocio el \1, pero falta presentar el IVA de ese año, que va todo junto en enero.",
     "El negocio cerró el 15/05/2027, pero este 303 hay que presentarlo: lleva el IVA de todo el año."),
    (r"El negocio cerró el ([\d/]+), pero este 303 hay que presentarlo: lleva lo que se regulariza .*",
     r"Cerraste el negocio el \1, pero el IVA del último trimestre hay que presentarlo igual: lleva la cuenta de fin de año del IVA de tus compras.",
     "El negocio cerró el 15/05/2026, pero este 303 hay que presentarlo: lleva lo que se regulariza al acabar el año (casilla 44)."),
    (r"El 390 de (\d{4}) hay que presentarlo: como el negocio cerró el ([\d/]+), .*",
     r"Como cerraste el negocio el \2, hay que presentar también el resumen del IVA de \1 (modelo 390).",
     "El 390 de 2026 hay que presentarlo: como el negocio cerró el 31/05/2026, no hay un último 303 del año en el que dar ese resumen, y solo por eso no lo presenta quien lleva el SII"),
    (r"En «Datos del año» pone que el negocio empezó el ([\d/]+), y hay (.*?) del (\d)T de (\d{4}): .*",
     r"En «Datos de tu negocio» pone que empezaste el \1, y hay \2 de antes, del \3.º trimestre: una de las dos cosas está mal. Mientras no lo corrijas, el programa cuenta desde "
     r"ese trimestre.",
     "En «Datos del año» pone que el negocio empezó el 05/10/2026, y hay ventas o sueldos del 2T de 2026: corrige lo que esté mal. Mientras, se cuenta desde ese trimestre."),
    (r"Compras de antes de empezar, que cuentan en este trimestre \((\d+)\): (.*?)\. (?:Su IVA .*?\. )?Si Hacienda te tiene de alta desde antes, .*",
     r"Hay compras de antes del día en que empezaste (\1), y cuentan en este trimestre si eran para el negocio: \2. Si te diste de alta antes, corrige el día en «Datos de tu "
     r"negocio».",
     "Compras de antes de empezar, que cuentan en este trimestre (1): muebles.pdf. Su IVA se puede deducir si eran para el negocio (art. 111 de la Ley del IVA). Si Hacienda te "
     "tiene de alta desde antes, corrige el día en «Datos del año»."),
    (r"La rebaja de los pagos a cuenta de antes \(casilla 15 del 130\) no se resta en este: de (\w+ a \w+) no hay nada apuntado\. Escribe .*",
     r"De \1 no has apuntado nada. ¿Empezaste después? Escribe en «Datos de tu negocio» qué día, y no se te pedirá nada de antes. Si ya tenías el negocio, falta apuntar lo de esos "
     r"meses, o traerlo si lo presentó otro.",
     "La rebaja de los pagos a cuenta de antes (casilla 15 del 130) no se resta en este: de enero a septiembre no hay nada apuntado. Escribe en «Datos del año» qué día empezó el "
     "negocio: si fue este año, está bien así. Si ya venía de antes, falta lo de esos meses, o marcarlos como presentados."),
    (r"La rebaja de los pagos a cuenta de antes \(casilla 15 del 130\) no se resta en este: de (\w+ a \w+) no hay nada apuntado\. Si los presentó .*",
     r"De \1 no hay nada apuntado. Si esos meses los llevó una gestoría u otro programa, trae lo que presentó, en «Venir de otro programa». Si los presentaste tú sin nada, márcalos "
     r"como presentados, y este pago bajará lo que quedó por restar.",
     "La rebaja de los pagos a cuenta de antes (casilla 15 del 130) no se resta en este: de enero a junio no hay nada apuntado. Si los presentó otro programa o la gestoría, tráelos "
     "en «Venir de otro programa»; si los presentaste tú sin nada, márcalos como presentados."),
    (r"Como el negocio empezó el ([\d/]+), el año pasado no ganaste nada con él, y cada pago .*",
     r"Como empezaste el \1, cada pago a cuenta de tu renta de este año baja 100 €. Si el año pasado tuviste otro negocio, escribe en «Datos de tu negocio» lo que ganaste.",
     "Como el negocio empezó el 05/10/2026, el año pasado no ganaste nada con él, y cada pago a cuenta de la renta de este año baja 100 € (art. 110.3.c del Reglamento del IRPF). Si el "
     "año pasado tuviste otro negocio, escribe lo que ganaste en «Datos del año»."),
    (r"Compras de (\d{4}), de antes de empezar \(\d+\): (.*?)\. Su IVA \((-?[\d.,]+ €)\) se deduce en este trimestre .*? cuenta en (la renta|el Impuesto sobre Sociedades) y .*",
     r"Estas compras son de \1, de antes de que empezaras: \2. Su IVA (\3) se descuenta en este trimestre; el gasto cuenta en \4 de \1.",
     "Compras de 2026, de antes de empezar (1): muebles.pdf. Su IVA (63,00 €) se deduce en este trimestre (art. 111 de la Ley del IVA). Su gasto es de 2026 y cuenta en la renta y en "
     "la contabilidad de ese año, no aquí."),
    (r"Compras de (\d{4}), de antes de empezar \(\d+\): (.*?)\. Su gasto es de .*? cuenta en (la renta|el Impuesto sobre Sociedades) y .*",
     r"Estas compras son de \1, de antes de que empezaras: \2. El gasto cuenta en \3 de \1.",
     "Compras de 2026, de antes de empezar (1): seguro.pdf. Su gasto es de 2026 y cuenta en la renta y en la contabilidad de ese año, no aquí."),
    (r"Compras de (\d{4}), de antes de empezar \((.*?)\): su gasto cuenta en (la renta|el Impuesto sobre Sociedades), .*? en que se registran\.(.*)",
     r"Estas compras son de \1, de antes de que empezaras: \2. Su gasto cuenta en \3 de \1.\4",
     "Compras de 2026, de antes de empezar (muebles.pdf): su gasto cuenta en la renta, pero no están en ningún 303 de 2026 (ni en este 390) ni en el 347 de aquí, que las pide en el "
     "trimestre en que se registran. Su IVA (63,00 €) se deduce en el 1T de 2027."),
    (r"Falta el nombre de quien declara como lo tiene Hacienda, .*",
     "Escribe tus apellidos y tu nombre como los tiene Hacienda: hacen falta para preparar lo que hay que presentar.",
     "Falta el nombre de quien declara como lo tiene Hacienda, con los apellidos aparte: sin él no se pueden hacer los ficheros de los modelos."),
    # lo que falta para los ficheros de «Preparar…»
    (r"(?:390: )?Falta el nombre ante Hacienda como «Apellidos, Nombre» \(en «Año», en «Quién declara»\): .*",
     "Falta tu nombre como lo tiene Hacienda, con los apellidos aparte: sin él no se pueden hacer los ficheros que se presentan en su web. Escríbelo en «Impuestos del año», en «Tu "
     "nombre para Hacienda».",
     "Falta el nombre ante Hacienda como «Apellidos, Nombre» (en «Año», en «Quién declara»): sin él, los modelos de una persona no se pueden identificar."),
    (r"(?:Hechos|390 hecho), pero hay (\d+) avisos? de «Antes de presentar»: míral(?:o|os) antes(?: de presentar)?\.",
     r"Está hecho, pero antes de presentarlo mira lo que sale en rojo en los avisos (\1).",
     "Hechos, pero hay 2 avisos de «Antes de presentar»: míralos antes de presentar."),
    (r"El \dT ya está presentado: estos ficheros son para comprobar, .*",
     "Este trimestre ya consta como presentado: los ficheros sirven para comprobar, no para presentarlo otra vez. Si hay algo que corregir, sale arriba, en «Corregir lo presentado».",
     "El 4T ya está presentado: estos ficheros son para comprobar, no para volver a presentarlo (si hay algo que corregir, sale arriba, en «Corregir lo presentado»)."),
    (r"El 390 no consta como presentado: su fichero sí .*",
     "El resumen del IVA del año (390) no está marcado como presentado: su fichero sí es para presentarlo. Después, márcalo con su botón.",
     "El 390 no consta como presentado: su fichero sí es para presentarlo. Después se marca con su botón."),
    (r"131: sin actividad en el trimestre .*",
     "En este trimestre no has tenido actividad: no hay pago a cuenta de la renta (131) que presentar. Si Hacienda aún no tiene tu baja y te lo pide, se presenta «sin actividad» en su web.",
     "131: sin actividad en el trimestre (antes del alta o después del cese) no hay nada que declarar y no se hace el fichero; si Hacienda no tiene aún la baja y la pide, se presenta «sin "
     "actividad» en la sede."),
    (r"390: con prorrata, el apartado 12 lleva el código CNAE .*",
     "Para el resumen del IVA del año (390) falta el código de tu actividad en la CNAE, que son cuatro cifras. Escríbelo en «Impuestos del año», en «Tu nombre para Hacienda».",
     "390: con prorrata, el apartado 12 lleva el código CNAE de la actividad (4 cifras): escríbelo en «Año», en «Quién declara»."),
    (r"390: en una (sociedad|comunidad de bienes) van los datos de su representante.*",
     r"Para el resumen del IVA del año (390) falta quién representa a la \1, con su NIF. Escríbelo en «Impuestos del año», en «Tu nombre para Hacienda», o en el formulario de la web de "
     r"Hacienda.",
     "390: en una sociedad van los datos de su representante legal (apartado 4); escríbelos en «Año», en «Quién declara», o en el formulario de la sede."),
    (r"303: quien está en el régimen simplificado no presenta el 390 y da .*",
     "En el IVA del último trimestre hay que decir cuánto has vendido en todo el año, y no hay ventas apuntadas: apúntalas en «Lo que has cobrado» o escríbelo en el formulario de Hacienda.",
     "303: quien está en el régimen simplificado no presenta el 390 y da en el 303 del 4.º trimestre el volumen de operaciones del año (casilla 86): no hay ventas escritas en «Ingresos»; "
     "escríbelas o rellénalo en el formulario."),
    (r"Falta decir qué tipo de gasto es: (.*)",
     r"Falta decir qué clase de gasto es lo que le compras a: \1. Se elige una vez, en «Tipo de gasto».",
     "Falta decir qué tipo de gasto es: Bebidas Sur"),
    (r"Facturas aprobadas sin fecha, que no están en ningún trimestre \((\d+)\): (.*)",
     r"Hay facturas sin fecha (\1), y sin fecha no se sabe a qué trimestre van: \2",
     "Facturas aprobadas sin fecha, que no están en ningún trimestre (1): luz.pdf"),
    (r"Facturas aprobadas sin desglose de IVA, de las que no se deduce nada \((\d+)\): (.*?)\. Si es un tique, .*",
     r"Facturas que no traen el IVA separado (\1): cuentan como gasto, pero su IVA no se descuenta. Son: \2. Si es un tique, ábrelo y márcalo; si es una factura, pide que te la hagan "
     r"con el IVA aparte.",
     "Facturas aprobadas sin desglose de IVA, de las que no se deduce nada (1): taller.pdf. Si es un tique, ábrela y márcalo: cuenta como gasto, y no hace falta más. Si es una "
     "factura, pide que te la hagan con el IVA aparte."),
    (r"Tiques sin tu NIF o sin el IVA aparte \((\d+)\): (.*?)\. Cuentan como gasto, y su IVA(?: \(([\d.,]+ €)\))? no se deduce: .*",
     r"Hay tiques sin tu NIF o que no llevan el IVA aparte (\1): cuentan como gasto, pero su IVA no se puede restar. Si es mucho, pide factura con tus datos. Son: \2",
     "Tiques sin tu NIF o sin el IVA aparte (2): cafe.pdf, tique.jpg. Cuentan como gasto, y su IVA (4,20 €) no se deduce: hace falta una factura, o un tique que lleve tu NIF, tu domicilio y el IVA aparte "
     "(arts. 97.Uno de la Ley del IVA y 7.2 del Reglamento de facturación)."),
    (r"Hay líneas del (\d)T con algo mal escrito y no están en las cuentas\.",
     r"En lo que apuntaste del \1.º trimestre hay algo mal escrito (está señalado en su casilla) y esas líneas no cuentan todavía.",
     "Hay líneas del 4T con algo mal escrito y no están en las cuentas."),
    (r"La casilla 02 del 130 lleva ([\d.,]+ €) de gastos de difícil justificación\. .*",
     r"Hacienda deja restar un poco más por los gastos pequeños que no se pueden justificar: \1. Ya están restados (casilla 02 del modelo 130).",
     "La casilla 02 del 130 lleva 120,00 € de gastos de difícil justificación. No salen de los libros: si los importas en Hacienda, súmalos a mano."),
    (r"En el banco hay cargos de este trimestre sin explicar \((\d+), ([\d.,]+ €)\): puede faltar alguna factura\.",
     r"En el banco hay pagos de este trimestre que no sabemos de qué son (\1, que suman \2): puede faltar alguna factura.",
     "En el banco hay cargos de este trimestre sin explicar (1, 5,00 €): puede faltar alguna factura."),
    (r"En el banco hay entradas de dinero de este trimestre sin decir qué son \((\d+), ([\d.,]+ €)\): míralas en «Banco»\.",
     r"Al banco ha entrado dinero que no sabemos de qué es (entradas: \1; en total, \2): dilo en «Banco».",
     "En el banco hay entradas de dinero de este trimestre sin decir qué son (1, 300,00 €): míralas en «Banco»."),
    # los del año
    (r"390: hay trimestres sin marcar como presentados; .*",
     "El resumen del IVA del año (modelo 390) se presenta cuando ya lo están los cuatro trimestres, y hay alguno de antes sin marcar: si lo presentaste, márcalo en «Impuestos del "
     "trimestre».",
     "390: hay trimestres sin marcar como presentados; el resumen del año se presenta cuando los cuatro 303 lo están."),
    (r"Hay (\d) trimestres sin marcar como presentados\.",
     r"Hay \1 trimestres de este año sin marcar como presentados: márcalos en «Impuestos del trimestre» según los presentes.",
     "Hay 2 trimestres sin marcar como presentados."),
    (r"Hay un trimestre sin marcar como presentado\.",
     "Hay un trimestre de este año sin marcar como presentado: márcalo en «Impuestos del trimestre» cuando lo presentes.",
     "Hay un trimestre sin marcar como presentado."),
    (r"Hay ingresos de más de 3\.005,06 € sin NIF del cliente: .*",
     "Has cobrado más de 3.005,06 € de una vez sin apuntar el NIF del cliente: si es una sola persona o empresa, hace falta su NIF para el "
     "resumen de clientes y proveedores (modelo 347).",
     "Hay ingresos de más de 3.005,06 € sin NIF del cliente: si es una sola persona o empresa, hace falta su NIF para el 347."),
    (r"Fuera del 347 por llevar retención \(van en el 190 o el 180\): (.*)\.",
     r"No salen en el resumen de clientes y proveedores porque les retienes (van en el de retenciones): \1.",
     "Fuera del 347 por llevar retención (van en el 190 o el 180): Gestoría Sol."),
    (r"Para el 347 falta el país de (.*?): en «Ingresos», .*",
     r"No se sabe de qué país es \1, y hace falta para el resumen de clientes y proveedores (modelo 347): en «Lo que has cobrado», escribe su número con las dos "
     r"letras del país delante (CH si es de Suiza, US si es de Estados Unidos…).",
     "Para el 347 falta el país de Bau Erfunden AG: en «Ingresos», escribe su número con las dos letras del país delante (CH de Suiza, US de Estados Unidos…)."),
    (r"El 347 de quien alquila un local de negocio lleva además los datos del inmueble .*",
     "Si lo que alquilas es un local, una tienda o una oficina, el resumen de clientes y proveedores (modelo 347) lleva también los datos del local, y aquí no "
     "están: añádelos en la web de Hacienda al presentarlo.",
     "El 347 de quien alquila un local de negocio lleva además los datos del inmueble (referencia catastral y dirección), y el fichero de aquí no los trae: "
     "complétalo en la sede al importarlo."),
    (r"Alquileres sin retención en el 347: (.*?)\. Si es el local del negocio, .*",
     r"Pagas un alquiler sin retención a: \1. Si es el local del negocio, márcalo en su fila.",
     "Alquileres sin retención en el 347: Inmuebles Mar. Si es el local del negocio, márcalo en su fila: va en una línea aparte, como "
     "arrendamiento de local de negocio."),
    (r"Para el 190 falta el NIF de algún trabajador: escríbelo en la línea de su sueldo\.",
     "Falta el NIF de algún trabajador: escríbelo en la línea de su sueldo, en «Gastos sin factura» del trimestre.",
     "Para el 190 falta el NIF de algún trabajador: escríbelo en la línea de su sueldo."),
    (r"El 390 no sale igual que los 303 presentados \((.*)\)\. Hacienda los compara: .*",
     r"El resumen del IVA del año no suma lo mismo que lo que se declaró cada trimestre con otro programa (\1). Hacienda compara los dos: mira si aquí falta alguna venta o "
     "alguna factura de entonces.",
     "El 390 no sale igual que los 303 presentados (1T: 900,00 € presentado, 0,00 € aquí). Hacienda los compara: mira si faltan aquí ventas o facturas, o si hay que rectificar el "
     "303."),
    (r"El (190|180) no sale igual que los (111|115) presentados \((.*)\)\. Hacienda los compara: .*",
     r"El resumen de lo retenido en el año no suma lo mismo que lo que ya se declaró cada trimestre (\3). Hacienda compara los dos: mira si aquí "
     "falta algún sueldo o alguna factura.",
     "El 190 no sale igual que los 111 presentados (1T: 300,00 € presentado, 150,00 € aquí). Hacienda los compara: mira si faltan aquí nóminas o "
     "facturas de profesionales, o si hay que rectificar el 111."),
    # el cambio de año: lo que se toma del anterior
    (r"(\d{4}) empieza con los datos de (\d{4}): .*",
     r"\1 empieza con los datos de tu negocio de \2 y con la clase de gasto de cada proveedor. Si algo ha cambiado (tu actividad, cómo pagas "
     r"el IVA…), cámbialo en «Datos de tu negocio».",
     "2027 empieza con los datos de 2026: epígrafe 673.2, régimen de IVA «General», IRPF en «Estimación directa simplificada» y el tipo de "
     "gasto de 12 proveedores. Mira en «Datos del año» que sigan igual y cambia lo que no."),
    (r"El IVA a compensar que venía de (\d{4}) \(([\d.,]+ €)\) sale del último 303 .*",
     r"El último IVA de \1 salió a tu favor: \2 que se descuentan en el primero de este año. Si pediste que te lo devolvieran, escribe un 0 en "
     r"«Datos de tu negocio».",
     "El IVA a compensar que venía de 2026 (300,00 €) sale del último 303 que se presentó de ese año. Si no es así, escribe lo que quede en "
     "«Datos del año»; si no queda nada, un 0."),
    (r"El (?:4\.º trimestre|303 de diciembre) de (\d{4}) no consta como presentado\. Con lo apuntado aquí quedan ([\d.,]+ €) de IVA a compensar.*",
     r"El último IVA de \1 no está marcado como presentado. Con lo que tienes apuntado te quedaban \2 a tu favor, y este año no se te están "
     r"descontando: si ya lo presentaste, márcalo en ese trimestre; si no quedó nada, escribe un 0 en «Datos de tu negocio».",
     "El 4.º trimestre de 2026 no consta como presentado. Con lo apuntado aquí quedan 196,74 € de IVA a compensar, que este año no se están "
     "restando: si ya se presentó, márcalo allí; si se presentó con otro programa, escribe lo que quedó en «Datos del año» (si no quedó nada, un 0)."),
    (r"El beneficio de (\d{4}) \(-([\d.,]+ €)\) sale de[^:]*: como no pasa de 12\.000 €, cada pago de este año "
     r"baja (\d+) €\. .*",
     r"En \1 perdiste \2: como no ganaste más de 12.000 €, cada pago a cuenta de tu renta de este año baja \3 €. Si no fue así, escribe lo que ganaste en «Datos de tu negocio».",
     "El beneficio de 2026 (-9.500,00 €) sale de su renta, en «Año»: como no pasa de 12.000 €, cada pago de este año baja 100 €. "
     "Si en la renta que se presentó es otro, escríbelo en «Datos del año»."),
    (r"Lo que ganó cada uno en (\d{4}) \((.*)\) sale de[^:]*: a quien no pasa de 12\.000 €, .*",
     r"En \1, cada uno ganó esto: \2. A quien no pasó de 12.000 €, cada pago a cuenta de su renta de este año le baja entre 25 y 100 €. Si alguno tiene otro negocio, o en su "
     r"renta salió otra cosa, escríbelo en «Quiénes la forman».",
     "Lo que ganó cada uno en 2026 (Ana Inventada, 267,21 €; Luis Inventado, 267,20 €) sale de lo que le toca en el 184 de ese año, en «Año»: a quien no pasa de 12.000 €, cada pago de "
     "este año le baja entre 25 y 100 €. Si tiene otros negocios o en la renta salió otro, escríbelo en «Quiénes la forman»."),
    (r"130 de (\d{4}): se paga el (\d+) % porque falta la cifra de negocios del último año declarado en la renta \(en «Datos del año»\); con 250\.000 € o más, sería el "
     r"20 % \(Real Decreto-ley 43/2026\)\.",
     r"En \1, lo que se paga a cuenta de tu renta es el \2 % de lo que ganas. A quien vendió 250.000 € o más le toca el 20 %: escribe en «Datos de tu negocio» lo que vendiste en "
     r"el último año del que has hecho la renta, y no se te vuelve a decir.",
     "130 de 2027: se paga el 19 % porque falta la cifra de negocios del último año declarado en la renta (en «Datos del año»); con 250.000 € o más, sería el 20 % (Real "
     "Decreto-ley 43/2026)."),
    (r"Hay sueldos sin el NIF del trabajador: .*",
     "Hay sueldos sin el NIF de quien los cobra. Escríbelo en su línea de «Gastos sin factura»: a Hacienda hay que decirle a cuántas personas pagas y, en enero, quiénes son.",
     "Hay sueldos sin el NIF del trabajador: el 111 cuenta a los perceptores (casilla 01) por su NIF y, sin él, por cada texto distinto, así que puede salir de más o de menos."),
    (r"El (111|115) de este trimestre .*? por un abono con retención: .*",
     r"Lo que declaras de retenciones este trimestre (modelo \1) sale en negativo, porque te han abonado una factura que la llevaba. Hacienda no lo admite así, y aquí no se hace su fichero: "
     r"pregunta en una gestoría cómo recuperas lo que pagaste de más.",
     "El 111 de este trimestre sale negativo (-15,00 €) por un abono con retención: Hacienda no lo admite así y aquí no se hace su fichero. Si la factura abonada no llegó a pagarse, lo "
     "ingresado de más se recupera rectificando el 111 de su trimestre; si se pagó, mira antes cómo se recupera."),
    (r"Hay sueldos y ninguna retención escrita\. .*",
     "Hay sueldos y en ninguno pone lo que se le quita al trabajador para su renta. Si en la nómina hay algo de IRPF, escríbelo en «Retención»: ese dinero se lo pagas tú a "
     "Hacienda cada trimestre.",
     "Hay sueldos y ninguna retención escrita. Si las nóminas llevan IRPF, escríbelo en la columna «Retención»: va al 111."),
    (r"Bienes de inversión sin dar de alta, que aún no se amortizan \(\d+\): (.*)\. Añádelos en «Año»\.",
     r"Hay compras que duran años (máquinas, muebles, ordenadores…) y no están apuntadas como tales: \1. Añádelas en «Impuestos del año»: su gasto no va de una vez, se reparte "
     r"entre los años que duran, y hasta entonces no se resta nada.",
     "Bienes de inversión sin dar de alta, que aún no se amortizan (1): Hornos Inventados SL. Añádelos en «Año»."),
    (r"Gastos de un trimestre ya presentado, que cuentan en este \(\d+\): (.*)",
     r"Estos gastos son de un trimestre que ya presentaste y han llegado después: cuentan en este, y no tienes que hacer nada. Son: \1",
     "Gastos de un trimestre ya presentado, que cuentan en este (1): Bebidas Sur C-16"),
    (r"Comidas tuyas que pasan de lo que se deduce al día \(([\d.,]+ €) en España y ([\d.,]+ €) en el extranjero; ([^)]*)\): (.*)\. Lo que pasa no es gasto: .*",
     r"De lo que comes tú fuera por trabajo solo se restan \1 al día (\2 en el extranjero; \3), y aquí hay más: \4. En «Tipo de gasto», baja el «Gasto %» "
     r"de ese sitio, o apunta tú solo lo que cuenta. Vale si es en un bar, un restaurante o un hotel y pagas con tarjeta.",
     "Comidas tuyas que pasan de lo que se deduce al día (26,67 € en España y 48,08 € en el extranjero; 53,34 € y 91,35 € si duermes fuera): 01/08/2026, 45,00 €. Lo que pasa no "
     "es gasto: baja el «Gasto %» de ese proveedor en «Tipo de gasto» o apunta a mano solo lo que cuenta. Tienen que ser en un bar, un restaurante o un hotel y pagadas con tarjeta."),
    (r"Al libro de provisiones y suplidos le falta el NIF de quien cobró \((.*)\): escríbelo en «Emitir»\.",
     r"De lo que has pagado por tus clientes, falta el NIF de quien lo cobró: \1. Escríbelo en «Hacer una factura».",
     "Al libro de provisiones y suplidos le falta el NIF de quien cobró (Registro de Cuento): escríbelo en «Emitir»."),
    (r"Modelo 184: la comunidad lo presenta en enero \(hasta el ([\d/]+)\), con lo que ha ganado y lo que le toca a cada uno\. .*",
     r"En enero (hasta el \1) la comunidad le cuenta a Hacienda lo que ha ganado y lo que le toca a cada uno: es el modelo 184. En el mes siguiente hay que dárselo a cada uno por "
     r"escrito, para su renta: vale la hoja «Partícipes» del Excel del año.",
     "Modelo 184: la comunidad lo presenta en enero (hasta el 01/02/2027), con lo que ha ganado y lo que le toca a cada uno. En el mes siguiente hay que decírselo a cada uno por "
     "escrito, para su renta: vale la hoja «Partícipes» del Excel del año."),
    (r"Hay ([\d.,]+ €) de ventas o ingresos exentos sin derecho a deducir \(o escritos al 0 %\) y se deduce todo el IVA de las compras\. Si son de la actividad y no algo "
     r"accesorio, toca la prorrata \([^)]*\)(?:: con lo de este año se deduciría el (\d+) %)?\. .*",
     r"Hay \1 cobrados sin IVA por cosas que no lo llevan (o escritos al 0 %), y se está restando todo el IVA de tus compras. Quien cobra unas cosas con IVA y otras sin él solo "
     r"puede restar una parte, que se elige en «Datos de tu negocio», en «Prorrata». Si fue algo suelto, que no es lo tuyo, déjalo así.",
     "Hay 629,13 € de ventas o ingresos exentos sin derecho a deducir (o escritos al 0 %) y se deduce todo el IVA de las compras. Si son de la actividad y no algo accesorio, toca "
     "la prorrata (arts. 102 a 106 de la Ley del IVA): con lo de este año se deduciría el 90 %. Se elige en «Datos del año»."),
    (r"El beneficio de (\d{4}) \(([\d.,]+ €)\) sale de[^:]*: como no pasa de 12\.000 €, cada pago de este año "
     r"baja (\d+) €\. .*",
     r"En \1 ganaste \2: como son 12.000 € o menos, cada pago a cuenta de tu renta de este año baja \3 €. Si no ganaste eso, escribe lo que "
     r"fue en «Datos de tu negocio».",
     "El beneficio de 2026 (9.500,00 €) sale de su renta, en «Año», con lo que ha cambiado después de presentar sus pagos a cuenta: como no pasa de 12.000 €, cada pago de este año baja 75 €. "
     "Si en la renta que se presentó es otro, escríbelo en «Datos del año»."),
    # facturas que llegaron con su trimestre o su año ya presentado (`tardias`)
    (r"Una factura de un trimestre que se presentó con otro programa ha entrado después: (.*?)\. No se sabe si ya iba .*?: si no iba, su IVA \((-?[\d.,]+ €)\) y su gasto .*",
     r"Esta factura es de un trimestre que se presentó con otro programa y ha entrado después: \1. Di en «Facturas que llegaron tarde», debajo de los gastos sin factura, si "
     r"entonces ya la contaste. Si no, su IVA (\2) y su gasto cuentan en este trimestre.",
     "Una factura de un trimestre que se presentó con otro programa ha entrado después: luz.pdf. No se sabe si ya iba en lo que se presentó y, mientras no se diga, se da por "
     "hecho que sí. Dilo en «Facturas que llegaron tarde»: si no iba, su IVA (21,00 €) y su gasto cuentan en este trimestre."),
    (r"Una factura de un trimestre que se presentó con otro programa ha entrado después: (.*?)\. No se sabe si ya iba .*",
     r"Esta factura es de un trimestre que se presentó con otro programa y ha entrado después: \1. Di en «Facturas que llegaron tarde», debajo de los gastos sin factura, si "
     r"entonces ya la contaste. Si no, su gasto cuenta en este trimestre.",
     "Una factura de un trimestre que se presentó con otro programa ha entrado después: seguro.pdf. No se sabe si ya iba en lo que se presentó y, mientras no se diga, se da por "
     "hecho que sí. Dilo en «Facturas que llegaron tarde»: si no iba, su gasto cuenta en este trimestre."),
    (r"Facturas de trimestres que se presentaron con otro programa que han entrado después \((\d+)\): (.*?)\. No se sabe si ya iban .*",
     r"Hay \1 facturas de trimestres que se presentaron con otro programa y que han entrado después: \2. Di en «Facturas que llegaron tarde», debajo de los gastos sin factura, si "
     r"entonces ya las contaste (se pueden decir todas de una vez). Mientras no lo digas, el programa da por hecho que sí y no las descuenta ahora.",
     "Facturas de trimestres que se presentaron con otro programa que han entrado después (2): luz.pdf, agua.pdf. No se sabe si ya iban en lo que se presentó y, mientras no se "
     "diga, se da por hecho que sí. Dilo en «Facturas que llegaron tarde»: si no iban, su IVA (42,00 €) y su gasto cuentan en este trimestre."),
    (r"Facturas de (\d{4}) que llegaron después de presentarlo con otro programa \(\d+\): (.*?)\. Di en «Facturas que llegaron tarde» .*? su IVA "
     r"\((-?[\d.,]+ €)\) .*",
     r"Estas facturas son de \1 y llegaron cuando ese año ya estaba presentado: \2. Di en «Facturas que llegaron tarde», debajo de los gastos sin factura, "
     r"si entonces ya las contaste. Si no, su IVA (\3) se descuenta en este trimestre.",
     "Facturas de 2025 que llegaron después de presentarlo con otro programa (1): luz.pdf. Di en «Facturas que llegaron tarde» si ya iban en lo que "
     "se presentó. Si no iban, su IVA (21,00 €) se deduce en este trimestre; mientras no se diga, no."),
    (r"Facturas de (\d{4}) que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su IVA \((-?[\d.,]+ €)\) se deduce en este trimestre .*? cuenta en (la renta|el Impuesto sobre Sociedades) y .*? no aquí\. "
     r"Su retención \((-?[\d.,]+ €)\) .*",
     r"Estas facturas son de \1 y llegaron cuando ese año ya estaba presentado: \2. Su IVA (\3) se descuenta en este trimestre, y lo que les "
     r"retuviste (\5) se paga también ahora. El gasto cuenta en \4 de \1.",
     "Facturas de 2026 que llegaron con ese año ya presentado (1): gestoria.pdf. Su IVA (21,00 €) se deduce en este trimestre (art. 99.Tres de "
     "la Ley del IVA). Su gasto es de 2026 y cuenta en la renta y en la contabilidad de ese año, no aquí. Su retención (15,00 €) va en el 111 "
     "o el 115 de este trimestre: se ingresa al pagarlas."),
    (r"Facturas de (\d{4}) que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su IVA \((-?[\d.,]+ €)\) se deduce en este trimestre .*? cuenta en "
     r"(la renta|el Impuesto sobre Sociedades) y .*",
     r"Estas facturas son de \1 y llegaron cuando ese año ya estaba presentado: \2. Su IVA (\3) se descuenta en este trimestre; el gasto cuenta en "
     r"\4 de \1.",
     "Facturas de 2026 que llegaron con ese año ya presentado (1): luz.pdf. Su IVA (21,00 €) se deduce en este trimestre (art. 99.Tres de la "
     "Ley del IVA). Su gasto es de 2026 y cuenta en la renta y en la contabilidad de ese año, no aquí."),
    (r"(Facturas|Compras) de (\d{4})(?: que llegaron con ese año ya presentado|, de antes de empezar) \(\d+\): (.*?)\. (?:Su IVA \((-?[\d.,]+ €)\) se deduce en este trimestre .*?\. )?Lo que "
     r"se gastó en .*? iba por módulos\.(?: Su retención .*)?",
     r"\1 de \2 que no iban en lo que se presentó de ese año: \3. Si traen IVA que se pueda descontar, se descuenta en este trimestre. Como ibas por módulos, lo que gastaste no cambia tu renta.",
     "Facturas de 2026 que llegaron con ese año ya presentado (1): cerveza.pdf. Lo que se gastó en 2026 no cambia la renta: iba por módulos."),
    (r"Facturas de (\d{4}) que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su gasto es de .*? cuenta en (la renta|el Impuesto sobre Sociedades) y .*",
     r"Estas facturas son de \1 y llegaron cuando ese año ya estaba presentado: \2. No traen IVA que descontar, y el gasto cuenta en \3 de \1.",
     "Facturas de 2026 que llegaron con ese año ya presentado (1): seguro.pdf. Su gasto es de 2026 y cuenta en la renta y en la contabilidad de "
     "ese año, no aquí."),
    (r"Facturas de (\d{4}) que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su IVA \((-?[\d.,]+ €)\) no se deduce aquí, porque (.*?): mira .*",
     r"Estas facturas son de \1 y llegaron cuando ese año ya estaba presentado: \2. Su IVA (\3) no se descuenta solo, porque \4. Pregunta a una "
     r"gestoría si puedes recuperarlo y cómo. Cuando lo sepas, dilo en «Facturas que llegaron tarde» y no se te avisa más.",
     "Facturas de 2026 que llegaron con ese año ya presentado (1): luz.pdf. Su IVA (21,00 €) no se deduce aquí, porque el régimen de IVA de 2026 "
     "o el de 2027 no es el general: mira si se puede deducir y dónde. Cuando esté visto, dilo en «Facturas que llegaron tarde» y no se avisa más."),
    (r"Facturas de (\d{4}) que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su IVA \((-?[\d.,]+ €)\) se resta en el 303 del 4\.º trimestre de (\d{4}), .*",
     r"Estas facturas son de \1 y llegaron cuando ese año ya estaba presentado: \2. Su IVA (\3) se te descuenta en el último trimestre de \4, con el de lo que compres este año. "
     r"Si ya las tenías antes de acabar \1, no va ahí, sino en lo que presentaste entonces: coméntalo con una gestoría y dilo en «Facturas que llegaron tarde».",
     "Facturas de 2026 que llegaron con ese año ya presentado (1): cerveza.pdf. Su IVA (63,00 €) se resta en el 303 del 4.º trimestre de 2027, con el de las compras de este año: en "
     "el régimen simplificado va en el último del año en que se recibe la factura (art. 99.Cuatro de la Ley del IVA y regla 2.ª de la Orden de módulos). Si ya la tenías en 2026, no: "
     "hay que rectificar el 303 del 4.º trimestre de 2026, y decirlo en «Facturas que llegaron tarde»."),
    (r"Facturas de (\d{4}) \(\d+\): (.*?)\. Han pasado más de cuatro años y su IVA \((-?[\d.,]+ €)\) .*",
     r"Estas facturas son de \1: \2. Han pasado más de cuatro años y su IVA (\3) ya no se puede descontar.",
     "Facturas de 2021 (1): luz.pdf. Han pasado más de cuatro años y su IVA (21,00 €) ya no se puede deducir (art. 99.Tres de la Ley del IVA)."),
    (r"Compras de (\d{4}) en las que el IVA lo declaras tú \(.*?\) que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su IVA.* se prepara en ese trimestre .*",
     r"Estas compras, en las que el IVA lo pagas tú y no quien vende (a otros países, por ejemplo), son de \1 y llegaron cuando ese año ya estaba presentado: \2. Hay que "
     r"declarar su IVA en el trimestre de cada una: ve a él y mira arriba, en «Corregir lo presentado», que te lo prepara. Si ya lo hiciste en la web de Hacienda, dilo en "
     r"«Facturas que llegaron tarde».",
     "Compras de 2026 en las que el IVA lo declaras tú (a otros países o con inversión del sujeto pasivo) que llegaron con ese año ya presentado (1): tela.pdf. "
     "Su IVA se declara, en los dos lados, en el periodo en que se devengó: la rectificativa del 303 de entonces se prepara en ese trimestre de 2026, en «Corregir lo presentado» "
     "(y el 390, si ya se presentó). Aquí no se suma nada; si ya está hecho en la sede, dilo en «Facturas que llegaron tarde»."),
    (r"Compras de (\d{4}) en las que el IVA lo declaras tú \(.*?\) que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su IVA, ([\d.,]+ €), va en un modelo 309 .*",
     r"Estas compras, en las que el IVA lo pagas tú y no quien vende (a otros países, por ejemplo), son de \1 y llegaron cuando ese año ya estaba "
     r"presentado: \2. Hay que pagarle a Hacienda su IVA, \3, con un modelo 309 del trimestre de cada una, que se hace en su web. No lo dejes: cuanto más tarde, más "
     r"recargo. Cuando esté hecho, dilo en «Facturas que llegaron tarde».",
     "Compras de 2026 en las que el IVA lo declaras tú (a otros países o con inversión del sujeto pasivo) que llegaron con ese año ya presentado (1): tela.pdf. "
     "Su IVA, 21,00 €, va en un modelo 309 del trimestre de cada una: preséntalo cuanto antes en la sede, con todo lo de aquel trimestre y, si ya hubo uno, marcado "
     "como complementaria y con lo que se pagó en la casilla 23 (y el 349, si son de la UE). Aquí no se suma nada; cuando esté hecho, dilo en «Facturas que llegaron tarde»."),
    (r"Compras de (\d{4}) en las que el IVA lo declaras tú \(.*?\) que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su IVA se declara, .*",
     r"Estas compras, en las que el IVA lo pagas tú y no quien vende (a otros países, por ejemplo), son de \1 y llegaron cuando ese año ya estaba "
     r"presentado: \2. Hay que corregir lo que presentaste entonces: coméntalo con una gestoría y, cuando esté hecho, dilo en «Facturas que llegaron tarde».",
     "Compras de 2026 en las que el IVA lo declaras tú (a otros países o con inversión del sujeto pasivo) que llegaron con ese año ya presentado (1): tela.pdf. "
     "Su IVA se declara, en los dos lados, en el periodo en que se devengó: rectifica el 303 de entonces (y el 349, si son de la UE). Aquí no se suma nada; "
     "cuando esté hecho, dilo en «Facturas que llegaron tarde»."),
    (r"Facturas de (\d{4}) en criterio de caja que llegaron con ese año ya presentado \(\d+\): (.*?)\. Su IVA \((-?[\d.,]+ €)\) .*",
     r"Estas facturas son de \1 y llegaron cuando ese año ya estaba presentado: \2. Su IVA (\3) se descuenta cuando las pagas; si ya estaban "
     r"pagadas, en este trimestre.",
     "Facturas de 2026 en criterio de caja que llegaron con ese año ya presentado (1): luz.pdf. Su IVA (21,00 €) se deduce cuando se pagan; si ya "
     "estaban pagadas, en este trimestre."),
    (r"(?:Facturas|Compras) de (\d{4})(?: que entraron con los cuatro trimestres ya presentados|, de antes de empezar) \((.*?)\): en módulos .*? en que se registran\.(.*)",
     r"Estas facturas son de \1, y no iban en lo que se presentó de ese año: \2. Como pagas por módulos, lo que gastas no cambia tu renta.\3",
     "Facturas de 2026 que entraron con los cuatro trimestres ya presentados (bebidas.pdf): en módulos lo que se gasta no cambia la renta (solo la amortización de lo que dura años), y no "
     "están en ningún 303 de 2026 ni en el 347 de aquí, que las pide en el trimestre en que se registran. Su IVA (63,00 €) se deduce en el 4T de 2027."),
    (r"Facturas de (\d{4}) que entraron con los cuatro trimestres ya presentados \((.*?)\): su gasto cuenta en (la renta|el Impuesto sobre Sociedades), .*? en que se registran\.(.*)",
     r"Estas facturas son de \1 y llegaron cuando ese año ya estaba presentado: \2. Su gasto cuenta en \3 de \1.\4",
     "Facturas de 2026 que entraron con los cuatro trimestres ya presentados (luz.pdf): su gasto cuenta en la renta, pero no están en ningún 303 "
     "de 2026 (ni en este 390) ni en el 347 de aquí, que las pide en el trimestre en que se registran. Su IVA (21,00 €) se deduce en el 1T de 2027."),
    # retenciones, normas pendientes y lo propio de cada régimen (recargo, módulos, sociedad)
    (r"Este trimestre toca ingresar retenciones: (.*)",
     r"Este trimestre tienes que pagar a Hacienda lo que has descontado a otros (a tus trabajadores, a profesionales o al dueño del "
     r"local): \1",
     "Este trimestre toca ingresar retenciones: el 111 (345,00 €) y el 115 (570,00 €). Se presentan hasta el 20/01/2027, antes que lo demás "
     "del trimestre."),
    (r"Para el 180 del año hacen falta la referencia catastral y la dirección del local alquilado, .*",
     "Para el resumen del alquiler del año te hará falta la referencia catastral del local: viene en el recibo del IBI o te la da el dueño. "
     "Se escribe en «Impuestos del año», en la ficha de quien te lo alquila.",
     "Para el 180 del año hacen falta la referencia catastral y la dirección del local alquilado, que no salen de la factura: se escriben en "
     "«Año», en la ficha de quien lo alquila."),
    (r"Ese importe es ya el 10 % con tope de 3\.000 € \(Real Decreto-ley 43/2026\), .*",
     "Este año, además de tus gastos, se te descuenta el 10 % de lo ganado (como mucho 3.000 €) en vez del 5 %: es una regla nueva que cuenta "
     "desde este trimestre para todo el año. Por eso este pago sale más bajo.",
     "Ese importe es ya el 10 % con tope de 3.000 € (Real Decreto-ley 43/2026), que cuenta para todo el año; en los trimestres anteriores "
     "era el 5 % con tope de 2.000 €. Por eso este pago sale más bajo."),
    # los registros de una factura son dos si se ha anulado: aquí se cuentan facturas
    (r"Hay (?:\d+ registros de facturas emitidas sin enviar a la AEAT, de )?(\d+) (?:registros de facturas emitidas sin enviar a la AEAT|facturas): con VERI\*FACTU se envían en cuanto se "
     r"emiten\.(.*)",
     r"Hay \1 facturas que has hecho y que todavía no se han mandado a Hacienda: se mandan en «Hacer una factura», con el certificado.\2",
     "Hay 10 registros de facturas emitidas sin enviar a la AEAT: con VERI*FACTU se envían en cuanto se emiten."),
    (r"Hay (?:un registro de facturas emitidas sin enviar a la AEAT|\d+ registros de facturas emitidas sin enviar a la AEAT, de una factura): con VERI\*FACTU se envían en cuanto se emiten\."
     r"(.*)",
     r"Hay una factura que has hecho y que todavía no se ha mandado a Hacienda: se manda en «Hacer una factura», con el certificado.\1",
     "Hay un registro de facturas emitidas sin enviar a la AEAT: con VERI*FACTU se envían en cuanto se emiten. No es de este trimestre: no impide presentarlo."),
    # lo mismo, contado en «Para decidir» y en los pasos
    (r"(?:1 registro de facturas emitidas sin enviar a la AEAT|\d+ registros de facturas emitidas sin enviar a la AEAT, de una factura)",
     "Manda a Hacienda la factura que has hecho: está sin enviar",
     "1 registro de facturas emitidas sin enviar a la AEAT"),
    (r"(?:\d+ registros de facturas emitidas sin enviar a la AEAT, de )?(\d+) (?:registros de facturas emitidas sin enviar a la AEAT|facturas)",
     r"Manda a Hacienda las \1 facturas que has hecho: están sin enviar",
     "4 registros de facturas emitidas sin enviar a la AEAT, de 2 facturas"),
    (r"Lo emitido con el programa en este trimestre \((.*?)\) es de prueba: .*",
     r"Lo que has facturado con el programa este trimestre (\1) es de prueba: no vale como factura, pero aquí está contando. Si solo estabas probando, anúlalo en «Hacer una "
     r"factura»; si lo has vendido de verdad, tu cliente necesita una factura que valga.",
     "Lo emitido con el programa en este trimestre (3 facturas) es de prueba: no vale como factura, pero cuenta en estos impuestos. Si solo era para probar, anúlalo en «Emitir»; "
     "si es de una venta de verdad, el cliente necesita una factura que valga."),
    # lo que deben los clientes (`resumen`, `cobros`)
    (r"1 factura emitida vencida sin cobrar \((.*)\)",
     r"Te deben \1 de una factura que ya tenía que estar pagada: mírala en «Hacer una factura».",
     "1 factura emitida vencida sin cobrar (121,00 €)"),
    (r"(\d+) facturas emitidas vencidas sin cobrar \((.*)\)",
     r"Te deben \2 de \1 facturas que ya tenían que estar pagadas: míralas en «Hacer una factura».",
     "4 facturas emitidas vencidas sin cobrar (3.513,30 €)"),
    (r"Recargo de equivalencia: por esta actividad no se presenta el 303 ni el 390 .*",
     "Estás en recargo de equivalencia: no presentas el IVA del trimestre ni el del año, porque tus proveedores ya se lo cobran de más "
     "en sus facturas y lo pagan ellos. En el pago a cuenta de tu renta, el IVA que cobras cuenta como ingreso y el que pagas, como gasto.",
     "Recargo de equivalencia: por esta actividad no se presenta el 303 ni el 390 (el IVA lo ingresan los proveedores con el recargo)."),
    (r"Recargo de equivalencia: por esta actividad no se presenta el 390\.",
     "Estás en recargo de equivalencia: no presentas el resumen del IVA del año.",
     "Recargo de equivalencia: por esta actividad no se presenta el 390."),
    # sin IVA: todo exento, o el régimen de la agricultura, la ganadería y la pesca
    (r"Todo lo que haces está exento de IVA: no se presenta el 303 ni el 390 .*",
     "Lo que haces no lleva IVA: no presentas el IVA del trimestre ni el resumen del año. El que pagas en tus compras no se recupera: cuenta como gasto.",
     "Todo lo que haces está exento de IVA: no se presenta el 303 ni el 390 (art. 71 del Reglamento del IVA), y el IVA que pagas en tus compras no se "
     "deduce: cuenta como gasto."),
    (r"Todo lo que haces está exento de IVA: no se presenta el 390 .*",
     "Lo que haces no lleva IVA: no presentas el resumen del IVA del año.",
     "Todo lo que haces está exento de IVA: no se presenta el 390 (art. 71.7 del Reglamento del IVA)."),
    (r"Hay ventas con IVA \(([\d.,]+ €) de base\) y en «Datos del año» pone que todo está exento: .*",
     r"Has apuntado ventas con IVA (\1 sin él), y en «Datos de tu negocio» pone que nada de lo que haces lo lleva: una de las dos cosas está mal. Si alguna "
     r"venta lleva IVA, hay que presentarlo cada trimestre: cambia «Cómo pagas el IVA» a «General» y consulta a una gestoría cuánto IVA puedes restar.",
     "Hay ventas con IVA (100,00 € de base) y en «Datos del año» pone que todo está exento: con una sola que lo lleve hay que presentar el 303, y se deduce "
     "solo una parte del IVA de las compras (prorrata). Si es así, cambia el régimen de IVA al general y elige la prorrata."),
    # lo de un libro o un Excel mal entendido
    (r"Lo retenido en (.*?) no es ninguno de los porcentajes que se retienen \(.*?\): (.*)\. Mira en «Ingresos» .*",
     r"Lo que te han retenido tus clientes en \1 no cuadra con lo que se retiene, que suele ser el 15 % (el 7 % si has empezado hace poco): \2. Mira en «Lo que has cobrado» si has "
     r"puesto el porcentaje en lugar de los euros: de eso depende lo que pagas de IRPF.",
     "Lo retenido en 2 ventas no es ninguno de los porcentajes que se retienen (15, 7, 19, 24, 2 o 1 %): Talleres Mar F-1, Talleres Mar F-2. Mira en «Ingresos» si «Retención» lleva el "
     "porcentaje en lugar de los euros."),
    (r"El IVA no sale en (\d+) ventas: (.*)\. Llevan su tipo de IVA y la cuota a cero: .*",
     r"En \1 ventas pone que llevan IVA y el IVA está a cero: \2. En «Lo que has cobrado», borra ese cero y sale solo; o, si vinieron de un libro o de un Excel, vuelve a traerlo.",
     "El IVA no sale en 5 ventas: Talleres Mar F-1, Talleres Mar F-2. Llevan su tipo de IVA y la cuota a cero: borra la cuota en «Ingresos», y sale sola. Si vinieron de un libro, puedes "
     "volver a traerlo."),
    (r"Ventas sin IVA a clientes de otro país de la UE, sin decir por qué no lo llevan: (.*)\. Dilo en «Ingresos», .*",
     r"Has apuntado ventas sin IVA a clientes de otro país de la Unión Europea: \1. En «Lo que has cobrado», di por qué no lo llevan (si es mercancía o "
     r"un servicio a una empresa): eso se declara aparte.",
     "Ventas sin IVA a clientes de otro país de la UE, sin decir por qué no lo llevan: Muebles Falsos SARL 12. Dilo en «Ingresos», en «Por qué no lleva IVA»: la "
     "mercancía y los servicios a una empresa de otro país van en la casilla 59 del 303 y en el 349. Si no, cuentan como exentas."),
    (r"Hay ventas sin IVA por ser a otro país o porque lo declara el cliente \((.*?)\), y no por estar exentas aquí: .*",
     r"Has vendido a otro país, o a alguien que declara el IVA por ti (\1): aunque no lo lleve, eso sí se declara. En «Datos de tu negocio», cambia «Cómo "
     r"pagas el IVA» a «General».",
     "Hay ventas sin IVA por ser a otro país o porque lo declara el cliente (F2026-00003), y no por estar exentas aquí: con ellas sí hay que presentar el 303. Cambia el régimen de IVA al "
     "general en «Datos del año»."),
    # el 309 de quien no presenta el 303 (`no_periodica`)
    (r"Modelo 309: el IVA de (.*?) lo declaras tú\. Son ([\d.,]+ €).*",
     r"Lo que te han cobrado en \1 viene sin IVA porque lo tienes que pagar tú a Hacienda: \2. Va en un modelo aparte (el 309), que sale abajo (si salen dos, son los "
     r"dos) y se presenta en el mismo plazo. Mira que el porcentaje de IVA sea el que toca: si no, se cambia en «Tipo de gasto».",
     "Modelo 309: el IVA de Tessuti Finti SRL IT-1 lo declaras tú. Son 1.048,00 €: se presenta y se paga aparte, en el mismo plazo que lo demás del trimestre. Mira que "
     "el tipo de IVA sea el suyo: si no se dice otro en «Tipo de gasto», va al 21 %."),
    (r"El 309 de .*? sale a (-?[\d.,]+ €) por un abono, .*",
     "Este trimestre has devuelto más de lo que has comprado sin IVA: el modelo 309 no sale a pagar y no se presenta. El IVA que pagaste a Hacienda por lo que has devuelto se "
     "pide en su web (se llama «rectificar» el 309 de aquel trimestre).",
     "El 309 de compras de bienes a otros países de la UE sale a -21,00 € por un abono, y Hacienda no admite uno que no salga a pagar: no se presenta. Si el abono es de una "
     "compra de otro trimestre, pide en la sede que rectifiquen el 309 de aquel."),
    (r"Compras del (\d)T, que ya está presentado, en las que el IVA lo declaras tú \((.*?)\): su IVA, ([\d.,]+ €), va en un 309 .* se presentó con otro programa .*",
     r"Hay facturas del \1.º trimestre que llegaron después de presentarlo (\2), y su IVA se lo tienes que pagar tú a Hacienda: \3. Va en un modelo 309 de aquel trimestre. Como "
     r"lo presentaste con otro programa, mira allí si ya iban; si no, hay que presentarlo en la web de Hacienda. Pídele ayuda a una gestoría.",
     "Compras del 1T, que ya está presentado, en las que el IVA lo declaras tú (Möbel Erfunden GmbH 12): su IVA, 21,00 €, va en un 309 del 1T, no en el de ahora. Ese "
     "trimestre se presentó con otro programa y no se sabe si ya iban en él: si no, preséntalo en la sede, con todo lo de aquel trimestre y, si ya hubo uno, como "
     "complementaria."),
    (r"Compras del (\d)T, que ya está presentado, en las que el IVA lo declaras tú \((.*?)\): su IVA, ([\d.,]+ €), va en un 309 .*",
     r"Ha llegado una factura del \1.º trimestre cuando ya lo habías presentado (\2), y su IVA se lo tienes que pagar tú a Hacienda: \3. Va en un modelo 309 de aquel trimestre: "
     r"ve a él y mira arriba, en «Corregir lo presentado», que te lo prepara. No lo dejes: cuanto más tarde, más recargo. Si no lo has hecho nunca, pídele ayuda a una gestoría.",
     "Compras del 1T, que ya está presentado, en las que el IVA lo declaras tú (Möbel Erfunden GmbH 12): su IVA, 21,00 €, va en un 309 del 1T, no en el de ahora. Se "
     "prepara en el 1T, en «Corregir lo presentado»: con todo lo de aquel trimestre y, si ya hubo uno, como complementaria."),
    (r"Las compras de bienes a otros países de la UE pasan este año de 10\.000 €: .* \((.*?)\)\. Dale tu NIF-IVA .*",
     r"Este año ya has comprado más de 10.000 € de género o de material a otros países de la Unión Europea. Desde ahí el IVA se paga aquí, y no el del otro país, que te han "
     r"cobrado en \1. Hay que pedirle a Hacienda un número especial (el NIF-IVA, con el modelo 036) y dárselo a quien te vende para que no te cobre su IVA. Coméntalo con una "
     r"gestoría.",
     "Las compras de bienes a otros países de la UE pasan este año de 10.000 €: desde ahí su IVA se declara aquí, con el 309, y el proveedor no tiene que cobrar el de su país "
     "(Möbel Erfunden GmbH 12). Dale tu NIF-IVA (se pide con el 036) y que te haga la factura sin él (art. 14 de la Ley del IVA)."),
    (r"Los bienes de la UE no se declaran aquí mientras no pasen de 10\.000 € al año .*? Estas compras han venido sin él \((.*?)\) y van en el 309: .*",
     r"Mientras compres menos de 10.000 € al año a otros países de la Unión Europea, lo normal es que te cobren el IVA de allí y aquí no haya que hacer nada. En \1 no te lo han "
     r"cobrado: ese IVA se paga aquí, y si lo haces así tendrás que seguir igual este año y los dos siguientes.",
     "Los bienes de la UE no se declaran aquí mientras no pasen de 10.000 € al año (art. 14 de la Ley del IVA): el proveedor cobra el IVA de su país. Estas compras han venido sin "
     "él (Möbel Erfunden GmbH 12) y van en el 309: al presentarlo eliges declararlas aquí todas, este año y los dos siguientes."),
    # lo que se presenta una vez al año, ya presentado, y ha cambiado (`sustitutivas`)
    (r"El (\d{3}) de (\d{4}) ya se presentó y ahora no sale igual: (.+?)\. .*",
     r"El modelo \1 de \2 ya lo presentaste y, con lo que hay ahora, no diría lo mismo: \3. Algo se ha cambiado después. Si lo de ahora es lo bueno, hay que cambiarlo también en la "
     r"web de Hacienda: ve a «Impuestos del año» y mira arriba, en «Corregir lo presentado», que te dice cómo. Si no, deja el dato como estaba.",
     "El 347 de 2026 ya se presentó y ahora no sale igual: cambia una línea. Algo se ha tocado después. Si lo de ahora es lo bueno, hay que cambiarlo también en Hacienda: en «Año» "
     "(2026), en «Corregir lo presentado»."),
    (r"De lo del año (\d{4}) ya presentado, ahora no salen igual (.+?)\. Algo .*",
     r"De lo que ya presentaste del año \1 hay modelos que, con lo que hay ahora, no dirían lo mismo: \2. Algo se ha cambiado después. Si lo de ahora es lo bueno, hay que cambiarlos "
     r"también en la web de Hacienda: ve a «Impuestos del año» y mira arriba, en «Corregir lo presentado», que te dice cómo. Si no, deja el dato como estaba.",
     "De lo del año 2026 ya presentado, ahora no salen igual el 390 (cambian 3 casillas) y el 347 (cambia una línea). Algo se ha tocado después. Si lo de ahora es lo bueno, hay que "
     "cambiarlo también en Hacienda: en «Año» (2026), en «Corregir lo presentado»."),
    (r"La renta de (\d{4}) ya se presentó y ahora sale otra cosa: (.+?)\. Si lo de ahora es lo bueno, .*",
     r"La renta de \1 ya la presentaste y, con lo que hay ahora, saldría otra cosa: \2. Algo se ha cambiado después. Si lo de ahora es lo bueno, hay que corregirla en la web de "
     r"Hacienda: ve a «Impuestos del año» y mira arriba, en «Corregir lo presentado», que te dice cómo. Si no, deja el dato como estaba.",
     "La renta de 2026 ya se presentó y ahora sale otra cosa: rendimiento neto de la actividad, 9.718,67 € al presentarla y 9.538,67 € ahora. Si lo de ahora es lo bueno, hay que "
     "rectificarla: en «Año» (2026), en «Corregir lo presentado»."),
    # lo que ya se presentó y ha cambiado (`rectificar`)
    (r"El (\d+ del? .+?) ya se presentó y ahora sale distinto: (-?[\d.,]+ €) presentado, (-?[\d.,]+ €) ahora\. .*",
     r"El modelo \1 ya lo presentaste y, con lo que hay ahora, saldría distinto: entonces, \2; ahora, \3. Algo se ha cambiado después. Si lo de ahora es lo bueno, hay que corregir "
     r"lo que presentaste: ve a ese trimestre y mira arriba, en «Corregir lo presentado», que te dice cómo. Si no, deja el dato como estaba.",
     "El 303 del 1.º trimestre ya se presentó y ahora sale distinto: 262,00 € presentado, 114,00 € ahora. Algo se ha tocado después. Si lo de ahora es lo bueno, se corrige con una "
     "autoliquidación rectificativa: en el 1T, en «Corregir lo presentado»."),
    (r"El (\d+ del? .+?) ya se presentó y ahora deja a compensar otra cantidad: (-?[\d.,]+ €) presentado, (-?[\d.,]+ €) ahora\. .*",
     r"El modelo \1 ya lo presentaste y, con lo que hay ahora, lo que te queda a favor para los siguientes cambia: entonces, \2; ahora, \3. Algo se ha cambiado después. Si lo de ahora "
     r"es lo bueno, hay que corregir lo que presentaste: ve a ese trimestre y mira arriba, en «Corregir lo presentado», que te dice cómo. Si no, deja el dato como estaba.",
     "El 303 del 2.º trimestre ya se presentó y ahora deja a compensar otra cantidad: 262,00 € presentado, 114,00 € ahora. Algo se ha tocado después. Si lo de ahora es lo bueno, se "
     "corrige con una autoliquidación rectificativa: en el 2T, en «Corregir lo presentado»."),
    (r"Al (\d+ del? .+?), ya presentado, le faltan? (una compra|\d+ compras) en las? que .*",
     r"Al modelo \1, que ya presentaste, le falta algo que ha llegado después: \2 de las que no llevan IVA porque lo declaras tú (a otros países, por ejemplo). Lo que sale es lo mismo, "
     r"pero hay que declararlo: ve a ese trimestre y mira arriba, en «Corregir lo presentado», que te lo prepara.",
     "Al 303 del 4.º trimestre de 2026, ya presentado, le falta una compra en la que el IVA lo declaras tú, y sale lo mismo. Se corrige con una autoliquidación rectificativa: en el "
     "4T de 2026, en «Corregir lo presentado»."),
    (r"Del (.+? trimestre.*?), ya presentado, ahora no salen igual (.+)\. Algo se ha tocado después\. .*",
     r"Lo que presentaste del \1 ya no sale igual con lo que hay ahora: \2. Algo se ha cambiado después. Si lo de ahora es lo bueno, hay que corregir lo que presentaste: ve a ese "
     r"trimestre y mira arriba, en «Corregir lo presentado», que te dice cómo. Si no, deja el dato como estaba.",
     "Del 1.º trimestre, ya presentado, ahora no salen igual el 303 (262,00 € presentado, 114,00 € ahora) y el 130 (0,00 € presentado, 151,37 € ahora). Algo se ha tocado después. "
     "Si lo de ahora es lo bueno, se corrigen una a una: en el 1T, en «Corregir lo presentado»."),
    (r"El (\d+ del? .+?) no se presentó y ahora sale a pagar: (-?[\d.,]+ €)\. .*",
     r"El modelo \1 no lo presentaste, porque no salía nada, y con lo que hay ahora hay que pagar \2. Si es así, se presenta aunque sea tarde: ve a ese trimestre y mira arriba, en "
     r"«Corregir lo presentado», que te lo prepara. No lo dejes: cuanto más tarde, más recargo.",
     "El 309 del 1.º trimestre (compras de bienes a otros países de la UE) no se presentó y ahora sale a pagar: 114,00 €. Algo se ha tocado después. Si lo de ahora es lo bueno, se "
     "presenta fuera de plazo: en el 1T, en «Corregir lo presentado»."),
    (r"El (\d+ del? .+?) ya se presentó y ahora sale menor: (-?[\d.,]+ €) presentado, (-?[\d.,]+ €) ahora\. No hace falta presentar nada: .*",
     r"El modelo \1 ya lo presentaste y, con lo que hay ahora, saldría menos a pagar: entonces, \2; ahora, \3. No tienes que hacer nada: lo que pagaste de más se descuenta en el "
     r"siguiente o en la renta.",
     "El 130 del 1.º trimestre ya se presentó y ahora sale menor: 262,00 € presentado, 114,00 € ahora. No hace falta presentar nada: el 130 va sumando desde enero, y lo que se pagó "
     "de más se descuenta en el siguiente del año o, si no queda ninguno, en la renta."),
    # los trimestres que se presentaron con otro programa (`presentados.avisos`)
    (r"Aquí no hay ninguna venta del (\d)T de (\d{4}), que se presentó con otro programa\. .*",
     r"No has apuntado nada de lo que cobraste en el \1.º trimestre de \2, que se presentó con otro programa. Para lo que pagas ahora no importa: el programa sigue desde lo que se "
     r"presentó. Pero los resúmenes del año y tu renta tienen que llevar lo de todo el año: tráelo de los libros de aquel programa, en «Venir de otro programa».",
     "Aquí no hay ninguna venta del 3T de 2026, que se presentó con otro programa. Para seguir vale lo presentado, pero el 390, el 347, los libros y la renta de 2026 tienen que llevar "
     "lo de todo el año: tráelo de los libros de aquel programa, en «Venir de otro programa»."),
    (r"Lo que se presentó con otro programa no sale igual con lo que hay en esta carpeta: (.*)\. Para seguir vale lo presentado; .*",
     r"Lo que se presentó con otro programa no sale igual con lo que hay aquí (\1): seguramente falta alguna factura de entonces. No cambia nada: para seguir vale lo que se "
     r"presentó.",
     "Lo que se presentó con otro programa no sale igual con lo que hay en esta carpeta: 303 del 1T, 262,00 € presentado y 114,00 € aquí. Para seguir vale lo presentado; la "
     "diferencia es lo que falta aquí (facturas por revisar o sin documento) o un error de entonces."),
    (r"De lo presentado con otro programa hasta el (\d)T, aquí faltan (.*?)\. El 130, que suma desde enero, .*",
     r"De lo que se presentó con otro programa hasta el \1.º trimestre, aquí faltan \2. Para lo que pagas ahora no importa: el programa sigue desde lo que se presentó. Pero los "
     r"resúmenes del año y tu renta tienen que llevar lo de todo el año: tráelo de los libros de aquel programa, en «Venir de otro programa».",
     "De lo presentado con otro programa hasta el 3T, aquí faltan 66.000,00 € de ventas y 43.894,74 € de gastos. El 130, que suma desde enero, parte de lo que dice su "
     "justificante. Pero el 390, el 347, los libros y la renta de 2026 solo llevan lo que hay aquí: tráelo de los libros de aquel programa, en «Venir de otro programa»."),
    (r"El (.*?) de (\d{4}) se presentó con otro programa y aquí no hay ni ventas suyas ni el justificante de su 130\. .*",
     r"El \1 de \2 se presentó con otro programa, y aquí no está ni lo que se cobró ni el PDF que da Hacienda al presentar el pago a cuenta de la renta (130). Ese pago va "
     r"sumando todo el año: sin eso, el de ahora sale mal. Trae el PDF, en «Venir de otro programa».",
     "El 3T de 2026 se presentó con otro programa y aquí no hay ni ventas suyas ni el justificante de su 130. El de ahora suma desde enero y resta lo ya pagado: sin eso sale mal. "
     "Trae el justificante, en «Venir de otro programa»."),
    (r"El (.*?) de (\d{4}) se presentaron con otro programa y aquí no hay ni ventas suyas ni el justificante de su 130\. .*",
     r"El \1 de \2 se presentaron con otro programa, y aquí no está ni lo que se cobró ni los PDF que da Hacienda al presentar el pago a cuenta de la renta (130). Ese pago va "
     r"sumando todo el año: sin eso, el de ahora sale mal. Trae los PDF, en «Venir de otro programa».",
     "El 1T y el 2T de 2026 se presentaron con otro programa y aquí no hay ni ventas suyas ni el justificante de su 130. El de ahora suma desde enero y resta lo ya pagado: sin eso "
     "sale mal. Trae el justificante, en «Venir de otro programa»."),
    (r"No está el justificante del 130 del (.*?) de (\d{4}), que se present(?:ó|aron) con otro programa\. El de ahora resta ([\d.,]+ €), .*",
     r"No está el PDF de Hacienda del pago a cuenta de la renta (130) del \1 de \2, que se hizo con otro programa. Se da por pagado lo que sale con estos datos: \3. Si fue otra "
     r"cosa, trae el PDF en «Venir de otro programa»; si no te tocaba hacerlo, dilo en «Datos del año».",
     "No está el justificante del 130 del 3T de 2026, que se presentó con otro programa. El de ahora resta 242,56 €, lo que sale aquí para él. Si se pagó otra cosa, trae su "
     "justificante en «Venir de otro programa»; si no había que presentarlo, dilo en «Datos del año», en «Pago a cuenta de la renta»."),
    (r"Falta el justificante del 303 del (\d)T de (\d{4}), que se presentó con otro programa: .*",
     r"Falta el PDF de la declaración del IVA del \1.º trimestre de \2, que se presentó con otro programa: ahí dice si quedó IVA a tu favor para restarlo ahora. Tráelo, en «Venir de "
     r"otro programa».",
     "Falta el justificante del 303 del 3T de 2026, que se presentó con otro programa: sin él no se sabe si quedó IVA a compensar. Tráelo, en «Venir de otro programa»."),
    (r"El (.*?) de (\d{4}) se present(?:ó|aron) con otro programa y aquí faltan (.*) de lo que se declaró\. .*",
     r"El \1 de \2 se declaró con otro programa y aquí faltan \3 de entonces. Los resúmenes del año y tu renta tienen que llevar lo de todo el año: tráelo de los libros de aquel "
     r"programa, en «Venir de otro programa».",
     "El 1T, el 2T y el 3T de 2026 se presentaron con otro programa y aquí faltan 66.000,00 € de ventas y 43.894,74 € de gastos de lo que se declaró. El 390, el 347, los libros y "
     "la renta tienen que llevar lo de todo el año: tráelo de los libros de aquel programa, en «Venir de otro programa»."),
    (r"Los 130 de este año que se presentaron con otro programa bajan ([\d.,]+ €) .*",
     r"Las declaraciones de este año que se presentaron con otro programa llevan una rebaja de \1, porque el año pasado ganaste poco: las de ahora también la llevan.",
     "Los 130 de este año que se presentaron con otro programa bajan 100,00 € por lo que se ganó el año anterior (casilla 13): los de ahora, lo mismo."),
    (r"Un proveedor ha recuperado el IVA de lo que no se le ha pagado \((.*?)\)\. .*Comunícaselo a Hacienda con el modelo 952 .*",
     r"No has pagado una factura (\1) y quien te la hizo ha recuperado su IVA: el que tú te descontaste hay que devolverlo, y el programa ya lo resta en este "
     r"trimestre. Además tienes que avisar a Hacienda con un formulario de su web (el modelo 952) antes de que acabe el plazo del IVA.",
     "Un proveedor ha recuperado el IVA de lo que no se le ha pagado (Ejemplo SL R-1). Se restan 210,00 € de lo que se deduce en este trimestre. "
     "Comunícaselo a Hacienda con el modelo 952 antes de que acabe el plazo del IVA de este trimestre (art. 24.2.b del Reglamento del IVA)."),
    (r"Este trimestre recuperas ([\d.,]+ €) de IVA de facturas que no te han pagado \((.*?)\): .*",
     r"Este trimestre recuperas \1 de IVA de facturas que no te han pagado (\2): el programa ya lo resta. La venta sigue contando en lo que has ganado. Además tienes que avisar "
     r"a Hacienda con un formulario de su web (el modelo 952), en el mes siguiente a hacer cada una de esas facturas.",
     "Este trimestre recuperas 210,00 € de IVA de facturas que no te han pagado (R2026-1): la venta sigue contando. Hay que comunicárselo a Hacienda con el modelo 952 en el "
     "mes siguiente a cada factura rectificativa (art. 24.2.a del Reglamento del IVA)."),
    # compras en las que el IVA lo declara quien compra (`isp`)
    (r"Compras en las que el IVA lo declaras tú \(inversión del sujeto pasivo\): (.*)\. Va en los dos lados del 303: .*",
     r"En estas compras el IVA no te lo cobran, lo declaras tú: \1. El programa lo suma y lo resta en el IVA del trimestre; si todo es del negocio, no "
     r"pagas nada por ellas.",
     "Compras en las que el IVA lo declaras tú (inversión del sujeto pasivo): Nube Inventada Inc. Va en los dos lados del 303: en las casillas 12 y 13 y, si "
     "se deduce, con las demás compras."),
    (r"Compras en las que el IVA lo declaras tú \(inversión del sujeto pasivo\): (.*)\. Va en la casilla 53 del 303 de este trimestre .*",
     r"En estas compras el IVA no te lo cobran, lo declaras tú: \1. Lo pagas con el IVA de este trimestre y, si es del negocio, el programa te lo resta en el "
     r"último del año.",
     "Compras en las que el IVA lo declaras tú (inversión del sujeto pasivo): Nube Inventada Inc. Va en la casilla 53 del 303 de este trimestre y, si se "
     "deduce, se resta en la cuenta del año, que se hace en el último."),
    (r"Facturas que dicen que el IVA lo declara quien las recibe \(inversión del sujeto pasivo\): (.*)\. Se ha puesto al 21 %\. .*",
     r"Estas facturas vienen sin IVA porque te toca declararlo a ti: \1. El programa lo hace solo, al 21 %. Si es la obra de una vivienda puede ser el 10 %: "
     r"elígelo en «Tipo de gasto», en «El IVA lo declaras tú».",
     "Facturas que dicen que el IVA lo declara quien las recibe (inversión del sujeto pasivo): Encofrados Sur SL 14. Se ha puesto al 21 %. Si es otro tipo (el "
     "10 % en la obra de una vivienda), elígelo en «Tipo de gasto de cada proveedor», en «El IVA lo declaras tú»."),
    # lo que pasa por la aduana (`aduana`)
    (r"Mercancía o bienes comprados fuera de la UE, y falta el DUA: (.*)\. Su IVA se paga en la aduana .*",
     r"Has comprado cosas fuera de la Unión Europea: \1. Al llegar se paga su IVA en la aduana, y lo recuperas con el papel que da la aduana (se llama DUA). Pídeselo a quien "
     r"te las trajo (el transportista) y ponlo en la carpeta con las facturas. Si todavía no han llegado, no hagas nada.",
     "Mercancía o bienes comprados fuera de la UE, y falta el DUA: Telas de Suiza AG. Su IVA se paga en la aduana y se deduce con el documento de la importación: pídeselo a "
     "quien la trajo y déjalo en la carpeta. Si aún no ha llegado, no hay que hacer nada."),
    (r"Mercancía o bienes comprados fuera de la UE, y falta lo que se pagó en la aduana: (.*)\. Su IVA y sus aranceles .*",
     r"Has comprado cosas fuera de la Unión Europea: \1. Lo que se paga por ellas en la aduana también es un gasto tuyo: pon en la carpeta el papel de la aduana (el DUA) o la "
     r"factura del transportista que lo pagó. Si todavía no han llegado, no hagas nada.",
     "Mercancía o bienes comprados fuera de la UE, y falta lo que se pagó en la aduana: Telas de Suiza AG. Su IVA y sus aranceles son más gasto: deja en la carpeta el documento "
     "de la importación (el DUA) o la factura de la agencia que lo pagó. Si aún no ha llegado, no hay que hacer nada."),
    (r"Facturas que cobran el IVA de la aduana o aranceles, y falta el DUA: (.*)\. Ese IVA se deduce .*",
     r"Quien te trajo algo de fuera de la Unión Europea pagó su IVA en la aduana y te lo ha cobrado en su factura: \1. Para recuperar ese IVA hace falta el papel de la aduana (se "
     r"llama DUA): pídeselo y ponlo en la carpeta con las facturas.",
     "Facturas que cobran el IVA de la aduana o aranceles, y falta el DUA: Transportes Inventados SL 77. Ese IVA se deduce con el documento de la importación, no con la factura de "
     "la agencia: pídeselo y déjalo en la carpeta. Mientras, lo que cobra sin IVA cuenta todo como gasto."),
    (r"Facturas que cobran el IVA de la aduana o aranceles, y no se sabe de qué DUA son: (.*)\. Mira que los importes .*",
     r"El transportista te ha cobrado lo que pagó en la aduana (\1), pero no cuadra con el papel de la aduana que hay en la carpeta. Mira que los importes de los dos estén bien.",
     "Facturas que cobran el IVA de la aduana o aranceles, y no se sabe de qué DUA son: Transportes Inventados SL 77. Mira que los importes de los dos papeles estén bien. Si lo "
     "que cobra sin IVA es lo que ya está en un DUA, quita esa línea al corregir la factura: si no, cuenta dos veces."),
    (r"DUA que se da por cobrado en la factura de una agencia que no lo nombra, .*: (.*)\. Lo que se pagó en la aduana .*",
     r"El papel de la aduana y la factura del transportista parecen de lo mismo, pero no coinciden del todo: \1. Mira que sea así: si no, el programa está quitando de esa factura "
     r"algo que no debe.",
     "DUA que se da por cobrado en la factura de una agencia que no lo nombra, y los importes no son iguales: 26ES00280110012345 en la 77 de Transportes Inventados SL. Lo que se pagó en "
     "la aduana se quita de lo que esa factura cobra sin IVA, para no contarlo dos veces. Mira que sea así."),
    (r"DUA sin recargo de equivalencia: (.*)\. En lo que es para revender, .*",
     r"En el papel de la aduana (\1) no está el recargo que te cobran por no presentar el IVA. Míralo en el papel (la fila B01) y, si está, escríbelo.",
     "DUA sin recargo de equivalencia: 26ES00280110012345. En lo que es para revender, la aduana lo cobra con el IVA (la fila B01): mira si falta al escribirlo. En los envíos de poco "
     "valor (H7) va dentro del IVA, sin decirlo: entonces está bien."),
    (r"Compras sin IVA a quien no tiene un NIF español ni un número de IVA de la UE: (.*)\. Si es de fuera de la UE .*",
     r"No se sabe de dónde es quien te ha cobrado esto sin IVA: \1. Si es una empresa de fuera de la Unión Europea (un programa, un anuncio, algo por "
     r"Internet), el IVA lo declaras tú: en «Tipo de gasto», elige «Sí, al 21 %» en «El IVA lo declaras tú» y pon su país. Si son cosas que te han traído, pon solo su país. Si "
     r"es de aquí y no lleva IVA, elige «No».",
     "Compras sin IVA a quien no tiene un NIF español ni un número de IVA de la UE: Nube Inventada Inc 77. Si es de fuera de la UE (un programa, publicidad, un "
     "servicio por Internet), el IVA lo declaras tú: elígelo en «Tipo de gasto de cada proveedor», en «El IVA lo declaras tú», y pon su país. Si es mercancía, pon "
     "solo su país: su IVA se paga en la aduana. Si está exenta o es un recibo de aquí, elige «No»."),
    # el género que queda al cerrar (`inicio._genero`)
    (r"El negocio cerró el (\S+)\. Si te quedas el género que no se vendió, .*? y lleva IVA, .*",
     r"El negocio cerró el \1. Si te quedas lo que no se vendió (bebida, ropa…), o lo regalas, para Hacienda es como si lo vendieras: apúntalo en lo que has cobrado, por lo que vale y con su IVA. "
     "Si lo devuelves a quien te lo vendió, guarda la factura del abono.",
     "El negocio cerró el 15/08/2026. Si te quedas el género que no se vendió, o lo regalas, es como venderlo: cuenta como ingreso por su precio de mercado (art. 28.4 de la Ley del IRPF) y lleva IVA, "
     "si se dedujo al comprarlo (arts. 9.1.º y 79.Tres de la Ley del IVA). Escríbelo en «Ingresos». Lo que devuelvas a un proveedor va en su abono."),
    (r"El negocio cerró el (\S+)\. Si te quedas el género que no se vendió, .*",
     r"El negocio cerró el \1. Si te quedas lo que no se vendió (bebida, ropa…), o lo regalas, para Hacienda es como si lo vendieras: apúntalo en lo que has cobrado, por lo que vale. Si lo devuelves a "
     "quien te lo vendió, guarda la factura del abono.",
     "El negocio cerró el 15/08/2026. Si te quedas el género que no se vendió, o lo regalas, es como venderlo: cuenta como ingreso por su precio de mercado (art. 28.4 de la Ley del IRPF). Escríbelo en "
     "«Ingresos». Lo que devuelvas a un proveedor va en su abono."),
    # lo que se compró para durar y se va: vendido, roto o para casa (`bienes.avisos_bajas`)
    (r"Factura de venta que no está entre los ingresos de (\d{4}): (.*?), la de (.*?)\. Emítela .*",
     r"Dices que \3 se vendió con la factura \2, y esa factura no está en lo que has cobrado en \1. Hazla (o apúntala, si ya está hecha), o corrige su número en «Impuestos del año».",
     "Factura de venta que no está entre los ingresos de 2026: 26-101, la de «Torno». Emítela o escríbela en «Ingresos», para que cuente su IVA, o corrige el "
     "número en «Año»."),
    (r"Recibos de agricultores o ganaderos sin retención: (.*?)\. A una persona .*",
     r"A quien te vende su cosecha o su ganado (\1) tienes que descontarle el 2 % de lo que le pagas y dárselo a Hacienda (el 1 % si engorda cerdos o aves; a un "
     "pescador, nada). Si ya se lo descontaste, escríbelo en su factura.",
     "Recibos de agricultores o ganaderos sin retención: Huerta Imaginaria. A una persona o a una comunidad de bienes se le retiene el 2 % de lo que se le paga, "
     "también de la compensación (el 1 % por engordar"),
    (r"El 115 de este trimestre lleva (\S+ €) retenidos de (\S+ €) de alquiler, .*? Mira la base y la retención de (.*)\.",
     r"Al pagar el alquiler del local has descontado \1 de \2, y lo que se descuenta es el 19 %. Hacienda no lo va a admitir: mira los importes de \3.",
     "El 115 de este trimestre lleva 285,00 € retenidos de 1.000,00 € de alquiler, y lo que se retiene es el 19 %: Hacienda no admite más del 20 %. Mira la base y la retención de "
     "Local Inventado."),
    (r"Retención hecha solo sobre el precio, en recibos de agricultores o ganaderos: (.*?)\. Va sobre todo .*",
     r"A quien te vende su cosecha o su ganado (\1) le has descontado para Hacienda menos de lo que toca: el tanto por ciento va sobre todo lo que le pagas, "
     "también sobre la compensación. Lo que hay que dar a Hacienda es lo que se debió descontar.",
     "Retención hecha solo sobre el precio, en recibos de agricultores o ganaderos: Huerta Imaginaria. Va sobre todo lo que se paga, el precio más la "
     "compensación (consulta V1293-21 de la Dirección General de Tributos)"),
    (r"Al libro de bienes de inversión le falta: (.*?)\. La matrícula .*",
     r"Hacienda te puede pedir la lista de lo que compraste para durar (una furgoneta, una máquina…). Le falta: \1. La matrícula se escribe con cada cosa, en "
     "«Impuestos del año»; la factura, si la tienes, ponla en la carpeta con las demás.",
     "Al libro de bienes de inversión le falta: la matrícula de Furgoneta. La matrícula y la referencia catastral se escriben con el bien, en «Año»"),
    (r"Bien vendido sin el número de su factura: (.*?)\. Escríbelo .*",
     r"Dices que \1 se vendió, pero no con qué factura: escribe su número en «Impuestos del año». Mientras no esté, ese dinero cuenta como una venta más y pagas de más.",
     "Bien vendido sin el número de su factura: «Torno». Escríbelo en «Año»: sin él, lo cobrado cuenta como una venta más del negocio."),
    (r"El negocio cerró el ([\d/]+) y no se ha dicho qué ha sido de sus bienes \((.*?)\)\. Dilo en «Año», con el día y la razón de cada uno\. (?:Si te los quedas .*)?Después de ese trimestre .*",
     r"Cerraste el negocio el \1, y falta decir qué ha sido de lo que compraste para durar (\2): si se vendió, se tiró o te lo has quedado. Dilo en «Impuestos del año». Si te lo quedas y al "
     r"comprarlo descontaste su IVA, tienes que hacer una factura con el IVA de lo que vale ahora.",
     "El negocio cerró el 15/08/2026 y no se ha dicho qué ha sido de sus bienes (Furgoneta, Horno). Dilo en «Año», con el día y la razón de cada uno. Si te los quedas y se dedujo su IVA, lo "
     "llevan por lo que valen hoy (arts. 9.1.º y 79.Tres de la Ley del IVA): haz la factura y escribe allí su número. Después de ese trimestre ya no se amortizan."),
    (r"Bien dado de baja sin decir por qué: (.*?)\. Dilo .*",
     r"Has apuntado que \1 ya no está en el negocio, pero no por qué: dilo en «Impuestos del año» (se vendió, se rompió, lo robaron…).",
     "Bien dado de baja sin decir por qué: «Torno». Dilo en «Año» (y, si se vendió, el número de la factura): en los impuestos no es lo mismo venderlo que tirarlo."),
    (r"Bien que ya no se usa en el negocio: (.*?)\. Si se dedujo su IVA .*",
     r"\1 ya no se usa en el negocio. Si te lo quedas tú y al comprarlo descontaste su IVA, tienes que hacer una factura con el IVA de lo que vale ahora. Escribe su número en "
     r"«Impuestos del año».",
     "Bien que ya no se usa en el negocio: «Torno». Si se dedujo su IVA al comprarlo, quedárselo lleva IVA por lo que vale hoy (arts. 9.1.º y 79.Tres de la Ley del IVA): haz la "
     "factura y escribe su número en «Año»."),
    (r"Bien que ya no está: (.*?)\. Guarda lo que lo demuestre \(.*?\).*? Lo que le quedaba por amortizar \(([\d.,]+ €)\) no es un gasto .*",
     r"Ya no tienes \1. Guarda algo que lo demuestre (la denuncia, el parte del seguro o el recibo del punto limpio), por si Hacienda pregunta. Los \2 que quedaban por descontar "
     r"no son un gasto del negocio: son una pérdida tuya, y aquí no se apunta. Díselo a quien te haga la renta.",
     "Bien que ya no está: «Compresor» (roto o tirado). Guarda lo que lo demuestre (la denuncia, el parte del seguro, el recibo del punto limpio): sin ello, Hacienda "
     "puede pedir parte del IVA que se dedujo (art. 107.Seis de la Ley del IVA). Lo que le quedaba por amortizar (935,45 €) no es un gasto del negocio, sino una pérdida "
     "patrimonial, que aquí no se cuenta: díselo a quien haga la renta."),
    (r"Bien que ya no está: (.*?)\. Guarda lo que lo demuestre .*",
     r"Ya no tienes \1. Guarda algo que lo demuestre (la denuncia, el parte del seguro o el recibo del punto limpio), por si Hacienda pregunta.",
     "Bien que ya no está: «Compresor» (roto o tirado). Guarda lo que lo demuestre (la denuncia, el parte del seguro, el recibo del punto limpio)."),
    (r"Venta de un bien del negocio: (.*?)\. Valía ([\d.,]+ €) .*? se vende por ([\d.,]+ €).*?\. Lo que se gana, ([\d.,]+ €), no va en el pago a cuenta: .*",
     r"Has vendido \1 por \3, y para Hacienda ya solo valía \2 (lo que costó menos lo que has ido descontando). Los \4 de diferencia no cuentan en el pago a cuenta: van en tu "
     r"renta, y «Impuestos del año» ya los suma.",
     "Venta de un bien del negocio: «Furgoneta» (factura 26-102). Valía 1.910,79 € (lo que costó menos lo ya amortizado) y se vende por 3.000,00 €. Lo que se gana, 1.089,21 €, no "
     "va en el pago a cuenta: es una ganancia patrimonial, que «Renta» ya suma (sin restar lo que costara venderlo)."),
    (r"Venta de un bien del negocio: (.*?)\. Valía ([\d.,]+ €) .*? se vende por ([\d.,]+ €).*?\. Lo que se pierde, ([\d.,]+ €), no va en el pago a cuenta: .*",
     r"Has vendido \1 por \3, y para Hacienda todavía valía \2 (lo que costó menos lo que has ido descontando). Los \4 que pierdes no son un gasto del negocio: en tu renta se restan "
     r"de lo que ganes vendiendo otras cosas.",
     "Venta de un bien del negocio: «Elevador» (factura 26-101). Valía 4.641,32 € (lo que costó menos lo ya amortizado) y se vende por 4.000,00 €. Lo que se pierde, 641,32 €, no va "
     "en el pago a cuenta: es una pérdida patrimonial, que en la renta solo se resta de otras ganancias."),
    (r"Venta sin IVA de un bien de inversión: (.*?)\. Se vende antes .*? Haz la factura con su IVA\.",
     r"Has vendido \1 sin IVA, y sí lo lleva: costó 3.005,06 € o más y no han pasado cinco años desde que lo compraste. Haz la factura con su IVA.",
     "Venta sin IVA de un bien de inversión: «Láser» (factura 26-9). Se vende antes de los cinco años en que se regulariza el de su compra, y entonces lo lleva aunque se usara para algo "
     "exento (art. 20.Uno.24.º de la Ley del IVA). Haz la factura con su IVA."),
    (r"Venta sin IVA de un bien de inversión: (.*?)\. Se vende antes .*? Por esa venta hay que presentar un 303, .*",
     r"Has vendido \1 sin IVA, y sí lo lleva, aunque lo que haces normalmente no: costó 3.005,06 € o más y no han pasado cinco años desde que lo compraste. Por esa venta hay que presentar "
     r"el IVA de ese trimestre, que aquí no se prepara: coméntalo con una gestoría (también puedes recuperar una parte del que pagaste al comprarlo).",
     "Venta sin IVA de un bien de inversión: «Láser» (factura 26-9). Se vende antes de los cinco años en que se regulariza el de su compra, y entonces lo lleva aunque se usara para algo "
     "exento (art. 20.Uno.24.º de la Ley del IVA). Por esa venta hay que presentar un 303, que aquí no se prepara, y en él se deduce la parte del IVA de la compra que toca a los años que "
     "quedan (art. 110)."),
    (r"Régimen de la agricultura, la ganadería y la pesca: no se presenta el 303 ni el 390\. .*",
     "En el campo y en la pesca no presentas el IVA: quien te compra te paga una compensación (el 12 % o el 10,5 %), que cuenta como ingreso, y el IVA que "
     "pagas tú cuenta como gasto.",
     "Régimen de la agricultura, la ganadería y la pesca: no se presenta el 303 ni el 390. La compensación que cobras (el 12 % o el 10,5 %) cuenta como "
     "ingreso, y el IVA que pagas, como gasto."),
    (r"Régimen de la agricultura: aquí tu renta va en estimación directa \(con el 130\)\. .*",
     "Aquí el IRPF se calcula con lo que cobras y gastas de verdad. Si es porque pediste salir de los módulos, ya no puedes cobrar la compensación: te toca el IVA normal. Y si sigues "
     "en los módulos del campo, este programa no hace lo que presentas: coméntalo con una gestoría.",
     "Régimen de la agricultura: aquí tu renta va en estimación directa (con el 130). Si es porque has renunciado a los módulos de la renta o al régimen simplificado del IVA, no "
     "puedes estar en él: el IVA te toca en el general (art. 124.Dos de la Ley del IVA). Y si tu renta va por los módulos del campo, lo que se presenta es el 131 agrario, que aquí no "
     "se hace."),
    (r"(Módulos|Régimen de la agricultura): en (\d+) hubo (.*?)\. Con eso no se puede estar en (?:módulos|él) en (\d+): .*",
     r"En \2 pasaste de lo que se admite para pagar por módulos o estar en el régimen del campo (\3). En \4 te tocan otros impuestos: no presentes este trimestre sin hablarlo con una "
     r"gestoría.",
     "Módulos: en 2025 hubo 260.000,00 € de ventas, y el tope son 250.000 €. Con eso no se puede estar en módulos en 2026: desde el 1 de enero, y durante los tres años siguientes, la "
     "renta va en estimación directa (con el 130) y el IVA, en el régimen general (arts. 34 del Reglamento del IRPF y 122 de la Ley del IVA). Cambia el régimen en «Datos del año» o, "
     "si esas cifras no son las buenas, corrígelas en 2025."),
    (r"Módulos: la actividad empezó con (\S+) (personas|vehículos).*?, y el tope de esta actividad son (\d+): no puede estar en módulos en (\d+) .*",
     r"Empezaste con \1 \2, y para pagar por módulos son \3 como mucho: en \4 no puedes. Coméntalo con una gestoría antes de presentar nada.",
     "Módulos: la actividad empezó con 9 personas (el titular también cuenta), y el tope de esta actividad son 8: no puede estar en módulos en 2026 (art. 3 de la Orden de módulos)."),
    (r"(?:Módulos|Régimen de la agricultura): en (\d+) hay (.*?)\. Con eso no se puede seguir en (?:módulos|él) en (\d+)(.*?): desde .*",
     r"En \1 has pasado de lo que se admite para seguir como estás (\2). Desde el 1 de enero de \3 te tocan otros impuestos\4: habla con una gestoría cuanto antes.",
     "Módulos: en 2026 hay 260.000,00 € de ventas, y el tope son 250.000 €. Con eso no se puede seguir en módulos en 2027: desde el 1 de enero de 2027, y durante los tres años "
     "siguientes, la renta va en estimación directa (con el 130) y el IVA, en el régimen general (arts. 34 del Reglamento del IRPF y 122 de la Ley del IVA). Se le dice a Hacienda con "
     "el modelo 036."),
    (r"(?:Módulos|Régimen de la agricultura): a este paso, en (\d+) serán (.*?)\. Quien lo pasa no puede seguir en (?:módulos|él) en (\d+)(.*)\.",
     r"Si sigues a este ritmo, en \1 serán \2. Entonces, en \3 no podrías seguir pagando por módulos ni en el régimen del campo\4.",
     "Módulos: a este paso, en 2026 serán unos 280.000 € de ventas (van 140.000,00 €), y el tope son 250.000 €. Quien lo pasa no puede seguir en módulos en 2027."),
    (r"Módulos: en (\d+) hay (\S+ €) facturados a empresas y (\S+ €) a personas con su NIF\. .*? en el tope de (\S+ €) .*? en (\d+).*",
     r"En \1 has cobrado \2 a empresas y \3 a personas que te dieron su NIF. Si esas personas son autónomos, cuenta todo junto: quien factura más de \4 a otros negocios no puede "
     r"seguir en módulos en \5.",
     "Módulos: en 2026 hay 100.000,00 € facturados a empresas y 40.000,00 € a personas con su NIF. Si esas personas son autónomos y compran para su negocio, también cuentan en el tope "
     "de 125.000 € facturados a otros negocios. Quien lo pasa no puede seguir en módulos en 2027."),
    (r"Régimen de la agricultura, la ganadería y la pesca: no se presenta el 390\.",
     "En el campo y en la pesca no presentas el resumen del IVA del año.",
     "Régimen de la agricultura, la ganadería y la pesca: no se presenta el 390."),
    (r"En el IVA, una actividad del campo va normalmente en su régimen especial .*",
     "Quien vive del campo normalmente no presenta el IVA: cobra una compensación en su lugar. Aquí pone «General». Si no es tu caso, cámbialo en «Datos de tu "
     "negocio», en «Cómo pagas el IVA».",
     "En el IVA, una actividad del campo va normalmente en su régimen especial (sin 303 y cobrando una compensación del 12 % o el 10,5 %), si no se ha "
     "renunciado a él. Aquí está puesto el general: compruébalo, y cámbialo en «Datos del año» si no es así."),
    # el IVA en una sola declaración al año (`iva_anual`)
    (r"IVA en declaración anual: una sociedad no la puede elegir .*",
     "Aquí pone que presentas el IVA una vez al año, y una sociedad no puede: es solo para personas y para negocios de varias personas. Cambia «Cómo pagas el IVA» en «Datos de tu negocio».",
     "IVA en declaración anual: una sociedad no la puede elegir (art. 163 novovicies de la Ley del IVA). Es de personas físicas, y de comunidades de bienes o sociedades civiles "
     "formadas solo por ellas. Cambia el «Régimen de IVA» en «Datos del año»."),
    (r"IVA en declaración anual: no la puede elegir un negocio de varios si alguno no es una persona \((.*?); art\. .*",
     r"Aquí pone que presentáis el IVA una vez al año, y no se puede si alguno de los que formáis el negocio no es una persona (\1). Cambia «Cómo pagas el IVA» en «Datos de tu negocio».",
     "IVA en declaración anual: no la puede elegir un negocio de varios si alguno no es una persona (Talleres Inventados, S.L.; art. 163 novovicies de la Ley del IVA). Cambia el "
     "«Régimen de IVA» en «Datos del año»."),
    (r"IVA en declaración anual: no se puede tener a la vez que el criterio de caja .*",
     "El IVA una vez al año y el IVA al cobrar y al pagar (criterio de caja) no se pueden tener a la vez. Deja solo uno en «Datos de tu negocio».",
     "IVA en declaración anual: no se puede tener a la vez que el criterio de caja (art. 163 tricies de la Ley del IVA). Deja solo uno en «Datos del año»."),
    (r"IVA en declaración anual: solo la puede elegir quien no pasó de 85\.000,00 € de volumen de operaciones el año anterior, y en (\d{4}) fueron ([\d.,]+ €) .*",
     r"El IVA una vez al año es solo para quien el año anterior no facturó más de 85.000 €, y tú en \1 facturaste \2. Cambia «Cómo pagas el IVA» en «Datos de tu negocio».",
     "IVA en declaración anual: solo la puede elegir quien no pasó de 85.000,00 € de volumen de operaciones el año anterior, y en 2026 fueron 91.200,00 € (art. 163 tricies de la Ley "
     "del IVA). Cambia el «Régimen de IVA» en «Datos del año»."),
    (r"IVA en declaración anual: el negocio empezó el ([\d/]+), y lo vendido en \d{4} se eleva al año entero .*? son ([\d.,]+ €), .*",
     r"El IVA una vez al año es solo para quien no factura más de 85.000 € en un año. Empezaste el \1, y lo que vendiste hasta diciembre sería, en un año entero, \2. Cambia «Cómo pagas el IVA» "
     r"en «Datos de tu negocio».",
     "IVA en declaración anual: el negocio empezó el 05/10/2026, y lo vendido en 2026 se eleva al año entero para ver si se puede elegir (art. 163 novovicies de la Ley del IVA): son "
     "99.545,45 €, más de 85.000,00 €. Cambia el «Régimen de IVA» en «Datos del año»."),
    (r"IVA en declaración anual: la primera venta apuntada de (\d{4}) es del ([\d/]+)\. .*? serían ([\d.,]+ €), .*",
     r"Tu primera venta de \1 aquí es del \2. Si empezaste entonces, para poder declarar el IVA una vez al año se mira lo que habrías vendido en un año entero: \3, y el tope son "
     r"85.000,00 €. Compruébalo.",
     "IVA en declaración anual: la primera venta apuntada de 2026 es del 01/07/2026. Si el negocio empezó entonces, lo vendido se eleva al año entero para ver si se puede elegir (art. 163 "
     "novovicies de la Ley del IVA): serían 99.184,78 €, más de 85.000,00 €. Compruébalo."),
    (r"IVA en declaración anual: el (.*?) de (\d{4}) constan? como presentados? con su 303, .*",
     r"Diste por presentado el IVA del \1 de \2, y aquí pone que lo presentas una vez al año, que vale para el año entero. Si de verdad lo presentaste, cambia «Cómo pagas el IVA» en «Datos de tu "
     r"negocio». Si no, quita la marca de presentado y vuelve a ponerla.",
     "IVA en declaración anual: el 1T de 2027 consta como presentado con su 303, y el régimen vale para el año entero. Si se presentó así, el tuyo es el general: cámbialo en «Datos del año». Si no, "
     "quita la marca de presentado y vuelve a ponerla."),
    (r"IVA en declaración anual: falta la cuota de referencia, .* un 0\. Con lo apuntado aquí de (\d{4}) serían ([\d.,]+ €)\.",
     r"Falta decir lo que salió de IVA el año pasado, sumando sus cuatro declaraciones: de ahí salen los tres adelantos que te cobra Hacienda, y mientras aquí son cero. Con lo que hay apuntado de "
     r"\1 serían \2. Escríbelo en «Datos de tu negocio».",
     "IVA en declaración anual: falta la cuota de referencia, lo que salió de IVA en 2026 sumando sus declaraciones. De ella salen los pagos a cuenta que cobra Hacienda, y mientras aquí son cero. Se "
     "ve en la sede los cinco primeros días de abril, julio y octubre (el importe de cada pago, por cuatro): escríbela en «Datos del año»; si empezaste este año, un 0. Con lo apuntado aquí de 2026 "
     "serían 4.000,00 €."),
    (r"IVA en declaración anual: falta la cuota de referencia, .* un 0\.",
     "Falta decir lo que salió de IVA el año pasado, sumando sus cuatro declaraciones: de ahí salen los tres adelantos que te cobra Hacienda, y mientras aquí son cero. Escríbelo en «Datos de tu "
     "negocio»; si empezaste este año, un 0.",
     "IVA en declaración anual: falta la cuota de referencia, lo que salió de IVA en 2026 sumando sus declaraciones. De ella salen los pagos a cuenta que cobra Hacienda, y mientras aquí son cero. Se "
     "ve en la sede los cinco primeros días de abril, julio y octubre (el importe de cada pago, por cuatro): escríbela en «Datos del año»; si empezaste este año, un 0."),
    (r"IVA en declaración anual: la cuota de referencia \(([\d.,]+ €)\) sale de sumar .*? la cuarta parte: ([\d.,]+ €)\. .*",
     r"Según las declaraciones que presentaste, el año pasado salieron \1 de IVA. Este año Hacienda te cobrará tres adelantos de la cuarta parte, \2 cada uno. Compáralo con lo que ponga su web los cinco "
     r"primeros días de abril; si allí es otro importe, escribe en «Datos de tu negocio» ese por cuatro.",
     "IVA en declaración anual: la cuota de referencia (4.000,00 €) sale de sumar lo que dieron los 303 de 2026 que se presentaron (casilla 46), y cada pago a cuenta es la cuarta parte: 1.000,00 €. "
     "Compáralo con lo que enseñe la sede los cinco primeros días de abril: si allí es otro importe, escribe aquí, en «Datos del año», ese por cuatro."),
    (r"IVA en declaración anual: la cuota de referencia escrita \(([\d.,-]+ €)\) no es la suma .*? \(([\d.,]+ €)\)\. .*",
     r"Has escrito que el año pasado salieron \1 de IVA, y según las declaraciones que presentaste fueron \2. Si es lo que pone la web de Hacienda, déjalo así.",
     "IVA en declaración anual: la cuota de referencia escrita (4.000,00 €) no es la suma de lo que dieron los 303 de 2026 que se presentaron (3.500,00 €). Si es lo que enseña la sede, "
     "déjala así."),
    (r"IVA en declaración anual: de enero a septiembre no se presenta nada de IVA\. .*",
     "Tu IVA se presenta una vez al año, en enero. Mientras, Hacienda te cobra en tu cuenta tres adelantos, el 20 de abril, de julio y de octubre: cada uno, la cuarta parte de lo que salió el año pasado. "
     "Esto se pide en el modelo 036 (para 2027, en marzo). La declaración de enero todavía no tiene modelo: aquí verás la cuenta, pero no su fichero.",
     "IVA en declaración anual: de enero a septiembre no se presenta nada de IVA. El 20 de abril, de julio y de octubre Hacienda cobra en tu cuenta la cuarta parte de lo que salió de IVA el año anterior, "
     "y en enero se declara el año entero, restando esos tres pagos. Se elige en el modelo 036, con la cuenta en la que se cobra: para 2027, en marzo; después, en diciembre del año anterior o al darse de "
     "alta. El modelo de la declaración de enero aún no está aprobado: aquí sale la cuenta, pero no su fichero."),
    (r"IVA en declaración anual: el resumen del año ya es la declaración de enero, .*",
     "Con el IVA una vez al año todavía no se sabe si hará falta además el resumen (modelo 390). Lo de aquí te sirve para revisar.",
     "IVA en declaración anual: el resumen del año ya es la declaración de enero, y falta la Orden que diga si además hay que presentar el 390. Lo de aquí sirve para revisar: su fichero no se prepara."),
    (r"IVA en declaración anual: este año el volumen de operaciones \(([\d.,]+ €)\) pasa de 85\.000,00 €: .*",
     r"Este año ya has facturado \1, más de 85.000 €: el que viene tendrás que volver a presentar el IVA cada trimestre.",
     "IVA en declaración anual: este año el volumen de operaciones (90.000,00 €) pasa de 85.000,00 €: el que viene vuelves al 303 de cada trimestre (art. 163 tricies de la Ley del IVA)."),
    # el pago a cuenta de la renta que puede no tocar (`pagos_130`)
    (r"Actividad agrícola, ganadera, forestal o pesquera: el 130 es el 2 % .*",
     "En el campo y en la pesca, el pago a cuenta de la renta es el 2 % de lo que cobras en el trimestre, no una parte de lo que ganas. Las ayudas para "
     "comprar maquinaria o tierras y las indemnizaciones no cuentan: si has apuntado alguna, di qué es en «Por qué no lleva IVA».",
     "Actividad agrícola, ganadera, forestal o pesquera: el 130 es el 2 % de lo que se cobra en el trimestre, no el 20 % de lo que se gana (apartado II del "
     "modelo). Las subvenciones de capital y las indemnizaciones no cuentan: si has apuntado alguna en «Ingresos», dilo en «Por qué no lleva IVA»."),
    (r"El (\dT(?: y \dT)*) se dio por presentado sin el 130, .*",
     r"Diste por presentado el \1 sin el pago a cuenta de la renta (130), y con lo que has puesto ahora sí te tocaba. Quita la marca de presentado, haz ese "
     r"pago (fuera de plazo) y vuelve a ponerla.",
     "El 1T se dio por presentado sin el 130, y con lo que pone ahora en «Datos del año», «Pago a cuenta de la renta (130)», sí tocaba. Quita la marca de "
     "presentado, presenta el 130 (fuera de plazo) y vuelve a ponerla."),
    (r"El 130 sí toca: .* fue el ([\d,]+ %)\. .*",
     r"El pago a cuenta de la renta (130) sí te toca: el año pasado te retuvieron solo en el \1 de lo que facturaste, y para librarse hace falta el 70 %. "
     r"Cambia la respuesta en «Datos de tu negocio».",
     "El 130 sí toca: en «Datos del año», «Pago a cuenta de la renta (130)» pone que no, porque el año pasado llevó retención el 70 % o más de lo facturado, y "
     "con lo que hay aquí de 2025 fue el 40 %. Mientras lo ponga, no se presenta ni sale en los plazos."),
    (r"Este año ha llevado retención el ([\d,]+ %) de lo facturado: el año que viene el 130 tampoco toca\.",
     r"Este año te han retenido en el \1 de lo que has facturado: el año que viene tampoco tendrás que hacer el pago a cuenta de la renta (130).",
     "Este año ha llevado retención el 80 % de lo facturado: el año que viene el 130 tampoco toca."),
    (r"Este año ha llevado retención el ([\d,]+ %) de lo facturado: el año que viene el 130 sí toca .*",
     r"Este año te han retenido en el \1 de lo que has facturado, y hace falta el 70 %: el año que viene sí tendrás que hacer el pago a cuenta de la renta "
     r"(130). Cuando empiece el año, cambia la respuesta en «Datos de tu negocio».",
     "Este año ha llevado retención el 60 % de lo facturado: el año que viene el 130 sí toca (hace falta el 70 %). Cámbialo en «Datos del año», «Pago a "
     "cuenta de la renta (130)» cuando empiece el año."),
    (r"El año en que se empieza, el 130 se mira cada trimestre: en este ha llevado retención el ([\d,]+ %) de lo facturado y hay que presentarlo .*",
     r"El año en que empiezas, el pago a cuenta de la renta (130) se mira cada trimestre. En este te han retenido en el \1 de lo que has facturado, y para "
     r"librarse hace falta el 70 %: tienes que hacerlo.",
     "El año en que se empieza, el 130 se mira cada trimestre: en este ha llevado retención el 50 % de lo facturado y hay que presentarlo (no tocaría con el "
     "70 %)."),
    (r"El año en que se empieza, el 130 se mira cada trimestre: en este ha llevado retención el ([\d,]+ %) de lo facturado y no hay que presentarlo\.",
     r"El año en que empiezas, el pago a cuenta de la renta (130) se mira cada trimestre. En este te han retenido en el \1 de lo que has facturado: no tienes "
     r"que hacerlo.",
     "El año en que se empieza, el 130 se mira cada trimestre: en este ha llevado retención el 90 % de lo facturado y no hay que presentarlo."),
    (r"El 130 no hace falta: el año pasado llevó retención el ([\d,]+ %) de lo facturado, .*",
     r"No tienes por qué hacer el pago a cuenta de la renta (130): el año pasado te retuvieron en el \1 de lo que facturaste, y con el 70 % basta. Dilo en "
     r"«Datos de tu negocio» y dejará de salir.",
     "El 130 no hace falta: el año pasado llevó retención el 85 % de lo facturado, y con el 70 % o más no hay que presentarlo (art. 109 del Reglamento del "
     "IRPF). Dilo en «Datos del año», «Pago a cuenta de la renta (130)», y deja de salir."),
    (r"El 130 puede que no haga falta: en este trimestre ha llevado retención el ([\d,]+ %) de lo facturado\. .*",
     r"Puede que no tengas que hacer el pago a cuenta de la renta (130): este trimestre te han retenido en el \1 de lo que has facturado. Si el año pasado fue "
     r"el 70 % o más, o si has empezado este año, no te toca. Dilo en «Datos de tu negocio».",
     "El 130 puede que no haga falta: en este trimestre ha llevado retención el 100 % de lo facturado. Si el año pasado también llegó al 70 %, o si has "
     "empezado este año, no hay que presentarlo (art. 109 del Reglamento del IRPF). Dilo en «Datos del año», «Pago a cuenta de la renta (130)»."),
    (r"Compras de mercancía sin recargo de equivalencia: (.*?)\. En recargo, .*",
     r"Estas compras de mercancía vienen sin el recargo que te tienen que cobrar: \1. Pide al proveedor que rehaga la factura y dile "
     r"que estás en recargo de equivalencia.",
     "Compras de mercancía sin recargo de equivalencia: Telas Sol SL 12. En recargo, el proveedor tiene que cobrarlo en la factura: "
     "pídele que la rectifique (y dile que estás en recargo)."),
    (r"Módulos \((.*?), (.*)\): según la .*",
     r"Pagas por módulos (\2): las cifras salen de las tablas oficiales de este año y de lo que escribas en «Datos del año». "
     r"Revísalo con la gestoría las primeras veces.",
     "Módulos (673.2, Otros cafés y bares): según la Orden HAC/1425/2025, de 9 de diciembre (BOE-A-2025-25272). Revísalo las primeras "
     "veces."),
    (r"Régimen simplificado con declaraciones trimestrales: no se presenta el 390 .*",
     "Pagas el IVA por módulos: no presentas el resumen del IVA del año.",
     "Régimen simplificado con declaraciones trimestrales: no se presenta el 390 (instrucciones del 390)."),
    (r"Sociedad: no hay 130\. .*",
     "Es una sociedad: no hay pago a cuenta de la renta. Sus pagos a cuenta y su impuesto del año (Impuesto sobre Sociedades) salen "
     "en «Contabilidad».",
     "Sociedad: no hay 130. Los pagos fraccionados (202) y el Impuesto sobre Sociedades del año (200) salen en «Contabilidad»."),
    # comunidades de bienes y sociedades civiles
    (r"El NIF del negocio \(empieza por ([A-Z])\) es de (.*?), y en «Datos del año» pone «(.*?)»\. Elige «(.*?)» en «Forma»: .*",
     r"Por su NIF (empieza por \1), este negocio es de \2, y aquí está apuntado como «\3». Cámbialo a «\4» en «Datos de tu negocio», arriba del "
     r"todo: si no, salen impuestos que no le tocan y faltan los suyos.",
     "El NIF del negocio (empieza por E) es de una comunidad de bienes o una herencia yacente, y en «Datos del año» pone «Autónomo (persona "
     "física)». Elige «Comunidad de bienes o sociedad civil (atribución de rentas)» en «Forma»: con la otra salen impuestos que no le tocan y "
     "faltan los suyos."),
    (r"Falta decir quiénes forman la comunidad y qué parte tiene cada uno .*",
     "Falta decir de quiénes es el negocio y qué parte tiene cada uno (en «Datos de tu negocio», «Quiénes la forman»): el pago a cuenta de la renta lo "
     "hace cada uno por su lado, con su NIF.",
     "Falta decir quiénes forman la comunidad y qué parte tiene cada uno (en «Datos del año», «Quiénes la forman»): el pago a cuenta de la renta (130) lo "
     "presentan ellos, cada uno con su parte, y no la comunidad."),
    (r"Comunidad de bienes o sociedad civil: el IVA y las retenciones los presenta ella; .*",
     "Sois varios: el IVA lo presenta el negocio, con su NIF. El pago a cuenta de la renta (modelo 130) lo presenta cada uno por su lado, con el suyo y "
     "por su parte: salen abajo, uno por persona.",
     "Comunidad de bienes o sociedad civil: el IVA y las retenciones los presenta ella; el 130 (el pago a cuenta de la renta), cada uno de los que la "
     "forman, con su NIF y su parte. Sale abajo, uno por persona."),
    (r"Lo que ganó cada uno el año pasado con sus negocios \(en «Quiénes la forman»\) no está escrito: falta el de (.*?)\. Si fueron .*",
     r"¿Cuánto ganó el año pasado con sus negocios \1? Si fueron 12.000 € o menos, su pago a cuenta de la renta baja. Se escribe en «Quiénes la "
     r"forman» (es el rendimiento neto de su renta).",
     "Lo que ganó cada uno el año pasado con sus negocios (en «Quiénes la forman») no está escrito: falta el de Ana Inventada. Si fueron 12.000 € o "
     "menos, su 130 baja entre 25 y 100 € (casilla 13)."),
    (r"La cuota de autónomo sin NIF \(no dice de quién es\) cuenta como gasto de la comunidad .*",
     "La cuota de autónomo está apuntada sin decir de quién es, y se reparte entre todos. Si cada uno paga la suya, apúntala en «Gastos sin factura» con su "
     "NIF: le baja la renta solo a él.",
     "La cuota de autónomo sin NIF (no dice de quién es) cuenta como gasto de la comunidad y se reparte entre todos. Si cada uno paga la suya, apúntala en "
     "«Gastos sin factura» con su NIF y es gasto solo suyo (si salió del banco de la comunidad, allí «No es un gasto»)."),
    (r"Alquiler de inmuebles: para el IRPF solo es una actividad económica si .*",
     "Si solo alquilas y no tienes a nadie contratado a jornada completa para llevarlo, no tienes que hacer el pago a cuenta de la renta (modelo 130): lo que "
     "ganas va en la renta como alquiler, no como negocio. El IVA sí se presenta.",
     "Alquiler de inmuebles: para el IRPF solo es una actividad económica si hay una persona contratada a jornada completa para llevarlo (art. 27.2 de la Ley "
     "del IRPF), y aquí no hay ningún sueldo."),
    # facturas con un IVA que no es el de aquí
    (r"Facturas de proveedores de otros países con su IVA \((\d+)\): (.*?)\. Ese IVA no se deduce .*",
     r"Tienes facturas de otros países que traen el IVA de allí (\2). Ese IVA no se recupera aquí: todo lo que pagaste cuenta como gasto.",
     "Facturas de proveedores de otros países con su IVA (1): hotel.pdf. Ese IVA no se deduce en el 303 (se le pide a ese país, modelo "
     "360): aquí todo lo pagado cuenta como gasto."),
    (r"Facturas con el IVA de aquí y el NIF de otro país \((\d+)\): (.*?)\. Se deducen, pero .*",
     r"Tienes facturas con el IVA de España y el NIF de otro país (\2). Busca en ellas el NIF español de quien vende y ponlo en «Facturas»; si no lo llevan, pide otra que sí: "
     r"es el que vale para recuperar ese IVA.",
     "Facturas con el IVA de aquí y el NIF de otro país (1): tienda.pdf. Se deducen, pero con el NIF español de quien vende, que tiene que estar en la factura "
     "(art. 6.1.d del Reglamento de facturación): ponlo en «Facturas» o, si no lo lleva, pide una que lo lleve."),
    (r"Facturas con un tipo de IVA que no es de aquí \((\d+)\): (.*?)\. Si es IGIC .*",
     r"Hay facturas con un IVA que no es de los de aquí (\2). Si es de Canarias o de otro país, no se descuenta: en «Tipo de gasto» de "
     r"ese proveedor, pon «IVA %» a 0. Si está mal leída, corrígela en «Facturas».",
     "Facturas con un tipo de IVA que no es de aquí (1): canarias.pdf. Si es IGIC o IVA de otro país, no se deduce: pon «IVA %» a 0 en el "
     "tipo de gasto de ese proveedor. Si está mal leída, corrígela en «Facturas». Tal como está, el 303 la deduce y el resumen del año no "
     "tiene casilla para ella."),
    # compras y ventas con otros países de la Unión Europea
    (r"Modelo 349: hay operaciones con empresas de otros países de la UE; el 349 de este trimestre sale abajo \((.*?)\)\. Se presenta (.*)",
     r"Has vendido o comprado a empresas de otros países de la Unión Europea (\1): además del IVA hay que presentar un resumen de esas "
     r"operaciones (modelo 349), que está con los demás del trimestre. Con él no se paga nada. Se presenta \2",
     "Modelo 349: hay operaciones con empresas de otros países de la UE; el 349 de este trimestre sale abajo (2.650,00 €). Se presenta "
     "del 1 al 20 del mes siguiente (el del 4.º trimestre, hasta el 30 de enero)."),
    (r"Modelo 349 mensual \(.*?\): (.*)\. Cada uno se presenta (.*)",
     r"Has vendido más de 50.000 € en un trimestre a empresas de otros países de la Unión Europea: el resumen de esas operaciones (modelo 349) va mes a mes, y no por "
     r"trimestres. Son: \1. Con él no se paga nada. Cada uno se presenta \2",
     "Modelo 349 mensual (las entregas y los servicios a la UE pasan de 50.000 € en este trimestre o en uno de los cuatro anteriores, art. 81 del Reglamento del IVA): "
     "el de abril: 60.000,00 €. Cada uno se presenta del 1 al 20 del mes siguiente (el de julio, hasta el 20 de septiembre; el de diciembre, hasta el 30 de enero)."),
    (r"Modelo 349: rectifica lo declarado en otros periodos: (.*)\.",
     r"Se ha devuelto o corregido algo de una venta o una compra a otro país de la UE que ya habías declarado: el resumen de esas operaciones "
     r"(modelo 349) corrige lo de entonces (\1).",
     "Modelo 349: rectifica lo declarado en otros periodos: Société Inventée SARL, el 1.er trimestre de 2026, de 10.500,00 € a 8.500,00 €."),
    (r"Modelo 369 \(ventanilla única de la Unión\): (-?[\d.,]+ €) de IVA de otros países de la UE, .* hasta el (\S+), aunque .*",
     r"Has vendido a particulares de otros países de la Unión Europea con el IVA de su país: \1. Ese IVA no va con el de aquí: se declara y se paga aparte, con el modelo 369, "
     r"hasta el \2, aunque caiga en fin de semana o festivo.",
     "Modelo 369 (ventanilla única de la Unión): 51,26 € de IVA de otros países de la UE, por país y tipo abajo. Se presenta y se paga hasta el 31/07/2026, aunque caiga en fin de "
     "semana o festivo."),
    (r"Modelo 369 \(ventanilla única de la Unión\): este trimestre no hay ventas por la ventanilla, pero se presenta igual, sin actividad, "
     r"hasta el (\S+), .*",
     r"Este trimestre no has vendido a particulares de otros países de la UE con el IVA de su país, pero Hacienda espera igual el modelo 369, "
     r"vacío, hasta el \1. Se deja de presentar cuando te das de baja en la «ventanilla única» (con el modelo 035).",
     "Modelo 369 (ventanilla única de la Unión): este trimestre no hay ventas por la ventanilla, pero se presenta igual, sin actividad, "
     "hasta el 31/10/2026, mientras no te des de baja en ella (modelo 035)."),
    (r"369: hay ventas por la ventanilla única escritas a mano \(([\d.,-]+ €)\): .* hasta el (\S+)\.",
     r"Has escrito a mano ventas a particulares de otros países de la UE (\1). El IVA que les has cobrado va en otra declaración, el modelo 369, y el programa no puede hacerla: no "
     r"sabe de qué país es cada venta. Rellénala en la web de Hacienda, con lo de cada país, hasta el \2.",
     "369: hay ventas por la ventanilla única escritas a mano (300,00 €): no dicen de qué país son ni su IVA. Hay que presentarlo a mano en el formulario de Hacienda, con lo de "
     "cada país, hasta el 31/07/2026."),
    (r"Modelo 369: lleva correcciones de ventas de trimestres ya declarados, con la diferencia de IVA de cada uno: (.*)\.",
     r"Se ha devuelto o corregido algo de ventas a otros países de la UE que ya habías declarado: el modelo 369 de este trimestre lleva la "
     r"diferencia de IVA (\1).",
     "Modelo 369: lleva correcciones de ventas de trimestres ya declarados, con la diferencia de IVA de cada uno: Francia, 1.er trimestre "
     "de 2026, -40,00 €."),
    (r"Modelo 349: en (.*?), ya presentado, no iba (.*)\. Si no se declaró, se presenta una complementaria.*",
     r"En el resumen de operaciones con la Unión Europea (modelo 349) que ya presentaste (\1) faltaba esto: \2. Hay que presentar en la web de Hacienda otro de "
     r"aquel periodo, marcado como complementaria, solo con lo que faltaba. No se paga nada con él.",
     "Modelo 349: en el del 1.er trimestre de 2026, ya presentado, no iba Conservas Inventadas Lda, FT 2026/9 (70,00 €). Si no se declaró, se presenta una "
     "complementaria de aquel periodo, solo con eso: en el 1T de 2026, en «Corregir lo presentado»."),
    (r"Modelo 349: el (.*?) no se presentó, y ahora hay algo que va en él: (.*)\. Se presenta fuera de plazo.*",
     r"Ha llegado algo de una empresa de la Unión Europea (\2) que es de un trimestre que ya presentaste. De ese trimestre falta el resumen de operaciones con la "
     r"Unión Europea (modelo 349: \1): hay que presentarlo en la web de Hacienda, aunque sea tarde. No se paga nada con él.",
     "Modelo 349: el del 4.º trimestre de 2026 no se presentó, y ahora hay algo que va en él: Tessuti Finti SRL, FT 2026/9 (2.000,00 €). Se presenta fuera de plazo: en el "
     "4T de 2026, en «Corregir lo presentado»."),
    (r"349: Falta la persona de contacto \(en «Año», en «Quién declara»\)\.",
     "Para el resumen de operaciones con la Unión Europea (modelo 349) falta una persona de contacto: escríbela en «Impuestos del año», "
     "en «Tu nombre para Hacienda».",
     "349: Falta la persona de contacto (en «Año», en «Quién declara»)."),
    (r"349: Falta un teléfono de contacto de 9 cifras \(en «Año», en «Quién declara»\)\.",
     "Para el resumen de operaciones con la Unión Europea (modelo 349) falta un teléfono de contacto de 9 cifras: escríbelo en "
     "«Impuestos del año», en «Tu nombre para Hacienda».",
     "349: Falta un teléfono de contacto de 9 cifras (en «Año», en «Quién declara»)."),
    (r"Hay compras a otro país de la UE: (.*)\. Se declara su IVA en los dos lados \(y van al 349\)\.",
     r"Has comprado a otro país de la Unión Europea: \1. Esas facturas vienen sin IVA: el programa lo suma y lo resta a la vez en tu "
     r"declaración, y las apunta en el resumen de operaciones con la Unión Europea (modelo 349).",
     "Hay compras a otro país de la UE: Tessuti Finti SRL. Se declara su IVA en los dos lados (y van al 349)."),
    (r"Compras en otro país de la UE tomadas como servicios, no como bienes: (.*?)\. Si alguna fue de mercancía, .*",
     r"Estas compras a otros países de la Unión Europea se han contado como servicios: \1. Si alguna fue de género o de material, "
     r"cámbiale el tipo de gasto a «Compra de mercancía» u «Otros consumos».",
     "Compras en otro país de la UE tomadas como servicios, no como bienes: Software Imaginario Ltd. Si alguna fue de mercancía, ponle "
     "«Compra de mercancía» u «Otros consumos» como tipo de gasto y pasará a bienes."),
    (r"Hay ingresos sin IVA: se han puesto como exentos \(casilla 105\)\. .*",
     "Has cobrado cosas sin IVA: se han contado como ventas que por ley no llevan IVA (exentas). Si alguna no lo es, díselo a quien "
     "presente el resumen del IVA del año.",
     "Hay ingresos sin IVA: se han puesto como exentos (casilla 105). Si alguno no lo es, díselo a quien presente el 390."),
    # criterio de caja
    (r"Criterio de caja: (.*) sin fecha de cobro: .*",
     r"Pagas el IVA cuando cobras (criterio de caja) y no has dicho cuándo cobraste: \1. Se da por cobrado el día de la factura; si no "
     r"fue así, escribe cuándo y cuánto, o «sin cobrar», en «Cobros y pagos».",
     "Criterio de caja: Comunidad Sol 2026-020 sin fecha de cobro: se dan por cobradas el día de la factura. Si alguna no se ha cobrado, "
     "escribe cuándo (y cuánto), o «sin cobrar», en «Cobros y pagos» o en la columna «Cobro» de «Ingresos»."),
    (r"Criterio de caja: (.*) ha recuperado el IVA de lo que no se le ha pagado \((.*)\) y aquí hay .*: (.*)\. En la que sea, escribe («.*») en .*",
     r"\1 te ha mandado la \2, que te quita el IVA de lo que no le has pagado, pero ese IVA aún no lo habías restado (\3). En «Cobros y pagos», pon \4 en "
     r"la factura que sea.",
     "Criterio de caja: Herramientas Sol SL ha recuperado el IVA de lo que no se le ha pagado (R-1) y aquí hay facturas suyas sin pagar, con su IVA sin deducir: "
     "Herramientas Sol SL HI-26-55. En la que sea, escribe «05/11/2026 rectificada» en «Cobros y pagos»: se deduce ese día, que es cuando resta (art. 163 "
     "quinquiesdecies.Dos de la Ley del IVA)."),
    (r"Criterio de caja: (.*) sin pago en el banco ni escrito: .*",
     r"No consta que hayas pagado: \1. Con el criterio de caja, su IVA no lo puedes restar hasta que lo pagues; si lo pagaste en "
     r"efectivo, escríbelo en «Cobros y pagos».",
     "Criterio de caja: Herramientas Sol SL HI-26-55 sin pago en el banco ni escrito: su IVA no se deduce hasta que se pague (o el 31 de "
     "diciembre del año siguiente). Si ya se pagaron en efectivo, escríbelo en «Cobros y pagos»."),
    # módulos y estimación directa normal
    (r"Módulos: en el (.*?) de (\d+) la reducción general es del 10 % y no del 5 % \(.*",
     r"En el \1 de \2 la rebaja que se aplica a todos es del 10 % en vez del 5 %, por una regla nueva de este año: por eso sale a pagar menos.",
     "Módulos: en el 4.º trimestre de 2026 la reducción general es del 10 % y no del 5 % (Real Decreto-ley 43/2026)."),
    # 2027: quién no presenta el 130 (Real Decreto-ley 43/2026)
    (r"130: lo que pone en «Datos del año» \((.*?)\) solo vale si la cifra de negocios del último año declarado fue de menos de (.*?), y ahí pone (.*?)\. .*",
     r"En «Datos del año» has dicho \1, y eso solo vale para quien facturó menos de \2 en el último año de renta; ahí pone \3. Corrige una de las "
     r"dos cosas: si no, dejarías de pagar algo que te toca.",
     "130: lo que pone en «Datos del año» (que no te toca) solo vale si la cifra de negocios del último año declarado fue de menos de "
     "85.000,00 €, y ahí pone 90.000,00 €. Corrige una de las dos cosas."),
    (r"130: has dicho que no estás obligado a los pagos fraccionados .*",
     "Has dicho que no te toca hacer el pago a cuenta de la renta (facturaste menos de 85.000 € y la renta te salió a devolver): no se "
     "presenta. Si no fue así, cámbialo en «Datos del año».",
     "130: has dicho que no estás obligado a los pagos fraccionados (cifra de negocios de menos de 85.000 € el último año declarado y una "
     "renta a devolver de al menos lo pagado en el 130). No se presenta (Real Decreto-ley 43/2026)."),
    (r"130: Hacienda calcula los pagos fraccionados .* Hay que haberlo pedido en la declaración censal \(modelo 036\), (.*)",
     r"El pago a cuenta de la renta te lo calcula Hacienda y te lo cobra en tu cuenta: no tienes que presentarlo. Hay que haberlo pedido en la "
     r"declaración censal (el modelo 036), \1 Al acabar el año, escribe en «Impuestos del año», en tu renta, lo que te haya cobrado.",
     "130: Hacienda calcula los pagos fraccionados (el 25 % del rendimiento del año de referencia por tu tipo medio) y los cobra domiciliados. "
     "No se presenta el 130; lo que te cobre, escríbelo en «Renta» al acabar el año. Hay que haberlo pedido en la declaración censal (modelo "
     "036), que para 2027 se presenta en marzo."),
    (r"Módulos: cese el (\S+)\. .*",
     r"Dejas la actividad el \1: ese trimestre pagas solo por los días que has trabajado y después ya no hay más pagos, pero en enero "
     r"hay que presentar el IVA del 4.º trimestre, que cierra el de todo el año. Acuérdate de darte de baja en Hacienda (modelo 036 o 037).",
     "Módulos: cese el 30/09/2026. Ese trimestre paga el 131 y el ingreso a cuenta del IVA por sus días, y después no hay más pagos; la "
     "liquidación del IVA del año va en el 303 del 4.º trimestre, que se presenta en enero aunque ya no haya actividad. Recuerda la baja "
     "censal (modelo 036 o 037)."),
    (r"Módulos: sube el personal asalariado; .*",
     "Tienes más personal contratado que el año pasado: la rebaja por crear empleo solo vale si también hay más personas, no solo más "
     "horas. Escribe cuántas personas contratadas hubo este año y el anterior.",
     "Módulos: sube el personal asalariado; el 0,40 de la rebaja por empleo solo vale si también sube el número de personas. Escribe "
     "cuántas personas asalariadas hubo este año y el anterior."),
    (r"Módulos: faltan las unidades de cada signo a 1 de enero .*",
     "Falta decir cómo era tu negocio el 1 de enero: cuántas personas trabajáis, la potencia de la luz, las mesas… De ahí sale lo que pagas. Escríbelo en "
     "«Datos de tu negocio».",
     "Módulos: faltan las unidades de cada signo a 1 de enero (personas, potencia, mesas…): sin ellas no hay 131 ni 303. Si no se puede saber ninguna, marca "
     "«No se puede determinar ningún dato-base»."),
    (r"Módulos: para el último trimestre y la renta hacen falta las unidades medias del año; .*",
     "Para el último trimestre y la renta hay que decir cómo ha sido tu negocio de media en el año (personas, mesas…). Mientras no lo escribas, se usa lo del 1 "
     "de enero.",
     "Módulos: para el último trimestre y la renta hacen falta las unidades medias del año; mientras falten se usan las de 1 de enero."),
    (r"Módulos: en «Media del año» no se ha escrito (.*?): se toma lo de 1 de enero.*",
     r"En «Media del año» no has escrito \1: cuenta como el 1 de enero. Si de media fue otra cosa, escríbelo; si no hubo, pon un 0.",
     "Módulos: en «Media del año» no se ha escrito «mesas» ni «potencia electrica»: se toma lo de 1 de enero. Si de media fue otra cosa (o nada), escríbelo: un "
     "cero también se escribe."),
    (r"Módulos: falta cuántas unidades de personal asalariado hubo el año anterior\. .*",
     "Di cuánta gente contratada tuviste el año pasado: una persona a jornada completa todo el año es 1; a media jornada, 0,50. Si no tuviste a nadie, escribe 0. "
     "Si ahora tienes más, la renta te saldrá más baja.",
     "Módulos: falta cuántas unidades de personal asalariado hubo el año anterior. Sin ese dato la renta no aplica el 0,40 de la rebaja por empleo a lo que "
     "sube la plantilla (en los pagos del 131 no se aplica nunca: solo la tabla por tramos); si el año anterior no había nadie, escribe 0."),
    (r"Módulos: falta la población del municipio, .*",
     "Escribe cuántos habitantes tiene tu municipio, en «Datos de tu negocio»: de eso depende lo que pagas.",
     "Módulos: falta la población del municipio, que decide el índice corrector especial (taxi)."),
    (r"Módulos: esta actividad reparte el personal asalariado entre fabricación y resto, .*",
     "En tu actividad la gente contratada va en dos grupos, y la norma no dice cómo se calcula entonces la rebaja por tenerla. Aquí sale como en el formulario "
     "de Hacienda; al hacer la renta, compruébalo en Renta Web.",
     "Módulos: esta actividad reparte el personal asalariado entre fabricación y resto, y la Orden no dice cómo se calcula entonces la rebaja por empleo. Aquí "
     "sale como en el formulario del 131: por lo que da de media una persona. En la renta, compruébala en Renta Web."),
    (r"Módulos: se aplica el índice corrector por inicio de nuevas actividades \((.*?)\)\. .*",
     r"Como tu actividad es nueva, pagas menos: lo que sale se multiplica por \1. Solo vale si antes no la llevaba otra persona (en un traspaso no toca) y el "
     r"local es solo para ella. Si no es así, borra el año en que empezó.",
     "Módulos: se aplica el índice corrector por inicio de nuevas actividades (0,80). Solo vale si la actividad no se ejercía antes con otro titular (en un "
     "traspaso no toca) y se hace en un local dedicado solo a ella; si no es así, quita el año de inicio."),
    (r"Módulos sin ningún dato-base: el ingreso a cuenta del IVA .*",
     "En módulos, el IVA de cada trimestre sale de tus unidades (personas, mesas, potencia…), y has marcado que no se pueden saber: aquí sale a cero, y puede que te toque pagar algo. Pregúntalo "
     "en una gestoría antes de presentarlo.",
     "Módulos sin ningún dato-base: el ingreso a cuenta del IVA simplificado (casilla 47) sale de las unidades y la Orden no dice cómo hacerlo sin ellas; aquí sale a cero. Míralo antes de "
     "presentar el 303."),
    (r"Módulos de temporada: falta cuántos días abrió el año anterior; .*",
     "Di cuántos días abriste el año pasado: con ellos se calculan los pagos de este. Mientras, se usan los de este año.",
     "Módulos de temporada: falta cuántos días abrió el año anterior; mientras, se toman los de este año."),
    (r"Módulos de temporada: el año anterior abrió (\S+) días, .*",
     r"Has escrito que el año pasado abriste \1 días, y para Hacienda «de temporada» es quien abre 180 como mucho. Si está mal, corrígelo; si este es tu primer "
     r"año de temporada, pregunta a la gestoría cómo se paga.",
     "Módulos de temporada: el año anterior abrió 200 días, y de temporada es quien abre 180 como mucho: los formularios del 131 y el 303 no admiten más. Si se "
     "ha escrito mal, corrígelo; si es la primera temporada, mira cómo se pagan los trimestres de este año."),
    (r"Módulos de temporada: falta cuántos días abre en cada trimestre; .*",
     "Di cuántos días abres en cada trimestre: sin eso no sale nada que pagar, y sí te toca.",
     "Módulos de temporada: falta cuántos días abre en cada trimestre; sin ellos no se paga nada a cuenta."),
    (r"Módulos de temporada: en los pagos, las unidades son las del año anterior, .*",
     "Abres solo una temporada: en la columna del 1 de enero va lo del año pasado, repartido en todo el año (6 mesas abiertas 110 días son 1,80; una persona 600 "
     "horas, 0,33). Las mesas, escríbelas también por su tamaño, en «Mesas por capacidad».",
     "Módulos de temporada: en los pagos, las unidades son las del año anterior, que ya van por sus días y sus horas (6 mesas abiertas 110 días son 1,80; una "
     "persona 600 horas, 0,33). Escríbelas así en la columna de 1 de enero; las mesas, además, en «Mesas por capacidad»."),
    (r"Módulos: con las horas escritas, el personal no asalariado son (\S+) personas .*, y a 1 de enero pone (\S+)\. .*",
     r"Por las horas que has escrito, trabajáis sin contrato (tú y tu familia) \1 personas, y en la lista del 1 de enero pone \2. Corrige una de las dos cosas.",
     "Módulos: con las horas escritas, el personal no asalariado son 1,25 personas (titular por su tiempo; cónyuge e hijos, al 50 % si el titular trabaja la "
     "jornada entera), y a 1 de enero pone 1,00. Corrige uno de los dos: el 131 lleva las horas."),
    (r"Módulos: hay (\S+) personas no asalariadas a 1 de enero, .*",
     r"Has escrito que trabajáis sin contrato (tú y tu familia) \1 personas, y hacen falta las horas de cada uno: cuántas trabajas tú al año, tu pareja y tus "
     r"hijos. Escríbelas en «Datos de tu negocio»: sin ellas no se puede preparar el fichero para Hacienda.",
     "Módulos: hay 2,00 personas no asalariadas a 1 de enero, más de las que suman el titular y su cónyuge a jornada completa (1,5: el cónyuge y los hijos "
     "menores cuentan la mitad si no hay más de una persona asalariada). Escribe las horas de cada uno en «Módulos»: sin ellas no se puede hacer el fichero "
     "para la sede."),
    (r"Módulos: las mesas por capacidad suman (\S+) mesas de cuatro.*, y a 1 de enero pone (\S+)\. .*",
     r"Por las mesas que has escrito de cada tamaño, son \1 de cuatro plazas, y en la lista del 1 de enero pone \2. Corrige una de las dos cosas.",
     "Módulos: las mesas por capacidad suman 6,00 mesas de cuatro, y a 1 de enero pone 8,00. Corrige uno de los dos."),
    (r"Módulos: las mesas de media \((\S+)\) van en el 303 del 4\.º trimestre como (\S+): .*",
     r"Las mesas de media que has escrito (\1) van a Hacienda como \2, porque las cuenta por días. No tienes que hacer nada.",
     "Módulos: las mesas de media (3,29) van en el 303 del 4.º trimestre como 3,28: Hacienda las cuenta por días (200 de 365) y corta en el segundo decimal; con "
     "otra cifra no admite el fichero."),
    (r"Módulos: las comisiones \((.*?)\) están escritas para todo el año .*",
     r"Las comisiones que cobras (\1) están escritas para todo el año, y se reparten a partes iguales. Escribe las que has cobrado en cada trimestre, en «Datos "
     r"de tu negocio».",
     "Módulos: las comisiones (1.000,00 €) están escritas para todo el año y se reparten por igual. Cada trimestre lleva enteras las suyas: escribe en "
     "«Módulos» las que se cobraron en cada uno."),
    (r"Módulos: no hay comisiones escritas en el (\S+) trimestre, .*",
     r"No has escrito las comisiones que cobraste en el \1 trimestre, y sí las de otro. Su IVA se paga el trimestre en que las cobras: escríbelas en «Datos de tu "
     r"negocio» (si no hubo, un 0).",
     "Módulos: no hay comisiones escritas en el 3.º trimestre, y sí en otro. Su IVA va entero en el trimestre en que se cobran: escríbelas en «Módulos» (si no "
     "hubo, un cero)."),
    (r"Al epígrafe (\S+) le falta la última cifra: (.*)\. Escríbelo entero .*",
     r"Al número de tu actividad le falta la última cifra. El \1 puede ser \2. Escríbelo entero en «Datos de tu negocio».",
     "Al epígrafe 972 le falta la última cifra: 972.1 (Servicios de peluquería señoras y caballeros) o 972.2 (Salones e institutos de belleza y gabinetes de estética). Escríbelo entero en "
     "«Datos del año». Mientras, los libros lo toman como actividad empresarial (A03)."),
    (r"El epígrafe (\S+) no está en la tabla de Hacienda: .*",
     r"El número de tu actividad, \1, no está en la lista de Hacienda. Míralo en tu alta (modelo 036 o 037), o escribe a qué te dedicas en «Datos de tu negocio» y elígelo.",
     "El epígrafe 999.9 no está en la tabla de Hacienda: míralo en el alta (modelo 036 o 037). Mientras, los libros lo toman como actividad empresarial (A03). Si es profesional, elígelo en "
     "«Datos del año», «Tipo de actividad»."),
    (r"El epígrafe (\S+) no es de una actividad «(.*?)» en la tabla de Hacienda \((.*)\): .*",
     r"Has puesto que tu actividad es de clase «\2», y en la lista de Hacienda el \1 es otra cosa (\3). Mira cuál de las dos está mal, en «Datos de tu negocio».",
     "El epígrafe 731 no es de una actividad «empresarial» en la tabla de Hacienda (profesional: Abogados): mira el tipo de actividad en «Datos del año»."),
    (r"El epígrafe (\S+) es de varias actividades \((.*)\): elige cuál .*",
     r"Tu actividad (epígrafe \1) puede ser de dos clases (\2): di cuál es la tuya en «Datos del año», «Tipo de actividad». Mientras "
     r"tanto se toma como empresarial.",
     "El epígrafe 722 es de varias actividades (empresarial: Transporte de mercancías por carretera; profesional: Gestores "
     "administrativos): elige cuál en «Datos del año», «Tipo de actividad». Mientras, los libros la toman como empresarial."),
    (r"Estimación directa normal de una actividad empresarial: .*",
     "Por tu forma de tributar (estimación directa normal) y por ser una actividad empresarial, tienes que llevar la contabilidad "
     "completa, la de «Contabilidad». Si tu actividad es profesional, bastan los libros de ingresos y gastos.",
     "Estimación directa normal de una actividad empresarial: hay que llevar la contabilidad según el Código de Comercio (libro diario, "
     "de inventarios y cuentas anuales), la de «Contabilidad». Si es profesional, bastan los libros registro."),
    # los de «Dinero que entra y sale» (tesorería)
    (r"El saldo es del (\S+): lo que ha pasado desde entonces no se ve\. Añade un extracto más reciente\.",
     r"Lo último que se sabe del banco es del \1: lo de después no se ve. Sube movimientos más recientes o escribe cuánto tienes hoy.",
     "El saldo es del 01/11/2026: lo que ha pasado desde entonces no se ve. Añade un extracto más reciente."),
    (r"El extracto no cubre ningún mes entero: .*",
     "Todavía no hay movimientos del banco de un mes entero: no se sabe lo que suele entrar y salir, así que solo se cuentan los impuestos.",
     "El extracto no cubre ningún mes entero: no se sabe lo que suele entrar y salir. Solo se cuentan los impuestos."),
)


def aviso(texto):
    """El aviso dicho sin jerga, si es de los corrientes; si no, tal cual."""
    for patron, llano, _ in AVISOS:
        if re.fullmatch(patron, texto, re.S):
            return _sin_menos(re.sub(patron, llano, texto, flags=re.S))
    return texto


# «el 303 (-135,00 € presentado, -134,00 € ahora)», y lo mismo de uno solo ya dicho en llano (`rectificar.dichos`)
_ENTONCES = re.compile(r"(El modelo (\d{3}) [^:]*: entonces, )(-?[\d.,]+ €)(; ahora, )(-?[\d.,]+ €)")
_PRESENTADO = re.compile(r"\bel (\d{3})((?: de [^()]*?)?) \((-?[\d.,]+ €) presentado, (-?[\d.,]+ €) ahora\)")


def _sin_menos(t):
    """Lo que ya se presentó y ahora sale distinto, dicho como en «Corregir lo presentado»: «entonces, -135,00 €» no dice a quien empieza que son a su favor."""
    def dos(modelo, era, es):
        if "-" not in era[0] + es[0]:
            return era, es
        return tuple("nada que pagar" if n == "0,00 €" or n[0] == "-" and modelo != "303" else f"{n[1:]} a tu favor" if n[0] == "-" else f"{n} a pagar" for n in (era, es))

    def uno(m):
        era, es = dos(m[2], m[3], m[5])
        return m[1] + era + m[4] + es

    def de_varios(m):
        era, es = dos(m[1], m[3], m[4])
        return f"el {m[1]}{m[2]} (entonces, {era}; ahora, {es})"
    return _PRESENTADO.sub(de_varios, _ENTONCES.sub(uno, t))


def _fichero():
    return Path(os.environ.get("FACTURAS_MAQUINA") or Path.home() / ".local/state/facturas") / "nivel.json"


def _despacho(persona, fichero=None):
    """El despacho (el de `fichero` o el de por defecto), si `persona` es uno de sus usuarios; si no, None (el nivel va en el ordenador)."""
    if not persona:
        return None
    try:
        from .despacho import Despacho

        d = Despacho(fichero)
        return d if persona in d.usuarios() else None
    except Exception:  # noqa: BLE001 (sin despacho o con su fichero roto)
        return None


def elegido(persona=None, despacho=None):
    """El nivel que ha elegido esta persona, o None si aún no ha elegido ninguno. `despacho`: el fichero del suyo, si no es el de por defecto."""
    d = _despacho(persona, despacho)
    try:
        n = d.usuarios()[persona].get("nivel") if d else json.loads(_fichero().read_text()).get("nivel")
    except (OSError, ValueError, AttributeError):
        n = None
    return n if n in CLAVES else None


def leer(persona=None, despacho=None):
    return elegido(persona, despacho) or SIN_ELEGIR


def guardar(nivel, persona=None, despacho=None):
    if nivel not in CLAVES:
        raise ValueError(f"Nivel: {', '.join(CLAVES)}.")
    d = _despacho(persona, despacho)
    if d:
        return d.poner_nivel(persona, nivel)
    f = _fichero()
    privado.carpeta(f.parent)
    privado.sustituir(f, json.dumps({"nivel": nivel}))


# Las palabras que quedan en las cuentas de los niveles llanos, con lo que quieren decir y cómo las llama Hacienda en su web (que es
# donde se copian). La pantalla las subraya en las casillas (`glosar` en `comun.js`) y la ayuda las lista: una prueba mira que estén todas.
GLOSARIO = {
    "base": "El precio sin IVA. En la web de Hacienda lo verás como «base imponible».",
    "IVA cobrado": "El IVA que has cargado a tus clientes en tus facturas. Hacienda lo llama «IVA devengado» o «cuota devengada».",
    "se deduce": "El IVA que pagaste en tus compras y gastos y que puedes restar del que cobraste. Hacienda lo llama «IVA deducible» o "
                 "«cuota soportada».",
    "compensar": "Cuando un trimestre sale a tu favor, lo normal es que no te lo devuelvan: se guarda y se resta en los siguientes. "
                 "Hacienda lo llama «cuotas a compensar». Solo al acabar el año puedes pedir que te devuelvan lo que quede, escribiendo tu "
                 "cuenta en los datos del negocio.",
    "se compensa": "Lo que te salió a favor en trimestres anteriores y se resta ahora de lo que toca pagar.",
    "difícil justificación": "Un porcentaje que Hacienda deja restar sin facturas, por los gastos pequeños que no se pueden demostrar.",
    "pago a cuenta": "Un adelanto de tu renta: lo que pagas ahora se descuenta cuando haces la declaración de la renta. Hacienda lo "
                     "llama «pago fraccionado».",
    "retenciones": "Lo que descuentas al pagar a un trabajador, a un profesional o al dueño del local, y que ingresas tú en Hacienda "
                   "en su nombre.",
    "perceptores": "Las personas a las que has pagado descontándoles una retención.",
    "arrendadores": "Los dueños de los locales que alquilas.",
    "liquidación": "La cuenta final de un impuesto: lo que sale a pagar o a tu favor.",
    "exentas": "Ventas que por ley no llevan IVA (por ejemplo, clases o servicios médicos).",
}


def proponer(otros, experiencia):
    """El nivel que se propone la primera vez, con las dos preguntas de la puerta: si lleva las cuentas de otros, y si ha presentado
    alguna vez un trimestre («nunca», «alguna» o «casillas»: se maneja con los modelos y sus casillas)."""
    if otros:
        return "profesional"
    if experiencia not in ("nunca", "alguna", "casillas"):
        raise ValueError("Experiencia: nunca, alguna o casillas.")
    return {"nunca": "paso", "alguna": "sencillo", "casillas": "completo"}[experiencia]


def menu(nivel, con_algo=()):
    """Lo que cambia en el menú con ese nivel: {"fuera": rutas que no salen, "llano": {ruta: nombre}}. `con_algo`: rutas de pantallas donde
    hay algo esperando a una persona; esas no se quitan en ningún nivel."""
    n = CLAVES.index(nivel if nivel in CLAVES else SIN_ELEGIR)
    con_algo = set(con_algo)
    return {
        "fuera": [r for r, (desde, _) in MENU.items() if CLAVES.index(desde) > n and r not in con_algo],
        "llano": {r: llano for r, (_, llano) in MENU.items() if llano} if CLAVES[n] in LLANOS else {},
    }


def con_algo(bandeja):
    """Las pantallas a las que lleva algo de «Para decidir» (sin lo que va detrás de «#»)."""
    from .para_decidir import ver

    # un aviso que es solo para saberlo no espera a nadie, aunque lleve a otra pantalla
    return {c["enlace"].split("#")[0] for c in ver(bandeja)["cosas"] if c.get("enlace") and not (c["tipo"] == "aviso" and c["gravedad"] == "ojo")}
