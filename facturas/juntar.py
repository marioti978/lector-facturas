"""Junta varias carpetas (por ejemplo, una por trimestre) en una nueva, para tener el año entero en un sitio.

  python -m facturas juntar <carpeta nueva> <carpeta> <carpeta> …

Las de origen no se tocan. Una misma factura (mismo contenido) en dos carpetas queda una vez, con lo decidido por una persona antes que lo
que pasó solo; si son dos copias distintas de la misma (dos escaneos) y las dos están aprobadas, pasan las dos y se avisa. La que en una vino
del libro de otro programa, sin su documento (`del_libro`), y en otra lo tiene, queda una vez y con él. Lo que está sin leer pasa sin leer. Lo
escrito a mano se junta; si dos carpetas dicen cosas distintas de lo mismo, vale la primera y se avisa. Las facturas emitidas no se juntan si
vienen de más de una carpeta: cada una lleva su propia cadena VERI*FACTU, que no se puede rehacer. Los presupuestos y el almacén salen de una
sola carpeta; las provisiones de fondos, los suplidos y los recibos de compra a agricultores, de todas; y lo que no pasa (el portal del cliente,
las propuestas del agente, lo demás que haya en la carpeta) se dice."""

import hashlib
import json
import re
import shutil
import sqlite3
from contextlib import closing
from itertools import combinations
from pathlib import Path

from . import del_libro, electronica, privado, recuperar
from .bandeja import FORMATOS, Bandeja, _repetida, donde_esta
from .emitir import Emision
from .formato import FORMATO
from .importes import solo_codigo, solo_codigo_nif
from .version import ORDEN

DECIDIDAS = ("aprobada", "apartada")
EMITIDAS = ("emitidas", "registros", "correcciones", "envios", "spfe", "cobros")
# Tablas que salen de una sola carpeta: cada una lleva su numeración o su cuenta de existencias
DE_UNA = ((("presupuestos", "recurrentes", "recurrentes_emitidas"), "presupuestos o facturas que se repiten"),
          (("almacen_articulos", "almacen_movimientos"), "un almacén"))
APUNTADAS = ("sii", "spfe_recibidas")  # lo mandado al SII y lo recibido por la SPFE: cada apunte es de su factura, y van por orden
# Lo escrito a mano de cada año. En las listas se suman las líneas; lo demás es de una vez: vale lo de la primera carpeta que lo tenga
LISTAS = {"ajustes": "Los asientos de ajuste"}
ENTERAS = {"apertura": "La apertura de la contabilidad", "memoria_final": "La memoria de las cuentas", "participes": "La lista de quienes forman la comunidad",
           "aplicacion": "El reparto del resultado"}
# lo que solo vale con otra parte y pasa con ella: el borrador del que salió la memoria, para saber qué ha cambiado desde entonces, y los gastos e ingresos del año anterior,
# que vienen del mismo balance que la apertura
CON_ELLA = {"memoria_final": "memoria_borrador", "apertura": "pyg_anterior"}
CASILLAS = {"modulos": "«Módulos»", "renta": "«Renta»", "caja": "«Cobros y pagos»", "deposito": "el depósito de las cuentas"}


class NoSePuede(Exception):
    """El mensaje es para quien junta."""


def _lee(carpeta, nombre, falta):
    f = Path(carpeta) / ".facturas" / nombre
    return json.loads(f.read_text()) if f.exists() else falta


def _abrir(o):
    db = sqlite3.connect((Path(o).resolve() / ".facturas/facturas.db").as_uri() + "?mode=ro", uri=True)  # las de origen, solo para leer
    db.row_factory = sqlite3.Row
    return closing(db)


def _filas(db, tabla):
    try:
        return [dict(r) for r in db.execute(f"SELECT * FROM {tabla}")]
    except sqlite3.OperationalError:  # esa carpeta no ha usado esa parte del programa
        return []


def _hay(v):
    """Si hay algo escrito: ni en blanco ni un grupo de casillas en blanco."""
    if isinstance(v, (dict, list)):
        return any(map(_hay, v.values() if isinstance(v, dict) else v))
    return v is not None and str(v).strip() != ""


