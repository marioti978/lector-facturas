"""Declaración responsable del sistema informático de facturación (art. 13 del RD 1007/2023 y art. 15 de la Orden HAC/1177/2024).

Sigue el modelo de los ejemplos que publica la AEAT («Ejemplos de declaraciones responsables de sistemas informáticos de facturación»,
v0.5.1). La suscribe la persona que fabrica el programa, para cada versión; el programa solo la redacta con sus datos, la enseña y la da
en PDF a quien lo usa. Sin ella suscrita, no se emite en producción.

Los datos de quien fabrica el programa y la declaración suscrita son del programa, no de cada negocio: van en `productor.json`, junto al
programa, y solo se escriben con la orden `declaracion` (nunca desde la pantalla, que la usan los clientes)."""

import json
import os
from datetime import date
from pathlib import Path

from . import privado
from .version import CODIGO, NOMBRE, VERSION

TITULO = "DECLARACIÓN RESPONSABLE DEL SISTEMA INFORMÁTICO DE FACTURACIÓN"

COMPONENTES = (
    "Se trata únicamente de un programa (software) que se instala en el ordenador del usuario y se maneja desde el navegador de ese mismo "
    "equipo, sin conexión desde otros. Guarda los datos en una base de datos SQLite dentro de la carpeta de cada negocio, y cada carpeta "
    "lleva la facturación de un solo obligado tributario. Sus funcionalidades son: lectura y revisión de las facturas recibidas, libros "
    "registro y borradores de autoliquidaciones, conciliación con el extracto del banco y expedición de facturas completas, simplificadas "
    "y rectificativas, con la generación de su registro de facturación y su remisión a los servicios de la Agencia Tributaria."
)
FIRMA = (
    "Dado que se trata de un sistema que solo puede utilizarse en la modalidad «VERI*FACTU», no se realiza una firma electrónica "
    "expresa de los registros de facturación, que quedan firmados al ser remitidos a los servicios electrónicos de la Agencia "
    "Tributaria con la debida autenticación mediante certificado electrónico cualificado."
)
CUMPLE = (
    "La persona productora del sistema informático a que se refiere esta declaración responsable hace constar que dicho sistema "
    "informático, en la versión indicada en ella, cumple con lo dispuesto en el artículo 29.2.j) de la Ley 58/2003, de 17 de diciembre, "
    "General Tributaria, en el Reglamento que establece los requisitos que deben adoptar los sistemas y programas informáticos o "
    "electrónicos que soporten los procesos de facturación de empresarios y profesionales, y la estandarización de formatos de los "
    "registros de facturación, aprobado por el Real Decreto 1007/2023, de 5 de diciembre, en la Orden HAC/1177/2024, de 17 de octubre, "
    "y en la sede electrónica de la Agencia Estatal de Administración Tributaria para todo aquello que complete las especificaciones de "
    "dicha orden."
)
COMO = (
    "Además de lo que es de obligado cumplimiento (como el algoritmo de huella), la expedición de cada factura y la generación de su "
    "registro de facturación se guardan en una única transacción de la base de datos; la propia base de datos impide modificar o borrar "
    "facturas expedidas y registros; y la cadena de huellas se comprueba antes de cada remisión y en cada consulta, de modo que cualquier "
    "alteración hecha por fuera del programa queda a la vista y detiene la remisión. En producción no se expide ninguna factura sin el "
    "certificado electrónico desbloqueado, para que cada registro se remita en el momento; lo que se remite tarde por una incidencia "
    "técnica lleva la marca de incidencia, y cada intento de remisión, también los fallidos, queda apuntado. El programa compara la hora "
    "del equipo con la de la Agencia Tributaria y avisa si se aleja más de un minuto."
)


class NoSePuede(Exception):
    pass


def fichero():
    return Path(os.environ.get("FACTURAS_PRODUCTOR") or Path(__file__).parent / "productor.json")


def productor():
    """{nombre, nif, direccion, declaraciones {versión: {fecha, lugar}}}."""
    f = fichero()
    p = json.loads(f.read_text()) if f.exists() else {}
    return {"nombre": "", "nif": "", "direccion": "", "declaraciones": {}, **p}


def _guardar(p):
    f = fichero()
    privado.sustituir(f, json.dumps(p, ensure_ascii=False, indent=1), modo=0o644)  # va con el programa: lo lee cualquiera que lo use


def poner_productor(nombre=None, nif=None, direccion=None):
    """Cambiar los datos deja sin suscribir la declaración: hay que volver a suscribirla con los nuevos."""
    p = productor()
    nuevo = {k: str(v).strip()[:200] for k, v in (("nombre", nombre), ("nif", nif), ("direccion", direccion)) if v is not None}
    if any(p[k] != v for k, v in nuevo.items()):
        p = {**p, **nuevo, "declaraciones": {}}
        _guardar(p)
    return p


