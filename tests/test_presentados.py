from datetime import date

import pytest

from facturas.apuntes import INGRESO, OTRO
from facturas.bandeja import Bandeja
from facturas.cuentas import preparar
from facturas.presentados import NoSeEntiende, de_texto, marcar

# Como sale con pdftotext -layout el justificante de Hacienda (recortado)
J130 = """INFORMACIÓN DE LA PRESENTACIÓN DE LA DECLARACIÓN
                                     Modelo 130
   NIF Presentador: 00000001R
                     Ejercicio ...   2026                  Período ... {t}T
                                                    Número justificante: 130000000000{t}
  Ingresos computables ..... 01            {i}
  Gastos fiscalmente deducibles ..... 02   {g}
  Pago fraccionado previo del trimestre ( 04 – 05 – 06 ) ... 07           {r}
  Resultado de la autoliquidación ( 17 – 18 ) ... 19        {r}
"""
J303 = """INFORMACIÓN DE LA PRESENTACIÓN DE LA DECLARACIÓN
                                     Modelo 303
   NIF Presentador: 00000001R
  Devengo (2)              Ejercicio      2026                 Período {t}T
  Total cuota deducible ..... 45      100,00
  Resultado ..... 46     {r}
  Cuotas a compensar de periodos previos ... 110   0,00
  Resultado de la liquidación ... 71     {r}
"""


def test_leer_justificantes():
    j = de_texto(J130.format(t=1, i="30.029,89", g="26.108,91", r="784,20"))
    assert (j["modelo"], j["año"], j["t"], j["nif"], j["justificante"]) == ("130", 2026, 1, "00000001R", "1300000000001")
    assert {c: j["casillas"][c] for c in ("01", "02", "05", "07", "19")} == {"01": 30029.89, "02": 26108.91, "05": 0, "07": 784.2, "19": 784.2}
    j = de_texto(J303.format(t=2, r="-50,00"))
    assert j["casillas"]["27"] == 50 and j["casillas"]["46"] == -50 and j["casillas"]["87"] == 0
    with pytest.raises(NoSeEntiende):
        de_texto("Modelo 111\nEjercicio 2026 Período 1T")


@pytest.mark.parametrize("cambio", [("INFORMACIÓN DE LA PRESENTACIÓN DE LA DECLARACIÓN", ""), ("INFORMACIÓN DE LA PRESENTACIÓN DE LA DECLARACIÓN", "BORRADOR. NO VÁLIDO PARA SU PRESENTACIÓN")])
def test_un_borrador_no_es_un_justificante(cambio):
    """El de la gestoría, con sus casillas y sin número de justificante, daba el trimestre por presentado con el plazo abierto."""
    borrador = J303.format(t=3, r="871,58").replace(*cambio)
    with pytest.raises(NoSeEntiende, match="es un borrador del 303 del 3T de 2026, o no dice que se presentara"):
        de_texto(borrador, "303.pdf")
    # con su número de justificante, aunque la palabra salga en algún sitio
    assert de_texto(borrador + "Número de justificante: 3030000000003")["justificante"] == "3030000000003"


def test_el_130_resta_lo_que_de_verdad_se_pago(tmp_path):
    """Presentado el 1T con otro programa: el 4T resta lo pagado según el justificante, no lo que calcularía el programa."""
    (tmp_path / "bar").mkdir()
    b = Bandeja(tmp_path / "bar")
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    assert preparar(b, 2026, 2)["modelos"][1][1]["05"] == 0
    hechos = marcar(b, [de_texto(J130.format(t=1, i="1.000,00", g="0,00", r="200,00")), de_texto(J303.format(t=1, r="-50,00"))])
    assert hechos == [(2026, 1, ["130", "303"])] and b.cierres[2026][1]["externo"]
    p = preparar(b, 2026, 2)
    assert p["modelos"][1][1]["05"] == 200 and p["modelos"][1][0]["110"] == 50  # lo pagado y lo que quedó a compensar
    # aquí no hay nada del 1T: sale distinto de lo presentado, sin pedir que se rectifique
    assert any("otro programa" in x for _, x in p["avisos"]) and not any("rectificarlo" in x for _, x in p["avisos"])
    with pytest.raises(NoSeEntiende, match="ya está marcado"):
        marcar(b, [de_texto(J130.format(t=1, i="1,00", g="0,00", r="0,20"))])
    with pytest.raises(NoSeEntiende, match="no de 00000001R"):
        marcar(b, [de_texto(J130.format(t=2, i="1,00", g="0,00", r="0,20").replace("00000001R", "B00000018"))])


# --- los trimestres de los que solo se tienen los justificantes ---

J130_ENTERO = J130.replace("  Pago fraccionado previo", "  A deducir: de los trimestres anteriores ... 05     {p}\n  Retenciones ... 06     {ret}\n  Pago fraccionado previo")


def del_130(t, ingresos, gastos, sale, pagado="0,00", retenido="0,00", nif="00000001R"):
    return de_texto(J130_ENTERO.format(t=t, i=ingresos, g=gastos, r=sale, p=pagado, ret=retenido).replace("00000001R", nif))


