import hashlib
import shutil

import pytest

from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.emitir import Emision
from facturas.juntar import NoSePuede, juntar

from test_pantalla import BUENA, meter

CSV = "Fecha;Concepto;Importe;Saldo\n05/02/2026;RECIBO EJEMPLO;-1.100,00;900\n06/02/2026;ON 31658-818;50,00;950\n"


def carpeta(tmp_path, nombre, nif="00000001R"):
    (tmp_path / nombre).mkdir()
    b = Bandeja(tmp_path / nombre)
    b.negocio = {"nombre": "Bar", "nif": nif}
    return b


def huella(c):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(c.rglob("*")) if f.is_file() and "paginas" not in f.parts}


def test_juntar_dos_trimestres(tmp_path):
    t1, t2 = carpeta(tmp_path, "1T"), carpeta(tmp_path, "2T")
    a = meter(t1, "comun")
    meter(t1, "uno", {**BUENA, "numero_factura": "F-1"})
    # el mismo documento en las dos; en la segunda lo ha aprobado una persona
    shutil.copy(t1.carpeta / "comun.pdf", t2.carpeta / "comun.pdf")
    (i, f), = t2.nuevas()
    t2.guardar(i, f, "texto", {"leido": BUENA, "contraste": None, "visto": False, "escaneo": False, "coste": 0})
    t2.decidir(i, "aprobada", BUENA)
    # otro documento distinto con el mismo nombre que uno de la primera
    (t2.carpeta / "uno.pdf").write_bytes(b"%PDF-1.4 otro documento")
    (i2, f2), = t2.nuevas()
    t2.guardar(i2, f2, "texto", {"leido": {**BUENA, "numero_factura": "F-2"}, "contraste": None, "visto": False, "escaneo": False, "coste": 0})
    for b in (t1, t2):  # el mismo extracto metido en las dos
        Banco(b).meter("e.csv", CSV.encode())
    m = next(x for x in Banco(t2).ver()["movimientos"] if x["importe"] < 0)
    Banco(t2).no_lleva(m["id"], "G24")
    t1.guardar_hoja(2026, {"version": 3, "ingresos": {"1": [{"fecha": "2026-01-31", "base": "100", "tipo": "10"}]}, "otros": {}, "tratos": {"B1": {"concepto": "G01"}},
                           "datos": {"epigrafe": "6732"}})
    t2.guardar_hoja(2026, {"version": 1, "ingresos": {"2": [{"fecha": "2026-04-30", "base": "200", "tipo": "10"}]}, "otros": {}, "tratos": {"B1": {"concepto": "G03"}},
                           "datos": {"epigrafe": ""}})
    t1.bienes = {"version": 1, "lista": [{"id": "x", "nombre": "Cafetera", "fecha": "2026-01-02", "valor": "900"}]}
    e = Emision(t2)
    e.ajustes = {"direccion": "Calle Inventada, 1", "productor": {"nombre": "Productor Inventado", "nif": "00000002W"}}
    e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 3, "tipo": 10}]})
    t1.otros_presentados = {2025: {"347": "2026-02-20"}, 2026: {"369 1T": "2026-04-28"}}
    t2.otros_presentados = {2026: {"369 2T": "2026-07-28", "369 1T": "2026-04-30"}}
    antes = [huella(t1.carpeta), huella(t2.carpeta)]

    r = juntar(tmp_path / "año", [t1.carpeta, t2.carpeta])
    n = Bandeja(tmp_path / "año")
    assert n.otros_presentados == {2025: {"347": "2026-02-20"}, 2026: {"369 1T": "2026-04-28", "369 2T": "2026-07-28"}}  # lo marcado en cada una
    assert [huella(t1.carpeta), huella(t2.carpeta)] == antes  # las de origen, sin tocar
    assert (r["facturas"], r["repetidas"], r["renombradas"], r["movimientos"]) == (3, 1, ["uno.pdf → uno (2).pdf"], 2)
    assert {x["fichero"]: x["estado"] for x in n.todas()}[f"comun.pdf"] == "aprobada"
    assert (n.carpeta / "uno (2).pdf").read_bytes() == b"%PDF-1.4 otro documento" and n.fichero(a).exists()
    assert [x["estado"] for x in Banco(n).ver()["movimientos"] if x["importe"] < 0] == ["no_lleva"]  # lo decidido en una se queda
    h = n.hoja(2026)
    assert sorted(h["ingresos"]) == ["1", "2"] and h["tratos"]["B1"]["concepto"] == "G01" and h["datos"]["epigrafe"] == "6732"
    assert any("tipo de gasto de B1" in x for x in r["avisos"])
    assert n.bienes["lista"][0]["nombre"] == "Cafetera"
    x = Emision(n)
    assert [f["numserie"] for f in x.todas()] == ["T" + str(__import__("datetime").date.today().year) + "-00001"] and x.comprobar_cadena() == []
    assert x.ajustes["instalacion"] == e.ajustes["instalacion"]


