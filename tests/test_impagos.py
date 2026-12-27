"""Recuperar el IVA de lo que un cliente no paga (`impagos`): cuándo se puede, cuánto, y dónde va la rectificativa que solo baja el IVA."""
import re
import subprocess
import xml.etree.ElementTree as ET
from datetime import date

import pytest
from openpyxl import load_workbook

from facturas import caja, cobros, cuentas, impagos, partidas, resumen, sii
from facturas.emitir import Emision, NoSePuede
from facturas.ficheros_aeat import hacer_anual, leer
from facturas.libros import EXPEDIDAS
from test_cobros import COLEGIO, OBRAS, b, emitir, extracto, pantalla  # noqa: F401 (b y pantalla son de pytest)

HOY = date(2026, 11, 2)
DIFERENTE = {"motivo": "concurso", "libre": True}
IMPAGO = {"motivo": "impago", "reclamada": True, "libre": True}


def registro(b, numserie):
    with b._db() as db:
        return db.execute("SELECT xml FROM registros WHERE numserie = ?", (numserie,)).fetchone()["xml"]


def libro(ruta, hoja):
    campos = [c for _, _, c in EXPEDIDAS]
    return [dict(zip(campos, x)) for x in load_workbook(ruta)[hoja].iter_rows(min_row=3, values_only=True)]


def linea(precio, tipo=21, **k):
    return {"concepto": "Reparación", "cantidad": 1, "precio": precio, "tipo": tipo, **k}


# --- cuánto y cuándo ---
def test_la_rectificativa_solo_baja_el_iva(b):
    n = emitir(b, "2026-02-10", 1000)
    r = impagos.recuperar(b, n, **IMPAGO, hoy=HOY)
    assert (r["tipo"], r["numserie"], r["cuota"], r["total"]) == ("R3", "R2026-00001", -210, -210)
    assert r["desglose"] == [{"tipo": 21, "base": 0, "cuota": -210, "rebaja": -1000}] and r["rectificadas"] == [{"numserie": n, "fecha": "2026-02-10"}]
    xml = registro(b, "R2026-00001")
    for que in ("TipoFactura>R3<", "TipoRectificativa>I<", "BaseImponibleOimporteNoSujeto>0.00<", "CuotaRepercutida>-210.00<", "CuotaTotal>-210.00<",
                "ImporteTotal>-210.00<", f"NumSerieFactura>{n}<", "NIF>B00000018<"):
        assert que in xml, que
    # el cliente sigue debiéndola entera, y no se recupera dos veces
    assert {x["id"]: x["falta"] for x in cobros.ver(b, HOY)} == {n: 1210}
    with pytest.raises(NoSePuede, match="ya se ha recuperado con la R2026-00001"):
        impagos.recuperar(b, n, **IMPAGO, hoy=HOY)
    v = impagos.ver(b, HOY)[n]
    assert (v["hecha"], v["iva"], v["base"], v["avisar"], v["concurso"]) == ("R2026-00001", 210, 1000, "2026-12-02", False)
    # si no tocaba, se anula y todo vuelve a estar como antes; rectificarla como otra cualquiera, no
    with pytest.raises(NoSePuede, match="anúlala"):
        Emision(b).rectificar("R2026-00001", [linea(10)], hoy=HOY)
    Emision(b).anular("R2026-00001")
    assert impagos.ver(b, HOY)[n]["puede"] and impagos.recuperar(b, n, **IMPAGO, hoy=HOY)["numserie"] == "R2026-00002"


@pytest.mark.parametrize("hoy,puede", [("2026-08-10", False), ("2026-08-11", True), ("2027-08-10", True), ("2027-08-11", False)])
def test_de_seis_meses_a_año_y_medio(b, hoy, puede):
    n, hoy = emitir(b, "2026-02-10", 1000), date.fromisoformat(hoy)
    v = impagos.ver(b, hoy)[n]
    assert (v["desde"], v["hasta"], v["puede"]) == ("2026-08-11", "2027-08-10", puede)
    if puede:
        assert impagos.recuperar(b, n, **IMPAGO, hoy=hoy)["cuota"] == -210
    else:
        with pytest.raises(NoSePuede, match="desde el 11/08/2026 hasta el 10/08/2027"):
            impagos.recuperar(b, n, **IMPAGO, hoy=hoy)


