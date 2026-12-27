"""Perfil 18: albañil autónomo que trabaja para una promotora y una constructora. En esas obras el IVA lo declara quien las paga (inversión
del sujeto pasivo, art. 84.Uno.2.º.f de la Ley del IVA): él factura sin IVA y, cuando subcontrata un encofrado, lo declara él. También
paga un programa a una empresa de Estados Unidos, compra herramienta en Alemania, mira una obra en Zúrich y recibe una ayuda.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""
from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Albañil Inventado", "00000020C"
PROMOTORA = {"nombre": "Promotora de Fábula SL", "nif": "B00001271", "direccion": "Calle Imaginaria, 7, 00000 Ninguna"}
CONSTRUCTORA = ("Construcciones de Mentira SA", "A00001321")
VECINA = ("Vecina Inventada", "00000021K")
TIENDA = ("Comercio Ficticio SL", "B00001289")
SUIZA = ("Bau Erfunden AG", "CHE123456789")
AYUNTAMIENTO = ("Ayuntamiento de Ninguna Parte", "P0800001J")
ENCOFRADOS = ("Encofrados Ficticios SL", "B00001297")
MATERIALES = ("Materiales Inventados S. Coop.", "F00001313")
PLANOS = ("Imaginary Blueprints Inc", "US987654321")
HERRAMIENTA = ("Erfundene Werkzeuge GmbH", "DE100000008")
HORMIGONERAS = ("Hormigoneras de Mentira SA", "A00001339")


def linea(concepto, precio, tipo=0, causa="S2"):
    return {"concepto": concepto, "cantidad": 1, "precio": precio, "tipo": tipo, **({"causa": causa} if causa and not tipo else {})}


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "501.3", "beneficio_anterior": "20.000"}
    # lo que factura con el programa
    c.emitir("2026-01-30", {"tipo": "F1", "cliente": PROMOTORA, "lineas": [linea("Estructura de doce viviendas: primera certificación", 20000)]})  # I2026-00001
    c.rectificar("2026-06-15", "I2026-00001", [linea("Metros medidos de más en la primera certificación", -1000)])  # R2026-00001
    c.emitir("2026-11-10", {"tipo": "F1", "cliente": PROMOTORA, "lineas": [linea("Estructura de doce viviendas: última certificación", 8000),
                                                                            linea("Alquiler de una caseta de obra", 1000, 21)]})  # I2026-00002
    # lo que apunta a mano
    c.ingreso("2026-02-20", "R-1", VECINA[1], VECINA[0], 6000, 10)
    c.ingreso("2026-05-10", "C-7", CONSTRUCTORA[1], CONSTRUCTORA[0], 12000, 0, causa="S2")
    c.ingreso("2026-05-25", "Z-1", SUIZA[1], SUIZA[0], 3500, 0, causa="N2")
    c.ingreso("2026-08-20", "R-2", TIENDA[1], TIENDA[0], 4000, 21)
    c.ingreso("2026-12-01", "", AYUNTAMIENTO[1], AYUNTAMIENTO[0], 4000, 0, causa="I03")
    # compras
    c.recibida(*ENCOFRADOS, "E-26-14", "2026-02-10", [("Encofrado de la estructura", 5000, 0)], cero=("AE", "Inversión del sujeto pasivo"))
    c.recibida(*HERRAMIENTA, "W-2604", "2026-04-12", [("Taladros y discos", 2000, 0)])
    c.recibida(*HORMIGONERAS, "HM-26-31", "2026-04-01", [("Hormigonera", 2400, 21)])
    for mes in range(1, 13):
        c.recibida(*PLANOS, f"IB-{mes:02d}-26", f"2026-{mes:02d}-03", [("Programa de planos", 40, 0)], cero=("O", "Not subject to Spanish VAT"))
        c.otro(f"2026-{mes:02d}-28", "G45", "Cuota de autónomo", 300)
    for t in range(1, 5):
        c.recibida(*MATERIALES, f"MI-{t}T26", f"2026-{3 * t - 1:02d}-15", [("Cemento, ladrillo y yeso", 3000, 21)])
    c.trato(ENCOFRADOS[1], "G03")
    c.trato(HERRAMIENTA[1], "G03")
    c.trato(HORMIGONERAS[1], "INV")
    c.trato(PLANOS[1], "G22", pais="US")
    c.trato(MATERIALES[1], "G01")
    c.bienes([{"nombre": "Hormigonera", "clase": "maquinaria", "fecha": "2026-04-01", "valor": "2400", "afecto": "100"}])
    return c.terminar()
