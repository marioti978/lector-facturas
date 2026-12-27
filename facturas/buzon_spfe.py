"""Las facturas que llegan por la solución pública de facturación electrónica de la AEAT (SPFE), como destinatario.

Consultar (por fecha de expedición; como mucho una consulta por hora, catálogo 6.5), descargar por el localizador (como mucho 100 por
vez; la AEAT no deja descargar hasta pasado un rato desde que se remitió, 10 minutos en pruebas) y comunicar el pago o el rechazo
(anexo II de la Orden HAC/1028/2026). Lo descargado se deja en la carpeta del cliente como un fichero UBL y entra como cualquier
factura electrónica (`electronica`). Cada paso queda apuntado en la tabla `spfe_recibidas`, que no se cambia ni se borra."""

import re
from datetime import datetime, timedelta

from . import spfe
from . import verifactu as vf
from .comprobar import fecha_iso
from .emitir import Emision, NoSePuede

ESPERA = timedelta(hours=1)  # entre una consulta y la siguiente (catálogo, 6.4 y 6.5)
MAXIMO = 100


def preparar_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS spfe_recibidas (n INTEGER PRIMARY KEY, cuando TEXT, entorno TEXT, accion TEXT, nif TEXT,
        numserie TEXT, fecha TEXT, localizador TEXT, bien INTEGER, codigo TEXT, texto TEXT, fichero TEXT)""")
    db.execute(
        "CREATE TRIGGER IF NOT EXISTS spfe_recibidas_no_cambian BEFORE UPDATE ON spfe_recibidas "
        "BEGIN SELECT RAISE(ABORT, 'lo apuntado de la SPFE no se cambia'); END"
    )
    db.execute(
        "CREATE TRIGGER IF NOT EXISTS spfe_recibidas_no_se_borran BEFORE DELETE ON spfe_recibidas "
        "BEGIN SELECT RAISE(ABORT, 'lo apuntado de la SPFE no se borra'); END"
    )


class Buzon:
    def __init__(self, bandeja):
        self.b = bandeja
        with bandeja._db() as db:
            preparar_db(db)

    @property
    def _emision(self):
        return Emision(self.b)

    def _apuntar(self, accion, x, bien, codigo="", texto="", fichero="", cuando=None):
        with self.b._db() as db:
            db.execute(
                "INSERT INTO spfe_recibidas (cuando, entorno, accion, nif, numserie, fecha, localizador, bien, codigo, texto, fichero) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    cuando or vf.ahora(),
                    self._emision.ajustes["entorno"],
                    accion,
                    x.get("nif", ""),
                    x.get("numserie", ""),
                    x.get("fecha", ""),
                    x.get("localizador", ""),
                    int(bool(bien)),
                    codigo,
                    texto,
                    fichero,
                ),
            )

    def facturas(self):
        """[{nif, numserie, fecha, localizador, fichero (si se descargó), estado («pagada», «rechazada» o ""), ultimo}], de la más nueva a
        la más vieja."""
        por = {}
        with self.b._db() as db:
            filas = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM spfe_recibidas WHERE accion != 'consulta' ORDER BY n"
                )
            ]
        for r in filas:
            x = por.setdefault(
                (r["nif"], r["numserie"], r["fecha"]),
                {
                    "nif": r["nif"],
                    "numserie": r["numserie"],
                    "fecha": r["fecha"],
                    "localizador": "",
                    "fichero": "",
                    "estado": "",
                    "ultimo": None,
                },
            )
            x["ultimo"] = r
            if r["accion"] == "vista":
                x["localizador"] = r["localizador"] or x["localizador"]
            elif r["accion"] == "descargada" and r["bien"]:
                x["fichero"] = r["fichero"]
            elif r["bien"] and r["accion"] in spfe.RECIBIDAS:
                x["estado"] = "" if r["accion"].startswith("no ") else r["accion"]
        return sorted(
            por.values(), key=lambda x: (x["fecha"], x["numserie"]), reverse=True
        )

    def ultima_consulta(self):
        with self.b._db() as db:
            r = db.execute(
                "SELECT cuando FROM spfe_recibidas WHERE accion = 'consulta' AND bien = 1 AND entorno = ? ORDER BY n DESC LIMIT 1",
                (self._emision.ajustes["entorno"],),
            ).fetchone()
        return datetime.fromisoformat(r["cuando"]) if r else None

    def espera(self, ahora=None):
        """Minutos que faltan para poder volver a consultar (0 si ya se puede)."""
        ahora, antes = ahora or datetime.now().astimezone(), self.ultima_consulta()
        if antes and ahora - antes < ESPERA:
            return int((ESPERA - (ahora - antes)).total_seconds() // 60) + 1
        return 0

    def consultar(self, ctx, desde, hasta, mandar=None, ahora=None):
        """Pregunta a la SPFE qué facturas hay a nombre de este negocio expedidas entre `desde` y `hasta` (AAAA-MM-DD). Apunta las nuevas
        y devuelve cuántas había."""
        mandar = mandar or spfe.llamar
        ahora = ahora or datetime.now().astimezone()
        if faltan := self.espera(ahora):
            raise NoSePuede(
                f"La AEAT pide como mucho una consulta por hora: vuelve a intentarlo dentro de {faltan} minutos."
            )
        desde, hasta = fecha_iso(desde), fecha_iso(hasta)
        if not desde or not hasta:
            raise NoSePuede("Las fechas no se entienden: escríbelas como 10/05/2026.")
        if desde > hasta:
            raise NoSePuede("La fecha de inicio va después de la de fin.")
        e = self._emision
        conocidas = {
            (x["nif"], x["numserie"], x["fecha"])
            for x in self.facturas()
            if x["localizador"]
        }
        todas, secuencia = [], None
        for _ in range(
            10
        ):  # 1.000 por página; más allá, otra consulta con la clave de la siguiente (catálogo, 6.5.3)
            props = spfe.propiedades_consulta(
                e.emisor()["nif"], e.emisor()["nombre"], desde, hasta, secuencia
            )
            cab, cuerpo = spfe.mensaje(e.emisor()["nif"], "consultar", [], props)
            try:
                r = spfe.leer_consulta(
                    *mandar("consultar", cab, cuerpo, ctx, e.ajustes["entorno"])
                )
            except spfe.NoContesta as x:
                self._apuntar("consulta", {}, False, texto=str(x), cuando=ahora.isoformat(timespec="seconds"))
                raise NoSePuede(str(x)) from None
            todas += r["facturas"]
            if len(r["facturas"]) < 1000 or not r["secuencia"]:
                break
            secuencia = r["secuencia"]
        self._apuntar(
            "consulta",
            {},
            True,
            r["codigo"],
            f"{desde} a {hasta}: {len(todas)} facturas",
            cuando=ahora.isoformat(timespec="seconds"),
        )
        nuevas = 0
        for x in todas:
            if (x["nif"], x["numserie"], x["fecha"]) not in conocidas:
                self._apuntar("vista", x, True, x["estado"])
                nuevas += 1
        return {"encontradas": len(todas), "nuevas": nuevas}

    def descargar(self, ctx, mandar=None):
        """Descarga las facturas vistas que aún no se han descargado y las deja en la carpeta. Devuelve los ficheros escritos."""
        mandar = mandar or spfe.llamar
        from . import electronica

        faltan = [x for x in self.facturas() if x["localizador"] and not x["fichero"]][
            :MAXIMO
        ]
        if not faltan:
            return []
        e = self._emision
        cab, cuerpo = spfe.mensaje(
            e.emisor()["nif"],
            "descargar",
            [
                (
                    "descarga.xml",
                    spfe.peticion_descarga([x["localizador"] for x in faltan]),
                )
            ],
            {"Role": "AccountingCustomerParty"},
        )
        try:
            documentos = spfe.leer_descarga(
                *mandar("descargar", cab, cuerpo, ctx, e.ajustes["entorno"])
            )
        except spfe.NoContesta as x:
            for f in faltan:
                self._apuntar("descargada", f, False, texto=str(x))
            raise NoSePuede(str(x)) from None
        por = {(x["nif"], x["numserie"], x["fecha"]): x for x in faltan}
        escritos = []
        for d in documentos:
            try:
                l = electronica.leer(d)[0]["leido"]
            except electronica.NoSeEntiende:
                continue
            clave = (l["nif_emisor"], l["numero_factura"], l["fecha"])
            x = por.get(clave) or next(
                (y for y in faltan if y["numserie"] == l["numero_factura"]), None
            )
            if not x:
                continue
            base = re.sub(r"[^A-Za-z0-9._-]+", "_", f"SPFE {x['nif']} {x['numserie']}")[:120]
            fecha = re.sub(r"[^0-9-]+", "", str(x["fecha"]))
            # nunca encima de otra factura: quien numera cada año desde el 1 manda otra «7», y la de antes ya está en «Facturas». La
            # segunda lleva además su fecha (y, si hiciera falta, un número)
            nombre = next(n for n in (f"{base}.xml", f"{base}_{fecha}.xml", *(f"{base}_{fecha}_{i}.xml" for i in range(2, 1000)))
                          if not (self.b.carpeta / n).exists() or (self.b.carpeta / n).read_bytes() == d)
            (self.b.carpeta / nombre).write_bytes(d)
            self._apuntar("descargada", x, True, fichero=nombre)
            escritos.append(nombre)
        if escritos:
            self.b.meter_electronicas()
        return escritos

    def comunicar(
        self,
        nif,
        numserie,
        fecha,
        que,
        ctx,
        cuando=None,
        vencimiento=None,
        motivo=None,
        mandar=None,
    ):
        """Pago o rechazo de una factura recibida por la SPFE, o deshacerlos (`que`, de `spfe.RECIBIDAS`)."""
        mandar = mandar or spfe.llamar
        x = next(
            (
                y
                for y in self.facturas()
                if (y["nif"], y["numserie"], y["fecha"]) == (nif, numserie, fecha)
            ),
            None,
        )
        if not x:
            raise NoSePuede("Esa factura no ha llegado por la SPFE.")
        if que not in spfe.RECIBIDAS:
            raise NoSePuede(
                "Lo que se comunica es «pagada», «rechazada» o deshacer una de ellas."
            )
        if que in ("pagada", "rechazada") and x["estado"]:
            raise NoSePuede(
                f"Ya consta {x['estado']}: deshazlo antes de comunicar otra cosa."
            )
        if que.startswith("no ") and x["estado"] != que[3:]:
            raise NoSePuede(f"No consta {que[3:]}: no hay nada que deshacer.")
        for valor, nombre in ((cuando, "La fecha"), (vencimiento, "El vencimiento")):
            if valor is not None and not fecha_iso(valor):
                raise NoSePuede(f"{nombre} no se entiende: escribe el día como 10/05/2026.")
        cuando, vencimiento = cuando and fecha_iso(cuando), vencimiento and fecha_iso(vencimiento)
        if que == "pagada" and not (cuando and vencimiento):
            raise NoSePuede(
                "Para comunicar el pago hacen falta la fecha del pago y la del vencimiento del plazo."
            )
        if que == "rechazada" and (motivo not in spfe.RECHAZOS or not cuando):
            raise NoSePuede(
                "Para rechazarla hacen falta la fecha y el motivo: 01 (comercial) o 02 (consumo particular o no afectado)."
            )
        proveedor = {"nif": nif, "nombre": self._nombre(x)}
        doc = spfe.respuesta_destinatario(
            proveedor, numserie, fecha, que, cuando, vencimiento, motivo
        )
        e = self._emision
        cab, cuerpo = spfe.mensaje(
            e.emisor()["nif"], "destinatario", [("estado.xml", doc)]
        )
        try:
            r = spfe.leer(
                *mandar("destinatario", cab, cuerpo, ctx, e.ajustes["entorno"])
            )
        except spfe.NoContesta as y:
            self._apuntar(que, x, False, texto=str(y))
            raise NoSePuede(str(y)) from None
        y = next((z for z in r["facturas"] if z["numserie"] == numserie), None)
        bien = bool(y["bien"]) if y else r["codigo"] == "200"  # sin nombrarla, «todas correctas»
        self._apuntar(
            que,
            x,
            bien,
            ", ".join(y["codigos"]) if y else r["codigo"],
            " | ".join(t for t in y["textos"] if t) if y else r["texto"],
        )
        return {**r, "bien": bien}

    def _nombre(self, x):
        """El nombre del proveedor, del fichero descargado (lo pide el anexo II al comunicar); si no se ha descargado, su NIF."""
        if x["fichero"] and (self.b.carpeta / x["fichero"]).exists():
            from . import electronica

            try:
                return (
                    electronica.leer((self.b.carpeta / x["fichero"]).read_bytes())[0][
                        "leido"
                    ]["emisor"]
                    or x["nif"]
                )
            except electronica.NoSeEntiende:
                pass
        return x["nif"]
