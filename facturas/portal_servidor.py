"""El servidor del portal del cliente: aparte de la pantalla del despacho y sin nada más que el portal.

Rutas (el enlace secreto va en la dirección; sin él, todo da 404):
    GET  /p/<enlace>            la página
    GET  /p/<enlace>/datos      lo que ve el cliente (JSON)
    POST /p/<enlace>/subir      un fichero en el cuerpo; cabeceras X-Nombre (codificado) y, si responde a una petición, X-Peticion
    POST /p/<enlace>/responder  {"id", "texto"}
    GET  /portal.js, /portal.css

Con `hallar` (y sin despacho) es el modo «propio» de `movil`: quien lleva sus cuentas manda facturas desde su móvil a la carpeta que tiene
abierta; solo subir y ver lo último subido."""

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote

from . import fallos
from .fallos import Servidor
from .portal import MAXIMO, NoVale, Portal, buscar, para_el_registro
from .privado import leer_json

WEB = Path(__file__).parent / "web"
ESTATICOS = {
    "/portal.js": ("portal-cliente.js", "text/javascript"),
    "/portal.css": ("portal-cliente.css", "text/css"),
    "/portal-cifrado.js": ("portal-cifrado.js", "text/javascript"),
}
RUTA = re.compile(r"^/p/([A-Za-z0-9_-]{43})(/datos|/subir|/responder|/logo)?/?(?:\?.*)?$")  # «?…»: lo que le añaden al enlace los programas por los que se manda
A_LA_VEZ = 3  # envíos que se atienden a la vez: cada uno puede traer 20 MB, y con muchos juntos el programa se quedaba sin memoria
ESPERA = 20  # segundos que aguarda su turno un envío antes de decirle que vuelva a intentarlo
NO_AHORA = "Ahora mismo no se puede: ha fallado algo donde se guarda. Vuelve a intentarlo en un rato y, si sigue igual, avisa a tu gestoría."
# el enlace que no es de nadie (lo cambiaron, lo anularon o está a medio copiar). No dice de qué gestoría era: no se sabe quién lo tiene
SIN_ENLACE = "Este enlace ya no vale: pide otro a tu gestoría."
SIN_ACCESO = "Este enlace ya no vale: abre otra vez el acceso en el ordenador y apunta con la cámara al código nuevo."  # en el móvil de quien lleva sus cuentas
CADUCADO = """<!doctype html>
<html lang="es">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">
<title>Este enlace ya no vale</title><link rel="stylesheet" href="/portal.css"></head>
<body><header><h1>Este enlace ya no vale</h1></header>
<main><section><p>{}</p></section></main></body></html>"""
PLAZO = 600  # segundos para que un envío llegue entero: el que manda un byte de vez en cuando no se queda con un turno para siempre


