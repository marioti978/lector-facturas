"""Mandar facturas desde el móvil a la carpeta que está abierta, sin despacho ni Internet: mientras alguien lo tiene abierto en la
pantalla, el programa escucha en la red de casa (la wifi) con un enlace secreto que se enseña como QR. El móvil hace la foto (o varias
hojas, que van como un solo PDF) y la manda: llega a la carpeta como si se hubiera dejado a mano.

Es la página del portal del cliente (`portal_servidor`) en su modo «propio»: solo subir y ver lo último subido; ni peticiones ni
impuestos. El enlace no se guarda: vale hasta que se cierra, pasan `MINUTOS` sin que llegue nada con su clave o se cierra el programa.

Va por HTTP dentro de la red local (un certificado propio haría saltar el aviso de «conexión no segura» del móvil), pero cifrado por
dentro: el QR lleva, detrás de «#» (que el navegador no manda por la red), una clave de un solo uso, y con ella van en un `Sobre` las
fotos, sus nombres y lo que se contesta. Quien escuche la wifi no ve nada ni puede mandar nada; no protege de quien pudiera cambiar la
página por el camino (para eso haría falta HTTPS de verdad). El mismo cifrado, en `web/portal-cifrado.js`."""

import base64
import hmac
import ipaddress
import os
import secrets
import socket
import threading
import time

from .bandeja import Bandeja
from .portal import Portal
from .privado import leer_json

MINUTOS = 30  # sin usarse, se cierra solo
AZAR, SELLO = 16, 32


class SobreMalo(ValueError):
    """Lo recibido no se abre con la clave de este acceso (o ya se había recibido)."""


