"""Perfil 3a: bar nuevo en módulos (estimación objetiva y IVA simplificado) que abre el 1 de abril de 2026, con un camarero.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""
from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Bar Nuevo Inventado", "00000010X"
BEBIDAS = ("Bebidas de Fábula SL", "B00001081")
ALIMENTOS = ("Distribuciones Inventadas SL", "B00001099")
LUZ = ("Eléctrica Imaginaria SA", "A00001115")
MUEBLES = ("Muebles de Mentira SL", "B00001149")
CAFETERA = ("Maquinaria de Mentira SL", "B00001123")


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "673.2", "metodo_irpf": "modulos", "regimen_iva": "simplificado", "beneficio_anterior": "0"}
    c.modulos = {
        "epigrafe": "673.2", "un_local": "si", "vehiculo": "si", "vehiculos": "0", "poblacion": "30000", "alta": "2026-04-01",
        "asalariados_antes": "0",
        # a la fecha del alta: el titular, un camarero a jornada completa, 10 kW, 6 mesas de cuatro y 8 m de barra
        "enero": {"personal no asalariado": "1", "personal asalariado": "1", "potencia electrica": "10", "mesas": "6", "longitud barra": "8"},
        # la media del año (275 días de 365), como la calcula la gestoría
        "media": {"personal no asalariado": "0,75", "personal asalariado": "0,75", "potencia electrica": "7,53", "mesas": "4,52",
                  "longitud barra": "6,03"},
    }
    c.recibida(*MUEBLES, "MM-26-0401", "2026-04-01", [("Mesas, sillas y barra", 6000, 21)])
    c.recibida(*CAFETERA, "MM-2026-040", "2026-04-01", [("Cafetera de dos grupos", 2000, 21)])
    for mes in range(4, 13):
        m = f"2026-{mes:02d}"
        c.recibida(*BEBIDAS, f"BF-{mes:02d}26N", f"{m}-03", [("Cerveza y refrescos", 800, 21), ("Agua y zumos", 200, 10)])
        c.recibida(*ALIMENTOS, f"DI/26/N{mes:03d}", f"{m}-04", [("Comida", 1000, 10)])
        c.recibida(*LUZ, f"L26N-{mes:02d}", f"{m}-15", [("Electricidad del mes", 200, 21)])
        c.otro(f"{m}-28", "G04", "Nómina", 1400, nif="00000011B", retencion=70)
    c.trato(BEBIDAS[1], "G01")
    c.trato(ALIMENTOS[1], "G01")
    c.trato(LUZ[1], "G14")
    c.trato(MUEBLES[1], "INV")
    c.trato(CAFETERA[1], "INV")
    c.bienes([
        {"nombre": "Mobiliario del bar", "clase": "mobiliario", "fecha": "2026-04-01", "valor": "6000", "afecto": "100"},
        {"nombre": "Cafetera", "clase": "maquinaria", "fecha": "2026-04-01", "valor": "2000", "afecto": "100"},
    ])
    return c.terminar()