def _entre(cosas):
    return cosas[0] if len(cosas) == 1 else ", ".join(cosas[:-1]) + " y " + cosas[-1]


def juntar(destino, origenes):
    """Devuelve el informe: {facturas, repetidas, renombradas, sin_leer, movimientos, avisos}. Si algo falla a medias no queda una carpeta
    a medio hacer: estaba vacía o no existía, así que todo lo que hay en ella es de aquí, y se quita."""
    destino, origenes = Path(destino).resolve(), list(dict.fromkeys(Path(o).resolve() for o in origenes))
    con_emitidas = _comprobar(destino, origenes)
    existia = destino.exists()
    try:
        return _juntar(destino, origenes, con_emitidas)
    except BaseException:
        for x in destino.iterdir() if destino.exists() else ():
            shutil.rmtree(x) if x.is_dir() and not x.is_symlink() else x.unlink()
        if not existia and destino.exists():
            destino.rmdir()
        raise


def _comprobar(destino, origenes):
    """Si se pueden juntar, antes de escribir nada. Devuelve la carpeta que tiene facturas emitidas, si la hay."""
    if len(origenes) < 2:
        raise NoSePuede("Hacen falta al menos dos carpetas que juntar.")
    for o in origenes:
        if not (o / ".facturas" / "facturas.db").exists():
            raise NoSePuede(f"{o} no es una carpeta del programa.")
        if o == destino:
            raise NoSePuede("La carpeta nueva no puede ser una de las que se juntan.")
        if rotos := recuperar.mal(o):
            raise NoSePuede(f"Los datos de «{o.name}» están estropeados: {recuperar.Estropeada(rotos).corto}. Recupéralos antes ({ORDEN} recuperar {o}).")
    if destino.exists() and (not destino.is_dir() or any(destino.iterdir())):
        raise NoSePuede(f"{destino} ya existe y no está vacía: elige una carpeta nueva.")
    con_emitidas = []
    for o in origenes:
        with _abrir(o) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] > FORMATO:
                raise NoSePuede(f"{o.name} es de una versión más nueva del programa: actualízalo antes de juntar.")
            if _filas(db, "registros"):
                con_emitidas.append(o)
    if len({solo_codigo_nif(_lee(o, "negocio.json", {}).get("nif", "")) for o in origenes} - {""}) > 1:
        raise NoSePuede("Las carpetas son de negocios distintos (otro NIF): no se juntan.")
    if len(con_emitidas) > 1:
        raise NoSePuede("Hay facturas emitidas en más de una carpeta: cada una tiene su cadena VERI*FACTU y no se pueden juntar.")
    return con_emitidas[0] if con_emitidas else None


def _juntar(destino, origenes, con_emitidas):
    destino.mkdir(mode=0o700, parents=True, exist_ok=True)
    nueva = Bandeja(destino)
    informe = {"facturas": 0, "repetidas": 0, "renombradas": [], "sin_leer": 0, "movimientos": 0, "avisos": []}
    avisos = informe["avisos"]
    quien = {o: n for o in origenes if (n := _lee(o, "negocio.json", None)) and _hay(n)}
    if quien:
        nueva.negocio = max(quien.values(), key=lambda n: bool(solo_codigo_nif(n.get("nif", ""))))
    sin_nif = [f"«{o.name}»" for o in origenes if not solo_codigo_nif(quien.get(o, {}).get("nif", ""))]
    if sin_nif:
        avisos.append(f"{_entre(sin_nif)} no {'dicen' if len(sin_nif) > 1 else 'dice'} de quién {'son' if len(sin_nif) > 1 else 'es'} (sin NIF): "
                      "mira que todas las carpetas sean del mismo negocio" + ("." if quien else ", y ponle el nombre y el NIF a la nueva en «Inicio», en «El negocio»."))

    nombres, ids, son = _facturas(nueva, origenes, informe)
    _banco(nueva, origenes, informe)
    _a_mano(nueva, origenes, avisos)
    if son:
        _con_su_id(nueva, son)
    _tablas(nueva, origenes, con_emitidas, nombres, avisos)
    _lo_que_no_pasa(origenes, avisos)
    nueva.repasar()
    informe["sin_leer"] = sum(1 for _ in nueva.nuevas())
    _aprobadas_dos_veces(nueva, ids, avisos)
    return informe