def apunta(h, lista, fecha, **k):
    h[lista].setdefault(str((int(fecha[5:7]) + 2) // 3), []).append(dict.fromkeys(INGRESO if lista == "ingresos" else OTRO, "") | {"fecha": fecha} | k)


def negocio(carpeta, ventas=(), gastos=(), **datos):
    """2026: `ventas`, [(fecha, base)] al 10 %; `gastos`, [(fecha, importe)] sin factura."""
    carpeta.mkdir()
    b = Bandeja(carpeta)
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    h = b.hoja(2026)
    for fecha, base in ventas:
        apunta(h, "ingresos", fecha, nombre="Caja", base=str(base), tipo="10")
    for fecha, importe in gastos:
        apunta(h, "otros", fecha, nombre="Alquiler", importe=str(importe), concepto="G08")
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"epigrafe": "673.2", **datos}, "version": h["version"] + 1})
    return b


def textos(p, trozo):
    return [(g, x) for g, x in p["avisos"] if trozo in x]


# De enero a marzo, 20.000 de ventas y 14.000 de gastos; hasta septiembre, 66.000 y 42.000. En sus casillas 02, el 5 % de difícil justificación
JUSTIFICANTES = [("1T", (1, "20.000,00", "14.300,00", "1.140,00")), ("2T", (2, "42.000,00", "28.700,00", "1.520,00", "1.140,00")),
                 ("3T", (3, "66.000,00", "43.200,00", "1.900,00", "2.660,00"))]


@pytest.mark.parametrize("cuales", [("1T", "2T", "3T"), ("3T",)])
def test_el_130_sigue_desde_lo_presentado_aunque_aqui_no_este(tmp_path, cuales):
    """Quien empieza en octubre y solo trae los justificantes: el 130 del 4.º trimestre sumaba lo de octubre a diciembre nada más y restaba lo
    pagado en todo el año, así que salía a cero. Ahora parte de lo presentado. Con el último basta: lleva dentro lo de los de antes, también lo
    pagado (casilla 05), y los de antes quedan presentados."""
    from facturas import renta
    from facturas.cuentas import anual
    from facturas.partidas import llevar
    from facturas.revision import vencidos

    b = negocio(tmp_path / "bar", [("2026-11-15", 24000)], [("2026-11-20", 14000)])
    hechos = marcar(b, [de_texto(J303.format(t=int(t[0]), r="900,00")) for t in cuales] + [del_130(*x) for t, x in JUSTIFICANTES if t in cuales])
    assert [x[1] for x in hechos] == [1, 2, 3] and set(b.cierres[2026]) == {1, 2, 3}
    p = preparar(b, 2026, 4)
    m = p["modelos"][3][1]
    # 90.000 de ventas y 56.000 de gastos, más el 10 % de difícil justificación con su tope de 3.000 (RDL 43/2026)
    assert {c: m[c] for c in ("01", "02", "03", "04", "05", "07")} == {"01": 90000, "02": 59000, "03": 31000, "04": 6200, "05": 4560, "07": 1640}
    assert m.falta == {"01": 66000, "02": 42000, "06": 0, "hasta": 3} and p["modelos"][3][0]["27"] == 2400  # el 303 es solo del trimestre
    (gravedad, texto), = textos(p, "De lo presentado con otro programa hasta el 3T")
    assert gravedad == "revisa" and "aquí faltan 66.000,00 € de ventas y 42.000,00 € de gastos." in texto
    assert not textos(p, "no sale igual") and not textos(p, "Falta el justificante")
    # lo del año no lo arregla un justificante: el 390, los libros y la renta tienen que llevarlo todo
    a = anual(b, 2026)
    assert [(g, "66.000,00 € de ventas y 42.000,00 € de gastos" in x) for g, x in a["graves"] if "de lo que se declaró" in x] == [("antes", True)]
    assert [x for _, x in a["graves"] if x.startswith("El 390 no sale igual que los 303 presentados")]
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"renta": {"comunidad": "cataluna"}, "version": h["version"] + 1})
    assert renta.estimada(b, 2026)["importe"] is None and "Venir de otro programa" in renta.estimada(b, 2026)["falta"]
    assert any("sin eso, esta renta no es la del año" in x for x in renta.calcular(b, 2026)["avisos"])
    d = llevar(b, 2026)
    assert all(x["cuadra"] for x in d["comprobaciones"][:2]) and any("Faltan los apuntes de lo que se presentó con otro programa" in x for x in d["avisos"])
    assert not [v for v in vencidos(b, date(2026, 12, 23)) if v["año"] == 2026]


def test_lo_que_esta_en_la_carpeta_no_se_suma_dos_veces(tmp_path):
    """Con las ventas y los gastos de esos trimestres aquí, el 130 sale de ellos, como siempre; y por unos euros de diferencia no se da por hecho
    que falta algo. Si falta un trimestre, solo ese."""
    ventas, gastos = [("2026-02-10", 20000), ("2026-05-10", 22000), ("2026-08-10", 24000)], [("2026-02-20", 14000), ("2026-05-20", 14000), ("2026-08-20", 14000)]
    ahora = ([("2026-11-15", 24000)], [("2026-11-20", 14000)])

    def con(nombre, ventas, gastos):
        b = negocio(tmp_path / nombre, ventas + ahora[0], gastos + ahora[1])
        marcar(b, [de_texto(J303.format(t=t, r="900,00")) for t in (1, 2, 3)] + [del_130(*x) for _, x in JUSTIFICANTES])
        p = preparar(b, 2026, 4)
        return p["modelos"][3][1], textos(p, "aquí faltan")

    m, avisos = con("entero", ventas, gastos)
    assert (m["01"], m["07"], m.falta, avisos) == (90000, 1640, {}, [])
    m, avisos = con("casi", ventas, gastos[:2] + [("2026-08-20", 13950)])  # 50 euros de menos
    assert (m["01"], m["02"], m.falta, avisos) == (90000, 58950, {}, [])
    m, avisos = con("sin el 2T", ventas[::2], gastos[::2])
    assert (m["01"], m["07"], m.falta) == (90000, 1640, {"01": 22000, "02": 14000, "06": 0, "hasta": 2}) and "hasta el 2T" in avisos[0][1]
    m, avisos = con("sin gastos", ventas, [])  # las ventas están: solo se dice lo que falta
    assert m["07"] == 1640 and "aquí faltan 42.000,00 € de gastos." in avisos[0][1]


