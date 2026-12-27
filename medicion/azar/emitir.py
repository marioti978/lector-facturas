"""Facturas emitidas al azar, con conceptos raros y precios con todos sus decimales. Lo que se emite tiene que decir lo mismo en el registro VERI*FACTU, el
PDF y su QR, la Facturae, el UBL y el TicketBAI, valer contra sus esquemas, leerlo igual quien lo recibe y sumar eso en los ingresos. Hace falta lo que
usan las pruebas: xmllint, xmlsec1, openssl, poppler y zbarimg."""

import random
import re
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path

from .comun import cif, dni, fallo

RAIZ = Path(__file__).resolve().parents[2]
HOY = date(2026, 12, 22)
CON_NIF = [("Hotel Ficticio SL", cif("B", 31001), "ES", "Calle Falsa 3, 08001 Barcelona"), ("Carla Imaginaria Soler", dni(31003), "ES", "Plaza Inventada 1, 28001 Madrid"),
           ("Ayuntamiento de Cuento", cif("P", 1700001), "ES", "Plaza Mayor 1, 17001 Girona"), ("Bodegas & Hijos <Cía> SL", cif("B", 31007), "ES", "Avda. de Ningún Sitio, s/n, 35001 Las Palmas"),
           ("Flota de Mentira SA", cif("A", 31002), "ES", "C/ Tal, 5 2.º 1.ª, 01001 Vitoria-Gasteiz"), ("Mohamed Inventado", "X1234567L", "ES", "C/ Sin Nombre 3, 17190 Salt")]
DE_LA_UE = [("Meubles Imaginaires SARL", "FR05987654321", "FR", "1 rue Inventée, 75001 Paris"), ("Möbel Kunde GmbH", "DE100000008", "DE", "Erfundene Str. 5, 10115 Berlin"),
            ("Papelaria Imaginária Lda", "PT123456789", "PT", "Rua Inventada 3, 1000-001 Lisboa")]
DE_FUERA = [("Imaginary Shoes Ltd", "GB123456789", "GB", "1 Fake Street, London"), ("Nube Inventada Inc", "98-7654321", "US", "5 Nowhere Ave, Springfield")]
CONCEPTOS = ["Comida del día", "Café con leche & bocadillo", "Obra «Casa Inventada» — fase 2", "Servicio de 10 h/mes", "Tornillos 5 < 6 mm", "Niños: menú €12", "Reparación\x0bdel grifo",
             "Łódź żółty 日本", "Ladrillo 'visto' \"rojo\"", "·", "x" * 230, "Línea con ]]> dentro", "Porte y embalaje 😀", "  espacios   de más  ", "Bebida; hielo; limón"]
DE_OTRO = ["F26-007", "7", "2025/A/000123", "FRA Nº 12 <bis> & más", "X" * 45]  # los números que ponen otros programas
CLASES = ["F1"] * 6 + ["F2"] * 3 + ["S2", "S2", "E5", "N2", "N2 de fuera", "E2", "rectifica", "rectifica", "rectifica", "oss", "retencion", "recargo", "anula"]


