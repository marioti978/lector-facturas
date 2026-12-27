"""Los negocios inventados (`demo`): se montan enteros, no dejan nada vencido ni descuadrado, la puerta los abre y solo se borra lo que es de ellos."""
import http.client
import json
import threading
from collections import Counter
from datetime import date, timedelta

import pytest

from facturas import cuentas, demo, emitir, partidas, resumen, revision
from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.lanzador import Lanzador, recientes, servidor
from facturas.propuestas import Propuestas


@pytest.fixture(autouse=True)
def en_su_casa(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, "raiz", lambda: tmp_path / "Ejemplos")


@pytest.mark.parametrize("clave", demo.NEGOCIOS)
def test_cada_uno_se_monta_entero(clave, tmp_path):
    c = demo.crear(clave, tmp_path / clave)
    b, hoy = Bandeja(c), date.today()
    estados = Counter(f["estado"] for f in b.todas())
    assert estados["aprobada"] > 20 and estados["revisar"] and list(b.nuevas())  # hay algo que mirar y algo sin leer
    assert not revision.vencidos(b, hoy)
    año, t = cuentas.por_defecto(hoy)
    p = cuentas.preparar(b, año, t)
    assert not p["por_corregir"] and sorted(p["hecho"]) == list(range(1, t))
    assert {x for g, x in p["avisos"] if g == "antes" and not x.startswith(("Facturas sin revisar", "Facturas sin leer"))} == set()  # con lo suyo mirado, se puede presentar
    # lo que tiene su propio plazo y ya pasó consta todo, también lo de hace más de cuatro meses: en el taller, el pago a cuenta de abril era el único sin marcar
    assert not [x for x in resumen.con_su_plazo(b, hoy, date(año, 1, 1), hoy - timedelta(days=1)) if x["año"] >= año and x["aparte"] and not x["presentado"]]
    assert not [x for _, x in p["avisos"] if "por semanas o por meses" in x]  # la caja, un día en cada línea: lo que enseña el ejemplo es lo que hay que hacer
    por = Counter(m["estado"] for m in Banco(b).ver()["movimientos"])
    assert por["factura"] > 5 and 0 < por["mirar"] < 5  # lo de los trimestres cerrados está explicado
    assert not emitir.Emision(b).pendientes() and not emitir.Emision(b).comprobar_cadena()
    if clave == "taller":
        r = partidas.llevar(b, año)
        assert r["comprobaciones"] and all(x["cuadra"] for x in r["comprobaciones"]), r["comprobaciones"]
        assert not [x for x in r["avisos"] if "existencias" in str(x).lower()]
        # paga a Hacienda lo de una sociedad (los 202 y no el 130), y nada de lo que paga a sus empleados o a la Seguridad Social se queda sin su cuenta
        mayor = partidas.mayor(r["asientos"])
        assert not [x for x in mayor.get("555", {"apuntes": ()})["apuntes"] if "AEAT" in x["concepto"]] and not [x for x in r["avisos"] if "465" in x]
    assert (c / demo.PROBAR / "Factura para añadir.pdf").exists() and demo.cual(c) == clave
    assert not Propuestas(b).pendientes()  # solo las hay en el despacho, que es quien puede tener un agente
    assert not emitir.obligados()  # no cuenta como un negocio que emite con este ordenador: iría en los registros de los de verdad


def test_solo_se_borra_lo_inventado(tmp_path):
    suya = demo.raiz() / demo.NEGOCIOS["tienda"][0]
    suya.mkdir(parents=True)
    (suya / "factura mía.pdf").write_bytes(b"%PDF")
    with pytest.raises(ValueError, match="no es del ejemplo"):
        demo.dejar("tienda", de_nuevo=True)
    assert (suya / "factura mía.pdf").exists()
    with pytest.raises(ValueError, match="no está vacía"):
        demo.crear("tienda", suya)
    with pytest.raises(ValueError, match="no existe"):
        demo.dejar("otro")
    assert not list(demo.raiz().glob(".*"))  # ni a medias