def _facturas(nueva, origenes, informe):
    """1. Las facturas recibidas: el documento y su fila; y los documentos sin leer, que llegan sin leer. Devuelve
    ({(carpeta, fichero): su nombre en la nueva}, {id de factura: carpeta de la que sale}, {id de la que ya no está: el de la misma, que vino de un libro})."""
    filas, de, nombres, ocupados, avisos, con_papel, sin_papel = {}, {}, {}, set(), informe["avisos"], set(), set()
    troncos = {}  # {(carpeta, nombre sin extensión): el nuevo}: «luz.pdf» se queda con su «luz.xml» si hay que cambiarles el nombre

    def pasar(o, fichero, esta=None):
        """El documento (`esta`: dónde, si no es donde se llama así), a la carpeta nueva. Con otro nombre si ya hay otro que se llama igual (en Windows, «Luz.pdf» y «luz.pdf»)."""
        if (o, fichero) in nombres:  # un fichero puede traer varias facturas: se copia una vez
            return nombres[o, fichero]
        p, n = Path(fichero), 1
        nombre = troncos.get((o, p.stem), p.stem) + p.suffix
        while nombre.lower() in ocupados:
            nombre, n = f"{p.stem} ({n + 1}){p.suffix}", n + 1
        if nombre != fichero:
            informe["renombradas"].append(f"{fichero} → {nombre}")
        troncos.setdefault((o, p.stem), Path(nombre).stem)
        ocupados.add(nombre.lower())
        nombres[o, fichero] = nombre
        if (esta := esta or o / fichero).exists():
            _copiar(esta, nueva.carpeta / nombre)
        else:
            avisos.append(f"Falta el documento {fichero} en {o.name}: la factura se junta sin él.")
        return nombre

    for o in origenes:
        with _abrir(o) as db:
            suyas = _filas(db, "facturas")
            papel = del_libro.papeles(db)  # el documento de las que vinieron de un libro, que tiene otro id
            sin_el = {i for i, _ in del_libro.sin_papel(db)}
        se_llaman = {papel.get(r["id"], r["id"]): r["fichero"] for r in suyas}
        con_papel |= set(papel.values())
        for r in suyas:
            ya = filas.get(r["id"])
            if ya and r["id"] in papel and r["id"] in sin_papel:  # de un libro, y su documento solo está en esta carpeta
                ya = filas.pop(r["id"])
                informe["repetidas"] += 1
                sin_papel.discard(r["id"])
            elif ya:
                informe["repetidas"] += 1
                nombres.setdefault((o, r["fichero"]), ya["fichero"])
                if r["estado"] in DECIDIDAS and (ya["estado"] not in DECIDIDAS or (r["decidida"] or "") > (ya["decidida"] or "")):
                    filas[r["id"]] = {**r, "fichero": ya["fichero"]}
                continue
            esta = papel.get(r["id"], r["id"])
            filas[r["id"]] = {**r, "fichero": r["fichero"] if r["id"] in sin_el else pasar(o, r["fichero"], donde_esta(o, esta, se_llaman))}
            de[r["id"]] = o
        sin_papel |= sin_el & set(filas)
    vistos = set(filas) | con_papel
    son = _con_el_mismo_papel(filas, de) | _con_su_papel(filas, de, sin_papel)
    informe["repetidas"] += len(son)
    for o in origenes:
        for f in sorted(o.iterdir()):
            if f.is_file() and not f.name.startswith(".") and f.suffix.lower() in FORMATOS | electronica.FORMATOS:
                i = hashlib.sha256(f.read_bytes()).hexdigest()[:24]  # como `Bandeja._sin_leer`
                if i not in vistos:
                    vistos.add(i)
                    pasar(o, f.name)
    with nueva._db() as db:
        db.execute("BEGIN")
        for r in filas.values():
            _meter(db, "facturas", r)
        db.execute("COMMIT")
    informe["facturas"] = len(filas)
    return nombres, de, son


