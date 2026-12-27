"""Las compras del libro de otro programa (`del_libro`): lo que se entiende de cada formato, cómo se completan el libro del IVA y el de gastos, y cómo se
encuentra después cada factura con su documento. Todo inventado."""
import json

import openpyxl
import pytest

from facturas import del_libro
from facturas.bandeja import Bandeja
from facturas.cuentas import preparar
from facturas.ejemplo import pdf

# los títulos del libro del IVA y del de gastos de Tugesto
IVA = ["Orden", "Número registro", "Número asiento", "Tipo operación", "Fecha contabilizado", "Fecha documento", "Fecha guardado", "Fecha pago", "Nú FRA.", "NIF/CIF",
       "Nombre o razón social", "Base", "% IVA/IGIC", "Cuota", "Exento", "Importación", "Intracomunitarias", "ISP", "Motivo exento/importación", "Deducible", "No deducible",
       "% Retención", "Importe retención", "% Rec. eq", "Total Rec. eq", "Suplido"]
GASTOS = ["Orden", "Número registro", "Fecha contabilizado", "Fecha documento", "Fecha guardado", "Nú FRA.", "Cuenta", "NIF/CIF", "Nombre o razón social", "Gasto computable",
          "Base", "% IVA", "Importe IVA", "Recargo Equivalencia", "% Retención", "Importe Retención", "Importe total"]
ALMACEN, CASERO, OBRA, SEGURO, BAZAR = (("B00000018", "Almacén de Cuento SL"), ("00000023T", "Casero Ficticio Soler"), ("B12345674", "Subcontrata de Cuento SL"),
                                        ("A11111119", "Seguros Inventados SA"), ("B00000026", "Bazar Imaginario SL"))


def recibida(registro, dia, numero, quien, base, tipo, cuota, **k):
    x = {"Número registro": registro, "Fecha contabilizado": dia, "Fecha documento": dia, "Nú FRA.": numero, "NIF/CIF": quien[0], "Nombre o razón social": quien[1], "Base": base,
         "% IVA/IGIC": tipo, "Cuota": cuota, "Deducible": 0} | k
    return [x.get(c) for c in IVA]


def gasto(registro, dia, numero, quien, computable, base, tipo, cuota, cuenta=60000000, **k):
    x = {"Número registro": registro, "Fecha contabilizado": dia, "Fecha documento": dia, "Nú FRA.": numero, "Cuenta": cuenta, "NIF/CIF": quien[0], "Nombre o razón social": quien[1],
         "Gasto computable": computable, "Base": base, "% IVA": tipo, "Importe IVA": cuota} | k
    return [x.get(c) for c in GASTOS]


def libro(f, titulos, filas, nombre="Libro registro"):
    w = openpyxl.Workbook()
    for fila in ([nombre], titulos, *filas):
        w.active.append(fila)
    w.save(f)
    return f


DEL_IVA = [recibida(1, "10/01/2026", "A-1", ALMACEN, 100, 21, 21), recibida(1, "10/01/2026", "A-1", ALMACEN, 50, 10, 5), recibida(2, "12/01/2026", "S-1", SEGURO, 200, 0, 0, Exento=200),
           recibida(3, "15/01/2026", "O-1", OBRA, 1000, 0, 210, ISP=1000), recibida(4, "20/01/2026", "T-1", BAZAR, 10, 21, 2.1), recibida(5, "31/01/2026", "Q-1", CASERO, 1000, 21, 210)]
# de la factura de varios tipos, cada línea lleva lo de la factura entera; y lo que no se dedujo, con su IVA en la base
DE_GASTOS = [gasto(1, "10/01/2026", "A-1", ALMACEN, 150, 100, 21, 21), gasto(1, "10/01/2026", "A-1", ALMACEN, 150, 50, 10, 5), gasto(2, "12/01/2026", "S-1", SEGURO, 200, 200, 0, 0, 62500000),
             gasto(3, "15/01/2026", "O-1", OBRA, 1000, 1000, 0, 0, 60700000), gasto(4, "20/01/2026", "T-1", BAZAR, 12.1, 12.1, 0, 0, 62900000),
             gasto(5, "31/01/2026", "Q-1", CASERO, 1000, 1000, 21, 210, 62100000, **{"% Retención": 19, "Importe Retención": 190})]


