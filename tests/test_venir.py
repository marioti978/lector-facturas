"""Venir de otro programa (`venir`): los libros y lo que se presentó, todo de una vez. Los libros de estas pruebas los escribe este programa, en el formato
de Hacienda, desde los perfiles inventados de `tests/casos`: traídos a una carpeta vacía tienen que dar lo mismo."""
import http.client
import json
import shutil
import threading
from collections import Counter
from types import SimpleNamespace

import openpyxl
import pytest

from facturas import cuentas, libro_bienes, venir
from facturas.bandeja import Bandeja
from facturas.ejemplo import pdf
from medicion.azar.negocios import Visto, cifras, distintas
from medicion.casos import _modulo
from test_del_libro import ALMACEN, DE_GASTOS, DEL_IVA, GASTOS, IVA, libro
from test_presentados import J130, J303

DECLARA = {"nombre": "INVENTADO GARCIA, ANA", "telefono": "600000000", "contacto": "ANA", "cnae": "5630"}


@pytest.fixture(scope="module")
def hechos(tmp_path_factory):
    """(perfil, trimestres presentados) → (su carpeta, sus libros del año, los .txt de esos trimestres). Cada uno se monta una vez."""
    ya = {}

    def de(perfil, hasta=0):
        if (perfil, hasta) not in ya:
            c = tmp_path_factory.mktemp(perfil) / "carpeta"
            _modulo(perfil).crear(c)
            b = Bandeja(c)
            cuentas.guardar_terceros(b, b.terceros["version"], {}, DECLARA)
            txt = {f.name: f.read_bytes() for t in range(1, hasta + 1) for f in cuentas.ficheros(b, 2026, t)[1] if f.suffix == ".txt"}
            libros = {f.name: f.read_bytes() for f in cuentas.ficheros(b, 2026, 4)[1] if f.suffix == ".xlsx" and f.name.startswith("2026")}
            ya[perfil, hasta] = c, libros, txt
        return ya[perfil, hasta]
    return de


def vacia(tmp_path, de, con=("datos", "modulos", "ajustes")):
    """Una carpeta del mismo negocio sin nada dentro, con lo que una persona escribiría de cómo es."""
    (tmp_path / "nueva").mkdir()
    b, a = Bandeja(tmp_path / "nueva"), Bandeja(de)
    b.negocio = a.negocio
    for año in (2025, 2026):
        if con and (h := a.hoja(año)).get("version"):
            b.guardar_hoja(año, b.hoja(año) | {k: h[k] for k in con if k in h})
    return b


def deja(b, *ficheros):
    v = venir.Venida(b)
    for xs in ficheros:
        for n, crudo in xs.items():
            v.dejar(n, crudo)
    return v


def numeros(b):
    """Las cifras de todo el año, menos la contabilidad (los libros no la llevan)."""
    v = Visto(SimpleNamespace(b=b, año=2026))
    return {k: n for k, n in v.numeros().items() if not k.startswith("cuenta")}


def textos(xs, trozo):
    return [x["texto"] for x in xs if trozo in x["texto"]]


# --- ida y vuelta ---

@pytest.mark.parametrize("perfil", ["caja", "campo", "exento", "importa", "obra", "profesional", "recargo", "taller", "ue_verifactu"])
def test_sus_dos_libros_lo_dicen_todo(tmp_path, hechos, perfil):
    """El 303, el 130, el 390, el 347 y las retenciones del año salen iguales de los libros, también lo que tiene su propio régimen."""
    de, libros, _ = hechos(perfil)
    b = vacia(tmp_path, de)
    v = deja(b, libros)
    assert not v.ver()["error"] and all(x["que"] == "libro" and not x["mal"] for x in v.ver()["ficheros"])
    v.traer()
    assert distintas(numeros(Bandeja(de)), numeros(b), .02) == {}


def test_con_lo_presentado_sigue_por_donde_iba(tmp_path, hechos):
    """Tres trimestres presentados con el otro programa: quedan así, cuadran con sus libros, y el cuarto resta lo que se pagó."""
    from datetime import date

    from facturas.revision import vencidos

    de, libros, txt = hechos("profesional", 3)
    assert sorted(txt) == [f"2026_{t}T_{m}.txt" for t in (1, 2, 3) for m in (111, 115, 130, 303) if f"2026_{t}T_{m}.txt" in txt] and len(txt) >= 6
    b = vacia(tmp_path, de)
    v = deja(b, txt, libros)  # lo que se deja antes da igual
    antes = v.ver()
    assert [(x["t"], x["cuadre"]) for x in antes["trimestres"]] == [(1, venir.CUADRA), (2, venir.CUADRA), (3, venir.CUADRA), (4, "")]
    h = v.traer()
    assert [x[:10] for x in h["trimestres"]] == ["1T de 2026", "2T de 2026", "3T de 2026"] and {t: c["externo"] for t, c in b.cierres[2026].items()} == {1: True, 2: True, 3: True}
    assert not textos(h["queda"], "No sale igual") and not [x for x in vencidos(b, date(2026, 12, 23)) if x["año"] == 2026]
    assert distintas(numeros(Bandeja(de)), numeros(b), .02) == {}
    p = cuentas.preparar(b, 2026, 4)
    assert p["modelos"][3][1]["05"] == round(sum(max(0, b.cierres[2026][t]["130"]["07"]) for t in (1, 2, 3)), 2) > 0 and not p["por_corregir"]
    # las compras de esos trimestres son las que se presentaron
    assert sum(len(b.cierres[2026][t]["facturas"]) for t in (1, 2, 3)) == sum(x["datos"]["fecha"] < "2026-10" for x in b.todas())


