"""Perfil 11: centro de fisioterapia y estética. La fisioterapia está exenta sin derecho a deducir (art. 20.Uno.3.º de la Ley del IVA)
y la estética lleva el 21 %: prorrata general. En 2025, el primer año, propone a Hacienda el 40 % y le sale el 40 %; compra un equipo
(bien de inversión). En 2026 deduce con el 40 % provisional, le sale el 60 % definitivo y regulariza las compras del año (casilla 44) y la
quinta parte del equipo (casilla 43, porque la diferencia pasa de 10 puntos).

Inventado y con cifras redondas para calcularlo a mano: lo que pasa y por qué, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso

NOMBRE, NIF = "Fisioterapeuta Inventada", "00000011B"
LUZ = ("Eléctrica de Fábula SA", "A00011015")
EQUIPOS = ("Equipos Sanitarios Imaginarios SL", "B00011023")
COSMETICA = ("Cosmética de Mentira SL", "B00011031")
MATERIAL = ("Material Clínico Ficticio SL", "B00011049")


def _ventas(c, año, exentas, gravadas):
    for t in range(1, 5):
        c.ingreso(f"{año}-{3 * t:02d}-28", f"F{año}-{t}", "", "Pacientes de fisioterapia", exentas, 0)
        c.ingreso(f"{año}-{3 * t:02d}-28", f"E{año}-{t}", "", "Clientes de estética", gravadas, 21)


def crear(carpeta):
    c25 = Caso(carpeta, NOMBRE, NIF, 2025)
    c25.datos = {"epigrafe": "836", "prorrata": "general", "prorrata_provisional": "40"}
    _ventas(c25, 2025, 7500, 5000)
    c25.recibida(*EQUIPOS, "EQ-2025-31", "2025-03-01", [("Equipo de electroterapia", 5000, 21)])
    c25.trato(EQUIPOS[1], "INV")
    c25.bienes([{"nombre": "Equipo de electroterapia", "clase": "maquinaria", "fecha": "2025-03-01", "valor": "5630", "porcentaje": "12",
                 "afecto": "100"}])
    motivos = c25.terminar()

    c = Caso(carpeta, NOMBRE, NIF, 2026)
    c.datos = {"epigrafe": "836", "prorrata": "general"}  # el provisional sale solo: el definitivo de 2025
    _ventas(c, 2026, 5000, 7500)
    for t in range(1, 5):
        c.recibida(*LUZ, f"L26-{t}", f"2026-{3 * t - 2:02d}-15", [("Electricidad del trimestre", 300, 21)])
    c.recibida(*COSMETICA, "CM-2026-7", "2026-05-10", [("Productos de estética", 2000, 21)])
    c.recibida(*MATERIAL, "MC-2026-3", "2026-08-10", [("Material de fisioterapia", 1000, 21)])
    for mes in range(1, 13):
        c.otro(f"2026-{mes:02d}-28", "G45", "Cuota de autónomo", 300)
    c.trato(LUZ[1], "G14")
    c.trato(EQUIPOS[1], "INV")
    c.trato(COSMETICA[1], "G01", uso="derecho")  # en la general solo sirve para comparar con la especial
    c.trato(MATERIAL[1], "G03", uso="exento")
    return motivos | c.terminar()
