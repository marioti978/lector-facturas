"""El libro registro de bienes de inversión (`libro_bienes`): una pestaña más en el fichero de cada impuesto, con las columnas de LSI.xlsx. El
validador público de la AEAT admite los ficheros con ella, pero no la mira (con un tipo de bien o un periodo inventados también los da por
buenos, comprobado el 22-dic-2026): lo que hay dentro se comprueba aquí, a mano."""

from datetime import date

import openpyxl
import pytest
from test_venta_bienes import FABRICA, año, bien

from facturas import modulos, niveles
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, ficheros, guardar_bienes, presentar
from facturas.libro_bienes import BIENES
from facturas.libros import RECIBIDAS
from medicion.casos import _modulo

HOJA = "BIENES-INVERSIÓN"


def filas(fichero, hoja=HOJA, columnas=BIENES):
    """Las líneas de una pestaña, por el nombre de su campo; None si el fichero no la lleva."""
    wb = openpyxl.load_workbook(fichero)
    if hoja not in wb.sheetnames:
        return None
    campos = [c for _, _, c in columnas]
    dia = lambda v: v.date().isoformat() if hasattr(v, "date") else v  # noqa: E731
    return [{c: dia(v) for c, v in zip(campos, x) if c and v is not None} for x in wb[hoja].iter_rows(min_row=3, values_only=True)]


def libro(b, cual, t=4):
    """(del IVA, del IRPF): las líneas de los bienes en los libros de ese trimestre."""
    _, hechos = ficheros(b, cual, t)
    return tuple(filas(next(f for f in hechos if f.suffix == ".xlsx" and f.name[13:14] == letra)) if any(
        f.suffix == ".xlsx" and f.name[13:14] == letra for f in hechos) else None for letra in "CD")


def test_las_columnas_son_las_del_diseño():
    """Cuántas son y dónde empieza cada grupo en la hoja «BIENES-INVERSIÓN» de LSI.xlsx (comparadas una a una el 22-dic-2026)."""
    assert len(BIENES) == 40
    grupos = [(i, g) for i, (g, _, _) in enumerate(BIENES, 1) if g]
    assert (6, "Tipo de Bien") in grupos and (14, "Amortización") in grupos and (27, "Año de Inicio Utilización") in grupos
    assert (31, "Regularización Anual") in grupos and (34, "Baja del Bien") in grupos and (40, "Referencia Externa") in grupos


def test_uno_por_trimestre_y_suma_lo_mismo_que_los_gastos(tmp_path):
    """Una furgoneta de 10.000 € usada al 50 % desde el 1 de abril, al 16 %: se amortizan 5.000 €. 91 días del 2.º trimestre, 10.000 × 16 % ×
    91 / 365 = 398,90; hasta el 30 de septiembre (183), 802,19, y 403,29 el 3.º; hasta el 31 de diciembre (275), 1.205,48. A la mitad:
    199,45, 201,65 (201,645) y 201,65."""
    furgo = bien("Furgoneta", clase="vehiculo", fecha="2026-04-01", afecto="50", identificador="1234 bcd", factura="F-9")
    b = año(tmp_path, 2026, compras=[("F-9", "2026-04-01", 10000)], lista=[furgo])
    iva, irpf = libro(b, 2026)
    assert iva is None and [x["periodo"] for x in irpf] == ["2T", "3T", "4T"]
    assert [x["amortiza"] for x in irpf] == [199.45, pytest.approx(201.65, abs=.011), pytest.approx(201.65, abs=.011)]
    gastos = filas(next(f for f in ficheros(b, 2026, 4)[1] if f.name[13:14] == "D"), "GASTOS", RECIBIDAS)
    for x in irpf:  # como pide la AEAT: el gasto del libro de compras y gastos es la suma de las cuotas de este
        assert [g["gasto"] for g in gastos if g["periodo"] == x["periodo"] and g["concepto"] == "G30"] == [x["amortiza"]]
        assert x["clase"] == "22" and x["identificador"] == "1234BCD" and x["valor"] == 10000 and x["amortizable"] == 5000
        assert x["metodo"] == "01" and x["porcentaje"] == 16 and x["inicio"] == "2026-04-01"
        assert x["numero"] == "F-9" and x["nombre"] == FABRICA[0] and x["nif"] == FABRICA[1] and x["fecha"] == "2026-04-01"
        assert round(x["al_inicio"] + x["amortiza"], 2) == x["al_final"] and round(x["amortizable"] - x["al_final"], 2) == x["pendiente"]
    assert irpf[0]["al_inicio"] == 0 and irpf[1]["al_inicio"] == irpf[0]["al_final"]
    assert libro(b, 2026, 1)[1] is None  # en el primer trimestre todavía no se usaba
    assert [x["periodo"] for x in libro(b, 2026, 2)[1]] == ["2T"]
    b = año(tmp_path, 2027, lista=[furgo])
    assert libro(b, 2027, 1)[1][0]["al_inicio"] == irpf[-1]["al_final"]  # el año siguiente sigue donde acabó este


