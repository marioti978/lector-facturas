from datetime import date

from facturas.bandeja import Bandeja
from facturas.ejemplo import crear as ejemplo
from facturas.resumen import habil, plazos, ver

from test_pantalla import b, meter, pedir  # noqa: F401


def test_plazos_y_fines_de_semana():
    assert habil(date(2027, 1, 30)) == date(2027, 2, 1) and habil(date(2026, 4, 20)) == date(2026, 4, 20)
    assert [(f.isoformat(), a, t, m[-1]) for f, a, t, m in plazos(date(2026, 12, 17), date(2027, 3, 3))] == [
        ("2027-02-01", 2026, 4, "130"), ("2027-02-01", 2026, 0, "390"), ("2027-02-01", 2026, 0, "180"), ("2027-03-01", 2026, 0, "347")]
    assert [x[0].isoformat() for x in plazos(date(2026, 3, 25), date(2026, 4, 30))] == ["2026-04-20"]


def test_lo_que_toca(tmp_path):
    ejemplo(tmp_path)
    r = ver(Bandeja(tmp_path), hoy=date(2026, 4, 2))
    (p,) = r["plazos"]
    assert (p["año"], p["t"], p["enlace"], p["presentado"]) == (2026, 1, "/trimestre#2026/1", False) and [m for m, _ in p["importes"]][:2] == ["303", "130"]
    assert {c["enlace"] for c in r["pendiente"]} == {"/"} and r["pendiente"][0]["n"] == 5


def test_el_347_sin_nadie_a_quien_declarar_no_se_pide(b):  # noqa: F811
    """«Inicio» lo pedía hasta marzo y «Año» decía que no hacía falta presentarlo: en «paso a paso» no se llegaba nunca a «Todo está al día»."""
    from facturas import pasos
    from facturas.cuentas import guardar_terceros, presentar
    from test_limites import apunta

    apunta(b, 2026, "ingresos", 11, base="100", tipo="21")

    def plazos_de(dia):
        return [(m, dict(p["importes"]).get(m)) for p in ver(b, hoy=dia)["plazos"] for m in p["modelos"]]
    assert ("347", 0) in plazos_de(date(2026, 12, 30))  # el año no ha acabado: todavía puede pasar alguien
    assert "347" not in dict(plazos_de(date(2027, 1, 2)))
    guardar_terceros(b, 0, {}, {"nombre": "Ficticio Gómez, Pedro"})
    presentar(b, 2026, 4, con_390=True)
    d = pasos.ver(b, date(2027, 1, 12))
    assert d["proximo"] is None and not [s for s in d["pasos"] if s["tipo"] == "preparar"] and d["luego"] == []
    apunta(b, 2026, "ingresos", 12, base="4000", tipo="21", nif="B12345674", nombre="Cliente Inventado SL")  # si luego aparece alguien, vuelve
    (p,) = [p for p in ver(b, hoy=date(2027, 1, 12))["plazos"] if p["modelos"] == ["347"]]
    assert p["importes"] == [("347", 1)] and p["enlace"] == "/anual#2026/m347" and p["faltan"] == ["347"]
    d = pasos.ver(b, date(2027, 1, 12))
    assert [(s["tipo"], s["titulo"]) for s in d["pasos"]][-2:] == [("datos", "Escribe los datos que faltan para lo del año 2026"), ("preparar", "Prepara lo del año 2026")]
    guardar_terceros(b, 1, {"B12345674": "17"}, {"nombre": "Ficticio Gómez, Pedro", "telefono": "600000000", "contacto": "Pedro"})
    assert not [s for s in pasos.ver(b, date(2027, 1, 12))["pasos"] if s["tipo"] == "datos"]


def test_un_trimestre_a_medias_no_tiene_nada_que_lo_impida_por_no_tener_ingresos(b):  # noqa: F811
    """En febrero, el trimestre que acababa de empezar salía ya con «una cosa impide presentarlo», en rojo."""
    from facturas.trimestre import AÑOS

    def antes(dia):
        return next(p["antes"] for p in ver(b, hoy=dia)["plazos"] if (p["año"], p["t"]) == (2027, 1))
    assert 2027 in AÑOS and antes(date(2027, 4, 1)) == antes(date(2027, 3, 31)) + 1


def test_servidor(b, pedir):  # noqa: F811
    meter(b, "uno")
    assert pedir("GET", "/resumen")[0] == 200 and pedir("GET", "/resumen.js")[0] == 200
    assert "plazos" in pedir("GET", "/api/resumen")[1]