class Emite:
    """Un negocio que emite catorce cosas en un día. `x`: su `Emision`; `todas`, lo que ha salido; `notas`, cuántas de cada y lo que no se admite."""

    def __init__(self, semilla, carpeta):
        from facturas.bandeja import Bandeja
        from facturas.emitir import Emision, NoSePuede

        self.r, self.d, self.notas = random.Random(semilla), carpeta, Counter()
        r, self.b = self.r, Bandeja(carpeta / "negocio")
        self.b.negocio = {"nombre": r.choice(["Bar de Ejemplo", "Reformas Inventadas SL", "Ana & Luis <Diseño>, S.L."]), "nif": r.choice([dni(1), cif("B", 40001)])}
        self.regimen = r.choice(["general", "general", "general", "recargo", "simplificado", "caja"])
        de = {"caja": {"criterio_caja": "si"}, "simplificado": {"regimen_iva": "simplificado", "metodo_irpf": "modulos"}, "recargo": {"regimen_iva": "recargo"}}.get(self.regimen, {})
        self.b.guardar_hoja(2026, {"version": 0, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {"epigrafe": "501.1"} | de})
        self.x = Emision(self.b)
        self.rf = random.Random(f"fondos {semilla}")  # con su propio azar: lo demás sale igual con ellos y sin ellos
        self.fondos()
        self.ri = random.Random(f"con iva {semilla}")  # y quien escribe algunos precios con el IVA dentro
        self.dentro, self.mal = self.ri.random() < .4, []
        self.x.ajustes = {"direccion": "Calle Inventada 1, 17190 Salt", "hosteleria": r.random() < .5, "plazo": r.choice(["", "30"]), "iban": r.choice(["", "ES9121000418450200051332"])}
        for _ in range(14):
            try:
                if f := self.una(r.choice(CLASES)):
                    self.notas[f["tipo"]] += 1
            except NoSePuede as e:
                self.notas["no: " + re.sub(r"\d+|[A-Z]{1,2}\d+\S*", "#", str(e))[:90]] += 1
        self.ro = random.Random(f"de otro programa {semilla}")  # y lo que se rectifica de lo que se hizo con otro
        self.de_otro()
        self.todas = self.x.todas()

    def fondos(self):
        """Lo que han adelantado los clientes y lo que se ha pagado por ellos."""
        from facturas import fondos

        r = self.rf
        for _ in range(r.choice([0, 0, 2, 5, 9])):
            (nombre, nif, *_), clase = r.choice(CON_NIF), r.choice(["suplido", "provision"])
            fondos.apuntar(self.b, {"clase": clase, "fecha": (HOY - timedelta(r.randrange(60))).isoformat(), "importe": str(r.choice([round(r.random() * 900, 2) or 1, 50, .01, 3000])), "nombre": nombre, "nif": nif,
                                    "concepto": r.choice([x for x in CONCEPTOS if x.strip()]), "tercero": r.choice(["Notaría & Cía <SCP>", "Tesoro Público", "Registro 日本"]),
                                    "nif_tercero": r.choice(["", dni(61001)]), "medio": r.choice(["banco", "efectivo", "otra"])}, HOY)

    def de_otro(self):
        """Rectificativas de facturas hechas con otro programa: de las ventas del año pasado que se trajeron de él, lo que les queda o un poco, o de una que no se trajo."""
        r, filas = self.ro, []
        for n in range(r.choice([0, 0, 2, 4])):
            nombre, nif, *_ = r.choice(CON_NIF)
            for tipo in r.sample([21, 10, 4], r.choice([1, 1, 2])):
                base = round(r.random() * 900 + 1, 2)
                filas.append({"fecha": f"2025-11-{n + 1:02d}", "numero": DE_OTRO[n % 5], "hasta": "", "nif": nif, "nombre": nombre, "base": f"{base:.2f}", "tipo": str(tipo),
                              "cuota": f"{base * tipo / 100 + r.choice([0, 0, .01, -.02]):.2f}", "retencion": ""})
        self.b.guardar_hoja(2025, {"version": 0, "ingresos": {"4": filas}, "otros": {}, "tratos": {}, "datos": {}})
        for _ in range(r.choice([0, 1, 2, 3])):
            suyas, una = self.x.de_otro_programa(hoy=HOY), {"concepto": r.choice(CONCEPTOS), "precio": -round(r.random() * 9 + .01, 3), "tipo": r.choice([21, 10, 4])}
            f = r.choice(suyas) if suyas else None
            quien = f["destinatario"] if f else dict(zip(("nombre", "nif"), r.choice(CON_NIF)))
            lineas = [{**l, "precio": -l["precio"]} for l in f["queda"]["lineas"]] if f and r.random() < .6 else [una]
            datos = {"tipo": "F1" if f else r.choice(["F1", "F2"]), "cliente": quien | {"direccion": "Calle Falsa 3, 08001 Barcelona"}, "lineas": lineas or [una],
                     "rectifica": {"numserie": f["numserie"] if f else r.choice(DE_OTRO), "fecha": f["fecha"] if f else (HOY - timedelta(r.randrange(900))).isoformat()}}
            self.x.raro(self.x.calcular(self.x.de_rectificativa_de_otro(datos), HOY))
            self.x.emitir(self.x.de_rectificativa_de_otro(datos), HOY)
            self.notas["de otro programa"] += 1

    def lineas(self, clase):
        r, sale = self.r, []
        for _ in range(r.choice([1, 1, 2, 3, 6])):
            tipo = 0 if clase in ("S2", "E5", "N2", "E2") else r.choice([21, 21, 10, 4, 0])
            sale.append({"concepto": r.choice(CONCEPTOS), "tipo": tipo, **({} if tipo else {"causa": clase if clase in ("S2", "E5", "N2", "E2") else r.choice(["E1", "N1", "E6"])}),
                         "cantidad": r.choice([1, 1, 2, 3, r.randint(1, 500), round(r.random() * 9, 3), round(r.random() * 3, 8), -1 if clase != "F2" else 1]),
                         "precio": r.choice([round(r.random() * 300, 2), round(r.random() * 20, 4), round(r.random(), 8), 10, .005, 33.335, 1.005, 0])})
        return sale

    def una(self, clase):
        from facturas import oss

        r, x = self.r, self.x
        vivas = [f for f in x.todas() if not f["anulada"]] if clase in ("rectifica", "anula") else []
        if clase == "F2":
            return self.emite({"tipo": "F2", "lineas": self.lineas("F2")})
        if clase == "anula":
            if vivas:
                x.anular(r.choice(vivas)["numserie"])
            return None
        if clase == "rectifica":
            if not vivas:
                return None
            f = r.choice(vivas)
            lineas = [{**l, "cantidad": -l["cantidad"], "importe": None} for l in f["lineas"]] if r.random() < .4 else [{**r.choice(f["lineas"]), "cantidad": -1}]
            return x.rectificar(f["numserie"], lineas, r.choice(["", "Devuelto <todo> & más"]), hoy=HOY)
        if clase == "oss":
            pais = r.choice(["FR", "DE", "PT", "EL"])
            return self.emite({"tipo": r.choice(["F1", "F2"]), "oss": {"clase": r.choice(["bienes", "servicios"]), "pais": pais}, "cliente": {"nombre": "Juan Particular", "nif": "AB1234", "pais": pais, "direccion": "Rue X 1"},
                             "lineas": [{"concepto": "Cosa", "precio": round(r.random() * 200, 2), "tipo": r.choice([t for t, _ in oss.tipos(pais)])}]})
        quien = r.choice(DE_LA_UE if clase in ("E5", "N2") else DE_FUERA if clase in ("N2 de fuera", "E2") else [CON_NIF[1], CON_NIF[5]] if clase == "recargo" else CON_NIF)
        factura = {"tipo": "F1", "cliente": dict(zip(("nombre", "nif", "pais", "direccion"), quien)), "lineas": self.lineas(clase[:2])}
        if clase == "recargo":
            factura["cliente"]["recargo"] = True
        if clase == "retencion":
            factura["retencion"] = r.choice(["15", "7", "19"])
        if r.random() < .3:
            factura["fecha_operacion"] = (HOY - timedelta(r.randint(1, 60))).isoformat()
        if self.rf.random() < .7:
            from facturas import fondos

            suyos = [y["id"] for y in fondos.pendiente(self.b) if y["nif"] == quien[1]]
            factura["fondos"] = self.rf.choice(["todos", self.rf.sample(suyos, self.rf.randrange(len(suyos) + 1))])
        return self.emite(factura)

    def emite(self, factura):
        """La emite; a veces, con el IVA dentro de los precios: entonces el total es justo lo escrito."""
        from facturas.importes import centimos

        con_iva = self.dentro and self.ri.random() < .6
        f = self.x.emitir(factura | {"con_iva": con_iva}, HOY)
        escrito = sum(centimos(l["cantidad"] * l["precio"]) for l in factura["lineas"] if "cantidad" in l) + sum(centimos(l["precio"]) for l in factura["lineas"] if "cantidad" not in l)
        self.notas["con el IVA dentro"] += con_iva
        if con_iva and abs(f["total"] + f.get("iva_oss", 0) - escrito) > .005:
            self.mal.append(f"{f['numserie']}: escrito {escrito:.2f} con el IVA dentro, y sale {f['total'] + f.get('iva_oss', 0)}")
        return f

    @cached_property
    def electronicas(self):
        """{«Facturae» o «UBL»: [(fichero, lo que dice el fichero, la factura)]} de las que se pueden dar así."""
        from facturas.emitir import NoSePuede

        sale = defaultdict(list)
        for f in self.todas:
            for k, sacar in (("Facturae", lambda n: self.x.facturae(n, firmar=False)), ("UBL", self.x.ubl)):
                try:
                    crudo = sacar(f["numserie"])
                except NoSePuede as e:
                    self.notas[f"{k} no: " + re.sub(r"[A-Z]*\d+\S*|«.*?»", "#", str(e))[:90]] += 1
                    continue
                (p := self.d / f"{k}-{f['numserie']}.xml").write_bytes(crudo)
                self.notas[k] += 1
                sale[k].append((p, crudo, f))
        return sale