def test_las_retenciones_y_la_rebaja_tambien_salen_del_justificante(tmp_path):
    """Un profesional al que le retienen: lo retenido (casilla 06) se resta del año, y los 100 euros de quien ganó poco (13) van en los cuatro."""
    b = negocio(tmp_path / "pro", metodo_irpf="normal", epigrafe="763", actividad="profesional")
    h = b.hoja(2026)
    apunta(h, "ingresos", "2026-11-05", numero="7", nombre="Cliente", nif="B00000018", base="1000", tipo="21", retencion="150")
    b.guardar_hoja(2026, h | {"version": h["version"] + 1})
    j = del_130(3, "9.000,00", "3.000,00", "150,00", "0,00", "1.050,00")
    j["casillas"] |= {"13": 100.0, "14": 50.0, "19": 50.0}
    marcar(b, [j])
    p = preparar(b, 2026, 4)
    m = p["modelos"][3][1]
    # 10.000 − 3.000, sin difícil justificación (es la normal); 20 %: 1.400, menos 150 pagados y 1.200 retenidos: 50, y la rebaja
    assert {c: m[c] for c in ("01", "02", "04", "05", "06", "07", "13", "19")} == {"01": 10000, "02": 3000, "04": 1400, "05": 150, "06": 1200, "07": 50, "13": 100, "19": -50}
    assert "y 1.050,00 € de retenciones de los clientes" in textos(p, "aquí faltan")[0][1]
    assert textos(p, "bajan 100,00 € por lo que se ganó el año anterior") and not textos(p, "No se ha escrito el beneficio")


def test_sin_justificante_ni_datos_no_se_presenta_sin_saberlo(tmp_path):
    """Del trimestre que se presentó con otro programa y del que aquí no hay nada, el 130 y lo que quedó a compensar no se pueden saber. En «Para decidir»,
    ese aviso lleva a donde se trae."""
    from facturas.para_decidir import ver

    b = negocio(tmp_path / "bar", [("2026-08-10", 24000)])
    marcar(b, [de_texto(J303.format(t=1, r="-300,00"))])
    p = preparar(b, 2026, 3)
    assert [g for g, _ in textos(p, "El 1T de 2026 se presentó con otro programa y aquí no hay ni ventas suyas ni el justificante de su 130.")] == ["antes"]
    assert not textos(p, "Falta el justificante del 303") and p["modelos"][2][0]["110"] == 300
    marcar(b, [de_texto(J303.format(t=2, r="-300,00"))])
    (c,) = [c for c in ver(b, hoy=date(2026, 9, 1))["cosas"] if c["tipo"] == "aviso" and "ni el justificante de su 130" in c["titulo"]]
    assert (c["enlace"], c["enlace_texto"]) == ("/venir", "Ir a traerlo")
    b = negocio(tmp_path / "otro", [("2026-08-10", 24000)])
    marcar(b, [del_130(2, "42.000,00", "28.700,00", "1.520,00", "1.140,00")])
    p = preparar(b, 2026, 3)
    assert [g for g, _ in textos(p, "Falta el justificante del 303 del 2T de 2026")] == ["antes"] and not textos(p, "ni el justificante de su 130")
    # en su propio trimestre no se avisa de nada de eso: ya está presentado
    assert not textos(preparar(b, 2026, 2), "Falta el justificante")


def test_el_130_de_cada_comunero_sigue_desde_el_suyo(tmp_path):
    """En una comunidad de bienes cada uno presenta el suyo, con su parte: lo que falta aquí se suma al de cada uno."""
    b = negocio(tmp_path / "cb", [("2026-11-15", 24000)], [("2026-11-20", 14000)], forma="atribucion")
    b.negocio = {"nombre": "Bar CB", "nif": "E00000019"}
    h = b.hoja(2026)
    personas = [{"nif": "00000001R", "nombre": "Uno, Ana", "parte": "50"}, {"nif": "00000002W", "nombre": "Dos, Luz", "parte": "50"}]
    b.guardar_hoja(2026, h | {"participes": personas, "version": h["version"] + 1})
    # hasta septiembre, a cada uno: 33.000 de ingresos y 21.000 de gastos, más el 5 % de 12.000
    marcar(b, [del_130(3, "33.000,00", "21.600,00", "950,00", "1.330,00", nif=x["nif"]) for x in personas])
    p = preparar(b, 2026, 4)
    for x in personas:
        m = p["130s"][x["nif"]][4]
        # 45.000 − 28.000 = 17.000; el 10 %, 1.700: 15.300, al 20 % 3.060, menos lo pagado (1.330 y 950)
        assert {c: m[c] for c in ("01", "02", "04", "05", "07")} == {"01": 45000, "02": 29700, "04": 3060, "05": 2280, "07": 780}, x
        assert m.falta == {"01": 33000, "02": 21000, "06": 0, "hasta": 3}
    dicho = textos(p, "De lo presentado con otro programa hasta el 3T")
    assert len(dicho) == 2 and "(Uno, Ana)" in dicho[0][1] or "(Ana Uno)" in dicho[0][1]
    # y después se ve lo de cada uno; en «Inicio», lo de los dos, si están los dos justificantes
    from facturas.cuentas import ver

    v = ver(b, 2026, 3)
    assert [m["resultado"] for m in v["modelos"] if m["nombre"] == "130"] == [950, 950] and "130 de Luz Dos, 950,00 € a pagar" in v["de_otro"]
    hoy = date(2026, 10, 12)
    assert en_inicio(b, hoy)[1:] == ({"130": 1900}, True, ["303"])
    c = b.cierres
    del c[2026][3]["participes"]["00000002W"]
    b.cierres = c
    assert en_inicio(b, hoy)[1:] == ({}, True, ["303", "130"])


