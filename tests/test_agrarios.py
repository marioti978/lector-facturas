"""El recibo de una compra a un agricultor o a un ganadero en su régimen especial (`agrarios`): lo hace quien compra, lo firma quien vende (art. 16.1 del
Reglamento de facturación), entra solo entre las compras y no vuelve atrás con las copias."""

import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from facturas import agrarios, conservar, copias, juntar
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, guardar, preparar, presentar
from facturas.emitir import Emision, NoSePuede
from facturas.texto import leer_texto
from medicion.libros_casillas import comparar
from test_repaso_datos import Pantalla

HOY = date(2026, 11, 2)
HUERTA = {"nombre": "Huerta Imaginaria", "nif": "00000023T", "direccion": "Camino Inventado, 2, 04001 Almería"}
COOPERATIVA = {"nombre": "Cooperativa Inventada SCoop", "nif": "F00000018", "direccion": "Polígono Falso, 3, 04001 Almería"}
TOMATES = [{"concepto": "Tomates", "cantidad": "1.000", "precio": "1"}]


def abre(carpeta, regimen="", nif="00000001R"):
    carpeta.mkdir(exist_ok=True)
    b = Bandeja(carpeta)
    b.negocio = {"nombre": "Restaurante Inventado", "nif": nif}
    Emision(b).ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    datos = {"epigrafe": "671.5"} | ({"regimen_iva": regimen} if regimen else {})
    guardar(b, 2026, 1, 0, {"ingresos": [], "otros": [], "tratos": {}, "datos": datos})
    return b


@pytest.fixture
def b(tmp_path):
    return abre(tmp_path / "negocio")


def hacer(b, lineas=TOMATES, hoy=HOY, **mas):
    return agrarios.hacer(b, {"vendedor": HUERTA, "clase": "agricola", "lugar": "En la finca", "lineas": lineas, "fecha": hoy.isoformat(), **mas}, hoy)


def avisos(b, t=4):
    return [x for _, x in preparar(b, 2026, t)["avisos"]]


# ------------------------------------------------------------ el recibo
def test_lleva_lo_que_pide_el_reglamento(b):
    """1.000 kg a 1 €: 120 € de compensación y el 2 % de retención de los 1.120 (consulta V1293-21): 22,40 €. A pagar, 1.097,60 €."""
    r = hacer(b, entrega="2026-10-30")
    assert (r["numserie"], r["base"], r["compensacion"], r["total"], r["retencion"], r["a_pagar"]) == (
        "RA2026-00001", 1000, 120, 1120, {"tipo": 2, "importe": 22.4}, 1097.6)
    (x,) = b.todas()
    assert x["estado"] == "aprobada" and x["datos"]["numero_factura"] == "RA2026-00001" and b.fichero(x["id"]).name == "Recibo RA2026-00001.pdf"
    assert b.fichero(x["id"]).read_bytes() == agrarios.pdf(b, "RA2026-00001") and not [*b.nuevas()]
    texto = re.sub(r"\s+", " ", leer_texto(b.fichero(x["id"]))[0])
    for dice in ("RECIBO DE COMPRA", "Número: RA2026-00001", "Fecha: 02/11/2026", "Día de la entrega: 30/10/2026", "Restaurante Inventado", "NIF 00000001R",
                 "Calle Inventada, 1", "Huerta Imaginaria", "NIF 00000023T", "Camino Inventado, 2", "acogido al régimen especial de la agricultura", "En la finca",
                 "Tomates", "1.000,00 €", "Compensación del 12 %", "120,00 €", "Retención de IRPF del 2 %", "-22,40 €", "A PAGAR", "1.097,60 €",
                 "Firma del titular de la explotación", "la copia es para quien vende"):
        assert dice in texto, dice


@pytest.mark.parametrize("clase, vendedor, pide, compensacion, retencion", [
    ("ganadera", HUERTA, None, 105, 22.1), ("engorde", HUERTA, None, 105, 11.05), ("pesca", HUERTA, None, 105, 0), ("forestal", HUERTA, "1", 120, 11.2),
    ("agricola", COOPERATIVA, None, 120, 0), ("agricola", HUERTA | {"nif": "E00000018"}, None, 120, 22.4), ("agricola", HUERTA | {"nif": "J00000018"}, "0", 120, 0)])
