"""Los plazos en un fichero de calendario (`calendario`): los mismos días que «Inicio», sin importes, y con lo que pide el formato (RFC 5545)."""

import re
from datetime import date

import pytest

from facturas import calendario, cuentas, pasos, resumen
from facturas.bandeja import Bandeja
from facturas.comprobar import fecha_escrita

HOY = date(2026, 12, 23)


def venta(fecha, base, tipo="21", retencion=""):
    return {"fecha": fecha, "numero": "V" + fecha, "hasta": "", "nif": "", "nombre": "Cliente", "base": str(base), "tipo": tipo, "cuota": "", "retencion": retencion}


def escribe(b, año, t, ingresos, otros=(), **datos):
    h = b.hoja(año)
    cuentas.guardar(b, año, t, h.get("version", 0), {"ingresos": ingresos, "otros": list(otros), "tratos": h.get("tratos") or {}, "datos": h["datos"] | datos})


def leer(crudo):
    """{identificador: {campo: valor}} de un .ics, y de paso lo que obliga el formato."""
    assert crudo.endswith(b"\r\n") and all(len(x) <= 75 for x in crudo.split(b"\r\n")) and b"\n" not in crudo.replace(b"\r\n", b"")
    lineas = crudo.decode().replace("\r\n ", "").split("\r\n")
    assert lineas[0] == "BEGIN:VCALENDAR" and lineas[-2:] == ["END:VCALENDAR", ""]
    sale, dentro, ese = {}, [], {}
    for x in lineas[1:-2]:
        campo, _, valor = x.partition(":")
        if campo == "BEGIN":
            dentro.append(valor)
            ese = {} if valor == "VEVENT" else ese
        elif campo == "END":
            assert dentro.pop() == valor
            if valor == "VEVENT":
                assert ese["UID"] not in sale
                sale[ese["UID"]] = ese
        elif dentro == ["VEVENT"]:
            ese[campo.split(";")[0]] = re.sub(r"\\(.)", lambda m: "\n" if m[1] == "n" else m[1], valor)
        elif dentro:
            ese.setdefault("avisos", []).append(valor) if campo == "TRIGGER" else None
    assert not dentro
    return sale


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path / "b")
    b.negocio = {"nombre": "Bar «El Ñu», S.L.; y otros", "nif": "00000001R"}
    escribe(b, 2026, 4, [venta("2026-11-10", 1234.56)], [{"fecha": "2026-11-30", "concepto": "G04", "importe": "1500", "retencion": "150", "nif": "00000023T", "nombre": "Rosa"}],
            epigrafe="673.2")
    return b


def test_los_mismos_dias_que_en_inicio(b):
    crudo = calendario.fichero(b, HOY)
    hay = leer(crudo)
    dia = lambda x: f"{x['DTSTART'][:4]}-{x['DTSTART'][4:6]}-{x['DTSTART'][6:]}"  # noqa: E731
    de_aqui = {(dia(x), x["SUMMARY"]) for x in hay.values()}
    for titulo, cuando in (("Retenciones del 4.º trimestre de 2026", "2027-01-20"), ("Impuestos del 4.º trimestre de 2026", "2027-02-01"), ("Modelo 190 de 2026", "2027-02-01"),
                           ("Modelo 347 de 2026", "2027-03-01"), ("Impuestos del 1.º trimestre de 2027", "2027-04-20"), ("Impuestos del 3.º trimestre de 2027", "2027-10-20")):
        assert (cuando, f"{titulo}: último día") in de_aqui, titulo
    # los de los próximos dos meses y medio, los de «Inicio»
    assert {x["fecha"] for x in resumen.ver(b, HOY)["plazos"]} == {d for d, _ in de_aqui if d <= "2027-03-08"}
    x = next(x for x in hay.values() if x["SUMMARY"].startswith("Impuestos del 1.º trimestre de 2027"))
    assert "Se presenta: IVA del trimestre (303) e IRPF a cuenta (130)." in x["DESCRIPTION"] and "domiciliarlo, hazlo hasta el 15/04/2027" in x["DESCRIPTION"]
    assert x["DTEND"] == "20270421" and x["avisos"] == ["-P6DT15H", "-PT15H"]
    # ni importes ni el NIF: un calendario suele estar en la nube
    texto = crudo.decode().replace("\r\n ", "").replace("más de 3.005\\,06 €", "")  # el límite del 347 es de todos
    assert "€" not in texto and "00000001R" not in texto and "00000023T" not in texto and "Bar «El Ñu»\\, S.L.\\; y otros" in texto


def test_lo_presentado_no_sale_y_lo_demas_sigue_siendo_el_mismo(b):
    antes = leer(calendario.fichero(b, HOY))
    cuentas.presentar_aparte(b, 2026, ["111 4T"], hoy=HOY)
    cuentas.presentar(b, 2026, 4)
    luego = leer(calendario.fichero(b, date(2027, 1, 2)))  # acabado el año sin que nadie pase de 3.005,06 €, el 347 tampoco hay que presentarlo
    assert {x["SUMMARY"] for k, x in antes.items() if k not in luego} == {"Retenciones del 4.º trimestre de 2026: último día", "Impuestos del 4.º trimestre de 2026: último día",
                                                                          "Modelo 347 de 2026: último día"}
    assert all(luego[k]["DTSTART"] == x["DTSTART"] for k, x in antes.items() if k in luego)