def orden(*partes):
    return subprocess.run([*map(str, partes)], capture_output=True, text=True)


def contra_el_esquema(que, ficheros, esquema):
    if ficheros and (r := orden("xmllint", "--nonet", "--noout", "--schema", esquema, *ficheros)).returncode:
        yield from (f"{que}: {x}" for x in [x for x in r.stderr.splitlines() if not x.endswith("validates")][:3])


def el_registro(e):
    """La cadena, la huella y el esquema de los registros, y que sus cuentas sumen."""
    from facturas import verifactu as vf

    if mal := e.x.comprobar_cadena():
        yield f"cadena: {mal}"
    with e.b._db() as db:
        registros = [x["xml"] for x in db.execute("SELECT xml FROM registros ORDER BY n")]
    (lote := e.d / "lote.xml").write_bytes(ET.tostring(vf.lote(e.x.emisor(), registros)))
    yield from contra_el_esquema("VERI*FACTU", [lote], RAIZ / "docs/verifactu/SuministroLR.xsd")
    for xml in registros:
        dice, sale, _ = vf.comprobar(xml)
        if dice != sale:
            yield "huella mal"
        registro, da = ET.fromstring(xml), lambda x, k: x.findtext(f"{{{vf.SF}}}{k}")
        if not registro.tag.endswith("RegistroAlta"):
            continue
        desglose = [{k: float(da(x, k) or 0) for k in ("BaseImponibleOimporteNoSujeto", "TipoImpositivo", "CuotaRepercutida", "CuotaRecargoEquivalencia")} for x in registro.iter(f"{{{vf.SF}}}DetalleDesglose")]
        base, cuota = sum(x["BaseImponibleOimporteNoSujeto"] for x in desglose), sum(x["CuotaRepercutida"] + x["CuotaRecargoEquivalencia"] for x in desglose)
        if abs(cuota - float(da(registro, "CuotaTotal"))) > .005 or abs(base + cuota - float(da(registro, "ImporteTotal"))) > .005:
            yield f"no suma: {base:.2f} + {cuota:.2f} = {da(registro, 'ImporteTotal')} ({da(registro, 'CuotaTotal')})"
        # con el IVA dentro del precio, la cuota es lo que falta hasta lo escrito: un céntimo como mucho; y al devolver entera una de otro programa, la que puso él
        de_otro = any(x.text in DE_OTRO for x in registro.findall(f"{{{vf.SF}}}FacturasRectificadas//{{{vf.SF}}}NumSerieFactura"))
        margen = .0251 if de_otro else .0151 if e.dentro else .0051
        yield from (f"cuota que no es el {x['TipoImpositivo']} % de su base" for x in desglose if x["TipoImpositivo"] and abs(x["BaseImponibleOimporteNoSujeto"] * x["TipoImpositivo"] / 100 - x["CuotaRepercutida"]) > margen)


