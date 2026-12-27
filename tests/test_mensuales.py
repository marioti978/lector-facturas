"""Gastos de cada mes que un mes no están."""
from datetime import date

import pytest

from facturas.bandeja import Bandeja
from facturas.cuentas import guardar, ver
from facturas.mensuales import avisos, huecos

FIN = date(2026, 10, 31)


def meses(*dias, hasta=FIN, importe=100):
    return [m for _, m in huecos([(f"2026-{d}", importe) for d in dias], hasta)]


@pytest.mark.parametrize("dias, faltan", [
    (("01-31", "02-28", "03-31", "07-31", "08-31", "09-30", "10-31"), [4, 5, 6]),
    (("01-30", "02-28", "03-31", "05-02", "05-29", "06-30", "07-31", "09-05", "09-30", "10-31"), []),  # abril y agosto llegaron tarde
    (("01-01", "02-01", "04-01", "05-01", "07-01", "08-01", "09-01", "10-01"), [3, 6]),
    (("05-01", "06-01", "07-01", "08-01"), [9, 10]),  # dejó de llegar
    (("07-20", "08-20", "09-20"), []),  # el de octubre aún puede llegar
    (("01-10", "03-10", "05-10", "07-10", "09-10"), []),  # cada dos meses
    (("01-28", "03-09", "04-23", "05-26", "07-06", "08-06"), []),  # compras sin día fijo
    (("02-02", "02-09", "02-16", "02-23", "06-01", "06-08"), []),  # cada semana
    (("01-05", "02-05"), []),  # con dos no se sabe
])
def test_huecos(dias, faltan):
    assert meses(*dias) == faltan


def test_si_llegan_juntos_no_falta_ninguno():
    assert huecos([("2026-01-31", 100), ("2026-02-28", 100), ("2026-03-31", 100), ("2026-06-30", 300)], date(2026, 6, 30)) == []


def test_avisos():
    def f(dia, estado="aprobada"):
        return {"estado": estado, "datos": {"fecha": dia, "emisor": "Luz Inventada", "nif_emisor": "B00000018", "total": 50}}
    luz = [f(f"2026-{m:02}-05") for m in (1, 2, 3, 6)]
    sueldo = [{"concepto": "G04", "fecha": f"2026-{m:02}-28", "gasto": 1000} for m in (1, 2, 3, 5, 6)]
    textos = avisos(2026, 2, luz, sueldo, date(2026, 7, 10))
    assert len(textos) == 2 and "Luz Inventada» llega cada mes y no hay nada de abril y mayo." in textos[0] and "Sueldos" in textos[1] and "de abril." in textos[1]
    assert avisos(2026, 1, luz, sueldo, date(2026, 7, 10)) == []  # en el primer trimestre no faltaba nada
    assert len(avisos(2026, 2, [*luz, f("2026-04-05", "revisar"), f("2026-05-05", "apartada")], [], date(2026, 7, 10))) == 1
    assert "de mayo." in avisos(2026, 2, [*luz, f("2026-04-05", "revisar")], [], date(2026, 7, 10))[0]
    assert avisos(2026, 4, luz[:3], [], date(2026, 4, 1)) == []  # lo que aún no ha pasado no falta


def test_si_faltan_de_varios_va_en_una_linea():
    """Un año traído de otro programa daba nueve avisos casi iguales. Lo que más cuesta, delante: la nómina que falta importa más que el periódico."""
    def f(nombre, nif, total, *faltan):
        return [{"estado": "aprobada", "datos": {"fecha": f"2026-{m:02}-05", "emisor": nombre, "nif_emisor": nif, "total": total}} for m in range(1, 10) if m not in faltan]
    sueldos = [{"concepto": "G04", "fecha": f"2026-{m:02}-28", "gasto": 1400} for m in (1, 2, 3, 7, 8, 9)]
    (texto,) = avisos(2026, 3, f("Periódico Inventado", "B00000018", 30, 4) + f("Luz Inventada", "B00000026", 90, 2, 3), sueldos, date(2026, 10, 10))
    assert texto.startswith("Llegan cada mes y les falta alguno: «Sueldos» (abril, mayo y junio); «Luz Inventada» (febrero y marzo); «Periódico Inventado» (abril). Busca")


def test_lo_del_año_anterior():
    def intereses(*dias):
        return [{"concepto": "G23", "fecha": d, "gasto": 20} for d in dias]
    antes = [f"2025-{m:02}-08" for m in range(9, 13)]
    (texto,) = avisos(2026, 1, [], intereses(*antes), date(2026, 4, 10))
    assert texto.startswith("En 2025 llegaba cada mes y en 2026 no hay nada: «Intereses».")
    (texto,) = avisos(2026, 1, [], intereses(*antes, "2026-03-08"), date(2026, 4, 10))
    assert "no hay nada de enero y febrero." in texto
    assert avisos(2026, 1, [], intereses(*antes, "2026-01-08", "2026-02-08", "2026-03-08"), date(2026, 4, 10)) == []
    assert avisos(2025, 4, [], intereses(*antes), date(2026, 4, 10)) == []  # lo que falta en 2026 no es de 2025


def test_sale_en_la_pantalla_del_trimestre(tmp_path):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    sueldos = [{"fecha": f"2025-{m:02}-28", "concepto": "G04", "nombre": "", "importe": "1000"} for m in (1, 2, 3, 5, 6)]
    for version, (t, otros) in enumerate(((1, sueldos[:3]), (2, sueldos[3:]))):
        guardar(b, 2025, t, version, {"ingresos": [], "otros": otros, "tratos": {}, "datos": {"epigrafe": "", "pendiente": "", "beneficio_anterior": ""}})
    assert any("Sueldos» llega cada mes y no hay nada de abril." in x["texto"] for x in ver(b, 2025, 2)["avisos"])
    assert any("en 2026 no hay nada: «Sueldos»" in x["texto"] for x in ver(b, 2026, 1)["avisos"])


def test_de_despues_de_cerrar_no_falta_nada(tmp_path):
    """El negocio cerró el 31 de agosto: en el tercer trimestre faltaba la luz de septiembre, y al cliente se le pedía la de todos los meses siguientes."""
    from facturas.portal import sugerencias
    from test_pantalla import BUENA, meter

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    for m in range(5, 9):
        luz = BUENA | {"emisor": "Luz Inventada SA", "nif_emisor": "A12345674", "numero_factura": f"L-{m}", "fecha": f"2026-{m:02}-15"}
        b.decidir(meter(b, f"luz{m}", luz), "aprobada", luz)

    def faltan(cese):
        h = b.hoja(2026)
        b.guardar_hoja(2026, h | {"version": h["version"] + 1, "datos": h["datos"] | {"cese": cese}})
        return [x["texto"] for x in ver(b, 2026, 3)["avisos"] if "cada mes" in x["texto"]], [x["texto"] for x in sugerencias(b, hoy=date(2026, 12, 24))]
    avisa, pide = faltan("")
    assert avisa == ["«Luz Inventada SA» llega cada mes y no hay nada de septiembre. Busca si falta; si ya no lo pagas, no hagas caso."]
    assert pide == ["Nos falta la factura de Luz Inventada SA de septiembre, octubre, noviembre."]
    assert faltan("2026-08-31") == ([], [])
