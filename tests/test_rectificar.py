"""Corregir lo ya presentado: la autoliquidación rectificativa del 303, las complementarias y la solicitud de rectificación. Datos inventados."""
import re
from datetime import date

import pytest
from test_pantalla import meter

from facturas import cuentas, no_periodica, niveles, partidas, rectificar, renta
from facturas import ficheros_aeat as F
from facturas.bandeja import Bandeja
from facturas.libros import RESULTADO

CUENTA = "ES9121000418450200051332"
DIA = date(2026, 9, 1)  # con los plazos del 1T y del 2T pasados
N303, N303B, N130, N111 = "3030000000011", "3030000000020", "1300000000013", "1110000000015"  # números de justificante inventados


def entra(b, numero, fecha, base, nif="B00000018", tipo=21, retencion=0, emisor="Proveedor Inventado SL"):
    cuota = round(base * tipo / 100, 2)
    d = {"emisor": emisor, "nif_emisor": nif, "numero_factura": numero, "fecha": fecha, "iva": [{"tipo": tipo, "base": base, "cuota": cuota}],
         "recargo": 0, "retencion": retencion, "total": round(base + cuota - retencion, 2)}
    clave = meter(b, numero, d)
    b.decidir(clave, "aprobada", d)
    return clave


def venta(fecha, base, numero="", retencion="", tipo=21):
    return {"fecha": fecha, "numero": numero or f"V-{fecha}-{base}", "hasta": "", "nif": "", "nombre": "Cliente Inventado", "base": str(base), "tipo": str(tipo), "cuota": "",
            "retencion": str(retencion)}


def escribe(b, t, ventas=None, otros=None, **datos):
    """Cambia lo escrito a mano de un trimestre, como en la pantalla."""
    h = b.hoja(2026)
    cuentas.guardar(b, 2026, t, h["version"], {
        "ingresos": h["ingresos"].get(str(t), []) if ventas is None else [venta(*v) for v in ventas], "otros": h["otros"].get(str(t), []) if otros is None else otros,
        "tratos": h["tratos"], "datos": {"beneficio_anterior": "20000"} | h["datos"] | datos})


def negocio(carpeta, ventas, compras=(), nombre="Inventada Prueba, Rosa", **datos):
    b = Bandeja(carpeta)
    b.negocio = {"nombre": "Negocio Inventado", "nif": "00000001R"}
    cuentas.guardar_terceros(b, 0, {}, {"nombre": nombre, "telefono": "600000000", "contacto": "Rosa Inventada"})
    for i, (fecha, base) in enumerate(compras):
        entra(b, f"C-{i}", fecha, base)
    for t in range(1, 5):
        escribe(b, t, [v for v in ventas if (int(v[0][5:7]) - 1) // 3 + 1 == t], **datos)
    return b


@pytest.fixture
def b(tmp_path):
    """Dos trimestres presentados: el 1.º, 1.260,00 € de IVA y 1.140,00 € del 130; el 2.º, 840,00 € y 760,00 €."""
    b = negocio(tmp_path / "b", [("2026-02-10", 10000), ("2026-05-10", 8000)], [("2026-01-15", 4000), ("2026-04-15", 4000)])
    cuentas.presentar(b, 2026, 2)
    assert [b.cierres[2026][t]["303"]["71"] for t in (1, 2)] == [1260, 840] and [b.cierres[2026][t]["130"]["19"] for t in (1, 2)] == [1140, 760]
    return b


def lista(b, t=4, sin=("sola",)):
    """[(qué, clase, era, es, espera)] de lo que hay que corregir."""
    return [(x["que"], x["clase"], x["era"], x["es"], x["espera"]) for x in cuentas.preparar(b, 2026, t)["por_corregir"] if x["clase"] not in sin]


def por_corregir(b, t, que, hoy=None):
    """Lo que enseña la pantalla de una de las declaraciones por corregir de ese trimestre."""
    return next(x for x in rectificar.ver(b, 2026, t, cuentas.preparar(b, 2026, t), hoy)["por"] if x["que"] == que)


def avisos(b, t, que="«Corregir lo presentado»"):
    dichos = [(g, x) for g, x in cuentas.preparar(b, 2026, t)["avisos"] if que in x]
    assert all(niveles.aviso(x) != x for _, x in dichos), dichos  # en los niveles llanos, sin jerga
    return dichos


def datos(b, i):
    return next(x["datos"] for x in b.todas() if x["id"] == i)


def casillas(r):
    return {k: n for k, _, n in r["casillas"]}


def leido(f, modelo, año=2026):
    return F.leer(f.read_bytes().decode("iso-8859-15"), modelo, año)


# ---------------------------------------------------------------- las casillas del final de una rectificativa


def _version(c69, c73=0, c111=0, devuelta=False):
    return {"69": c69, "73": c73, "111": c111, "devuelta": devuelta}


@pytest.mark.parametrize("ahora, pide, antes, sale", [
    # los ejemplos del Manual práctico de IVA 2026 de la AEAT (capítulo 8, «Modelo 303. Autoliquidación rectificativa»)
    (2200, False, [_version(1500)], {"70": 1500, "71": 700}),
    (1200, False, [_version(1500)], {"70": 1500, "71": -300, "111": 300}),
    (-6300, True, [_version(-4200, 4200, devuelta=True)], {"109": 4200, "71": -2100, "73": 2100}),
    (-6300, True, [_version(-4200, 4200)], {"71": -6300, "73": 6300}),
    (-1680, True, [_version(-2100, 2100, devuelta=True)], {"109": 2100, "71": 420}),
    (-1680, True, [_version(-2100, 2100)], {"71": -1680, "73": 1680}),
    (-18375, False, [_version(-10500)], {"71": -18375, "72": 18375}),
    (-6300, False, [_version(-10500)], {"71": -6300, "72": 6300}),
    # la segunda rectificativa: cuenta la última que tiene efectos
    (-500, True, [_version(1000)], {"70": 1000, "71": -1500, "73": 500, "111": 1000}),
    (-800, True, [_version(1000), _version(-500, 500, 1000, True)], {"109": 500, "71": -300, "73": 300}),
    (-800, True, [_version(1000), _version(-500, 500, 1000)], {"70": 1000, "71": -1800, "73": 800, "111": 1000}),
    (200, True, [_version(1000)], {"70": 1000, "71": -800, "111": 800}),
    (-300, True, [_version(1000), _version(200, 0, 800, True)], {"70": 200, "71": -500, "111": 200, "73": 300}),
    (-300, True, [_version(1000), _version(200, 0, 800)], {"70": 1000, "71": -1300, "111": 1000, "73": 300}),
    # de lo que salió a pagar, a un saldo que se queda a compensar
    (-500, False, [_version(1000)], {"70": 1000, "71": -1500, "72": 500, "111": 1000}),
])
def test_los_ejemplos_del_manual_de_la_aeat(ahora, pide, antes, sale):
    r = rectificar.del_303({"71": ahora, "73": -ahora if pide and ahora < 0 else 0}, antes)
    assert {k: v for k, v in r.items() if v and k != "69"} == sale and r["69"] == ahora
    assert round(r["71"] + r["111"] + r["72"] + r["73"], 2) == max(0, r["71"])


@pytest.mark.parametrize("dia, pct", [("2026-04-20", None), ("2026-04-21", 1), ("2026-05-20", 1), ("2026-05-21", 2), ("2026-07-21", 4), ("2027-04-20", 12), ("2027-04-21", 15)])
def test_el_recargo_por_presentar_tarde(dia, pct):
    """El 1 % y otro por cada mes completo; desde los doce, el 15 %; con una cuarta parte menos si se paga a tiempo (art. 27 de la LGT)."""
    r = rectificar.recargo(1000, date(2026, 4, 20), date.fromisoformat(dia))
    assert (r and (r["pct"], r["importe"], r["reducido"], r["intereses"])) == (pct and (pct, pct * 10, pct * 7.5, pct == 15))
    assert rectificar.recargo(0, date(2026, 4, 20), date(2026, 9, 1)) is None


# ---------------------------------------------------------------- el 303


def test_sin_tocar_nada_no_hay_nada_que_corregir(b):
    assert lista(b, sin=()) == [] and avisos(b, 3) == [] and rectificar.pendientes(b, 2026) == []
    assert cuentas.ver(b, 2026, 1)["corregir"] == {"por": [], "otros": [], "hechas": []}
    with pytest.raises(rectificar.NoSePuede, match="ya no hay que corregirlo"):
        rectificar.fichero(b, 2026, 1, "303")


def test_una_venta_que_faltaba(b):
    """El 303 sale a pagar más: la rectificativa lleva todo otra vez y resta lo que ya salió a pagar. El 130, con una complementaria."""
    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 1000)])
    assert lista(b) == [("303", "rectificativa", 1260, 1470, ""), ("130", "complementaria", 1140, 1330, ""), ("130", "complementaria", 760, 950, "130 del 1.º trimestre")]
    assert [x for g, x in avisos(b, 3) if g == "antes"] == [  # uno por trimestre
        "Del 1.º trimestre, ya presentado, ahora no salen igual el 303 (1.260,00 € presentado, 1.470,00 € ahora) y el 130 (1.140,00 € presentado, 1.330,00 € ahora). Algo se ha "
        "tocado después. Si lo de ahora es lo bueno, se corrigen una a una: en el 1T, en «Corregir lo presentado».",
        "El 130 del 2.º trimestre ya se presentó y ahora sale distinto: 760,00 € presentado, 950,00 € ahora. Algo se ha tocado después. Si lo de ahora es lo bueno, se corrige después "
        "del 130 del 1.º trimestre, que cambia lo de este: en el 2T, en «Corregir lo presentado»."]
    por = {x["que"]: x for x in cuentas.ver(b, 2026, 1)["corregir"]["por"]}
    assert [(c["casilla"], c["texto"], c["era"], c["es"]) for c in por["303"]["cambia"]] == [
        ("07", "Ventas al 21 %: base", 10000, 11000), ("09", "Ventas al 21 %: IVA", 2100, 2310), ("27", "Total IVA cobrado", 2100, 2310), ("46", "Diferencia", 1260, 1470),
        ("71", "Resultado", 1260, 1470)]
    with pytest.raises(rectificar.NoSePuede, match="13 cifras y empieza por 303"):
        rectificar.fichero(b, 2026, 1, "303", {"justificante": N130}, hoy=DIA)
    f, r = rectificar.fichero(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)
    assert f.name == "2026_1T_rectificativa_303.txt" and casillas(r) == {"69": 1470, "70": 1260, "71": 210} and (r["pagar"], r["devolver"]) == (210, 0)
    # del 20 de abril al 1 de septiembre hay cuatro meses completos: el 5 %
    assert r["recargo"] == {"pct": 5, "importe": 10.5, "reducido": 7.88, "intereses": False}
    campos, c = leido(f, "303")
    assert {k: c[k] for k in ("07", "09", "46", "69", "70", "109", "71", "111")} == {"07": 11000, "09": 2310, "46": 1470, "69": 1470, "70": 1260, "109": 0, "71": 210, "111": 0}
    assert [campos["DP30303", n] for n in (30, 31, 32, 33, 35, 36)] == [" ", "X", N303, " ", "X", " "] and campos["DP30301", 6] == "I" and not campos["DP303DID", 6].strip()
    # y el 130
    f, r = rectificar.fichero(b, 2026, 1, "130", {"justificante": N130}, hoy=DIA)
    campos, c = leido(f, "130")
    assert f.name == "2026_1T_complementaria_130.txt" and (c["17"], c["18"], c["19"]) == (1330, 1140, 190) and r["pagar"] == 190
    assert [campos["DR 13001", n] for n in (6, 31, 32)] == ["I", "X", N130]
    with pytest.raises(rectificar.NoSePuede, match="Corrige antes el 130 del 1.º trimestre"):
        rectificar.fichero(b, 2026, 2, "130", {"justificante": N130})


