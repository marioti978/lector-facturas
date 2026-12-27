import pytest

from facturas.comprobar import es_tique, lleva_el_nif, motivos
from facturas.cuadrar import arreglar, desgloses
from facturas.importes import importe, importes, nif_extranjero, nif_valido, solo_codigo
from facturas.fichas import Fichas, forma
from facturas.texto import recortar, tipo

TEXTO = "Factura F-0012 fecha 03/02/2026 NIF B12345674\nBase 1.000,00 IVA 10% 100,00\nTOTAL 1.100,00 €"
BUENA = {"emisor": "Ejemplo SL", "nif_emisor": "B12345674", "numero_factura": "F-0012", "fecha": "2026-02-03",
         "iva": [{"tipo": 10, "base": 1000, "cuota": 100}], "recargo": 0, "retencion": 0, "total": 1100}


def test_importes():
    assert importe("1.234,56 €") == 1234.56 and importe("12.50") == 12.5 and importe("x") is None
    assert importes("a 1.234,56 b 3,20") == {1234.56, 3.2}
    assert solo_codigo("00-12/a") == "12A"


def test_nif():
    assert nif_valido("12345678Z") and nif_valido("ES-B12345674") and nif_valido("X1234567L")
    assert not nif_valido("12345678A") and not nif_valido("")


def test_buena_pasa_sola():
    assert motivos(BUENA, TEXTO) == []


def test_lo_dudoso_se_revisa():
    for cambio in ({"total": 1000}, {"total": 1200}, {"numero_factura": "F-0013"}, {"iva": []}, {"fecha": ""},
                   {"nif_emisor": "B12345670"}, {"iva": [{"tipo": 21, "base": 1000, "cuota": 100}]}):
        assert motivos({**BUENA, **cambio}, TEXTO), cambio
    assert motivos(BUENA, TEXTO, nif_propio="B12345674")


def test_retencion():
    d = {**BUENA, "retencion": 150, "total": 950}
    assert motivos(d, TEXTO + " 950,00") == []


def test_recortar_conserva_el_final():
    assert recortar("a" * 20000 + "TOTAL").endswith("TOTAL")


def test_arregla_el_desglose_si_solo_hay_uno():
    mal = {**BUENA, "iva": [{"tipo": 21, "base": 1000, "cuota": 1}]}
    assert motivos(mal, TEXTO) and motivos(arreglar(mal, TEXTO), TEXTO) == []
    sin = {**mal, "total": 1300}
    assert arreglar(sin, TEXTO + " 1.300,00") == sin


def test_nif_extranjero():
    assert nif_extranjero("LU12345678") and not nif_extranjero("ES12345678Z") and not nif_extranjero("FACTURA")


def test_exento_que_falta():
    d = {**BUENA, "total": 1150.5}
    assert arreglar(d, "1.000,00 100,00 50,50 1.150,50")["iva"][-1] == {"tipo": 0, "base": 50.5, "cuota": 0}


def test_nif_del_cliente_se_cambia_por_el_otro():
    d = arreglar({**BUENA, "nif_emisor": "12345678Z"}, TEXTO + " Cliente 12.345.678-Z", "12345678Z")
    assert d["nif_emisor"] == "B12345674"


def test_numero_a_medias_o_direccion():
    t = TEXTO + "\nFactura 31 004517\nVALLE 01234"
    assert motivos({**BUENA, "numero_factura": "31"}, t) and motivos({**BUENA, "numero_factura": "VALLE 01234"}, t)
    assert motivos({**BUENA, "numero_factura": "31 004517"}, t) == []


def test_sin_iva_se_revisa():
    assert motivos({**BUENA, "iva": [{"tipo": 0, "base": 1100, "cuota": 0}]}, TEXTO)


def test_total_a_pagar_no_es_el_de_la_factura():
    d = {**BUENA, "total": 1150.5}
    assert motivos(arreglar(d, TEXTO + " otros 50,50 A PAGAR 1.150,50"), TEXTO + " otros 50,50 A PAGAR 1.150,50")


