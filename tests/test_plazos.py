"""Los plazos de cada modelo: los del calendario del contribuyente de la AEAT, y lo que se marca como presentado por su lado."""
import shutil
import sys
from datetime import date

import pytest

from facturas import cuentas, oss, pasos, resumen, revision, sociedades, tesoreria
from facturas.bandeja import Bandeja
from facturas.importes import eur
from facturas.para_decidir import ver as para_decidir
from medicion.casos import CASOS, _modulo
from test_limites import apunta

sys.path.insert(0, str(CASOS))


@pytest.fixture(scope="module")
def moldes(tmp_path_factory):
    hechos = {}

    def molde(nombre):
        if nombre not in hechos:
            hechos[nombre] = tmp_path_factory.mktemp(nombre) / "c"
            _modulo(nombre).crear(hechos[nombre])
        return hechos[nombre]

    return molde


@pytest.fixture
def copia(tmp_path, moldes):
    def hacer(nombre):
        return Bandeja(shutil.copytree(moldes(nombre), tmp_path / nombre))

    return hacer


def _hoja(b, **listas):
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {k: {**(h.get(k) or {}), **v} for k, v in listas.items()} | {"version": h["version"] + 1})


def test_los_del_calendario_de_la_aeat():
    """Uno a uno, los días de la página «Calendario del contribuyente 2027» de la sede (vista el 23-dic-2026)."""
    trimestrales = {(2026, 4): "2027-02-01", (2027, 1): "2027-04-20", (2027, 2): "2027-07-20", (2027, 3): "2027-10-20"}
    assert {(a, t): f.isoformat() for f, a, t, m in resumen.plazos(date(2027, 1, 1), date(2027, 12, 31)) if t} == trimestrales
    assert [m for f, a, t, m in resumen.plazos(date(2027, 1, 1), date(2027, 3, 31))] == [["303", "130"], ["390"], ["190", "180"], ["347"]]
    # las retenciones del 4.º trimestre, el 20 de enero: aquí ponía el 1 de febrero, como el 303
    assert {(a, t): resumen.plazo_retenciones(a, t).isoformat() for a, t in trimestrales} == trimestrales | {(2026, 4): "2027-01-20"}
    assert {(a, t): tesoreria.plazo(a, t, "115") for a, t in trimestrales} == {(a, t): resumen.plazo_retenciones(a, t) for a, t in trimestrales}
    assert [resumen.plazo_303_mensual(a, m).isoformat()[2:] for a, m in ((2026, 12), *((2027, m) for m in range(1, 12)))] == [
        "27-02-01", "27-03-01", "27-03-30", "27-04-30", "27-05-31", "27-06-30", "27-07-30", "27-08-30", "27-09-30", "27-11-02", "27-11-30", "27-12-30"]
    assert [resumen.plazo_349(a, m).isoformat()[2:] for a, m in ((2026, 12), *((2027, m) for m in range(1, 12)))] == [
        "27-02-01", "27-02-22", "27-03-22", "27-04-20", "27-05-20", "27-06-21", "27-07-20", "27-09-20", "27-09-20", "27-10-20", "27-11-22", "27-12-20"]
    assert [oss.plazo(a, t).isoformat() for a, t in trimestrales] == ["2027-01-31", "2027-04-30", "2027-07-31", "2027-10-31"]
    assert [(resumen.habil(f).isoformat(), m) for f, m, _ in sociedades.plazos(2027)] == [
        ("2027-04-20", "202"), ("2027-07-26", "200"), ("2027-10-20", "202"), ("2027-12-20", "202")]
    assert resumen.plazo_renta(2026).isoformat() == "2027-06-30"


