"""Las facturas de un negocio: qué se leyó, qué pasa solo y qué ha decidido una persona.

Todo se guarda en `.facturas/`, dentro de la carpeta donde están las facturas; a los ficheros originales no se les toca."""
import glob
import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date
from functools import wraps
from pathlib import Path

from . import a_la_vez, aduana, del_libro, electronica, empezar, isp, recibos, reconocer, recuperar, separar
from .copias import VUELTA
from .comprobar import FECHA_NO_SALE, OTRO_NOMBRE, SIN_IVA, SIN_TU_NIF, VARIOS_NIF, campo, cuentas, es_tique, fecha_impresa, fecha_iso, lleva_el_nif, motivos, nif_de_otro, nombre_de_otro, segun_el_papel, suma
from .cuadrar import arreglar
from .fichas import Fichas, es_el_propio, mismo_nombre
from .importes import cantidad, eur, importes, nif_extranjero, nif_valido, solo_codigo, solo_codigo_nif
from .texto import capa, hechas, imagenes, tipo
from . import privado

FORMATOS = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".webp", ".tif", ".tiff"}
VACIA = {"emisor": "", "nif_emisor": "", "numero_factura": "", "fecha": "", "iva": [], "recargo": 0, "retencion": 0, "total": 0}
ESTADOS = ("revisar", "sola", "aprobada", "apartada")
# {carpeta: {nombre: ((tamaño, fechas de cambio), id)}}: el resumen de cada fichero se hace una vez mientras no cambie. Solo en memoria
_RESUMENES = {}
_DE_DENTRO = {}  # {ruta: ((tamaño, fechas de cambio), id)}: lo mismo, de lo que hay en las carpetas de dentro
_COPIAS = {}  # {(carpeta, nombre, id, números de las electrónicas): si ese fichero es la misma factura que la electrónica que se llama igual}. Solo en memoria
UNA_LECTURA = "es un escaneo leído una sola vez: compara los datos con el papel"
RECUPERADA = "la habías apartado: mira que esté bien y apruébala"
DEL_PROGRAMA = {"trimestres", "Del cliente"}  # las carpetas de dentro donde no hay facturas de nadie
RECIENTE = 2_000_000_000  # ns: lo cambiado hace menos puede estar escribiéndose todavía, y no se da por visto


def carpeta_privada(c):
    """Crea la carpeta (o la deja como esté) y la cierra para los demás usuarios del ordenador: 0700, aunque ya existiera más abierta."""
    return privado.carpeta(c)


def quieta(f):
    """Para lo que solo mira una carpeta (`f(b, …)`): mientras dura, lo que se pide con `b.una_vez` se calcula una vez, aunque lo pidan varios
    (el inicio hacía cuatro veces las cuentas del 4.º trimestre). Dentro no se guarda nada en la carpeta."""
    @wraps(f)
    def g(b, *a, **k):
        if b.visto() is not None:  # ya va dentro de otra
            return f(b, *a, **k)
        b._hilo.visto = {}
        try:
            return f(b, *a, **k)
        finally:
            b._hilo.visto = None
    return g


