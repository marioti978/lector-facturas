"""Perfil 6: sociedad limitada pequeña ya en marcha (microempresa), con dos empleados, la nave alquilada, una máquina comprada en marzo y
un gasto que no es deducible. Contabilidad, 202, 200, cuentas anuales de pymes y depósito digital.

Inventado. Lo que pasa en el año y por qué, en CALCULO.md; el resultado, en esperado.json."""
import re

from comun import Caso

AÑO = 2026
NOMBRE, NIF = "Carpintería Inventada SL", "B00011189"
CONSTRUCTORA = ("Construcciones de Mentira SA", "A00011189")
MADERAS = ("Maderas Ficticias SL", "B00011197")
MAQUINAS = ("Máquinas de Fábula SA", "A00011197")
CASERO = ("Antonio Ficticio Ruiz", "00000016Q")
CESTAS = ("Cestas Imaginarias SL", "B00011833")
EMPLEADOS = (("Laura Inventada Gil", "00000017V"), ("Pedro Ficticio Mora", "00000018H"))
DEPOSITO = {
    "forma": "SL", "domicilio": "Calle Inventada, 1", "municipio": "Soria", "cp": "42001", "actividad": "Carpintería", "cnae": "1623",
    "registro": "42007", "tomo": "100", "folio": "20", "hoja": "SO-1234", "fijos": "2", "no_fijos": "0", "fijos_h": "1", "fijos_m": "1",
    "no_fijos_h": "0", "no_fijos_m": "0", "consejo": "1", "consejo_m": "0", "paginas": "6", "presentante": "Gestoría Inventada",
    "presentante_nif": "00000002W", "presentante_domicilio": "Calle Otra, 2", "presentante_cp": "42002", "presentante_ciudad": "Soria",
    "pmp": "30", "administradores": ["Pérez Gómez, Ana"], "junta": "universal", "junta_fecha": "2027-06-15", "junta_lugar": "Soria", "votos": "unanimidad", "acta": "junta",
    "certifica": "Ana Pérez Gómez", "cargo": "administrador", "expedida": "2027-06-16", "auditoria": "no",
    "titulares": [{"nombre": "Pérez Gómez, Ana", "tipo_doc": "1", "doc": "00000003A", "pais_doc": "ES", "nacimiento": "1980-05-02",
                   "nacionalidad": "ES", "residencia": "ES", "directa": "100"}],
}


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "463", "forma": "sociedad", "capital": "3.000", "constitucion": "2019-03-01", "incn_anterior": "300.000",
               "base_202_1p": "8.000", "base_202": "10.000"}
    for t, base in ((1, 60000), (2, 70000), (3, 50000), (4, 80000)):
        c.ingreso(f"2026-{3 * t:02d}-20", f"2026-{t:03d}", CONSTRUCTORA[1], CONSTRUCTORA[0], base, 21)
    for t in range(1, 5):
        c.recibida(*MADERAS, f"MF-{t}T26", f"2026-{3 * t - 2:02d}-15", [("Tablero y madera maciza", 20000, 21)])
    for mes in range(1, 13):
        m = f"2026-{mes:02d}"
        c.recibida(*CASERO, f"NAVE-{mes:02d}/26", f"{m}-01", [("Alquiler de la nave", 1500, 21)], retencion=285)
        for nombre, nif in EMPLEADOS:
            c.otro(f"{m}-28", "G04", f"Nómina de {nombre}", 2000, nif=nif, retencion=300)
        c.otro(f"{m}-28", "G05", "Seguridad Social de la empresa", 1300)
    c.recibida(*MAQUINAS, "MQ-2026-0301", "2026-03-01", [("Sierra de control numérico", 24000, 21)])
    c.recibida(*CESTAS, "CI-26-1215", "2026-12-15", [("Cesta de Navidad para la familia del socio", 300, 21)])  # liberalidad: no deducible
    c.trato(MADERAS[1], "G01")
    c.trato(CASERO[1], "G12")
    c.trato(MAQUINAS[1], "INV")
    c.trato(CESTAS[1], "G22", iva=0, gasto=0)
    c.bienes([{"nombre": "Sierra de control numérico", "clase": "maquinaria", "fecha": "2026-03-01", "valor": "24000", "afecto": "100"}])
    motivos = c.terminar()
    # balance de apertura (el cierre de 2025, de otro programa) y los datos del depósito; la memoria, completada a mano
    from facturas.cuentas_anuales import preparar

    hoja = c.b.hoja(AÑO)
    apertura = [{"cuenta": "572", "debe": "34000"}, {"cuenta": "100", "haber": "3000"}, {"cuenta": "112", "haber": "600"},
                {"cuenta": "113", "haber": "30400"}]
    c.b.guardar_hoja(AÑO, hoja | {"apertura": apertura, "deposito": DEPOSITO, "version": hoja["version"] + 1})
    hoja = c.b.hoja(AÑO)
    memoria = [[t, re.sub(r"\[[^\]]*\]", "dato", x)] for t, x in preparar(c.b, AÑO)["memoria"]]
    c.b.guardar_hoja(AÑO, hoja | {"memoria_final": memoria, "version": hoja["version"] + 1})
    return motivos