def test_hasta_cuando_se_puede_domiciliar():
    """La tabla de la AEAT para 2027 («Plazos de presentación de autoliquidaciones con domiciliación bancaria», vista el 23-dic-2026)."""

    def dia(f):
        return resumen.para_domiciliar(f).isoformat()[5:]

    assert [dia(tesoreria.plazo(a, t)) for a, t in ((2026, 4), (2027, 1), (2027, 2), (2027, 3))] == ["01-27", "04-15", "07-15", "10-15"]
    assert [dia(resumen.plazo_retenciones(a, t)) for a, t in ((2026, 4), (2027, 1), (2027, 2), (2027, 3))] == ["01-15", "04-15", "07-15", "10-15"]
    assert [dia(resumen.plazo_303_mensual(a, m)) for a, m in ((2026, 12), *((2027, m) for m in range(1, 12)))] == [
        "01-27", "02-24", "03-23", "04-27", "05-26", "06-25", "07-27", "08-25", "09-27", "10-27", "11-25", "12-27"]
    assert [dia(date.fromisoformat(x)) for x in ("2027-06-30", "2027-11-05", "2027-07-26", "2027-04-20", "2027-10-20", "2027-12-20")] == [
        "06-25", "11-02", "07-21", "04-15", "10-15", "12-15"]


def _filas(b, hoy, *modelos):
    return [(x["fecha"], x["modelos"], x["aparte"], x["hechos"], x["presentado"]) for x in resumen.ver(b, hoy=hoy)["plazos"] if set(x["modelos"]) & set(modelos)]


def test_las_retenciones_del_4t_van_por_su_lado(copia):
    b = copia("bar")
    hoy = date(2027, 1, 5)
    assert _filas(b, hoy, "111", "115") == [("2027-01-20", ["111", "115"], {"111": "111 4T", "115": "115 4T"}, [], False)]
    assert [x.get("domiciliar") for x in resumen.ver(b, hoy=hoy)["plazos"][:3]] == ["2027-01-15", None, None]  # su 303 sale a compensar
    assert "domiciliar" not in resumen.ver(b, hoy=date(2027, 1, 16))["plazos"][0]  # ya no se puede
    del_4t = next(x for x in resumen.ver(b, hoy=hoy)["plazos"] if "303" in x["modelos"])
    assert del_4t["fecha"] == "2027-02-01" and del_4t["modelos"] == ["303", "130"] and [m for m, _ in del_4t["importes"]] == ["303", "130"]
    # en los demás trimestres, con lo demás
    assert next(x for x in resumen.ver(b, hoy=date(2026, 10, 5))["plazos"] if x["t"] == 3)["modelos"] == ["303", "130", "111", "115"]
    pagos, _ = tesoreria.impuestos(b, date(2027, 1, 2), date(2027, 2, 28), hoy)
    assert [(x["fecha"], x["texto"][:10], x["importe"]) for x in pagos] == [("2027-01-20", "Modelo 111", 450), ("2027-01-20", "Modelo 115", 570)]
    dicho, = [x for g, x in cuentas.preparar(b, 2026, 4)["avisos"] if x.startswith("Este trimestre toca ingresar retenciones")]
    assert dicho.endswith("el 111 (450,00 €) y el 115 (570,00 €). Se presentan hasta el 20/01/2027, antes que lo demás del trimestre.")
    assert not [x for g, x in cuentas.preparar(b, 2026, 3)["avisos"] if "antes que lo demás" in x]
    # «paso a paso»: lo primero, y se marca allí mismo
    d = pasos.ver(b, hoy)
    assert (d["proximo"]["fecha"], d["proximo"]["a_pagar"], d["proximo"]["marcar"]) == ("2027-01-20", 1020, {"año": 2026, "claves": ["111 4T", "115 4T"]})
    assert d["proximo"]["domiciliar"] == "15 de enero"
    assert d["luego"][0].startswith("Hasta el 1 de febrero, 3,00 € a tu favor: IVA del trimestre (303)")
    # pasado el día, lo vencido son ellas y no el trimestre
    tarde = date(2027, 1, 22)
    v, = [v for v in resumen.ver(b, hoy=tarde)["vencidos"] if v["año"] == 2026 and v["t"] == 4]
    assert v["texto"].startswith("El 111 y el 115 del 4T de 2026 vencieron el 20/01/2027 y no constan como presentados") and v["aparte"] == ["111 4T", "115 4T"]
    assert [a for a in revision.alertas(b, hoy=date(2027, 1, 15)) if a["texto"].startswith("111/115 del 4T vence en 5 días")]
    # y ya no se dice hasta cuándo se presentan
    assert ["toca ingresar retenciones" in str(para_decidir(b, dia)["cosas"]) for dia in (hoy, tarde)] == [True, False]
    cuentas.presentar_aparte(b, 2026, ["111 4T", "115 4T"], hoy=tarde)
    assert _filas(b, hoy, "111", "115") == [("2027-01-20", ["111", "115"], {"111": "111 4T", "115": "115 4T"}, ["111", "115"], True)]
    r = resumen.ver(b, hoy=tarde)
    assert not [v for v in r["vencidos"] if v["t"] == 4] and {(m["clave"], m["texto"], m["cuando"]) for m in r["marcados"]} == {
        ("111 4T", "111 del 4T de 2026", "2027-01-22"), ("115 4T", "115 del 4T de 2026", "2027-01-22")}
    assert not [x for g, x in cuentas.preparar(b, 2026, 4)["avisos"] if "toca ingresar retenciones" in x]
    assert "111 del 4T" not in str(para_decidir(b, tarde)["cosas"])
    # en «Trimestre», cada uno con su último día y su marca, mientras no se cierre el trimestre
    b.otros_presentados = {2026: {"111 4T": {"dia": "2027-01-18", "casillas": {}}}}
    tarjetas = {m["nombre"]: (m.get("clave"), m.get("hasta"), m.get("presentado")) for m in cuentas.ver(b, 2026, 4)["modelos"]}
    assert tarjetas["111"] == ("111 4T", "2027-01-20", "2027-01-18") and tarjetas["115"] == ("115 4T", "2027-01-20", "") and tarjetas["130"] == (None, None, None)
    assert not any("clave" in m for m in cuentas.ver(b, 2026, 3)["modelos"])
    # con el trimestre entero presentado, tampoco se piden
    otro = copia("sociedad")
    for t in (1, 2, 3, 4):
        cuentas.presentar(otro, 2026, t)
    assert [x[2:] for x in _filas(otro, hoy, "111", "115")] == [({}, [], True)]