@pytest.fixture
def dos(tmp_path):
    return [del_libro.leer(libro(tmp_path / f"{n}.xlsx", *x))["filas"] for n, x in (("iva", (IVA, DEL_IVA)), ("gastos", (GASTOS, DE_GASTOS)))]


@pytest.fixture
def b(tmp_path):
    (tmp_path / "bar").mkdir()
    b = Bandeja(tmp_path / "bar")
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    return b


def por_numero(filas):
    return {x["numero"]: x for x in filas}


def test_los_dos_libros_de_tugesto_se_completan(dos):
    """El del IVA dice los tipos y que hay inversión del sujeto pasivo; el de gastos, de qué es cada compra, lo retenido y lo que no se dedujo."""
    x = por_numero(del_libro.juntar(*dos))
    assert x["A-1"]["datos"] == {"emisor": ALMACEN[1], "nif_emisor": ALMACEN[0], "numero_factura": "A-1", "fecha": "2026-01-10", "recargo": 0, "retencion": 0, "total": 176,
                                 "iva": [{"tipo": 21, "base": 100, "cuota": 21}, {"tipo": 10, "base": 50, "cuota": 5}]}
    assert x["S-1"]["datos"]["iva"] == [{"tipo": 0, "base": 200, "cuota": 0}] and x["S-1"]["datos"]["total"] == 200
    # la factura llegó sin IVA: las 210 las puso quien compra
    assert x["O-1"]["isp"] and x["O-1"]["propio"] == 210 and x["O-1"]["datos"]["total"] == 1000 and x["O-1"]["datos"]["iva"] == [{"tipo": 0, "base": 1000, "cuota": 0}]
    assert x["Q-1"]["datos"]["retencion"] == 190 and x["Q-1"]["datos"]["total"] == 1020
    assert {n: del_libro.partes(y)[0] for n, y in x.items()} == {"A-1": {"iva": None, "gasto": 100}, "S-1": {"iva": None, "gasto": 100}, "O-1": {"iva": None, "gasto": 100},
                                                                 "T-1": {"iva": 0, "gasto": 100}, "Q-1": {"iva": None, "gasto": 100}}
    # en «Deducible» lleva siempre un cero: no se sabe si no se dedujo, y se cuenta cuánto es
    assert del_libro.partes(x["A-1"])[1] == 26 and del_libro.partes(x["T-1"])[1] == 0


def test_da_igual_que_libro_se_deje_antes(dos):
    """Con el de gastos delante se perdía que el IVA de una compra con inversión del sujeto pasivo lo pone quien compra: dejaba de declararse."""
    a, z = (por_numero(del_libro.juntar(*xs)) for xs in (dos, dos[::-1]))
    assert set(a) == set(z)
    for n in a:
        assert {k: v for k, v in a[n].items() if k != "fila"} == {k: v for k, v in z[n].items() if k != "fila"}, n


