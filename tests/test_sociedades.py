import shutil
from datetime import date

import pytest

from facturas import partidas as P
from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.cuentas import ver
from facturas.ejemplo import crear as ejemplo
from facturas.resumen import ver as resumen
from facturas.sociedades import modelo_200, pagos_202, tipo


@pytest.mark.parametrize(
    "año, d, base, cuota",
    [
        (
            2026,
            {"incn_anterior": 400000},
            60000,
            11600,
        ),  # 19 % de 50.000 y 21 % de 10.000
        (2027, {"incn_anterior": 400000}, 60000, 10500),  # 17 % y 20 %
        (2025, {"incn_anterior": 400000}, 40000, 8400),
        (2026, {"incn_anterior": 5_000_000}, 100000, 23000),
        (2027, {"incn_anterior": 5_000_000}, 100000, 22000),
        (2026, {"incn_anterior": 20_000_000}, 100000, 25000),
        (2026, {"incn_anterior": 400000, "patrimonial": True}, 10000, 2500),
        (2026, {"incn_anterior": 400000, "nueva_creacion": True}, 10000, 1500),
        (2026, {}, 10000, 2500),  # sin la cifra de negocios, el general
        (2026, {"incn_anterior": 400000}, -500, 0),
    ],
)
def test_tipos(año, d, base, cuota):
    assert tipo(año, d, base)[0] == cuota


def test_bases_negativas_y_202():
    viejo = {
        "incn_anterior": 400000,
        "bases_negativas": 1_800_000,
        "constitucion": date(2015, 1, 1),
    }
    m = modelo_200(2026, viejo, 2_000_000, 0, 0, 0)
    assert (
        m["compensa"] == 1_400_000 and m["base"] == 600_000
    )  # el 70 % de la base previa
    m = modelo_200(2026, viejo | {"bases_negativas": 500_000}, 1_200_000, 0, 0, 0)
    assert m["compensa"] == 500_000  # por debajo del millón, entera
    joven = viejo | {"constitucion": date(2024, 6, 1)}
    assert (
        modelo_200(2026, joven, 2_000_000, 0, 0, 0)["compensa"] == 1_800_000
    )  # los tres primeros años, sin límite
    m = modelo_200(2026, {"incn_anterior": 400000}, 10000, 500, 300, 200)
    assert (m["base"], m["integra"], m["diferencial"]) == (10500, 1995, 1495)
    assert [
        p for *_, p in pagos_202(2026, {"base_202_1p": 1000, "base_202": 2000})
    ] == [180, 360, 360]
    assert pagos_202(2026, {"incn_anterior": 7_000_000, "base_202": 2000}) == []


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


def _sociedad(b, año, ingresos, **datos):
    hoja = b.hoja(año)
    hoja["datos"] = {
        "forma": "sociedad",
        "capital": "3000",
        "incn_anterior": "400000",
        "constitucion": "2020-03-01",
    } | datos
    hoja["ingresos"] = {
        "1": [
            {
                "fecha": f"{año}-02-15",
                "numero": f"F{año}",
                "hasta": "",
                "nif": "B12345674",
                "nombre": "Cliente SL",
                "base": str(ingresos),
                "tipo": "21",
                "cuota": "",
                "retencion": "",
            }
        ]
    }
    b.guardar_hoja(año, hoja | {"version": hoja["version"] + 1})


def test_una_sociedad(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2025, 20000)
    _sociedad(b, 2026, 30000, base_202_1p="1000")
    hoja = b.hoja(2026)
    hoja["tratos"] = {
        "B00000042": {"concepto": "G14", "iva": "50", "gasto": "50", "base": ""}
    }  # la luz, a medias
    b.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1})
    Banco(b).meter(
        "e.csv",
        "Fecha;Concepto;Importe;Saldo\n10/01/2026;ALGO;-10,00;4.990,00\n".encode(),
    )

    previo = P.llevar(b, 2025)["impuesto"]["200"]
    r = P.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    imp = r["impuesto"]
    assert imp["no_deducible"] > 0 and imp["200"]["filas"][1][1] == imp["no_deducible"]
    pagos = {x["periodo"]: x for x in imp["pagos_202"]}
    assert (
        pagos["1P"]["pago"] == 180
        and pagos["2P"]["base"] == round(previo["integra"] - previo["retenciones"], 2)
        and pagos["3P"]["pago"] > 0
    )
    s = {
        x["cuenta"]: round(x["debe"] - x["haber"], 2)
        for x in P.sumas_y_saldos(r["asientos"], antes_de_cerrar=False)
    }
    apertura = {
        x["cuenta"]: (x["debe"], x["haber"]) for x in r["asientos"][0]["apuntes"]
    }
    # la apertura sale del cierre de 2025: lo que se debía y el resultado de 2025 aplicado (compensa los 3.000 de pérdidas de la apertura de
    # 2025, que no tenía saldos; reserva legal hasta el 20 % del capital; el resto, a voluntarias)
    assert r["asientos"][0]["origen"] == "Cierre de 2025"
    beneficio = round(20000 - previo["integra"], 2)
    assert "121" not in apertura and (apertura["430"], apertura["100"], apertura["112"], apertura["113"], apertura["4752"]) == (
        (24200, 0), (0, 3000), (0, 600), (0, round(beneficio - 3000 - 600, 2)), (0, previo["diferencial"]))
    assert any("el extracto dice 5.000,00 €" in a for a in r["avisos"])
    assert s["473"] == 0 and s["4752"] == -round(previo["diferencial"] + max(0, imp["200"]["diferencial"]), 2)  # el de 2025 sigue sin pagar
    assert "550" not in s and "102" not in s
    filas, resultado = P.pyg(r["asientos"])
    assert (
        dict(filas)["19. Impuestos sobre beneficios"] == -imp["200"]["integra"]
        and s["129"] == -resultado
    )
    bal = P.balance(r["asientos"])
    assert bal["total_activo"] == bal["total_pasivo"]

    v = ver(b, 2026, 1)
    assert [m["nombre"] for m in v["modelos"]] == ["303"] and any(
        "Sociedad: no hay 130" in a["texto"] for a in v["avisos"]
    )
    plazos = resumen(b, hoy=date(2026, 4, 2))["plazos"]
    p202 = next(x for x in plazos if x["modelos"] == ["202"])
    assert (
        p202["importes"] == [("202", 180)]
        and p202["fecha"] == "2026-04-20"
        and all("130" not in x["modelos"] for x in plazos)
    )
    p200 = next(
        x for x in resumen(b, hoy=date(2026, 6, 1))["plazos"] if x["modelos"] == ["200"]
    )
    assert p200["año"] == 2025 and p200["importes"] == [("200", previo["diferencial"])]


