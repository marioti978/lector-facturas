"""Recibos y facturas sin IVA: lo primero lo ve una persona y lo que es igual pasa solo."""
import pytest

from facturas.bandeja import Bandeja
from facturas.recibos import AVISO, es_recibo

BANCO = "Banco Inventado, S.A."
COMUNIDAD = """Domiciliación de pagos. Cargo
Fecha {dia} Entidad ordenante COM PROP CALLE FALSA 7 Identificador ES43004{nif}
Titular BAR DE EJEMPLO. CUOTA {mes}. Los datos que figuran han sido facilitados por la entidad ordenante
Referencia LOCAL 6000000{ref} Importe {importe} Total {importe}
Banco Inventado, S.A. Calle Inventada 2, NIF A00000018, inscrita en el registro mercantil"""
SEGURO = """Recibo mensual agrupado del pack de seguros de negocio {dia}
Contrato 9690.49 Importe total 272,31
Seguro del local prima neta 61,16 total {local} Seguro de salud prima neta {salud}
Banco Inventado, S.A. Calle Inventada 2, NIF A00000018, inscrita en el registro mercantil"""


@pytest.fixture
def bandeja(tmp_path):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "B00000042"}
    return b


def meter(b, i, texto, fecha, total, numero="", **lectura):
    b.guardar(i, f"{i}.pdf", texto, {"leido": {"emisor": BANCO, "nif_emisor": "A00000018", "numero_factura": numero, "fecha": fecha, "iva": [],
                                              "recargo": 0, "retencion": 0, "total": total}, "visto": False, "contraste": None, "coste": 0, **lectura})


def comunidad(b, i, fecha, mes="ENERO", importe="9,50", nif="H00000018", **lectura):
    meter(b, i, COMUNIDAD.format(dia=fecha, mes=mes, ref=i[-1], importe=importe, nif=nif), fecha, float(importe.replace(",", ".")), **lectura)


def ver(b, i):
    return next(x for x in b.todas() if x["id"] == i)


def aprobar(b, i, **cambios):
    return b.decidir(i, "aprobada", {**ver(b, i)["datos"], **cambios})


def test_el_primero_se_revisa_ya_rellenado(bandeja):
    comunidad(bandeja, "r1", "2026-05-05")
    x = ver(bandeja, "r1")
    assert x["estado"] == "revisar" and x["motivos"] == [{"texto": AVISO, "campo": "emisor"}]
    assert x["datos"]["nif_emisor"] == "H00000018"  # quien cobra, no el banco
    assert x["datos"]["numero_factura"] == "RECIBO-202605" and x["datos"]["iva"] == [{"tipo": 0, "base": 9.5, "cuota": 0}]


def test_los_iguales_pasan_con_lo_que_puso_la_persona(bandeja):
    for i, dia, mes in (("r1", "2026-11-05", "NOVIEMBRE"), ("r2", "2026-12-01", "DICIEMBRE"), ("r3", "2027-01-04", "ENERO")):
        comunidad(bandeja, i, dia, mes)
    assert set(aprobar(bandeja, "r1", emisor="Comunidad Calle Falsa 7", numero_factura="COMUNIDAD-202611")) == {"r2", "r3"}
    assert [(ver(bandeja, i)["datos"]["emisor"], ver(bandeja, i)["datos"]["numero_factura"]) for i in ("r2", "r3")] == [
        ("Comunidad Calle Falsa 7", "COMUNIDAD-202612"), ("Comunidad Calle Falsa 7", "COMUNIDAD-202701")]
    bandeja.decidir("r1", "revisar")  # si se arrepiente, los demás también vuelven
    assert {x["estado"] for x in bandeja.todas()} == {"revisar"}


@pytest.mark.parametrize("cambio", [{"importe": "12,00"}, {"nif": "H00000026"}, {"escaneo": True}])
def test_otro_importe_otro_emisor_o_un_escaneo_no_pasan(bandeja, cambio):
    comunidad(bandeja, "r1", "2026-05-05")
    comunidad(bandeja, "r2", "2026-06-01", "JUNIO", **cambio)
    assert aprobar(bandeja, "r1", emisor="Comunidad Calle Falsa 7") == []