def test_la_compensacion_y_la_retencion_de_cada_cosa(b, clase, vendedor, pide, compensacion, retencion):
    """El 12 % en el campo y el monte y el 10,5 % en el ganado y la pesca (art. 130.Cinco de la Ley del IVA); a una persona y a una comunidad de bienes o
    sociedad civil se les retiene el 2 % (el 1 %, en el engorde de cerdos y la avicultura; a un pescador, nada) y a una cooperativa, no."""
    r = hacer(b, clase=clase, vendedor=vendedor, **({"retencion": pide} if pide else {}))
    assert (r["compensacion"], r["retencion"]["importe"], r["a_pagar"]) == (compensacion, retencion, round(1000 + compensacion - retencion, 2))
    assert not [x for x in avisos(b) if "sin retención" in x or "solo sobre el precio" in x] or pide == "0"


@pytest.mark.parametrize("cambia, dice", [
    ({"vendedor": HUERTA | {"nif": "00000023X"}}, "NIF de quien vende no es bueno"), ({"vendedor": HUERTA | {"nif": "00000001R"}}, "es el del propio negocio"),
    ({"vendedor": HUERTA | {"direccion": " "}}, "nombre y el domicilio"), ({"vendedor": "x"}, "nombre y el domicilio"), ({"clase": "minera"}, "qué clase de producto"),
    ({"lugar": ""}, "dónde se entregó"), ({"fecha": "2026-11-03"}, "un día que no ha llegado"), ({"fecha": "31/02/2026"}, "la fecha del recibo"),
    ({"entrega": "2026-11-03"}, "después de la fecha"), ({"lineas": []}, "ninguna línea"), ({"lineas": "x"}, "ninguna línea"), ({"lineas": [["x"]]}, "no se entiende"),
    ({"lineas": [{"concepto": "Tomates", "precio": "0"}]}, "Escribe el precio"), ({"lineas": [{"concepto": "", "precio": "5"}]}, "Di qué se compra"),
    ({"lineas": [{"concepto": "Tomates", "precio": "1e15"}]}, "no es un número"),
    ({"lineas": [{"concepto": "Tomates", "cantidad": "99999999", "precio": "99999999"}]}, "no puede ser"),
    ({"lineas": [{"concepto": "Devueltos", "precio": "-5"}]}, "cuál rectifica"), ({"retencion": "15"}, "La retención es del 2 %"),
    ({"rectifica": "RA2026-00009"}, "no está o está anulado")])
def test_lo_que_no_se_admite(b, cambia, dice):
    with pytest.raises(NoSePuede, match=dice):
        hacer(b, **cambia)
    assert not agrarios.ver(b)["filas"] and not b.todas() and not [*b.carpeta.glob("*.pdf")]


@pytest.mark.parametrize("regimen", ["agricola", "exento"])
def test_a_quien_no_se_le_cobra_compensacion(tmp_path, regimen):
    """Otro agricultor de su régimen o quien solo hace operaciones exentas (art. 130.Tres de la Ley del IVA)."""
    b = abre(tmp_path / "x", regimen)
    with pytest.raises(NoSePuede, match="art. 130.Tres"):
        hacer(b)
    assert "compensación" in agrarios.no_toca(b, 2026)


def test_sin_los_datos_del_negocio_no_se_hace(b):
    Emision(b).ajustes = {"direccion": ""}
    assert "dirección del negocio" in agrarios.ver(b)["falta"][0]
    with pytest.raises(NoSePuede, match="dirección del negocio"):
        hacer(b)
    b.negocio = {"nombre": "Restaurante Inventado", "nif": ""}
    assert "el NIF del negocio" in agrarios.ver(b)["falta"][0]


def test_los_numeros_van_seguidos_y_las_fechas_no_vuelven(b):
    assert [hacer(b, hoy=date(2026, 10, d))["numserie"] for d in (1, 1, 9)] == ["RA2026-00001", "RA2026-00002", "RA2026-00003"]
    with pytest.raises(NoSePuede, match="El último recibo es del 09/10/2026"):
        hacer(b, hoy=date(2026, 10, 8))
    assert hacer(b, hoy=date(2027, 1, 4))["numserie"] == "RA2027-00001"