def test_nada_se_guarda_hasta_que_se_dice(tmp_path, hechos):
    """Mirarlo dos veces da lo mismo, quitar un fichero lo deja como si no se hubiera dejado, y traerlo dos veces no repite nada."""
    de, libros, _ = hechos("profesional")
    b = vacia(tmp_path, de)
    v = deja(b, libros)
    uno = deja(b, dict([next(iter(libros.items()))])).ver()
    assert v.ver() == v.ver() and not b.todas() and not b.hoja(2026)["ingresos"]
    v.quitar(v.ficheros[1]["id"])
    assert v.ver() == uno | {"ficheros": v.ver()["ficheros"]} and v.ver()["ficheros"][0]["nombre"] == uno["ficheros"][0]["nombre"]
    v.quitar()
    assert v.ver()["ficheros"] == [] and not v.ver()["puede"]
    primera = deja(b, libros).traer()
    cuantas, sale = len(b.todas()), numeros(b)
    segunda = deja(b, libros).traer()
    assert primera["traidas"] == cuantas and segunda["traidas"] == 0 and segunda["ingresos"] == 0 and segunda["estaban"] == cuantas == len(b.todas()) and numeros(b) == sale


@pytest.mark.parametrize("perfil", ["importa", "obra", "profesional"])
def test_otra_vez_uno_solo_de_los_dos_libros(tmp_path, hechos, perfil):
    """El del IVA no dice lo retenido ni los aranceles, y el del IRPF, que el IVA lo puso quien compra: la segunda vez, con uno solo, una factura igual parecía otra; con la casilla se
    perdía lo que ya se sabía, y el documento de la aduana entraba dos veces."""
    de, libros, _ = hechos(perfil)
    b = vacia(tmp_path, de)
    deja(b, libros).traer()
    antes, cuantas = numeros(b), len(b.todas())
    for uno in libros.items():
        for sustituir in (False, True):
            h = deja(b, dict([uno])).traer(sustituir)
            assert not (h["distintas"] or h["otras"] or h["sobran"] or h["quitadas"] or h["traidas"] or h["cambiadas"]), (uno[0], h["contado"])
        assert len(b.todas()) == cuantas and distintas(antes, numeros(b), .005) == {}
    # y si al traerlo solo estaba el del IVA, el del IRPF dice lo que falta, y con la casilla se pone

    def suyo(b):
        return Counter(json.dumps(x["datos"], sort_keys=True) + str(x.get("isp")) for x in b.todas()), {t: [x["retencion"] for x in xs] for t, xs in b.hoja(2026)["ingresos"].items() if xs}
    (tmp_path / "otra").mkdir()
    entero, b = suyo(b), vacia(tmp_path / "otra", de)
    iva, irpf = (dict([x]) for x in sorted(libros.items()))
    deja(b, iva).traer()
    h = deja(b, irpf).traer()
    assert bool(h["distintas"] or h["otras"]) == h["cambiaria"] == (perfil != "obra")  # en la obra no se retiene, y lo que puso quien compra no es decir otra cosa
    assert not deja(b, irpf).traer(True)["distintas"] and suyo(b) == entero


def test_o_todo_o_nada(tmp_path, hechos, monkeypatch):
    """Si algo falla a medias, la carpeta queda como estaba, con lo que ya tenía escrito."""
    de, libros, txt = hechos("taller", 1)
    b = vacia(tmp_path, de)
    antes = {n: b.hoja(n) | {"version": 0} for n in (2025, 2026)}
    monkeypatch.setattr(libro_bienes, "traer", lambda *a: 1 / 0)
    v = deja(b, libros, txt)
    with pytest.raises(ZeroDivisionError):
        v.traer()
    assert not b.todas() and b.cierres == {} and {n: b.hoja(n) | {"version": 0} for n in antes} == antes and len(v.ficheros) == len(libros) + len(txt)
    monkeypatch.undo()
    v.traer()
    assert b.todas() and b.bienes["lista"] and b.cierres[2026][1]["externo"]


# --- cómo es el negocio ---

@pytest.mark.parametrize("perfil,quiere", [("profesional", {}), ("recargo", {"regimen_iva": "recargo"}), ("exento", {"regimen_iva": "exento"}), ("campo", {"regimen_iva": "agricola"}),
                                           ("caja", {"criterio_caja": "si"}), ("comunidad", {"forma": "atribucion"})])
def test_como_es_se_ve_en_los_ficheros(tmp_path, hechos, perfil, quiere):
    """Sin nada escrito en «Datos del año» se propone lo que dicen los propios ficheros, con su porqué; y se escribe al traerlo."""
    de, libros, _ = hechos(perfil)
    b = vacia(tmp_path, de, con=())
    v = deja(b, libros)
    como = v.ver()["como"]
    assert {k: x for k, x in como["datos"].items() if x} == quiere and bool(como["por"]) == bool(quiere) and como["años"][-1] == 2026
    v.traer()
    suyos, datos = Bandeja(de).hoja(2026)["datos"], b.hoja(2026)["datos"]
    assert {k: datos.get(k) or "" for k in venir.COMO} == {k: suyos.get(k) or "" for k in venir.COMO} and datos["epigrafe"].replace(".", "") == suyos["epigrafe"].replace(".", "")


def test_como_es_lo_cambia_la_persona_y_no_vale_cualquier_cosa(tmp_path, hechos):
    de, libros, _ = hechos("profesional")
    b = vacia(tmp_path, de, con=())
    v = deja(b, libros)
    v.decir_como("regimen_iva", "recargo")
    v.decir_como("forma", "sociedad")
    assert "recargo" in v.ver()["error"] and not v.ver()["puede"]
    with pytest.raises(ValueError):
        v.traer()
    with pytest.raises(ValueError):
        v.decir_como("regimen_iva", "inventado")
    v.decir_como("forma", "")
    v.decir_como("regimen_iva", "")
    v.decir_como("metodo_irpf", "normal")
    v.traer()
    assert b.hoja(2026)["datos"]["metodo_irpf"] == "normal"
    # lo ya escrito no se pregunta ni se cambia
    assert deja(b, libros).ver()["como"] is None


