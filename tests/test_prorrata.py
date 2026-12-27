"""Prorrata del IVA: porcentaje, provisional y definitivo, especial, regularizaciones y lo que se lleva al 130, la contabilidad y el
fichero del 303. El año entero, calculado a mano, está en tests/casos/prorrata."""

import shutil
import sys

import pytest

from facturas import ficheros_aeat as F
from facturas import partidas
from facturas import prorrata as P
from facturas.bandeja import Bandeja
from facturas.cuentas import preparar
from medicion.casos import CASOS, _modulo

sys.path.insert(0, str(CASOS))


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("prorrata")
    _modulo("prorrata").crear(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    return Bandeja(shutil.copytree(molde, tmp_path / "prorrata"))


def _datos(b, año, **cambios):
    hoja = b.hoja(año)
    b.guardar_hoja(
        año, hoja | {"datos": hoja["datos"] | cambios, "version": hoja["version"] + 1}
    )


def test_porcentaje_redondeado_a_la_unidad_superior():
    assert (
        P.porcentaje(3, 1) == 34
        and P.porcentaje(50000, 20000) == 40
        and P.porcentaje(0, 0) is None
    )
    assert P.porcentaje(100, 100) == 100 and P.porcentaje(100, 0) == 0
    assert (
        P.porcentaje(30000.1, 10000.03) == 34
    )  # 33,3334… sube a 34, sin errores de coma flotante


def test_operaciones_de_cada_clase():
    ventas = [
        {"base": 100, "tipo": 21, "cuota": 21},
        {"base": 50, "tipo": 0, "cuota": 0},  # escrita al 0 %: exenta sin derecho
        {"base": 40, "tipo": 0, "cuota": 0, "causa": "E1"},
        {"base": 30, "tipo": 0, "cuota": 0, "causa": "E5"},
        {"base": 20, "tipo": 0, "cuota": 0, "causa": "N2"},
        {"base": 999, "tipo": 0, "cuota": 0, "causa": "N1"},
    ]
    assert P.operaciones(ventas) == (240, 150)


def test_prorratas_anteriores():
    assert (
        P.leer_anteriores("2024: 80; 2025=75 %") == {2024: 80, 2025: 75}
        and P.leer_anteriores("") == {}
    )
    with pytest.raises(ValueError):
        P.leer_anteriores("2025: 120")


def test_130_y_contabilidad(b):
    p = preparar(b, 2026, 4)
    irpf = p["modelos"][3][1]
    # luz 4 × 337,80 + productos 2.252 + material 1.126 + autónomo 3.600 + amortización 675,60 − regularizaciones 218,40
    assert round(irpf["02"] - irpf["dificil"], 2) == 8786.40
    r = partidas.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), [
        c for c in r["comprobaciones"] if not c["cuadra"]
    ]
    reg = next(
        a
        for a in r["asientos"]
        if a["concepto"] == "Regularización de la prorrata del IVA"
    )
    assert {(x["cuenta"], x["debe"], x["haber"]) for x in reg["apuntes"]} == {
        ("472", 218.4, 0),
        ("639", 0, 218.4),
    }


def test_especial(b):
    _datos(b, 2026, prorrata="especial")
    iva = preparar(b, 2026, 4)["modelos"]
    # productos de estética enteros (420), material de fisioterapia nada, luz al 40 % y regularizada al 60 %
    assert iva[1][0]["29"] == round(25.20 + 420, 2) and iva[2][0]["29"] == 25.20
    assert iva[3][0]["44"] == round(4 * (37.80 - 25.20), 2)


def test_especial_obligatoria(b):
    hoja = b.hoja(2026)
    tratos = hoja["tratos"] | {
        "A00011015": hoja["tratos"]["A00011015"] | {"uso": "exento"}
    }  # la luz, solo para la fisioterapia
    b.guardar_hoja(2026, hoja | {"tratos": tratos, "version": hoja["version"] + 1})
    avisos = " | ".join(x for _, x in preparar(b, 2026, 4)["avisos"])
    assert "hace obligatoria la especial" in avisos


def _equipo(b, **mas):
    """El equipo de 2025 (1.050 € de IVA; prorrata del 40 % en 2025 y del 60 % en 2026), enlazado a su factura como hace la pantalla."""
    ident = next(f["id"] for f in b.todas() if f["datos"]["numero_factura"] == "EQ-2025-31")
    bienes = b.bienes
    bienes["lista"][0] |= {"factura": ident, **mas}
    b.bienes = bienes


