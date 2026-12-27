"""Una carpeta con los datos estropeados: se dice qué está mal y se vuelve a poner con su última copia buena, sin perder lo emitido. Y lo que falla en el ordenador
y no en el programa (el disco lleno, el Excel abierto en otro programa), dicho en claro."""
import errno
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import urllib.request
from datetime import date
from pathlib import Path

import pytest

from facturas import copias, cuentas, despacho, fallos, privado, recuperar
from facturas.bandeja import Bandeja
from facturas.despacho import Despacho
from facturas.ejemplo import crear as ejemplo
from facturas.emitir import Emision
from facturas.lanzador import Lanzador, servidor
from test_trimestre import crudo

PAGINA = 4096


@pytest.fixture
def b(tmp_path):
    ejemplo(tmp_path / "bar")
    b = Bandeja(tmp_path / "bar")
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1"}
    emite(b, 10)
    cuentas.guardar(b, 2026, 1, 0, crudo([{"fecha": "2026-01-31", "base": "1000", "tipo": "10"}]))
    return b


def emite(b, precio):
    return Emision(b).emitir({"tipo": "F2", "lineas": [{"concepto": "Menú", "precio": precio, "tipo": 10}]}, date(2026, 12, 17))["numserie"]


def tablas(b):
    with b._db() as db:
        return {t: [tuple(r) for r in db.execute(f'SELECT * FROM "{t}"')] for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'")}


def pagina_rota(b, texto, con=b"\0" * PAGINA):
    """Estropea la (última) página de la base donde está ese texto."""
    f = b.datos / "facturas.db"
    crudo = f.read_bytes()
    n = crudo.rindex(texto.encode()) // PAGINA * PAGINA
    f.write_bytes(crudo[:n] + con + crudo[n + PAGINA:])


ROTURAS = {
    "basura": lambda f, crudo: f.write_bytes(random.Random(1).randbytes(len(crudo))),
    "cortada": lambda f, crudo: f.write_bytes(crudo[: len(crudo) // 3]),
    "ceros": lambda f, crudo: f.write_bytes(b"\0" * len(crudo)),
    "vacía": lambda f, crudo: f.write_bytes(b""),
    "perdida": lambda f, crudo: f.unlink(),
    "media": lambda f, crudo: f.write_bytes(crudo[: PAGINA * 2] + b"\0" * PAGINA * 2 + crudo[PAGINA * 4:]),
}


@pytest.mark.parametrize("como", ROTURAS)
def test_la_base_estropeada_vuelve_de_la_copia(b, como):
    antes = tablas(b)
    copias.hacer(b, "prueba")
    base = b.datos / "facturas.db"
    ROTURAS[como](base, base.read_bytes())
    # ni se abre como si fuera una carpeta nueva ni sale un error de SQLite en inglés
    if como != "media":  # la rota solo por dentro se abre, y lo ve `mal`
        with pytest.raises(recuperar.Estropeada, match="facturas.db"):
            Bandeja(b.carpeta)
    assert recuperar.mal(b.carpeta) == ["facturas.db"] and recuperar.propuesta(b.carpeta)["puede"]
    estropeada = base.read_bytes() if base.exists() else None
    dice = recuperar.recuperar(b.carpeta)
    assert recuperar.mal(b.carpeta) == [] and tablas(Bandeja(b.carpeta)) == antes and Emision(b).comprobar_cadena() == []
    (aparte,) = (b.datos / "estropeado").iterdir()  # lo estropeado sigue ahí
    assert aparte.name in dice[-1] and (estropeada is None or (aparte / "facturas.db").read_bytes() == estropeada)
    assert not [f.name for f in b.datos.iterdir() if f.name.endswith(".nuevo")]
    with pytest.raises(copias.NoSePuede, match="se leen bien"):
        recuperar.recuperar(b.carpeta)


def test_lo_emitido_despues_de_la_copia_no_se_pierde(b):
    """Se rompe la página de las facturas de compra: lo emitido y lo decidido después de la copia, que se lee, sigue; las compras que no se leen salen de la copia."""
    una, otra = b.todas()[0], b.todas()[-1]
    with b._db() as db:
        db.execute("UPDATE facturas SET texto = texto || ? WHERE id = ?", (" relleno" * 1500 + " MARCA" + " relleno" * 1500, una["id"]))  # en sus propias páginas
    copias.hacer(b, "prueba")
    numero = emite(b, 20)
    b.decidir(otra["id"], "apartada")
    ahora = tablas(b)
    pagina_rota(b, "MARCA")
    assert recuperar.mal(b.carpeta) == ["facturas.db"]
    dice = " ".join(recuperar.recuperar(b.carpeta))
    despues = tablas(b)
    assert {t: x for t, x in despues.items() if t != "facturas"} == {t: x for t, x in ahora.items() if t != "facturas"}
    assert numero in [x["numserie"] for x in Emision(b).todas()] and Emision(b).comprobar_cadena() == []
    assert sorted(despues["facturas"]) == sorted(ahora["facturas"])  # la rota no había cambiado desde la copia, y la otra sigue apartada
    assert "Repasa las facturas de compra" in dice and "Puede faltar alguna factura emitida" not in dice
    with pytest.raises(sqlite3.IntegrityError, match="no se cambia"), b._db() as db:  # la base rehecha tampoco deja borrar lo emitido
        db.execute("DELETE FROM registros")


def test_si_puede_faltar_una_emitida_se_dice(b):
    ultima = emite(b, 15)
    copias.hacer(b, "prueba")
    emite(b, 20)
    (b.datos / "facturas.db").write_bytes(b"nada")
    dice = " ".join(recuperar.recuperar(b.carpeta))
    assert "Puede faltar alguna factura emitida" in dice and f"aquí es la {ultima}" in dice and "su número" in dice
    assert len(Emision(b).todas()) == 2


def test_una_base_de_antes_encima_de_la_de_ahora(b):
    """Alguien pone la de otra copia (o la nube baja la vieja): se lee bien, pero le faltan facturas emitidas. No se borra ninguna, así que no puede ser la de ahora."""
    vieja = (b.datos / "facturas.db").read_bytes()
    emite(b, 20)
    b.decidir(b.todas()[-1]["id"], "apartada")
    ahora = tablas(b)
    copias.hacer(b, "prueba")
    (b.datos / "facturas.db").write_bytes(vieja)
    assert recuperar.mal(b.carpeta) == ["facturas.db"] and "le faltan facturas emitidas" in recuperar.propuesta(b.carpeta)["mal"][0]
    recuperar.recuperar(b.carpeta)
    assert tablas(b) == ahora and recuperar.mal(b.carpeta) == []


def test_solo_un_indice_no_pierde_nada_aunque_no_haya_copia(b):
    with b._db() as db:
        db.execute("CREATE INDEX de_prueba ON facturas (estado || 'MARCADO')")
    ahora = tablas(b)
    pagina_rota(b, "MARCADO", b"\xff" * PAGINA)
    assert recuperar.mal(b.carpeta) == ["facturas.db"] and "no se pierde nada" in recuperar.propuesta(b.carpeta)["mal"][0]
    assert "no se ha perdido nada" in recuperar.recuperar(b.carpeta)[0]
    assert tablas(b) == ahora and recuperar.mal(b.carpeta) == []


def test_un_diario_a_medias_no_se_aplica_a_la_base_nueva(b):
    """El de la base que falta: al lado de la que se pone, SQLite se lo aplicaría y la rompería."""
    copias.hacer(b, "prueba")
    base = b.datos / "facturas.db"
    base.unlink(), base.with_name("facturas.db-journal").write_bytes(b"y" * 3000)
    recuperar.recuperar(b.carpeta)
    (aparte,) = (b.datos / "estropeado").iterdir()
    assert (aparte / "facturas.db-journal").exists() and not base.with_name("facturas.db-journal").exists() and recuperar.mal(b.carpeta) == []


@pytest.mark.parametrize("roto", [b"", b"\0" * 300, b'{"version": 1, "ingre', b"[]", b"\xff\xfe"])
def test_un_fichero_estropeado_vuelve_de_la_copia_y_lo_demas_no_cambia(b, roto):
    copias.hacer(b, "prueba")
    bueno = b.hoja(2026)
    b.guardar_hoja(2026, {**bueno, "version": 2})
    b.negocio = {**b.negocio, "nombre": "Otro nombre"}
    b.tesoreria = {"saldo": "10", "fecha": "", "colchon": ""}
    (b.datos / "apuntes-2026.json").write_bytes(roto), (b.datos / "tesoreria.json").write_bytes(roto)
    for lee in (lambda: b.hoja(2026), lambda: b.tesoreria):
        with pytest.raises(recuperar.Estropeada):
            lee()
    assert recuperar.mal(b.carpeta) == ["apuntes-2026.json", "tesoreria.json"]
    dice = recuperar.recuperar(b.carpeta)
    assert b.hoja(2026) == bueno and b.negocio["nombre"] == "Otro nombre" and b.tesoreria["saldo"] == ""  # la tesorería aún no estaba en la copia
    assert "Lo escrito a mano de 2026: como en la copia" in dice[0] and "aún no había nada" in dice[1]


def test_se_busca_la_copia_en_que_esta_bien(b):
    copias.hacer(b, "buena")
    bueno = b.hoja(2026)
    (b.datos / "apuntes-2026.json").write_bytes(b"\0\0")
    copias.hacer(b, "con el fichero ya roto")
    recuperar.recuperar(b.carpeta)
    assert b.hoja(2026) == bueno


def test_sin_ninguna_copia_se_salva_lo_que_se_lee(b):
    """Una carpeta que solo se ha usado desde el terminal no tiene copias. Se dice lo que se pierde, y lo que se lee no se queda encerrado."""
    antes = tablas(b)
    otra = b.todas()[0]
    with b._db() as db:
        db.execute("UPDATE facturas SET texto = texto || ? WHERE id = ?", (" relleno" * 1500 + " MARCA" + " relleno" * 1500, otra["id"]))
    pagina_rota(b, "MARCA")
    (b.datos / "apuntes-2026.json").write_bytes(b"\0\0")
    p = recuperar.propuesta(b.carpeta)
    assert p["puede"] and p["se_pierde"] and all("no hay ninguna copia" in x for x in p["mal"])
    dice = " ".join(recuperar.recuperar(b.carpeta))
    assert recuperar.mal(b.carpeta) == [] and b.hoja(2026)["version"] == 0 and "de lo demás no hay ninguna copia" in dice
    assert sorted(tablas(b)["facturas"]) == sorted(x for x in antes["facturas"] if x[0] != otra["id"]) and tablas(b)["registros"] == antes["registros"]


def test_si_no_se_lee_nada_y_no_hay_copias_no_se_toca(b):
    (b.datos / "facturas.db").write_bytes(b"nada")
    p = recuperar.propuesta(b.carpeta)
    assert not p["puede"] and p["se_pierde"] and "no se deja leer nada" in p["mal"][0]
    with pytest.raises(copias.NoSePuede, match="empieza el cliente en otra carpeta"):
        recuperar.recuperar(b.carpeta)
    assert (b.datos / "facturas.db").read_bytes() == b"nada" and not (b.datos / "estropeado").exists()


def test_una_base_rota_no_se_copia(b):
    """La copia sería otra copia mala, y se guardan veinte: se llevaría por delante una buena."""
    copias.hacer(b, "buena")
    ROTURAS["media"](b.datos / "facturas.db", (b.datos / "facturas.db").read_bytes())
    with pytest.raises((recuperar.Estropeada, sqlite3.DatabaseError)):
        copias.hacer(b, "mala")
    assert [c["motivo"] for c in copias.lista(b)] == ["buena"]


def test_un_fichero_que_falta(b):
    """Lo quita un antivirus o la nube: antes, el año escrito a mano desaparecía sin decir nada. El programa solo quita uno al volver a una copia."""
    sin_nada = copias.hacer(b, "sin tesorería")
    b.tesoreria = {"saldo": "10", "fecha": "", "colchon": ""}
    copias.hacer(b, "prueba")
    bueno = b.hoja(2026)
    (b.datos / "apuntes-2026.json").unlink()
    assert recuperar.mal(b.carpeta) == ["apuntes-2026.json"] and "falta el fichero" in recuperar.propuesta(b.carpeta)["mal"][0]
    recuperar.recuperar(b.carpeta)
    assert b.hoja(2026) == bueno and copias.lista(b)[0]["motivo"] == "al recuperar los datos"  # y así queda copiado como está ahora
    copias.volver(b, sin_nada)
    assert not (b.datos / "tesoreria.json").exists() and recuperar.mal(b.carpeta) == []


def test_todo_fichero_que_para_la_carpeta_se_recupera(b):
    """Con «carpetas.json» cortado, todas las páginas decían «ábrela desde la primera página, que lo recupera», y la primera página decía que no había nada que recuperar."""
    b.leer_las_de_dentro()
    copias.hacer(b, "prueba")
    (b.datos / "carpetas.json").write_bytes(b'{"dent')
    with pytest.raises(recuperar.Estropeada):
        b.con_las_de_dentro
    assert recuperar.mal(b.carpeta) == ["carpetas.json"]
    recuperar.recuperar(b.carpeta)
    assert b.con_las_de_dentro and recuperar.mal(b.carpeta) == []
    # y el que se añada mañana: lo que se lee con `leido` para la carpeta si está mal
    codigo = "".join(f.read_text(encoding="utf-8") for f in Path(recuperar.__file__).parent.glob("*.py"))
    assert (leidos := {*re.findall(r'leido\(\s*"([^"]+)"', codigo)}) and leidos <= recuperar.QUE.keys(), leidos - recuperar.QUE.keys()


def test_el_numero_de_la_vuelta_no_deja_sin_guardar(b):
    """No es un dato de nadie: estropeado, no se podía guardar ningún año nuevo, y no había de dónde recuperarlo."""
    copias.volver(b, copias.hacer(b, "prueba"))
    (b.datos / copias.VUELTA).write_bytes(b"\0\0")
    assert recuperar.mal(b.carpeta) == []
    b.guardar_hoja(2025, b.hoja(2025) | {"version": 1, "datos": {"epigrafe": "673.2"}})
    assert b.hoja(2025)["datos"]["epigrafe"] == "673.2" and b.hoja(2025)["version"] > 1_700_000_000  # el que no ha tenido ninguna ventana


def test_un_trozo_del_disco_que_no_se_lee(b, monkeypatch):
    """Con un sector malo, leer el fichero da un error del disco: es un fichero estropeado más, y se recupera (moverlo no lo lee)."""
    copias.hacer(b, "prueba")
    suyo, de_verdad = b.datos / "apuntes-2026.json", type(b.datos).read_text

    def lee(f, *a, **k):
        if f == suyo and f.exists() and f.stat().st_ino == malo:
            raise OSError(errno.EIO, "Input/output error", str(f))
        return de_verdad(f, *a, **k)
    malo = suyo.stat().st_ino
    monkeypatch.setattr(type(b.datos), "read_text", lee)
    assert recuperar.mal(b.carpeta) == ["apuntes-2026.json"]
    recuperar.recuperar(b.carpeta)
    assert recuperar.mal(b.carpeta) == [] and b.hoja(2026)["ingresos"]["1"]


def test_una_fila_con_el_final_en_blanco(b):
    """Una página en blanco al final de un texto largo no la nota SQLite, que no lleva sumas de comprobación: la factura tiraba todas las pantallas."""
    una = b.todas()[0]["id"]
    with b._db() as db:
        db.execute("UPDATE facturas SET lectura = ? WHERE id = ?", (json.dumps({"leido": {"x": "relleno " * 1500 + "MARCA"}}), una))
    antes = tablas(b)
    copias.hacer(b, "prueba")
    pagina_rota(b, "MARCA")
    with b._db() as db:
        assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    assert recuperar.mal(b.carpeta) == ["facturas.db"]
    recuperar.recuperar(b.carpeta)
    assert tablas(b) == antes and recuperar.mal(b.carpeta) == []


def test_no_se_juntan_ni_se_entregan_unos_datos_estropeados(b, tmp_path):
    from facturas import conservar, juntar

    ejemplo(tmp_path / "otra")
    pagina_rota(b, "Bebidas")
    with pytest.raises(juntar.NoSePuede, match="«bar» están estropeados"):
        juntar.juntar(tmp_path / "nueva", [tmp_path / "otra", b.carpeta])
    with pytest.raises(recuperar.Estropeada):
        conservar.entregar(b, tmp_path / "x.zip")
    assert not (tmp_path / "nueva").exists() and not (tmp_path / "x.zip").exists()


def test_una_carpeta_nueva_y_ficheros_que_no_son_del_programa(b, tmp_path):
    assert recuperar.mal(tmp_path / "bar") == []
    nueva = Bandeja(tmp_path / "nueva")
    assert recuperar.mal(nueva.carpeta) == []
    for nombre in ("Thumbs.db", "apuntes-2026-PC de Ana.json", "desktop.ini"):  # los dejan Windows y las carpetas de la nube
        (b.datos / nombre).write_bytes(b"\xd0\xcf no es nada")
    assert recuperar.mal(b.carpeta) == [] and copias.hacer(b, "prueba")
    assert b.hoja(2027)["version"] == 0


def test_la_puerta_lo_dice_y_lo_recupera(b, tmp_path, monkeypatch):
    monkeypatch.setenv("FACTURAS_MAQUINA", str(tmp_path / "maquina"))
    copias.hacer(b, "prueba")
    (b.datos / "apuntes-2026.json").write_bytes(b"\0\0")
    lz = Lanzador(tmp_path / "despacho.json", abrir_pantalla=lambda *a: 9001)
    lz.despacho.alta("bar", b.carpeta)
    lz.despacho.alta_usuario("ana", "Ana", "titular"), lz.despacho.alta_usuario("leo", "Leo", "consulta", ["bar"])
    s = servidor(lz, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(ruta, **datos):
        r = urllib.request.Request(f"http://127.0.0.1:{s.server_port}/api/{ruta}", json.dumps({"carpeta": str(b.carpeta), **datos}).encode(), {"X-Facturas": "1"})
        try:
            with urllib.request.urlopen(r, timeout=20) as x:
                return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    try:
        fila = lz.revision("ana")["clientes"][0]
        assert "sus datos están estropeados" in fila["error"] and "apuntes-2026.json" in fila["error"]
        codigo, d = pedir("abrir", usuario="ana")
        assert codigo == 409 and d["estropeada"]["puede"] and "vuelve a ser lo de la copia" in d["estropeada"]["mal"][0]
        assert not pedir("abrir", usuario="leo")[1]["estropeada"]["puede"] and pedir("recuperar", usuario="leo")[0] == 409  # quien solo consulta, no
        assert pedir("recuperar", usuario="otro")[0] == 409 and (b.datos / "apuntes-2026.json").read_bytes() == b"\0\0"
        codigo, d = pedir("recuperar", usuario="ana")
        assert codigo == 200 and "Lo escrito a mano de 2026" in d["hecho"][0]
        assert pedir("abrir", usuario="ana") == (200, {"url": "http://127.0.0.1:9001/resumen"})
        apuntado = [json.loads(x) for x in lz.despacho.registro.read_text().splitlines()]
        assert [(x["accion"], x["detalle"]) for x in apuntado if x["accion"] == "recuperar"] == [("recuperar", {"ficheros": ["apuntes-2026.json"]})]
        assert pedir("recuperar", usuario="ana")[1]["error"].startswith("Los datos de esta carpeta se leen bien")
    finally:
        s.shutdown(), s.server_close()
    assert not fallos.fichero().exists()  # nada de esto es un fallo del programa


def test_la_orden(b, tmp_path):
    copias.hacer(b, "prueba")
    (b.datos / "facturas.db").write_bytes(b"nada")
    orden = lambda *a: subprocess.run([sys.executable, "-m", "facturas", *a], capture_output=True, text=True,
                                      env={**os.environ, "FACTURAS_MAQUINA": str(tmp_path / "maquina"), "FACTURAS_DESPACHO": str(tmp_path / "no hay.json")})
    for que in (("trimestre", str(b.carpeta), "1T2026"), ("revisar", str(b.carpeta), "--no-abrir", "--puerto", "0")):
        r = orden(*que)
        assert r.returncode == 1 and "Traceback" not in r.stderr and "recuperar <carpeta>" in r.stderr and not (tmp_path / "maquina/fallos.jsonl").exists()
    r = orden("recuperar", str(b.carpeta), "--mirar")
    assert r.returncode == 0 and "lo de la copia del" in r.stdout and (b.datos / "facturas.db").read_bytes() == b"nada"
    assert "Lo estropeado no se ha borrado" in orden("recuperar", str(b.carpeta)).stdout and "nada que recuperar" in orden("recuperar", str(b.carpeta)).stdout
    assert orden("trimestre", str(b.carpeta), "1T2026").returncode == 0


# ------------------------------------------------------------ la lista del despacho

def test_la_lista_del_despacho_vuelve_de_su_copia(b, tmp_path, monkeypatch):
    """Es lo único que dice qué clientes hay, quién los lleva, sus cuotas y sus mandatos: estropeada, no se podía abrir nada, y no tenía ninguna copia."""
    d = Despacho(tmp_path / "conf" / "despacho.json")
    for i in range(1, 25):  # una por día con cambios, y las últimas
        monkeypatch.setattr(despacho, "date", type("Hoy", (date,), {"today": classmethod(lambda c, i=i: date(2026, 11, i))}))
        d.poner_marca(nombre=f"Gestoría {i}")
    d.alta("bar", b.carpeta)
    copias_ = sorted(f.name for f in (tmp_path / "conf" / "despacho-copias").iterdir())
    assert len(copias_) == despacho.COPIAS and copias_[-1] == "2026-11-24.json"
    buena = d._leer()
    lz = Lanzador(d.fichero, abrir_pantalla=lambda *a: 9001)
    assert lz.ver()["copia_del_despacho"] == "" and pytest.raises(ValueError, d.recuperar).match("nada que recuperar")
    for roto in ('{"clientes": {', "[]", None):
        d.fichero.unlink() if roto is None else d.fichero.write_text(roto)
        v = lz.ver()
        assert v["copia_del_despacho"] == "2026-11-24" and v["clientes"] == [] and bool(v["aviso"]) == (roto is not None)
        if roto:
            assert "no se puede leer" in fallos.del_ordenador(pytest.raises(despacho.ListaRota, d.clientes).value)
        assert d.recuperar() == "2026-11-24" and d._leer() == buena and [c["clave"] for c in lz.ver()["clientes"]] == ["bar"]
    assert len([f for f in (tmp_path / "conf" / "despacho-copias").iterdir() if f.name.startswith("estropeada-")]) == 2
    (tmp_path / "conf" / "despacho-copias" / "2026-11-24.json").write_text("{")  # la última copia también está mal: la de antes
    d.fichero.write_text("")
    assert d.recuperar() == "2026-11-23" and d.clientes() == [] and d.marca()["nombre"] == "Gestoría 23"


# ------------------------------------------------------------ lo que falla en el ordenador

def _de_sqlite(codigo):
    e = sqlite3.OperationalError("algo en inglés")
    e.sqlite_errorcode = codigo
    return e


@pytest.mark.parametrize("e,dice", [
    (OSError(errno.ENOSPC, "No space left on device"), "No queda sitio en el disco"),
    (_de_sqlite(sqlite3.SQLITE_FULL), "No queda sitio en el disco"),
    (_de_sqlite(sqlite3.SQLITE_BUSY), "Otro programa está guardando"),
    (PermissionError(errno.EACCES, "Permission denied", "/x/trimestres/3T2026.xlsx.0a1b2c3d.nuevo", None, "/x/trimestres/3T2026.xlsx"), "«3T2026.xlsx». Si lo tienes abierto"),
    (PermissionError(errno.EACCES, "Permission denied", "/x/trimestres/3T2026.xlsx"), "«3T2026.xlsx». Si lo tienes abierto"),
    (OSError(errno.EROFS, "Read-only file system", "/x/negocio.json.0a1b2c3d.nuevo"), "«negocio.json»"),
    (_de_sqlite(sqlite3.SQLITE_READONLY), "un fichero de la carpeta. Si lo tienes abierto"),
    (FileNotFoundError(errno.ENOENT, "No such file or directory", "/media/usb-que-no-esta/bar/x.pdf"), "La carpeta no está donde estaba"),
    (_de_sqlite(sqlite3.SQLITE_CANTOPEN), "La carpeta no está donde estaba"),
    (_de_sqlite(sqlite3.SQLITE_CORRUPT), "«facturas.db» (las facturas, lo emitido y el banco)"),
    (_de_sqlite(sqlite3.SQLITE_ERROR), ""), (sqlite3.OperationalError("no such table"), ""), (FileNotFoundError(errno.ENOENT, "x", "pdftotext"), ""), (KeyError("x"), ""),
])
def test_lo_que_no_es_del_programa_se_dice(e, dice):
    assert dice in fallos.del_ordenador(e) and bool(dice) == bool(fallos.del_ordenador(e))
    assert "3T2026" not in fallos.del_ordenador(e, nombres=False)


def test_con_el_disco_lleno_la_pantalla_lo_dice_y_no_se_apunta(b, monkeypatch, tmp_path):
    from facturas.pantalla import servidor as pantalla

    monkeypatch.setenv("FACTURAS_MAQUINA", str(tmp_path / "maquina"))
    s = pantalla(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def lleno(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(privado, "escribir", lleno)
    try:
        r = urllib.request.Request(f"http://127.0.0.1:{s.server_port}/api/copias/hacer", b"{}", {"X-Facturas": "1"})
        with pytest.raises(urllib.error.HTTPError) as x:
            urllib.request.urlopen(r, timeout=20)
        assert x.value.code == 500 and "No queda sitio en el disco" in json.loads(x.value.read())["error"]
    finally:
        s.shutdown(), s.server_close()
    assert not fallos.fichero().exists()


def test_el_disco_se_llena_a_media_transaccion(b, monkeypatch):
    """SQLite la deshace él solo, y deshacerla otra vez daba otro error («no transaction is active») que tapaba el del disco: «Fallo del programa»."""
    from facturas.banco import Banco

    antes, de_siempre = tablas(b), Bandeja._db

    def sin_sitio(yo):
        db = de_siempre(yo)
        db.thing.execute(f"PRAGMA max_page_count = {db.thing.execute('PRAGMA page_count').fetchone()[0]}")
        return db
    monkeypatch.setattr(Bandeja, "_db", sin_sitio)
    extracto = "Fecha;Concepto;Importe\n" + "".join(f"{1 + n % 28:02}/01/2026;Compra {n} {'x' * 90};-{n + 1},50\n" for n in range(400))
    for hacer in (lambda: Banco(b).meter("enero.csv", extracto.encode()),
                  lambda: Emision(b).emitir({"tipo": "F2", "lineas": [{"concepto": "x" * 190, "precio": 1, "tipo": 10}] * 90}, date(2026, 12, 17))):
        with pytest.raises(sqlite3.OperationalError) as e:
            hacer()
        assert "No queda sitio en el disco" in fallos.del_ordenador(e.value)
    monkeypatch.undo()
    assert tablas(b) == antes and Emision(b).comprobar_cadena() == [] and emite(b, 5) == "T2026-00002"


def test_el_cliente_no_se_queda_sin_contestacion(b, monkeypatch, tmp_path):
    """Sin sitio en el disco del despacho, lo que mandaba un cliente cortaba la conexión y dejaba media factura en la carpeta. Se le dice, sin contarle por qué; en
    cambio, a quien manda fotos a su propio ordenador sí se le cuenta. Un fallo del programa queda apuntado, sin el enlace, que es secreto."""
    from facturas import portal_servidor
    from facturas.portal import Portal

    monkeypatch.setenv("FACTURAS_MAQUINA", str(tmp_path / "maquina"))
    d = Despacho(tmp_path / "despacho.json")
    d.alta("bar", b.carpeta)
    enlace = Portal(b).enlace_nuevo("http://127.0.0.1:1").rsplit("/", 1)[1]
    antes, de_verdad = sorted(f.name for f in b.carpeta.iterdir()), os.write

    def manda(s, contra):
        r = urllib.request.Request(f"http://127.0.0.1:{s.server_port}/p/{enlace}/subir", b"%PDF-1.4 " + b"x" * 500, {"X-Portal": "1", "X-Nombre": "luz.pdf"})
        with pytest.raises(urllib.error.HTTPError) as x:
            urllib.request.urlopen(r, timeout=20)
        assert x.value.code == 500 and contra in (dicho := json.loads(x.value.read())["error"])
        return dicho
    for propio in (False, True):
        s = portal_servidor.servidor(None, 0, hallar=lambda e: (b, "")) if propio else portal_servidor.servidor(d, 0)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            with monkeypatch.context() as m:
                m.setattr(os, "fsync", lambda fd: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")))
                manda(s, "No queda sitio en el disco" if propio else "avisa a tu gestoría")
            assert sorted(f.name for f in b.carpeta.iterdir()) == antes and not fallos.fichero().exists()
            with monkeypatch.context() as m:
                m.setattr(Portal, "subir", lambda *a, **k: 1 / 0)
                manda(s, "avisa a tu gestoría")
            assert "ZeroDivisionError" in fallos.fichero().read_text() and enlace not in fallos.fichero().read_text()
            fallos.fichero().unlink()
        finally:
            s.shutdown(), s.server_close()
    assert os.write is de_verdad


def test_lo_escrito_esta_en_el_disco_antes_de_ocupar_su_sitio(tmp_path, monkeypatch):
    """Al irse la luz justo después de guardar, podía quedar el nombre nuevo con el fichero en blanco."""
    hechos, de_verdad = [], os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: hechos.append("disco"))
    monkeypatch.setattr(os, "replace", lambda a, b: hechos.append("sitio") or de_verdad(a, b))
    privado.sustituir(tmp_path / "x.json", "{}")
    assert hechos == ["disco", "sitio"] and (tmp_path / "x.json").read_text() == "{}"


def test_lo_estropeado_no_va_en_la_entrega(b, tmp_path):
    import zipfile

    from facturas import conservar

    copias.hacer(b, "prueba")
    (b.datos / "apuntes-2026.json").write_bytes(b"\0\0")
    assert "estropeados" in conservar.se_puede_borrar(b)[1]
    recuperar.recuperar(b.carpeta)
    conservar.entregar(b, tmp_path / "x.zip")
    with zipfile.ZipFile(tmp_path / "x.zip") as z:
        assert not [n for n in z.namelist() if "estropeado" in n]
    shutil.rmtree(b.datos / "estropeado")


def test_un_enlace_anulado_no_vuelve_a_valer_al_recuperar(b, tmp_path):
    """El portal se recupera de su última copia, y con él volvía el enlace de entonces, aunque después se hubiera anulado o cambiado: el que lo tuviera entraba otra vez."""
    from facturas.portal import Portal, buscar

    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("bar", b.carpeta)
    p = Portal(b)
    suyo = p.enlace_nuevo("http://127.0.0.1:8350").rsplit("/", 1)[1]
    p.pedir("La factura de la luz", "persona")
    copias.hacer(b, "a mano")
    assert buscar(d, suyo)
    p.anular()
    (b.datos / "portal.json").write_text("{roto")
    dicho = recuperar.recuperar(b.carpeta)
    assert buscar(d, suyo) is None and [x["texto"] for x in p.leer()["peticiones"]] == ["La factura de la luz"]
    assert "ya no vale: hazle otro" in " ".join(dicho)
