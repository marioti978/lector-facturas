"""El despacho: los clientes de una gestoría o un contable, cada uno con su carpeta de siempre, y el registro de lo que se hace con ellos.

La lista vive en un fichero propio del despacho (por defecto `~/.config/facturas/despacho.json`, o el de `FACTURAS_DESPACHO`); las carpetas
de los clientes no cambian por estar en ella. Junto a la lista, `registro.jsonl`: una línea por cada cosa que se consulta o se cambia desde
fuera de la pantalla (el agente de IA por MCP, y las propuestas que se deciden), con quién, cuándo, qué y de qué cliente.

Usuarios: si el despacho no tiene ninguno, todo vale como hasta ahora (un solo contable). Si tiene, cada uno tiene un papel y unos
clientes: «titular» (todos los clientes y todo), «contable» (sus clientes: consultar, proponer con su agente, decidir y cambiar) y
«consulta» (sus clientes, solo mirar; su agente tampoco propone). En local esto identifica y ordena, pero no protege: quien puede leer
las carpetas puede leerlas sin el programa. La protección de verdad llega con la nube (inicio de sesión y OAuth)."""

import hashlib
import json
import os
import re
import threading
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timezone
from functools import wraps
from pathlib import Path

from .a_la_vez import corta, sigue_igual
from .bandeja import Bandeja
from .importes import solo_codigo_nif
from .recuperar import BASE, Estropeada, de_la_base
from .version import VERSION
from . import privado

CLAVE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
COPIAS = 20  # días con cambios de los que se guarda cómo quedó la lista
_TURNOS = {}  # de cada fichero de despacho, el turno de este programa y cuántas veces se ha entrado en él
ROLES = {"titular": "Titular: todos los clientes y todo", "contable": "Contable: sus clientes; consulta, propone, decide y cambia",
         "consulta": "Consulta: sus clientes, solo mirar"}
PERMISOS = {"titular": {"ver", "proponer", "decidir", "cambiar"}, "contable": {"ver", "proponer", "decidir", "cambiar"}, "consulta": {"ver"}}
RESERVADA = "Esta carpeta ya no está entre los clientes del despacho, o era la del propio despacho: solo la abre un titular, que puede volver a añadirla."


def clave_de(nombre, ocupadas=()):
    """Una clave sacada de un nombre y que no esté ocupada: «Peña e Hijos, SL» → «pena-e-hijos-sl»; si ya la hay, «pena-e-hijos-sl-2»."""
    llano = unicodedata.normalize("NFKD", str(nombre)).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", llano).strip("-")[:36].strip("-") or "cliente"
    return next(x for n in range(1, 10_000) if (x := base + f"-{n}" * (n > 1)) not in ocupadas)


def fichero_por_defecto():
    return Path(
        os.environ.get("FACTURAS_DESPACHO")
        or Path.home() / ".config" / "facturas" / "despacho.json"
    )


