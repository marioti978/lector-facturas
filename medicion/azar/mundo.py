"""Un negocio inventado con su año entero: qué es (autónomo, sociedad, comunidad de bienes, en módulos, en recargo, exento, agricultor…), lo que compra
y vende, lo que escribe a mano, sus bienes, lo que emite, lo que importa y hasta qué trimestre presenta. La misma semilla da siempre el mismo."""

import hashlib
import random
import re
import shutil
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from .comun import aparte, cif, dni

AÑO = 2026
MENCION = "Operación con inversión del sujeto pasivo (art. 84.Uno.2.º de la Ley del IVA)"
CAJA = "Régimen especial del criterio de caja"
# qué se compra: [(emisor, NIF, tipos de IVA que puede llevar, tipo de gasto)]
PROVEEDORES = {
    "mercancia": [("Almacén de Cuento SL", cif("B", 21001), (21, 10, 4), "G01"), ("Bebidas de Fábula SA", cif("A", 21002), (21, 10), "G01")],
    "gasto": [("Luz Imaginaria SA", cif("A", 21003), (21,), "G14"), ("Teléfonos de Mentira SA", cif("A", 21004), (21,), "G17"),
              ("Gestoría Ficticia SL", cif("B", 21005), (21,), "G19")],
    "exento": [("Seguros Inventados SA", cif("A", 21006), (0,), "G20"), ("Banco de Broma SA", cif("A", 21007), (0,), "G24")],
    "profesional": [("Ana Inventada Gestora", dni(21008), (21,), "G19")],
    "alquiler": [("Pedro Ficticio Casero", dni(21009), (21,), "G12")],
    "ue_bienes": [("Möbel Erfunden GmbH", "DE100000008", (0,), "G01")],
    "ue_servicios": [("Software Imaginario Ltd", "IE1234567T", (0,), "G22")],
    "fuera": [("Nube Inventada Inc", "US-123456", (0,), "G22")],
    "isp": [("Subcontrata de Cuento SL", cif("B", 21010), (0,), "G22")],
    "agrario": [("Huerta Imaginaria", dni(21011), (12, 10.5), "G01")],
    "bien": [("Máquinas de Fábula SA", cif("A", 21012), (21,), "INV")],
    "caja": [("Reparaciones al Contado SL", cif("B", 21013), (21, 10), "G13")],
    "ajeno": [("Hôtel Imaginaire SARL", "FR05987654321", (20, 10), "G23")],  # con el IVA de su país
}
COMPRAS = ["mercancia"] * 5 + ["gasto"] * 4 + ["exento", "profesional", "alquiler", "ue_bienes", "ue_servicios", "fuera", "isp", "agrario", "bien", "caja", "ajeno", "abono", "no_pagada"]
TARDE = ("mercancia", "gasto", "abono", "isp", "ue_servicios")
RETIENE = {"profesional": 15, "alquiler": 19, "agrario": 2}
RECARGO = {21: 5.2, 10: 1.4, 4: .5}
TRANSITARIO = ("Transitarios de Fábula SL", cif("B", 21020))
CLIENTES = [("Hotel Ficticio SL", cif("B", 31001)), ("Flota de Mentira SA", cif("A", 31002)), ("Carla Imaginaria Soler", dni(31003))]
CLIENTES_UE = [("Meubles Imaginaires SARL", "FR05987654321"), ("Möbel Kunde GmbH", "DE100000008")]
SIN_FACTURA = ["G04", "G05", "G45", "G47", "G48", "G46", "G11", "G44", "G34", "G23", "G24", "G26", "G37", "G07", "G08", "G10"]
SIGNOS = [("personal no asalariado", (1, 1, 1, .5, 2)), ("personal", (0, 0, 1, 1.5, 3)), ("superficie", (0, 15, 40, 150)),
          ("consumo", (0, 40, 90, 300)), ("potencia electrica", (3, 8, 12.5, 25)), ("potencia fiscal", (0, 9, 14)), ("mesas", (0, 4, 8, 15)), ("maquinas", (0, 0, 1, 2)),
          ("numero plazas", (2, 10, 25)), ("asientos", (20, 50)), ("carga", (3.5, 10, 20)), ("longitud", (0, 3, 8)), ("distancia", (20, 60))]
DEL_CAMPO = [("Huerta Imaginaria", dni(21011)), ("Granja de Fábula CB", cif("E", 21014)), ("Cooperativa Inventada SCoop", cif("F", 21015))]
SUPLIDOS = [("Tasa judicial", "Tesoro Público", ""), ("Escritura", "Notaría de Fábula", dni(61001)), ("Nota simple", "Registro de la Propiedad de Cuento", ""), ("Anuncio", "Imprenta Imaginaria SL", cif("B", 61002))]
CUENTA = "ES9121000418450200051332"
CLASES = ["general"] * 5 + ["sociedad"] * 3 + ["atribucion"] * 2 + ["recargo", "exento", "agricola", "modulos", "modulos_recargo"]