def el_pdf(e):
    """Dice el número, los NIF, el día, lo que se paga y cada concepto; y el QR lleva a la factura."""
    from facturas import verifactu as vf
    from facturas.importes import eur

    for f in e.todas:
        n = f["numserie"]
        (pdf := e.d / f"{n}.pdf").write_bytes(e.x.pdf(n))
        texto = re.sub(r"\s+", " ", orden("pdftotext", "-layout", pdf, "-").stdout)
        palabras = [next(iter(re.findall(r"[A-Za-zñáéíóú]{4,19}\b", l["concepto"])), "") for l in f["lineas"]]
        for q in (n, e.b.negocio["nif"], eur(f.get("a_pagar", f["total"])).removesuffix(" €"), f"{HOY:%d/%m/%Y}", (f.get("destinatario") or {}).get("nif", ""), *palabras):
            if q not in texto:
                yield f"{n} ({f['tipo']}) no dice «{q}»"
        if re.search(r"\bnan\b|None|\bnull\b", texto):
            yield f"{n}: algo sin valor"
        if e.r.random() < .25:
            orden("pdftoppm", "-r", 150, "-f", 1, "-l", 1, "-png", pdf, e.d / "hoja")
            hoja = next(e.d.glob("hoja*.png"))
            leido, url = orden("zbarimg", "-q", "--raw", hoja).stdout.strip(), vf.url_qr(e.b.negocio["nif"], n, f["fecha"], f["total"], "pruebas")
            hoja.unlink()
            e.notas["QR"] += 1
            if leido != url:
                yield f"QR de {n}: «{leido}» y no «{url}»"


