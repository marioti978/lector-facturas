"""Hasta cuándo hay que guardar los datos de un cliente, entregárselos y borrarlos.

- Plazo: el Código de Comercio (art. 30.1) manda guardar libros, documentos y justificantes seis años desde el último asiento, y el cese
  no lo quita (30.2). Aquí, el último asiento es el 31 de diciembre del último año con algo apuntado (facturas, emitidas, banco, lo
  escrito a mano o la amortización de un bien): se guarda hasta el 31 de diciembre de seis años después. Lo que alarga el plazo y el
  programa no sabe medir (bases negativas de una sociedad: diez años, LGT art. 66 bis.2 y LIS art. 26.5) se avisa.
- Entregar: un ZIP con todo lo de la carpeta (facturas tal como llegaron, la base de datos, cada tabla en CSV, lo escrito a mano y lo
  preparado), para dárselo al cliente cuando deja el despacho o lo pide. Queda apuntado con la huella de los datos de ese momento.
- Borrar: la carpeta entera, solo si ya pasó el plazo o si se entregó todo y nada ha cambiado desde entonces (el despacho que deja de
  llevar a un cliente le devuelve los datos y los borra; quien tiene que guardarlos es el cliente). Nunca con registros VERI*FACTU sin
  enviar. Solo desde un terminal, escribiendo el nombre del cliente: no lo hace la pantalla, el agente ni Claude."""

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from . import copias, preparado, privado, recuperar
from .bandeja import DEL_PROGRAMA, de_otros
from .version import NOMBRE, VERSION

AÑOS_CONSERVAR = 6
NO_ENTRA = {
    "copias",
    "paginas",
    "estropeado",
}  # copias internas (repiten lo mismo), páginas sacadas de los PDF (se rehacen) y lo que se estropeó y se volvió a poner (`recuperar`)
TEMPORALES = ("-wal", "-shm", "-journal", ".lock", ".nuevo", ".tmp")
CARPETAS_DEL_PROGRAMA = {".facturas", *DEL_PROGRAMA}
ENTREGAS = "entregas.json"


class NoSePuede(Exception):
    pass


def _fechas_db(b):
    """Años con algo en la base: facturas recibidas y cualquier tabla que lleve fecha (emitidas, movimientos del banco, presupuestos,
    almacén, lo enviado y recibido por la AEAT…)."""
    db_f = b.datos / "facturas.db"
    if not db_f.exists():
        return set()
    años = set()
    with closing(sqlite3.connect(f"file:{db_f}?mode=ro", uri=True)) as db:
        tablas = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        consultas = []
        if "facturas" in tablas:
            consultas.append(
                "SELECT json_extract(datos, '$.fecha') FROM facturas WHERE datos IS NOT NULL"
            )
        for t in sorted(tablas - {"facturas"}):  # antes solo emitidas y movimientos: lo demás con fecha también es de su año
            if "fecha" in {c[1] for c in db.execute(f'PRAGMA table_info("{t}")')}:
                consultas.append(f'SELECT fecha FROM "{t}"')
        for q in consultas:
            for (f,) in db.execute(q):
                if isinstance(f, str) and f[:4].isdigit():
                    años.add(int(f[:4]))
    return años


def _fin_bienes(b):
    """Último año en que algún bien se amortiza (o se da de baja)."""
    from .bienes import leer

    años = set()
    for x in leer(b.bienes.get("lista", []))[0]:
        if x["hasta"]:
            años.add(x["hasta"].year)
        elif x["escaso"] or not x["porcentaje"]:
            años.add(x["desde"].year)
        else:
            años.add(
                (x["desde"] + timedelta(days=int(365 * 100 / x["porcentaje"]) + 1)).year
            )
    return años