def test_quien_vende_mucho_espera_un_año_y_cuenta_desde_la_operacion(b):
    b.guardar_hoja(2026, b.hoja(2026) | {"version": 1, "datos": {"cifra_negocios": "7.000.000"}})
    n = emitir(b, "2026-02-10", 1000, fecha_operacion="2026-01-31")
    v = impagos.ver(b, HOY)[n]
    assert (v["desde"], v["hasta"], v["puede"]) == ("2027-02-01", "2027-07-31", False)


def test_de_lo_pagado_en_parte_solo_lo_que_falta(b):
    """Con dos tipos de IVA, un abono y 605 € cobrados de 1.210: la mitad del IVA de cada tipo (art. 80.Cinco.4.ª)."""
    n = Emision(b).emitir({"tipo": "F1", "cliente": OBRAS, "lineas": [linea(1000), linea(500, 10), linea(100, 0, causa="E1")]}, date(2026, 2, 10))["numserie"]
    Emision(b).rectificar(n, [linea(-100, 10)], hoy=date(2026, 3, 1))
    total = 1210 + 440 + 100
    assert impagos.ver(b, HOY)[n] | {"desde": 0, "hasta": 0} == {"iva": 250, "base": 1500, "desde": 0, "hasta": 0, "puede": True}
    cobros.apuntar(b, n, "2026-04-01", total / 2, "transferencia", hoy=HOY)
    v = impagos.ver(b, HOY)[n]
    assert (v["iva"], v["base"]) == (125, 750)
    r = impagos.recuperar(b, n, **IMPAGO, hoy=HOY)
    assert r["desglose"] == [{"tipo": 10, "base": 0, "cuota": -20, "rebaja": -200}, {"tipo": 21, "base": 0, "cuota": -105, "rebaja": -500}]
    assert r["total"] == -125
    # cobrada entera después: no hay más que hacer
    cobros.apuntar(b, n, "2026-11-02", "", "transferencia", hoy=HOY)
    assert impagos.ver(b, HOY)[n]["base"] == 0


def test_con_retencion_cuenta_lo_que_paga_el_cliente(b):
    n = emitir(b, "2026-02-10", 1000, retencion=15)  # 1.210 menos 150: se cobran 1.060
    assert impagos.ver(b, HOY)[n]["iva"] == 210
    cobros.apuntar(b, n, "2026-04-01", 530, "transferencia", hoy=HOY)
    assert impagos.recuperar(b, n, **IMPAGO, hoy=HOY)["total"] == -105


def test_a_un_cliente_en_recargo_tambien_el_recargo(b):
    n = emitir(b, "2026-02-10", 1000, {"nombre": "Tienda Inventada", "nif": "00000023T", "direccion": OBRAS["direccion"], "recargo": True})
    r = impagos.recuperar(b, n, **IMPAGO, hoy=HOY)
    assert r["desglose"] == [{"tipo": 21, "base": 0, "cuota": -210, "rebaja": -1000, "recargo": 5.2, "cuota_recargo": -52}] and r["total"] == -262
    p, rutas = cuentas.ficheros(b, 2026, 4)
    m = p["modelos"][3][0]
    assert (m["14"], m["15"], m["25"], m["26"]) == (-1000, -210, -1000, -52) and m["46"] == -262
    a = cuentas.anual(b, 2026)["390"]
    assert (a["31"], a["32"], a["45"], a["46"], a.get("44", 0), a["47"]) == (-1000, -210, -1000, -52, 0, 0)
    suya = next(f for f in libro(rutas[1], "EXPEDIDAS") if f["numero"] == r["numserie"])
    assert [suya[c] for c in ("factura", "base", "cuota", "rec_tipo", "recargo", "total")] == ["R3", -1000, -210, 5.2, -52, -262]
    # y el fichero del 390 para la sede: la base y la cuota, en las casillas de lo que no se ha cobrado
    cuentas.guardar_terceros(b, b.terceros["version"], {}, {"nombre": "INVENTADO GARCIA, ANA", "telefono": "", "contacto": ""})
    de = leer(hacer_anual(b, 2026)[0], "390", 2026)[1]
    assert [de[c] for c in ("31", "32", "45", "46")] == [-1000, -210, -1000, -52]