def servidor(despacho, puerto=8350, host="127.0.0.1", hallar=None, sobre=None):
    """`hallar(enlace)` → (bandeja, clave) o None: si se da, sustituye a buscar el enlace entre los clientes del despacho (que puede ser None).
    `sobre` (`movil.Sobre`): con él, lo que se sube y lo que se contesta va cifrado con la clave del acceso; sin cifrar no se admite nada."""
    from .movil import SobreMalo

    turno = threading.BoundedSemaphore(A_LA_VEZ)
    sin_enlace = SIN_ACCESO if despacho is None else SIN_ENLACE

    def contestar(self, b):
        if sobre is None:
            return self._responder(datos(b))
        self._responder(sobre.cerrar("datos", json.dumps(datos(b), ensure_ascii=False).encode()), "application/octet-stream")

    def datos(b):
        if despacho is None:  # modo propio: ni peticiones ni impuestos, que no hacen falta para mandar una foto
            return {"propio": True, "negocio": b.negocio.get("nombre", ""), "peticiones": [], "plazos": [],
                    "subidas": [{k: s.get(k, "") for k in ("cuando", "fichero", "nombre")} for s in Portal(b).leer()["subidas"][-30:]][::-1]}
        return Portal(b).para_el_cliente() | {"marca": despacho.marca()}

    def apuntar(clave, accion, detalle):
        if despacho is not None:
            despacho.apuntar(f"cliente:{clave}", accion, clave, detalle)

    class Peticion(BaseHTTPRequestHandler):
        server_version = "portal"
        sys_version = ""
        timeout = 30  # una conexión lenta no se queda con un hilo para siempre

        def log_message(self, *a):
            pass

        def _responder(self, cuerpo, formato="application/json", codigo=200):
            b = (
                cuerpo
                if isinstance(cuerpo, bytes)
                else json.dumps(cuerpo, ensure_ascii=False).encode()
            )
            self.send_response(codigo)
            for k, v in (
                ("Content-Type", f"{formato}; charset=utf-8"),
                ("Content-Length", str(len(b))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("X-Robots-Tag", "noindex, nofollow"),
                (
                    "Content-Security-Policy",
                    "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                ),
            ):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def _cliente(self):
            m = RUTA.match(self.path)
            if not m:
                return None, None, None
            hallado = hallar(m[1]) if hallar else buscar(despacho, m[1])
            return (hallado[0], hallado[1], m[2]) if hallado else (None, None, None)

        def do_GET(self):
            self._sin_caer(self._leer)

        def do_POST(self):
            self._sin_caer(self._mandar)

        def _sin_caer(self, hacer):
            """Si algo falla, quien está al otro lado no se queda sin contestación. Se apunta sin su enlace, que es secreto; lo que es del ordenador
            (el disco lleno), solo se le explica a quien lleva el negocio."""
            try:
                hacer()
            except ConnectionError:
                self.close_connection = True
            except Exception as e:  # noqa: BLE001
                if not (dicho := fallos.del_ordenador(e)):
                    m = RUTA.match(self.path)
                    fallos.apuntar(e, f"portal {self.command} {m and m[2] or ''}")
                self._responder({"error": dicho if dicho and despacho is None else NO_AHORA}, codigo=500)

        def _leer(self):
            if self.path in ESTATICOS:
                nombre, formato = ESTATICOS[self.path]
                return self._responder((WEB / nombre).read_bytes(), formato)
            b, clave, que = self._cliente()
            if b is None and self.path.startswith("/p/"):
                if self.path.endswith(("/datos", "/logo")):  # lo pide la página, que ya estaba abierta
                    return self._responder({"error": sin_enlace}, codigo=404)
                dicho = sin_enlace if despacho is None else ("Tu gestoría lo ha cambiado, o no está copiado entero. Pídele otro: con él verás lo mismo que antes, y "
                                                             "lo que ya habías mandado está guardado.")
                return self._responder(CADUCADO.format(dicho).encode(), "text/html", 404)
            if b is None or que not in (None, "/datos", "/logo"):
                return self._responder({"error": "no existe"}, codigo=404)
            if que == "/logo":  # la marca del despacho; solo con un enlace bueno
                logo = despacho.logo if despacho is not None else None
                if logo is None:
                    return self._responder({"error": "no existe"}, codigo=404)
                return self._responder(logo.read_bytes(), "image/png" if logo.suffix == ".png" else "image/jpeg")
            if que is None:
                pagina = (WEB / "portal-cliente.html").read_bytes()
                if sobre is not None:  # la página sabe desde el principio que este acceso va cifrado: sin la clave no manda nada
                    pagina = pagina.replace(b"<html", b"<html data-cifrado", 1)
                return self._responder(pagina, "text/html")
            return contestar(self, b)

        def _mandar(self):
            b, clave, que = self._cliente()
            if (
                b is None
                or que not in (("/subir",) if despacho is None else ("/subir", "/responder"))
                or self.headers.get("X-Portal") != "1"
            ):
                return self._responder({"error": sin_enlace if b is None and self.path.startswith("/p/") else "no existe"}, codigo=404)
            try:
                largo = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                largo = -1
            if largo < 0:
                return self._responder({"error": "datos no válidos"}, codigo=400)
            if largo > MAXIMO + (1000 if sobre is not None else 0):  # el sobre añade el nombre y el sello
                self.close_connection = True
                return self._responder(
                    {"error": "El fichero pasa de 20 MB."}, codigo=413
                )
            if not turno.acquire(timeout=ESPERA):
                self.close_connection = True
                return self._responder({"error": "Hay muchos envíos a la vez. Espera un momento y vuelve a mandarlo."}, codigo=503)
            try:
                self._recibir(b, clave, que, largo)
            finally:
                turno.release()

        def _cuerpo(self, largo):
            """Lo que llega del envío hasta `PLAZO`. `timeout` corta la conexión que se queda parada; esto, la que no acaba nunca."""
            fin, trozos, queda = time.monotonic() + PLAZO, [], largo
            while queda and time.monotonic() < fin:
                trozo = self.rfile.read1(min(queda, 1 << 16))
                if not trozo:
                    break
                trozos.append(trozo)
                queda -= len(trozo)
            return b"".join(trozos)

        def _recibir(self, b, clave, que, largo):
            cuerpo = self._cuerpo(largo)
            if len(cuerpo) != largo:  # se cortó por el camino o no acaba de llegar: medio fichero no es el fichero
                self.close_connection = True
                return self._responder({"error": "El fichero no ha llegado entero. Vuelve a mandarlo."}, codigo=400)
            try:
                if que == "/subir":
                    if sobre is not None:
                        nombre, cuerpo, peticion = sobre.subida(cuerpo)
                    else:
                        nombre, peticion = unquote(self.headers.get("X-Nombre", "")), self.headers.get("X-Peticion")
                    nombre = Portal(b).subir(
                        nombre,
                        cuerpo,
                        int(peticion) if peticion else None,
                        movil=despacho is None,
                    )
                    apuntar(clave, "portal_subir", {"fichero": para_el_registro(nombre), "peticion": int(peticion) if peticion else None})
                else:
                    p = leer_json(cuerpo)
                    Portal(b).responder(int(p["id"]), p.get("texto"))
                    apuntar(clave, "portal_responder", {"peticion": p["id"]})
            except SobreMalo:  # sin la clave del acceso, ni se dice por qué
                return self._responder({"error": "datos no válidos"}, codigo=400)
            except NoVale as e:
                return self._responder({"error": str(e)}, codigo=409)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):  # también {"id": Infinity} o algo que no es un objeto
                return self._responder({"error": "datos no válidos"}, codigo=400)
            contestar(self, b)

    s = Servidor((host, puerto), Peticion)
    s.turno = turno  # a la vista, para las pruebas
    return s
