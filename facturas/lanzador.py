"""La puerta del programa sin terminal: una página en este ordenador para elegir qué cliente abrir (los del despacho y los últimos
abiertos), abrir otra carpeta o empezar una nueva. Cada carpeta abierta tiene su pantalla de siempre, en su propio puerto.

    python -m facturas            (o «abrir»)

Solo escucha en 127.0.0.1. Lo recordado (carpetas y nombres, nada más) va en `<máquina>/recientes.json`."""

import json
import os
import tempfile
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from .a_la_vez import Otra, corta, seguidos
from .bandeja import Bandeja
from .comprobar import fecha_escrita
from .despacho import RESERVADA, ROLES, Despacho, ListaRota, _negocio, clave_de
from . import fallos
from .fallos import Servidor
from .formato import CarpetaNueva
from .importes import nif_valido, solo_codigo_nif
from . import carpetas, demo, niveles, recuperar
from .version import ORDEN, VERSION, caducidad, por_ver
from . import privado
from .privado import leer_json

WEB = Path(__file__).parent / "web"
ESTATICOS = {
    "/": ("lanzador.html", "text/html"),
    "/lanzador.js": ("lanzador.js", "text/javascript"),
    "/despacho": ("lanzador.html", "text/html"),
    "/despacho.js": ("despacho.js", "text/javascript"),
    "/estilo.css": ("estilo.css", "text/css"),
    "/tamano.js": ("tamano.js", "text/javascript"),
    "/icono.svg": ("icono.svg", "image/svg+xml"),
}
RECIENTES = 300  # los que se recuerdan; la página enseña los últimos, y los demás al pedirlos
# la ayuda, con sus capturas (`scripts/capturas_ayuda.py`): la sirven la puerta y la pantalla de cada cliente
AYUDA = {"/ayuda": ("ayuda.html", "text/html"),
         **{f"/ayuda/{f.name}": (f"ayuda/{f.name}", "image/jpeg") for f in (WEB / "ayuda").glob("*.jpg")}}
ESTATICOS |= AYUDA


def web(nombre, persona=None, despacho=None, inicio="/"):
    """Un fichero de la pantalla. Las páginas que nombran la orden de terminal (la ayuda, el portal), con la de este ordenador; y la ayuda, con los nombres que ve quien la abre y volviendo a
    `inicio`: en la pantalla de un cliente, «/» es «Facturas»."""
    crudo = (WEB / nombre).read_bytes()
    if nombre == "ayuda.html":
        crudo = niveles.con_sus_nombres(crudo.decode("utf-8"), niveles.leer(persona, despacho)).replace('<a href="/">Volver', f'<a href="{inicio}">Volver').encode("utf-8")
    return crudo.replace(b"python -m facturas", ORDEN.encode()) if nombre.endswith(".html") else crudo


SOLO_VER = "Lo recupera quien puede cambiar los datos de este cliente: díselo."
FALLO = f"Fallo del programa. Queda apuntado, sin datos de ningún cliente ({ORDEN} fallos)."


class NoPuede(ValueError):
    """Esa persona no puede hacer eso."""


def _entera(carpeta):
    """Que se haya escrito entera: «Bar», sin más, sería una de dentro de la del programa."""
    if not carpeta.is_absolute():
        raise ValueError("Elige la carpeta con «Elegir…», o escríbela entera, empezando por " + ("la letra del disco (C:\\…)." if os.name == "nt" else "/."))


class MismoNif(ValueError):
    """Ya hay un cliente con ese NIF: puede ser el mismo, así que se avisa antes de empezar otro."""


def _recientes_fichero():
    return (
        Path(
            os.environ.get("FACTURAS_MAQUINA") or Path.home() / ".local/state/facturas"
        )
        / "recientes.json"
    )