def test_entran_aprobadas_y_sin_repetirse(b, dos):
    filas = del_libro.juntar(*dos)
    m = del_libro.meter(b, filas, "recibidas.xlsx")
    assert len(m["traidas"]) == 5 and not m["estaban"] and {x["estado"] for x in b.todas()} == {"aprobada"}
    assert del_libro.poner_tratos(b, 2026, filas)["tipos"] == 5
    p = preparar(b, 2026, 1)
    # el 21 + 5 de la mercancía, el 210 del alquiler y el de la obra, que se declara y se deduce; el del tique, no, y es gasto
    m303, m130 = p["modelos"][0]
    (m115,) = [m for n, m, _ in p["retenciones"] if n.startswith("115")]
    assert m303["45"] == 446 and m303["13"] == 210 and m130["02"] == 150 + 200 + 1000 + 12.1 + 1000 and (m115["02"], m115["03"]) == (1000, 190)
    assert {(x["numero"], x["concepto"]) for x in p["gastos"]} == {("A-1", "G01"), ("S-1", "G20"), ("O-1", "G22"), ("T-1", "G22"), ("Q-1", "G12")}
    otra = del_libro.meter(b, del_libro.juntar(*dos), "recibidas.xlsx")
    assert otra["traidas"] == [] and otra["estaban"] == 5 and otra["distintas"] == [] and len(b.todas()) == 5


def test_su_documento_se_engancha_solo(b, dos):
    """El PDF que llega después no es otra factura: se pone con la que vino del libro, que conserva su sitio en lo presentado."""
    m = del_libro.meter(b, dos[0], "recibidas.xlsx")
    with b._db() as db:
        assert len(del_libro.sin_papel(db)) == 5
    renglones = [(50, 700, 12, "Almacén de Cuento SL  NIF B00000018"), (50, 680, 12, "Factura A-1  Fecha 10/01/2026"), (50, 660, 12, "Base 100,00 IVA 21% 21,00 Base 50,00 IVA 10% 5,00"),
                 (50, 640, 12, "TOTAL 176,00")]
    (b.carpeta / "enero.pdf").write_bytes(pdf(renglones))
    (b.carpeta / "otra cosa.pdf").write_bytes(pdf([(50, 700, 12, "Almacén de Cuento SL  NIF B00000018"), (50, 680, 12, "Factura A-2  Fecha 11/02/2026"), (50, 640, 12, "TOTAL 99,00")]))
    assert del_libro.enganchar(b) == 1
    (suya,) = [x for x in b.todas() if x["datos"]["numero_factura"] == "A-1"]
    assert suya["id"] in m["traidas"] and suya["estado"] == "aprobada" and suya["fichero"] == "enero.pdf" and len(b.todas()) == 5
    assert [f.name for _, f in b.nuevas()] == ["otra cosa.pdf"]  # la otra no estaba en el libro: sigue por leer
    with b._db() as db:
        assert len(del_libro.sin_papel(db)) == 4 and json.loads(db.execute("SELECT lectura FROM facturas WHERE id = ?", (suya["id"],)).fetchone()[0])["papel"]


def test_si_su_documento_dice_otro_total_se_dice(b, tmp_path):
    """Una coma mal puesta en el libro (12.101,00 por 1.210,10): al enganchar el papel es el único momento en que se puede ver, y salía «Las cuentas cuadran» a su lado."""
    f = libro(tmp_path / "iva.xlsx", IVA, [recibida(1, "10/02/2026", "A-1044", ALMACEN, 12101, 21, 2541.21), recibida(2, "11/02/2026", "A-1045", ALMACEN, 100, 21, 21)])
    del_libro.meter(b, del_libro.leer(f)["filas"], "iva.xlsx")
    for n, base, cuota, total in (("A-1044", "1.210,10", "254,12", "1.464,22"), ("A-1045", "100,00", "21,00", "121,00")):
        (b.carpeta / f"{n}.pdf").write_bytes(pdf([(50, 700, 12, "Almacén de Cuento SL  NIF B00000018"), (50, 680, 12, f"Factura {n}  Fecha {10 if n[-1] == '4' else 11}/02/2026"),
                                                  (50, 660, 12, f"Base imponible {base}  IVA 21% {cuota}"), (50, 640, 12, f"TOTAL {total}")]))
    assert del_libro.enganchar(b) == 2
    por = {x["datos"]["numero_factura"]: x for x in b.todas()}
    assert por["A-1044"].get("no_cuadra") and "no_cuadra" not in por["A-1045"] and {x["estado"] for x in por.values()} == {"aprobada"}
    (aviso,) = [x for g, x in preparar(b, 2026, 1)["avisos"] if "no dice el mismo total que el libro" in x and g == "revisa"]
    assert "(1): Almacén de Cuento SL A-1044." in aviso
    assert b.segun_el_papel(por["A-1044"]["id"], por["A-1044"]["datos"]) == ["el total de 14.642,21 € no está escrito en la factura: parece que pone 1.464,22 €"]
    # al aprobarla con lo que dice el papel, se acabó
    b.decidir(por["A-1044"]["id"], "aprobada", por["A-1044"]["datos"] | {"iva": [{"tipo": 21, "base": 1210.1, "cuota": 254.12}], "total": 1464.22})
    assert not any(x.get("no_cuadra") for x in b.todas()) and preparar(b, 2026, 1)["modelos"][0][0]["29"] == 275.12