def test_el_111_de_un_sueldo_al_que_no_se_le_retiene_nada_tambien_se_pide(tmp_path):
    """A un empleado que gana poco no se le retiene nada, pero su 111 se presenta: es la declaración negativa (art. 108.1 del Reglamento del IRPF). El del 4.º trimestre no se
    podía marcar en «Inicio» y, pasado el 20 de enero, desaparecía sin decir nada."""
    b = Bandeja(tmp_path)
    apunta(b, 2026, "ingresos", 11, base="1000", tipo="21")
    apunta(b, 2026, "otros", 11, concepto="G04", nombre="Ana", nif="00000023T", importe="500")
    b.guardar_hoja(2026, b.hoja(2026) | {"datos": {"epigrafe": "673.2"}})
    assert _filas(b, date(2027, 1, 15), "111") == [("2027-01-20", ["111"], {"111": "111 4T"}, [], False)]
    d = pasos.ver(b, date(2027, 1, 15))["proximo"]
    assert (d["dia"], d["a_pagar"], d["a_cero"], d["marcar"]) == ("20 de enero", 0, "igual", {"año": 2026, "claves": ["111 4T"]})
    assert [a["texto"] for a in revision.alertas(b, hoy=date(2027, 1, 15)) if "111" in a["texto"]] == ["111 del 4T vence en 5 días."]
    v, = [v for v in resumen.ver(b, hoy=date(2027, 1, 22))["vencidos"] if v["aparte"]]
    assert v["texto"].startswith("El 111 del 4T de 2026 venció el 20/01/2027 y no consta como presentado") and v["aparte"] == ["111 4T"]
    cuentas.presentar_aparte(b, 2026, ["111 4T"], hoy=date(2027, 1, 18))
    assert not [v for v in resumen.ver(b, hoy=date(2027, 1, 22))["vencidos"] if v["aparte"]]