def test_por_el_131_se_sabe_que_va_por_modulos(tmp_path, hechos):
    """Y siguen de lo que se presentó, aunque aquí falten sus unidades: los libros no las llevan, y se pide que se escriban."""
    de, libros, txt = hechos("modulos_bar", 2)
    assert "2026_2T_131.txt" in txt  # en el primero aún no había empezado
    b = vacia(tmp_path, de, con=())
    v = deja(b, libros, txt)
    como = v.ver()["como"]
    assert (como["datos"]["metodo_irpf"], como["datos"]["regimen_iva"]) == ("modulos", "simplificado") and "131" in como["por"]
    h = v.traer()
    assert len(textos(h["queda"], "en «Módulos», la actividad y sus unidades")) == 1 and not textos(h["queda"], "No sale igual")
    # con ellas, sale lo mismo que en el otro
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"modulos": Bandeja(de).hoja(2026)["modulos"], "datos": Bandeja(de).hoja(2026)["datos"]})
    a, z = (cuentas.preparar(x, 2026, 4) for x in (Bandeja(de), b))
    for t in range(4):
        for i in (0, 1):
            assert distintas(cifras(a["modelos"][t][i]), cifras(z["modelos"][t][i]), .02) == {}


# --- lo que se dice de cada fichero ---

def test_que_es_cada_fichero(tmp_path, hechos):
    de, libros, _ = hechos("profesional")
    b = vacia(tmp_path, de)
    factura = pdf([(50, 700, 12, "Almacén de Cuento SL"), (50, 680, 12, "Factura A-1  TOTAL 176,00")])
    jus = pdf([(40, 780 - 14 * i, 9, x) for i, x in enumerate(J303.format(t=1, r="-50,00").splitlines())])
    v = deja(b, {"foto.jpg": b"\xff\xd8\xff\xe0 foto", "factura.pdf": factura, "303.pdf": jus, "roto.pdf": b"%PDF-1.4 nada", "carta.docx": b"PK\x03\x04 nada", "notas.txt": "hola".encode()})
    x = {y["nombre"]: y for y in v.ver()["ficheros"]}
    assert "Es una foto" in x["foto.jpg"]["mal"] and "Si es una factura, su sitio es la carpeta del negocio" in x["factura.pdf"]["mal"]
    assert x["303.pdf"]["que"] == "justificante" and x["303.pdf"]["texto"].startswith("Justificante del 303 del 1T de 2026: -50,00 €")
    assert all(x[n]["mal"] and x[n]["mal"].endswith(".") for n in ("roto.pdf", "carta.docx", "notas.txt"))
    # el mismo fichero dos veces es uno, aunque se llame de otra manera
    v.dejar("otra vez.pdf", jus)
    assert len(v.ver()["ficheros"]) == 6


def test_el_libro_que_no_dice_de_que_es(tmp_path, hechos):
    """Un libro sin nada que diga si es de ventas o de compras se pregunta, y con la respuesta se entiende."""
    b = vacia(tmp_path, hechos("profesional")[0])
    f = libro(tmp_path / "enero.xlsx", ["Fecha", "Número", "NIF", "Nombre", "Base", "Tipo", "Cuota", "Total"], [["10/01/2026", "A-1", *ALMACEN, 100, 21, 21, 121]], "Facturas")
    v = deja(b, {f.name: f.read_bytes()})
    (x,) = v.ver()["ficheros"]
    assert x["pregunta"] and "elígelo" in x["mal"] and not v.ver()["puede"]
    v.decir(x["id"], "gastos")
    (t,) = v.ver()["trimestres"]
    assert (t["compras"]["n"], t["compras"]["importe"], t["ingresos"]) == (1, 100, None)
    v.decir(x["id"], "ingresos")
    (t,) = v.ver()["trimestres"]
    assert (t["ingresos"]["n"], t["ingresos"]["importe"], t["compras"]) == (1, 100, None)


def test_avisa_de_lo_que_falta_o_no_es_suyo(tmp_path, hechos):
    """El libro de otro NIF, el del IVA sin el de gastos, y lo que no se dedujo sin que se sepa por qué."""
    de, libros, _ = hechos("profesional")
    b = vacia(tmp_path, de)
    (iva, irpf) = sorted(libros)  # …C… y …D…
    ajeno = iva.replace(b.negocio["nif"], "00000023T")
    avisos = deja(b, {ajeno: libros[iva]}).ver()["avisos"]
    assert textos(avisos, "lleva en su nombre el NIF 00000023T") and textos(avisos, "Has dejado el libro del IVA y no el de gastos")
    assert deja(b, libros).ver()["avisos"] == []
    # el de Tugesto da por no deducible todo: se deduce, y se dice cuánto
    v = deja(b, *({f.name: f.read_bytes()} for f in (libro(tmp_path / "iva-recibidas.xlsx", IVA, DEL_IVA), libro(tmp_path / "compras-gastos.xlsx", GASTOS, DE_GASTOS))))
    h = v.traer()
    (x,) = textos(h["queda"], "de IVA como no deducibles sin decir por qué")
    assert "El libro da 446,00 € de IVA" in x  # el de la mercancía, el alquiler y la obra; el del tique está en el gasto, y ese se sabe que no


def test_un_justificante_que_no_es_suyo_o_ya_estaba(tmp_path, hechos):
    b = vacia(tmp_path, hechos("profesional")[0])

    def jus(texto):
        return pdf([(40, 780 - 14 * i, 9, x) for i, x in enumerate(texto.splitlines())])
    v = deja(b, {"130.pdf": jus(J130.format(t=1, i="1.000,00", g="0,00", r="200,00").replace("00000001R", "00000023T"))})
    assert "00000023T" in v.ver()["error"] and not v.ver()["puede"]
    # un trimestre presentado con este programa no se cambia por un justificante
    b.cierres = {2026: {1: {"facturas": [], "303": {"71": 1}, "130": {"19": 1}}}}
    suyo = b.negocio["nif"]
    v = deja(b, {"130.pdf": jus(J130.format(t=1, i="1.000,00", g="0,00", r="200,00").replace("00000001R", suyo))})
    assert "ya está marcado como presentado en este programa" in v.ver()["error"]


# --- casos con su propia regla ---

