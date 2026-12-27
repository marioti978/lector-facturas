"""Ficheros y carpetas solo para quien usa el programa (0600 y 0700), sin tocar los permisos después de crearlos: el modo va ya en la
creación y solo se corrige si la máscara del proceso lo ha recortado o el fichero existía con otro. Cada cambio de permisos de más es
una línea en el registro de auditoría del sistema (auditd vigila los chmod), que con las pruebas se llenaba."""

import errno
import json
import os
import re
import secrets
import stat
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

EN_WINDOWS = os.name == "nt"


def leer_json(cuerpo):
    """Lo que llega en JSON de la pantalla o del portal (`json.loads`, con sus fallos). Un emoji partido por la mitad (un texto cortado justo
    ahí) llega como medio carácter, que no se puede escribir en UTF-8: guardado, la pantalla que lo enseñaba no volvía a abrirse, ni salían
    los libros. Va con el signo de «carácter que falta». Al agente, en cambio, se le dice (`mcp._mal_tipo`): puede corregirlo."""
    try:
        d = json.loads(cuerpo)
        texto = cuerpo.decode("utf-8", "replace") if isinstance(cuerpo, bytes) else cuerpo
        return _enteros(d) if re.search(r"\\u[dD][89a-fA-F]", texto) else d
    except RecursionError:  # miles de listas una dentro de otra: no lo manda ninguna página, y quedaba apuntado como un fallo del programa
        raise ValueError("datos no válidos") from None


def _enteros(x):
    if isinstance(x, str):
        return x.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    if isinstance(x, dict):
        return {_enteros(k): _enteros(v) for k, v in x.items()}
    return [_enteros(v) for v in x] if isinstance(x, list) else x


def poner_modo(p, modo):
    """Cambia los permisos solo si no son ya esos."""
    p = Path(p)
    if stat.S_IMODE(p.stat().st_mode) != modo:
        p.chmod(modo)


def carpeta(c, modo=0o700, padres=True):
    """Crea la carpeta con ese modo (o la deja como esté) y la cierra si estaba más abierta."""
    c = Path(c)
    c.mkdir(mode=modo, parents=padres, exist_ok=True)
    poner_modo(c, modo)
    return c


def escribir(f, datos, modo=0o600, al_disco=False):
    """Escribe `datos` (texto en UTF-8 o bytes) en `f`, creado ya con `modo`. `al_disco`: no vuelve hasta que están en el disco de verdad."""
    if isinstance(datos, str):
        datos = datos.encode("utf-8")
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, modo)
    try:
        if stat.S_IMODE(os.fstat(fd).st_mode) != modo and hasattr(os, "fchmod"):  # existía con otro, o la máscara lo recortó (en Windows no hay hasta Python 3.13)
            os.fchmod(fd, modo)
        with os.fdopen(fd, "wb") as h:
            fd = None
            h.write(datos)
            if al_disco:
                h.flush()
                os.fsync(h.fileno())
    finally:
        if fd is not None:
            os.close(fd)


def poner(paso, f):
    """Pone `paso` en el sitio de `f`, de una vez. En Windows no se puede mientras alguien tiene abierto uno de los dos, aunque sea un momento (otra petición
    de la pantalla que lo lee, el antivirus que mira lo recién escrito): se insiste un par de segundos, y si sigue (abierto en Excel), sale el error."""
    for espera in (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 0) if EN_WINDOWS else (0,):
        try:
            return os.replace(paso, f)
        except PermissionError:
            if not espera:
                raise
            time.sleep(espera)


def sustituir(f, datos, modo=0o600):
    """Deja `f` con `datos`, entero o nada: se escribe en un fichero de paso junto a él y se pone en su sitio de una vez (un corte a
    medias no deja el fichero roto). Cada escritura tiene su fichero de paso, acabado en «.nuevo» (las copias y la entrega no se lo
    llevan): dos a la vez sobre el mismo fichero (dos peticiones de la pantalla, la pantalla y una orden, o los procesos del tablero)
    no se mezclan ni se quitan el fichero de paso una a otra, como pasaba con un nombre fijo; queda la última, entera."""
    f = Path(f)
    paso = f.with_name(f"{f.name}.{secrets.token_hex(4)}.nuevo")
    try:
        escribir(paso, datos, modo, al_disco=True)  # si no, al irse la luz puede quedar el nombre nuevo con el fichero en blanco
        poner(paso, f)
    except BaseException:
        try:
            paso.unlink()
        except OSError:
            pass
        raise


def reservar(f, modo=0o600):
    """Crea el fichero vacío, solo si no hay ninguno con ese nombre; da si lo ha creado (dos a la vez no se quedan con el mismo)."""
    try:
        os.close(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, modo))
    except FileExistsError:
        return False
    return True


def crear_vacio(f, modo=0o600):
    """Crea el fichero vacío con ese modo si no existe (para lo que crea otro, como SQLite, con la máscara del proceso)."""
    if not Path(f).exists():
        os.close(os.open(f, os.O_WRONLY | os.O_CREAT, modo))
    poner_modo(f, modo)


def añadir(f, texto, modo=0o600):
    """Añade una línea al final de `f`, creado con `modo` si no existía."""
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, modo)
    with os.fdopen(fd, "a", encoding="utf-8") as h:
        h.write(texto)


def tomar(cerrojo, esperar=True):
    """Toma en exclusiva el fichero abierto `cerrojo`, también entre programas (dos ventanas, la pantalla y una orden); se suelta al
    cerrarlo. Con `esperar` aguarda lo que haga falta; sin él, da False si lo tiene otro.

    En Windows `locking` se rinde a los diez segundos con un error: se insiste, como hace `flock` en los demás (un envío a la AEAT
    tarda más que eso, y el segundo fallaba en vez de esperar su turno). Otro error (una carpeta de red sin cerrojos) sale tal cual."""
    if fcntl:
        try:
            fcntl.flock(cerrojo, fcntl.LOCK_EX | (0 if esperar else fcntl.LOCK_NB))
        except BlockingIOError:
            return False
        return True
    while True:
        try:
            msvcrt.locking(cerrojo.fileno(), msvcrt.LK_LOCK if esperar else msvcrt.LK_NBLCK, 1)
            return True
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EDEADLK):
                raise
            if not esperar:
                return False