def test_del_trimestre_en_que_no_se_retiene_nada_se_dice_que_no_se_presenta(tmp_path):
    """Con una sola factura con retención en febrero, en enero lo primero era «lo retenido en nóminas y a profesionales (111)», sin decir que sin nada pagado con retención no se
    presenta (art. 108.1 del Reglamento del IRPF); en «Trimestre» no salía ninguno."""
    b = Bandeja(tmp_path)
    apunta(b, 2026, "ingresos", 11, base="1000", tipo="21")
    apunta(b, 2026, "otros", 2, concepto="G04", nombre="Ana", nif="00000023T", importe="500", retencion="50")
    hoy, dice = date(2027, 1, 18), "No hay nada apuntado de esos meses: si no "
    x, = [x for x in resumen.ver(b, hoy=hoy)["plazos"] if "111" in x["modelos"]]
    assert (x["sin_retener"], x["aparte"], x["importes"]) == (["111"], {}, [])
    c, = [c for c in para_decidir(b, hoy)["cosas"] if c["tipo"] == "plazo" and "111" in c["modelos"]]
    assert c["gravedad"] == "ojo" and c["motivos"][0].startswith(dice)  # le quedan dos días, pero lo normal es que no toque
    d = pasos.ver(b, hoy)["proximo"]
    assert d["dicho"].endswith(f"(111). {dice}has pagado nada con retención, no se presenta.") and d["a_cero"] == "" and d["despues"]["a_pagar"] == 300
    assert not [v for v in resumen.ver(b, hoy=date(2027, 1, 22))["vencidos"] if v["aparte"]]
    # con algo retenido en él, como siempre
    apunta(b, 2026, "otros", 10, concepto="G04", nombre="Ana", nif="00000023T", importe="500", retencion="50")
    assert "sin_retener" not in next(x for x in resumen.ver(b, hoy=hoy)["plazos"] if "111" in x["modelos"])