def test_lo_que_llego_con_el_año_ya_presentado(tmp_path, hechos):
    """Los cuatro trimestres presentados y una factura de diciembre que el libro de gastos cuenta y el del IVA no: su gasto es del año y su IVA, del
    primero que quede abierto. Dada por incluida, el 390 no sería la suma de los 303 presentados."""
    de, _, _ = hechos("profesional", 4)
    c = tmp_path / "suya"
    shutil.copytree(de, c)
    a, txt = Bandeja(c), hechos("profesional", 4)[2]
    cuentas.presentar(a, 2026, 4)
    from test_pantalla import meter
    meter(a, "tarde", {"emisor": ALMACEN[1], "nif_emisor": ALMACEN[0], "numero_factura": "TARDE-1", "fecha": "2026-12-30", "iva": [{"tipo": 21, "base": 100, "cuota": 21}],
                       "recargo": 0, "retencion": 0, "total": 121})
    (x,) = [x for x in a.todas() if x["datos"]["numero_factura"] == "TARDE-1"]
    a.decidir(x["id"], "aprobada", x["datos"])
    h = a.hoja(2026)
    a.guardar_hoja(2026, h | {"tratos": h["tratos"] | {ALMACEN[0]: {"concepto": "G01", "iva": "", "gasto": "", "base": ""}}, "version": h["version"] + 1})
    libros = {f.name: f.read_bytes() for f in cuentas.ficheros(a, 2026, 4)[1] if f.suffix == ".xlsx" and f.name.startswith("2026")}
    b = vacia(tmp_path, c)
    deja(b, libros, txt).traer()
    (suya,) = [x["id"] for x in b.todas() if x["datos"]["numero_factura"] == "TARDE-1"]
    assert not any(suya in q["facturas"] for q in b.cierres[2026].values()) and b.hoja(2026)["tardias"] == {suya: "si"}
    assert distintas(numeros(a), numeros(b), .02) == {}
    p = cuentas.preparar(b, 2027, 1)
    assert p["modelos"][0][0]["29"] == 21 and cuentas.preparar(a, 2027, 1)["modelos"][0][0]["29"] == 21


def test_la_compra_a_quien_cobra_el_iva_de_su_pais(tmp_path, hechos):
    """Un hotel de Francia: en el libro de gastos va con todo lo pagado y en el del IVA no está. No es una compra en la UE que haya que declarar aquí."""
    b = vacia(tmp_path, hechos("profesional")[0])
    hotel = ("FR05987654321", "Hôtel Imaginaire SARL")
    dos = [libro(tmp_path / "iva-recibidas.xlsx", IVA, DEL_IVA), libro(tmp_path / "compras-gastos.xlsx", GASTOS, DE_GASTOS + [
        [9, 9, "15/02/2026", "15/02/2026", "", "H-1", 62900000, *hotel, 240, 240, 0, 0], [10, 10, "15/01/2026", "15/01/2026", "", "H-2", 62900000, *hotel, 120, 120, 0, 0]])]
    deja(b, *({f.name: f.read_bytes()} for f in dos)).traer()
    m303, m130 = cuentas.preparar(b, 2026, 1)["modelos"][0]
    assert not m303.get("10") and not m303.get("36") and {x["numero"]: x.get("ajeno") for x in cuentas.preparar(b, 2026, 1)["gastos"] if x["nombre"].startswith("Hôtel")} == {"H-1": True, "H-2": True}


# --- por la pantalla y por la terminal ---

@pytest.fixture
def pantalla(tmp_path, hechos):
    from facturas.pantalla import servidor

    b = vacia(tmp_path, hechos("profesional")[0])
    abiertos = []

    def abre(**k):
        s = servidor(b, puerto=0, **k)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        abiertos.append(s)

        def pide(metodo, ruta, cuerpo=None, **cab):
            c = http.client.HTTPConnection("127.0.0.1", s.server_address[1])
            c.request(metodo, ruta, cuerpo if isinstance(cuerpo, bytes) or cuerpo is None else json.dumps(cuerpo), {"X-Facturas": "1"} | cab)
            r = c.getresponse()
            texto = r.read()
            c.close()
            return r.status, json.loads(texto) if r.getheader("Content-Type", "").startswith("application/json") else texto
        return pide
    yield b, abre
    for s in abiertos:
        s.shutdown()
        s.server_close()


def test_por_la_pantalla(pantalla, hechos):
    b, abre = pantalla
    pide = abre()
    _, libros, _ = hechos("profesional")
    assert pide("GET", "/venir")[0] == 200 and pide("GET", "/api/venir")[1]["ficheros"] == []
    for n, crudo in libros.items():
        assert pide("POST", "/api/venir/fichero", crudo, **{"X-Nombre": n.replace("ñ", "%C3%B1")}) == (200, {"ok": True})
    codigo, r = pide("GET", "/api/venir")
    assert codigo == 200 and r["puede"] and [x["que"] for x in r["ficheros"]] == ["libro", "libro"] and not b.todas()
    assert pide("POST", "/api/venir/traer", {}, **{"X-Facturas": ""})[0] == 403 and not b.todas()
    codigo, r = pide("POST", "/api/venir/traer", {})
    assert codigo == 200 and r["hecho"]["traidas"] == len(b.todas()) > 0 and r["ficheros"] == [] and r["hecho"]["contado"]
    codigo, r = pide("POST", "/api/venir/deshacer", {})
    assert codigo == 200 and not b.todas() and len(r["ficheros"]) == 2 and not r["hecho"] and pide("POST", "/api/venir/deshacer", {})[0] == 409
    assert pide("POST", "/api/venir/inventado", {})[0] == 404


def test_quien_solo_consulta_no_trae_nada(pantalla, hechos):
    b, abre = pantalla
    pide = abre(solo_ver=True)
    n, crudo = next(iter(hechos("profesional")[1].items()))
    assert pide("POST", "/api/venir/fichero", crudo, **{"X-Nombre": n})[0] == 403 and pide("POST", "/api/venir/traer", {})[0] == 403 and pide("POST", "/api/venir/deshacer", {})[0] == 403


