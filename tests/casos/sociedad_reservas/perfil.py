"""Perfil 10: microempresa (SL) que en 2025 aplica la reserva de nivelación (con su impuesto diferido), en 2026 la de capitalización
(con los 202 sobre la cuota de 2025) y en 2027 tiene pérdidas: suma a la base lo minorado en 2025 y libera el impuesto diferido. Tres años
seguidos llevados con el programa: cada apertura aplica el resultado anterior (reserva legal, nivelación, capitalización y voluntarias) y
de ahí sale el incremento de fondos propios.

Inventado y con cifras redondas para calcularlo a mano: lo que pasa y por qué, en CALCULO.md; el resultado, en esperado.json."""
from comun import Caso

NOMBRE, NIF = "Reservas Inventadas SL", "B00012203"
CLIENTE = ("Cliente de Fábula SA", "A00012203")
PROVEEDOR = ("Mayorista Inventado SL", "B00012211")


def _año(carpeta, año, datos, ventas=25000):
    c = Caso(carpeta, NOMBRE, NIF, año)
    c.datos = {"epigrafe": "651.2", "forma": "sociedad", "capital": "3.000", "constitucion": "2020-03-01", "incn_anterior": "100.000"} | datos
    for t in range(1, 5):
        c.ingreso(f"{año}-{3 * t:02d}-25", f"{año}-{t:03d}", CLIENTE[1], CLIENTE[0], ventas, 21)
        c.recibida(*PROVEEDOR, f"MI-{año}-{t}", f"{año}-{3 * t - 2:02d}-10", [("Mercancía", 10000, 21)])
    c.trato(PROVEEDOR[1], "G01")
    return c


def crear(carpeta):
    c25 = _año(carpeta, 2025, {"nivelacion": "si"})
    motivos = c25.terminar()
    hoja = c25.b.hoja(2025)  # lo que había al empezar 2025: 50.000 en el banco, capital y reservas voluntarias
    c25.b.guardar_hoja(2025, hoja | {"apertura": [{"cuenta": "572", "debe": "50.000"}, {"cuenta": "100", "haber": "3.000"},
                                                  {"cuenta": "113", "haber": "47.000"}], "version": hoja["version"] + 1})
    c26 = _año(carpeta, 2026, {"capitalizacion": "si"})
    motivos |= c26.terminar()
    # 2027: un mal año (vende la cuarta parte): base negativa, se suma la nivelación de 2025 y se libera su impuesto diferido
    c27 = _año(carpeta, 2027, {}, ventas=5000)
    return motivos | c27.terminar()
