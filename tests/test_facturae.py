"""Facturae 3.2.2: el esquema oficial, la firma XAdES (comprobada con xmlsec1, que canoniza por su cuenta) y lo que no se puede hacer."""

import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from facturas import facturae as fe
from facturas.bandeja import Bandeja
from facturas.emitir import Emision, NoSePuede

RAIZ = Path(__file__).parent.parent
HOY = date(2026, 12, 17)
CLIENTE = {
    "nombre": "Empresa Inventada SL",
    "nif": "B00000018",
    "direccion": "Calle Ficticia 2, 28001 Madrid",
}
DIR3 = {"oficina": "L01000001", "organo": "L01000001", "unidad": "L01000002"}
hay = pytest.mark.skipif(
    not all(shutil.which(p) for p in ("openssl", "xmllint", "xmlsec1")),
    reason="hacen falta openssl, xmllint y xmlsec1",
)


@pytest.fixture
def e(tmp_path):
    b = Bandeja(tmp_path / "carpeta")
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    x = Emision(b)
    x.ajustes = {"direccion": "Calle Inventada 1, 17190 Salt"}
    x.emitir(
        {
            "tipo": "F1",
            "cliente": CLIENTE,
            "fecha_operacion": "2026-12-01",
            "lineas": [
                {
                    "concepto": "Comida & bebida <grupo>",
                    "cantidad": "10",
                    "precio": "18,5",
                    "tipo": 10,
                },
                {"concepto": "Curso", "precio": 9, "tipo": 0, "causa": "E1"},
                {"concepto": "Cosa", "precio": 7, "tipo": 0, "causa": "N1"},
            ],
        },
        HOY,
    )
    x.emitir(
        {
            "tipo": "F1",
            "cliente": {**CLIENTE, "nombre": "Tienda Inventada", "nif": "00000023T", "recargo": True},
            "lineas": [{"concepto": "Cajas", "cantidad": "3", "precio": "3,33", "tipo": 21}],
        },
        HOY,
    )
    x.rectificar(
        "F2026-00001",
        [{"concepto": "Devuelto", "precio": -18.5, "tipo": 10}],
        "Un menú de menos",
        hoy=HOY,
    )
    x.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 2.5, "tipo": 10}]}, HOY)
    return x


@pytest.fixture
def cert(tmp_path):
    c, k = tmp_path / "cert.pem", tmp_path / "clave.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            k,
            "-out",
            c,
            "-days",
            "2",
            "-subj",
            "/C=ES/O=Pruebas, inventadas/CN=BAR DE EJEMPLO",
            "-passout",
            "pass:secreta",
        ],
        check=True,
        capture_output=True,
    )
    return c, k