def test_por_la_terminal(tmp_path, hechos, monkeypatch, capsys):
    from facturas.__main__ import main

    de, libros, txt = hechos("profesional", 1)
    b = vacia(tmp_path, de)
    (d := tmp_path / "descargas").mkdir()
    for n, crudo in (libros | txt).items():
        (d / n).write_bytes(crudo)

    def lanza(*a):
        monkeypatch.setattr("sys.argv", ["facturas", *map(str, a)])
        main()
        return capsys.readouterr().out
    dice = lanza("venir", b.carpeta, *sorted(d.iterdir()), "--mirar")
    assert "No se ha traído nada" in dice and venir.CUADRA in dice and not b.todas()
    dice = lanza("venir", b.carpeta, *sorted(d.iterdir()))
    assert "Hecho, con una copia antes" in dice and b.todas() and b.cierres[2026][1]["externo"]
    # y solo lo presentado, con los mismos ficheros
    (otra := tmp_path / "otra").mkdir()
    o = Bandeja(otra)
    o.negocio = b.negocio
    lanza("presentados", otra, *(d / n for n in sorted(txt)))
    assert o.cierres[2026][1]["externo"] and Counter(o.cierres[2026][1]["303"]) == Counter(b.cierres[2026][1]["303"])


@pytest.mark.parametrize("personas, base, puestas", [(1, 3969, 3), (2, 3969, 0), (1, 4000, 0)])
def test_lo_retenido_en_las_nominas_sale_del_111(tmp_path, personas, base, puestas):
    """El libro de gastos de Tugesto no dice lo que se retuvo. Con una sola persona y las mismas nóminas, es lo del 111 que se presentó; con varias no se sabe de quién."""
    b = Bandeja(tmp_path / "nueva")
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    nominas = [dict.fromkeys(GASTOS, "") | {"Número registro": m, "Fecha contabilizado": f"28/{m:02d}/2026", "Fecha documento": f"28/{m:02d}/2026", "Cuenta": 64001001,
                                             "Nombre o razón social": f"Nómina. {m}", "Gasto computable": 1323, "Base": 1323, "Importe Retención": 0} for m in (1, 2, 3)]
    v = deja(b, {"2026_libro-registro-compras-gastos.xlsx": libro(tmp_path / "g.xlsx", GASTOS, [list(x.values()) for x in nominas]).read_bytes()})
    casillas = {"01": personas, "02": base, "03": 198.44, "28": 198.44, "30": 198.44}
    v.ficheros.append({"id": "111", "nombre": "111.pdf", "que": "justificante", "texto": "", "mal": "", "pregunta": False,
                       "j": {"modelo": "111", "año": 2026, "t": 1, "nif": "00000001R", "justificante": "", "casillas": casillas}})
    assert not textos(v.ver()["avisos"], "de sueldos")  # las tres están
    hecho = v.traer()
    assert hecho["retenido"] == puestas and any("3 nóminas" in x for x in hecho["contado"]) == bool(puestas)
    assert [x["retencion"] for x in b.hoja(2026)["otros"]["1"]] == (["66,15", "66,15", "66,14"] if puestas else [""] * 3)  # el céntimo que falta, en la última
    queda = textos(hecho["queda"], "Pon en cada nómina")
    assert len(queda) == 1 and ("lo que se le retuvo" in queda[0]) != bool(puestas)


def test_antes_de_traerlo_dice_lo_que_no_encaja_de_lo_presentado(tmp_path):
    """Un 111 con tres nóminas y ninguna en el libro, y un 303 que no recogió lo que el de antes dejó a compensar: se ve antes de guardar nada."""
    b = Bandeja(tmp_path / "nueva")
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    luz = dict.fromkeys(GASTOS, "") | {"Número registro": 1, "Fecha contabilizado": "05/04/2026", "Fecha documento": "05/04/2026", "Cuenta": 64201001, "Nombre o razón social": "Cuota de autónomo",
                                      "Gasto computable": 300, "Base": 300, "Importe Retención": 0}
    v = deja(b, {"2026_libro-registro-compras-gastos.xlsx": libro(tmp_path / "g.xlsx", GASTOS, [list(luz.values())]).read_bytes()})

    def presentado(modelo, t, **casillas):
        v.ficheros.append({"id": f"{modelo}{t}", "nombre": f"{modelo}-{t}.pdf", "que": "justificante", "texto": "", "mal": "", "pregunta": False,
                           "j": {"modelo": modelo, "año": 2026, "t": t, "nif": "00000001R", "justificante": "", "casillas": {k[1:]: x for k, x in casillas.items()}}})
    presentado("303", 1, _46=-500, _71=-500, _78=0, _87=0, _110=0)
    presentado("303", 2, _46=80, _71=80, _78=0, _87=0, _110=0)
    presentado("111", 2, _01=1, _02=4273.5, _03=213.69, _28=213.69, _30=213.69)
    avisos = v.ver()["avisos"]
    assert len(textos(avisos, "sin todo el IVA a compensar")) == len(textos(avisos, "declaró 4.273,50 € de sueldos y en los gastos de ese trimestre no hay ninguno")) == 1


