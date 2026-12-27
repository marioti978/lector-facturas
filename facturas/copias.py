"""Copias de los datos de un cliente (lo que hay en `.facturas`, sin las páginas, que se rehacen) y vuelta atrás.

Se hace una sola al día al abrir la pantalla y otra antes de cada cambio grande (importar libros, dar trimestres por presentados, aceptar
una propuesta, quitar un extracto del banco, volver a una copia). Se guardan `GUARDAR`: las últimas y la primera de cada día (`_sobran`).

Volver a una copia deja los datos como estaban, salvo lo que la ley no deja deshacer: las facturas emitidas y sus registros VERI*FACTU,
sus envíos a la AEAT y el rastro de correcciones siguen como están ahora (la base de datos no deja borrarlos ni cambiarlos). Tampoco se
olvida que se le entregaron los datos al cliente. Antes de volver se hace otra copia, así que volver también se puede deshacer."""

import json
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from . import privado

GUARDAR = 20
ID = r"\d{8}-\d{6}-\d{6}"
INTOCABLES = {
    "emitidas",
    "registros",
    "envios",
    "correcciones",
    "spfe",
    "spfe_recibidas",
    "sii",
    "fondos",
    "recibos_campo",
}  # VERI*FACTU y la SPFE: lo emitido y lo enviado no se deshace, ni las provisiones y los suplidos que van en esas facturas, ni los recibos dados a un agricultor
ANTES_DE_VOLVER = "antes de volver a la copia del"  # el motivo de esa copia: es la única que lleva ficheros que el programa quita después
NO_SE_COPIA = {"paginas", "copias"}
VUELTA = "vuelta.json"  # {"version", "eran"}: el número con que quedó todo al volver a una copia, y el que tenía cada fichero en ella (`_con_otra_version`)
PROPIOS = {
    "emision.json",
    "entregas.json",
    "preparado.json",
    VUELTA,
}  # siempre los de ahora: el número de esta instalación (va en cada registro), lo que se ha entregado al cliente, que ya está hecho, y de qué cuentas son los ficheros preparados


class NoSePuede(Exception):
    pass


def _carpeta(b):
    c = b.datos / "copias"
    return privado.carpeta(c, padres=False)


def lista(b):
    """[{id, cuando, motivo}] de la más nueva a la más vieja. La que tiene su ficha cortada o mal escrita sale con «rota» (la carpeta entera
    dejaba de abrirse por una sola copia estropeada: al abrirla se mira cuándo se hizo la última)."""
    sale = []
    for d in sorted(_carpeta(b).iterdir(), reverse=True):
        f = d / "copia.json"
        if not re.fullmatch(ID, d.name) or not f.exists():
            continue
        try:
            x = json.loads(f.read_text())
            datetime.fromisoformat(x["cuando"])
            sale.append({"id": d.name, "cuando": x["cuando"], "motivo": str(x.get("motivo", ""))})
        except (OSError, ValueError, KeyError, TypeError):
            sale.append({"id": d.name, "cuando": f"{_de_cuando(d.name):%Y-%m-%dT%H:%M:%S}", "motivo": "estropeada: no se puede volver a ella", "rota": True})
    return sale


def _de_cuando(ident):
    try:
        return datetime.strptime(ident[:15], "%Y%m%d-%H%M%S")
    except ValueError:  # cifras que no son un día: la más vieja de todas
        return datetime(2000, 1, 1)