def _con_el_mismo_papel(filas, de):
    """La que en una carpeta vino de un libro y ya tiene su documento, y en otra se leyó de ese mismo documento (lo dice su id): queda la del libro. {id de la otra: el de la del libro}."""
    suyos, son = {papel: i for i, r in filas.items() if (papel := json.loads(r["lectura"]).get("papel"))}, {}
    for papel, i in suyos.items():
        if papel in filas and papel != i and filas[papel]["estado"] != "apartada":
            son[papel] = i
            del filas[papel], de[papel]
    return son


def _con_su_papel(filas, de, sin_papel):
    """La que en una carpeta vino de un libro, sin su documento, y en otra se leyó de él, es una sola: la del libro, con ese documento, como cuando llega
    después a la misma carpeta. Da {id de la otra: el de la del libro}."""
    esperan = {i: json.loads(filas[i]["datos"]) for i in sin_papel if i in filas and filas[i]["estado"] == "aprobada"}
    son = {}
    for i, r in list(filas.items()):
        if i in sin_papel or r["estado"] == "apartada" or not (d := json.loads(r["datos"] or "{}")).get("total"):
            continue
        if not (suya := del_libro.la_misma(d, [(j, x) for j, x in esperan.items() if de[j] != de[i]])):
            continue
        x, leida = filas[suya], json.loads(r["lectura"])
        filas[suya] = {**x, "fichero": r["fichero"], "texto": r["texto"], "lectura": json.dumps(del_libro.con_su_papel(json.loads(x["lectura"]), leida.get("papel") or i, leida)),
                       "coste": (x["coste"] or 0) + (r["coste"] or 0)}
        son[i] = suya
        del filas[i], de[i], esperan[suya]
    return son


def _con_su_id(nueva, son):
    """Lo que nombra a una factura que ahora es la del libro (lo presentado, lo dicho de las que llegaron tarde y lo decidido en el banco), con el `id` de esa."""
    def cambia(texto):
        return re.sub(r"[0-9a-f]{24}", lambda m: son.get(m[0], m[0]), texto)

    for f in nueva.datos.glob("*.json"):
        if (nuevo := cambia(antes := f.read_text(encoding="utf-8"))) != antes:
            privado.escribir(f, nuevo.encode())
    with nueva._db() as db:
        db.execute("BEGIN")
        for r in db.execute("SELECT id, decision FROM movimientos WHERE decision IS NOT NULL").fetchall():
            if (nueva_decision := cambia(r["decision"])) != r["decision"]:
                db.execute("UPDATE movimientos SET decision = ? WHERE id = ?", (nueva_decision, r["id"]))
        for viejo, suyo in son.items():
            if db.execute("DELETE FROM aparte WHERE que = ?", (viejo,)).rowcount:
                db.execute("INSERT OR IGNORE INTO aparte VALUES (?)", (suyo,))
        db.execute("COMMIT")


def _meter(db, tabla, r):
    return db.execute(f"INSERT INTO {tabla} ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", list(r.values())).lastrowid


