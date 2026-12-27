"""Perfil 16: fisioterapeuta que empieza en 2026. Todo lo que hace está exento de IVA (no presenta el 303 ni el 390) y parte de lo que cobra
lleva retención: el pago a cuenta de la renta (130) le toca unos trimestres sí y otros no. Paga el préstamo de su casa, comprada en 2009.

Inventado y con cifras redondas para calcularlo a mano: lo que pasa y por qué, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Fisioterapeuta Inventado", "00000030F"
CLINICA = ("Clínica Inventada del Movimiento SL", "B00001206")
CENTRO = ("Centro de Salud Imaginario SL", "B00001214")
MATERIAL = ("Material Sanitario de Mentira SL", "B00001222")
CAMILLAS = ("Mobiliario Clínico de Fábula SL", "B00001230")


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "836", "regimen_iva": "exento", "pagos_130": "empiezo", "vivienda": "si", "beneficio_anterior": "0"}
    c.renta = {"comunidad": "madrid", "nacimiento": "1975"}
    # la clínica le retiene el 7 % (los primeros tres años); en agosto cierra
    for n, fecha in enumerate(("2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30", "2026-05-31", "2026-06-30", "2026-07-31", "2026-09-30",
                               "2026-10-31", "2026-11-30", "2026-12-31"), 1):
        c.ingreso(fecha, f"F-{n:03d}", CLINICA[1], CLINICA[0], 1500, 0, 105)
    # los pacientes que van por su cuenta, sin retención: una línea al mes
    for fecha, base in (("2026-04-30", 1000), ("2026-05-31", 1000), ("2026-06-30", 1000), ("2026-09-30", 1000), ("2026-10-31", 1500), ("2026-11-30", 1500),
                        ("2026-12-31", 1500)):
        c.ingreso(fecha, "", "", "Pacientes del mes", base, 0)
    for mes in range(1, 13):
        c.recibida(*CENTRO, f"CS-{mes:02d}/26", f"2026-{mes:02d}-01", [("Alquiler de la consulta", 300, 21)], retencion=57)
        c.otro(f"2026-{mes:02d}-28", "G45", "Cuota de autónomo", 80)
    c.recibida(*MATERIAL, "MS-2026-88", "2026-05-15", [("Vendas, cremas y electrodos", 200, 21)])
    c.recibida(*CAMILLAS, "MC-26-0140", "2026-04-01", [("Camilla eléctrica", 800, 21)])
    c.trato(CENTRO[1], "G12")
    c.trato(MATERIAL[1], "G03")
    c.trato(CAMILLAS[1], "INV")
    # el IVA que no se deduce también es coste de la camilla: 800 + 168
    c.bienes([{"nombre": "Camilla eléctrica", "clase": "mobiliario", "fecha": "2026-04-01", "valor": "968", "porcentaje": "10", "afecto": "100"}])
    return c.terminar()