def test_la_puerta_los_abre_y_empieza_de_cero(tmp_path):
    l = Lanzador(tmp_path / "despacho.json")
    s = servidor(l, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pide(cuerpo):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=60)
        c.request("POST", "/api/ejemplo", json.dumps(cuerpo), {"X-Facturas": "1"})
        r = c.getresponse()
        return r.status, json.loads(r.read())
    try:
        assert [x["hecho"] for x in l.ver()["ejemplos"]] == [False] * 4 + [True]
        codigo, d = pide({"cual": "tienda"})
        assert codigo == 200 and d["url"].endswith("/resumen")
        assert recientes() == []  # sale en su lista, no entre los de verdad
        c = demo.raiz() / demo.NEGOCIOS["tienda"][0]
        puerto = int(d["url"].split(":")[2].split("/")[0])
        con = http.client.HTTPConnection("127.0.0.1", puerto, timeout=20)
        con.request("GET", "/api/perfil")
        assert json.loads(con.getresponse().read())["ejemplo"] == "tienda"
        f = next(x for x in Bandeja(c).todas() if x["estado"] == "revisar")
        Bandeja(c).decidir(f["id"], "apartada")
        assert pide({"cual": "tienda"})[1]["url"] == d["url"]  # la misma, con lo que se ha tocado
        assert pide({"cual": "tienda", "de_nuevo": True})[1]["url"] != d["url"]
        assert any(x["estado"] == "revisar" for x in Bandeja(c).todas())
        assert pide({"cual": "nada"})[0] == 409
    finally:
        s.shutdown()
        s.server_close()


def test_en_el_despacho_inventado_hay_algo_que_propone_el_agente(monkeypatch):
    """La puerta lo prometía y esa página salía vacía. Se proponen una vez: lo decidido no vuelve al abrirlo otro día, y se pueden aceptar."""
    monkeypatch.setattr(demo, "NEGOCIOS", {"bar": demo.NEGOCIOS["bar"]})
    lista = demo.despacho()
    b = Bandeja(demo.raiz() / demo.NEGOCIOS["bar"][0])
    p = Propuestas(b)
    suyas = {x["tipo"]: x for x in p.ver("pendiente")}
    assert sorted(suyas) == ["banco_sin_factura", "factura_apartar", "factura_aprobar"] and all(x["sigue_igual"] and not x["avisos"] and x["quien"].startswith("agente") for x in suyas.values())
    assert suyas["factura_aprobar"]["datos"]["datos"]["total"] == 250.89 and suyas["factura_aprobar"]["datos"]["datos"]["numero_factura"] in suyas["factura_aprobar"]["motivo"]
    p.aceptar(suyas["factura_aprobar"]["id"], por="titular")
    p.rechazar(suyas["factura_apartar"]["id"], "No es la misma", "titular")
    assert next(f["estado"] for f in b.todas() if f["fichero"] == "IMG-reparacion.pdf") == "aprobada"
    assert demo.despacho() == lista and [x["tipo"] for x in p.ver("pendiente")] == ["banco_sin_factura"] and "lo que propone el agente" in demo.lista()[-1]["que"]


def test_la_orden_de_terminal(tmp_path, monkeypatch, capsys):
    import sys

    from facturas.__main__ import main

    monkeypatch.setattr(sys, "argv", ["facturas", "ejemplo", str(tmp_path / "t"), "--negocio", "tienda"])
    main()
    assert demo.cual(tmp_path / "t") == "tienda" and "facturas inventadas" in capsys.readouterr().out


def test_de_la_disenadora_se_prueba_la_mudanza(tmp_path):
    """Sus libros y sus declaraciones, dejados en un negocio nuevo, cuadran y solo queda poner los PDF."""
    from facturas import venir

    suyo = demo.crear("estudio", tmp_path / "estudio")
    b = Bandeja(tmp_path / "nuevo")
    b.negocio = Bandeja(suyo).negocio
    v = venir.Venida(b)
    ficheros = sorted((suyo / demo.PROBAR / "Para «Venir de otro programa»").iterdir()) if Bandeja(suyo).cierres else []
    for f in ficheros:
        v.dejar(f.name, f.read_bytes())
    if not ficheros:  # en los primeros meses del año aún no hay nada presentado del que empieza
        return
    r = v.ver()
    assert not r["error"] and all(not x["mal"] for x in r["ficheros"]) and {t["cuadre"] for t in r["trimestres"]} == {venir.CUADRA}
    assert [x["texto"][:20] for x in v.traer()["queda"]] == ["Deja en la carpeta l"]