# ------------------------------------------------------------ dónde cuenta
def test_va_solo_a_los_impuestos(b):
    """La compensación, a la 42 del 303 y a las 60 y 61 del 390; lo pagado y lo retenido, al 111 y al 190; en los libros, F6 y clave 02."""
    hacer(b)
    hacer(b, clase="ganadera", vendedor=COOPERATIVA, lineas=[{"concepto": "Corderos", "cantidad": "2", "precio": "250"}])
    p = preparar(b, 2026, 4)
    iva, irpf = p["modelos"][3]
    assert iva["42"] == 172.5 and irpf["02"] - irpf["dificil"] == 1500
    m111 = next(m for n, m, _ in p["retenciones"] if n.startswith("111"))
    assert (m111["07"], m111["08"], m111["09"]) == (1, 1120, 22.4)
    a = anual(b, 2026)
    assert (a["390"]["60"], a["390"]["61"]) == (1500, 172.5)
    assert [(x["clave"] + x["subclave"], x["nif"], x["importe"], x["retencion"]) for x in a["190"]] == [("H01", HUERTA["nif"], 1120, 22.4)]
    assert not [x for x in comparar(b, 2026, p) if x[1] != x[2]] and not [x for x in p["avisos"] if "retención" in x[1].lower()]


def test_el_tipo_de_retencion_en_los_libros(b):
    """En el del IRPF, sobre lo que se paga, con la compensación: el 2 %, y no el 2,24 % que daba sobre el precio."""
    from test_libro_bienes import filas

    from facturas.cuentas import ficheros
    from facturas.libros import RECIBIDAS

    hacer(b)
    del_irpf = next(f for f in ficheros(b, 2026, 4)[1] if f.name[13:14] == "D")
    (x,) = [x for x in filas(del_irpf, "GASTOS", RECIBIDAS) if x["numero"] == "RA2026-00001"]
    assert (x["ret_tipo"], x["retencion"], x["concepto"], x["gasto"], x["factura"]) == (2, 22.4, "G01", 1000, "F6")


def test_en_recargo_la_compensacion_es_mas_coste(tmp_path):
    b = abre(tmp_path / "tienda", "recargo")
    hacer(b)
    irpf = preparar(b, 2026, 4)["modelos"][3][1]
    assert irpf["02"] - irpf["dificil"] == 1120


# ------------------------------------------------------------ corregirlo
def test_uno_que_rectifica_otro(b):
    """En negativo lo que se devuelve: resta en la 42 y en lo retenido, y dice en el papel a cuál corrige."""
    r = hacer(b)
    x = hacer(b, [{"concepto": "Tomates devueltos", "cantidad": "100", "precio": "-1"}], rectifica=r["numserie"])
    assert (x["numserie"], x["compensacion"], x["retencion"]["importe"], x["a_pagar"]) == ("RA2026-00002", -12, -2.24, -109.76)
    p = preparar(b, 2026, 4)
    m111 = next(m for n, m, _ in p["retenciones"] if n.startswith("111"))
    assert p["modelos"][3][0]["42"] == 108 and (m111["08"], m111["09"]) == (1008, 20.16)
    assert "Rectifica el RA2026-00001 del 02/11/2026" in leer_texto(b.carpeta / "Recibo RA2026-00002.pdf")[0]
    with pytest.raises(NoSePuede, match="es de otro vendedor"):
        hacer(b, rectifica=r["numserie"], vendedor=COOPERATIVA)
    with pytest.raises(NoSePuede, match="Lo rectifica el RA2026-00002"):
        agrarios.anular(b, r["numserie"], HOY)


def test_anular_el_que_se_hizo_mal(b):
    """Su compra deja de contar y su número no lo usa otro. Con el trimestre presentado ya no: se rectifica."""
    r = hacer(b)
    agrarios.anular(b, r["numserie"], HOY)
    assert b.todas()[0]["estado"] == "apartada" and "42" not in preparar(b, 2026, 4)["modelos"][3][0]
    with pytest.raises(NoSePuede, match="ya está anulado"):
        agrarios.anular(b, r["numserie"], HOY)
    otro = hacer(b)
    assert otro["numserie"] == "RA2026-00002"
    presentar(b, 2026, 4)
    with pytest.raises(NoSePuede, match="ya está presentado"):
        agrarios.anular(b, otro["numserie"], HOY)
    assert [(x["numserie"], x["anulado"], x["aviso"]) for x in agrarios.ver(b)["filas"]] == [("RA2026-00002", None, ""), ("RA2026-00001", "2026-11-02", "")]