def test_sociedad_en_modulos_es_un_error(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    hoja = b.hoja(2026)
    hoja["datos"] = {
        "forma": "sociedad",
        "metodo_irpf": "modulos",
        "regimen_iva": "simplificado",
    }
    b.guardar_hoja(2026, hoja)
    assert any(e["campo"] == "forma" for e in ver(b, 2026, 1)["errores"])


def test_las_bases_negativas_que_quedan():
    from facturas.sociedades import modelo_200

    assert modelo_200(2025, {}, -1000, 0, 0, 0)["quedan"] == 1000
    m = modelo_200(2026, {"bases_negativas": 1000, "nueva_creacion": True}, 5000, 0, 0, 0)
    assert (m["compensa"], m["base"], m["integra"], m["quedan"]) == (1000, 4000, 600, 0)


def test_una_sociedad_no_saca_libros_del_irpf(tmp_path):
    from facturas.bandeja import Bandeja
    from facturas.cuentas import ficheros
    from facturas.ejemplo import crear as ejemplo

    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    _sociedad(b, 2026, 30000)
    _, hechos = ficheros(b, 2026, 1)
    nombres = sorted(f.name for f in hechos)
    assert any("C" in n and n.endswith(".xlsx") and n.startswith("2026") for n in nombres)
    assert not any(n.startswith("2026") and "D" + b.negocio["nombre"] in n for n in nombres)
    assert not any(f.name.startswith("2026") and "D" + b.negocio["nombre"] in f.name for f in (tmp_path / "trimestres").iterdir())


@pytest.mark.parametrize("antes, ahora, pct", [(None, None, 20), (100, 101.9, 20), (100, 102, 23), (100, 105, 23), (100, 105.01, 26.5),
                                              (100, 110, 26.5), (100, 110.5, 30)])
def test_porcentaje_de_la_reserva_de_capitalizacion(antes, ahora, pct):
    """Art. 25.1: 20 %; 23 % si la plantilla media sube «un mínimo de un 2 por ciento sin superar un 5»; 26,5 % «entre un 5 y un 10»;
    30 % si es «superior a un 10»."""
    from facturas.sociedades import porcentaje_capitalizacion

    assert porcentaje_capitalizacion({"plantilla": ahora, "plantilla_antes": antes})[0] == pct


def test_reserva_de_capitalizacion_deducciones_y_bonificaciones():
    """Calculado a mano. Microempresa de 2026 con 100.000 de resultado, 40.000 de incremento de fondos propios y la plantilla un 6 % mayor:
    40.000 × 26,5 % = 10.600, por debajo del 25 % de la base previa (25.000). Bases negativas de 80.000: el límite (1 millón o el 70 % de la
    base previa a la reserva) no muerde; se compensan las 80.000 y queda 9.400 de base: 19 % = 1.786."""
    d = {"incn_anterior": 400000, "capitalizacion": True, "plantilla": 10.6, "plantilla_antes": 10, "bases_negativas": 80000}
    m = modelo_200(2026, d, 100000, 0, 0, 0, incremento_fp=40000)
    assert (m["capitalizacion"], m["compensa"], m["base"], m["integra"], m["liquida"]) == (10600, 80000, 9400, 1786, 1786)
    assert any("1148" in a for a in m["avisos"])
    # poca base: 20 % de 40.000 = 8.000, pero el tope es el 25 % de 20.000 = 5.000; los 3.000 quedan para los 2 años siguientes
    m = modelo_200(2026, {"incn_anterior": 400000, "capitalizacion": True}, 20000, 0, 0, 0, incremento_fp=40000)
    assert (m["capitalizacion"], m["capitalizacion_queda"], m["base"]) == (5000, 3000, 15000) and any("2 siguientes" in a for a in m["avisos"])
    # reducida dimensión: el tope es el 20 %; lo escrito en «Datos del año» manda sobre lo calculado; sin pedirla, nada
    m = modelo_200(2026, {"incn_anterior": 5_000_000, "capitalizacion": True, "incremento_fp": 400000}, 100000, 0, 0, 0, incremento_fp=1)
    assert m["capitalizacion"] == 20000 and m["capitalizacion_queda"] == 60000
    assert modelo_200(2026, {"incn_anterior": 400000}, 100000, 0, 0, 0, incremento_fp=40000)["capitalizacion"] == 0
    # cuota: reducida dimensión al 23 % sobre 100.000 = 23.000; bonificaciones 1.000; deducciones 4.000 + 2.000 pendientes, con el tope del
    # 25 % de 22.000 = 5.500 (quedan 500); cuota líquida 16.500; menos 300 de retenciones y 1.200 de pagos: 15.000
    d = {"incn_anterior": 5_000_000, "bonificaciones": 1000, "deducciones": 4000, "deducciones_pendientes": 2000}
    m = modelo_200(2026, d, 100000, 0, 300, 1200)
    assert (m["integra"], m["bonificaciones"], m["deducciones"], m["deducciones_quedan"], m["liquida"], m["diferencial"]) == (
        23000, 1000, 5500, 500, 16500, 15000)


def test_202_por_la_base_del_periodo():
    """Art. 40.3: 5/7 del tipo redondeado por defecto. Microempresa de 2026: 13 % hasta 50.000 (5/7 de 19 = 13,57) y 15 % el resto (5/7 de
    21). Bases de 20.000, 70.000 y 90.000 a 31-mar, 30-sep y 30-nov, con 100 de retenciones desde septiembre: 2.600; 6.500 + 3.000 − 100 −
    2.600 = 6.800; 6.500 + 6.000 − 100 − 9.400 = 3.000."""
    from facturas.sociedades import pagos_202, pagos_403, por_403, porcentajes_403

    micro = {"incn_anterior": 400000, "modalidad_202": "403"}
    assert porcentajes_403(2026, micro) == [(50000, 13), (None, 15)]
    assert [porcentajes_403(2026, d)[0][1] for d in ({"incn_anterior": 5_000_000}, {"incn_anterior": 7_000_000}, {"incn_anterior": 1, "nueva_creacion": True},
                                                     {"incn_anterior": 1, "patrimonial": True})] == [16, 16, 10, 17]  # 7 millones: reducida dimensión, 23 %
    pagos = pagos_403(2026, micro, {"1P": (20000, 0), "2P": (70000, 100), "3P": (90000, 100)})
    assert [(p, f.isoformat(), base, pago) for p, f, base, pago in pagos] == [
        ("1P", "2026-04-20", 20000, 2600), ("2P", "2026-10-20", 70000, 6800), ("3P", "2026-12-20", 90000, 3000)]
    # con pérdidas en el primer trimestre no se paga, y las bases negativas se compensan
    pagos = pagos_403(2026, micro | {"bases_negativas": 5000}, {"1P": (-1000, 0), "2P": (15000, 0), "3P": (15000, 0)})
    assert [(base, pago) for _, _, base, pago in pagos] == [(-1000, 0), (10000, 1300), (10000, 0)]
    # obligatorio desde 6 millones
    assert por_403({"incn_anterior": 7_000_000}) and pagos_202(2026, micro) == []


def test_capitalizacion_y_202_en_la_contabilidad(tmp_path, molde):
    """Con el año anterior aquí: el incremento de fondos propios es lo que se lleva a reservas del resultado de 2025 (sin la reserva legal),
    la reserva de 2026 se dota al aplicar su resultado en 2027 (1148) y los 202 por el art. 40.3 salen de la contabilidad del año."""
    from facturas.cuentas_anuales import preparar as cuentas

    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2025, 20000)
    _sociedad(b, 2026, 30000, capitalizacion="si", modalidad_202="403")
    r25 = P.llevar(b, 2025)
    r = P.llevar(b, 2026)
    aplicado = {x["cuenta"]: x["haber"] for x in r["asientos"][0]["apuntes"]}
    m = r["impuesto"]["200"]
    beneficio = round(20000 - r25["impuesto"]["200"]["liquida"], 2)
    assert round(beneficio - aplicado["112"], 2) == round(beneficio - 600, 2)  # lo que cuenta: todo menos la reserva legal
    assert m["capitalizacion"] == min(round((beneficio - 600) * 0.20, 2), round(m["filas"][2][1] * 0.25, 2)) > 0
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    pagos = {x["periodo"]: x for x in r["impuesto"]["pagos_202"]}
    assert pagos["1P"]["base"] > 0 and pagos["1P"]["pago"] == round(min(pagos["1P"]["base"], 50000) * 0.13 + max(0, pagos["1P"]["base"] - 50000) * 0.15, 2)
    assert any("art. 40.3" in a for a in r["avisos"]) and any("tramo de 50.000" in a for a in r["avisos"])
    _sociedad(b, 2027, 1000)
    apertura = {x["cuenta"]: x["haber"] for x in P.llevar(b, 2027)["asientos"][0]["apuntes"]}
    assert apertura["1148"] == m["capitalizacion"]
    assert ("A reserva de capitalización (indisponible)", "1148", m["capitalizacion"]) in cuentas(b, 2026)["aplicacion"]


