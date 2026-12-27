import hashlib
import io
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from facturas.despacho import Despacho
from facturas.ejemplo import crear as ejemplo
from facturas.mcp import HERRAMIENTAS, Servidor


def _huella(carpeta):
    """Todo lo que hay en la carpeta del cliente, para ver que el agente no cambia nada. De las bases, las filas: al abrirlas por
    primera vez el programa crea sus tablas vacías, y eso no es un cambio de datos."""
    sale = {}
    for f in sorted(Path(carpeta).rglob("*")):
        if f.suffix == ".db":
            with closing(sqlite3.connect(f)) as db:
                tablas = [
                    n
                    for (n,) in db.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                ]
                sale[str(f.relative_to(carpeta))] = {
                    n: filas
                    for n in tablas
                    if (filas := db.execute(f"SELECT * FROM {n}").fetchall())
                }
        elif f.is_file() and not f.name.endswith(("-wal", "-shm", "-journal")):
            sale[str(f.relative_to(carpeta))] = hashlib.sha256(
                f.read_bytes()
            ).hexdigest()
    return sale


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    """El ejemplo tarda (hace los PDF): se crea una vez y cada prueba copia."""
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def despacho(tmp_path, molde):
    for k in ("uno", "dos"):
        shutil.copytree(molde, tmp_path / k)
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("bar-uno", tmp_path / "uno")
    d.alta("bar-dos", tmp_path / "dos")
    return d


def test_alta_y_baja(despacho, tmp_path):
    assert [c["clave"] for c in despacho.clientes()] == [
        "bar-dos",
        "bar-uno",
    ] and despacho.clientes()[0]["nombre"] == "Bar de Ejemplo"
    with pytest.raises(ValueError):
        despacho.alta("otro", tmp_path / "uno")  # la carpeta ya es de otro
    with pytest.raises(ValueError):
        despacho.alta("Mal Nombre", tmp_path / "uno")
    with pytest.raises(ValueError):
        despacho.alta("bar-uno", tmp_path / "dos")
    despacho.baja("bar-dos")
    assert [c["clave"] for c in despacho.clientes()] == ["bar-uno"] and (
        tmp_path / "dos" / ".facturas"
    ).is_dir()
    assert oct(despacho.fichero.stat().st_mode & 0o777) == "0o600"


def test_tablero(despacho):
    from datetime import date

    t = despacho.tablero(hoy=date(2026, 4, 2))
    assert [c["clave"] for c in t] == ["bar-dos", "bar-uno"]
    assert (
        t[0]["proximo"]["modelos"][:2] == ["303", "130"]
        and t[0]["pendiente"][0]["n"] == 5
    )
    from facturas.portal import Portal

    assert t[1]["esperando"] == 0
    Portal(despacho.bandeja("bar-uno")).pedir("La escritura del local", "persona")
    assert (
        despacho.tablero(hoy=date(2026, 4, 2))[1]["esperando"] == 1
    )  # cambia la carpeta: se rehace


def _llamar(s, nombre, **args):
    r = s.atender(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": nombre, "arguments": args},
        }
    )["result"]
    return r["isError"], (
        json.loads(r["content"][0]["text"])
        if not r["isError"]
        else r["content"][0]["text"]
    )