def test_presentada_vale_lo_de_ahora_y_se_puede_deshacer(b):
    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 1000)])
    antes = b.cierres
    x = rectificar.presentada(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)
    assert (x["dia"], x["justificante"], x["pagar"], x["70"], x["71"]) == ("2026-09-01", N303, 210, 1260, 210)
    rectificar.presentada(b, 2026, 1, "130", {"justificante": N130}, hoy=DIA)
    # lo pagado de más en el 1T se resta en el 2T, que vuelve a salir como se presentó
    assert lista(b, sin=()) == [] and avisos(b, 3) == [] and cuentas.preparar(b, 2026, 2)["modelos"][1][1]["05"] == 1330
    c = b.cierres[2026][1]
    assert c["303"]["71"] == 1470 and "70" not in c["303"] and c["130"]["19"] == 1330 and "18" not in c["130"]  # las de siempre, no las de la corrección
    assert renta._pagos(cuentas.preparar(b, 2026, 2))[0] == 1330 + 760
    hechas = cuentas.ver(b, 2026, 1)["corregir"]["hechas"]
    assert [(h["dicho"], h["clase"], h["pagar"], h["ultima"]) for h in hechas] == [("130 del 1.º trimestre", "complementaria", 190, True), ("303 del 1.º trimestre", "rectificativa", 210, True)]
    # con correcciones no se quita la marca: se perdería lo que se presentó cada vez
    cuentas.deshacer_presentado(b, 2026, 2)
    with pytest.raises(rectificar.NoSePuede, match="deshaz antes sus correcciones"):
        cuentas.deshacer_presentado(b, 2026, 1)
    for que in ("130", "303"):
        rectificar.deshacer(b, 2026, 1, que)
    assert b.cierres[2026][1] == antes[2026][1]
    with pytest.raises(rectificar.NoSePuede, match="ya no está"):
        rectificar.deshacer(b, 2026, 1, "303")


def test_lo_que_se_presento_ya_llevaba_lo_de_ahora(b):
    """Se cambió a mano en la sede al presentarlo y se ha escrito aquí después: no hay nada que corregir, y se dice."""
    escribe(b, 1, [("2026-02-10", 9000)])
    for que in ("303", "130"):  # también lo que ha salido menor y no hace falta presentar
        x = rectificar.presentada(b, 2026, 1, que, hoy=DIA, igual=True)
        assert (x["clase"], x["pagar"], x["devolver"]) == ("igual", 0, 0)
    assert lista(b, sin=()) == [] and b.cierres[2026][1]["303"]["71"] == 1050 and b.cierres[2026][1]["130"]["19"] == 950
    # lo que venga después se compara con eso, que es lo que se presentó
    escribe(b, 1, [("2026-02-10", 9500)])
    assert casillas(rectificar.fichero(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)[1]) == {"69": 1155, "70": 1050, "71": 105}
    rectificar.deshacer(b, 2026, 1, "303")
    assert b.cierres[2026][1]["303"]["71"] == 1260
    # y después de una corrección, es la corrección la que ya lo llevaba
    rectificar.presentada(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)
    assert b.cierres[2026][1]["303"]["71"] == 1155 and b.cierres[2026][1]["corregido"][-1]["111"] == 105
    escribe(b, 1, [("2026-02-10", 9800)])
    rectificar.presentada(b, 2026, 1, "303", hoy=DIA, igual=True)
    escribe(b, 1, [("2026-02-10", 9900)])
    casos = {k: {c: n for c, _, n in v["casillas"]} for k, v in por_corregir(b, 1, "303")["casos"].items()}  # 1.260,00 pagados; con 9.800, 1.218,00
    assert casos == {"si": {"69": 1239, "70": 1218, "71": 21}, "no": {"69": 1239, "70": 1260, "71": -21, "111": 21}}


def test_una_venta_de_mas_devuelve_lo_pagado(b):
    """A pagar menos: lo que sobra va en la 111, que pide la cuenta; del 130 no hay que presentar nada, porque el siguiente ya lo resta."""
    escribe(b, 1, [("2026-02-10", 9000)])
    assert lista(b, sin=()) == [("303", "rectificativa", 1260, 1050, ""), ("130", "sola", 1140, 950, ""), ("130", "sola", 760, 570, "")]
    assert [g for g, x in avisos(b, 1, "No hace falta presentar nada")] == ["ojo"] and [g for g, x in avisos(b, 3, "No hace falta presentar nada")] == ["ojo", "ojo"]
    with pytest.raises(rectificar.NoSePuede, match="la cuenta .IBAN. para la devolución"):
        rectificar.fichero(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)
    f, r = rectificar.fichero(b, 2026, 1, "303", {"justificante": N303, "iban": CUENTA}, hoy=DIA)
    campos, c = leido(f, "303")
    assert (c["69"], c["70"], c["71"], c["111"]) == (1050, 1260, -210, 210) and (r["pagar"], r["devolver"], r["recargo"]) == (0, 210, None)
    # el tipo es el de lo que queda sin la 111 (nota 1 del diseño): nada; pero la cuenta hace falta (nota 3 de la última página)
    assert campos["DP30301", 6] == "N" and campos["DP303DID", 6].strip() == CUENTA and campos["DP303DID", 11] == "1"
    assert any("hazle una factura rectificativa en «Emitir»" in x for x in por_corregir(b, 1, "303")["notas"])
    x = por_corregir(b, 1, "130")
    assert (x["clase"], x["fichero"], x["justificante"]) == ("sola", False, False) and "lo que se pagó de más se descuenta en el siguiente" in x["que_hacer"]
    rectificar.presentada(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)
    # una segunda: ya hay que decir si aquella devolución ha llegado
    escribe(b, 1, [("2026-02-10", 9500)])
    x = por_corregir(b, 1, "303")
    assert x["pregunta"] and {k: {c: n for c, _, n in v["casillas"]} for k, v in x["casos"].items()} == {
        "si": {"69": 1155, "70": 1050, "71": 105}, "no": {"69": 1155, "70": 1260, "71": -105, "111": 105}}
    with pytest.raises(rectificar.NoSePuede, match="si Hacienda ya ha devuelto"):
        rectificar.presentada(b, 2026, 1, "303", {"justificante": N303B}, hoy=DIA)
    assert rectificar.presentada(b, 2026, 1, "303", {"justificante": N303B, "devuelta": True}, hoy=DIA)["71"] == 105
    assert [h["ultima"] for h in cuentas.ver(b, 2026, 1)["corregir"]["hechas"]] == [True, False]