# --- por concurso de acreedores ---
def test_concurso(b):
    n = emitir(b, "2026-02-10", 1000)
    for boe, dice in (("", "Escribe el día"), ("2026-11-03", "Escribe el día"), ("2026-02-01", "antes de la factura"), ("2026-08-01", "acabó el 01/11/2026")):
        with pytest.raises(NoSePuede, match=dice):
            impagos.recuperar(b, n, **DIFERENTE, boe=boe, hoy=HOY)
    r = impagos.recuperar(b, n, **DIFERENTE, boe="2026-08-02", hoy=HOY)
    assert r["tipo"] == "R2" and "concurso" in r["descripcion"]
    assert impagos.ver(b, HOY)[n]["concurso"]


def test_en_concurso_no_hay_que_esperar_ni_importa_la_edad(b):
    nueva, vieja = emitir(b, "2026-10-20", 100), None
    assert not impagos.ver(b, HOY)[nueva]["puede"]
    assert impagos.recuperar(b, nueva, **DIFERENTE, boe="2026-10-30", hoy=HOY)["tipo"] == "R2"
    vieja, tarde = emitir(b, "2026-11-02", 100), date(2029, 1, 10)
    assert impagos.recuperar(b, vieja, **DIFERENTE, boe="2028-12-30", hoy=tarde)["tipo"] == "R2"


# --- cuándo no ---
def test_lo_que_no_se_puede(b):
    n = emitir(b, "2026-02-10", 1000)
    for k, dice in (({}, "reclamarle el pago"), ({"reclamada": True}, "asegurada o avalada"), ({"motivo": "otra cosa"}, "Di si no ha pagado")):
        with pytest.raises(NoSePuede, match=dice):
            impagos.recuperar(b, n, **{"motivo": "impago", **k}, hoy=HOY)
    fuera = Emision(b).emitir({"tipo": "F1", "cliente": {"nombre": "Kunde GmbH", "nif": "DE123456788", "pais": "DE", "direccion": "Berlin"},
                               "lineas": [linea(1000)]}, date(2026, 2, 11))["numserie"]
    exenta = Emision(b).emitir({"tipo": "F1", "cliente": OBRAS, "lineas": [linea(100, 0, causa="E1")]}, date(2026, 2, 12))["numserie"]
    tique = Emision(b).emitir({"tipo": "F2", "lineas": [linea(100)]}, date(2026, 2, 12))["numserie"]
    assert set(impagos.ver(b, HOY)) == {n}
    for cual, dice in ((fuera, "no está en España"), (exenta, "no lleva IVA"), (tique, "factura completa"), ("F2026-00099", "no existe")):
        with pytest.raises(NoSePuede, match=dice):
            impagos.recuperar(b, cual, **IMPAGO, hoy=HOY)
    cobros.apuntar(b, n, "2026-03-01", "", "efectivo", hoy=HOY)
    assert not impagos.ver(b, HOY)
    with pytest.raises(NoSePuede, match="no queda nada por cobrar"):
        impagos.recuperar(b, n, **IMPAGO, hoy=HOY)
    # y nadie hace a mano una rectificativa sin base por otro camino
    with pytest.raises(NoSePuede, match="dilo en esa factura"):
        Emision(b).emitir({"tipo": "R3", "cliente": OBRAS, "lineas": [linea(100)], "rectifica": {"numserie": n, "fecha": "2026-02-10"}}, HOY)


@pytest.mark.parametrize("datos,dice", [({"regimen_iva": "recargo"}, "no declara el IVA"),
                                        ({"regimen_iva": "simplificado"}, "no declara el IVA")])
