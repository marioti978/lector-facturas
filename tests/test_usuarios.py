import argparse
import http.client
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from facturas.__main__ import _quien_abre
from facturas.bandeja import Bandeja
from facturas.despacho import Despacho
from facturas.ejemplo import crear as ejemplo
from facturas.mcp import Servidor
from facturas.pantalla import servidor
from facturas.propuestas import Propuestas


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
    return d


@pytest.fixture
def con_usuarios(d):
    d.alta_usuario("eva", "Eva", "titular")
    d.alta_usuario("ana", "Ana", "contable", ["bar-uno"])
    d.alta_usuario("luis", "Luis", "consulta", ["bar-dos"])
    return d


def test_alta_y_baja_de_usuarios(d):
    assert d.puede(None, "bar-uno", "cambiar")  # sin usuarios, todo como antes
    with pytest.raises(ValueError, match="primer usuario"):
        d.alta_usuario("ana", "Ana", "contable", ["bar-uno"])
    d.alta_usuario("eva", "Eva", "titular")
    for args, texto in (
        (("ana", "Ana", "contable", []), "qué clientes"),
        (("ana", "Ana", "contable", ["bar-tres"]), "No hay clientes"),
        (("ana", "Ana", "jefa", ["bar-uno"]), "Papel"),
        (("Ana!", "Ana", "contable", ["bar-uno"]), "minúsculas"),
    ):
        with pytest.raises(ValueError, match=texto):
            d.alta_usuario(*args)
    d.alta_usuario("ana", "Ana", "contable", ["bar-uno", "bar-dos"])
    with pytest.raises(ValueError, match="último titular"):
        d.baja_usuario("eva")
    d.baja("bar-dos")
    assert d.usuarios()["ana"]["clientes"] == ["bar-uno"]


def test_permisos(con_usuarios):
    d = con_usuarios
    assert (
        d.puede("eva", "bar-dos", "cambiar")
        and d.puede("ana", "bar-uno", "decidir")
        and not d.puede("ana", "bar-dos", "ver")
    )
    assert (
        d.puede("luis", "bar-dos", "ver")
        and not d.puede("luis", "bar-dos", "proponer")
        and not d.puede(None, "bar-uno", "ver")
    )
    assert [c["clave"] for c in d.clientes("ana")] == ["bar-uno"] and [
        c["clave"] for c in d.tablero(usuario="luis")
    ] == ["bar-dos"]


def _servidor(d, usuario):
    s = Servidor(d, usuario)
    s.atender(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "x"}},
        }
    )

    def llamar(nombre, **a):
        r = s.atender(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": nombre, "arguments": a},
            }
        )
        if "error" in r:
            return True, r["error"]["message"]
        r = r["result"]
        return r["isError"], (
            r["content"][0]["text"]
            if r["isError"]
            else json.loads(r["content"][0]["text"])
        )

    return s, llamar


def test_el_agente_solo_ve_lo_suyo(con_usuarios):
    d = con_usuarios
    s, llamar = _servidor(d, "ana")
    assert [c["clave"] for c in llamar("listar_clientes")[1]["clientes"]] == ["bar-uno"]
    assert "No hay ningún cliente" in llamar("facturas", cliente="bar-dos")[1]
    dudosa = llamar("facturas", cliente="bar-uno")[1]["facturas"][0]["id"]
    ok, r = llamar(
        "proponer_factura",
        cliente="bar-uno",
        factura_id=dudosa,
        accion="apartar",
        motivo="x",
    )
    assert (
        not ok and Propuestas(d.bandeja("bar-uno")).ver()[0]["quien"] == "agente:x@ana"
    )

    s, llamar = _servidor(d, "luis")
    nombres = {
        h["name"]
        for h in s.atender({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})[
            "result"
        ]["tools"]
    }
    assert (
        "proponer_factura" not in nombres
        and "facturas" in nombres
        and "retirar_propuesta" not in nombres
    )
    assert llamar(
        "proponer_factura",
        cliente="bar-dos",
        factura_id=dudosa,
        accion="apartar",
        motivo="x",
    )[0]
    assert [c["clave"] for c in llamar("tablero")[1]["clientes"]] == ["bar-dos"]
    assert "agente:x@luis" in d.registro.read_text()


