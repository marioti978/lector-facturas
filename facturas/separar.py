"""Un PDF con varias facturas: lo que sale del escáner al meterle un montón de papeles, o las del mes que un proveedor manda juntas.

De un fichero se lee una sola factura: las demás se quedaban fuera sin que nadie lo supiera, y la leída podía llevar el número de la
primera y el total de la última. Aquí se nota (`motivo`: esa va siempre a revisión) y se separa cuando una persona lo dice: un PDF por
factura en la misma carpeta, que se lee como cualquier otro. El original no se toca: queda apartado.

En qué se nota que empieza otra (`empiezan`), medido con las facturas reales de varias páginas (ninguna se partía) y con montones hechos
con ellas: «Página 1 de N», otro NIF que no es del negocio, otro número junto a la palabra «factura», con sus propias cuentas al final, o
el renglón del número de la factura leída repetido con otras cifras. En un escaneo el OCR baila cifras: ahí solo cuenta lo que lleva su
control (el NIF, unas bases y cuotas que dan otro total) y «Página 1 de N», y uno de tres páginas o más se mira siempre: el lector de este
ordenador solo ve las primeras. Dos facturas en un escaneo de dos hojas se escapan muchas veces: la pantalla deja separarlas igual."""
import os
import re
import tempfile
import unicodedata
from functools import lru_cache
from pathlib import Path

from . import aduana
from .cuadrar import desgloses
from .importes import importe, importes, nifs, solo_codigo, solo_codigo_nif
from .texto import imagenes, orden, paginas, tipo

MAXIMO = 100  # páginas de un fichero que se enseñan para separarlo
ESCANEO_LARGO = 3  # un escaneo de estas páginas o más lo mira siempre una persona
PAGINA = re.compile(r"\b(?:p[aá]g(?:ina|\.)?|hoja|full|page)\s*(?:n[ºo°.]*)?\s*:?\s*0*(\d{1,3})\s*(?:de|/|of|-)\s*0*\d{1,3}\b", re.I)
ETIQUETA = re.compile(
    r"\b(?:n(?:[ºo°.]{1,2}|[úu]m(?:ero)?\.?)\s*(?:de\s+)?(?:la\s+)?(?:factura|fra|fact|document[oe]?)\b\.?"
    r"|(?:factura|fra|fact|invoice)\b\.?(?:\s+(?:simplificada|rectificativa|ordinaria|de\s+venta))?\s*(?:n(?:[ºo°.]{1,2}|[úu]m(?:ero)?\b\.?|umber)|#)?)(?:\s*[:.])?", re.I)