def test_lo_que_no_se_junta(tmp_path):
    t1, t2, otro = carpeta(tmp_path, "a"), carpeta(tmp_path, "b"), carpeta(tmp_path, "c", nif="00000002W")
    with pytest.raises(NoSePuede, match="negocios distintos"):
        juntar(tmp_path / "n", [t1.carpeta, otro.carpeta])
    with pytest.raises(NoSePuede, match="dos carpetas"):
        juntar(tmp_path / "n", [t1.carpeta])
    with pytest.raises(NoSePuede, match="no está vacía"):
        juntar(t2.carpeta.parent, [t1.carpeta, t2.carpeta])
    for b in (t1, t2):
        e = Emision(b)
        e.ajustes = {"direccion": "Calle Inventada, 1", "productor": {"nombre": "Productor Inventado", "nif": "00000002W"}}
        e.emitir({"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": 3, "tipo": 10}]})
    with pytest.raises(NoSePuede, match="cadena VERI"):
        juntar(tmp_path / "n", [t1.carpeta, t2.carpeta])
    assert not (tmp_path / "n").exists()


def test_lo_de_la_contabilidad_pasa_entero(tmp_path):
    """El reparto del resultado de una carpeta mezclado con el de otra no es el de ninguna; y la apertura pasaba sin los gastos e ingresos del año anterior, que son del mismo balance."""
    t1, t2 = carpeta(tmp_path, "a"), carpeta(tmp_path, "b")
    abre, antes = [{"cuenta": "572", "debe": "100", "haber": ""}, {"cuenta": "100", "debe": "", "haber": "100"}], [{"cuenta": "700", "debe": "", "haber": "50"}]
    reparto = {"filas": {"113": "50"}, "retencion": ""}
    t1.guardar_hoja(2026, t1.hoja(2026) | {"aplicacion": reparto, "version": 1})
    t2.guardar_hoja(2026, t2.hoja(2026) | {"aplicacion": {"filas": {"526": "50"}, "retencion": "9,50"}, "apertura": abre, "pyg_anterior": antes, "version": 1})
    avisos = juntar(tmp_path / "n", [t1.carpeta, t2.carpeta])["avisos"]
    hoja = Bandeja(tmp_path / "n").hoja(2026)
    assert hoja["aplicacion"] == reparto and (hoja["apertura"], hoja["pyg_anterior"]) == (abre, antes)
    assert "El reparto del resultado de 2026 no es igual en b: vale lo de la primera carpeta." in avisos
    # con una apertura en la primera, la segunda no le deja el año anterior de otro balance
    t1.guardar_hoja(2026, t1.hoja(2026) | {"apertura": [abre[0] | {"debe": "7"}, abre[1] | {"haber": "7"}], "version": 2})
    juntar(tmp_path / "m", [t1.carpeta, t2.carpeta])
    assert not Bandeja(tmp_path / "m").hoja(2026).get("pyg_anterior")