def test_quien_no_declara_el_iva_de_cada_venta(b, datos, dice):
    b.guardar_hoja(2026, b.hoja(2026) | {"version": 1, "datos": datos})
    n = emitir(b, "2026-02-10", 1000)
    assert not impagos.ver(b, HOY)
    with pytest.raises(NoSePuede, match=dice):
        impagos.recuperar(b, n, **IMPAGO, hoy=HOY)


def test_de_antes_del_criterio_de_caja_resta_el_dia_en_que_se_hace(b):
    """Quien este año se acoge a la caja recupera el IVA de una factura del año pasado: no espera a ningún cobro."""
    n = emitir(b, "2025-10-10", 1000)
    b.guardar_hoja(2026, b.hoja(2026) | {"version": 1, "datos": {"criterio_caja": "si"}})
    r = impagos.recuperar(b, n, **IMPAGO, hoy=HOY)
    assert "regimen" not in r and "ClaveRegimen>01<" in registro(b, r["numserie"])
    p = cuentas.preparar(b, 2026, 4)
    assert p["modelos"][3][0]["15"] == -210 and not any(caja.MARCA.strip("%") in m and r["numserie"] in m for _, m in p["avisos"])


# --- en el criterio de caja ---
def escribir(b, n, texto, año=2026):
    h = b.hoja(año)
    b.guardar_hoja(año, h | {"caja": (h.get("caja") or {}) | {f"emitida:{n}": texto}, "version": h["version"] + 1})


def en_caja(b, *años):
    for a in años:
        b.guardar_hoja(a, b.hoja(a) | {"version": 1, "datos": {"criterio_caja": "si"}})


def iva(b, año):
    """Por trimestres: lo devengado, y lo que resta la de lo no cobrado (14 y 15)."""
    return [(m[0]["27"], m[0].get("14", 0), m[0].get("15", 0)) for m in cuentas.preparar(b, año, 4)["modelos"]]


@pytest.mark.parametrize("hoy,puede", [("2027-12-30", False), ("2027-12-31", True), ("2028-06-30", True), ("2028-07-01", False)])
def test_en_caja_desde_que_acaba_el_año_siguiente_hasta_junio(b, hoy, puede):
    """Arts. 80.Cuatro (A.1.ª y B) y 163 terdecies.Uno de la Ley del IVA."""
    en_caja(b, 2026)
    n, hoy = emitir(b, "2026-02-10", 1000), date.fromisoformat(hoy)
    escribir(b, n, "sin cobrar")
    v = impagos.ver(b, hoy)[n]
    assert (v["desde"], v["hasta"], v["puede"], v["escribir"]) == ("2027-12-31", "2028-06-30", puede, False)
    if puede:
        assert impagos.recuperar(b, n, **IMPAGO, hoy=hoy)["cuota"] == -210
    else:
        with pytest.raises(NoSePuede, match="desde el 31/12/2027 hasta el 30/06/2028"):
            impagos.recuperar(b, n, **IMPAGO, hoy=hoy)


def test_en_caja_se_devenga_y_se_recupera_solo_lo_que_falta(b):
    """1.210 € de febrero de 2025 con 605 cobrados en mayo: 105 de IVA en el 2T de 2025, 105 en el 4T de 2026 y −105 en el 1T de 2027."""
    en_caja(b, 2025, 2026, 2027)
    n = emitir(b, "2025-02-10", 1000)
    escribir(b, n, "10/05/2025: 605 transferencia; sin cobrar", 2025)
    r = impagos.recuperar(b, n, **IMPAGO, hoy=date(2027, 2, 1))
    assert r["desglose"] == [{"tipo": 21, "base": 0, "cuota": -105, "rebaja": -500}] and "regimen" not in r
    assert "ClaveRegimen>01<" in registro(b, r["numserie"])  # resta el día en que se hace: no espera a ningún cobro
    nada = (0, 0, 0)
    assert iva(b, 2025) == [nada, (105, 0, 0), nada, nada]
    assert iva(b, 2026) == [nada, nada, nada, (105, 0, 0)]
    assert iva(b, 2027) == [(-105, -500, -105), nada, nada, nada]
    # los libros: el cobro de verdad, la fecha límite con el medio 03 y la rectificativa
    campos = [c for _, _, c in EXPEDIDAS]

    def filas(año, t):
        return [dict(zip(campos, x)) for x in load_workbook(cuentas.ficheros(b, año, t)[1][1])["EXPEDIDAS"].iter_rows(min_row=3, values_only=True)]
    assert [(f["pago_importe"], f["pago_medio"]) for f in filas(2026, 4) if f["pago_medio"]] == [(605, "01"), (605, "03")]

    suya, = [f for f in filas(2027, 1) if f["factura"] == "R3"]
    assert (suya["base"], suya["cuota"], suya["clave"], suya["pago_medio"]) == (-500, -105, "01", None)
    # y la contabilidad cuadra los tres años
    for año in (2025, 2026, 2027):
        assert all(c["cuadra"] for c in partidas.llevar(b, año)["comprobaciones"])


