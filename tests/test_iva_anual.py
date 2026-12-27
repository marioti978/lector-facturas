"""El IVA en una sola declaración al año (desde 2027): pagos a cuenta que cobra Hacienda y declaración de enero. Datos inventados."""
import json
from datetime import date

import openpyxl
import pytest
from test_despacho import _llamar

from facturas import cierre, cuentas, iva_anual, niveles, para_decidir, pasos, resumen, revision, tesoreria
from facturas.bandeja import Bandeja
from facturas.despacho import Despacho
from facturas.mcp import Servidor
from facturas.portal import Portal

ABRIL, ENERO = date(2027, 4, 2), date(2028, 1, 10)


def venta(fecha, base, tipo="21", **k):
    return {"fecha": fecha, "numero": f"V-{fecha}-{base}", "hasta": "", "nif": "", "nombre": "Cliente Inventado", "base": str(base), "tipo": tipo, "cuota": "",
            "retencion": ""} | k


def escribe(b, año, t, ventas=None, **datos):
    h = b.hoja(año)
    cuentas.guardar(b, año, t, h["version"], {"ingresos": h["ingresos"].get(str(t), []) if ventas is None else ventas, "otros": h["otros"].get(str(t), []),
                                              "tratos": h["tratos"], "participes": h.get("participes") or [], "datos": h["datos"] | datos})


def negocio(carpeta, nif="00000001R", **datos):
    """Ventas de 10.000, 8.000, 3.000 y 7.000 € al 21 % en 2027, y una cuota de referencia de 4.000 €."""
    b = Bandeja(carpeta)
    b.negocio = {"nombre": "Negocio Inventado", "nif": nif}
    cuentas.guardar_terceros(b, 0, {}, {"nombre": "Inventada Prueba, Rosa", "telefono": "600000000", "contacto": "Rosa Inventada"})
    for t, (dia, base) in enumerate((("02-10", 10000), ("05-10", 8000), ("08-10", 3000), ("11-10", 7000)), 1):
        escribe(b, 2027, t, [venta(f"2027-{dia}", base)], **{"beneficio_anterior": "20000", "regimen_iva": "anual", "cuota_referencia": "4000", "epigrafe": "501.1"} | datos)
    return b


@pytest.fixture
def b(tmp_path):
    return negocio(tmp_path / "b")


def avisos(b, t, año=2027, que="IVA en declaración anual"):
    dichos = [(g, x) for g, x in cuentas.preparar(b, año, t)["avisos"] if x.startswith(que)]
    for _, x in dichos:
        assert niveles.aviso(x) != x or "presenta un 303 cada mes" in x, x  # en los niveles llanos, sin jerga
    return dichos


def test_los_tres_pagos_y_la_declaracion_de_enero(b):
    p = cuentas.preparar(b, 2027, 4)
    iva = [m for m, _ in p["modelos"]]
    assert [m["71"] for m in iva] == [1000, 1000, 1000, 2880]
    assert (iva[3]["46"], iva[3]["pagos"]) == (5880, 3000)  # 28.000 € al 21 %, menos lo que ya se ha cobrado
    v = cuentas.ver(b, 2027, 4)["modelos"][0]
    assert v["nombre"] == "303" and v["llano"] == iva_anual.DEL_AÑO and "En todo el año has cobrado 5.880,00 €" in v["frase"] and "Restando los 3.000,00 €" in v["frase"]
    assert next(c["como"] for c in v["casillas"] if c["casilla"] == "71") == "46 (5.880,00) − 78 (0,00) − los pagos a cuenta (3.000,00)"


def test_marcar_un_pago_a_cuenta_no_cambia_el_390(b):
    """Lo que se compensa de años anteriores salía de los 303 presentados, y los pagos a cuenta no lo dicen: con el 1T marcado se quedaba en cero."""
    escribe(b, 2027, 4, pendiente="250")
    antes = dict(cuentas.anual(b, 2027)["390"])
    assert (antes["85"], antes["86"]) == (250, 5630)
    for t in (1, 2, 3, 4):
        cuentas.presentar(b, 2027, t)
        assert dict(cuentas.anual(b, 2027)["390"]) == antes, t


def test_la_tarjeta_de_un_pago_a_cuenta(b):
    m, otro = cuentas.ver(b, 2027, 1)["modelos"]
    assert m["titulo"] == "Pago a cuenta del IVA" and m["resultado"] == 1000 and "20/04/2027, sin que presentes nada" in m["cobra"]
    assert [c["casilla"] for c in m["casillas"]] == ["pago"] and "saldrían 2.880,00 € a pagar, ya restados los 3.000,00 €" in m["nota"]
    assert "la cuarta parte de lo que salió el año pasado (1.000,00 €)" in m["frase"] and otro["nombre"] == "130"
    escribe(b, 2027, 1, cuota_referencia="0")
    m = cuentas.ver(b, 2027, 1)["modelos"][0]
    assert m["resultado"] == 0 and m["cobra"] == "este trimestre no se paga ni se presenta nada de IVA" and "no hay nada que presentar ni que pagar" in m["frase"]
    assert m["nota"].endswith("saldrían 5.880,00 € a pagar.")