def test_domiciliada_y_todavia_en_plazo(b):
    """Si lo presentado se cobra en la cuenta y aún no ha llegado el día, la rectificativa a la baja cambia ese cargo: sin devolución ni cuenta."""
    escribe(b, 2, [("2026-05-10", 7000)])
    en_plazo, tarde = date(2026, 7, 10), date(2026, 7, 16)  # el 2T se presenta hasta el 20 de julio, y se domicilia hasta el 15
    assert [por_corregir(b, 2, "303", d)["domiciliada"] for d in (en_plazo, tarde)] == [True, False]
    f, r = rectificar.fichero(b, 2026, 2, "303", {"justificante": N303, "domiciliada": True}, hoy=en_plazo)
    campos, c = leido(f, "303")
    assert campos["DP30303", 33] == "X" and not campos["DP303DID", 6].strip() and c["111"] == 210 and r["devolver"] == 0
    with pytest.raises(rectificar.NoSePuede, match="IBAN"):
        rectificar.fichero(b, 2026, 2, "303", {"justificante": N303, "domiciliada": True}, hoy=tarde)


def test_desde_2027_lo_domiciliado_se_da_de_baja(tmp_path):
    """El diseño de 2027: el cargo de antes se da de baja entero y se paga (o se vuelve a domiciliar) todo lo de ahora. La 70 es lo que salió a pagar (A) menos
    lo domiciliado (B): cero. Sin domiciliar, como siempre."""
    b = Bandeja(tmp_path / "b")
    b.negocio = {"nombre": "Negocio Inventado", "nif": "00000001R"}
    cuentas.guardar_terceros(b, 0, {}, {"nombre": "Inventada Prueba, Rosa", "telefono": "600000000", "contacto": "Rosa Inventada"})

    def ventas(base):
        h = b.hoja(2027)
        cuentas.guardar(b, 2027, 1, h.get("version", 0), {"ingresos": [venta("2027-02-10", base)], "otros": [], "tratos": {}, "datos": {"beneficio_anterior": "20000"}})

    ventas(10000)
    cuentas.presentar(b, 2027, 1)
    ventas(9000)
    dice, en_plazo, tarde = {"justificante": N303, "iban": CUENTA}, date(2027, 4, 10), date(2027, 5, 10)
    d = {c["desc"]: c["n"] for c in next(p for p in F.diseño("303", 2027)["paginas"] if p["hoja"] == "DP30303")["campos"]}
    del_diseño = lambda campos, desc: campos["DP30303", next(n for x, n in d.items() if desc in x)].strip()  # noqa: E731
    f, r = rectificar.fichero(b, 2027, 1, "303", dice, hoy=tarde)
    campos, c = leido(f, "303", 2027)
    assert [c.get(k, 0) for k in ("69", "70", "71", "111")] == [1890, 2100, -210, 210] and r["devolver"] == 210
    assert [del_diseño(campos, x) for x in ("- Autoliquidación rectificativa", "Número justificante", "solicito dar de baja", "Rectificaciones (excepto", "Discrepancia", "Sin actividad")] == [
        "X", N303, "", "X", "", ""]
    assert del_diseño(campos, "(A)") == del_diseño(campos, "(B)") == "0" * 17
    x, = [x for x in rectificar.ver(b, 2027, 1, cuentas.preparar(b, 2027, 1), hoy=en_plazo)["por"] if x["que"] == "303"]
    assert x["domiciliada"] and [k for k, _, _ in x["casos"][""]["casillas"]] == ["69", "70", "71", "111"]
    assert [(k, n) for k, _, n in x["casos"]["domiciliada"]["casillas"]] == [("69", 1890), ("71", 1890)] and x["casos"]["domiciliada"]["pagar"] == 1890
    assert "domiciliada" not in rectificar.ver(b, 2027, 1, cuentas.preparar(b, 2027, 1), hoy=tarde)["por"][0]["casos"]
    f, r = rectificar.fichero(b, 2027, 1, "303", dice | {"domiciliada": True}, hoy=en_plazo)
    campos, c = leido(f, "303", 2027)
    assert [c.get(k, 0) for k in ("69", "70", "71", "111")] == [1890, 0, 1890, 0] and (r["pagar"], r["devolver"]) == (1890, 0)
    assert del_diseño(campos, "solicito dar de baja") == "X" and del_diseño(campos, "(A)") == del_diseño(campos, "(B)") == "210000".rjust(17, "0")
    rectificar.presentada(b, 2027, 1, "303", dice | {"domiciliada": True}, hoy=en_plazo)
    paga = rectificar.dinero(b.cierres[2027][1], "303")
    assert paga["pagar"] == 0 and paga["despues"] == [{"dia": "2027-04-10", "pagar": 1890, "devolver": 0, "de_mas": 0}]
    ventas(9500)  # y otra detrás: ya hay 1.890 pagados
    assert rectificar.fichero(b, 2027, 1, "303", dice | {"justificante": N303B}, hoy=tarde)[1]["pagar"] == 105


def test_lo_que_queda_a_compensar_cambia_el_siguiente(tmp_path):
    """El 1T a compensar 1.890,00 €; el 2T lo resta. Al corregir el 1T cambia lo que llega al 2T, y hay que corregir también ese, detrás."""
    b = negocio(tmp_path / "b", [("2026-02-10", 1000), ("2026-05-10", 12000)], [("2026-01-15", 10000)])
    cuentas.presentar(b, 2026, 2)
    assert (b.cierres[2026][1]["303"]["71"], b.cierres[2026][2]["303"]["71"]) == (-1890, 630)
    escribe(b, 1, [("2026-02-10", 1000), ("2026-02-11", 1000)])
    escribe(b, 2, [("2026-05-10", 12000), ("2026-05-11", 1000)])
    assert [x for x in lista(b) if x[0] == "303"] == [("303", "rectificativa", -1890, -1680, ""), ("303", "rectificativa", 630, 840, "303 del 1.º trimestre")]
    assert "el 303 (630,00 € presentado, 840,00 € ahora)" in avisos(b, 3, "Del 2.º trimestre")[0][1]
    assert por_corregir(b, 2, "303")["espera"] == "303 del 1.º trimestre"
    f, r = rectificar.fichero(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)
    campos, c = leido(f, "303")
    assert (c["69"], c["70"], c["109"], c["71"], c["111"]) == (-1680, 0, 0, -1680, 0) and campos["DP30301", 6] == "C" and r["compensar"] == 1680 and not r["cuenta"]
    rectificar.presentada(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)
    assert [x for x in lista(b) if x[0] == "303"] == [("303", "rectificativa", 630, 1050, "")]  # 210 de la venta y 210 que ya no se restan
    assert casillas(rectificar.fichero(b, 2026, 2, "303", {"justificante": N303B}, hoy=DIA)[1]) == {"69": 1050, "70": 630, "71": 420}


def test_lo_que_no_cambia_lo_que_se_paga_solo_se_dice_en_su_trimestre(b):
    """Una venta que era exenta y estaba como exportación: el 303 sale igual. Se puede corregir, y no se recuerda en los demás."""
    sin_iva = {**venta("2026-03-01", 500, "E-1"), "tipo": "0", "causa": "E1"}
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"ingresos": h["ingresos"] | {"1": h["ingresos"]["1"] + [{**sin_iva, "causa": "E2"}]}, "version": h["version"] + 1})
    x = next(x for x in cuentas.preparar(b, 2026, 1)["por_corregir"] if x["que"] == "303")
    assert x["era"] == x["es"] == 1260 and [c for c, _, _ in x["cambia"]] == ["60"] and not [a for _, a in avisos(b, 2) if "303" in a]
    assert casillas(rectificar.fichero(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)[1]) == {"69": 1260, "70": 1260, "71": 0}
    assert [x["que"] for x in rectificar.pendientes(b, 2026)] == ["130", "130"]


def test_el_ultimo_del_año_con_la_devolucion_pedida(tmp_path):
    """El 303 del 4T pidió 4.200,00 €: según hayan llegado o no, la rectificativa es otra."""
    b = negocio(tmp_path / "b", [("2026-11-10", 1000)], [("2026-10-15", 21000)], devolucion=CUENTA)
    cuentas.presentar(b, 2026, 4, con_390=True)
    assert b.cierres[2026][4]["303"]["73"] == 4200
    escribe(b, 4, [("2026-11-10", 1000), ("2026-11-11", 2000)])
    x = next(x for x in cuentas.ver(b, 2026, 4)["corregir"]["por"] if x["que"] == "303")
    assert x["pregunta"] and {k: {c: n for c, _, n in v["casillas"]} for k, v in x["casos"].items()} == {
        "si": {"69": -3780, "109": 4200, "71": 420}, "no": {"69": -3780, "71": -3780, "73": 3780}} and "se cambia en «Año»" in x["notas"][0]
    for si, tipo, c71 in ((True, "I", 420), (False, "D", -3780)):
        f, r = rectificar.fichero(b, 2026, 4, "303", {"justificante": N303, "devuelta": si, "iban": CUENTA}, hoy=date(2027, 3, 1))
        campos, c = leido(f, "303")
        assert campos["DP30301", 6] == tipo and c["71"] == c71 and bool(campos["DP303DID", 6].strip()) is not si
    rectificar.presentada(b, 2026, 4, "303", {"justificante": N303, "devuelta": True}, hoy=date(2027, 3, 1))
    assert b.cierres[2026][4]["303"]["73"] == 3780 and not [x for x in lista(b) if x[0] == "303"]


