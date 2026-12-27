"""Lo que salió en la revisión de seguridad de D5 (19-dic-2026), para que no vuelva."""
import http.client
import json
import shutil
import threading
from datetime import date

import pytest

from facturas import conservar as C
from facturas import portal
from facturas.bandeja import Bandeja
from facturas.despacho import Despacho
from facturas.ejemplo import crear as ejemplo
from facturas.lanzador import Lanzador
from facturas.mcp import Servidor
from facturas.pantalla import servidor


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def d(tmp_path, molde):
    d = Despacho(tmp_path / "conf" / "despacho.json")
    for k in ("uno", "dos"):
        shutil.copytree(molde, tmp_path / k)
        d.alta(f"bar-{k}", tmp_path / k)
    d.alta_usuario("eva", "Eva", "titular")
    d.alta_usuario("luis", "Luis", "consulta", ["bar-uno"])
    return d


def test_cada_persona_su_pantalla(d, tmp_path):
    """Si la titular ya tiene abierto un cliente, quien solo consulta no recibe su pantalla (ni al revés)."""
    abiertas = []
    l = Lanzador(d.fichero, abrir_pantalla=lambda b, persona, solo_ver, apuntar: abiertas.append((persona, solo_ver)) or 9000 + len(abiertas))
    assert l.abrir(tmp_path / "uno", usuario="eva") == "http://127.0.0.1:9001/resumen"
    assert l.abrir(tmp_path / "uno", usuario="luis") == "http://127.0.0.1:9002/resumen"
    assert l.abrir(tmp_path / "uno", usuario="eva") == "http://127.0.0.1:9001/resumen"
    assert abiertas == [("eva", False), ("luis", True)]


def _llamar(s, nombre, argumentos):
    r = s.atender({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": nombre, "arguments": argumentos}})
    return r.get("error") or r["result"]


def test_el_agente_sin_usuario_no_ve_la_cartera(d):
    s = Servidor(d, None)
    for nombre in ("listar_clientes", "tablero", "revision_cartera"):
        r = json.loads(_llamar(s, nombre, {})["content"][0]["text"])
        assert r["clientes"] == [], nombre
    assert "objeto" in _llamar(Servidor(d, "eva"), "listar_clientes", ["no", "es", "un", "objeto"])["message"]


def test_el_agente_solo_retira_lo_suyo(d):
    from facturas.propuestas import NoSePuede, Propuestas

    b = d.bandeja("bar-uno")
    p = Propuestas(b)
    fid = next(x["id"] for x in b.todas() if x["estado"] == "revisar")
    i = p.proponer("factura_apartar", fid, {}, "No es una factura", "agente:eva")["id"]
    with pytest.raises(NoSePuede, match="hecha por ti"):
        p.retirar(i, "agente:otro")
    p.retirar(i, "agente:eva")


def test_fallos_sin_su_mensaje(d, tmp_path):
    shutil.rmtree(tmp_path / "dos" / ".facturas")  # la carpeta ya no tiene los datos del programa
    with pytest.raises(ValueError) as e:
        d.bandeja("bar-dos")
    assert str(tmp_path) not in str(e.value)


def test_el_portal_mira_el_principio_del_fichero():
    assert portal._parece(".pdf", b"%PDF-1.7") and not portal._parece(".pdf", b"<html>")
    assert portal._parece(".jpg", b"\xff\xd8\xff\xe0") and not portal._parece(".jpg", b"xx\xff\xd8\xff")
    assert portal._parece(".xml", b"\xef\xbb\xbf  <Invoice/>") and not portal._parece(".xml", b"hola <x/>")
    assert portal._parece(".xlsx", b"PK\x03\x04resto") and not portal._parece(".xlsx", b"PK\x03\x04 xl/vbaProject.bin")
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    assert portal._parece(".xls", ole + b"datos") and not portal._parece(".xls", ole + "_VBA_PROJECT".encode("utf-16-le"))
    assert portal._parece(".csv", b"Fecha;Importe\n") and not portal._parece(".csv", b"MZ\x00\x00binario")


def test_el_portal_tiene_tope_de_respuestas(d, monkeypatch):
    p = portal.Portal(d.bandeja("bar-uno"))
    i = p.pedir("La factura de la luz", "persona")
    for n in range(portal.RESPUESTAS):
        p.responder(i, f"ahí va la {n}")
    with pytest.raises(portal.NoVale, match="muchas"):
        p.responder(i, "otra más")


def test_un_portal_roto_no_tapa_a_los_demas(d, tmp_path):
    url = portal.Portal(d.bandeja("bar-dos")).enlace_nuevo("http://127.0.0.1:8350")
    (tmp_path / "uno" / ".facturas" / "portal.json").write_text("{roto")
    hallado = portal.buscar(d, url.rsplit("/", 1)[1])
    assert hallado and hallado[1] == "bar-dos"


def test_content_length_negativo(tmp_path):
    b = Bandeja(tmp_path / "bar")
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.putrequest("POST", "/api/tesoreria/guardar")
        c.putheader("X-Facturas", "1")
        c.putheader("Content-Length", "-1")
        c.endheaders()
        assert c.getresponse().status == 400
    finally:
        s.shutdown()
        s.server_close()


def test_sin_nada_apuntado_pero_con_ficheros_no_se_borra_sin_entregar(tmp_path):
    b = Bandeja(tmp_path / "clientes" / "nuevo")
    b.negocio = {"nombre": "Nuevo", "nif": "00000001R"}
    assert C.se_puede_borrar(b, hoy=date(2026, 12, 19))[0]  # vacía de verdad
    (b.carpeta / "sin leer.pdf").write_bytes(b"%PDF-1.4")
    puede, porque = C.se_puede_borrar(b, hoy=date(2026, 12, 19))
    assert not puede and "ficheros del cliente" in porque
    C.entregar(b, tmp_path / "e.zip")
    assert C.se_puede_borrar(b, hoy=date(2026, 12, 19))[0]
    assert (tmp_path / "e.zip").stat().st_mode & 0o777 == 0o600 and not (tmp_path / "e.zip.nuevo").exists()