def _algo(v):
    """Si hay algo escrito de verdad: una casilla en blanco o una lista vacía no lo son."""
    if isinstance(v, dict):
        return any(_algo(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return any(_algo(x) for x in v)
    return bool(v.strip()) if isinstance(v, str) else bool(v)


def _hojas(b):
    """Años con lo escrito a mano y si alguno es de una sociedad. Cuenta cualquier cosa escrita en la hoja del año: antes solo los
    ingresos, los gastos sin factura y los tipos de gasto, y un año con solo sus datos, módulos, renta, apertura o ajustes no alargaba
    el plazo (se podía borrar un año antes de tiempo)."""
    años, sociedad = set(), False
    for f in b.datos.glob("apuntes-*.json"):
        try:
            año, hoja = int(f.stem.split("-")[1]), json.loads(f.read_text())
        except (ValueError, OSError, IndexError):
            continue
        if not isinstance(hoja, dict):
            continue
        if any(_algo(v) for k, v in hoja.items() if k != "version"):
            años.add(año)
        sociedad = sociedad or (hoja.get("datos") or {}).get("forma") == "sociedad"
    return años, sociedad


def _presentados(b):
    """Años con algún trimestre presentado o dado por presentado (`cierres.json`), con algún 303 mensual (`meses-303.json`) o con otra cosa
    marcada (`otros-presentados.json`): no contaban, y una carpeta con sus cuatro trimestres presentados con otro programa y nada más no
    tenía plazo: se podía borrar."""
    años = set()
    for nombre in ("cierres.json", "meses-303.json", "otros-presentados.json"):
        try:
            d = json.loads((b.datos / nombre).read_text())
        except (ValueError, OSError):
            continue
        if isinstance(d, dict):
            años |= {int(a) for a, x in d.items() if str(a).isdigit() and x}
    return años


def plazo(b):
    """{ultimo: año o None, hasta: date o None, avisos: [texto]}."""
    hojas, sociedad = _hojas(b)
    bienes, años = _fin_bienes(b), _fechas_db(b) | hojas | _presentados(b)
    avisos = [
        "Quien tiene que guardar los datos es el negocio (también después de cerrar: art. 30.2 del Código de Comercio). Antes de "
        "borrarlos de aquí, que tenga su copia."
    ]
    if sociedad:
        avisos.append(
            "Sociedad: si tiene bases imponibles negativas por compensar, Hacienda puede comprobarlas diez años (art. 66 bis.2 de la "
            "Ley General Tributaria; art. 26.5 de la Ley del Impuesto sobre Sociedades); después hay que acreditarlas con la "
            "liquidación y la contabilidad depositada. Guarda lo que las justifica hasta entonces."
        )
    if bienes and max(bienes) > max(años, default=0):  # sin decirlo, el plazo de un negocio que acaba de empezar parece un error
        avisos.append(f"El último asiento será el de {max(bienes)}: hasta entonces se amortiza algún bien de los de «Bienes de inversión».")
    años |= bienes
    if not años:
        return {"ultimo": None, "hasta": None, "avisos": avisos}
    ultimo = max(años)
    return {
        "ultimo": ultimo,
        "hasta": date(min(ultimo + AÑOS_CONSERVAR, date.max.year), 12, 31),  # una fecha imposible guardada de antes («9999»)
        "avisos": avisos,
    }


def _entran(b):
    """Los ficheros de la carpeta que van en la entrega, con su nombre dentro del ZIP (sin la base: va aparte)."""
    todo = sorted(b.carpeta.rglob("*"))
    ajenas = de_otros(b.carpeta, [f.parent for f in todo if f.name == ".facturas" and f.parent != b.carpeta])
    for f in todo:
        rel = f.relative_to(b.carpeta)
        if not f.is_file() or f.is_symlink() or not ajenas.isdisjoint(f.parents):
            continue
        if rel.parts[0] == ".facturas" and (
            len(rel.parts) > 2 and rel.parts[1] in NO_ENTRA or rel.name in (ENTREGAS, copias.VUELTA)
        ):
            continue
        if rel.name.endswith(TEMPORALES) or rel.suffix == ".db":
            continue
        yield f, rel.as_posix()


def huella(b):
    """Huella de los datos de ahora: el contenido de la base (no su fichero, que cambia sin cambiar nada) y de cada fichero, salvo lo
    preparado en «trimestres» y lo que se apunta de ello (`preparado`)."""
    h, vueltos = hashlib.sha256(), copias.como_en_la_copia(b.datos)
    db_f = b.datos / "facturas.db"
    if db_f.exists():
        with closing(sqlite3.connect(f"file:{db_f}?mode=ro", uri=True)) as db:
            for linea in db.iterdump():
                h.update(linea.encode())
    for f, nombre in _entran(b):
        if nombre.startswith("trimestres/") or nombre == f".facturas/{preparado.FICHERO}":  # lo preparado sale de los datos: rehacerlo no cambia nada
            continue
        h.update(nombre.encode() + b"\0")
        if f.parent == b.datos and f.name in vueltos:
            h.update(vueltos[f.name])
            continue
        with f.open("rb") as x:
            for trozo in iter(lambda: x.read(1 << 20), b""):
                h.update(trozo)
    return h.hexdigest()


def entregas(b):
    f = b.datos / ENTREGAS
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return []


def entregar(b, destino, ahora=None):
    """Escribe el ZIP en `destino` (fuera de la carpeta del cliente) y lo apunta. Devuelve {fichero, sha256, ficheros}."""
    destino = Path(destino).resolve()
    if destino.suffix.lower() != ".zip":
        raise NoSePuede("El fichero de la entrega tiene que acabar en .zip.")
    if destino.is_relative_to(b.carpeta.resolve()):
        raise NoSePuede(
            "La entrega va fuera de la carpeta del cliente (si no, se metería dentro de la siguiente)."
        )
    if destino.exists():
        raise NoSePuede(f"Ya existe {destino}: elige otro nombre.")
    if rotos := recuperar.mal(b.carpeta):
        raise recuperar.Estropeada(rotos)
    ahora = ahora or datetime.now()
    with tempfile.TemporaryDirectory(prefix="libros-") as d:
        return _entregar(b, destino, ahora, _los_libros(b, Path(d)))  # antes de la huella: al hacer los libros se completan las tablas que falten en la base


def _entregar(b, destino, ahora, de_libros):
    marca = huella(b)
    p = plazo(b)
    tmp = destino.with_name(destino.name + ".nuevo")
    # solo para quien usa el programa desde el primer byte, y sin seguir un «.nuevo» que alguien hubiera dejado preparado
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)  # Windows no lo tiene
    except FileExistsError:
        raise NoSePuede(f"Ya existe {tmp}: bórralo si es de una entrega que se cortó.") from None
    try:
        n = _escribir_zip(b, os.fdopen(fd, "wb"), ahora, p, *de_libros)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    privado.poner(tmp, destino)
    h = hashlib.sha256()
    with destino.open("rb") as x:
        for trozo in iter(lambda: x.read(1 << 20), b""):
            h.update(trozo)
    suma = h.hexdigest()
    lista = entregas(b) + [{"cuando": ahora.isoformat(timespec="seconds"), "fichero": destino.name, "sha256": suma, "huella": marca}]
    b._escribir(ENTREGAS, lista)
    return {"fichero": destino, "sha256": suma, "ficheros": n}


_NUMERO = re.compile(r"[+-]?\d+(?:[.,]\d+)*")


def _para_csv(v):
    """Un texto que una hoja de cálculo tomaría por una fórmula (empieza por «=», «+», «-», «@», un tabulador o un salto de línea y no
    es un número) va con un apóstrofo delante: el nombre que trae una factura o el concepto de un cargo del banco llegaban tal cual al
    CSV, y al abrirlo se calculaban. La base de datos va en la entrega sin tocar."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r", "\n") and not _NUMERO.fullmatch(v.strip()):
        return "'" + v
    return v


def _los_libros(b, d):
    """([los libros registro de cada año con algo, hechos en `d`], [(año, por qué no se han podido hacer)]). Lo escrito a mano (las ventas de quien no emite aquí) solo iba en un
    fichero de datos, y quien se va a otro programa necesita eso: sus ventas y sus compras en un Excel."""
    from . import cuentas

    hechos, no = [], []
    for año in sorted((_hojas(b)[0] | _fechas_db(b) | _presentados(b)) & set(cuentas.AÑOS)):
        try:
            p = cuentas.preparar(b, año, 4)
            if p["ingresos"] or p["gastos"]:
                hechos += cuentas.los_libros(b, p, año, 4, d)
        except (ValueError, KeyError, ArithmeticError) as e:  # con algo sin arreglar, la entrega sale igual
            no.append((año, str(e)[:200] or type(e).__name__))
    return hechos, no


def _escribir_zip(b, salida, ahora, p, con_libros=(), sin_libros=()):
    """Escribe la entrega en `salida` (abierto para escribir) y devuelve cuántos ficheros lleva."""
    n = 0
    suyos = {parte.lower() for _, nombre in _entran(b) for parte in nombre.split("/")[:1]}
    # si el cliente ya tiene un «LEEME.txt» o una carpeta «tablas», lo de aquí va con otro nombre: al abrir el ZIP uno pisaba al otro
    leeme, carpeta, de_libros = (next(x for x in (nombre, *(f"{otro}{k}{fin}" for k in ("", *(f" ({i})" for i in range(2, 1000))))) if x.lower() not in suyos)
                                 for nombre, otro, fin in (("LEEME.txt", "LEEME de la entrega", ".txt"), ("tablas", "tablas de la base", ""), ("libros registro", "libros de la entrega", "")))
    with (
        salida,
        tempfile.TemporaryDirectory() as d,
        # un ZIP no admite fechas anteriores a 1980 (ni posteriores a 2107): un fichero con una (una foto de una cámara sin la hora
        # puesta) dejaba la entrega sin hacer. Va con la más cercana que cabe.
        zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z,
    ):
        db_f = b.datos / "facturas.db"
        if (
            db_f.exists()
        ):  # con la copia de SQLite: coherente aunque la pantalla esté escribiendo
            copia = Path(d) / "facturas.db"
            with (
                closing(sqlite3.connect(db_f)) as origen,
                closing(sqlite3.connect(copia)) as c,
            ):
                origen.backup(c)
            z.write(copia, ".facturas/facturas.db")
            n += 1
            with closing(sqlite3.connect(copia)) as db:
                tablas = [
                    r[0]
                    for r in db.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                    )
                ]
                for t in tablas:
                    cur = db.execute(f'SELECT * FROM "{t}"')
                    s = io.StringIO()
                    w = csv.writer(s, delimiter=";")
                    w.writerow([c[0] for c in cur.description])
                    w.writerows([_para_csv(v) for v in fila] for fila in cur)
                    z.writestr(
                        f"{carpeta}/{t}.csv", "\ufeff" + s.getvalue()
                    )  # con BOM: Excel lo abre con sus tildes
                    n += 1
        for f, nombre in _entran(b):
            z.write(f, nombre)
            n += 1
        for f in con_libros:
            z.write(f, f"{de_libros}/{f.name}")
            n += 1
        z.writestr(
            leeme,
            "\n".join(
                [
                    f"Datos de {b.negocio.get('nombre') or 'este negocio'} (NIF {b.negocio.get('nif') or '—'}), "
                    f"entregados el {ahora:%d/%m/%Y a las %H:%M}.",
                    f"Sacados con {NOMBRE} {VERSION}.",
                    "",
                    "- Las facturas, extractos y demás ficheros, tal como llegaron, en su sitio.",
                    *([f"- {de_libros}/: los libros registro del IVA y del IRPF de cada año, en Excel y en el formato de Hacienda, que lo leen los demás programas."] if con_libros else []),
                    *(f"  Los de {año} no se han podido hacer: {por}." for año, por in sin_libros),
                    "- trimestres/: lo preparado (libros, borradores de impuestos, contabilidad).",
                    "- .facturas/: los datos del programa. La base de datos (facturas.db) es SQLite; los .json, lo escrito a mano.",
                    "  Con esta carpeta entera, el programa abre el cliente tal como estaba.",
                    f"- {carpeta}/: cada tabla de la base en CSV (separado por «;»), para abrirla con cualquier programa. Un texto que",
                    "  empieza por =, +, - o @ lleva un apóstrofo delante, para que una hoja de cálculo no lo tome por una fórmula.",
                    "",
                    f"Hay que guardarlos al menos hasta el {p['hasta']:%d/%m/%Y} (art. 30 del Código de Comercio: seis años "
                    "desde el último asiento)."
                    if p["hasta"]
                    else "Hay que guardarlos seis años desde el último asiento.",
                    *p["avisos"][1:],
                ]
            )
            + "\n",
        )
    return n


def _pendientes_verifactu(b):
    db_f = b.datos / "facturas.db"
    if not db_f.exists():
        return 0
    with closing(sqlite3.connect(f"file:{db_f}?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'registros'"
        ).fetchone():
            return 0
        return db.execute(
            "SELECT count(*) FROM registros WHERE estado = 'pendiente'"
        ).fetchone()[0]


def se_puede_borrar(b, hoy=None):
    """(sí o no, por qué)."""
    hoy = hoy or date.today()
    if rotos := recuperar.mal(b.carpeta):  # un año que no se puede leer no cuenta para el plazo
        return False, f"Los datos están estropeados: {recuperar.Estropeada(rotos).corto}. Recupéralos antes."
    if not b.negocio.get("nif"):
        return False, "No es la carpeta de un cliente (no tiene sus datos)."
    if b.carpeta == Path.home().resolve() or len(b.carpeta.parts) < 3:
        return False, "Esa carpeta no se borra desde aquí."
    if n := _pendientes_verifactu(b):
        return (
            False,
            f"Hay {n} registros VERI*FACTU sin enviar a la AEAT: hay que enviarlos antes.",
        )
    raras = sorted(
        f.name
        for f in b.carpeta.iterdir()
        if f.is_dir() and f.name not in CARPETAS_DEL_PROGRAMA
    )
    if raras:
        return False, (
            "La carpeta tiene otras carpetas dentro ("
            + ", ".join(raras[:5])
            + "): no parece solo de este cliente. "
            "Sácalas antes, o bórrala a mano."
        )
    p = plazo(b)
    if p["hasta"] and hoy > p["hasta"]:
        return True, f"Ya pasó el plazo de conservación (hasta el {p['hasta']:%d/%m/%Y})."
    # sin nada apuntado puede haber facturas sin leer o lo que subió el cliente: eso también se le entrega antes
    ficheros = any(not nombre.startswith((".facturas/", "trimestres/")) for _, nombre in _entran(b))
    if p["hasta"] is None and not ficheros:
        return True, "No hay nada apuntado ni ningún fichero del cliente."
    motivo = (f"Hay que guardarlo hasta el {p['hasta']:%d/%m/%Y}" if p["hasta"]
              else "No hay nada apuntado, pero hay ficheros del cliente (facturas sin leer o lo que ha subido)")
    hechas = entregas(b)
    if hechas and hechas[-1]["huella"] == huella(b):
        return True, f"Entregado el {hechas[-1]['cuando'][:10]} y sin cambios desde entonces."
    if hechas:
        return False, (f"{motivo}, y algo ha cambiado desde la última entrega ({hechas[-1]['cuando'][:10]}): "
                       "entrégaselo otra vez antes de borrarlo.")
    return False, f"{motivo}. Antes, solo después de entregárselo al cliente."


def borrar(b, hoy=None):
    """Borra la carpeta entera si se puede. Lo de fuera (lista del despacho, últimos abiertos) lo quita quien llama."""
    puede, porque = se_puede_borrar(b, hoy)
    if not puede:
        raise NoSePuede(porque)
    carpeta = b.carpeta
    if privado.EN_WINDOWS:  # con un fichero abierto en otro programa se borraría a medias: cambiarle el nombre falla antes de tocar nada
        carpeta = carpeta.with_name(f"{carpeta.name} (borrando)")
        privado.poner(b.carpeta, carpeta)
    shutil.rmtree(carpeta)
    return porque
