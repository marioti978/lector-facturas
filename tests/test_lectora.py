"""Leer desde la pantalla lo que hay sin leer en la carpeta (`lectora`): con lectores de mentira, sin Ollama ni API."""

import io
import json

import pytest

from facturas import lectora
from facturas.ejemplo import pdf
from facturas.lectora import Lectora, Parada, tanda
from tests.test_pantalla import BUENA, b, pedir  # noqa: F401


class Ollama:
    """Un Ollama de mentira para `lectora._ollama`: los modelos que tiene y lo que contesta al descargar uno."""

    def __init__(self, modelos=None, lineas=()):
        self.modelos, self.lineas, self.pedido = modelos, lineas, []

    def __call__(self, ruta, cuerpo=None, espera=3):
        self.pedido.append((ruta, cuerpo))
        if self.modelos is None:
            raise OSError("no contesta")
        crudo = json.dumps({"models": [{"name": m} for m in self.modelos]}).encode() if ruta == "tags" else \
            b"".join(json.dumps(x).encode() + b"\n" for x in self.lineas)
        return io.BytesIO(crudo)


@pytest.fixture(autouse=True)
def ollama(monkeypatch):
    o = Ollama()  # por defecto, sin Ollama: ninguna prueba habla con el de verdad
    monkeypatch.setattr(lectora, "_ollama", o)
    return o


def poner(b, *nombres):  # noqa: F811
    for n in nombres:
        (b.carpeta / f"{n}.pdf").write_bytes(pdf([(50, 700, 12, f"Factura {n} de Ejemplo SL, NIF B12345674, total 1100,00")]))


def test_las_que_ya_estan_ordenadas_en_carpetas(b, pedir):  # noqa: F811
    """Quien tiene sus facturas en «2026/01 Enero» veía «ninguna factura». Se dice cuántas hay y dónde, y si lo pide se leen donde están."""
    for sitio, n in (("2026/01 Enero", "luz"), ("2026/02 Febrero", "luz"), ("trimestres", "resumen"), (".oculta", "no")):
        (b.carpeta / sitio).mkdir(parents=True)
        (b.carpeta / sitio / f"{n}.pdf").write_bytes(pdf([(50, 700, 12, f"Factura {sitio} de Ejemplo SL, NIF B12345674, total 1100,00")]))
    assert pedir("GET", "/api/leer")[1]["dentro"] == {"cuantas": 2, "donde": ["2026/01 Enero", "2026/02 Febrero"]} and not list(b.nuevas())
    v = pedir("POST", "/api/leer", {"dentro": True})[1]
    assert v["sin_leer"] == 2 and v["dentro"]["cuantas"] == 0
    for i, f in list(b.nuevas()):
        b.guardar(i, f, "", {"leido": None, "visto": False, "coste": 0})
    assert not list(b.nuevas()) and {b.fichero(x["id"]).parent.name for x in b.todas() if x["fichero"] == "luz.pdf"} == {"01 Enero", "02 Febrero"}  # se llaman igual, y cada una con la suya


def lector(coste=0, malo=None, corta=None, ve=True):
    """Un lector como `lectora.local`: lee lo mismo de todas; `malo` y `corta`, nombres de fichero que fallan."""

    def leer(f, texto, origen):
        if f.stem == malo:
            raise ValueError("no se deja")
        if f.stem == corta:
            raise OSError("sin conexión")
        return {"leido": {**BUENA, "numero_factura": f.stem}, "contraste": None, "visto": False, "coste": coste}

    return lambda cliente, nif: (leer, ValueError, OSError, ve)


def test_la_tanda_guarda_cada_una_y_una_mala_no_para_las_demas(b):  # noqa: F811
    poner(b, "a", "b", "c")
    leer, malas, corte, _ = lector(malo="b")("Bar", "00000001R")
    hechas = [(f.name, coste, fallo) for f, coste, fallo in tanda(b, list(b.nuevas()), leer, malas, corte)]
    assert hechas == [("a.pdf", 0, None), ("b.pdf", 0, "ValueError"), ("c.pdf", 0, None)]
    assert not list(b.nuevas())  # la mala queda guardada, sin datos, para una persona
    assert {x["fichero"]: bool(x["datos"]["numero_factura"]) for x in b.todas()} == {"a.pdf": True, "b.pdf": False, "c.pdf": True}