def test_reserva_de_nivelacion():
    """Art. 105, calculado a mano. Microempresa con 100.000 de base: minora el 10 % (10.000), base 90.000: 9.500 + 8.400 = 17.900 de cuota. Al año siguiente, base negativa
    de 4.000: se suman 4.000 de lo minorado (queda 0) y quedan 6.000, que se suman enteros en el quinto año (2031)."""
    from facturas.sociedades import nivelacion

    micro = {"incn_anterior": 400000, "nivelacion": True}
    m = modelo_200(2026, micro, 100000, 0, 0, 0)
    assert (m["nivelacion"], m["base"], m["integra"], m["nivelacion_pendientes"]) == (10000, 90000, 17900, [[2026, 10000, 2100]])
    assert any("1149" in a for a in m["avisos"])
    # el impuesto diferido (2.100: los 10.000 minorados al 21 % del tramo de arriba) se libera en proporción a lo que se suma: 4.000 → 840
    m = modelo_200(2027, {"incn_anterior": 400000, "nivelacion_pendientes": [[2026, 10000, 2100]]}, -4000, 0, 0, 0)
    assert (m["nivelacion_adicion"], m["base"], m["nivelacion_pendientes"], m["quedan"], m["diferido_liberado"]) == (4000, 0, [[2026, 6000, 1260]], 0, 840)
    assert nivelacion(2031, {"nivelacion_pendientes": [[2026, 6000, 1260]]}, 50000)["liberado"] == 1260
    assert nivelacion(2030, {"nivelacion_pendientes": [[2026, 6000, 1260]]}, 50000)["adicion"] == 0
    assert nivelacion(2031, {"nivelacion_pendientes": [[2026, 6000]]}, 50000)["adicion"] == 6000  # sin pasivo (de antes): se suma igual
    # de 1 a 10 millones tributan por otro párrafo del art. 29.1: no pueden; y el tope de 1 millón
    m = modelo_200(2026, {"incn_anterior": 5_000_000, "nivelacion": True}, 100000, 0, 0, 0)
    assert m["nivelacion"] == 0 and any("solo pueden" in a for a in m["avisos"])
    assert nivelacion(2026, micro, 20_000_000)["minora"] == 1_000_000
    # en los 202 por el art. 40.3, también (art. 105.4): 20.000 − 10 % = 18.000 al 13 %
    from facturas.sociedades import pagos_403

    assert pagos_403(2026, micro | {"modalidad_202": "403"}, {"1P": (20000, 0), "2P": (0, 0), "3P": (0, 0)})[0][3] == 2340


def test_donativos_y_empleo_de_personas_con_discapacidad():
    """A mano. Microempresa de 2026 con 100.000 de base: cuota íntegra 9.500 + 10.500 = 20.000. Una persona más con discapacidad del 33 %:
    9.000 de deducción, con el tope del 25 % (5.000; quedan 4.000). Donativos de 20.000, 5.000 de ellos repetidos: la base, hasta el 15 % de
    100.000 (15.000; quedan 5.000 de base), y la deducción 5.000 × 50 % + 10.000 × 40 % = 6.500. Cuota líquida 20.000 − 5.000 − 6.500 = 8.500."""
    d = {"incn_anterior": 400000, "discapacidad_33": 1, "donativos": 20000, "donativos_recurrentes": 5000}
    m = modelo_200(2026, d, 100000, 0, 0, 0)
    assert (m["integra"], m["deducciones"], m["deducciones_quedan"], m["donativos"], m["donativos_base_queda"], m["liquida"]) == (
        20000, 5000, 4000, 6500, 5000, 8500)
    # sin cuota que alcance, la deducción por donativos queda para los años siguientes
    m = modelo_200(2026, {"incn_anterior": 400000, "donativos": 10000}, 5000, 0, 0, 0)
    assert (m["integra"], m["donativos"], m["donativos_quedan"], m["donativos_base_queda"]) == (950, 300, 0, 9250)