def test_mcp_solo_lee_y_apunta(despacho, tmp_path):
    antes = {k: _huella(tmp_path / k) for k in ("uno", "dos")}
    s = Servidor(despacho)
    ini = s.atender(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "clientInfo": {"name": "prueba"},
                "capabilities": {},
            },
        }
    )["result"]
    assert (
        ini["protocolVersion"] == "2025-06-18"
        and "tools" in ini["capabilities"]
        and "PROPUESTA" in ini["instructions"]
    )
    assert s.atender({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    lista = s.atender({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"][
        "tools"
    ]
    assert len(lista) == len(HERRAMIENTAS) and {h["name"] for h in lista if not h["annotations"]["readOnlyHint"]} == {
        "proponer_factura", "proponer_banco", "proponer_libros", "proponer_peticion", "proponer_memoria", "proponer_ajuste", "proponer_dato", "retirar_propuesta"}
    assert not any(h["annotations"]["destructiveHint"] for h in lista)

    assert _llamar(s, "listar_clientes")[1]["clientes"][0]["clave"] == "bar-dos"
    assert len(_llamar(s, "tablero", fecha="2026-04-02")[1]["clientes"]) == 2
    r = _llamar(s, "resumen_cliente", cliente="bar-uno", fecha="2026-04-02")[1]
    assert (
        r["plazos"][0]["importes"][0]["modelo"] == "303"
        and "enlace" not in r["plazos"][0]
    )
    f = _llamar(s, "facturas", cliente="bar-uno")[1]
    assert f["total"] == 5 and all(x["motivos"] for x in f["facturas"])

    b = _llamar(s, "borrador_trimestre", cliente="bar-uno", año=2026, trimestre=1)[1]
    m303 = next(m for m in b["modelos"] if m["modelo"] == "303")
    con = next(c for c in m303["casillas"] if c["apuntes"])
    e = _llamar(
        s,
        "explicar_casilla",
        cliente="bar-uno",
        año=2026,
        trimestre=1,
        modelo="303",
        casilla=con["casilla"],
    )[1]
    assert e["importe"] == con["importe"] and len(e["apuntes"]) == con["apuntes"]

    assert (
        _llamar(s, "facturas", cliente="no-existe")[0]
        and _llamar(s, "borrador_trimestre", cliente="bar-uno", año=1990, trimestre=1)[
            0
        ]
    )
    assert "error" in s.atender(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "aprobar", "arguments": {}},
        }
    )

    assert {k: _huella(tmp_path / k) for k in ("uno", "dos")} == antes
    registro = [json.loads(x) for x in despacho.registro.read_text().splitlines()]
    assert (
        registro[0]["accion"] == "conectar" and registro[0]["quien"] == "agente:prueba"
    )
    assert [x["resultado"] for x in registro[-4:]] == [
        "bien",
        "rechazado",
        "rechazado",
        "rechazado",
    ] and registro[-1]["accion"] == "aprobar" and "importe" not in despacho.registro.read_text()  # también lo que no existe


def test_mcp_por_stdio(despacho):
    """El servidor de verdad, como lo arranca un agente: un mensaje por línea, y nada más en la salida."""
    entrada = (
        "\n".join(
            json.dumps(m)
            for m in (
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2099-01-01",
                        "clientInfo": {"name": "x"},
                    },
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "borrador_trimestre",
                        "arguments": {
                            "cliente": "bar-uno",
                            "año": 2026,
                            "trimestre": 1,
                        },
                    },
                },
            )
        )
        + "\nesto no es json\n"
    )
    p = subprocess.run(
        [sys.executable, "-m", "facturas", "mcp", "--despacho", str(despacho.fichero)],
        input=entrada,
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
        timeout=60,
    )
    respuestas = [json.loads(x) for x in p.stdout.splitlines()]
    assert [r.get("id") for r in respuestas] == [1, 2, None]
    assert (
        respuestas[0]["result"]["protocolVersion"] == "2025-11-25"
        and not respuestas[1]["result"]["isError"]
    )
    assert respuestas[2]["error"]["code"] == -32700


