"""Portal del cliente: una página propia para cada cliente del despacho, con un enlace secreto, donde sube sus facturas y lo que el
despacho le pide, ve lo que le falta por enviar y los próximos impuestos con lo que saldrían.

- El despacho crea el enlace (y puede anularlo); solo se guarda su huella (SHA-256), así que el enlace se ve una vez, al crearlo.
- Lo que se pide al cliente son «peticiones»: las escribe una persona del despacho, o las acepta de las sugerencias del programa (gastos
  de cada mes que faltan, cargos del banco sin factura, extracto sin actualizar) o de las propuestas del agente.
- Lo que sube el cliente va a la carpeta del cliente: las facturas, a su raíz (salen como nuevas para leer; leer con la API la decide el
  despacho, porque cuesta); los extractos y otros ficheros, a «Del cliente».
- El servidor del portal es aparte de la pantalla del despacho y solo sabe hacer esto. Por defecto escucha solo en este ordenador; para
  que el cliente llegue desde fuera hace falta publicarlo detrás de HTTPS (no se hace aquí)."""

import hashlib
import json
import re
import secrets
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from . import privado
from . import extracto
from .extracto import es_xml

FACTURAS = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".webp", ".xml"}
OTROS = {".xls", ".xlsx", ".csv", ".txt", ".n43", ".q43", ".c43", ".aeb", ".asc"}
MAXIMO = 20_000_000  # bytes por fichero
AL_DIA = 200  # ficheros por día y cliente
TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")
RESPUESTAS = 20  # respuestas del cliente a una misma petición
RESPUESTAS_AL_DIA = 100  # y en todo el día, entre todas
MACROS = "_VBA_PROJECT".encode("utf-16-le")  # en el directorio de un .xls con macros
WEB_MAXIMO = 4_000_000  # bytes de un extracto que es una página web: se lee entero para saber si lo es
DEL_CLIENTE = "Del cliente"
PREFIJO = re.compile(r"^portal-\d{8}-\d{6}-(\d+-)?")  # lo que se le pone delante al nombre del fichero que llega


def _extracto_en_web(c):
    """Muchos bancos llaman «.xls» a una página web con la tabla dentro (o al XML de Excel de 2003), y el cliente no lo sabe: vale si es de
    verdad un extracto que el programa sabe leer, y no lleva guiones ni nada incrustado."""
    if (
        len(c) > WEB_MAXIMO
        or not c.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"<")
        or re.search(rb"<\s*(script|iframe|frame|object|embed|applet)\b", c, re.I)
    ):
        return False
    try:
        return bool(extracto.leer(c))
    except extracto.NoCasa:  # lo es, aunque al ir a añadirlo haya que pedirle otro (lo filtró, por ejemplo): se le dice entonces
        return True
    except Exception:  # noqa: BLE001 (no se entiende, o está hecho para que falle)
        return False


def _parece(ext, c):
    """Si el contenido es de verdad lo que dice su extensión, mirando el principio del fichero."""
    if ext == ".pdf":
        return c.startswith(b"%PDF") or b"%PDF" in c[:1024]  # algunos generadores ponen algo antes de la cabecera
    if ext in (".jpg", ".jpeg"):
        return c.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return c.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return c.startswith(b"RIFF") and c[8:12] == b"WEBP"
    if ext == ".heic":
        return c[4:8] == b"ftyp"
    if ext == ".xml":
        return c.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"<")
    if ext == ".xlsx":
        return c.startswith(b"PK\x03\x04") and b"vbaProject.bin" not in c
    if ext == ".xls":  # el formato viejo de Excel: sí, pero sin macros (el despacho podría abrirlo en Excel)
        return (
            MACROS not in c
            if c.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
            else _extracto_en_web(c)
        )
    return (
        b"\0" not in c[:65536] or c[:2] in (b"\xff\xfe", b"\xfe\xff")
    )  # CSV, texto y Norma 43: texto (también el «Unicode» de Excel), no un binario con otro nombre


def _ahora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def huella_enlace(token):
    return hashlib.sha256(token.encode()).hexdigest()


class NoVale(Exception):
    """Lo que manda el cliente no se acepta; el texto es para él."""