def test_que_entro_de_verdad_segun_el_libro_del_otro_programa(tmp_path):
    """El otro programa lleva cada factura al trimestre en que la registró, no al de su fecha: con su libro de recibidas se sabe qué
    entró en cada trimestre presentado, y lo que dejó para uno abierto se deduce en ese (como hizo Tugesto con facturas de septiembre)."""
    import openpyxl

    from facturas.presentados import incluidas
    from test_pantalla import BUENA, meter

    (tmp_path / "bar").mkdir()
    b = Bandeja(tmp_path / "bar")
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    ids = {}
    for numero, fecha in (("JUN-1", "2026-06-20"), ("SEP-1", "2026-09-28"), ("AGO-1", "2026-08-10"), ("SOLO", "2026-07-15")):
        d = {**BUENA, "numero_factura": numero, "fecha": fecha}
        ids[numero] = meter(b, numero, d)
        b.decidir(ids[numero], "aprobada", d)
    marcar(b, [de_texto(J303.format(t=t, r="0,00")) for t in (2, 3)])
    assert set(b.cierres[2026][3]["facturas"]) == {ids["SEP-1"], ids["AGO-1"], ids["SOLO"]}  # sin libro: por la fecha
    # el libro del otro programa: la de junio la registró en julio; la de septiembre, en octubre; la de agosto, con otro número
    def libro(nombre, *titulos):
        wb = openpyxl.Workbook()
        for fila in (titulos,
                     ["03/07/2026", "20/06/2026", "JUN-1", BUENA["nif_emisor"], 100, 10],
                     ["02/10/2026", "28/09/2026", "SEP-1", BUENA["nif_emisor"], 100, 10],
                     ["11/08/2026", "10/08/2026", "Agosto bar", BUENA["nif_emisor"], BUENA["total"] - 10, 10],
                     ["15/09/2026", "15/09/2026", "NO-ESTA", BUENA["nif_emisor"], 50, 5]):
            wb.active.append(fila)
        wb.save(tmp_path / nombre)
        return tmp_path / nombre
    resumen, sin = incluidas(b, libro("libro.xlsx", "Fecha contabilizado", "Fecha documento", "Nú FRA.", "NIF/CIF", "Base", "Cuota"), 2026)
    # la de agosto casa por fecha y total; la que el libro no trae se queda donde estaba (moverla podría deducirla dos veces)
    assert set(b.cierres[2026][3]["facturas"]) == {ids["JUN-1"], ids["AGO-1"], ids["SOLO"]} and resumen[3]["sin_casar"] == 1
    assert b.cierres[2026][2]["facturas"] == [] and resumen[3]["entran"] == [ids["JUN-1"]]
    assert [x["numero"] for x in sin] == ["NO-ESTA"]
    gastos = preparar(b, 2026, 4)["gastos"]
    t = {x["numero"]: x["t"] for x in gastos if x.get("numero")}
    assert t["SEP-1"] == 4 and t["SOLO"] == 3 and t["JUN-1"] == 3  # lo registrado en el 4T, al primer trimestre abierto
    assert resumen[3]["abiertas"] == [ids["SEP-1"]]
    # con los títulos de cualquier otro programa, igual; y el que no dice cuándo apuntó cada una no sirve
    assert incluidas(b, libro("otro.xlsx", "F. contable", "Fecha factura", "Nº factura", "CIF proveedor", "Base imp.", "IVA (€)"), 2026)[0][3]["ids"] == resumen[3]["ids"]
    with pytest.raises(NoSeEntiende, match="fecha de registro"):
        incluidas(b, libro("sin.xlsx", "Día", "Fecha factura", "Nº factura", "CIF proveedor", "Base imp.", "IVA (€)"), 2026)
    with pytest.raises(NoSeEntiende, match="malo.xlsx: no encuentro la fila de títulos"):
        incluidas(b, libro("malo.xlsx", "Fecha", "Importe"), 2026)