def las_electronicas_valen(e):
    esquema = e.d / "facturae.xsd"  # con la copia de aquí del esquema de la firma, que el suyo busca en Internet
    esquema.write_text((RAIZ / "docs/facturae/Facturaev3_2_2.xsd").read_text(encoding="utf-8-sig").replace(
        "http://www.w3.org/TR/xmldsig-core/xmldsig-core-schema.xsd", str(RAIZ / "docs/verifactu/xmldsig-core-schema.xsd")))
    for k, xsd in (("Facturae", esquema), ("UBL", RAIZ / "docs/spfe/ubl-2.5/maindoc/UBL-Invoice-2.5.xsd")):
        yield from contra_el_esquema(k, [p for p, _, _ in e.electronicas[k]], xsd)
    for _, crudo, f in e.electronicas["Facturae"]:
        x = ET.fromstring(crudo)
        g = {k: float(x.findtext(f".//{k}") or 0) for k in ("TotalGrossAmountBeforeTaxes", "TotalTaxOutputs", "TotalTaxesWithheld", "InvoiceTotal")}
        bruto = sum(float(l.findtext("GrossAmount")) for l in x.iter("InvoiceLine"))
        if abs(bruto - g["TotalGrossAmountBeforeTaxes"]) > .005 or abs(g["TotalGrossAmountBeforeTaxes"] + g["TotalTaxOutputs"] - g["TotalTaxesWithheld"] - g["InvoiceTotal"]) > .005:
            yield f"Facturae {f['numserie']}: las líneas suman {bruto:.2f}; {g}"


def quien_las_recibe_lee_lo_mismo(e):
    from facturas import electronica

    for k, _, crudo, f in ((k, *x) for k, xs in e.electronicas.items() for x in xs):
        cosa = f"{k} {f['numserie']} ({f['tipo']})"
        try:
            x, = electronica.leer(crudo)
        except electronica.NoSeEntiende as error:
            yield f"{cosa}: no se lee: {error}"
            continue
        d, retencion, por = x["leido"], (f.get("retencion") or {}).get("importe", 0), defaultdict(lambda: [0, 0])
        for l in f["desglose"]:
            por[l["tipo"]][0] += l["base"]
            por[l["tipo"]][1] += l["cuota"]
        debe = {"iva": sorted((t, round(b, 2), round(c, 2)) for t, (b, c) in por.items() if round(b, 2) or round(c, 2)), "retencion": retencion, "fecha": f["fecha"],
                "recargo": round(sum(l.get("cuota_recargo", 0) for l in f["desglose"]), 2), "numero_factura": re.sub(r"\W", "", f["numserie"])}
        dice = {**d, "iva": sorted((l["tipo"], l["base"], l["cuota"]) for l in d["iva"]), "numero_factura": re.sub(r"\W", "", d["numero_factura"])}
        yield from (f"{cosa}: {c} emitido {debe[c]} y leído {dice[c]}" for c in debe if debe[c] != dice[c])
        if min(abs(d["total"] - f["total"]), abs(d["total"] - (f["total"] - retencion))) > .005:  # el UBL da el total de la factura y la Facturae, el que se paga
            yield f"{cosa}: total emitido {f['total']} (retención {retencion}) y leído {d['total']}"
        avisos = [m for m in electronica.motivos(x, (f.get("destinatario") or {}).get("nif", "")) if not m.startswith("la fecha es futura")]
        if avisos and f["tipo"] == "F1" and f["total"] > 0 and all(l["tipo"] for l in f["desglose"]):
            yield f"{cosa}: a quien la recibe le sale {avisos}"


