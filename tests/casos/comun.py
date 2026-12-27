"""Lo que comparten los perfiles de prueba: facturas recibidas en UBL (se leen sin API), lo escrito a mano y la aprobación.

Un perfil es un año entero de un tipo de cliente, inventado pero realista. Su resultado correcto está en `esperado.json`, calculado
a mano (cómo, en `CALCULO.md`), nunca con el programa."""

import hashlib
import re
from pathlib import Path
from xml.sax.saxutils import escape

from facturas.bandeja import Bandeja
from facturas.cuentas import guardar, guardar_bienes
from facturas.ejemplo import pdf
from facturas.separar import al_leer
from facturas.texto import leer_texto


# lo que da el lector de un papel que no entiende
SIN_LEER = {"emisor": "", "nif_emisor": "", "numero_factura": "", "fecha": "", "iva": [], "recargo": 0, "retencion": 0, "total": 0}


def _eur(x):
    return f"{x:.2f}"


def _es(x):
    """Un importe como lo escribe una persona en la pantalla: 80.000,00."""
    return f"{x:,.2f}".translate(str.maketrans(",.", ".,"))


def ubl(emisor, nif_emisor, cliente, nif_cliente, numero, fecha, lineas, retencion=0, recargo=False, cero=None):
    """Factura UBL (EN 16931). `lineas`: [(concepto, base, tipo de IVA)]; tipo 0 = exenta (de otro país de la UE: entrega
    intracomunitaria). `retencion`: el IRPF retenido, en euros. `recargo`: cobra el recargo de equivalencia (5,2 / 1,4 / 0,5 %).
    `cero`: (categoría, motivo) de lo que va sin IVA, si no es lo anterior («AE», inversión del sujeto pasivo; «O», no sujeto). Un NIF que
    empieza por dos letras de país va tal cual; si no, es español."""
    fuera = nif_emisor[:2].isalpha() and nif_emisor[:2] != "ES" and len(nif_emisor) > 9
    recargos = {21: 5.2, 10: 1.4, 4: 0.5}
    grupos = {}
    for _, base, tipo in lineas:
        grupos[tipo] = round(grupos.get(tipo, 0) + base, 2)
    cuotas = {t: round(b * t / 100, 2) for t, b in grupos.items()}
    rec = {t: round(b * recargos[t] / 100, 2) for t, b in grupos.items() if recargo and t in recargos}
    neto, iva = round(sum(grupos.values()), 2), round(sum(cuotas.values()) + sum(rec.values()), 2)
    letra, motivo = cero or (("K", "Intra-community supply") if fuera else ("E", "Exenta (art. 20 de la Ley del IVA)"))

    def categoria(t):
        return (
            f"<cac:TaxCategory><cbc:ID>{'S' if t else letra}</cbc:ID><cbc:Percent>{t:g}</cbc:Percent>"
            + ("" if t else f"<cbc:TaxExemptionReason>{motivo}</cbc:TaxExemptionReason>")
            + "<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory>"
        )

    def parte(nombre, nif):
        pais, nif = (nif[:2], nif) if nif[:2].isalpha() and nif[:2] != "ES" and len(nif) > 9 else ("ES", "ES" + nif)
        return (
            f"<cac:Party><cac:PostalAddress><cac:Country><cbc:IdentificationCode>{pais}</cbc:IdentificationCode></cac:Country></cac:PostalAddress>"
            f"<cac:PartyTaxScheme><cbc:CompanyID>{nif}</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>"
            f"<cac:PartyLegalEntity><cbc:RegistrationName>{escape(nombre)}</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party>"
        )

    subtotales = "".join(
        f'<cac:TaxSubtotal><cbc:TaxableAmount currencyID="EUR">{_eur(b)}</cbc:TaxableAmount>'
        f'<cbc:TaxAmount currencyID="EUR">{_eur(cuotas[t])}</cbc:TaxAmount>{categoria(t)}</cac:TaxSubtotal>'
        for t, b in grupos.items()
    ) + "".join(
        f'<cac:TaxSubtotal><cbc:TaxableAmount currencyID="EUR">{_eur(grupos[t])}</cbc:TaxableAmount>'
        f'<cbc:TaxAmount currencyID="EUR">{_eur(r)}</cbc:TaxAmount><cac:TaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>{recargos[t]:g}</cbc:Percent>'
        f'<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal>'
        for t, r in rec.items()
    )
    filas = "".join(
        f'<cac:InvoiceLine><cbc:ID>{i}</cbc:ID><cbc:InvoicedQuantity unitCode="C62">1</cbc:InvoicedQuantity>'
        f'<cbc:LineExtensionAmount currencyID="EUR">{_eur(b)}</cbc:LineExtensionAmount><cac:Item><cbc:Name>{escape(c)}</cbc:Name>'
        f'{categoria(t).replace("TaxCategory", "ClassifiedTaxCategory")}</cac:Item><cac:Price><cbc:PriceAmount currencyID="EUR">{_eur(b)}</cbc:PriceAmount></cac:Price></cac:InvoiceLine>'
        for i, (c, b, t) in enumerate(lineas, 1)
    )
    retenido = (f'<cac:WithholdingTaxTotal><cbc:TaxAmount currencyID="EUR">{_eur(retencion)}</cbc:TaxAmount></cac:WithholdingTaxTotal>'
                if retencion else "")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
