"""Lo preparado para presentar se queda a la vista, con lo que sale en cada fichero, y se dice si las cuentas ya no son aquellas (`preparado`)."""
import json
import subprocess
import sys

import pytest

from facturas import copias, cuentas, preparado
from facturas.bandeja import Bandeja
from test_limites import apunta
from test_pantalla import b, pedir  # noqa: F401 (moldes)

QUIEN = {"nombre": "Ficticio Gómez, Pedro", "telefono": "600000000", "contacto": "Pedro"}


@pytest.fixture
def negocio(tmp_path):
    """Un autónomo con ventas en dos trimestres, un sueldo con retención y su nombre para Hacienda."""
    b = Bandeja(tmp_path / "b")
    b.negocio = {"nombre": "Bar Inventado", "nif": "00000006Y"}
    for mes in (8, 11):
        apunta(b, 2026, "ingresos", mes, base="1000", tipo="21")
    h = b.hoja(2026)
    h["otros"] = {"4": [{"fecha": "2026-11-30", "concepto": "G04", "nombre": "Nómina", "importe": "1.000,00", "nif": "00000002W", "retencion": "50,00"}]}
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"epigrafe": "673.2"}})
    cuentas.guardar_terceros(b, 0, {}, QUIEN)
    return b


def lo_de(b, t=4):  # noqa: F811
    return cuentas.ver(b, 2026, t)["preparado"]


def test_cada_modelo_con_lo_que_sale_y_su_fichero(negocio):
    cuentas.presentar(negocio, 2026, 3)  # el 390 pide que los trimestres de antes estén presentados
    assert lo_de(negocio) is None
    cuentas.ficheros(negocio, 2026, 4)
    x = lo_de(negocio)
    assert [(f.get("modelo", ""), f.get("sale") or f["que"], f["fichero"][:12]) for f in x["ficheros"]] == [
        ("", "resumen", "4T 2026.xlsx"), ("", "libro del IVA", "202600000006"), ("", "libro del IRPF", "202600000006"), ("303", "210,00 € a pagar", "2026_4T_303."),
        ("130", "nada que pagar", "2026_4T_130."), ("111", "50,00 € a pagar", "2026_4T_111."), ("390", "informativo: no se paga nada", "2026_0A_390.")]
    assert not x["viejo"] and x["faltan"] == [] and all(f["esta"] for f in x["ficheros"]) and x["ficheros"][3]["llano"] == "IVA del trimestre"


def test_si_cambia_algo_ya_no_vale_y_al_deshacerlo_si(negocio):
    """Se corregía el trimestre y los libros y «4T 2026.xlsx» de la carpeta seguían con lo de antes, sin que nada lo dijera."""
    b = negocio  # noqa: F811
    cuentas.ficheros(b, 2026, 3), cuentas.ficheros(b, 2026, 4)
    antes = b.hoja(2026)
    cambiada = json.loads(json.dumps(antes))
    cambiada["ingresos"]["4"][0]["base"] = "1500"
    b.guardar_hoja(2026, cambiada)
    assert lo_de(b)["viejo"] and not lo_de(b, 3)["viejo"]  # lo de noviembre no cambia lo de julio a septiembre
    b.guardar_hoja(2026, antes)
    assert not lo_de(b)["viejo"]
    cuentas.guardar_terceros(b, 1, {}, QUIEN | {"nombre": "Otro, Luis"})  # quién declara va en todos los ficheros
    assert lo_de(b)["viejo"] and lo_de(b, 3)["viejo"]
    cuentas.guardar_terceros(b, 2, {}, QUIEN)
    assert not lo_de(b)["presentado"]
    cuentas.presentar(b, 2026, 4)  # presentarlo no cambia lo que llevan
    assert not lo_de(b)["viejo"] and lo_de(b)["presentado"]
    # los libros se llaman igual todo el año: los de la carpeta son los del último que se preparó
    assert lo_de(b)["libros_de"] == 0 and lo_de(b, 3)["libros_de"] == 4