def test_cada_uno_con_lo_suyo(tmp_path):
    def titulos(nombre, **datos):
        b = Bandeja(tmp_path / nombre)
        b.negocio = {"nombre": nombre, "nif": "B00000018" if datos.get("forma") == "sociedad" else "00000001R"}
        escribe(b, 2026, 4, [venta("2026-11-10", 1000)], **datos)
        return [(x["fecha"], x["titulo"]) for x in calendario.plazos(b, HOY)], calendario.plazos(b, HOY)

    # el SII, un 303 cada mes; el de diciembre y el del 4.º trimestre no se repiten
    suyos, _ = titulos("con el SII", sii="1", epigrafe="673.2")
    meses = [t for _, t in suyos if t.startswith("Modelo 303 de")]
    assert len(meses) == 12 and meses[0] == "Modelo 303 de noviembre de 2026: último día" and (date(2027, 3, 1), "Modelo 303 de enero de 2027: último día") in suyos
    # una sociedad: el 200 y los tres 202, sin 130
    suyos, todo = titulos("sociedad", forma="sociedad", capital="3000")
    assert [t for _, t in suyos if "Sociedades" in t] == [f"{x}: último día" for x in (
        "1.er pago a cuenta del Impuesto sobre Sociedades de 2027", "Impuesto sobre Sociedades de 2026", "2.º pago a cuenta del Impuesto sobre Sociedades de 2027",
        "3.er pago a cuenta del Impuesto sobre Sociedades de 2027")]
    assert not any("(130)" in y for x in todo for y in x["detalle"])
    # el IVA una vez al año: del 1T al 3T, el cobro de Hacienda va con el 130
    b = Bandeja(tmp_path / "anual")
    b.negocio = {"nombre": "Anual", "nif": "00000001R"}
    escribe(b, 2027, 1, [venta("2027-02-10", 1000)], epigrafe="501.1", regimen_iva="anual", cuota_referencia="400")
    x = next(x for x in calendario.plazos(b, date(2027, 4, 1)) if x["clave"] == "2027-1T")
    assert x["detalle"][0] == "Se presenta: IRPF a cuenta (130)." and "Pago a cuenta del IVA: ese día lo cobra Hacienda en tu cuenta, sin que presentes nada." in x["detalle"]
    escribe(b, 2027, 1, [venta("2027-02-10", 1000)], actividad="A05", epigrafe="", pagos_130="retencion")
    x = next(x for x in calendario.plazos(b, date(2027, 4, 1)) if x["clave"] == "2027-1T")
    assert x["titulo"] == "Hacienda cobra en tu cuenta lo del 1.º trimestre de 2027" and len(x["detalle"]) == 1


def test_los_plazos_de_una_sociedad_con_sus_cuentas(tmp_path):
    """Formular, legalizar, aprobar y depositar no salían con su día en ningún sitio, y con el depósito hecho nada decía cuándo acababa el plazo."""
    def suyos(b, hoy=HOY):
        return [(x["fecha"], x["titulo"]) for x in calendario.plazos(b, hoy) if x["detalle"][0].startswith("No es de Hacienda")]

    def en_inicio(b, hoy):
        return [(x["fecha"], x["que"], x["año"], x["enlace"]) for x in resumen.ver(b, hoy)["mercantiles"]]
    b = Bandeja(tmp_path / "sl")
    b.negocio = {"nombre": "Inventada SL", "nif": "B00000018"}
    escribe(b, 2026, 4, [venta("2026-11-10", 1000)], forma="sociedad", capital="3000", constitucion="2020-01-15")
    assert suyos(b) == [(date(2027, 3, 31), "Formular las cuentas de 2026: último día"), (date(2027, 4, 30), "Legalizar los libros de 2026: último día"),
                        (date(2027, 6, 30), "Aprobar las cuentas de 2026: último día"), (date(2027, 7, 30), "Depositar las cuentas de 2026: último día")]
    todos = [x["fecha"] for x in calendario.plazos(b, HOY)]
    assert todos == sorted(todos) and len({x["clave"] for x in calendario.plazos(b, HOY)}) == len(todos)
    assert en_inicio(b, date(2027, 3, 20)) == [("2027-03-31", "Formular las cuentas", 2026, "/contabilidad#2026/cuentas-anuales"),
                                               ("2027-04-30", "Legalizar los libros", 2026, "/ayuda#los-libros-de-la-sociedad")]
    # en «paso a paso» no hay «Contabilidad», pero el plazo es el mismo
    assert "Hasta el 31 de marzo: formular las cuentas de 2026, que no es de Hacienda: pregúntalo en tu gestoría." in pasos.ver(b, date(2027, 3, 20))["luego"]
    # aprobadas ya, un mes desde ese día para depositarlas (art. 279 de la Ley de Sociedades de Capital)
    b.guardar_hoja(2026, b.hoja(2026) | {"deposito": {"junta_fecha": "2027-06-15"}})
    assert en_inicio(b, date(2027, 6, 20)) == [("2027-07-15", "Depositar las cuentas", 2026, "/contabilidad#2026/deposito")]
    # ni en la que aún no existía ese año, ni en quien no es una sociedad
    escribe(b, 2026, 4, [], constitucion="2027-01-10")
    assert suyos(b) == []
    escribe(b, 2026, 4, [], forma="", constitucion="")
    assert suyos(b) == [] and en_inicio(b, date(2027, 3, 20)) == []


def test_en_la_pantalla(b):
    import threading
    import urllib.request

    from facturas.pantalla import servidor

    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{s.server_port}/api/plazos.ics") as r:
            assert r.headers["Content-Type"] == "text/calendar; charset=utf-8" and leer(r.read())
    finally:
        s.shutdown()
        s.server_close()
    assert fecha_escrita(HOY.isoformat()) == "23/12/2026"