def test_los_de_antes_del_que_trae_justificante_se_dicen(tmp_path, hechos):
    """Con el justificante del tercero solo, la página decía que los demás «quedan por presentar», y al traerlo daba por presentados también el primero y el segundo."""
    from test_repaso_datos import Pantalla
    from ventanas import ventanas

    c, libros, _ = hechos("profesional")
    tercero = {f.name: f.read_bytes() for f in cuentas.ficheros(Bandeja(c), 2026, 3)[1] if f.name.startswith("2026_3T_")}
    b = vacia(tmp_path, c)
    v = deja(b, libros, tercero)
    antes = v.ver()
    assert {x["t"]: x.get("con", 0) for x in antes["trimestres"]} == {1: 3, 2: 3, 3: 0, 4: 0}
    aviso, = [x for x in antes["avisos"] if "se dan por presentados también" in x["texto"]]
    assert aviso["gravedad"] == "ojo" and aviso["texto"].startswith("Con el 3T de 2026 se dan por presentados también el 1T y el 2T, que van antes. Deja también su justificante")
    p = Pantalla(b)
    try:
        for n, crudo in (libros | tercero).items():
            assert p.pedir("POST", "/api/venir/fichero", crudo, **{"X-Nombre": n.replace("ñ", "%C3%B1")})[0] == 200
        filas, avisos = ventanas(tmp_path, """
          const v = await ventana(url + '/venir');
          return [v.todos('#por-trimestres tbody tr').map(tr => v.dice(tr.lastElementChild)), v.dice('avisos-venir')];""", url=f"http://127.0.0.1:{p.s.server_port}")
    finally:
        p.s.shutdown()
        p.s.server_close()
    assert filas[:2] == ["Sin justificante: se da por presentado con el 3T"] * 2 and filas[3] == "Sin justificante"
    assert "Los trimestres sin justificante quedan por presentar" in avisos  # el cuarto, que va después
    v.traer()
    assert sorted(b.cierres[2026]) == [1, 2, 3]


def test_los_de_antes_de_empezar_no_se_dan_por_presentados(tmp_path, hechos):
    c, _, txt = hechos("profesional", 3)
    b = vacia(tmp_path, c)
    b.guardar_hoja(2026, (h := b.hoja(2026)) | {"datos": h["datos"] | {"inicio": "2026-07-01"}, "version": h["version"] + 1})
    v = deja(b, {n: x for n, x in txt.items() if "_3T_" in n})
    assert not [x for x in v.ver()["avisos"] if "también" in x["texto"]]
    v.traer()
    assert sorted(b.cierres[2026]) == [3]


def test_el_fichero_de_algo_que_aun_tiene_plazo(tmp_path, hechos, monkeypatch):
    """El .txt de una declaración es el mismo antes y después de presentarla: traído con el plazo abierto, daba por presentado lo que quizá solo estaba preparado."""
    de, _, txt = hechos("taller", 1)
    b = vacia(tmp_path, de)

    class Dia(venir.date):
        @classmethod
        def today(cls):
            return cls(2026, 4, 10)
    monkeypatch.setattr(venir, "date", Dia)
    v = deja(b, txt)
    (aviso,) = textos(v.ver()["avisos"], "aún hay plazo")
    assert "303 del 1T de 2026, hasta el 20/04/2026" in aviso and "déjalo solo si ya lo has presentado" in aviso
    monkeypatch.setattr(Dia, "today", classmethod(lambda cls: cls(2026, 4, 21)))
    assert not textos(v.ver()["avisos"], "aún hay plazo")


# --- el Excel de cada uno, y otra vez el mismo libro ---

VENTAS = ["Fecha", "Nº factura", "Cliente", "NIF", "Base imponible", "% IVA", "IVA", "IRPF"]
COMPRAS = ["Fecha", "Nº factura", "Proveedor", "NIF", "Base imponible", "% IVA", "IVA", "Concepto"]


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path / "nueva")
    b.negocio = {"nombre": "Lo mío", "nif": "00000001R"}
    return b


def excel(tmp_path, titulos, *filas, nombre="Hoja1"):
    f = tmp_path / "x.xlsx"
    w = openpyxl.Workbook()
    w.active.title = nombre
    for x in (titulos, *filas):
        w.active.append(x)
    w.save(f)
    return f.read_bytes()


def ventas(tmp_path, *filas):
    return excel(tmp_path, VENTAS, *([f"{dia}/2026", numero, "Talleres SL", "B00000018", base, 21, round(base * .21, 2), "15 %"] for dia, numero, base in filas))


def test_el_excel_de_cada_uno_da_sus_impuestos(b, tmp_path):
    """«% IVA» e «IVA», e «IRPF» en tanto por ciento: el 303 salía a cero y el 130, a más del doble. El IVA y lo retenido se ven antes, al lado de la base."""
    v = deja(b, {"ventas.xlsx": ventas(tmp_path, ("10/07", "F-1", 1500), ("31/08", "F-2", 3200.4))})
    (t,) = v.ver()["trimestres"]
    assert (t["ingresos"]["importe"], t["ingresos"]["iva"], t["ingresos"]["retenido"]) == (4700.4, 987.08, 705.06)
    v.traer()
    p = cuentas.preparar(b, 2026, 3)
    m303, m130 = p["modelos"][2]
    assert m303["27"] == m303["71"] == 987.08 and m130["06"] == 705.06 and not [x for _, x in p["avisos"] if "IVA no sale" in x or "retenido" in x]


def test_con_un_excel_propio_no_se_pide_el_del_irpf(b, tmp_path):
    """No lo hay: es quien lo lleva a mano. Lo que falta se dice como lo que es, una columna o el tipo de gasto de cada proveedor."""
    filas = [["12/01/2026", "A-1", "Almacén SL", "B00000026", 100, 21, 21, "Material"], ["31/01/2026", None, "Seguridad Social: cuota de autónomos", None, 300, 0, 0, "Autónomos"],
             ["01/02/2026", "Q-1", "Pedro Casero", "00000023T", 600, 21, 126, "Alquiler"], ["31/03/2026", None, "Cosas varias", None, 12, 0, 0, ""], ["mañana", "A-2", "Almacén SL", "B00000026", 7, 21, 1.47, "Material"]]
    v = deja(b, {"compras.xlsx": excel(tmp_path, COMPRAS, *filas)})
    antes = [x["texto"] for x in v.ver()["avisos"]]
    assert not any("IRPF" in x for x in antes) and any("ponlo en una columna («Retención»)" in x for x in antes)
    h = v.traer()
    assert [(x["concepto"], x["importe"]) for x in b.hoja(2026)["otros"]["1"]] == [("G45", "300,00")] and b.hoja(2026)["tratos"]["00000023T"]["concepto"] == "G12"
    # lo que no ha entrado, con su fecha y su importe y a dónde ir: con el fichero ya quitado, no quedaba rastro
    queda = {x["enlace"]: x["texto"] for x in h["queda"]}
    assert "fila 5 (31/03/2026, Cosas varias, 12,00 €)" in queda["/trimestre#2026/1/gastos"] and "no dice de qué es" in queda["/trimestre#2026/1/gastos"]
    assert "fila 6 (mañana, A-2, Almacén SL, 7,00 €)" in queda["/#anadir"] and "Di en «Tipo de gasto» de qué es lo que compras a Almacén SL" in queda["/trimestre#2026/1/tratos"]