def _banco(nueva, origenes, informe):
    """2. El banco: un mismo movimiento puede estar en los extractos de dos carpetas, y queda una vez, con lo decidido. Es el mismo si es
    de la misma cuenta, del mismo día y del mismo importe (dos iguales el mismo día son dos), aunque el texto cambie: el banco no lo
    escribe igual en un Excel que en la Norma 43. Si no se sabe de qué cuenta es, además tiene que decir lo mismo."""
    from .banco import Banco

    def sabida(cuenta):
        return bool(cuenta) and not cuenta.startswith("otra cuenta")

    Banco(nueva)
    estan = {}  # {(fecha, céntimos): [los de las carpetas anteriores]}
    with nueva._db() as db:
        db.execute("BEGIN")
        for o in origenes:
            with _abrir(o) as viejo:
                movimientos, extractos = _filas(viejo, "movimientos"), {}
                for e in _filas(viejo, "extractos"):
                    extractos[e["id"]] = _meter(db, "extractos", {k: v for k, v in e.items() if k != "id"})
                tambien, aparte = _filas(viejo, "tambien"), _filas(viejo, "aparte")
            libres, son = {k: list(v) for k, v in estan.items()}, {}
            for mismo_texto in (True, False):  # primero los que dicen lo mismo: si hay dos del mismo día y del mismo importe, cada uno con el suyo
                for m in movimientos:
                    if m["id"] in son:
                        continue
                    quedan = libres.get((m["fecha"], round(m["importe"] * 100)), [])
                    ya = next((x for x in quedan if x["cuenta"] == m["cuenta"] and (x["texto"] == m["texto"] if mismo_texto else sabida(m["cuenta"]))), None)
                    if ya:
                        quedan.remove(ya)
                        son[m["id"]] = ya
            dudosos, nuevos = 0, []
            for m in movimientos:
                k, ya = (m["fecha"], round(m["importe"] * 100)), son.get(m["id"])
                if ya is None:
                    dudosos += any(not (sabida(x["cuenta"]) and sabida(m["cuenta"])) for x in libres.get(k, ()))
                    ya = {"cuenta": m["cuenta"], "texto": m["texto"], "decision": m["decision"]}
                    ya["id"] = _meter(db, "movimientos", {**{c: v for c, v in m.items() if c != "id"}, "extracto": extractos.get(m["extracto"])})
                    nuevos.append((k, ya))
                    son[m["id"]] = ya
                    informe["movimientos"] += 1
                    continue
                if m["decision"] and not ya["decision"]:
                    ya["decision"] = m["decision"]
                    db.execute("UPDATE movimientos SET decision = ? WHERE id = ?", (m["decision"], ya["id"]))
                if m["extracto"] in extractos:  # el extracto de esta carpeta también lo traía: si se quita el otro, el movimiento se queda
                    _meter(db, "tambien", {"movimiento": ya["id"], "extracto": extractos[m["extracto"]]})
            for x in tambien:
                if x["movimiento"] in son and x["extracto"] in extractos:
                    _meter(db, "tambien", {"movimiento": son[x["movimiento"]]["id"], "extracto": extractos[x["extracto"]]})
            for a in aparte:
                db.execute("INSERT OR IGNORE INTO aparte VALUES (?)", (a["que"],))
            for k, x in nuevos:
                estan.setdefault(k, []).append(x)
            if dudosos:
                informe["avisos"].append(
                    (f"{dudosos} movimientos del banco de {o.name} coinciden" if dudosos > 1 else f"Un movimiento del banco de {o.name} coincide")
                    + " en día e importe con otros de otra carpeta, y sus extractos no dicen de qué cuenta son: mira en «Banco» que no estén dos veces.")
        db.execute("COMMIT")


