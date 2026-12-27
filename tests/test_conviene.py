"""Módulos o estimación directa: lo del año calculado de las dos maneras (`conviene`). Los módulos, a mano con la Orden HAC/1425/2025; la estimación directa, a mano y
contra otra carpeta con lo mismo apuntado que sí está en ella."""
import pytest
from facturas import cierre, conviene, renta
from facturas.cuentas import preparar, ver_anual

from test_limites import BAR, EMPRESA, apunta, escribe, negocio

VENTAS = [(2, 15000, ""), (5, 15000, ""), (8, 15000, ""), (11, 15000, "")]
COMPRAS = [(1, 5000), (4, 5000), (7, 5000), (10, 5000)]


def gastos_de_siempre(b, sueldo=True):
    apunta(b, 2026, "otros", 6, concepto="G45", nombre="Cuota", importe="4000")
    if sueldo:
        apunta(b, 2026, "otros", 6, concepto="G04", nombre="Ana", nif="00000002W", importe="12000", retencion="0")


def con_renta(b, **datos):
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"renta": datos, "version": h["version"] + 1})


def test_las_dos_maneras_a_mano(tmp_path):
    """Un bar (673.2) con una persona asalariada, 60.000 € de ventas al 10 % y 36.000 € de gastos sin IVA que deducir."""
    b = negocio(tmp_path / "modulos", ventas=VENTAS, compras=COMPRAS, vehiculo="si")
    gastos_de_siempre(b)
    c = conviene.comparar(b, 2026)
    # módulos: 1.643,93 + 11.413,08 + 944,80 + 957,36 + 982,56 = 15.941,73; menos el 0,10 de la persona asalariada (164,39) = 15.777,34; por 0,90 = 14.199,61;
    # menos el 10 % de 2026 = 12.779,65. Directa: 60.000 − 36.000 = 24.000, menos el 10 % de difícil justificación (hasta 3.000 €) = 21.600
    # IVA: 2 × 2.577,52 + 478,30 + 453,52 + 377,34 = 6.464,20, menos el 1 % de difícil justificación (64,64) = 6.399,56. En el general, 6.000
    assert c["filas"] == [["Lo que gana el negocio, para la renta", 12779.65, 21600.0], ["IVA del año", 6399.56, 6000.0]]
    assert c["falta"] == [] and "elige arriba la comunidad" in c["sin_renta"] and not c["dice"]
    # con la comunidad, también la renta: lo mismo que saldría en otra carpeta con todo igual que esté en estimación directa
    otra = negocio(tmp_path / "directa", ventas=VENTAS, compras=COMPRAS)
    gastos_de_siempre(otra)
    h = otra.hoja(2026)
    otra.guardar_hoja(2026, h | {"datos": {}, "modulos": {}, "version": h["version"] + 1})
    for x in (b, otra):
        con_renta(x, comunidad="madrid")
    c, p = conviene.comparar(b, 2026), preparar(otra, 2026, 4)
    assert not p["datos"]["modulos"] and not p["datos"]["simplificado"]
    en_modulos, en_directa = (renta.calcular(x, 2026)["cuota"]["0595"] for x in (b, otra))
    assert c["filas"][0][2] == renta.calcular(otra, 2026)["d1"]["0231"] and c["filas"][1][2] == round(sum(m["46"] for m, _ in p["modelos"]), 2)
    assert c["filas"][2][1:] == [en_modulos, en_directa] and en_directa > en_modulos > 0
    assert c["filas"][3] == ["Entre la renta y el IVA", round(en_modulos + 6399.56, 2), round(en_directa + 6000, 2)]
    de_mas = c["filas"][3][2] - c["filas"][3][1]
    assert c["dice"].startswith("Con lo que hay apuntado, en estimación directa se habrían pagado ") and c["dice"].endswith(" más." if de_mas > 0 else " menos.")
    # se ve en «Año» y en la lista del cierre, y no cambia nada de lo que se presenta
    assert ver_anual(b, 2026)["conviene"] == c and ver_anual(otra, 2026)["conviene"] is None
    punto, = [x for x in cierre.lista(b, 2026) if "seguir en módulos" in x["que"]]
    assert punto["estado"] == "bien" and punto["donde"] == "/anual#2026/conviene"
    assert punto["detalle"].startswith("con lo apuntado en 2026, entre la renta y el IVA: ") and " € en módulos y " in punto["detalle"] and "falta" not in punto["detalle"]
    con_renta(b)
    assert conviene.en_una_linea(conviene.comparar(b, 2026)).startswith("con lo apuntado en 2026, lo que gana el negocio, para la renta: 12.779,65 € en módulos y 21.600,00 € en ")