def test_ya_no_coincide_solo_si_cambian_los_ficheros(negocio, tmp_path):
    """Escribir el teléfono para el 347 daba por viejos el 303 y los libros, que no lo llevan, y un ordenador comprado en enero, el Excel del año anterior; y la matrícula de un vehículo,
    que va en el libro, no decía nada. Por cada cambio, lo que se dice tiene que ser lo que pasa al prepararlos otra vez."""
    import shutil

    import openpyxl

    from facturas import bienes

    persona = {"nombre": "Inventada, Rosa", "provincia": "17", "nace": "1990", "situacion": "3", "contrato": "1", "gastos": "60"}

    def uno(**k):
        return {c: "" for c in (*bienes.CAMPOS, "id")} | {"id": "m1", "nombre": "Mesas", "clase": "mobiliario", "fecha": "2026-08-01", "valor": "2000,00"} | k

    def llevan(carpeta):  # los Excel, sin su primera hoja, que es donde van los avisos
        sale = {}
        for f in (carpeta / "trimestres").iterdir():
            hojas = [[[c.value for c in fila] for fila in h.iter_rows()] for h in openpyxl.load_workbook(f).worksheets[f.name[:2] != "20":]] if f.suffix == ".xlsx" else f.read_bytes()
            for de in ("190",) if f.suffix == ".190" else ("",) if f.name.startswith("Año") else ("", "4T") if f.name.endswith("_390.txt") else ("4T",):
                sale[de, f.name] = hojas
        return sale

    def preparar(b):
        cuentas.ficheros(b, 2026, 4), cuentas.ficheros_anual(b, 2026), cuentas.fichero_informativa(b, 2026, "190")

    def quien(b, perceptores=None, **k):
        cuentas.guardar_terceros(b, b.terceros["version"], {}, QUIEN | k, perceptores=perceptores, año=2026)

    def dato(b, **k):
        h = b.hoja(2026)
        b.guardar_hoja(2026, h | {"datos": h["datos"] | k})
    quien(negocio, {"00000002W": persona})
    negocio.bienes = {"version": 1, "lista": [uno()]}
    preparar(negocio)
    antes, dichos = llevan(negocio.carpeta), {}
    for n, (cambio, hacer) in enumerate({
        "el teléfono": lambda b: quien(b, telefono="611111111"), "el nombre": lambda b: quien(b, nombre="Otro, Luis"), "quién representa": lambda b: quien(b, representante="Otro", nif_representante="00000001R"),
        "lo de una empleada": lambda b: quien(b, {"00000002W": persona | {"provincia": "08"}}), "un número de serie": lambda b: setattr(b, "bienes", {"version": 2, "lista": [uno(identificador="AB-1")]}),
        "un bien del año siguiente": lambda b: setattr(b, "bienes", {"version": 2, "lista": [uno(), uno(id="m2", nombre="Ordenador", fecha="2027-01-08")]}),
        "la cuenta de la devolución": lambda b: dato(b, devolucion="ES9121000418450200051332"), "algo que no se usa": lambda b: dato(b, capital="3.000,00"),
        "la renta": lambda b: b.guardar_hoja(2026, b.hoja(2026) | {"renta": {"comunidad": "09"}}), "el año siguiente": lambda b: apunta(b, 2027, "ingresos", 1, base="100", tipo="21"),
    }.items()):
        shutil.copytree(negocio.carpeta, c := tmp_path / f"c{n}", copy_function=shutil.copyfile)
        hacer(b := Bandeja(c))
        dice = {"4T": lo_de(b)["viejo"]} | {m: x["viejo"] for m, x in cuentas.ver_anual(b, 2026)["preparado"].items()}
        preparar(b)
        luego = llevan(c)
        cambian = {k[0] for k in antes.keys() | luego.keys() if antes.get(k) != luego.get(k)}
        assert dice == {k: k in cambian for k in ("4T", "", "190")}, cambio
        dichos[cambio] = cambian
    assert dichos["el teléfono"] == dichos["lo de una empleada"] == {"190"} and dichos["un número de serie"] == {"4T"} and dichos["un bien del año siguiente"] == set()


def test_sin_390_que_presentar_no_falta_nada(tmp_path):
    """En recargo o todo exento, «Lo preparado» del año decía en amarillo, como si faltara algo, que el 390 no se presenta."""
    from medicion.casos import _modulo

    for perfil in ("recargo", "exento", "prorrata"):
        _modulo(perfil).crear(tmp_path / perfil)
        b = Bandeja(tmp_path / perfil)  # noqa: F811
        cuentas.guardar_terceros(b, b.terceros["version"], {}, QUIEN)
        a, _ = cuentas.ficheros_anual(b, 2026)
        faltan = [f["llano"] for f in cuentas.ver_anual(b, 2026)["preparado"][""]["faltan"]]
        assert a["problemas_aeat"] and faltan == ([] if perfil != "prorrata" else [faltan[0]]) and all("CNAE" in x for x in faltan), perfil