def test_un_ultimo_303_a_pagar_no_eligio_nada_de_la_devolucion(tmp_path):
    """Con la cuenta escrita en «Datos del año» y el 4T a pagar, salía que se había presentado «sin pedir la devolución»."""
    b = negocio(tmp_path / "b", [("2026-11-10", 5000)], [("2026-10-15", 1000)], devolucion=CUENTA)
    cuentas.presentar(b, 2026, 4)
    assert b.cierres[2026][4]["303"]["71"] == 840 and not [x for _, x in cuentas.preparar(b, 2026, 4)["avisos"] if "se marcó como presentado" in x]
    # y si al corregirlo sale a favor, entonces sí se pide con esa cuenta
    escribe(b, 4, [])
    r = rectificar.fichero(b, 2026, 4, "303", {"justificante": N303, "iban": CUENTA}, hoy=date(2027, 3, 1))[1]
    assert casillas(r) == {"69": -210, "70": 840, "71": -1050, "111": 840, "73": 210}


def test_cada_mes_con_el_sii(tmp_path):
    b = negocio(tmp_path / "b", [("2026-01-10", 10000), ("2026-02-10", 10000)], sii="1")
    cuentas.presentar_mes(b, 2026, "02")
    escribe(b, 1, [("2026-01-10", 10000), ("2026-01-28", 1000), ("2026-02-10", 10000)])
    assert lista(b, 1) == [("303:01", "rectificativa", 2100, 2310, "")]
    f, r = rectificar.fichero(b, 2026, 1, "303:01", {"justificante": N303}, hoy=DIA)
    campos, c = leido(f, "303")
    assert f.name == "2026_01_rectificativa_303.txt" and campos["DP30301", 10] == "01" and (c["70"], c["71"]) == (2100, 210)
    assert r["recargo"]["pct"] == 6  # enero se presenta hasta el 2 de marzo: cinco meses completos (el sexto acaba al día siguiente)
    rectificar.presentada(b, 2026, 1, "303:01", {"justificante": N303}, hoy=DIA)
    assert lista(b, 1) == [] and len(b.meses_303[2026]["01"]["lineas"]) == 2
    assert [h["dicho"] for h in cuentas.ver(b, 2026, 1)["corregir"]["hechas"]] == ["303 de enero"]
    cuentas.deshacer_mes(b, 2026, "02")
    with pytest.raises(rectificar.NoSePuede, match="El 303 de enero tiene declaraciones corregidas"):
        cuentas.deshacer_mes(b, 2026, "01")
    rectificar.deshacer(b, 2026, 1, "303:01")
    assert len(b.meses_303[2026]["01"]["lineas"]) == 1 and lista(b, 1) == [("303:01", "rectificativa", 2100, 2310, "")]


# ---------------------------------------------------------------- en la contabilidad: lo que se pagó entonces y lo que se paga al corregir


def banco(b, *movimientos):
    from facturas.banco import Banco

    lineas = [f"{fecha};{texto};{importe};" for fecha, texto, importe in movimientos]
    Banco(b).meter(f"e{len(b.todas())}{len(lineas)}.csv", ("Fecha;Concepto;Importe;Saldo\n" + "\n".join(lineas) + "\n").encode())


def saldos(b, año=2026):
    """{cuenta: saldo al acabar el año} de las de Hacienda, y los conceptos de los pagos."""
    r, sale = partidas.llevar(b, año), {}
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    for a in r["asientos"]:
        for x in a["apuntes"] if a["orden"] < 10 else ():
            if x["cuenta"] in ("4700", "4709", "4750", "4751", "555"):
                sale[x["cuenta"]] = round(sale.get(x["cuenta"], 0) + x["debe"] - x["haber"], 2)
    return {c: n for c, n in sale.items() if n}, [a["concepto"].split(" (")[0] for a in r["asientos"] if a["concepto"].startswith("Pago: ")]


def test_el_banco_paga_lo_que_se_presento_y_luego_la_diferencia(b):
    """Al cambiar algo de un trimestre presentado, el cargo de entonces ya no casaba con lo que tocaba y se quedaba «sin explicar»."""
    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 1000)])
    banco(b, ("20/04/2026", "AEAT MODELO 303", "-1260,00"), ("20/04/2026", "AEAT MODELO 130", "-1140,00"), ("20/07/2026", "AEAT MODELO 303", "-840,00"),
          ("31/08/2026", "AEAT 303 RECTIFICATIVA", "-210,00"), ("31/08/2026", "AEAT 130 COMPLEMENTARIA", "-190,00"))
    assert saldos(b) == ({"4750": -210, "555": 400}, ["Pago: IVA del 1T", "Pago: 130 del 1T", "Pago: IVA del 2T"])  # sin corregir aún
    rectificar.presentada(b, 2026, 1, "303", {"justificante": N303}, hoy=DIA)
    rectificar.presentada(b, 2026, 1, "130", {"justificante": N130}, hoy=DIA)
    assert saldos(b) == ({}, ["Pago: IVA del 1T", "Pago: 130 del 1T", "Pago: IVA del 2T", "Pago: corrección del 303 del 1.º trimestre de 2026",
                              "Pago: corrección del 130 del 1.º trimestre de 2026"])


def test_lo_que_hacienda_devuelve_de_una_correccion(b):
    escribe(b, 1, [("2026-02-10", 9000)])
    banco(b, ("20/04/2026", "AEAT MODELO 303", "-1260,00"), ("20/07/2026", "AEAT MODELO 303", "-840,00"))
    assert saldos(b)[0] == {"4750": 210}  # se pagó de más, y aún no se ha pedido
    rectificar.presentada(b, 2026, 1, "303", {"justificante": N303, "iban": CUENTA}, hoy=DIA)
    assert saldos(b)[0] == {"4709": 210}  # la debe Hacienda
    banco(b, ("20/04/2026", "AEAT MODELO 303", "-1260,00"), ("20/07/2026", "AEAT MODELO 303", "-840,00"), ("15/10/2026", "DEVOLUCION TRIBUTARIA AEAT", "210,00"))
    assert saldos(b)[0] == {}


def test_cada_retencion_con_su_cargo_y_su_correccion(tmp_path):
    """El 111 y el 115 se pagan por separado (antes se esperaba un cargo con la suma), y la de más se pide."""
    b = negocio(tmp_path / "b", [("2026-02-10", 5000)])
    entra(b, "G-1", "2026-02-01", 1000, retencion=150)
    entra(b, "L-1", "2026-02-01", 1000, "F00000018", retencion=190, emisor="Locales Inventados")
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"tratos": {"F00000018": {"concepto": "G12", "iva": "", "gasto": "", "base": ""}}, "version": h["version"] + 1})
    cuentas.presentar(b, 2026, 1)
    assert [b.cierres[2026][1][m][RESULTADO[m]] for m in ("303", "111", "115")] == [630, 150, 190]
    movimientos = [("20/04/2026", "AEAT MODELO 303", "-630,00"), ("20/04/2026", "AEAT MODELO 111", "-150,00"), ("20/04/2026", "AEAT MODELO 115", "-190,00")]
    banco(b, *movimientos)
    assert saldos(b) == ({}, ["Pago: IVA del 1T", "Pago: retenciones del 1T", "Pago: retenciones del 1T"])
    i = next(x["id"] for x in b.todas() if x["datos"]["numero_factura"] == "G-1")
    b.decidir(i, "aprobada", datos(b, i) | {"retencion": 70, "total": 1140})
    rectificar.presentada(b, 2026, 1, "111", {}, hoy=DIA)
    assert saldos(b)[0] == {"4709": 80}
    b.decidir(i, "aprobada", datos(b, i) | {"retencion": 190, "total": 1020})  # y al final era el 19 %
    rectificar.presentada(b, 2026, 1, "111", {"justificante": N111}, hoy=DIA)
    assert saldos(b)[0] == {"4709": 80, "4751": -120}  # falta por pagar lo de la complementaria
    banco(b, *movimientos, ("01/09/2026", "AEAT MODELO 111", "-120,00"), ("02/12/2026", "AEAT DEVOLUCION", "80,00"))
    assert saldos(b)[0] == {}


def test_la_correccion_del_ultimo_trimestre_se_paga_en_el_año_siguiente(tmp_path):
    """Los 4.200,00 € del 4T llegan en marzo; al corregirlo salen 420,00 € a pagar en abril. En las cuentas de 2027 no queda nada con Hacienda."""
    b = negocio(tmp_path / "b", [("2026-11-10", 1000)], [("2026-10-15", 21000)], devolucion=CUENTA)
    cuentas.presentar(b, 2026, 4)
    escribe(b, 4, [("2026-11-10", 1000), ("2026-11-11", 2000)])
    rectificar.presentada(b, 2026, 4, "303", {"justificante": N303, "devuelta": True}, hoy=date(2027, 4, 6))
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"version": h.get("version", 0) + 1})
    assert saldos(b)[0] == {"4709": 3780}  # a 31 de diciembre de 2026, lo que de verdad se había de devolver
    movimientos = [("10/03/2027", "AEAT DEVOLUCION TRIBUTARIA", "4200,00"), ("06/04/2027", "AEAT MODELO 303", "-420,00")]
    banco(b, *movimientos)
    assert saldos(b, 2027) == ({}, ["Pago: corrección del 303 del 4.º trimestre de 2026"])


