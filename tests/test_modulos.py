"""Módulos (estimación objetiva) e IVA simplificado, con un bar de ejemplo (673.2) calculado a mano con la Orden HAC/1425/2025."""
import json

from facturas import modulos
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, guardar, preparar, ver
from facturas.ejemplo import crear as ejemplo
from test_trimestre import crudo, venta

BAR = {"personal no asalariado": 1, "personal asalariado": 1, "potencia electrica": 10, "mesas": 8, "longitud barra": 6, "maquinas tipo b": 1}
DATOS = {"epigrafe": "673.2", "poblacion": 30000, "un_local": True, "vehiculo": True, "asalariados_antes": 1, "enero": BAR, "media": BAR}


def test_las_tablas_comprobadas_salen_del_boe():
    a = modulos.actividad(2026, "673.2")
    assert [m["importe"] for m in a["irpf"]] == [1643.93, 11413.08, 94.48, 119.67, 163.76, 806.23, 2947.75]
    assert [m["importe"] for m in a["iva"]] == [2577.52, 47.83, 56.69, 62.89, 177.15, 655.45, 0.21]
    assert (a["minima"], a["ingreso_a_cuenta"], a["exceso"], a["reduccion"]) == (6, 2, 19084.78, 5)
    assert set(modulos.signos(a)) == set(BAR) | {"maquinas tipo a"}  # las comisiones de loterías no se cuentan un día: van por trimestres
    assert modulos.comisiones(a)["importe"] == 0.21 and not modulos.comisiones(modulos.actividad(2026, "419.1"))


def test_rendimiento_del_bar():
    a = modulos.actividad(2026, "673.2")
    r = modulos.irpf(a, BAR, DATOS, 0, 2026)
    assert (r["previo"], r["empleo"], r["minorado"]) == (18889.48, 164.39, 18725.09)
    assert r["indices"] == [("Empresa de pequeña dimensión", 0.90)] and r["modulos"] == 16852.58
    assert (r["reduccion"], r["neto"]) == (842.63, 16009.95)
    # sin asalariados y en un pueblo de 3.000 habitantes: 0,75; con dos más que el año anterior, el 0,40 de la diferencia
    assert modulos.irpf(a, BAR | {"personal asalariado": 0}, DATOS | {"poblacion": 3000}, 0, 2026)["indices"] == [("Empresa de pequeña dimensión", 0.75)]
    r = modulos.irpf(a, BAR | {"personal asalariado": 3}, DATOS | {"un_local": False}, 0, 2026)
    assert r["empleo"] == round((0.40 * 2 + 0.10) * 1643.93, 2) and r["indices"][0][0].startswith("Exceso")


def test_131_y_303_del_año():
    a = modulos.actividad(2026, "673.2")
    gasto = {"t": 2, "deducible": 3000, "inversion": False, "clave": "", "cuota": 3000, "fecha": "2026-05-01", "numero": "1", "nombre": "x", "de": "x"}
    ret = venta(1, 1000, retencion=10)
    trimestres = modulos.calcular(2026, 4, a, DATOS, [ret], [gasto], [], beneficio_anterior=20000)
    iva, irpf = trimestres[0]
    assert (irpf["01"], irpf.pct, irpf["02"], irpf["08"], irpf["13"]) == (16009.95, 3, 480.30, 10, 470.30)
    assert iva["47"] == 142.39 and iva["71"] == 142.39
    iva4 = trimestres[3][0]
    assert (iva4["C"], iva4["G"], iva4["L"], iva4["48"], iva4["49"], iva4["50"], iva4["71"]) == (7119.65, 3071.20, 427.18, 4048.45, 427.17, 3621.28, 3621.28)
    # si lo pagado de IVA es mucho, la cuota mínima
    iva4 = modulos.calcular(2026, 4, a, DATOS, [], [gasto | {"deducible": 7000}], [])[3][0]
    assert iva4["48"] == iva4["L"] == 427.18