def test_el_tipo_lo_dice_el_contenido(tmp_path):
    f = tmp_path / "factura.pdf"
    for crudo, que in ((b"\xff\xd8\xff\xe0" + b"0" * 50, "foto"), (b"%PDF-1.4", "pdf"), (b"<!DOCTYPE html>", "")):
        f.write_bytes(crudo)
        assert tipo(f) == que


def test_desglose_rapido_con_muchos_importes():
    import time
    t0 = time.time()
    desgloses(987.65, [i / 100 for i in range(1, 60000, 37)])
    assert time.time() - t0 < 5


def test_importes_a_la_inglesa():
    assert importe("1,208.04") == 1208.04 and importe("1.208,04") == 1208.04 and importe("2,5455") == 2.55
    assert 1208.04 in importes("TOTAL 1,208.04 EUR")


def test_nif_solo_en_el_logotipo():
    t = TEXTO.replace("B12345674", "")
    assert motivos(BUENA, t) and motivos(BUENA, t, visto=True) == []
    assert motivos({**BUENA, "nif_emisor": "B12345670"}, t, visto=True)


def _fichas():
    f = Fichas()
    f.aprender(BUENA)
    return f


def test_escaneo_que_el_ocr_no_lee():
    nada = "borroso"
    assert motivos(BUENA, nada, visto=True)
    assert motivos(BUENA, nada, visto=True, contraste=BUENA)  # proveedor nuevo: lo ve una persona
    assert motivos(BUENA, nada, visto=True, contraste=BUENA, fichas=_fichas()) == []
    for cambio in ({"total": 1100.5}, {"numero_factura": "F-0019"}, {"fecha": "2026-02-08"}, {"iva": []}):
        assert motivos(BUENA, nada, visto=True, contraste={**BUENA, **cambio}, fichas=_fichas()), cambio


YO = "00000014Z"
SIMPLIFICADA = "Supermercado de Prueba SA NIF B12345674\nFACTURA SIMPLIFICADA T-9\nBase 20,00 IVA 21 % 4,20\nTOTAL 24,20 €"


@pytest.mark.parametrize("texto,es", [
    (SIMPLIFICADA, True), (SIMPLIFICADA.replace("FACTURA SIMPLIFICADA", "F. Simplif."), True), (SIMPLIFICADA.replace("FACTURA SIMPLIFICADA", "Tíquet"), True),
    ("BAR DE PRUEBA\nTotal 12,00\nI.V.A. incluido", True),  # no se llama factura, y lleva el IVA dentro
    # con su NIF, como se escriba: es la que da derecho a deducir (art. 7.2 del Reglamento de facturación)
    (SIMPLIFICADA + "\nCliente: 00000014-Z", False), (SIMPLIFICADA + "\nES 00.000.014 z", False),
    # una factura completa, aunque el proveedor esté en el régimen simplificado, nombre el tique de caja con su NIF o cobre una tarjeta de comida
    (SIMPLIFICADA.replace("FACTURA SIMPLIFICADA", "FACTURA"), False), (SIMPLIFICADA.replace("FACTURA SIMPLIFICADA", "FACTURA (régimen simplificado del IVA)"), False),
    (SIMPLIFICADA.replace("FACTURA SIMPLIFICADA", "FACTURA del ticket 7 a 00000014Z"), False), (SIMPLIFICADA.replace("FACTURA SIMPLIFICADA", "FACTURA Ticket Restaurant"), False),
    ("Precios con IVA incluido. FACTURA 7. Total 12,00", False)])