def test_lo_que_ya_estaba_se_confirma_o_se_dice(b, dos):
    """Lo leído que esperaba a una persona y dice lo mismo que el libro queda aprobado; lo que dice otra cosa se cuenta, y no cambia."""
    from test_pantalla import meter

    x = {n: y["datos"] for n, y in por_numero(dos[0]).items()}
    esperaba = meter(b, "alquiler", x["Q-1"], contraste=x["Q-1"] | {"total": 1}, escaneo=True)
    distinta = meter(b, "almacen", x["A-1"] | {"iva": [{"tipo": 21, "base": 100, "cuota": 21}], "total": 121})
    antes = {y["id"]: y["estado"] for y in b.todas()}
    m = del_libro.meter(b, dos[0], "recibidas.xlsx")
    ahora = {y["id"]: (y["estado"], y["datos"]["total"]) for y in b.todas()}
    assert antes[esperaba] == "revisar" and ahora[esperaba] == ("aprobada", 1210) and m["confirmadas"] == [esperaba]
    assert ahora[distinta][1] == 121 and m["estaban"] == 2 and len(m["traidas"]) == 3
    assert m["distintas"] == ["Almacén de Cuento SL A-1: aquí 121,00 € y en el libro 176,00 €"]


def test_dos_veces_y_lo_que_no_se_entiende(tmp_path):
    """La misma factura con dos números de registro entra una vez y se dice; cada tipo de IVA con el suyo no es repetirla."""
    f = libro(tmp_path / "iva.xlsx", IVA, [recibida(1, "10/01/2026", "A-1", ALMACEN, 100, 21, 21), recibida(7, "26/02/2026", "A-1", ALMACEN, 100, 21, 21, **{"Fecha documento": "10/01/2026"}),
                                           recibida(8, "11/01/2026", "A-2", ALMACEN, 100, 21, 21), recibida(9, "11/01/2026", "A-2", ALMACEN, 50, 10, 5),
                                           recibida(10, "", "A-3", ALMACEN, "cien", 21, 21), recibida(11, "12/01/2026", "G-1", ALMACEN, 80, 0, 0, **{"Importación": 80})])
    leido = del_libro.leer(f)
    assert leido["dos_veces"] == ["Almacén de Cuento SL A-1"] and leido["malas"] == [7] and leido["aduana"] == ["Almacén de Cuento SL G-1"]
    assert {n: x["datos"]["total"] for n, x in por_numero(leido["filas"]).items()} == {"A-1": 121, "A-2": 176}


