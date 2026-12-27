"""Perfil 9: peluquería en estimación directa que alquila su local a una sociedad exonerada de retener (sin 115 ni 180), y a la que el
mismo casero cobra además una reparación: en el 347 el alquiler va en su propia línea, marcado como arrendamiento de local de negocio.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""
from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Peluquería Inventada", "00000013J"
CASERO = ("Inmuebles de Fábula SL", "B00001156")
COSMETICA = ("Cosmética de Mentira SL", "B00001164")


def crear(carpeta):
    from facturas.cuentas import guardar_terceros

    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "972.1", "beneficio_anterior": "30.000", "pendiente": ""}
    for t in range(1, 5):  # lo cobrado en caja a particulares, sin NIF: una línea por trimestre
        c.ingreso(f"2026-{3 * t:02d}-28", f"CAJA-{t}T", "", "Ventas de caja", 9000)
        c.recibida(*COSMETICA, f"CM-26-{t}", f"2026-{3 * t - 2:02d}-10", [("Tintes y champús", 1000, 21)])
    for mes in range(1, 13):  # el casero tiene certificado de exoneración: factura sin retención
        c.recibida(*CASERO, f"AL-{mes:02d}-26", f"2026-{mes:02d}-01", [("Alquiler del local", 1000, 21)])
    c.recibida(*CASERO, "REP-1-26", "2026-05-20", [("Reparación del toldo", 500, 21)])
    c.trato(CASERO[1], "G12")
    c.trato(f"{CASERO[1]}|REP126", "G13")  # la reparación, otro tipo de gasto
    c.trato(COSMETICA[1], "G01")
    motivos = c.terminar()
    guardar_terceros(c.b, 0, {}, {}, {CASERO[1]: True})  # lo que marca la persona en la pantalla del año
    return motivos