def _luz(color):
    """Luminancia relativa de un color #RRGGBB (WCAG 2)."""
    def canal(c):
        c = int(c, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (canal(color[i:i + 2]) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(color, otro="#ffffff"):
    a, b = sorted((_luz(color), _luz(otro)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def color_legible(color, minimo=4.5):
    """El mismo color, oscurecido lo justo para que contra el blanco llegue a `minimo` (WCAG AA para texto normal)."""
    color = color.lower()
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    while contraste(f"#{r:02x}{g:02x}{b:02x}") < minimo:
        r, g, b = (int(x * 0.94) for x in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def _huella_datos(datos):
    """Lo que cambia cuando cambian los datos de un cliente: nombre, tamaño y fecha de cada fichero suyo (sin copias, páginas ni el propio
    tablero), y la de los ficheros de facturas de su carpeta (las electrónicas nuevas entran al abrirla). Y la versión del programa: lo
    calculado con la de antes se vuelve a calcular."""
    partes = [VERSION]
    for f in sorted(datos.iterdir()):
        if f.is_file():
            e = f.stat()
            partes.append(f"{f.name}:{e.st_size}:{e.st_mtime_ns}")
    for f in sorted(datos.parent.iterdir()):
        if f.is_file():
            e = f.stat()
            partes.append(f"{f.name}:{e.st_size}:{e.st_mtime_ns}")
    return hashlib.sha256("|".join(partes).encode()).hexdigest()[:20]


def _fila_suelta(args):
    """Para el tablero en paralelo: la fila de un cliente en otro proceso (o su error, como texto)."""
    fichero, clave, hoy = args
    try:
        return Despacho(fichero)._fila_tablero(clave, hoy)
    except Exception as e:  # noqa: BLE001
        return {"error": _por_que(e)}


def _por_que(e):
    """Por qué no sale la fila de un cliente, sin el mensaje del error (lleva su carpeta, y el tablero sale hacia el agente)."""
    from . import fallos

    if de_la_base(e):
        e = Estropeada([BASE])
    if isinstance(e, Estropeada):
        return f"sus datos están estropeados ({e.corto}): al abrirlo se dice de qué copia se recuperan"
    if dicho := fallos.del_ordenador(e, nombres=False):
        return dicho
    fallos.apuntar(e, "tablero del despacho")
    return f"no se puede abrir ({type(e).__name__}); queda apuntado en fallos"


def _negocio(carpeta):
    """({nombre, nif…} de una carpeta, si no se puede leer): vacío si no lo tiene puesto."""
    f = Path(carpeta) / ".facturas" / "negocio.json"
    try:
        n = json.loads(f.read_text()) if f.exists() else {}
        if not isinstance(n, dict):
            raise ValueError("no es un objeto")
        return n, False
    except (OSError, ValueError):
        return {}, True


def _quien_es(carpeta):
    """Lo que la lista guarda de un cliente además de dónde está, para cuando su carpeta no se encuentra."""
    n = _negocio(carpeta)[0]
    return {k: str(n[k]) for k in ("nombre", "nif") if n.get(k)}


def en_turno(f):
    """Para lo que lee la lista del despacho, la cambia y la guarda (aquí y en los honorarios): entero dentro de un `Despacho.turno`."""
    @wraps(f)
    def g(yo, *a, **k):
        with (yo if isinstance(yo, Despacho) else yo.d).turno():
            return f(yo, *a, **k)
    return g


class ListaRota(ValueError):
    """El fichero del despacho está cortado o mal escrito. Sin él no se sabe de quién es cada carpeta ni quién puede cambiarla: no se abre ninguna."""

    def __init__(self, fichero):
        super().__init__(f"El fichero del despacho no se puede leer: está cortado o mal escrito ({fichero}). Hasta arreglarlo, o poner en su sitio una copia buena, no "
                         "se pueden ver sus clientes ni abrir ninguna carpeta.")


def _lista(f):
    """Lo que dice ese fichero del despacho, o None si no se puede leer."""
    try:
        d = json.loads(f.read_text())
        bien = (isinstance(d, dict) and isinstance(d.get("clientes"), dict) and isinstance(d.get("usuarios", {}), dict)
                and all(isinstance(c, dict) and isinstance(c.get("carpeta"), str) for c in d["clientes"].values()))
    except (OSError, ValueError):
        return None
    return d if bien else None


class Despacho:
    def __init__(self, fichero=None):
        self.fichero = Path(fichero or fichero_por_defecto())

    @property
    def registro(self):
        return self.fichero.with_name("registro.jsonl")

    def _leer(self):
        if not self.fichero.exists():
            return {"clientes": {}}
        if (d := _lista(self.fichero)) is None:
            raise ListaRota(self.fichero)
        return d

    def _escribir(self, d):
        privado.carpeta(self.fichero.parent)
        texto = json.dumps(d, ensure_ascii=False, indent=1)
        privado.sustituir(self.fichero, texto)
        try:  # cómo queda cada día, al lado: es lo único que dice qué clientes hay, quién los lleva, sus cuotas y sus mandatos
            privado.sustituir(privado.carpeta(self._copias) / f"{date.today().isoformat()}.json", texto)
            for vieja in self._hay_copias()[COPIAS:]:
                vieja.unlink(missing_ok=True)
        except OSError:
            pass  # la lista ya está guardada

    @property
    def _copias(self):
        return self.fichero.with_name(f"{self.fichero.stem}-copias")

    def _hay_copias(self):
        return sorted((f for f in self._copias.glob("*.json") if re.fullmatch(r"\d{4}-\d\d-\d\d", f.stem)), reverse=True)

    def copia_buena(self):
        """El fichero de la última copia de la lista que se puede leer (se llama como su día), o None."""
        return next((f for f in self._hay_copias() if _lista(f) is not None), None)

    def recuperar(self):
        """Si la lista no se puede leer o no está, pone la de la última copia buena. La estropeada queda con las copias. Devuelve de qué día es, AAAA-MM-DD."""
        with self.turno():
            if _lista(self.fichero) is not None:
                raise ValueError("La lista del despacho se lee bien: no hay nada que recuperar.")
            if (copia := self.copia_buena()) is None:
                raise ValueError(f"No hay ninguna copia de la lista del despacho en que esté bien ({self._copias}).")
            if self.fichero.exists():
                privado.poner(self.fichero, self._copias / f"estropeada-{datetime.now():%Y%m%d-%H%M%S-%f}.json")
            privado.sustituir(self.fichero, copia.read_text())
            return copia.stem

    @contextmanager
    def turno(self):
        """Leer la lista, cambiarla y guardarla, de uno en uno: varias peticiones de la pantalla, dos pantallas abiertas o la pantalla y una
        orden escriben todas en el mismo fichero, y sin esto la segunda pisaba lo que acababa de guardar la primera (un cobro, una remesa,
        un cliente). Dentro de un turno se puede pedir otro (el mismo hilo ya lo tiene)."""
        t = _TURNOS.setdefault(str(self.fichero.resolve()), [threading.RLock(), 0])
        with t[0]:
            if t[1]:
                yield
                return
            privado.carpeta(self.fichero.parent)
            f = self.fichero.with_suffix(".lock")
            privado.crear_vacio(f)
            with open(f, "r+") as cerrojo:
                try:
                    privado.tomar(cerrojo)
                except OSError:  # una carpeta donde el sistema no da cerrojos (algunas de red): queda el turno de este programa
                    pass
                t[1] += 1
                try:
                    yield
                finally:
                    t[1] -= 1

    @en_turno
    def crear(self, nombre=""):
        """Una lista de clientes nueva, vacía. `nombre`: el del despacho, como lo verán sus clientes (`marca`)."""
        if self.fichero.exists():
            raise ValueError("El despacho ya está creado.")
        if self.copia_buena():
            raise ValueError("Ya había un despacho, y su lista de clientes no está donde estaba: vuelve a la primera página, que ofrece ponerla como quedó la última vez.")
        self._escribir({"clientes": {}} | ({"marca": {"nombre": n}} if (n := " ".join(str(nombre or "").split())[:80]) else {}))

    # --- la marca del despacho: lo que ve el cliente en su portal ---
    @property
    def logo(self):
        return next((f for f in (self.fichero.with_name(f"marca-logo.{x}") for x in ("png", "jpg")) if f.exists()), None)

    def marca(self):
        """{nombre, color, logo (si hay)}: con lo que se presenta el despacho a sus clientes. Sin poner, vacía."""
        m = self._leer().get("marca") or {}
        return {"nombre": m.get("nombre", ""), "color": m.get("color", ""), "logo": self.logo is not None}

    @en_turno
    def poner_marca(self, nombre=None, color=None, logo=None, quitar=False):
        """Cambia lo que se diga (None: igual; el color vacío, el del programa). `logo`: un PNG o JPEG de hasta 300 KB. Devuelve los avisos (por ejemplo, si el color se ha
        tenido que oscurecer para que el texto blanco encima y el color sobre blanco se lean: contraste de 4,5 a 1 como mínimo)."""
        d, avisos = self._leer(), []
        if quitar:
            d.pop("marca", None)
            if self.logo:
                self.logo.unlink()
            self._escribir(d)
            return avisos
        m = dict(d.get("marca") or {})
        if nombre is not None:
            m["nombre"] = " ".join(str(nombre).split())[:80]
        if color == "":
            m.pop("color", None)
        elif color is not None:
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise ValueError("El color va como #RRGGBB, por ejemplo #1d3fae.")
            legible = color_legible(color)
            if legible != color.lower():
                avisos.append(f"Con {color} el texto no se leería bien (contraste de {contraste(color):.1f} a 1); se usa {legible}, algo más oscuro.")
            m["color"] = legible
        if logo is not None:
            datos = Path(logo).read_bytes()
            tipo = "png" if datos.startswith(b"\x89PNG\r\n\x1a\n") else "jpg" if datos.startswith(b"\xff\xd8\xff") else None
            if tipo is None:
                raise ValueError("El logo tiene que ser un PNG o un JPEG.")
            if len(datos) > 300_000:
                raise ValueError("El logo pasa de 300 KB: guárdalo más pequeño.")
            if self.logo:
                self.logo.unlink()
            privado.carpeta(self.fichero.parent)
            destino = self.fichero.with_name(f"marca-logo.{tipo}")
            privado.escribir(destino, datos)
        d["marca"] = m
        self._escribir(d)
        return avisos

    @en_turno
    def alta(self, clave, carpeta):
        """Añade un cliente con su carpeta (que ya debe existir y tener facturas o estar preparada)."""
        if not CLAVE.fullmatch(clave):
            raise ValueError(
                "La clave del cliente va en minúsculas, cifras y guiones, hasta 40 caracteres (por ejemplo, bar-ejemplo)."
            )
        carpeta = self.como_consta(Path(carpeta).expanduser().resolve())
        if not carpeta.is_dir():
            raise ValueError(f"No existe la carpeta {carpeta}")
        d = self._leer()
        if clave in d["clientes"]:
            raise ValueError(f"Ya hay un cliente «{clave}»")
        otra = next(
            (k for k, c in d["clientes"].items() if c["carpeta"] == str(carpeta)), None
        )
        if otra:
            raise ValueError(f"Esa carpeta ya es del cliente «{otra}»")
        from .honorarios import Honorarios

        # sus honorarios van con la clave: un cliente nuevo con la de otro que se dio de baja se quedaba con su cuota, su cuenta, su
        # mandato y sus facturas
        if d.get("bajas", {}).get(clave) != str(carpeta) and (de := Honorarios(self).de_otro(clave, solo_codigo_nif(_negocio(carpeta)[0].get("nif")))):
            raise ValueError(f"La clave «{clave}» tiene los honorarios de {de}, que se dio de baja: para otro cliente, usa otra clave.")
        d["clientes"][clave] = {
            "carpeta": str(carpeta),
            "alta": date.today().isoformat(),
        } | _quien_es(carpeta)
        d.get("bajas", {}).pop(clave, None)
        if str(carpeta) in d.get("quitadas", ()):
            d["quitadas"].remove(str(carpeta))
        self._escribir(d)

    def clave_libre(self, nombre, carpeta):
        """Una clave para quien entra en el despacho. La que tenía, si se dio de baja y dejó honorarios con ella; si no, una sacada de su nombre que no sea la
        de otro, ni la de otro que se dio de baja así."""
        from .honorarios import Honorarios

        d, suya = self._leer(), str(self.como_consta(Path(carpeta).expanduser().resolve()))
        ocupadas, h = set(d["clientes"]), Honorarios(self)
        if de_antes := next((k for k, c in d.get("bajas", {}).items() if c == suya and k not in ocupadas), None):
            return de_antes
        while h.tiene(clave := clave_de(nombre, ocupadas)):
            ocupadas.add(clave)
        return clave

    def conocer(self, vistos):
        """Apunta en la lista cómo se llaman esos clientes y su NIF (`vistos`, de `clientes`), si han cambiado: es lo que se sabe de uno cuando su carpeta no está."""
        son = {c["clave"]: {k: c[k] for k in ("nombre", "nif") if c[k]} for c in vistos if c["existe"]}

        def cambian(d):
            return {k: x for k, x in son.items() if k in d["clientes"] and any(d["clientes"][k].get(c) != v for c, v in x.items())}
        if son and cambian(self._leer()):
            with self.turno():
                d = self._leer()
                for k, x in cambian(d).items():
                    d["clientes"][k] |= x
                self._escribir(d)

    @en_turno
    def mover(self, clave, carpeta):
        """Dice dónde está ahora la carpeta de un cliente: ha cambiado de nombre, de sitio o de disco. Tiene que ser la suya, no la de otro negocio."""
        from .honorarios import Honorarios

        d, carpeta = self._leer(), self.como_consta(Path(carpeta).expanduser().resolve())
        c = d["clientes"][clave]
        if not os.path.isdir(carpeta / ".facturas"):
            raise ValueError("En esa carpeta no hay datos del programa. Elige la del cliente, que lleva dentro sus facturas y sus cuentas.")
        if otra := next((k for k, x in d["clientes"].items() if x["carpeta"] == str(carpeta) and k != clave), None):
            raise ValueError(f"Esa carpeta es la de otro cliente, «{d['clientes'][otra].get('nombre') or otra}».")
        if Honorarios(self).es_propia(carpeta):
            raise ValueError("Esa carpeta es la del propio despacho.")
        es = _quien_es(carpeta)
        if solo_codigo_nif(c.get("nif")) and es.get("nif") and solo_codigo_nif(c["nif"]) != solo_codigo_nif(es["nif"]):
            raise ValueError(f"Esa carpeta es de «{es['nombre']}», con NIF {es['nif']}, y la que se busca es la de «{c.get('nombre') or clave}», con NIF {c['nif']}.")
        d["clientes"][clave] = c | {"carpeta": str(carpeta)} | es
        self._escribir(d)

    @en_turno
    def baja(self, clave):
        """Lo quita de la lista; su carpeta no se toca. Si tiene honorarios se apunta cuál era: con ella puede volver con su clave (`alta`)."""
        from .honorarios import Honorarios

        d = self._leer()
        c = d["clientes"].pop(clave, None)
        if c is None:
            raise KeyError(clave)
        if Honorarios(self).tiene(clave):
            d.setdefault("bajas", {})[clave] = c["carpeta"]
        d["quitadas"] = sorted({*d.get("quitadas", ()), c["carpeta"]})
        for u in d.get("usuarios", {}).values():  # nadie sigue «llevando» un cliente que ya no está
            if clave in u["clientes"]:
                u["clientes"].remove(clave)
        self._escribir(d)
        self.fichero.with_name("tablero").joinpath(f"{clave}.json").unlink(missing_ok=True)

    @en_turno
    def apartar(self, carpeta, si=True):
        """La que era del propio despacho y ya no lo es (`Honorarios.poner_propia`): sigue llevando sus facturas y las cuentas de los clientes en sus remesas. Sin `si`, ya no hay que
        guardar cuál era: se ha borrado."""
        d = self._leer()
        hay = {*d.get("quitadas", ())}
        self._escribir(d | {"quitadas": sorted(hay | {carpeta} if si else hay - {carpeta})})

    def reservadas(self):
        """Las carpetas de quien ya no es cliente y las que fueron del propio despacho: con personas, solo las abre un titular. Al quitar a un cliente de la lista, su carpeta pasaba a no ser de
        nadie, y la veía y la cambiaba cualquiera, también quien nunca lo llevó, sin que quedara apuntado."""
        d = self._leer()
        suyas = {c["carpeta"] for c in d["clientes"].values()} | {(d.get("honorarios") or {}).get("propia", "")}
        return {*d.get("quitadas", ()), *d.get("bajas", {}).values(), *(d.get("honorarios") or {}).get("otras", {})} - suyas

    def reservada(self, carpeta):
        carpeta = self.como_consta(Path(carpeta).expanduser().resolve())
        return str(carpeta) in self.reservadas() and os.path.isdir(carpeta / ".facturas")  # borrada la de aquel, ahí se puede empezar otra

    def como_consta(self, carpeta):
        """Esa carpeta como está escrita en la lista (la de un cliente, la del despacho o la que lo fue), si está en ella. En un disco de red o en un Mac da igual con qué mayúsculas se
        escriba, y `resolve` no lo cambia: con otras, la de un cliente parecía no ser de nadie, y la abría cualquiera sin que quedara apuntado."""
        d, esta = self._leer(), str(Path(carpeta).expanduser().resolve())

        def es(x):
            try:
                return x == esta or x.casefold() == esta.casefold() and os.path.samefile(x, esta)
            except OSError:  # alguna no está
                return False
        sabidas = *(c["carpeta"] for c in d["clientes"].values()), (d.get("honorarios") or {}).get("propia") or "", *self.reservadas()
        return next((Path(x) for x in sabidas if es(x)), carpeta)

    # --- usuarios ---

    def usuarios(self):
        """{clave: {nombre, rol, clientes}}; vacío si el despacho es de una sola persona."""
        return self._leer().get("usuarios", {})

    def nombres(self):
        """{clave: cómo se llama} de las personas del despacho y de las que lo fueron."""
        d = self._leer()
        return d.get("antiguas", {}) | {k: u["nombre"] for k, u in d.get("usuarios", {}).items()}

    @en_turno
    def alta_usuario(self, clave, nombre, rol, clientes=(), sin_ninguno=False):
        """`sin_ninguno`: puede no llevar aún ningún cliente (desde la puerta, donde se le van poniendo)."""
        if not CLAVE.fullmatch(clave):
            raise ValueError("La clave del usuario va en minúsculas, cifras y guiones (por ejemplo, ana).")
        if rol not in ROLES:
            raise ValueError(f"Papel: {', '.join(ROLES)}.")
        d = self._leer()
        usuarios = d.setdefault("usuarios", {})
        if clave in usuarios:
            raise ValueError(f"Ya hay un usuario «{clave}»")
        if not usuarios and rol != "titular":
            raise ValueError("El primer usuario tiene que ser «titular»: si no, nadie podría con todo el despacho.")
        clientes = sorted(set(clientes))
        if rol != "titular" and not clientes and not sin_ninguno:
            raise ValueError("Di qué clientes lleva (sus claves, separadas por comas).")
        if falta := [c for c in clientes if c not in d["clientes"]]:
            raise ValueError(f"No hay clientes {', '.join(falta)}")
        usuarios[clave] = {"nombre": str(nombre or clave).strip()[:100], "rol": rol, "clientes": [] if rol == "titular" else clientes}
        d.get("antiguas", {}).pop(clave, None)
        self._escribir(d)

    @en_turno
    def cambiar_usuario(self, clave, nombre=None, rol=None, clientes=None, visto=None):
        """Cambia el nombre, el papel o los clientes de una persona (None: igual). Con la pantalla ya abierta, le vale al momento (`vigilar`). `visto`: su «marca» en la página: con
        la de antes de quitarle un cliente se le volvía a dar (`a_la_vez.sigue_igual`)."""
        d = self._leer()
        u = d.get("usuarios", {})[clave]
        sigue_igual(visto, corta(u), f"La ficha de {u['nombre']}")
        rol = rol or u["rol"]
        if rol not in ROLES:
            raise ValueError(f"Papel: {', '.join(ROLES)}.")
        if rol != "titular" and not any(x["rol"] == "titular" for k, x in d["usuarios"].items() if k != clave):
            raise ValueError("Es el último titular: da antes ese papel a otra persona.")
        suyos = [] if rol == "titular" else sorted(set(u["clientes"] if clientes is None else clientes))
        if falta := [c for c in suyos if c not in d["clientes"]]:
            raise ValueError(f"No hay clientes {', '.join(falta)}")
        u |= {"nombre": str(nombre).strip()[:100] or clave if nombre is not None else u["nombre"], "rol": rol, "clientes": suyos}
        self._escribir(d)

    @en_turno
    def lo_llevan(self, cliente, usuarios):
        """Añade ese cliente a los de esas personas. Los titulares los llevan todos."""
        d = self._leer()
        for k in usuarios:
            if (u := d.get("usuarios", {}).get(k)) and u["rol"] != "titular" and cliente not in u["clientes"]:
                u["clientes"] = sorted([*u["clientes"], cliente])
        self._escribir(d)

    @en_turno
    def baja_usuario(self, clave):
        d = self._leer()
        usuarios = d.get("usuarios", {})
        if clave not in usuarios:
            raise KeyError(clave)
        otros = {k: u for k, u in usuarios.items() if k != clave}
        if otros and not any(u["rol"] == "titular" for u in otros.values()):
            raise ValueError("Es el último titular: da antes de alta a otro.")
        d.setdefault("antiguas", {})[clave] = usuarios.pop(clave)["nombre"]  # lo que hizo sigue a su nombre
        self._escribir(d)

    @en_turno
    def poner_nivel(self, clave, nivel):
        """Cómo quiere ver el programa ese usuario (`niveles`): va con él, no con cada cliente."""
        d = self._leer()
        d["usuarios"][clave]["nivel"] = nivel
        self._escribir(d)

    def nombre(self, usuario):
        """Cómo se llama esa persona, o cómo se llamaba si ya no está; su clave, si no se sabe."""
        return self.nombres().get(usuario) or usuario

    def manda(self, usuario):
        """Si puede cambiar el propio despacho (sus personas, sus clientes, su marca): un titular, o cualquiera mientras no haya personas."""
        return not (u := self.usuarios()) or u.get(usuario or "", {}).get("rol") == "titular"

    def puede(self, usuario, cliente, que, usuarios=None):
        """Si `usuario` puede hacer `que` (ver, proponer, decidir, cambiar) con `cliente`. Sin usuarios en el despacho, siempre; salvo a quien
        entró diciendo quién era (un agente abierto con su usuario) antes de que se quitaran todos: ese ya no es nadie. `usuarios`: los de la lista, si
        ya se ha leído."""
        usuarios = self.usuarios() if usuarios is None else usuarios
        if not usuarios:
            return usuario is None
        u = usuarios.get(usuario or "")
        if u is None or que not in PERMISOS[u["rol"]]:
            return False
        return u["rol"] == "titular" or cliente in u["clientes"]

    def cliente_de(self, carpeta):
        """La clave del cliente de esa carpeta, o None si no es de este despacho."""
        carpeta = str(self.como_consta(Path(carpeta).expanduser().resolve()))
        return next((k for k, c in self._leer()["clientes"].items() if c["carpeta"] == carpeta), None)

    def clientes(self, usuario=None):
        """[{clave, carpeta, nombre, nif, existe, roto}] en orden de clave; con `usuario`, solo los que puede ver. `roto`: su
        «negocio.json» no se puede leer (cortado o mal escrito): sale sin nombre y marcado, y no tapa a los demás (antes, con uno solo
        así, no salía la lista de ninguno: ni en la puerta, ni en el tablero, ni en los honorarios, ni para el agente). Del que no `existe`
        su carpeta, el nombre y el NIF que tenía la última vez (`conocer`)."""
        sale, d = [], self._leer()
        for k, c in sorted(d["clientes"].items()):
            if usuario is not None and not self.puede(usuario, k, "ver", d.get("usuarios", {})):
                continue
            existe = os.path.isdir(Path(c["carpeta"]) / ".facturas")  # `Path.is_dir`, hasta Python 3.13, falla si no se puede entrar
            n, roto = _negocio(c["carpeta"]) if existe else (c, False)
            sale.append(
                {
                    "clave": k,
                    "carpeta": c["carpeta"],
                    "nombre": str(n.get("nombre") or ""),
                    "nif": str(n.get("nif") or ""),
                    "existe": existe,
                    "roto": roto,
                }
            )
        return sale

    def bandeja(self, clave):
        c = self._leer()["clientes"].get(clave)
        if c is None:
            raise KeyError(clave)
        if not os.path.isdir(Path(c["carpeta"]) / ".facturas"):
            raise ValueError(f"La carpeta del cliente «{clave}» no tiene datos del programa.")
        return Bandeja(c["carpeta"])

    def quien_abre(self, carpeta, usuario):
        """(persona, solo_ver, apuntar) de quien abre la pantalla de una carpeta. Con usuarios en el despacho, la de un cliente la abre quien
        lo lleva, y la del propio despacho (las cuotas, las cuentas y los mandatos de todos los clientes, y emitir) y la de quien ya no es cliente (`reservadas`), un titular; si
        no, ValueError. Otra que no es de ningún cliente la abre cualquiera, pero quien solo consulta tampoco cambia nada en ella."""
        from .honorarios import Honorarios

        usuarios, cliente = self.usuarios(), self.cliente_de(carpeta)
        rol = usuarios.get(usuario or "", {}).get("rol")
        if not cliente:
            propia = bool(usuarios) and Honorarios(self).es_propia(carpeta)
            if not propia and not (usuarios and self.reservada(carpeta)):
                return usuario if rol else None, rol == "consulta", None
            if rol != "titular":
                raise ValueError("Esta carpeta es la del propio despacho, con los honorarios de todos los clientes: solo la abre un titular." if propia else RESERVADA)
            return usuario, False, None
        if not usuarios:
            return None, False, lambda accion, detalle: self.apuntar("persona", accion, cliente, detalle)
        if usuario not in usuarios:
            raise ValueError(f"Esta carpeta es del cliente «{cliente}» de un despacho con usuarios: di quién eres.")
        if not self.puede(usuario, cliente, "ver"):
            raise ValueError(f"«{usuario}» no lleva el cliente «{cliente}».")
        return usuario, not self.puede(usuario, cliente, "cambiar"), lambda accion, detalle: self.apuntar(f"persona:{usuario}", accion, cliente, detalle)

    def vigilar(self, carpeta, persona):
        """`quien_abre`, para preguntarlo en cada petición de una pantalla que ya está abierta: a quien se le cambia el papel, se le quita el cliente o se le da
        de baja le vale al momento, sin volver a entrar. La lista solo se lee si ha cambiado. Quien entró con su nombre no sigue como si nada cuando la carpeta
        sale del despacho o se quitan todas las personas (como en `puede`): que vuelva a entrar por la puerta."""
        visto, turno = {}, threading.Lock()

        def firma():
            try:
                e = self.fichero.stat()
                return e.st_mtime_ns, e.st_size, e.st_ino
            except OSError:
                return ()

        def mirar():
            try:
                quien, solo_ver, apuntar = self.quien_abre(carpeta, persona)
                visto["de"], era = self.cliente_de(carpeta) or visto.get("de"), visto.get("de")
                if persona and era and not self.cliente_de(carpeta):
                    return "Esta carpeta ya no está entre los clientes del despacho: si hace falta, vuelve a abrirla desde la primera página del programa."
                if quien == persona:
                    return quien, solo_ver, apuntar
            except ListaRota:
                raise
            except ValueError:
                if persona in self.usuarios() and self.reservada(carpeta):
                    return RESERVADA
            if not persona:
                return "Ahora hay que decir quién eres para abrir esta carpeta: vuelve a la primera página del programa."
            return (f"«{self.nombre(persona)}» ya no puede abrir esta carpeta" if persona in self.usuarios() else f"«{self.nombre(persona)}» ya no está en el despacho"
                    ) + ": aquí no se ve ni se guarda nada. Vuelve a la primera página del programa."

        def ahora():
            with turno:
                if visto.get("firma") != (f := firma()):
                    try:
                        visto.update(dice=mirar(), firma=f)
                    except ListaRota:  # estropeada, o cogida justo mientras se cambia: vale lo último que se supo, y se mira otra vez a la siguiente
                        if "dice" not in visto:
                            raise
                dice = visto["dice"]
            if isinstance(dice, str):
                raise ValueError(dice)
            return dice
        return ahora

    def apuntar(self, quien, accion, cliente="", detalle=None, resultado="bien"):
        """Una línea en el registro. No guarda importes ni datos de facturas: qué se pidió y cómo acabó."""
        privado.carpeta(self.registro.parent)
        linea = {
            "cuando": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "quien": quien,
            "accion": accion,
            "cliente": cliente,
            "detalle": detalle or {},
            "resultado": resultado,
        }
        # un carácter suelto que no se puede escribir (medio emoji que mandó un agente) va escapado: el registro no puede fallar por eso
        privado.añadir(self.registro, json.dumps(linea, ensure_ascii=False).encode("utf-8", "backslashreplace").decode("utf-8") + "\n")

    def _cache_tablero(self, clave):
        """Junto a la lista del despacho, no en la carpeta del cliente: mirar el tablero no cambia nada de ningún cliente."""
        c = self.fichero.with_name("tablero")
        privado.carpeta(c, padres=False)
        return c / f"{clave}.json"

    def _guardada(self, clave, hoy=None):
        """La fila del tablero guardada, si sigue valiendo (mismos datos y mismo día); si no, None."""
        b = self.bandeja(clave)
        try:
            guardada = json.loads(self._cache_tablero(clave).read_text())
            if guardada["huella"] == _huella_datos(b.datos) and guardada["dia"] == (hoy or date.today()).isoformat():
                return guardada["fila"]
        except (OSError, ValueError, KeyError):
            pass
        return None

    def _fila_tablero(self, clave, hoy=None):
        """El próximo plazo y lo pendiente de un cliente. Se guarda junto al despacho con la huella de los datos del cliente y el día: mientras no cambie
        nada (ni el día), no se recalcula. Con 200 clientes, el tablero pasa de segundos a lo que tarda leer 200 ficheros pequeños."""
        from .portal import Portal
        from .resumen import ver
        from .revision import alertas

        if (guardada := self._guardada(clave, hoy)) is not None:
            return guardada
        b = self.bandeja(clave)
        dia = (hoy or date.today()).isoformat()
        cache = self._cache_tablero(clave)
        for _ in range(2):
            huella = _huella_datos(b.datos)
            r = ver(b, hoy=hoy)
            de_presentar = [p for p in r["plazos"] if p["modelos"]]  # lo que solo cobra Hacienda en la cuenta (`cargos`) no espera a nadie
            fila = {"proximo": next((p for p in de_presentar if not p["presentado"]), de_presentar[0] if de_presentar else None), "pendiente": [{"n": x["n"], "texto": x["texto"], "dicho": x["dicho"]} for x in r["pendiente"]],
                    "esperando": len(Portal(b).sin_contestar()), "alertas": alertas(b, hoy=hoy, resumen=r)}
            fila = json.loads(json.dumps(fila, ensure_ascii=False, default=str))  # igual recién hecha que leída del disco
            # solo se guarda si los datos son los mismos que al empezar: con lo que se cambie mientras se calcula (esa carpeta, abierta en
            # otra ventana), la fila de antes se quedaba guardada como si fuera la de ahora. La primera vez lo cambia el propio programa
            # al abrirla (sus tablas, el formato): por eso se intenta dos veces
            if _huella_datos(b.datos) == huella:
                privado.sustituir(cache, json.dumps({"huella": huella, "dia": dia, "fila": fila}, ensure_ascii=False, default=str))
                break
        return fila

    def honorarios(self, que, usuario=None, hoy=None):
        """Lo que el despacho ha facturado y no ha cobrado (`Honorarios.sin_cobrar` o `de_antiguos`). Con usuarios, solo lo ve un titular, como la
        carpeta del despacho (`quien_abre`)."""
        from .honorarios import Honorarios

        if usuario is not None and self.usuarios().get(usuario, {}).get("rol") != "titular":
            return {}
        try:
            return getattr(Honorarios(self), que)(hoy)
        except Exception as e:  # noqa: BLE001 (los honorarios rotos no tapan el tablero)
            from . import fallos

            fallos.apuntar(e, "honorarios en el tablero")
            return {}

    def tablero(self, hoy=None, usuario=None):
        """Toda la cartera de un vistazo (con `usuario`, la suya): por cliente, el próximo plazo con lo que saldrá y lo que queda por mirar.
        Lo que hay que recalcular (cliente nuevo, datos cambiados u otro día), en paralelo si son muchos."""
        lista = self.clientes(usuario)
        filas = {}
        for c in lista:  # lo que ya está calculado y sigue valiendo
            if c["existe"] and not c["roto"]:
                try:
                    if (f := self._guardada(c["clave"], hoy)) is not None:
                        filas[c["clave"]] = f
                except Exception:  # noqa: BLE001 (se verá al calcularlo)
                    pass
        claves = [c["clave"] for c in lista if c["existe"] and not c["roto"] and c["clave"] not in filas]
        if len(claves) >= 8:
            import multiprocessing
            from concurrent.futures import ProcessPoolExecutor

            try:  # «spawn»: procesos limpios, sin heredar los hilos de la pantalla ni del agente
                with ProcessPoolExecutor(max_workers=min(len(claves), os.cpu_count() or 2), mp_context=multiprocessing.get_context("spawn")) as hilos:
                    for clave, fila in zip(claves, hilos.map(_fila_suelta, [(str(self.fichero), k, hoy) for k in claves], chunksize=4)):
                        filas[clave] = fila
            except Exception:  # noqa: BLE001 (sin procesos aparte, se hace aquí mismo)
                pass
        sin_cobrar = self.honorarios("sin_cobrar", usuario, hoy)  # no depende de los datos del cliente: no se guarda
        sale = []
        for c in lista:
            fila = {"clave": c["clave"], "nombre": c["nombre"], **({"honorarios": sin_cobrar[c["clave"]]} if c["clave"] in sin_cobrar else {})}
            if not c["existe"]:
                fila["error"] = "la carpeta no tiene datos del programa"
            elif c["roto"]:
                fila["error"] = _por_que(Estropeada(["negocio.json"]))
            elif c["clave"] in filas:
                fila |= filas[c["clave"]]
            else:
                try:
                    fila |= self._fila_tablero(c["clave"], hoy)
                except Exception as e:  # un cliente roto no tapa a los demás
                    fila["error"] = _por_que(e)
            sale.append(fila)
        return sale