def test_en_caja_sin_nada_escrito_hay_que_decirlo_antes(b):
    en_caja(b, 2026)
    n, hoy = emitir(b, "2026-02-10", 1000), date(2028, 1, 10)
    assert impagos.ver(b, hoy)[n]["escribir"]
    with pytest.raises(NoSePuede, match="sin cobrar"):
        impagos.recuperar(b, n, **IMPAGO, hoy=hoy)


def test_en_caja_el_concurso_del_cliente(b):
    """Art. 163 sexiesdecies: su IVA se debe el día del auto; después se recupera con la R2, y ya no por no pagar."""
    en_caja(b, 2026)
    n = emitir(b, "2026-02-10", 1000)
    escribir(b, n, "sin cobrar")
    with pytest.raises(NoSePuede, match="15/03/2026 concurso"):
        impagos.recuperar(b, n, **DIFERENTE, boe="2026-09-20", hoy=HOY)
    escribir(b, n, "10/05/2026: 605; 10/09/2026 concurso")
    assert impagos.ver(b, HOY)[n] | {"desde": 0, "hasta": 0} == {
        "iva": 105, "base": 500, "desde": 0, "hasta": 0, "puede": False, "caja": True, "escribir": False, "devengada": "2026-09-10"}
    assert next(x for x in cobros.ver(b, HOY) if x["id"] == n)["falta"] == 605  # se debe el IVA, pero no se ha cobrado
    with pytest.raises(NoSePuede, match="por el concurso"):
        impagos.recuperar(b, n, **IMPAGO, hoy=date(2028, 1, 10))
    assert impagos.recuperar(b, n, **DIFERENTE, boe="2026-09-20", hoy=HOY)["tipo"] == "R2"
    assert iva(b, 2026) == [(0, 0, 0), (105, 0, 0), (105, 0, 0), (-105, -500, -105)]
    suyos = sii.cobros_pagos(cuentas.preparar(b, 2026, 4)["caja"], {}, "00000001R", 2026)
    assert [(dict(x["cobro"])["Importe"], dict(x["cobro"])["Medio"]) for x in suyos] == [("605.00", "04"), ("605.00", "03")]