def test_las_compras_sin_columna_del_nif_se_dicen(b, tmp_path):
    """Se traían los gastos sin factura de esa hoja, y de las compras con su número no se decía nada."""
    crudo = excel(tmp_path, ["Fecha", "Nº factura", "Proveedor", "Base imponible", "% IVA"], ["12/01/2026", "A-1", "Almacén SL", 100, 21], ["31/01/2026", None, "Cuota de autónomos", 300, 0])
    v = deja(b, {"compras.xlsx": crudo})
    dice = "Las compras de «compras.xlsx» con número de factura (1) no se"
    assert [x for x in textos(v.ver()["avisos"], dice) if "y el NIF" in x] and textos(v.traer()["queda"], dice)


def test_el_corregido_sustituye_al_que_se_llama_igual(b, tmp_path):
    """Quedaban los dos en la lista y valía el primero, sin decirlo. Los de dos carpetas que se llaman igual son dos."""
    v = deja(b, {"ventas.xlsx": ventas(tmp_path, ("10/04", "F-1", 9000), ("11/04", "F-2", 50))}, {"ventas.xlsx": ventas(tmp_path, ("10/04", "F-1", 900), ("11/04", "F-2", 50))})
    (x,) = v.ver()["ficheros"]
    assert x["en_lugar"] and v.ver()["trimestres"][0]["ingresos"]["importe"] == 950
    v.dejar("ventas.xlsx", ventas(tmp_path, ("10/01", "F-0", 10)))
    assert len(v.ver()["ficheros"]) == 2 and [x["ingresos"]["importe"] for x in v.ver()["trimestres"]] == [10, 950]
    # con otro nombre se quedan los dos, y se dice en qué no coinciden
    v.dejar("ventas 2.xlsx", ventas(tmp_path, ("10/04", "F-1", 90)))
    assert textos(v.ver()["avisos"], "Dos de los libros no dicen lo mismo") == [
        "Dos de los libros no dicen lo mismo de alguna factura, y se toma lo del que está antes en la lista: quita el que no valga. Talleres SL F-1: 900,00 € y 90,00 €."]

    def jus(t):
        return pdf([(40, 780 - 14 * i, 9, x) for i, x in enumerate(J303.format(t=t, r="-50,00").splitlines())])
    # el que no se entiende no quita a uno bueno, y el bueno sí ocupa su sitio
    v = deja(b, {"303.pdf": jus(1)}, {"303.pdf": b"%PDF-1.4 nada"}, {"303.pdf": jus(2)})
    assert [(x["texto"][:31], bool(x["en_lugar"])) for x in v.ver()["ficheros"]] == [("Justificante del 303 del 1T de ", False), ("Justificante del 303 del 2T de ", True)]


def test_la_segunda_vez_entra_lo_nuevo_y_se_deshace(b, tmp_path):
    """Un mes después, el mismo libro con más facturas. De lo que ya estaba y dice otra cosa, se dice cuál; con la casilla, vale lo del libro; y «Deshacerlo» lo deja como estaba."""
    deja(b, {"ventas.xlsx": ventas(tmp_path, ("10/10", "F-1", 900), ("11/10", "F-2", 50))}).traer()
    v = deja(b, {"ventas.xlsx": ventas(tmp_path, ("10/10", "F-1", 9000), ("11/10", "F-2", 50), ("04/11", "F-3", 650))})
    r = v.ver()
    (t,) = r["trimestres"]
    assert t["ingresos"]["estaban"] == 2 and t["ingresos"]["distintas"] == ["Talleres SL F-1: aquí 900,00 € y en el libro 9.000,00 €"] and r["escritos"]
    antes = b.hoja(2026)["ingresos"]["4"]
    h = v.traer()
    assert [x["base"] for x in b.hoja(2026)["ingresos"]["4"]] == ["900,00", "50,00", "650,00"] and h["ingresos"] == 1
    assert "1 venta que ya estaba escrita dice otra cosa en el libro, y se queda como está: Talleres SL F-1: aquí 900,00 € y en el libro 9.000,00 €." in h["contado"] and "vuelve a dejarlo y marca" in h["contado"][-1]
    v.deshacer()
    assert b.hoja(2026)["ingresos"]["4"] == antes and [x["nombre"] for x in v.ver()["ficheros"]] == ["ventas.xlsx"] and not v.ver()["hecho"]
    # lo escrito a mano que no está en el libro se quita, y se dice antes y después
    b.guardar_hoja(2026, b.hoja(2026) | {"ingresos": {"4": [*antes, antes[0] | {"numero": "G-1", "base": "33,00"}, antes[0] | {"numero": "", "fecha": "2026-10-12", "nombre": "", "base": "7,00"}]}})
    (t,) = v.ver(True)["trimestres"]
    assert t["ingresos"]["quitan"] == ["Talleres SL G-1, 33,00 €", "lo vendido del 12/10/2026, 7,00 €"] and not v.ver()["trimestres"][0]["ingresos"]["quitan"]
    h = v.traer(True)
    assert [x["base"] for x in b.hoja(2026)["ingresos"]["4"]] == ["9000,00", "50,00", "650,00"]
    assert "Se han quitado de lo que estaba escrito, porque no están en el libro: Talleres SL G-1, 33,00 €; lo vendido del 12/10/2026, 7,00 €." in h["contado"]
    v.dejar("otro.xlsx", ventas(tmp_path, ("12/12", "F-9", 1)))
    with pytest.raises(ValueError, match="No hay nada que deshacer"):
        v.deshacer()


