"""Perfil 5: ebanista en estimación directa y régimen general que factura con el programa (VERI*FACTU, sin enviar): ventas en España,
entregas de muebles a Francia, un diseño para una empresa alemana, una factura anulada y una rectificativa; compra madera en Portugal
y un programa en Irlanda.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""
from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Ebanista Inventado", "00000015S"
HOTEL = {"nombre": "Hotel Ficticio SL", "nif": "B00011833", "direccion": "Calle Imaginaria, 3, 00000 Ninguna"}
FRANCIA = {"nombre": "Meubles Imaginaires SARL", "nif": "FR05987654321", "pais": "FR", "direccion": "Rue Inventée, 4, Nulle Part"}
ALEMANIA = {"nombre": "Möbel Erfunden GmbH", "nif": "DE100000008", "pais": "DE", "direccion": "Erfundene Straße, 5, Nirgendwo"}
MADERA = ("Madeiras Ficticias Lda", "PT123456789")
PROGRAMA = ("Software Imaginario Ltd", "IE1234567T")
BARNICES = ("Barnices de Mentira SL", "B00011841")
NAVE = ("Naves Inventadas SL", "B00011858")
SIERRA = ("Máquinas de Fábula SA", "A00011841")


def linea(concepto, precio, tipo=21, causa=None, cantidad=1):
    return {"concepto": concepto, "cantidad": cantidad, "precio": precio, "tipo": tipo, **({"causa": causa} if causa else {})}


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "468.1", "beneficio_anterior": "20.000"}
    # emitidas con el programa, por orden de fecha
    c.emitir("2026-01-20", {"tipo": "F1", "cliente": HOTEL, "lineas": [linea("Mesas de comedor", 800, cantidad=10)]})  # F2026-00001
    c.emitir("2026-02-10", {"tipo": "F1", "cliente": FRANCIA, "lineas": [linea("Armario de roble", 3000, 0, "E5")]})  # F2026-00002
    c.emitir("2026-03-15", {"tipo": "F2", "lineas": [linea("Silla", 300)]})  # T2026-00001, a un particular
    c.emitir("2026-04-10", {"tipo": "F1", "cliente": HOTEL, "lineas": [linea("Cabeceros y mesillas", 12000)]})  # F2026-00003
    c.emitir("2026-05-05", {"tipo": "F1", "cliente": ALEMANIA, "lineas": [linea("Diseño de una colección", 1500, 0, "N2")]})  # F2026-00004
    c.emitir("2026-05-20", {"tipo": "F1", "cliente": HOTEL, "lineas": [linea("Cabeceros y mesillas", 12000)]})  # F2026-00005, repetida
    c.anular("F2026-00005")
    c.rectificar("2026-06-15", "F2026-00003", [linea("Descuento por un retraso en la entrega", -500)])  # R2026-00001
    c.emitir("2026-09-10", {"tipo": "F1", "cliente": FRANCIA, "lineas": [linea("Aparador", 2000, 0, "E5")]})  # F2026-00006
    c.emitir("2026-11-20", {"tipo": "F1", "cliente": HOTEL, "lineas": [linea("Puertas de armario", 9000)]})  # F2026-00007
    # compras
    for fecha, base in (("2026-01-15", 2000), ("2026-04-15", 3000), ("2026-07-15", 1500), ("2026-10-15", 2500)):
        c.recibida(*MADERA, f"MF-{fecha[5:7]}26", fecha, [("Tablones de roble", base, 0)])
    for mes in range(1, 13):
        m = f"2026-{mes:02d}"
        c.recibida(*PROGRAMA, f"SI-{mes:02d}-26", f"{m}-02", [("Programa de diseño", 50, 0)])
        c.recibida(*NAVE, f"NI-{mes:02d}/26", f"{m}-01", [("Alquiler de la nave", 700, 21)], retencion=133)
        c.otro(f"{m}-28", "G45", "Cuota de autónomo", 300)
    for t in range(1, 5):
        c.recibida(*BARNICES, f"BM-{t}T26", f"2026-{3 * t - 1:02d}-15", [("Barnices y colas", 600, 21)])
    c.recibida(*SIERRA, "MF-26-0201", "2026-02-01", [("Sierra de mesa", 3500, 21)])
    c.trato(MADERA[1], "G01")
    c.trato(PROGRAMA[1], "G22")
    c.trato(BARNICES[1], "G03")
    c.trato(NAVE[1], "G12")
    c.trato(SIERRA[1], "INV")
    c.bienes([{"nombre": "Sierra de mesa", "clase": "maquinaria", "fecha": "2026-02-01", "valor": "3500", "afecto": "100"}])
    return c.terminar()
