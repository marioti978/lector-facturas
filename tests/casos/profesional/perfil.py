"""Perfil 1: abogada que trabaja sola, en estimación directa simplificada, con retención del 15 % en lo que factura a empresas.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Abogada Inventada", "00000003A"
A, B, C = (
    ("Construcciones Ficticias SL", "B00001008"),
    ("Comercial de Mentira SA", "A00001016"),
    ("Talleres Imaginarios SL", "B00001024"),
)
P1, P2 = ("María Ficticia Pérez", "00000004G"), ("Juan Inventado Ruiz", "00000005M")
COWORKING = ("Coworking Inventado SL", "B00001032")
PROGRAMAS = ("Bases Jurídicas de Fábula SL", "B00001040")
TELEFONO = ("Telefonía Imaginaria SA", "A00001057")
COLEGIO = (
    "Colegio de Abogados Ficticio",
    "Q0000108A",
)  # corporación de derecho público: NIF con Q
ORDENADOR = ("Ordenadores de Mentira SL", "B00001065")


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "731", "beneficio_anterior": "30.000", "pendiente": ""}
    # para la renta: vive en Madrid, nació en 1980 y tiene dos hijos (2015 y 2024) que también declara el otro progenitor
    c.renta = {"comunidad": "madrid", "nacimiento": "1980", "hijos": "2015, 2024"}
    # facturas emitidas, escritas a mano: a empresas con retención del 15 %; a particulares, sin
    for fecha, numero, (nombre, nif), base in (
        ("2026-01-15", "2026-001", A, 2000),
        ("2026-02-20", "2026-002", B, 1500),
        ("2026-03-25", "2026-003", A, 500),
        ("2026-04-10", "2026-004", A, 2500),
        ("2026-05-15", "2026-005", P1, 3000),
        ("2026-06-30", "2026-006", B, 1500),
        ("2026-07-15", "2026-007", A, 1200),
        ("2026-09-10", "2026-008", C, 800),
        ("2026-10-15", "2026-009", A, 3000),
        ("2026-11-20", "2026-010", P2, 4000),
        ("2026-12-15", "2026-011", C, 1000),
        (
            "2026-12-20",
            "R2026-001",
            C,
            -200,
        ),  # rectificativa de la 2026-011: un descuento acordado después
    ):
        particular = nif in (P1[1], P2[1])
        c.ingreso(
            fecha,
            numero,
            nif,
            nombre,
            base,
            21,
            0 if particular else round(base * 0.15, 2),
        )
    # facturas recibidas, una al mes
    for mes in range(1, 13):
        dia = f"2026-{mes:02d}-01"
        c.recibida(
            *COWORKING,
            f"CW-{mes:02d}/26",
            dia,
            [("Puesto fijo en el espacio de trabajo", 250, 21)],
        )
        c.recibida(
            *PROGRAMAS,
            f"BJ26{mes:04d}",
            f"2026-{mes:02d}-05",
            [("Suscripción a la base de datos jurídica", 30, 21)],
        )
        c.recibida(
            *TELEFONO,
            f"T-26-{mes:02d}",
            f"2026-{mes:02d}-10",
            [("Línea móvil y fibra", 40, 21)],
        )
    for t in range(1, 5):  # la cuota del colegio, por trimestres y exenta
        c.recibida(
            *COLEGIO,
            f"COL-{t}T26",
            f"2026-{3 * t - 2:02d}-20",
            [("Cuota colegial del trimestre", 100, 0)],
        )
    c.recibida(
        *ORDENADOR, "OM-2026-0412", "2026-04-01", [("Ordenador portátil", 1500, 21)]
    )
    # cuota de autónomo, sin factura
    for mes in range(1, 13):
        c.otro(f"2026-{mes:02d}-28", "G45", "Cuota de autónomo", 300)
    c.trato(COWORKING[1], "G22")
    c.trato(PROGRAMAS[1], "G22")
    c.trato(TELEFONO[1], "G17", iva=50, gasto=50)  # la línea también se usa en privado
    c.trato(COLEGIO[1], "G37")
    c.trato(ORDENADOR[1], "INV")
    c.bienes(
        [
            {
                "nombre": "Ordenador portátil",
                "clase": "informatica",
                "fecha": "2026-04-01",
                "valor": "1500",
                "porcentaje": "26",
                "afecto": "100",
            }
        ]
    )
    return c.terminar()
