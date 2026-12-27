"""Recibir por la SPFE: consultar, descargar y comunicar pago o rechazo, con una AEAT falsa y los ejemplos que publica la AEAT."""

import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from facturas import spfe
from facturas.bandeja import Bandeja
from facturas.buzon_spfe import Buzon
from facturas.emitir import Emision, NoSePuede

RAIZ = Path(__file__).parent.parent / "docs/spfe"
UBL = RAIZ / "ubl-2.5/maindoc"
HOY = date(2026, 12, 17)
AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)


def negocio(carpeta, nombre, nif, direccion):
    b = Bandeja(carpeta)
    b.negocio = {"nombre": nombre, "nif": nif}
    e = Emision(b)
    e.ajustes = {"direccion": direccion}
    return e


@pytest.fixture
def proveedor(tmp_path):
    """Un proveedor que emite dos facturas a nuestro negocio."""
    p = negocio(
        tmp_path / "proveedor",
        "Distribuciones Inventadas SL",
        "B00000018",
        "Calle Ficticia 2, 28001 Madrid",
    )
    cliente = {
        "nombre": "Bar de Ejemplo",
        "nif": "00000001R",
        "direccion": "Calle Inventada 1, 17190 Salt",
    }
    p.emitir(
        {
            "tipo": "F1",
            "cliente": cliente,
            "lineas": [
                {
                    "concepto": "Cajas de refrescos",
                    "cantidad": 4,
                    "precio": 12.5,
                    "tipo": 10,
                }
            ],
        },
        HOY,
    )
    p.emitir(
        {
            "tipo": "F1",
            "cliente": cliente,
            "lineas": [{"concepto": "Servilletas", "precio": 20, "tipo": 21}],
        },
        HOY,
    )
    return p


@pytest.fixture
def buzon(tmp_path):
    negocio(
        tmp_path / "bar", "Bar de Ejemplo", "00000001R", "Calle Inventada 1, 17190 Salt"
    )
    return Buzon(Bandeja(tmp_path / "bar"))


def estado_consulta(facturas):
    filas = "".join(
        f"<cac:AdditionalDocumentResponse><cac:Response><cbc:ResponseCode>ACCEPTED</cbc:ResponseCode></cac:Response><cac:DocumentReference>"
        f"<cbc:ID>{n}</cbc:ID><cbc:IssueDate>{f}</cbc:IssueDate><cbc:DocumentType>Invoice</cbc:DocumentType>"
        f"<cbc:ReferencedDocumentInternalAddress>LOC-{n}</cbc:ReferencedDocumentInternalAddress><cac:IssuerParty><cac:PartyTaxScheme>"
        f"<cbc:CompanyID>{nif}</cbc:CompanyID><cac:TaxScheme/></cac:PartyTaxScheme></cac:IssuerParty></cac:DocumentReference>"
        f"</cac:AdditionalDocumentResponse>"
        for nif, n, f in facturas
    )
    return (
        f'<DocumentStatus xmlns="{spfe.DS}" xmlns:cac="{spfe.CAC}" xmlns:cbc="{spfe.CBC}"><cbc:ID>x</cbc:ID><cac:DocumentResponse><cac:Response>'
        f"<cac:Status><cbc:StatusReasonCode>200</cbc:StatusReasonCode><cbc:SequenceID>1</cbc:SequenceID></cac:Status></cac:Response>"
        f"</cac:DocumentResponse>{filas}</DocumentStatus>"
    ).encode()


def aeat(proveedor, pedido):
    """La AEAT falsa: consulta con las dos facturas del proveedor, descarga sus UBL y acepta los estados."""

    def mandar(operacion, cabeceras, cuerpo, ctx, entorno):
        pedido.append((operacion, cuerpo))
        if operacion == "consultar":
            doc = estado_consulta(
                [
                    ("B00000018", "F2026-00001", "2026-12-17"),
                    ("B00000018", "F2026-00002", "2026-12-17"),
                ]
            )
            return _multi(doc)
        if operacion == "descargar":
            docs = [
                (f"f{i}.xml", proveedor.ubl(n))
                for i, n in enumerate(("F2026-00001", "F2026-00002"))
                if f"LOC-{n}".encode() in cuerpo
            ]
            cab, c = spfe.mensaje("Q2826000H", "descargar", docs)
            return cab["Content-Type"], c
        doc = (
            (RAIZ / "ejemplos/RespuestaPagar.xml")
            .read_text()
            .replace("A01", "F2026-00001")
            .replace("2026-10-05", "2026-12-17")
            .encode()
        )
        return _multi(doc)

    return mandar