def el_dinero_de_los_clientes(e):
    """Lo que se paga es el total sin la retención, más los suplidos y menos la provisión, que no descuenta más de lo que hay que pagar; la Facturae y el
    UBL dicen lo mismo. Cada suplido va entero en una factura, de cada provisión no sale más de lo que se adelantó, y lo de una anulada vuelve a quedar."""
    from facturas import fondos

    usado = Counter()
    for f in e.todas:
        suplidos, provision = fondos.sumas(f)
        paga, neto = f.get("a_pagar", f["total"] + f.get("iva_oss", 0)), f["total"] + f.get("iva_oss", 0) - (f.get("retencion") or {}).get("importe", 0)
        if abs(paga - neto - suplidos + provision) > .005 or provision and paga < 0:
            yield f"{f['numserie']}: a pagar {paga}, y es {neto:.2f} + {suplidos} − {provision}"
        e.notas["con suplidos o provisión"] += bool(suplidos or provision)
        for x in (y for xs in (f.get("fondos") or {}).values() for y in xs) if not f["anulada"] else ():
            usado[x["id"]] += x["importe"]
    for x in fondos.todo(e.b):
        if abs(x["importe"] - usado[x["id"]] - x["queda"]) > .005 or x["queda"] < 0 or x["clase"] == "suplido" and x["queda"] not in (0, x["importe"]):
            yield f"de {x['importe']} ({x['clase']}) van {usado[x['id']]:.2f} en facturas y quedan {x['queda']}"
    for k, donde in (("Facturae", "InvoiceTotals/TotalExecutableAmount"), ("UBL", "{*}PayableAmount")):
        for _, crudo, f in e.electronicas[k]:
            dice = float(ET.fromstring(crudo).findtext(f".//{donde}"))
            if abs(dice - f.get("a_pagar", f["total"])) > .005:
                yield f"{k} {f['numserie']}: a pagar {dice}, y en la factura {f.get('a_pagar', f['total'])}"


def ticketbai(e):
    """En uno de cada cuatro, firmadas y encadenadas, contra el esquema de Gipuzkoa y con la firma comprobada."""
    from facturas import ticketbai as tb

    if e.r.random() > .25 or not e.todas:
        return
    certificado, clave = e.d / "certificado.pem", e.d / "clave.pem"
    orden("openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", clave, "-out", certificado, "-days", 2, "-subj", "/C=ES/O=Inventada/CN=NEGOCIO INVENTADO", "-passout", "pass:secreta")
    hechos = tb.ficheros(e.x, e.d / "tbai", certificado, clave, "TBAIGIPRE00000000000", contraseña="secreta", software={"licencia": "TBAIGIPRE00000000000", "nif": dni(2), "nombre": "Asiento", "version": "0"})
    e.notas["TicketBAI"] += len(hechos)
    yield from contra_el_esquema("TicketBAI", [f for _, f, _, _ in hechos], RAIZ / "docs/ticketbai/ticketbaiv1-2-2.xsd")
    totales = {f["numserie"]: f for f in e.todas}
    for n, f, _, _ in hechos:
        if e.r.random() < .3:
            r = orden("xmlsec1", "--verify", "--trusted-pem", certificado, "--id-attr:Id", "SignedProperties", "--id-attr:Id", "KeyInfo", f)
            if "Verification status: OK" not in r.stdout + r.stderr:
                yield f"TicketBAI {n}: la firma no vale"
        dice = float(ET.parse(f).findtext(".//{*}ImporteTotalFactura"))
        if abs(dice - totales[n]["total"]) > .005:
            yield f"TicketBAI {n}: total {dice} y es {totales[n]['total']}"