def _apuntadas():
    """Las recordadas, tal cual: también la que ahora no está, que no se olvida por abrir otra."""
    try:
        return [x for x in json.loads(_recientes_fichero().read_text()) if isinstance(x["carpeta"], str) and isinstance(x["nombre"], str)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _esta(carpeta):
    return os.path.isdir(Path(carpeta) / ".facturas")


def recientes(sabidos=None, vale=lambda carpeta: True):
    """Las últimas abiertas, con su nombre de ahora (se puede cambiar en «Inicio»). `sabidos`: {carpeta: nombre} de las que ya se han mirado (los clientes del despacho), que no se leen
    otra vez: pueden ser cientos y estar en la red. `vale(carpeta)`: las que interesan. La que no está donde estaba lleva «falta»: con su disco sin conectar desaparecía sin una
    palabra, y a quien lleva un solo negocio la puerta le salía como el primer día. Si ese mismo negocio está en otro sitio, ha cambiado de carpeta y ya no se nombra la de antes."""
    sabidos, sale = sabidos or {}, []
    for x in _apuntadas():
        if vale(c := x["carpeta"]):
            sale.append(x | ({"nombre": sabidos[c] or x["nombre"]} if c in sabidos else {"nombre": str(_negocio(c)[0].get("nombre") or x["nombre"])} if _esta(c) else {"falta": True}))
    estan = {x["nombre"] for x in sale if "falta" not in x} | {*sabidos.values()}
    return [x for x in sale if "falta" not in x or not (x["nombre"] in estan or estan.add(x["nombre"]))]


def recordar(carpeta, nombre):
    lista = [{"carpeta": str(carpeta), "nombre": nombre}] + [
        x for x in _apuntadas() if x["carpeta"] != str(carpeta)
    ]
    f = _recientes_fichero()
    privado.carpeta(f.parent)
    privado.sustituir(f, json.dumps(lista[:RECIENTES], ensure_ascii=False))


def olvidar(carpeta):
    """La quita de los últimos abiertos (al borrar un cliente, o porque ya no está), con los otros sitios donde estuvo ese mismo negocio."""
    f, todas, es = _recientes_fichero(), _apuntadas(), lambda x: Path(x["carpeta"]).resolve() == Path(carpeta).resolve()
    suyos = {x["nombre"] for x in todas if es(x)}
    quedan = [x for x in todas if not es(x) and (x["nombre"] not in suyos or _esta(x["carpeta"]))]
    if f.exists():
        privado.sustituir(f, json.dumps(quedan, ensure_ascii=False))


def proximo(p, hoy=None):
    """El próximo plazo de un cliente (el de su fila del tablero), dicho: «303, 130 y 390 del 4T de 2026, hasta el 01/02/2027 (quedan 20 días)». «» si no hay."""
    if not p:
        return ""
    dias = (date.fromisoformat(p["fecha"]) - (hoy or date.today())).days
    de = (f" de {p['mes']} de {p['año']}" if p.get("mes") else f" del {p['t']}T de {p['año']}" if p.get("t") else
          f" ({p['periodo']}) de {p['año']}" if p.get("periodo") and p["modelos"] == ["202"] else f" de {p['año']}")
    return (("La renta" if p["modelos"] == ["100"] else seguidos(p["modelos"])) + de + f", hasta el {fecha_escrita(p['fecha'])} "
            + ("(ya presentado)" if p.get("presentado") else "(hoy)" if dias == 0 else "(mañana)" if dias == 1 else f"(quedan {dias} días)"))


class Lanzador:
    def __init__(self, despacho=None, abrir_pantalla=None, de_ejemplo=False):
        self.despacho = Despacho(despacho)
        self.de_ejemplo = de_ejemplo  # la puerta del despacho inventado (`demo.despacho`): no ofrece los ejemplos otra vez
        self._ejemplos, self._otra_puerta = threading.Lock(), None
        self.abiertas = {}  # (carpeta, persona) → puerto de su pantalla
        self.puerto = None  # el de esta página, para volver a ella desde cada pantalla
        self._abrir_pantalla = abrir_pantalla or self._pantalla
        self._turno = threading.Lock()

    def _roto(self):
        """Por qué no se puede contar con el fichero del despacho (`ListaRota`), o «». Dejaba la puerta en blanco."""
        try:
            self.despacho._leer()
            return ""
        except ListaRota as e:
            return str(e)

    def ver(self, usuario=None):
        """Lo que enseña la puerta. `usuario`: quién dice que es, si el despacho tiene personas; solo salen los clientes que lleva, y sin decirlo («»), ninguno.
        None: todos."""
        d, aviso = self.despacho, self._roto()
        clientes, usuarios, hay, dicha = [], {}, not aviso and d.fichero.exists(), None
        if not aviso:
            usuarios = d.usuarios()
            if usuarios and usuario is not None:
                dicha = usuario if usuario in usuarios else "" if len(usuarios) > 1 else next(iter(usuarios))
            try:
                clientes = d.clientes(dicha)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):  # los datos de uno (su negocio.json), cortados
                aviso = ("No se pueden leer los datos de alguno de los clientes del despacho, y no sale su lista. Las carpetas se "
                         "pueden abrir una a una, más abajo.")
        rol = usuarios.get(dicha or "", {}).get("rol", "")
        try:
            d.conocer(clientes)  # para poder decir cómo se llaman si un día su carpeta no está
        except OSError:  # la lista, en un disco donde no se puede guardar: la puerta se abre igual
            pass
        return {
            "clientes": [
                {"clave": c["clave"], "nombre": c["nombre"], "carpeta": c["carpeta"], **({} if c["existe"] else {"falta": True})}
                for c in clientes
            ],
            "usuarios": [
                {"clave": k, "nombre": u["nombre"], "rol": u["rol"]} for k, u in usuarios.items()
            ],
            "persona": dicha or "",
            "despacho": hay,  # si lo tiene: lo que se empieza aquí entra en su lista
            "manda": not usuarios or rol == "titular",
            "cambia": not usuarios or rol in ("titular", "contable"),
            "recientes": self._recientes(clientes, dicha) if not aviso else recientes(),
            "raiz": str(carpetas.raiz()),  # dentro de ella se propone la carpeta de uno nuevo
            "sep": os.sep,
            "propio": not hay and niveles.leer(None, d.fichero) != niveles.CLAVES[-1],  # lleva solo lo suyo: aquí no hay «clientes»
            "de_otros": not hay and not aviso and niveles.elegido() == niveles.CLAVES[-1],  # dijo que lleva las cuentas de otros, y aún no tiene despacho
            # la primera vez, fuera de un despacho: dos preguntas para proponer cómo verlo (`niveles`); en un despacho, todo a la vista
            "preguntar_nivel": not aviso and not hay and niveles.elegido() is None,
            "aviso": aviso,  # lo que no deja ver los clientes del despacho; la página lo deja a la vista
            # la lista estropeada o perdida, y el día de su última copia buena: la página ofrece volver a ponerla
            "copia_del_despacho": copia.stem if (aviso or not d.fichero.exists()) and (copia := d.copia_buena()) else "",
            "version": VERSION,
            "caducidad": caducidad(),
            "novedades": [{"version": v, "fecha": f, "cambios": list(c)} for v, f, c in por_ver()],
            "ejemplos": [] if self.de_ejemplo else demo.lista(),
            "de_ejemplo": self.de_ejemplo,
        }

    def _recientes(self, clientes, usuario):
        """Los últimos abiertos que esa persona puede abrir: sin los clientes que no lleva ni, si no es titular, la carpeta del propio despacho. «suelto»: no es
        de ningún cliente del despacho, y se le puede añadir. El cliente cuya carpeta no está ya sale en su lista; la del despacho lleva «propia», que se busca de otra manera."""
        from .honorarios import Honorarios

        d = self.despacho
        if usuario == "" or self.de_ejemplo or not d.fichero.exists():
            return [] if usuario == "" or self.de_ejemplo else recientes()
        suyas, todas, propia = {c["carpeta"] for c in clientes}, {c["carpeta"] for c in d._leer()["clientes"].values()}, Honorarios(d)._todo()["propia"]
        manda, sabidos, reservadas = d.manda(usuario), {c["carpeta"]: c["nombre"] for c in clientes if c["existe"]}, d.reservadas()
        if manda and propia and _esta(propia):
            sabidos[propia] = str(_negocio(propia)[0].get("nombre") or "")
        return [x | ({"propia": True} if x["carpeta"] == propia else {} if x["carpeta"] in todas else {"suelto": True}) for x in recientes(
            sabidos, lambda c: (c in suyas or c not in todas) and (manda or c != propia and c not in reservadas)) if "falta" not in x or x["carpeta"] not in todas]

    def ejemplo(self, clave, de_nuevo=False):
        """Abre un negocio inventado (`demo`), que se hace en el momento la primera vez, o la puerta de un despacho que los lleva a todos. Devuelve su dirección."""
        with self._ejemplos:
            if clave == "despacho":
                fichero = demo.despacho()
                if not self._otra_puerta:
                    s = servidor(Lanzador(fichero, de_ejemplo=True), 0)
                    threading.Thread(target=s.serve_forever, daemon=True).start()
                    self._otra_puerta = s.server_port
                return f"http://127.0.0.1:{self._otra_puerta}/"
            carpeta = demo.dejar(clave, de_nuevo)
            if de_nuevo:  # la pantalla que hubiera abierta era de lo que se ha borrado
                self.abiertas = {k: v for k, v in self.abiertas.items() if k[0] != str(carpeta.resolve())}
        return self.abrir(carpeta)

    def revision(self, usuario=""):
        """Lo que hay que mirar en cada cliente (el tablero del despacho), de lo más urgente a lo menos: {clientes: [{clave, alertas, honorarios}], antiguos}.
        `honorarios`: los que debe desde hace más de 30 días; `antiguos`: lo que deben quienes ya no son clientes. Con usuarios, solo los de esa persona."""
        from .revision import urgencia

        d = self.despacho
        if self._roto() or (d.usuarios() and usuario not in d.usuarios()):
            return {"clientes": []}
        usuario = usuario if d.usuarios() else None
        return {"clientes": [{"clave": f["clave"], "alertas": f.get("alertas", []), "proximo": proximo(f.get("proximo")), **({"error": f["error"]} if "error" in f else {}),
                              **({"honorarios": f["honorarios"]} if f.get("honorarios", {}).get("vencidas") else {})}
                             for f in sorted(d.tablero(usuario=usuario), key=urgencia)],
                "antiguos": d.honorarios("de_antiguos", usuario)}

    def _en_el_despacho(self, carpeta, nombre, lleva, usuario):
        """Da de alta en el despacho a quien se empieza, o ya se llevaba suelto. `lleva`: las personas que lo llevan; quien lo hace, también, si no es titular
        (que los lleva todos). Devuelve su clave."""
        d = self.despacho
        with d.turno():
            clave = d.clave_libre(nombre, carpeta)
            d.alta(clave, carpeta)
            d.lo_llevan(clave, [*lleva, *([usuario] if usuario else [])])
        d.apuntar(f"persona:{usuario}" if usuario else "persona", "alta", clave)
        return clave

    def _de_aqui(self, carpeta):
        """La puerta del despacho inventado no sabe quién lleva a cada cliente de verdad: por ella se abría cualquiera, sin decir quién es y sin que quedara apuntado."""
        from .honorarios import Honorarios

        if self.de_ejemplo and (carpeta / ".facturas").is_dir() and not (demo.cual(carpeta) or self.despacho.cliente_de(carpeta) or Honorarios(self.despacho).es_propia(carpeta)):
            raise ValueError("Esta es la puerta de los negocios inventados: los de verdad se abren desde la primera página del programa.")

    def _alguien(self, usuario):
        """Con personas en el despacho, hay que decir quién es antes de hacer nada."""
        if (u := self.despacho.usuarios()) and usuario not in u:
            raise ValueError("Elige antes quién eres: en el despacho, cada persona ve y cambia lo suyo.")

    def abrir(self, carpeta, nombre="", nif="", nueva=False, usuario="", inicio="", lleva=(), igual=False, propia=False):
        """Abre (o empieza) una carpeta y devuelve la dirección de su pantalla. `inicio`: de una nueva, el día en que empezó el negocio, si se sabe. La que se empieza, si hay
        despacho, entra en su lista, y la llevan `lleva`; `igual`: aunque ya haya un cliente con ese NIF; `propia`: es la del propio despacho, y no la de un cliente."""
        from . import empezar
        from .atribucion import forma_de
        from .comprobar import fecha_iso
        from .cuentas import por_defecto
        from .emitir import Emision, _texto

        if roto := self._roto():
            raise ValueError(roto)
        carpeta, d = carpetas.ruta(carpeta), self.despacho
        _entera(carpeta)
        carpeta = d.como_consta(carpeta)  # con otras mayúsculas, dos pantallas de lo mismo
        self._de_aqui(carpeta)
        if not demo.cual(carpeta):
            self._alguien(usuario)
        en_despacho = nueva and not propia and d.fichero.exists()
        if nueva:
            if (carpeta / ".facturas").exists():
                raise ValueError(
                    "En esa carpeta ya se lleva un negocio: ábrela en lugar de empezarla."
                )
            if ".facturas" in carpeta.parts:
                raise ValueError("Ahí dentro guarda el programa los datos de otro negocio: elige otra carpeta.")
            if not _texto(nombre, 120) or not nif_valido(solo_codigo_nif(nif)):
                raise ValueError(
                    "Para empezar hace falta el nombre del negocio y un NIF válido."
                )
            if inicio and not fecha_iso(inicio):
                raise ValueError("El día en que empezó el negocio no se entiende: escríbelo como 05/10/2026, o déjalo en blanco.")
            if en_despacho:
                self._puede_empezar(carpeta, nif, usuario, igual)
            try:
                carpeta.mkdir(mode=0o700, parents=True, exist_ok=True)
            except (FileExistsError, NotADirectoryError):
                raise ValueError("Ahí ya hay un fichero que se llama así: escribe otro nombre para la carpeta.") from None
        elif not (carpeta / ".facturas").is_dir():
            raise ValueError(
                "En esa carpeta no hay datos del programa. Si es un negocio nuevo, empiézalo."
            )
        persona, solo_ver, apuntar = d.quien_abre(carpeta, usuario)
        if not nueva and (rotos := recuperar.mal(carpeta)):
            raise recuperar.Estropeada(rotos)
        try:
            with self._turno:
                b = Bandeja(carpeta)
                if nueva:
                    Emision(b).poner_negocio(nombre, nif)
                    # «B…» es una sociedad y «E…», una comunidad de bienes: «Datos del año» empieza ya con su forma, y con el día en que empezó (`inicio`)
                    if datos := {k: v for k, v in (("forma", forma_de(nif)), ("inicio", fecha_iso(inicio))) if v}:
                        b.guardar_hoja(por_defecto()[0], empezar.vacia() | {"datos": datos})
                if en_despacho:
                    self._en_el_despacho(carpeta, nombre, lleva, usuario)
                    persona, solo_ver, apuntar = d.quien_abre(carpeta, usuario)
                # una pantalla por carpeta y persona: la de otro lleva su papel (consulta o no) y apunta a su nombre
                clave = (str(carpeta.resolve()), persona or "")
                if clave not in self.abiertas:
                    b.meter_electronicas()
                    b.repasar()
                    self.abiertas[clave] = self._abrir_pantalla(
                        b, persona, solo_ver, apuntar
                    )
                if not demo.cual(carpeta):  # los inventados ya salen en su lista
                    recordar(carpeta.resolve(), b.negocio.get("nombre", ""))
        except CarpetaNueva as e:  # no es un fallo del programa (salía «Fallo del programa» y se apuntaba): se dice qué pasa, como hace «revisar»
            raise ValueError(str(e)) from None
        return f"http://127.0.0.1:{self.abiertas[clave]}/resumen"

    def _puede_empezar(self, carpeta, nif, usuario, igual):
        """Lo que hay que mirar antes de empezar un cliente en el despacho."""
        d = self.despacho
        if d.usuarios() and d.usuarios()[usuario]["rol"] == "consulta":
            raise NoPuede("Tu usuario solo puede consultar: un cliente nuevo lo empieza un titular o un contable.")
        if perdido := d.cliente_de(carpeta):
            raise ValueError(f"En esa carpeta estaba «{d._leer()['clientes'][perdido].get('nombre') or perdido}», que no se encuentra: di dónde está ahora, o elige otra carpeta.")
        if not igual:
            self._mismo_nif(nif, usuario, "Si es el mismo, ábrelo arriba en lugar de empezarlo otra vez.")

    def _mismo_nif(self, nif, usuario, si_es):
        """Avisa si ese NIF ya es el de otro cliente del despacho. `si_es`: qué hacer si es el mismo, para quien lo lleva."""
        d, suyo = self.despacho, solo_codigo_nif(nif)
        if suyo and (otro := next((c for c in d.clientes() if solo_codigo_nif(c["nif"]) == suyo), None)):
            raise MismoNif(f"Ya hay un cliente con ese NIF: «{otro['nombre'] or otro['clave']}». {si_es}" if d.puede(usuario or None, otro["clave"], "ver") else
                           "Ya hay un cliente del despacho con ese NIF, y no lo llevas tú. Si es el mismo, pídele a un titular que te lo ponga.")

    # --- el despacho, desde la puerta ---

    def _manda(self, usuario):
        if roto := self._roto():
            raise ValueError(roto)
        if not self.despacho.manda(usuario):
            raise NoPuede("Esto solo lo puede ver y cambiar un titular del despacho.")

    def ver_despacho(self, usuario=""):
        """La página «Despacho»: sus personas, sus clientes, la marca que ven ellos y la carpeta del propio despacho."""
        from .honorarios import Honorarios

        self._manda(usuario)
        d = self.despacho
        if not d.fichero.exists():
            return {"hay": False}
        h = Honorarios(d)
        suyo = h._todo()
        propia, queda = suyo["propia"], d.honorarios("lo_que_queda") if suyo["clientes"] or suyo["emitidas"] else {}
        return {"hay": True, "persona": usuario if d.usuarios() else "", "papeles": [{"clave": k, "texto": x} for k, x in ROLES.items()],
                "personas": [{"clave": k, "marca": corta(u)} | {c: u[c] for c in ("nombre", "rol", "clientes")} for k, u in d.usuarios().items()],
                "clientes": [{k: c[k] for k in ("clave", "nombre", "carpeta", "existe")} | {"honorarios": h.tiene(c["clave"], suyo), "queda": queda.get(c["clave"], "")} for c in d.clientes()],
                "marca": d.marca(), "propia": propia, "propia_nombre": str(_negocio(propia)[0].get("nombre") or "") if propia else ""}

    def cambiar_despacho(self, que, p, usuario=""):
        """Lo que se cambia del despacho desde la puerta. Devuelve lo que la página tiene que saber. Todo queda en el registro, sin datos de nadie."""
        from .honorarios import Honorarios

        d, quien, texto = self.despacho, f"persona:{usuario}" if usuario else "persona", lambda k: str(p.get(k) or "").strip()
        if roto := self._roto():
            raise ValueError(roto)
        if que == "crear":  # el primero no tiene aún quien mande
            d.crear(texto("nombre"))
            d.apuntar(quien, "crear")
            return {}
        if que == "olvidar":  # de «Abiertos hace poco», una que ya no está; también sin despacho
            self._alguien(usuario)
            if not _esta(carpeta := carpetas.ruta(p.get("carpeta"))):
                olvidar(carpeta)
            return {}
        if not d.fichero.exists():
            raise ValueError("Todavía no hay despacho: créalo antes.")
        self._alguien(usuario)
        if que in ("alta", "mover"):  # también quien lleva los clientes: el suelto que añade, y dónde está la carpeta de uno suyo
            carpeta = carpetas.ruta(p.get("carpeta"))
            _entera(carpeta)
            self._de_aqui(carpeta)
            if not d.manda(usuario) and d.reservada(carpeta):
                raise NoPuede(RESERVADA)
            if que == "alta":
                if d.usuarios() and d.usuarios()[usuario]["rol"] == "consulta":
                    raise NoPuede("Tu usuario solo puede consultar: los clientes los añade un titular o un contable.")
                if not (carpeta / ".facturas").is_dir() or demo.cual(carpeta) and not self.de_ejemplo:
                    raise ValueError("En esa carpeta no hay datos de ningún cliente.")
                if Honorarios(d).es_propia(carpeta):
                    raise ValueError("Esa carpeta es la del propio despacho.")
                n = _negocio(carpeta)[0]
                if p.get("igual") is not True and not d.cliente_de(carpeta):
                    self._mismo_nif(n.get("nif"), usuario, "Si es el mismo, esta carpeta es otra copia de sus datos: mira con cuál te quedas antes de añadirla.")
                return {"clave": self._en_el_despacho(carpeta, n.get("nombre") or carpeta.name, _textos(p.get("lleva")), usuario)}
            if not d.puede(usuario or None, texto("clave"), "cambiar"):
                raise NoPuede("La carpeta de un cliente la cambia quien lo lleva o un titular.")
            d.mover(texto("clave"), carpeta)
            d.apuntar(quien, "mover", texto("clave"))
            return {}
        self._manda(usuario)
        if que == "baja":
            suyo = d._leer()["clientes"].get(texto("clave"), {})
            d.baja(texto("clave"))
            if _esta(suyo["carpeta"]):  # para poder volver a ponerlo: si no se había abierto desde aquí, no salía en ningún sitio
                recordar(suyo["carpeta"], suyo.get("nombre") or texto("clave"))
            d.apuntar(quien, "baja", texto("clave"))
        elif que == "persona":  # con su clave, la que ya está; sin ella, una más
            clave = texto("clave") or clave_de(texto("nombre"), d.nombres())  # la de quien ya no está, tampoco: lo que hizo saldría a nombre de esta
            if not texto("nombre"):
                raise ValueError("Escribe cómo se llama.")
            if texto("clave"):
                d.cambiar_usuario(clave, texto("nombre"), texto("rol"), _textos(p.get("clientes")), p.get("visto"))
            else:
                primera, suyo = not d.usuarios(), niveles.elegido()
                d.alta_usuario(clave, texto("nombre"), texto("rol"), _textos(p.get("clientes")), sin_ninguno=True)
                if primera and suyo:  # es quien está delante: ya dijo en la puerta cómo quiere verlo, y se le volvía a preguntar
                    niveles.guardar(suyo, clave, d.fichero)
            d.apuntar(quien, "usuario-cambia" if texto("clave") else "usuario-alta", detalle={"usuario": clave, "rol": texto("rol")})
            return {"clave": clave}
        elif que == "persona-baja":
            d.baja_usuario(texto("clave"))
            d.apuntar(quien, "usuario-baja", detalle={"usuario": texto("clave")})
        elif que == "marca":
            avisos = d.poner_marca(*(texto(k) if k in p else None for k in ("nombre", "color")))  # solo lo que se manda, que es lo que se ha cambiado
            d.apuntar(quien, "marca")
            return {"avisos": avisos}
        elif que == "propia":  # una que ya se lleva con el programa o, con su nombre y su NIF, una que se empieza
            carpeta = carpetas.ruta(p.get("carpeta"))
            _entera(carpeta)
            self._de_aqui(carpeta)
            if p.get("nueva") is True:
                self.abrir(carpeta, texto("nombre"), texto("nif"), nueva=True, usuario=usuario, propia=True)
            Honorarios(d).poner_propia(carpeta)
            d.apuntar(quien, "carpeta-propia")
        else:
            raise ValueError("no existe")
        return {}

    def poner_logo(self, crudo, usuario=""):
        """El logo del despacho, un PNG o un JPEG. Vacío, se quita."""
        self._manda(usuario)
        d = self.despacho
        if not crudo:
            if d.logo:
                d.logo.unlink()
        else:
            with tempfile.TemporaryDirectory(dir=d.fichero.parent) as t:
                (f := Path(t) / "logo").write_bytes(crudo)
                d.poner_marca(logo=f)
        d.apuntar(f"persona:{usuario}" if usuario else "persona", "marca")
        return {}

    def estropeada(self, carpeta, usuario=""):
        """Qué está mal en esa carpeta y qué se puede hacer desde aquí (`recuperar.propuesta`): quien solo consulta, nada."""
        solo_ver = self.despacho.quien_abre(carpeta, usuario)[1]
        p = recuperar.propuesta(carpeta)
        return {"carpeta": str(carpeta), "mal": p["mal"], "puede": p["puede"] and not solo_ver, "se_pierde": p["se_pierde"],
                "por_que": SOLO_VER if solo_ver else "" if p["puede"] else recuperar.SIN_NADA}

    def recuperar(self, carpeta, usuario=""):
        """Recupera una carpeta estropeada. Devuelve lo hecho, dicho para una persona."""
        if roto := self._roto():
            raise ValueError(roto)
        carpeta = carpetas.ruta(carpeta)
        if not carpeta.is_absolute() or not (carpeta / ".facturas").is_dir():
            raise ValueError("En esa carpeta no hay datos del programa.")
        self._de_aqui(carpeta)
        if not demo.cual(carpeta):
            self._alguien(usuario)
        _, solo_ver, apuntar = self.despacho.quien_abre(carpeta, usuario)
        if solo_ver:
            raise ValueError(SOLO_VER)
        with self._turno:
            rotos = recuperar.mal(carpeta)
            try:
                hecho = recuperar.recuperar(carpeta)
            except recuperar.copias.NoSePuede as e:
                raise ValueError(str(e)) from None
        if apuntar:
            apuntar("recuperar", {"ficheros": rotos})
        return hecho

    def _pantalla(self, b, persona, solo_ver, apuntar):
        from .pantalla import servidor

        # al volver a la puerta sigue siendo la misma persona: la dirección dice cuál
        volver = f"http://127.0.0.1:{self.puerto}/" + (f"#{quote(persona)}" if persona else "") if self.puerto else ""
        s = servidor(b, 0, persona=persona, solo_ver=solo_ver, apuntar=apuntar, volver=volver, despacho=self.despacho.fichero, sigue=self.despacho.vigilar(b.carpeta, persona))
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return s.server_port