def valida(xml, tmp_path):
    esquema = tmp_path / "fe.xsd"
    esquema.write_text(
        (RAIZ / "docs/facturae/Facturaev3_2_2.xsd")
        .read_text(encoding="utf-8-sig")
        .replace(
            "http://www.w3.org/TR/xmldsig-core/xmldsig-core-schema.xsd",
            str(RAIZ / "docs/verifactu/xmldsig-core-schema.xsd"),
        )
    )
    f = tmp_path / "f.xml"
    f.write_bytes(xml)
    r = subprocess.run(
        ["xmllint", "--nonet", "--noout", "--schema", esquema, f],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    return f


def verifica(f, c):
    r = subprocess.run(
        [
            "xmlsec1",
            "--verify",
            "--trusted-pem",
            c,
            "--id-attr:Id",
            "SignedProperties",
            "--id-attr:Id",
            "KeyInfo",
            f,
        ],
        capture_output=True,
        text=True,
    )
    return "Verification status: OK" in r.stderr + r.stdout


@hay
def test_cumple_el_esquema_y_la_firma_verifica(e, cert, tmp_path):
    for n in ("F2026-00001", "F2026-00002", "R2026-00001"):
        valida(e.facturae(n, firmar=False), tmp_path)
        f = valida(
            e.facturae(
                n,
                DIR3 if n == "F2026-00001" else None,
                "secreta",
                certificado=cert[0],
                clave=cert[1],
            ),
            tmp_path,
        )
        assert verifica(f, cert[0]), n
        mala = tmp_path / "mala.xml"
        mala.write_bytes(
            f.read_bytes().replace(b"<xades:ClaimedRole>emisor<", b"<xades:ClaimedRole>tercero<")
        )
        assert not verifica(
            mala, cert[0]
        )  # las propiedades firmadas no se pueden cambiar
        texto = f.read_text()
        mala.write_text(texto.replace("<InvoiceTotal>", "<InvoiceTotal>1", 1))
        assert not verifica(mala, cert[0])
    assert (
        fe.POLITICA["huella"] in texto
        and "<xades:ClaimedRole>emisor</xades:ClaimedRole>" in texto
    )


def test_contenido(e):
    x = e.facturae("F2026-00001", DIR3, firmar=False).decode()
    for trozo in (
        "<InvoiceNumber>00001</InvoiceNumber><InvoiceSeriesCode>F2026</InvoiceSeriesCode>",
        "<OperationDate>2026-12-01</OperationDate>",
        "Comida &amp; bebida &lt;grupo&gt;",
        # autónomo: persona física, con su nombre partido; el cliente, empresa
        "<PersonTypeCode>F</PersonTypeCode>",
        "<Individual><Name>Bar</Name><FirstSurname>de Ejemplo</FirstSurname>",
        "<PostCode>17190</PostCode><Town>Salt</Town><Province>Girona</Province>",
        "<LegalEntity><CorporateName>Empresa Inventada SL",
        "<CentreCode>L01000002</CentreCode><RoleTypeCode>03</RoleTypeCode>",
        "<SpecialTaxableEventCode>01</SpecialTaxableEventCode>",
        "<SpecialTaxableEventCode>02</SpecialTaxableEventCode>",
        "<InvoiceTotal>219.50</InvoiceTotal>",
    ):
        assert trozo in x, trozo
    r = e.facturae("F2026-00002", firmar=False).decode()
    assert (
        "<EquivalenceSurcharge>5.20</EquivalenceSurcharge><EquivalenceSurchargeAmount><TotalAmount>0.52</TotalAmount>"
        in r
    )
    assert "<Quantity>3.00</Quantity><UnitOfMeasure>01</UnitOfMeasure><UnitPriceWithoutTax>3.33</UnitPriceWithoutTax>" in r
    r = e.facturae("R2026-00001", firmar=False).decode()
    assert (
        "<InvoiceClass>OR</InvoiceClass><Corrective><InvoiceNumber>00001</InvoiceNumber><InvoiceSeriesCode>F2026</InvoiceSeriesCode>"
        in r
    )
    assert (
        "<CorrectionMethod>02</CorrectionMethod>" in r
        and "<InvoiceTotal>-20.35</InvoiceTotal>" in r
    )


def test_dir3_se_recuerdan_por_cliente(e):
    e.facturae("F2026-00001", DIR3, firmar=False)
    assert e.ajustes["dir3"] == {"B00000018": DIR3}
    with pytest.raises(NoSePuede, match="unidad tramitadora"):
        e.facturae("F2026-00001", {**DIR3, "unidad": ""}, firmar=False)


def test_lo_que_no_se_puede(e, cert):
    with pytest.raises(NoSePuede, match="tique"):
        e.facturae("T2026-00001", firmar=False)
    with pytest.raises(NoSePuede, match="no existe"):
        e.facturae("F2026-00099", firmar=False)
    with pytest.raises(NoSePuede, match="certificado"):
        e.facturae("F2026-00001")
    if shutil.which("openssl"):
        with pytest.raises(NoSePuede, match="contraseña"):
            e.facturae(
                "F2026-00001", contraseña="mala", certificado=cert[0], clave=cert[1]
            )


def test_sin_codigo_postal(e):
    """La que se dio con una dirección sin él sale cuando se completa en «Datos para emitir»; la que lo lleva, siempre con la suya."""
    e.ajustes = {"direccion": "Calle Inventada 1, Salt"}
    n = e.emitir({"tipo": "F1", "cliente": e.factura("F2026-00001")["destinatario"], "lineas": [{"concepto": "Comida", "precio": 10, "tipo": 10}]}, HOY)["numserie"]
    with pytest.raises(NoSePuede, match="código postal"):
        e.facturae(n, firmar=False)
    suya = e.facturae("F2026-00001", firmar=False)
    e.ajustes = {"direccion": "Calle Inventada 1, 17190 Salt"}
    assert b"17190" in e.facturae(n, firmar=False) and e.facturae("F2026-00001", firmar=False) == suya


def test_partes_del_nombre():
    assert fe._partes_del_nombre("Ana de la Fuente López") == (
        "Ana",
        "de la Fuente",
        "López",
    )
    assert fe._partes_del_nombre("María José García Pérez") == (
        "María José",
        "García",
        "Pérez",
    )
    assert fe._partes_del_nombre("Joan Puig") == ("Joan", "Puig", None)
    with pytest.raises(NoSePuede):
        fe._partes_del_nombre("Cher")


def test_forma_canonica():
    """Lo esencial de la C14N inclusiva: espacios de nombres heredados en el primero y antes que los atributos, ordenados, y escapes."""
    hijo = fe.E("ds:B", 'a"<&>\r', Z="1", A='x"\n')
    raiz = fe.E("fe:R", hijo, ns={"fe": "urn:f", "ds": "urn:d"})
    assert (
        fe.c14n(raiz)
        == '<fe:R xmlns:ds="urn:d" xmlns:fe="urn:f"><ds:B A="x&quot;&#xA;" Z="1">a"&lt;&amp;&gt;&#xD;</ds:B></fe:R>'
    )
    assert fe.c14n(hijo, raiz.ns).startswith(
        '<ds:B xmlns:ds="urn:d" xmlns:fe="urn:f" A='
    )


def test_orden_y_pantalla(e, cert, tmp_path, monkeypatch, capsys):
    import sys

    from facturas.__main__ import main

    salida = tmp_path / "f.xml"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "facturas",
            "emitidas",
            str(e.b.carpeta),
            "facturae",
            "F2026-00001",
            "--sin-firmar",
            "--dir3",
            "a1",
            "b2",
            "c3",
            "--salida",
            str(salida),
        ],
    )
    main()
    assert (
        "<CentreCode>C3</CentreCode>" in salida.read_text()
        and "sin firmar" in capsys.readouterr().out
    )