def test_lo_que_queda_pasa_al_año_siguiente(tmp_path, molde):
    """Lo que no cupo en el 200 de 2025 llevado aquí (deducciones, nivelación) entra solo en 2026; la reserva de nivelación de 2026 se dota
    en la cuenta 1149 al aplicar su resultado."""
    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2025, 20000, discapacidad_33="1")
    _sociedad(b, 2026, 30000, nivelacion="si")
    previo = P.llevar(b, 2025)["impuesto"]["200"]
    assert previo["deducciones_quedan"] > 0
    m = P.llevar(b, 2026)["impuesto"]["200"]
    assert m["deducciones"] == min(previo["deducciones_quedan"], round(m["integra"] * 0.25, 2)) and m["nivelacion"] > 0
    _sociedad(b, 2027, 1000)
    apertura = {x["cuenta"]: x["haber"] for x in P.llevar(b, 2027)["asientos"][0]["apuntes"]}
    assert apertura["1149"] == m["nivelacion"]


def test_202_desde_10_millones():
    """DA 14.ª, a mano: 19/20 de 25 = 23,75, por exceso 24 %. Bases de 100.000, 300.000 y 400.000 y resultado contable de 150.000, 300.000 y
    500.000 (la base puede ser menor por rentas que no tributan). 1P: 24 % de 100.000 = 24.000, pero el mínimo es el 23 % de 150.000 =
    34.500. 2P: 72.000 − 34.500 = 37.500 frente a un mínimo de 69.000 − 34.500 = 34.500: 37.500. 3P: 96.000 − 72.000 = 24.000 frente a
    115.000 − 72.000 = 43.000: 43.000."""
    from facturas.sociedades import pagos_403, porcentajes_403

    d = {"incn_anterior": 12_000_000}
    assert porcentajes_403(2026, d) == [(None, 24)]
    pagos = pagos_403(2026, d, {"1P": (100000, 0, 150000), "2P": (300000, 0, 300000), "3P": (400000, 0, 500000)})
    assert [p for *_, p in pagos] == [34500, 37500, 43000]


def test_el_donativo_pagado_desde_el_banco(tmp_path, molde):
    """Un cargo del banco marcado como donativo: en una sociedad es gasto (678), no se deduce (aumento en el 200) y da la deducción del 40 %
    de la Ley 49/2002 sin escribir nada más; en un autónomo no es gasto del negocio, sino suyo (550)."""
    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2026, 30000)
    banco = Banco(b)
    banco.meter("e.csv", "Fecha;Concepto;Importe\n10/05/2026;FUNDACION INVENTADA DONATIVO;-1000,00\n".encode())
    cargo = next(m for m in banco.ver()["movimientos"] if "FUNDACION" in m["texto"])
    banco.no_lleva(cargo["id"], "donativo")
    r = P.llevar(b, 2026)
    m = r["impuesto"]["200"]
    assert r["impuesto"]["no_deducible"] == 1000 and m["donativos"] == 400 and all(c["cuadra"] for c in r["comprobaciones"])
    assert dict(P.pyg(r["asientos"])[0])["12. Otros resultados"] == -1000
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"datos": {}, "version": hoja["version"] + 1})  # el mismo cargo en un autónomo
    s = {x["cuenta"]: x["debe"] for a in P.llevar(b, 2026)["asientos"] if "FUNDACION" in a["concepto"] for x in a["apuntes"]}
    assert s == {"550": 1000, "572": 0}


def test_la_amortizacion_de_octubre_y_noviembre_entra_en_el_202_de_diciembre():
    """La amortización va en el diario a fin de trimestre: para la base de los 11 meses se restan además los 61 días de octubre y
    noviembre. Bien de 12.000 al 10 %: 12.000 × 10 % × 61 / 365 = 200,55; usado en el negocio al 50 %: 100,275, que el programa redondea como en el resto de amortizaciones a 100,27."""
    bien = {"desde": date(2025, 1, 1), "hasta": None, "escaso": False, "valor": 12000, "porcentaje": 10, "afecto": 50}
    a = P._acumulado_403(P.Diario(2026), 2026, [], [bien])
    assert a["1P"] == (0, 0, 0) and a["2P"] == (0, 0, 0) and a["3P"] == (-100.27, 0, -100.27)


def test_el_tramo_de_la_microempresa_va_por_dias_en_el_primer_ejercicio():
    """Art. 29.1: en un periodo de menos de un año, el tramo de 50.000 € va en proporción a sus días entre 365. Constituida el 1 de julio
    de 2026 (184 días): 25.205,48 € al 19 % (4.789,04) y los otros 34.794,52 € al 21 % (7.306,85). Antes, 11.600 €: 495,89 € de menos."""
    d = {"incn_anterior": 400000, "constitucion": date(2026, 7, 1)}
    cuota, como = tipo(2026, d, 60000)
    assert cuota == 12095.89
    assert como == "microempresa: 19 % hasta 25.205,48 € (50.000 € por los 184 días del primer ejercicio entre 365) y 21 % el resto"
    assert tipo(2026, d, 20000)[0] == 3800  # por debajo del tramo, todo al 19 %
    assert modelo_200(2026, d, 60000, 0, 0, 0)["integra"] == 12095.89
    # desde el segundo año, o constituida el 1 de enero, el tramo entero y el texto de siempre
    assert tipo(2027, d, 60000) == (10500, "microempresa: 17 % hasta 50.000 € y 20 % el resto")
    assert tipo(2026, d | {"constitucion": date(2026, 1, 1)}, 60000) == (11600, "microempresa: 19 % hasta 50.000 € y 21 % el resto")
    assert tipo(2026, {"incn_anterior": 400000}, 60000)[0] == 11600