def test_en_que_libro_esta_dice_que_es():
    """Un bien de inversión está en el del IVA y no en el de gastos; el hotel de otro país, al revés; y lo que se deduce y no está en el del IVA llegó tarde."""
    def fila(numero, en, nif="B00000018", soportado=21, deducible=21, registro="2026-05-02", **k):
        return {"nif": nif, "numero": numero, "documento": "2026-04-30", "registro": registro, "datos": {"emisor": "X"}, "en": set(en), "soportado": soportado, "deducible": deducible,
                "inversion": False, "ajeno": False, "no_pagada": False, "dua": False} | k
    filas = [fila("corriente", {"iva", "gastos"}), fila("bien", {"iva"}), fila("de otro trimestre", {"iva"}, registro="2026-07-02"), fila("impagada", {"iva"}, no_pagada=True),
             fila("hotel", {"gastos"}, "FR05987654321", 0, 0), fila("tarde", {"gastos"}), fila("no se deduce", {"gastos"}, deducible=0),
             fila("dua de género", {"iva"}, "", 21, 21, dua=True), fila("dua de un bien", {"iva"}, "", 21, 17, dua=True), fila("dua nombrado", {"iva"}, "", 21, 17, dua=True)]
    nombrada = [("X", "DUANOMBRADO", "2026-04-30")]
    sale = {x["numero"]: {k for k in ("inversion", "ajeno", "sin_declarar") if x[k]} for x in del_libro.por_donde_estan(filas, nombrada, {("iva", 2026, 2), ("gastos", 2026, 2)})}
    assert sale == {"corriente": set(), "bien": {"inversion"}, "de otro trimestre": set(), "impagada": set(), "hotel": {"ajeno"}, "tarde": {"sin_declarar"}, "no se deduce": set(),
                    "dua de género": set(), "dua de un bien": {"inversion"}, "dua nombrado": set()}
    # de un trimestre del que un libro no trae nada no se sabe
    assert not any(x["inversion"] for x in del_libro.por_donde_estan(filas[1:2])) and not any(x["ajeno"] for x in del_libro.por_donde_estan(filas[4:5]))


def test_la_parte_de_un_proveedor_con_facturas_de_poco_es_la_redonda():
    """Con prorrata del 50 %, de dos facturas de menos de 3 € de IVA que se deducen a medias sale un 50,8 % y un 50,5 %: es un 50, no un 51."""
    def una(cuota, deducible, base):
        x = {"bases": base, "soportado": cuota, "deducible": deducible, "gasto": None, "seguro": True, "datos": {"recargo": 0}}
        return del_libro._sin_la_prorrata(x, 50, False)[0]

    chicas = [una(1.77, .45, 8.43), una(2.1, .53, 10)]
    assert del_libro._parte_de_siempre(chicas, "iva") == (50, [])
    # con un importe que ya lo distingue, lo que dice el libro
    assert del_libro._parte_de_siempre([una(210, 53.55, 1000)], "iva") == (51, [])
    assert del_libro._parte_de_siempre([una(210, 34.97, 1000)], "iva")[0] == 33.3


# --- el Excel de cada uno, y otra vez el mismo libro ---

PROPIO = ["Fecha", "Nº factura", "Proveedor", "NIF", "Base imponible", "% IVA", "Cuota IVA", "Retención"]


def propio(*filas):
    return del_libro.leer([("Compras", [PROPIO, *([dia, numero, quien[1], quien[0], base, tipo, cuota, ret] for dia, numero, quien, base, tipo, cuota, ret in filas)])])


def test_la_misma_linea_dos_veces_es_una():
    """Una compra con su fila repetida al final del Excel se sumaba dentro de la misma factura: el doble de base y de IVA, sin avisar."""
    una = ("12/04/2026", "A-1044", ALMACEN, 1210.1, 21, 254.12, 0)
    leido = propio(una, ("13/04/2026", "M-1", BAZAR, 80, 10, 8, 0), una, ("13/04/2026", "M-1", BAZAR, 80, 21, 16.8, 0))
    assert {x["numero"]: x["total"] for x in leido["filas"]} == {"A-1044": 1464.22, "M-1": 184.8} and leido["dos_veces"] == ["Almacén de Cuento SL A-1044"]
    # la mitad a una cuenta y la mitad a otra, o de dos cosas del mismo precio: son dos
    fila = ["12/04/2026", "A-1", ALMACEN[1], ALMACEN[0], 100, 21, 21, 0]
    for titulo, unas, otras in (("Cuenta", 60000000, 62800000), ("Concepto", "Harina", "Aceite"), ("Categoría", "Material", "Limpieza")):
        leido = del_libro.leer([("Compras", [[*PROPIO, titulo], [*fila, unas], [*fila, otras]])])
        assert [x["total"] for x in leido["filas"]] == [242] and not leido["dos_veces"], titulo