class Portal:
    def __init__(self, bandeja):
        self.b = bandeja
        self.f = bandeja.datos / "portal.json"

    @contextmanager
    def _cambiar(self):
        """Lee, deja cambiar y guarda con un cerrojo: la pantalla del despacho y el portal pueden escribir a la vez."""
        with open(self.b.datos / "portal.lock", "w") as cerrojo:
            privado.tomar(
                cerrojo
            )  # espera su turno, también en Windows; se suelta al cerrar el fichero
            d = self.leer()
            yield d
            self.b._escribir("portal.json", d)

    def leer(self):
        return self.b.leido(
            "portal.json", {"enlace": None, "peticiones": [], "subidas": []}
        )

    # --- el despacho ---

    def enlace_nuevo(self, base):
        """Crea un enlace (anula el anterior) y lo devuelve: no se guarda, solo su huella."""
        base = (base or "").strip().rstrip("/")
        if not re.fullmatch(
            r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[A-Za-z0-9._~\-/]*)?", base
        ):
            raise ValueError(
                "La dirección del portal va como http://nombre:8350 o https://portal.ejemplo.es"
            )
        token = secrets.token_urlsafe(32)
        with self._cambiar() as d:
            d["enlace"] = {
                "huella": huella_enlace(token),
                "creado": _ahora(),
                "base": base,
            }
        return f"{base}/p/{token}"

    def anular(self):
        with self._cambiar() as d:
            d["enlace"] = None

    def pedir(self, texto, quien, clave=None):
        """`clave`: la de una sugerencia del programa; con ella, la petición se cierra sola cuando llega lo pedido. Si no se da y el texto
        es el de una sugerencia, se toma la suya."""
        texto = str(texto or "").strip()
        if not 3 <= len(texto) <= 500:
            raise ValueError("La petición va entre 3 y 500 caracteres.")
        if clave is None:
            clave = next(
                (
                    x["clave"]
                    for x in sugerencias(self.b, ver_pedidas=True)
                    if x["texto"] == texto
                ),
                None,
            )
        elif not isinstance(clave, str) or not CLAVE.fullmatch(clave):
            raise ValueError("clave no válida")
        with self._cambiar() as d:
            if any(
                p["texto"] == texto and p["estado"] != "cerrada"
                for p in d["peticiones"]
            ):
                raise ValueError("Esa petición ya está abierta.")
            i = max((p["id"] for p in d["peticiones"]), default=0) + 1
            d["peticiones"].append(
                {
                    "id": i,
                    "texto": texto,
                    "estado": "abierta",
                    "creada": _ahora(),
                    "quien": quien,
                    "respuestas": [],
                    **({"clave": clave} if clave else {}),
                }
            )
        return i

    def repasar(self):
        """Cierra solas las peticiones cuyo motivo ya no existe (llegó la factura de ese mes, el cargo ya está explicado, hay extracto
        más nuevo). Devuelve cuántas. Las escritas a mano no: esas las cierra una persona."""
        abiertas = [
            p
            for p in self.leer()["peticiones"]
            if p["estado"] != "cerrada" and p.get("clave")
        ]
        if not abiertas:
            return 0
        ya = resueltas(self.b, {p["clave"] for p in abiertas})
        hecho = {p["id"]: ya[p["clave"]] for p in abiertas if p["clave"] in ya}
        if hecho:
            with self._cambiar() as d:
                for p in d["peticiones"]:
                    if p["id"] in hecho and p["estado"] != "cerrada":
                        p["estado"], p["cerrada"], p["resuelta"] = (
                            "cerrada",
                            _ahora(),
                            hecho[p["id"]],
                        )
        return len(hecho)

    def sin_contestar(self):
        """Lo pedido que el cliente no ha contestado y sigue haciendo falta: lo que ya ha llegado por otro lado no cuenta, aunque nadie
        haya abierto el portal desde entonces y siga sin cerrar (la cierra `repasar`; aquí solo se mira)."""
        abiertas = [p for p in self.leer()["peticiones"] if p["estado"] == "abierta"]
        ya = resueltas(self.b, {p["clave"] for p in abiertas if p.get("clave")})
        return [p for p in abiertas if p.get("clave") not in ya]

    def mensaje(self, despacho=""):
        """Texto para mandar al cliente por donde se hable con él (correo, mensajería): lo pedido sin contestar. No se envía desde aquí."""
        pendientes = [p["texto"] for p in self.sin_contestar()]
        if not pendientes:
            return ""
        nombre = self.b.negocio.get("nombre", "")
        return "\n".join(
            [
                f"Hola{', ' + nombre if nombre else ''}:",
                "",
                "Para tener tus cuentas al día te pedimos:",
                *(f"- {t}" for t in pendientes),
                "",
                "Puedes subirlo en tu portal, con el enlace que te dimos, o contestar allí si algo no aplica.",
                "",
                "Gracias." + (f"\n{despacho}" if despacho else ""),
            ]
        )

    def cerrar(self, i):
        with self._cambiar() as d:
            p = next((p for p in d["peticiones"] if p["id"] == i), None)
            if p is None:
                raise KeyError(i)
            p["estado"], p["cerrada"] = "cerrada", _ahora()

    # --- el cliente ---

    def subir(self, nombre, contenido, peticion=None, movil=False):
        """Guarda un fichero del cliente. Devuelve el nombre con que queda en la carpeta. `movil`: lo manda desde el suyo quien lleva sus cuentas (`movil`)."""
        suyo = re.sub(r"[^\w .,()+-]", "_", unicodedata.normalize("NFC", str(nombre or "fichero")))[-80:].strip()  # para enseñarlo, con sus tildes
        nombre = (
            re.sub(r"[^A-Za-z0-9._ -]", "_", str(nombre or "fichero"))[-80:].strip()
            or "fichero"
        )
        ext = ("." + nombre.rsplit(".", 1)[-1].lower()) if "." in nombre else ""
        if ext not in FACTURAS | OTROS:
            raise NoVale(
                "Solo se aceptan PDF, fotos (JPG, PNG, HEIC, WEBP), facturas electrónicas (XML) y extractos del banco (Excel, CSV, Norma 43)."
            )
        if not contenido:
            raise NoVale("El fichero está vacío.")
        if len(contenido) > MAXIMO:
            raise NoVale("El fichero pasa de 20 MB.")
        if not _parece(ext, contenido):
            raise NoVale(
                f"El fichero no parece un {ext[1:].upper()} de verdad (o lleva macros)."
                + (
                    " Si es el extracto del banco, descárgalo en CSV, en Excel (.xlsx) o en Norma 43."
                    if ext == ".xls"
                    else ""
                )
            )
        hoy = _ahora()[
            :10
        ]  # el día del mismo reloj con que se apunta «cuando»: con el de aquí, de madrugada el tope no contaba nada
        with self._cambiar() as d:
            if sum(1 for s in d["subidas"] if s["cuando"][:10] == hoy) >= AL_DIA:
                raise NoVale(
                    "Hoy ya se han subido muchos ficheros: prueba mañana o avisa al despacho."
                )
            if peticion is not None and not any(
                p["id"] == peticion and p["estado"] != "cerrada"
                for p in d["peticiones"]
            ):
                raise NoVale("Esa petición ya no está abierta.")
            # un extracto del banco en XML no es una factura electrónica: en la carpeta, saldría como una que no se entiende
            destino = (
                self.b.carpeta
                if ext in FACTURAS and not es_xml(contenido)
                else self.b.carpeta / DEL_CLIENTE
            )
            destino.mkdir(mode=0o700, exist_ok=True)
            sello = datetime.now().strftime("%Y%m%d-%H%M%S")
            final = destino / f"portal-{sello}-{nombre}"
            n = 1
            while final.exists():
                n += 1
                final = destino / f"portal-{sello}-{n}-{nombre}"
            privado.sustituir(final, contenido)  # entero o nada: sin sitio en el disco, quedaba media factura en la carpeta
            d["subidas"].append(
                {
                    "cuando": _ahora(),
                    "fichero": final.name,
                    "nombre": suyo or nombre,  # como lo mandó: para enseñárselo (de «portal-…-2024-factura.pdf» no se sabe qué era suyo)
                    "carpeta": "" if destino == self.b.carpeta else DEL_CLIENTE,
                    "bytes": len(contenido),
                    "peticion": peticion,
                    "movil": movil,
                }
            )
            if peticion is not None:
                p = next(p for p in d["peticiones"] if p["id"] == peticion)
                p["respuestas"].append({"cuando": _ahora(), "fichero": final.name})
                p["estado"] = "respondida"
        if ext == ".xml" and destino == self.b.carpeta:  # la electrónica entra ya: hasta que alguien volvía a abrir la carpeta no se contaba en ningún sitio
            try:
                self.b.meter_electronicas()
            except Exception as e:  # noqa: BLE001 (el fichero ya está guardado: entrará al abrirla)
                from . import fallos

                fallos.apuntar(e, "portal electrónica")
        return final.name

    # --- lo que ha mandado, para el despacho ---

    def donde(self, fichero):
        """Dónde está uno de los ficheros que ha mandado, o None si no está. Solo los apuntados en «subidas»."""
        s = next((s for s in self.leer()["subidas"] if s["fichero"] == fichero), None)
        return self.el_de(s) if s else None

    def el_de(self, s):
        """El fichero de una subida: en la carpeta en que se dejó, y que sea de verdad uno de ahí (no un enlace a otro sitio). None si ya no está."""
        f = self.b.carpeta / (DEL_CLIENTE if s.get("carpeta") else "") / s["fichero"]
        return f if f.name == s["fichero"] and f.is_file() and f.resolve() == f else None

    def mandado(self, sin_añadir=()):
        """Todo lo que ha mandado, de lo más nuevo a lo más viejo, para abrirlo desde la pantalla: «esta», si sigue donde se dejó; «factura», la que salió de él (por si
        no); «sin_anadir», si es un extracto que espera en «Banco» (`recibidos`)."""
        subidas = self.leer()["subidas"]
        with self.b._db() as db:
            leidas = dict(db.execute("SELECT fichero, id FROM facturas").fetchall())
        return [s | {"nombre": nombre_suyo(s), "esta": self.el_de(s) is not None, "factura": leidas.get(s["fichero"], ""),
                     "sin_anadir": s["fichero"] in sin_añadir} for s in subidas[::-1]]

    def visto(self, fichero):
        """Una persona dice que ese fichero no hay que añadirlo en «Banco» (no es un extracto, o ya se ha hecho algo con él)."""
        with self._cambiar() as d:
            s = next((s for s in d["subidas"] if s["fichero"] == fichero and s.get("carpeta")), None)
            if s is None:
                raise KeyError(fichero)
            s["visto"] = _ahora()

    def responder(self, i, texto):
        texto = str(texto or "").strip()[:1000]
        if not texto:
            raise NoVale("Escribe algo.")
        with self._cambiar() as d:
            p = next(
                (
                    p
                    for p in d["peticiones"]
                    if p["id"] == i and p["estado"] != "cerrada"
                ),
                None,
            )
            if p is None:
                raise NoVale("Esa petición ya no está abierta.")
            if p["respuestas"] and p["respuestas"][-1].get("texto") == texto:
                return  # la misma otra vez (dos toques seguidos, o no le llegó que se había recibido): ya está
            hoy = _ahora()[:10]
            if len(p["respuestas"]) >= RESPUESTAS or sum(
                1 for q in d["peticiones"] for r in q["respuestas"] if r["cuando"][:10] == hoy
            ) >= RESPUESTAS_AL_DIA:
                raise NoVale("Ya hay muchas respuestas: escribe a tu gestor por otra vía.")
            p["respuestas"].append({"cuando": _ahora(), "texto": texto})
            p["estado"] = "respondida"

    def para_el_cliente(self, hoy=None):
        """Lo que ve el cliente: su nombre, lo pedido sin cerrar, lo que ha subido y los próximos impuestos con lo que saldrían. Los resúmenes (el 390, el 347…)
        van sin cifra, en «informativos»: el del IVA es el de todo el año, y leía «a pagar» lo que ya había pagado con los trimestres."""
        from .pasos import SE_PAGAN
        from .resumen import ver

        self.repasar()
        d = self.leer()
        r = ver(self.b, hoy=hoy)
        plazos = [
            {
                "fecha": p["fecha"],
                "modelos": p["modelos"],
                # la renta, sin cifra: lo que sale aquí es una estimación, y puede faltarle todo lo que no es del negocio
                "importes": [i for i in p["importes"] if i[0] in SE_PAGAN and i[0] not in ("100", "102")],
                "informativos": [m for m in p["modelos"] if m not in SE_PAGAN],
                "entre": p.get(
                    "entre", 0
                ),  # comunidad de bienes: entre cuántos se paga el 130
                "presentado": p.get("presentado", False),
                "hechos": p.get("hechos", []),  # los que ya se han presentado, si no son todos
                "cargos": p.get(
                    "cargos", []
                ),  # lo que cobra Hacienda en la cuenta sin que se presente nada
            }
            for p in r["plazos"]
        ]
        return {
            "negocio": self.b.negocio.get("nombre", ""),
            "peticiones": [
                {k: p[k] for k in ("id", "texto", "estado", "creada", "respuestas")}
                for p in d["peticiones"]
                if p["estado"] != "cerrada"
            ],
            "subidas": [  # sin lo que manda el despacho desde su propio móvil (`movil`)
                {k: s.get(k, "") for k in ("cuando", "fichero", "nombre")}
                for s in d["subidas"] if not s.get("movil")
            ][:-31:-1],
            "plazos": plazos,
        }