def test_lo_que_se_debia_del_año_anterior_presentado_con_otro_programa(tmp_path):
    """La apertura con lo que se sabe (bienes y banco) no traía lo que salió a pagar en el 4T de 2025, y sus cargos de enero se quedaban sin explicar."""
    b = negocio(tmp_path / "b", [("2026-02-10", 1000)])
    b.cierres = {2025: {4: {"externo": True, "facturas": [], "303": {"71": 300}, "130": {"19": 200}, "111": {"30": 45}, "115": {"05": 57}}}}
    banco(b, ("20/01/2026", "AEAT MODELO 111", "-45,00"), ("20/01/2026", "AEAT MODELO 115", "-57,00"), ("30/01/2026", "AEAT MODELO 303", "-300,00"),
          ("30/01/2026", "AEAT MODELO 130", "-200,00"))
    sale, pagos = saldos(b)
    assert {k: v for k, v in sale.items() if k != "4750"} == {} and len(pagos) == 4 and "Pago: 130 del 4T del año anterior" in pagos


# ---------------------------------------------------------------- retenciones, el 309 y lo presentado con otro programa


def test_el_111_de_mas_y_de_menos(tmp_path):
    b = negocio(tmp_path / "b", [("2026-02-10", 1000)])
    entra(b, "G-1", "2026-02-01", 1000, retencion=150)
    cuentas.presentar(b, 2026, 1)
    assert b.cierres[2026][1]["111"]["30"] == 150
    i = next(x["id"] for x in b.todas())

    def cambia(retencion):
        d = datos(b, i) | {"retencion": retencion}
        b.decidir(i, "aprobada", d | {"total": round(1210 - retencion, 2)})

    cambia(190)
    f, r = rectificar.fichero(b, 2026, 1, "111", {"justificante": N111}, hoy=DIA)
    campos, _ = leido(f, "111")
    hoja = next(h for h, _ in campos)
    assert lista(b) == [("111", "complementaria", 150, 190, "")] and casillas(r) == {"29": 150, "30": 40}
    assert [campos[hoja, n].lstrip("0") for n in (39, 40, 41)] == ["19000", "15000", "4000"] and [campos[hoja, n] for n in (6, 42, 43)] == ["I", "X", N111]
    # de menos: no hay declaración que lo arregle, se pide
    cambia(70)
    x, = cuentas.ver(b, 2026, 1)["corregir"]["por"]
    assert (x["clase"], x["fichero"], x["casos"][""]["devolver"]) == ("solicitud", False, 80) and any("se la devuelven a esa persona" in n for n in x["notas"])
    assert all(t in x["escrito"] for t in ("modelo 111 del 1.º trimestre de 2026", "150,00 €", "80,00 €", "art. 120.3", "[13 cifras]", "[IBAN]", "NIF 00000001R"))
    assert "Casilla 09" in x["escrito"] and not re.search(r"\d{4}-\d\d-\d\d|None", x["escrito"])
    with pytest.raises(rectificar.NoSePuede, match="no hay fichero"):
        rectificar.fichero(b, 2026, 1, "111", {"justificante": N111}, hoy=DIA)
    assert rectificar.presentada(b, 2026, 1, "111", {}, hoy=DIA)["devolver"] == 80 and lista(b) == []


def test_el_111_que_no_hubo_va_fuera_de_plazo(b):
    """Sin nadie a quien se le retuviera no se presentó ninguno: no es una complementaria."""
    i = next(x["id"] for x in b.todas() if x["datos"]["fecha"] == "2026-01-15")
    b.decidir(i, "aprobada", datos(b, i) | {"retencion": 600.0, "total": 4240.0})
    assert lista(b) == [("111", "nueva", 0, 600, "")] and "no se presentó y ahora sale a pagar: 600,00 €" in avisos(b, 3)[0][1]
    f, r = rectificar.fichero(b, 2026, 1, "111", hoy=DIA)
    campos, _ = leido(f, "111")
    hoja = next(h for h, _ in campos)
    assert f.name == "2026_1T_fuera_de_plazo_111.txt" and campos[hoja, 42] == " " and not campos[hoja, 43].strip() and r["pagar"] == 600
    rectificar.presentada(b, 2026, 1, "111", hoy=DIA)
    assert b.cierres[2026][1]["111"]["30"] == 600
    rectificar.deshacer(b, 2026, 1, "111")
    assert lista(b) == [("111", "nueva", 0, 600, "")]


def test_el_111_del_cuarto_trimestre_antes_de_cerrarlo(tmp_path):
    """Se presenta diez días antes que lo demás, y se corrige igual; al cerrar el trimestre, la corrección se guarda con él."""
    b = negocio(tmp_path / "b", [("2026-11-10", 1000)])
    entra(b, "G-1", "2026-11-01", 1000, retencion=150)
    cuentas.presentar(b, 2026, 3)
    cuentas.presentar_aparte(b, 2026, ["111 4T"], hoy=date(2027, 1, 18))
    entra(b, "G-2", "2026-12-20", 100, retencion=15)
    assert lista(b) == [("111", "complementaria", 150, 165, "")] and [x["que"] for x in rectificar.pendientes(b, 2026)] == ["111"]
    pregunta = cuentas.antes_de_quitar_aparte(b, 2026, ["111 4T"])  # al quitar su marca se pierde lo que se presentó
    assert "el 111 (150,00 € presentado, 165,00 € ahora)" in pregunta["textos"][0] and pregunta["corregir"] == "/trimestre#2026/4/corregir"
    assert rectificar.fichero(b, 2026, 4, "111", {"justificante": N111}, hoy=date(2027, 1, 25))[1]["recargo"]["pct"] == 1
    rectificar.presentada(b, 2026, 4, "111", {"justificante": N111}, hoy=date(2027, 1, 25))
    assert lista(b) == [] and [h["ultima"] for h in cuentas.ver(b, 2026, 4)["corregir"]["hechas"]] == [True]
    with pytest.raises(rectificar.NoSePuede, match="El 111 del 4.º trimestre tiene declaraciones corregidas"):
        cuentas.presentar_aparte(b, 2026, ["111 4T"], si=False)
    cuentas.presentar(b, 2026, 4)
    c = b.cierres[2026][4]
    assert c["111"]["30"] == 165 and [y["que"] for y in c["corregido"]] == ["111"] and lista(b) == []
    with pytest.raises(rectificar.NoSePuede, match="quita primero su marca"):
        rectificar.deshacer(b, 2026, 4, "111")
    cuentas.deshacer_presentado(b, 2026, 4)
    rectificar.deshacer(b, 2026, 4, "111")
    assert lista(b) == [("111", "complementaria", 150, 165, "")]


def test_el_309_con_lo_que_llego_tarde(tmp_path):
    """La tela italiana de marzo que llega en mayo va en el 309 del 1.º trimestre: complementaria, o la primera si no hubo."""
    TELAS = "IT00001230895"
    b = negocio(tmp_path / "b", [("2026-02-10", 1000)], regimen_iva="recargo")
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"tratos": {TELAS: {"concepto": "G01", "iva": "", "gasto": "", "base": ""}}, "version": h["version"] + 1})
    entra(b, "T-1", "2026-02-10", 1000, TELAS, 0)
    cuentas.presentar(b, 2026, 1)
    entra(b, "T-2", "2026-03-20", 500, TELAS, 0)
    entra(b, "T-3", "2026-04-20", 100, TELAS, 0)
    assert [x for x in lista(b, 2) if x[0] != "130"] == [("309:ue", "complementaria", 262, 393, "")]
    assert [x for g, x in avisos(b, 2, "309 del 1T") if g == "antes" and "131,00 €" in x and "en el 1T, en «Corregir lo presentado»" in x]
    f, r = rectificar.fichero(b, 2026, 1, "309:ue", {"justificante": "3090000000010"}, hoy=DIA)
    campos, c = leido(f, "309")
    assert f.name == "2026_1T_complementaria_309_ue.txt" and (c["07"], c["22"], c["23"], c["24"]) == (1500, 393, 262, 131) and campos["M30901", 59] == "X"
    rectificar.presentada(b, 2026, 1, "309:ue", {"justificante": "3090000000010"}, hoy=DIA)
    assert [x for x in lista(b, 2) if x[0] != "130"] == [] and avisos(b, 2, "309 del 1T") == [] and dict(cuentas.preparar(b, 2026, 2)["m309"][0])["24"] == 26.2
    assert b.cierres[2026][1]["309"]["ue"]["24"] == 393 and b.cierres[2026][1]["corregido"][0]["tarde"]
    rectificar.deshacer(b, 2026, 1, "309:ue")
    assert b.cierres[2026][1]["309"]["ue"]["24"] == 262 and avisos(b, 2, "309 del 1T")
    # y uno de una clase de compras de la que no hubo ninguno
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"tratos": h["tratos"] | {"B12345674": {"concepto": "G01", "iva": "", "gasto": "", "base": "", "isp": "21"}}, "version": h["version"] + 1})
    entra(b, "CH-1", "2026-03-22", 200, "B12345674", 0)
    x = next(x for x in cuentas.preparar(b, 2026, 1)["por_corregir"] if x["que"] == "309:isp")
    assert x["clase"] == "nueva" and rectificar.fichero(b, 2026, 1, "309:isp", hoy=DIA)[0].name == "2026_1T_fuera_de_plazo_309_isp.txt"
    rectificar.presentada(b, 2026, 1, "309:isp", hoy=DIA)
    assert set(b.cierres[2026][1]["309"]) == {"ue", "isp"}
    rectificar.deshacer(b, 2026, 1, "309:isp")
    assert set(b.cierres[2026][1]["309"]) == {"ue"}