def test_la_del_libro_con_su_papel_y_la_leida_de_ese_papel_son_una(tmp_path):
    """En las dos carpetas está el mismo PDF: en una se enganchó a la que vino del libro y en la otra se leyó de él. Entraban las dos y su IVA se deducía dos veces."""
    from test_del_libro import ALMACEN, IVA, libro, recibida

    from facturas import del_libro
    from facturas.ejemplo import pdf

    traida, leida = carpeta(tmp_path, "del libro"), carpeta(tmp_path, "con papeles")
    crudo = pdf([(50, 700, 12, "Almacén de Cuento SL  NIF B00000018"), (50, 680, 12, "Factura A-101  Fecha 10/02/2026"), (50, 660, 12, "Base imponible 1.000,00  IVA 10% 100,00"),
                 (50, 640, 12, "TOTAL 1.100,00")])
    f = libro(tmp_path / "iva.xlsx", IVA, [recibida(1, "10/02/2026", "A-101", ALMACEN, 1000, 10, 100)])
    (x,) = del_libro.meter(traida, del_libro.leer(f)["filas"], "iva.xlsx")["traidas"]
    for b in (traida, leida):
        (b.carpeta / "almacen A-101.pdf").write_bytes(crudo)
    assert del_libro.enganchar(traida) == 1
    (i, g), = leida.nuevas()
    suya = {**BUENA, "emisor": "ALMACEN DE CUENTO", "nif_emisor": ALMACEN[0], "numero_factura": "A-101", "fecha": "2026-02-10", "total": 1100.0}
    leida.guardar(i, g, "", {"leido": suya, "visto": True, "coste": 0})
    leida.decidir(i, "aprobada", suya)
    for k, orden in enumerate(([traida, leida], [leida, traida])):
        r = juntar(tmp_path / f"año{k}", [b.carpeta for b in orden])
        n = Bandeja(tmp_path / f"año{k}")
        assert (r["facturas"], r["repetidas"]) == (1, 1) and [y["id"] for y in n.todas()] == [x] and n.fichero(x).exists() and not list(n.nuevas())


def test_la_del_libro_y_su_documento_son_una(tmp_path):
    """En una carpeta, lo que se trajo del libro de otro programa, con su trimestre presentado; en otra, las mismas leídas de su documento y lo decidido en el
    banco. Quedan una vez, con el documento, y lo que las nombraba las sigue nombrando."""
    from test_del_libro import ALMACEN, IVA, libro, recibida

    from facturas import del_libro

    traida, leida = carpeta(tmp_path, "del libro"), carpeta(tmp_path, "con papeles")
    f = libro(tmp_path / "iva.xlsx", IVA, [recibida(1, "10/02/2026", "A-101", ALMACEN, 1000, 10, 100), recibida(2, "11/02/2026", "A-102", ALMACEN, 50, 21, 10.5)])
    x, y = del_libro.meter(traida, del_libro.leer(f)["filas"], "iva.xlsx")["traidas"]
    traida.cierres = {2026: {1: {"facturas": [x, y], "303": {}, "130": {}, "externo": True}}}
    suya = {**BUENA, "emisor": "ALMACEN DE CUENTO", "nif_emisor": ALMACEN[0], "numero_factura": "A-101", "fecha": "2026-02-10", "total": 1100.0}
    i = meter(leida, "papel", suya)
    otra = meter(leida, "otra", {**suya, "numero_factura": "B-9", "fecha": "2026-03-01"})
    leida.decidir(i, "aprobada", suya)
    leida.decidir(otra, "aprobada", {**suya, "numero_factura": "B-9", "fecha": "2026-03-01"})
    Banco(leida).meter("e.csv", CSV.encode())
    m = next(x for x in Banco(leida).ver()["movimientos"] if x["importe"] < 0)
    assert Banco(leida).unir(m["id"], [i])
    Banco(leida).pagada_aparte(otra, True)

    for k, orden in enumerate(([traida, leida], [leida, traida])):
        r = juntar(tmp_path / f"año{k}", [b.carpeta for b in orden])
        n = Bandeja(tmp_path / f"año{k}")
        assert (r["facturas"], r["repetidas"]) == (3, 1) and not [a for a in r["avisos"] if "misma factura" in a]
        por = {f["datos"]["numero_factura"]: f for f in n.todas()}
        assert {k: f["id"] for k, f in por.items()} == {"A-101": x, "A-102": y, "B-9": otra} and por["A-101"]["estado"] == "aprobada"
        assert n.fichero(x).name == "papel.pdf" and n.fichero(x).exists() and "del_libro" not in por["A-101"] and por["A-102"]["del_libro"]
        assert n.cierres[2026][1]["facturas"] == [x, y] and not list(n.nuevas())
        (cargo,) = [c for c in Banco(n).ver()["movimientos"] if c["importe"] < 0]
        assert cargo["estado"] == "factura" and cargo["persona"] and list(cargo["facturas"]) == [x]
        assert Banco(n).ver()["facturas"][otra]["aparte"] and not Banco(n).ver()["facturas"][x]["aparte"]