def test_un_pago_a_cuenta_no_se_rectifica(b):
    """La cuota de referencia es una para todo el año: si se corrige (la sede enseñaba otra), cambian los tres pagos y lo que se resta en enero, también con un
    trimestre ya marcado. Y no hay nada que rectificar: no se ha presentado nada."""
    cuentas.presentar(b, 2027, 1)
    escribe(b, 2027, 2, cuota_referencia="4200.50")
    p = cuentas.preparar(b, 2027, 4)
    assert [m["71"] for m, _ in p["modelos"][:3]] == [1050.12] * 3 and p["modelos"][3][0]["pagos"] == 3150.36
    assert not p["por_corregir"]
    # y una venta que faltaba en un trimestre ya marcado va, sin más, en la declaración de enero
    escribe(b, 2027, 1, [venta("2027-02-10", 10000), venta("2027-03-01", 1000)])
    p = cuentas.preparar(b, 2027, 4)
    assert p["modelos"][3][0]["46"] == 6090 and [x["que"] for x in p["por_corregir"]] == ["130"]


def test_la_declaracion_de_enero_si_se_corrige(b):
    cuentas.presentar(b, 2027, 4)
    escribe(b, 2027, 4, [venta("2027-11-10", 7000), venta("2027-12-01", 1000)])
    x = next(x for x in cuentas.ver(b, 2027, 4)["corregir"]["por"] if x["que"] == "303")
    assert (x["clase"], x["era"], x["es"], x["fichero"]) == ("rectificativa", 2880, 3090, False) and "corrígelo en la sede" in x["sin_fichero"]


def test_lo_que_se_presenta_y_lo_que_cobra_hacienda(b, tmp_path):
    x = next(x for x in resumen.ver(b, ABRIL)["plazos"] if x["t"] == 1)
    assert x["modelos"] == ["130"] and [m for m, _ in x["importes"]] == ["130"] and x["cargos"] == [{"texto": "Pago a cuenta del IVA", "importe": 1000}]
    d = para_decidir.ver(b, ABRIL)
    assert [c["titulo"] for c in d["cosas"] if c["tipo"] == "plazo"] == ["130 del 1T de 2027: hasta el 20/04/2027"]
    assert d["cargos"] == [{"fecha": "2027-04-20", "texto": "Pago a cuenta del IVA", "importe": 1000}]
    s = pasos.ver(b, ABRIL)
    assert s["proximo"]["que"] == ["IRPF a cuenta (130)"]
    assert s["proximo"]["cargos"] == ["El 20 de abril, Hacienda cobra en tu cuenta 1.000,00 € (pago a cuenta del IVA): no tienes que presentar nada."]
    assert next(x for x in Portal(b).para_el_cliente(hoy=ABRIL)["plazos"] if x["fecha"] == "2027-04-20")["cargos"]
    # en la previsión, los tres, el día que se cobran y sin ser una estimación
    pagos = [x for x in tesoreria.impuestos(b, ABRIL, date(2027, 7, 31), ABRIL)[0] if x["texto"].startswith("Pago a cuenta del IVA")]
    assert [(x["fecha"], x["importe"], x["estimado"]) for x in pagos] == [("2027-04-20", 1000, False), ("2027-07-20", 1000, False)]
    # el agente y el tablero del despacho
    desp = Despacho(tmp_path / "conf" / "despacho.json")
    desp.alta("inventado", b.carpeta)
    _, r = _llamar(Servidor(desp), "resumen_cliente", cliente="inventado", fecha="2027-04-02")
    assert r["plazos"][0]["cobra_hacienda_en_la_cuenta_sin_presentar_nada"] == [{"texto": "Pago a cuenta del IVA", "importe": 1000}]
    assert desp.tablero(hoy=ABRIL)[0]["proximo"]["modelos"] == ["130"]