def test_un_recibo_igual_con_otra_fecha_que_la_que_pone(bandeja):
    """El recibo de cada mes solo se distingue por su fecha: si la lectura la inventa, va a otro mes. Pasaba solo."""
    comunidad(bandeja, "r1", "2026-05-05")
    bandeja.guardar("r2", "r2.pdf", COMUNIDAD.format(dia="01/06/2026", mes="JUNIO", ref="2", importe="9,50", nif="H00000018"), {
        "leido": {"emisor": BANCO, "nif_emisor": "A00000018", "numero_factura": "", "fecha": "2026-01-06", "iva": [], "recargo": 0, "retencion": 0, "total": 9.5},
        "visto": False, "contraste": None, "coste": 0})
    assert aprobar(bandeja, "r1", emisor="Comunidad Calle Falsa 7") == []
    assert [m["texto"] for m in ver(bandeja, "r2")["motivos"]] == [AVISO, "la fecha no aparece tal cual en la factura"]


def test_dos_del_mismo_mes_no_pasan(bandeja):
    comunidad(bandeja, "r1", "2026-05-05")
    comunidad(bandeja, "r2", "2026-05-20")
    assert aprobar(bandeja, "r1") == [] and "repetida" in ver(bandeja, "r2")["motivos"][0]["texto"]


def test_de_un_recibo_de_varios_seguros_solo_uno(bandeja):
    def seguro(i, dia, local="61,94", salud="210,37"):
        meter(bandeja, i, SEGURO.format(dia=dia, local=local, salud=salud), dia, 272.31, "9690.49")
    seguro("s1", "2026-06-30")
    seguro("s2", "2026-07-31")
    seguro("s3", "2026-08-31", "70,00", "202,31")  # suma lo mismo, pero la parte del local ha cambiado
    assert ver(bandeja, "s1")["datos"]["numero_factura"] == "9690.49-202606"
    assert aprobar(bandeja, "s1", numero_factura="SEGURO-202607", total=61.94, iva=[{"tipo": 0, "base": 61.94, "cuota": 0}]) == ["s2"]
    d = ver(bandeja, "s2")["datos"]
    assert (d["total"], d["numero_factura"], d["fecha"]) == (61.94, "SEGURO-202608", "2026-07-31")


@pytest.mark.parametrize("texto", ["Factura 12 total 9,50", "Total 9,50 IVA incluido", "Recibo del préstamo 9,50", "Rebut Préstecs 9,50", "Nómina de enero 9,50", ""])
def test_no_todo_lo_que_no_trae_iva_es_un_recibo(texto):
    assert not es_recibo({"total": 9.5, "fecha": "2026-05-05", "iva": []}, texto)


EXENTA = """FACTURA Razón social PAGOS FICTICIOS SL NIF B00000018 Avenida Inventada 20 Madrid
Cliente Bar de Ejemplo, calle Falsa 1. Fecha 10-07-2026 Número de serie y número de factura
08975MI  {n}  Completa  Original  Referencia 08975MI{n}
Servicios de datáfono {mes} unidades 1 precio {importe} base {importe} {regimen}
Total impuestos repercutidos 0,00 TOTAL FACTURA {importe} Por pagar {importe} Recibo domiciliado"""


def exenta(b, i, n, mes, importe="24,00", regimen="EXENTA por el artículo 20", numero=None, **lectura):
    v = float(importe.replace(",", "."))
    b.guardar(i, f"{i}.pdf", EXENTA.format(n=n, mes=mes, importe=importe, regimen=regimen), {
        "leido": {"emisor": "Pagos Ficticios SL", "nif_emisor": "B00000018", "numero_factura": numero or f"08975MI{n}", "fecha": "2026-07-10",
                  "iva": [{"tipo": 0, "base": v, "cuota": 0}], "recargo": 0, "retencion": 0, "total": v}, "visto": False, "contraste": None, "coste": 0, **lectura})


def test_las_exentas_iguales_pasan_y_con_el_numero_entero(bandeja):
    exenta(bandeja, "e1", "7235814", "JULIO", numero="7235814")
    exenta(bandeja, "e2", "7647469", "AGOSTO")
    exenta(bandeja, "e3", "8054758", "SEPTIEMBRE", numero="8054758")
    assert {x["estado"] for x in bandeja.todas()} == {"revisar"}
    assert set(aprobar(bandeja, "e1", numero_factura="08975MI7235814")) == {"e2", "e3"}
    assert ver(bandeja, "e3")["datos"]["numero_factura"] == "08975MI8054758"


@pytest.mark.parametrize("cambio", [{"importe": "30,00"}, {"regimen": "IVA 21 % incluido"}, {"regimen": "EXENTA en parte, resto al 21 %"},
                                    {"numero": "MI76474"}, {"escaneo": True}])
def test_una_exenta_distinta_no_pasa(bandeja, cambio):
    exenta(bandeja, "e1", "7235814", "JULIO")
    exenta(bandeja, "e2", "7647469", "AGOSTO", **cambio)
    assert aprobar(bandeja, "e1") == []