def suscribir(lugar, hoy=None):
    """La suscribe, para esta versión y con fecha de hoy, la persona que fabrica el programa: solo desde la orden `declaracion`."""
    if falta := que_falta():
        raise NoSePuede("Antes de suscribirla falta " + ", ".join(falta) + ".")
    if not str(lugar).strip():
        raise NoSePuede("Falta el lugar.")
    p = productor()
    p["declaraciones"] = {**p["declaraciones"], VERSION: {"fecha": (hoy or date.today()).strftime("%d/%m/%Y"), "lugar": str(lugar).strip()[:100]}}
    _guardar(p)
    return p


def suscrita(p=None):
    """{fecha, lugar} de la declaración de esta versión, o None."""
    return ((p or productor()).get("declaraciones") or {}).get(VERSION)


def apartados(p=None):
    """[(apartado, título, texto)] en el orden del modelo de la AEAT."""
    p = p or productor()
    firma = suscrita(p)
    return [
        ("1.a", "Nombre del sistema informático", NOMBRE),
        ("1.b", "Código identificador del sistema informático", CODIGO),
        ("1.c", "Identificador completo de la versión", VERSION),
        ("1.d", "Componentes, hardware y software, y funcionalidades", COMPONENTES),
        ("1.e", "¿Solo puede funcionar exclusivamente como «VERI*FACTU»?", "S - Sí"),
        (
            "1.f",
            "¿Permite ser usado por varios obligados tributarios?",
            "S - Sí (cada uno en su propia carpeta)",
        ),
        (
            "1.g",
            "Tipos de firma de los registros si no se usa como «VERI*FACTU»",
            FIRMA,
        ),
        (
            "1.h",
            "Nombre y apellidos de la persona productora",
            p.get("nombre") or "(falta)",
        ),
        ("1.i", "NIF de la persona productora", p.get("nif") or "(falta)"),
        (
            "1.j",
            "Dirección postal completa de contacto de la persona productora",
            p.get("direccion") or "(falta)",
        ),
        ("1.k", "Cumplimiento", CUMPLE),
        (
            "1.l",
            "Fecha y lugar en que la persona productora suscribe esta declaración",
            f"{firma['fecha']}, en {firma['lugar']}"
            if firma
            else "SIN SUSCRIBIR: esto es un borrador.",
        ),
        ("2.c", "Cómo se cumplen las especificaciones técnicas y funcionales", COMO),
    ]


def que_falta(p=None):
    p = p or productor()
    return [
        x
        for x, hay in (
            ("el nombre de quien fabrica el programa", p.get("nombre")),
            ("su NIF", p.get("nif")),
            ("su dirección postal", p.get("direccion")),
        )
        if not hay
    ]


def pdf(p=None):
    """La declaración en PDF (A4, las páginas que hagan falta), para dársela a quien compra o usa el programa."""
    import textwrap

    p = p or productor()
    lineas = [(TITULO, 12, True), ("", 10, False)]
    if not suscrita(p):
        lineas += [("BORRADOR SIN SUSCRIBIR: no vale como declaración.", 10, True), ("", 10, False)]
    for n, titulo, texto in apartados(p):
        lineas.append((f"{n}) {titulo}", 10, True))
        lineas += [(x, 10, False) for x in textwrap.wrap(texto, 92)]
        lineas.append(("", 10, False))
    paginas, pagina, y = [], [], 790
    for texto, tam, negrita in lineas:
        if y < 60:
            paginas.append(pagina)
            pagina, y = [], 790
        if texto:
            t = texto.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
            x = (595 - len(texto) * tam * 0.6) / 2 if texto == TITULO else 50
            pagina.append(f"BT /{'F2' if negrita else 'F1'} {tam} Tf {x:.1f} {y} Td ({t}) Tj ET")
        y -= tam + 4
    paginas.append(pagina)
    n = len(paginas)
    objetos = [b"<</Type/Catalog/Pages 2 0 R>>",
               b"<</Type/Pages/Kids[%s]/Count %d>>" % (b" ".join(b"%d 0 R" % (5 + 2 * i) for i in range(n)), n),
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold/Encoding/WinAnsiEncoding>>"]
    for i, pg in enumerate(paginas):
        pie = f"BT /F1 8 Tf 50 30 Td ({NOMBRE} {VERSION} - página {i + 1} de {n}) Tj ET"
        contenido = "\n".join(pg + [pie]).encode("cp1252", "replace")
        objetos.append(b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents %d 0 R/Resources<</Font<</F1 3 0 R/F2 4 0 R>>>>>>" % (6 + 2 * i))
        objetos.append(b"<</Length %d>>stream\n%s\nendstream" % (len(contenido), contenido))
    sale, donde = b"%PDF-1.4\n", []
    for i, o in enumerate(objetos, 1):
        donde.append(len(sale))
        sale += b"%d 0 obj%s endobj\n" % (i, o)
    tabla = b"".join(b"%010d 00000 n \n" % d for d in donde)
    return (sale + b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1) + tabla
            + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objetos) + 1, len(sale)))