def test_se_dice_si_su_compra_ya_no_es_la_del_recibo(b):
    hacer(b)
    (x,) = b.todas()
    b.decidir(x["id"], "apartada")
    assert "apartada en «Facturas»" in agrarios.ver(b)["filas"][0]["aviso"]
    b.decidir(x["id"], "aprobada", x["datos"] | {"iva": [{"tipo": 12, "base": 900, "cuota": 108}], "total": 985.6, "retencion": 22.4})
    assert "se ha cambiado" in agrarios.ver(b)["filas"][0]["aviso"]
    agrarios.anular(b, "RA2026-00001", HOY)
    assert not agrarios.ver(b)["filas"][0]["aviso"]
    b.decidir(x["id"], "aprobada", x["datos"])
    assert "cuenta otra vez" in agrarios.ver(b)["filas"][0]["aviso"]


# ------------------------------------------------------------ copias, juntar, entregar
def test_volver_a_una_copia_no_los_deshace(b):
    """El papel ya lo tiene quien vende: el hecho después de la copia sigue hecho, con su compra, y el anulado después, anulado."""
    hacer(b)
    copia = copias.hacer(b, "antes")
    agrarios.anular(b, "RA2026-00001", HOY)
    hacer(b)
    (b.carpeta / "Recibo RA2026-00002.pdf").unlink()  # y aunque se haya borrado su PDF, vuelve a estar
    copias.volver(b, copia)
    assert [(x["numserie"], bool(x["anulado"]), x["aviso"]) for x in agrarios.ver(b)["filas"]] == [("RA2026-00002", False, ""), ("RA2026-00001", True, "")]
    assert sorted((x["datos"]["numero_factura"], x["estado"]) for x in b.todas()) == [("RA2026-00001", "apartada"), ("RA2026-00002", "aprobada")]
    assert all(b.fichero(x["id"]).is_file() for x in b.todas()) and not [*b.nuevas()]


def test_si_otra_version_lo_dibuja_de_otra_manera(b, monkeypatch):
    """Su PDF se ha perdido y el que se hace ahora no es igual byte a byte: la compra se queda con el nuevo, y no sale como una factura por leer."""
    hacer(b)
    (x,) = b.todas()
    b.fichero(x["id"]).unlink()
    with b._db() as db:
        db.execute("DELETE FROM facturas")
    suyo = agrarios.documento
    monkeypatch.setattr(agrarios, "documento", lambda r: suyo(r) + b"\n% otra")
    assert agrarios.meter(b) == 1 and agrarios.meter(b) == 0
    (y,) = b.todas()
    assert y["id"] != x["id"] and b.fichero(y["id"]).is_file() and not [*b.nuevas()] and not agrarios.ver(b)["filas"][0]["aviso"]


def test_al_juntar_carpetas_pasan_los_de_todas(tmp_path):
    """La compra de cada uno pasa con las demás facturas; de dos con el mismo número, en la lista queda uno, y se dice."""
    x, y = abre(tmp_path / "x"), abre(tmp_path / "y")
    hacer(x)
    hacer(y, hoy=date(2026, 10, 1), lineas=[{"concepto": "Pepinos", "precio": "50"}])
    hacer(y, lineas=[{"concepto": "Coles", "precio": "70"}])
    informe = juntar.juntar(tmp_path / "junta", [x.carpeta, y.carpeta])
    j = Bandeja(tmp_path / "junta")
    assert [(f["numserie"], f["base"], f["aviso"]) for f in agrarios.ver(j)["filas"]] == [("RA2026-00002", 70, ""), ("RA2026-00001", 1000, "")]
    assert sorted(f["datos"]["iva"][0]["base"] for f in j.todas()) == [50, 70, 1000]
    assert [a for a in informe["avisos"] if "RA2026-00001 (de x y de y)" in a]
    assert hacer(j)["numserie"] == "RA2026-00003"