def test_un_tique_sin_el_nif_del_negocio(texto, es):
    """Sin su NIF y su domicilio no se puede deducir su IVA (art. 97.Uno.1.º de la Ley del IVA): pasaba solo, y lo deducía sin decir nada."""
    d = BUENA | {"iva": [{"tipo": 21, "base": 20, "cuota": 4.2}], "total": 24.2}
    assert es_tique(d, texto, YO) is es
    assert not es_tique(d, texto, "")  # sin saber el NIF del negocio no se puede decir
    # lo exento y lo de otro país no tienen IVA de aquí que deducir
    assert not es_tique(d | {"iva": [{"tipo": 0, "base": 24.2, "cuota": 0}]}, texto, YO) and not es_tique(d | {"nif_emisor": "IE1234567FA"}, texto, YO)


def test_el_nif_del_negocio_mal_leido_en_un_escaneo():
    """«0OO0OO14Z», «000000I4Z»… es el suyo, leído por el OCR: que esté mal leído no dice que falte. En un PDF con texto, sí."""
    for leido in ("0OO0OO14Z", "000000I4Z", "0O0000142", "B0000014Z"):
        assert lleva_el_nif(YO, f"Tique 9 NIF {leido} Total 3,00", de_ocr=True) and not lleva_el_nif(YO, f"Tique 9 NIF {leido} Total 3,00")
    assert not lleva_el_nif(YO, "Tique 9 NIF B12345674 Total 3,00", de_ocr=True)
    assert lleva_el_nif("01234567L", "NIF 1234567L") and not lleva_el_nif("00000001R", "Mesa 1R")  # sin los ceros de delante, si queda bastante para saber que es él


def test_numero_con_forma_rara():
    assert forma("7.B3.0145") == "9.A9.9999"
    d, t = {**BUENA, "numero_factura": "0-0012"}, TEXTO.replace("F-0012", "0-0012")
    f = _fichas()
    assert motivos(d, t) == motivos(d, t, fichas=f) == []  # con una sola factura no se sabe si es raro
    assert motivos(d, t, contraste=d, fichas=f)  # en un escaneo, «0» por «F» es justo lo que hay que cazar
    f.aprender(BUENA), f.aprender(BUENA)
    assert motivos(d, t, fichas=f)


def test_fichas_arreglan_el_nif():
    f = _fichas()
    assert f.completar({**BUENA, "nif_emisor": "B12345974"})["nif_emisor"] == "B12345674"
    assert f.completar({**BUENA, "nif_emisor": "", "emisor": "EJEMPLO, S.L."})["nif_emisor"] == "B12345674"
    assert f.completar({**BUENA, "nif_emisor": "", "emisor": "Otro SL"})["nif_emisor"] == ""
    assert f.completar({**BUENA, "nif_emisor": "12345678Z"})["nif_emisor"] == "12345678Z"


def test_fichas_devuelven_la_letra_leida_como_cifra():
    f = Fichas()
    f.aprender({**BUENA, "numero_factura": "7.B3.00145"})
    numero = lambda n: f.completar({**BUENA, "numero_factura": n})["numero_factura"]
    assert numero("7.83.00188") == "7.B3.00188" and numero("7.b3.00188") == "7.B3.00188"
    for otro in ("7.93.00188", "7.83.0188", "7.A3.00188", "7-83.00188"):  # no es esa confusión: se deja como está
        assert numero(otro) == otro
    f.aprender({**BUENA, "numero_factura": "7.83.00146"})  # si usa las dos, no se sabe cuál toca
    assert numero("7.83.00188") == "7.83.00188"


def test_numero_de_pagina():
    """Telefónica pone en cada página su número y el de la página: «…-000000-000002» en la 2 no es el de la factura."""
    from facturas.comprobar import de_pagina
    texto = "OM1ABCD0000001 (18 Ene)\n00000001R  OM1ABCD0000001-260301-001-E0-067-000000\nTotal factura 53,00 €\n" \
            "01 de Marzo de 2026   260301-001-E0-067-000000-000002   Página 2 de 2\n"
    assert de_pagina("260301-001-E0-067-000000-000002", texto)
    assert not de_pagina("OM1ABCD0000001", texto)
    assert not de_pagina("F2026-000002", "Factura F2026-000002   Página 2 de 2")