def test_el_111_a_cero_se_presenta_y_del_que_no_lleva_nada_se_dice(tmp_path):
    """Con un sueldo al que por su importe no toca retener hay que presentar la declaración negativa (art. 108.1 del Reglamento del IRPF): en el 4.º trimestre no se podía marcar y,
    pasado el 20 de enero, nadie avisaba. Sin ningún pago con retención no hay que presentar nada: a quien empieza le salía como lo próximo, «todavía no hay cifra»."""
    def con(mes, retencion):
        b = Bandeja(tmp_path / f"{mes}")
        b.negocio = {"nombre": "Bar Inventado", "nif": "00000001R"}
        sueldo = {"fecha": f"2026-{mes:02d}-28", "concepto": "G04", "nombre": "Ana Inventada", "importe": "900", "nif": "00000023T", "retencion": retencion}
        venta = {"fecha": "2026-11-02", "numero": "", "hasta": "", "nif": "", "nombre": "Caja", "base": "3000", "tipo": "10", "cuota": "", "retencion": ""}
        b.guardar_hoja(2026, {"version": 1, "ingresos": {"4": [venta]}, "otros": {str((mes + 2) // 3): [sueldo]}, "tratos": {}, "datos": {"epigrafe": "673.2"}})
        for q in (1, 2, 3):
            cuentas.presentar(b, 2026, q)
        return b

    b, hoy, tarde = con(11, ""), date(2027, 1, 5), date(2027, 1, 22)
    assert _filas(b, hoy, "111") == [("2027-01-20", ["111"], {"111": "111 4T"}, [], False)]
    assert (pasos.ver(b, hoy)["proximo"]["a_cero"], pasos.ver(b, hoy)["proximo"]["dicho"].count("no se presenta")) == ("igual", 0)
    assert [v["aparte"] for v in resumen.ver(b, hoy=tarde)["vencidos"]] == [["111 4T"]]
    cuentas.presentar_aparte(b, 2026, ["111 4T"], hoy=hoy)
    assert not resumen.ver(b, hoy=tarde)["vencidos"]

    b = con(2, "50")  # el sueldo es de febrero
    assert _filas(b, hoy, "111") == [("2027-01-20", ["111"], {}, [], False)] and not resumen.ver(b, hoy=tarde)["vencidos"]
    d = pasos.ver(b, hoy)["proximo"]
    assert d["dicho"].endswith("si no has pagado nada con retención, no se presenta.") and (d["a_cero"], d["impiden"]) == ("", 0)
    assert [c["motivos"] for c in para_decidir(b, hoy)["cosas"] if c.get("modelos") == ["111"]] == [["No hay nada apuntado de esos meses: si no se ha pagado nada con retención, no se presenta."]]


def test_una_retencion_que_llega_despues_del_111(copia):
    """La factura de la gestoría de diciembre entra el 25 de enero, con el 111 ya presentado: su retención no la ingresaba nadie, y al dar por
    presentado el trimestre se guardaba un 111 que no era el que se presentó."""
    b = copia("bar")
    for t in (1, 2, 3):
        cuentas.presentar(b, 2026, t)
    cuentas.presentar_aparte(b, 2026, ["111 4T"], hoy=date(2027, 1, 18))
    d = {"emisor": "Gestoría Inventada SL", "nif_emisor": "B00000018", "numero_factura": "G-99", "fecha": "2026-12-31", "receptor": "", "nif_receptor": "",
         "iva": [{"base": 100.0, "tipo": 21, "cuota": 21.0}], "recargo": 0.0, "retencion": 15.0, "total": 106.0}
    b.guardar("g99", "g99.pdf", "x", {"leido": d, "visto": True, "coste": 0})
    b.decidir("g99", "aprobada", d)
    def aviso():
        x, = [x for g, x in cuentas.preparar(b, 2026, 4)["avisos"] if g == "antes" and "ya se presentó" in x]
        return x

    dice = "El 111 del 4.º trimestre ya se presentó y ahora sale distinto: 450,00 € presentado, 465,00 € ahora."
    assert aviso().startswith(dice) and "se corrige con una complementaria" in aviso()
    cuentas.presentar(b, 2026, 4)
    assert b.cierres[2026][4]["111"]["30"] == 450 and b.cierres[2026][4]["115"]["05"] == 570  # lo que se presentó, no lo de ahora
    assert aviso().startswith(dice)
    cuentas.presentar_aparte(b, 2026, ["111 4T"], si=False)
    assert b.otros_presentados == {}


def test_la_renta_entre_los_plazos(copia):
    """La declaración más importante de un autónomo no salía en «Inicio», ni en la previsión de tesorería."""
    b, hoy = copia("bar"), date(2027, 5, 5)
    fila, = [x for x in resumen.ver(b, hoy=hoy)["plazos"] if x["modelos"] == ["100"]]
    assert (fila["fecha"], fila["importes"], fila["enlace"], fila["aparte"]) == ("2027-06-30", [], "/anual#2026/renta", {"100": "100"})
    assert fila["falta"].startswith("para estimarla, elige la comunidad autónoma")
    pagos, avisos = tesoreria.impuestos(b, date(2027, 5, 1), date(2027, 8, 31), hoy)
    assert not pagos and [x for x in avisos if x.startswith("La renta de 2026 se presenta hasta el 30/06/2027 y aquí no se cuenta: para estimarla")]
    _hoja(b, renta={"comunidad": "madrid", "trabajo": "40000"})
    from facturas import renta

    n = renta.calcular(b, 2026)["cuota"]["0670"]
    assert n > 0 and [x["importes"] for x in resumen.ver(b, hoy=hoy)["plazos"] if x["modelos"] == ["100"]] == [[("100", n)]]
    pagos, avisos = tesoreria.impuestos(b, date(2027, 5, 1), date(2027, 8, 31), hoy)
    assert [(x["fecha"], x["texto"], x["importe"], x["estimado"]) for x in pagos] == [("2027-06-30", "Modelo 100 de 2026", n, True)]
    assert [x for x in avisos if x.endswith("se cuenta entera el 30/06/2027: si la pagas en dos veces, dilo allí.")]
    assert pasos.ver(b, hoy)["proximo"]["que"] == ["declaración de la renta (100)"] and pasos.ver(b, hoy)["proximo"]["a_pagar"] == n
    v, = [v for v in resumen.ver(b, hoy=date(2027, 7, 10))["vencidos"] if v["aparte"] == ["100"]]
    assert v["texto"].startswith("La renta de 2026 (modelo 100) venció el 30/06/2027 y no consta como presentada: si ya se presentó, márcala")
    assert [a["texto"] for a in revision.alertas(b, hoy=date(2027, 6, 25)) if "renta" in a["texto"]] == [f"La renta de 2026 vence en 5 días: {eur(n)} a pagar."]
    cosa, = [c for c in para_decidir(b, hoy)["cosas"] if c["id"].endswith(":100")]
    assert cosa["titulo"] == "Renta de 2026 (modelo 100): hasta el 30/06/2027" and cosa["domiciliar"] == "2027-06-25"
    assert cosa["enlace_texto"] == "Ver la renta" and cosa["acciones"][0]["datos"] == {"año": 2026, "claves": ["100"]}
    cuentas.presentar_aparte(b, 2026, ["100"])
    assert not [v for v in resumen.ver(b, hoy=date(2027, 7, 10))["vencidos"] if v["aparte"] == ["100"]]
    pagos, avisos = tesoreria.impuestos(b, date(2027, 5, 1), date(2027, 8, 31), hoy)  # se pudo pagar ya, al presentarla
    assert not pagos and [x for x in avisos if x.startswith("La renta de 2026 está marcada como presentada")]


def test_la_renta_en_dos_veces(copia):
    """El 60 % al presentarla y el 40 % el 5 de noviembre (art. 62.2 del Reglamento): en la previsión salía entera en junio."""
    from facturas import renta

    b, hoy = copia("bar"), date(2027, 5, 5)
    _hoja(b, renta={"comunidad": "madrid", "trabajo": "40000", "dos_veces": "si"})
    n = renta.calcular(b, 2026)["cuota"]["0670"]
    pagos, avisos = tesoreria.impuestos(b, date(2027, 5, 1), date(2027, 12, 31), hoy)
    dos = [(x["fecha"], x["texto"], x["importe"]) for x in pagos if "Modelo 10" in x["texto"]]
    assert [x[:2] for x in dos] == [("2027-06-30", "Modelo 100 de 2026"), ("2027-11-05", "Modelo 102 de 2026")]
    assert dos[0][2] == round(n * .6, 2) and round(dos[0][2] + dos[1][2], 2) == n
    assert [x for x in avisos if x.endswith("se cuenta en dos veces: el 60 % el 30/06/2027 y lo demás el 5 de noviembre.")]
    cuentas.presentar_aparte(b, 2026, ["100"])  # lo que queda por pagar sigue ahí, y nadie lo da por vencido: lo normal es que esté domiciliado
    otoño = date(2027, 10, 25)
    fila, = [x for x in resumen.ver(b, hoy=otoño)["plazos"] if x["modelos"] == ["102"]]
    assert (fila["fecha"], fila["importes"], fila["aparte"], fila["presentado"]) == ("2027-11-05", [("102", dos[1][2])], {}, False)
    assert not [v for v in resumen.ver(b, hoy=date(2027, 11, 20))["vencidos"] if "102" in v["texto"]]
    assert [x["importe"] for x in tesoreria.impuestos(b, otoño, date(2027, 12, 31), otoño)[0] if "102" in x["texto"]] == [dos[1][2]]
    # a devolver no hay nada que partir
    c = copia("profesional")
    _hoja(c, renta={"dos_veces": "si"})
    assert [x["modelos"] for x in resumen.ver(c, hoy=hoy)["plazos"] if x["modelos"][0] in ("100", "102")] == [["100"]]
    assert not [x for x in resumen.ver(c, hoy=otoño)["plazos"] if "102" in x["modelos"]]


def test_la_renta_no_es_de_todos(copia, tmp_path):
    hoy = date(2027, 5, 5)
    for nombre in ("sociedad", "comunidad"):  # una paga el 200; de la otra, cada uno la suya
        assert not [x for x in resumen.ver(copia(nombre), hoy=hoy)["plazos"] if x["modelos"] == ["100"]]
    vacia = Bandeja(tmp_path / "nadie")
    vacia.negocio = {"nombre": "Nadie", "nif": "00000001R"}
    assert not [x for x in resumen.ver(vacia, hoy=hoy)["plazos"] if x["modelos"] == ["100"]] and not resumen.ver(vacia, hoy=date(2027, 7, 10))["vencidos"]
    b = copia("profesional")  # a devolver: se dice, pero no se suma
    pagos, avisos = tesoreria.impuestos(b, date(2027, 5, 1), date(2027, 8, 31), hoy)
    assert not pagos and [x for x in avisos if x.startswith("La renta de 2026 sale a devolver (2.136,93 €")]


def test_quien_empieza_aqui_no_debe_la_renta_del_año_anterior(tmp_path):
    """Con un bien comprado hace años, su amortización sale en todos: se pedía, y en rojo desde julio, la renta de un año del que aquí no hay nada. También a una sociedad, que no la hace."""
    for nombre, nif, forma in (("uno", "00000001R", ""), ("sl", "B00740019", "sociedad")):
        b = Bandeja(tmp_path / nombre)
        b.negocio = {"nombre": "Taller Inventado", "nif": nif}
        cuentas.guardar_bienes(b, b.bienes["version"], [{"nombre": "Elevador", "clase": "maquinaria", "fecha": "2023-01-01", "valor": "18000", "porcentaje": "12", "afecto": "100"}])
        h = b.hoja(2027)
        venta = {"fecha": "2027-02-10", "numero": "1", "hasta": "", "nif": "", "nombre": "Caja", "base": "1000", "tipo": "21", "cuota": "", "retencion": ""}
        b.guardar_hoja(2027, h | {"datos": {"forma": forma, "epigrafe": "691.2"}, "ingresos": {"1": [venta]}, "version": h["version"] + 1})
        assert any(x.get("bien") for x in cuentas.preparar(b, 2026, 4)["gastos"])
        assert not [x for x in resumen.ver(b, hoy=date(2027, 5, 5))["plazos"] if x["año"] == 2026]
        assert not [v for v in revision.vencidos(b, date(2027, 7, 10)) if v["año"] == 2026]
        # con algo de ese año sí se la recuerda, menos a la sociedad
        h = b.hoja(2026)
        b.guardar_hoja(2026, h | {"datos": {"epigrafe": "691.2"}, "ingresos": {"4": [venta | {"fecha": "2026-12-10"}]}, "version": h["version"] + 1})
        assert [x["modelos"] for x in resumen.ver(b, hoy=date(2027, 5, 5))["plazos"] if x["año"] == 2026] == ([] if forma else [["100"]])


def test_en_el_portal_del_cliente_la_renta_va_sin_cifra(copia):
    """Lo que sale aquí es una estimación: puede faltarle todo lo que no es del negocio, y el cliente la tomaría por buena."""
    from facturas.portal import Portal

    b = copia("profesional")
    x, = [x for x in Portal(b).para_el_cliente(hoy=date(2027, 5, 5))["plazos"] if x["modelos"] == ["100"]]
    assert x["importes"] == [] and x["fecha"] == "2027-06-30"