def test_el_200_no_dice_lo_que_no_es(tmp_path, molde):
    """El aviso de que falta la cifra de negocios («se aplica el 25 %») salía también con los tipos que no dependen de ella; y el Excel
    decía siempre «sin deducciones, bonificaciones ni reserva de capitalización» y «art. 40.2», aunque las hubiera o fuera por el 40.3."""
    import openpyxl

    from facturas.partidas_excel import excel

    falta = "Falta la cifra de negocios del año anterior: sin ella se aplica el 25 %. Escríbela en «Datos del año»."
    assert falta in modelo_200(2026, {}, 10000, 0, 0, 0)["avisos"]
    for d, cuota in (({"nueva_creacion": True}, 1500), ({"patrimonial": True}, 2500)):
        m = modelo_200(2026, d, 10000, 0, 0, 0)
        assert m["integra"] == cuota and falta not in m["avisos"]
    # y el 202 por el art. 40.3 de la de nueva creación va con su 15 % (5/7: 10 %) aunque no haya cifra de negocios, como el 200
    from facturas.sociedades import porcentajes_403

    assert [porcentajes_403(2026, d) for d in ({"nueva_creacion": True}, {"patrimonial": True}, {})] == [[(None, 10)], [(None, 17)], [(None, 17)]]

    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")

    def textos():
        r = P.llevar(b, 2026)
        hoja = openpyxl.load_workbook(excel(b.carpeta / "c.xlsx", r))["Sociedades"]
        return r, [str(f[0]) for f in hoja.iter_rows(values_only=True) if f[0]]

    _sociedad(b, 2026, 30000, capitalizacion="si", incremento_fp="5000", modalidad_202="403")
    r, filas = textos()
    assert r["impuesto"]["por_403"] and r["impuesto"]["200"]["capitalizacion"] > 0
    assert any(t.startswith("Reserva de capitalización") for t in filas) and not any("Sin deducciones" in t for t in filas)
    assert "Se presenta del 1 al 25 de julio del año siguiente." in filas
    assert [t for t in filas if t.startswith("Pago fraccionado")] == ["Pago fraccionado (202, art. 40.3: por la base de los 3, 9 y 11 primeros meses)"]
    _sociedad(b, 2026, 30000)
    r, filas = textos()
    assert not r["impuesto"]["por_403"] and [t for t in filas if t.startswith("Pago fraccionado")] == ["Pago fraccionado (202, art. 40.2: 18 % de la base)"]


def test_un_año_sin_forma_despues_de_uno_de_sociedad_se_avisa(tmp_path, molde):
    """Los datos de cada año se guardan aparte. Un año sin nada escrito empieza como el anterior (`empezar`), pero si en 2027 ya hay algo
    escrito sin la forma (de una versión de antes, o quitada), se llevaba como el de un autónomo (con 130 y el resultado al capital del
    titular) sin decir nada."""
    from facturas.cuentas import preparar

    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2026, 30000)
    p = preparar(b, 2027, 1)
    assert p["datos"]["sociedad"] and not [x for _, x in p["avisos"] if "el negocio es una sociedad" in x]
    hoja = b.hoja(2027)
    b.guardar_hoja(2027, hoja | {"version": 1, "datos": {"epigrafe": hoja["datos"].get("epigrafe", "")}})
    graves = [x for gravedad, x in preparar(b, 2027, 1)["avisos"] if gravedad == "antes" and "es una sociedad" in x]
    assert len(graves) == 1 and "En «Datos del año» de 2026 el negocio es una sociedad y en los de 2027 no" in graves[0]
    assert "pon en los de 2027 la forma, el capital y la fecha de constitución" in graves[0]
    assert P.llevar(b, 2027)["avisos"][0] == graves[0]  # y en la contabilidad, lo primero
    # con la forma escrita ya no; y un año cuyo anterior no era de una sociedad, tampoco
    _sociedad(b, 2027, 1000)
    assert not [x for _, x in preparar(b, 2027, 1)["avisos"] if "el negocio es una sociedad" in x]
    assert not [x for x in P.llevar(b, 2027)["avisos"] if "es una sociedad" in x]
    assert not [x for _, x in preparar(b, 2026, 1)["avisos"] if "es una sociedad" in x]


def test_una_sociedad_con_prorrata_cuadra(tmp_path):
    """La regularización de la prorrata (639 o 634 contra la 472) mueve los gastos del diario sin ser un gasto apuntado: en un autónomo
    va en la casilla 02 del 130, y en una sociedad la comprobación no la contaba, no cuadraba y el tablero daba la alerta."""
    from medicion.casos import _modulo

    from facturas.revision import alertas

    _modulo("prorrata").crear(tmp_path / "p")
    b = Bandeja(tmp_path / "p")
    for año in (2025, 2026):
        hoja = b.hoja(año)
        b.guardar_hoja(año, hoja | {"version": hoja["version"] + 1, "datos": hoja["datos"] | {"forma": "sociedad", "capital": "3.000", "incn_anterior": "500.000"}})
    r = P.llevar(b, 2026)
    regularizacion = next(a for a in r["asientos"] if a["concepto"] == "Regularización de la prorrata del IVA")
    assert [(x["cuenta"], x["debe"], x["haber"]) for x in regularizacion["apuntes"]] == [("472", 218.4, 0), ("639", 0, 218.4)]
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    assert not [x for x in alertas(b, hoy=date(2027, 2, 1)) if "contabilidad" in str(x).lower() and "no cuadra" in str(x)]


def test_lo_que_entra_con_los_cuatro_trimestres_presentados_cuenta_en_el_200(tmp_path, molde):
    """Una factura del año aprobada con los cuatro trimestres ya presentados no fue en ningún 303, pero es gasto del año: está en el
    diario, baja la base del 200 y la comprobación de la sociedad sigue cuadrando."""
    from test_pantalla import BUENA, meter

    from facturas.cuentas import preparar, presentar

    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2026, 30000)
    antes = P.llevar(b, 2026)["impuesto"]["200"]
    presentar(b, 2026, 4)
    tarde = meter(b, "tarde", {**BUENA, "numero_factura": "T-9", "fecha": "2026-12-10"})
    b.decidir(tarde, "aprobada", {**BUENA, "numero_factura": "T-9", "fecha": "2026-12-10"})
    assert [(x["t"], x["gasto"]) for x in preparar(b, 2026, 4)["tardios"]] == [(5, 1000)]
    r = P.llevar(b, 2026)
    m = r["impuesto"]["200"]
    assert m["filas"][0] == ("Resultado contable antes del impuesto", round(antes["filas"][0][1] - 1000, 2))
    assert m["base"] == round(antes["base"] - 1000, 2)
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    assert "más lo que entró con los cuatro trimestres presentados" in next(c["que"] for c in r["comprobaciones"] if c["que"].startswith("Gastos"))


