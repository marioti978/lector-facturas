"""El registro de fallos: se apunta lo que hace falta para arreglarlo y nada de ningún cliente."""
import json

from facturas import fallos
from test_pantalla import b, pedir  # noqa: F401


def test_un_fallo_de_la_pantalla_queda_apuntado_sin_datos(b, pedir, monkeypatch):
    def rota():
        raise ValueError(f"NIF B12345674, total 1.100,00 €, en {b.carpeta}")

    monkeypatch.setattr(b, "todas", rota)
    st, r = pedir("GET", "/api/facturas")
    assert st == 500 and "Queda apuntado" in r["error"]
    x, = fallos.leer()
    assert x["error"] == "ValueError" and x["donde"] == "pantalla GET /api/facturas" and x["pasos"][-1].endswith("rota")
    texto = fallos.fichero().read_text()
    assert "B12345674" not in texto and "1.100" not in texto and str(b.carpeta) not in texto
    assert all(p.startswith(("facturas/", "test_")) or "/" not in p.split(":")[0] for p in x["pasos"])


def test_lo_que_identifica_se_quita_de_donde():
    assert fallos.limpiar_donde("pantalla GET /api/paginas/0123456789abcdef01234567/2") == "pantalla GET /api/paginas/#/#"
    assert fallos.limpiar_donde("pantalla GET /api/trimestre/2026/4") == "pantalla GET /api/trimestre/#/#"


def test_solo_se_guardan_los_ultimos(monkeypatch):
    monkeypatch.setattr(fallos, "GUARDAR", 3)
    for i in range(5):
        try:
            raise KeyError(i)
        except KeyError as e:
            fallos.apuntar(e, f"orden {i}")
    assert [x["donde"] for x in fallos.leer()] == ["orden #"] * 3 and len(fallos.fichero().read_text().splitlines()) == 3
    assert oct(fallos.fichero().stat().st_mode & 0o777) == "0o600"
    json.loads(fallos.fichero().read_text().splitlines()[0])


def test_ni_el_nombre_de_una_factura_ni_lo_que_se_contesta(b, pedir, monkeypatch):
    """El fichero que manda un cliente se pide por su nombre, que lleva el suyo y su NIF; y detrás de «?» va lo que ha contestado una persona. Todo eso quedaba en lo que se manda a soporte."""
    from facturas.portal import Portal

    def rota(*_):
        raise ValueError
    monkeypatch.setattr(Portal, "donde", rota)
    assert pedir("GET", "/api/portal/fichero/portal-20261224-101500-Nomina%20Eva%20Inventada%2000000001R.pdf")[0] == 500
    assert fallos.leer()[0]["donde"] == "pantalla GET /api/portal/fichero/#"
    assert fallos.limpiar_donde("pantalla POST /api/banco/extracto?misma=Ahorro%20de%20Eva") == "pantalla POST /api/banco/extracto"
    assert fallos.limpiar_donde("pantalla GET /api/epigrafes/la%20peluquer%C3%ADa%20de%20Eva") == "pantalla GET /api/epigrafes/#"