def _a_mano(nueva, origenes, avisos):
    """3. Lo escrito a mano."""
    for año in sorted({f.name[8:12] for o in origenes for f in (o / ".facturas").glob("apuntes-*.json")}):
        nueva.guardar_hoja(int(año), _hoja(año, [(o, h) for o in origenes if (h := _lee(o, f"apuntes-{año}.json", None))], avisos))
    for fichero, que in (("cierres.json", "El {}T de {} está"), ("meses-303.json", "El 303 del mes {} de {} está")):
        presentado = {}
        for o in origenes:
            for año, periodos in _lee(o, fichero, {}).items():
                for t, c in periodos.items():
                    if presentado.setdefault(año, {}).setdefault(t, c) != c:
                        avisos.append(que.format(t, año) + " marcado como presentado en más de una carpeta, con cifras distintas: vale el de la primera.")
        if presentado:
            nueva._escribir(fichero, presentado)
    otros = {}  # el 190, el 347, el 369…: solo es la marca
    for o in origenes:
        for año, x in _lee(o, "otros-presentados.json", {}).items():
            otros[año] = {**x, **otros.get(año, {})}
    if otros:
        nueva._escribir("otros-presentados.json", otros)
    bienes = []
    for o in origenes:
        for x in _lee(o, "bienes.json", {"lista": []})["lista"]:
            ya = next((y for y in bienes if (y.get("id") and y.get("id") == x.get("id"))
                       or (y["nombre"], y["fecha"], y["valor"]) == (x["nombre"], x["fecha"], x["valor"])), None)
            if ya is None:
                bienes.append(x)
            elif {k: v for k, v in ya.items() if k != "id" and _hay(v)} != {k: v for k, v in x.items() if k != "id" and _hay(v)}:
                avisos.append(f"El bien «{x['nombre']}» no está igual en {o.name} (la baja, lo ya amortizado…): vale el de la primera carpeta.")
    if bienes:
        nueva.bienes = {"version": 0, "lista": bienes}
    terceros = {"version": 0, "provincias": {}, "declarante": {}, "locales": {}}
    for o in origenes:
        for parte, suyo in _lee(o, "terceros.json", {}).items():
            if isinstance(suyo, dict) and parte != "tocado":
                antes = {k: v for k, v in terceros.get(parte, {}).items() if _hay(v)}
                if parte == "perceptores":  # lo de cada uno va por años: los de una carpeta y los de la otra
                    antes = {nif: {**suyo.get(nif, {}), **años} for nif, años in antes.items()}
                terceros[parte] = {**suyo, **antes}
    nueva.terceros = terceros
    numeros = {}  # subcuentas de proveedores y clientes: las de la primera carpeta; los nuevos de las demás, a continuación
    for o in origenes:
        for nif, n in sorted(_lee(o, "subcuentas.json", {}).get("terceros", {}).items(), key=lambda x: x[1]):
            if nif not in numeros:
                numeros[nif] = n if n not in numeros.values() else max(numeros.values()) + 1
    if numeros:
        nueva.subcuentas = {"terceros": numeros}
    tesoreria = max((_lee(o, "tesoreria.json", {}) for o in origenes), key=lambda t: t.get("fecha", ""))
    if tesoreria:
        nueva.tesoreria = tesoreria


def _hoja(año, suyas, avisos):
    """La hoja de un año con lo de todas: `suyas`, [(carpeta, hoja)]. Lo que no se conozca pasa también, entero."""
    hoja = {"version": max(h.get("version") or 0 for _, h in suyas), "ingresos": {}, "otros": {}, "tratos": {}, "datos": {}}
    for o, h in suyas:
        for lista, nombre in (("ingresos", "Ingresos"), ("otros", "Gastos sin factura")):
            for t, filas in h.get(lista, {}).items():
                ya = hoja[lista].setdefault(t, [])
                nuevas = [f for f in filas if f not in ya]
                if ya and nuevas:
                    avisos.append(f"«{nombre}» del {t}T de {año} está escrito en más de una carpeta: se han juntado las líneas; mira que no haya alguna dos veces.")
                ya += nuevas
        for parte in ("tratos", "datos"):
            for k, v in h.get(parte, {}).items():
                if k in hoja[parte] and _hay(hoja[parte][k]):
                    if hoja[parte][k] != v and _hay(v):
                        avisos.append(f"{'El tipo de gasto de ' + k if parte == 'tratos' else 'El dato «' + k + '»'} de {año} es distinto en "
                                      f"{o.name}: vale el de la primera carpeta.")
                else:
                    hoja[parte][k] = v
        for parte, v in h.items():
            if parte in ("version", "ingresos", "otros", "tratos", "datos", *CON_ELLA.values(), "heredada", "tocado") or not _hay(v):
                continue
            if not _hay(hoja.get(parte)):
                hoja[parte] = v
                if (suya := CON_ELLA.get(parte)) in h:
                    hoja[suya] = h[suya]
            elif parte in LISTAS:
                sin_id = [{k: x for k, x in f.items() if k != "id"} for f in hoja[parte]]
                if nuevas := [f for f in v if {k: x for k, x in f.items() if k != "id"} not in sin_id]:
                    hoja[parte] = [*hoja[parte], *nuevas]
                    avisos.append(f"{LISTAS[parte]} de {año} están escritos en más de una carpeta: se han juntado; mira que no haya alguno dos veces.")
            elif isinstance(v, dict) and isinstance(hoja[parte], dict) and parte not in ENTERAS:
                hoja[parte], distintas = _casillas(hoja[parte], v)
                if distintas:
                    avisos.append(f"Lo escrito en {CASILLAS.get(parte, parte)} de {año} no es igual en {o.name} "
                                  f"({len(distintas)} {'casilla' if len(distintas) == 1 else 'casillas'}): vale lo de la primera carpeta.")
            elif hoja[parte] != v:
                avisos.append(f"{ENTERAS.get(parte, parte)} de {año} no es igual en {o.name}: vale lo de la primera carpeta.")
    return hoja