def test_el_txt_de_la_sede_dice_lo_mismo_que_el_pdf(tmp_path):
    """De lo presentado, Hacienda deja descargar el PDF o el fichero de la declaración: con cualquiera de los dos queda el trimestre igual."""
    from facturas.cuentas import guardar_terceros
    from facturas.ficheros_aeat import hacer
    from facturas.presentados import de_fichero, es_fichero, leer_fichero

    b = negocio(tmp_path / "bar", [("2026-02-10", 20000), ("2026-05-10", 1000), ("2026-11-10", 1000)], [("2026-02-20", 14000)], devolucion="ES9121000418450200051332")
    h = b.hoja(2026)
    apunta(h, "otros", "2026-03-31", nombre="Nóminas", importe="2000", concepto="G04", nif="00000023T", retencion="40")
    b.guardar_hoja(2026, h | {"version": h["version"] + 1})
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "INVENTADO GARCIA, ANA", "telefono": "600000000", "contacto": "ANA"})
    suyos, problemas = hacer(b, 2026, 1)
    assert not problemas and set(suyos) == {"303", "130", "111"}
    p = preparar(b, 2026, 1)
    for modelo, m in (("303", p["modelos"][0][0]), ("130", p["modelos"][0][1])):
        crudo = suyos[modelo].encode("latin-1")
        j = leer_fichero(crudo, "x.txt")
        assert es_fichero(crudo) and (j["modelo"], j["año"], j["t"], j["nif"], j["justificante"]) == (modelo, 2026, 1, "00000001R", "")
        assert {c: n for c, n in j["casillas"].items() if n and c in m} == {c: n for c, n in m.items() if n and c in j["casillas"]} and len([1 for n in j["casillas"].values() if n]) >= 4
    j = leer_fichero(suyos["111"].encode("latin-1"))
    assert (j["casillas"]["01"], j["casillas"]["02"], j["casillas"]["03"], j["casillas"]["30"]) == (1, 2000, 40, 40)
    # el del 4.º trimestre con la devolución pedida: no queda nada a compensar en el año siguiente
    h = b.hoja(2026)
    apunta(h, "ingresos", "2026-12-11", nombre="Abono", base="-50000", tipo="10")
    b.guardar_hoja(2026, h | {"version": h["version"] + 1})
    ultimo = leer_fichero(hacer(b, 2026, 4)[0]["303"].encode("latin-1"))
    assert ultimo["casillas"]["73"] == -ultimo["casillas"]["71"] > 0
    # y desde el disco, con lo que no se entiende dicho con el nombre del fichero
    (tmp_path / "bueno.txt").write_bytes(suyos["130"].encode("latin-1"))
    (tmp_path / "cortado.txt").write_bytes(suyos["130"].encode("latin-1")[:300])
    (tmp_path / "otro.txt").write_text("<T3900" + "2026" + "0A0000>")
    assert de_fichero(tmp_path / "bueno.txt")["casillas"]["01"] == 20000
    for f, dice in (("cortado.txt", "está cortado o cambiado"), ("otro.txt", "es del modelo 390"), ("no está.txt", "no existe")):
        with pytest.raises(NoSeEntiende, match=dice) as e:
            de_fichero(tmp_path / f)
        assert f in str(e.value)


def test_sin_el_justificante_del_130_se_da_por_pagado_lo_que_sale_aqui(tmp_path):
    """Con todo lo del trimestre en la carpeta y solo el justificante del 303: el 130 siguiente resta lo que sale aquí para él, y se dice cuánto es."""
    b = negocio(tmp_path / "bar", [("2026-02-10", 20000), ("2026-05-10", 20000)], [("2026-02-20", 14000)])
    marcar(b, [de_texto(J303.format(t=1, r="2.000,00"))])
    p = preparar(b, 2026, 2)
    assert p["modelos"][1][1]["05"] == p["modelos"][0][1]["07"] == 1140
    (g, x), = textos(p, "No está el justificante del 130 del 1T de 2026")
    assert g == "revisa" and "1.140,00 €" in x
    # con él, se resta lo que dice
    marcar(b, [del_130(1, "20.000,00", "14.300,00", "1.000,00")])
    p = preparar(b, 2026, 2)
    assert p["modelos"][1][1]["05"] == 1000 and not textos(p, "No está el justificante del 130")


@pytest.mark.parametrize("gastos,aqui,quiere", [
    ("14.300,00", 14000, None),  # 14.000 y el 5 % de difícil justificación de los 6.000: lo que hay aquí
    ("14.000,00", 14000, None),  # el otro programa no los puso: sale lo mismo menos ellos, y no falta nada
    ("200,00", 200, None),       # con menos gastos que esos, no pueden estar dentro
    ("14.300,00", 9000, 5000)])  # aquí faltan 5.000 de verdad
def test_los_gastos_de_dificil_justificacion_no_son_algo_que_falte(tmp_path, gastos, aqui, quiere):
    b = negocio(tmp_path / "bar", [("2026-02-10", 20000), ("2026-05-10", 20000)], [("2026-02-20", aqui)])
    marcar(b, [de_texto(J303.format(t=1, r="2.000,00")), del_130(1, "20.000,00", gastos, "1.140,00")])
    m = preparar(b, 2026, 2)["modelos"][1][1]
    assert (getattr(m, "falta", None) or {}).get("02") == quiere


def test_el_130_de_la_agricultura_no_va_sumando(tmp_path):
    """El apartado II es de cada trimestre: con el justificante del anterior salía «presentado con otro programa» otra vez, y en negativo."""
    b = negocio(tmp_path / "campo", regimen_iva="agricola", actividad="B01")
    h = b.hoja(2026)
    for fecha in ("2026-02-10", "2026-05-10"):
        apunta(h, "ingresos", fecha, nombre="Cooperativa", nif="B00000018", base="10000", tipo="12")
    b.guardar_hoja(2026, h | {"version": h["version"] + 1})
    antes = preparar(b, 2026, 2)["modelos"][1][1]
    marcar(b, [de_texto(J130.format(t=1, i="0,00", g="0,00", r="224,00"))])
    p = preparar(b, 2026, 2)
    assert dict(p["modelos"][1][1]) == dict(antes) and antes["08"] == 11200 and not getattr(p["modelos"][1][1], "falta", None)
    assert not textos(p, "De lo presentado con otro programa")