def _multi(doc):
    cab, c = spfe.mensaje("Q2826000H", "consultar", [("r.xml", doc)])
    return cab["Content-Type"], c


def test_ejemplos_de_la_aeat():
    r = spfe.leer_consulta(
        "application/xml",
        (RAIZ / "ejemplos/RespuestaConsultaConFiltro.xml").read_bytes(),
    )
    assert (
        r["codigo"] == "200"
        and len(r["facturas"]) == 10
        and r["secuencia"].startswith("1791")
    )
    assert (
        r["facturas"][0]["localizador"].startswith("LOCGENV1:O:")
        and r["facturas"][0]["estado"] == "ACCEPTED"
    )
    descarga = (RAIZ / "ejemplos/RespuestaDescargarFacturaPorLOC.xml").read_bytes()
    cab, cuerpo = spfe.mensaje("Q2826000H", "descargar", [("respuesta0.xml", descarga)])
    assert spfe.leer_descarga(cab["Content-Type"], cuerpo) == [descarga]


@pytest.mark.skipif(not shutil.which("xmllint"), reason="hace falta xmllint")
def test_documentos_cumplen_el_esquema(tmp_path):
    p = {"nif": "B00000018", "nombre": "Distribuciones Inventadas SL"}
    for doc in (
        spfe.respuesta_destinatario(
            p, "F2026-00001", "2026-12-17", "pagada", "2026-12-18", "2027-01-16"
        ),
        spfe.respuesta_destinatario(
            p, "F2026-00001", "2026-12-17", "rechazada", "2026-12-18", motivo="01"
        ),
        spfe.respuesta_destinatario(p, "F2026-00001", "2026-12-17", "no pagada"),
        spfe.peticion_descarga(["LOC-1", "LOC-2"]),
    ):
        f = tmp_path / "d.xml"
        f.write_bytes(doc)
        r = subprocess.run(
            [
                "xmllint",
                "--nonet",
                "--noout",
                "--schema",
                UBL / "UBL-ApplicationResponse-2.5.xsd",
                f,
            ],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr
    pago = spfe.respuesta_destinatario(
        p, "F2026-00001", "2026-12-17", "pagada", "2026-12-18", "2027-01-16"
    ).decode()
    assert (
        "<cbc:ReferenceDate>2027-01-16</cbc:ReferenceDate><cac:Condition><cbc:AttributeID>DueDate</cbc:AttributeID>"
        in pago
    )
    assert (
        "<cbc:ConditionCode>01</cbc:ConditionCode>"
        in spfe.respuesta_destinatario(
            p, "F2026-00001", "2026-12-17", "rechazada", "2026-12-18", motivo="01"
        ).decode()
    )
    cab, cuerpo = spfe.mensaje(
        "00000001R",
        "consultar",
        [],
        spfe.propiedades_consulta("00000001R", "Bar", "2026-12-01", "2026-12-31"),
    )
    assert (
        b'<eb:Property name="Role">AccountingCustomerParty</eb:Property>' in cuerpo
        and b"PayloadInfo" not in cuerpo
    )
    assert b'<eb:Property name="IssueStartDate">2026-12-01</eb:Property>' in cuerpo
    assert cab["Content-Type"].startswith("application/soap+xml") and cuerpo.startswith(b"<soap:Envelope")  # sin adjuntos, sin multipart


def test_consultar_descargar_y_comunicar(buzon, proveedor):
    pedido = []
    r = buzon.consultar(
        None, "2026-12-01", "2026-12-31", aeat(proveedor, pedido), AHORA
    )
    assert r == {"encontradas": 2, "nuevas": 2} and {
        x["localizador"] for x in buzon.facturas()
    } == {"LOC-F2026-00001", "LOC-F2026-00002"}
    with pytest.raises(NoSePuede, match="una consulta por hora"):
        buzon.consultar(
            None,
            "2026-12-01",
            "2026-12-31",
            aeat(proveedor, pedido),
            AHORA + timedelta(minutes=30),
        )
    assert (
        buzon.consultar(
            None,
            "2026-12-01",
            "2026-12-31",
            aeat(proveedor, pedido),
            AHORA + timedelta(minutes=61),
        )["nuevas"]
        == 0
    )
    escritos = buzon.descargar(None, aeat(proveedor, pedido))
    assert sorted(escritos) == [
        "SPFE_B00000018_F2026-00001.xml",
        "SPFE_B00000018_F2026-00002.xml",
    ]
    entradas = {x["fichero"]: x for x in buzon.b.todas()}
    assert (
        set(entradas) == set(escritos)
        and buzon.descargar(None, aeat(proveedor, pedido)) == []
    )  # ya está todo
    leida = buzon.b.electronica(entradas["SPFE_B00000018_F2026-00001.xml"]["id"])
    assert leida is not None
    with pytest.raises(NoSePuede, match="vencimiento"):
        buzon.comunicar(
            "B00000018",
            "F2026-00001",
            "2026-12-17",
            "pagada",
            None,
            "2026-12-18",
            mandar=aeat(proveedor, pedido),
        )
    assert buzon.comunicar(
        "B00000018",
        "F2026-00001",
        "2026-12-17",
        "pagada",
        None,
        "2026-12-18",
        "2027-01-16",
        mandar=aeat(proveedor, pedido),
    )["bien"]
    assert (
        b"PAYMENT" in pedido[-1][1] and b"Distribuciones Inventadas SL" in pedido[-1][1]
    )  # el nombre, del fichero descargado
    assert (
        next(x for x in buzon.facturas() if x["numserie"] == "F2026-00001")["estado"]
        == "pagada"
    )
    with pytest.raises(NoSePuede, match="Ya consta pagada"):
        buzon.comunicar(
            "B00000018",
            "F2026-00001",
            "2026-12-17",
            "rechazada",
            None,
            "2026-12-18",
            motivo="01",
            mandar=aeat(proveedor, pedido),
        )
    buzon.comunicar(
        "B00000018",
        "F2026-00001",
        "2026-12-17",
        "no pagada",
        None,
        mandar=aeat(proveedor, pedido),
    )
    assert (
        next(x for x in buzon.facturas() if x["numserie"] == "F2026-00001")["estado"]
        == ""
    )
    with pytest.raises(NoSePuede, match="motivo"):
        buzon.comunicar(
            "B00000018",
            "F2026-00001",
            "2026-12-17",
            "rechazada",
            None,
            "2026-12-18",
            motivo="99",
            mandar=aeat(proveedor, pedido),
        )
    with pytest.raises(NoSePuede, match="no ha llegado"):
        buzon.comunicar(
            "B00000018",
            "F2026-00099",
            "2026-12-17",
            "rechazada",
            None,
            "2026-12-18",
            motivo="01",
            mandar=aeat(proveedor, pedido),
        )


def test_lo_que_falla_queda_apuntado(buzon, proveedor):
    def caida(*a):
        raise spfe.NoContesta("No se ha podido llegar a la AEAT")

    with pytest.raises(NoSePuede, match="llegar"):
        buzon.consultar(None, "2026-12-01", "2026-12-31", caida, AHORA)
    # una consulta que no llegó no cuenta para la hora de espera
    assert (
        buzon.consultar(
            None,
            "2026-12-01",
            "2026-12-31",
            aeat(proveedor, []),
            AHORA + timedelta(minutes=1),
        )["nuevas"]
        == 2
    )

    def pronto(operacion, cabeceras, cuerpo, ctx, entorno):
        fallo = (
            f'<env:Envelope xmlns:env="{spfe.SOAP}"><env:Body><env:Fault><env:Code><env:Value>env:Sender</env:Value></env:Code><env:Reason>'
            '<env:Text xml:lang="es">4028=La solicitud de descarga es demasiado reciente. Debe esperar 10 minutos</env:Text></env:Reason>'
            "</env:Fault></env:Body></env:Envelope>"
        )
        return "application/soap+xml", fallo.encode()

    with pytest.raises(NoSePuede, match="4028"):
        buzon.descargar(None, pronto)
    assert all(
        not x["fichero"] for x in buzon.facturas()
    )  # se podrá descargar más tarde


def test_en_la_pantalla(buzon, proveedor, monkeypatch):
    import http.client
    import json
    import threading

    from facturas.emitir import Enviador
    from facturas.pantalla import servidor

    monkeypatch.setattr(spfe, "llamar", aeat(proveedor, []))
    env = Enviador(buzon.b, mandar=lambda *a, **k: None, desfase=lambda e: 0)
    s = servidor(buzon.b, 0, enviador=env)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(metodo, ruta, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    try:
        assert pedir("GET", "/api/spfe")[1]["desbloqueado"] is False
        codigo, r = pedir("POST", "/api/spfe/consultar", {"desde": "2026-12-01", "hasta": "2026-12-31"})
        assert codigo == 409 and "desbloquea" in r["error"]
        env.ctx = object()  # como si estuviera desbloqueado: la AEAT es la falsa
        codigo, r = pedir("POST", "/api/spfe/consultar", {"desde": "2026-12-01", "hasta": "2026-12-31"})
        assert codigo == 200 and r["respuesta"]["nuevas"] == 2 and len(r["facturas"]) == 2
        codigo, r = pedir("POST", "/api/spfe/descargar", {})
        assert len(r["respuesta"]["ficheros"]) == 2
        codigo, r = pedir("POST", "/api/spfe/comunicar", {"nif": "B00000018", "numserie": "F2026-00001", "fecha": "2026-12-17", "que": "pagada",
                                                         "cuando": "2026-12-18"})
        assert codigo == 409 and "vencimiento" in r["error"]
    finally:
        s.shutdown()
        s.server_close()


def test_alertas_de_la_revision(buzon, proveedor):
    from facturas.revision import alertas

    assert not [a for a in alertas(buzon.b, hoy=HOY) if a["donde"] == "/spfe"]  # sin nada de la SPFE, nada
    buzon.consultar(None, "2026-12-01", "2026-12-31", aeat(proveedor, []), AHORA)
    textos = [a for a in alertas(buzon.b, hoy=HOY) if a["donde"] == "/spfe"]
    assert {a["gravedad"] for a in textos} == {"para_saber"} and any("sin descargar" in a["texto"] for a in textos)
    buzon.descargar(None, aeat(proveedor, []))
    tarde = [a for a in alertas(buzon.b, hoy=HOY + timedelta(days=61)) if a["donde"] == "/spfe"]
    assert [a["gravedad"] for a in tarde] == ["revisa"] and "2 facturas recibidas" in tarde[0]["texto"]
    buzon.comunicar("B00000018", "F2026-00001", "2026-12-17", "pagada", None, "2026-12-18", "2027-01-16", mandar=aeat(proveedor, []))
    tarde = [a for a in alertas(buzon.b, hoy=HOY + timedelta(days=61)) if a["donde"] == "/spfe"]
    assert "1 factura recibida" in tarde[0]["texto"]


def test_otra_factura_con_el_mismo_numero_no_pisa_la_descargada(buzon, proveedor):
    """Un proveedor que numera cada año desde el 1 manda en enero otra «7»: antes, su fichero (`SPFE_<nif>_<número>.xml`) se escribía
    encima del de la «7» de diciembre, que ya estaba en «Facturas», y se perdía el original. Ahora la segunda lleva su fecha."""
    siete = {"LOC-A": proveedor.ubl("F2026-00001").replace(b"<cbc:ID>F2026-00001</cbc:ID>", b"<cbc:ID>7</cbc:ID>"),
             "LOC-B": proveedor.ubl("F2026-00002").replace(b"<cbc:ID>F2026-00002</cbc:ID>", b"<cbc:ID>7</cbc:ID>")
                                                  .replace(b"<cbc:IssueDate>2026-12-17</cbc:IssueDate>", b"<cbc:IssueDate>2027-01-12</cbc:IssueDate>", 1)}
    fechas = {"LOC-A": "2026-12-17", "LOC-B": "2027-01-12"}

    def mandar(visibles):
        def f(operacion, cabeceras, cuerpo, ctx, entorno):
            if operacion == "consultar":
                doc = estado_consulta([("B00000018", "7", fechas[loc]) for loc in visibles])
                for loc in visibles:  # cada una con su localizador
                    doc = doc.replace(b"LOC-7", loc.encode(), 1)
                return _multi(doc)
            cab, c = spfe.mensaje("Q2826000H", "descargar", [(f"{loc}.xml", x) for loc, x in siete.items() if loc.encode() in cuerpo])
            return cab["Content-Type"], c
        return f

    buzon.consultar(None, "2026-12-01", "2026-12-31", mandar(["LOC-A"]), AHORA)
    assert buzon.descargar(None, mandar(["LOC-A"])) == ["SPFE_B00000018_7.xml"]
    diciembre = (buzon.b.carpeta / "SPFE_B00000018_7.xml").read_bytes()
    buzon.consultar(None, "2027-01-01", "2027-01-31", mandar(["LOC-A", "LOC-B"]), AHORA + timedelta(days=26))
    assert buzon.descargar(None, mandar(["LOC-A", "LOC-B"])) == ["SPFE_B00000018_7_2027-01-12.xml"]
    assert (buzon.b.carpeta / "SPFE_B00000018_7.xml").read_bytes() == diciembre == siete["LOC-A"]
    assert (buzon.b.carpeta / "SPFE_B00000018_7_2027-01-12.xml").read_bytes() == siete["LOC-B"]
    assert {(x["fecha"], x["fichero"]) for x in buzon.facturas()} == {("2026-12-17", "SPFE_B00000018_7.xml"), ("2027-01-12", "SPFE_B00000018_7_2027-01-12.xml")}
    assert sorted(x["fichero"] for x in buzon.b.todas()) == ["SPFE_B00000018_7.xml", "SPFE_B00000018_7_2027-01-12.xml"]
