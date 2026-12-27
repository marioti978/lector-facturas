"""Una carpeta con los datos estropeados: qué está mal y cómo se vuelve a poner.

Un corte de luz, un disco que falla o una carpeta de la nube a medio bajar dejan un fichero de `.facturas` cortado, en blanco o perdido. La carpeta no se
abría, y las copias (`copias`) están dentro: no había manera de volver a ninguna. Se hace desde la primera página del programa, que lo dice al abrirla, o con
`python -m facturas recuperar <carpeta> [--mirar]`.

Solo se cambia lo que está mal, y no se borra: queda en `.facturas/estropeado/<cuándo>`. Un fichero vuelve a ser el de la última copia en que está bien. De la
base de datos se pasa todo lo que se deja leer y lo demás sale de la copia (`_otra_base`): lo emitido, sus registros y sus envíos, que no se pueden deshacer,
fila a fila; el banco, el almacén o los presupuestos, enteros. Si puede faltar una factura emitida se dice: la siguiente llevaría su número."""

import errno
import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from . import copias, privado
from .importes import seguidos

BASE = "facturas.db"
QUE = {  # los ficheros que hacen falta, dichos para una persona; los demás que haya no los lee nadie
    BASE: "las facturas, lo emitido y el banco",
    "negocio.json": "el nombre y el NIF del negocio",
    "cierres.json": "los trimestres presentados",
    "meses-303.json": "los 303 de cada mes presentados",
    "otros-presentados.json": "las demás declaraciones presentadas",
    "bienes.json": "los bienes de inversión",
    "terceros.json": "los datos para los ficheros del año",
    "subcuentas.json": "las subcuentas de proveedores y clientes",
    "tesoreria.json": "lo escrito en «Tesorería»",
    "emision.json": "los datos para emitir",
    "portal.json": "el portal del cliente",
    "entregas.json": "las entregas de los datos",
    "carpetas.json": "si se leen también las facturas de las carpetas de dentro",
}
UNIDAS = copias.INTOCABLES | {"facturas"}  # de la que se lee a medias, lo de ahora y, de lo que no se deja leer, lo de la copia
JUNTAS = (  # las que se entienden juntas: o todas las de ahora o todas las de la copia
    ("extractos", "movimientos", "aparte", "tambien"),
    ("almacen_articulos", "almacen_movimientos"),
    ("presupuestos", "recurrentes", "recurrentes_emitidas"),
)
DICHAS = {"facturas": "las facturas de compra", "extractos": "el banco", "almacen_articulos": "el almacén", "presupuestos": "los presupuestos y las que se repiten",
          "cobros": "los cobros marcados a mano", "propuestas": "las propuestas del agente", "recibos_campo": "los recibos a agricultores",
          "fondos": "las provisiones y los suplidos", "sii": "lo enviado al SII", "envios": "lo enviado a la AEAT", "spfe": "lo enviado por la SPFE",
          "spfe_recibidas": "lo recibido por la SPFE"}
SIN_NADA = ("No se deja leer nada y no hay ninguna copia. Pon en su sitio la carpeta «.facturas» de tu copia de fuera del ordenador; si no tienes ninguna, empieza el "
            "cliente en otra carpeta, con sus facturas.")
SALTO = 5000  # números de fila que se prueban a ciegas detrás de una página rota (en una caben unos cientos de filas, a lo sumo)
EN_JSON = ("datos", "lectura", "motivos", "decision")  # columnas que llevan JSON: con un trozo en blanco, la fila no vale


class Estropeada(Exception):
    """No se pueden leer los ficheros `nombres` de una carpeta. El mensaje es para quien la abre."""

    def __init__(self, nombres):
        self.nombres = list(nombres)
        self.corto = f"no se {'puede' if len(self.nombres) == 1 else 'pueden'} leer {seguidos([f'«{n}» ({que(n)})' for n in self.nombres])}"
        super().__init__(f"Los datos de esta carpeta están estropeados: {self.corto}. Ábrela desde la primera página del programa: dice de qué copia se recuperan.")


def que(nombre):
    return QUE.get(nombre) or f"lo escrito a mano de {re.sub(r'[^0-9]', '', nombre)}"