def test_el_trimestre_en_modulos(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    m = {"epigrafe": "673.2", "poblacion": "30000", "un_local": "si", "vehiculo": "si", "asalariados_antes": "1",
         "enero": {k: str(v) for k, v in BAR.items()}, "media": {}}
    guardar(b, 2026, 1, 0, crudo(regimen_iva="simplificado", metodo_irpf="modulos") | {"modulos": m})
    v = ver(b, 2026, 1)
    assert [x["nombre"] for x in v["modelos"]] == ["303", "131"]
    casillas = {c["casilla"]: c["importe"] for c in v["modelos"][1]["casillas"]}
    assert casillas["01"] == 16009.95 and casillas["13"] == 480.30
    assert {c["casilla"]: c["importe"] for c in v["modelos"][0]["casillas"]}["71"] == 142.39
    assert any(a["epigrafe"] == "673.2" for a in v["actividades_modulos"])
    textos = " ".join(a["texto"] for a in v["avisos"])
    assert "unidades medias del año" in textos
    # el epígrafe del IAE sale de la actividad si no se ha escrito; si se escribe, manda lo escrito
    assert "Falta el epígrafe" not in textos and preparar(b, 2026, 1)["datos"]["epigrafe"] == "6732"
    guardar(b, 2026, 1, 1, crudo(regimen_iva="simplificado", metodo_irpf="modulos", epigrafe="673.1") | {"modulos": m})
    assert preparar(b, 2026, 1)["datos"]["epigrafe"] == "6731"
    assert any("no se presenta el 390" in x for x in anual(b, 2026)["avisos"])
    # simplificado sin módulos, o módulos de una actividad que no se calcula: se dice
    guardar(b, 2026, 1, 2, crudo(regimen_iva="simplificado") | {"modulos": m})
    assert any(e["campo"] == "regimen_iva" for e in ver(b, 2026, 1)["errores"])
    guardar(b, 2026, 1, 3, crudo(regimen_iva="simplificado", metodo_irpf="modulos") | {"modulos": m | {"epigrafe": "721.2", "enero": {"personal asalariado": "dos"}}})
    v = ver(b, 2026, 1)
    assert any("721.2" in a["texto"] for a in v["avisos"]) and any(e["lista"] == "modulos" for e in v["errores"])
    # una actividad que junta varios epígrafes no dice cuál es
    guardar(b, 2026, 1, 4, crudo(regimen_iva="simplificado", metodo_irpf="modulos") | {"modulos": m | {"epigrafe": "642.1, 2, 3 y 4"}})
    assert preparar(b, 2026, 1)["datos"]["epigrafe"] == ""


def test_el_json_de_la_orden_se_puede_rehacer():
    o = json.loads((modulos.CARPETA / "2026.json").read_text())
    assert o["año"] == 2026 and "HAC/1425/2025" in o["norma"] and len(o["actividades"]) > 60


def test_el_caso_practico_de_la_aeat():
    """Manual práctico de Renta 2024, caso de un bar de categoría especial (673.1), con los mismos módulos que en 2026."""
    a = modulos.actividad(2026, "673.1")
    cuenta = {"personal asalariado": 3.66, "personal no asalariado": 1, "potencia electrica": 35, "mesas": 8, "longitud barra": 10, "maquinas tipo b": 1}
    r = modulos.irpf(a, cuenta, {"asalariados_antes": 3}, 6050, 2026)
    assert (r["previo"], r["empleo"], r["minorado"], r["modulos"], r["reduccion"]) == (50111.95, 2693.38, 41368.57, 44603.33, 2230.17)


def test_comercio_y_otras_actividades():
    assert len(modulos.actividades(2026)) > 50
    fuera = {e for e, _ in modulos.actividades(2026)}
    assert {"644.1", "651.2", "972.1", "721.2", "757"} <= fuera
    ropa = modulos.actividad(2026, "651.2")
    assert "iva" not in ropa and ropa["exceso"] == 24848.0
    r = modulos.irpf(ropa, {"personal no asalariado": 1, "superficie local": 60}, {"un_local": True, "vehiculo": True, "poblacion": 50000}, 0, 2026)
    assert r["indices"] == [("Empresa de pequeña dimensión", 0.80)]


def test_comercio_en_simplificado_se_avisa(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    m = {"epigrafe": "651.2", "enero": {"personal no asalariado": "1"}}
    guardar(b, 2026, 1, 0, crudo(regimen_iva="simplificado", metodo_irpf="modulos") | {"modulos": m})
    v = ver(b, 2026, 1)
    assert any("recargo de equivalencia" in a["texto"] and "no tiene módulos de IVA" in a["texto"] for a in v["avisos"])
    guardar(b, 2026, 1, 1, crudo(regimen_iva="recargo", metodo_irpf="modulos") | {"modulos": m})
    assert [x["nombre"] for x in ver(b, 2026, 1)["modelos"]] == ["131"]


def test_empezar_a_mitad_de_año():
    from datetime import date

    a = modulos.actividad(2026, "673.2")
    md = DATOS | {"alta": date(2026, 5, 16), "media": {}}
    t = modulos.calcular(2026, 4, a, md, [], [], [])
    r = modulos.irpf(a, BAR, md, 0, 2026)
    assert r["indices"][-1] == ("Inicio de actividad", 0.80)  # empezó este año: índice del primer año
    lleno = round(r["neto"] * 3 / 100, 2)
    cuarto = round((r["modulos"] - round(r["modulos"] * 0.10, 2)) * 3 / 100, 2)  # en el 4T de 2026, reducción del 10 % (RDL 43/2026)
    assert [x[1]["02"] for x in t] == [0, round(r["neto"] * 3 / 100 * 46 / 91, 2), lleno, cuarto]  # el 2T, por sus 46 días de 91
    assert [x[0].get("47", 0) for x in t[:3]] == [0, round(7119.65 * 2 / 100 * 46 / 91, 2), 142.39]
    assert t[1][0]["parte"] == round(46 / 91 * 100, 2)
    # sin media escrita, lo del alta por los días del año que hubo actividad (230 de 365)
    assert t[3][0]["C"] == modulos.iva_devengada(a, {k: round(v * 230 / 365, 2) for k, v in BAR.items()})


def test_cesar_a_mitad_de_año():
    from datetime import date

    a = modulos.actividad(2026, "673.2")
    t = modulos.calcular(2026, 4, a, DATOS | {"baja": date(2026, 8, 15)}, [], [], [])
    assert [x[1]["02"] for x in t] == [480.30, 480.30, round(16009.95 * 3 / 100 * 46 / 92, 2), 0]
    # el trimestre del cese ingresa a cuenta por sus días (46 de 92) y la cuota del año va en el 4T, la última declaración del
    # ejercicio: el formulario del 303 no admite la liquidación del año en otro periodo (ServaliDos, 22-dic-2026: E020431 y siguientes)
    assert [x[0].get("47", 0) for x in t] == [142.39, 142.39, 71.2, 0]
    assert "48" not in t[2][0] and t[2][0]["71"] == 71.2 and not t[2][0].detalle["ultimo"]
    assert t[3][0]["48"] and t[3][0]["49"] == 355.98 and t[3][0]["71"] == t[3][0]["50"] == round(t[3][0]["48"] - 355.98, 2)
    assert t[3][0].detalle["ultimo"] and t[3][1]["02"] == 0  # después del cese no hay pago del 131


def test_alta_y_baja_se_leen(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    m = {"epigrafe": "673.2", "enero": {"personal no asalariado": "1"}, "alta": "2025-03-01", "baja": "no sé"}
    guardar(b, 2026, 1, 0, crudo(regimen_iva="simplificado", metodo_irpf="modulos") | {"modulos": m})
    errores = {e["campo"]: e["texto"] for e in ver(b, 2026, 1)["errores"] if e["lista"] == "modulos"}
    assert errores == {"alta": "tiene que ser de 2026", "baja": "«no sé» no es una fecha"}


def test_heladeria_de_temporada():
    """676, abierta 120 días (índice 1,35): cada trimestre paga por sus días, a razón de lo del año entre los días del año anterior.
    Las unidades de los pagos son las del año anterior (instrucción 3), que ya van por sus días y sus horas: 6 mesas abiertas 110 días
    son 1,80. El formulario de Hacienda las cuenta así, sobre 365 y cortando en el segundo decimal (ServaliDos, 22-dic-2026)."""
    a = modulos.actividad(2026, "676")
    u = {"personal no asalariado": 0.33, "potencia electrica": 3.01, "mesas": 1.80}
    md = {"temporada": 120, "dias_antes": 110, "dias2": 30, "dias3": 90, "mesas_capacidad": [(6, 4)], "enero": u, "media": {}}
    assert modulos.mesas(md) == 1.80 and modulos.mesas(md, 200) == 3.28 and modulos.mesas({"mesas_capacidad": [(6, 4), (2, 2)]}) == 7
    assert modulos.mesas({"mesas_capacidad": [(1, 3), (1, 5)]}, 110) == 0.60  # se corta la suma, no cada tamaño (0,22 + 0,37)
    r = modulos.irpf(a, u, md, 0, 2026)
    assert ("Temporada", 1.35) in r["indices"]
    t = modulos.calcular(2026, 4, a, md, [], [], [])
    assert [x[1]["01"] for x in t] == [0, round(r["neto"] * 30 / 110, 2), round(r["neto"] * 90 / 110, 2), 0]
    assert [x[1]["02"] for x in t] == [round(x[1]["01"] * 2 / 100, 2) for x in t]  # sin asalariados, el 2 %
    assert [x[1].detalle["dias"] for x in t] == [0, 30, 90, 0]  # los días de ejercicio del trimestre que lleva el 131
    devengada = modulos.iva_devengada(a, u)
    assert [x[0].get("47", 0) for x in t[:3]] == [0, round(devengada / 110 * 30 * 6 / 100 * 1.35, 2), round(devengada / 110 * 90 * 6 / 100 * 1.35, 2)]
    assert t[0][0].detalle["dias"] == 0 and t[0][0].detalle["unidades"] == u  # el trimestre que no abre también se declara, con cero
    # el año: lo que no se escribe en la media vale lo del año anterior por lo que cambia la temporada (120 días por 110), y las mesas,
    # por los días de este año (6 × 120 / 365 = 1,97); lo que sale y la cuota mínima, por el índice
    v = t[3][0]
    media = {"personal no asalariado": 0.36, "potencia electrica": 3.28, "mesas": 1.97}
    assert v["Z"] == 1.35 and v["C"] == modulos.iva_devengada(a, media) and v.detalle["dias_mesas"] == 120 and v.detalle["unidades"] == media
    assert v["48"] == max(round((v["C"] - v["G"]) * 1.35, 2), round(v["L"] * 1.35, 2))
    avisos = [x for _, x in modulos.avisos(2026, a, md | {"dias2": None, "dias3": None})]
    assert any("días abre en cada trimestre" in x for x in avisos) and not any("mesas por capacidad suman" in x for x in avisos)
    # las mesas de la primera columna, sin contar por días: no cuadran con las que cuenta el formulario
    assert any("suman 1,80 mesas de cuatro (por los 110 días" in x for _, x in modulos.avisos(2026, a, md | {"enero": u | {"mesas": 6}}))


def test_las_mesas_del_año_por_dias():
    """En la liquidación del IVA del año el formulario del 303 cuenta las mesas por los días que estuvieron puestas, sobre 365 y cortando
    en el segundo decimal: las del programa salen igual, también si la media escrita se redondeó de otra manera."""
    bar = modulos.actividad(2026, "673.2")
    u = {"personal no asalariado": 1, "mesas": 6}
    md = {"enero": u, "media": {"personal no asalariado": 1, "mesas": 3.29}}  # 6 mesas 200 días: 3,2877
    assert modulos.mesas_del_año(2026, md, md["media"]) == (3.28, 200)
    v = modulos.calcular(2026, 4, bar, md, [], [], [])[3][0]
    assert v.detalle["unidades"]["mesas"] == 3.28 and v.detalle["dias_mesas"] == 200
    assert v["C"] == modulos.iva_devengada(bar, {"personal no asalariado": 1, "mesas": 3.28})
    assert any("van en el 303 del 4.º trimestre como 3,28" in x for _, x in modulos.avisos(2026, bar, md))
    # la media que cuadra con sus días no avisa; sin escribirla, los días del año con actividad (alta el 1 de abril: 275)
    assert not any("van en el 303" in x for _, x in modulos.avisos(2026, bar, md | {"media": {"mesas": 4.52}}))
    from datetime import date

    md = {"enero": u, "media": {}, "alta": date(2026, 4, 1)}
    assert modulos.mesas_del_año(2026, md, modulos.media_del_año(2026, md)[0]) == (4.52, 275)
    assert modulos.mesas_del_año(2026, {"enero": u, "media": {"mesas": 7}}, {"mesas": 7}) == (6, 365)  # no más que las que hay todo el año


def test_indices_especiales():
    taxi = modulos.actividad(2026, "721.2")
    u = {"personal no asalariado": 1, "distancia recorrida": 50, "potencia fiscal vehiculo": 15}
    r = modulos.irpf(taxi, u, {"poblacion": 30000, "un_local": True, "vehiculo": True}, 0, 2026)
    assert r["indices"] == [("Taxi", 0.85)]  # de 10.001 a 50.000 habitantes; y sin el de pequeña dimensión
    assert any("población" in x for _, x in modulos.avisos(2026, taxi, {"enero": u}))
    camion = modulos.actividad(2026, "722")
    assert camion["iva"][0]["importe"] == 4149.99  # el IVA de mercancías, no el de residuos
    for transporte, i in (("un_vehiculo", 0.80), ("tractocamiones", 0.90), ("un_tractocamion", 0.75), ("", 1.00)):
        assert modulos.irpf(camion, {"personal no asalariado": 1}, {"transporte": transporte}, 0, 2026)["indices"][0][1] == i
    assert modulos.especial(modulos.actividad(2026, "757"), {"transporte": "un_vehiculo"})[1] == 0.80
    assert modulos.especial(modulos.actividad(2026, "721.1 y 3"), {"transporte": "un_vehiculo"})[1] == 0.80
    libreria, prensa = sorted((modulos.actividad(2026, e) for e, _ in modulos.actividades(2026) if e.startswith("659.4")), key=lambda a: "excepto" not in a["actividad"])
    # las dos del 659.4 nombran los quioscos: la librería, para decir que no lo es. Llevaba el índice del quiosco y pagaba un 20 % de menos
    assert modulos.especial(libreria, {"poblacion": 8000}) is None and not modulos.quiosco(libreria) and modulos.quiosco(prensa)
    assert modulos.irpf(libreria, {"personal no asalariado": 1}, {"poblacion": 8000}, 0, 2026)["indices"] == []
    assert [modulos.especial(prensa, d)[1] for d in ({"madrid_barcelona": True}, {"poblacion": 200000}, {"poblacion": 8000})] == [1.00, 0.95, 0.80]
    # el quiosco sí puede ser además empresa de pequeña dimensión
    r = modulos.irpf(prensa, {"personal no asalariado": 1}, {"poblacion": 8000, "un_local": True, "vehiculo": True}, 0, 2026)
    assert [n for n, _ in r["indices"]] == ["Quiosco de prensa", "Empresa de pequeña dimensión"]
    # el IVA de los servicios accesorios de un minorista (asar pollos) no es el de su actividad
    assert "iva" not in modulos.actividad(2026, "642.5")


def test_cada_signo_al_centimo():
    """Los formularios del 131 y el 303 suman el importe de cada signo ya redondeado: con la suma sin redondear no admitían el fichero (un céntimo)."""
    a, u = modulos.actividad(2026, "676"), {"personal asalariado": 1.5, "personal no asalariado": 1, "potencia electrica": 25, "mesas": 15}
    assert [n for _, n in modulos.por_signo(a["iva"], u)] == [9543.88, 3543, 690.75, 0, 0]  # 2,5 × 3.817,55 = 9.543,875
    assert modulos.iva_devengada(a, u) == 13777.63


def test_las_horas_de_quienes_trabajan_sin_sueldo():
    """Lo que pasa de una persona son horas del cónyuge: al 50 % sin asalariados (o con uno); enteras, con más. Más de 1.800 no las admite el formulario."""
    horas = modulos.horas_no_asalariados
    assert horas({}, 1) == (1800, 0, 0) and horas({}, 0.25) == (450, 0, 0) and horas({}, 1.5) == (1800, 1800, 0) and horas({}, 1.25, 1) == (1800, 900, 0)
    assert horas({}, 2) is None and horas({}, 2, 1.5) == (1800, 1800, 0) and horas({"personas": 2}, 2, 1) is None  # dos a media jornada son una
    assert horas({"horas_titular": 1800, "horas_hijos": 900}, 2) == (1800, 0, 900)
    bar, md = modulos.actividad(2026, "673.2"), {"enero": {"personal no asalariado": 2, "potencia electrica": 10}}
    assert [g for g, x in modulos.avisos(2026, bar, md) if "2,00 personas no asalariadas" in x and "(1,5:" in x] == ["antes"]
    assert not any("no asalariadas a 1 de enero" in x for _, x in modulos.avisos(2026, bar, md | {"horas_titular": 1800, "horas_conyuge": 1800, "horas_hijos": 1800}))


def test_el_ejemplo_de_la_rebaja_por_empleo_de_la_aeat():
    """Manual práctico de Renta 2024: restaurante de dos tenedores, de 3,85 a 5,78 unidades y de 4 a 6 personas: 4.978,66 €."""
    a = modulos.actividad(2026, "671.4")
    datos = {"asalariados_antes": 3.85, "personas": 6, "personas_antes": 4}
    assert modulos.irpf(a, {"personal asalariado": 5.78}, datos, 0, 2026)["empleo"] == 4978.66
    # si no sube el número de personas, no hay 0,40: todo va por tramos
    r = modulos.irpf(a, {"personal asalariado": 5.78}, datos | {"personas": 4}, 0, 2026)
    assert r["empleo"] == round((0.10 + 2 * 0.15 + 2 * 0.20 + 0.78 * 0.25) * 3709.88, 2)


def test_pasteleria_con_dos_modulos_de_asalariados():
    """La Orden no dice cómo va la rebaja por empleo con la gente repartida entre fabricación y resto. El formulario del 131 (servicio de validación de la AEAT,
    23-dic-2026): los tramos con la suma y el coeficiente por lo que da de media una unidad."""
    pan = modulos.actividad(2026, "644.1")
    r = modulos.irpf(pan, {"personal asalariado fabricacion": 2.48, "resto personal asalariado": 6.11, "personal no asalariado": 1}, {}, 0, 2026, fraccionado=True)
    assert r["empleo"] == 4415.21  # (0,10 + 2 × 0,15 + 2 × 0,20 + 3 × 0,25 + 0,59 × 0,30) × (2,48 × 6.248,22 + 6,11 × 1.058,17) / 8,59
    a = modulos.actividad(2026, "644.3")
    assert a and len(modulos._asalariados(a)) == 2
    u = {"personal asalariado fabricacion": 1, "resto personal asalariado": 0.5, "personal no asalariado": 1}
    md = {"enero": u, "un_local": True, "vehiculo": True}
    r = modulos.irpf(a, u, md, 0, 2026)
    assert r["empleo"] == round((0.10 + 0.5 * 0.15) * (6367.89 + 0.5 * 1014.08) / 1.5, 2) == 802.08
    assert r["indices"] == [("Empresa de pequeña dimensión", 0.90)]  # 1,5 asalariados: hasta 2
    assert [g for g, x in modulos.avisos(2026, a, md) if "entre fabricación y resto" in x] == ["ojo"]
    assert not any("entre fabricación y resto" in x for _, x in modulos.avisos(2026, a, md | {"empleo": 500}))
    assert modulos.irpf(a, u, md | {"empleo": 500}, 0, 2026)["empleo"] == 500
    assert modulos.porcentaje_131(a, u) == 4
    assert modulos._unidades(next(m for m in a["iva"] if "empleado" in m["definicion"].lower()), u) == 2.5


def test_amortizacion_del_pago_con_alta_a_mitad_de_año():
    """Para el pago fraccionado, la amortización de un año entero (coeficiente máximo) de lo que ya se usa el día del alta (instrucción 3
    del anexo II): unas mesas compradas para abrir cuentan aunque no estuvieran a 1 de enero."""
    from datetime import date

    mesas = {"clase": "mobiliario", "desde": date(2026, 4, 1), "valor": 6000, "afecto": 100}
    viejo = {"clase": "maquinaria", "desde": date(2025, 6, 1), "valor": 8000, "afecto": 100}
    gastado = {"clase": "vehiculo", "desde": date(2019, 3, 1), "valor": 40000, "afecto": 100}
    assert modulos.amortizacion([mesas, viejo, gastado], 2026, hasta=date(2026, 4, 1)) == 1500 + 2000
    assert modulos.amortizacion([mesas, viejo], 2026, hasta=date(2026, 1, 1)) == 2000  # a 1 de enero las mesas aún no estaban
    assert modulos.amortizacion([mesas], 2026) == round(1500 * 275 / 365, 2)  # la del año, por días


def test_sin_actividad_en_el_trimestre_no_hay_rebaja_del_131():
    """Antes del alta o después del cese no hay pago: tampoco la rebaja por beneficio bajo, que dejaría un negativo para restar luego."""
    from datetime import date

    a = modulos.actividad(2026, "673.2")
    t = modulos.calcular(2026, 4, a, DATOS | {"alta": date(2026, 4, 1), "media": {}}, [], [], [], beneficio_anterior=0)
    assert [x[1]["09"] for x in t] == [0, 100, 100, 100] and t[0][1]["13"] == 0 and t[1][1]["11"] == 0
    t = modulos.calcular(2026, 4, a, DATOS | {"baja": date(2026, 9, 30)}, [], [], [], beneficio_anterior=0)
    assert [x[1]["09"] for x in t] == [100, 100, 100, 0] and t[3][1]["13"] == 0


def test_sin_ningun_dato_base_el_2_por_ciento_de_las_ventas(tmp_path):
    """Orden HAC/1425/2025, instrucciones 4 y 5 del IRPF: sin ningún dato-base, el pago es el 2 % de las ventas o ingresos del trimestre
    (casillas 03 y 04 del 131), también si se empieza a mitad de año. A mano: 1T 12.000 → 240; 2T 8.000 y un abono de 500 → 150."""
    from datetime import date

    a = modulos.actividad(2026, "673.2")
    md = {"epigrafe": "673.2", "sin_datos_base": True, "enero": {}, "media": {}}
    ventas = [venta(1, 12000), venta(2, 8000), venta(2, -500), venta(3, 0)]
    t = modulos.calcular(2026, 3, a, md, ventas, [], [], beneficio_anterior=20000)
    assert [(x[1]["03"], x[1]["04"], x[1]["02"], x[1]["13"]) for x in t] == [(12000, 240, 0, 240), (7500, 150, 0, 150), (0, 0, 0, 0)]
    assert "previo" not in t[0][1] and t[0][1].pct == 2 and len(t[1][1].lineas["03"]) == 2
    # con la rebaja por beneficio bajo el año anterior (art. 110.3.c del Reglamento): 240 − 100
    assert modulos.calcular(2026, 1, a, md, ventas, [], [], beneficio_anterior=0)[0][1]["13"] == 140
    # empezando a mitad de año, las ventas del trimestre, sin repartir por días
    t = modulos.calcular(2026, 2, a, md | {"alta": date(2026, 5, 16)}, [venta(2, 3000)], [], [])
    assert t[1][1]["04"] == 60 and "parte" not in t[1][1]
    avisos = modulos.avisos(2026, a, md)
    assert any("2 % de las ventas" in x for _, x in avisos) and not any("faltan las unidades" in x for _, x in avisos)
    assert any(g == "antes" and "casilla 47" in x for g, x in avisos)
    # en la pantalla: la marca se guarda y el 131 enseña 03 y 04 con su cuenta
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    m = {"epigrafe": "673.2", "sin_datos_base": "si", "enero": {}, "media": {}}
    guardar(b, 2026, 1, 0, crudo([{"fecha": "2026-02-28", "base": "9.000", "tipo": "10"}], regimen_iva="simplificado", metodo_irpf="modulos")
            | {"modulos": m})
    v = ver(b, 2026, 1)
    assert v["modulos"]["sin_datos_base"] == "si"
    c131 = {c["casilla"]: c for c in v["modelos"][1]["casillas"]}
    assert c131["03"]["importe"] == 9000 and c131["04"]["importe"] == 180 and c131["04"]["como"].startswith("El 2 % de 03")


def test_horas_de_no_asalariados_y_mesas_por_capacidad():
    """Anexo II de la Orden, reglas 1.ª y 8.ª: el titular por su tiempo (al 75 % con discapacidad); cónyuge e hijos al 50 % si el titular
    va por entero y no hay más de un asalariado; la mesa es de cuatro plazas."""
    from facturas.modulos import mesas, no_asalariados

    assert no_asalariados({}) is None and mesas({}) is None
    assert no_asalariados({"horas_titular": 1800}) == 1
    assert no_asalariados({"horas_titular": 1800, "horas_conyuge": 1800}) == 1.5
    assert no_asalariados({"horas_titular": 1800, "horas_conyuge": 1800}, asalariados=2) == 2  # más de un asalariado: sin el 50 %
    assert no_asalariados({"horas_titular": 900, "horas_conyuge": 1800}) == 1.5  # titular a media jornada: cónyuge entero
    assert no_asalariados({"horas_titular": 1800, "titular_discapacidad": True, "horas_hijos": 900}) == 1  # 0,75 + 0,25
    # el ejemplo del manual de Renta: titular con discapacidad y cónyuge, 1.391 horas cada uno
    assert no_asalariados({"horas_titular": 1391, "titular_discapacidad": True, "horas_conyuge": 1391}) == 1.35
    assert mesas({"mesas_capacidad": [(6, 4), (2, 2)]}) == 7
    assert mesas({"mesas_capacidad": [(3, 6)]}) == 4.5


def test_la_media_del_año_escrita_a_medias_no_deja_signos_a_cero():
    """Quien en «Media del año» solo escribe el signo que cambió no pone los demás a cero: valen lo de 1 de enero. Antes la cuota del IVA
    del año y el rendimiento de la renta salían casi a cero, sin aviso."""
    a = modulos.actividad(2026, "673.2")
    entera = modulos.calcular(2026, 4, a, DATOS | {"media": BAR | {"personal asalariado": 0.75}}, [], [], [])[3][0]
    a_medias = modulos.calcular(2026, 4, a, DATOS | {"media": {"personal asalariado": 0.75}}, [], [], [])[3][0]
    assert a_medias["C"] == entera["C"] and a_medias["48"] == entera["48"] and entera["C"] < 7119.65
    media, faltan = modulos.media_del_año(2026, DATOS | {"media": {"personal asalariado": 0.75, "mesas": 0}})
    assert media == BAR | {"personal asalariado": 0.75, "mesas": 0} and "mesas" not in faltan and "potencia electrica" in faltan  # un 0 escrito es un 0
    aviso = [x for g, x in modulos.avisos(2026, a, DATOS | {"media": {"personal asalariado": 0.75}}) if "Media del año" in x]
    assert len(aviso) == 1 and "«mesas»" in aviso[0] and "«personal asalariado»" not in aviso[0]
    assert not [x for g, x in modulos.avisos(2026, a, DATOS) if "Media del año" in x]
    # sin ninguna escrita y con alta a mitad de año, lo de 1 de enero por los días: también en la renta (antes, el año entero)
    from datetime import date

    from facturas import renta

    medio = DATOS | {"media": {}, "alta": date(2026, 7, 1)}
    assert modulos.media_del_año(2026, medio)[0]["mesas"] == round(8 * 184 / 365, 2)
    p = {"actividad_modulos": a, "datos": {"md": medio}}
    assert renta.actividad_modulos(p, 2026, [])[0]["1465"] == modulos.irpf(a, modulos.media_del_año(2026, medio)[0], medio, 0, 2026)["previo"] < 18889.48 / 1.9


def test_sin_las_unidades_del_año_anterior_no_hay_040():
    """«Unidades de personal asalariado el año anterior» sin escribir no es un cero: con un cero toda la plantilla va al 0,40, la rebaja
    máxima. Sin el dato se aplican los tramos y se pide."""
    a = modulos.actividad(2026, "673.2")
    sin = {k: v for k, v in DATOS.items() if k != "asalariados_antes"}
    assert modulos.irpf(a, BAR, sin, 0, 2026)["empleo"] == modulos.irpf(a, BAR, DATOS, 0, 2026)["empleo"] == 164.39
    assert modulos.irpf(a, BAR, sin | {"asalariados_antes": 0}, 0, 2026)["empleo"] == round(0.40 * 1643.93, 2)  # escrito: antes no había nadie
    assert [g for g, x in modulos.avisos(2026, a, sin) if "año anterior" in x and "0,40" in x] == ["ojo"]  # solo cambia la renta
    # en el pago fraccionado (131) no hay 0,40 nunca: solo la tabla por tramos, como lo calcula el formulario de la AEAT
    con_cero = DATOS | {"asalariados_antes": 0}
    assert modulos.irpf(a, BAR, con_cero, 0, 2026, fraccionado=True)["empleo"] == 164.39
    assert modulos.calcular(2026, 1, a, con_cero, [], [], [])[0][1]["empleo"] == 164.39
    assert not [x for g, x in modulos.avisos(2026, a, DATOS) if "falta cuántas unidades" in x]
    assert not [x for g, x in modulos.avisos(2026, a, sin | {"enero": BAR | {"personal asalariado": 0}, "media": {}}) if "falta cuántas unidades" in x]


def test_la_rebaja_por_el_prestamo_de_la_vivienda():
    """Casilla 12 (art. 110.3.d.2.º del Reglamento del IRPF): el 0,5 % del rendimiento de la 01, después de lo retenido y de la rebaja por
    beneficio bajo, sin dejar el pago en negativo. A mano: 16.009,95 × 0,5 % = 80,05; en el 4T de 2026, 15.167,32 × 0,5 % = 75,84."""
    a = modulos.actividad(2026, "673.2")
    con = lambda beneficio=20000, ingresos=(), **md: [x[1] for x in modulos.calcular(2026, 4, a, DATOS | md, list(ingresos), [], [], beneficio, vivienda=True)]  # noqa: E731
    t = con()
    assert [x["12"] for x in t] == [80.05, 80.05, 80.05, 75.84] and [x["13"] for x in t] == [400.25, 400.25, 400.25, 379.18]
    assert "12" not in modulos.calcular(2026, 1, a, DATOS, [], [], [], 20000)[0][1]  # sin decirlo, nada
    assert con(0)[0]["13"] == round(480.30 - 100 - 80.05, 2)
    t = con(ingresos=[venta(1, 1000, retencion=450)])  # quedan 30,30: la rebaja no pasa de ahí
    assert (t[0]["10"], t[0]["12"], t[0]["13"]) == (30.30, 30.30, 0)
    # con un rendimiento de 33.007,20 € o más, no la hay
    grande = modulos.calcular(2026, 1, a, DATOS | {"enero": BAR | {"personal no asalariado": 3}}, [], [], [], 20000, vivienda=True)[0][1]
    assert grande["01"] > 33007.2 and grande["12"] == 0
    # sin ningún dato-base, el 2 % de las ventas del trimestre, si las del año no van a llegar a esa cantidad (las del 1T, por sus días)
    md = {"sin_datos_base": True, "enero": {}, "media": {}}
    ventas = [venta(1, 8000), venta(2, 9000), venta(3, 10000), venta(4, 12000)]
    t = con(ingresos=ventas, **md)
    assert [(x["04"], x["12"], x["13"]) for x in t] == [(160, 160, 0), (180, 180, 0), (200, 200, 0), (240, 120.14, 119.86)]  # 660,14 en el año
    assert t[1].detalle["primeras_ventas"] == (8000, 90, 365) and t[1].detalle["vivienda_antes"] == 160
    assert [x["12"] for x in con(ingresos=[venta(1, 8200)], **md)] == [0, 0, 0, 0]  # 8.200 / 90 × 365 = 33.255,56


def test_las_personas_asalariadas_se_cuentan_por_sus_horas():
    """«Una sola persona asalariada», «hasta 2 trabajadores»: son unidades. Dos a media jornada son una (sentencia del Tribunal Supremo 1667/2023, que siguen las
    instrucciones del 131 —«0,01 a 1», el 3 %; «1,01 o más», el 4 %—, el Manual de Renta y el formulario del 131, que rechaza otra cosa)."""
    a = modulos.actividad(2026, "673.2")
    assert [modulos.porcentaje_131(a, BAR | {"personal asalariado": n}) for n in (0, 0.01, 1, 1.01, 3)] == [2, 3, 3, 4, 4]
    assert modulos.calcular(2026, 1, a, DATOS | {"personas": 2}, [], [], [])[0][1].pct == 3
    pequeña = [bool([x for x, _ in modulos.irpf(a, BAR | {"personal asalariado": n}, DATOS | {"personas": 5}, 0, 2026)["indices"] if "pequeña" in x]) for n in (1.5, 2, 2.01)]
    assert pequeña == [True, True, False]


def test_las_comisiones_van_por_trimestres():
    """Instrucción 7 del IVA: del ingreso de cada trimestre, las comisiones de loterías van enteras (0,21 por lo cobrado en él) y no al porcentaje de la cuota del
    año; en la liquidación del 4.º, las de los cuatro. Comprobado en el servicio de validación de la AEAT el 23-dic-2026, también a medias y de temporada."""
    a, md = modulos.actividad(2026, "673.2"), DATOS | {"comisiones1": 500, "comisiones2": 300.1, "comisiones4": 1000}
    sin, con = (modulos.calcular(2026, 4, a, x, [], [], []) for x in (DATOS, md))
    assert [round(con[q][0]["47"] - sin[q][0]["47"], 2) for q in (0, 1, 2)] == [105, 63.02, 0]
    k = "importe total comisiones loterias maquinas apuestas deportivas"
    assert con[0][0].detalle["unidades"][k] == 500 and con[0][0].detalle["C"] == round(sin[0][0].detalle["C"] + 105, 2) and k not in con[2][0].detalle["unidades"]
    assert con[3][0]["C"] == round(sin[3][0]["C"] + 0.21 * 1800.1, 2) and con[3][0]["49"] == round(sin[3][0]["49"] + 168.02, 2)
    assert [g for g, x in modulos.avisos(2026, a, md, 3) if "no hay comisiones escritas en el 3.º trimestre" in x] == ["antes"]
    assert not any("comisiones" in x for t in (1, 2, 4) for _, x in modulos.avisos(2026, a, md, t)) and not any("comisiones" in x for _, x in modulos.avisos(2026, a, DATOS))
    # las que se escribieron para todo el año, con las unidades: por igual entre los cuatro, y se dice
    antes = DATOS | {"enero": BAR | {k: 1000}}
    assert modulos.cobradas(a, antes) == [250] * 4 and modulos.calcular(2026, 1, a, antes, [], [], [])[0][0]["47"] == round(sin[0][0]["47"] + 52.5, 2)
    assert [g for g, x in modulos.avisos(2026, a, antes) if "se reparten por igual" in x] == ["revisa"]


def test_el_horno_del_año_por_dias():
    """En la liquidación del año, el 303 pide la superficie del horno (dm²) y los días que estuvo: de ahí saca las unidades, al segundo decimal."""
    from datetime import date

    a = modulos.actividad(2026, "419.1")
    u = {"personal no asalariado": 1, "superficie local": 50, "superficie horno": 6}
    def año(**k):
        return modulos.calcular(2026, 4, a, {"enero": u, "media": {}} | k, [], [], [])[3][0].detalle
    assert año()["horno"] == (600, 365) and año()["unidades"]["superficie horno"] == 6
    d = año(alta=date(2026, 6, 15))
    assert d["horno"] == (600, 200) and d["unidades"]["superficie horno"] == 3.29  # 600 × 200 / 365 = 328,77 dm²
    assert año(media=u | {"superficie horno": 4.68})["horno"] == (468, 365)


def test_un_bien_dado_de_baja_no_se_sigue_amortizando():
    from datetime import date

    mueble = {"clase": "mobiliario", "desde": date(2024, 1, 1), "hasta": date(2025, 6, 30), "valor": 6000, "afecto": 100}
    cafetera = {"clase": "maquinaria", "desde": date(2025, 1, 1), "hasta": date(2026, 6, 30), "valor": 2000, "afecto": 100}
    assert modulos.amortizacion([mueble], 2026) == 0 and modulos.amortizacion([mueble], 2026, hasta=date(2026, 1, 1)) == 0
    assert modulos.amortizacion([cafetera], 2026) == round(2000 * 0.25 * 181 / 365, 2)  # hasta el 30 de junio
    assert modulos.amortizacion([cafetera], 2026, hasta=date(2026, 1, 1)) == 500  # el pago: un año entero de lo que hay el 1 de enero
    assert modulos.amortizacion([mueble | {"hasta": None}], 2026) == 1500


def test_el_iva_de_las_compras_corrientes_en_la_ue_se_suma_y_se_resta():
    """La cuota que se autorrepercute (casilla 51) es también cuota soportada por operaciones corrientes (art. 123.Uno.A de la Ley del
    IVA): se resta en la liquidación del año. Antes solo se sumaba: cada compra a un proveedor de la UE costaba un 21 % de más."""
    a = modulos.actividad(2026, "673.2")
    ue = {"t": 4, "deducible": 210, "inversion": False, "clave": "09", "cuota": 210, "fecha": "2026-11-01", "numero": "1", "nombre": "x", "de": "x",
          "nif": "FR11123456782", "concepto": "G01"}
    sin, con = (modulos.calcular(2026, 4, a, DATOS, [], g, [])[3][0] for g in ([], [ue]))
    assert con["51"] == 210 and con["G"] == round(sin["G"] + 210, 2) and con["58"] == sin["58"] and con["71"] == sin["71"]


def test_el_conyuge_al_50_y_el_indice_de_inicio():
    """Regla 1.ª del anexo II: el cónyuge cuenta al 50 % si «no hay más de una persona asalariada», por sus horas (dos a media jornada son una). Y el índice de
    inicio de nuevas actividades (0,80 y 0,90; con una discapacidad, 0,60 y 0,70) se aplica con solo escribir el año: se avisa de sus requisitos, que en un
    traspaso no se cumplen."""
    from facturas.modulos import actividad, avisos, indice_inicio, no_asalariados

    horas = {"horas_titular": 1800, "horas_conyuge": 1800}
    assert no_asalariados(horas, 1) == 1.5 and no_asalariados(horas | {"personas": 2}, 1) == 1.5 and no_asalariados(horas, 1.01) == 2
    assert [indice_inicio(2026, {"inicio": i, "titular_discapacidad": d}) for d in (False, True) for i in (2024, 2025, 2026)] == [None, 0.90, 0.80, None, 0.70, 0.60]
    assert indice_inicio(2026, {"inicio": 2026, "temporada": 100}) is None
    a = actividad(2026, "673.2")
    md = {"enero": {"personal no asalariado": 1}, "media": {"personal no asalariado": 1}}
    assert not [x for _, x in avisos(2026, a, md) if "inicio de nuevas actividades" in x]
    assert [g for g, x in avisos(2026, a, md | {"inicio": 2026}) if "inicio de nuevas actividades (0,80)" in x] == ["ojo"]
    assert [g for g, x in avisos(2026, a, md | {"inicio": 2025}) if "inicio de nuevas actividades (0,90)" in x] == ["ojo"]
    assert not [x for _, x in avisos(2026, a, md | {"inicio": 2024}) if "inicio de nuevas actividades" in x]


def test_las_horas_se_cortan_en_el_segundo_decimal():
    """El formulario pide las horas y saca de ellas las personas, cortando en el segundo decimal: con 1,39 donde él pone 1,38 rechazaba el fichero, y se pagaba de
    más. Cada caso, contestado por el servicio de validación de la AEAT el 23-dic-2026."""
    def personas(titular, conyuge=0, hijos=0, asalariados=1.5, discapacidad=False):
        horas = {"horas_titular": titular, "horas_conyuge": conyuge, "horas_hijos": hijos, "titular_discapacidad": discapacidad}
        return modulos.no_asalariados(horas, asalariados)
    assert [personas(1800, 700), personas(1800, 700, 700), personas(1000), personas(1000, 1000)] == [1.38, 1.77, 0.55, 1.11]
    assert [personas(1700, discapacidad=True), personas(1800, 700, discapacidad=True)] == [0.70, 1.13]
    assert [personas(1800, 1000, asalariados=1), personas(1800, 500, 500, 1)] == [1.27, 1.27]


def test_quien_abre_a_mitad_de_año_con_su_familia():
    """En la liquidación del año cuentan las horas del año: quien abre el 12 de mayo no trabaja 1.800, y entonces las de su cónyuge van enteras (regla 1.ª del
    anexo II). Son 1,28 personas y no 0,96: con esas, el formulario del 303 no admitía el 4.º trimestre. En la renta, igual."""
    from datetime import date

    from facturas import renta

    a = modulos.actividad(2026, "673.2")
    for escrito in ({}, {"horas_titular": 1800, "horas_conyuge": 1800}):
        md = {"alta": date(2026, 5, 12), "enero": {"personal no asalariado": 1.5}, "media": {}} | escrito
        media = modulos.media_del_año(2026, md)[0]
        assert media == {"personal no asalariado": 1.28}
        titular, conyuge, hijos = modulos.horas_del_año(md, media)
        assert (titular, hijos) == (conyuge, 0) and 1.28 <= (titular + conyuge) / 1800 < 1.29
        assert modulos.calcular(2026, 4, a, md, [], [], [])[3][0].detalle["unidades"] == media
        assert renta.actividad_modulos({"actividad_modulos": a, "datos": {"md": md}}, 2026, [])[0]["1465"] == round(1.28 * a["irpf"][1]["importe"], 2)
    # el año entero, al 50 %; y si se escribió la media, vale la que se escribió
    assert modulos.media_del_año(2026, {"enero": {"personal no asalariado": 1.5}, "media": {}})[0] == {"personal no asalariado": 1.5}
    assert modulos.media_del_año(2026, md | {"media": {"personal no asalariado": 1}})[0] == {"personal no asalariado": 1}


def test_los_trimestres_de_temporada_con_el_indice_del_año_anterior():
    """Los pagos de una actividad de temporada se hacen con los datos del año anterior, también el índice (instrucción 3 del IRPF y 6 del IVA); la liquidación del
    año, con los de este. Llevaban el de este: con 55 días el año pasado y 100 este, un 10 % de menos. Los céntimos, en el orden del formulario."""
    a, u = modulos.actividad(2026, "933.1"), {"personal no asalariado": 0.4, "numero vehiculos": 1, "potencia fiscal vehiculo": 12}
    md = {"temporada": 100, "dias_antes": 55, "dias2": 20, "dias3": 80, "enero": u, "media": {}}
    t = modulos.calcular(2026, 4, a, md, [], [], [])
    assert [t[1][0]["Z"], t[3][0]["Z"]] == [1.5, 1.35] and ("Temporada", 1.5) in t[1][1].detalle["indices"]
    assert t[1][0].detalle["C"] == 2746.27 and t[1][0]["47"] == 224.70  # 2.746,27 × 1,5 = 4.119,41; × 15 % × 20 / 55. De una vez saldrían 224,69
    assert ("Temporada", 1.35) in modulos.irpf(a, u, md, 0, 2026)["indices"]  # la renta, con los días de este año
    # la cuota mínima, al revés: de una vez
    pan = modulos.actividad(2026, "644.1")
    v = modulos.calcular(2026, 4, pan, {"temporada": 60, "dias_antes": 60, "dias3": 60, "enero": {"personal no asalariado": 0.5}, "media": {}}, [], [], [])[3][0]
    assert (v["C"], v["L"]) == (1045.18, 313.55)  # 1.045,18 × 20 % × 1,5; con el 20 % ya redondeado, 313,56


def test_mas_de_180_dias_el_año_anterior_no_es_de_temporada():
    """Los formularios del 131 y el 303 no admiten más de 180 días en el año anterior: se dice antes de presentar y no se hacen los ficheros."""
    a = modulos.actividad(2026, "676")
    md = {"temporada": 120, "dias3": 90, "dias2": 30, "enero": {"personal no asalariado": 1}}
    dicen = [[g for g, x in modulos.avisos(2026, a, md | {"dias_antes": n}) if "el año anterior abrió" in x] for n in (180, 181, 365)]
    assert dicen == [[], ["antes"], ["antes"]]
    assert any("abrió 200 días" in x for _, x in modulos.avisos(2026, a, md | {"dias_antes": 200}))


def test_de_temporada_con_dias_escritos_de_despues_de_la_baja():
    """Los pagos salen de los días escritos en cada trimestre, y la baja decía que de esos no había nada que presentar: uno de los dos está mal."""
    from datetime import date

    pan = modulos.actividad(2026, "644.1")
    md = {"temporada": 120, "dias_antes": 120, "dias2": 60, "dias3": 60, "enero": {"personal no asalariado": 1}, "media": {}}
    dicho = [x for g, x in modulos.avisos(2026, pan, md | {"baja": date(2026, 5, 31)}) if g == "antes" and "corrige una" in x]
    assert dicho == ["Módulos de temporada: la actividad acabó el 31/05/2026 y hay días escritos en el 3T, que es de después: corrige una de las dos cosas."]
    assert not [x for _, x in modulos.avisos(2026, pan, md | {"baja": date(2026, 9, 10)}) if "corrige una" in x]


def test_el_horno_de_temporada():
    """Lo escrito a 1 de enero ya va por los días del año anterior: 2 con 73 días son 1.000 dm² de horno, que este año están 100 días."""
    a = modulos.actividad(2026, "419.1")
    md = {"temporada": 100, "dias_antes": 73, "dias2": 20, "dias3": 80, "enero": {"personal no asalariado": 0.5, "superficie horno": 2}, "media": {}}
    d = modulos.calcular(2026, 4, a, md, [], [], [])[3][0].detalle
    assert d["horno"] == (1000, 100) and d["unidades"]["superficie horno"] == 2.74


def test_todos_los_modulos_dicen_en_que_se_miden():
    """La «Superficie del horno» de 2026 no tenía unidad (va por cada 100 decímetros cuadrados): la pantalla no decía en qué se mide."""
    from facturas.modulos import orden, signos

    for año in (2026, 2027):  # todas las de la Orden, también las que aún no se calculan
        sin = {(e, d) for e, a in orden(año)["actividades"].items() for d, unidad in signos(a).values() if not unidad}
        assert not sin, (año, sorted(sin)[:5])


def test_la_rebaja_por_el_beneficio_se_dice_con_la_casilla_del_131(tmp_path):
    """A quien está en módulos se le hablaba del 130, que no presenta, y de su casilla 13; en el 131 es la 09."""
    from medicion.casos import _modulo

    _modulo("modulos_bar").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    h = b.hoja(2026)
    h["datos"].pop("beneficio_anterior", None)
    h["modulos"]["alta"] = ""  # de quien empieza ese año se sabe: nada
    b.guardar_hoja(2026, h)
    dicho, = [x for g, x in preparar(b, 2026, 4)["avisos"] if x.startswith("No se ha escrito el beneficio")]
    assert "el 131 baja entre 25 y 100 € (casilla 09)." in dicho