def del_303(t, r, antes="0,00", restado="0,00", queda="0,00", sale=None):
    """El 303 de ese trimestre: su resultado, lo que quedaba a compensar, lo que restó y lo que dejó."""
    return de_texto(J303.replace("0,00\n  Resultado de la liquidación", "{a}\n  aplicadas en este periodo ... 78   {b}\n  para periodos posteriores ... 87   {q}\n  Resultado de la liquidación")
                    .replace("71     {r}", "71     {s}").format(t=t, r=r, a=antes, b=restado, q=queda, s=sale or r))


def test_lo_presentado_tiene_que_seguir_de_lo_anterior(tmp_path):
    """Los 303 y los 130 de otro programa: si uno no recoge el IVA a compensar que dejó el de antes, es dinero que nadie reclama; si un 130 resta más de lo que se pagó, falta por
    pagar. Se dice al traerlos, en el trimestre que está por presentar y en el resumen del año. Lo que baila por céntimos, no."""
    from facturas.cuentas import anual

    b = negocio(tmp_path / "bar", [("2026-02-10", 20000), ("2026-05-10", 22000)], [("2026-02-20", 14000), ("2026-05-20", 14000)])
    marcar(b, [del_303(1, "-1.733,66"), del_130(1, "20.000,00", "14.300,00", "1.140,00"), del_303(2, "298,84"), del_130(2, "42.000,00", "28.700,00", "1.519,00", "1.141,00")])
    p = preparar(b, 2026, 3)
    (g, x), = textos(p, "sin todo el IVA a compensar")
    assert g == "revisa" and "El 303 del 2T de 2026" in x and "el del 1T dejó 1.733,66 € y en su casilla 110 hay 0,00 €" in x
    assert not textos(p, "por lo ya pagado ese año")  # un euro arriba o abajo
    assert textos(preparar(b, 2026, 2), "sin todo el IVA a compensar") and not textos(preparar(b, 2026, 1), "sin todo el IVA a compensar")
    a = anual(b, 2026)
    assert [x for _, x in a["graves"] if "sin todo el IVA a compensar" in x] and not [x for _, x in a["graves"] if x.startswith("La liquidación del año no cuadra")]
    b2 = negocio(tmp_path / "sin nada")  # el 390 suma los resultados de antes de compensar: se dice, que la persona conoce el de después
    marcar(b2, [del_303(1, "-80,00"), del_303(2, "300,00", "80,00", "80,00", sale="220,00")])
    no_igual, = [x for _, x in anual(b2, 2026)["graves"] if x.startswith("El 390 no sale igual que los 303 presentados")]
    assert "2T: 300,00 € presentado, antes de restar lo que venía a compensar, 0,00 € aquí" in no_igual and "1T: -80,00 € presentado, 0,00 € aquí" in no_igual
    assert a["390"]["95"] == 298.84 and a["390"]["85"] == 0

    # y al revés: restando más de lo que quedaba, y dos 130 que arrastran la misma diferencia (se dice una vez)
    b = negocio(tmp_path / "otro", [("2026-02-10", 20000), ("2026-05-10", 22000), ("2026-08-10", 24000)], [("2026-02-20", 14000), ("2026-05-20", 14000), ("2026-08-20", 14000)])
    marcar(b, [del_303(1, "-50,00"), del_303(2, "100,00", "80,00", "80,00", sale="20,00"), del_130(1, "20.000,00", "14.300,00", "1.140,00"),
               del_130(2, "42.000,00", "28.700,00", "1.160,00", "1.500,00"), del_130(3, "66.000,00", "43.200,00", "1.900,00", "2.660,00")])
    p = preparar(b, 2026, 4)
    assert [g for g, _ in textos(p, "con más IVA a compensar del que quedaba")] == ["revisa"]
    (g, x), = textos(p, "por lo ya pagado ese año")
    assert g == "ojo" and "El 130 del 2T de 2026 resta 1.500,00 €" in x and "en el justificante de antes hay 1.140,00 €: se pagaron 360,00 € de menos" in x


def test_los_presentados_aqui_salen_encadenados(tmp_path):
    """Los de este programa no se miran: su saldo sale de lo presentado."""
    from facturas.cuentas import presentar

    b = negocio(tmp_path / "bar", [("2026-02-10", 1000), ("2026-05-10", 2000)])
    presentar(b, 2026, 1)
    presentar(b, 2026, 2)
    assert not [x for t in (1, 2, 3) for x in textos(preparar(b, 2026, t), "casilla 110") + textos(preparar(b, 2026, t), "por lo ya pagado")]