def test_la_baja_el_dia_siguiente_y_con_su_factura(tmp_path):
    """La fecha de baja es la del primer día que ya no cuenta (nota 18 del diseño). Uno ya amortizado del todo no sale hasta que se vende."""
    b = año(tmp_path, 2026, ventas=[("2026-05-31", "V-7", 3000, 21)], lista=[
        bien("Torno", fecha="2024-01-01", baja="2026-05-31", motivo="02", venta="V-7"),
        bien("Fresadora", fecha="2010-01-01", valor="4000", baja="2026-08-10", motivo="03"),
        bien("Prensa", fecha="2010-01-01", valor="6000"),
        bien("Silla", clase="mobiliario", fecha="2026-02-01", valor="250", escaso="1")])
    _, irpf = libro(b, 2026)
    torno = [x for x in irpf if x["literal"] == "Torno"]
    assert [x["periodo"] for x in torno] == ["1T", "2T"] and "baja" not in torno[0]
    assert (torno[1]["baja"], torno[1]["causa"], torno[1]["venta"]) == ("2026-06-01", "02", "V-7")
    (fresadora,) = [x for x in irpf if x["literal"] == "Fresadora"]
    assert (fresadora["periodo"], fresadora["amortiza"], fresadora["pendiente"], fresadora["baja"], fresadora["causa"]) == ("3T", 0, 0, "2026-08-11", "03")
    assert "venta" not in fresadora and not any(x["literal"] == "Prensa" for x in irpf)
    (silla,) = [x for x in irpf if x["literal"] == "Silla"]
    assert (silla["metodo"], silla["amortiza"], silla["pendiente"], silla["clase"]) == ("06", 250, 0, "24") and "porcentaje" not in silla


def test_el_del_iva_solo_con_lo_que_se_regulariza(tmp_path):
    """La prorrata baja del 50 al 25 %: de un edificio con 420.000 € de IVA se devuelve 420.000 × 25 % / 10 = 10.500 €. Sin las columnas que son
    solo del IRPF, y nada antes del 4.º trimestre."""
    ventas = lambda a, exentas: [(f"{a}-03-20", f"G{a}", 50000, 21), (f"{a}-03-20", f"E{a}", exentas, 0)]  # noqa: E731
    año(tmp_path, 2025, datos={"prorrata": "general", "prorrata_provisional": "50"}, ventas=ventas(2025, 50000), compras=[("ED-1", "2025-02-01", 2000000)])
    b = año(tmp_path, 2026, datos={"prorrata": "general"}, ventas=ventas(2026, 150000),
            lista=[bien("Edificio", clase="edificio", valor="2210000", fecha="2025-02-01", factura="ED-1", identificador="9872023VH5797S0001WX")])
    assert libro(b, 2026, 3)[0] is None
    (x,), irpf = libro(b, 2026)
    assert x == {"año": 2026, "periodo": "4T", "act": "A", "act_tipo": "03", "iae": "6151", "clase": "12", "inicio": "2025-02-01", "fecha": "2025-02-01",
                 "numero": "ED-1", "nif": FABRICA[1], "nombre": FABRICA[0], "base": 2000000, "tipo": 21, "prorrata_de": 50, "deducible_de": 210000,
                 "prorrata": 25, "deducible": 105000, "regulariza": -10500, "externa": x["externa"]}
    assert irpf[0]["identificador"] == "9872023VH5797S0001WX" and not {"prorrata", "base", "regulariza"} & set(irpf[0])