def test_mcp_pide_usuario(con_usuarios):
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "facturas",
            "mcp",
            "--despacho",
            str(con_usuarios.fichero),
        ],
        input="",
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
        timeout=60,
    )
    assert p.returncode != 0 and "--usuario" in p.stderr


def _pedir(s):
    def pedir(metodo, ruta, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(
            metodo,
            ruta,
            json.dumps(cuerpo) if cuerpo is not None else None,
            {"X-Facturas": "1"},
        )
        r = c.getresponse()
        return r.status, json.loads(r.read())

    return pedir


@pytest.fixture
def pantalla():
    abiertos = []

    def abrir(b, **k):
        s = servidor(b, 0, **k)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        abiertos.append(s)
        return _pedir(s)

    yield abrir
    for s in abiertos:
        s.shutdown()
        s.server_close()


def _args(d, carpeta, usuario=None):
    return argparse.Namespace(
        despacho=d.fichero, carpeta=Path(carpeta), usuario=usuario
    )


def test_pantalla_con_usuarios(con_usuarios, pantalla, tmp_path):
    d = con_usuarios
    b = d.bandeja("bar-dos")
    dudosa = next(f["id"] for f in b.todas() if f["estado"] == "revisar")
    r = Propuestas(b).proponer("factura_apartar", dudosa, {}, "x", "agente:x@eva")

    with pytest.raises(SystemExit, match="--usuario"):
        _quien_abre(_args(d, tmp_path / "dos", "nadie"))
    with pytest.raises(SystemExit, match="no lleva"):
        _quien_abre(_args(d, tmp_path / "dos", "ana"))
    assert _quien_abre(_args(d, tmp_path / "fuera"))[:2] == (
        None,
        False,
    )  # una carpeta que no es del despacho, como siempre

    persona, solo_ver, apuntar = _quien_abre(_args(d, tmp_path / "dos", "luis"))
    pedir = pantalla(b, persona=persona, solo_ver=solo_ver, apuntar=apuntar)
    assert (persona, solo_ver) == ("luis", True)
    assert pedir("GET", "/api/propuestas")[1]["solo_ver"] is True
    assert pedir("POST", "/api/propuestas/aceptar", {"id": r["id"]})[0] == 403
    assert (
        pedir("POST", "/api/apartar", {"id": dudosa})[0] == 403
        and Propuestas(b).pendientes() == 1
    )

    persona, solo_ver, apuntar = _quien_abre(_args(d, tmp_path / "dos", "eva"))
    pedir = pantalla(b, persona=persona, solo_ver=solo_ver, apuntar=apuntar)
    assert pedir("POST", "/api/propuestas/aceptar", {"id": r["id"]})[1] == {
        "hecho": True
    }
    assert Propuestas(b).ver("aceptada")[0]["decidida_por"] == "persona:eva"
    ultima = json.loads(d.registro.read_text().splitlines()[-1])
    assert (ultima["quien"], ultima["accion"], ultima["cliente"]) == (
        "persona:eva",
        "aceptar_propuesta",
        "bar-dos",
    )


def test_pantalla_sin_usuarios_apunta(d, pantalla, tmp_path):
    b = Bandeja(tmp_path / "uno")
    dudosa = next(f["id"] for f in b.todas() if f["estado"] == "revisar")
    r = Propuestas(b).proponer("factura_apartar", dudosa, {}, "x", "agente:x")
    persona, solo_ver, apuntar = _quien_abre(_args(d, tmp_path / "uno"))
    pedir = pantalla(b, persona=persona, solo_ver=solo_ver, apuntar=apuntar)
    assert pedir("POST", "/api/propuestas/rechazar", {"id": r["id"], "nota": "no"})[
        1
    ] == {"hecho": True}
    assert Propuestas(b).ver("rechazada")[0]["decidida_por"] == "persona"
    assert (
        json.loads(d.registro.read_text().splitlines()[-1])["accion"]
        == "rechazar_propuesta"
    )


# --- por la puerta, como lo hace la página, y con la pantalla ya abierta ---


@pytest.fixture
def puerta(con_usuarios, monkeypatch):
    """(abrir, lanzador): `abrir(carpeta, persona)` entra por la puerta y da con qué pedirle cosas a la pantalla que sale."""
    from facturas import pantalla as de_pantalla
    from facturas.lanzador import Lanzador

    servidores, de_verdad = [], de_pantalla.servidor
    monkeypatch.setattr(de_pantalla, "servidor", lambda *a, **k: servidores.append(de_verdad(*a, **k)) or servidores[-1])
    l = Lanzador(con_usuarios.fichero)

    def abrir(carpeta, persona):
        url = l.abrir(carpeta, usuario=persona)
        return _pedir(next(s for s in servidores if f":{s.server_port}/" in url))

    yield abrir, l
    for s in servidores:
        s.shutdown()
        s.server_close()


def test_el_papel_vale_en_cada_peticion_tambien_con_la_pantalla_abierta(puerta, tmp_path):
    """Un cambio de papel no valía mientras el programa siguiera abierto, aunque se volviera a entrar: a quien se dejaba solo para consultar, o se daba de baja, la
    pantalla que ya tenía le seguía guardando."""
    abrir, l = puerta
    pedir = abrir(tmp_path / "dos", "luis")
    guardar = lambda: pedir("POST", "/api/tesoreria/guardar", {"saldo": "10,00", "fecha": "", "colchon": ""})  # noqa: E731
    persona = lambda **cambia: l.cambiar_despacho("persona", {"clave": "luis", "nombre": "Luis", "rol": "consulta", "clientes": ["bar-dos"]} | cambia, "eva")  # noqa: E731
    assert guardar()[0] == 403 and "solo puede consultar" in guardar()[1]["error"] and pedir("GET", "/api/perfil")[1]["solo_ver"]
    persona(rol="contable")
    assert guardar()[0] == 200
    p = pedir("GET", "/api/perfil")[1]
    assert (p["persona"], p["papel"], p["solo_ver"]) == ("luis", "contable", False) and p["personas"]["luis"] == "Luis"
    persona()
    assert guardar()[0] == 403 and pedir("GET", "/api/facturas")[0] == 200  # mirar, sí
    persona(rol="contable", clientes=["bar-uno"])  # ya no lleva este
    for metodo, ruta, cuerpo in (("GET", "/api/facturas", None), ("GET", "/api/perfil", None), ("POST", "/api/tesoreria/guardar", {"saldo": "1"}), ("POST", "/api/nivel", {"nivel": "paso"})):
        codigo, r = pedir(metodo, ruta, cuerpo)
        assert codigo == 403 and "ya no puede abrir esta carpeta" in r["error"], ruta
    with pytest.raises(ValueError, match="no lleva"):
        abrir(tmp_path / "dos", "luis")
    persona(rol="contable")
    assert guardar()[0] == 200  # y al volver a llevarlo, le vale la misma pantalla
    l.cambiar_despacho("persona-baja", {"clave": "luis"}, "eva")
    assert guardar()[0] == 403 and "ya no está en el despacho" in guardar()[1]["error"]
    assert Bandeja(tmp_path / "dos").tesoreria["saldo"] == "10,00"


def test_quien_solo_consulta_no_guarda_nada_pida_lo_que_pida(puerta, tmp_path):
    import re

    from facturas import pantalla as de_pantalla

    abrir, _ = puerta
    pedir, b = abrir(tmp_path / "dos", "luis"), Bandeja(tmp_path / "dos")

    def guardado():
        with b._db() as db:
            return list(db.iterdump()), {f.name: f.read_bytes() for f in b.datos.iterdir() if f.suffix == ".json"}

    for pantalla_ in ("emitir", "banco", "almacen", "spfe", "venir", "resumen"):  # lo que se prepara al abrirlas la primera vez
        assert pedir("GET", "/api/" + pantalla_)[0] == 200
    fuente = Path(de_pantalla.__file__).read_text()
    post = fuente[fuente.index("def _post("):fuente.index("def _nombre(")]
    rutas = {r.rstrip("/") + ("/guardar" if r.endswith("/") else "") for r in re.findall(r'"(/api/[a-z/-]+)"', post)} | {"/api/contabilidad/2026/apertura", "/api/deposito/2026/guardar"}
    assert len(rutas) > 25 and "/api/aprobar" in rutas and "/api/trimestre/guardar" in rutas
    antes = guardado()
    for ruta in sorted(rutas - {"/api/nivel", "/api/comprobar"}):  # cómo lo quiere ver es suyo, y comprobar no guarda nada
        assert pedir("POST", ruta, {})[0] == 403, ruta
    assert guardado() == antes


def test_una_carpeta_que_no_es_de_ningun_cliente(puerta, tmp_path, molde):
    """La abre cualquiera, pero quien solo consulta tampoco cambia nada en ella; y si entra en el despacho, manda quién la lleva."""
    abrir, l = puerta
    shutil.copytree(molde, tmp_path / "suelta")
    suyo = {"saldo": "10,00", "fecha": "", "colchon": ""}
    luis, ana = abrir(tmp_path / "suelta", "luis"), abrir(tmp_path / "suelta", "ana")
    assert luis("POST", "/api/tesoreria/guardar", suyo)[0] == 403 and ana("POST", "/api/tesoreria/guardar", suyo)[0] == 200
    with pytest.raises(ValueError, match="quién eres"):
        l.abrir(tmp_path / "suelta")
    l.cambiar_despacho("alta", {"carpeta": str(tmp_path / "suelta"), "lleva": [], "igual": True}, "ana")
    assert l.despacho.usuarios()["ana"]["clientes"] == ["bar-de-ejemplo", "bar-uno"]  # quien la añade la lleva
    assert ana("POST", "/api/tesoreria/guardar", suyo)[0] == 200 and "ya no puede abrir" in luis("GET", "/api/facturas")[1]["error"]
    l.cambiar_despacho("baja", {"clave": "bar-de-ejemplo"}, "eva")  # y si sale, que vuelva a entrar por la puerta
    assert "ya no está entre los clientes" in ana("POST", "/api/tesoreria/guardar", suyo)[1]["error"]


def test_al_poner_personas_en_el_despacho_la_pantalla_abierta_pregunta_quien_es(d, monkeypatch, tmp_path):
    """Sin personas, todo como siempre: nadie dice quién es. Cuando las hay, la que se abrió sin decirlo no sigue como si no fuera nadie."""
    sigue = d.vigilar(tmp_path / "uno", None)
    assert sigue()[:2] == (None, False)
    leidas, de_verdad = [], Despacho._leer
    monkeypatch.setattr(Despacho, "_leer", lambda yo: leidas.append(1) or de_verdad(yo))
    for _ in range(50):
        sigue()
    assert not leidas  # la lista solo se lee si ha cambiado
    d.alta_usuario("eva", "Eva", "titular")
    with pytest.raises(ValueError, match="quién eres"):
        sigue()


def test_lo_que_manda_el_movil_se_corta_con_quien_lo_abrio(puerta, tmp_path, monkeypatch):
    """El acceso desde el móvil lo abre una persona y dura mientras llegan fotos: a quien se le quita el permiso tampoco le entran por ahí."""
    monkeypatch.setenv("FACTURAS_MOVIL_HOST", "127.0.0.1")
    abrir, l = puerta
    ana = abrir(tmp_path / "uno", "ana")
    url = ana("POST", "/api/movil", {"abrir": True})[1]["url"].partition("#")[0]

    def pagina():
        c = http.client.HTTPConnection("127.0.0.1", int(url.split(":")[2].split("/")[0]))
        c.request("GET", "/p/" + url.rsplit("/", 1)[1])
        return c.getresponse().status

    try:
        assert pagina() == 200
        l.cambiar_despacho("persona", {"clave": "ana", "nombre": "Ana", "rol": "consulta", "clientes": ["bar-uno"]}, "eva")
        assert pagina() == 404 and ana("POST", "/api/movil", {"abrir": False})[0] == 403
        l.cambiar_despacho("persona", {"clave": "ana", "nombre": "Ana", "rol": "contable", "clientes": ["bar-uno"]}, "eva")
        assert pagina() == 200
    finally:
        ana("POST", "/api/movil", {"abrir": False})


def test_el_registro_dice_igual_quien_es_en_todas_partes(puerta, tmp_path, molde):
    """En los honorarios iba solo la clave («eva») y en lo demás «persona:eva»: al buscar lo de una persona faltaba la mitad."""
    from facturas.honorarios import Honorarios

    abrir, l = puerta
    shutil.copytree(molde, tmp_path / "propia")
    Honorarios(l.despacho).poner_propia(tmp_path / "propia")
    pedir = abrir(tmp_path / "propia", "eva")
    pedir("POST", "/api/emitir/ajustes", {"ajustes": {"direccion": "Calle Inventada, 1"}})
    pedir("POST", "/api/honorarios/poner", {"clave": "bar-uno", "honorarios": {"importe": "50", "desde": "01/2026", "direccion": "Calle Inventada, 2"}})
    hecho = pedir("POST", "/api/honorarios/emitir", {"cuales": [["bar-uno", "2026-01"]]})[1]["hecho"][0]["resultado"]
    assert pedir("POST", "/api/honorarios/cobrar", {"numserie": hecho, "fecha": "2026-02-01"})[0] == 200
    apuntado = {(x["accion"], x["quien"]) for x in map(json.loads, l.despacho.registro.read_text().splitlines())}
    assert {("honorarios-emitir", "persona:eva"), ("honorarios-cobro", "persona:eva")} <= apuntado and not any(q == "eva" for _, q in apuntado)


def test_la_misma_carpeta_escrita_con_otras_mayusculas(con_usuarios, tmp_path, monkeypatch, molde):
    """En un disco de red o en un Mac, «Uno» y «uno» son la misma carpeta: escrita así, la de un cliente parecía no ser de nadie, y la abría cualquiera sin que quedara apuntado."""
    import os
    from pathlib import Path

    from facturas.honorarios import Honorarios, NoSe

    d, son, esta = con_usuarios, os.path.samefile, os.path.isdir
    monkeypatch.setattr(os.path, "samefile", lambda a, b: str(a).casefold() == str(b).casefold() or son(a, b))  # como en esos discos
    monkeypatch.setattr(os.path, "isdir", lambda x: esta(x) or esta(str(x).replace("UNO", "uno").replace("DOS", "dos").replace("PROPIA", "propia")))
    otra = str(tmp_path / "UNO")
    assert d.cliente_de(otra) == "bar-uno" and d.quien_abre(otra, "ana")[0] == "ana"
    with pytest.raises(ValueError, match="no lleva"):
        d.quien_abre(otra, "luis")
    with pytest.raises(ValueError, match="ya es del cliente «bar-uno»"):
        d.alta("bar-otra-vez", otra)
    with pytest.raises(ValueError, match="es la de otro cliente"):
        d.mover("bar-dos", otra)
    with pytest.raises(NoSe, match="es de un cliente"):
        Honorarios(d).poner_propia(otra)
    shutil.copytree(molde, tmp_path / "propia")
    Honorarios(d).poner_propia(tmp_path / "propia")
    with pytest.raises(ValueError, match="solo la abre un titular"):
        d.quien_abre(str(tmp_path / "PROPIA"), "ana")
    d.baja("bar-dos")
    with pytest.raises(ValueError, match="ya no está entre los clientes"):
        d.quien_abre(str(tmp_path / "DOS"), "luis")
    d.alta("bar-dos", tmp_path / "DOS")  # y vuelve a ser la de antes: deja de estar apartada
    assert d._leer()["clientes"]["bar-dos"]["carpeta"] == str(tmp_path / "dos") and not d.reservadas()
    assert d.como_consta(tmp_path / "Otra") == tmp_path / "Otra"
    monkeypatch.setattr(os.path, "samefile", son)
    monkeypatch.setattr(os.path, "isdir", esta)
    (tmp_path / "UNO").mkdir()  # y donde no da igual, son dos
    assert d.cliente_de(otra) is None and d.cliente_de(tmp_path / "uno") == "bar-uno" and d.como_consta(Path(otra)) == Path(otra)
