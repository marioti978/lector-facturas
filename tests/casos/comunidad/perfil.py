"""Perfil 15: comunidad de bienes con un taller de coches, en estimación directa simplificada. Empieza el año entre dos, Ana (60 %) y Luis
(40 %), y el 1 de julio Ana le pasa un 10 % a Marta. Ana cobra además por llevar el taller y cada uno paga su cuota de autónomo.

El IVA, las retenciones del alquiler y el 347 son de la comunidad; el 130, de cada uno. Inventado y con cifras redondas para calcularlo a
mano: lo que pasa y por qué, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso

NOMBRE, NIF = "Taller Inventado CB", "E00001602"
CLIENTE = ("Flota de Fábula SL", "B00001651")
REPUESTOS = ("Repuestos Imaginarios SA", "A00001669")
CASERA = ("Rosa Ficticia Ruiz", "00000163W")
ANA, LUIS, MARTA = "00000160E", "00000161T", "00000162R"
PARTICIPES = [
    {"nombre": "Mecánica Inventada, Ana", "nif": ANA, "parte": "60", "hasta": "2026-06-30", "beneficio_anterior": "20.000,00", "domicilio": "Calle Inventada, 1", "provincia": "42"},
    {"nombre": "Mecánica Inventada, Ana", "nif": ANA, "parte": "50", "desde": "2026-07-01", "domicilio": "Calle Inventada, 1", "provincia": "42"},
    {"nombre": "Tornillo Ficticio, Luis", "nif": LUIS, "parte": "40", "beneficio_anterior": "11.500,00", "domicilio": "Calle Inventada, 2", "provincia": "42"},
    {"nombre": "Llave Imaginaria, Marta", "nif": MARTA, "parte": "10", "desde": "2026-07-01", "beneficio_anterior": "0", "domicilio": "Calle Inventada, 3", "provincia": "42"},
]


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, 2026)
    c.datos = {"epigrafe": "691.2", "forma": "atribucion"}
    c.participes = PARTICIPES
    for t in range(1, 5):
        c.ingreso(f"2026-{3 * t:02d}-28", f"T26-{t}", CLIENTE[1], CLIENTE[0], 20000)
        c.recibida(*REPUESTOS, f"RI-26-{t}", f"2026-{3 * t - 2:02d}-15", [("Repuestos y neumáticos", 6000, 21)])
        c.recibida(*CASERA, f"LOCAL-{t}/26", f"2026-{3 * t - 2:02d}-05", [("Alquiler del local, el trimestre", 1000, 21)], retencion=190)
        c.otro(f"2026-{3 * t:02d}-28", "G04", "Ana, por llevar el taller", 500, nif=ANA)
        for quien, nif in (("Ana", ANA), ("Luis", LUIS), *((("Marta", MARTA),) if t > 2 else ())):
            c.otro(f"2026-{3 * t:02d}-28", "G45", f"Cuota de autónomo de {quien}", 900, nif=nif)
    c.trato(REPUESTOS[1], "G01")
    c.trato(CASERA[1], "G12")
    motivos = c.terminar()
    # quién declara y quién representa a la comunidad: van en el 390 y en el 184
    from facturas.cuentas import guardar_terceros

    guardar_terceros(c.b, c.b.terceros["version"], {}, {"nombre": NOMBRE, "telefono": "600000000", "contacto": "Ana Mecánica", "representante": "Mecánica Inventada, Ana",
                                                       "nif_representante": ANA})
    return motivos