def test_en_una_comunidad_de_bienes_el_130_de_cada_uno(tmp_path):
    """Ponía «Modelo 130 de 00000001R»: quién es, no su NIF."""
    from medicion.casos import _modulo

    _modulo("comunidad").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")  # noqa: F811
    cuentas.guardar_terceros(b, b.terceros["version"], {}, QUIEN)
    cuentas.ficheros(b, 2026, 1)
    assert {f["de"] for f in lo_de(b, 1)["ficheros"] if f.get("modelo") == "130"} >= {"Ana Mecánica Inventada", "Luis Tornillo Ficticio"}


def test_la_huella_es_la_misma_en_otro_arranque(negocio):
    """Lo que no tiene orden (un conjunto) sale cada vez de una manera: si entrara en ella, al abrir otro día lo preparado no valdría nunca."""
    cuentas.ficheros(negocio, 2026, 4), cuentas.ficheros_anual(negocio, 2026)
    codigo = ("import sys, json; from facturas.bandeja import Bandeja; from facturas import cuentas; b = Bandeja(sys.argv[1]); "
              "print(json.dumps([cuentas.ver(b, 2026, 4)['preparado']['viejo'], cuentas.ver_anual(b, 2026)['preparado']['']['viejo']]))")
    for semilla in ("1", "2"):
        r = subprocess.run([sys.executable, "-c", codigo, str(negocio.carpeta)], capture_output=True, text=True, env={**__import__("os").environ, "PYTHONHASHSEED": semilla},
                           cwd=cuentas.__file__.rsplit("/", 2)[0], check=True)
        assert json.loads(r.stdout) == [False, False]


def test_volver_a_una_copia_no_cambia_lo_que_hay_en_la_carpeta(negocio):
    b = negocio  # noqa: F811
    cuentas.ficheros(b, 2026, 4)
    copia = copias.hacer(b, "antes")
    apunta(b, 2026, "ingresos", 12, base="500", tipo="21")
    cuentas.ficheros(b, 2026, 4)
    assert not lo_de(b)["viejo"]
    copias.volver(b, copia)
    assert lo_de(b)["viejo"]  # los datos son los de antes, y los ficheros de la carpeta, los de después


def test_sin_los_ficheros_o_con_lo_guardado_roto_es_como_si_nada(negocio):
    b = negocio  # noqa: F811
    cuentas.ficheros(b, 2026, 4)
    (b.carpeta / "trimestres" / "2026_4T_130.txt").unlink()
    assert [f["fichero"] for f in lo_de(b)["ficheros"] if not f["esta"]] == ["2026_4T_130.txt"]
    for f in (b.carpeta / "trimestres").iterdir():
        f.unlink()
    assert lo_de(b) is None
    cuentas.ficheros(b, 2026, 4)
    for roto in ("{", "[]", '{"2026/4": 3}', '{"2026/4": {"cuando": "x"}}'):
        (b.datos / preparado.FICHERO).write_text(roto)
        assert lo_de(b) is None and cuentas.ver_anual(b, 2026)["preparado"] == {}
    cuentas.ficheros(b, 2026, 4)
    assert lo_de(b)


def test_lo_que_falta_se_queda_dicho_y_con_su_sitio(negocio, tmp_path):
    """El nombre para Hacienda se pedía por primera vez en un aviso que se iba, y mandaba a un apartado que en esa página no está."""
    b = negocio  # noqa: F811
    assert not cuentas.ver(b, 2026, 4)["falta_nombre"]
    for nombre in ("", "Pedro Ficticio", "Ficticio Gómez,"):  # sin nada, el del negocio; sin la coma no se sabe cuáles son los apellidos
        cuentas.guardar_terceros(b, b.terceros["version"], {}, QUIEN | {"nombre": nombre})
        assert cuentas.ver(b, 2026, 4)["falta_nombre"] and cuentas.ver_anual(b, 2026)["falta_nombre"], nombre
    cuentas.ficheros(b, 2026, 4)
    x = lo_de(b)
    assert not [f for f in x["ficheros"] if "modelo" in f] and [f["donde"] for f in x["faltan"]] == [{"enlace": "/anual#2026/quien", "texto": "Ir a «Quién declara»"}]
    assert "«Tu nombre para Hacienda»" in x["faltan"][0]["llano"]
    cuentas.guardar_terceros(b, b.terceros["version"], {}, QUIEN)
    assert lo_de(b)["viejo"] and lo_de(b)["faltan"] == []  # ya no falta: se vuelve a decir, si acaso, al prepararlo otra vez