class Bandeja:
    persona = ""  # quién la tiene abierta en la pantalla, si el despacho tiene usuarios: queda apuntado en lo que decide
    despacho = None  # el fichero del despacho con que se ha abierto, si no es el de siempre (`honorarios.del_despacho`)

    def __init__(self, carpeta):
        self._hilo = threading.local()  # lo de `una_vez`: cada petición de la pantalla va en su hilo
        self._imagenes = {}  # un turno por cada carpeta de imágenes que se prepara
        self.carpeta = Path(carpeta).resolve()
        self.datos = self.carpeta / ".facturas"
        carpeta_privada(self.datos)
        base = self.datos / recuperar.BASE
        if not (base.exists() and base.stat().st_size) and recuperar.hay_copia(self.datos):  # no es una carpeta nueva: se ha perdido, y otra vacía la taparía
            raise recuperar.Estropeada([recuperar.BASE])
        privado.crear_vacio(base)  # si la creara SQLite, sería con la máscara de quien arranca el programa
        from .formato import poner_al_dia

        try:
            with self._db() as db:
                db.execute("""CREATE TABLE IF NOT EXISTS facturas (id TEXT PRIMARY KEY, fichero TEXT, texto TEXT, lectura TEXT,
                    datos TEXT, motivos TEXT, estado TEXT, coste REAL, leida TEXT DEFAULT CURRENT_TIMESTAMP, decidida TEXT)""")
            poner_al_dia(self)  # el formato de los datos: se pone al día (con copia antes) o, si es de un programa más nuevo, no se abre
        except sqlite3.DatabaseError as e:
            if recuperar.de_la_base(e):
                raise recuperar.Estropeada([recuperar.BASE]) from e
            raise

    def _db(self):
        db = sqlite3.connect(self.datos / "facturas.db", timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        return closing(db)

    def leido(self, nombre, vacio):
        """Lo guardado en ese fichero de datos; `vacio` si no está. Si no se puede leer, `recuperar.Estropeada`, que se dice en claro y no es un `ValueError`: se
        tomaba por algo mal escrito en la pantalla."""
        f = self.datos / nombre
        if not f.exists():
            return vacio
        try:
            x = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            x = None
        if not isinstance(x, dict):
            raise recuperar.Estropeada([nombre])
        return x

    def quien(self):
        """Quién la tiene abierta, como va en el registro del despacho."""
        return f"persona:{self.persona}" if self.persona else "persona"

    def visto(self):
        return getattr(self._hilo, "visto", None)

    def una_vez(self, que, hacer):
        """`hacer()`; dentro de una función `quieta`, el mismo resultado cada vez que se pide `que`. Lo que da se lee, no se cambia."""
        visto = self.visto()
        if visto is None:
            return hacer()
        if que not in visto:
            visto[que] = hacer()
        return visto[que]

    @property
    def negocio(self):
        """{nombre, nif} de quien recibe las facturas."""
        return self.leido("negocio.json", {"nombre": "", "nif": ""})

    @negocio.setter
    def negocio(self, n):
        self._escribir("negocio.json", n)

    @property
    def cierres(self):
        """Lo ya presentado: {año: {trimestre: {"facturas": ids, "303": casillas, "130": casillas}}}."""
        return {int(a): {int(t): c for t, c in x.items()} for a, x in self.leido("cierres.json", {}).items()}

    @cierres.setter
    def cierres(self, c):
        self._escribir("cierres.json", c)

    @property
    def meses_303(self):
        """Los 303 mensuales ya presentados (SII): {año: {periodo: {"lineas": claves, "303": casillas}}}."""
        return {int(a): x for a, x in self.leido("meses-303.json", {}).items()}

    @meses_303.setter
    def meses_303(self, c):
        self._escribir("meses-303.json", c)

    @property
    def otros_presentados(self):
        """Lo presentado que no va con el trimestre, y qué día se marcó: {año: {"190" | "369 2T" | "349 04"…: "AAAA-MM-DD"}} (`cuentas.presentar_aparte`).
        Con lo que decía, para saber si luego cambia, {"dia", …}: el 111 y el 115 del 4.º trimestre («casillas») y el 190, el 180, el 184 y el 347
        («declarado», `sustitutivas`), el 349 de un mes («349», `intracomunitarias.foto`) y el 200 y los 202 de una sociedad («declarado», `sociedades.foto`)."""
        return {int(a): x for a, x in self.leido("otros-presentados.json", {}).items()}

    @otros_presentados.setter
    def otros_presentados(self, c):
        self._escribir("otros-presentados.json", c)

    @property
    def bienes(self):
        """Bienes de inversión, tal cual se escribieron: {"version", "lista"}. Valen para todos los años."""
        return self.leido("bienes.json", {"version": 0, "lista": []})

    @bienes.setter
    def bienes(self, b):
        self._escribir("bienes.json", b)

    @property
    def terceros(self):
        """Lo escrito a mano para los ficheros del año: {"version", "provincias": {nif: código} y "locales" del 347, "declarante": {nombre,
        telefono, contacto…} (para todos los ficheros) y "perceptores": {nif: {año: datos}} del 190 y el 180 (`informativas`)}."""
        return self.leido("terceros.json", {"version": 0, "provincias": {}, "declarante": {}})

    @terceros.setter
    def terceros(self, t):
        self._escribir("terceros.json", t)

    @property
    def subcuentas(self):
        """El número de la subcuenta de cada proveedor y cliente al pasar el diario a otro programa: {"terceros": {nif: número}}."""
        return self.leido("subcuentas.json", {"terceros": {}})

    @subcuentas.setter
    def subcuentas(self, s):
        self._escribir("subcuentas.json", s)

    def para_provincias(self):
        """[(nif, texto, código postal de la electrónica)] de lo dado por bueno: de ahí se propone la provincia de cada proveedor."""
        with self._db() as db:
            filas = db.execute("SELECT texto, datos, lectura FROM facturas WHERE estado IN ('sola', 'aprobada')").fetchall()
        return [(solo_codigo_nif(json.loads(r["datos"]).get("nif_emisor", "")), r["texto"] or "", (json.loads(r["lectura"]).get("ficha") or {}).get("cp_emisor", ""))
                for r in filas]

    @property
    def tesoreria(self):
        """Lo escrito a mano para la previsión: saldo, su fecha y la reserva que se quiere tener."""
        return self.leido("tesoreria.json", {"saldo": "", "fecha": "", "colchon": ""})

    @tesoreria.setter
    def tesoreria(self, t):
        self._escribir("tesoreria.json", t)

    def hoja(self, año):
        """Lo que se ha escrito a mano de ese año, tal cual: lo entiende `apuntes.leer`. De un año sin nada escrito, lo que sigue como en
        el último que lo tenga (`empezar.desde`), con la versión 0: se guarda entero con lo primero que se escriba."""
        if (hoja := self.leido(f"apuntes-{año}.json", None)) is not None:
            return hoja
        escritos = (x.stem.removeprefix("apuntes-") for x in self.datos.glob("apuntes-*.json"))
        de = max((int(a) for a in escritos if a.isdigit() and int(a) < int(año)), default=None)
        if de is None:
            return empezar.vacia()
        hoja = self.hoja(de)
        for _ in range(min(int(año) - de, 3)):  # año por año: lo «de este año» es lo «del anterior» solo en el siguiente
            hoja = empezar.desde(hoja, de)
        return hoja

    @contextmanager
    def turno(self):
        """Para leer la hoja de un año, cambiarla y guardarla de una en una también entre programas: dos ordenadores con la misma carpeta de red guardan solos a cada momento, y
        lo de uno podía quedarse sin lo que el otro acababa de escribir. Dentro de este programa ya van por orden (`cuentas._turno`)."""
        privado.crear_vacio(f := self.datos / "hojas.lock")
        with open(f, "r+") as cerrojo:
            try:
                privado.tomar(cerrojo)
            except OSError:  # una carpeta donde el sistema no da cerrojos (algunas de red)
                pass
            yield

    def guardar_hoja(self, año, hoja):
        tocado = a_la_vez.apuntar(self.leido(f"apuntes-{año}.json", {}), hoja, self.persona) if self.persona or hoja.get("tocado") else {}
        self._escribir(f"apuntes-{año}.json", {k: v for k, v in hoja.items() if k != "tocado"} | ({"tocado": tocado} if tocado else {}))

    def _escribir(self, nombre, contenido):
        """Entero o nada: un corte a medias no puede dejar el fichero roto. Datos del cliente: solo para quien usa el programa."""
        if isinstance(contenido, dict) and "version" in contenido and (self.datos / VUELTA).exists() and not (self.datos / nombre).exists():
            # la primera vez que se escribe después de volver a una copia que no lo tenía: ninguna ventana de antes puede tener este número
            try:
                ultima = int(json.loads((self.datos / VUELTA).read_text(encoding="utf-8"))["version"])
            except (OSError, ValueError, KeyError, TypeError):  # estropeado: no es un dato de nadie, y sin esto no se podía guardar nada nuevo. Uno que no ha tenido ninguna
                ultima = int(time.time())
            contenido = contenido | {"version": max(contenido["version"], ultima + 1)}
        privado.sustituir(self.datos / nombre, json.dumps(contenido, ensure_ascii=False))

    def nuevas(self, menos=()):
        """(id, fichero) de lo que hay en la carpeta sin leer. El mismo fichero con otro nombre no cuenta. `menos`: los que ya se sabe que están leídos."""
        gemelas = None
        for i, f in self._sin_leer(FORMATOS, menos):
            if gemelas is None:  # una vez, y solo si hay algo: es cargar todas las lecturas
                gemelas = self._electronicas()
            if not self._es_su_copia(i, f, gemelas.get(f.stem)):
                yield i, f

    @property
    def con_las_de_dentro(self):
        """Si se leen también las que están en carpetas de dentro, donde están: lo dice la persona una vez (`leer_las_de_dentro`)."""
        return bool(self.leido("carpetas.json", {}).get("dentro"))

    def leer_las_de_dentro(self):
        self._escribir("carpetas.json", {"dentro": True})

    def de_dentro(self, maximo=2000):
        """{"cuantas", "donde"}: los documentos de las carpetas de dentro que no están guardados, mientras no se diga que se lean. Quien tiene sus papeles ordenados por meses veía
        «ninguna factura», y nada le decía por qué. Con más de `maximo` no se sigue mirando: es que se ha elegido una carpeta que no es la de las facturas."""
        if self.con_las_de_dentro:
            return {"cuantas": 0, "donde": []}
        with self._db() as db:
            vistas = {r["id"] for r in db.execute("SELECT id FROM facturas")} | set(del_libro.papeles(db).values())
        vistas |= {i for _, i in _RESUMENES.get(self.carpeta, {}).values()}
        donde, n = Counter(), 0
        for f in _de_dentro(self.carpeta):
            if f.suffix.lower() in FORMATOS | electronica.FORMATOS:
                n += 1
                if n > maximo:
                    break
                if (i := _de_uno_de_dentro(f)) not in vistas:
                    vistas.add(i)
                    donde[f.relative_to(self.carpeta).parent.as_posix()] += 1
        return {"cuantas": sum(donde.values()), "donde": sorted(donde)}

    def por_leer(self):
        """Los ficheros de `nuevas`, sin abrir los que están como cuando se leyeron (se llaman igual y no han cambiado desde entonces): lo pide el tablero de cada
        cliente del despacho, y para saber cuál es cada uno habría que leer del disco todas sus facturas."""
        with self._db() as db:
            leidos = dict(db.execute("SELECT fichero, CAST(strftime('%s', MAX(leida)) AS INTEGER) FROM facturas GROUP BY fichero").fetchall())
        iguales = {f.name for f in self.carpeta.iterdir() if leidos.get(f.name) and f.is_file() and max((s := f.stat()).st_mtime, s.st_ctime) < leidos[f.name]}
        return [f for _, f in self.nuevas(iguales)]

    def coste_medio(self):
        """Dólares que costó de media leer cada factura con la API; 0 si no se ha leído ninguna así."""
        with self._db() as db:
            return round(db.execute("SELECT AVG(coste) FROM facturas WHERE coste > 0").fetchone()[0] or 0, 4)

    def con_gemela(self):
        """Nombres que ya están como factura electrónica: «luz.pdf» no hace falta leerla si está «luz.xml»."""
        return set(self._electronicas())

    def _electronicas(self):
        """{nombre sin extensión: [lo que trae cada factura electrónica de ese fichero]}."""
        with self._db() as db:
            filas = db.execute("SELECT fichero, lectura FROM facturas").fetchall()
        sale = {}
        for r in filas:
            if (l := json.loads(r["lectura"])).get("electronica") and l["leido"]:
                sale.setdefault(Path(r["fichero"]).stem, []).append(l["leido"])
        return sale

    def _es_su_copia(self, i, f, electronicas):
        """Si ese fichero es la misma factura que la electrónica que se llama igual y no hace falta leerlo. Antes bastaba el nombre: un
        PDF de otro proveedor que se llamara como un XML no se leía nunca ni contaba como pendiente. Ahora, si el PDF lleva texto,
        tiene que nombrar esa factura (su número, o el NIF de quien la emite y su total); el que no lleva texto (un escaneo, una foto)
        se sigue dando por su copia: no se puede saber sin leerlo."""
        if not electronicas:
            return False
        clave = (self.carpeta, f.name, i, tuple(sorted(str(d.get("numero_factura")) for d in electronicas)))  # si el XML cambia, se mira otra vez
        if clave not in _COPIAS:
            _COPIAS[clave] = _la_nombra(capa(f), electronicas)
        return _COPIAS[clave]

    def tiene(self, i):
        """Si ya está guardada (leída o no), o si ese fichero es el documento de una que vino de un libro (`del_libro`)."""
        with self._db() as db:
            return db.execute("SELECT 1 FROM facturas WHERE id = ?", (i,)).fetchone() is not None or i in del_libro.papeles(db).values()

    def _sin_leer(self, formatos, menos=()):
        """(id, fichero) de cada uno que hay en la carpeta de esos formatos y no está guardado. `menos`: nombres que no hace falta mirar."""
        with self._db() as db:
            vistas = {r["id"] for r in db.execute("SELECT id FROM facturas")} | set(del_libro.papeles(db).values())
        antes = _RESUMENES.get(self.carpeta, {})
        ahora = {n: x for n, x in antes.items() if Path(n).suffix.lower() not in formatos}  # los de otros formatos no se miran aquí
        for f in sorted(self.carpeta.iterdir()):
            if f.name in menos:
                if f.name in antes:  # su resumen, si ya se hizo, sigue valiendo
                    ahora[f.name] = antes[f.name]
            elif f.is_file() and not f.name.startswith(".") and f.suffix.lower() in formatos:
                marca, i = _resumen(f, antes)
                if time.time_ns() - marca[1] > RECIENTE:
                    ahora[f.name] = (marca, i)
                if i not in vistas:
                    vistas.add(i)
                    yield i, f
        _RESUMENES[self.carpeta] = ahora  # sin los que ya no están
        if self.con_las_de_dentro:
            for f in _de_dentro(self.carpeta):
                if f.suffix.lower() in formatos and (i := _de_uno_de_dentro(f)) not in vistas:
                    vistas.add(i)
                    yield i, f

    def meter_electronicas(self):
        """Lee las facturas electrónicas nuevas y da su documento a las que vinieron de un libro (`del_libro`). No usa la API. Devuelve cuántas electrónicas eran."""
        n = 0
        for i, f in self._sin_leer(electronica.FORMATOS | {".pdf"}):
            if f.suffix.lower() == ".pdf":  # un PDF solo entra aquí si lleva dentro la factura electrónica (Factur-X)
                crudo = electronica.dentro_del_pdf(f)
                if crudo is None:
                    continue
            else:
                crudo = f.read_bytes()
            try:
                lecturas = electronica.leer(crudo)
            except electronica.NoSeEntiende as e:
                lecturas = [{"leido": None, "avisos": [str(e)]}]
            for k, l in enumerate(lecturas):  # un fichero puede traer varias facturas
                clave = i if k == 0 else hashlib.sha256(f"{i}-{k}".encode()).hexdigest()[:24]
                lectura = {**l, "electronica": True, "contraste": None, "coste": 0}
                if not del_libro.dar_papel(self, clave, f, "", lectura):
                    self._insertar(clave, f, "", lectura)
                n += 1
        if del_libro.enganchar(self) or n:
            self.repasar()
        return n

    def electronica(self, i):
        """Lo que trae una factura electrónica, para enseñarla; None si no lo es."""
        with self._db() as db:
            r = db.execute("SELECT lectura FROM facturas WHERE id = ?", (i,)).fetchone()
        l = json.loads(r["lectura"]) if r else {}
        return {k: l[k] for k in ("leido", "cliente", "ficha")} if l.get("electronica") and l["leido"] else None

    def guardar(self, i, fichero, texto, lectura):
        """Lo que se acaba de leer. Si es el documento de una que vino de un libro, se queda con ella (`del_libro`)."""
        if not del_libro.dar_papel(self, i, fichero, texto, lectura):
            self._insertar(i, fichero, texto, lectura)
        self.repasar()

    def _insertar(self, i, fichero, texto, lectura):
        with self._db() as db:
            db.execute("INSERT INTO facturas (id, fichero, texto, lectura, datos, motivos, estado, coste) VALUES (?,?,?,?,?,?,?,?)",
                       (i, Path(fichero).name, texto, json.dumps(lectura), "{}", "[]", "revisar", lectura.get("coste", 0)))

    def releer(self, reglas=False):
        """Olvida las que quedaron como «no se pudo leer» y nadie ha decidido: vuelven a estar sin leer, para intentarlo otra vez (el
        lector falló con todas, o ahora hay otro mejor). No tenían datos: no se pierde nada (las que una persona copió a mano, apartó y
        ha recuperado sí los tienen, y se quedan). `reglas`: también las que se leyeron sin modelo y están por revisar. Da cuántas eran."""
        with self._db() as db:
            ids = [(r["id"],) for r in db.execute("SELECT id, lectura FROM facturas WHERE estado = 'revisar'").fetchall()
                   if (not (l := json.loads(r["lectura"])).get("leido") or reglas and l.get("por") == "reglas")
                   and not l.get("electronica") and not l.get("a_mano")]
            db.executemany("DELETE FROM facturas WHERE id = ?", ids)
        return len(ids)

    def _lo_sabido(self, db, menos=""):
        """(NIF y nombre del negocio, fichas de los proveedores, recibos, exentas, quién cobra sin IVA): lo que hace falta para leer y comprobar las
        demás. De las aprobadas (sin la de id `menos`), que son las que ha visto una persona."""
        negocio = self.negocio
        nif = solo_codigo_nif(negocio["nif"])
        fichas, aprobados, exentas, sin_iva = Fichas(), [], [], set()
        for r in db.execute("SELECT * FROM facturas WHERE estado = 'aprobada' AND id != ? ORDER BY decidida DESC", (menos,)):
            l, d = _lectura(r), json.loads(r["datos"])
            if aduana.es_dua(d["numero_factura"]) or l.get("libro") and not l.get("papel"):  # no enseña nada de ningún proveedor (o aún no está su documento)
                continue
            leido = _recibo(l, r["texto"], nif)
            if leido:  # su número lo pone el programa: no enseña cómo son las facturas de nadie
                aprobados.append((leido, r["texto"], d))
            elif d["numero_factura"] and (nif_valido(d["nif_emisor"]) or nif_extranjero(d["nif_emisor"])):
                fichas.aprender(d, r["texto"])
                if l.get("electronica") and d["iva"] and not any(x["tipo"] or x["cuota"] for x in d["iva"]):
                    sin_iva.add(solo_codigo_nif(d["nif_emisor"]))  # electrónica sin IVA de este proveedor, ya dada por buena
                if not l.get("electronica") and not l.get("escaneo") and not any(x["tipo"] or x["cuota"] for x in d["iva"]):
                    exentas.append((r["texto"], d))
        return nif, negocio.get("nombre") or "", fichas, aprobados, exentas, sin_iva

    def _que_dice(self, l, texto, fichero, sabido, presentada=False):
        """(datos, motivos de revisión) de una lectura con lo que se sabe hoy. `presentada`: ya pasó sola en un trimestre que se ha presentado."""
        nif, propio, fichas, aprobados, exentas, sin_iva = sabido
        reglas = l.get("por") == "reglas"
        if reglas:  # sin modelo no cuesta nada leerla otra vez, y de un proveedor que ya se conoce se lee mejor
            l = {**l, "leido": reconocer.leer(texto, nif, propio, fichas)}
        d, m = VACIA, ["no se pudo leer"]
        if l.get("electronica"):
            d, m = (l["leido"], electronica.motivos(l, nif)) if l["leido"] else (VACIA, ["no se pudo leer", *l["avisos"]])
            if m in ([electronica.COMPRA_UE], [electronica.SIN_IVA], [isp.MOTIVO]) and solo_codigo_nif(d["nif_emisor"]) in sin_iva:
                m = []  # otra sin IVA de un proveedor al que ya se le aprobó una así (la cuota del colegio, la compra en la UE)
        elif aduana.es_documento(texto, l.get("leido")):
            d = aduana.leer(texto, l.get("leido"))
            m = aduana.motivos(d, texto, bool(l.get("escaneo")))
        elif recibo := _recibo(l, texto, nif):
            d = recibos.como_otro(recibo, texto, aprobados)
            sale = fecha_impresa(recibo["fecha"], texto)
            d, m = (d, []) if d else (recibos.proponer(recibo, texto), [recibos.AVISO, *([] if sale else [FECHA_NO_SALE])])
        elif l.get("leido"):
            d = fichas.completar(arreglar(l["leido"], texto, nif), propio)
            otra = fichas.completar(arreglar(l["contraste"], texto, nif), propio) if l.get("contraste") else None
            una = l.get("escaneo") and not otra
            if not presentada and es_tique(d, texto, nif, bool(l.get("escaneo"))):  # de lo presentado no se cambia sola ninguna cuenta
                d = {**d, "tique": True}
            m = [x for x in motivos(d, texto, nif, l["visto"], otra, fichas, propio, reglas and not una) if not (presentada and x.startswith(OTRO_NOMBRE))]
            if aduana.es_dua(d["numero_factura"]):  # la factura de la agencia que trajo la mercancía, con el número del documento de la aduana
                d, m = {**d, "numero_factura": ""}, [aduana.OTRO_NUMERO, *(x for x in m if "número" not in x)]
            if m == [SIN_IVA] and not l.get("escaneo") and (numero := recibos.exenta_como_otra(d, texto, exentas)):
                d, m = {**d, "numero_factura": numero}, []
            if una:
                m.append(UNA_LECTURA)
        if not l.get("electronica") and (varias := separar.motivo(fichero, texto, l, nif, d["numero_factura"])):
            m = [varias, *(x for x in m if x != VARIOS_NIF)]  # los NIF son de las otras
        if l.get("recuperada"):  # una persona la apartó: no pasa sola aunque no haya nada que decir de ella
            d, m = (l["a_mano"], [RECUPERADA]) if l.get("a_mano") else (d, [RECUPERADA, *m])
        return d, m

    def por_reglas(self, i, fichero, texto, mas=None):
        """(lectura sin ningún modelo, si no hay nada que mirar en ella). `mas`: lo que se guarda con ella (`escaneo`, `paginas`…)."""
        l = {"leido": None, "contraste": None, "visto": False, "coste": 0, "por": "reglas", **(mas or {})}
        with self._db() as db:
            sabido = self._lo_sabido(db)
            d, m = self._que_dice(l, texto, Path(fichero).name, sabido)
            vivas = [] if m else [_viva(r) for r in db.execute("SELECT * FROM facturas WHERE estado != 'apartada'")]
        l["leido"] = reconocer.leer(texto, *sabido[:3])
        return l, not m and not _repetida(i, d, vivas, False)

    def repasar(self):
        """Vuelve a comprobar lo que nadie ha decidido, con lo que se sabe ahora. Devuelve las que han pasado a pasar solas."""
        pasan, hechas = [], []
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            sabido, presentadas = self._lo_sabido(db), {i for ts in self.cierres.values() for c in ts.values() for i in (*c.get("facturas", ()), *c.get("tardias", ()))}
            for r in db.execute("SELECT * FROM facturas WHERE estado IN ('revisar', 'sola')").fetchall():
                l = _lectura(r)
                hechas.append((r, *self._que_dice(l, r["texto"], r["fichero"], sabido, r["estado"] == "sola" and r["id"] in presentadas), bool(l.get("electronica"))))
            # las repetidas se buscan al final, con los números ya arreglados
            vivas = [(r["id"], r["fichero"], d, e) for r, d, _, e in hechas]
            firmes = [_viva(r) for r in db.execute("SELECT * FROM facturas WHERE estado = 'aprobada'")]
            for r, d, m, e in hechas:
                # entre la electrónica y su PDF sin decidir, la que sobra es el PDF
                m += _repetida(r["id"], d, [v for v in vivas if not e or v[3]] + firmes, e)
                estado = "revisar" if m else "sola"
                db.execute("UPDATE facturas SET datos = ?, motivos = ?, estado = ? WHERE id = ?",
                           (json.dumps(d), json.dumps(m), estado, r["id"]))
                if estado == "sola" and r["estado"] == "revisar":
                    pasan.append(r["id"])
            db.execute("COMMIT")
        return pasan

    def repetida(self, i, d):
        with self._db() as db:
            vivas = [_viva(r) for r in db.execute("SELECT * FROM facturas WHERE estado != 'apartada'")]
        return _repetida(i, d, vivas, any(v[3] for v in vivas if v[0] == i))

    def _de_quien_es(self, db, i, d, texto):
        """El aviso de que el NIF es de un proveedor conocido y el nombre, de otro, o al revés (`comprobar.nombre_de_otro`, `nif_de_otro`). Con las demás aprobadas: la propia no dice de
        quién es, que puede ser lo que se está corrigiendo. Se pregunta con cada casilla que se toca: lo corriente, que ese nombre ya vaya con ese NIF o no se conozca a ninguno, no cuesta."""
        nif, nombre = solo_codigo_nif(d["nif_emisor"]), d["emisor"].strip()
        vistos = [(r["id"], solo_codigo_nif(x["nif_emisor"]), x["emisor"]) for r in db.execute("SELECT id, datos FROM facturas WHERE estado = 'aprobada'") for x in [json.loads(r["datos"])]]
        if not nif or not nombre or any((n, e) == (nif, nombre) for _, n, e in vistos) or not any(k != i and (n == nif or mismo_nombre(e, nombre)) for k, n, e in vistos):
            return ""
        fichas = self._lo_sabido(db, i)[2]
        return nombre_de_otro(d, texto, fichas) or nif_de_otro(d, fichas)

    def segun_el_papel(self, i, d):
        """Los avisos de lo que la factura dice y no está en los datos que se dan por buenos (`comprobar.segun_el_papel`): una tecla de más en la
        fecha la manda a otro trimestre. Con el texto de verdad de un PDF; una electrónica lo dice en su sitio."""
        with self._db() as db:
            r = db.execute("SELECT texto, lectura FROM facturas WHERE id = ?", (i,)).fetchone()
            if not r or len(r["texto"] or "") < 40:
                return []
            l = json.loads(r["lectura"])
            if l.get("electronica"):
                return []
            ajeno = self._de_quien_es(db, i, d, r["texto"])
        if aduana.es_dua(d["numero_factura"]) or aduana.lo_es(r["texto"]):
            return aduana.dudas(d, r["texto"], bool(l.get("escaneo")))
        nif, escaneo = self.negocio.get("nif") or "", bool(l.get("escaneo"))
        return (["ese nombre es el tuyo, no el del proveedor"] if es_el_propio(d["emisor"], self.negocio.get("nombre") or "") else
                [ajeno] if ajeno else []) + (
            [m] if not escaneo and (m := otro_total_en_el_papel(d, r["texto"], nif)) else []) + (
            [SIN_TU_NIF] if not d.get("tique") and es_tique(d, r["texto"], nif, escaneo) else []) + segun_el_papel(d, r["texto"], escaneo)

    def puede_ser_tique(self, i, d):
        """Si la pantalla pregunta por ello: en el papel no se ve el NIF del negocio (también en una foto que no se lee), o no lleva el IVA aparte, que sin eso tampoco se deduce
        (art. 97.Tres de la Ley del IVA)."""
        with self._db() as db:
            r = db.execute("SELECT texto, lectura FROM facturas WHERE id = ?", (i,)).fetchone()
        l, texto, nif = json.loads(r["lectura"]), r["texto"] or "", solo_codigo_nif(self.negocio.get("nif"))
        if l.get("electronica") or l.get("libro") and not l.get("papel") or "arancel" in d or aduana.lo_es(texto) or nif_extranjero(d["nif_emisor"]) and not nif_valido(d["nif_emisor"]):
            return False
        return not d["iva"] or bool(nif) and not lleva_el_nif(nif, texto, bool(l.get("escaneo")))

    def todas(self):
        """Todas, como las ve la pantalla. La fecha sale siempre como AAAA-MM-DD o vacía: una carpeta leída antes de que se comprobara
        puede traerla como venía impresa («05/11/2026») o sin sentido, y entonces lo no decidido se repasa (lo que se queda sin fecha
        deja de pasar solo); con una vez basta."""
        for _ in range(2):
            with self._db() as db:
                filas = db.execute("SELECT * FROM facturas ORDER BY fichero").fetchall()
            raras = []
            todas = [self._publica(r, raras) for r in filas]
            if not raras:
                break
            self.repasar()
        return aduana.casar(todas)

    def textos(self, ids):
        """{id: texto de la factura}, para las que hay que mirar dentro."""
        ids = list(ids)
        if not ids:
            return {}
        with self._db() as db:
            return {r["id"]: r["texto"] or "" for r in db.execute(f"SELECT id, texto FROM facturas WHERE id IN ({', '.join('?' * len(ids))})", ids)}

    @staticmethod
    def _publica(r, raras=None):
        """`raras`: ahí se apuntan las no decididas cuya fecha guardada no es una fecha de verdad."""
        lectura = json.loads(r["lectura"])
        otra, recibo = lectura.get("contraste") or {}, lectura.get("recibo")  # `recibo`: el de una compra a un agricultor, hecho aquí (`agrarios`), y de qué clase
        d = json.loads(r["datos"])
        if dua := "arancel" in d or aduana.es_dua(d.get("numero_factura")):
            d = aduana.completo(d)
        if d.get("fecha") and (buena := fecha_iso(d["fecha"])) != d["fecha"]:
            d["fecha"] = buena
            if raras is not None and r["estado"] in ("revisar", "sola"):
                raras.append(r["id"])
        iguales = {"numero_factura": solo_codigo, "nif_emisor": solo_codigo_nif}
        distinta = {k: otra[k] for k in ("numero_factura", "nif_emisor", "fecha", "total")
                    if not dua and otra.get(k) and iguales.get(k, str)(otra[k]) != iguales.get(k, str)(d[k])}
        # dice que el IVA lo declara quien la recibe: lo usa `apuntes.de_facturas` (`isp.tipo`). Solo se mira en las que traen algo sin IVA
        algo_sin_iva = d and not dua and any(not l["tipo"] and not l["cuota"] for l in d.get("iva") or [{"tipo": 0, "cuota": 0}])
        declaro = algo_sin_iva and isp.menciona(r["texto"], r["lectura"])
        # lo que dice de la aduana la factura de quien trajo la mercancía: con eso se casa con su DUA (`aduana.casar`)
        de_aduana = algo_sin_iva and d.get("total") and aduana.lo_que_dice(r["texto"], r["lectura"], d)
        # quién la decidió y cuándo, y lo que la pantalla devuelve al decidir otra vez, por si entretanto lo ha hecho otra persona (`a_la_vez`)
        decidida = {"marca": m, "decidida": r["decidida"], "decidio": lectura.get("decidio", "")} if (m := a_la_vez.marca(r)) else {}
        return {"id": r["id"], "fichero": r["fichero"], "estado": r["estado"], "datos": d, "otra_lectura": distinta, **decidida, **({"isp": True} if declaro else {}),
                **({"dua": True} if dua else {}), **({"aduana": de_aduana} if de_aduana else {}), **({"recibo": recibo} if recibo else {}),
                **({"reglas": True} if lectura.get("por") == "reglas" else {}),  # leída sin ningún modelo (`reconocer`)
                **({"sin_ocr": True} if lectura.get("sin_ocr") else {}),  # una foto, y en el ordenador no había con qué sacar su texto
                **({"del_libro": True} if lectura.get("libro") and not lectura.get("papel") else {}),
                **({"no_cuadra": True} if lectura.get("no_cuadra") else {}),  # su documento no dice el total del libro del que vino (`del_libro.poner_papel`)
                **({"ajeno": True} if (lectura.get("libro") or {}).get("ajeno") else {}),  # de otro país de la UE y con el IVA de allí, según el libro (`del_libro`)
                "motivos": [{"texto": m, "campo": campo(m)} for m in json.loads(r["motivos"])], "separada": lectura.get("separada") or []}

    def una(self, i):
        """Esa factura, como sale en `todas`."""
        with self._db() as db:
            r = db.execute("SELECT * FROM facturas WHERE id = ?", (i,)).fetchone()
        if r is None:
            raise KeyError(i)
        return self._publica(r)

    def decidir(self, i, estado, datos=None, separada=None, visto=None):
        """Lo que dice una persona. Devuelve las facturas que, gracias a eso, ahora pasan solas. `separada`: los ficheros que han salido
        de esta, que llevaba varias facturas y por eso se aparta. `visto`: la marca que tenía la pantalla (`a_la_vez.marca`); si ya es otra, no se
        toca nada y sale `a_la_vez.Cambiada`, salvo que se pida lo mismo que ya hay.

        Los datos de lo que no está aprobado se rehacen con la lectura cada vez que se repasa: los que una persona corrigió y aprobó se
        guardan aparte (`a_mano`) al apartarla, para que al recuperarla vuelvan esos y no los de la lectura. Y la recuperada
        (`recuperada`) queda siempre por revisar: apartar una por error y recuperarla la dejaba pasando sola con la lectura sin corregir."""
        if estado not in ("aprobada", "apartada", "revisar") or (estado == "aprobada") != (datos is not None):
            raise ValueError(estado)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            r = db.execute("SELECT * FROM facturas WHERE id = ?", (i,)).fetchone()
            if r is None:
                raise KeyError(i)
            l = json.loads(r["lectura"])
            if visto is not None and visto != a_la_vez.marca(r):
                if estado == ("revisar" if r["estado"] == "sola" else r["estado"]) and (datos is None or datos == json.loads(r["datos"])) and not separada:
                    return []  # ya está como se pide
                raise a_la_vez.Cambiada(l.get("decidio"), r["decidida"], self._publica(r))
            if estado == "aprobada":
                l = {k: v for k, v in l.items() if k not in ("a_mano", "recuperada", "no_cuadra")} | ({"mirada": True} if l.get("libro") else {})  # de un libro, y ya dicha (`del_libro.comparar`)
            else:
                l |= {"a_mano": json.loads(r["datos"])} if r["estado"] == "aprobada" else {}
                l |= {"recuperada": True} if estado == "revisar" else {}
                l |= {"separada": separada} if separada else {}
            l = {k: v for k, v in l.items() if k != "decidio"} | ({"decidio": self.persona} if self.persona else {})
            db.execute("UPDATE facturas SET estado = ?, datos = ?, lectura = ?, decidida = CURRENT_TIMESTAMP WHERE id = ?",
                       (estado, json.dumps(datos) if datos else r["datos"], json.dumps(l), i))
            db.execute("COMMIT")
        return [x for x in self.repasar() if x != i]

    def fichero(self, i):
        """Dónde está el fichero de esa factura (`donde_esta`). El de una que vino de un libro es el que se le ha dado, que tiene otro id."""
        with self._db() as db:
            nombres, suyos = dict(db.execute("SELECT id, fichero FROM facturas").fetchall()), del_libro.papeles(db)
        return donde_esta(self.carpeta, suyos.get(i, i), {suyos.get(k, k): n for k, n in nombres.items()})

    def por_mirar(self, ids):
        """Cuántas de esas están por revisar."""
        with self._db() as db:
            return len({r["id"] for r in db.execute("SELECT id FROM facturas WHERE estado = 'revisar'")} & set(ids))

    def vacia(self):
        """Si no hay ninguna factura, ni leída ni por leer."""
        with self._db() as db:
            return not db.execute("SELECT 1 FROM facturas LIMIT 1").fetchone() and not any(self.nuevas())

    def donde_ya(self, i):
        """El fichero de la carpeta que lleva dentro eso mismo (`i`, su id), leído o sin leer; None si no está."""
        f = next((f for j, f in self._sin_leer(FORMATOS | electronica.FORMATOS) if j == i), None)
        if f is None:
            with self._db() as db:
                suya = db.execute("SELECT id FROM facturas WHERE id = ?", (i,)).fetchone() or next(((k,) for k, papel in del_libro.papeles(db).items() if papel == i), None)
            f = self.fichero(suya[0]) if suya else None
        return f if f and f.is_file() else None

    def paginas(self, i, maximo=10):
        """Imágenes para verla en pantalla. Sirve igual para PDF y fotos, y el navegador nunca abre el fichero original."""
        c = self.datos / "paginas" / i
        if not c.exists():
            f = self.fichero(i)
            if not f.exists() or not tipo(f):
                return []
            self.preparar_imagenes(c, lambda t: imagenes(f, t, 2000, maximo, gris=False))
        return hechas(c)

    def preparar_imagenes(self, c, hacer):
        """Deja en `c` las imágenes que saca `hacer(carpeta)`, todas o ninguna. El navegador pide varias a la vez: las prepara la primera
        petición y las demás esperan (cada una las hacía todas); si no puede, tampoco lo intentan las que esperaban."""
        turno = self._imagenes.setdefault(c, threading.Lock())
        esperaba = turno.locked()
        with turno:
            if c.exists() or esperaba:
                return
            c.parent.mkdir(exist_ok=True)
            t = Path(tempfile.mkdtemp(dir=c.parent))
            if not hacer(t):
                shutil.rmtree(t, ignore_errors=True)
                return
            try:
                privado.poner(t, c)
            except OSError:  # otra ventana del programa las ha preparado a la vez
                shutil.rmtree(t, ignore_errors=True)

    def para_separar(self, i):
        """Lo que se sabe de una para ver si lleva varias facturas (`separar`)."""
        with self._db() as db:
            r = db.execute("SELECT texto, datos, lectura FROM facturas WHERE id = ?", (i,)).fetchone()
        if not r:
            raise KeyError(i)
        return {"texto": r["texto"] or "", "numero": json.loads(r["datos"]).get("numero_factura") or "", "escaneo": bool(json.loads(r["lectura"]).get("escaneo"))}

    def meter_fichero(self, nombre, crudo):
        """Deja un fichero nuevo en la carpeta sin pisar ninguno: si ya hay uno que se llama así, con un número detrás. Da dónde queda."""
        f, n = self.carpeta / nombre, 1
        while not privado.reservar(f):
            n += 1
            f = self.carpeta / f"{Path(nombre).stem} - {n}{Path(nombre).suffix}"
        privado.sustituir(f, crudo)
        return f


def otro_total_en_el_papel(d, texto, nif_propio=""):
    """El aviso de que el total no está escrito en la factura, con el que parece que pone, o «». Una coma mal puesta en el libro de otro programa (o al corregir a mano) se veía al
    lado del papel, y las cuentas cuadraban. Sin ningún importe en el texto no se puede saber."""
    total, hay = d.get("total") or 0, {abs(n) for n in importes(texto)}
    # hay quien pone el total de antes de la retención y, aparte, lo que se retiene
    if not total or not hay or abs(total) in hay or round(abs(total + (d.get("retencion") or 0)), 2) in hay:
        return ""
    dice = (reconocer.leer(texto, nif_propio, "", None) or {}).get("total")
    return f"el total de {eur(total)} no está escrito en la factura" + (f": parece que pone {eur(dice)}" if dice else "")


def _resumen(f, antes):
    """(marca, id) de un fichero. El id es el SHA-256 de lo que lleva dentro: se hace al verlo por primera vez y cuando cambian su tamaño o
    sus fechas, no cada vez que se cuenta lo que hay sin leer (la pantalla lo pregunta cada pocos segundos)."""
    s = f.stat()
    marca = (s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    return marca, antes[f.name][1] if f.name in antes and antes[f.name][0] == marca else hashlib.sha256(f.read_bytes()).hexdigest()[:24]


def donde_esta(carpeta, i, nombres):
    """El fichero de la factura `i`; `nombres`, {id: cómo se llamaba el de cada una}. Se busca por lo que lleva dentro: quien ordena sus
    papeles les cambia el nombre, los mete en carpetas o pone otro con el nombre de aquel. Si no aparece, el que se llama así (puede ser el mismo, guardado otra
    vez), salvo que sea el de otra factura: ese enseñaba el papel de una con los datos de otra."""
    f, antes, de_otras = carpeta / nombres[i], _RESUMENES.get(carpeta, {}), set(nombres.values())

    def es(x):  # el id es el resumen del fichero y, en el que trae varias electrónicas, el de ese y su número de orden (`meter_electronicas`)
        h = _resumen(x, antes)[1] if x.parent == carpeta else _de_uno_de_dentro(x)
        return i == h or x.suffix.lower() in electronica.FORMATOS and any(i == hashlib.sha256(f"{h}-{k}".encode()).hexdigest()[:24] for k in range(1, 200))

    def parecidos():  # los de la carpeta que no son de ninguna factura y, en las de dentro, los que se llaman igual
        yield from (x for x in sorted(carpeta.iterdir()) if x.suffix.lower() == f.suffix.lower() and x.name not in de_otras)
        yield from (x for sitio in ("*/", "*/*/") for x in sorted(carpeta.glob(sitio + glob.escape(f.name))) if _de_la_persona(carpeta, x))
        # lo último, porque hay que mirarlos por dentro: los de las carpetas de dentro que se llaman de otra manera
        yield from (x for x in _de_dentro(carpeta) if x.suffix.lower() == f.suffix.lower() and x.name != f.name)
    if f.is_file() and es(f):
        return f
    if x := next((x for x in parecidos() if x.is_file() and es(x)), None):
        return x
    return carpeta / ".facturas" / "no está" / f.name if f.is_file() and _resumen(f, antes)[1] in nombres.keys() - {i} else f


def _de_uno_de_dentro(x):
    """El id de un fichero de una carpeta de dentro. Lo que ya se miró se recuerda: quien tiene años de papeles ordenados por meses tiene miles."""
    marca, i = _resumen(x, {x.name: _DE_DENTRO[x]} if x in _DE_DENTRO else {})
    if len(_DE_DENTRO) > 50_000:
        _DE_DENTRO.clear()
    _DE_DENTRO[x] = marca, i
    return i


def _de_la_persona(carpeta, x):
    """Si algo de dentro de la carpeta es suyo, y no de las que hace el programa."""
    return not (d := x.relative_to(carpeta).parts[0]).startswith(".") and d not in DEL_PROGRAMA


def de_otros(carpeta, dentro):
    """De esas carpetas de dentro, las que son de otro negocio: tienen sus propios datos, con otro NIF. Con la de un cliente metida en la de otro, se ofrecía leer sus facturas como si
    fueran de este, y al entregarle sus datos se le daban también los de aquel."""
    def nif(c):
        try:
            return solo_codigo_nif(json.loads((c / ".facturas" / "negocio.json").read_text(encoding="utf-8")).get("nif"))
        except (OSError, ValueError, AttributeError):
            return ""
    suyo = nif(carpeta)
    return {c for c in dentro if (otro := nif(c)) and otro != suyo}


def _de_dentro(carpeta):
    """Los ficheros de las carpetas de dentro (dos escalones, como «2026/01 Enero»), sin las que hace el programa ni las de otro negocio."""
    ajenas = de_otros(carpeta, [x.parent for sitio in ("*/.facturas", "*/*/.facturas") for x in carpeta.glob(sitio)])
    return (x for sitio in ("*/*", "*/*/*") for x in sorted(carpeta.glob(sitio)) if x.is_file() and not x.name.startswith(".") and _de_la_persona(carpeta, x)
            and ajenas.isdisjoint(x.parents))


def _lectura(r):
    """La lectura guardada, con la fecha como AAAA-MM-DD o vacía (antes se guardaba como la escribió el modelo)."""
    l = json.loads(r["lectura"])
    for k in ("leido", "contraste"):
        if l.get(k) and not l.get("electronica"):
            l[k]["fecha"] = fecha_iso(l[k].get("fecha"))
    return l


def _viva(r):
    return r["id"], r["fichero"], json.loads(r["datos"]), bool(json.loads(r["lectura"]).get("electronica"))


def _recibo(l, texto, nif_propio):
    """La lectura, si es de un recibo que no es factura. De un escaneo no se puede saber si dos son iguales. Un tique tampoco es un recibo: lleva el IVA dentro."""
    if not l.get("leido") or l.get("electronica") or l.get("escaneo"):
        return None
    d = arreglar(l["leido"], texto, nif_propio)
    return d if recibos.es_recibo(d, texto) and not es_tique(d, texto, nif_propio) else None


def _la_nombra(texto, electronicas):
    """Si el texto de un PDF nombra alguna de esas facturas electrónicas: su número o, si no (la serie y el número pueden ir cada uno por
    su lado), el NIF de quien la emite y su total. Sin texto no se puede saber: se da por que sí."""
    if not texto:
        return True
    junto = re.sub(r"[^A-Z0-9]+", "", texto.upper())
    for d in electronicas:
        numero, nif, total = solo_codigo(d.get("numero_factura")), solo_codigo_nif(d.get("nif_emisor")), d.get("total") or 0
        entero, decimales = f"{abs(total):.2f}".split(".")
        importe = r"[.,\s]?".join(re.findall(r"\d{1,3}(?=(?:\d{3})*$)", entero)) + f"[.,]{decimales}"
        if len(numero) > 3 and numero in junto or nif and nif in junto and total and re.search(rf"(?<![\d.,]){importe}(?!\d)", texto):
            return True
    return False


def _trozos(numero):
    """Un número de factura por partes (letras y cifras, sin ceros delante), para ver si uno es el final de otro: «77» y «L26-77»."""
    return [y.lstrip("0") or "0" for y in re.findall(r"[A-Z]+|\d+", str(numero or "").upper())]


def _parecidos(uno, otro):
    """«acaba igual» si un número es el final del otro (con la serie o sin ella), «empieza igual» si es el principio (con un código pegado
    detrás: el modelo lee unas veces «OM5VMC0012345» y otras «OM5VMC0012345-160930-001»), o «»."""
    a, b = _trozos(uno), _trozos(otro)
    return "acaba igual" if a[-len(b):] == b or b[-len(a):] == a else "empieza igual" if a[:len(b)] == b or b[:len(a)] == a else ""


def _repetida(i, d, otras, electronica=False):
    """Mismo número y, además, mismo proveedor o mismo importe: basta uno, por si el otro está mal leído. O el número escrito de otra
    manera (con la serie o sin ella, o con algo detrás: `_parecidos`) en una factura del mismo proveedor, con la misma fecha y el mismo
    importe: la misma factura en XML («L26-77») y en PDF (leído «77») pasaba dos veces."""
    numero, nif, sale = solo_codigo(d["numero_factura"]), solo_codigo_nif(d["nif_emisor"]), []
    if not numero:
        return sale
    for j, fichero, o, e in otras:
        mismo_total = d["total"] and d["total"] == o["total"]
        if j == i or not (suyo := solo_codigo(o["numero_factura"])) or numero != suyo and not mismo_total:
            continue
        mismo_nif = nif and nif == solo_codigo_nif(o["nif_emisor"])
        if numero == suyo and (mismo_nif or mismo_total or aduana.es_dua(numero)):
            porque = "lleva el mismo número"
        elif numero != suyo and mismo_nif and mismo_total and d.get("fecha") and d["fecha"] == o.get("fecha") and (
                como := _parecidos(d["numero_factura"], o["numero_factura"])):
            porque = f"es del mismo proveedor, con la misma fecha y el mismo importe, y su número {como}"
        else:
            continue
        sale.append(f"es la misma que «{fichero}», que trae los datos escritos por el proveedor: aparta esta" if e and not electronica else
                    f"puede estar repetida: «{fichero}» {porque}")
    return sale


def corregir(crudo, nif_propio=""):
    """Lo que ha escrito una persona → (datos, avisos, suma del desglose). Un importe que no se entiende se avisa, no se toma por cero."""
    raros = []

    def numero(v):
        n = cantidad(v)
        if n is None:
            raros.append(str(v).strip())
        return n or 0

    d = {k: str(crudo.get(k) or "").strip() for k in ("emisor", "nif_emisor", "numero_factura", "fecha")}
    d |= {k: numero(crudo.get(k)) for k in ("recargo", "retencion", "total")}
    d["iva"] = [x for x in ({"tipo": numero(l.get("tipo")), "base": numero(l.get("base")), "cuota": numero(l.get("cuota"))}
                            for l in crudo.get("iva") or []) if x["base"] or x["cuota"]]
    # el documento de una importación: por su número o, mientras no se escribe, porque lo decía él (`dua`, de la pantalla)
    if dua := aduana.es_dua(d["numero_factura"]) or not d["numero_factura"] and crudo.get("dua") is True:
        d = aduana.completo(d | {"arancel": numero(crudo.get("arancel"))})
    elif crudo.get("tique") is True:
        d["tique"] = True
    avisos = [f"«{s}» no es un importe" for s in raros] + cuentas(d)
    nif = solo_codigo_nif(d["nif_emisor"])
    if not d["emisor"]:
        avisos.append("falta el proveedor")
    if dua:
        pass  # no lleva NIF: la aduana no es un proveedor
    elif nif and nif == solo_codigo_nif(nif_propio):
        avisos.append("ese NIF es el tuyo, no el del proveedor")
    elif not nif_valido(nif) and not nif_extranjero(nif):
        avisos.append("el NIF no es válido" if nif else "falta el NIF")
    if not solo_codigo(d["numero_factura"]):
        avisos.append("falta el número de factura")
    d["fecha"] = fecha_iso(d["fecha"])  # también «05/11/2026», de un navegador sin casilla de fecha; lo que no es una fecha, vacío
    if not d["fecha"]:
        avisos.append("falta la fecha")
    elif d["fecha"] > date.today().isoformat():
        avisos.append("la fecha es futura")
    return d, [{"texto": a, "campo": "emisor" if "proveedor" in a and "NIF" not in a else campo(a)} for a in avisos], round(suma(d), 2)