def test_van_en_la_entrega_de_los_datos(b, tmp_path):
    import zipfile

    hacer(b)
    conservar.entregar(b, tmp_path / "todo.zip")
    with zipfile.ZipFile(tmp_path / "todo.zip") as z:
        suyo = next(n for n in z.namelist() if n.endswith("recibos_campo.csv"))
        assert "RA2026-00001" in z.read(suyo).decode("utf-8-sig") and any(n.endswith("Recibo RA2026-00001.pdf") for n in z.namelist())


# ------------------------------------------------------------ la pantalla
def test_la_pantalla(b):
    p = Pantalla(b)
    try:
        d = p.pedir("GET", "/api/emitir")[1]["recibos"]
        assert not d["filas"] and not d["falta"] and [c["clave"] for c in d["clases"]] == [*agrarios.CLASES]
        recibo = {"vendedor": HUERTA, "clase": "agricola", "lugar": "En la finca", "lineas": TOMATES, "fecha": "2026-11-02", "entrega": "2026-11-02", "retencion": "2"}
        c, r = p.pedir("POST", "/api/emitir/recibo", {"recibo": recibo})
        assert c == 200 and r["hecha"] == "RA2026-00001" and r["recibos"]["filas"][0]["a_pagar"] == 1097.6
        assert r["recibos"]["vendedores"] == [HUERTA | {"clase": "agricola", "lugar": "En la finca", "retencion": 2}]
        assert p.pedir("POST", "/api/emitir/recibo", {"recibo": recibo | {"lugar": ""}})[0] == 409
        assert p.pedir("POST", "/api/emitir/recibo", {"recibo": "x"})[0] == 400
        c, r = p.pedir("POST", "/api/emitir/recibo-anular", {"numserie": "RA2026-00001"})
        assert c == 200 and r["recibos"]["filas"][0]["anulado"]
        assert p.pedir("POST", "/api/emitir/recibo-anular", {"numserie": "RA2026-00001"})[0] == 409
    finally:
        p.s.shutdown()
        p.s.server_close()


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node")
def test_la_pantalla_suma_como_el_servidor(b, tmp_path):
    """`cuentasRecibo` de la página, tal cual, con node: lo que se ve antes de hacerlo es lo que sale en el recibo."""
    from facturas import emitir as E

    web = Path(E.__file__).parent / "web"
    comun, pagina = (web / "comun.js").read_text(encoding="utf-8"), (web / "emitir.js").read_text(encoding="utf-8")
    casos, dichos = [], []
    for clase, pct, lineas in (("agricola", 2, [("1.250,5", "0,0825")]), ("ganadera", 1, [("3", "33,335"), ("", "0,05")]), ("pesca", 0, [("7,25", "9,99"), ("1", "0,01")]),
                               ("forestal", 2, [("0,333", "1.999,99")]), ("engorde", 1, [("12.000", "1,4567")])):
        lineas = [{"concepto": "Cosa", "cantidad": c, "precio": p} for c, p in lineas]
        r = agrarios.calcular(b, {"vendedor": HUERTA, "clase": clase, "lugar": "Aquí", "lineas": lineas, "retencion": pct, "fecha": "2026-11-02"}, HOY)
        casos.append([lineas, r["tipo"], pct])
        dichos.append([[l["importe"] for l in r["lineas"]], r["base"], r["compensacion"], r["total"], r["retencion"]["importe"], r["a_pagar"]])
    guion = tmp_path / "suma.js"
    guion.write_text("".join(re.search(rf"^function {f}\(.*?^}}\n", comun, re.M | re.S)[0] for f in ("redondo", "cantidad"))
                     + re.search(r"^const centimos = .*$", comun, re.M)[0] + "\n" + re.search(r"^function cuentasRecibo\(.*?^}\n", pagina, re.M | re.S)[0] + """
console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0, 'utf8')).map(c => { const r = cuentasRecibo(...c); return [r.importes, r.base, r.compensacion, r.total, r.retenido, r.pagar]; })));
""", encoding="utf-8")
    assert json.loads(subprocess.run(["node", str(guion)], input=json.dumps(casos), capture_output=True, text=True, check=True).stdout) == dichos