def test_lo_escrito_en_una_casilla():
    """«1.100» son mil cien, lleve o no el símbolo del euro (antes, con «€» detrás era 1,10); un cero delante no es de millares; un
    número (de un Excel o del agente) es ese número y no texto con puntos; lo que no se entiende no es cero."""
    from facturas.importes import cantidad

    assert [cantidad(s) for s in ("1.100", "1.100 €", "1.100€", "-1.100 EUR", "1.234.567 €", "1.100,50 €", "1 100 €")] == \
        [1100, 1100, 1100, -1100, 1234567, 1100.5, 1100]
    assert [cantidad(s) for s in ("0.500", "12.50", "12,50", "1,5", "", None, "0")] == [0.5, 12.5, 12.5, 1.5, 0, 0, 0]
    assert [cantidad(n) for n in (1.234, 12.345, 1100, 0)] == [1.23, 12.35, 1100, 0]  # un número con tres decimales no son millares
    assert [cantidad(x) for x in ("abc", "1'100", "1.100.5", "+5", "€", "1e5", True, float("nan"), float("inf"), "٣")] == [None] * 10
    assert (cantidad("1,459", 8), cantidad("0,0825", 8), cantidad("1.250", 8), cantidad(0.1 + 0.2, 8)) == (1.459, 0.0825, 1250, 0.3)


def test_al_centimo_la_mitad_hacia_arriba():
    """Como se redondea el euro, y no como `round`, que manda la mitad justa al par y se deja llevar por el binario."""
    from facturas.importes import centimos, redondo

    assert [centimos(x) for x in (1.025, 103.125, 0.105, 2.675, 1.005, 0.125, 10.25 * 10 / 100, 1250 * 0.0825)] == [1.03, 103.13, 0.11, 2.68, 1.01, 0.13, 1.03, 103.13]
    assert [centimos(x) for x in (-1.025, -103.125, -0.004, 0.004999, 0, 1.2349999, 1.02)] == [-1.03, -103.13, 0, 0, 0, 1.23, 1.02]
    assert redondo(1.4585, 3) == 1.459 and redondo(145900000.00000003 / 1e8, 8) == 1.459


CRUCE = """
const fs = require('fs');
const t = fs.readFileSync(process.argv[2], 'utf8');
const desde = t.indexOf('// Al decimal más próximo'), hasta = t.indexOf('// «1100»');
const f = new Function(t.slice(desde, hasta) + '; return { centimos, exacto, cantidad };')();
const casos = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify({ cantidad: casos.cantidad.map(([v, d]) => { const n = f.cantidad(v, d); return Number.isNaN(n) ? null : n; }),
  centimos: casos.centimos.map(x => f.centimos(x)), exacto: casos.exacto.map(([n, m]) => f.exacto(n, m)) }));
"""


