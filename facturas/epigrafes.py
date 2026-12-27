"""El epígrafe del IAE, buscado por lo que hace cada uno («Datos del año», `/api/epigrafes/<lo escrito>`): quien empieza sabe que tiene una peluquería, no que es la 972.1. Sale de la tabla de
la AEAT para los libros registro (`libros.EPIGRAFES`), la misma que dice si una actividad es empresarial o profesional; aquí solo se añade con qué otras palabras se busca. Elegir el suyo es cosa
de la persona, y tiene que ser el de su alta (modelo 036 o 037)."""
import re
from functools import cache

from .comprobar import SIN_TILDE
from .libros import EPIGRAFES

CUANTAS = 30  # las que salen de una vez
# El grupo, en los que sin él no se sabe de qué son («De un tenedor»), como los llama la Orden de módulos
GRUPOS = {"671": "Restaurantes", "672": "Cafeterías", "673": "Cafés y bares", "674": "Restaurante, cafetería y café-bar"}
# Cómo lo dice todo el mundo, si la tabla no lo dice así. Detrás del número, la clase, si es de varias actividades
TAMBIEN = {
    "322": "diseñador gráfico", "432": "interiorista", "454": "modista sastre", "507": "constructor reformas", "511": "comercial representante", "641": "verdulería", "665": "internet online web",
    "676": "helados", "685": "casa rural apartamento piso turístico", "722 A03": "camión camionero transportista", "751": "marketing redes sociales community manager",
    "763": "informático desarrollador web software", "799": "asesor asesoría", "821 A05": "profesor", "822 A05": "profesor", "823 A05": "profesor maestro", "826": "profesor clases particulares",
    "834 A05": "dentista", "836": "enfermero", "839": "nutricionista", "842": "gestoría asesoría", "844": "marketing", "922": "limpiador limpiadora", "943": "dentista",
    "4191": "panadería", "4193": "churrería churros", "5013": "reformas obras", "5043": "climatización calefacción", "5055": "ebanista", "6441": "panadería", "6446": "churrería churros",
    "6461": "estanco", "6471": "alimentación colmado ultramarinos", "6472": "supermercado", "6473": "supermercado", "6474": "supermercado", "6512": "ropa boutique moda", "6516": "zapatería zapatos",
    "6524": "herbolario", "6594": "quiosco prensa", "6597": "floristería mascotas", "6631": "mercadillo", "6632": "mercadillo", "6633": "mercadillo", "6634": "mercadillo", "6639": "mercadillo",
    "6732": "copas cervecería taberna", "6771": "catering", "6779": "catering", "6912": "taller mecánico coches motos", "6919": "zapatero relojero móviles ordenadores", "7212": "taxista",
    "8495": "repartidor mensajero", "8611": "piso", "8612": "local nave oficina", "9331": "autoescuela", "9339": "academia clases particulares", "9672": "gimnasio entrenador yoga pilates",
    "9711": "tintorería lavandería", "9713": "costurera arreglos", "9722": "esteticista uñas", "9733": "copistería"}
VACIAS = {"de", "del", "la", "las", "el", "los", "un", "una", "unos", "y", "o", "en", "a", "al", "con", "para", "por", "mi", "soy", "tengo", "tienda", "negocio", "empresa", "autonomo", "autonoma", "servicios"}
DE_FABRICA = ("Comercio al por mayor", "Fabricación", "Industria", "Elaboración", "Construcción de")  # lo que busca casi todo el mundo no es eso: detrás
FINALES = re.compile(r"(?:erias?|er[oa]s?|istas?|idad(?:es)?|ador(?:[ae]s?)?|or(?:[ae]s?)?|uras?|ias?|[oa]s?|es|s)$")


def escrito(clave):
    """«9721» → «972.1»."""
    return clave if len(clave) < 4 else f"{clave[:3]}.{clave[3:]}"


def nombre(clave, suyo):
    """El de la tabla, con su grupo si sin él no se entiende."""
    suyo = suyo.strip().rstrip(".")
    return f"{GRUPOS[clave[:3]]}: {suyo[0].lower()}{suyo[1:]}" if clave[:3] in GRUPOS else suyo


