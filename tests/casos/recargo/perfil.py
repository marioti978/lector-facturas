"""Perfil 4: tienda de ropa en recargo de equivalencia y estimación directa simplificada, con el local alquilado, que compra una vez
tela a Italia y recibe una factura de mercancía sin el recargo.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""
from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Tienda de Ropa Inventada", "00000013J"
TEXTILES = ("Textiles Inventados SL", "B00011809")
COMPLEMENTOS = ("Complementos Ficticios SL", "B00011817")
ITALIA = ("Tessuti Finti SRL", "IT00001230895")
LUZ = ("Eléctrica Imaginaria SA", "A00001115")
CASERO = ("Rosa Ficticia López", "00000014Z")
GESTORIA = ("Asesores Ficticios SL", "B00011825")
VENTAS = {1: 18000, 2: 24000, 3: 15000, 4: 30000}  # base de cada trimestre, al 21 %, en tres cierres de caja


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "651.2", "regimen_iva": "recargo", "beneficio_anterior": "15.000"}
    for t, base in VENTAS.items():
        for i in range(3):
            mes = 3 * t - 2 + i
            c.ingreso(f"2026-{mes:02d}-28", f"Z-2026-{mes:02d}", "", f"Cierre de caja de {mes}/2026", base / 3, 21)
    for mes in range(1, 13):
        m = f"2026-{mes:02d}"
        c.recibida(*TEXTILES, f"TI-26-{mes:02d}", f"{m}-05", [("Prendas de temporada", 3000, 21)], recargo=True)
        c.recibida(*LUZ, f"L26T-{mes:02d}", f"{m}-15", [("Electricidad del mes", 100, 21)])
        c.recibida(*CASERO, f"ALQ-T-{mes:02d}/26", f"{m}-01", [("Alquiler del local", 800, 21)], retencion=152)
        c.otro(f"{m}-28", "G45", "Cuota de autónomo", 300)
    for t in range(1, 5):
        c.recibida(*GESTORIA, f"AF-{t}T26", f"2026-{3 * t:02d}-25", [("Asesoría del trimestre", 100, 21)])
    c.recibida(*ITALIA, "IT-2026-0518", "2026-05-18", [("Tela para arreglos", 4000, 0)])  # compra en otro país de la UE
    c.recibida(*COMPLEMENTOS, "CF-26-0811", "2026-08-11", [("Bolsos y cinturones", 500, 21)])  # el proveedor olvidó el recargo
    c.trato(TEXTILES[1], "G01")
    c.trato(COMPLEMENTOS[1], "G01")
    c.trato(ITALIA[1], "G01")
    c.trato(LUZ[1], "G14")
    c.trato(CASERO[1], "G12")
    c.trato(GESTORIA[1], "G19")
    return c.terminar()