CLAVE = re.compile(
    r"(mes:[A-Z0-9]{1,60}:\d{4}:\d{1,2}(,\d{1,2})*|cargo:\d{1,12}|extracto:\d{4}-\d{2}-\d{2})"
)


def resueltas(b, claves):
    """{clave: por qué ya no hace falta} de lo pedido con esas claves (de `sugerencias`) que ya ha llegado."""
    from .banco import Banco
    from .importes import solo_codigo_nif

    sale = {}
    if not claves:
        return sale
    hay = {
        (
            solo_codigo_nif(f["datos"].get("nif_emisor") or ""),
            (f["datos"].get("fecha") or "")[:7],
        )
        for f in b.todas()
        if f["estado"] != "apartada"
    }
    movimientos = {str(m["id"]): m for m in Banco(b).ver()["movimientos"]}
    for clave in claves:
        tipo, _, resto = clave.partition(":")
        if tipo == "mes":
            nif, año, meses = resto.split(":")
            if all((nif, f"{año}-{int(m):02d}") in hay for m in meses.split(",")):
                sale[clave] = "ya ha llegado la factura"
        elif (
            tipo == "cargo"
        ):  # si ese cargo ya no está (se quitó su extracto y se volvió a meter), no se sabe: la cierra una persona
            if resto in movimientos and movimientos[resto]["estado"] != "mirar":
                sale[clave] = "el cargo ya está explicado"
        elif tipo == "extracto" and any(
            m["fecha"] >= resto for m in movimientos.values()
        ):
            sale[clave] = "ya hay un extracto más nuevo"
    return sale