def test_la_tanda_para_en_el_tope_y_si_no_hay_con_que_leer(b):  # noqa: F811
    poner(b, "a", "b", "c")
    leer, malas, corte, _ = lector(coste=0.3)("Bar", "00000001R")
    with pytest.raises(Parada) as p:
        list(tanda(b, list(b.nuevas()), leer, malas, corte, tope=0.5))
    assert p.value.tope and [f.name for _, f in b.nuevas()] == ["c.pdf"]  # puede pasarse en lo que cueste una
    leer, malas, corte, _ = lector(corta="c")("Bar", "00000001R")
    with pytest.raises(Parada) as p:
        list(tanda(b, list(b.nuevas()), leer, malas, corte))
    assert not p.value.tope and "c.pdf" in str(p.value) and [f.name for _, f in b.nuevas()] == ["c.pdf"]


def test_la_pantalla_lee_lo_que_falta(b):  # noqa: F811
    poner(b, "a", "b")
    l = Lectora(b, {"local": lector(malo="b", ve=False)})
    v = l.ver()
    assert v["sin_leer"] == 2 and not v["leyendo"] and v["api"] is False and v["coste_medio"] == 0
    assert l.empezar("local")["total"] == 2
    l.esperar(20)
    v = l.ver()
    assert not v["leyendo"] and v["sin_leer"] == 0 and v["hechas"] == 2 and not v["error"]
    assert "Leídas 2 facturas" in v["dicho"] and "Una no se ha dejado leer" in v["dicho"] and "no ve imágenes" in v["dicho"]
    assert l.empezar("local")["dicho"] == "No hay nada sin leer."


def test_la_pantalla_dice_por_que_no_empieza_o_por_que_se_para(b, monkeypatch):  # noqa: F811
    poner(b, "a", "b")

    def sin_ollama(cliente, nif):
        raise ValueError("Ollama no contesta en este ordenador")

    l = Lectora(b, {"local": sin_ollama, "api": lector(coste=0.2)})
    with pytest.raises(ValueError, match="Ollama no contesta"):
        l.empezar("local")
    assert not l.ver()["leyendo"]
    for mal in (None, 0, -1, 1000, "5"):  # con la API, nada sin un tope escrito por quien lo pide
        with pytest.raises(ValueError, match="cuánto se puede gastar"):
            l.empezar("api", mal)
    with pytest.raises(ValueError):
        l.empezar("otro")
    l.empezar("api", 0.1)
    l.esperar(20)
    v = l.ver()
    assert v["hechas"] == 1 and v["sin_leer"] == 1 and "tope" in v["error"] and "0.200 $" in v["dicho"] and v["coste_medio"] == 0.2
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert l.ver()["api"] is True
    b.negocio = {"nombre": "Bar", "nif": ""}
    with pytest.raises(ValueError, match="NIF"):
        l.empezar("local")