def _casillas(de_antes, otras):
    """(las casillas de las dos, valiendo las primeras; las que no dicen lo mismo). También las que van en grupos (las unidades de módulos)."""
    juntas, distintas = dict(de_antes), []
    for k, v in otras.items():
        if not _hay(juntas.get(k)):
            juntas[k] = v
        elif isinstance(v, dict) and isinstance(juntas[k], dict):
            juntas[k], mas = _casillas(juntas[k], v)
            distintas += mas
        elif _hay(v) and juntas[k] != v:
            distintas.append(k)
    return juntas, distintas


def _tablas(nueva, origenes, con_emitidas, nombres, avisos):
    """4. Las facturas emitidas, de su carpeta y tal cual, para que la cadena siga intacta; los presupuestos y el almacén, también de una
    sola; y lo mandado al SII y lo recibido por la SPFE, de todas."""
    llevar = [(con_emitidas, EMITIDAS)] if con_emitidas else []
    for tablas, que in DE_UNA:
        tienen = []
        for o in origenes:
            with _abrir(o) as db:
                if any(_filas(db, t) for t in tablas):
                    tienen.append(o)
        if tienen:
            de = con_emitidas if con_emitidas in tienen else tienen[0]  # lo ya facturado de un presupuesto está en la que emite
            llevar.append((de, tablas))
            if len(tienen) > 1:
                avisos.append(f"Hay {que} en más de una carpeta y no se pueden juntar: pasa lo de {de.name}; lo de "
                              f"{_entre([o.name for o in tienen if o != de])}, no.")
    if con_emitidas:
        Emision(nueva)
    with nueva._db() as db:
        db.execute("BEGIN")
        for o, tablas in llevar:
            with _abrir(o) as viejo:
                for t in tablas:
                    filas = _filas(viejo, t)
                    _crear(db, viejo, t)
                    for r in filas:
                        _meter(db, t, r)
        for t in APUNTADAS:
            filas = []
            for k, o in enumerate(origenes):
                with _abrir(o) as viejo:
                    _crear(db, viejo, t)
                    filas += [(r["cuando"] or "", k, r["n"], {**r, "fichero": nombres.get((o, r["fichero"]), r["fichero"])} if r.get("fichero") else r)
                              for r in _filas(viejo, t)]
            for *_, r in sorted(filas, key=lambda x: x[:3]):
                _meter(db, t, {c: v for c, v in r.items() if c != "n"})
        for o in origenes:  # cada provisión y cada suplido lleva su clave, que es con la que va en su factura: la que ya está es la misma
            with _abrir(o) as viejo:
                _crear(db, viejo, "fondos")
                for r in _filas(viejo, "fondos"):
                    if not db.execute("SELECT 1 FROM fondos WHERE id = ?", (r["id"],)).fetchone():
                        _meter(db, "fondos", r)
        _recibos(db, origenes, nombres, avisos)
        db.execute("COMMIT")
    if con_emitidas:
        privado.escribir(nueva.datos / "emision.json", (con_emitidas / ".facturas/emision.json").read_bytes())
        if Emision(nueva).comprobar_cadena():
            raise NoSePuede("La cadena de facturas emitidas no ha quedado igual al copiarla: no se ha hecho la carpeta nueva.")
    elif ajustes := next((a for o in origenes if _hay((a := _lee(o, "emision.json", {})).get("direccion"))), None):
        nueva._escribir("emision.json", {k: v for k, v in ajustes.items() if k != "instalacion"})  # la dirección y lo demás; el número de instalación, propio