def test_a_la_sociedad_que_acaba_de_empezar_no_se_le_piden_pagos_a_cuenta(tmp_path):
    """Recién creada desde la puerta («Empecé el 02/11/2026»), lo primero que leía, y en rojo, era que debía el pago a cuenta de octubre, de antes de existir, y el de diciembre."""
    from facturas import pasos, resumen, revision

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Panadería de Fábula SL", "nif": "B00001099"}
    b.guardar_hoja(2026, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {"forma": "sociedad", "inicio": "2026-11-02"}})
    for hoy in (date(2026, 12, 1), date(2027, 1, 12), date(2027, 4, 2)):
        assert not [x for x in resumen.ver(b, hoy)["plazos"] if x["modelos"] == ["202"] and (x["aparte"] or x.get("falta"))]
        assert not [v for v in revision.vencidos(b, hoy) if "202" in v["texto"]] and not [x for x in pasos.ver(b, hoy)["pasos"] if "(202)" in x["titulo"]]
    # y si no se ha dicho qué día empezó, tampoco mientras no haya nada de antes: del 303 de esos meses tampoco se dice que haya vencido
    b.guardar_hoja(2026, {"version": 2, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {"forma": "sociedad"}})
    assert not revision.vencidos(b, date(2027, 1, 12))
    venta = {"fecha": "2026-05-10", "numero": "1", "hasta": "", "nif": "", "nombre": "Uno SL", "base": "100", "tipo": "21", "cuota": "", "retencion": ""}
    b.guardar_hoja(2026, {"version": 3, "ingresos": {"2": [venta]}, "otros": {}, "tratos": {}, "datos": {"forma": "sociedad"}})
    assert [v["aparte"] for v in revision.vencidos(b, date(2027, 1, 12)) if v["aparte"]] == [["202 2P"], ["202 3P"]]


def test_la_base_del_202_de_abril_es_la_de_octubre_y_diciembre_del_año_anterior(tmp_path, molde):
    """Art. 40.2 de la ley del impuesto: en abril aún no ha vencido el plazo del 200 del año anterior y vale el de hace dos, el mismo que en octubre y diciembre del
    año anterior. Si no se escribía, el pago de abril «salía a cero» sin decir nada, aunque la base estuviera escrita en ese año o saliera de un 200 hecho aquí."""
    from facturas.sociedades import bases_202

    assert bases_202(2027, {}, 500, 300) == {"1P": 300, "2P": 500, "3P": 500}
    assert bases_202(2027, {"base_202_1p": 0, "base_202": 40}, 500, 300) == {"1P": 0, "2P": 40, "3P": 40}  # lo escrito manda, también un cero
    assert bases_202(2027, {"constitucion": date(2020, 1, 1)}) == {"1P": None, "2P": None, "3P": None}
    assert bases_202(2027, {"constitucion": date(2026, 6, 1)}) == {"1P": 0, "2P": None, "3P": None}  # en 2025 no existía: no hubo 200
    assert bases_202(2027, {"constitucion": date(2027, 2, 1)}) == {"1P": 0, "2P": 0, "3P": 0}
    # la puerta solo pregunta qué día empezó: tampoco hubo cuota antes de ese día, aunque se constituyera el año anterior
    assert bases_202(2027, {"inicio": date(2027, 2, 1), "constitucion": date(2025, 1, 1)}) == {"1P": 0, "2P": 0, "3P": 0}

    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2026, 30000, base_202_1p="8000", base_202="10000")
    r = P.llevar(b, 2027)
    pagos = {x["periodo"]: (x["base"], x["pago"]) for x in r["impuesto"]["pagos_202"]}
    assert pagos["1P"] == (10000, 1800) and not any("pagos fraccionados" in a for a in r["avisos"])
    plazo = next(p for p in resumen(b, hoy=date(2027, 4, 5))["plazos"] if p["modelos"] == ["202"])
    assert plazo["importes"] == [("202", 1800)] and "falta" not in plazo
    # sin escribirla en ninguno de los dos, sale del 200 de hace dos años hecho aquí
    _sociedad(b, 2025, 20000, base_202_1p="0", base_202="0")
    _sociedad(b, 2026, 30000)
    m = P.llevar(b, 2025)["impuesto"]["200"]
    pagos = {x["periodo"]: x["base"] for x in P.llevar(b, 2027)["impuesto"]["pagos_202"]}
    assert pagos["1P"] == round(m["liquida"] - m["retenciones"], 2) > 0 and pagos["2P"] != pagos["1P"]


def test_un_202_cuya_base_no_se_sabe_no_sale_a_cero(tmp_path, molde):
    """Se dice que falta, en vez de «sale a cero»: en «Inicio», en la contabilidad, en la tesorería y, si vence, con lo vencido. Con un cero escrito ya no se pide."""
    from facturas import cuentas, para_decidir, tesoreria

    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2026, 30000)
    r = P.llevar(b, 2026)
    (aviso,) = [a for a in r["avisos"] if "pagos fraccionados" in a]
    assert "la del 202 de abril, del 200 de 2024 y la de los de octubre y diciembre, del 200 de 2025" in aviso
    assert [(x["pago"], x.get("falta")) for x in r["impuesto"]["pagos_202"]] == [(0, True)] * 3
    assert [x["fecha"] for x in r["impuesto"]["pagos_202"]] == ["2026-04-20", "2026-10-20", "2026-12-21"]  # el 20 de diciembre de 2026 es domingo: el día que dice «Inicio»

    def de_abril(hoy):
        return next(p for p in resumen(b, hoy=hoy)["plazos"] if p["modelos"] == ["202"])
    plazo = de_abril(date(2026, 4, 2))
    assert plazo["importes"] == [] and "falta su base, en «Datos del año»" in plazo["falta"] and plazo["aparte"] == {"202": "202 1P"}
    assert plazo["enlace"] == "/trimestre#2026/1/datos-base_202_1p"  # a la casilla donde se escribe
    assert {x["enlace"] for x in resumen(b, hoy=date(2026, 10, 1))["plazos"] if x["modelos"] == ["202"]} == {"/trimestre#2026/1/datos-base_202"}
    assert any("El 202 (1.er pago) de 2026" in a and "no se cuenta: falta su base" in a
               for a in tesoreria.prevision(b, date(2026, 4, 2), a_mano={"saldo": "9000", "fecha": "2026-04-01"})["avisos"])
    c = next(c for c in para_decidir.ver(b, date(2026, 5, 4))["cosas"] if c.get("vencido") and c["modelos"] == ["202"])
    assert "aquí no se sabe si había que pagarlo: falta su base" in c["titulo"] and "No se sabe cuánto era: falta su base" in c["explica"]
    cuentas.presentar_aparte(b, 2026, ["202 1P"])
    assert not [v for v in resumen(b, hoy=date(2026, 5, 4))["vencidos"] if v["aparte"] == ["202 1P"]]

    _sociedad(b, 2026, 30000, base_202_1p="0", base_202="0")  # no hubo cuota: no hay nada que pagar ni que decir
    b.otros_presentados = {}
    assert de_abril(date(2026, 4, 2))["importes"] == [("202", 0)] and de_abril(date(2026, 4, 2))["aparte"] == {}
    assert de_abril(date(2026, 4, 2))["enlace"] == "/contabilidad#2026/impuesto"
    assert not any("pagos fraccionados" in a for a in P.llevar(b, 2026)["avisos"])