class Sobre:
    """Cifra y abre los mensajes de un acceso con su clave: 16 bytes al azar · lo cifrado · sello de 32 bytes. Lo cifrado es el mensaje
    XOR un chorro de HMAC-SHA256(clave de cifrar, azar · contador); el sello, HMAC-SHA256(clave de firmar, contexto · 0 · azar · lo
    cifrado), que se comprueba antes de abrir nada. El contexto («subir», «datos») impide usar un mensaje donde no toca, y un sobre que
    ya se abrió no se vuelve a abrir (quien lo copiara de la wifi no puede repetirlo)."""

    def __init__(self, clave=None, al_abrir=None):
        self.clave = clave or secrets.token_bytes(32)
        self._cifrar, self._firmar = (hmac.digest(self.clave, x, "sha256") for x in (b"cifrar", b"firmar"))
        self._vistos = set()
        self._al_abrir = al_abrir  # se llama con cada sobre bueno: solo quien tiene la clave puede hacerlo

    def _mezclar(self, azar, datos):
        chorro = b"".join(hmac.digest(self._cifrar, azar + n.to_bytes(4, "big"), "sha256") for n in range(-(-len(datos) // 32)))
        return (int.from_bytes(datos, "big") ^ int.from_bytes(chorro[:len(datos)], "big")).to_bytes(len(datos), "big")

    def cerrar(self, contexto, datos):
        azar = secrets.token_bytes(AZAR)
        cifrado = self._mezclar(azar, datos)
        return azar + cifrado + hmac.digest(self._firmar, contexto.encode() + b"\0" + azar + cifrado, "sha256")

    def abrir(self, contexto, sobre):
        if len(sobre) < AZAR + SELLO:
            raise SobreMalo("sobre corto")
        azar, cifrado, sello = sobre[:AZAR], sobre[AZAR:-SELLO], sobre[-SELLO:]
        if not hmac.compare_digest(sello, hmac.digest(self._firmar, contexto.encode() + b"\0" + azar + cifrado, "sha256")):
            raise SobreMalo("sello malo")
        if azar in self._vistos:
            raise SobreMalo("repetido")
        self._vistos.add(azar)
        if self._al_abrir:
            self._al_abrir()
        return self._mezclar(azar, cifrado)

    def subida(self, sobre):
        """(nombre, contenido, petición) de una subida cifrada: 2 bytes con el largo de los datos del fichero (JSON) · esos datos · el fichero."""
        claro = self.abrir("subir", sobre)
        largo = int.from_bytes(claro[:2], "big")
        try:
            datos = leer_json(claro[2:2 + largo])
            return str(datos["nombre"]), claro[2 + largo:], datos.get("peticion")
        except (ValueError, KeyError, TypeError) as e:
            raise SobreMalo("datos del fichero") from e


def _por_donde(destino):
    """La dirección propia con la que se saldría hacia `destino`. No manda nada: un «connect» de UDP solo elige la interfaz."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((destino, 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def ip_local():
    """La dirección de este ordenador en la red local (la de la wifi), o None. Con `FACTURAS_MOVIL_HOST` se dice a mano, por si hay varias.
    Se prueba hacia las puertas de enlace corrientes y hacia fuera (192.0.2.1 no existe, RFC 5737), y entre las privadas que salgan se
    prefiere 192.168.x, luego 172.16-31.x y al final 10.x, que es donde suelen estar las VPN."""
    if os.environ.get("FACTURAS_MOVIL_HOST"):
        return os.environ["FACTURAS_MOVIL_HOST"]
    orden = ("192.168.", "172.", "10.")
    halladas = []
    for destino in ("192.168.1.1", "192.168.0.1", "172.16.0.1", "10.0.0.1", "192.0.2.1"):
        ip = _por_donde(destino)
        try:
            buena = ip and ipaddress.ip_address(ip).is_private and not ipaddress.ip_address(ip).is_loopback
        except ValueError:
            buena = False
        if buena and ip.startswith(orden) and ip not in halladas:
            halladas.append(ip)
    return min(halladas, key=lambda ip: next(i for i, p in enumerate(orden) if ip.startswith(p)), default=None)


class Movil:
    """El acceso desde el móvil de una carpeta: cerrado hasta que una persona lo abre en la pantalla."""

    def __init__(self, carpeta, host=None, puede=None):
        """`puede()`: si quien lo abrió sigue pudiendo guardar en la carpeta; si no, el enlace deja de valer."""
        self.carpeta, self._host, self._puede = carpeta, host, puede
        self._cerrojo = threading.Lock()
        self._servidor = self._enlace = self._sobre = None
        self._hasta = 0.0

    def _hallar(self, enlace):
        if self._enlace and secrets.compare_digest(enlace, self._enlace) and (self._puede is None or self._puede()):
            return Bandeja(self.carpeta), "propio"
        return None

    def _usado(self):
        """Ha llegado algo con la clave: sigue abierto. Pedir la página no cuenta: el enlace va en claro por la wifi, y quien lo
        hubiera visto podría tenerlo abierto para siempre."""
        self._hasta = time.monotonic() + MINUTOS * 60

    def abrir(self):
        from .portal_servidor import servidor

        with self._cerrojo:
            if self._servidor is None:
                host = self._host or ip_local()
                if not host:
                    raise OSError("Este ordenador no está en ninguna red: conéctalo a la misma wifi que el móvil.")
                self._enlace, self._sobre = secrets.token_urlsafe(32), Sobre(al_abrir=self._usado)
                self._servidor = servidor(None, 0, host, hallar=self._hallar, sobre=self._sobre)
                self._hasta = time.monotonic() + MINUTOS * 60
                threading.Thread(target=self._servidor.serve_forever, daemon=True).start()
                threading.Thread(target=self._vigilar, args=(self._servidor,), daemon=True).start()
        return self.ver()

    def _vigilar(self, servidor):
        while self._servidor is servidor:
            if time.monotonic() > self._hasta:
                return self.cerrar()
            time.sleep(5)

    def cerrar(self):
        with self._cerrojo:
            s, self._servidor, self._enlace, self._sobre = self._servidor, None, None, None
        if s:
            s.shutdown()
            s.server_close()
        return self.ver()

    def ver(self):
        """Lo que enseña la pantalla: si está abierto, la dirección y su QR; siempre, lo último que ha llegado, lo que queda sin leer y los extractos sin añadir."""
        from .banco import Banco

        b = Bandeja(self.carpeta)
        llegadas = [s["fichero"] for s in Portal(b).leer()["subidas"][-10:]][::-1]
        v = {"abierto": False, "minutos": MINUTOS, "llegadas": llegadas, "sin_leer": sum(1 for _ in b.nuevas()), "extractos": len(Banco(b).recibidos())}
        s, enlace, sobre = self._servidor, self._enlace, self._sobre
        if s and enlace and sobre:
            from .emitir import _qr

            host, puerto = s.server_address[:2]
            # la clave va detrás de «#»: el navegador del móvil se la queda y no la manda
            url = f"http://{host}:{puerto}/p/{enlace}#k={base64.urlsafe_b64encode(sobre.clave).decode().rstrip('=')}"
            v |= {"abierto": True, "url": url, "qr": _qr(url)}
        return v
