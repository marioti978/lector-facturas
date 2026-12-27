"""Perfil 19: taller mecánico que renueva lo que tiene. Vende el elevador viejo a otro taller y la furgoneta a un particular, se le rompe el
compresor y compra otra furgoneta. Estimación directa simplificada y régimen general del IVA.

Lo que se saca de los bienes del negocio lleva IVA como cualquier venta, pero no es un ingreso suyo: ni va en el 130 ni en el libro de
ingresos, y en la renta es una ganancia o una pérdida patrimonial. Inventado; las cuentas a mano, en CALCULO.md."""

from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Taller Inventado", "00000040V"
CLIENTE = ("Flota Ficticia SL", "B00210005")
OTRO_TALLER, PARTICULAR = ("Taller de Mentira SL", "B00210104"), ("Carlos Imaginario Soler", "00000041H")
RECAMBIOS, CONCESIONARIO = ("Recambios de Fábula SL", "B00210203"), ("Concesionario Imaginario SA", "A00210104")


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "691.2", "beneficio_anterior": "30.000", "pendiente": ""}
    c.renta = {"comunidad": "madrid", "nacimiento": "1980"}
    for t in range(1, 5):
        c.ingreso(f"{AÑO}-{3 * t:02d}-20", f"26-{t:03d}", CLIENTE[1], CLIENTE[0], 10000)
        c.recibida(*RECAMBIOS, f"RF/{t}", f"{AÑO}-{3 * t:02d}-05", [("Recambios y aceites", 3000, 21)])
    for mes in range(1, 13):
        c.otro(f"{AÑO}-{mes:02d}-28", "G45", "Cuota de autónomo", 300)
    c.ingreso(f"{AÑO}-06-30", "26-101", OTRO_TALLER[1], OTRO_TALLER[0], 4000)
    c.ingreso(f"{AÑO}-09-30", "26-102", PARTICULAR[1], PARTICULAR[0], 3000)
    c.recibida(*CONCESIONARIO, "VN-2026-77", f"{AÑO}-10-01", [("Furgoneta nueva", 18000, 21)])
    c.trato(RECAMBIOS[1], "G01")
    c.trato(CONCESIONARIO[1], "INV")
    c.bienes([
        {"nombre": "Elevador de dos columnas", "clase": "maquinaria", "fecha": "2023-01-01", "valor": "8000", "afecto": "100", "baja": f"{AÑO}-06-30", "motivo": "02",
         "venta": "26-101"},
        {"nombre": "Furgoneta", "clase": "vehiculo", "fecha": "2021-07-01", "valor": "12000", "afecto": "100", "baja": f"{AÑO}-09-30", "motivo": "02", "venta": "26-102",
         "identificador": "1234 BCD"},
        {"nombre": "Compresor", "clase": "maquinaria", "fecha": "2025-01-01", "valor": "1100", "afecto": "100", "baja": f"{AÑO}-03-31", "motivo": "03"},
        {"nombre": "Furgoneta nueva", "clase": "vehiculo", "fecha": f"{AÑO}-10-01", "valor": "18000", "afecto": "100", "identificador": "5678-FGH"}])
    return c.terminar()