def _ajuste(b, año, concepto, *apuntes, **mas):
    """Un asiento de ajuste escrito a mano: `apuntes`, (cuenta, debe, haber)."""
    hoja = b.hoja(año)
    fila = {"id": f"a{hoja['version']}", "fecha": f"{año}-12-31", "concepto": concepto, "apuntes": [{"cuenta": c, "debe": str(d or ""), "haber": str(h or "")} for c, d, h in apuntes]} | mas
    b.guardar_hoja(año, hoja | {"ajustes": [*(hoja.get("ajustes") or []), fila], "version": hoja["version"] + 1})


def test_el_200_presentado_que_cambia_se_dice(tmp_path, molde):
    """Solo se guardaba el día en que se marcaba: si luego cambiaba algo del año, «Inicio» daba por presentada la cifra nueva y nadie avisaba. Ahora se guarda lo que
    decía, como con el 190 o el 347, y se dice en «Inicio», en «Para decidir» y en la contabilidad de ese año y del siguiente."""
    from facturas import cuentas, para_decidir

    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2026, 30000, base_202_1p="0", base_202="0")
    era, julio = P.llevar(b, 2026)["impuesto"]["200"]["diferencial"], date(2027, 7, 10)
    cuentas.presentar_aparte(b, 2026, ["200"], hoy=julio)

    def en_inicio():
        v = resumen(b, hoy=julio)
        plazo = next(p for p in v["plazos"] if p["modelos"] == ["200"])
        return plazo["importes"], plazo["presentado"], plazo.get("cambia"), [c["dicho"] for c in v["pendiente"] if "ahora sale distinta" in c["dicho"]]
    assert en_inicio() == ([("200", era)], True, None, []) and not P.llevar(b, 2026)["impuesto"]["cambiados"]

    _ajuste(b, 2026, "Factura de la asesoría que faltaba", ("623", 5000, 0), ("410", 0, 5000))
    es = P.llevar(b, 2026)["impuesto"]["200"]["diferencial"]
    assert es == round(era - 950, 2)  # el 19 % de 5.000
    assert en_inicio() == ([("200", era)], True, es, ["1 declaración presentada que ahora sale distinta: 200 de 2026"])
    aviso = P.llevar(b, 2026)["avisos"][0]
    assert aviso.startswith("El 200 de 2026 consta como presentado con ") and "autoliquidación rectificativa" in aviso
    assert P.llevar(b, 2027)["avisos"][0].startswith("La apertura sale del cierre de 2026, que ha cambiado después de presentar su 200")
    (c,) = [c for c in para_decidir.ver(b, julio)["cosas"] if c["titulo"] == aviso]
    assert (c["gravedad"], c["enlace"], c["enlace_texto"]) == ("revisa", "/contabilidad#2026/impuesto", "Ir a corregirlo")
    pregunta = cuentas.antes_de_quitar_aparte(b, 2026, ["200"])  # quitarle la marca y volver a ponerla, sí: se pregunta
    assert "el 200 de 2026" in pregunta["textos"][0] and pregunta["textos"][0].endswith("déjala y corrígelo.") and pregunta["corregir"] == "/contabilidad#2026/impuesto"
    assert cuentas.antes_de_quitar_aparte(b, 2026, ["202 1P"]) is None
    cuentas.presentar_aparte(b, 2026, ["200"], hoy=julio)  # marcarlo otra vez no lo da por corregido
    assert P.llevar(b, 2026)["impuesto"]["cambiados"]

    cuentas.presentar_aparte(b, 2026, ["200"], hoy=date(2027, 9, 1), de_nuevo=True)  # corregido en la sede: lo presentado es lo de ahora
    marca = b.otros_presentados[2026]["200"]
    assert marca["dia"] == "2027-09-01" and marca["declarado"]["Resultado"] == es and marca["antes"][0]["declarado"]["Resultado"] == era
    assert en_inicio()[2:] == (None, []) and not P.llevar(b, 2026)["impuesto"]["cambiados"]


def test_el_202_presentado_es_lo_que_se_pago(tmp_path, molde):
    """Lo que se pagó en abril no cambia porque luego cambie la base: es lo que va en el diario y lo que resta el 200. Si ahora saldría más, se dice."""
    from facturas import cuentas

    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2026, 30000, base_202_1p="1000", base_202="0")
    cuentas.presentar_aparte(b, 2026, ["202 1P"], hoy=date(2026, 4, 15))
    for base, dice in (("2000", "saldrían 360,00 € a pagar. Algo se ha tocado después. Se paga la diferencia con otro 202"), ("500", "No hay que presentar nada: lo pagado de más se resta en el 200")):
        _sociedad(b, 2026, 30000, base_202_1p=base, base_202="0")
        r = P.llevar(b, 2026)
        assert r["impuesto"]["pagos_202"][0]["pago"] == r["impuesto"]["200"]["pagos"] == 180
        assert [(x["debe"], x["haber"]) for a in r["asientos"] if a["origen"] == "Modelo 202 1P" for x in a["apuntes"]] == [(180, 0), (0, 180)]
        assert r["avisos"][0].startswith("El 202 de 2026 (1.er pago) consta como presentado con 180,00 € a pagar") and dice in r["avisos"][0]
        # lo pagado de más no espera a nadie: no sale en «Inicio» ni en «Para decidir», que no habría forma de quitarlo de allí
        espera = [c["dicho"] for c in resumen(b, hoy=date(2026, 5, 10))["pendiente"] if "ahora sale distinta" in c["dicho"]]
        assert espera == (["1 declaración presentada que ahora sale distinta: 202 de 2026 (1.er pago)"] if base == "2000" else [])


def test_los_202_por_la_base_del_periodo_restan_lo_que_se_pago():
    """Art. 40.3: cada pago resta los anteriores, y lo que cuenta es lo que se pagó de verdad (100), no lo que saldría ahora (2.600): 9.500 − 100 = 9.400."""
    from facturas.sociedades import pagos_403

    micro = {"incn_anterior": 400000, "modalidad_202": "403"}
    acumulado = {"1P": (20000, 0), "2P": (70000, 0), "3P": (70000, 0)}
    assert [p for *_, p in pagos_403(2026, micro, acumulado)] == [2600, 6900, 0]
    assert [p for *_, p in pagos_403(2026, micro, acumulado, {"1P": 100})] == [2600, 9400, 0]


