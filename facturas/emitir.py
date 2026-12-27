"""Facturas emitidas, con VERI*FACTU: numeración correlativa, registro de facturación encadenado y la factura en PDF con su QR.

Lo emitido no se cambia ni se borra (lo impiden disparadores de la base de datos y, si alguien los quita, la cadena de huellas lo delata):
una factura mal hecha se anula o se rectifica, y cada cosa deja su registro. Los registros se envían a la AEAT desde aquí, con el
certificado del negocio, solo cuando una persona lo pide."""

import json
import os
import re
import secrets
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree.ElementTree import ParseError

from . import certificados, verifactu as vf
from .comprobar import fecha_escrita, fecha_iso
from .importes import cantidad, centimos, coma, iban_valido, importe_linea, iva_ue_valido, nif_ue, nif_valido, redondo, solo_codigo_nif
from .importes import eur as _eur

from .version import CODIGO, NOMBRE, VERSION
from . import privado
SERIES = {
    "F1": "F",
    "F2": "T",
    "R1": "R",
    "R2": "R",
    "R3": "R",
    "R5": "RT",
}  # facturas, tiques (simplificadas), rectificativas de cada una
SOLO_IVA = ("R2", "R3")  # la rectificativa de lo que no se ha cobrado, por concurso del cliente o porque no paga (`impagos`)
SERIE_INVERSION = "I"  # las completas con inversión del sujeto pasivo: la de móviles, consolas, portátiles, tabletas y metales tiene que ir en
# una serie especial (arts. 84.Uno.2.º g de la Ley del IVA y 6.1.a).4.º del Reglamento de facturación), y las demás pueden
TIPOS_IVA = (0, 4, 10, 21)
DEL_CLIENTE = ("E2", "E3", "E4", "E5", "N2", "S2")  # lo que va sin IVA por quién es el cliente o adónde va lo vendido, y no por lo que hace el negocio
SIMPLIFICADA, SIMPLIFICADA_HOSTELERIA = (
    400,
    3000,
)  # art. 4 del Reglamento de facturación


class NoSePuede(Exception):
    """El mensaje es para quien emite."""


def obligados(carpeta=None):
    """Las facturaciones (carpetas) que emiten con el programa en este ordenador; con `carpeta`, la apunta. IndicadorMultiplesOT va con
    «S» si hay más de una, sean del mismo NIF o de otro (preguntas frecuentes de la AEAT, 3). Una carpeta que ya no está (borrada,
    movida o con otro nombre) no cuenta: si no, haber movido una vez la carpeta dejaba la «S» para siempre. No se quita de lo
    apuntado, por si es un disco que ahora no está puesto: si vuelve, vuelve a contar. Los negocios inventados (`demo`), tampoco: no son de nadie."""
    from .demo import cual

    f = Path(os.environ.get("FACTURAS_MAQUINA") or Path.home() / ".local/state/facturas") / "obligados.json"

    def apuntadas():
        try:
            return {x for x in json.loads(f.read_text()) if Path(x).is_absolute()}  # antes se apuntaban NIF
        except (FileNotFoundError, ValueError):  # estropeado: cada una se vuelve a apuntar al emitir; no puede dejar a nadie sin emitir
            return set()
    lista = apuntadas()
    carpeta = str(Path(carpeta).resolve()) if carpeta else None
    if carpeta and carpeta not in lista:
        privado.carpeta(f.parent)
        # dos negocios que emiten por primera vez a la vez: uno leía el fichero a medio escribir del otro (y no emitía) o borraba lo suyo
        with _cerrojo(f.with_suffix(".lock")):
            lista = apuntadas() | {carpeta}
            privado.sustituir(f, json.dumps(sorted(lista)))
    return {x for x in lista if x == carpeta or Path(x).is_dir() and not cual(x)}


@contextmanager
def _cerrojo(f):
    """Uno cada vez, también entre procesos (la pantalla, otra pantalla abierta, la orden de terminal): se suelta al cerrar el fichero."""
    with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT, 0o600), "w") as cerrojo:
        privado.tomar(cerrojo)  # espera a que acabe el otro, también en Windows
        yield


def _con_su_nif(db):
    hay = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return any(db.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in ("registros", "sii", "recibos_campo") if t in hay)


def _renombrar_libros(b, antes, ahora):
    """Los libros ya preparados llevan el NIF y el nombre en el del fichero: con los de antes se quedaban al lado de los nuevos, y no se sabía cuáles valían."""
    from .libros import nombre_de

    for f in (b.carpeta / "trimestres").glob("*.xlsx"):
        for letra in "CD":
            if f.name == nombre_de(f.name[:4], antes, letra) and not (nuevo := f.with_name(nombre_de(f.name[:4], ahora, letra))).exists():
                try:
                    f.rename(nuevo)
                except OSError:  # abierto en Excel: se queda, y al preparar otra vez sale el bueno
                    pass