@pytest.mark.parametrize("sueldos, dice", [((), "no hay ninguno"), ((1300,), "solo hay 1.300,00 €"), ((1300, 1300, 1400), "")])
def test_los_sueldos_del_111_que_aqui_no_estan(tmp_path, sueldos, dice):
    """El 111 del trimestre declaró tres nóminas y en el libro de gastos faltan: es un gasto que nadie echa de menos. Lo que baila por pagarse al mes siguiente, no."""
    b = negocio(tmp_path / "bar", [("2026-05-10", 22000)])
    h = b.hoja(2026)
    for m, n in enumerate(sueldos, 4):
        apunta(h, "otros", f"2026-{m:02d}-28", nombre="Nómina", importe=str(n), concepto="G04")
    b.guardar_hoja(2026, h | {"version": h["version"] + 1})
    marcar(b, [{"modelo": "111", "año": 2026, "t": 2, "nif": "00000001R", "justificante": "", "casillas": {"01": 1, "02": 4273.5, "03": 213.69, "28": 213.69, "30": 213.69}}])
    avisos = textos(preparar(b, 2026, 3), "declaró 4.273,50 € de sueldos")
    assert [g for g, _ in avisos] == ["revisa"] * bool(dice) and (not dice or dice in avisos[0][1])


def test_por_unos_centimos_no_se_dice_que_no_sale_igual(tmp_path):
    from facturas.cuentas import anual

    b = negocio(tmp_path / "bar", [("2026-02-10", 20000)], [("2026-02-20", 14000)])
    marcar(b, [del_303(1, "1.999,96"), del_130(1, "20.000,00", "14.300,00", "1.140,40")])  # aquí, 2.000,00 y 1.140,00
    p = preparar(b, 2026, 2)
    assert {x["modelo"] for x in p["por_corregir"]} == {"303", "130"} and not textos(p, "no sale igual")
    assert not [x for _, x in anual(b, 2026)["graves"] if "no sale igual" in x]


def test_quien_no_ha_presentado_nada_con_este_puede_venir_de_otro(tmp_path):
    from facturas.presentados import de_otro

    b = negocio(tmp_path / "bar", [("2026-02-10", 20000)])
    assert de_otro(b)
    marcar(b, [de_texto(J303.format(t=1, r="2.000,00"))])
    assert de_otro(b)
    b.cierres = b.cierres | {2026: b.cierres[2026] | {2: {"facturas": [], "303": {}, "130": {}}}}
    assert not de_otro(b)


def en_inicio(b, hoy, t=3):
    from facturas.resumen import ver

    x, = [p for p in ver(b, hoy)["plazos"] if (p["año"], p["t"]) == (2026, t) and "303" in p["modelos"]]
    return x["modelos"], dict(x["importes"]), x["presentado"], x.get("sin_justificante")


def test_lo_que_se_presento_con_el_otro_programa_se_ve_despues(tmp_path):
    """Con los justificantes y sin los libros, «Inicio», el trimestre y la previsión decían que salía a cero: contaban lo que hay aquí, que no es nada, y el día 20 se cobraban 1.019,35 €."""
    from facturas import niveles
    from facturas.cuentas import ver
    from facturas.tesoreria import prevision

    hoy, saldo = date(2026, 10, 12), {"saldo": "5000", "fecha": "2026-10-12"}
    alquiler = {"modelo": "115", "año": 2026, "t": 3, "nif": "00000001R", "justificante": "1150000000003", "casillas": {"01": 1, "02": 600, "03": 114, "05": 114}}
    del_iva = del_303(3, "871,58", "85,52", "85,52", sale="786,06")
    b = negocio(tmp_path / "bar")
    marcar(b, [del_iva, del_130(3, "24.000,00", "20.000,00", "119,29", "400,00"), alquiler])
    assert en_inicio(b, hoy) == (["303", "130", "115"], {"303": 786.06, "130": 119.29, "115": 114}, True, [])
    v = ver(b, 2026, 3)
    assert {m["nombre"]: m["resultado"] for m in v["modelos"]} == {"303": 786.06, "130": 119.29, "115": 114}
    assert all(m["nota"] == "Es lo que se presentó con el otro programa, según su justificante. Con lo que hay aquí no saldría nada que pagar." for m in v["modelos"] if m["nombre"] != "130")
    assert v["de_otro"] == ("El 3T se presentó con otro programa: 303, 786,06 € a pagar; 130, 119,29 € a pagar; 115, 114,00 € a pagar. Para seguir vale eso, aunque aquí salga otra cosa.")
    octubre, *_ = prevision(b, hoy, a_mano=saldo)["meses"]
    assert round(sum(x["importe"] for x in octubre["impuestos"]), 2) == 1019.35 and octubre["saldo"] == 3980.65
    # ya está presentado: no hay nada que mirar «antes de presentar», sino qué falta aquí para el año
    assert not textos({"avisos": [(a["gravedad"], a["texto"]) for a in v["avisos"]]}, "No hay ningún ingreso")
    (g, x), = textos(preparar(b, 2026, 3), "Aquí no hay ninguna venta del 3T de 2026, que se presentó con otro programa")
    assert g == "revisa" and "resúmenes del año y tu renta" in niveles.aviso(x)
    # al compararlo se dice lo que salió, que es lo que la persona conoce, y no la casilla 46
    assert ("ojo", "303 del 3T, 786,06 € presentado y 0,00 € aquí") in [(g, x.partition("carpeta: ")[2].partition("; ")[0]) for g, x in textos(preparar(b, 2026, 3), "no sale igual con lo que hay")]

    # al agente también se le dice: las casillas son las de aquí, a cero
    from facturas.despacho import Despacho
    from facturas.mcp import Servidor
    from test_despacho import _llamar

    d = Despacho(tmp_path / "despacho.json")
    d.alta("bar", b.carpeta)
    assert _llamar(Servidor(d), "borrador_trimestre", cliente="bar", año=2026, trimestre=3)[1]["con_otro_programa"] == v["de_otro"]

    # del que falta su justificante no se dice que saliera a cero
    b = negocio(tmp_path / "otro")
    marcar(b, [del_iva])
    assert en_inicio(b, hoy) == (["303", "130"], {"303": 786.06}, True, ["130"])
    assert [m["nota"][:29] for m in ver(b, 2026, 3)["modelos"]] == ["Es lo que se presentó con el ", "No está su justificante, y no"]
    assert [x for x in prevision(b, hoy, a_mano=saldo)["avisos"] if x.startswith("No está el justificante del 130 del 3T de 2026")]
    assert ver(b, 2026, 2)["de_otro"].startswith("El 2T se dio por presentado con otro programa sin ningún justificante suyo")