def test_en_enero_el_iva_es_el_de_todo_el_año(b):
    x = next(x for x in resumen.ver(b, ENERO)["plazos"] if x["t"] == 4)
    assert x["modelos"] == ["303", "130"] and dict(x["importes"])["303"] == 2880 and x["iva_del_año"] and "cargos" not in x
    # el 390, que por ahora toca, lleva su propia marca; como no se prepara, en el 4.º trimestre no sale
    assert [(y["aparte"], y["enlace"]) for y in resumen.ver(b, ENERO)["plazos"] if y["modelos"] == ["390"]] == [({"390": "390"}, "/anual#2027")]
    assert "390" not in [m["nombre"] for m in cuentas.ver(b, 2027, 4)["modelos"]]
    assert pasos.ver(b, ENERO)["proximo"]["que"][0] == "IVA de todo el año (303)"
    assert [(x["texto"], x["importe"]) for x in tesoreria.impuestos(b, ENERO, date(2028, 2, 5), ENERO)[0]] == [
        ("Modelo 303 de todo 2027", 2880), ("Modelo 130 del 4T de 2027", 1263.5)]
    # con el año sin acabar se estira lo vendido hasta hoy, y no lo que ya se ha pagado
    dia = date(2027, 11, 15)
    escribe(b, 2027, 4, [])
    n = next(x for x in tesoreria.impuestos(b, dia, date(2028, 2, 5), dia)[0] if "303" in x["texto"])
    assert n["estimado"] and n["importe"] == round(4410 / (318 / 365) - 3000, 2)


def test_quien_no_tiene_nada_que_presentar(tmp_path):
    """Un profesional al que le retienen todo lo que cobra: de enero a septiembre, solo el cobro de Hacienda."""
    b = negocio(tmp_path / "b", actividad="A05", epigrafe="", pagos_130="retencion")
    x = next(x for x in resumen.ver(b, ABRIL)["plazos"] if x["t"] == 1)
    assert x["modelos"] == [] and x["cargos"][0]["importe"] == 1000
    assert not [c for c in para_decidir.ver(b, ABRIL)["cosas"] if c["tipo"] == "plazo"]
    s = pasos.ver(b, ABRIL)
    assert s["proximo"] is None and s["luego"] == ["El 20 de abril, Hacienda cobra en tu cuenta 1.000,00 € (pago a cuenta del IVA): no tienes que presentar nada."]
    assert not revision.vencidos(b, date(2027, 6, 1))  # no se ha marcado nada, y nada había que presentar
    assert not [x for x in revision.alertas(b, date(2027, 4, 19)) if "vence" in x["texto"]]


def test_la_cuota_de_referencia_sale_de_lo_presentado(tmp_path):
    b = negocio(tmp_path / "b", cuota_referencia="")
    escribe(b, 2026, 1, [venta("2026-02-10", 10000)], regimen_iva="", epigrafe="501.1")
    escribe(b, 2026, 3, [venta("2026-08-10", -2000)])  # un trimestre a favor: también resta
    escribe(b, 2026, 4, [venta("2026-11-10", 5000)])
    # sin marcar como presentado no se da por buena: se dice cuánto sería
    (g, x), *_ = avisos(b, 1)
    assert g == "revisa" and "falta la cuota de referencia" in x and "Con lo apuntado aquí de 2026 serían 2.730,00 €." in x
    assert cuentas.preparar(b, 2027, 1)["modelos"][0][0]["71"] == 0 and [g for g, x in avisos(b, 4) if "falta la cuota" in x] == ["antes"]
    cuentas.presentar(b, 2026, 4)
    p = cuentas.preparar(b, 2027, 1)
    assert p["solos"]["cuota_referencia"] == 2730 and p["modelos"][0][0]["71"] == 682.5  # lo compensado del 3T no la baja otra vez
    assert any("sale de sumar lo que dieron los 303 de 2026" in x and "682,50 €" in x for g, x in avisos(b, 1) if g == "ojo")
    # si la sede enseña otra, manda la escrita; se dice que no coinciden
    escribe(b, 2027, 1, cuota_referencia="3000")
    assert cuentas.preparar(b, 2027, 1)["modelos"][0][0]["71"] == 750 and any("no es la suma" in x for _, x in avisos(b, 1))
    escribe(b, 2027, 1, cuota_referencia="2730")
    assert not any("no es la suma" in x for _, x in avisos(b, 1))


def test_quien_no_puede(tmp_path):
    b = negocio(tmp_path / "b")
    assert [g for g, _ in avisos(b, 1)] == ["ojo"]
    for datos, dice in (({"criterio_caja": "si"}, "criterio de caja"), ({"sii": "1", "sii_motivo": "redeme"}, "presenta un 303 cada mes")):
        escribe(b, 2027, 1, **datos)
        assert [dice in x for g, x in avisos(b, 1) if g == "antes"] == [True], datos
        escribe(b, 2027, 1, **dict.fromkeys(datos, ""))
    # más de 85.000 € el año anterior; este año, para el que viene
    escribe(b, 2026, 2, [venta("2026-05-10", 85000)], regimen_iva="")
    assert not [x for g, x in avisos(b, 1) if g == "antes"]
    escribe(b, 2026, 3, [venta("2026-08-10", 1, tipo="0")])  # lo exento también cuenta
    assert ["85.001,00 €" in x for g, x in avisos(b, 1) if g == "antes"] == [True]
    escribe(b, 2027, 4, [venta("2027-11-10", 70000)])
    assert any("pasa de 85.000,00 €: el que viene vuelves" in x for g, x in avisos(b, 4) if g == "ojo")