def ident(numero):
    """El id de la factura con ese número: el del contenido de su fichero, como en el programa. Con otro cualquiera, contaba como un fichero sin leer."""
    return hashlib.sha256(b"%PDF " + numero.encode()).hexdigest()[:24]


class Mundo:
    """`antes`: el mismo negocio el año anterior, para seguir con él en la misma carpeta. `con_fondos`: si lleva provisiones y suplidos de sus clientes
    (sin él, al azar); van con su propio azar (`rf`), para que lo demás salga igual con ellos y sin ellos. Los recibos de lo que compra a agricultores y
    ganaderos, también con el suyo (`rc`)."""

    def __init__(self, semilla, carpeta, año=AÑO, antes=None, clase=None, con_fondos=None):
        from facturas.bandeja import Bandeja

        self.semilla, self.año, self.antes, self.r, self.pedida = semilla, año, antes, random.Random(semilla), clase
        self.rf = random.Random(f"fondos {semilla}")
        self.con_fondos = self.rf.random() < .5 if con_fondos is None else con_fondos
        self.rc = random.Random(f"recibos {semilla}")
        self.con_recibos = self.rc.random() < .3
        self.carpeta = Path(carpeta)
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.b, self.notas = Bandeja(self.carpeta), Counter()
        self.ingresos, self.otros = {t: [] for t in range(1, 5)}, {t: [] for t in range(1, 5)}
        self.recibidas = []  # [(datos, texto)]: para volver a montarlo en otro orden
        self.adelanta = {}  # factura de la agencia → (los DUA que pagó, cuánto, si los nombra)
        self.presentado = {}  # {nombre: contenido} de los ficheros con que se presentó cada trimestre
        if antes:
            self._sigue()
        else:
            self.n, self.tratos, self.datos, self.modulos, self.participes, self.bienes, self.emitidas = 0, {}, {}, {}, [], [], []
            self._elige(clase or self.r.choice(CLASES))
            self._sii()
        self._iva_del_año()
        self._empieza()

    # --- qué negocio es
    def _elige(self, clase):
        r, d, self.clase = self.r, self.datos, clase
        d["epigrafe"] = r.choice(["673.2", "501.1", "691.2", "653.1"])
        nombre, nif = "Negocio Inventado", dni(40001)
        if clase == "sociedad":
            nombre, nif = "Negocio Inventado SL", cif("B", 40001)
            d |= {"forma": "sociedad", "capital": "3000", "constitucion": "2020-01-01", "incn_anterior": r.choice(["20000", "2000000"])}
        elif clase == "atribucion":
            nombre, nif, d["forma"] = "Negocio Inventado CB", cif("E", 40001), "atribucion"
            partes = r.choice([("50", "50"), ("60", "40"), ("", "")])
            self.participes = [{"nombre": n, "nif": dni(50001 + i), "parte": partes[i]} for i, n in enumerate(("Inventada Uno, Ana", "Inventado Dos, Luis"))]
        elif clase == "recargo":
            d["regimen_iva"] = "recargo"
        elif clase == "exento":
            d |= {"regimen_iva": "exento", "epigrafe": "832", "actividad": r.choice(["A05", ""])}
        elif clase == "agricola":
            d |= {"regimen_iva": "agricola", "epigrafe": "", "actividad": "B01"}
        elif clase.startswith("modulos"):
            d |= {"metodo_irpf": "modulos", "epigrafe": "", "regimen_iva": "simplificado" if clase == "modulos" else "recargo"}
            self._elige_modulos()
        self.caja = self.prorrata = False
        if clase in ("general", "sociedad", "atribucion"):
            if r.random() < .25:
                self.caja, d["criterio_caja"] = True, "si"
            if r.random() < .3:
                self.prorrata = True
                d |= {"prorrata": r.choice(["general", "especial"]), "prorrata_provisional": str(r.choice([0, 50, 80, 100]))}
            if r.random() < .15:
                d["sii"] = "1"
            if r.random() < .2 and clase != "sociedad":
                d["metodo_irpf"] = "normal"
        for k, v, cada in (("beneficio_anterior", r.choice(["0", "9000", "30000"]), .6), ("pendiente", "250", .3), ("devolucion", CUENTA, .2), ("vivienda", "si", .1)):
            if r.random() < cada and (k != "vivienda" or clase == "general"):
                d[k] = v
        self.b.negocio = {"nombre": nombre, "nif": nif}

    def _sii(self):
        """Por qué y desde cuándo se lleva el SII (con su propio azar): el 303 es de cada mes, salvo que se lleve porque se quiere."""
        rs = random.Random(f"sii {self.semilla}")
        if self.datos.get("sii"):
            self.datos |= {"sii_motivo": (motivo := rs.choice(["", "redeme", "voluntario"])), "sii": "1" if motivo == "" else rs.choice(["1", "4", "7", "10"])}

    def _iva_del_año(self):
        """Desde 2027, el IVA en una sola declaración al año (también con su propio azar): ni sociedades, ni con criterio de caja, SII u otro régimen."""
        ra, self.anual = random.Random(f"anual {self.semilla}"), False
        if self.año >= 2027 and self.clase in ("general", "atribucion") and not self.caja and not self.datos.get("sii") and ra.random() < .4:
            self.anual = True
            self.datos |= {"regimen_iva": "anual", "cuota_referencia": ra.choice(["", "0", "1234.56", "8000"])}

    def _empieza(self):
        """Desde qué trimestre hay negocio (con su propio azar): de casi todos no se dice o es de otro año; de unos pocos, a mitad de este."""
        ri, self.primero = random.Random(f"inicio {self.semilla}"), 1
        if not self.antes and ri.random() < .3:
            self.primero = ri.choice([1, 2, 3, 4])
            self.datos["inicio"] = f"{self.año - ri.randrange(1, 9)}-03-01" if self.primero == 1 else f"{self.año}-{3 * self.primero - ri.randrange(3):02d}-0{ri.randrange(1, 9)}"

    def _elige_modulos(self):
        """Una actividad cualquiera de la Orden (en el IVA simplificado o, si es comercio al por menor, en recargo) y cuánto tiene de cada cosa."""
        from facturas import modulos

        r, todas = self.r, [(e, modulos.actividad(self.año, e)) for e, _ in modulos.actividades(self.año)]
        epigrafe, a = r.choice([(e, a) for e, a in todas if bool(a.get("iva")) == (self.clase == "modulos")])

        def cuanto(signo):
            return next((r.choice(hay) for parte, hay in SIGNOS if parte in signo), 1)
        enero = {s: cuanto(s) for s in modulos.signos(a)}
        self.modulos = {"epigrafe": epigrafe, "poblacion": r.choice(["1500", "20000", "150000"]), "un_local": r.choice(["si", "si", ""]), "vehiculo": r.choice(["si", ""]),
                        "asalariados_antes": r.choice(["", "0", "1", "2"]), "enero": {s: f"{n:g}".replace(".", ",") for s, n in enero.items()}, "media": {}}
        rl = random.Random(f"loterías {self.semilla}")
        if modulos.comisiones(a) and rl.random() < .6:  # lo que cobra por vender loterías, cada trimestre
            self.modulos |= {f"comisiones{t}": rl.choice(["", "0", "120.55", "500", "1033.33"]) for t in (1, 2, 3, 4)}
        if r.random() < .5:  # la media del año, escrita de los que han cambiado
            self.modulos["media"] = {s: f"{n * r.choice([1, 1, .5, 1.5]):g}".replace(".", ",") for s, n in enero.items() if r.random() < .5}
        if r.random() < .15:
            self.modulos |= {"temporada": str(sum(dias := [r.choice([0, 30, 60]) for _ in range(4)]) or 60), **{f"dias{t}": str(n) for t, n in enumerate(dias, 1)}}
        for k, desde in (("alta", 1), ("baja", 7)):
            if r.random() < .1:
                self.modulos[k] = f"{self.año}-{desde + r.randrange(6):02d}-{r.randrange(1, 29):02d}"

    def _sigue(self):
        a = self.antes
        self.clase, self.caja, self.prorrata, self.n, self.emitidas = a.clase, a.caja, a.prorrata, a.n, a.emitidas
        self.tratos, self.modulos, self.participes, self.bienes = a.tratos, a.modulos, a.participes, a.bienes
        del_año = ("pendiente", "devolucion", "beneficio_anterior", "prorrata_provisional", *(() if a.clase == "sociedad" else ("incn_anterior",)))
        self.datos = {k: v for k, v in a.datos.items() if k not in del_año} | ({"sii": "1"} if a.datos.get("sii") else {})
        if self.r.random() < .25:
            self.datos["devolucion"] = CUENTA

    def dia(self, t, desde=None, r=None):
        i, f = date(self.año, 3 * t - 2, 1), date(self.año + (t == 4), 3 * t % 12 + 1, 1) - timedelta(days=1)
        i = max(i, desde) if desde else i
        return (i + timedelta(days=(r or self.r).randrange((f - i).days + 1))).isoformat()

    def importe(self, tope=3000):
        return round(self.r.choice([self.r.uniform(1, 200), self.r.uniform(50, tope), self.r.choice([10, 33.33, 100, 1000])]), 2)

    # --- lo que llega
    def mete(self, d, texto="", bien=False):
        """Una factura recibida, ya aprobada. `bien`: lo comprado se da de alta casi siempre, enlazado a su factura o no."""
        n, i = d["numero_factura"], ident(d["numero_factura"])
        fichero = self.carpeta / f"{n}.pdf"
        fichero.write_bytes(b"%PDF " + n.encode())
        self.recibidas.append((d, texto))
        self.b.guardar(i, fichero, texto, {"leido": d, "visto": True, "coste": 0})
        self.b.decidir(i, "aprobada", d)
        if bien and self.r.random() < .8:
            self.bienes.append({"nombre": f"Máquina {n}", "clase": self.r.choice(["maquinaria", "vehiculo", "mobiliario", "informatica"]), "fecha": d["fecha"],
                                "valor": f"{d['iva'][0]['base']:.2f}", "afecto": "100", **({"factura": i} if self.r.random() < .7 else {})})

    def compra(self, t, clase=None):
        r, clase = self.r, clase or self.r.choice(COMPRAS)
        if clase == "no_pagada":  # la que manda un proveedor al que se le debe: solo baja el IVA
            return self.no_pagada(t)
        emisor, nif, tipos, concepto = r.choice(PROVEEDORES["mercancia" if clase == "abono" else clase])
        lineas = {r.choice(tipos): self.importe(12000 if clase == "bien" else 3000) * (-1 if clase == "abono" else 1) for _ in range(r.choice([1, 1, 1, 2]))}
        iva = [{"tipo": k, "base": v, "cuota": round(v * k / 100, 2)} for k, v in lineas.items()]
        neto, cuota = round(sum(x["base"] for x in iva), 2), round(sum(x["cuota"] for x in iva), 2)
        con_recargo = self.datos.get("regimen_iva") == "recargo" and clase in ("mercancia", "abono")
        recargo = round(sum(x["base"] * RECARGO[x["tipo"]] / 100 for x in iva), 2) if con_recargo else 0
        # al del campo se le retiene también de la compensación, que es más precio
        retencion = round((neto + (cuota if clase == "agrario" else 0)) * RETIENE[clase] / 100, 2) if clase in RETIENE and r.random() < .9 else 0
        self.n += 1
        trato = {"concepto": concepto, "iva": r.choice(["100"] * 5 + ["50", "0"]), "gasto": r.choice(["100"] * 5 + ["50"]), "base": ""}
        if clase == "fuera":
            trato["pais"] = "US"
        if self.datos.get("prorrata") == "especial":
            trato["uso"] = r.choice(["", "derecho", "exento"])
        self.tratos.setdefault(re.sub(r"\W", "", nif), trato)
        self.mete({"emisor": emisor, "nif_emisor": nif, "numero_factura": f"C-{self.n:04d}", "fecha": self.dia(t), "iva": iva, "recargo": recargo,
                   "retencion": retencion, "total": round(neto + cuota + recargo - retencion, 2)}, {"isp": MENCION, "caja": CAJA}.get(clase, ""), clase == "bien")

    def no_pagada(self, t):
        emisor, nif, tipos, concepto = self.r.choice(PROVEEDORES["mercancia"])
        self.n += 1
        cuota, tipo = -round(self.importe(300) * .21, 2), self.r.choice(tipos)
        self.tratos.setdefault(nif, {"concepto": concepto, "iva": "100", "gasto": "100", "base": ""})
        self.mete({"emisor": emisor, "nif_emisor": nif, "numero_factura": f"R-{self.n:04d}", "fecha": self.dia(t), "iva": [{"tipo": tipo, "base": 0, "cuota": cuota}],
                   "recargo": 0, "retencion": 0, "total": cuota}, "FACTURA RECTIFICATIVA")

    def importacion(self, t):
        """Lo comprado fuera de la UE: la factura de quien lo vende, el DUA y, casi siempre, la de la agencia que pagó en la aduana (a veces, dos DUA)."""
        from facturas import aduana

        r, duas = self.r, []
        for _ in range(r.choice([1, 1, 1, 2])):
            self.n += 1
            n, bien = self.n, r.random() < .2
            valor, dia = self.importe(12000 if bien else 3000), self.dia(t)
            quien, nif = ("Máquinas Lejanas Inc", "US5550001112") if bien else ("Fábrica Lejana Ltd", "CN1234567890123")
            self.tratos.setdefault(nif, {"concepto": "INV" if bien else "G01", "iva": "100", "gasto": "100", "base": "", "pais": nif[:2]})
            self.mete({"emisor": quien, "nif_emisor": nif, "numero_factura": f"F-{n:04d}", "fecha": dia, "iva": [{"tipo": 0, "base": valor, "cuota": 0}], "recargo": 0,
                       "retencion": 0, "total": valor}, "Not subject to Spanish VAT", bien)
            numero, arancel, tipo = f"{self.año % 100}ES000028{n:07d}5", round(valor * r.choice([0, .025, .12]), 2), 21 if bien else r.choice([21, 21, 21, 4])
            base = round(valor + arancel + r.choice([0, 0, 35.5]), 2)
            recargo = round(base * RECARGO[tipo] / 100, 2) if self.datos.get("regimen_iva") == "recargo" and not bien else 0
            dua = aduana.completo({"numero_factura": numero, "fecha": self.dia(t, date.fromisoformat(dia)), "recargo": recargo, "arancel": arancel,
                                   "iva": [{"tipo": tipo, "base": base, "cuota": round(base * tipo / 100, 2)}]})
            self.mete(dua)
            if bien:
                self.tratos[f"@ADUANA|{numero}"] = {"concepto": "INV", "iva": "100", "gasto": "100", "base": ""}
                if arancel and r.random() < .8:
                    self.bienes.append({"nombre": f"Aranceles {n}", "clase": "maquinaria", "fecha": dua["fecha"], "valor": f"{arancel:.2f}", "afecto": "100", "factura": numero})
            duas.append(dua)
        if r.random() < .2:
            return  # lo paga el negocio en la aduana
        self.n += 1
        numero, solo_iva, exento, cita, servicio = f"T-{self.n:04d}", r.random() < .2, r.choice([0, 0, 0, 80, 300]), r.random() < .6, r.choice([15, 90, 180.5])
        pago = round(sum(sum(l["cuota"] for l in d["iva"]) + d["recargo"] + (0 if solo_iva else d["arancel"]) for d in duas), 2)
        cuota = round(servicio * .21, 2)
        renglones = [f"FACTURA {numero}", f"IVA importación y otros conceptos {pago:.2f}".replace(".", ","), *(f"MRN {d['numero_factura']}" for d in duas if cita)]
        self.tratos.setdefault(TRANSITARIO[1], {"concepto": "G22", "iva": "100", "gasto": "100", "base": ""})
        self.adelanta[numero] = ([d["numero_factura"] for d in duas], pago, cita)
        self.mete({"emisor": TRANSITARIO[0], "nif_emisor": TRANSITARIO[1], "numero_factura": numero, "fecha": self.dia(t, date.fromisoformat(max(d["fecha"] for d in duas))),
                   "iva": [{"tipo": 0, "base": round(pago + exento, 2), "cuota": 0}, {"tipo": 21, "base": servicio, "cuota": cuota}], "recargo": 0, "retencion": 0,
                   "total": round(pago + exento + servicio + cuota, 2)}, "\n".join(renglones))

    def recibos(self, t):
        """Los de compras a agricultores y ganaderos, que hace el programa (`agrarios`); alguno rectifica otro y alguno se anula."""
        from facturas import agrarios
        from facturas.emitir import Emision

        r, e = self.rc, Emision(self.b)
        if not e.ajustes["direccion"]:
            e.ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
        for dia in sorted(self.dia(t, r=r) for _ in range(r.randrange(1, 4))):
            (nombre, nif), clase, hoy = r.choice(DEL_CAMPO), r.choice([*agrarios.CLASES]), date.fromisoformat(dia)
            vivos = [x for x in agrarios.ver(self.b)["filas"] if not x["anulado"]]
            datos = {"vendedor": {"nombre": nombre, "nif": nif, "direccion": "Camino Inventado, 2, 28001 Madrid"}, "clase": clase, "fecha": dia, "lugar": "En la finca",
                     "lineas": [{"concepto": "Cosecha", "cantidad": str(r.choice([1, 120.5, 1000])), "precio": str(round(r.uniform(.05, 9), 3))} for _ in range(r.choice([1, 1, 3]))]}
            if r.random() < .15:  # quien lo hace elige otra retención
                datos["retencion"] = r.choice([0, 1, 2])
            if vivos and r.random() < .2:
                x = r.choice(vivos)
                datos |= {"vendedor": x["vendedor"], "clase": x["clase"], "rectifica": x["numserie"], "retencion": x["retencion"]["tipo"],
                          "lineas": [{"concepto": "Devuelto", "cantidad": "1", "precio": str(-round(abs(x["base"]) / 10 + .01, 2))}]}
            x = agrarios.hacer(self.b, datos, hoy)
            trato = {"concepto": "G01", "iva": "100", "gasto": "100", "base": ""} | ({"uso": r.choice(["", "derecho", "exento"])} if self.datos.get("prorrata") == "especial" else {})
            self.tratos.setdefault(x["vendedor"]["nif"], trato)
            if r.random() < .1 and not x.get("rectifica"):
                agrarios.anular(self.b, x["numserie"], hoy)
                self.notas["recibo anulado"] += 1
            else:
                self.recibidas.append((agrarios.compra(x), "Compensación del régimen especial de la agricultura, ganadería y pesca"))
                self.notas["recibo"] += 1

    # --- lo que se escribe a mano
    def venta(self, t):
        r, regimen = self.r, self.datos.get("regimen_iva", "")
        self.n += 1
        base, tipo, causa = self.importe(6000) * (-1 if r.random() < .05 else 1), r.choice([21, 21, 10, 4]), ""
        (nombre, nif), dia = r.choice(CLIENTES), self.dia(t)
        if regimen in ("agricola", "exento"):
            tipo = r.choice([12, 10.5, 0]) if regimen == "agricola" else 0
        elif r.random() < (.35 if self.prorrata else .12):
            tipo, causa = 0, r.choice(["", "", "E5", "N2", "E2", "S2", "I03", "I04", "I07"])
            if causa in ("E5", "N2"):
                nombre, nif = r.choice(CLIENTES_UE)
        x = {"fecha": dia, "numero": f"V-{self.n:04d}", "hasta": "", "nif": "", "nombre": "", "base": f"{base:.2f}", "tipo": f"{tipo:g}", "cuota": "", "retencion": ""}
        if causa in ("E5", "N2", "S2") or r.random() < .6:
            x |= {"nif": nif, "nombre": nombre}
            if tipo and r.random() < .25 and self.clase in ("general", "exento"):
                x["retencion"] = f"{abs(base) * .15:.2f}"
        if causa:
            x["causa"] = causa
        if self.caja and r.random() < .7:
            cobro = date.fromisoformat(dia) + timedelta(days=r.randrange(200))
            if cobro.year == self.año:
                x["cobro"] = f"{cobro:%d/%m/%Y}" + (f": {round(base * (1 + tipo / 100) * .4, 2)}" if r.random() < .4 else "")
        self.ingresos[t].append(x)
        return x

    def gasto(self, t):
        r = self.r
        c = r.choice(SIN_FACTURA)
        x = {"fecha": self.dia(t), "concepto": c, "nombre": f"Gasto {c}", "importe": f"{self.importe(1500):.2f}", "nif": "", "retencion": ""}
        if c in ("G04", "G07", "G08") and r.random() < .8:
            x |= {"nif": dni(60001 + r.randrange(2)), "retencion": f"{float(x['importe']) * .1:.2f}" if r.random() < .8 else ""}
        elif c == "G34":
            x["nif"] = CLIENTES[0][1]
        self.otros[t].append(x)

    def bien_viejo(self, t):
        """Uno que ya estaba cuando se empezó con el programa, y que a veces sale este trimestre."""
        r = self.r
        compra = f"{r.choice([self.año - 4, self.año - 2, self.año - 1])}-0{r.randrange(1, 10)}-01"
        self.bienes.append({"nombre": f"Bien viejo {t}", "clase": r.choice(["maquinaria", "vehiculo"]), "fecha": compra, "valor": str(r.choice([900, 5000, 12000])),
                            "afecto": r.choice(["100", "100", "50"])})
        rb = random.Random(f"amortizado {self.semilla} {t}")
        if rb.random() < .4:  # otro programa lo amortizaba de otra manera: se dice cuánto llevaba
            self.bienes[-1] |= {"amortizado": f"{float(self.bienes[-1]['valor']) * rb.choice([.1, .3, .6]):.2f}", "amortizado_el": f"{self.año - 1}-12-31"}
        if r.random() < .75:
            self.sale_un_bien(t, self.bienes[-1])

    def sale_un_bien(self, t, bien):
        """Vendido, con su factura entre los ingresos, o de otra manera (robo, rotura, uso propio)."""
        if self.r.random() < .6:
            v = self.venta(t)
            if v["base"][0] != "-" and v["tipo"] in ("21", "10", "4"):
                bien |= {"baja": v["fecha"], "motivo": "02", "venta": v["numero"]}
        else:
            bien |= {"baja": self.dia(t), "motivo": self.r.choice(["03", "04", "06", "99"])}

    def guarda(self):
        """Lo escrito a mano, como lo guarda la pantalla."""
        from facturas.cuentas import guardar, guardar_bienes

        for t in range(1, 5):
            guardar(self.b, self.año, t, self.b.hoja(self.año).get("version", 0), self.escrito(self.ingresos[t], self.otros[t]))
        if self.bienes:
            guardar_bienes(self.b, self.b.bienes["version"], [dict(x) for x in self.bienes])
            for x, y in zip(self.bienes, self.b.bienes["lista"], strict=True):
                x["id"] = y["id"]  # como la pantalla, que lo devuelve al guardar

    def escrito(self, ingresos, otros):
        x = {"ingresos": ingresos, "otros": otros, "tratos": self.tratos, "modulos": self.modulos, "datos": self.datos}
        return x | ({"participes": self.participes} if self.participes else {})

    # --- lo que emite
    def emite(self, t):
        """Unas cuantas facturas en días seguidos: completas, tiques, rectificativas, a la UE, con recargo, con inversión del sujeto pasivo, por la
        ventanilla única… y la que recupera el IVA de una que no se cobra. Lo que el programa no admite se apunta y ya está."""
        from facturas.emitir import Emision, NoSePuede

        e = Emision(self.b)
        if not e.ajustes["direccion"]:
            e.ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
        desde = date.fromisoformat(self.emitidas[-1][1]) if self.emitidas else None  # las fechas de una serie no vuelven atrás
        for dia in sorted(self.dia(t, desde) for _ in range(self.r.randrange(1, 5))):
            if self.con_fondos:
                self.fondos(date.fromisoformat(dia))
            try:
                self.emitidas.append((self._una(e, date.fromisoformat(dia))["numserie"], dia))
            except NoSePuede as x:
                self.notas["emitir: " + re.sub(r"[A-Z]?\d+", "N", str(x))[:90]] += 1

    def fondos(self, hoy):
        """Lo que un cliente adelanta y lo que se paga por él, en los días de antes de `hoy`; y a veces lo que queda de algo se acaba sin factura."""
        from facturas import fondos

        r = self.rf
        for _ in range(r.choice([0, 0, 1, 2])):
            (nombre, nif), clase = r.choice(CLIENTES[:2]), r.choice(["suplido", "suplido", "provision"])
            concepto, tercero, nif_tercero = r.choice(SUPLIDOS) if clase == "suplido" else (r.choice(["", "Pleito"]), "", "")
            dia = max(hoy - timedelta(days=r.randrange(40)), date(self.año, 1, 1))
            fondos.apuntar(self.b, {"clase": clase, "fecha": dia.isoformat(), "importe": f"{r.uniform(5, 900):.2f}", "nombre": nombre, "nif": nif, "concepto": concepto,
                                    "tercero": tercero, "nif_tercero": nif_tercero, "medio": r.choice(["banco", "banco", "efectivo", "otra"])}, hoy)
            self.notas[clase] += 1
        if r.random() < .15 and (queda := fondos.pendiente(self.b)):
            fondos.cerrar(self.b, r.choice(queda)["id"], hoy.isoformat(), r.choice(["banco", "efectivo", "otra"]), hoy)
            self.notas["cerrado sin factura"] += 1

    def _una(self, e, hoy):
        from facturas import cobros, impagos, oss

        r, sin_iva = self.r, self.clase == "exento"
        linea = {"concepto": "Trabajo", "cantidad": r.choice([1, 2, 1.5]), "precio": self.importe(900), **({"tipo": 0, "causa": "E1"} if sin_iva else {"tipo": r.choice([21, 21, 10])})}
        cliente = dict(zip(("nombre", "nif"), r.choice(CLIENTES[:2]))) | {"direccion": "Calle Inventada, 3, 28001 Madrid"}
        tienda = {"nombre": "Tienda Inventada", "nif": dni(23), "direccion": "Calle Inventada, 5, 28001 Madrid", "recargo": True}
        factura = {"tipo": "F1", "cliente": cliente, "lineas": [linea]}
        clase = r.choice(["normal"] * 5 + ["tique", "tique", "rectifica", "rectifica", "ue", "ue", "recargo", "S2", "oss", "impago", "impago"] if self.emitidas else ["normal"])
        if clase == "rectifica":
            return e.rectificar(r.choice(self.emitidas)[0], [{**linea, "precio": -round(linea["precio"] / 20, 2), "cantidad": 1}], "Devolución", hoy=hoy)
        if clase == "impago":
            numserie, dia = r.choice(self.emitidas)
            if r.random() < .3:  # pagó una parte
                cobros.apuntar(self.b, numserie, hoy.isoformat(), 5, hoy=hoy)
            como = {"motivo": "impago", "reclamada": True} if (hoy - date.fromisoformat(dia)).days > 184 else {"motivo": "concurso", "boe": dia}
            return impagos.recuperar(self.b, numserie, **como, libre=True, hoy=hoy)
        if clase == "tique":
            factura = {"tipo": "F2", "lineas": [{**linea, "precio": round(linea["precio"] / 10, 2)}]}
        elif clase == "ue":
            nombre, nif = r.choice(CLIENTES_UE)
            factura["cliente"] = {"nombre": nombre, "nif": nif, "pais": nif[:2], "direccion": "Rue Inventée, 4"}
            factura["lineas"] = [{**linea, "tipo": 0, "causa": "N2" if sin_iva else r.choice(["E5", "N2"])}]
        elif clase == "recargo":
            factura["cliente"] = tienda
        elif clase == "S2":
            factura["lineas"] = [{**linea, "tipo": 0, "causa": "S2"}]
        elif clase == "oss":
            pais = r.choice(["FR", "DE", "PT"])
            factura |= {"tipo": r.choice(["F1", "F2"]), "oss": {"clase": r.choice(["bienes", "servicios"]), "pais": pais}, "lineas": [{**linea, "tipo": r.choice(oss.tipos(pais))[0]}],
                        "cliente": {"nombre": "Jean Inventé", "nif": "AB1234", "pais": pais, "direccion": "Rue Inventée, 4"}}
            linea.pop("causa", None)
        elif self.clase == "general" and r.random() < .3:
            factura["retencion"] = 15
        if self.con_fondos and factura["tipo"] == "F1" and "oss" not in factura and self.rf.random() < .7:
            factura["fondos"] = "todos"
        return e.emitir(factura, hoy)

    # --- el año
    def crear(self, presenta=None):
        """`presenta`: hasta qué trimestre se dan por presentados (sin él, al azar)."""
        from facturas.cuentas import presentar

        r = self.r
        emite = self.clase != "agricola" and r.random() < .4
        self.presenta = r.choice([0, 0, 1, 2, 3, 4]) if presenta is None else presenta
        self.guarda()  # lo que el negocio es, antes de emitir nada
        for t in range(1, self.primero):  # antes de empezar, si acaso, compra algo
            self.compra(t, r.choice(["mercancia", "gasto", "bien"]))
        for t in range(self.primero, 5):
            for hacer, veces in ((self.compra, r.randrange(2, 8)), (self.venta, r.randrange(1, 6)), (self.gasto, r.randrange(4)), (self.importacion, r.random() < .3)):
                for _ in range(veces):
                    hacer(t)
            if emite:
                self.emite(t)
            if self.con_recibos and self.clase not in ("agricola", "exento"):  # a esos dos no les cobran compensación
                self.recibos(t)
            if self.antes and r.random() < .3:  # sale uno que ya tenía
                if x := next((x for x in self.bienes if not x.get("baja") and x["fecha"][:4] < str(self.año)), None):
                    self.sale_un_bien(t, x)
            elif not self.antes and r.random() < .3:
                self.bien_viejo(t)
            self.guarda()
            if t <= self.presenta:
                self.presentado |= self.declara().ficheros(t)
                presentar(self.b, self.año, t)
                if r.random() < .6:  # una que llega tarde
                    self.compra(r.randrange(1, t + 1), r.choice(TARDE))
                    self.guarda()
        return self

    def ficheros(self, t):
        """Los ficheros para la sede de un trimestre con lo que hay ahora: lo que llega cuando ya se ha presentado no va en ellos."""
        from facturas import ficheros_aeat

        return {f"{self.año}_{t}T_{clave.replace(':', '_')}.txt": texto.encode("iso-8859-15") for clave, texto in ficheros_aeat.hacer(self.b, self.año, t)[0].items()}

    def declara(self, b=None):
        """Quién declara, sin lo que no sale el fichero del 390."""
        from facturas import cuentas

        b, persona = b or self.b, self.clase not in ("sociedad", "atribucion")
        cuentas.guardar_terceros(b, b.terceros["version"], {}, {"nombre": "INVENTADO GARCIA, ANA" if persona else "NEGOCIO INVENTADO", "telefono": "600000000", "contacto": "ANA",
                                                                "cnae": "5630", "representante": "INVENTADA UNO, ANA", "nif_representante": dni(50001)})
        return self


def montar(semilla, carpeta):
    """El negocio de una semilla, entero y listo para abrirlo con «revisar»."""
    m = Mundo(semilla, carpeta)
    m.crear()
    m.declara()
    return m


def libros(x):
    """(semilla, carpeta): deja en la carpeta los libros del año del negocio de esa semilla."""
    from facturas import cuentas

    semilla, salida = x
    with aparte() as d:
        m = montar(semilla, d / "carpeta")
        (suyos := salida / f"{semilla}-{m.clase}").mkdir(parents=True, exist_ok=True)
        for f in cuentas.ficheros(m.b, m.año, 4)[1]:
            if f.suffix == ".xlsx" and f.name.startswith(str(m.año)):
                shutil.copy(f, suyos / f.name)
    return f"{semilla} {m.clase} {m.datos}"
