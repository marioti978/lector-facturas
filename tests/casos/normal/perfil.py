"""Perfil 13: mayorista de material eléctrico en estimación directa normal (pasó de 600.000 € de cifra de negocios hace años y no ha
vuelto a la simplificada). Sin gastos de difícil justificación y con la tabla de amortización del Impuesto sobre Sociedades: el local
comercial que compra en enero, al 2 % (no al 3 % de la simplificada), y un ordenador en julio, al 25 % (no al 26 %).

Inventado y con cifras redondas para calcularlo a mano: lo que pasa y por qué, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso

NOMBRE, NIF = "Mayorista Eléctrico Inventado", "00000013J"
CLIENTE = ("Instalaciones de Fábula SL", "B00013011")
FABRICA = ("Fábrica de Cables Imaginaria SA", "A00013029")
INMOBILIARIA = ("Inmobiliaria Ficticia SL", "B00013037")
ORDENADORES = ("Ordenadores de Mentira SL", "B00001065")


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, 2026)
    c.datos = {"epigrafe": "6151", "beneficio_anterior": "50.000", "metodo_irpf": "normal"}
    for t in range(1, 5):
        c.ingreso(f"2026-{3 * t:02d}-30", f"V26-{t}", CLIENTE[1], CLIENTE[0], 30000)
        c.recibida(*FABRICA, f"FC-26-{t}", f"2026-{3 * t - 2:02d}-15", [("Cable y mecanismos", 15000, 21)])
    c.recibida(*INMOBILIARIA, "IF-26-1", "2026-01-01", [("Local comercial (construcción, sin el suelo)", 100000, 21)])
    c.recibida(*ORDENADORES, "OM-26-7", "2026-07-01", [("Ordenador", 1200, 21)])
    for mes in range(1, 13):
        c.otro(f"2026-{mes:02d}-28", "G45", "Cuota de autónomo", 400)
    c.trato(FABRICA[1], "G01")
    c.trato(INMOBILIARIA[1], "INV")
    c.trato(ORDENADORES[1], "INV")
    c.bienes([{"nombre": "Local comercial", "clase": "edificio", "fecha": "2026-01-01", "valor": "100000", "afecto": "100"},
              {"nombre": "Ordenador", "clase": "informatica", "fecha": "2026-07-01", "valor": "1200", "afecto": "100"}])
    return c.terminar()