def test_bien_de_inversion_que_ya_no_se_regulariza_por_el_porcentaje(b):
    """La casilla 43 no lleva el bien vendido dentro del plazo (su entrega se regulariza de una vez, art. 110: se avisa) ni, comprado
    con la prorrata especial, el de un solo uso: de ese se dedujo todo o nada, no el porcentaje. Antes se regularizaban los dos como si
    siguieran y fueran de uso común (el bien leído lleva la baja en «hasta», y se miraba «baja»)."""
    def casilla_43():
        p = preparar(b, 2026, 4)
        return p["prorrata"]["43"], [x for g, x in p["avisos"] if g == "antes" and "EQ-2025-31" in x]

    assert casilla_43() == (42, [])  # 1.050 × (60 − 40) % / 5
    _equipo(b, baja="2026-06-30")
    importe, avisos = casilla_43()
    assert importe == 0 and len(avisos) == 1 and "art. 110" in avisos[0]
    assert preparar(b, 2026, 4)["modelos"][3][0].get("43", 0) == 0
    _equipo(b, baja="2025-12-30")  # vendido el año anterior: ya no hay nada que regularizar, ni que avisar
    assert casilla_43() == (0, [])
    _equipo(b, baja="")
    assert casilla_43() == (42, [])
    # prorrata especial el año de la compra y el equipo para un solo uso
    for uso, deducido in (("derecho", 1050), ("exento", 0)):
        hoja = b.hoja(2025)
        b.guardar_hoja(2025, hoja | {"datos": hoja["datos"] | {"prorrata": "especial"}, "version": hoja["version"] + 1,
                                     "tratos": hoja["tratos"] | {"B00011023": hoja["tratos"]["B00011023"] | {"uso": uso}}})
        assert preparar(b, 2025, 1)["modelos"][0][0].get("31", 0) == deducido
        _datos(b, 2026, prorrata="especial")
        assert casilla_43() == (0, [])
        _datos(b, 2026, prorrata="general")  # cambia de prorrata: no se calcula; se dice que se mire a mano
        importe, avisos = casilla_43()
        assert importe == 0 and len(avisos) == 1 and "arts. 107 a 109" in avisos[0] and ("todo" if uso == "derecho" else "nada") in avisos[0]


def test_provisional_sin_saber(b, tmp_path):
    _datos(b, 2025, prorrata="general", prorrata_provisional="")
    p = preparar(b, 2025, 1)
    assert (
        p["prorrata"]["provisional"] is None and p["modelos"][0][0]["31"] == 1050
    )  # ante la duda, se deduce todo y se avisa
    assert any(
        g == "antes" and "falta el porcentaje provisional" in x for g, x in p["avisos"]
    )


def test_sin_prorrata_avisa(b):
    _datos(b, 2026, prorrata="")
    avisos = " | ".join(x for _, x in preparar(b, 2026, 1)["avisos"])
    assert "toca la prorrata" in avisos and "se deduciría el 60 %" in avisos


def test_sin_prorrata_no_dice_un_porcentaje_que_no_hay(tmp_path):
    """Con más devuelto que vendido no hay porcentaje: el aviso decía «se deduciría el None %»."""
    from test_trimestre import crudo, factura

    from facturas.cuentas import guardar

    def venta(numero, base, tipo):
        return {"fecha": "2026-01-05", "numero": numero, "base": base, "tipo": tipo} | dict.fromkeys(("hasta", "nif", "nombre", "cuota", "retencion"), "")

    b = Bandeja(tmp_path)
    i, d = "f1", factura("f1", "2026-01-10", [(21, 100)])["datos"]
    (tmp_path / "f1.pdf").write_bytes(b"%PDF")
    b.guardar(i, tmp_path / "f1.pdf", "", {"leido": d, "visto": True, "coste": 0})
    b.decidir(i, "aprobada", d)
    guardar(b, 2026, 1, 0, crudo([venta("1", "100", "0"), venta("2", "-500", "21")]))
    aviso = next(x for _, x in preparar(b, 2026, 1)["avisos"] if "toca la prorrata" in x)
    assert "None" not in aviso and "se deduciría" not in aviso and "(arts. 102 a 106 de la Ley del IVA). Se elige" in aviso


def test_fichero_303_marca_la_opcion(b):
    d = F.diseño("303", 2026)
    iva = preparar(b, 2026, 4)["modelos"][3][0]
    paginas = F.m303(
        d,
        2026,
        4,
        "00000011B",
        "FISIOTERAPEUTA INVENTADA",
        iva,
        {},
        prorrata_cambio="optar",
    )
    assert (
        paginas[0][114] == "1" and paginas[0][115] == "2"
    )  # posiciones 115 (opción) y 116 (revocación)
    assert (
        paginas[0][967:984] == "00000000000004200"
        and paginas[0][984:1001] == "00000000000017640"
    )  # casillas 43 y 44
    otro = F.m303(
        d,
        2026,
        3,
        "00000011B",
        "FISIOTERAPEUTA INVENTADA",
        preparar(b, 2026, 3)["modelos"][2][0],
        {},
        prorrata_cambio="optar",
    )
    assert otro[0][114] == "2"  # solo en el último periodo