def test_la_cuota_que_el_libro_no_trae_se_calcula():
    leido = propio(("12/04/2026", "A-1", ALMACEN, 100, 21, None, 0), ("13/04/2026", "Q-1", CASERO, 600, 21, None, "19 %"))
    assert [(x["datos"]["iva"][0]["cuota"], x["datos"]["retencion"], x["total"]) for x in leido["filas"]] == [(21, 0, 121), (126, 114, 612)]


def test_la_hoja_de_los_bienes_de_hacienda_no_dice_su_cuota():
    """Dice la parte que se dedujo el año en que se compraron: calcularle el IVA lo deducía otra vez."""
    titulos = ["Fecha Expedición", "Número", "NIF", "Nombre", "Base Imponible", "Tipo de IVA", "Cuota Deducible"]
    x, = del_libro.leer([("BIENES-INVERSIÓN", [titulos, ["2025-03-01", "EQ-1", *ALMACEN, 5000, 21, 420]])])["filas"]
    assert x["soportado"] == 0 and x["datos"]["iva"] == [{"tipo": 21, "base": 5000, "cuota": 0}]


def test_lo_que_vino_de_un_libro_se_puede_cambiar_por_lo_de_otro(b):
    """La casilla «Cambiar…» solo valía para las ventas: las compras mal leídas había que corregirlas una a una. Lo que ha tocado una persona no se pisa."""
    from test_pantalla import meter

    def filas(cuota=21):
        return propio(("12/04/2026", "A-1", ALMACEN, 100, 21, cuota, 0), ("13/04/2026", "A-2", ALMACEN, 200, 21, 2 * cuota, 0), ("14/04/2026", "A-3", ALMACEN, 300, 21, 3 * cuota, 0),
                      ("15/04/2026", "A-4", ALMACEN, 400, 21, 4 * cuota, 0), ("16/04/2026", "A-5", BAZAR, 500, 21, 5 * cuota, 0))["filas"]
    leida = meter(b, "de su pdf", filas()[4]["datos"] | {"total": 1})
    b.decidir(leida, "aprobada", filas()[4]["datos"] | {"total": 1})
    antes = del_libro.meter(b, filas(10), "malo.xlsx")
    por = {x["datos"]["numero_factura"]: x for x in b.todas()}
    assert len(antes["traidas"]) == 4 and antes["estaban"] == 1
    b.decidir(por["A-1"]["id"], "aprobada", por["A-1"]["datos"] | {"total": 7})  # la corrige una persona
    b.decidir(por["A-2"]["id"], "aprobada", por["A-2"]["datos"])  # la mira y la da por buena
    b.decidir(por["A-3"]["id"], "apartada")  # no es del negocio
    m = del_libro.meter(b, filas(), "bueno.xlsx")
    assert not m["traidas"] and not m["cambiadas"] and m["apartadas"] == 1 and m["cambiables"] == 1 and "Almacén de Cuento SL A-4: aquí 440,00 € y en el libro 484,00 €" in m["distintas"]
    m = del_libro.meter(b, filas(), "bueno.xlsx", sustituir=True)
    assert m["cambiadas"] == [por["A-4"]["id"]] and sorted(m["distintas"]) == [
        "Almacén de Cuento SL A-1: aquí 7,00 € y en el libro 121,00 € (la has revisado tú)", "Almacén de Cuento SL A-2: aquí 220,00 € y en el libro 242,00 € (la has revisado tú)",
        "Bazar Imaginario SL A-5: aquí 1,00 € y en el libro 605,00 € (sale de su documento)"]
    ahora = {x["datos"]["numero_factura"]: x for x in b.todas()}
    assert {n: (x["estado"], x["datos"]["total"]) for n, x in ahora.items()} == {"A-1": ("aprobada", 7), "A-2": ("aprobada", 220), "A-3": ("apartada", 330), "A-4": ("aprobada", 484), "A-5": ("aprobada", 1)}
    assert ahora["A-4"]["id"] == por["A-4"]["id"] and del_libro.hoja(b, ahora["A-4"]["id"])["de"] == "bueno.xlsx"
    assert not del_libro.meter(b, filas(), "bueno.xlsx", sustituir=True)["cambiadas"]  # ya está