def test_en_la_pantalla(e):
    import http.client
    import json
    import threading

    from facturas.pantalla import servidor

    s = servidor(e.b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        def pedir(cuerpo):
            c = http.client.HTTPConnection("127.0.0.1", s.server_port)
            c.request("POST", "/api/emitir/facturae", json.dumps(cuerpo), {"X-Facturas": "1"})
            r = c.getresponse()
            return r.status, r.headers["Content-Type"], r.read()

        codigo, tipo, xml = pedir({"numserie": "F2026-00001", "firmar": False, "dir3": DIR3})
        assert codigo == 200 and tipo.startswith("application/xml") and b"<CentreCode>L01000001</CentreCode>" in xml
        codigo, _, error = pedir({"numserie": "F2026-00001"})  # firmar sin certificado: se dice qué falta
        assert codigo == 409 and "certificado" in json.loads(error)["error"]
    finally:
        s.shutdown()
        s.server_close()


def test_con_retencion_de_irpf(e, tmp_path):
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "retencion": 15, "lineas": [{"concepto": "Asesoría", "precio": 200, "tipo": 21}]}, HOY)
    x = valida(e.facturae(f["numserie"], firmar=False), tmp_path).read_text()
    assert "<TaxesWithheld><Tax><TaxTypeCode>04</TaxTypeCode><TaxRate>15.00</TaxRate>" in x
    assert "<TotalTaxesWithheld>30.00</TotalTaxesWithheld><InvoiceTotal>212.00</InvoiceTotal>" in x


def test_contraseña_en_windows(cert):
    """En Windows la contraseña va en una variable del entorno solo de openssl (aquí se prueba lo mismo en Linux)."""
    _, k = cert
    assert fe._openssl_windows(("pkey", "-in", str(k), "-pubout"), b"", "secreta").startswith(b"-----BEGIN PUBLIC KEY")
    with pytest.raises(NoSePuede):
        fe._openssl_windows(("pkey", "-in", str(k), "-pubout"), b"", "otra")


def test_el_certificado_en_windows(cert, monkeypatch):
    """En Windows openssl acaba los renglones en CRLF: el número de serie no se encontraba y no se podía firmar (visto en uno de verdad)."""
    antes, de_verdad = fe.certificado(cert[0]), fe._openssl
    monkeypatch.setattr(fe, "_openssl", lambda *a, **k: de_verdad(*a, **k).replace(b"\n", b"\r\n"))
    assert fe.certificado(cert[0]) == antes


def test_criterio_de_caja(e, tmp_path):
    """Quien está acogido al criterio de caja tiene que decirlo en la factura: es uno de los literales legales del esquema (`LegalLiterals`),
    que pide decir de qué líneas si no son todas."""
    antes = e.facturae("F2026-00001", firmar=False).decode()
    e.b.guardar_hoja(HOY.year, e.b.hoja(HOY.year) | {"datos": {"criterio_caja": "si"}})
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Asesoría", "precio": 200, "tipo": 21}]}, HOY)
    x = valida(e.facturae(f["numserie"], firmar=False), tmp_path).read_text()
    assert "</Items><LegalLiterals><LegalReference>Régimen especial del criterio de caja</LegalReference></LegalLiterals></Invoice>" in x
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Asesoría", "precio": 200, "tipo": 21},
                                                                {"concepto": "Curso", "precio": 9, "tipo": 0, "causa": "E1"}]}, HOY)
    x = valida(e.facturae(f["numserie"], firmar=False), tmp_path).read_text()
    assert "<LegalReference>Régimen especial del criterio de caja (lo que lleva IVA)</LegalReference>" in x
    assert "LegalLiterals" not in antes and e.facturae("F2026-00001", firmar=False).decode() == antes  # la emitida antes de acogerse, igual