def test_en_modulos_una_linea_al_acabar_el_año(tmp_path):
    """En módulos se amortiza con el coeficiente de su Orden (maquinaria, el 25 %; no el 12 de estimación directa) y una vez al año: el libro lo dice
    así, y en el de gastos no van las amortizaciones con la otra tabla."""
    _modulo("modulos_transporte").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    assert libro(b, 2026, 3)[1] is None
    _, irpf = libro(b, 2026)
    a = anual(b, 2026)["preparado"]
    assert {x["periodo"] for x in irpf} == {"0A"} and {x["metodo"] for x in irpf} == {"01"}
    assert sum(x["amortiza"] for x in irpf) == pytest.approx(modulos.amortizacion(a["bienes"], 2026), abs=.02)
    gastos = filas(next(f for f in ficheros(b, 2026, 4)[1] if f.name[13:14] == "D"), "GASTOS", RECIBIDAS)
    assert not any(x["concepto"] in ("G28", "G29", "G30", "G31") for x in gastos)


def test_una_sociedad_solo_el_del_iva(tmp_path):
    b = año(tmp_path, 2026, datos={"forma": "sociedad", "capital": "3000", "constituida": "2015-01-01"}, lista=[bien(fecha="2025-01-01")])
    assert libro(b, 2026) == (None, None)
    assert not [x for x in anual(b, 2026)["avisos"] if "libro de bienes" in x]


def test_lo_que_le_falta_al_libro(tmp_path):
    b = año(tmp_path, 2026, compras=[("F-1", "2026-03-01", 8000)], lista=[
        bien("Furgoneta", clase="vehiculo", fecha="2025-01-01"), bien("Torno", fecha="2026-03-01", valor="8000", factura="F-1"), bien("Prensa", fecha="2001-01-01")])
    (texto,) = [x for x in anual(b, 2026)["avisos"] if "libro de bienes" in x]
    assert "le falta: la matrícula de Furgoneta; la factura de compra de Furgoneta. " in texto  # la prensa ya está amortizada: no va en el libro
    llano = niveles.aviso(texto)
    assert llano != texto and "la matrícula de Furgoneta" in llano and "«Año»" not in llano


def test_un_bien_dado_de_alta_tarde_va_en_el_trimestre_en_que_se_resta(tmp_path):
    """Lo de un trimestre ya presentado sin su amortización se resta en el siguiente abierto; el libro dice lo mismo que el de gastos."""
    b = año(tmp_path, 2026, ventas=[("2026-02-01", "V-1", 9000, 21)], lista=[])
    presentar(b, 2026, 1)
    guardar_bienes(b, b.bienes["version"], [bien("Torno", fecha="2026-01-01")])
    _, irpf = libro(b, 2026, 2)
    assert [(x["periodo"], x["amortiza"]) for x in irpf] == [("2T", round(10000 * .12 * 181 / 365, 2))]
    assert irpf[0]["inicio"] == date(2026, 1, 1).isoformat()


def test_los_bienes_del_libro_de_otro_programa(tmp_path):
    """Entran en «Año» con lo que ya llevaban amortizado, si no es lo que sale aquí con su porcentaje, y dan lo mismo que donde estaban; dos veces, una."""
    from facturas.libro_bienes import leer, traer

    a = año(tmp_path / "a", 2026, lista=[bien("horno", fecha="2025-03-10", valor="4000"), bien("furgoneta", fecha="2024-06-01", valor="12000", clase="vehiculo", porcentaje="16"),
                                         bien("máquina", fecha="2023-01-01", valor="9000", porcentaje="10", amortizado="5000", amortizado_el="2025-12-31")])
    _, hechos = ficheros(a, 2026, 4)
    del_irpf = next(f for f in hechos if f.suffix == ".xlsx" and f.name[13:14] == "D")
    z = año(tmp_path / "z", 2026)
    assert traer(z, leer(del_irpf)) == 3 and traer(z, leer(del_irpf)) == 0
    suyos = {x["nombre"]: (x["fecha"], x["valor"], x["porcentaje"], x["clase"]) for x in z.bienes["lista"]}
    assert suyos["horno"][:2] == ("2025-03-10", "4000") and suyos["furgoneta"] == ("2024-06-01", "12000", "16", "vehiculo")

    def gasto(b):
        from facturas.cuentas import preparar
        return round(sum(x["gasto"] for x in preparar(b, 2026, 4)["gastos"] if str(x.get("id", "")).startswith("amortizacion:")), 2)
    assert gasto(z) == gasto(a) == 3300  # el 12 % de 4.000, el 16 % de 12.000 y el 10 % de 9.000
    maquina = next(x for x in z.bienes["lista"] if x["nombre"] == "máquina")  # lo de este año sigue de lo que llevaba al empezar
    assert (maquina["amortizado"], maquina["amortizado_el"]) == ("5000", "2025-12-31") and not any(x["amortizado"] for x in z.bienes["lista"] if x["nombre"] != "máquina")