def test_lo_presentado_aqui_no_cambia_y_al_libro_se_le_puede_corregir_un_nif(b):
    mal, bien = (propio(("12/04/2026", "A-1", (nif, ALMACEN[1]), 100, 21, 21, 0), ("13/04/2026", "A-2", BAZAR, base, 21, base * .21, 0))["filas"] for nif, base in (("B00000019", 100), (ALMACEN[0], 200)))
    del_libro.meter(b, mal, "malo.xlsx")
    ids = {x["datos"]["numero_factura"]: x["id"] for x in b.todas()}
    b.cierres = {2026: {2: {"facturas": [ids["A-2"]], "303": {}, "130": {}}}}
    m = del_libro.meter(b, bien, "bueno.xlsx")
    assert not m["traidas"] and sorted(m["distintas"]) == ["Almacén de Cuento SL A-1: aquí con el NIF B00000019 y en el libro B00000018", "Bazar Imaginario SL A-2: aquí 121,00 € y en el libro 242,00 €"]
    m = del_libro.meter(b, bien, "bueno.xlsx", sustituir=True)
    assert m["cambiadas"] == [ids["A-1"]] and m["distintas"] == ["Bazar Imaginario SL A-2: aquí 121,00 € y en el libro 242,00 € (ya va en un trimestre presentado)"]
    assert len(b.todas()) == 2 and next(x for x in b.todas() if x["id"] == ids["A-1"])["datos"]["nif_emisor"] == ALMACEN[0]


def test_lo_que_vino_de_un_libro_antes_de_apuntar_su_huella(b):
    """Las de una versión anterior no la llevan: valen si sus datos son los que traía el libro."""
    del_libro.meter(b, propio(("12/04/2026", "A-1", ALMACEN, 100, 21, 10, 0), ("13/04/2026", "A-2", BAZAR, 100, 21, 10, 0))["filas"], "malo.xlsx")
    with b._db() as db:
        for r in db.execute("SELECT id, lectura, datos FROM facturas").fetchall():
            l = json.loads(r["lectura"])
            del l["libro"]["huella"]
            d = json.loads(r["datos"]) | ({"total": 9} if json.loads(r["datos"])["numero_factura"] == "A-2" else {})
            db.execute("UPDATE facturas SET lectura = ?, datos = ? WHERE id = ?", (json.dumps(l), json.dumps(d), r["id"]))
    m = del_libro.meter(b, propio(("12/04/2026", "A-1", ALMACEN, 100, 21, 21, 0), ("13/04/2026", "A-2", BAZAR, 100, 21, 21, 0))["filas"], "bueno.xlsx", sustituir=True)
    assert len(m["cambiadas"]) == 1 and sorted(x["datos"]["total"] for x in b.todas()) == [9, 121]