def los_ingresos(e):
    from facturas import cuentas

    vivas = [f for f in e.todas if not f["anulada"]]
    emitido, suman = round(sum(l["base"] for f in vivas for l in f["desglose"]), 2), round(sum(i["base"] for i in cuentas.preparar(e.b, 2026, 4)["ingresos"]), 2)
    if abs(emitido - suman) > .005:
        yield f"los ingresos suman {suman} y lo emitido {emitido}"


def lo_que_queda_por_rectificar(e):
    """Devuelto lo que la pantalla propone de una factura (`Emision.rectificadas`), no le queda ni un céntimo, tenga las rectificativas que tenga."""
    yield from e.mal
    for f in [f for f in e.x.todas() if f["tipo"] in ("F1", "F2") and not f["anulada"]][:4]:
        n, queda = f["numserie"], e.x.sin_rectificar(f["numserie"])
        if any(abs(sum(l["importe"] for l in queda["lineas"] if (l["tipo"], l.get("causa", "")) == (x["tipo"], x.get("causa", ""))) - x["base"]) > .005 for x in queda["desglose"]):
            yield f"{n}: las líneas que quedan no suman lo que queda"
        if queda["lineas"]:
            e.x.rectificar(n, [{**l, "precio": -l["precio"]} for l in queda["lineas"]], hoy=HOY)
            e.notas["rectificada del todo"] += 1
        if (ya := e.x.sin_rectificar(n))["lineas"] or abs(ya["total"]) > .005 or any(x["base"] or x["cuota"] for x in ya["desglose"]):
            yield f"{n}: devuelta entera, le quedan {ya['total']} y {len(ya['lineas'])} líneas"
    for f in e.x.de_otro_programa(hoy=HOY):
        de = {"numserie": f["numserie"], "fecha": f["fecha"]}
        if f["queda"]["lineas"]:
            e.x.emitir(e.x.de_rectificativa_de_otro({"tipo": "F1", "cliente": f["destinatario"] | {"direccion": "Calle Falsa 3"}, "rectifica": de, "lineas": [{**l, "precio": -l["precio"]} for l in f["queda"]["lineas"]]}), HOY)
        if (ya := e.x.sin_rectificar(**de, hoy=HOY))["lineas"] or any(x["base"] or x["cuota"] for x in ya["desglose"]):
            yield f"{f['numserie']}, de otro programa: devuelta entera, le quedan {ya}"


def las_copias_no_cambian(e):
    """Lo que se da otra vez de una factura es lo que se dio, aunque el negocio haya cambiado de nombre y de sitio. Va la última: deja el negocio cambiado."""
    antes = {k: [(f["numserie"], crudo) for _, crudo, f in v] for k, v in e.electronicas.items()} | {"PDF": [(f["numserie"], e.x.pdf(f["numserie"])) for f in e.todas]}
    e.x.poner_negocio("Otro Nombre, S. Coop.")
    e.x.ajustes = {"direccion": "Camino Nuevo 7, 41001 Sevilla"}
    for k, sacar in (("PDF", e.x.pdf), ("Facturae", lambda n: e.x.facturae(n, firmar=False)), ("UBL", e.x.ubl)):
        yield from (f"{k} de {n}" for n, crudo in antes.get(k, ()) if sacar(n) != crudo)


def revisar(semilla, carpeta, solo=(), clase=None):
    e, mal = Emite(semilla, carpeta), []
    for hacer in (el_registro, el_pdf, las_electronicas_valen, quien_las_recibe_lee_lo_mismo, el_dinero_de_los_clientes, ticketbai, los_ingresos, lo_que_queda_por_rectificar, las_copias_no_cambian):
        if solo and hacer.__name__ not in solo:
            continue
        try:
            mal += [(hacer.__name__, x) for x in hacer(e)]
        except Exception as x:
            mal.append((f"{hacer.__name__} falla", fallo(x)))
    return e.regimen, mal, e.notas