def _textos(x):
    """Una lista de claves como la manda la página."""
    return [str(k) for k in x][:1000] if isinstance(x, list) else []


def servidor(lanzador, puerto=8346):
    class Peticion(BaseHTTPRequestHandler):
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
                (
                    "Content-Security-Policy",
                    "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                ),
            ):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def _propio(self):
            return self.headers.get("Host") in {
                f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")
            }

        def do_GET(self):
            try:
                self._leer()
            except ConnectionError:  # se fue a otra página sin esperar la respuesta
                self.close_connection = True
            except Exception as e:  # noqa: BLE001 (sin esto la petición se quedaba sin contestar, y no quedaba apuntado)
                if not (dicho := fallos.del_ordenador(e)):
                    fallos.apuntar(e, "lanzador " + self.path.partition("?")[0])
                self._responder({"error": dicho or FALLO}, codigo=500)

        def _leer(self):
            if not self._propio():
                return self._responder({"error": "petición no permitida"}, codigo=403)
            if self.path in ESTATICOS:
                nombre, formato = ESTATICOS[self.path]
                return self._responder(web(nombre), formato)
            if self.path == "/api/abierto":  # si se abre otra vez, esta (`abierto`)
                return self._responder({"huella": self.server.huella})
            usuario, ruta = (parse_qs(urlparse(self.path).query).get("usuario") or [""])[0], self.path.partition("?")[0]
            if ruta == "/api/lanzador":
                return self._responder(lanzador.ver(usuario))
            if ruta == "/api/revision":
                return self._responder(lanzador.revision(usuario))
            try:
                if ruta == "/api/despacho":
                    return self._responder(lanzador.ver_despacho(usuario))
                if ruta == "/api/despacho/logo":
                    lanzador._manda(usuario)
                    if logo := lanzador.despacho.logo:
                        return self._responder(logo.read_bytes(), "image/png" if logo.suffix == ".png" else "image/jpeg")
            except ValueError as e:
                return self._responder({"error": str(e)}, codigo=403)
            self._responder({"error": "no existe"}, codigo=404)

        def do_POST(self):
            if (
                not self._propio()
                or self.headers.get("X-Facturas") != "1"
                or self.path not in ("/api/abrir", "/api/ejemplo", "/api/nivel", "/api/carpetas", "/api/recuperar") and not self.path.startswith("/api/despacho/")
                or not self.headers.get("Content-Length", "0").isdigit()
            ):
                return self._responder({"error": "petición no permitida"}, codigo=403)
            if self.path == "/api/nivel":  # las dos preguntas de la primera vez: se propone un nivel y se guarda en este ordenador
                try:
                    p = leer_json(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1000)))
                    nivel = niveles.proponer(bool(p.get("otros")), p.get("experiencia"))
                    niveles.guardar(nivel)
                except (ValueError, TypeError, AttributeError):
                    return self._responder({"error": "datos no válidos"}, codigo=409)
                return self._responder({"nivel": nivel, "nombre": dict(niveles.NIVELES)[nivel]})
            try:
                if self.path == "/api/despacho/logo":  # el fichero, tal cual; quién es, en la cabecera
                    crudo = self.rfile.read(min(largo := int(self.headers.get("Content-Length", 0)), 1_000_000))
                    if len(crudo) < min(largo, 1_000_000):  # se ha cerrado la página mientras se mandaba
                        raise ValueError("El logo no ha llegado entero: vuelve a elegirlo.")
                    return self._responder(lanzador.poner_logo(crudo, unquote(self.headers.get("X-Usuario", ""))))
                p = leer_json(
                    self.rfile.read(
                        min(int(self.headers.get("Content-Length", 0)), 100_000)
                    )
                )
                if not isinstance(p, dict):
                    raise TypeError
                if self.path == "/api/despacho/recuperar":  # con su lista rota no se sabe quién es quién: lo hace quien está delante, y no se borra nada
                    dia = lanzador.despacho.recuperar()
                    lanzador.despacho.apuntar("persona", "recuperar", detalle={"lista": dia})
                    return self._responder({"dia": dia})
                if self.path.startswith("/api/despacho/"):
                    return self._responder(lanzador.cambiar_despacho(self.path.removeprefix("/api/despacho/"), p, str(p.get("usuario") or "")))
                if self.path == "/api/carpetas":  # para elegir una sin escribirla
                    return self._responder(carpetas.listar(p.get("en", "")))
                if self.path == "/api/ejemplo":
                    return self._responder({"url": lanzador.ejemplo(str(p.get("cual", "")), bool(p.get("de_nuevo")))})
                if self.path == "/api/recuperar":
                    return self._responder({"hecho": lanzador.recuperar(p.get("carpeta", ""), p.get("usuario", ""))})
                url = lanzador.abrir(
                    p.get("carpeta", ""),
                    p.get("nombre", ""),
                    p.get("nif", ""),
                    bool(p.get("nueva")),
                    p.get("usuario", ""),
                    p.get("inicio", ""),
                    lleva=_textos(p.get("lleva")),
                    igual=p.get("igual") is True,
                )
            except NoPuede as e:
                return self._responder({"error": str(e)}, codigo=403)
            except Otra as e:
                return self._responder({"error": str(e), "otra": True}, codigo=409)
            except MismoNif as e:
                return self._responder({"error": str(e), "mismo_nif": True}, codigo=409)
            except (TypeError, AttributeError, UnicodeError, json.JSONDecodeError):  # no es lo que manda la página: lo que dice Python de ello no lo entiende nadie
                return self._responder({"error": "datos no válidos"}, codigo=409)
            except ValueError as e:
                return self._responder(
                    {"error": str(e) or "datos no válidos"}, codigo=409
                )
            except KeyError:  # el cliente o la persona que otro acaba de quitar
                return self._responder({"error": "Ya no está en el despacho: recarga la página."}, codigo=409)
            except recuperar.Estropeada:  # la página dice qué está mal y de qué copia se recupera
                return self._responder({"estropeada": lanzador.estropeada(carpetas.ruta(p["carpeta"]), p.get("usuario", ""))}, codigo=409)
            except Exception as e:  # noqa: BLE001
                if not (dicho := fallos.del_ordenador(e)):
                    fallos.apuntar(e, "lanzador " + self.path.rsplit("/", 1)[1])
                return self._responder({"error": dicho or FALLO}, codigo=500)
            self._responder({"url": url})

    s = Servidor(("127.0.0.1", puerto), Peticion)
    lanzador.puerto = s.server_port
    return s