def test_al_cambiarla_se_vuelve_a_mirar_su_documento(b):
    """Una errata del libro que se vio al llegar el PDF: el libro corregido la arregla, y deja de avisar."""
    del_libro.meter(b, propio(("10/02/2026", "A-1044", ALMACEN, 12101, 21, 2541.21, 0))["filas"], "malo.xlsx")
    (b.carpeta / "a.pdf").write_bytes(pdf([(50, 700, 12, "Almacén de Cuento SL  NIF B00000018"), (50, 680, 12, "Factura A-1044  Fecha 10/02/2026"), (50, 660, 12, "Base imponible 1.210,10  IVA 21% 254,12"),
                                           (50, 640, 12, "TOTAL 1.464,22")]))
    assert del_libro.enganchar(b) == 1 and b.todas()[0]["no_cuadra"]
    assert del_libro.meter(b, propio(("10/02/2026", "A-1044", ALMACEN, 1210.1, 21, 254.12, 0))["filas"], "bueno.xlsx", sustituir=True)["cambiadas"]
    (x,) = b.todas()
    assert x["fichero"] == "a.pdf" and x["datos"]["total"] == 1464.22 and "no_cuadra" not in x and "del_libro" not in x
    # y si el otro trae una errata nueva, su documento lo dice
    del_libro.meter(b, propio(("10/02/2026", "A-1044", ALMACEN, 1210.1, 21, 245.12, 0))["filas"], "otro.xlsx", sustituir=True)
    assert b.todas()[0]["datos"]["total"] == 1455.22 and b.todas()[0]["no_cuadra"] and b.todas()[0]["fichero"] == "a.pdf"


def test_del_que_se_deja_despues_no_se_pierde_lo_del_otro(b, tmp_path):
    """El del IRPF da el IVA de la obra como si lo hubiera cobrado el proveedor: cambiado por lo suyo, dejaba de declararse la inversión del sujeto pasivo."""
    del_libro.meter(b, del_libro.leer(libro(tmp_path / "iva.xlsx", IVA, DEL_IVA))["filas"], "iva.xlsx")
    obra = [gasto(3, "15/01/2026", "O-1", OBRA, 1000, 1000, 21, 210, 60700000), *DE_GASTOS[:2], DE_GASTOS[5]]
    m = del_libro.meter(b, del_libro.leer(libro(tmp_path / "gastos.xlsx", GASTOS, obra))["filas"], "gastos.xlsx", sustituir=True)
    x = {f["datos"]["numero_factura"]: f for f in b.todas()}
    assert not m["distintas"] and len(m["cambiadas"]) == 1 and x["Q-1"]["datos"]["retencion"] == 190 and x["Q-1"]["datos"]["total"] == 1020
    assert x["O-1"]["datos"]["total"] == 1000 and x["O-1"]["isp"]
    # con otra base no se sabe qué parte del IVA puso quien compra: hace falta el del IVA
    mas = [gasto(3, "15/01/2026", "O-1", OBRA, 2000, 2000, 21, 420, 60700000)]
    m = del_libro.meter(b, del_libro.leer(libro(tmp_path / "gastos.xlsx", GASTOS, mas))["filas"], "gastos.xlsx", sustituir=True)
    assert not m["cambiadas"] and m["distintas"] == ["Subcontrata de Cuento SL O-1: aquí 1.000,00 € y en el libro 2.420,00 € (hace falta también el libro del IVA)"]


def test_lo_que_estaba_en_el_libro_de_antes_y_en_este_no(b):
    """Quitada del Excel porque no era suya: seguía deduciéndose, sin decirlo. De otro trimestre no se dice nada: puede ser otro libro."""
    del_libro.meter(b, propio(("12/04/2026", "A-1", ALMACEN, 100, 21, 21, 0), ("13/04/2026", "A-2", BAZAR, 200, 21, 42, 0), ("13/01/2026", "A-3", BAZAR, 300, 21, 63, 0))["filas"], "uno.xlsx")
    m = del_libro.meter(b, propio(("12/04/2026", "A-1", ALMACEN, 100, 21, 21, 0))["filas"], "dos.xlsx", sustituir=True)
    assert m["sobran"] == ["Bazar Imaginario SL A-2, 242,00 €"] and len(b.todas()) == 3
