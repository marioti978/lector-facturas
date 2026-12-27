"""El certificado como lo tiene una persona: un .p12 o un .pfx con su contraseña, también los de antes, y los dos PEM de siempre."""
import shutil
import ssl
import subprocess
import tempfile
from pathlib import Path

import pytest

from facturas import certificados, facturae, verifactu
from facturas.bandeja import Bandeja
from facturas.emitir import Emision, Enviador, NoSePuede

pytestmark = pytest.mark.skipif(not shutil.which("openssl"), reason="hace falta openssl")


@pytest.fixture(scope="module")
def ficheros(tmp_path_factory):
    d = tmp_path_factory.mktemp("cert")

    def openssl(*a):
        return subprocess.run(["openssl", *map(str, a)], capture_output=True, cwd=d).returncode == 0
    assert openssl("req", "-x509", "-newkey", "rsa:2048", "-keyout", "clave.pem", "-out", "cert.pem", "-days", "2", "-passout", "pass:secreta", "-subj", "/C=ES/CN=NEGOCIO INVENTADO/serialNumber=IDCES-00000012N")
    con = ("pkcs12", "-export", "-in", "cert.pem", "-inkey", "clave.pem", "-passin", "pass:secreta")
    assert openssl(*con, "-out", "nuevo.p12", "-passout", "pass:señal 1€") and openssl(*con, "-out", "vacia.pfx", "-passout", "pass:")
    assert openssl("pkcs12", "-export", "-in", "cert.pem", "-nokeys", "-out", "sin clave.p12", "-passout", "pass:x")
    openssl(*con, "-legacy", "-out", "antiguo.pfx", "-passout", "pass:secreta")  # como los que exporta Windows: hay openssl que no saben hacerlos
    return d


@pytest.mark.parametrize("nombre, clave", [("nuevo.p12", "señal 1€"), ("vacia.pfx", ""), ("antiguo.pfx", "secreta")])
def test_un_p12_vale_para_conectar_y_para_firmar(ficheros, nombre, clave, monkeypatch):
    p12, vistas = str(ficheros / nombre), []
    if not Path(p12).exists():
        pytest.skip("este openssl no hace los de antes")
    de_verdad = tempfile.TemporaryDirectory
    monkeypatch.setattr(certificados.tempfile, "TemporaryDirectory", lambda **k: vistas.append(de_verdad(**k)) or vistas[-1])
    assert certificados.par(p12, "") == (p12, p12)
    assert isinstance(verifactu.contexto(p12, "", clave), ssl.SSLContext)
    assert isinstance(verifactu.contexto(p12, "", lambda: clave), ssl.SSLContext)  # como en un terminal, que la pide
    firmado = facturae.firmar(facturae.E("fe:Facturae", ns={"fe": "urn:x", "ds": "http://www.w3.org/2000/09/xmldsig#"}), p12, p12, clave)
    assert b"<ds:SignatureValue" in firmado
    assert len(vistas) == 3 and not any(Path(v.name).exists() for v in vistas)  # la clave no se queda en ningún sitio


def test_lo_que_no_se_puede_abrir_se_dice(ficheros):
    with pytest.raises(NoSePuede, match="la contraseña no es esa"):
        verifactu.contexto(str(ficheros / "nuevo.p12"), "", "otra")
    with pytest.raises(NoSePuede, match="con su clave dentro"):
        verifactu.contexto(str(ficheros / "sin clave.p12"), "", "x")
    assert not certificados.es_p12(ficheros / "cert.pem") and not certificados.es_p12(ficheros / "no está") and not certificados.es_p12("")
    assert isinstance(verifactu.contexto(ficheros / "cert.pem", ficheros / "clave.pem", "secreta"), ssl.SSLContext)


def test_los_de_antes_con_el_openssl_del_instalador(ficheros, tmp_path, monkeypatch):
    """En Windows, lo que abre los cifrados de antes va al lado de openssl y hay que decirle dónde está; y si no está, se dice qué hacer y no que el fichero no vale."""
    if not (ficheros / "antiguo.pfx").exists():
        pytest.skip("este openssl no hace los de antes")
    assert certificados._modulos() == {}
    (tmp_path / "legacy.dll").touch()
    monkeypatch.setattr(certificados.shutil, "which", lambda x: str(tmp_path / "openssl.exe"))
    assert certificados._modulos() == {"OPENSSL_MODULES": str(tmp_path)}
    with pytest.raises(NoSePuede, match="cifrado antiguo"):  # ahí no hay ninguno que valga
        verifactu.contexto(str(ficheros / "antiguo.pfx"), "", "secreta")
    assert isinstance(verifactu.contexto(str(ficheros / "nuevo.p12"), "", "señal 1€"), ssl.SSLContext)


def test_desbloquear_con_solo_el_p12(ficheros, tmp_path):
    b = Bandeja(tmp_path / "c")
    b.negocio = {"nombre": "Negocio Inventado", "nif": "00000012N"}
    e, v = Emision(b), Enviador(b)
    with pytest.raises(NoSePuede, match=".p12 o .pfx"):
        v.desbloquear("x")
    e.ajustes = {"certificado": str(ficheros / "nuevo.p12")}
    with pytest.raises(NoSePuede, match="contraseña"):
        v.desbloquear("otra")
    v.desbloquear("señal 1€")
    assert v.estado()["desbloqueado"]
    e.ajustes = {"certificado": str(ficheros / "cert.pem")}
    with pytest.raises(NoSePuede, match="el de su clave"):
        v.desbloquear("secreta")