def test_las_pantallas_entienden_y_redondean_como_el_programa(tmp_path):
    """`cantidad`, `centimos` y `exacto` de comun.js tienen que dar lo mismo que los de Python: si no, lo que se ve al escribir una
    factura (la suma de abajo, la cuota en gris de un ingreso) no es lo que luego se guarda o se emite."""
    import json
    import random
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    from facturas import importes
    from facturas.emitir import exacto

    if not shutil.which("node"):
        pytest.skip("hace falta node para ejecutar el guion de las páginas")
    azar = random.Random(7)
    textos = ["1.100", "1.100 €", "1.100€", "1.100 EUR", "-1.100 €", "1.100,00 €", "12.345", "1.234.567 €", "1.5", "1.50 €", "0.500", "-0.500", "1.000,5",
              "1,100", "1 100", "1 100 €", "+1.100", "1.100,", "1.10", "3.005,06", "1.2345", "100.000", "1'100", "1.100.5", "", "0", "0,5", "€", "EUR",
              "12 €", "1.000.000", "12.50", "12,50", "1,2,3", "1.2.3", "abc", "- 5", "-", ".5", "5.", "1,459", "0,0825", "0,125", "1.250", "1.250,5",
              "00.500", "1e5", "٣", " 7 ", "1.234,5678", "0,005", "2,675", "10,125", "-10,125", "1,005", "0,123456785", "-0", "-0,001"]
    for _ in range(400):
        n = azar.choice([azar.randint(0, 99999), azar.randint(0, 9999999) / 100, azar.randint(0, 99999999) / 1000, azar.randint(0, 10**10) / 10**6])
        textos.append(azar.choice([f"{n}", f"{n:,.2f}".translate(str.maketrans(",.", ".,")), f"{n:,.3f}".translate(str.maketrans(",.", ".,")),
                                   f"{n:.2f}".replace(".", ","), f"{n:,.2f}", f"-{n}", f"{n} €", f"{n:.9f}".replace(".", ",")]))
    casos = {"cantidad": [[s, d] for s in textos for d in (2, 8)],
             "centimos": [1.025, 103.125, 0.105, 2.675, -1.025, -103.125, 1.005, 0.125, 0, 1.2349999, 1e6 + 0.005, 10.25 * 10 / 100, 1250 * 0.0825,
                          *[azar.randint(-10**7, 10**7) / 1000 for _ in range(500)],
                          *[azar.randint(1, 99999) / 100 * t / 100 for t in (4, 10, 21, 5.2, 1.4, 0.5, 15, 7) for _ in range(100)],
                          *[azar.randint(1, 10**6) / 1000 * azar.randint(1, 10**6) / 10000 for _ in range(500)]],
             "exacto": [[1.459, 2], [0.0825, 2], [80, 2], [1250, 0], [0.125, 0], [-1234.5, 2], [1234567.891, 2], [0, 2], [1, 0], [12.5, 0]]}
    guion = tmp_path / "cruce.js"
    guion.write_text(CRUCE)
    pagina = Path(importes.__file__).parent / "web" / "comun.js"
    r = json.loads(subprocess.run(["node", str(guion), str(pagina)], input=json.dumps(casos), capture_output=True, text=True, check=True).stdout)
    assert [(s, d, importes.cantidad(s, d)) for s, d in casos["cantidad"]] == [(s, d, n) for (s, d), n in zip(casos["cantidad"], r["cantidad"])]
    assert [(x, importes.centimos(x)) for x in casos["centimos"]] == list(zip(casos["centimos"], r["centimos"]))
    assert [exacto(n, m) for n, m in casos["exacto"]] == r["exacto"]


def test_las_pantallas_dicen_el_dia_y_la_hora_de_aqui(tmp_path):
    """`toISOString` da la hora de Greenwich: de madrugada, el «hoy» que ponían las pantallas (el día de un cobro, de una entrada en el
    almacén…) era el de ayer. Y el momento de una propuesta salía como lo guarda la base: una hora de menos y al revés."""
    import json
    import os
    import re
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    from facturas import importes

    web = Path(importes.__file__).parent / "web"
    for f in web.glob("*.js"):
        codigo = re.sub(r"//.*$", "", f.read_text(encoding="utf-8"), flags=re.M)
        assert "toISOString" not in codigo, f"{f.name}: usa `elDia`"
    if not shutil.which("node"):
        pytest.skip("hace falta node para ejecutar el guion de las páginas")
    comun = (web / "comun.js").read_text(encoding="utf-8")
    guion = tmp_path / "momentos.js"
    guion.write_text("\n".join([*(re.search(rf"^const {n} = .*$", comun, re.M)[0] for n in ("fecha", "elDia")),
                                re.search(r"^function momento\(.*?^}\n", comun, re.M | re.S)[0]]) + """
const [dias, momentos] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify([dias.map(x => elDia(new Date(x))), momentos.map(momento)]));
""", encoding="utf-8")
    dias = {"2026-12-31T23:30:00Z": "2027-01-01", "2026-07-01T21:59:00Z": "2026-07-01", "2026-07-01T22:00:00Z": "2026-07-02"}
    momentos = {"2026-12-22 13:29:11": "22/12/2026 14:29", "2026-12-22T14:20:05+01:00": "22/12/2026 14:20", "2026-07-31T23:10:00+00:00": "01/08/2026 01:10",
                "2026-12-22T14:29:11": "22/12/2026 14:29", "": ""}
    sale = subprocess.run(["node", str(guion)], input=json.dumps([list(dias), list(momentos)]), capture_output=True, text=True, check=True,
                          env=os.environ | {"TZ": "Europe/Madrid"}).stdout
    assert json.loads(sale) == [list(dias.values()), list(momentos.values())]