def sugerencias(b, hoy=None, ver_pedidas=False):
    """Lo que convendría pedir al cliente: [{texto, clave}]. Gastos de cada mes que faltan, cargos del banco sin factura y extracto
    atrasado. La clave dice qué es, para cerrar la petición sola cuando llegue (`resueltas`). Sin `ver_pedidas`, sin lo ya pedido: de
    un proveedor al que le faltan dos meses y ya se pidió uno, solo el otro."""
    from .banco import Banco
    from .importes import solo_codigo_nif
    from .inicio import cierre
    from .mensuales import MESES, faltan

    hoy = hoy or date.today()
    abiertas = [p for p in Portal(b).leer()["peticiones"] if p["estado"] != "cerrada"]
    sale = []
    grupos = {}
    for f in b.todas():
        d = f["datos"]
        if (
            f["estado"] != "apartada"
            and (d.get("fecha") or "")[:4] in (str(hoy.year - 1), str(hoy.year))
            and solo_codigo_nif(d.get("nif_emisor") or "")
        ):
            grupos.setdefault(
                solo_codigo_nif(d["nif_emisor"]), (d["emisor"].strip(), [])
            )[1].append((d["fecha"], d["total"]))
    fin_mes = hoy.replace(day=1) - timedelta(days=1)
    año = hoy.year if hoy.month > 1 else hoy.year - 1
    if cerro := cierre(b, año):  # de después de cerrar no falta nada: se le pedían la luz y el banco de todos los meses siguientes
        fin_mes = min(fin_mes, cerro)
    for nif, (nombre, pagos) in grupos.items():
        meses = faltan(pagos, año, fin_mes)
        pedidos = {
            int(m)
            for p in abiertas
            if (p.get("clave") or "").startswith(f"mes:{nif}:{año}:")
            for m in p["clave"].split(":")[3].split(",")
        }
        nuevos = [m for m in meses if m not in pedidos]
        for cuales in [meses, nuevos] if ver_pedidas else [nuevos]:
            if cuales and any(f[:4] == str(fin_mes.year) for f, _ in pagos):
                sale.append(
                    {
                        "texto": f"Nos falta la factura de {nombre[:200]} de {', '.join(MESES[m - 1] for m in cuales)}.",
                        "clave": f"mes:{nif}:{año}:{','.join(map(str, cuales))}",
                    }
                )
    v = Banco(b).ver()
    for m in v["movimientos"]:
        if (
            m["estado"] == "mirar"
            and (m.get("quien") or not m.get("propuesta"))  # un impuesto, una nómina o una comisión del banco: no hay ninguna factura que pedir
            and m["importe"] < 0
            and m["fecha"] >= (hoy - timedelta(days=120)).isoformat()
        ):
            importe = (
                f"{-m['importe']:,.2f}".replace(",", "_")
                .replace(".", ",")
                .replace("_", ".")
            )
            sale.append({"texto": f"Necesitamos la factura (o saber qué es) del cargo de {importe} € del {m['fecha'][8:]}/{m['fecha'][5:7]}/"
                                  f"{m['fecha'][:4]}: «{m['texto'][:300]}».", "clave": f"cargo:{m['id']}"})  # la petición, hasta 500 en total
    ultimo = max((m["fecha"] for m in v["movimientos"]), default=None)
    if ultimo and ultimo < fin_mes.isoformat():
        d = date.fromisoformat(ultimo) + timedelta(days=1)
        sale.append({"texto": f"Envíanos el extracto del banco desde el {d.day:02d}/{d.month:02d}/{d.year}.", "clave": f"extracto:{d.isoformat()}"})
    if ver_pedidas:
        return sale
    textos, claves = {p["texto"] for p in abiertas}, {p.get("clave") for p in abiertas}
    return [x for x in sale if x["texto"] not in textos and x["clave"] not in claves]


