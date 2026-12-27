"""Perfil 2: bar en estimación directa simplificada y régimen general del IVA, con un camarero, el local alquilado y bienes que se amortizan.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Bar Inventado", "00000006Y"
BEBIDAS = ("Bebidas de Fábula SL", "B00001081")
ALIMENTOS = ("Distribuciones Inventadas SL", "B00001099")
PAN = ("Panadería de Mentira SL", "B00001107")
LUZ = ("Eléctrica Imaginaria SA", "A00001115")
CASERO = (
    "Pedro Ficticio Gómez",
    "00000007F",
)  # el dueño del local: persona física, retención del 19 %
GESTORA = ("Ana Inventada Gestora", "00000008P")  # profesional: retención del 15 %
CAFETERA = ("Maquinaria de Mentira SL", "B00001123")
EVENTOS = ("Eventos Ficticios SL", "B00001131")
CAMARERO = ("Luis Inventado Sanz", "00000009D")
CAJA = {
    1: 6000,
    2: 6000,
    3: 6000,
    4: 7000,
    5: 7000,
    6: 7000,
    7: 9000,
    8: 9000,
    9: 9000,
    10: 6000,
    11: 6000,
    12: 6000,
}


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "673.2", "beneficio_anterior": "25.000", "pendiente": ""}
    for mes, base in CAJA.items():  # un cierre de caja al mes, sin cliente identificado
        c.ingreso(
            f"2026-{mes:02d}-28",
            f"Z-2026-{mes:02d}",
            "",
            f"Cierre de caja de {mes}/2026",
            base,
            10,
        )
    c.ingreso(
        "2026-05-20", "2026-F001", EVENTOS[1], EVENTOS[0], 2800, 10
    )  # un catering facturado a una empresa
    for mes in range(1, 13):
        m = f"2026-{mes:02d}"
        c.recibida(
            *BEBIDAS,
            f"BF-{mes:02d}26",
            f"{m}-03",
            [("Cerveza y refrescos", 800, 21), ("Agua y zumos", 200, 10)],
        )
        c.recibida(*ALIMENTOS, f"DI/26/{mes:03d}", f"{m}-04", [("Comida", 1200, 10)])
        c.recibida(*PAN, f"PM{mes:02d}-26", f"{m}-27", [("Pan del mes", 150, 4)])
        c.recibida(
            *LUZ, f"L26-{mes:02d}", f"{m}-15", [("Electricidad del mes", 300, 21)]
        )
        c.recibida(
            *CASERO,
            f"ALQ-{mes:02d}/2026",
            f"{m}-01",
            [("Alquiler del local", 1000, 21)],
            retencion=190,
        )
        # el camarero: 1.500 al mes y dos pagas extra (junio y diciembre), 7 % de retención; Seguridad Social de la empresa, 480 al mes
        c.otro(f"{m}-28", "G04", "Nómina", 1500, nif=CAMARERO[1], retencion=105)
        if mes in (6, 12):
            c.otro(f"{m}-28", "G04", "Paga extra", 1500, nif=CAMARERO[1], retencion=105)
        c.otro(f"{m}-28", "G05", "Seguridad Social de la empresa", 480)
        c.otro(f"{m}-28", "G45", "Cuota de autónomo", 320)
        c.otro(f"{m}-28", "G24", "Comisión del banco", 10)
    for t in range(1, 5):
        c.recibida(
            *GESTORA,
            f"AG-{t}T26",
            f"2026-{3 * t:02d}-30",
            [("Asesoría del trimestre", 200, 21)],
            retencion=30,
        )
    c.recibida(
        *CAFETERA,
        "MM-2026-077",
        "2026-07-01",
        [("Cafetera industrial de dos grupos", 3000, 21)],
    )
    c.trato(BEBIDAS[1], "G01")
    c.trato(ALIMENTOS[1], "G01")
    c.trato(PAN[1], "G01")
    c.trato(LUZ[1], "G14")
    c.trato(CASERO[1], "G12")
    c.trato(GESTORA[1], "G19")
    c.trato(CAFETERA[1], "INV")
    c.bienes(
        [
            {
                "nombre": "Mobiliario del bar",
                "clase": "mobiliario",
                "fecha": "2024-03-01",
                "valor": "5000",
                "porcentaje": "10",
                "afecto": "100",
            },
            {
                "nombre": "Cafetera industrial",
                "clase": "maquinaria",
                "fecha": "2026-07-01",
                "valor": "3000",
                "porcentaje": "12",
                "afecto": "100",
            },
        ]
    )
    return c.terminar()