def test_correr_con_flujos():
    s = Servidor(Despacho("/nonexistent/despacho.json"))
    salida = io.StringIO()
    s.correr(io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\n'), salida)
    assert json.loads(salida.getvalue()) == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_el_tablero_se_guarda_y_se_rehace_cuando_cambia_algo(despacho, monkeypatch):
    from datetime import date

    from facturas import resumen

    despacho.tablero(hoy=date(2026, 4, 1))  # la primera vez de todas, el programa crea sus tablas en cada carpeta y la calcula dos veces
    llamadas = []
    original = resumen.ver
    monkeypatch.setattr(resumen, "ver", lambda b, hoy=None: llamadas.append(b.carpeta.name) or original(b, hoy=hoy))
    hoy = date(2026, 4, 2)
    primero = despacho.tablero(hoy=hoy)
    assert sorted(llamadas) == ["dos", "uno"]
    assert despacho.tablero(hoy=hoy) == primero and len(llamadas) == 2  # sin cambios, no se recalcula
    b = despacho.bandeja("bar-uno")
    b.guardar_hoja(2026, b.hoja(2026) | {"version": b.hoja(2026).get("version", 0) + 1})
    despacho.tablero(hoy=hoy)
    assert llamadas[2:] == ["uno"]  # solo el que ha cambiado
    despacho.tablero(hoy=date(2026, 4, 3))
    assert sorted(llamadas[3:]) == ["dos", "uno"]  # otro día, todos (los plazos dependen del día)


def test_un_mensaje_mal_formado_del_agente_se_contesta_con_su_error(despacho):
    """Unos parámetros que no son un objeto, un nombre de herramienta que no es un texto o un argumento de otra clase acababan en una
    excepción dentro de `atender` (y el servidor, parado) o en un «Fallo del programa» apuntado para soporte: son errores del agente."""
    from facturas import fallos

    s = Servidor(despacho)

    def pide(metodo, params):
        return s.atender({"jsonrpc": "2.0", "id": 5, "method": metodo, "params": params})

    for metodo in ("initialize", "tools/call"):
        for params in ([1, 2], "x", 7):
            assert pide(metodo, params)["error"] == {"code": -32602, "message": "Los parámetros van en un objeto."}
    assert "result" in pide("initialize", {"clientInfo": "yo"}) and s.quien == "agente:?"
    assert "result" in pide("initialize", {"clientInfo": {"name": ["a"] * 100}}) and len(s.quien) == len("agente:") + 60
    for nombre in (["facturas"], {"facturas": 1}):
        assert pide("tools/call", {"name": nombre, "arguments": {}})["error"]["message"].startswith("Herramienta desconocida: ")

    def llamar(**args):
        return pide("tools/call", {"name": "borrador_trimestre", "arguments": {"cliente": "bar-uno", "anio": 2026, "trimestre": 1} | args})

    assert not llamar()["result"]["isError"]
    for args, mal in (({"anio": "dos mil"}, "«anio» tiene que ser un número entero"), ({"anio": True}, "«anio» tiene que ser un número entero"),
                      ({"anio": 2 ** 70}, "«anio» tiene que ser un número entero"), ({"trimestre": [1]}, "«trimestre» tiene que ser un número entero"),
                      ({"cliente": ["bar-uno"]}, "«cliente» tiene que ser un texto")):
        assert llamar(**args)["error"] == {"code": -32602, "message": f"El argumento {mal}."}
    # un argumento a null es como no mandarlo; y donde va un texto, un número se sigue leyendo (lo dice cada herramienta)
    assert not _llamar(s, "facturas", cliente="bar-uno", estado=None)[0]
    assert _llamar(s, "facturas", cliente="bar-uno", estado=7) == (True, "Estado: revisar, sola, aprobada o apartada.")
    assert _llamar(s, "tablero", fecha=-1) == (True, "La fecha va como AAAA-MM-DD.")
    # lo que el programa no hace para ese cliente es un error para el agente, no un fallo del programa
    mal, texto = _llamar(s, "contabilidad", cliente="bar-uno", año=2026, que="cuentas_anuales")
    assert mal and texto.startswith("Las cuentas anuales para el Registro Mercantil son de las sociedades")
    assert fallos.leer() == []
    registro = [json.loads(x) for x in despacho.registro.read_text().splitlines()]
    assert [x["resultado"] for x in registro if x["accion"] == "borrador_trimestre"] == ["bien"] + ["rechazado"] * 5


def test_el_servidor_sigue_despues_de_lo_que_no_puede_leer_o_escribir(despacho):
    """Un número de miles de cifras (json da ValueError, no JSONDecodeError) o medio emoji suelto (no se puede escribir en UTF-8, ni en
    el registro ni en la salida) paraban el servidor a media conversación; unos bytes que no son UTF-8, también."""
    s = Servidor(despacho)
    ping = '{"jsonrpc":"2.0","id":2,"method":"ping"}\n'
    for linea, codigo in (('{"jsonrpc":"2.0","id":' + "9" * 5000 + ',"method":"ping"}', -32700),
                          ('{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"\\ud83d","arguments":{}}}', -32602),
                          ('{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"facturas","arguments":{"cliente":"\\ud83d"}}}', -32602)):
        salida = io.StringIO()
        s.correr(io.StringIO(linea + "\n" + ping), salida)
        primera, segunda = [json.loads(x) for x in salida.getvalue().encode("utf-8").decode("utf-8").splitlines()]  # lo que sale se puede escribir
        assert primera.get("error", {}).get("code") == codigo and segunda == {"jsonrpc": "2.0", "id": 2, "result": {}}
    registro = [json.loads(x) for x in despacho.registro.read_text(encoding="utf-8").splitlines()]
    assert [(x["accion"], x["resultado"]) for x in registro] == [("\ud83d", "rechazado"), ("facturas", "rechazado")]
    # y si algo no previsto falla dentro, se apunta y se contesta: el servidor no se para
    from facturas import fallos

    s.atender = lambda msg: 1 / 0
    salida = io.StringIO()
    s.correr(io.StringIO(ping + '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'), salida)
    assert json.loads(salida.getvalue()) == {"jsonrpc": "2.0", "id": 2, "error": {"code": -32603, "message": "Fallo del programa (ZeroDivisionError). Queda apuntado para soporte."}}
    assert [(x["donde"], x["error"]) for x in fallos.leer()] == [("mcp mensaje", "ZeroDivisionError")] * 2

    # el de verdad, con bytes que no son UTF-8 en una línea: contesta a esa y a la siguiente
    p = subprocess.run([sys.executable, "-m", "facturas", "mcp", "--despacho", str(despacho.fichero)], capture_output=True, timeout=60,
                       input=b'{"jsonrpc":"2.0","id":1,"method":"pi\xff\xfeng"}\n' + ping.encode(), cwd=Path(__file__).parent.parent)
    respuestas = [json.loads(x) for x in p.stdout.decode("utf-8").splitlines()]
    assert p.returncode == 0 and [(r["id"], r.get("error", {}).get("code")) for r in respuestas] == [(1, -32601), (2, None)]


def test_el_tablero_en_paralelo_no_enseña_el_mensaje_del_error(despacho, monkeypatch):
    """La fila de un cliente que no se puede abrir, calculada en otro proceso, llevaba el mensaje del error entero (con la carpeta del
    cliente) hasta el tablero, que también lee el agente, y no quedaba apuntada en los fallos; sin procesos ya se hacía bien."""
    from datetime import date

    from facturas import fallos, resumen
    from facturas.despacho import _fila_suelta

    def falla(b, hoy=None):
        raise OSError(f"no se puede leer {b.carpeta}/secreto de Cliente Inventado SL")

    monkeypatch.setattr(resumen, "ver", falla)
    fila = _fila_suelta((str(despacho.fichero), "bar-uno", date(2026, 4, 2)))
    assert fila == {"error": "no se puede abrir (OSError); queda apuntado en fallos"}
    assert [(x["donde"], x["error"]) for x in fallos.leer()] == [("tablero del despacho", "OSError")]