<cbc:CustomizationID>urn:cen.eu:en16931:2017</cbc:CustomizationID><cbc:ID>{escape(numero)}</cbc:ID><cbc:IssueDate>{fecha}</cbc:IssueDate>
<cbc:InvoiceTypeCode>380</cbc:InvoiceTypeCode><cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>
<cac:AccountingSupplierParty>{parte(emisor, nif_emisor)}</cac:AccountingSupplierParty>
<cac:AccountingCustomerParty>{parte(cliente, nif_cliente)}</cac:AccountingCustomerParty>
<cac:TaxTotal><cbc:TaxAmount currencyID="EUR">{_eur(iva)}</cbc:TaxAmount>{subtotales}</cac:TaxTotal>{retenido}
<cac:LegalMonetaryTotal><cbc:LineExtensionAmount currencyID="EUR">{_eur(neto)}</cbc:LineExtensionAmount><cbc:TaxExclusiveAmount currencyID="EUR">{_eur(neto)}</cbc:TaxExclusiveAmount>
<cbc:TaxInclusiveAmount currencyID="EUR">{_eur(neto + iva)}</cbc:TaxInclusiveAmount><cbc:PayableAmount currencyID="EUR">{_eur(neto + iva - retencion)}</cbc:PayableAmount></cac:LegalMonetaryTotal>
{filas}
</Invoice>
"""


class Caso:
    """Monta la carpeta de un perfil como lo haría una persona: deja las facturas, escribe lo suyo y aprueba lo leído."""

    def __init__(self, carpeta, nombre, nif, año):
        self.carpeta, self.año = Path(carpeta), año
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.negocio = {"nombre": nombre, "nif": nif}
        self.b = Bandeja(self.carpeta)
        self.b.negocio = self.negocio
        self.ingresos, self.otros = (
            {t: [] for t in range(1, 5)},
            {t: [] for t in range(1, 5)},
        )
        self.tratos, self.datos, self.modulos, self._n = {}, {}, {}, 0
        self.renta = {}  # lo que se escribe en «Año» > «Renta»
        self.participes = []  # quiénes forman una comunidad de bienes («Datos del año»)

    def recibida(self, emisor, nif, numero, fecha, lineas, retencion=0, recargo=False, cero=None):
        self._n += 1
        f = self.carpeta / f"{self._n:03d} {emisor} {numero.replace('/', '-')}.xml"
        f.write_text(
            ubl(
                emisor,
                nif,
                self.negocio["nombre"],
                self.negocio["nif"],
                numero,
                fecha,
                lineas,
                retencion,
                recargo,
                cero,
            ),
            encoding="utf-8",
        )

    def documento(self, nombre, texto, leido=None):
        """Un PDF con ese texto, leído como en la orden `leer`: el texto se saca del PDF y `leido` es lo que ha entendido el lector."""
        self._n += 1
        f = self.carpeta / f"{self._n:03d} {nombre}.pdf"
        # cada trozo en su sitio, como en una factura: de las columnas de un PDF solo se sabe dónde está cada cosa
        f.write_bytes(pdf([(28 + 4.6 * m.start(), 800 - 13 * i, 8, m[0]) for i, l in enumerate(texto.splitlines()) for m in re.finditer(r"\S+(?: \S+)*", l)]))
        leido, (texto, origen) = leido or SIN_LEER, leer_texto(f)
        self.b.guardar(hashlib.sha256(f.read_bytes()).hexdigest()[:24], f, texto, {"leido": leido, "visto": True, "coste": 0, **al_leer(f, texto, origen)})

    def ingreso(self, fecha, numero, nif, nombre, base, tipo=21, retencion=0, cobro="", causa=""):
        self.ingresos[_t(fecha)].append(
            {
                "fecha": fecha,
                "numero": numero,
                "nif": nif,
                "nombre": nombre,
                "base": _es(base),
                "tipo": f"{tipo:g}",
                "cuota": _es(round(base * tipo / 100, 2)),
                "retencion": _es(retencion) if retencion else "",
                **({"cobro": cobro} if cobro else {}),
                **({"causa": causa} if causa else {}),
            }
        )

    def otro(self, fecha, concepto, nombre, importe, nif="", retencion=0):
        self.otros[_t(fecha)].append(
            {
                "fecha": fecha,
                "concepto": concepto,
                "nombre": nombre,
                "importe": _es(importe),
                "nif": nif,
                "retencion": _es(retencion) if retencion else "",
            }
        )

    def trato(self, nif, concepto, iva=100, gasto=100, base="", uso="", pais=""):
        self.tratos[nif] = {
            "concepto": concepto,
            "iva": str(iva),
            "gasto": str(gasto),
            "base": str(base),
            **({"uso": uso} if uso else {}),
            **({"pais": pais} if pais else {}),
        }

    def emitir(self, dia, datos):
        """Emite con el programa (VERI*FACTU en pruebas, sin enviar nada), con la fecha de ese día. Devuelve la factura."""
        from datetime import date

        from facturas.emitir import Emision

        e = Emision(self.b)
        if not e.ajustes["direccion"]:
            e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
        return e.emitir(datos, date.fromisoformat(dia))

    def rectificar(self, dia, numserie, lineas, motivo=""):
        from datetime import date

        from facturas.emitir import Emision

        return Emision(self.b).rectificar(numserie, lineas, motivo, hoy=date.fromisoformat(dia))

    def anular(self, numserie):
        from facturas.emitir import Emision

        Emision(self.b).anular(numserie)

    def bienes(self, lista):
        guardar_bienes(self.b, self.b.bienes["version"], lista)

    def terminar(self):
        """Lee las electrónicas, aprueba cada una tal cual se leyó (devuelve sus motivos de revisión) y guarda lo escrito a mano."""
        self.b.meter_electronicas()
        motivos = {}
        # de una en una, como una persona: al aprobar una, las que se parecen pueden pasar solas (sin motivos)
        while pendiente := next((f for f in self.b.todas() if f["estado"] in ("revisar", "sola")), None):
            motivos[pendiente["fichero"]] = [m["texto"] for m in pendiente["motivos"]]
            self.b.decidir(pendiente["id"], "aprobada", pendiente["datos"])
        for t in range(1, 5):
            guardar(
                self.b,
                self.año,
                t,
                self.b.hoja(self.año).get("version", 0),
                {
                    "ingresos": self.ingresos[t],
                    "otros": self.otros[t],
                    "tratos": self.tratos,
                    "modulos": self.modulos,
                    "datos": self.datos,
                    **({"participes": self.participes} if self.participes else {}),
                },
            )
        if self.renta:
            from facturas.cuentas import guardar_renta

            guardar_renta(self.b, self.año, self.b.hoja(self.año)["version"], self.renta)
        return motivos


def _t(fecha):
    return (int(fecha[5:7]) - 1) // 3 + 1