def test_lo_que_no_se_deduce_se_suma_en_el_200(tmp_path):
    """Una multa (art. 15.c de la ley del impuesto) es gasto en la contabilidad y no en el 200: bajaba la base y no había dónde decirlo. A mano, con el perfil de la
    carpintería (base 95.985,53): la multa de 3.000 € en un ajuste, el recargo de 200 € en «Gastos sin factura» y los 50 € que paga el banco dejan la base igual."""
    from medicion.casos import _modulo

    from facturas.cuentas import guardar, preparar
    from facturas.cuentas_anuales import preparar as cuentas
    from facturas.partidas_excel import excel

    _modulo("sociedad").crear(tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    antes = P.llevar(b, 2026)["impuesto"]["200"]
    _ajuste(b, 2026, "Multa de tráfico", ("678", 3000, 0), ("410", 0, 3000))
    assert P.llevar(b, 2026)["impuesto"]["200"]["base"] == round(antes["base"] - 3000, 2)  # sin decirlo, baja la base
    hoja = b.hoja(2026)
    hoja["ajustes"][0]["no_deduce"] = "si"
    recargo = {"fecha": "2026-11-20", "concepto": "G26", "nombre": "Recargo del 303", "importe": "200", "nif": "", "retencion": "", "no_deduce": "si"}
    b.guardar_hoja(2026, hoja)
    guardar(b, 2026, 4, hoja["version"], {"ingresos": hoja["ingresos"]["4"], "otros": [*hoja["otros"]["4"], recargo], "tratos": hoja["tratos"], "datos": hoja["datos"]})
    assert b.hoja(2026)["otros"]["4"][-1]["no_deduce"] == "si" and b.hoja(2026)["ajustes"][0]["no_deduce"] == "si"
    banco = Banco(b)
    banco.meter("e.csv", "Fecha;Concepto;Importe\n03/12/2026;SANCION AYUNTAMIENTO INVENTADO;-50,00\n".encode())
    banco.no_lleva(banco.ver()["movimientos"][0]["id"], "multa")
    r = P.llevar(b, 2026)
    m = r["impuesto"]["200"]
    assert (m["base"], m["integra"], m["antes"]) == (antes["base"], antes["integra"], round(antes["antes"] - 3250, 2))
    assert m["filas"][1] == ("Aumentos: gastos no deducibles", 3613) and r["impuesto"]["no_deducible"] == 3613 and m["disminuciones"] == []
    assert sorted(m["aumentos"]) == [["Cestas Imaginarias SL: lo que no es del negocio o no se deduce", 363], ["Multa de tráfico", 3000],
                                     ["Multa, sanción o recargo: SANCION AYUNTAMIENTO INVENTADO", 50], ["Recargo del 303", 200]]
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    assert "Multa de tráfico: 3.000,00 €" in dict(cuentas(b, 2026)["memoria"])["9. Situación fiscal"]
    import openpyxl

    hoja_excel = openpyxl.load_workbook(excel(tmp_path / "c.xlsx", r))["Sociedades"]
    assert ("      Multa de tráfico", None, 3000) in [f[:3] for f in hoja_excel.iter_rows(values_only=True)]
    assert ("Aumentos: gastos no deducibles", 3613, None, "00417") in [f[:4] for f in hoja_excel.iter_rows(values_only=True)]
    # en un autónomo no hay nada que marcar: lo que no se deduce no se apunta, y la multa del banco es suya
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"datos": {"epigrafe": "463"}})
    assert not any(x.get("no_deduce") for x in preparar(b, 2026, 4)["gastos"])
    assert {x["cuenta"]: x["debe"] for a in P.llevar(b, 2026)["asientos"] if "SANCION" in a["concepto"] for x in a["apuntes"]} == {"550": 50, "572": 0}


def test_la_casilla_de_cada_renglon():
    """El borrador del 200 y los pagos del 202 no decían en qué casilla va cada cosa. Las del Manual práctico de Sociedades 2025: 00550 = 00501 + (00417 − 00418);
    00552 = 00550 − 01032 − 00547; 01330 = 00552 + 01033 − 01034."""
    from facturas.sociedades import casillas_202

    def de(**d):
        m = modelo_200(2026, {"incn_anterior": 500_000} | d, 100_000, 3_000, 500, 1_800, incremento_fp=20_000, no_tributan=1_000)
        assert len(m["casillas"]) == len(m["filas"])
        return {c: n for c, (_, n) in zip(m["casillas"], m["filas"], strict=True) if c}, m
    c, m = de(capitalizacion="si", bases_negativas=10_000, donativos=100)
    assert (c["00501"], c["00417"], c["00418"], c["00550"]) == (100_000, 3_000, -1_000, 102_000) and c["00552"] == c["00550"] + c["01032"] + c["00547"] == m["base"]
    assert c["01032"] < 0 and c["00547"] == -10_000 and c["00562"] == m["integra"] and c["00565"] < 0 and c["00592"] == m["liquida"]
    assert c["00621"] == round(c["00592"] + c["01785 a 01799"] + c["00601, 00603 y 00605"], 2) == m["diferencial"] and "01330" not in c
    c, m = de(nivelacion="si")
    assert c["01330"] == m["base"] == round(c["00550"] + c["00547"] + c["01034"], 2) and c["01034"] < 0 and "00552" not in c
    assert modelo_200(2026, {"deducciones": 50, "bonificaciones": 20}, 10_000, 0, 0, 0)["casillas"].count("") == 2  # cada bonificación y cada deducción tiene la suya
    assert [casillas_202(2026, x) for x in ({"incn_anterior": 500_000}, {"incn_anterior": 7_000_000}, {"incn_anterior": 500_000, "modalidad_202": "403"})] == [("01", "03"), ("16", "34"), ("19", "34")]


def test_un_ingreso_que_no_tributa_se_resta_en_el_200(tmp_path, molde):
    """La marca vale también al revés: se recupera un deterioro que no se dedujo. Resultado 30.000 + 500; base 30.000."""
    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2026, 30000)
    base = P.llevar(b, 2026)["impuesto"]["200"]["base"]
    _ajuste(b, 2026, "Deterioro que revierte", ("490", 500, 0), ("794", 0, 500), no_deduce="si")
    m = P.llevar(b, 2026)["impuesto"]["200"]
    assert m["base"] == base and ("Disminuciones: ingresos que no tributan", -500) in m["filas"] and m["disminuciones"] == [["Deterioro que revierte", 500]]
