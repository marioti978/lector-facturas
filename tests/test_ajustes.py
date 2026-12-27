"""Asientos de ajuste escritos a mano (o propuestos por el agente) y datos del año propuestos por el agente."""
import json
import shutil
import sys
import threading

import pytest

from facturas import partidas as P
from facturas.bandeja import Bandeja
from facturas.despacho import Despacho
from facturas.mcp import Servidor
from facturas.propuestas import NoSePuede, Propuestas
from medicion.casos import CASOS, _modulo

sys.path.insert(0, str(CASOS))
SEGURO = {"fecha": "2026-12-31", "concepto": "Seguro pagado por adelantado: la parte de 2027",
          "apuntes": [{"cuenta": "480", "debe": "300", "haber": ""}, {"cuenta": "625", "debe": "", "haber": "300"}]}


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("sl")
    _modulo("sociedad_reservas").crear(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    return Bandeja(shutil.copytree(molde, tmp_path / "sl"))


def _llamar(s, nombre, **args):
    r = s.atender({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": nombre, "arguments": args}})["result"]
    return r["isError"], json.loads(r["content"][0]["text"]) if not r["isError"] else r["content"][0]["text"]


def test_un_ajuste_entra_en_el_resultado_y_en_el_200(b):
    """Periodificación de 300 € de un seguro (480 a 625): el resultado sube 300 y la base del 200 también; las comprobaciones con los libros
    siguen cuadrando (el ajuste no está en ellos) y un aviso lo dice."""
    antes = P.llevar(b, 2026)["impuesto"]["200"]
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"ajustes": [SEGURO, {"fecha": "2025-01-01", "concepto": "de otro año", "apuntes": SEGURO["apuntes"]}],
                                 "version": hoja["version"] + 1})
    r = P.llevar(b, 2026)
    m = r["impuesto"]["200"]
    assert m["filas"][0][1] == round(antes["filas"][0][1] + 300, 2) and m["base"] == round(antes["base"] + 300, 2)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    assert any("mueven el resultado en 300,00 €: entran en el 200" in a for a in r["avisos"]) and any("«de otro año»" in a for a in r["avisos"])
    assert P.mayor(r["asientos"])["480"]["saldo"] == 300


def test_el_agente_propone_un_ajuste_y_un_dato(b, tmp_path):
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("sl", b.carpeta)
    s = Servidor(d)
    error, r = _llamar(s, "proponer_ajuste", cliente="sl", anio=2026, fecha="2026-12-31", concepto=SEGURO["concepto"],
                       apuntes=[{"cuenta": "480", "debe": 300}, {"cuenta": "625", "haber": 300}], motivo="La póliza cubre de julio a junio.")
    assert not error and r["estado"] == "pendiente"
    error, msg = _llamar(s, "proponer_ajuste", cliente="sl", anio=2026, fecha="2026-12-31", concepto="No cuadra",
                         apuntes=[{"cuenta": "480", "debe": 300}, {"cuenta": "625", "haber": 200}], motivo="x")
    assert error and "cuadrar" in msg
    assert not b.hoja(2026).get("ajustes")
    Propuestas(b).aceptar(r["id"], por="ana")
    assert [x["concepto"] for x in b.hoja(2026)["ajustes"]] == [SEGURO["concepto"]]
    # un número con tres decimales es ese número, no miles: 1.234 son 1,23 € (antes, pasado a texto, «1.234» se leía como 1.234 €)
    error, r = _llamar(s, "proponer_ajuste", cliente="sl", anio=2026, fecha="2026-12-30", concepto="Redondeo",
                       apuntes=[{"cuenta": "480", "debe": 1.234}, {"cuenta": "625", "haber": 1.23}], motivo="x")
    assert not error and [(x["debe"], x["haber"]) for x in Propuestas(b).ver("pendiente")[0]["datos"]["fila"]["apuntes"]] == [("1,23", ""), ("", "1,23")]
    Propuestas(b).rechazar(r["id"], por="ana")
    # un dato del año: la plantilla media; se comprueba como lo escrito en la pantalla
    error, r = _llamar(s, "proponer_dato", cliente="sl", anio=2026, campo="plantilla", valor="2", motivo="Dos personas todo el año.")
    assert not error
    error, msg = _llamar(s, "proponer_dato", cliente="sl", anio=2026, campo="capital", valor="mucho", motivo="x")
    assert error and "no vale" in msg
    error, msg = _llamar(s, "proponer_dato", cliente="sl", anio=2026, campo="forma", valor="", motivo="x")
    assert error and "no se puede proponer" in msg
    p = Propuestas(b).ver("pendiente")[0]
    assert p["tipo"] == "dato_anio" and p["datos"]["antes"] == "" and p["datos"]["valor"] == "2"
    Propuestas(b).aceptar(r["id"], por="ana")
    assert b.hoja(2026)["datos"]["plantilla"] == "2" and P.llevar(b, 2026)  # sigue llevándose
    # si alguien cambia el dato antes de decidir, la propuesta caduca
    _, r = _llamar(s, "proponer_dato", cliente="sl", anio=2026, campo="plantilla", valor="3", motivo="Entró otra persona.")
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"datos": {**hoja["datos"], "plantilla": "2,5"}, "version": hoja["version"] + 1})
    with pytest.raises(NoSePuede, match="caducada"):
        Propuestas(b).aceptar(r["id"], por="ana")


def test_la_pantalla_guarda_y_quita_ajustes(b):
    import http.client

    from facturas.pantalla import servidor

    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(ruta, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("POST" if cuerpo is not None else "GET", ruta, json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    try:
        v = pedir("/api/contabilidad/2026")[1]
        assert v["ajustes"]["filas"] == []
        st, r = pedir("/api/contabilidad/2026/ajustes", {"version": v["ajustes"]["version"], "ajustes": [SEGURO]})
        assert st == 200 and len(r["ajustes"]["filas"]) == 1 and r["ajustes"]["filas"][0]["id"]
        malo = {**SEGURO, "apuntes": [{"cuenta": "480", "debe": "300"}, {"cuenta": "625", "haber": "1"}]}
        st, e = pedir("/api/contabilidad/2026/ajustes", {"version": r["ajustes"]["version"], "ajustes": [malo]})
        assert st == 409 and "no cuadra" in e["error"]
        st, r = pedir("/api/contabilidad/2026/ajustes", {"version": r["ajustes"]["version"], "ajustes": []})
        assert st == 200 and r["ajustes"]["filas"] == []
        assert pedir("/api/contabilidad/2026/ajustes", {"version": 0, "ajustes": []})[0] == 409  # versión vieja
    finally:
        s.shutdown()
        s.server_close()


def test_el_agente_propone_un_ajuste_que_no_se_deduce(b, tmp_path):
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("sl", b.carpeta)
    s = Servidor(d)
    base = P.llevar(b, 2026)["impuesto"]["200"]["base"]
    error, r = _llamar(s, "proponer_ajuste", cliente="sl", anio=2026, fecha="2026-12-31", concepto="Multa", no_deduce=True, motivo="Art. 15.c.",
                       apuntes=[{"cuenta": "678", "debe": 100}, {"cuenta": "410", "haber": 100}])
    assert not error and "No cuenta en el Impuesto sobre Sociedades" in Propuestas(b).ver("pendiente")[0]["avisos"][0]
    Propuestas(b).aceptar(r["id"], con_avisos=True, por="ana")
    assert b.hoja(2026)["ajustes"][0]["no_deduce"] == "si" and P.llevar(b, 2026)["impuesto"]["200"]["base"] == base
