"""Lo que cambia en 2027 con el Real Decreto-ley 43/2026 y la Orden de módulos HAC/1161/2026."""
from facturas import modulos
from facturas.bandeja import Bandeja
from facturas.cuentas import guardar, ver
from facturas.ejemplo import crear as ejemplo
from facturas.trimestre import calcular, porcentaje_130
from test_trimestre import crudo, venta


def test_130_al_19_por_ciento():
    assert [porcentaje_130(2026), porcentaje_130(2027), porcentaje_130(2027, 100000), porcentaje_130(2027, 250000)] == [20, 19, 19, 20]
    irpf = calcular(2027, 1, [venta(1, 10000)], [])[0][1]
    dificil = round(10000 * 5 / 100, 2)  # en 2027, otra vez el 5 % con tope de 2.000 €
    assert irpf["02"] == dificil and irpf["04"] == round((10000 - dificil) * 0.19, 2)
    assert calcular(2027, 1, [venta(1, 10000)], [], cifra_negocios=300000)[0][1]["04"] == round((10000 - dificil) * 0.20, 2)


def test_iva_en_declaracion_anual():
    ventas = [venta(q, 1000 * q, 21) for q in (1, 2, 3, 4)]
    t = calcular(2027, 4, ventas, [], anual=1200)
    assert [x[0]["71"] for x in t[:3]] == [300, 300, 300]  # la cuarta parte del año anterior
    v = t[3][0]
    assert v["09"] == 2100 and v["pagos"] == 900 and v["71"] == 1200  # el año entero menos lo pagado
    assert [x[0]["71"] for x in calcular(2027, 3, ventas, [], anual=-50)] == [0, 0, 0]  # si no fue positiva, nada a cuenta


def test_modulos_2027_como_2026_y_el_10_por_ciento_de_2026():
    a6, a7 = modulos.actividad(2026, "673.2"), modulos.actividad(2027, "673.2")
    assert a7["irpf"] == a6["irpf"] and a7["iva"] == a6["iva"] and a7["reduccion"] == 5 and "HAC/1161/2026" in a7["norma"]
    assert len(modulos.actividades(2027)) == len(modulos.actividades(2026))
    assert [modulos.reduccion(2026, q, a6) for q in (1, 4)] == [5, 10] and modulos.reduccion(2027, 4, a7) == 5


def test_avisos_y_errores_de_2027(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    guardar(b, 2027, 1, 0, crudo([{"fecha": "2027-01-31", "base": "1000", "tipo": "21"}], regimen_iva="anual"))
    v = ver(b, 2027, 1)
    textos = " ".join(a["texto"] for a in v["avisos"])
    assert "declaración anual" in textos and "cuota de referencia" in textos and "19 %" in textos and "43/2026" in textos
    guardar(b, 2026, 1, 0, crudo(regimen_iva="anual"))
    assert any(e["campo"] == "regimen_iva" for e in ver(b, 2026, 1)["errores"])
    guardar(b, 2027, 1, 1, crudo(pagos_130="exento", cifra_negocios="60000"))
    assert any("no estás obligado" in a["texto"] for a in ver(b, 2027, 1)["avisos"])
    # lo que se ha dicho no cuadra con la cifra de negocios escrita: el 130 sí tocaba
    guardar(b, 2027, 1, 2, crudo(pagos_130="exento", cifra_negocios="85000"))
    assert any(a["gravedad"] == "antes" and "solo vale si la cifra de negocios" in a["texto"] for a in ver(b, 2027, 1)["avisos"])
    guardar(b, 2027, 1, 3, crudo(pagos_130="aeat", cifra_negocios="85000"))
    v = ver(b, 2027, 1)
    assert any("en marzo" in a["texto"] and "en marzo" in a["llano"] for a in v["avisos"]) and not any("solo vale si" in a["texto"] for a in v["avisos"])
