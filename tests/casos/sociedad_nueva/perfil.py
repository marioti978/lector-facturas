"""Perfil 7: sociedad limitada de nueva creación, constituida el 1 de febrero de 2025: pierde un poco el primer año y gana el segundo, en
el que compensa la base negativa y tributa al 15 %. Dos años seguidos llevados con el programa: la apertura de 2026 sale del cierre de 2025.

Inventado. Lo que pasa en cada año y por qué, en CALCULO.md; el resultado, en esperado.json."""
from comun import Caso

NOMBRE, NIF = "Diseños Nuevos SL", "B00011197"
CLIENTE = ("Estudio Ficticio SA", "A00011197")
LOCAL = ("Inmobiliaria de Mentira SL", "B00011809")  # el local: sociedad, también con retención (arrendamiento urbano)
MATERIAL = ("Suministros Inventados SL", "B00011817")
ORDENADOR = ("Informática Ficticia SL", "B00011825")
EMPLEADA = ("Marta Inventada Sol", "00000019L")


def _año(carpeta, año, ventas, meses):
    c = Caso(carpeta, NOMBRE, NIF, año)
    c.datos = {"epigrafe": "844", "forma": "sociedad", "capital": "3.000", "constitucion": "2025-02-01", "nueva_creacion": "si"}
    for t, base in ventas.items():
        c.ingreso(f"{año}-{3 * t:02d}-25", f"{año}-{t:03d}", CLIENTE[1], CLIENTE[0], base, 21)
    for mes in meses:
        m = f"{año}-{mes:02d}"
        c.recibida(*LOCAL, f"IM-{mes:02d}/{año % 100}", f"{m}-01", [("Alquiler del local", 1000, 21)], retencion=190)
        if mes >= 3 or año > 2025:
            c.otro(f"{m}-28", "G04", "Nómina", 1800, nif=EMPLEADA[1], retencion=200)
            c.otro(f"{m}-28", "G05", "Seguridad Social de la empresa", 600)
    for mes in (2, 5, 8, 11):
        if mes in meses:
            c.recibida(*MATERIAL, f"SI-{año}-{mes:02d}", f"{año}-{mes:02d}-15", [("Material", 3000 if (año, mes) == (2025, 2) else 5000, 21)])
    c.trato(LOCAL[1], "G12")
    c.trato(MATERIAL[1], "G01")
    c.trato(ORDENADOR[1], "INV")
    return c


def crear(carpeta):
    c25 = _año(carpeta, 2025, {2: 15000, 3: 15000, 4: 22300}, range(2, 13))
    c25.recibida(*ORDENADOR, "IF-25-0201", "2025-02-01", [("Ordenador", 2000, 21)])
    c25.bienes([{"nombre": "Ordenador", "clase": "informatica", "fecha": "2025-02-01", "valor": "2000", "afecto": "100"}])
    motivos = c25.terminar()
    hoja = c25.b.hoja(2025)  # el capital, aportado en el banco al constituirla
    c25.b.guardar_hoja(2025, hoja | {"apertura": [{"cuenta": "572", "debe": "3000"}, {"cuenta": "100", "haber": "3000"}],
                                     "version": hoja["version"] + 1})
    c26 = _año(carpeta, 2026, {1: 30000, 2: 30000, 3: 30000, 4: 30000}, range(1, 13))
    return motivos | c26.terminar()