FECHA = re.compile(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d\d-\d\d")
NUMERO = re.compile(r"(?=[A-Z0-9/._-]*\d)[A-Z0-9][A-Z0-9/._-]*[A-Z0-9]", re.I)
TOTAL = re.compile(r"\btotal\b[^\n]{0,60}?(-?\d[\d.,]*[.,]\d\d)(?!\d)", re.I)


class NoSePuede(ValueError):
    """El mensaje es para quien lo ha pedido."""


def _de_factura(x):
    """`x`, si puede ser un número de factura: dos cifras o más, y ni una fecha ni un importe."""
    x = x.strip(".:,;-/")
    vale = NUMERO.fullmatch(x) and not FECHA.fullmatch(x) and len(re.sub(r"\D", "", x)) > 1 and not re.fullmatch(r"\d+[.,]\d\d", x)
    return solo_codigo(x) if vale else ""


def _numeros(pagina):
    """Los números de factura que la página dice con su etiqueta: al lado o, si es el título de una columna, debajo."""
    sale, lineas = set(), pagina.splitlines()
    for n, l in enumerate(lineas):
        for m in ETIQUETA.finditer(l):
            hueco, valor = re.match(r"(\s*)((?:[A-Z]{1,4}[ -](?=\d))?\S*)", l[m.end():], re.I).groups()
            if len(hueco) <= (60 if ":" in m[0] else 12) and _de_factura(valor.replace(" ", "")):  # con «:», su valor puede ir lejos
                sale.add(_de_factura(valor.replace(" ", "")))
            elif not valor or len(hueco) > 1:  # si no, sigue una frase: «tu factura como cliente de…»
                for otra in [x for x in lineas[n + 1:n + 6] if x.strip()][:2]:
                    sale |= {_de_factura(c[0]) for c in re.finditer(r"\S+", otra) if c.start() < m.end() + 3 and c.end() > m.start() - 3}
    return sale - {""}


def _cuentas(pagina):
    """{el total que cierra las cuentas de la página}: el mayor importe que sale de unas bases y sus cuotas, también impresas."""
    vistos = {abs(v) for v in importes(pagina)}
    return {next((t for t in sorted(vistos, reverse=True)[:60] if t >= 1 and desgloses(t, vistos)), 0)} - {0}


def _forma(renglon):
    """El renglón con las cifras tapadas, y con ellas las letras que lleven pegadas (la serie «E26-» de un mes es «F26-» al siguiente)."""
    return re.sub(r"\S*\d\S*", lambda m: re.sub(r"[^\W\d_]", "A", re.sub(r"\d", "9", m[0])), renglon)


def _renglones(pagina):
    return {" ".join(l.split()) for l in pagina.splitlines()}


def _suyos(hojas, codigo):
    """{(renglón, tapado, donde está el número de la factura leída; si es solo su principio)}: en otra factura del mismo proveedor cambian
    solo las cifras. Detrás de su etiqueta vale hasta el número: lo que sigue (el periodo, la referencia) puede no estar en todas."""
    sale = set()
    if len(re.sub(r"\D", "", codigo)) < 2:
        return sale
    for l in {l for _, p in hojas for l in _renglones(p)}:
        if codigo in _codigo(l):
            fin = next(k for k in range(1, len(l) + 1) if codigo in _codigo(l[:k]))
            sale.add((_forma(l[:fin]), True) if ETIQUETA.search(l[:fin]) else (_forma(l), False))
    return sale


def _marcas(pagina, suyos):
    """Los renglones de la página que son como alguno de esos."""
    sale = set()
    for l in _renglones(pagina) if suyos else ():
        f = _forma(l)
        sale |= {(l[:len(s)] + re.match(r"\S*", l[len(s):])[0] if parte else l) for s, parte in suyos if (f.startswith(s) if parte else f == s)}
    return sale


def _codigo(renglon):
    return re.sub(r"[^A-Z0-9]+", "", renglon.upper())


def empiezan(texto, propio="", numero="", escaneo=False):
    """Las páginas (la primera es la 1) donde empieza una factura, por el texto de cada una (van separadas por saltos de página)."""
    return _empiezan(texto, propio, numero, escaneo) if "\f" in texto.strip() else (1,)


@lru_cache(maxsize=512)  # con cada decisión se vuelve a mirar todo lo que nadie ha decidido: los textos no cambian
def _empiezan(texto, propio, numero, escaneo):
    hojas = [(n, unicodedata.normalize("NFKC", p)) for n, p in enumerate(texto.split("\f"), 1) if p.strip()]
    propio, codigo = solo_codigo_nif(propio), "" if escaneo else solo_codigo(numero)
    suyos = _suyos(hojas, codigo)
    trozos = []
    for n, p in hojas:
        pagina = PAGINA.search(p)
        k = int(pagina[1]) if pagina else 0
        h = {"empieza": n, "nifs": {solo_codigo_nif(x) for x in nifs(p)} - {propio, ""}, "numeros": set() if escaneo else _numeros(p),
             "marcas": _marcas(p, suyos), "cuentas": _cuentas(p)}
        # sin IVA no hay cuentas que hacer: vale el mayor importe que va detrás de «total»
        h["cierres"] = h["cuentas"] or {max((abs(importe(x) or 0) for x in TOTAL.findall(p)), default=0)} - {0}
        u = trozos[-1] if trozos else None
        otro = {c: bool(u and h[c] and u[c] and not h[c] & u[c]) for c in ("nifs", "numeros", "marcas", "cuentas")}
        # «Página 1 de 2» también la llevan las condiciones o el albarán que van detrás: tiene que hablar de una factura y no ser de la misma
        primera = k == 1 and not (u and h["numeros"] & u["numeros"]) and bool(h["cierres"] or re.search(r"factura|invoice|ti(?:que|cket)", p, re.I))
        h["seguro"] = primera or otro["nifs"] or otro["marcas"] or escaneo and otro["cuentas"]
        sigue = k > 1 or not (h["seguro"] or otro["numeros"])
        h["dua"] = aduana.de_la_pagina(p)
        if u and (h["dua"] or u["dua"]):  # el documento de la aduana que va detrás de la factura de la agencia, o varios juntos: otro es el de otro número
            h["seguro"] = bool(h["dua"]) and not (u["dua"] and "?" in (h["dua"], u["dua"])) and h["dua"] != u["dua"] or not h["dua"] and aduana.es_factura(p)
            sigue = not h["seguro"]
        if u and sigue:
            u["dua"] = u["dua"] or h["dua"]
            for c in ("nifs", "numeros", "marcas", "cuentas", "cierres"):
                u[c] |= h[c]
        else:
            trozos.append(h)
    salen = trozos[:1]
    for h in trozos[1:]:  # la que solo se nota por el número tiene que llevar sus propias cuentas: si no, es una página de la anterior
        if h["seguro"] or h["cierres"] - salen[-1]["cierres"]:
            salen.append(h)
        else:
            salen[-1]["cierres"] |= h["cierres"]
    return (1, *(h["empieza"] for h in salen[1:]))


def al_leer(f, texto, origen):
    """Lo que hay que guardar con la lectura para notarlo después: cuántas páginas tiene y, de un PDF con texto, cuáles son una imagen
    (un escaneo metido entre facturas de ordenador, al unirlas en un solo PDF: de esas no se ha leído nada)."""
    n = paginas(f)
    if origen != "texto" or n < 2:
        return {"paginas": n}
    vacias = [k for k, p in enumerate(texto.split("\f")[:n], 1) if len(re.sub(r"\s", "", p)) < 20]
    return {"paginas": n, "imagenes": [k for k in vacias if _es_imagen(f, k)]}


def _es_imagen(f, n):
    """Si esa página lleva una imagen grande, y no es una hoja en blanco."""
    filas = [l.split() for l in orden("pdfimages", "-list", "-f", str(n), "-l", str(n), str(f)).splitlines()[2:]]
    return any(len(x) > 4 and x[3].isdigit() and x[4].isdigit() and int(x[3]) > 500 and int(x[4]) > 500 for x in filas)


def motivo(fichero, texto, lectura, propio="", numero=""):
    """Por qué tiene que mirarla una persona, si el fichero puede llevar más de una factura; «» si no."""
    n, escaneo = lectura.get("paginas") or 0, bool(lectura.get("escaneo"))
    varias = len(empiezan(texto or "", propio or "", numero or "", escaneo))
    if varias > 1:
        return f"parece que lleva {varias} facturas y solo se ha leído una: sepáralas" if not escaneo else "parece que lleva más de una factura y solo se ha leído una: sepáralas"
    if n > 1 and Path(fichero).suffix.lower() in (".tif", ".tiff"):
        return f"tiene {n} páginas y solo se ha leído la primera: guárdalo como PDF y déjalo en la carpeta"
    if escaneo and n >= ESCANEO_LARGO:
        return f"es un escaneo de {n} páginas: si lleva más de una factura, sepáralas"
    if fotos := lectura.get("imagenes"):
        cuales = f"la página {fotos[0]} es una imagen" if len(fotos) == 1 else f"las páginas {', '.join(map(str, fotos[:-1]))} y {fotos[-1]} son imágenes"
        return f"{cuales} y no se ha{'n' if len(fotos) > 1 else ''} leído: si es otra factura, sepáralas"
    return ""


def _de(b, i):
    """(fichero, páginas) de una que se puede separar."""
    f = b.fichero(i)
    if not f.exists():
        raise NoSePuede(f"No se encuentra «{f.name}» en la carpeta.")
    if tipo(f) != "pdf" or b.electronica(i):
        raise NoSePuede("Solo se separan los PDF, y no los que llevan dentro la factura electrónica.")
    n = paginas(f)
    if n < 2:
        raise NoSePuede("Ese PDF tiene una sola página.")
    if n > MAXIMO:
        raise NoSePuede(f"Ese PDF tiene {n} páginas, y aquí se separan los de {MAXIMO} como mucho: pártelo antes con el programa del escáner.")
    return f, n


def ver(b, i):
    """Lo que hace falta para separarla en la pantalla: cuántas páginas tiene y en cuáles parece que empieza una factura. De las hojas de
    un escaneo que no se han leído (o si en las leídas no se nota nada) se propone una por página, que es lo corriente al escanear un
    montón de papeles: quien lo mira quita las que sobren."""
    f, n = _de(b, i)
    x = b.para_separar(i)
    salen = [k for k in empiezan(x["texto"], b.negocio["nif"], x["numero"], x["escaneo"]) if k <= n]
    if x["escaneo"] or not x["texto"]:
        leidas = x["texto"].count("\f") + 1 if len(salen) > 1 else 0
        salen = [k for k in range(1, n + 1) if k in salen or k > leidas]
    return {"paginas": n, "empiezan": salen}


def miniatura(b, i, n):
    """La imagen pequeña de esa página (la primera es la 1)."""
    c = b.datos / "paginas" / f"{i}-todas"
    if not c.exists():
        f, _ = _de(b, i)
        b.preparar_imagenes(c, lambda t: imagenes(f, t, 900, MAXIMO))
    hojas = sorted(c.glob("p*.png"))
    if not 0 < n <= len(hojas):
        raise KeyError(n)
    return hojas[n - 1]


def separar(b, i, empiezan, visto=None):
    """Un PDF por factura, en la misma carpeta y con el nombre del original y su número de orden; el original queda apartado. `empiezan`:
    las páginas donde empieza cada una. Da los nombres de los nuevos. Entero o nada: si algo falla (también si otra persona la ha decidido entretanto:
    `visto`, como en `Bandeja.decidir`), no queda ninguno."""
    f, n = _de(b, i)
    cortes = sorted({1, *(int(x) for x in empiezan)})
    if len(cortes) < 2 or cortes[-1] > n or cortes[0] < 1:
        raise NoSePuede("Marca en qué páginas empieza cada factura: tienen que ser dos o más.")
    tramos, puestos = list(zip(cortes, [*(x - 1 for x in cortes[1:]), n])), []
    with tempfile.TemporaryDirectory(dir=b.datos) as d:
        orden("pdfseparate", str(f), f"{d}/h%d.pdf")
        for k, (a, z) in enumerate(tramos, 1):
            hojas = [f"{d}/h{p}.pdf" for p in range(a, z + 1)]
            if len(hojas) > 1:
                orden("pdfunite", *hojas, f"{d}/f{k}.pdf")
            elif os.path.exists(hojas[0]):
                os.replace(hojas[0], f"{d}/f{k}.pdf")
            if not os.path.exists(f"{d}/f{k}.pdf") or paginas(f"{d}/f{k}.pdf") != z - a + 1:
                raise NoSePuede("No se ha podido separar ese PDF: suele estar protegido. Ábrelo, imprímelo como PDF, deja ese otro en la "
                                "carpeta y aparta este.")
        try:
            for k in range(1, len(tramos) + 1):
                puestos.append(b.meter_fichero(f"{f.stem} ({k} de {len(tramos)}).pdf", Path(f"{d}/f{k}.pdf").read_bytes()))
            b.decidir(i, "apartada", separada=[p.name for p in puestos], visto=visto)
        except BaseException:
            for p in puestos:
                p.unlink(missing_ok=True)
            raise
    return [p.name for p in puestos]