def test_lo_que_no_sale_igual_se_dice_con_lo_que_salio(tmp_path):
    """Se compara lo del trimestre (la 46), porque aquí puede faltar lo que venía a compensar; se dice el resultado, con lo mismo a compensar que entonces."""
    from facturas.presentados import distinto

    def dice(ventas, *del_iva):
        b = negocio(tmp_path / f"{ventas}{del_iva[0]}", [("2026-08-10", ventas)] if ventas else ())
        marcar(b, [del_303(3, *del_iva[:-1], sale=del_iva[-1])])
        return [distinto(x) for x in preparar(b, 2026, 3)["por_corregir"] if x["que"] == "303"]
    assert dice(5000, "871,58", "85,52", "85,52", "0,00", "786,06") == ["303 del 3T, 786,06 € presentado y 414,48 € aquí"]
    assert dice(8715.8, "871,58", "85,52", "85,52", "0,00", "786,06") == []
    # si con lo de antes salía a cero de las dos maneras, lo que cambia es lo que se gasta de ello
    assert dice(200, "50,00", "90,00", "50,00", "40,00", "0,00") == ["303 del 3T, 50,00 € presentado y 20,00 € aquí, antes de restar lo que venía a compensar"]
    # a compensar, con lo que venía de antes intacto
    assert dice(0, "-50,00", "0,00", "0,00", "0,00", "-50,00") == ["303 del 3T, -50,00 € presentado y 0,00 € aquí"]


def test_lo_que_se_gano_cuenta_lo_que_presento_el_otro_programa(tmp_path):
    """Con tres trimestres de otro programa y solo sus justificantes, la rebaja del año siguiente salía de lo ganado de octubre a diciembre: 100 € de menos en cada pago de quien ganó 31.000 €."""
    from facturas import cuentas, sustitutivas
    from test_rectificar import entra

    b = negocio(tmp_path / "bar", [("2026-11-15", 24000)], [("2026-11-20", 14000)])
    marcar(b, [de_texto(J303.format(t=int(t[0]), r="900,00")) for t, _ in JUSTIFICANTES] + [del_130(*x) for _, x in JUSTIFICANTES])
    cuentas.presentar(b, 2026, 4)
    p = preparar(b, 2027, 1)
    assert p["solos"]["beneficio_anterior"] == b.cierres[2026][4]["130"]["03"] == 31000 and p["modelos"][0][1]["13"] == 0 and not textos(p, "El beneficio de 2026")
    entra(b, "T-1", "2026-12-20", 25000)  # y con lo que llega tarde
    p = preparar(b, 2027, 1)
    (g, x), = textos(p, "El beneficio de 2026")
    assert p["solos"]["beneficio_anterior"] == 8100 and p["modelos"][0][1]["13"] == 100 and "sale del pago a cuenta de su 4.º trimestre, con lo que ha cambiado" in x  # 34.000 − 25.000, menos el 10 %
    # de esa renta no se guarda lo que sale aquí, que no es la del año: al traer los libros no es que haya cambiado
    cuentas.presentar_aparte(b, 2026, ["100"], hoy=date(2027, 5, 3))
    h = b.hoja(2026)
    for mes, base in ((2, "20000"), (5, "22000"), (8, "24000")):
        apunta(h, "ingresos", f"2026-{mes:02d}-10", nombre="Caja", base=base, tipo="10")
        apunta(h, "otros", f"2026-{mes:02d}-20", nombre="Alquiler", importe="14000", concepto="G08")
    b.guardar_hoja(2026, h | {"version": h["version"] + 1})
    x, = [x for x in cuentas.anual(b, 2026)["sustituir"] if x["modelo"] == "100"]
    assert x["sin_foto"] and not x["filas"] and not sustitutivas.pendientes(b, 2026)


def test_lo_que_gano_cada_comunero_tambien(tmp_path):
    from facturas import cuentas

    b = negocio(tmp_path / "cb", [("2026-11-15", 24000)], [("2026-11-20", 14000)], forma="atribucion")
    b.negocio = {"nombre": "Bar CB", "nif": "E00000019"}
    h = b.hoja(2026)
    personas = [{"nif": "00000001R", "nombre": "Uno, Ana", "parte": "50"}, {"nif": "00000002W", "nombre": "Dos, Luz", "parte": "50"}]
    b.guardar_hoja(2026, h | {"participes": personas, "version": h["version"] + 1})
    marcar(b, [del_130(3, "33.000,00", "21.600,00", "950,00", "1.330,00", nif=x["nif"]) for x in personas])
    cuentas.presentar(b, 2026, 4)
    assert preparar(b, 2027, 1)["solos"]["participes"] == {"00000001R": 15300, "00000002W": 15300}  # y no los 4.500 € de octubre a diciembre
