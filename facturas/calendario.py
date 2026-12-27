"""Los plazos en un fichero de calendario (iCalendar, RFC 5545), para el del móvil o el del ordenador: el programa solo los recuerda mientras está
abierto. Un día entero por cada plazo del próximo año, con un aviso una semana antes, que deja tiempo para domiciliar, y otro la víspera.

Lleva qué se presenta y qué día; ni importes ni el NIF, porque un calendario suele estar en la nube. Cada plazo tiene siempre el mismo identificador:
al importar otra vez el fichero, el calendario lo cambia en vez de repetirlo. Lo que ya está presentado no sale."""

import hashlib
import re
from datetime import UTC, date, datetime, timedelta

from .bandeja import quieta
from .cierre import proximos as mercantiles
from .comprobar import fecha_escrita
from .importes import seguidos
from .niveles import nombres
from .resumen import RETENCIONES, SE_DOMICILIAN, para_domiciliar, proximos
from .sociedades import nombre_202
from .trimestre import AÑOS, nombre_periodo

DIAS = 370  # un año y unos días, para que salga también el mismo plazo del siguiente


def _seguido(nombre):
    """Para ir detrás de otras palabras: sin su mayúscula, salvo las siglas y el Impuesto sobre Sociedades."""
    return nombre if nombre[:2].isupper() or nombre.startswith("Impuesto") else nombre[:1].lower() + nombre[1:]


def _de_que(x):
    """(lo que identifica el plazo, cómo se llama) de uno de `resumen.proximos`."""
    año, modelos, t = x["año"], x["modelos"], x["t"]
    del_periodo = f"del {nombre_periodo(f'{t}T')} de {año}" if t else f"de {año}"
    if not modelos:  # solo lo que cobra Hacienda en la cuenta
        return f"{t}T", f"Hacienda cobra en tu cuenta lo {del_periodo}"
    if x.get("mes"):
        return f"{x['mes']}-{modelos[0]}", f"Modelo {modelos[0]} de {x['mes']} de {año}"
    if modelos == ["369"]:
        return f"{t}T-369", f"Ventanilla única (369) {del_periodo}"
    if t == 4 and set(modelos) <= set(RETENCIONES):
        return "4T-retenciones", f"Retenciones {del_periodo}"
    if t:
        return f"{t}T", f"Impuestos {del_periodo}"
    if modelos == ["202"]:
        return f"202-{x['periodo']}", f"{nombre_202(x['periodo'])} a cuenta del Impuesto sobre Sociedades de {año}"
    if modelos[0] in ("100", "102", "200"):
        return modelos[0], f"{nombres(modelos)[modelos[0]]} {del_periodo}"
    return (modelos[0] if modelos in (["347"], ["390"]) else "resumenes"), f"{'Modelo' if len(modelos) == 1 else 'Modelos'} {seguidos(modelos)} {del_periodo}"


@quieta
def plazos(b, hoy):
    """[{clave, fecha, titulo, detalle}] de lo que queda por presentar en el próximo año."""
    sale = []
    for x in proximos(b, hoy, hoy + timedelta(days=DIAS)):
        quedan = [m for m in x["modelos"] if m not in x.get("hechos", ())]
        if x["presentado"] or x["año"] not in AÑOS or not (quedan or x.get("cargos")):
            continue
        clave, nombre = _de_que(x | {"modelos": quedan})
        dia, detalle = date.fromisoformat(x["fecha"]), []
        if quedan:
            llanos = nombres(quedan, x.get("iva_del_año"))
            detalle.append("Se presenta: " + seguidos([f"{_seguido(llanos[m])} ({m})" if llanos[m] else f"modelo {m}" for m in quedan]) + ".")
            if any(m in SE_DOMICILIAN for m in quedan):
                detalle.append(f"Si sale a pagar y quieres domiciliarlo, hazlo hasta el {fecha_escrita(para_domiciliar(dia).isoformat())}.")
        detalle += [f"{c['texto']}: ese día lo cobra Hacienda en tu cuenta, sin que presentes nada." for c in x.get("cargos", ())]
        if quedan:
            detalle.append("Si es festivo en tu comunidad o municipio, el plazo pasa al siguiente día hábil.")
        sale.append({"clave": f"{x['año']}-{clave}", "fecha": dia, "titulo": f"{nombre}: último día" if quedan else nombre, "detalle": detalle})
    # lo que una sociedad tiene que hacer con sus cuentas fuera de Hacienda; el identificador, por lo que es: aunque cambie de día, el calendario lo mueve
    sale += [{"clave": f"{x['año']}-{x['que'].split()[0].lower()}", "fecha": date.fromisoformat(x["fecha"]), "titulo": f"{x['que']} de {x['año']}: último día",
              "detalle": ["No es de Hacienda: es de la sociedad con sus cuentas y sus libros. Cómo y dónde, en «Contabilidad», en «Cerrar el año»."]} for x in mercantiles(b, hoy, hoy + timedelta(days=DIAS))]
    return sorted(sale, key=lambda x: x["fecha"])


def _texto(t):
    t = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", " ", t)
    return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _dobla(linea):
    """Ninguna línea pasa de 75 octetos: lo que sigue va en otra, que empieza por un espacio."""
    trozos, suyo = [], b""
    for letra in linea:
        c = letra.encode()
        if len(suyo) + len(c) > 75:
            trozos.append(suyo)
            suyo = b" "
        suyo += c
    return b"\r\n".join([*trozos, suyo])


def fichero(b, hoy=None):
    """El fichero .ics, en bytes."""
    hoy, negocio = hoy or date.today(), b.negocio["nombre"] or "tu negocio"
    ahora, suyo = datetime.now(UTC), hashlib.sha256(negocio.encode()).hexdigest()[:12]
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Asiento//Plazos//ES", "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{_texto(f'Impuestos de {negocio}')}"]
    pie = f"{negocio}, según lo apuntado en Asiento el {fecha_escrita(hoy.isoformat())}. Descárgalo otra vez cada trimestre: lo que toca presentar puede cambiar."
    for x in plazos(b, hoy):
        avisos = [y for cuando in ("-P6DT15H", "-PT15H") for y in  # a las nueve de la mañana: siete días antes y la víspera
                  ("BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_texto(x['titulo'])}", f"TRIGGER:{cuando}", "END:VALARM")]
        lineas += ["BEGIN:VEVENT", f"UID:{_texto(x['clave'].replace(' ', '-'))}-{suyo}@asiento", f"DTSTAMP:{ahora:%Y%m%dT%H%M%SZ}", f"SEQUENCE:{int(ahora.timestamp()) // 60}",
                   f"DTSTART;VALUE=DATE:{x['fecha']:%Y%m%d}", f"DTEND;VALUE=DATE:{x['fecha'] + timedelta(days=1):%Y%m%d}", f"SUMMARY:{_texto(x['titulo'])}",
                   "DESCRIPTION:" + _texto("\n".join([*x["detalle"], pie])), "TRANSP:TRANSPARENT", *avisos, "END:VEVENT"]
    return b"\r\n".join(map(_dobla, [*lineas, "END:VCALENDAR", ""]))