def _sobran(hay):
    """Las que se quitan para que queden `GUARDAR`: se quedan la mitad, las últimas, y la primera de cada día (cómo estaban los datos al
    empezarlo) de los días más recientes; si no hay tantos días, más de las últimas. Se quitaban las más viejas sin más, y aceptar veinte
    propuestas en una tarde se llevaba las de todos los días de antes."""
    quedan = {c["id"] for c in hay[:max(1, GUARDAR // 2)]}
    for i in [*{c["id"][:8]: c["id"] for c in hay}.values(), *(c["id"] for c in hay)]:  # de cada día, la que queda es la última que se ve: la primera que se hizo
        if len(quedan) < GUARDAR:
            quedan.add(i)
    return [c["id"] for c in hay if c["id"] not in quedan]


def hacer(b, motivo, sin_quitar=()):
    """Copia lo de ahora. Devuelve su id. `sin_quitar`: las copias que no se quitan aunque sobren (aquella a la que se va a volver)."""
    ahora = datetime.now()
    ident = ahora.strftime("%Y%m%d-%H%M%S-%f")
    destino = _carpeta(b) / ident
    destino.mkdir(mode=0o700)
    try:
        _copiar(b, destino, ahora, motivo)
    except BaseException:  # sin sitio en el disco, por ejemplo: media copia no sirve y ocuparía para siempre
        shutil.rmtree(destino, ignore_errors=True)
        raise
    for vieja in _sobran(lista(b)):  # si otra petición la está borrando a la vez, ya no está: no es un fallo
        if vieja not in sin_quitar:
            shutil.rmtree(_carpeta(b) / vieja, ignore_errors=True)
    for d in _carpeta(b).iterdir():  # lo que quedó a medias por un corte: sin su ficha, que es lo último que se escribe
        if re.fullmatch(ID, d.name) and not (d / "copia.json").exists() and ahora - _de_cuando(d.name) > timedelta(days=1):
            shutil.rmtree(d, ignore_errors=True)
    return ident


def _copiar(b, destino, ahora, motivo):
    from .recuperar import Estropeada

    for f in b.datos.iterdir():
        if f.name in NO_SE_COPIA or f.name.endswith(
            ("-wal", "-shm", "-journal", ".lock", ".nuevo")
        ):
            continue
        if f.name == "facturas.db":  # con la copia de SQLite: coherente aunque la pantalla esté escribiendo (el «Thumbs.db» de Windows no es una base)
            privado.crear_vacio(destino / f.name)  # la copia de SQLite, ya solo para el dueño
            with (
                closing(sqlite3.connect(f)) as origen,
                closing(sqlite3.connect(destino / f.name)) as copia,
            ):
                origen.backup(copia)
                if copia.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":  # otra copia mala no le quita el sitio a una buena, y se dice ya
                    raise Estropeada([f.name])
        elif f.is_file():  # sin copiar los permisos (copy2 hace un chmod por fichero): se crea ya solo para el dueño
            privado.escribir(destino / f.name, f.read_bytes())
    privado.escribir(
        destino / "copia.json",
        json.dumps(
            {
                "cuando": ahora.isoformat(timespec="seconds"),
                "motivo": str(motivo)[:120],
            },
            ensure_ascii=False,
        )
    )
    for f in destino.iterdir():  # lo copiado guarda los permisos de antes o los de la máscara: solo para el dueño
        privado.poner_modo(f, 0o600)


def del_dia(b, ahora=None):
    """Una al día: si la última tiene más de 20 horas (o no hay), hace otra. Devuelve su id o None."""
    ahora = ahora or datetime.now()
    hay = [c for c in lista(b) if not c.get("rota")]
    if hay and ahora - datetime.fromisoformat(hay[0]["cuando"]) < timedelta(hours=20):
        return None
    return hacer(b, "copia del día")


def volver(b, ident):
    """Deja los datos como en la copia `ident` (salvo lo emitido). Devuelve el id de la copia hecha justo antes.

    Entero o nada. Antes de tocar nada se lee la copia y se mira que sus ficheros se entiendan; la copia de «antes de volver» no quita
    aquella a la que se vuelve, aunque sea la más vieja de las que se guardan (se la llevaba por delante, y con ella los datos: los
    ficheros de ahora ya estaban borrados y la carpeta se quedaba sin negocio, sin trimestres presentados y sin lo escrito a mano); los
    ficheros de la copia se escriben antes de quitar los que sobran, y si algo falla a medias todo queda como estaba."""
    if (
        not re.fullmatch(ID, str(ident))
        or not (_carpeta(b) / ident / "copia.json").exists()
    ):
        raise NoSePuede("Esa copia no existe.")
    origen = _carpeta(b) / ident
    try:
        cuando = datetime.fromisoformat(json.loads((origen / "copia.json").read_text())["cuando"])
        suyos = {
            f.name: f.read_bytes()
            for f in origen.iterdir()
            if f.is_file() and f.name != "copia.json" and f.suffix != ".db" and f.name not in PROPIOS
        }
        for nombre, crudo in suyos.items():
            if nombre.endswith(".json"):
                json.loads(crudo)
    except (OSError, ValueError, KeyError, TypeError):
        raise NoSePuede("Esa copia está estropeada (alguno de sus ficheros no se puede leer): no se vuelve a ella. Elige otra.") from None
    with open(b.datos / "portal.lock", "w") as cerrojo, b.turno():  # lo que un cliente mande mientras tanto por el portal espera: su apunte se perdía. Y lo que otra pantalla guarde sola
        privado.tomar(cerrojo)
        antes = hacer(b, f"{ANTES_DE_VOLVER} {cuando:%d/%m/%Y %H:%M}", sin_quitar={ident})
        _el_enlace_de_ahora(b, suyos)
        vuelta = _con_otra_version(b, suyos)
        _poner(b, origen / "facturas.db", suyos)
        privado.sustituir(b.datos / VUELTA, vuelta)
    from .agrarios import al_volver

    al_volver(b)  # los recibos hechos después de esa copia siguen hechos: sus compras vuelven a su sitio
    return antes


def _con_otra_version(b, suyos):
    """Lo que se escribe en la pantalla (la hoja de cada año, los bienes…) se guarda si nadie lo ha cambiado desde que se abrió, y eso lo dice su número de versión. Con el de
    la copia, una ventana que seguía abierta con lo de antes podía tener el mismo: guardaba encima sin avisar y se perdía lo de la copia. Lo que vuelve lleva uno que no ha
    tenido nadie, y lo que entonces no estaba empieza desde ahí cuando se escriba (`VUELTA`, que mira `Bandeja._escribir`). Cambia `suyos` y da lo que va en `VUELTA`."""
    def version(crudo):
        try:
            d = json.loads(crudo)
        except ValueError:
            return 0
        return d["version"] if isinstance(d, dict) and type(d.get("version")) is int else 0
    ultima = max([version(f.read_bytes()) for f in b.datos.glob("*.json")] + [version(x) for n, x in suyos.items() if n.endswith(".json")], default=0) + 1
    eran = {n: v for n, x in suyos.items() if n.endswith(".json") and (v := version(x))}
    for nombre in eran:
        suyos[nombre] = _con_version(suyos[nombre], ultima)
    return json.dumps({"version": ultima, "eran": eran})


def _con_version(crudo, n):
    return json.dumps(json.loads(crudo) | {"version": n}, ensure_ascii=False).encode()


def como_en_la_copia(datos):
    """{nombre: lo que lleva} de los ficheros que siguen como volvieron de la copia, con el número de versión que tenían en ella: para saber si los datos son los mismos (`conservar.huella`)."""
    try:
        x = json.loads((datos / VUELTA).read_text())
        crudos = {n: (datos / n).read_bytes() for n in x["eran"] if (datos / n).exists()}
        return {n: _con_version(c, x["eran"][n]) for n, c in crudos.items() if json.loads(c).get("version") == x["version"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _poner(b, vieja, suyos):
    if not vieja.exists():
        _poner_ficheros(b, suyos)
        return
    # la base: tabla por tabla, menos lo intocable; los ficheros, dentro de la misma operación: si no se pueden poner, la base no cambia
    with b._db() as db:
        db.execute("ATTACH DATABASE ? AS copia", (str(vieja),))
        try:
            db.execute("BEGIN IMMEDIATE")
            tablas = {
                n
                for (n,) in db.execute(
                    "SELECT name FROM copia.sqlite_master WHERE type = 'table'"
                )
            }
            for (t,) in db.execute(
                "SELECT name FROM main.sqlite_master WHERE type = 'table'"
            ).fetchall():
                if t in INTOCABLES or t.startswith("sqlite_"):
                    continue
                db.execute(f'DELETE FROM main."{t}"')
                if t in tablas:
                    columnas = [
                        c[1] for c in db.execute(f'PRAGMA copia.table_info("{t}")')
                    ]
                    actuales = {
                        c[1] for c in db.execute(f'PRAGMA main.table_info("{t}")')
                    }
                    comunes = ", ".join(f'"{c}"' for c in columnas if c in actuales)
                    db.execute(
                        f'INSERT INTO main."{t}" ({comunes}) SELECT {comunes} FROM copia."{t}"'
                    )
            deshacer = _poner_ficheros(b, suyos)
            try:
                db.execute("COMMIT")
            except BaseException:
                deshacer()
                raise
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.execute("DETACH DATABASE copia")


def _el_enlace_de_ahora(b, suyos):
    """El enlace del portal del cliente es siempre el de ahora, como el número de la instalación: volver a una copia no hace que valga
    otra vez un enlace anulado o cambiado después (el que lo tuviera volvía a entrar y a subir ficheros). Las peticiones y lo subido
    sí vuelven a ser los de la copia. Cambia `suyos` (lo que se va a poner)."""
    vivo, enlace = b.datos / "portal.json", None
    try:
        enlace = json.loads(vivo.read_text()).get("enlace") if vivo.exists() else None
    except (OSError, ValueError, AttributeError):
        pass  # un portal.json roto no tiene enlace que valga
    if "portal.json" in suyos:
        d = json.loads(suyos["portal.json"])
        if not isinstance(d, dict):
            d = {"peticiones": [], "subidas": []}
        suyos["portal.json"] = json.dumps({**d, "enlace": enlace}, ensure_ascii=False).encode()
    elif enlace:
        suyos["portal.json"] = json.dumps({"enlace": enlace, "peticiones": [], "subidas": []}, ensure_ascii=False).encode()


def _poner_ficheros(b, suyos):
    """Los ficheros de la copia sustituyen a los de ahora, cada uno entero o nada, y después se quitan los `.json` que entonces no
    estaban. Si falla a medias, deja los de ahora como estaban y da el fallo. Devuelve cómo deshacerlo (por si falla lo de después)."""
    de_ahora = {
        f.name: f.read_bytes()
        for f in b.datos.iterdir()
        if f.is_file() and f.name not in PROPIOS and (f.name in suyos or f.suffix == ".json")
    }

    def deshacer():
        for nombre in suyos:
            if nombre not in de_ahora:
                (b.datos / nombre).unlink(missing_ok=True)
        for nombre, crudo in de_ahora.items():
            privado.sustituir(b.datos / nombre, crudo)

    try:
        for nombre, crudo in suyos.items():
            privado.sustituir(b.datos / nombre, crudo)
        for nombre in de_ahora:
            if nombre.endswith(".json") and nombre not in suyos:
                (b.datos / nombre).unlink(missing_ok=True)
    except BaseException:
        deshacer()
        raise
    return deshacer