def _recibos(db, origenes, nombres, avisos):
    """Los recibos de compra a agricultores: su compra ya ha pasado con las demás facturas. Si dos carpetas han dado el mismo número a dos recibos,
    en la lista queda el primero; el siguiente sigue desde el más alto de las dos."""
    de, iguales = {}, []
    for o in origenes:
        with _abrir(o) as viejo:
            _crear(db, viejo, "recibos_campo")
            for r in _filas(viejo, "recibos_campo"):
                if r["numserie"] not in de:
                    de[r["numserie"]] = (o, r["factura"])
                    _meter(db, "recibos_campo", {**r, "fichero": nombres.get((o, r["fichero"]), r["fichero"])})
                elif de[r["numserie"]][1] != r["factura"]:
                    iguales.append(f"{r['numserie']} (de {de[r['numserie']][0].name} y de {o.name})")
    if iguales:
        avisos.append(f"Hay recibos de compra a agricultores distintos con el mismo número: {_entre(iguales)}. Pasan las dos compras, y en la lista de «Emitir» queda "
                      "solo el primero de cada número.")


def _crear(db, viejo, tabla):
    """La tabla (si aquí no está) con lo que la protege (la que no se cambia ni se borra), como está en la otra carpeta."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (tabla,)).fetchone():
        for (sql,) in viejo.execute("SELECT sql FROM sqlite_master WHERE tbl_name = ? AND sql IS NOT NULL ORDER BY type != 'table'", (tabla,)).fetchall():
            db.execute(sql)


def _lo_que_no_pasa(origenes, avisos):
    for o in origenes:
        portal = _lee(o, "portal.json", {})
        if portal.get("enlace") or portal.get("peticiones"):
            avisos.append(f"El portal del cliente de {o.name} (su enlace y lo pedido) no pasa a la carpeta nueva: hazle un enlace nuevo.")
        with _abrir(o) as db:
            n = sum(r["estado"] == "pendiente" for r in _filas(db, "propuestas"))
        if n:
            avisos.append(f"{o.name} tiene {n} {'propuestas' if n > 1 else 'propuesta'} del agente sin decidir: no {'pasan' if n > 1 else 'pasa'}.")
        otras = sorted(f"«{x.name}»" for x in o.iterdir()
                       if not x.name.startswith(".") and x.name != "trimestres" and (x.is_dir() or x.suffix.lower() not in FORMATOS | electronica.FORMATOS))
        if otras:
            avisos.append(f"En {o.name} hay además {_entre(otras[:8] + (['más'] if len(otras) > 8 else []))}: no se {'copian' if len(otras) > 1 else 'copia'}.")
    if any((o / "trimestres").is_dir() for o in origenes):
        avisos.append("Los Excel y los ficheros de «trimestres» no pasan: se vuelven a hacer al preparar cada trimestre y el año.")


def _aprobadas_dos_veces(nueva, de, avisos):
    """Dos copias distintas de una factura (dos escaneos, el PDF y su foto), aprobada cada una en su carpeta: a las que nadie ha decidido
    las compara `repasar`; estas ya no se miran, y contarían dos veces."""
    aprobadas = [x for x in nueva.todas() if x["estado"] == "aprobada" and x["id"] in de]
    grupos = {}
    for x in aprobadas:
        d = x["datos"]
        grupos.setdefault(("número", solo_codigo(d["numero_factura"])), []).append(x)
        grupos.setdefault(("importe", solo_codigo_nif(d["nif_emisor"]), d["fecha"], d["total"]), []).append(x)
    vistas = set()
    for g in grupos.values():
        for a, b in combinations(g, 2):
            par = frozenset((a["id"], b["id"]))
            if de[a["id"]] != de[b["id"]] and par not in vistas and _repetida(a["id"], a["datos"], [(b["id"], b["fichero"], b["datos"], False)]):
                vistas.add(par)
                avisos.append(f"«{a['fichero']}» (de {de[a['id']].name}) y «{b['fichero']}» (de {de[b['id']].name}) parecen la misma factura y están "
                              "aprobadas las dos: contaría dos veces. Aparta una.")


def _copiar(origen, destino):
    """Como shutil.copy2 (con las fechas), pero sin copiar los permisos: copy2 hace un chmod por fichero."""
    import os

    shutil.copyfile(origen, destino)
    st = os.stat(origen)
    os.utime(destino, ns=(st.st_atime_ns, st.st_mtime_ns))