def preparar_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS emitidas (id INTEGER PRIMARY KEY, numserie TEXT UNIQUE NOT NULL, serie TEXT, numero INTEGER, fecha TEXT,
        tipo TEXT, datos TEXT, cuota REAL, total REAL, creada TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS registros (n INTEGER PRIMARY KEY, clase TEXT, numserie TEXT, fecha TEXT, xml TEXT, huella TEXT,
        generado TEXT, estado TEXT DEFAULT 'pendiente', respuesta TEXT)""")
    # el cliente corregido de una factura cuyo registro rechazó la AEAT
    db.execute("CREATE TABLE IF NOT EXISTS correcciones (n INTEGER PRIMARY KEY, numserie TEXT NOT NULL, datos TEXT, creada TEXT)")
    db.execute("CREATE TRIGGER IF NOT EXISTS correcciones_no_cambian BEFORE UPDATE ON correcciones BEGIN SELECT RAISE(ABORT, 'una corrección no se cambia'); END")
    for tabla, que in (
        ("correcciones", "una corrección no se borra"),
        ("emitidas", "una factura emitida no se cambia: anúlala o rectifícala"),
        ("registros", "un registro de facturación no se cambia"),
    ):
        db.execute(
            f"CREATE TRIGGER IF NOT EXISTS {tabla}_no_se_borran BEFORE DELETE ON {tabla} BEGIN SELECT RAISE(ABORT, '{que}'); END"
        )
    db.execute(
        "CREATE TRIGGER IF NOT EXISTS emitidas_no_cambian BEFORE UPDATE ON emitidas BEGIN SELECT RAISE(ABORT, 'una factura emitida no se cambia'); END"
    )
    # de un registro solo cambia lo que contesta la AEAT
    db.execute("""CREATE TRIGGER IF NOT EXISTS registros_no_cambian BEFORE UPDATE OF n, clase, numserie, fecha, xml, huella, generado ON registros
        BEGIN SELECT RAISE(ABORT, 'un registro de facturación no se cambia'); END""")
    # cada intento de envío a la AEAT, también los que fallan: por si hay que justificar una incidencia (art. 16.4 de la Orden)
    db.execute("""CREATE TABLE IF NOT EXISTS envios (n INTEGER PRIMARY KEY, cuando TEXT, registros TEXT, incidencia INTEGER, resultado TEXT)""")
    db.execute("CREATE TRIGGER IF NOT EXISTS envios_no_cambian BEFORE UPDATE ON envios BEGIN SELECT RAISE(ABORT, 'un envío apuntado no se cambia'); END")
    db.execute("CREATE TRIGGER IF NOT EXISTS envios_no_se_borran BEFORE DELETE ON envios BEGIN SELECT RAISE(ABORT, 'un envío apuntado no se borra'); END")
    # cada intento con la solución pública de facturación electrónica (SPFE) y lo que contestó; el estado de cada factura es el último
    db.execute("""CREATE TABLE IF NOT EXISTS spfe (n INTEGER PRIMARY KEY, cuando TEXT, entorno TEXT, accion TEXT, numserie TEXT,
        bien INTEGER, codigo TEXT, texto TEXT, localizador TEXT)""")
    db.execute("CREATE TRIGGER IF NOT EXISTS spfe_no_cambia BEFORE UPDATE ON spfe BEGIN SELECT RAISE(ABORT, 'lo apuntado de la SPFE no se cambia'); END")
    db.execute("CREATE TRIGGER IF NOT EXISTS spfe_no_se_borra BEFORE DELETE ON spfe BEGIN SELECT RAISE(ABORT, 'lo apuntado de la SPFE no se borra'); END")


class Emision:
    def __init__(self, bandeja):
        self.b = bandeja
        with bandeja._db() as db:
            preparar_db(db)

    # ------------------------------------------------------------ ajustes
    @property
    def ajustes(self):
        a = self.b.leido("emision.json", {})
        if not a.get("instalacion"):  # identifica esta instalación en los registros
            a["instalacion"] = secrets.token_hex(8)
            self.b._escribir("emision.json", a)
        return {
            "direccion": "",
            "entorno": "pruebas",
            "certificado": "",
            "clave": "",
            "hosteleria": False,
            "plazo": "",  # a cuántos días se pagan las facturas completas («»: en el momento; no se avisa de las que no se cobran)
            "iban": "",  # la cuenta en la que se pagan: sale en ellas
            "con_iva": [],  # de cuáles («F1», «F2») se escriben los precios con el IVA dentro: como se dejó la marca la última vez
            # quien fabrica el programa y su declaración ya no van en cada carpeta, sino en el programa (declaracion.py)
            "dir3": {},  # códigos de FACe de cada cliente (por su NIF), los últimos usados
            **{k: v for k, v in a.items() if k not in ("productor", "declaraciones")},
        }

    @ajustes.setter
    def ajustes(self, a):
        with _cerrojo(self.b.datos / "emision.lock"):  # se lee, se cambia y se escribe entero: dos cambios que llegan a la vez se pisaban
            self._poner_ajustes(a)

    def _poner_ajustes(self, a):
        from .declaracion import suscrita

        viejo = self.ajustes
        if a.get("entorno") == "produccion" and viejo["entorno"] != "produccion" and not suscrita():
            raise NoSePuede("Para emitir facturas reales, quien fabrica el programa tiene que suscribir antes la declaración responsable de esta versión.")
        if viejo["entorno"] == "produccion" and a.get("entorno", "produccion") != "produccion":
            raise NoSePuede(
                "Lo emitido en producción ya está en Hacienda: no se vuelve a pruebas en esta carpeta."
            )
        if a.get("entorno") == "produccion" and viejo["entorno"] != "produccion" and self.todas():
            # la numeración y la cadena de registros de las pruebas no pueden seguir en las facturas reales (preguntas frecuentes 5 y 10)
            raise NoSePuede("Esta carpeta ya tiene facturas emitidas en pruebas: para emitir de verdad, hazlo en una carpeta que no haya "
                            "emitido en pruebas (para probar, mejor una copia de la carpeta).")
        if a.get("iban"):
            a = a | {"iban": re.sub(r"\s+", "", str(a["iban"])).upper()}
            if not iban_valido(a["iban"]):
                raise NoSePuede("La cuenta en la que te pagan no es un IBAN bueno (en España, ES y 22 cifras): compruébala. No se ha guardado.")
        if "plazo" in a:
            dias = str(a["plazo"]).strip()
            if dias and (not re.fullmatch(r"[0-9]{1,3}", dias) or int(dias) > 365):
                raise NoSePuede("El plazo para pagar las facturas son días, de 0 a 365 (o vacío, si se cobran en el momento). No se ha guardado.")
            a = a | {"plazo": int(dias) if dias else ""}
        if viejo["direccion"] and a.get("direccion", viejo["direccion"]) != viejo["direccion"] and not viejo.get("direccion_de_antes") \
                and any("expedida_por" not in f for f in self.todas()):  # las que no llevan apuntada la suya se dieron con esta
            a = a | {"direccion_de_antes": viejo["direccion"]}
        self.b._escribir(
            "emision.json",
            {
                **viejo,
                **{
                    k: a[k]
                    for k in ("direccion", "direccion_de_antes", "entorno", "hosteleria", "certificado", "clave", "plazo", "iban", "con_iva")
                    if k in a
                },
            },
        )

    def de_prueba(self):
        """Si lo que se emite aquí es de prueba y puede tomarse por bueno: en el entorno de pruebas, y no en un negocio inventado (`demo`), que ya lo dice en
        todas las pantallas. Lo emitido así cuenta en los impuestos, y la carpeta ya no puede pasar a producción."""
        from .demo import cual

        # sin `ajustes`, que apunta el número de la instalación la primera vez: esto lo pregunta también quien solo mira
        return self.b.leido("emision.json", {}).get("entorno") != "produccion" and not cual(self.b.carpeta)

    def primera_de_prueba(self, todas=None):
        """Lo que hay que saber antes de emitir la primera de prueba de una carpeta, que después no tiene arreglo; «» si no lo es."""
        return "Es de prueba: no vale como factura, pero contará en tus impuestos, y en esta carpeta ya no podrás hacer las de verdad." \
            if self.de_prueba() and not (self.todas() if todas is None else todas) else ""

    def _pago(self, f, origen=None):
        """Cuándo vence una completa y en qué cuenta se paga («Datos para emitir»): queda escrito en ella, como se le dio al cliente. Los
        honorarios de un despacho no llevan la cuenta: los domiciliados se cobran con una remesa."""
        if f["tipo"] != "F1" or f.get("a_pagar", f["total"]) <= 0:
            return {}
        a = self.ajustes
        return ({"vence": (date.fromisoformat(f["fecha"]) + timedelta(days=a["plazo"])).isoformat()} if isinstance(a["plazo"], int) else {}) \
            | ({"iban": a["iban"]} if a["iban"] and "honorarios" not in (origen or {}) else {})

    def emisor(self):
        n = self.b.negocio
        return {"nombre": n["nombre"], "nif": solo_codigo_nif(n["nif"])}

    def quien_la_dio(self, f):
        """El nombre, el NIF y la dirección con que se expidió esa factura: una copia dice lo mismo que la que tiene el cliente, aunque después el negocio
        cambie de nombre o de sitio. Las que no lo llevan apuntado son de cuando no se guardaba: el nombre está en su registro."""
        if suyo := f.get("expedida_por"):
            return suyo
        with self.b._db() as db:
            r = db.execute("SELECT xml FROM registros WHERE numserie = ? AND clase = 'alta' ORDER BY n LIMIT 1", (f["numserie"],)).fetchone()
        nombre = next((e.text for e in vf.leer(r["xml"]).iter() if e.tag.endswith("NombreRazonEmisor")), "") if r else ""
        a = self.ajustes
        return {**self.emisor(), **({"nombre": nombre} if nombre else {}), "direccion": a.get("direccion_de_antes") or a["direccion"]}

    def _electronica(self, f):
        """Quién la dio, para la Facturae y el UBL, que piden el código postal: si se dio con una dirección sin él, va la de ahora."""
        from .facturae import en_espana

        suyo = self.quien_la_dio(f)
        try:
            en_espana(suyo["direccion"], "")
        except NoSePuede:
            suyo = suyo | {"direccion": self.ajustes["direccion"]}
        return suyo

    def negocio(self):
        """De quién es la carpeta y si ya hay algo hecho con su NIF que no se puede cambiar: lo emitido, lo mandado al SII o los recibos a agricultores."""
        with self.b._db() as db:
            return self.emisor() | {"emitido": _con_su_nif(db)}

    def poner_negocio(self, nombre=None, nif=None):
        """Cambia el nombre y el NIF del negocio (lo que no se dice, se queda como está). Lo ya emitido no cambia. Con algo hecho con su NIF, otro NIF es otro
        negocio: su numeración, su cadena de registros y lo presentado son del primero."""
        nuevo = {}
        if nombre is not None:
            nuevo["nombre"] = _texto(nombre, 120)
            if not nuevo["nombre"]:
                raise NoSePuede("Escribe el nombre o la razón social del negocio.")
        if nif is not None:
            nuevo["nif"] = solo_codigo_nif(nif)
            if not nif_valido(nuevo["nif"]):
                raise NoSePuede("Ese NIF no es bueno: falta o sobra algo, o la letra no es la suya.")
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")  # que nadie emita mientras tanto con el de antes
            try:
                antes = self.emisor()
                if nuevo.get("nif", antes["nif"]) != antes["nif"] and _con_su_nif(db):
                    raise NoSePuede("Esta carpeta ya tiene facturas emitidas, recibos o envíos a Hacienda con el NIF de ahora, que no se pueden cambiar. "
                                    "Con otro NIF es otro negocio: empieza un cliente nuevo en su propia carpeta.")
                self.b.negocio = self.b.negocio | nuevo
            finally:
                db.rollback()
        _renombrar_libros(self.b, antes, self.emisor())
        self.b.repasar()  # a nombre de quién va cada factura se mira con el nombre y el NIF
        return self.negocio()

    def sistema(self):
        """El bloque SistemaInformatico. Apunta este negocio entre los que usan el programa en este ordenador."""
        from .declaracion import productor

        p = productor()
        return {
            "NombreRazon": p["nombre"],
            "NIF": solo_codigo_nif(p["nif"]),
            "NombreSistemaInformatico": NOMBRE,
            "IdSistemaInformatico": CODIGO,
            "Version": VERSION,
            "NumeroInstalacion": self.ajustes["instalacion"],
            "IndicadorMultiplesOT": "S" if obligados(self.b.carpeta) - {str(self.b.carpeta.resolve())} else "N",
        }

    def que_falta(self):
        """Lo que hace falta antes de emitir la primera."""
        from .declaracion import productor

        e, a, p = self.emisor(), self.ajustes, productor()
        falta = []
        if not e["nombre"] or not nif_valido(e["nif"]):
            falta.append("el nombre y el NIF del negocio («Inicio», «El negocio»)")
        if not a["direccion"]:
            falta.append("la dirección del negocio, que va en la factura")
        if not p["nombre"] or not nif_valido(solo_codigo_nif(p["nif"])):
            falta.append("que quien fabrica el programa ponga su nombre y su NIF, que van en cada registro (orden «declaracion»)")
        return falta

    # ------------------------------------------------------------ emitir
    def _cuentas(self, lineas, recargo=False, oss=None, con_iva=False, queda=None):
        """Desglose por tipo de IVA (y, al 0 %, por causa) desde las líneas (precio sin IVA). `recargo`: el cliente está en recargo de
        equivalencia y se le cobra en cada tipo. La cuota es la de la AEAT (CuotaTotal): IVA más recargo. `oss`: país de consumo de una
        venta por la ventanilla única: sus tipos son los de ese país y su IVA no es cuota del registro (`oss`). `con_iva`: los precios están
        escritos con el IVA dentro (`_quitar_iva`), y el total es justo lo escrito. `queda`: lo que falta por rectificar de la factura que se
        rectifica (`_queda`): lo que deja su base a cero deja también a cero su cuota, sin un céntimo suelto."""
        if oss:
            return self._cuentas_oss(lineas, oss, con_iva, queda)
        for l in lineas:
            if l["tipo"] not in TIPOS_IVA:
                raise NoSePuede(f"El IVA es 0, 4, 10 o 21 %, no {l['tipo']}.")
        escrito = _quitar_iva(lineas, lambda t: t + (vf.RECARGOS.get(t, 0) if recargo else 0)) if con_iva else {}
        por = {}
        for l in lineas:
            k = (l["tipo"], l.get("causa", ""))
            por[k] = round(por.get(k, 0) + importe_linea(l), 2)
        desglose = [
            {"tipo": t, "base": b, "cuota": centimos(b * t / 100), **({"causa": c} if c else {}),
             **({"recargo": vf.RECARGOS[t], "cuota_recargo": centimos(b * vf.RECARGOS[t] / 100)} if recargo and t else {})}
            for (t, c), b in sorted(por.items())
        ]
        _cuadra(desglose, escrito, queda)
        cuota = round(sum(x["cuota"] + x.get("cuota_recargo", 0) for x in desglose), 2)
        return desglose, cuota, round(sum(x["base"] for x in desglose) + cuota, 2)

    def _cuentas_oss(self, lineas, pais, con_iva=False, queda=None):
        from . import oss

        for l in lineas:
            if l.get("causa") or oss.clase_tipo(pais, l["tipo"]) is None:
                raise NoSePuede(f"En la ventanilla única, el IVA de cada línea es uno de los de {pais}: "
                                + ", ".join(f"{coma(t)} %" for t, _ in oss.tipos(pais)) + ".")
        escrito = _quitar_iva(lineas, lambda t: t) if con_iva else {}
        por = {}
        for l in lineas:
            por[l["tipo"]] = round(por.get(l["tipo"], 0) + importe_linea(l), 2)
        desglose = [{"tipo": t, "base": b, "cuota": centimos(b * t / 100), "oss": pais} for t, b in sorted(por.items())]
        _cuadra(desglose, escrito, queda)
        # en el registro VERI*FACTU, no sujeta por localización (N2) y sin cuota: su total es la base
        return desglose, 0.0, round(sum(x["base"] for x in desglose), 2)

    def _anterior(self, db):
        r = db.execute(
            "SELECT clase, numserie, fecha, huella FROM registros ORDER BY n DESC LIMIT 1"
        ).fetchone()
        return (
            {
                "nif": self.emisor()["nif"],
                "numserie": r["numserie"],
                "fecha": vf.fecha_aeat(r["fecha"]),
                "huella": r["huella"],
            }
            if r
            else None
        )

    def _con_origen(self, db, anuladas=False):
        """[(origen, numserie)] de las facturas emitidas que dicen de dónde salieron, sin las anuladas (o con ellas)."""
        fuera = set() if anuladas else {r["numserie"] for r in db.execute(
            "SELECT numserie FROM registros WHERE clase = 'anulacion' AND estado != 'Incorrecto'")}
        return [(o, r["numserie"]) for r in db.execute("SELECT numserie, datos FROM emitidas WHERE datos LIKE '%\"origen\"%' ORDER BY id")
                if r["numserie"] not in fuera and (o := json.loads(r["datos"]).get("origen"))]

    def origenes(self, anuladas=False):
        """Lo ya facturado de lo que no se factura dos veces (un presupuesto, un periodo de una factura que se repite o de unos
        honorarios): [(origen, numserie)]. Lo dice la propia factura, que ni se cambia ni vuelve atrás al volver a una copia."""
        with self.b._db() as db:
            return self._con_origen(db, anuladas)

    def emitir(self, datos, hoy=None, origen=None):
        """`datos`: {tipo F1 o F2, fecha_operacion (si no es hoy), cliente {nombre, nif}, lineas [{concepto, cantidad, precio, tipo, causa si
        es al 0 %}], descripcion, rectifica, retencion (% de IRPF, solo en las completas a un cliente de España), fondos (los suplidos y las
        provisiones de ese cliente que lleva: sus id o «todos»; solo en las completas), con_iva (los precios llevan el IVA dentro)}. Devuelve
        la factura. Se expide hoy: el registro se genera al expedirla (art. 9 del Reglamento). La retención no va al registro VERI*FACTU (su importe total es con IVA): va en la
        factura, en lo que se cobra y en el 130 y el 111 del cliente. Lo de `fondos` tampoco. `origen`: de dónde sale, si es de algo que no
        se factura dos veces ({"presupuesto": número}, {"recurrente": id, "periodo": …}, {"honorarios": cliente, "periodo": …}): se
        guarda con la factura y, mientras no se anule, no se emite otra con el mismo (se mira al numerarla, con la base cerrada)."""
        if falta := self.que_falta():
            raise NoSePuede("Antes de emitir falta " + ", ".join(falta) + ".")
        from .declaracion import suscrita

        if self.ajustes["entorno"] == "produccion" and not suscrita():
            raise NoSePuede("Esta versión del programa no tiene la declaración responsable suscrita: no se emite en producción.")
        f0 = self.calcular(datos, hoy)
        tipo, fecha = f0["tipo"], f0["fecha"]
        serie = _serie(f0)
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if origen and (ya := next((n for o, n in self._con_origen(db) if o == origen), None)):
                    raise NoSePuede(f"Eso ya está facturado en la {ya}.")
                if f0.get("fondos"):
                    from .fondos import sigue_pendiente

                    sigue_pendiente(db, f0["fondos"])
                ultima = db.execute(
                    "SELECT numero, fecha FROM emitidas WHERE serie = ? ORDER BY numero DESC LIMIT 1",
                    (serie,),
                ).fetchone()
                if ultima and ultima["fecha"] > fecha:
                    raise NoSePuede(
                        f"La última factura de esa serie es del {vf.fecha_aeat(ultima['fecha'])}: no puede ir una anterior detrás."
                    )
                numero = (ultima["numero"] if ultima else self.de_antes(serie)[0]) + 1
                f = {"numserie": f"{serie}-{numero:05d}", **f0, **self._pago(f0, origen), **({"origen": origen} if origen else {}),
                     "expedida_por": self.emisor() | {"direccion": self.ajustes["direccion"]} | _nif_iva(f0, self.emisor()["nif"])}
                cuota, total = f["cuota"], f["total"]
                generado = vf.ahora()
                xml, h = vf.registro_alta(
                    f, self.emisor(), self.sistema(), self._anterior(db), generado
                )
                db.execute(
                    "INSERT INTO emitidas (numserie, serie, numero, fecha, tipo, datos, cuota, total, creada) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        f["numserie"],
                        serie,
                        numero,
                        fecha,
                        tipo,
                        json.dumps(f, ensure_ascii=False),
                        cuota,
                        total,
                        generado,
                    ),
                )
                db.execute(
                    "INSERT INTO registros (clase, numserie, fecha, xml, huella, generado) VALUES ('alta',?,?,?,?,?)",
                    (f["numserie"], fecha, xml, h, generado),
                )
                db.execute("COMMIT")
            except BaseException:
                db.rollback()
                raise
        return f

    def calcular(self, datos, hoy=None, presupuesto=False):
        """La factura sin número ni registro: lo que saldría al emitirla hoy con `datos` (los de `emitir`). Comprueba lo mismo que
        `emitir` salvo los datos para emitir y la declaración; sirve para verla antes. Con `presupuesto`, para uno: del cliente basta el
        nombre, y lo demás se pide al facturarlo."""
        hoy = hoy or date.today()
        tipo = datos.get("tipo", "F1")
        fecha = hoy.isoformat()
        if datos.get("fecha") and datos["fecha"] != fecha:
            raise NoSePuede("Una factura se expide con la fecha de hoy: si la operación fue otro día, escríbelo como fecha de la operación.")
        operacion = fecha_iso(datos.get("fecha_operacion"))
        if not operacion and str(datos.get("fecha_operacion") or "").strip():
            raise NoSePuede("La fecha de la operación no se entiende.")
        if operacion and date.fromisoformat(operacion) > hoy:
            raise NoSePuede("La fecha de la operación no puede ser futura.")
        if operacion and date.fromisoformat(operacion) < hoy.replace(year=hoy.year - 20, day=min(hoy.day, 28)):
            raise NoSePuede("La fecha de la operación no puede ser de hace más de 20 años (la AEAT lo rechaza).")
        escritas = [l for l in datos.get("lineas", []) if any(str(l.get(k, "")).strip() for k in ("concepto", "precio"))]
        lineas = [_linea(l, n, presupuesto) for n, l in enumerate(escritas, 1)]
        if not lineas:
            raise NoSePuede("La factura no tiene ninguna línea.")
        cliente = None
        rectifica = datos.get("rectifica") and _la_rectificada(datos["rectifica"], fecha)
        if tipo in ("F1", "R1", *SOLO_IVA):  # en las simplificadas (F2, R5) no va el bloque de destinatarios
            quien = datos.get("cliente") or {}
            cliente = _cliente(quien, tipo, particular=bool(datos.get("oss")) or quien.get("particular") is True, presupuesto=presupuesto)
        elif (datos.get("cliente") or {}).get("recargo"):
            raise NoSePuede("A un cliente en recargo de equivalencia se le hace una factura completa, con su NIF.")
        if tipo == "F1" and cliente.get("recargo") and self.b.hoja(hoy.year)["datos"].get("regimen_iva") == "recargo":
            raise NoSePuede("Quien está en recargo de equivalencia cobra a sus clientes el IVA y nunca el recargo, tampoco a otra tienda "
                            "(art. 154.Tres de la Ley del IVA): quita la marca.")
        _segun_el_cliente(lineas, cliente)
        venta_oss = _venta_oss(datos.get("oss"), tipo, cliente)
        if tipo in SOLO_IVA:  # lo que no se ha cobrado (`impagos`): baja la cuota y la base se queda como estaba
            desglose = [dict(x) for x in datos.get("desglose") or () if x["cuota"] < 0 and not x["base"]]
            if not desglose:
                raise NoSePuede("Para recuperar el IVA de una factura que no te pagan, dilo en esa factura.")
            total = cuota = round(sum(x["cuota"] + x.get("cuota_recargo", 0) for x in desglose), 2)
        else:
            desglose, cuota, total = self._cuentas(lineas, bool(cliente and cliente.get("recargo")), venta_oss and venta_oss["pais"], datos.get("con_iva") is True,
                                                   self.sin_rectificar(**rectifica, hoy=hoy) if rectifica else None)
        retencion = _retencion(datos.get("retencion"), tipo, cliente, desglose)
        if retencion and venta_oss:
            raise NoSePuede("Una venta por la ventanilla única no lleva retención de IRPF (es a un particular de otro país).")
        if abs(total) >= 100_000_000:  # desde ahí la AEAT pide la marca de macrodato, que este programa no pone
            raise NoSePuede("Una factura de 100 millones de euros o más no se puede emitir desde aquí.")
        if tipo == "F2":
            limite = (
                SIMPLIFICADA_HOSTELERIA if self.ajustes["hosteleria"] else SIMPLIFICADA
            )
            # con el IVA: en la ventanilla única, el del país del comprador, que no va en el total del registro
            if round(total + (sum(x["cuota"] for x in desglose) if venta_oss else 0), 2) > limite:
                raise NoSePuede(
                    f"Una factura simplificada no puede pasar de {limite} € con IVA: haz una completa."
                )
        if tipo not in SERIES:
            raise NoSePuede("Ese tipo de factura no se sabe emitir.")
        if tipo.startswith("R") and not rectifica:
            raise NoSePuede("Una rectificativa tiene que decir qué factura rectifica.")
        # ventanilla única: el IVA del país del comprador va en la factura y en el 369, no en el registro
        iva_oss = round(sum(x["cuota"] for x in desglose), 2) if venta_oss else 0
        a_pagar, fondos = round(total + iva_oss - (retencion["importe"] if retencion else 0), 2), {}
        if datos.get("fondos"):  # lo que se pagó por el cliente y lo que él adelantó: ni es base ni cambia el total, solo lo que se paga
            from .fondos import para_factura, sumas

            if tipo != "F1":
                raise NoSePuede("Los suplidos y las provisiones de fondos van en una factura completa, con los datos del cliente.")
            with self.b._db() as db:
                fondos = para_factura(db, datos["fondos"], cliente["nif"], a_pagar)
            suplidos, provision = sumas({"fondos": fondos})
            a_pagar = round(a_pagar + suplidos - provision, 2)
        return {
            "fecha": fecha,
            **({"fecha_operacion": operacion} if operacion and operacion != fecha else {}),
            "tipo": tipo,
            "descripcion": _texto(datos.get("descripcion") or "", 500) or _descripcion(lineas),
            "destinatario": cliente,
            "desglose": desglose,
            "cuota": cuota,
            "total": total,
            "lineas": lineas,
            **({"retencion": retencion} if retencion else {}),
            **({"oss": venta_oss, "iva_oss": iva_oss} if venta_oss else {}),
            **({"fondos": fondos} if fondos else {}),
            **({"a_pagar": a_pagar} if retencion or venta_oss or fondos else {}),
            "rectificadas": [rectifica] if rectifica else [],
            # en recargo de equivalencia o en IVA simplificado (lo dicen los datos del año), claves de régimen 18 y 20; en el criterio de
            # caja (solo en el régimen general, como en `apuntes`), la 07 en lo que lleva IVA, y la factura lo dice (`vf.mencion_caja`). La de
            # lo que no se ha cobrado, como la factura que rectifica, que era del régimen general
            **({"regimen": r} if tipo not in SOLO_IVA and (r := _regimen(self.b.hoja(int(fecha[:4]))["datos"])) else {}),
            # cliente en Canarias, Ceuta o Melilla: lo no sujeto por localización va con la clave 08
            **({"igic_ipsi": True} if cliente and cliente["pais"] == "ES" and re.search(
                r"\b(%s)\d{3}\b" % "|".join(vf.CANARIAS_CEUTA_MELILLA), cliente.get("direccion", "")) else {}),
        }

    def anular(self, numserie):
        """Para una factura que no debió emitirse. Si solo estaba mal un importe, mejor rectificarla."""
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                f = db.execute(
                    "SELECT * FROM emitidas WHERE numserie = ?", (numserie,)
                ).fetchone()
                if not f:
                    raise NoSePuede("Esa factura no existe.")
                anulaciones = [r["estado"] for r in db.execute(
                    "SELECT estado FROM registros WHERE numserie = ? AND clase = 'anulacion' ORDER BY n", (numserie,))]
                if any(e != "Incorrecto" for e in anulaciones):  # una anulación que la AEAT rechazó se puede repetir
                    raise NoSePuede("Esa factura ya está anulada.")
                # con una rectificativa viva no: se quedaría sola, restando de los ingresos lo que ya no hay de dónde restar
                fuera = {r["numserie"] for r in db.execute("SELECT numserie FROM registros WHERE clase = 'anulacion' AND estado != 'Incorrecto'")}
                if vivas := [r["numserie"] for r in db.execute("SELECT numserie, datos FROM emitidas WHERE tipo LIKE 'R%' ORDER BY id")
                             if r["numserie"] not in fuera and any(la_de_aqui(x, {numserie: f}) for x in json.loads(r["datos"])["rectificadas"])]:
                    raise NoSePuede(f"Esa factura tiene {'una rectificativa' if len(vivas) == 1 else 'rectificativas'}, la {' y la '.join(vivas)}: "
                                    f"anula antes {'la rectificativa' if len(vivas) == 1 else 'las rectificativas'}.")
                # si la AEAT rechazó su alta y no tiene ninguna, se anula diciendo que no hay registro previo
                tiene = db.execute("SELECT 1 FROM registros WHERE numserie = ? AND clase = 'alta' AND estado IN ('pendiente', 'Correcto', "
                                   "'AceptadoConErrores')", (numserie,)).fetchone()
                generado = vf.ahora()
                xml, h = vf.registro_anulacion(
                    {"numserie": numserie, "fecha": f["fecha"]},
                    self.emisor(),
                    self.sistema(),
                    self._anterior(db),
                    generado,
                    sin_registro_previo=not tiene,
                    rechazo_previo=bool(anulaciones),
                )
                db.execute(
                    "INSERT INTO registros (clase, numserie, fecha, xml, huella, generado) VALUES ('anulacion',?,?,?,?,?)",
                    (numserie, f["fecha"], xml, h, generado),
                )
                db.execute("COMMIT")
            except BaseException:
                db.rollback()
                raise

    def corregir(self, numserie, cliente):
        """Para una factura cuyo registro rechazó la AEAT por los datos del cliente: nuevo registro con los buenos (subsanación tras rechazo).
        Los importes no se tocan aquí: si estaban mal, se rectifica la factura."""
        with self.b._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                f = self._factura(db, numserie)
                if not f:
                    raise NoSePuede("Esa factura no existe.")
                ultimo = db.execute("SELECT clase, estado FROM registros WHERE numserie = ? ORDER BY n DESC LIMIT 1", (numserie,)).fetchone()
                if ultimo["clase"] != "alta" or ultimo["estado"] not in ("Incorrecto", "AceptadoConErrores", "Correcto"):
                    raise NoSePuede("Solo se corrige una factura cuyo registro ya ha contestado la AEAT y que no está anulada.")
                if not f.get("destinatario"):
                    raise NoSePuede("Esa factura no lleva cliente.")
                # el recargo no se cambia aquí: cambiaría los importes. En la ventanilla única el cliente es un particular: con su documento
                f = {**f, "destinatario": _cliente({**f["destinatario"], **{k: v for k, v in cliente.items() if str(v or "").strip() and k != "recargo"}},
                                                   f["tipo"], particular=bool(f.get("oss") or f["destinatario"].get("particular")))}
                _venta_oss(f.get("oss"), f["tipo"], f["destinatario"])  # sigue siendo de ese país y sin número de IVA
                _segun_el_cliente(f["desglose"], f["destinatario"])  # y lo que va sin IVA por ser de ese cliente, también
                generado = vf.ahora()
                # (Subsanacion, RechazoPrevio): «S, X» si la AEAT no tiene ningún registro aceptado de esa factura (si no, da 3002); «S, S» si lo tiene
                aceptado = db.execute("SELECT 1 FROM registros WHERE numserie = ? AND clase = 'alta' AND estado IN ('Correcto', 'AceptadoConErrores')",
                                      (numserie,)).fetchone()
                # lo que la AEAT aceptó (con errores o con un dato del cliente mal) se subsana sin rechazo previo (preguntas frecuentes, 16)
                previo = "N" if ultimo["estado"] != "Incorrecto" else "S" if aceptado else "X"
                xml, h = vf.registro_alta(f, self.emisor(), self.sistema(), self._anterior(db), generado, rechazo_previo=previo)
                db.execute("INSERT INTO correcciones (numserie, datos, creada) VALUES (?,?,?)",
                           (numserie, json.dumps(f["destinatario"], ensure_ascii=False), generado))
                db.execute("INSERT INTO registros (clase, numserie, fecha, xml, huella, generado) VALUES ('alta',?,?,?,?,?)",
                           (numserie, f["fecha"], xml, h, generado))
                db.execute("COMMIT")
            except BaseException:
                db.rollback()
                raise
        return self.factura(numserie)

    def _factura(self, db, numserie):
        r = db.execute("SELECT datos FROM emitidas WHERE numserie = ?", (numserie,)).fetchone()
        if not r:
            return None
        c = db.execute("SELECT datos FROM correcciones WHERE numserie = ? ORDER BY n DESC LIMIT 1", (numserie,)).fetchone()
        return json.loads(r["datos"]) | ({"destinatario": json.loads(c["datos"])} if c else {})

    def _rectificativas(self, todas):
        """{número de una factura: sus rectificativas vivas}, contando también las que rectifican a otra rectificativa suya. Las que solo recuperan el IVA de lo que no
        se cobra (`impagos`) no cuentan: no devuelven nada. Las de una hecha con otro programa, en (su número, su año): puede volver a empezar cada enero por el 1."""
        por, de, suyas = {f["numserie"]: f for f in todas}, {}, {}
        for f in reversed(todas):  # de la más vieja a la más nueva: una rectificativa va siempre detrás de lo que rectifica
            if f["tipo"] in ("R1", "R5") and not f["anulada"]:
                cuales = [r["numserie"] if la_de_aqui(r, por) else (r["numserie"], r["fecha"][:4]) for r in f["rectificadas"]]
                de[f["numserie"]] = {y for x in cuales for y in (x, *de.get(x, ()))}
                for x in de[f["numserie"]]:
                    suyas.setdefault(x, []).append(f)
        return suyas

    def rectificadas(self, todas=None):
        """{factura: lo que le queda sin rectificar (`_queda`)} de las que tienen alguna rectificativa viva."""
        todas = self.todas() if todas is None else todas
        suyas = self._rectificativas(todas)
        return {f["numserie"]: _queda(f, suyas[f["numserie"]]) for f in todas if f["numserie"] in suyas}

    def de_otro_programa(self, todas=None, hoy=None):
        """Las ventas con número y NIF que hay en «Ingresos», escritas a mano o traídas de otro programa, como facturas completas y con lo que les queda («queda»),
        de la más nueva a la más vieja: para rectificarlas desde aquí. De este año y los cuatro anteriores, que es hasta cuando se puede (art. 89.Uno de la Ley
        del IVA)."""
        from .apuntes import leer

        hoy, todas, por = hoy or date.today(), self.todas() if todas is None else todas, {}
        for año in range(hoy.year, hoy.year - 5, -1):
            for x in leer(self.b.hoja(año), año)[0]:
                if x["numero"] and x["nif"] and not x["hasta"]:
                    por.setdefault((x["numero"], año, x["nif"]), []).append(x)
        propias, suyas = {f["numserie"]: f for f in todas}, self._rectificativas(todas)
        facturas = [f for xs in por.values() if (f := _como_factura(xs)) and not la_de_aqui(f, propias)]
        return [f | {"queda": _queda(f, suyas.get((f["numserie"], f["fecha"][:4]), []))} for f in sorted(facturas, key=lambda f: (f["fecha"], f["numserie"]), reverse=True)]

    def sin_rectificar(self, numserie, fecha="", hoy=None):
        """Lo que le queda por rectificar a una factura (`_queda`), entera si no tiene ninguna rectificativa; None si no se sabe de cuánto era. `fecha`: la suya, que dice
        cuál es si la hizo otro programa."""
        todas = self.todas()
        if f := la_de_aqui({"numserie": numserie} | ({"fecha": fecha} if fecha else {}), {f["numserie"]: f for f in todas}):
            return self.rectificadas(todas).get(numserie) or _queda(f, [])
        return next((f["queda"] for f in self.de_otro_programa(todas, hoy) if (f["numserie"], f["fecha"][:4]) == (numserie, fecha[:4])), None)

    def de_antes(self, serie):
        """(número, cómo está escrito) del más alto de esa serie entre las ventas apuntadas en «Ingresos» de su año, o (0, «»). Quien viene de otro programa que
        también numeraba F2026-00001 repetía los números: en una serie van seguidos y no se repiten (art. 6.1.a del Reglamento de facturación)."""
        patron, escritas = re.compile(rf"{serie}\W*0*(\d{{1,7}})", re.IGNORECASE), [x for xs in self.b.hoja(int(serie[-4:]))["ingresos"].values() for x in xs]
        dichos = (str(x.get(k) or "").strip() for x in escritas for k in ("numero", "hasta"))
        return max(((int(m[1]), n) for n in dichos if (m := patron.fullmatch(n))), default=(0, ""))

    def raro(self, f):
        """Lo que casi siempre es un descuido en una factura que se va a emitir (la de `calcular`), dicho para quien la hace, y qué número llevará si sigue a los de otro
        programa. No lo impide, que puede estar bien: la pantalla lo pregunta con una segunda pulsación, porque después ya no se cambia."""
        c, sale, serie = f.get("destinatario") or {}, [], _serie(f)
        with self.b._db() as db:
            empieza = not db.execute("SELECT 1 FROM emitidas WHERE serie = ? LIMIT 1", (serie,)).fetchone()
        if empieza and (ya := self.de_antes(serie))[0]:
            sale.append(f"Llevará el número {serie}-{ya[0] + 1:05d}: sigue a la {ya[1]}, que está apuntada en «Ingresos».")
        if f.get("rectificadas"):
            todas, total, hoy = self.todas(), round(f["total"] + f.get("iva_oss", 0), 2), date.fromisoformat(f["fecha"])
            por, r, de_otra = {x["numserie"]: x for x in todas}, f["rectificadas"][0], False
            for _ in todas:  # la primera, si se rectifica una rectificativa
                if not (la_de_aqui(r, por) or {}).get("rectificadas"):
                    break
                r, de_otra = por[r["numserie"]]["rectificadas"][0], True
            de, queda = r["numserie"], self.sin_rectificar(**r, hoy=hoy)
            if queda is None:  # la hizo otro programa y no está en «Ingresos»: no se sabe de cuánto era
                if ya := self._rectificativas(todas).get((de, r["fecha"][:4])):
                    sale.append(f"La {de} ya está rectificada por la {' y la '.join(x['numserie'] for x in ya)}.")
                elif f["tipo"] == "R1" and self.de_otro_programa(todas, hoy):
                    sale.append(f"La {de} no está entre las ventas apuntadas en los trimestres: mira que sean su número y su fecha, que ya no se podrán cambiar.")
            elif queda["facturado"] > 0 and round(queda["total"] + total, 2) < 0:
                sale.append((f"La {de} ya está rectificada por la {' y la '.join(queda['por'])}, y con esta se devuelve" if queda["por"] else "Con esta se devuelve")
                            + f" más de lo que se facturó ({_eur(queda['facturado'])}).")
            if total >= 0 and not de_otra and (queda is None or queda["facturado"] > 0):
                sale.append(f"Con esta se cobran {_eur(total)} más: lo que se devuelve o se rebaja va en negativo." if total else "El total es cero.")
            return sale
        if c.get("pais", "ES") == "ES" and not f.get("igic_ipsi") and any(x.get("causa") in ("E2", "N2") for x in f["desglose"]):
            sale.append(f"Va sin IVA como si el cliente fuera de otro país{', y ' + c['nombre'] + ' es de España' if c else ''}.")
        if f["cuota"] and c.get("pais") in vf.UE | {vf.XI} and not c.get("particular"):
            sale.append(f"Lleva IVA de aquí, y {c['nombre']} es una empresa de otro país de la UE con su número de IVA: lo normal es que vaya sin él.")
        if f["total"] <= 0:
            sale.append("El total es cero." if not f["total"] else "El total es negativo: para devolver o rebajar algo de una factura ya hecha está «Rectificar», en «Emitidas», "
                                                                       "también si la hiciste con otro programa.")
        return sale

    def rectificar(self, numserie, lineas, motivo="", hoy=None, con_iva=False):
        """Rectificativa por diferencias: `lineas` lleva lo que cambia (en negativo lo que se devuelve)."""
        return self.emitir(self.de_rectificativa(numserie, lineas, motivo, con_iva), hoy)

    def de_rectificativa(self, numserie, lineas, motivo="", con_iva=False):
        """Los datos (los de `emitir`) de la rectificativa de esa factura."""
        f = self.factura(numserie)
        if not f:
            raise NoSePuede("Esa factura no existe.")
        if f["anulada"]:
            raise NoSePuede("Esa factura está anulada.")
        if f["tipo"] in SOLO_IVA:
            raise NoSePuede("Esa rectificativa solo baja el IVA de una factura que no se ha cobrado: si no tocaba hacerla, anúlala.")
        return {
            "tipo": "R5" if f["tipo"] in ("F2", "R5") else "R1",  # la de una simplificada, o de su rectificativa, sin destinatario
            "cliente": f["destinatario"],
            "lineas": lineas,
            "con_iva": con_iva,
            "descripcion": motivo or f"Rectifica la {numserie}",
            "rectifica": {"numserie": numserie, "fecha": f["fecha"]},
            **({"oss": f["oss"]} if f.get("oss") else {}),  # la de la factura que rectifica
            **({"retencion": f["retencion"]["tipo"]} if f.get("retencion") else {}),  # la de la factura que rectifica
        }

    def de_rectificativa_de_otro(self, datos):
        """Los datos (los de `emitir`) de la rectificativa de una factura hecha con otro programa. `datos`: los de la pantalla, con su número y su día en
        «rectifica» y su tipo: de una completa (F1), otra completa; de un tique (F2), sin cliente."""
        r, cliente, completa = _la_rectificada(datos["rectifica"]), datos.get("cliente") or {}, datos.get("tipo") != "F2"
        if la_de_aqui(r, {f["numserie"]: f for f in self.todas()}):
            raise NoSePuede(f"La {r['numserie']} está hecha con este programa: rectifícala desde la lista de «Emitidas».")
        if completa and not _texto(cliente.get("direccion") or "", 200):
            raise NoSePuede("Una factura completa necesita el domicilio del cliente (art. 6 del Reglamento de facturación).")
        return {"tipo": "R1" if completa else "R5", "cliente": cliente, "lineas": datos.get("lineas") or [], "con_iva": datos.get("con_iva") is True,
                "descripcion": f"Rectifica la {r['numserie']}", "rectifica": r, **({"retencion": datos.get("retencion")} if completa else {})}

    # ------------------------------------------------------------ consultar
    def tipo_de_siempre(self, facturas=None, hoy=None):
        """El tipo de IVA con que empieza una línea en «Emitir» («21», «0:E1»…): el de lo último que se emitió (y no se anuló) con el IVA de aquí; sin nada
        emitido, el 10 en la hostelería y el general en lo demás; a quien todo lo tiene exento («Datos del año»), sin IVA. Se cambia en la
        línea: es lo que sale puesto, no una regla. Lo que fue sin IVA por ser para ese cliente (`DEL_CLIENTE`) no dice nada del siguiente: el de cada
        uno sale al elegirlo (`pantalla._clientes`)."""
        datos = self.b.hoja((hoy or date.today()).year)["datos"]
        if datos.get("regimen_iva") == "exento":
            return "0:E1"
        for f in self.todas() if facturas is None else facturas:
            if f["lineas"] and not (f.get("oss") or f.get("rectificadas") or f.get("anulada")) and (suyo := iva_de(f["lineas"])).partition(":")[2] not in DEL_CLIENTE:
                return suyo
        epigrafe = re.sub(r"\D", "", str(datos.get("epigrafe", "")))
        # sin `ajustes`, que apunta el número de la instalación la primera vez: esto lo pregunta también quien solo consulta
        return "10" if self.b.leido("emision.json", {}).get("hosteleria") or epigrafe[:2] in ("67", "68") else "21"

    def clase_de_siempre(self, facturas=None, hoy=None):
        """«F1» (completa) o «F2» (tique): con cuál empieza «Emitir». La de lo último que se emitió; sin nada emitido, un tique en lo que se cobra en el
        momento (tiendas, bares, hoteles, taxis, peluquerías) y en quien no dice qué hace, y completa en lo demás, que suele ser para empresas."""
        for f in self.todas() if facturas is None else facturas:
            if f["tipo"] in ("F1", "F2") and not f.get("anulada"):
                return f["tipo"]
        epigrafe = re.sub(r"\D", "", str(self.b.hoja((hoy or date.today()).year)["datos"].get("epigrafe", "")))
        return "F2" if self.ajustes["hosteleria"] or not epigrafe or epigrafe.startswith(("64", "65", "66", "67", "68", "721", "97")) else "F1"

    def todas(self):
        with self.b._db() as db:
            anuladas = {  # una anulación que la AEAT rechazó no anula nada: la factura sigue contando
                r["numserie"]
                for r in db.execute(
                    "SELECT numserie FROM registros WHERE clase = 'anulacion' AND estado != 'Incorrecto'"
                )
            }
            estados = {}
            for r in db.execute(
                "SELECT numserie, clase, estado FROM registros ORDER BY n"
            ):
                estados[r["numserie"]] = r["estado"]
            filas = db.execute(
                "SELECT * FROM emitidas ORDER BY fecha DESC, id DESC"
            ).fetchall()
            corregidos = {r["numserie"]: json.loads(r["datos"]) for r in db.execute("SELECT numserie, datos FROM correcciones ORDER BY n")}
        return [
            json.loads(r["datos"])
            | ({"destinatario": corregidos[r["numserie"]]} if r["numserie"] in corregidos else {})
            | {
                "anulada": r["numserie"] in anuladas,
                "envio": estados.get(r["numserie"], ""),
            }
            for r in filas
        ]

    def factura(self, numserie):
        return next((f for f in self.todas() if f["numserie"] == numserie), None)

    def comprobar_cadena(self):
        """Lista de problemas: una huella que no sale o un registro que no encadena con el anterior. Vacía si todo está bien."""
        return list(self.b.una_vez("cadena", self._comprobar_cadena))

    def _comprobar_cadena(self):
        mal, antes = [], ""
        with self.b._db() as db:
            for r in db.execute(
                "SELECT n, numserie, xml, huella FROM registros ORDER BY n"
            ):
                try:
                    dice, sale, anterior = vf.comprobar(r["xml"])
                except ParseError:  # ya no es XML (tocado o cortado): un problema más de la cadena, no un fallo del programa
                    mal.append(f"El registro de la {r['numserie']} no se puede leer: se ha tocado por fuera del programa.")
                    antes = r["huella"]
                    continue
                if dice != sale or dice != r["huella"]:
                    mal.append(
                        f"El registro de la {r['numserie']} no da su huella: se ha tocado por fuera del programa."
                    )
                if anterior != antes:
                    mal.append(
                        f"El registro de la {r['numserie']} no encadena con el anterior: falta o sobra alguno."
                    )
                antes = r["huella"]
        return mal

    def pendientes(self):
        with self.b._db() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT n, clase, numserie, xml, generado FROM registros WHERE estado = 'pendiente' ORDER BY n"
                )
            ]

    def espera(self):
        """Segundos que faltan para poder enviar otra vez: los que marcó la AEAT en su última respuesta (TiempoEsperaEnvio, art. 16.2 de
        la Orden). Se guarda en la carpeta, para que lo respeten también la orden de terminal y otra pantalla abierta."""
        f = self.b.datos / "envio-aeat.json"
        try:
            no_antes = datetime.fromisoformat(json.loads(f.read_text())["no_antes"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0
        return max(0, round((no_antes - datetime.now().astimezone()).total_seconds()))

    def enviar(self, certificado, clave, mandar=vf.enviar, **kw):
        """Envía lo pendiente a la AEAT. `mandar` se cambia en las pruebas para no salir a internet. Uno cada vez: lo pendiente se lee
        con el cerrojo puesto, cuando ya ha acabado (y ha apuntado lo suyo) el envío de otra pantalla o de la orden de terminal; si no,
        el mismo registro salía dos veces y la segunda respuesta («duplicado») pisaba la buena."""
        with _cerrojo(self.b.datos / "envio-aeat.lock"):
            return self._enviar(certificado, clave, mandar, **kw)

    def _enviar(self, certificado, clave, mandar, **kw):
        if n := self.espera():
            raise NoSePuede(f"La AEAT pide esperar entre envíos: se podrá enviar dentro de {n} s.")
        if self.comprobar_cadena():
            raise NoSePuede(
                "La cadena de registros está rota: no se envía nada hasta aclararlo."
            )
        lista = self.pendientes()[: vf.MAXIMO_ENVIO]
        if not lista:
            return {"estado": "", "lineas": []}
        ahora = datetime.now().astimezone()
        # lo que sale tan tarde es que no pudo salir antes (sin red, la AEAT caída, el programa cerrado): se avisa de la incidencia
        incidencia = any((ahora - datetime.fromisoformat(x["generado"])).total_seconds() > vf.TARDE for x in lista)

        def apuntar(resultado):
            with self.b._db() as db:
                db.execute("INSERT INTO envios (cuando, registros, incidencia, resultado) VALUES (?,?,?,?)",
                           (vf.ahora(), json.dumps([x["n"] for x in lista]), int(incidencia), resultado[:1000]))

        try:
            crudo = mandar(vf.sobre(self.emisor(), [x["xml"] for x in lista], incidencia), certificado, clave, self.ajustes["entorno"], **kw)
        except Exception as x:
            apuntar(f"No se ha podido enviar: {x}")
            raise
        privado.escribir(self.b.datos / "ultima-respuesta-aeat.xml", crudo)  # para mirarla si algo no cuadra; no lleva nada secreto
        try:
            r = vf.respuesta(crudo)
        except Exception:
            apuntar("La respuesta no es XML")
            return {"error": "la AEAT ha contestado algo que no es XML: mira .facturas/ultima-respuesta-aeat.xml"}
        if "error" in r:
            apuntar(f"Rechazado entero: {r['error']}")
            return r
        apuntar(f"{r['estado']}" + (f" CSV {r['csv']}" if r.get("csv") else ""))
        no_antes = datetime.now().astimezone() + timedelta(seconds=r.get("espera", 60))
        self.b._escribir("envio-aeat.json", {"no_antes": no_antes.isoformat(timespec="seconds")})
        por = {(l["numserie"], l["operacion"] == "Anulacion"): l for l in r["lineas"]}
        with self.b._db() as db:
            # lo que ya salió en un envío del que no se supo la respuesta (no llegó o no se entendió): si ahora la AEAT lo rechaza por
            # duplicado es que aquella vez lo aceptó, y se apunta como dice que lo tiene, no como rechazado (corregirlo después lo
            # mandaría como si la AEAT no tuviera ninguno)
            sin_respuesta = {n for (ns,) in db.execute("SELECT registros FROM envios WHERE resultado LIKE 'No se ha podido enviar:%' "
                                                       "OR resultado = 'La respuesta no es XML'") for n in json.loads(ns)}
            for x in lista:
                l = por.get((x["numserie"], x["clase"] == "anulacion"))
                if l:
                    ya = l["duplicado"] and vf.YA_LO_TIENE[x["clase"]].get(l["duplicado"]["estado"])
                    if ya and l["estado"] == "Incorrecto" and x["n"] in sin_respuesta:
                        # la respuesta que no llegó: su estado y, si lo aceptó con errores, cuáles
                        l.update(estado=ya, codigo=l["duplicado"]["codigo"], texto=l["duplicado"]["texto"], repetido=True)
                    db.execute(  # solo si sigue pendiente: lo que ya apuntó otro envío no se pisa con lo que conteste este
                        "UPDATE registros SET estado = ?, respuesta = ? WHERE n = ? AND estado = 'pendiente'",
                        (l["estado"], json.dumps(l, ensure_ascii=False), x["n"]),
                    )
        return r

    def ingresos(self, año):
        """Líneas para el trimestre (como las de «Ingresos»): una por tipo de IVA de cada factura no anulada. Las de una rectificativa
        dicen en «rectifica» la fecha de la operación que rectifican (la más antigua): el 349 y el 369 solo restan sin más lo que
        rectifica una operación de su mismo periodo."""
        from .fondos import ya_pagado

        sale, todas = [], self.todas()
        por = {f["numserie"]: f for f in todas}

        def operacion(r, vistas=()):  # si rectifica otra rectificativa, es la de la primera
            f = la_de_aqui(r, por) or {}
            suyas = [x for x in f.get("rectificadas") or [] if x["numserie"] not in vistas]
            return min(operacion(x, (*vistas, r["numserie"])) for x in suyas) if suyas else f.get("fecha_operacion") or f.get("fecha") or r.get("fecha") or ""

        for f in todas:
            cuando = f.get("fecha_operacion") or f["fecha"]  # el IVA se debe cuando se hace la operación
            if f["anulada"] or cuando[:4] != str(año):
                continue
            rectifica = min((operacion(r) for r in f.get("rectificadas") or []), default="")
            c = f.get("destinatario") or {}
            retenido = (f.get("retencion") or {}).get("importe", 0)
            for x, suya in zip(f["desglose"], _retencion_por_tipos(f)):
                sale.append(
                    {
                        "t": (int(cuando[5:7]) - 1) // 3 + 1,
                        "fecha": cuando,
                        "numero": f["numserie"],
                        "hasta": "",
                        "nif": c.get("nif", ""),
                        "nombre": c.get("nombre", ""),
                        "pais": c.get("pais", "ES") if c else "ES",
                        "base": x["base"],
                        "tipo": x["tipo"],
                        "cuota": x["cuota"],
                        "ingreso": x["base"],
                        "retencion": suya,
                        "de": f"Factura emitida {f['numserie']}",
                        "emitida": True,
                        "tipo_factura": f["tipo"],  # el libro dice lo mismo que el registro que se mandó: la rectificativa de aquí es R1 y no R4
                        # para los libros: el tipo de retención que dice la factura, y el día en que se expidió si no es el de la operación (art. 63.3
                        # del Reglamento del IVA: van las dos fechas)
                        **({"ret_tipo": f["retencion"]["tipo"]} if suya else {}),
                        **({"expedida": f["fecha"]} if cuando != f["fecha"] else {}),
                        **({"particular": True} if c.get("particular") and not f.get("oss") else {}),  # de la UE, con su documento: ni 349 ni casilla 59
                        # para el criterio de caja, de la factura entera: su precio (sin lo que se retiene), lo que se cobra, que puede llevar suplidos o
                        # descontar una provisión, y lo que esa provisión ya paga del precio
                        "cobrar": {"precio": round(f["total"] + f.get("iva_oss", 0) - retenido, 2), "debe": f.get("a_pagar", f["total"]), "ya": ya_pagado(f)},
                        **({"rectifica": rectifica} if rectifica else {}),
                        # lo que no se ha cobrado: baja el IVA y no la venta; «rebaja», la base de ese IVA, para el 303, el 390 y el libro
                        **({"solo_iva": f["tipo"], "rebaja": x["rebaja"]} if f["tipo"] in SOLO_IVA else {}),
                        **({"causa": x["causa"]} if x.get("causa") else {}),
                        # ventanilla única: no sujeta aquí (casilla 123 del 303) y el IVA del país del comprador, aparte (369)
                        **({"tipo": 0, "cuota": 0, "causa": "N2", "oss": x["oss"], "oss_clase": f["oss"]["clase"], "tipo_oss": x["tipo"],
                            "iva_oss": x["cuota"]} if x.get("oss") else {}),
                        # recargo de equivalencia cobrado: como en las compras, «recargo» es el importe (va al 303 y al 390, no al 130)
                        **({"recargo": x["cuota_recargo"], "recargo_tipo": x["recargo"]} if x.get("recargo") else {}),
                    }
                )
        return sale

    def envios(self):
        """El rastro de los envíos, del último al primero."""
        with self.b._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM envios ORDER BY n DESC")]

    # ------------------------------------------------------------ SPFE (factura electrónica entre empresas)
    def ubl(self, numserie):
        """La factura en UBL con el perfil de la SPFE (bytes)."""
        from . import ubl

        f = self.factura(numserie)
        if not f:
            raise NoSePuede("Esa factura no existe.")
        if f.get("oss"):
            raise NoSePuede("Una venta a un particular por la ventanilla única no va a la SPFE (es entre empresas).")
        suyo = self._electronica(f)
        return ubl.escrito(ubl.factura(f, suyo, suyo["direccion"], self.ajustes["entorno"]))

    def spfe(self):
        """{numserie: {"dentro": si está dada de alta en la SPFE, "localizador", "estado": lo último comunicado («cobrada»…),
        "ultimo": lo último apuntado}}."""
        por = {}
        with self.b._db() as db:
            for r in map(dict, db.execute("SELECT * FROM spfe ORDER BY n")):
                x = por.setdefault(r["numserie"], {"dentro": False, "localizador": "", "estado": "", "ultimo": None})
                x["ultimo"] = r
                if r["bien"] and r["accion"] == "enviar":
                    x.update(dentro=True, localizador=r["localizador"], estado="")
                elif r["bien"] and r["accion"] == "anular":
                    x.update(dentro=False, estado="")
                elif r["bien"] and r["accion"] != "validar":
                    x["estado"] = "" if r["accion"].startswith("no ") else r["accion"]
        return por

    def _a_la_spfe(self, accion, operacion, adjuntos, numseries, ctx, mandar):
        """Manda y apunta lo que contesta, factura a factura (o el fallo, a todas). Devuelve lo que leyó `spfe.leer`."""
        from . import spfe

        entorno = self.ajustes["entorno"]
        cabeceras, cuerpo = spfe.validacion(adjuntos[0][1]) if operacion == "validar" else spfe.mensaje(self.emisor()["nif"], operacion, adjuntos)
        cuando = vf.ahora()
        try:
            r = spfe.leer(*mandar(operacion, cabeceras, cuerpo, ctx, entorno))
        except spfe.NoContesta as x:
            r = {"codigo": "", "texto": str(x), "facturas": [], "fallo": True}
        por = {x["numserie"]: x for x in r["facturas"]}
        with self.b._db() as db:
            for n in numseries:
                x = por.get(n)
                db.execute("INSERT INTO spfe (cuando, entorno, accion, numserie, bien, codigo, texto, localizador) VALUES (?,?,?,?,?,?,?,?)",
                           (cuando, entorno, accion, n, int(bool(x["bien"]) if x else r["codigo"] == "200"), ", ".join(x["codigos"]) if x else r["codigo"],
                            " | ".join(t for t in x["textos"] if t) if x else r["texto"], x["localizador"] if x else ""))
        return r

    def spfe_validar(self, numserie, ctx, mandar=None):
        """Comprueba una factura con el servicio de validación de la AEAT (solo en pruebas; no la registra)."""
        from . import spfe

        if self.ajustes["entorno"] != "pruebas":
            raise NoSePuede("La validación de la SPFE solo existe en el entorno de pruebas.")
        return self._a_la_spfe("validar", "validar", [("factura.xml", self.ubl(numserie))], [numserie], ctx, mandar or spfe.llamar)

    def spfe_enviar(self, numseries, ctx, mandar=None):
        """Remite a la SPFE las facturas (hasta 100 por vez) que no estén ya dadas de alta en ella."""
        from . import spfe

        ya = {n for n, x in self.spfe().items() if x["dentro"]}
        numseries = [n for n in dict.fromkeys(numseries) if n not in ya]
        if not numseries:
            raise NoSePuede("Esas facturas ya están en la SPFE.")
        if len(numseries) > spfe.MAXIMO:
            raise NoSePuede(f"Como mucho {spfe.MAXIMO} facturas por envío.")
        adjuntos = [(f"{n}.xml", self.ubl(n)) for n in numseries]
        return self._a_la_spfe("enviar", "enviar", adjuntos, numseries, ctx, mandar or spfe.llamar)

    def spfe_anular(self, numserie, motivo, ctx, mandar=None, hoy=None):
        """Quita de la SPFE una factura que no debió emitirse (si solo estaba mal, se rectifica)."""
        from . import spfe

        f = self.factura(numserie)
        if not f or not self.spfe().get(numserie, {}).get("dentro"):
            raise NoSePuede("Esa factura no está en la SPFE.")
        motivo = str(motivo or "").strip()
        if not motivo:
            raise NoSePuede("Di por qué se anula: la SPFE solo la quita si no debió emitirse.")
        doc = spfe.respuesta_anulacion(self.emisor(), numserie, f["fecha"], motivo, (hoy or date.today()).isoformat())
        return self._a_la_spfe("anular", "anular", [("anulacion.xml", doc)], [numserie], ctx, mandar or spfe.llamar)

    def spfe_estado(self, numserie, estado, fecha, ctx, mandar=None):
        """Comunica a la SPFE que una factura se ha cobrado o ha resultado impagada (o lo deshace): `estado`, de `spfe.ESTADOS`."""
        from . import spfe

        f = self.factura(numserie)
        if not f or not self.spfe().get(numserie, {}).get("dentro"):
            raise NoSePuede("Esa factura no está en la SPFE.")
        if estado not in spfe.ESTADOS:
            raise NoSePuede("El estado es «cobrada», «impagada» o deshacer uno de ellos.")
        fecha = fecha_iso(fecha)
        if not fecha:
            raise NoSePuede("La fecha no se entiende: escríbela como 10/05/2026.")
        doc = spfe.respuesta_estado(self.emisor(), [(numserie, f["fecha"], spfe.ESTADOS[estado], fecha)])
        return self._a_la_spfe(estado, "estado", [("estado.xml", doc)], [numserie], ctx, mandar or spfe.llamar)

    def pdf(self, numserie):
        f = self.factura(numserie)
        if not f:
            raise NoSePuede("Esa factura no existe.")
        suyo = self.quien_la_dio(f)
        return documento(f, suyo, self.ajustes | {"direccion": suyo["direccion"]})

    def facturae(self, numserie, dir3=None, contraseña=None, firmar=True, certificado=None, clave=None):
        """La factura en Facturae 3.2.2 (bytes): firmada con el certificado del negocio (el de VERI*FACTU), o sin firmar para firmarla
        con otro programa. `dir3`: los códigos de FACe del cliente (oficina, organo, unidad), que se recuerdan para la próxima."""
        from . import facturae

        f = self.factura(numserie)
        if not f:
            raise NoSePuede("Esa factura no existe.")
        if f.get("oss"):
            raise NoSePuede("Una venta a un particular por la ventanilla única no sale en Facturae (es para FACe y empresas).")
        a, nif = self.ajustes, (f.get("destinatario") or {}).get("nif", "")
        if dir3 is not None:
            dir3 = {k: str(dir3.get(k) or "").strip().upper()[:10] for k in ("oficina", "organo", "unidad")}
            if any(dir3.values()) and a.get("dir3", {}).get(nif) != dir3:
                with _cerrojo(self.b.datos / "emision.lock"):
                    guardado = self.b.leido("emision.json", {})
                    self.b._escribir("emision.json", {**guardado, "dir3": {**guardado.get("dir3", {}), nif: dir3}})
            dir3 = dir3 if any(dir3.values()) else None
        suyo = self._electronica(f)
        documento = facturae.factura(f, suyo, suyo["direccion"], dir3)
        if not firmar:
            return facturae.escrito(documento)
        certificado, clave = certificados.par(certificado or a.get("certificado"), clave or a.get("clave"))
        if not certificado or not clave:
            raise NoSePuede("Para firmarla, escribe abajo dónde está el certificado del negocio (el fichero .p12 o .pfx).")
        return facturae.firmar(documento, certificado, clave, contraseña or None)


def _cliente(c, tipo, particular=False, presupuesto=False):
    """`particular`: un particular de otro país de la UE: se identifica con su documento, no con un número de IVA. `presupuesto`: lo que falte del
    cliente, menos su nombre, se pide al facturarlo; lo que se escriba tiene que ser bueno."""
    cliente = {
        "nombre": _texto(c.get("nombre", ""), 120),
        "nif": solo_codigo_nif(c.get("nif", "")),
        "direccion": _texto(c.get("direccion", ""), 200),  # va en la factura, no en el registro
        "pais": str(c.get("pais") or "ES").strip().upper(),
    }
    if cliente["pais"] == "UK":
        raise NoSePuede("El Reino Unido es GB (Irlanda del Norte, XI).")
    if cliente["pais"] == "EL":  # Grecia, como se escribe en su número de IVA y en la ventanilla única: como país, el código ISO
        cliente["pais"] = "GR"
    if cliente["pais"] not in vf.PAISES | {vf.XI}:  # otro código haría que la AEAT rechazase el envío entero
        raise NoSePuede("El país del cliente se escribe con su código de dos letras: ES, FR, PT, GB, US…")
    extranjero = cliente["pais"] != "ES"
    if extranjero:
        cliente["nif"] = re.sub(r"[^A-Z0-9]+", "", str(c.get("nif", "")).upper())[:20]
        if not particular and cliente["pais"] in vf.UE and cliente["nif"] and not cliente["nif"].startswith(("EL", "GR") if cliente["pais"] in ("EL", "GR") else cliente["pais"]):
            cliente["nif"] = ("EL" if cliente["pais"] == "GR" else cliente["pais"]) + cliente["nif"]
    if presupuesto and not cliente["nombre"]:
        raise NoSePuede("Escribe para quién es el presupuesto: basta su nombre.")
    sin_nif = presupuesto and not cliente["nif"]
    if not sin_nif and (not cliente["nombre"] or not (cliente["nif"] if extranjero else nif_valido(cliente["nif"]))):
        raise NoSePuede(
            "Una factura completa necesita el nombre y un NIF español válido del cliente (o, si es de otro país, su número de identificación)."
        )
    if cliente["pais"] == vf.XI and not sin_nif:
        cliente["nif"] = cliente["nif"] if cliente["nif"].startswith("XI") else "XI" + cliente["nif"]
        if not re.fullmatch(r"XI(\d{9}|\d{12}|(GD|HA)\d{3})", cliente["nif"]):
            raise NoSePuede(f"El número de IVA {cliente['nif']} no tiene la forma de los de Irlanda del Norte (XI y 9 o 12 cifras).")
    if particular and extranjero:
        cliente["particular"] = True
    elif extranjero and cliente["pais"] in vf.UE and not sin_nif and not iva_ue_valido(cliente["nif"]):
        raise NoSePuede(f"El número de IVA {cliente['nif']} no es válido en {cliente['pais']}: compruébalo (la AEAT rechazaría el registro). Si el cliente es un "
                        "particular, márcalo: va con su documento.")
    if not cliente["direccion"] and tipo == "F1" and not presupuesto:
        raise NoSePuede("Una factura completa necesita el domicilio del cliente (art. 6 del Reglamento de facturación).")
    if c.get("recargo"):  # comercio minorista en recargo de equivalencia: se le cobra el recargo (solo en España)
        if extranjero:
            raise NoSePuede("El recargo de equivalencia solo se cobra a clientes de España.")
        if tipo == "F1" and re.match(r"[ABCD]\d", cliente["nif"]):  # la que rectifica otra lleva lo que llevaba
            raise NoSePuede("Una sociedad no puede estar en recargo de equivalencia, que es de tiendas de personas o de comunidades de bienes "
                            "(arts. 148 y 156 de la Ley del IVA): quita la marca.")
        cliente["recargo"] = True
    return cliente


def _regimen(datos):
    """Clave de régimen de lo que se emite un año, de sus «Datos del año»: 18, 20, 07 o None (la 01)."""
    return {"recargo": "18", "simplificado": "20"}.get(datos.get("regimen_iva")) or ("07" if datos.get("criterio_caja") == "si" else None)


# Grecia: como país del cliente es GR (ISO 3166, el que va al registro); en la ventanilla única (su tabla de tipos y el 369), EL, como
# en su número de IVA
_GRECIA = {"GR": "EL"}


def _serie(f):
    """La serie, con su año, de una factura calculada (`Emision.calcular`)."""
    return (SERIE_INVERSION if f["tipo"] == "F1" and any(l.get("causa") == "S2" for l in f["lineas"]) else SERIES[f["tipo"]]) + f["fecha"][:4]


def la_de_aqui(r, por):
    """La factura de aquí que una rectificativa dice que rectifica (`r`), o None si la hizo otro programa, que puede haber puesto el mismo número a una de otro día.
    `por`: {número: factura}."""
    f = por.get(r["numserie"])
    return f if f and r.get("fecha", f["fecha"]) == f["fecha"] else None


def _la_rectificada(r, hoy=""):
    """{numserie, fecha} de la factura que se rectifica. Si se hizo con otro programa, lo ha escrito una persona."""
    if not isinstance(r, dict):
        raise NoSePuede("Una rectificativa tiene que decir qué factura rectifica.")
    numero, fecha = _texto(r.get("numserie") or "", 60), fecha_iso(r.get("fecha"))
    if not numero:
        raise NoSePuede("Escribe el número de la factura que se rectifica.")
    if not fecha or hoy and fecha > hoy:
        raise NoSePuede(f"Escribe el día en que se hizo la {numero}{', que no puede ser posterior a hoy' if fecha else ''}.")
    return {"numserie": numero, "fecha": fecha}


def _como_factura(xs):
    """Las líneas de «Ingresos» de una venta (`apuntes.leer`), como una factura completa, o None si aquí no se le puede hacer una rectificativa: lo que no es una
    venta o ya resta, la ventanilla única (no se sabe el país), la compensación de la agricultura y el recargo del tabaco."""
    if sum(x["base"] for x in xs) <= 0 or any(x.get("que_es") or x.get("solo_iva") or x.get("oss") or x["tipo"] not in TIPOS_IVA
                                              or x.get("recargo") and x["recargo_tipo"] != vf.RECARGOS.get(x["tipo"]) for x in xs):
        return None
    por = {}
    for x in xs:
        s = por.setdefault((x["tipo"], "" if x["tipo"] else x.get("causa") or "E1"), {"base": 0, "cuota": 0, "cuota_recargo": 0})
        for k, v in (("base", x["base"]), ("cuota", x["cuota"]), ("cuota_recargo", x.get("recargo") or 0)):
            s[k] = round(s[k] + v, 2)
    x, numero, recargo = xs[0], xs[0]["numero"], any(s["cuota_recargo"] for s in por.values())
    desglose = [{"tipo": t, "base": s["base"], "cuota": s["cuota"], **({"causa": c} if c else {}), **({"recargo": vf.RECARGOS[t], "cuota_recargo": s["cuota_recargo"]} if recargo and t else {})}
                for (t, c), s in sorted(por.items())]
    base, cuota, retenido = (round(sum(n), 2) for n in ((s["base"] for s in desglose), (s["cuota"] + s.get("cuota_recargo", 0) for s in desglose), (x["retencion"] for x in xs)))
    pais = "ES" if nif_valido(x["nif"]) else x.get("pais") or (nif_ue(x["nif"]) or ("ES",))[0]
    return {"numserie": numero, "fecha": x["fecha"], "tipo": "F1", "destinatario": {"nombre": x["nombre"], "nif": x["nif"], "direccion": "", "pais": {"EL": "GR"}.get(pais, pais),
                                                                                    **({"recargo": True} if recargo else {})},
            "lineas": [{"concepto": f"Abono de la {numero}", "cantidad": 1, "precio": s["base"], "importe": s["base"], "tipo": s["tipo"], **({"causa": s["causa"]} if s.get("causa") else {})}
                       for s in desglose if s["base"]],
            "desglose": desglose, "cuota": cuota, "total": round(base + cuota, 2),
            # lo que se le retuvo, en el tanto por ciento que lo da (15, 7, 19…) y no en el que salga de dividir unos céntimos
            **({"retencion": {"tipo": next((p for p in (15, 7, 19, 2, 1, 24) if centimos(base * p / 100) == retenido), round(retenido / base * 100, 2)), "importe": retenido}} if retenido > 0 else {})}


def _segun_el_cliente(lineas, cliente):
    """Lo que va sin IVA por quién es el cliente pide que lo sea: al emitir y al corregir sus datos."""
    causas = {l.get("causa") for l in lineas}
    if "E5" in causas and not (cliente and cliente["pais"] in vf.UE | {vf.XI} and not cliente.get("particular")):
        # art. 25 de la Ley del IVA: solo a una empresa de otro país de la UE, identificada con su NIF-IVA (validación 15.5.1)
        raise NoSePuede("Vender sin IVA mercancía a otro país de la UE solo vale en una factura completa a una empresa de allí, con su número de IVA "
                        "(exención E5).")
    if "S2" in causas and not (cliente and cliente["pais"] == "ES"):
        # el NIF de quien declara el IVA es obligatorio (art. 6.1.d del Reglamento de facturación; validación 15.4: ni F2 ni R5)
        raise NoSePuede("Con inversión del sujeto pasivo, el IVA lo declara el cliente: tiene que ser una factura completa a una empresa o un "
                        "profesional con NIF español. A un cliente de otro país, elige que es un servicio, mercancía a una empresa de la UE o una "
                        "exportación.")


def _venta_oss(o, tipo, cliente):
    """{clase, pais} de una venta por la ventanilla única, comprobado; None si no lo es."""
    from . import oss

    if not o:
        return None
    if not isinstance(o, dict) or o.get("clase") not in oss.CLASES:
        raise NoSePuede("En la ventanilla única hay que decir si son bienes (ventas a distancia) o servicios.")
    pais = str(o.get("pais") or (cliente or {}).get("pais") or "").strip().upper()
    pais = _GRECIA.get(pais, pais)
    if pais not in oss.tabla():
        raise NoSePuede("La ventanilla única es para clientes de otro país de la UE: escribe su código (FR, DE, IT…).")
    if cliente and _GRECIA.get(cliente["pais"], cliente["pais"]) != pais:
        raise NoSePuede("El país del cliente y el de la ventanilla única no coinciden.")
    if cliente and cliente["nif"] and iva_ue_valido(cliente["nif"]):
        raise NoSePuede("Con su número de IVA, el cliente es una empresa: no va por la ventanilla única (entrega intracomunitaria o servicio "
                        "con inversión del sujeto pasivo).")
    if tipo not in ("F1", "F2", "R1", "R5"):
        raise NoSePuede("Ese tipo de factura no va por la ventanilla única.")
    return {"clase": o["clase"], "pais": pais}


def _retencion(pct, tipo, cliente, desglose):
    """{tipo, importe} de la retención de IRPF de la factura, o None. Sobre la base imponible; solo en una completa (o su rectificativa) a
    un cliente de España, que es quien la practica."""
    if pct in (None, "", 0, "0"):
        return None
    pct = _numero(pct)
    if not 0 < pct <= 47:
        raise NoSePuede("La retención de IRPF va del 1 al 47 % (lo normal, 15 %; 7 % los tres primeros años de actividad).")
    if tipo not in ("F1", "R1") or not cliente or cliente["pais"] != "ES":
        raise NoSePuede("La retención de IRPF solo va en una factura completa a un cliente de España.")
    base = round(sum(x["base"] for x in desglose), 2)
    return {"tipo": int(pct) if pct == int(pct) else pct, "importe": centimos(base * pct / 100)}


EXACTO = 8  # decimales con que se guardan la cantidad y el precio de una línea: los que lleva Facturae


def _numero(v, falta=None, decimales=2, que=""):
    """`que`: qué es y de qué línea («el precio de «Diseño»»), para decir cuál falta o cuál no se entiende."""
    escrito = isinstance(v, (int, float)) or str(v or "").strip()
    n = cantidad(v, decimales) if escrito else falta
    if n is None:
        raise NoSePuede(f"Falta {que}." if que and not escrito else f"«{v}» no es un número" + (f": mira {que}." if que else "."))
    return n


def _texto(v, largo):
    """Lo escrito en un campo de texto de la factura, en un renglón y sin los caracteres de control que se cuelan al pegar (el salto de
    línea de Word es U+000B): un XML no los admite, y el registro, Facturae y UBL de esa factura no se podrían leer ni enviar."""
    return " ".join(vf.NO_XML.sub(" ", str(v)).split())[:largo]


def exacto(n, minimo=2):
    """Una cantidad o un precio como se escribió, a la española: «1.250», «0,0825», «1,459». `minimo`: decimales que lleva siempre."""
    entero, _, dec = f"{n:,.{EXACTO}f}".partition(".")
    dec = dec.rstrip("0").ljust(minimo, "0")
    return entero.replace(",", ".") + ("," + dec if dec else "")


def _linea(l, n=1, presupuesto=False):
    if not isinstance(l, dict):
        raise NoSePuede("Una línea de la factura no se entiende.")
    concepto = _texto(l.get("concepto", ""), 200)
    if not concepto and not presupuesto:  # también en un tique (arts. 6.1.f y 7.1.e del Reglamento de facturación), y después ya no se puede añadir
        raise NoSePuede(f"Escribe el concepto de la línea {n}: la factura tiene que decir qué se vende.")
    de = f"de «{concepto}»" if concepto else f"de la línea {n}"
    tipo = _numero(l.get("tipo"), que=f"el IVA {de}")
    tipo = int(tipo) if tipo == int(tipo) else tipo
    causa = str(l.get("causa") or "").strip().upper()
    if tipo == 0 and causa not in vf.CAUSAS:
        raise NoSePuede("Una línea al 0 % tiene que decir por qué no lleva IVA: si está exenta (y por qué artículo), no sujeta o con inversión del sujeto pasivo.")
    # la cantidad y el precio, con los decimales que se escriban (0,125 kg; 1,459 €/l): redondearlos cambiaría el importe de la línea,
    # que se guarda con ella (al céntimo, la mitad hacia arriba) para que la factura, Facturae y UBL digan siempre el mismo
    cuanto, precio = _numero(l.get("cantidad"), 1.0, EXACTO, f"la cantidad {de}"), _numero(l.get("precio"), decimales=EXACTO, que=f"el precio {de}")
    return {"concepto": concepto, "cantidad": cuanto, "precio": precio, "importe": centimos(cuanto * precio),
            "tipo": tipo, **({"causa": causa} if tipo == 0 else {}),
            # el artículo del almacén, si se eligió de la lista: así la venta sale de sus existencias
            **({"codigo": c} if (c := str(l.get("codigo") or "").strip().upper()[:30]) else {})}


def iva_de(lineas):
    """El IVA de la primera línea, como lo elige la pantalla («21», «0:E1»…): de una factura, de lo escrito en un presupuesto o de una línea de «Ingresos». «» si
    no lo dice o no es de los que se emiten."""
    l = next((l for l in lineas or () if isinstance(l, dict) and str(l.get("tipo", "")).strip()), None)
    tipo, causa = cantidad(l["tipo"]) if l else None, str(l and l.get("causa") or "E1").upper()
    return "" if tipo not in TIPOS_IVA else f"{tipo:g}" if tipo else f"0:{causa}" if causa in vf.CAUSAS else ""


def _quitar_iva(lineas, lleva):
    """Pasa las líneas escritas con el IVA dentro a su precio y su importe sin él, y devuelve {(tipo, causa): lo que suman con él}. `lleva`: el tanto por ciento
    que lleva dentro cada tipo. La base de cada uno es lo escrito entre 1 más su IVA, al céntimo, y lo que falta hasta lo escrito es la cuota
    (`_cuadra`): 100 € al 21 % son 82,64 y 17,36, que calculando la cuota sobre la base no salen (82,64 da 99,99 y 82,65, 100,01)."""
    suman, bases = {}, {}
    for l in lineas:
        k, entre = (l["tipo"], l.get("causa", "")), 1 + lleva(l["tipo"]) / 100
        suman[k] = round(suman.get(k, 0) + l["importe"], 2)
        hasta = centimos(suman[k] / entre)  # lo que se redondea en una línea lo recoge la siguiente
        l["importe"], bases[k] = round(hasta - bases.get(k, 0), 2), hasta
        # con los menos decimales con que cantidad × precio sigue dando ese importe
        exactos = (l["precio"] / entre, l["importe"] / l["cantidad"] if l["cantidad"] else 0)
        l["precio"] = next((p for n in exactos for d in range(2, EXACTO + 1) if centimos(l["cantidad"] * (p := redondo(n, d))) == l["importe"]), redondo(exactos[0], EXACTO))
    return suman


def _cuadra(desglose, escrito, queda):
    """La cuota de cada tipo si no es la que sale de su base: con el IVA dentro del precio, lo que falta hasta lo `escrito` (`_quitar_iva`); y al rectificar todo lo
    que queda de un tipo (`_queda`), lo que queda de su cuota. En los dos casos se va, como mucho, en el céntimo del redondeo."""
    quedan = {(x["tipo"], x.get("causa", "")): x for x in (queda or {}).get("desglose", ())}
    for x in desglose:
        k = (x["tipo"], x.get("causa", ""))
        if (y := quedan.get(k)) and x["base"] and round(x["base"] + y["base"], 2) == 0:
            x.update({c: 0 - y[c] for c in ("cuota", "cuota_recargo") if c in x and c in y})  # «0 -» y no «-»: un cero, sin signo
        elif k in escrito:
            x["cuota"] = round(escrito[k] - x["base"] - x.get("cuota_recargo", 0), 2)


def _queda(f, rectificativas):
    """Lo que queda sin rectificar de una factura, con sus rectificativas vivas: {por: sus números, facturado, total, desglose, lineas}. De las líneas se quita lo ya
    devuelto (enteras o en unidades); lo que no casa con ninguna, como una rebaja, deja las de su IVA en una sola, con lo que queda."""
    todas = [f, *rectificativas]
    clave, suman = lambda x: (x["tipo"], x.get("causa", "")), {}
    for x in (x for y in todas for x in y["desglose"]):
        s = suman.setdefault(clave(x), {k: v for k, v in x.items() if k not in ("base", "cuota", "cuota_recargo")} | {k: 0 for k in ("base", "cuota", "cuota_recargo") if k in x})
        for k in ("base", "cuota", "cuota_recargo"):
            if k in x:
                s[k] = round(s.get(k, 0) + x[k], 2)
    lineas = [dict(l) for l in f["lineas"]]
    que = lambda l: (l["concepto"], clave(l), abs(l["precio"]))  # noqa: E731
    unidades = lambda l: -l["cantidad"] if l["precio"] < 0 else l["cantidad"]  # noqa: E731 (se devuelve con la cantidad o con el precio en negativo)
    for de_que, menos in ((que(l), unidades(l)) for y in rectificativas for l in y["lineas"]):
        if x := next((x for x in lineas if x["cantidad"] and que(x) == de_que and 0 <= 1 + menos / unidades(x) <= 1), None):
            x["cantidad"] = round(x["cantidad"] * (1 + menos / unidades(x)), EXACTO)
            x["importe"] = centimos(x["cantidad"] * x["precio"])
    lineas = [x for x in lineas if not rectificativas or x["cantidad"] and importe_linea(x)]
    for k, s in suman.items():
        if round(sum(importe_linea(x) for x in lineas if clave(x) == k) - s["base"], 2):
            lineas = [x for x in lineas if clave(x) != k] + ([{"concepto": f"Lo que queda de la {f['numserie']}", "cantidad": 1, "precio": s["base"], "importe": s["base"], "tipo": k[0],
                                                              **({"causa": k[1]} if k[1] else {})}] if s["base"] else [])
    total = lambda ys: round(sum(y["total"] + y.get("iva_oss", 0) for y in ys), 2)  # noqa: E731
    return {"por": [y["numserie"] for y in rectificativas], "facturado": total([f]), "total": total(todas), "desglose": list(suman.values()), "lineas": lineas}


def _retencion_por_tipos(f):
    """Lo que se retiene de cada línea del desglose, sobre su base: en el libro de ingresos cada una dice su tipo y su importe. Los céntimos del redondeo, en la
    de más base: entre todas suman lo que dice la factura."""
    r, bases = f.get("retencion"), [x["base"] for x in f["desglose"]]
    if not r:
        return [0] * len(bases)
    suyas, mayor = [centimos(b * r["tipo"] / 100) for b in bases], max(range(len(bases)), key=lambda i: abs(bases[i]))
    suyas[mayor] = round(suyas[mayor] + r["importe"] - sum(suyas), 2)
    return suyas


def _nif_iva(f, nif):
    """{«nif_iva»} de quien vende sin IVA a una empresa de otro país de la UE: en esa factura va su número de IVA, que es el NIF con ES delante (art. 6.1.d del
    Reglamento de facturación y art. 25 del RD 1065/2007). Si no, nada."""
    c = f.get("destinatario") or {}
    suya = c.get("pais") in vf.UE | {vf.XI} and not c.get("particular") and any(x.get("causa") in ("E5", "N2") for x in f["desglose"])
    return {"nif_iva": f"ES{nif}"} if suya else {}


def _descripcion(lineas):
    return (
        "; ".join(dict.fromkeys(l["concepto"] for l in lineas if l["concepto"]))[:500]
        or "Venta"
    )


# ---------------------------------------------------------------- la factura en PDF


def _qr(texto):
    """Matriz del QR (nivel M de corrección, como pide el art. 21 de la Orden), con segno (Python puro: igual en Linux, macOS y Windows)."""
    import segno

    return [[bool(c) for c in fila] for fila in segno.make_qr(texto, error="m", boost_error=False).matrix]


# Helvetica, la letra del PDF, solo tiene las letras de cp1252. Las demás se escriben con la más parecida (Łódź → Lódz) y el griego y
# el cirílico con su transcripción (los hay en la UE: Grecia, Chipre y Bulgaria), en vez de con «?». Solo en el PDF: en la factura
# guardada, en su registro, en Facturae y en UBL van como se escribieron
_PARECIDAS = {"ł": "l", "đ": "d", "ħ": "h", "ı": "i", "ŧ": "t", "ŋ": "n", "ĸ": "k", "‐": "-", "‑": "-", "‒": "-", "−": "-",
              **dict(zip("αβγδεζηθικλμνξοπρσςτυφχψω", "a v g d e z i th i k l m n x o p r s s t y f ch ps o".split())),
              **dict(zip("абвгдежзийклмнопрстуфхцчшщъьюяыэієґ",
                         "a b v g d e zh z i y k l m n o p r s t u f h ts ch sh sht a y yu ya y e i ye g".split()))}
_ESTRECHAS, _ANCHAS = " .,:;'|!ijlIftr()[]-/·", "MWmw@%—…‰™ŒÆæœ¼½¾©®"


def _latino(s):
    """`s` con lo que cp1252 no tiene cambiado por lo más parecido; lo que ni así se puede escribir sale como «?»."""
    sale = []
    for c in unicodedata.normalize("NFC", s):
        if c < " " or c == "\x7f":  # un carácter de control pegado: un espacio
            c = " "
        elif not c.isascii():
            try:
                c.encode("cp1252")
            except UnicodeEncodeError:
                sin = unicodedata.normalize("NFD", c)[0]  # sin su tilde o su gancho: ź → z, ά → α
                otra = _PARECIDAS.get(c.lower()) or _PARECIDAS.get(sin.lower()) or sin
                c = " " if c.isspace() else "" if unicodedata.category(c) in ("Mn", "Cf") else otra.capitalize() if c.isupper() else otra
        sale.append(c)
    return "".join(sale)


def _ancho(s, tam, negrita=False):
    """Lo que ocupa `s` en Helvetica, en puntos y por lo alto (sin la tabla de anchos de cada letra): para partirlo en renglones sin que
    nada se monte sobre lo que tiene al lado."""
    return sum(0.34 if c in _ESTRECHAS else 1.02 if c in _ANCHAS else 0.6 if c.islower() or c.isdigit() else 0.78 for c in s) \
        * tam * (1.15 if negrita else 1)


def _renglones(s, ancho, tam, negrita=False):
    """`s` en renglones que caben en `ancho` puntos, partido por los espacios (y una palabra que no cabe sola, por donde cabe)."""
    sale, renglon = [], ""
    for palabra in _latino(str(s)).split():
        junto = f"{renglon} {palabra}".lstrip()
        if _ancho(junto, tam, negrita) <= ancho:
            renglon = junto
            continue
        if renglon:
            sale.append(renglon)
        while _ancho(palabra, tam, negrita) > ancho:
            n = max((i for i in range(1, len(palabra)) if _ancho(palabra[:i], tam, negrita) <= ancho), default=1)
            sale.append(palabra[:n])
            palabra = palabra[n:]
        renglon = palabra
    return sale + [renglon] if renglon or not sale else sale


def renglon(x, y, tam, s, negrita=False):
    """Un renglón en una hoja de un PDF (`en_pdf`): `s` desde (x, y), que se cuentan en puntos desde la esquina de abajo a la izquierda."""
    s = _latino(str(s)).replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    return f"BT /{'F2' if negrita else 'F1'} {tam} Tf {x:.1f} {y:.1f} Td ({s}) Tj ET"


def _cruzado(s):
    """`s` en grande y en rojo claro, de lado a lado de la hoja: va lo primero, y lo demás se escribe encima."""
    return f"0.97 0.8 0.8 rg BT /F2 104 Tf 0.62 0.785 -0.785 0.62 170 190 Tm ({s}) Tj ET 0 g"


def en_pdf(hojas, dicho, rectangulos=()):
    """Un PDF en A4 con lo que lleva escrito cada hoja (listas de `renglon`). `dicho`: qué es, al pie de cada una si hay más de una;
    `rectangulos`: los de la primera (el QR)."""
    if len(hojas) > 1:  # en cada hoja, de qué factura es y cuál de cuántas
        for i in range(len(hojas)):
            hojas[i].append(renglon(50, 30, 8, f"{dicho} · hoja {i + 1} de {len(hojas)}"))
    contenidos = [
        ("\n".join(hoja) + ("\n0 g\n" + "\n".join(rectangulos) + "\nf\n" if rectangulos and not i else "\n")).encode("cp1252", "replace")
        for i, hoja in enumerate(hojas)
    ]
    partes = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[%s]/Count %d>>" % (b" ".join(b"%d 0 R" % (5 + 2 * i) for i in range(len(contenidos))), len(contenidos)),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold/Encoding/WinAnsiEncoding>>",
    ]
    for i, contenido in enumerate(contenidos):  # cada hoja y, detrás, lo que lleva escrito
        partes += [
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents %d 0 R/Resources<</Font<</F1 3 0 R/F2 4 0 R>>>>>>" % (6 + 2 * i),
            b"<</Length %d>>stream\n%s\nendstream" % (len(contenido), contenido),
        ]
    sale, donde = b"%PDF-1.4\n", []
    for i, p in enumerate(partes, 1):
        donde.append(len(sale))
        sale += b"%d 0 obj%s endobj\n" % (i, p)
    tabla = b"".join(b"%010d 00000 n \n" % d for d in donde)
    return (
        sale
        + b"xref\n0 %d\n0000000000 65535 f \n" % (len(partes) + 1)
        + tabla
        + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF"
        % (len(partes) + 1, len(sale))
    )


def documento(f, emisor, ajustes, presupuesto=None):
    """PDF en A4: el QR arriba y centrado con «QR tributario:» encima y «VERI*FACTU» debajo, y después la factura. Lo que no cabe en una
    hoja sigue en la siguiente, con el número de la factura y el de la hoja al pie; los textos largos (concepto, nombres y direcciones)
    van en varios renglones: nada se corta ni se monta sobre lo de al lado.
    `presupuesto`: {"numero", "fecha", "validez"}: el mismo documento como presupuesto, sin QR (no es una factura ni lleva registro)."""
    # una anulada lo dice de lado a lado y debajo de lo demás, para que no se mande por buena
    sello = [_cruzado("ANULADA")] if f.get("anulada") else []
    hojas, ancho, pie = [[*sello]], 595, 60  # por debajo de `pie` no se escribe: se sigue en otra hoja

    def escribe(x, y, tam, s, negrita=False):
        hojas[-1].append(renglon(x, y, tam, s, negrita))

    def centrado(y, tam, s, negrita=False):
        escribe((ancho - len(s) * tam * 0.5) / 2, y, tam, s, negrita)

    def parrafo(x, y, tam, s, hasta, negrita=False):
        """Escribe `s` desde (x, y) en los renglones que haga falta para no pasar de `hasta`; devuelve la `y` del último."""
        for i, r in enumerate(_renglones(s, hasta - x, tam, negrita)):
            y -= tam + 3 if i else 0
            escribe(x, y, tam, r, negrita)
        return y

    def columnas(y):
        escribe(50, y, 9, "Concepto", True), escribe(330, y, 9, "Cantidad", True), escribe(400, y, 9, "Precio", True)
        escribe(460, y, 9, "IVA", True), escribe(500, y, 9, "Importe", True)

    def otra_hoja():
        hojas.append([*sello])
        return 842 - 60

    rectangulos = []
    if presupuesto:
        y = 842 - 60
    else:
        matriz = _qr(
            vf.url_qr(
                emisor["nif"], f["numserie"], f["fecha"], f["total"], ajustes["entorno"]
            )
        )
        lado = 99.2  # 35 mm
        modulo, x0, y0 = lado / len(matriz), (ancho - lado) / 2, 842 - 60 - lado
        # las leyendas, en letra no más pequeña que la del resto de la factura (especificación del QR: el nombre del emisor va en 14)
        centrado(842 - 48, 14, "QR tributario:", True)
        rectangulos = [
            f"{x0 + c * modulo:.2f} {y0 + (len(matriz) - 1 - r) * modulo:.2f} {modulo:.2f} {modulo:.2f} re"
            for r, fila in enumerate(matriz)
            for c, negro in enumerate(fila)
            if negro
        ]
        centrado(y0 - 18, 14, "VERI*FACTU", True)
        if ajustes["entorno"] != "produccion":
            centrado(
                y0 - 32, 8, "Emitida en el entorno de pruebas de la AEAT: sin validez", True
            )
        y = y0 - 60
    # a la izquierda, el negocio (hasta donde empieza la columna de la derecha); a la derecha, qué es, su número y sus fechas
    izquierda = parrafo(50, y, 14, emisor["nombre"], 350, True)
    escribe(50, izquierda - 15, 9, f"NIF {emisor.get('nif_iva') or emisor['nif']}")
    izquierda = parrafo(50, izquierda - 27, 9, ajustes["direccion"], 350)
    titulo = {
        "F1": "FACTURA",
        "F2": "FACTURA SIMPLIFICADA",
        "R1": "FACTURA RECTIFICATIVA",
        "R2": "FACTURA RECTIFICATIVA",
        "R3": "FACTURA RECTIFICATIVA",
        "R5": "FACTURA RECTIFICATIVA",
    }[f["tipo"]]
    if presupuesto:
        escribe(360, y, 12, "PRESUPUESTO", True)
        escribe(360, y - 15, 9, f"Número: {presupuesto['numero']}")
        escribe(360, y - 27, 9, f"Fecha: {vf.fecha_aeat(presupuesto['fecha']).replace('-', '/')}")
        escribe(360, y - 39, 9, f"Válido hasta: {vf.fecha_aeat(presupuesto['validez']).replace('-', '/')}")
        otra = 1
    else:
        if sello:
            escribe(360, y + 17, 12, "ANULADA", True)
        escribe(360, y, 12, titulo, True)
        escribe(360, y - 15, 9, f"Número: {f['numserie']}")
        escribe(360, y - 27, 9, f"Fecha de expedición: {vf.fecha_aeat(f['fecha']).replace('-', '/')}")
        otra = 1 if f.get("fecha_operacion") else 0
    if otra and not presupuesto:
        escribe(360, y - 39, 9, f"Fecha de la operación: {vf.fecha_aeat(f['fecha_operacion']).replace('-', '/')}")
    derecha = y - 27 - 12 * otra
    for r in f.get("rectificadas", []):  # el número de una hecha con otro programa puede ser largo
        derecha = parrafo(360, derecha - 12, 9, f"Rectifica la {r['numserie']} del {vf.fecha_aeat(r['fecha']).replace('-', '/')}", 570)
    y = min(y - 60, izquierda - 33, derecha - 9)
    if f.get("destinatario"):
        d = f["destinatario"]
        y = parrafo(50, y, 9, f"Cliente: {d['nombre']}", 545, True)
        if d["nif"]:  # en un presupuesto puede faltar
            y -= 12
            escribe(50, y, 9, f"NIF {d['nif']}" if d.get("pais", "ES") == "ES" else f"Identificación {d['nif']} ({d['pais']})")
        y = parrafo(50, y - 12, 9, d.get("direccion", ""), 545) - 20
    columnas(y)
    for l in f["lineas"]:
        concepto = _renglones(l["concepto"], 272, 9)  # entero (se guardan hasta 200 letras), en los renglones que pida
        if y - 14 - 11 * (len(concepto) - 1) < pie:  # la línea, con todos sus renglones, en la hoja siguiente
            y = otra_hoja()
            columnas(y)
        y -= 14
        (
            escribe(50, y, 9, concepto[0]),
            escribe(330, y, 9, exacto(l["cantidad"], 0)),
            escribe(400, y, 9, exacto(l["precio"]) + " €"),
        )
        (
            escribe(460, y, 9, f"{coma(l['tipo'])} %"),
            escribe(500, y, 9, _eur(importe_linea(l))),
        )
        for r in concepto[1:]:
            y -= 11
            escribe(50, y, 9, r)
    # la de la inversión ya va en el desglose si es de aquí (S2)
    menciones = [m for m in (vf.mencion_caja(f), None if any(x.get("causa") == "S2" for x in f["desglose"]) else vf.mencion_inversion(f),
                             vf.IMPAGO.get(f["tipo"])) if m]
    # el desglose y el total no se parten entre dos hojas: si no caben enteros, van a la siguiente
    if y - 30 - 13 * (len(f["desglose"]) + sum(1 for x in f["desglose"] if x.get("recargo")) + len(menciones)) \
            - (29 if f.get("retencion") else 0) - (40 if presupuesto else 10) - (43 if f.get("vence") or f.get("iban") else 0) < pie:
        y = otra_hoja() + 30
    y -= 30
    for x in f["desglose"]:
        if x.get("oss"):  # ventanilla única: el IVA del país del comprador
            escribe(330, y, 9, f"Base al {str(x['tipo']).replace('.', ',').removesuffix(',0')} %: {_eur(x['base'])}"), escribe(470, y, 9, f"IVA ({x['oss']}): {_eur(x['cuota'])}")
        elif x["tipo"]:
            escribe(330, y, 9, f"Base al {coma(x['tipo'])} %: {_eur(x['base'])}"), escribe(470, y, 9, f"IVA: {_eur(x['cuota'])}")
            if x.get("recargo"):
                y -= 13
                escribe(330, y, 9, f"Recargo de equivalencia {coma(x['recargo'])} %"), escribe(470, y, 9, f"Recargo: {_eur(x['cuota_recargo'])}")
        else:  # la factura tiene que decir por qué no lleva IVA (art. 6.1.j del Reglamento de facturación)
            escribe(50, y, 9, f"{vf.CAUSAS[x.get('causa') or 'E1']}: {_eur(x['base'])}")
        y -= 13
    for mencion in menciones:  # y que va por el criterio de caja o que el IVA lo declara el cliente (art. 6.1 del Reglamento de facturación)
        escribe(50, y, 9, mencion)
        y -= 13
    fondos = f.get("fondos") or {}
    if f.get("oss"):  # el total con el IVA del otro país; el del registro VERI*FACTU (y del QR) es sin él
        escribe(50, y - 10, 8, f"Ventanilla única (OSS): IVA de {f['oss']['pais']} (art. 73 de la Ley del IVA). Importe del registro: {_eur(f['total'])}")
        escribe(400, y - 10, 12, f"TOTAL {_eur(f['total'] + f['iva_oss'])}", True)
    elif r := f.get("retencion"):  # la retención de IRPF que practica el cliente: se resta de lo que paga (en una rectificativa, se suma)
        escribe(330, y, 9, f"Retención IRPF {coma(r['tipo'])} %"), escribe(470, y, 9, _eur(-r["importe"]))
        y -= 13
        escribe(400, y - 10, 12, f"TOTAL {_eur(f['total'])}", True)
    else:
        escribe(400, y - 10, 12, f"TOTAL {_eur(f['total'])}", True)
    if fondos:  # entre el total y lo que se paga: lo pagado por el cliente, sin IVA y con su factura a nombre de él, y lo que adelantó
        y -= 28
        if fondos.get("suplidos"):
            y = (otra_hoja() if y - 14 < pie else y)
            escribe(50, y, 9, "Suplidos: pagados en nombre y por cuenta del cliente, sin IVA (art. 78.Tres.3.º de la Ley del IVA)", True)
            y -= 14
        for x, texto, importe in (*((x, f"{fecha_escrita(x['fecha'])} · {x['concepto']} · {x['tercero']}", x["importe"]) for x in fondos.get("suplidos", ())),
                                  *((x, f"Provisión de fondos recibida el {fecha_escrita(x['fecha'])}", -x["importe"]) for x in fondos.get("provisiones", ()))):
            renglones = _renglones(texto, 440, 9)
            if y - 11 * (len(renglones) - 1) < pie:
                y = otra_hoja()
            escribe(500, y, 9, _eur(importe))
            for i, r in enumerate(renglones):
                y -= 11 if i else 0
                escribe(50, y, 9, r)
            y -= 14
        y -= 2
        if y - 10 - (43 if f.get("vence") or f.get("iban") else 0) < pie:  # lo que se paga, con el vencimiento y la cuenta
            y = otra_hoja()
        escribe(400, y - 10, 12, f"A PAGAR {_eur(f['a_pagar'])}", True)
    elif f.get("retencion"):
        y -= 16
        escribe(400, y - 10, 12, f"A PAGAR {_eur(f['a_pagar'])}", True)
    if presupuesto:
        escribe(50, y - 40, 8, "Presupuesto: no es una factura. La factura se expedirá al hacer la operación.")
    y -= 40
    if f.get("vence"):
        escribe(50, y, 9, f"Vencimiento: {vf.fecha_aeat(f['vence']).replace('-', '/')}")
        y -= 13
    if f.get("iban"):
        escribe(50, y, 9, f"Se paga por transferencia a la cuenta {' '.join(f['iban'][i:i + 4] for i in range(0, len(f['iban']), 4))}")
    return en_pdf(hojas, presupuesto["numero"] if presupuesto else f["numserie"], rectangulos)


class Enviador:
    """Envía solo los registros pendientes mientras el programa está abierto, como pide VERI*FACTU, respetando la espera que marca la AEAT
    entre un envío y otro. Hace falta desbloquear antes el certificado: la contraseña se usa para abrirlo y se olvida; lo abierto vive en
    memoria hasta que se cierra el programa."""

    DESFASE_MAXIMO = 60  # segundos (art. 7.e de la Orden)

    def __init__(self, bandeja, mandar=vf.enviar, reloj=None, desfase=None):
        import threading
        import time

        # la hora se pregunta con `vf.desfase`, buscado al preguntar: las pruebas lo cambian por uno que no sale a internet
        self.b, self.mandar, self.reloj, self._desfase = bandeja, mandar, reloj or time.monotonic, desfase or (lambda entorno: vf.desfase(entorno))
        self.ctx, self.siguiente, self.ultimo, self.desfase = None, 0, None, None
        self._turno = threading.Lock()

    def comprobar_hora(self):
        """Compara el reloj de este ordenador con el de la AEAT. Si no se puede (sin red), deja lo último que supo."""
        d = self._desfase(Emision(self.b).ajustes["entorno"])
        if d is not None:
            self.desfase = d
        return self.desfase

    def hora_mal(self):
        """El aviso si la hora de este ordenador se aleja más de un minuto de la de la AEAT; si no, ""."""
        d = self.desfase
        if d is None or abs(d) <= self.DESFASE_MAXIMO:
            return ""
        return (f"La hora de este ordenador va {abs(d)} s {'adelantada' if d > 0 else 'atrasada'} respecto a la de Hacienda, y los registros llevan "
                "la hora del ordenador con un minuto de error como mucho: ponla en hora (activa la hora automática del sistema).")

    def puede_registrar(self):
        """En producción cada registro sale a la AEAT en el momento (art. 16.1 del Reglamento): sin el certificado desbloqueado no se emite,
        ni se anula, ni se corrige. En pruebas sí, para poder ensayar. La hora mal solo se avisa (en «Emitir», arriba): un servidor que
        contesta con una hora guardada daría un desfase falso, y eso no puede dejar a un negocio sin facturar."""
        if Emision(self.b).ajustes["entorno"] != "produccion":
            return
        if self.ctx is None:
            raise NoSePuede("En producción cada factura se envía a la AEAT en el momento: desbloquea antes el certificado, abajo a la derecha.")

    def desbloquear(self, contraseña):
        certificado, clave = certificados.par(*(Emision(self.b).ajustes.get(k) for k in ("certificado", "clave")))
        if not certificado or not clave:
            raise NoSePuede("Primero escribe dónde está el certificado del negocio: el fichero .p12 o .pfx" + (", o el de su clave, si va aparte." if certificado else "."))
        try:  # la contraseña va siempre, aunque esté vacía: sin ella (None), si la clave está cifrada, OpenSSL la pregunta en el
            # terminal desde el que se abrió el programa y la pantalla se queda esperando; vacía, falla al momento
            self.ctx = vf.contexto(certificado, clave, contraseña or "")
        except (OSError, ValueError) as e:  # ssl.SSLError es un OSError
            raise NoSePuede("No se ha podido abrir el certificado: la contraseña no es esa o los ficheros no son los buenos.") from e

    def bloquear(self):
        self.ctx = None

    def estado(self):
        espera = max(0, round(self.siguiente - self.reloj()))
        return {"desbloqueado": self.ctx is not None, "espera": espera, "ultimo": self.ultimo, "hora": self.hora_mal()}

    def enviar(self):
        """Envía ya lo pendiente si se puede. Devuelve la respuesta, o None si no tocaba."""
        with self._turno:
            e = Emision(self.b)
            if self.ctx is None or not e.pendientes() or self.reloj() < self.siguiente or e.espera():
                return None
            a = e.ajustes
            r = e.enviar(a["certificado"], a["clave"], mandar=self.mandar, ctx=self.ctx)
            self.siguiente = self.reloj() + r.get("espera", 60)
            self.ultimo = {"estado": r.get("estado", ""), "error": r.get("error", ""),
                           "mal": [f"{l['numserie']}: {l['estado']} {l['codigo']} {l['texto']}".strip()
                                   + (f" Quiere decir que {vf.EXPLICA[l['codigo']]}" if l["codigo"] in vf.EXPLICA else "")
                                   for l in r.get("lineas", []) if l["estado"] != "Correcto"]}
            return r

    def vigilar(self, cada=5, hora_cada=3600):
        """Hilo que envía lo pendiente en cuanto toca y, con el certificado abierto, mira la hora cada `hora_cada` segundos. Termina con el programa."""
        import threading
        import time

        def bucle():
            mirada = None
            while True:
                # sin el certificado abierto no hay nada que enviar: al abrir cualquier carpeta, también un ejemplo, se llamaba a la AEAT, y luego cada hora
                if self.ctx is not None and (mirada is None or time.monotonic() - mirada > hora_cada):
                    mirada = time.monotonic()
                    try:
                        self.comprobar_hora()
                    except Exception:  # noqa: BLE001 (saber la hora no puede parar los envíos)
                        pass
                time.sleep(cada)
                try:
                    self.enviar()
                except Exception as x:  # sin red, por ejemplo: se reintenta en la siguiente vuelta, y se dice
                    self.ultimo = {"estado": "", "error": f"No se ha podido enviar: {x}", "mal": []}
                    self.siguiente = self.reloj() + 60
        threading.Thread(target=bucle, daemon=True).start()
