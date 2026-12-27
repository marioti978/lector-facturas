"""Perfil 12: fontanero acogido al criterio de caja en 2025 y 2026. El IVA de sus facturas se declara cuando las cobra y el de sus
compras se deduce cuando las paga; lo que a 31 de diciembre del año siguiente sigue sin cobrar se declara entonces. Dos facturas y una
compra de 2025 se cobran, se pagan o vencen en 2026.

Inventado y con cifras redondas para calcularlo a mano: lo que pasa y por qué, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso

NOMBRE, NIF = "Fontanero Inventado", "00000012N"
CLIENTE = ("Comunidad de Propietarios Ficticia", "H00012013")
ALMACEN = ("Almacén de Fontanería de Fábula SL", "B00012021")
HERRAMIENTAS = ("Herramientas Imaginarias SL", "B00012039")


def crear(carpeta):
    c25 = Caso(carpeta, NOMBRE, NIF, 2025)
    c25.datos = {"epigrafe": "504.2", "criterio_caja": "si"}
    c25.ingreso("2025-11-15", "2025-031", CLIENTE[1], CLIENTE[0], 10000, cobro="2026-02-10")
    c25.ingreso("2025-12-01", "2025-034", CLIENTE[1], CLIENTE[0], 2000)  # no se cobra nunca
    c25.ingreso("2025-06-01", "2025-012", CLIENTE[1], CLIENTE[0], 1000, cobro="2025-06-01")
    c25.recibida(*ALMACEN, "AF-25-900", "2025-12-10", [("Material de fontanería", 3000, 21)])
    c25.trato(ALMACEN[1], "G01")
    motivos = c25.terminar()
    # la venta de 2025-12-01, sin cobrar: hay que decirlo (sin nada escrito, se daría por cobrada el día de la factura)
    hoja = c25.b.hoja(2025)
    hoja["ingresos"]["4"][1]["cobro"] = "2027-01-31"
    c25.b.guardar_hoja(2025, hoja | {"version": hoja["version"] + 1})

    c = Caso(carpeta, NOMBRE, NIF, 2026)
    c.datos = {"epigrafe": "504.2", "criterio_caja": "si"}
    c.ingreso("2026-01-20", "2026-002", CLIENTE[1], CLIENTE[0], 4000, cobro="2026-01-20")
    c.ingreso("2026-03-15", "2026-009", CLIENTE[1], CLIENTE[0], 6000, cobro="2026-04-15: 3.630; 2026-07-15")
    c.ingreso("2026-09-30", "2026-020", CLIENTE[1], CLIENTE[0], 5000)  # sin cobro escrito: cobrada ese día
    c.ingreso("2026-11-30", "2026-027", CLIENTE[1], CLIENTE[0], 8000, cobro="15/01/2027")
    c.recibida(*ALMACEN, "AF-26-100", "2026-02-01", [("Material de fontanería", 2000, 21)])
    c.recibida(*HERRAMIENTAS, "HI-26-55", "2026-06-10", [("Herramientas", 1000, 21)])  # sin pagar
    for mes in range(1, 13):
        c.otro(f"2026-{mes:02d}-28", "G45", "Cuota de autónomo", 300)
    c.trato(ALMACEN[1], "G01")
    c.trato(HERRAMIENTAS[1], "G03")
    motivos |= c.terminar()
    # pagos de las compras, en «Cobros y pagos» (en efectivo: no están en el banco)
    ids = {f["datos"]["numero_factura"]: f["id"] for f in c.b.todas()}
    hoja = c.b.hoja(2026)
    c.b.guardar_hoja(2026, hoja | {"caja": {f"recibida:{ids['AF-25-900']}": "20/01/2026", f"recibida:{ids['AF-26-100']}": "01/02/2026"},
                                   "version": hoja["version"] + 1})
    return motivos