def test_un_doble_clic_ni_confirma_ni_decide_lo_siguiente(tmp_path):
    """«Pulsa otra vez para anular» cambia el texto del botón sin moverlo, y un doble clic anulaba una factura ya emitida. Al decidir algo sale lo siguiente en el mismo sitio, y el
    segundo toque lo decidía sin que nadie lo hubiera visto (`deSobra` y `sinPrisa`, en comun.js)."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    from facturas import importes

    if not shutil.which("node"):
        pytest.skip("hace falta node para ejecutar el guion de la página")
    js = (Path(importes.__file__).parent / "web" / "comun.js").read_text(encoding="utf-8")
    suyo = js[js.index("const PRISA"):js.index("document.addEventListener('click', e => {\n  const b = e.isTrusted")]
    (tmp_path / "caso.js").write_text("let t = 0; const performance = { now: () => t };\n" + suyo + """
const anular = { dataset: {} }, bien = { dataset: {} }, ficha = { contains: x => x === bien }, sale = [];
const pulsa = (b, cuando) => { t = cuando; sale.push(deSobra(b)); };
pulsa(anular, 1000); anular.dataset.seguro = '1';
pulsa(anular, 1200); pulsa(anular, 1800);  // sigue con prisa: no vale
pulsa(anular, 2600);  // ahora sí la confirma
sinPrisa(ficha); pulsa(bien, 2700); pulsa(bien, 3400);
console.log(JSON.stringify(sale));""", encoding="utf-8")
    r = subprocess.run(["node", str(tmp_path / "caso.js")], capture_output=True, text=True, timeout=30, check=True)
    assert json.loads(r.stdout) == [False, True, True, False, True, False]


def test_lo_que_no_acaba_nunca_se_entiende_al_momento():
    """Buscar la cifra en medio de cien mil seguidas y una letra detrás tardaba horas, con el programa parado: lo podía mandar un cliente por el portal, en una casilla de su extracto."""
    import time

    from facturas.importes import cantidad

    antes = time.perf_counter()
    assert [cantidad(x) for x in ("1" * 100_000 + "x", "1" + " " * 100_000 + "2 x", "1." * 50_000 + "x", "1" + " " * 200_000 + "2")] == [None, None, None, 12]
    assert time.perf_counter() - antes < 5
    assert [cantidad(x) for x in ("5 €", "5€", "5   EUR", "- 5", ". 5", "5-", ".,", "-", "€ 5")] == [5, 5, 5, -5, .5, None, None, None, None]


def test_un_pdf_sin_renglones_larguisimos(monkeypatch):
    """Lo que se busca en cada renglón tarda según su largo al cuadrado: el de un PDF con uno de cien mil letras, hecho para eso, no acababa de leerse nunca."""
    from facturas import texto

    dentro = "Factura F-1\n\n" + "ab " * 40_000 + "\nTotal 121,00\n\f"
    monkeypatch.setattr(texto, "orden", lambda *a: dentro)
    monkeypatch.setattr(texto, "tipo", lambda f: "pdf")
    for t in (texto.capa("x.pdf"), texto.leer_texto("x.pdf")[0]):
        assert max(map(len, t.split("\n"))) == texto.ANCHO and t.replace("\n", "") == dentro.replace("\n", "")
        assert t.startswith("Factura F-1\n\nab ") and t.endswith("\nTotal 121,00\n\f")