# --- dónde va ---
def test_va_a_cada_sitio(b):
    """303 del trimestre en que se hace (14 y 15), 390 (31 y 32), 347 (menos), libros (R3), SII y contabilidad; la venta y el IRPF no cambian."""
    n = emitir(b, "2026-02-10", 4000)
    emitir(b, "2026-11-02", 500, COLEGIO)
    antes = cuentas.preparar(b, 2026, 4)["modelos"]
    impagos.recuperar(b, n, **IMPAGO, hoy=HOY)
    p, rutas = cuentas.ficheros(b, 2026, 4)
    m303, m130 = p["modelos"][3]
    assert (m303["14"], m303["15"], m303["27"]) == (-4000, -840, 105 - 840) and m130["01"] == antes[3][1]["01"] == 4500
    assert p["modelos"][0][0]["27"] == 840  # lo del primer trimestre no se toca
    assert not [x for _, x in p["avisos"] if "El IVA no sale" in x]
    a = cuentas.anual(b, 2026)
    r = a["390"]
    assert (r["31"], r["32"], r.get("29", 0), r.get("30", 0)) == (-4000, -840, 0, 0) and (r["33"], r["34"], r["47"]) == (500, 105, 105)
    assert r["99"] == r["108"] == 4500  # lo vendido no cambia
    assert not [x for x in a["avisos"] if "cuadra" in x or "coincid" in x or "difer" in x]
    quien = next(x for x in a["347"] if x["nif"] == "B00000018")
    assert quien["total"] == 4000 and quien["trimestres"] == [4840, 0, 0, -840]
    # en el libro del IVA, con su tipo de factura y su base (el validador de la AEAT no admite una cuota sin ella); en el del IRPF no va
    suya = next(f for f in libro(rutas[1], "EXPEDIDAS") if f["numero"] == "R2026-00001")
    assert (suya["factura"], suya["base"], suya["tipo"], suya["cuota"], suya["total"]) == ("R3", -4000, 21, -840, -840)
    assert {f["numero"] for f in libro(rutas[2], "INGRESOS")} == {n, "F2026-00002"}
    # la contabilidad: el IVA deja de deberse y el cliente debe eso menos en su cuenta; con la pérdida apuntada como gasto, queda a cero
    h = b.hoja(2026)
    h["otros"].setdefault("4", []).append({"fecha": "2026-11-02", "concepto": "G34", "nif": "B00000018", "nombre": "Obras Inventadas del Norte SL", "importe": "4000", "retencion": ""})
    b.guardar_hoja(2026, h)
    llevada = partidas.llevar(b, 2026)
    suyo = [x for x in llevada["asientos"] if "R2026-00001" in x["concepto"]]
    assert len(suyo) == 1 and {(x["cuenta"], x["debe"] - x["haber"]) for x in suyo[0]["apuntes"]} == {("477", 840), ("430", -840)}
    de = [x["debe"] - x["haber"] for a in llevada["asientos"] for x in a["apuntes"] if x["cuenta"] == "430" and "B00000018" in x.get("tercero", "")]
    assert len(de) == 3 and round(sum(de), 2) == 0
    assert not [x for x in llevada["avisos"] if "no cuadra" in str(x)]


def test_en_el_sii(b):
    b.guardar_hoja(2026, b.hoja(2026) | {"version": 1, "datos": {"sii": "1"}})
    n = emitir(b, "2026-02-10", 1000)
    impagos.recuperar(b, n, **IMPAGO, hoy=HOY)
    suyo = [r for r in sii.Suministro(b).registros(2026)[0] if r["numero"] == "R2026-00001"]
    assert len(suyo) == 1 and not suyo[0]["bloquea"] and (suyo[0]["avisos"], suyo[0]["periodo"], suyo[0]["total"]) == ([], (2026, 11), -210)
    xml = ET.tostring(sii.lote("E", {"nif": "00000001R", "nombre": "Taller Inventado"}, suyo), encoding="unicode")
    for que in ("TipoFactura>R3<", "TipoRectificativa>I<", "ImporteTotal>-210.00<", "BaseImponible>0.00<", "CuotaRepercutida>-210.00<", f"NumSerieFacturaEmisor>{n}<"):
        assert que in xml, (que, xml)


def test_en_pdf_pero_no_en_factura_electronica(b, tmp_path):
    n = emitir(b, "2026-02-10", 1000)
    r = impagos.recuperar(b, n, **IMPAGO, hoy=HOY)["numserie"]
    (tmp_path / "f.pdf").write_bytes(Emision(b).pdf(r))
    texto = subprocess.run(["pdftotext", "-layout", tmp_path / "f.pdf", "-"], capture_output=True, text=True, check=True).stdout
    assert "FACTURA RECTIFICATIVA" in texto and f"Rectifica la {n} del 10/02/2026" in texto and "crédito incobrable (art. 80.Cuatro" in texto
    assert re.search(r"Base al 21 %: 0,00 €\s+IVA: -210,00 €", texto) and "TOTAL -210,00 €" in texto
    with pytest.raises(NoSePuede, match="en PDF"):
        Emision(b).ubl(r)
    with pytest.raises(NoSePuede, match="en PDF"):
        Emision(b).facturae(r, firmar=False)


