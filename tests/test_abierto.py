"""Abrir el programa cuando ya estaba abierto: se enseña lo que había, sin un error ni dos programas en el mismo puerto."""
import json
import socket
import threading
import types
import urllib.request
from http.server import BaseHTTPRequestHandler

import pytest

from facturas import __main__ as orden
from facturas import abierto, fallos
from facturas.bandeja import Bandeja
from facturas.lanzador import Lanzador
from facturas.lanzador import servidor as puerta
from facturas.pantalla import servidor as pantalla


def _un_puerto():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def abiertos(monkeypatch):
    """Lo que se abre con una orden, servido en un hilo (en vez de para siempre), y las páginas que se piden al navegador."""
    servidores, paginas = [], []

    def en_un_hilo(self, *a):
        servidores.append(self)
        threading.Thread(target=super(fallos.Servidor, self).serve_forever, daemon=True).start()

    monkeypatch.setattr(fallos.Servidor, "serve_forever", en_un_hilo)
    monkeypatch.setattr(orden.webbrowser, "open", paginas.append)
    yield servidores, paginas
    for s in servidores:
        s.shutdown()
        s.server_close()


def _abrir(tmp_path, puerto):
    orden.abrir(types.SimpleNamespace(despacho=str(tmp_path / "despacho.json"), puerto=puerto, no_abrir=False))


def test_dos_clics_en_el_icono_ensenan_la_misma_puerta(tmp_path, abiertos, capsys):
    servidores, paginas = abiertos
    puerto = _un_puerto()
    _abrir(tmp_path, puerto)
    assert "Facturas abierto en" in capsys.readouterr().out
    _abrir(tmp_path, puerto)
    assert capsys.readouterr().out == f"Ya estaba abierto: http://127.0.0.1:{puerto}/\n"
    assert len(servidores) == 1 and paginas == [f"http://127.0.0.1:{puerto}/"] * 2


def test_con_otro_despacho_se_abre_aparte(tmp_path, abiertos):
    servidores, paginas = abiertos
    puerto = _un_puerto()
    _abrir(tmp_path, puerto)
    _abrir(tmp_path / "otro", puerto)
    assert len(servidores) == 2 and paginas[0] == f"http://127.0.0.1:{puerto}/" != paginas[1]


def test_otra_carpeta_en_el_puerto_de_revisar(tmp_path, abiertos, monkeypatch, capsys):
    """Con «revisar» de dos clientes a la vez, el segundo acababa en un error de Python."""
    servidores, paginas = abiertos
    puerto = _un_puerto()
    for c in ("uno", "dos", "uno"):
        (tmp_path / c).mkdir(exist_ok=True)
        orden.revisar(types.SimpleNamespace(carpeta=tmp_path / c, nombre="Ana Inventada", nif="00000001R", usuario="", despacho=str(tmp_path / "despacho.json"), puerto=puerto, no_abrir=False))
    assert len(servidores) == 2, "«uno» ya estaba abierto"
    assert paginas[0] == paginas[2] == f"http://127.0.0.1:{puerto}/resumen" != paginas[1]
    assert "Ya estaba abierto" in capsys.readouterr().out


def test_lo_que_hay_abierto_no_dice_de_quien_es(tmp_path, abiertos):
    (tmp_path / "Clínica Inventada").mkdir()
    b = Bandeja(tmp_path / "Clínica Inventada")
    s, puerto = abierto.abrir(lambda p: pantalla(b, p), _un_puerto(), abierto.huella("carpeta", b.carpeta))
    s.serve_forever()
    with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/abierto") as r:
        d = json.loads(r.read())
    assert d == {"huella": abierto.huella("carpeta", b.carpeta)} and "nica" not in json.dumps(d)


@pytest.mark.parametrize("contesta", [b"", b"no es http\r\n\r\n", b"HTTP/1.0 200 OK\r\n\r\n[1, 2]", b"HTTP/1.0 200 OK\r\n\r\n{mal", b"HTTP/1.0 404 No\r\n\r\n"])
def test_el_puerto_lo_tiene_otro_programa(tmp_path, abiertos, contesta):
    with socket.create_server(("127.0.0.1", 0)) as otro:
        def atender():
            c, _ = otro.accept()
            c.recv(1000)
            c.sendall(contesta)
            c.close()

        for _ in range(2):  # se mira dos veces
            threading.Thread(target=atender, daemon=True).start()
        puerto = otro.getsockname()[1]
        s, mio = abierto.abrir(lambda p: puerta(Lanzador(tmp_path / "despacho.json"), p), puerto, abierto.huella("puerta"))
        s.server_close()
    assert mio and mio != puerto


def test_dos_a_la_vez_ven_libre_el_puerto(monkeypatch, abiertos):
    """Los dos lo ven libre y uno se lo queda: el otro vuelve a mirar y lleva a él."""
    class Nada(BaseHTTPRequestHandler):
        def do_GET(self):
            cuerpo = json.dumps({"huella": self.server.huella}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, *a):
            pass

    puerto = _un_puerto()
    s, _ = abierto.abrir(lambda p: fallos.Servidor(("127.0.0.1", p), Nada), puerto, "la mía")
    s.serve_forever()
    libre, veces = abierto._libre, []
    monkeypatch.setattr(abierto, "_libre", lambda p: veces.append(p) or len(veces) == 1 or libre(p))
    assert abierto.abrir(lambda p: fallos.Servidor(("127.0.0.1", p), Nada), puerto, "la mía") == (None, puerto)
    assert len(veces) == 2


def test_un_fallo_que_no_es_del_puerto_sale_tal_cual():
    def hacer(puerto):
        raise PermissionError(1, "otra cosa")

    with pytest.raises(PermissionError):
        abierto.abrir(hacer, _un_puerto(), "x")


def test_en_windows_el_puerto_es_de_uno_solo(monkeypatch):
    """Allí, con la opción de reutilizarlo, dos programas escuchan a la vez en el mismo puerto. Aquí se mira que se pide la otra."""
    monkeypatch.setattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_KEEPALIVE, raising=False)  # una que en Linux no hace daño
    with socket.socket() as s:
        fallos.Servidor.preparar(s)
        assert s.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) and not s.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR)