def test_un_309_de_un_año_ya_presentado(tmp_path):
    """La compra que llega con los cuatro trimestres presentados: se prepara en su trimestre, y al presentarla se da por declarada en el año siguiente."""
    TELAS = "IT00001230895"
    b = negocio(tmp_path / "b", [("2026-02-10", 1000)], regimen_iva="recargo")
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"tratos": {TELAS: {"concepto": "G01", "iva": "", "gasto": "", "base": ""}}, "version": h["version"] + 1})
    cuentas.presentar(b, 2026, 4)
    entra(b, "T-9", "2026-12-20", 500, TELAS, 0)
    assert [x for x in lista(b) if x[0] != "130"] == [("309:ue", "nueva", 0, 131, "")]
    del_año = lambda: [(x["que"], x["por_309"]) for x in cuentas.preparar(b, 2027, 1)["de_otro_año"]]  # noqa: E731
    dice = [x for _, x in cuentas.preparar(b, 2027, 1)["avisos"] if x.startswith("Compras de 2026")]
    assert del_año() == [("ue", 131)] and "se prepara en ese trimestre de 2026, en «Corregir lo presentado»" in dice[0]
    rectificar.presentada(b, 2026, 4, "309:ue", hoy=date(2027, 2, 20))
    assert del_año() == [("no", 131)] and not [x for _, x in cuentas.preparar(b, 2027, 1)["avisos"] if x.startswith("Compras de 2026")]
    assert cuentas.ver(b, 2027, 1)["tardias"][0]["opciones"] == [("", "Ya está declarada en el 309 de su trimestre")]


def test_lo_presentado_con_otro_programa_no_se_corrige_aqui(b):
    c = b.cierres
    c[2026][1]["externo"] = True
    b.cierres = c
    escribe(b, 1, [("2026-02-10", 9000)])
    assert {x[1] for x in lista(b, 1)} == {"externo"} and cuentas.ver(b, 2026, 1)["corregir"]["por"] == []
    (gravedad, texto), = avisos(b, 1, "Lo que se presentó con otro programa no sale igual")  # una línea para los dos modelos
    assert gravedad == "ojo" and "303 del 1T, " in texto and "; 130 del 1T, " in texto
    with pytest.raises(rectificar.NoSePuede):
        rectificar.presentada(b, 2026, 1, "303", {"justificante": N303})


def test_todas_las_correcciones_saben_que_casilla_es_el_resultado():
    assert {m: RESULTADO[m] for m in rectificar.DEDUCIR} == {"130": "19", "131": "13", "111": "30", "115": "05", "309": "24"}
    assert set(no_periodica.HECHOS) == {"ue", "isp"}


# --- lo que se dice fuera de «Trimestre», y la pantalla ---


def test_en_inicio_para_decidir_el_tablero_y_el_cierre(b):
    """Antes solo lo decían los avisos del trimestre: el del año anterior, o el que cambiaba con el trimestre siguiente también presentado, no salía en ninguna otra parte."""
    from facturas import cierre, para_decidir, pasos, resumen, revision, tesoreria

    def en(hoy):
        return ([c["dicho"] for c in resumen.ver(b, hoy)["pendiente"] if c["texto"] == resumen.POR_CORREGIR],
                [(c["enlace"], c["gravedad"], c["titulo"].split(":")[0]) for c in para_decidir.ver(b, hoy)["cosas"] if c.get("corregir")],
                [(x["gravedad"], x["donde"]) for x in revision.alertas(b, hoy) if "ahora sale" in x["texto"]],
                [x["enlace"] for x in pasos.ver(b, hoy)["pasos"] if x["tipo"] == "corregir"])

    assert en(DIA) == ([], [], [], []) and "Corregir lo presentado" not in str(tesoreria.prevision(b, DIA))
    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 1000)])
    uno, otro = "/trimestre#2026/1/corregir", "/trimestre#2026/2/corregir"
    pendiente, cosas, alertas, suyos = en(DIA)
    assert pendiente == ["3 declaraciones presentadas que ahora salen distintas: 303 del 1.º trimestre de 2026 y más"]
    assert [c[:2] for c in cosas] == [(uno, "antes"), (otro, "antes")] and alertas == [("revisa", uno)] and suyos == [uno, otro]
    # al año siguiente también, con el año dicho: el trimestre que toca ya es otro
    pendiente, cosas, alertas, suyos = en(date(2027, 3, 1))
    assert [c[:2] for c in cosas] == [(uno, "antes"), (otro, "antes")] and alertas == [("revisa", uno)] and len(pendiente) == 1
    assert cosas[0][2] == "Del 1.º trimestre de 2026, ya presentado, ahora no salen igual el 303 (1.260,00 € presentado, 1.470,00 € ahora) y el 130 (1.140,00 € presentado, 1.330,00 € " \
                          "ahora). Algo se ha tocado después. Si lo de ahora es lo bueno, se corrigen una a una"
    assert all(niveles.aviso(c["titulo"]) != c["titulo"] for c in para_decidir.ver(b, date(2027, 3, 1))["cosas"] if c.get("corregir"))
    punto = next(x for x in cierre.lista(b, 2026) if x["que"].startswith("Lo presentado"))
    assert punto["estado"] == "falta" and punto["donde"] == uno and punto["detalle"].startswith("303 del 1.º trimestre: 1.260,00 € presentado, 1.470,00 € ahora; 130 del ")
    assert next(x for x in cierre.lista(b, 2026) if x["que"].startswith("Los cuatro"))["detalle"] == "constan el 1T y el 2T"
    for que in ("303", "130"):  # pagado el 130 del 1T, el del 2T vuelve a salir como se presentó
        rectificar.presentada(b, 2026, 1, que, hoy=DIA)
    assert en(DIA) == ([], [], [], []) and next(x for x in cierre.lista(b, 2026) if x["que"].startswith("Lo presentado"))["estado"] == "bien"


def test_corregir_por_segunda_vez(b):
    """Pedía el número de «lo que se presentó» las dos veces, admitía el de la que ya se había corregido y, al recargar, se perdía el escrito para el fichero."""
    def pide():
        x, = [x for x in cuentas.ver(b, 2026, 1)["corregir"]["por"] if x["que"] == "303"]
        return x["ultima"], x["preparada"]

    dice = {"justificante": N303, "devuelta": None, "iban": "", "domiciliada": False}
    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 1000)])
    assert pide() == ("", {})
    rectificar.fichero(b, 2026, 1, "303", dice, DIA)
    assert pide() == ("", {"justificante": N303, "domiciliada": False}) and b.cierres[2026][1]["por_presentar"]
    assert rectificar.presentada(b, 2026, 1, "303", {"justificante": ""}, DIA)["justificante"] == N303  # el del fichero, aunque ya no se escriba
    assert "por_presentar" not in b.cierres[2026][1]
    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 3000)])
    assert pide() == (DIA.isoformat(), {})
    antes = b.cierres
    for hacer in (rectificar.fichero, rectificar.presentada):
        with pytest.raises(rectificar.NoSePuede, match="ese es el de una que ya se corrigió; hace falta el de la última"):
            hacer(b, 2026, 1, "303", dice, DIA)
    assert b.cierres == antes
    rectificar.fichero(b, 2026, 1, "303", dice | {"justificante": N303B}, DIA)
    assert [y["justificante"] for y in [rectificar.presentada(b, 2026, 1, "303", hoy=DIA)]] == [N303B]
    # un escrito pidiendo que la rectifiquen no es otra declaración: la que se corrige después sigue siendo la misma
    entra(b, "G-1", "2026-02-20", 1000, nif="00000003A", retencion=150)
    assert rectificar.numero_malo("111", N111, set()) == "" and rectificar.ultima({"hechas": [{"clase": "solicitud", "dia": "2026-09-01"}]}) == ""


def test_quitar_la_marca_con_algo_por_corregir(b):
    """Quien ve el rojo y quita y vuelve a poner la marca perdía lo que se presentó de verdad: el programa daba por presentado lo de ahora y decía «todo está al día»."""
    from test_repaso_datos import Pantalla

    assert cuentas.antes_de_quitar(b, 2026, 2) is None  # sale como se presentó: no hay nada que perder
    escribe(b, 2, [("2026-05-10", 9000)])
    p = Pantalla(b)
    try:
        codigo, r = p.pedir("POST", "/api/trimestre/deshacer", {"año": 2026, "t": 2})
        texto, = r["pregunta"]["textos"]
        assert codigo == 200 and r["pregunta"]["corregir"] and 2 in b.cierres[2026] and "Al quitar la marca se pierde lo que se presentó" in texto
        assert texto.startswith("Con lo que hay ahora no salen como se presentaron el 303 (")
        assert all(f"el {m} (" in texto for m in ("303", "130")) and " presentado, " in texto and [x["texto"] for x in r["pregunta"]["opciones"]] == ["Quitar la marca de todos modos"]
        codigo, r = p.pedir("POST", "/api/trimestre/deshacer", {"año": 2026, "t": 2, "seguro": True})
        assert codigo == 200 and r["presentados"] == [1]
    finally:
        p.s.shutdown()
        p.s.server_close()
    # lo que trajo un justificante de otro programa tampoco se recupera solo
    c = b.cierres
    c[2026][1] |= {"externo": True, "115": {}, "justificantes": {"303": N303}}
    b.cierres = c
    pregunta = cuentas.antes_de_quitar(b, 2026, 1)
    assert not pregunta["corregir"] and pregunta["textos"][0].startswith("El 1T se presentó con otro programa. Al quitar la marca se pierde lo que dicen sus justificantes (el 303")