def de_la_base(e):
    """Si ese error de SQLite es que la base está rota (y no que esté ocupada, o el disco lleno)."""
    return isinstance(e, sqlite3.DatabaseError) and getattr(e, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _hay(f):
    return f.exists() and f.stat().st_size > 0


def _bien(f):
    if f.name != BASE:
        try:
            return isinstance(json.loads(f.read_text(encoding="utf-8")), list if f.name == "entregas.json" else dict)
        except ValueError:
            return False
        except OSError as e:
            if e.errno == errno.EIO:  # un sector malo del disco: ese fichero no se va a poder leer
                return False
            raise
    try:
        with closing(sqlite3.connect(f, timeout=20)) as db:
            return db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok" and _filas_enteras(db)
    except sqlite3.DatabaseError as e:
        if de_la_base(e) or getattr(e, "sqlite_errorcode", 0) & 255 == sqlite3.SQLITE_IOERR:
            return False
        raise


def _filas_enteras(db):
    """Si las filas llevan entero su JSON y su XML. SQLite no lleva sumas de comprobación: una página en blanco al final de un texto largo no la nota, y esa fila
    tiraba todas las pantallas. Lo mira primero SQLite, que es rápido; `_sana`, solo lo que a él no le vale."""
    for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        suyas = [c[1] for c in db.execute(f'PRAGMA table_info("{t}")') if c[1] in (*EN_JSON, "xml")]
        dudosas = " OR ".join("instr(xml, char(0)) > 0" if c == "xml" else f"({c} > '' AND NOT json_valid({c}))" for c in suyas)
        if suyas and not all(_sana(dict(zip(suyas, v))) for v in db.execute(f'SELECT {", ".join(suyas)} FROM "{t}" WHERE {dudosas}')):
            return False
    return True


def _emitidas(f):
    """Cuántas facturas emitidas hay en esa base: no se borra ninguna, así que la de ahora no puede tener menos que una copia."""
    with closing(sqlite3.connect(f, timeout=20)) as db:
        return db.execute("SELECT count(*) FROM emitidas").fetchone()[0] if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'emitidas'").fetchone() else 0


def _en_las_copias(datos, nombre):
    """(cuándo, fichero) de cada copia en que está bien, de la más nueva a la más vieja. En la que aún no estaba, (cuándo, None)."""
    if not (datos / "copias").is_dir():
        return
    for c in copias.lista(SimpleNamespace(datos=datos)):  # también la que tiene su ficha estropeada: aquí se mira cada fichero
        f = datos / "copias" / c["id"] / nombre
        if _hay(f) and _bien(f):
            yield c["cuando"], f
        elif nombre != BASE and not f.exists() and not c.get("rota"):
            yield c["cuando"], None


def hay_copia(datos):
    """Si en alguna copia hay una base: con ella, que falte la de ahora no es que la carpeta sea nueva."""
    return any(_hay(f) for f in (Path(datos) / "copias").glob(f"*/{BASE}"))


def _es_de_antes(datos):
    """Si la base, aunque se lea bien, no es la de ahora: le faltan facturas emitidas que ya estaban en la última copia (alguien ha puesto otra encima)."""
    _, f = next(_en_las_copias(datos, BASE), (None, None))
    return bool(f) and _emitidas(datos / BASE) < _emitidas(f)


def _perdidos(datos):
    """Los ficheros que estaban en la última copia y ya no están. El programa solo quita alguno al volver a una copia, y la última es entonces la de justo antes."""
    ultima = next(iter(copias.lista(SimpleNamespace(datos=datos))), None) if (datos / "copias").is_dir() else None
    if not ultima or ultima.get("rota") or ultima["motivo"].startswith(copias.ANTES_DE_VOLVER):
        return []
    return [f.name for f in (datos / "copias" / ultima["id"]).glob("*.json") if not (datos / f.name).exists()]


def mal(carpeta):
    """Los ficheros de datos de la carpeta que no se pueden leer, o que faltan y estaban en la última copia. La base, también si está vacía o es una de antes."""
    datos = Path(carpeta) / ".facturas"
    base = datos / BASE
    rota = not _bien(base) or _es_de_antes(datos) if _hay(base) else hay_copia(datos)
    suyos = {n for n in (*(f.name for f in datos.glob("*.json")), *_perdidos(datos)) if n in QUE or re.fullmatch(r"apuntes-\d{4}\.json", n)}
    return [BASE] * rota + sorted(n for n in suyos if not (datos / n).exists() or not _bien(datos / n))


def _leida(f):
    """Lo que se deja leer de una base: ({tabla: {"filas": {clave: fila}, "entera"}}, [(tipo, tabla, sql)], formato)."""
    tablas = {}
    with closing(sqlite3.connect(f, timeout=20)) as db:
        try:
            formato = db.execute("PRAGMA user_version").fetchone()[0]
            esquema = db.execute("SELECT type, tbl_name, sql FROM sqlite_master WHERE sql IS NOT NULL AND tbl_name NOT LIKE 'sqlite!_%' ESCAPE '!'").fetchall()
        except sqlite3.DatabaseError:
            return {}, [], 0
        for t in [t for tipo, t, _ in esquema if tipo == "table"]:
            columnas = db.execute(f'PRAGMA table_info("{t}")').fetchall()
            clave, nombres = [c[1] for c in columnas if c[5]], [c[1] for c in columnas]
            filas, entera, anterior = {}, True, None
            try:
                for n, *v in db.execute(f'SELECT rowid, * FROM "{t}" ORDER BY rowid'):
                    entera, anterior = entera and (anterior is None or n > anterior), n  # si no van en orden, hay una página donde iba otra
                    filas[n] = dict(zip(nombres, v))
            except sqlite3.DatabaseError:
                entera = False
            if not entera:
                filas = _una_a_una(db, t, nombres)
            sanas = {n: x for n, x in sorted(filas.items()) if _sana(x)}
            tablas[t] = {"filas": {tuple(x[c] for c in clave) or n: x for n, x in sanas.items()}, "entera": entera and len(sanas) == len(filas)}
    return tablas, esquema, formato


def _una_a_una(db, t, nombres):
    """Las filas de una tabla con páginas rotas. Cada una por su número, desde el principio y desde el final: la que no se lee se salta, y al llegar a una página
    rota se prueba con los números de detrás hasta dar con otra que se lea. (Leyéndola seguida, Python pierde también las de al lado de la rota: se adelanta una.)"""
    filas = {}
    for signo, orden, paso, n in ((">", "ASC", 1, 0), ("<", "DESC", -1, 2**63 - 1)):
        a_ciegas = 0
        while a_ciegas < SALTO:
            try:
                if a_ciegas:
                    n += paso
                elif x := db.execute(f'SELECT rowid FROM "{t}" WHERE rowid {signo} ? ORDER BY rowid {orden} LIMIT 1', (n,)).fetchone():
                    n = x[0]
                else:
                    break
                if n in filas:
                    break
                if v := db.execute(f'SELECT * FROM "{t}" WHERE rowid = ?', (n,)).fetchone():
                    filas[n], a_ciegas = dict(zip(nombres, v)), 0
                    continue
            except sqlite3.DatabaseError:
                pass
            a_ciegas += 1
    return filas


def _sana(fila):
    if isinstance(fila.get("xml"), str) and "\0" in fila["xml"]:
        return False
    try:
        for c in EN_JSON:
            if isinstance(fila.get(c), str) and fila[c]:
                json.loads(fila[c])
    except ValueError:
        return False
    return True


def _otra_base(rota, copia, nueva, de_antes=False):
    """Deja en `nueva` lo que se lee de `rota` y, de lo que no, lo de `copia` (que puede no haber). `de_antes`: `rota` se lee, pero es más vieja que la copia.
    Devuelve {"de_la_copia": las tablas que no se leen enteras, "ultima": la última emitida, "faltan": las que tienen registro y no están, "segura": si se sabe
    que no falta otra, "sin_registro": las que no tienen el suyo}."""
    ahora, esquema, formato = _leida(rota) if _hay(rota) else ({}, [], 0)
    antes, esquema_antes, formato_antes = _leida(copia) if copia else ({}, [], 0)
    filas, de_la_copia = {}, []
    for t in [*antes, *(t for t in ahora if t not in antes)]:
        juntas = next((x for x in JUNTAS if t in x), (t,))
        se_lee, suyas = t in ahora and all(ahora[x]["entera"] for x in juntas if x in ahora), ahora.get(t, {"filas": {}})["filas"]
        if not se_lee or de_antes:
            de_la_copia += [juntas[0]] * (juntas[0] not in de_la_copia)
        if not antes or se_lee and not de_antes:
            filas[t] = suyas
            continue
        copiadas = antes.get(t, {"filas": {}})["filas"]
        filas[t] = copiadas if t not in UNIDAS else suyas | copiadas if de_antes else copiadas | suyas  # de lo que está en las dos, lo último
    tablas = {t for tipo, t, _ in esquema if tipo == "table"}
    esquema = esquema + [x for x in esquema_antes if x[1] not in tablas]
    privado.crear_vacio(nueva)
    with closing(sqlite3.connect(nueva, isolation_level=None)) as db:
        db.execute("BEGIN")
        for tipo, t, sql in sorted(esquema, key=lambda x: x[0] != "table"):  # los disparadores y los índices, detrás
            db.execute(sql)
            if tipo != "table":
                continue
            suyas = {c[1] for c in db.execute(f'PRAGMA table_info("{t}")')}
            for x in filas[t].values():
                x = {c: v for c, v in x.items() if c in suyas}
                db.execute(f'INSERT OR IGNORE INTO "{t}" ({", ".join(x)}) VALUES ({", ".join("?" * len(x))})', [*x.values()])
        db.execute(f"PRAGMA user_version = {int(formato or formato_antes)}")
        db.execute("COMMIT")
    emitidas, registros = [x["numserie"] for x in filas.get("emitidas", {}).values()], {x["numserie"] for x in filas.get("registros", {}).values()}
    return {"de_la_copia": de_la_copia, "ultima": emitidas[-1] if emitidas else "", "segura": bool(ahora) and not {"emitidas", "registros"} & {*de_la_copia},
            "faltan": sorted(registros - {*emitidas}), "sin_registro": sorted({*emitidas} - registros)}


def _cuando(v):
    return f"{datetime.fromisoformat(v):%d/%m/%Y a las %H:%M}"


def _de_donde(datos, nombre):
    """De dónde sale ese fichero: (cuándo, fichero) de su última copia buena y qué se dice de él. Si no se puede sacar de ningún sitio, no se dice nada."""
    cuando, f = next(_en_las_copias(datos, nombre), (None, None))
    copia = f"la copia del {_cuando(cuando)}" if cuando else ""
    if nombre == BASE:
        tablas = _leida(datos / BASE)[0] if _hay(datos / BASE) else {}
        if f and tablas and _bien(datos / BASE):  # la ha dado por mala `_es_de_antes`
            return cuando, f, f"es más viejo que {copia}, y le faltan facturas emitidas que ya están en ella: se pone lo de la copia, y de este lo que tenga de más"
        if tablas and all(t["entera"] for t in tablas.values()):
            return cuando, f, "se deja leer entero: se rehace y no se pierde nada"
        if f:
            return cuando, f, f"se pone lo que se deje leer y, de lo demás, lo de {copia}"
        return None, None, "no hay ninguna copia en que esté bien: se pone lo que se deje leer, y lo demás se pierde" if tablas else ""
    if f:
        return cuando, f, f"vuelve a ser lo de {copia}"
    if cuando:
        return cuando, None, f"en {copia} aún no había nada: se queda vacío"
    return None, None, "no hay ninguna copia en que esté bien: se queda vacío y hay que volver a escribirlo"


def propuesta(carpeta):
    """{"mal": qué está mal y de dónde saldría, para una persona; "puede": si se puede recuperar aquí; "se_pierde": si de algo no hay ninguna copia}."""
    datos, dice, puede, se_pierde = Path(carpeta) / ".facturas", [], True, False
    for nombre in mal(carpeta):
        como = _de_donde(datos, nombre)[2]
        puede, se_pierde = puede and bool(como), se_pierde or not como or como.startswith("no hay")
        cual = f"el fichero «{nombre}»" if (datos / nombre).exists() else f"falta el fichero «{nombre}»"
        dice.append(f"{que(nombre)[0].upper()}{que(nombre)[1:]} ({cual}): {como or 'no se deja leer nada, y no hay ninguna copia en que esté bien'}.")
    return {"mal": dice, "puede": puede, "se_pierde": se_pierde}


def recuperar(carpeta):
    """Pone bien lo que está mal. Se prepara todo antes de cambiar nada; lo estropeado queda aparte. Devuelve lo hecho, dicho para una persona."""
    datos = Path(carpeta).resolve() / ".facturas"
    with open(datos / "portal.lock", "w") as cerrojo:  # lo que un cliente mande por el portal espera, como al volver a una copia
        privado.tomar(cerrojo)
        rotos = mal(carpeta)
        if not rotos:
            raise copias.NoSePuede("Los datos de esta carpeta se leen bien: no hay nada que recuperar.")
        if not propuesta(carpeta)["puede"]:
            raise copias.NoSePuede(SIN_NADA)
        dice, nuevos = [], {}
        try:
            for nombre in rotos:
                cuando, f, como = _de_donde(datos, nombre)
                nuevos[nombre] = nuevo = datos / f"{nombre}.{secrets.token_hex(4)}.nuevo"
                titulo = f"{que(nombre)[0].upper()}{que(nombre)[1:]}: "
                if nombre == BASE:
                    dice += _contado(titulo, _otra_base(datos / BASE, f, nuevo, _hay(datos / BASE) and _bien(datos / BASE)), cuando, nuevo)
                elif f:
                    crudo, y_ademas = f.read_bytes(), ""
                    if nombre == "portal.json" and (d := json.loads(crudo)).get("enlace"):  # como al volver a una copia: el de entonces puede haberse anulado o cambiado después
                        crudo, y_ademas = json.dumps(d | {"enlace": None}, ensure_ascii=False).encode(), " El enlace que tenía el cliente ya no vale: hazle otro en «Portal del cliente»."
                    privado.escribir(nuevo, crudo, al_disco=True)
                    dice.append(titulo + f"como en la copia del {_cuando(cuando)}. Lo que escribieras después hay que volver a escribirlo.{y_ademas}")
                else:
                    dice.append(titulo + como + ".")
            aparte = privado.carpeta(datos / "estropeado" / datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
            for nombre, nuevo in nuevos.items():
                # el diario de una operación a medias va con su base: al lado de otra, SQLite se lo aplicaría y la rompería
                for f in (nombre, *(nombre + x for x in ("-journal", "-wal", "-shm") if nombre == BASE)):
                    if (datos / f).exists():
                        privado.poner(datos / f, aparte / f)
                if nuevo.exists():
                    privado.poner(nuevo, datos / nombre)
        finally:
            for nuevo in nuevos.values():
                nuevo.unlink(missing_ok=True)
    try:
        copias.hacer(SimpleNamespace(datos=datos), "al recuperar los datos")  # la última copia vuelve a decir cómo están
    except OSError:
        pass  # sin sitio en el disco: los datos ya están bien
    return dice + [f"Lo estropeado no se ha borrado: está en «.facturas/estropeado/{aparte.name}»."]


def _cuantas(base):
    """Con cuántas facturas se queda la base recuperada: es lo que una persona sabe si está bien. «», si no se puede contar."""
    try:
        with closing(sqlite3.connect(f"file:{base}?mode=ro", uri=True)) as db:
            recibidas, emitidas = (db.execute(f"SELECT count(*) FROM {de}").fetchone()[0] for de in ("facturas WHERE estado != 'apartada'", "emitidas"))
    except sqlite3.Error:
        return ""
    return (f" Ahora hay {recibidas or 'ninguna'} factura{'' if recibidas < 2 else 's'} de proveedores y {emitidas or 'ninguna'} emitida{'' if emitidas < 2 else 's'}: mira que sean las que tenías. "
            "Si faltan, los documentos siguen en la carpeta: se vuelven a leer en «Facturas».")


def _contado(titulo, r, cuando, base):
    if not r["de_la_copia"]:
        return [titulo + "se ha podido leer todo; no se ha perdido nada."]
    suyo = [DICHAS[t] for t in r["de_la_copia"] if t in DICHAS]
    dice = [titulo + "puesto lo que se deja leer" + (f" y, de lo demás, lo de la copia del {_cuando(cuando)}." if cuando else "; de lo demás no hay ninguna copia.") + (
        f" Repasa {seguidos(suyo)}: puede faltar {'lo último que hiciste' if cuando else 'algo'}." if suyo else "") + _cuantas(base)]
    if r["faltan"]:
        una = len(r["faltan"]) == 1
        dice.append(f"No se {'puede leer la factura emitida' if una else 'pueden leer las facturas emitidas'} {seguidos(r['faltan'])}: está su registro, pero no "
                    f"{'sale' if una else 'salen'} en «Emitidas» ni en los ingresos. {'Escríbela' if una else 'Escríbelas'} en «Ingresos» de su trimestre y guarda "
                    f"el PDF que diste.")
    if r["sin_registro"]:
        dice.append(f"No se puede leer el registro (VERI*FACTU) de {seguidos(r['sin_registro'])}: la factura vale igual, pero «Emitir» avisará de que la cadena no está entera.")
    if not r["segura"]:  # también si aquí no hay ninguna: puede que se hicieran todas después de la copia
        dice.append(f"Puede faltar alguna factura emitida{' después de la copia' if cuando else ''}. Si las haces en «Emitir», antes de hacer otra mira cuál fue la última "
                    f"que diste: aquí {'es la ' + r['ultima'] if r['ultima'] else 'no hay ninguna'}. Si hiciste más, vuelve a hacerlas iguales y en el mismo orden: la "
                    "siguiente llevaría su número.")
    return dice