def test_la_casilla_vale_tambien_para_las_compras(b, tmp_path):
    """Solo cambiaba las ventas: las compras de un libro mal escrito había que corregirlas una a una, y antes de pulsar solo ponía «Ya están en la carpeta»."""
    def compras(cuota):
        return {"compras.xlsx": excel(tmp_path, COMPRAS, ["12/04/2026", "A-1", "Almacén SL", "B00000026", 100, 21, cuota, "Material"], ["13/04/2026", "A-2", "Almacén SL", "B00000026", 200, 21, 42, "Material"])}
    deja(b, compras(2.1)).traer()
    v = deja(b, compras(21))
    (t,) = v.ver()["trimestres"]
    assert v.ver()["escritos"] and t["compras"]["estaban"] == 2 and t["compras"]["distintas"] == ["Almacén SL A-1: aquí 102,10 € y en el libro 121,00 €"]
    h = v.traer(True)
    assert "2 compras ya estaban en la carpeta; 1 lleva ahora lo que dice este libro." in h["contado"] and sorted(x["datos"]["total"] for x in b.todas()) == [121, 242]
    assert not deja(b, compras(21)).ver()["escritos"]  # ya no hay nada que cambiar


def test_las_ordenes_dicen_lo_mismo_que_la_pantalla(b, tmp_path, monkeypatch, capsys):
    """`ingresos` y `gastos` solo daban los números de las filas que no entendían; lo que ya estaba y dice otra cosa, nada."""
    from facturas.__main__ import main

    def lanza(*a):
        monkeypatch.setattr("sys.argv", ["facturas", *map(str, a)])
        main()
        return capsys.readouterr().out
    (tmp_path / "ventas.xlsx").write_bytes(ventas(tmp_path, ("10/04", "F-1", 900)))
    assert "2T 2026: 1 ingresos" in lanza("ingresos", b.carpeta, tmp_path / "ventas.xlsx")
    (tmp_path / "ventas.xlsx").write_bytes(ventas(tmp_path, ("10/04", "F-1", 9000), ("11/05", "F-2", 10), ("mañana", "F-3", 7)))
    dice = lanza("ingresos", b.carpeta, tmp_path / "ventas.xlsx")
    assert "2T 2026: 1 ingresos" in dice and "Talleres SL F-1: aquí 900,00 € y en el libro 9.000,00 €" in dice and "no se entiende, y no se trae: fila 4 (mañana/2026, F-3, Talleres SL, 7,00 €)" in dice
    (tmp_path / "gastos.xlsx").write_bytes(excel(tmp_path, COMPRAS, ["31/01/2026", None, "Cuota de autónomos", None, 300, 0, 0, ""], ["31/03/2026", None, "Cosas varias", None, 12, 0, 0, ""]))
    dice = lanza("gastos", b.carpeta, tmp_path / "gastos.xlsx")
    assert "1T 2026: 1 gastos sin factura" in dice and "no dice de qué es, y no se trae: fila 3 (31/03/2026, Cosas varias, 12,00 €)" in dice
    # y `venir`, el IVA y lo retenido, y lo que ya está
    dice = lanza("venir", b.carpeta, tmp_path / "ventas.xlsx", "--mirar")
    assert "2T 2026: 2 ventas (9.010,00 €, IVA 1.892,10 €, retenido 1.351,50 €), de las que ya están 2; dicen otra cosa: Talleres SL F-1: aquí 900,00 € y en el libro 9.000,00 €" in dice


def test_con_el_año_anterior_presentado_entero_no_falta_su_ultimo_130(b, tmp_path):
    """Decía «Falta el 130 del 4T de 2025: el siguiente resta 87,60 €», y el del 1T de 2026 no resta nada de 2025."""
    crudo = excel(tmp_path, VENTAS[:7], ["20/11/2025", "F-1", "Talleres SL", "B00000018", 1000, 21, 210], ["15/01/2026", "F-2", "Talleres SL", "B00000018", 1000, 21, 210])
    v = deja(b, {"ventas.xlsx": crudo})

    def presentado(año, t):
        v.ficheros.append({"id": f"{año}{t}", "nombre": f"303-{año}-{t}.pdf", "que": "justificante", "texto": "", "mal": "", "pregunta": False,
                           "j": {"modelo": "303", "año": año, "t": t, "nif": "00000001R", "justificante": "", "casillas": {"27": 210, "45": 0, "46": 210, "71": 210}}})
    presentado(2025, 4)
    assert not textos(v.traer()["queda"], "Falta el 130")
    # el del trimestre anterior del mismo año sí se resta
    presentado(2026, 1)
    assert textos(v.traer()["queda"], "Falta el 130 del 1T de 2026: el siguiente resta")


def test_lo_que_otro_marca_mientras_se_trae_no_se_pierde(tmp_path):
    """Los trimestres presentados se leían antes de esperar el turno: lo que alguien marcara entretanto en otra ventana desaparecía al guardarlos."""
    import threading

    from facturas.bandeja import Bandeja
    from facturas.venir import Venida

    b, otro = Bandeja(tmp_path), Bandeja(tmp_path)
    b.cierres = {2025: {q: {"facturas": ["tarde", "otra"], "externo": True, "303": {}, "130": {}} for q in (1, 2, 3, 4)}}
    hilo = threading.Thread(target=lambda: Venida(b)._sin_declarar([{"sin_declarar": True, "id": "tarde", "documento": "2025-12-30"}]))
    with otro.turno():
        hilo.start()
        hilo.join(0.3)
        assert hilo.is_alive()
        otro.cierres = otro.cierres | {2026: {1: {"facturas": [], "303": {"71": 5}, "130": {}}}}
    hilo.join(20)
    assert b.cierres[2026][1]["303"] == {"71": 5} and {tuple(c["facturas"]) for c in b.cierres[2025].values()} == {("otra",)} and b.hoja(2025)["tardias"] == {"tarde": "si"}
