"""Carpetas estropeadas al azar: con una copia hecha y cosas cambiadas después, se rompen páginas de la base de datos (en blanco, con basura, cortada, perdida) o
ficheros de los demás (cortados, en blanco, perdidos) y se recuperan. La carpeta tiene que volver a abrirse; cada fila y cada fichero, ser el de ahora o el de la
copia, nunca otra cosa; y si falta algo que se había emitido, decirlo."""

import json
import random
import shutil
import sqlite3
from collections import Counter
from contextlib import closing

from .comun import fallo
from .copias import EXTRACTO, Cambios
from .mundo import AÑO, Mundo

PAGINA = 4096
VECES = 14  # maneras de estropear la misma carpeta


def filas(datos):
    """{tabla: {fila}} de una base que se lee bien."""
    with closing(sqlite3.connect(datos / "facturas.db")) as db:
        return {t: {repr(tuple(x)) for x in db.execute(f'SELECT * FROM "{t}"')} for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'")}


def numeros(datos):
    """{tabla: {número}} de lo que no se puede deshacer."""
    from facturas.copias import INTOCABLES

    with closing(sqlite3.connect(datos / "facturas.db")) as db:
        hay = {t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        return {t: {str(x[0]) for x in db.execute(f'SELECT * FROM "{t}"')} if t in hay else set() for t in INTOCABLES}


def ficheros(datos):
    return {f.name: json.loads(f.read_text()) for f in datos.glob("*.json") if f.name != "copia.json"}


def romper_la_base(r, f):
    crudo = f.read_bytes()
    como = r.choice(["blanco", "blanco", "basura", "basura", "unos", "corte", "vacía", "falta"])
    if como == "falta":
        f.unlink()
    elif como in ("vacía", "corte"):
        f.write_bytes(crudo[:0 if como == "vacía" else r.randrange(1, len(crudo))])
    else:
        crudo = bytearray(crudo)
        for _ in range(r.choice([1, 1, 2, 4])):
            n = r.randrange(len(crudo) // PAGINA) * PAGINA
            crudo[n:n + PAGINA] = {"blanco": b"\0" * PAGINA, "basura": r.randbytes(PAGINA), "unos": b"\xff" * PAGINA}[como]
        f.write_bytes(crudo)
    return f"base: {como}"


def romper_un_fichero(r, f):
    como, crudo = r.choice(["corte", "blanco", "vacío", "falta"]), f.read_bytes()
    if como == "falta":
        f.unlink()
    else:
        f.write_bytes({"corte": crudo[:r.randrange(1, len(crudo))], "blanco": b"\0" * len(crudo), "vacío": b""}[como])
    return f"{f.name.split('-')[0]}: {como}"


def se_abre(carpeta):
    """Lo que enseñan las pantallas de esa carpeta, o el fallo de la primera que no sale."""
    from facturas import cuentas, resumen
    from facturas.banco import Banco
    from facturas.bandeja import Bandeja
    from facturas.emitir import Emision

    try:
        b = Bandeja(carpeta)
        b.todas(), Banco(b).ver(), Emision(b).todas(), cuentas.ver(b, AÑO, 4), resumen.ver(b)
    except Exception as e:
        return fallo(e)


def revisar(semilla, carpeta, solo=(), clase=None):
    from facturas import copias, recuperar
    from facturas.bandeja import Bandeja
    from facturas.emitir import Emision

    m, mal, notas = Mundo(semilla, carpeta / "carpeta", clase=clase), [], Counter()
    m.crear()
    m.declara()
    b, m.r = m.b, random.Random(semilla * 11 + 3)
    r, c = m.r, Cambios(m, carpeta)
    c.banco.meter("enero.csv", EXTRACTO)
    copia = copias.hacer(b, "prueba")
    for k in r.choices([k for k in vars(Cambios) if k[0] != "_" and k != "entregar"], k=r.randrange(0, 9)):
        try:
            getattr(c, k)()
        except Exception:  # lo que el programa no deja hacer con este negocio
            pass
    if rotos := recuperar.mal(b.carpeta):
        return m.clase, [("sin estropear nada, dice que está mal", str(rotos))], notas
    abria = se_abre(b.carpeta)  # antes de mirar qué hay: las pantallas crean las tablas que faltan
    ahora, de_antes = (filas(b.datos), ficheros(b.datos)), (filas(b.datos / "copias" / copia), ficheros(b.datos / "copias" / copia))
    emitido, copiado = numeros(b.datos), numeros(b.datos / "copias" / copia)
    for vez in range(VECES):
        d = carpeta / f"rota-{vez}"
        shutil.copytree(b.carpeta, d)
        datos = d / ".facturas"
        como = [romper_la_base(r, datos / "facturas.db")] if r.random() < .75 else []
        como += [romper_un_fichero(r, f) for f in r.sample(sorted(datos.glob("*.json")), r.choice([0, 1, 1, 2]) if como else r.choice([1, 2]))]
        que = f"[{vez}] {', '.join(como)}"
        try:
            rotos = recuperar.mal(d)
            dice = " ".join(recuperar.recuperar(d)) if rotos else ""
        except Exception as e:
            mal.append(("no se recupera", f"{que}: {fallo(e)}"))
            continue
        notas[f"{como[0]}{'' if rotos else ' (no se nota)'}"] += 1
        if otra := recuperar.mal(d):
            mal.append(("sigue mal después", f"{que}: {otra}"))
            continue
        queda, sus_ficheros = filas(datos), ficheros(datos)
        for t in {*queda, *ahora[0]}:
            suyas = queda.get(t, set())
            if raras := suyas - ahora[0].get(t, set()) - de_antes[0].get(t, set()):
                mal.append(("una fila que no es la de ahora ni la de la copia", f"{que}: {t}: {len(raras)}, {str(min(raras))[:200]}"))
            if t not in recuperar.UNIDAS and suyas not in (ahora[0].get(t, set()), de_antes[0].get(t, set())):
                mal.append(("una tabla a medias", f"{que}: {t}: {len(suyas)}, y ahora {len(ahora[0].get(t, set()))}, en la copia {len(de_antes[0].get(t, set()))}"))
        for nombre in {*sus_ficheros, *ahora[1]}:
            if sus_ficheros.get(nombre) not in (ahora[1].get(nombre), de_antes[1].get(nombre)):
                mal.append(("un fichero que no es el de ahora ni el de la copia", f"{que}: {nombre}"))
        if "no se ha perdido nada" in dice and queda != ahora[0]:
            mal.append(("dice que no se ha perdido nada", f"{que}: {[t for t in {*queda, *ahora[0]} if queda.get(t) != ahora[0].get(t)]}"))
        for t, suyos in numeros(datos).items():
            if falta := copiado[t] - suyos:
                mal.append(("falta algo emitido que está en la copia", f"{que}: {t}: {sorted(falta)}"))
            if (falta := emitido[t] - suyos) and not any(x in dice for x in ("Puede faltar alguna factura emitida", "No se puede leer", "No se pueden leer", recuperar.DICHAS.get(t, "-"))):
                mal.append(("falta algo emitido y no lo dice", f"{que}: {t}: {sorted(falta)}. {dice}"))
        roto = Emision(Bandeja(d)).comprobar_cadena()
        if roto and not any(x in dice for x in ("Puede faltar alguna", "VERI*FACTU", "No se puede")):
            mal.append(("la cadena VERI*FACTU no está entera y no lo dice", f"{que}: {roto}. {dice}"))
        if (no := se_abre(d)) != abria:
            mal.append(("no se abre", f"{que}: {no}"))
        shutil.rmtree(d)
    return m.clase, mal, notas