def test_dice_lo_que_falta_por_apuntar(tmp_path):
    """En módulos no hace falta apuntar casi nada, y con lo que falta la comparación engaña: se dice, y no se saca ninguna conclusión."""
    b = negocio(tmp_path)
    c = conviene.comparar(b, 2026)
    assert c["filas"] == [] and c["dice"].startswith("No hay ninguna venta de 2026 apuntada") and conviene.en_una_linea(c) == c["dice"]
    escribe(b, 2026, ventas=[(2, 9000, ""), (5, 9000, "")], regimen="simplificado")
    con_renta(b, comunidad="madrid")
    c = conviene.comparar(b, 2026)
    assert c["falta"] == ["No hay ninguna venta apuntada en el 3.º y 4.º trimestre: lo de la estimación directa es solo lo de los demás.",
                          "No hay ninguna compra ni ningún gasto apuntado: en estimación directa restan."]
    assert len(c["filas"]) == 4 and not c["dice"]
    apunta(b, 2026, "otros", 3, concepto="G01", nombre="Género", importe="100")
    falta = conviene.comparar(b, 2026)["falta"]
    assert [x.split(":")[0] for x in falta[1:]] == ["No hay ninguna cuota de autónomo apuntada", "Hay personas asalariadas en los módulos y ningún sueldo apuntado"]
    gastos_de_siempre(b)
    assert len(conviene.comparar(b, 2026)["falta"]) == 1


def test_las_ventas_apuntadas_sin_iva(tmp_path):
    """Con las ventas escritas sin su IVA no se inventa el del régimen general."""
    b = negocio(tmp_path)
    for mes in (2, 5, 8, 11):
        apunta(b, 2026, "ingresos", mes, base="5000", tipo="0")
    c = conviene.comparar(b, 2026)
    assert [f[0] for f in c["filas"]] == ["Lo que gana el negocio, para la renta"] and any("sin su IVA" in x for x in c["falta"])


def test_en_recargo_el_iva_no_cambia(tmp_path):
    """Una tienda en módulos sigue en recargo de equivalencia al pasar a estimación directa: su IVA cobrado es ingreso y no hay 303 que comparar."""
    b = negocio(tmp_path, ventas=VENTAS, enero={"personal no asalariado": 1, "consumo energia electrica": 30, "superficie local": 40}, epigrafe="651.2", regimen="recargo")
    apunta(b, 2026, "otros", 6, concepto="G45", nombre="Cuota", importe="4000")
    con_renta(b, comunidad="madrid")
    c = conviene.comparar(b, 2026)
    # 60.000 + 6.000 de IVA − 4.000 = 62.000, menos 3.000 de difícil justificación (el tope)
    assert [f[0][:5] for f in c["filas"]] == ["Lo qu", "Renta"] and c["filas"][0][2] == 59000 and "en estimación directa se habrían pagado" in c["dice"]


@pytest.mark.parametrize("datos", [{"metodo_irpf": ""}, {"forma": "sociedad"}])
def test_solo_a_quien_esta_en_modulos(tmp_path, datos):
    b = negocio(tmp_path, ventas=[(2, 100, EMPRESA)], enero=BAR)
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": {"regimen_iva": ""} | datos, "version": h["version"] + 1})
    assert conviene.comparar(b, 2026) is None
