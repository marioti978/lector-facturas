from facturas import niveles
from facturas.apuntes import leer
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, preparar, ver
from facturas.ejemplo import crear as ejemplo
from facturas.retenciones import avisos, modelo_111, modelo_115, resumen_anual

from test_trimestre import factura, gastos


def nomina(t, importe, ret, nif="00000002W", nombre="Ana"):
    return {"t": t, "fecha": f"2026-{3 * t:02d}-28", "numero": "", "nif": "", "nombre": nombre, "base": importe, "tipo": 0, "cuota": 0, "deducible": 0,
            "gasto": importe, "retencion": ret, "concepto": "G04", "sin_factura": True, "nif_perceptor": nif, "de": "prueba"}


def casos():
    g = gastos(factura("gestor", "2026-02-01", [(21, 100), (10, 50)], nif="B00000026", retencion=-22.5),
               factura("local", "2026-02-01", [(21, 1000)], nif="B00000034", retencion=-190),
               factura("sin", "2026-02-01", [(21, 300)]),
               tratos={("B00000034", ""): {"concepto": "G12", "iva": 100, "gasto": 100}})
    return g + [nomina(1, 1323, 66.15), nomina(1, 1323, 66.15), nomina(1, 900, 0, nif="00000003A", nombre="Luis"),
                {**nomina(1, 300, 0), "concepto": "G05"}]  # la Seguridad Social de la empresa no es percepción


def test_111_y_115():
    g = casos()
    m = modelo_111(1, g)
    assert {k: m[k] for k in ("01", "02", "03", "07", "08", "09", "28", "30")} == {
        "01": 2, "02": 3546, "03": 132.3, "07": 1, "08": 150, "09": 22.5, "28": 154.8, "30": 154.8}
    a = modelo_115(1, g)
    assert (a["01"], a["02"], a["03"], a["05"]) == (1, 1000, 190, 190)
    assert modelo_111(2, g)["30"] == 0


def test_un_alquiler_con_mas_del_20_por_ciento_retenido():
    """El formulario del 115 no admite más del 20 % de la base (servicio de validación de la AEAT): se dice antes, y de qué factura."""
    def salen(retencion):
        g = gastos(factura("local", "2026-02-01", [(21, 1000)], nif="B00000034", retencion=-retencion), tratos={("B00000034", ""): {"concepto": "G12", "iva": 100, "gasto": 100}})
        return [x for grave, x in avisos(2026, 1, g, modelo_111(1, g), modelo_115(1, g)) if grave == "antes"]
    assert not salen(190) and not salen(200)
    assert len(malos := salen(285)) == 1 and "285,00 € retenidos de 1.000,00 €" in malos[0] and "no admite más del 20 %" in malos[0]
    assert niveles.aviso(malos[0]).startswith("Al pagar el alquiler del local has descontado 285,00 € de 1.000,00 €")


def test_190_y_180():
    filas = [(f["modelo"], f["clave"], f["nif"], f["importe"], f["retencion"]) for f in resumen_anual(casos())]
    assert filas == [("180", "", "B00000034", 1000, 190), ("190", "A", "00000002W", 2646, 132.3), ("190", "A", "00000003A", 900, 0),
                     ("190", "G", "B00000026", 150, 22.5)]


def test_la_nomina_se_escribe_en_el_trimestre(tmp_path):
    hoja = {"ingresos": {}, "otros": {"1": [{"fecha": "2026-01-31", "concepto": "G04", "nombre": "Ana", "importe": "1.323,00", "nif": "00000002w",
                                             "retencion": "66,15"}]}, "tratos": {}, "datos": {}}
    _, otros, _, _, errores = leer(hoja, 2026)
    assert not errores and (otros[0]["retencion"], otros[0]["nif_perceptor"], otros[0]["nif"]) == (66.15, "00000002W", "")
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    h = b.hoja(2026)
    h["otros"] = hoja["otros"]
    b.guardar_hoja(2026, h)
    p = preparar(b, 2026, 1)
    assert [n for n, _, _ in p["retenciones"]] == ["111 (retenciones)"]
    assert [m["nombre"] for m in ver(b, 2026, 1)["modelos"]] == ["303", "130", "111"]
    assert any("toca ingresar retenciones" in x for _, x in p["avisos"])
    assert anual(b, 2026)["190"][0]["retencion"] == 66.15


def test_un_abono_deja_el_111_en_negativo():
    """La factura de un profesional con retención y, en otro trimestre, su abono: el 111 de ese trimestre sale negativo. Decía «toca
    ingresar retenciones: el 111 (-300,00 €)»; ahora se avisa antes de presentar, no se hace su fichero y, en el 190, quien se queda a
    cero no sale."""
    import pytest

    from facturas import ficheros_aeat
    from facturas.retenciones import avisos

    g = gastos(factura("f", "2026-03-10", [(21, 2000)], nif="00000007F", retencion=-300),
               factura("abono", "2026-07-10", [(21, -2000)], nif="00000007F", retencion=300))
    m = modelo_111(3, g)
    assert (m["08"], m["09"], m["30"]) == (-2000, -300, -300)
    a = avisos(2026, 3, g, m, modelo_115(3, g))
    assert [nivel for nivel, x in a if "El 111 de este trimestre sale negativo (-300,00 €)" in x] == ["antes"]
    assert not any("toca ingresar" in x for _, x in a)
    assert any("toca ingresar retenciones: el 111 (300,00 €)." in x for _, x in avisos(2026, 1, g, modelo_111(1, g), modelo_115(1, g)))
    assert resumen_anual(g) == []
    with pytest.raises(ficheros_aeat.NoSeHace, match="no admite un 111 negativo"):
        ficheros_aeat.m111(ficheros_aeat.diseño("111", 2026), 2026, 3, "00000001R", "INVENTADA", "ANA", m, {})
    # con otra retención en el trimestre que lo deja en positivo, pero la base de profesionales en negativo: tampoco se hace
    g2 = g + [nomina(3, 1323, 400)]
    m2 = modelo_111(3, g2)
    assert m2["30"] == 100 and [nivel for nivel, x in avisos(2026, 3, g2, m2, modelo_115(3, g2)) if "lleva importes en negativo" in x] == ["antes"]


def test_sueldos_sin_nif_no_dan_igual_en_el_111():
    """El número de perceptores (casilla 01) sale del NIF; sin él, de cada texto distinto. El aviso decía «para el 111 da igual»."""
    from facturas.retenciones import avisos

    g = [nomina(1, 4500, 450, nif="", nombre="Nóminas de enero"), nomina(1, 4500, 450, nif="", nombre="Nóminas de febrero")]
    m = modelo_111(1, g)
    assert m["01"] == 2
    aviso, = [x for _, x in avisos(2026, 1, g, m, modelo_115(1, g)) if "sin el NIF del trabajador" in x]
    assert "casilla 01" in aviso and "da igual" not in aviso