def nombre_suyo(s):
    """Cómo se llamaba el fichero cuando lo mandó: lo subido antes de que se guardara lleva solo el nombre con que quedó."""
    return s.get("nombre") or PREFIJO.sub("", s["fichero"])


def para_el_registro(fichero):
    """Cuál es, sin cómo lo llamó quien lo mandó: en el nombre de una factura van personas, NIF e importes, y el registro del despacho no los lleva."""
    return f"{PREFIJO.match(fichero)[0]}…{Path(fichero).suffix.lower()}"


def recibidos(b, añadidos):
    """Los extractos que han llegado a «Del cliente» y nadie ha añadido en «Banco»: [{fichero, nombre, cuando, movil}], del más viejo al más nuevo. `añadidos`: cómo se
    llaman los que tiene el banco. No se abre ninguno (lo manda alguien de fuera, y esto se mira solo): si uno no es un extracto, se dice al ir a añadirlo."""
    p = Portal(b)
    d = p.leer()
    sin_portal = not d["enlace"] and not d["peticiones"]  # lo de antes de que se apuntara por dónde llegó: sin portal, solo pudo ser desde el móvil de quien lleva las cuentas
    return [{"fichero": s["fichero"], "nombre": nombre_suyo(s), "cuando": s["cuando"], "movil": bool(s.get("movil", sin_portal))} for s in d["subidas"]
            if s.get("carpeta") and not s.get("visto") and s["fichero"] not in añadidos and p.el_de(s)]


