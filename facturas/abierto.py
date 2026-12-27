"""Abrir el programa cuando ya estaba abierto (dos clics en el icono, o la ventana minimizada que no se ve): se enseña la de antes.

El puerto de la puerta y el de «revisar» son siempre los mismos, y el segundo programa acababa en un error de Python: la ventana se cerraba sin
enseñar nada. Cada uno dice en `/api/abierto` qué tiene abierto (una huella: ni carpetas ni nombres), y el que llega después compara: si es lo
mismo, se abre esa página; si el puerto lo tiene otra cosa (otro cliente, otra versión, otro programa), se usa uno libre."""

import errno
import hashlib
import json
import socket
from http.client import HTTPConnection, HTTPException

from .fallos import Servidor
from .version import NOMBRE, VERSION

OCUPADO = (errno.EADDRINUSE, errno.EACCES)  # el segundo, en Windows, si el otro lo tomó en exclusiva


def huella(*que):
    """La de lo que se abre: la puerta de un despacho o la carpeta de un cliente, y quién la abre."""
    return hashlib.sha256("\n".join(map(str, (NOMBRE, VERSION, *que))).encode("utf-8", "surrogatepass")).hexdigest()


def _quien_hay(puerto):
    """La huella de lo que hay abierto en ese puerto; vacía si no es este programa."""
    c = HTTPConnection("127.0.0.1", puerto, timeout=3)  # sin `urllib`, que pasaría por el proxy del sistema
    try:
        c.request("GET", "/api/abierto")
        r = c.getresponse()
        d = json.loads(r.read(1000)) if r.status == 200 else {}
        return d.get("huella", "") if isinstance(d, dict) else ""
    except (OSError, HTTPException, ValueError):
        return ""
    finally:
        c.close()


def _libre(puerto):
    with socket.socket() as s:
        Servidor.preparar(s)
        try:
            s.bind(("127.0.0.1", puerto))
            return True
        except OSError as e:
            if e.errno not in OCUPADO:
                raise
            return False


def abrir(hacer, pedido, mia):
    """(servidor, puerto): el que da `hacer(puerto)` en el puerto `pedido` o, si lo tiene otra cosa, en uno libre. Sin servidor (None) si en `pedido`
    ya está abierto lo mismo (`mia`, su huella): no hay más que ir a él. Se mira antes de hacer nada: `hacer` ya copia, vigila los envíos…"""
    for puerto in (pedido, pedido, 0):  # dos veces: dos clics a la vez ven los dos el puerto libre, y solo uno se lo queda
        if puerto and not _libre(puerto):
            if _quien_hay(puerto) == mia:
                return None, puerto
            continue
        try:
            s = hacer(puerto)
        except OSError as e:
            if e.errno not in OCUPADO or not puerto:
                raise
            continue
        s.huella = mia
        return s, s.server_port