# --- que no se pase el plazo ---
def test_se_recuerda_mientras_hay_plazo(b):
    a = Emision(b)
    a.ajustes = a.ajustes | {"plazo": 30}
    n = emitir(b, "2026-02-10", 1000)

    def dicho(hoy):
        return [x["dicho"] for x in resumen.ver(b, hoy)["pendiente"] if "cobrar" in x["texto"]]

    assert dicho(date(2026, 7, 1)) == ["1 factura emitida vencida sin cobrar (1.210,00 €)"]
    assert dicho(HOY) == ["1 factura emitida vencida sin cobrar (1.210,00 €)",
                          "1 factura sin cobrar de la que puedes recuperar el IVA (210,00 €; hasta el 10/08/2027)"]
    otra = emitir(b, "2026-03-05", 100)
    assert dicho(HOY)[1] == "2 facturas sin cobrar de las que puedes recuperar el IVA (231,00 €; la primera, hasta el 10/08/2027)"
    impagos.recuperar(b, n, **IMPAGO, hoy=HOY), impagos.recuperar(b, otra, **IMPAGO, hoy=HOY)
    assert dicho(HOY) == []  # ya está hecho lo que se puede hacer


def test_en_la_pantalla(pantalla, b):  # noqa: F811
    hoy = date.today()
    dia = impagos._meses(hoy, -8)
    n = emitir(b, dia.isoformat(), 1000)
    _, d = pantalla.pedir("GET", "/api/emitir")
    assert d["impagos"][n]["puede"] and d["impagos"][n]["iva"] == 210
    codigo, r = pantalla.pedir("POST", "/api/emitir/recuperar-iva", {"numserie": n, "motivo": "impago", "reclamada": "si", "libre": True})
    assert codigo == 409 and "reclamarle el pago" in r["error"]  # tiene que ser una marca de verdad
    codigo, r = pantalla.pedir("POST", "/api/emitir/recuperar-iva", {"numserie": n, "motivo": "impago", "reclamada": True, "libre": True})
    assert codigo == 200 and r["impagos"][n]["hecha"] == r["hecha"] and r["cobros"][n]["falta"] == 1210


# --- la que manda un proveedor al que no se le ha pagado ---
RECIBIDA = {"emisor": "Ejemplo SL", "nif_emisor": "B12345674", "numero_factura": "R-1", "fecha": "2026-11-05", "iva": [{"tipo": 21, "base": 0, "cuota": -210}],
            "recargo": 0, "retencion": 0, "total": -210}


def con_la_del_proveedor(b, datos=None, ventas=(("5000", "10"),)):
    from test_pantalla import meter
    from test_tardias import factura, llevar

    for d in (factura("F-1", "2026-02-05"), RECIBIDA):
        b.decidir(meter(b, d["numero_factura"], d), "aprobada", d)
    llevar(b, 2026, datos, [{"fecha": "2026-03-15", "numero": f"V{i}", "hasta": "", "nif": "", "nombre": "", "base": base, "tipo": tipo, "cuota": "", "retencion": ""}
                            for i, (base, tipo) in enumerate(ventas)], t=1)