def avisos(b):
    """Lo que ha llegado a la carpeta y no está en las cuentas, para los avisos de un trimestre sin presentar: hasta leerlo no se sabe de qué día es."""
    from .banco import Banco
    from .libros import _lista

    sale = []
    if sin_leer := b.una_vez("por_leer", b.por_leer):
        sale.append(("antes", f"Facturas sin leer en la carpeta ({len(sin_leer)}): {_lista(PREFIJO.sub('', f.name) for f in sin_leer)}. Hasta que se lean, en «Facturas», no están "
                              "en las cuentas."))
    if extractos := Banco(b).recibidos():
        sale.append(("antes", f"Extractos recibidos sin añadir en «Banco» ({len(extractos)}): {_lista(x['nombre'] for x in extractos)}. Hasta que se añadan no se ve si falta "
                              "alguna factura."))
    return sale


def buscar(despacho, token):
    """(bandeja, clave) del cliente de ese enlace, o None. Solo se compara la huella del enlace."""
    from .bandeja import Bandeja

    if not TOKEN.match(token or ""):
        return None
    h = huella_enlace(token)
    for clave, c in despacho._leer()["clientes"].items():
        f = Path(c["carpeta"]) / ".facturas" / "portal.json"
        if secrets.compare_digest(_huella_guardada(f), h):
            return Bandeja(c["carpeta"]), clave
    return None


_HUELLAS = {}  # fichero → (cuándo cambió, huella del enlace): sin releer cada portal.json en cada petición


def _huella_guardada(f):
    """La huella del enlace de ese cliente ("" si no tiene). Un portal.json roto no deja sin portal a los demás."""
    try:
        marca = f.stat().st_mtime_ns
    except OSError:
        return ""
    visto = _HUELLAS.get(f)
    if visto and visto[0] == marca:
        return visto[1]
    try:
        h = str((json.loads(f.read_text()).get("enlace") or {}).get("huella", ""))
    except (OSError, ValueError, AttributeError):
        h = ""
    _HUELLAS[f] = (marca, h)
    return h