def test_quien_empezo_el_año_anterior_lo_eleva_al_año(tmp_path):
    """50.000 € desde el 1 de julio son 184 días de 365: 99.184,78 € en un año (art. 163 novovicies.Dos). Si había algo de antes, no empezó entonces."""
    b = negocio(tmp_path / "b")
    escribe(b, 2026, 3, [venta("2026-07-01", 50000)], regimen_iva="", epigrafe="501.1")
    x, = [x for g, x in avisos(b, 1) if g == "revisa"]
    assert "la primera venta apuntada de 2026 es del 01/07/2026" in x and "serían 99.184,78 €" in x
    escribe(b, 2026, 1, [venta("2026-01-20", 100)])
    assert not [x for g, x in avisos(b, 1) if g == "revisa"]


def test_con_el_dia_en_que_empezo_se_eleva_desde_ese_dia(tmp_path):
    """Abrió el 5 de octubre y vendió 14.000 € desde el 10 de noviembre: son 88 días de 365, 58.068 € en un año, y puede. Contando desde la primera venta salían 98.269 €."""
    b = negocio(tmp_path / "b")
    escribe(b, 2026, 4, [venta("2026-11-10", 14000)], regimen_iva="", epigrafe="501.1", inicio="2026-10-05")
    assert not [x for g, x in avisos(b, 1) if "se eleva al año" in x]
    escribe(b, 2026, 4, [venta("2026-11-10", 24000)], regimen_iva="", epigrafe="501.1", inicio="2026-10-05")
    x, = [x for g, x in avisos(b, 1) if g == "antes" and "se eleva al año" in x]
    assert "el negocio empezó el 05/10/2026" in x and "son 99.545,45 €" in x and niveles.aviso(x) != x


def test_ni_una_sociedad_ni_con_una_entre_los_que_la_forman(tmp_path):
    b = negocio(tmp_path / "s", nif="B00000018", forma="sociedad")
    assert [x for g, x in avisos(b, 1) if g == "antes" and "una sociedad no la puede elegir" in x]
    b = negocio(tmp_path / "c", nif="E00000018", forma="atribucion")
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"participes": [{"nif": "00000001R", "nombre": "Prueba, Rosa", "parte": "50"}, {"nif": "00000023T", "nombre": "Prueba, Luis", "parte": "50"}]})
    assert not [x for g, x in avisos(b, 1) if g == "antes"]
    b.guardar_hoja(2027, h | {"participes": [{"nif": "00000001R", "nombre": "Prueba, Rosa", "parte": "50"}, {"nif": "B00000018", "nombre": "Inventos SL", "parte": "50"}]})
    assert [x for g, x in avisos(b, 1) if g == "antes" and "alguno no es una persona (Inventos SL" in x]


def test_un_303_ya_presentado_ese_año(b):
    """El régimen vale para el año entero: quien ya presentó el 303 del 1.er trimestre no puede estar en él."""
    escribe(b, 2027, 1, regimen_iva="")
    cuentas.presentar(b, 2027, 1)
    escribe(b, 2027, 1, regimen_iva="anual")
    assert ["el 1T de 2027 consta como presentado con su 303" in x for g, x in avisos(b, 2) if g == "antes"] == [True]


def test_el_cierre_y_el_excel(b, tmp_path):
    a = cuentas.ver_anual(b, 2027)
    assert not a["fichero_390"] and [x for x in a["avisos"] if "si además hay que presentar el 390" in x]
    v = [x for x in cierre.lista(b, 2027) if "390" in x["que"]]
    assert v and "falta la Orden" in json.dumps(v, ensure_ascii=False)
    p, hechos = cuentas.ficheros(b, 2027, 1)
    excel = next(f for f in hechos if f.name == "1T 2027.xlsx")
    textos = [str(c) for fila in openpyxl.load_workbook(excel).worksheets[0].iter_rows(values_only=True) for c in fila if c]
    assert any(x.startswith("Modelo 303 (IVA, pago a cuenta de la declaración anual): que cobra Hacienda en tu cuenta el 20/04/2027") for x in textos)
    assert not any("_303" in f.name for f in hechos)