@hay
def test_con_la_contraseña_vacia_no_se_pregunta_en_el_terminal(e, cert, tmp_path, monkeypatch):
    """Clave cifrada y casilla de la contraseña vacía: sin contraseña, OpenSSL la preguntaba en el terminal desde el que se abrió el
    programa y «Desbloquear» y «Firmar y descargar» se quedaban esperando. Ahora va siempre, aunque esté vacía, y falla al momento."""
    from facturas import verifactu as vf
    from facturas.emitir import Enviador

    ordenes, real = [], subprocess.run
    # sin terminal (`start_new_session`): si alguna vez volviera a preguntar, que la prueba falle en vez de quedarse esperando
    monkeypatch.setattr(fe.subprocess, "run", lambda orden, **k: ordenes.append(orden) or real(orden, **k, start_new_session=True))
    with pytest.raises(NoSePuede, match="contraseña"):
        e.facturae("F2026-00001", contraseña="", certificado=cert[0], clave=cert[1])
    firmas = [o for o in ordenes if "-sign" in o]
    assert firmas and all("-passin" in o for o in firmas)  # sin «-passin», openssl pregunta en el terminal
    # una clave sin cifrar se abre igual con la contraseña vacía, y la buena sigue valiendo
    libre = tmp_path / "libre.pem"
    real(["openssl", "pkey", "-in", cert[1], "-passin", "pass:secreta", "-out", libre], check=True, capture_output=True)
    assert verifica(valida(e.facturae("F2026-00001", contraseña="", certificado=cert[0], clave=libre), tmp_path), cert[0])
    assert verifica(valida(e.facturae("F2026-00001", contraseña="secreta", certificado=cert[0], clave=cert[1]), tmp_path), cert[0])
    assert fe._openssl_windows(("dgst", "-sha256", "-sign", str(libre)), b"x", "") == fe._openssl("dgst", "-sha256", "-sign", str(libre), entrada=b"x")
    with pytest.raises(NoSePuede):  # en Windows, igual: la clave cifrada con la contraseña vacía falla, no pregunta
        fe._openssl_windows(("dgst", "-sha256", "-sign", str(cert[1])), b"x", "")
    # «Desbloquear»: lo mismo con la conexión de VERI*FACTU
    abrir, dichas = vf.contexto, []
    monkeypatch.setattr(vf, "contexto", lambda c, k, contraseña=None: dichas.append(contraseña) or abrir(c, k, "" if contraseña is None else contraseña))
    e.ajustes = {"certificado": str(cert[0]), "clave": str(cert[1])}
    enviador = Enviador(e.b, mandar=None, desfase=lambda entorno: 0)
    with pytest.raises(NoSePuede, match="contraseña"):
        enviador.desbloquear("")
    assert dichas == [""] and not enviador.estado()["desbloqueado"]  # con None, OpenSSL la pide en el terminal
    enviador.desbloquear("secreta")
    assert enviador.estado()["desbloqueado"]
    e.ajustes = {"clave": str(libre)}
    enviador.bloquear()
    enviador.desbloquear("")
    assert enviador.estado()["desbloqueado"]


def test_irlanda_del_norte_y_un_pais_sin_codigo(e, tmp_path):
    """Irlanda del Norte (XI, por su número de IVA) no es un país de la ISO 3166 y fallaba al buscar su código: su domicilio está en el
    Reino Unido. Y si Facturae no tiene el país del cliente, se dice."""
    f = e.emitir({"tipo": "F1", "cliente": {"nombre": "Invented Ltd", "nif": "XI123456789", "pais": "XI", "direccion": "1 Invented St, Belfast"},
                  "lineas": [{"concepto": "Mesa", "precio": 100, "tipo": 0, "causa": "E5"}]}, HOY)
    x = valida(e.facturae(f["numserie"], firmar=False), tmp_path).read_text()
    assert "<TaxIdentificationNumber>XI123456789</TaxIdentificationNumber>" in x and "<ResidenceTypeCode>E</ResidenceTypeCode>" in x
    assert "<PostCodeAndTown>Belfast</PostCodeAndTown><Province>Belfast</Province><CountryCode>GBR</CountryCode>" in x
    g = e.emitir({"tipo": "F1", "cliente": {"nombre": "Base Inventada", "nif": "A-1", "pais": "AQ", "direccion": "Base Inventada 1, Antártida"},
                  "lineas": [{"concepto": "Informe", "precio": 100, "tipo": 0, "causa": "N2"}]}, HOY)
    with pytest.raises(NoSePuede, match="no tiene código de país para «AQ»"):
        e.facturae(g["numserie"], firmar=False)
