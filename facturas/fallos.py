"""Registro de fallos del programa, para mandarlo a soporte sin datos de ningún cliente.

De cada fallo se guarda solo: cuándo, la versión, dónde pasó (la orden o la ruta de la pantalla, sin números ni identificadores), el tipo
de error y por dónde pasó el programa (fichero del programa, línea y función). Nunca el mensaje del error (puede llevar un NIF, un
importe o el nombre de un fichero), ni valores, ni rutas de carpetas de clientes. Va en `<máquina>/fallos.jsonl` (la carpeta del
programa en este ordenador: FACTURAS_MAQUINA o ~/.local/state/facturas), con los últimos `GUARDAR`.

    python -m facturas fallos          los enseña
    python -m facturas fallos --borrar los borra

Lo que falla en el ordenador y no en el programa (`del_ordenador`: el disco lleno, el Excel abierto en otro programa) se dice y no se apunta."""

import errno
import json
import os
import re
import socket
import sqlite3
import sys
import traceback
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from . import privado

GUARDAR = 200
PAQUETE = Path(__file__).resolve().parent


class Servidor(ThreadingHTTPServer):
    """El de la pantalla, la puerta y el portal. Quien se va a otra página sin esperar la respuesta, o el móvil que se apaga a mitad, corta
    la conexión: no es un fallo del programa, y llenaba la terminal de trazas (y `fallos.jsonl`, de lo que no hay que arreglar).

    En Windows el puerto se toma en exclusiva: con la opción de reutilizarlo, que aquí solo salta la espera de uno recién cerrado, allí escuchan dos
    programas a la vez en el mismo, y al abrir un cliente se podía ver el otro."""

    huella = ""  # lo que hay abierto (`abierto`)
    allow_reuse_address = os.name != "nt"

    @staticmethod
    def preparar(s):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    def server_bind(self):
        self.preparar(self.socket)
        super().server_bind()

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


def fichero():
    return (
        Path(
            os.environ.get("FACTURAS_MAQUINA") or Path.home() / ".local/state/facturas"
        )
        / "fallos.jsonl"
    )


DE_ALGUIEN = re.compile(r"(/(?:fichero|epigrafes)/).+")  # detrás va lo que ha escrito alguien: cómo se llama la factura que mandó, a qué se dedica


def limpiar_donde(texto):
    """Una ruta o una orden sin lo que identifica a nadie: números, identificadores, años, el nombre de un fichero y lo que se pregunta detrás de «?» fuera."""
    que, barra, ruta = str(texto).partition("/")
    return re.sub(r"[0-9a-fA-F]{8,}|\d+", "#", que + DE_ALGUIEN.sub(r"\1#", barra + ruta.partition("?")[0]))[:120]


def _paso(marco):
    ruta = Path(marco.filename)
    try:
        nombre = "facturas/" + str(ruta.resolve().relative_to(PAQUETE))
    except ValueError:
        nombre = (
            ruta.name
        )  # de Python o de una biblioteca: solo el nombre del fichero, nunca la carpeta
    return f"{nombre}:{marco.lineno} {marco.name}"


def del_ordenador(e, nombres=True):
    """Lo que se dice si no ha fallado el programa sino el ordenador: el disco lleno, una carpeta protegida, el Excel abierto en otro programa (en Windows no se
    deja sustituir), un disco que se ha quitado o los datos estropeados. «» si es del programa. `nombres`: si puede salir el nombre del fichero."""
    from .despacho import ListaRota
    from .recuperar import BASE, Estropeada, de_la_base

    if isinstance(e, ListaRota):
        return str(e) if nombres else "La lista de clientes del despacho está estropeada: se recupera en la primera página del programa."
    if isinstance(e, Estropeada) or de_la_base(e):
        return str(e if isinstance(e, Estropeada) else Estropeada([BASE]))
    numero = e.errno if isinstance(e, OSError) else None
    codigo = getattr(e, "sqlite_errorcode", 0) & 255 if isinstance(e, sqlite3.Error) else 0
    if numero is not None and numero in (errno.ENOSPC, getattr(errno, "EDQUOT", None)) or codigo == sqlite3.SQLITE_FULL:
        return "No queda sitio en el disco, así que esto no se ha guardado. Haz sitio y vuelve a intentarlo."
    if codigo == sqlite3.SQLITE_BUSY:
        return "Otro programa está guardando en esta misma carpeta. Espera un momento y vuelve a intentarlo."
    if numero in (errno.EACCES, errno.EPERM, errno.EROFS) or codigo in (sqlite3.SQLITE_READONLY, sqlite3.SQLITE_PERM):
        suyo = re.sub(r"\.[0-9a-f]{8}\.nuevo$", "", Path(str(getattr(e, "filename2", None) or getattr(e, "filename", None) or "")).name)
        return (f"El ordenador no deja abrir o guardar {f'«{suyo}»' if suyo and nombres else 'un fichero de la carpeta'}. Si lo tienes abierto en otro programa (en Excel, "
                "por ejemplo), ciérralo; si no, mira que la carpeta no esté protegida. Después, vuelve a intentarlo.")
    perdido = isinstance(e, FileNotFoundError) and e.filename and Path(str(e.filename)).is_absolute() and not Path(str(e.filename)).parent.exists()
    if perdido or numero == errno.EIO or codigo in (sqlite3.SQLITE_IOERR, sqlite3.SQLITE_CANTOPEN):
        return "La carpeta no está donde estaba, o el disco no contesta. Si es de un disco o de una memoria que se ha quitado, ponlo otra vez y vuelve a intentarlo."
    return ""


def apuntar(error, donde):
    """Apunta un fallo. Nunca falla (si no puede escribir, se calla: no tapa el error de verdad)."""
    try:
        from .version import VERSION as version
    except Exception:  # noqa: BLE001
        version = "?"
    try:
        linea = {
            "cuando": datetime.now().isoformat(timespec="seconds"),
            "version": version,
            "donde": limpiar_donde(donde),
            "error": type(error).__name__,
            "pasos": [_paso(m) for m in traceback.extract_tb(error.__traceback__)][
                -12:
            ],
        }
        f = fichero()
        privado.carpeta(f.parent)
        lineas = (f.read_text().splitlines() if f.exists() else [])[
            -(GUARDAR - 1) :
        ] + [json.dumps(linea, ensure_ascii=False)]
        privado.sustituir(f, "\n".join(lineas) + "\n")
    except Exception:  # noqa: BLE001 (el registro nunca debe romper nada)
        pass


def leer():
    f = fichero()
    return (
        [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
        if f.exists()
        else []
    )