def test_un_fallo_del_programa_no_deja_la_pantalla_leyendo(b, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("FACTURAS_MAQUINA", str(tmp_path / "maq"))
    poner(b, "a")

    def roto(f, texto, origen):
        raise RuntimeError("esto no se esperaba")

    l = Lectora(b, {"local": lambda cliente, nif: (roto, ValueError, OSError, True)})
    l.empezar("local")
    l.esperar(20)
    v = l.ver()
    assert not v["leyendo"] and "fallo del programa" in v["error"] and v["sin_leer"] == 1


def test_rutas_de_la_pantalla_y_paso_de_paso_a_paso(b, pedir, monkeypatch):  # noqa: F811
    from facturas.pasos import ver as pasos

    assert not [x for x in pasos(b)["pasos"] if x["tipo"] == "leer"]
    poner(b, "a", "b")
    paso = pasos(b)["pasos"][0]
    assert paso["tipo"] == "leer" and paso["ahora"] and paso["enlace"] == "/" and "2 facturas" in paso["titulo"]
    assert pedir("GET", "/api/leer")[1]["sin_leer"] == 2
    monkeypatch.setattr(lectora, "local", lambda modelo, cliente, nif: (_ for _ in ()).throw(ValueError("Ollama no contesta")))
    codigo, r = pedir("POST", "/api/leer", {"como": "local"})
    assert codigo == 409 and "Ollama" in r["error"]
    assert pedir("POST", "/api/leer", {"como": "api"})[0] == 409  # sin tope
    monkeypatch.setattr(lectora, "local", lambda modelo, cliente, nif: lector()(cliente, nif))
    codigo, r = pedir("POST", "/api/leer", {"como": "local"})
    assert codigo == 200 and r["total"] == 2
    for _ in range(600):
        v = pedir("GET", "/api/leer")[1]
        if not v["leyendo"]:
            break
        __import__("time").sleep(0.1)
    assert v["hechas"] == 2 and v["sin_leer"] == 0 and len(pedir("GET", "/api/facturas")[1]["facturas"]) == 2


def test_con_que_se_cuenta_en_este_ordenador_y_elegir_modelo(ollama):
    assert lectora.en_este_ordenador() == {"esta": False, "modelos": [], "modelo": lectora.MODELO_LOCAL, "tiene": False}
    ollama.modelos = ["otro:latest", "b:7"]
    assert lectora.en_este_ordenador() == {"esta": True, "modelos": ["b:7", "otro:latest"], "modelo": lectora.MODELO_LOCAL, "tiene": False}
    with pytest.raises(ValueError):
        lectora.elegir("no-esta")
    lectora.elegir("b:7")
    assert lectora.modelo_local() == "b:7" and lectora.en_este_ordenador()["tiene"]
    lectora._fichero().write_text(json.dumps({"modelo": "otro"}))  # sin etiqueta es «latest»
    assert lectora.en_este_ordenador()["tiene"]
    lectora._fichero().write_text("roto")
    assert lectora.modelo_local() == lectora.MODELO_LOCAL


def test_descargar_el_modelo_lo_hace_ollama_y_se_sigue(ollama):
    d = lectora.Descarga()
    ollama.modelos = []
    ollama.lineas = [{"status": "pulling manifest"}, {"status": "pulling", "digest": "a", "total": 1000, "completed": 400},
                     {"status": "pulling", "digest": "a", "total": 1000, "completed": 1000},
                     {"status": "pulling", "digest": "b", "total": 50, "completed": 50}, {"status": "success"}]
    d.empezar("m")
    d.esperar(10)
    assert d.ver() == {"bajando": False, "hecho": 1050, "total": 1050, "error": "", "modelo": "m"}
    assert ollama.pedido[-1] == ("pull", {"model": "m", "stream": True})
    ollama.lineas = [{"error": "pull model manifest: file does not exist"}]
    d.empezar("m")
    d.esperar(10)
    assert "no ha podido descargar" in d.ver()["error"]
    ollama.modelos = None  # Ollama se ha cerrado
    d.empezar("m")
    d.esperar(10)
    assert "se ha cortado" in d.ver()["error"] and not d.ver()["bajando"]


def test_la_pantalla_pide_la_descarga_y_el_modelo(b, pedir, ollama, monkeypatch):  # noqa: F811
    poner(b, "a")
    v = pedir("GET", "/api/leer")[1]
    assert v["local"]["esta"] is False and v["descarga"]["bajando"] is False
    ollama.modelos, ollama.lineas = ["x:1"], [{"status": "success"}]
    monkeypatch.setattr(lectora, "DESCARGA", lectora.Descarga())
    assert pedir("POST", "/api/leer", {"descargar": True})[0] == 200
    lectora.DESCARGA.esperar(10)
    assert ("pull", {"model": lectora.MODELO_LOCAL, "stream": True}) in ollama.pedido
    assert pedir("POST", "/api/leer", {"modelo": "no"})[0] == 409
    codigo, v = pedir("POST", "/api/leer", {"modelo": "x:1"})
    assert codigo == 200 and v["local"] == {"esta": True, "modelos": ["x:1"], "modelo": "x:1", "tiene": True}