def test_los_del_año_cada_uno_con_lo_suyo(negocio, pedir):  # noqa: F811
    b = negocio  # noqa: F811
    persona = {"nombre": "Inventada, Rosa", "provincia": "17", "nace": "1990", "situacion": "3", "contrato": "1", "gastos": "60"}
    cuentas.guardar_terceros(b, 1, {}, QUIEN, perceptores={"00000002W": persona}, año=2026)
    a, _ = cuentas.ficheros_anual(b, 2026)
    assert cuentas.fichero_informativa(b, 2026, "190")[1] == []
    x = cuentas.ver_anual(b, 2026)["preparado"]
    assert set(x) == {"", "190"} and [(f.get("modelo"), f.get("sale", f.get("que"))) for f in x[""]["ficheros"]] == [
        (None, "resumen"), ("390", "informativo: no se paga nada")]
    assert [(f["modelo"], f["sale"], f["fichero"]) for f in x["190"]["ficheros"]] == [("190", "1 declarado", "2026_190.190")]
    cuentas.guardar_terceros(b, 2, {}, QUIEN, perceptores={"00000002W": persona | {"provincia": "08"}}, año=2026)
    x = cuentas.ver_anual(b, 2026)["preparado"]
    assert x["190"]["viejo"]


def test_ya_presentado_no_pide_prepararlo_ni_presentarlo_otra_vez(tmp_path):
    """Con el trimestre marcado, lo de debajo del botón seguía diciendo «Vuelve y pulsa «Ya lo he presentado»» y, si algo cambiaba, que se preparase de nuevo."""
    from test_repaso_pantallas import _node

    caso = r"""
    const nuevo = () => { const n = { texto: '', hijos: [], matches: () => false, append: (...x) => n.hijos.push(...x), replaceChildren: (...x) => { n.hijos = x; }, get children() { return n.hijos; },
      set textContent(t) { n.texto = t; } }; return n; };
    const textos = n => typeof n === 'string' ? [n] : [n.texto, ...n.hijos.flatMap(textos)];
    const ctx = pagina(GUION, { setInterval() {}, addEventListener() {}, window: cosa(), navigator: cosa(), localStorage: cosa(), MutationObserver: class { observe() {} },
      document: { createElement: nuevo, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [], documentElement: cosa(), body: cosa() } }, true);
    const x = { cuando: '2027-01-12T11:13:00+01:00', carpeta: '/c', faltan: [], ficheros: [{ modelo: '303', fichero: 'f.txt', sale: '210,00 € a pagar', de: '', esta: true }] };
    const dice = mas => { const caja = nuevo(); ctx.pintarPreparado(caja, { ...x, ...mas }, false, ['Importa cada fichero']);
      return textos(caja).filter(t => /Ya no coincide|Qué hacer ahora|ya consta como presentado|^Modelo 303/.test(t)).map(t => t.replace(/^Algo.*/, 'ya consta')); };
    console.log(JSON.stringify([{}, { viejo: true }, { presentado: true }, { presentado: true, viejo: true }].map(dice)));
    """
    assert _node(tmp_path, "comun.js", caso) == [["Modelo 303", "Qué hacer ahora"], ["Ya no coincide", "Modelo 303"], ["Modelo 303"], ["ya consta", "Modelo 303"]]


def test_desde_la_pantalla(b, pedir, monkeypatch):  # noqa: F811
    codigo, r = pedir("POST", "/api/trimestre/ficheros", {"año": 2026, "t": 1})
    assert codigo == 200 and [f["fichero"] for f in r["preparado"]["ficheros"]] == r["ficheros"] and not r["preparado"]["viejo"]
    assert pedir("GET", "/api/trimestre/2026/1")[1]["preparado"] == r["preparado"]
    codigo, r = pedir("POST", "/api/anual/ficheros", {"año": 2026})
    assert codigo == 200 and r["preparado"][""]["ficheros"][0]["fichero"] == "Año 2026.xlsx"
    abiertas = []
    monkeypatch.setattr("facturas.carpetas.abrir", lambda c: abiertas.append(c))
    assert pedir("POST", "/api/carpeta/abrir", {"de": "trimestres"})[0] == pedir("POST", "/api/carpeta/abrir", {})[0] == 200
    assert abiertas == [b.carpeta / "trimestres", b.carpeta]