def _palabras(texto):
    return re.findall(r"[a-z]+", str(texto).lower().translate(SIN_TILDE))


def _raiz(palabra):
    """La palabra sin su final, si queda algo que la distinga: «peluquero», «peluquera» y «peluquería» son la misma."""
    return corta if len(corta := FINALES.sub("", palabra, count=1)) > 2 else palabra


@cache
def _tabla():
    """[(clave, nombre, clase si el número es de varias actividades, palabras con que se busca y su raíz: las del nombre y, detrás, las demás)]"""
    return [(k, n := nombre(k, x), c if len(xs) > 1 else "", [(p, _raiz(p)) for p in _palabras(f"{n} {TAMBIEN.get(k, '')} {TAMBIEN.get(f'{k} {c}', '')}")])
            for k, xs in EPIGRAFES.items() for c, x in xs]


def _es(q, raiz, palabra, suya):
    """Cuánto se parece lo escrito (y su raíz) a una palabra de la tabla (y la suya): 2, empieza así; 1, es la misma con otro final; 0, nada."""
    if palabra.startswith(q):
        return 2
    return int(len(q) > 3 and (raiz == suya or min(len(raiz), len(suya)) > 6 and (raiz.startswith(suya) or suya.startswith(raiz))))


def buscar(texto):
    """[[epígrafe, nombre, clase]] de lo que se parece a lo escrito, un número a medias o a qué se dedica alguien, de lo más parecido a lo menos. En «clase», si es empresarial, profesional… de
    los números que son de varias actividades."""
    if re.match(r"\W*\d", texto):
        n = re.sub(r"\D", "", texto)[:4]
        return [[escrito(k), x, c] for k, x, c, _ in _tabla() if k.startswith(n)][:CUANTAS]
    todas = [q for q in _palabras(texto) if len(q) > 1]
    tienda = {"tienda", "comercio", "vendo", "venta"} & {*todas}
    qs, salen = [(q, _raiz(q)) for q in [q for q in todas if q not in VACIAS] or todas], []
    for k, n, c, suyas in _tabla():
        por = [max((_es(*q, *p) for p in suyas), default=0) for q in qs]
        if any(por):  # delante, donde casan más palabras; de esas, las que lo llevan al principio del nombre
            detras = n.startswith(DE_FABRICA) or bool(tienda) and not n.startswith("Comercio al por menor")
            salen.append((-sum(map(bool, por)), detras, -sum(por), next(i for i, p in enumerate(suyas) if any(_es(*q, *p) for q in qs)), k, n, c))
    salen.sort()
    return [[escrito(k), n, c] for casan, *_, k, n, c in salen if casan == salen[0][0]][:CUANTAS]


def a_medias(clave):
    """«972.1 (Servicios de peluquería…) o 972.2 (…)»: los que empiezan por esas tres cifras, si solas no son ninguno."""
    dentro = [f"{escrito(k)} ({nombre(k, xs[0][1])})" for k, xs in EPIGRAFES.items() if len(clave) == 3 and k.startswith(clave) and clave not in EPIGRAFES]
    return " o ".join(dentro) if len(dentro) < 4 else ", ".join(dentro[:3]) + "…"


def mirar(texto, clase=""):
    """(a qué se dedica, qué está mal) de lo escrito en «Datos del año», para decirlo en su casilla. `clase`: el tipo de actividad, si se ha elegido."""
    clave = re.sub(r"\D", "", texto or "")[:4]
    if suyos := EPIGRAFES.get(clave):
        return ", o ".join(dict.fromkeys(nombre(clave, x) for c, x in suyos if c == clase or clase not in {c for c, _ in suyos})), ""
    if not clave:
        return "", "aquí va un número: escribe a qué te dedicas y elígelo en la lista" if (texto or "").strip() else ""
    return "", "le falta la última cifra: elígelo en la lista" if a_medias(clave) else "no está en la tabla de Hacienda: míralo en tu alta (modelo 036 o 037)"
