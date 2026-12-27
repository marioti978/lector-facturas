"""Perfil 17: agricultora que vende casi todo a una cooperativa, en el régimen especial de la agricultura, la ganadería y la pesca del IVA (cobra
la compensación del 12 % y no presenta el 303 ni el 390) y en estimación directa simplificada: su 130 es el 2 % de lo que cobra.

Inventado y con cifras redondas para calcularlo a mano: lo que pasa y por qué, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Agricultora Inventada", "00000031P"
COOPERATIVA = ("Cooperativa Inventada del Valle", "F00001305")
GASOLEO = ("Gasóleos de Fábula SL", "B00001248")
ABONOS = ("Abonos Imaginarios SL", "B00001255")
TRACTORES = ("Tractores de Mentira SL", "B00001263")


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"actividad": "B01", "regimen_iva": "agricola", "pagos_130": "toca", "beneficio_anterior": "14.000"}
    c.renta = {"comunidad": "castilla_y_leon", "nacimiento": "1970"}
    # la cooperativa da un recibo con la compensación del 12 % y retiene el 2 % (en la última entrega de 2026, una parte se devuelve)
    for fecha, numero, base in (("2026-03-15", "RC-101", 3000), ("2026-06-20", "RC-155", 8000), ("2026-09-25", "RC-230", 15000), ("2026-11-10", "RC-260", 5000),
                                ("2026-12-05", "RC-271", -500)):
        c.ingreso(fecha, numero, COOPERATIVA[1], COOPERATIVA[0], base, 12, round(abs(base) * 1.12 * 0.02, 2))
    # en el mercadillo vende a particulares: ni compensación ni retención
    for fecha, base in (("2026-06-30", 2000), ("2026-09-30", 3500), ("2026-12-31", 1000)):
        c.ingreso(fecha, "", "", "Ventas del mercadillo", base, 0)
    for t in range(1, 5):
        c.recibida(*GASOLEO, f"GF-26-{t}", f"2026-{3 * t - 1:02d}-10", [("Gasóleo agrícola", 500, 21)])
    c.recibida(*ABONOS, "AI-0045", "2026-02-20", [("Abono y semillas", 1200, 10)])
    c.recibida(*TRACTORES, "TM-2026-7", "2026-07-01", [("Tractor de ocasión", 20000, 21)])
    for mes in range(1, 13):
        c.otro(f"2026-{mes:02d}-28", "G45", "Cuota de autónomo", 250)
    c.trato(GASOLEO[1], "G18")
    c.trato(ABONOS[1], "G03")
    c.trato(TRACTORES[1], "INV")
    c.bienes([{"nombre": "Tractor", "clase": "maquinaria", "fecha": "2026-07-01", "valor": "24200", "porcentaje": "12", "afecto": "100"}])
    return c.terminar()