def test_desde_la_pantalla(b):
    """El fichero, la marca (con una copia antes), deshacerla y lo que no se puede, con su porqué."""
    from test_repaso_datos import Pantalla

    from facturas import copias

    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 1000)])
    p = Pantalla(b)

    def corregir(que, hacer, t=1, **mas):
        return p.pedir("POST", "/api/trimestre/corregir", {"año": 2026, "t": t, "que": que, "hacer": hacer, **mas})

    try:
        codigo, r = corregir("303", "fichero")
        assert codigo == 409 and r["error"] == "Falta el número de justificante de lo que presentaste: son 13 cifras y empieza por 303."
        codigo, r = corregir("303", "fichero", justificante=N303)
        assert codigo == 200 and r["fichero"] == "2026_1T_rectificativa_303.txt" and (b.carpeta / "trimestres" / r["fichero"]).exists()
        assert corregir("130", "presentada", t=2)[1]["error"] == "Corrige antes el 130 del 1.º trimestre: cambia lo que llega a este."
        codigo, r = corregir("303", "presentada", justificante=N303)
        assert codigo == 200 and [x["que"] for x in r["corregir"]["por"]] == ["130"] and [(x["dicho"], x["pagar"]) for x in r["corregir"]["hechas"]] == [("303 del 1.º trimestre", 210)]
        assert copias.lista(b)[0]["motivo"] == "antes de apuntar la corrección del 303 del 1T de 2026"
        antes = len(copias.lista(b))
        assert corregir("303", "presentada")[0] == 409 and len(copias.lista(b)) == antes  # ya no hay qué corregir: ni se cambia nada ni se hace copia
        # con algo corregido no se quita la marca: ni la del trimestre ni otra
        codigo, r = p.pedir("POST", "/api/trimestre/deshacer", {"año": 2026, "t": 2})
        assert codigo == 200 and "error" not in r
        codigo, r = p.pedir("POST", "/api/trimestre/deshacer", {"año": 2026, "t": 1})
        assert codigo == 409 and "deshaz antes sus correcciones" in r["error"] and 1 in b.cierres[2026]
        codigo, r = corregir("303", "deshacer")
        assert codigo == 200 and [x["que"] for x in r["corregir"]["por"]] == ["303", "130"] and not r["corregir"]["hechas"]
        assert corregir("303", "deshacer")[0] == 409 and corregir("303", "borrar")[0] == 404 and corregir("999", "presentada")[0] == 409
        assert p.pedir("POST", "/api/trimestre/corregir", {"año": 2026, "t": 1})[0] == 400
    finally:
        p.s.shutdown()
        p.s.server_close()


def test_desde_la_terminal(b, monkeypatch, capsys):
    from facturas import copias
    from facturas.__main__ import main
    from facturas.version import AVISO

    def orden(*args, mal=False):
        monkeypatch.setattr("sys.argv", ["facturas", "corregir", str(b.carpeta), *args])
        if not mal:
            main()
            return capsys.readouterr().out
        with pytest.raises(SystemExit) as e:
            main()
        return str(e.value.code)

    assert orden("1T2026").startswith("Nada que corregir en el 1T de 2026: lo presentado sale igual")
    assert orden("3T2026").startswith("El 3T de 2026 no está marcado como presentado.")
    i = entra(b, "G-1", "2026-06-30", 1000, retencion=150)
    cuentas.deshacer_presentado(b, 2026, 2)
    cuentas.presentar(b, 2026, 2)
    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 1000)])
    b.decidir(i, "aprobada", datos(b, i) | {"retencion": 70.0, "total": 1140.0})
    r = orden("1T2026")
    assert "303: el 303 del 1.º trimestre. Se presentó: 1.260,00 €. Ahora: 1.470,00 €." in r and "07 Ventas al 21 %: base: 10.000,00 € → 11.000,00 €" in r
    assert "Sale: 210,00 € a pagar" in r and "También hay algo por corregir en el 2T." in r and AVISO in r and not re.search(r"\d{4}-\d\d-\d\d|None|\{", r)
    r = orden("2T2026")
    assert "Corrige antes el 130 del 1.º trimestre: cambia lo que llega a este." in r and "111: el 111 del 2.º trimestre. Se presentó: 150,00 €. Ahora: 70,00 €." in r
    assert orden("1T2026", "303", mal=True).startswith("Falta el número de justificante") and orden("1T2026", "111", mal=True) == "No hay nada que corregir del 111 en el 1T de 2026."
    r, antes = orden("1T2026", "303", "--justificante", N303), len(copias.lista(b))
    assert "2026_1T_rectificativa_303.txt\nSale: 210,00 € a pagar" in r and (b.carpeta / "trimestres" / "2026_1T_rectificativa_303.txt").exists()
    r = orden("2T2026", "111", "--justificante", N111, "--iban", CUENTA)  # se pide, y para eso no hay fichero
    assert f"número de justificante {N111}" in r and f"a la cuenta {CUENTA}" in r and "[13 cifras]" not in r and "[su IBAN]" in r
    assert orden("1T2026", "303", "--presentada", "--justificante", N303) == "Apuntado: del 303 del 1.º trimestre, lo presentado es ahora lo de esta carpeta (210,00 € a pagar).\n"
    assert len(copias.lista(b)) == antes + 1 and "Corregido el " in orden("1T2026")
    assert orden("1T2026", "130", "--igual") == "Apuntado: del 130 del 1.º trimestre, lo presentado es ahora lo de esta carpeta.\n"
    assert orden("1T2026", "303", "--deshacer") == "Deshecho: del 303 del 1.º trimestre vuelve a valer lo que se presentó antes.\n"
    assert orden("1T2026", "303", "--deshacer", mal=True) == "No hay ninguna corrección del 303 en el 1T de 2026." and orden("5T2026", mal=True).startswith("El trimestre se escribe así: 2T2026")
    assert orden("2026").startswith("De lo del año 2026 no consta nada como presentado.")  # lo que va una vez al año: `test_sustitutivas`


def test_lo_que_ve_el_agente(tmp_path):
    """Qué cambia y cómo se corrige; el escrito a Hacienda, que lleva el nombre y el NIF de quien declara, no sale hacia el agente."""
    import json

    from test_despacho import _llamar

    from facturas.despacho import Despacho
    from facturas.mcp import Servidor

    b = negocio(tmp_path / "b", [("2026-02-10", 10000), ("2026-05-10", 8000)], [("2026-01-15", 4000), ("2026-04-15", 4000)])
    i = entra(b, "G-1", "2026-02-01", 1000, retencion=150)
    cuentas.presentar(b, 2026, 2)
    d = Despacho(tmp_path / "despacho.json")
    d.alta("uno", tmp_path / "b")

    def ve(t):
        return _llamar(Servidor(d), "borrador_trimestre", cliente="uno", año=2026, trimestre=t)[1]

    v = ve(1)
    assert (v["por_corregir"], v["corregido"], v["otros_trimestres_por_corregir"]) == ([], [], [])
    escribe(b, 1, [("2026-02-10", 10000), ("2026-03-20", 1000)])
    b.decidir(i, "aprobada", datos(b, i) | {"retencion": 70.0, "total": 1140.0})
    v = ve(1)
    assert [(x["declaracion"], x["presentado"], x["ahora"], [{k: y[k] for k in y if k != "recargo"} for y in x["sale"]]) for x in v["por_corregir"]] == [
        ("303 del 1.º trimestre", 1050, 1260, [{"pagar": 210}]), ("130 del 1.º trimestre", 950, 1140, [{"pagar": 190}]), ("111 del 1.º trimestre", 150, 70, [{"devolver": 80}])]
    assert "autoliquidación rectificativa" in v["por_corregir"][0]["como"] and v["otros_trimestres_por_corregir"] == [2]
    assert not any(x in json.dumps(v, ensure_ascii=False) for x in ("00000001R", "Inventada Prueba, Rosa", "expone"))
    assert [x["antes_hay_que_corregir"] for x in ve(2)["por_corregir"] if x["declaracion"].startswith("130")] == ["130 del 1.º trimestre"]
    rectificar.presentada(b, 2026, 1, "303", hoy=DIA)
    assert ve(1)["corregido"] == [{"declaracion": "303 del 1.º trimestre", "dia": "2026-09-01", "como": "autoliquidación rectificativa"}]