def test_la_que_manda_un_proveedor_resta_de_lo_deducido(b):
    """Art. 24.2.b del Reglamento del IVA: en el 303 del periodo en que se recibe. Antes salía con base 0 en el libro, que Hacienda no admite, y con
    el aviso de que el IVA no sale."""
    from facturas import comprobar, cuadrar, niveles
    from facturas.libros import RECIBIDAS

    texto = "Ejemplo SL B12345674 Factura rectificativa R-1 05/11/2026. IVA de la F-1, que no se ha pagado. Base 0,00 IVA 21 % -210,00 Total -210,00"
    assert comprobar.motivos(RECIBIDA, texto, "00000001R") == [comprobar.NO_PAGADA]  # la mira siempre una persona
    assert cuadrar.arreglar(RECIBIDA, texto, "00000001R") == RECIBIDA
    con_la_del_proveedor(b)
    p, rutas = cuentas.ficheros(b, 2026, 4)
    m, irpf = p["modelos"][3]
    assert (m["40"], m["41"], m["45"]) == (-1000, -210, -210) and irpf["02"] - irpf["dificil"] == 1000  # el gasto no cambia
    (g, aviso), = [(g, x) for g, x in p["avisos"] if "Ejemplo SL R-1" in x]
    assert g == "antes" and "Se restan 210,00 €" in aviso and "952" in aviso and "casilla 76" not in aviso and niveles.aviso(aviso) != aviso
    assert (r := cuentas.anual(b, 2026)["390"])["639"] == -1000 and r["62"] == -210
    campos = [c for _, _, c in RECIBIDAS]
    suya = dict(zip(campos, list(load_workbook(rutas[1])["RECIBIDAS"].iter_rows(min_row=3, values_only=True))[-1]))
    assert [suya[c] for c in ("numero", "factura", "base", "cuota", "deducible", "total")] == ["R-1", "R3", -1000, -210, -210, -210]
    assert load_workbook(rutas[2])["GASTOS"].max_row == 3  # en el del IRPF, solo la compra
    asiento = next(x for x in partidas.llevar(b, 2026)["asientos"] if "R-1" in x["concepto"])
    assert {(x["cuenta"], x["debe"] - x["haber"]) for x in asiento["apuntes"]} == {("472", -210), ("410", 210)}


def test_la_del_proveedor_con_prorrata_se_debe_lo_que_no_se_dedujo(b):
    """Art. 80.Cinco.5.ª: con la mitad deducida, 105 se restan y los otros 105 se le deben a Hacienda (casilla 76); el gasto no cambia."""
    con_la_del_proveedor(b, {"prorrata": "general", "prorrata_provisional": "50"}, (("5000", "10"), ("5000", "0")))
    p = cuentas.preparar(b, 2026, 4)
    m, irpf = p["modelos"][3]
    assert m["41"] == -105 and irpf["02"] - irpf["dificil"] == 1105
    aviso, = [x for _, x in p["avisos"] if "Ejemplo SL R-1" in x]
    assert "Se restan 105,00 €" in aviso and "Los 105,00 € que no se dedujeron" in aviso and "casilla 76" in aviso
    asiento = next(x for x in partidas.llevar(b, 2026)["asientos"] if "R-1" in x["concepto"])
    assert {(x["cuenta"], x["debe"] - x["haber"]) for x in asiento["apuntes"]} == {("472", -105), ("4750", -105), ("410", 210)}


def test_la_del_proveedor_en_el_sii(b):
    con_la_del_proveedor(b, {"sii": "1"})
    suyo = [r for r in sii.Suministro(b).registros(2026)[0] if r["numero"] == "R-1"]
    xml = ET.tostring(sii.lote("R", {"nif": "00000001R", "nombre": "Taller Inventado"}, suyo), encoding="unicode")
    for que in ("TipoFactura>R3<", "TipoRectificativa>I<", "ImporteTotal>-210.00<", "BaseImponible>0.00<", "CuotaSoportada>-210.00<", "CuotaDeducible>-210.00<"):
        assert que in xml, (que, xml)


def test_la_del_proveedor_a_quien_esta_en_caja(b):
    """Art. 163 quinquiesdecies.Dos: lo que no se pagó no se había deducido; se deduce el día en que el proveedor lo rectifica y ese día resta."""
    from facturas import niveles

    con_la_del_proveedor(b, {"criterio_caja": "si"})
    p = cuentas.preparar(b, 2026, 4)
    aviso, = [x for _, x in p["avisos"] if "«05/11/2026 rectificada»" in x]
    assert "Ejemplo SL F-1" in aviso and niveles.aviso(aviso) != aviso and p["modelos"][3][0]["41"] == -210
    suya, = [k for k, g in p["caja"]["grupos"].items() if not g["venta"]]
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"caja": {suya: "05/11/2026 rectificada"}, "version": h["version"] + 1})
    p = cuentas.preparar(b, 2026, 4)
    m = p["modelos"][3][0]
    assert (m["29"], m["41"], m["45"]) == (210, -210, 0) and not [x for _, x in p["avisos"] if "rectificada»" in x]
