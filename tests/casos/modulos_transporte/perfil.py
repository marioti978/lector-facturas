"""Perfil 3b: transportista de mercancías en módulos (estimación objetiva y IVA simplificado), con un solo camión y sin empleados, que
se jubila y cesa el 30 de septiembre de 2026.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""
from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Transportista Inventado", "00000012N"
GASOLEO = ("Gasóleos de Fábula SA", "A00001156")
TALLER = ("Talleres de Mentira SL", "B00001164")
SEGURO = ("Seguros Imaginarios SA", "A00001172")


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "722", "metodo_irpf": "modulos", "regimen_iva": "simplificado", "beneficio_anterior": "8.900"}
    c.modulos = {
        "epigrafe": "722", "transporte": "un_vehiculo", "baja": "2026-09-30",
        "enero": {"personal no asalariado": "1", "carga vehiculos": "20"},  # un camión rígido: 26 t de masa máxima y 6 t de tara
        "media": {"personal no asalariado": "0,75", "carga vehiculos": "14,96"},  # 273 días de 365
    }
    for mes in range(1, 10):
        c.recibida(*GASOLEO, f"GF26-{mes:02d}", f"2026-{mes:02d}-25", [("Gasóleo del mes", 1500, 21)])
    for t in range(1, 4):
        c.recibida(*TALLER, f"TM-{t}T-26", f"2026-{3 * t - 1:02d}-10", [("Revisión y neumáticos", 400, 21)])
    c.recibida(*SEGURO, "SI-2026-1", "2026-01-02", [("Seguro del camión", 1800, 0)])
    c.trato(GASOLEO[1], "G03")
    c.trato(TALLER[1], "G13")
    c.trato(SEGURO[1], "G20")
    c.bienes([
        {"nombre": "Camión", "clase": "vehiculo", "fecha": "2019-03-01", "valor": "40000", "afecto": "100"},
        {"nombre": "Carretilla elevadora", "clase": "maquinaria", "fecha": "2025-06-01", "valor": "8000", "afecto": "100"},
    ])
    return c.terminar()