def test_en_el_campo_un_negativo_que_era_menos(tmp_path):
    """El 130 de la agricultura no suma desde enero: si el 1.º salió más negativo de lo que era, no se corrige (sigue sin salir nada a pagar), pero lo que
    se restó de más en el 2.º, sí. En el apartado I no hace falta: lo que falta ya entra al sumar."""
    b = negocio(tmp_path / "campo", [("2026-02-10", 1000, "", "", 12), ("2026-05-10", 8000, "", "", 12)], regimen_iva="agricola", actividad="B01", beneficio_anterior="5000")
    cuentas.presentar(b, 2026, 2)
    # el 2 % de lo cobrado, con la compensación (22,40 y 179,20), menos 100 € por trimestre: −77,60, y 79,20 menos esos 77,60
    assert [b.cierres[2026][t]["130"]["19"] for t in (1, 2)] == [-77.6, 1.6]
    escribe(b, 1, [("2026-02-10", 1000, "", "", 12), ("2026-03-10", 2000, "", "", 12)])
    assert lista(b, 2, sin=()) == [("130", "sola", -77.6, -32.8, ""), ("130", "complementaria", 1.6, 46.4, "")]
    assert ("15", 77.6, 32.8) in cuentas.preparar(b, 2026, 2)["por_corregir"][1]["cambia"]
    general = negocio(tmp_path / "general", [("2026-02-10", 200), ("2026-05-10", 1000)], beneficio_anterior="5000")
    cuentas.presentar(general, 2026, 2)
    assert [general.cierres[2026][t]["130"]["19"] for t in (1, 2)] == [-62, 28]
    escribe(general, 1, [("2026-02-10", 200), ("2026-03-10", 200)])
    assert [x for x in lista(general, 2, sin=()) if x[0] == "130"] == [("130", "sola", -62, -24, ""), ("130", "complementaria", 28, 66, "")]


def test_en_el_campo_lo_que_se_come_el_negativo_de_antes(tmp_path):
    """Un trimestre presentado sin nada que pagar que ahora tampoco lo tiene, pero gasta parte de los negativos de antes: no se corrige, y al siguiente llegan
    menos. El 2 % de lo cobrado con la compensación (22,40, 89,60 y 224), menos 100 € cada uno: −77,60, −10,40 y 124 menos esos 88."""
    ventas = [("2026-02-10", 1000, "", "", 12), ("2026-05-10", 4000, "", "", 12), ("2026-08-10", 10000, "", "", 12)]
    b = negocio(tmp_path, ventas, regimen_iva="agricola", actividad="B01", beneficio_anterior="5000")
    cuentas.presentar(b, 2026, 3)
    assert [b.cierres[2026][t]["130"]["19"] for t in (1, 2, 3)] == [-77.6, -10.4, 36]
    escribe(b, 2, [ventas[1], ("2026-06-10", 1000, "", "", 12)])  # 112: los 12 que pasan de 100 salen de los 77,60 del 1.º
    assert lista(b, 3, sin=()) == [("130", "sola", -10.4, 0, ""), ("130", "complementaria", 36, 58.4, "")]  # 22,40 + 112 + 224 − 300
    assert ("15", 88, 65.6) in cuentas.preparar(b, 2026, 3)["por_corregir"][1]["cambia"]


def test_la_rebaja_que_depende_del_año_anterior(tmp_path):
    """Lo ganado en 2026 decide la rebaja de cada 130 de 2027 (casilla 13). Si después resulta que fue más, los de 2027 ya presentados la llevaban de más:
    el que salía a pagar se corrige, y del que salió negativo solo por ella no pasa nada al siguiente."""
    b = negocio(tmp_path / "b", [("2026-02-10", 8000)], [("2026-02-15", 2000)])
    cuentas.presentar(b, 2026, 4)
    assert b.cierres[2026][4]["130"]["03"] == 5400  # 6.000 menos el 10 % de difícil justificación del 4.º trimestre de 2026
    for t, ventas in ((1, [("2027-02-10", 100)]), (2, [("2027-05-10", 5000)])):
        cuentas.guardar(b, 2027, t, b.hoja(2027)["version"] if t > 1 else 0, {"ingresos": [venta(*v) for v in ventas], "otros": [], "tratos": {}, "datos": {}})
    cuentas.presentar(b, 2027, 2)
    # el 19 % de 95 € y de 4.845 €: 18,05 menos 100; y 920,55 menos lo del 1.º, menos 100 y menos los 81,95 que quedaban
    assert [(b.cierres[2027][t]["130"]["13"], b.cierres[2027][t]["130"]["19"]) for t in (1, 2)] == [(100, -81.95), (100, 720.55)]
    escribe(b, 4, [("2026-12-20", 20000)])
    p = cuentas.preparar(b, 2027, 2)
    assert p["datos"]["beneficio_anterior"] > 12000 and [m[1]["13"] for m in p["modelos"]] == [0, 0]
    assert [(x["t"], x["clase"], x["era"], x["es"]) for x in p["por_corregir"] if x["que"] == "130"] == [(1, "complementaria", -81.95, 18.05), (2, "complementaria", 720.55, 902.5)]
    # con el 1.º sin nada que pagar: no se corrige, y al 2.º no llega lo que restaba
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"ingresos": h["ingresos"] | {"1": []}, "version": h["version"] + 1})
    x = [x for x in cuentas.preparar(b, 2027, 2)["por_corregir"] if x["que"] == "130"]
    assert [(y["t"], y["clase"]) for y in x] == [(1, "sola"), (2, "complementaria")] and ("15", 81.95, 0) in x[1]["cambia"]


def test_la_rebaja_que_era_de_mas_en_un_trimestre_a_cero(tmp_path):
    """En 2026 se ganaron 5.400 € (la rebaja de 2027, 100 por trimestre) y luego resulta que 9.450 (75). El 1.º, sin ventas, dejó −100 y son −75; el 2.º, con
    108,30, tomó 8,30 de esos negativos y tendría que haber tomado 33,30: los dos siguen sin nada que pagar, pero al 3.º solo le quedan 41,70."""
    b = negocio(tmp_path, [("2026-02-10", 8000)], [("2026-02-15", 2000)])
    cuentas.presentar(b, 2026, 4)
    for t, ventas in ((2, [("2027-05-10", 600)]), (3, [("2027-08-10", 5000)])):
        cuentas.guardar(b, 2027, t, b.hoja(2027)["version"] if t > 2 else 0, {"ingresos": [venta(*v) for v in ventas], "otros": [], "tratos": {}, "datos": {}})
    cuentas.presentar(b, 2027, 3)
    assert [[b.cierres[2027][t]["130"][c] for c in ("07", "15", "19")] for t in (1, 2, 3)] == [[0, 0, -100], [108.3, 8.3, 0], [902.5, 91.7, 710.8]]
    escribe(b, 4, [("2026-12-20", 4500)])
    p = cuentas.preparar(b, 2027, 3)
    assert p["datos"]["beneficio_anterior"] == 9450
    x = {y["t"]: y for y in p["por_corregir"] if y["que"] == "130"}
    assert (x[1]["clase"], x[1]["era"], x[1]["es"]) == ("sola", -100, -75)
    assert (x[3]["clase"], x[3]["era"], x[3]["es"]) == ("complementaria", 710.8, 785.8) and ("15", 91.7, 41.7) in x[3]["cambia"]  # 1.010,80 − 3 × 75


def test_un_numero_de_justificante_mal_copiado():
    """La última cifra es de control: los formularios de Hacienda no dicen qué falla («debe comenzar con 130 y tener 13 posiciones») y aquí sí."""
    assert not any(rectificar.numero_malo(n[:3], n) for n in (N303, N303B, N130, N111)) and not rectificar.numero_malo("115", "1160000000013")
    assert rectificar.control("116000000001") == "3" and "empieza por 303" in rectificar.numero_malo("303", N130) and "13 cifras" in rectificar.numero_malo("303", N303[:-1])
    for i in range(3, 13):  # una cifra cambiada, la que sea, se nota
        assert "mal copiada" in rectificar.numero_malo("303", N303[:i] + str((int(N303[i]) + 1) % 10) + N303[i + 1:])


def test_en_inicio_y_en_la_prevision_sale_lo_que_se_presento(b):
    """Con una venta apuntada después, «Inicio» pasaba a decir 1.050,00 € y «presentado», y la previsión los restaba el día 20, cuando lo que se cobra es lo que se presentó."""
    from facturas import resumen, tesoreria

    antes = date(2026, 7, 14)  # presentado, y aún sin cobrar

    def dicen():
        x, = [p for p in resumen.ver(b, antes)["plazos"] if (p["año"], p["t"]) == (2026, 2)]
        return dict(x["importes"]), {p["texto"]: p["importe"] for p in tesoreria.impuestos(b, antes, date(2026, 7, 31), antes)[0]}
    presentado = {"303": 840, "130": 760}, {"Modelo 303 del 2T de 2026": 840, "Modelo 130 del 2T de 2026": 760}
    assert dicen() == presentado
    escribe(b, 2, [("2026-05-10", 9000)])
    assert [x[:4] for x in lista(b)] == [("303", "rectificativa", 840, 1050), ("130", "complementaria", 760, 950)] and dicen() == presentado
    rectificar.presentada(b, 2026, 2, "303", {"justificante": N303}, antes)
    assert dicen()[0] == {"303": 1050, "130": 760}  # corregido, lo de ahora
    # lo retenido que entonces no se presentó, y ahora no está
    c = b.cierres
    c[2026][2]["111"] = {"28": 30, "30": 30}
    b.cierres = c
    assert dicen()[0]["111"] == 30 and dicen()[1]["Modelo 111 del 2T de 2026"] == 30
