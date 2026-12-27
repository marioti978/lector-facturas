"""Honorarios del despacho: la cuota de cada cliente, lo que toca facturar cada periodo, emitirlo desde la carpeta del despacho (con
VERI*FACTU) y lo que falta por cobrar en el tablero."""

from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import pytest

from facturas.bandeja import Bandeja
from facturas.despacho import Despacho
from facturas.emitir import Emision
from facturas.honorarios import Honorarios, NoSe
from ventanas import ventanas

HOY = date(2026, 3, 10)


@pytest.fixture
def h(tmp_path, monkeypatch):
    fichero = tmp_path / "conf" / "despacho.json"
    monkeypatch.setenv("FACTURAS_DESPACHO", str(fichero))
    d = Despacho(fichero)
    for clave, nombre, nif in (
        ("bar", "Bar Inventado SL", "B00000018"),
        ("abogada", "Abogada Inventada", "00000003A"),
    ):
        b = Bandeja(tmp_path / clave)
        b.negocio = {"nombre": nombre, "nif": nif}
        d.alta(clave, tmp_path / clave)
    Emision(Bandeja(tmp_path / "bar")).ajustes = {
        "direccion": "Calle del Bar 1, 17001 Girona"
    }  # el bar emite: su domicilio ya está
    propia = Bandeja(tmp_path / "despacho")
    propia.negocio = {"nombre": "Gestor Inventado", "nif": "00000004G"}
    Emision(propia).ajustes = {"direccion": "Calle del Despacho 2, 17001 Girona"}
    h = Honorarios(d)
    h.poner_propia(tmp_path / "despacho")
    return h


def test_por_facturar_y_emitir(h):
    h.poner("bar", {"importe": "150", "desde": "2026-01", "retencion": "15"})
    h.poner("abogada", {"importe": "300", "periodo": "trimestral", "desde": "2026-01"})
    p = h.por_facturar(HOY)
    assert [(x["clave"], x["periodo"]) for x in p] == [
        ("abogada", "2026-1T"),
        ("bar", "2026-01"),
        ("bar", "2026-02"),
        ("bar", "2026-03"),
    ]
    bar = {x["periodo"]: x for x in p if x["clave"] == "bar"}
    assert (bar["2026-01"]["total"], bar["2026-01"]["a_pagar"]) == (181.5, 159)
    assert (
        bar["2026-01"]["datos"]["fecha_operacion"] == "2026-01-31"
        and "fecha_operacion" not in bar["2026-03"]["datos"]
    )
    assert p[0]["falta"] == [
        "el domicilio del cliente"
    ]  # la abogada no emite: hay que escribirlo
    hecho = h.emitir([(x["clave"], x["periodo"]) for x in p], HOY, quien="ana")
    assert [r for *_, r in hecho] == [
        "falta el domicilio del cliente",
        "F2026-00001",
        "F2026-00002",
        "F2026-00003",
    ]
    f = Emision(h.propia()).factura("F2026-00001")
    assert f["destinatario"]["nif"] == "B00000018" and f["retencion"] == {
        "tipo": 15,
        "importe": 22.5,
    }
    assert f["lineas"][0]["concepto"] == "Honorarios de asesoría, enero de 2026"
    assert [(x["clave"], x["periodo"]) for x in h.por_facturar(HOY)] == [
        ("abogada", "2026-1T")
    ]  # lo emitido no vuelve a salir
    h.poner(
        "abogada",
        {
            "importe": "300",
            "periodo": "trimestral",
            "desde": "2026-01",
            "direccion": "Calle Inventada 3, 17002 Girona",
        },
    )
    assert h.emitir([("abogada", "2026-1T")], HOY) == [
        ("abogada", "2026-1T", "F2026-00004")
    ]
    assert "honorarios-emitir" in h.d.registro.read_text()


def test_cobros_y_tablero(h):
    h.poner("bar", {"importe": "150", "desde": "2026-01"})
    hecho = h.emitir([("bar", "2026-01"), ("bar", "2026-02"), ("bar", "2026-02")], date(2026, 2, 1))
    assert "no está por facturar" in hecho[2][2]  # repetido en la misma petición: una sola factura
    assert h.sin_cobrar(date(2026, 3, 10)) == {
        "bar": {"n": 2, "importe": 363, "vencidas": 2, "vencido": 363}
    }  # emitidas el 1-feb: 37 días
    h.cobrar("F2026-00001", "2026-02-05")
    assert h.sin_cobrar(date(2026, 3, 10))["bar"]["n"] == 1
    fila = next(f for f in h.d.tablero(hoy=date(2026, 3, 10)) if f["clave"] == "bar")
    assert fila["honorarios"] == {"n": 1, "importe": 181.5, "vencidas": 1, "vencido": 181.5}
    h.cobrar("F2026-00001", "")
    assert h.sin_cobrar(date(2026, 3, 10))["bar"]["n"] == 2
    with pytest.raises(NoSe):
        h.cobrar("F2099-00001", "2026-02-05")


def test_lo_que_no_vale(h, tmp_path):
    for malo, texto in (
        ({"importe": "0", "desde": "2026-01"}, "mayor que cero"),
        ({"importe": "10"}, "desde qué mes"),
        ({"importe": "10", "desde": "2026-01", "periodo": "semanal"}, "mensuales"),
        ({"importe": "10", "desde": "2026-01", "iva": "7"}, "21"),
    ):
        with pytest.raises(NoSe, match=texto):
            h.poner("bar", malo)
    with pytest.raises(KeyError):
        h.poner("nadie", {"importe": "10", "desde": "2026-01"})
    with pytest.raises(NoSe, match="de un cliente"):
        h.poner_propia(tmp_path / "bar")
    h.poner("bar", {"importe": "150", "desde": "2026-01", "baja": "2026-02"})
    assert [x["periodo"] for x in h.por_facturar(HOY)] == [
        "2026-01",
        "2026-02",
    ]  # dado de baja desde marzo


def test_pantalla_de_la_carpeta_del_despacho(h, tmp_path):
    import json
    import threading
    import urllib.request

    from facturas.pantalla import servidor

    h.poner("bar", {"importe": "150", "desde": "2026-01"})
    s = servidor(h.propia(), 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{s.server_address[1]}"

    def pedir(ruta, cuerpo=None):
        r = urllib.request.Request(
            base + ruta,
            data=cuerpo and json.dumps(cuerpo).encode(),
            headers={"X-Facturas": "1"},
        )
        try:
            with urllib.request.urlopen(r) as x:
                return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        assert pedir("/api/perfil")[1]["honorarios"] is True
        codigo, v = pedir("/api/honorarios")
        assert codigo == 200 and v["por_facturar"][0]["clave"] == "bar"
        codigo, v = pedir(
            "/api/honorarios/cobrar", {"numserie": "F2026-00009", "fecha": "2026-01-01"}
        )
        assert codigo == 409
    finally:
        s.shutdown()
    otra = servidor(
        Bandeja(tmp_path / "bar"), 0
    )  # la carpeta de un cliente no tiene honorarios
    threading.Thread(target=otra.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{otra.server_address[1]}"
    try:
        assert (
            pedir("/api/perfil")[1]["honorarios"] is False
            and pedir("/api/honorarios")[0] == 404
        )
    finally:
        otra.shutdown()


def test_anulada_la_factura_el_periodo_vuelve_a_salir(h):
    """Una factura de honorarios anulada es que no debió emitirse: su periodo vuelve a estar por facturar (antes no volvía a salir nunca)."""
    h.poner("bar", {"importe": "150", "desde": "2026-01"})
    h.emitir([("bar", "2026-01")], date(2026, 2, 1))
    e = Emision(h.propia())
    assert e.factura("F2026-00001")["origen"] == {"honorarios": "bar", "periodo": "2026-01"}
    e.anular("F2026-00001")
    assert [x["periodo"] for x in h.por_facturar(date(2026, 2, 1))] == ["2026-01", "2026-02"]
    assert h.emitir([("bar", "2026-01")], date(2026, 2, 1)) == [("bar", "2026-01", "F2026-00002")]
    assert [x["numserie"] for x in h.emitidas(date(2026, 2, 1))] == ["F2026-00002"]


def test_dos_peticiones_a_la_vez_no_emiten_dos_facturas(h, monkeypatch):
    """Dos pantallas (o la pantalla y la orden) piden emitir el mismo periodo y las dos lo han visto «por facturar»: sale una sola
    factura. Y si lo apuntado en el despacho se pierde (dos que guardan a la vez), la factura sigue diciendo de quién y de cuándo es."""
    h.poner("bar", {"importe": "150", "desde": "2026-01"})
    antes = h.por_facturar(date(2026, 1, 20))
    with monkeypatch.context() as m:
        m.setattr(Honorarios, "por_facturar", lambda self, hoy=None: antes)  # las dos leyeron lo mismo antes de que ninguna emitiese
        uno = h.emitir([("bar", "2026-01")], date(2026, 1, 20))
        otro = Honorarios(h.d).emitir([("bar", "2026-01")], date(2026, 1, 20))
    assert uno[0][2] == "F2026-00001" and "ya está facturado en la F2026-00001" in otro[0][2]
    assert len(Emision(h.propia()).todas()) == 1
    todo = h._todo()
    todo["emitidas"] = {}
    h._guardar(todo)
    assert h.por_facturar(date(2026, 1, 20)) == [] and [x["numserie"] for x in h.emitidas(date(2026, 1, 20))] == ["F2026-00001"]
    h.cobrar("F2026-00001", "2026-01-25")


def test_la_rectificativa_rebaja_lo_que_queda_por_cobrar(h):
    """Con una rectificativa, lo que se cobra, se remesa y sale como sin cobrar es lo que queda; rectificada entera, nada."""
    h.poner("bar", {"importe": "150", "desde": "2026-01", "iban": "ES91 2100 0418 4502 0005 1332", "mandato": "BAR-2026-01",
                    "mandato_fecha": "2026-01-10"})
    h.emitir([("bar", "2026-01"), ("bar", "2026-02")], date(2026, 2, 1))
    e = Emision(h.propia())
    e.rectificar("F2026-00001", [{"concepto": "Descuento", "precio": -50, "tipo": 21}], hoy=date(2026, 2, 1))
    e.rectificar("F2026-00002", [{"concepto": "No se prestó", "precio": -150, "tipo": 21}], hoy=date(2026, 2, 1))
    assert {x["numserie"]: (x["a_pagar"], x["rectificativas"]) for x in h.emitidas(date(2026, 2, 1))} == {
        "F2026-00001": (121, ["R2026-00001"]), "F2026-00002": (0, ["R2026-00002"])}
    assert [(x["numserie"], x["importe"]) for x in h.por_remesar(date(2026, 2, 1))] == [("F2026-00001", 121)]
    assert h.sin_cobrar(date(2026, 3, 10)) == {"bar": {"n": 1, "importe": 121, "vencidas": 1, "vencido": 121}}


def test_cambiar_cada_cuanto_no_factura_dos_veces_los_mismos_meses(h):
    """De mensual a trimestral con enero y febrero ya facturados: el primer trimestre no sale entero (los cobraría otra vez)."""
    h.poner("bar", {"importe": "150", "desde": "2026-01"})
    h.emitir([("bar", "2026-01"), ("bar", "2026-02")], date(2026, 2, 10))
    h.poner("bar", {"importe": "450", "periodo": "trimestral", "desde": "2026-01"})
    (x,) = h.por_facturar(HOY)
    assert x["periodo"] == "2026-1T" and x["falta"] == ["cambiar «Desde»: parte de este periodo ya está facturada (enero de 2026, febrero de 2026)"]
    assert h.emitir([("bar", "2026-1T")], HOY)[0][2].startswith("falta cambiar «Desde»") and len(Emision(h.propia()).todas()) == 2
    h.poner("bar", {"importe": "450", "periodo": "trimestral", "desde": "2026-04"})
    assert h.por_facturar(HOY) == [] and [(x["periodo"], x["falta"]) for x in h.por_facturar(date(2026, 4, 2))] == [("2026-2T", [])]


def test_en_produccion_los_honorarios_tambien_piden_el_certificado(h, monkeypatch):
    """En producción cada registro sale a la AEAT al emitir: desde «Honorarios», como desde «Emitir», sin el certificado desbloqueado
    no se emite, y con él sale en el momento."""
    import json
    import threading
    import urllib.request

    from facturas import declaracion
    from facturas.emitir import Enviador
    from facturas.pantalla import servidor

    monkeypatch.setattr(declaracion, "suscrita", lambda p=None: {"fecha": "19/12/2026", "lugar": "Ninguna"})
    b = h.propia()
    Emision(b).ajustes = {"entorno": "produccion", "certificado": "cert.pem", "clave": "clave.pem"}
    h.poner("bar", {"importe": "150", "desde": "2026-01"})
    enviados = []

    def mandar(contenido, *a, **k):
        enviados.append(contenido)
        numero = contenido.split(b"NumSerieFactura>")[1].split(b"<")[0].decode()
        return ("<Envelope><Body><RespuestaRegFactuSistemaFacturacion><TiempoEsperaEnvio>60</TiempoEsperaEnvio><EstadoEnvio>Correcto</EstadoEnvio>"
                f"<RespuestaLinea><IDFactura><NumSerieFactura>{numero}</NumSerieFactura></IDFactura><Operacion><TipoOperacion>Alta</TipoOperacion>"
                "</Operacion><EstadoRegistro>Correcto</EstadoRegistro></RespuestaLinea></RespuestaRegFactuSistemaFacturacion></Body></Envelope>").encode()
    enviador = Enviador(b, mandar=mandar, desfase=lambda entorno: 0)
    s = servidor(b, 0, enviador=enviador)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(cuerpo):
        r = urllib.request.Request(f"http://127.0.0.1:{s.server_address[1]}/api/honorarios/emitir", data=json.dumps(cuerpo).encode(), headers={"X-Facturas": "1"})
        try:
            with urllib.request.urlopen(r) as x:
                return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        codigo, r = pedir({"cuales": [["bar", "2026-01"]]})
        assert codigo == 409 and "desbloquea antes el certificado" in r["error"] and Emision(b).todas() == []
        enviador.ctx = object()  # como si una persona lo hubiera desbloqueado
        codigo, r = pedir({"cuales": [["bar", "2026-01"]]})
        assert codigo == 200
        n = r["hecho"][0]["resultado"]  # la pantalla emite con la fecha del día: el año del número es el de hoy
        assert n.startswith("F20") and n.endswith("-00001") and len(enviados) == 1 and Emision(b).factura(n)["envio"] == "Correcto"
    finally:
        s.shutdown()
        s.server_close()


def test_orden(h):
    import subprocess
    import sys

    h.poner("bar", {"importe": "150", "desde": "2026-01"})
    r = subprocess.run([sys.executable, "-m", "facturas", "despacho", "honorarios", "ver", "--despacho", str(h.d.fichero)],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "Por facturar: bar enero de 2026" in r.stdout, r.stderr
    r = subprocess.run([sys.executable, "-m", "facturas", "despacho", "honorarios", "cobrar", "--factura", "F2026-00007", "--fecha", "2026-02-01",
                        "--despacho", str(h.d.fichero)], capture_output=True, text=True)
    assert r.returncode == 1 and "no es una factura de honorarios" in r.stderr


ESQUEMA_SEPA = Path(__file__).resolve().parent.parent / "docs" / "sepa" / "pain.008.001.02.xsd"


def test_identificador_del_acreedor():
    from facturas.sepa import identificador_acreedor

    assert identificador_acreedor("09999999999", "ZZZ", "DE") == "DE98ZZZ09999999999"  # el de ejemplo del Bundesbank
    i = identificador_acreedor("00000004G")
    assert i.startswith("ES") and i.endswith("00000000004G") and len(i) == 16


def test_remesa_sepa(h, tmp_path):
    """Dos facturas del bar domiciliado en una remesa (FRST la primera vez), el fichero cumple el esquema pain.008.001.02, el abono las
    cobra y un recibo devuelto vuelve a estar sin cobrar; la siguiente remesa va como RCUR."""
    import subprocess
    import xml.etree.ElementTree as ET

    h.poner("bar", {"importe": "150", "desde": "2026-01", "iban": "ES91 2100 0418 4502 0005 1332", "mandato": "BAR-2026-01",
                    "mandato_fecha": "2026-01-10"})
    h.poner("abogada", {"importe": "300", "periodo": "trimestral", "desde": "2026-01", "direccion": "Calle Inventada 3, 17002 Girona"})
    h.emitir([(x["clave"], x["periodo"]) for x in h.por_facturar(date(2026, 2, 10))], date(2026, 2, 10))
    assert [x["numserie"] for x in h.por_remesar(date(2026, 2, 10))] == ["F2026-00002", "F2026-00003"]  # la abogada no domicilia
    with pytest.raises(NoSe, match="cuenta del despacho"):
        h.remesar("2026-02-15", date(2026, 2, 10))
    h.poner_acreedor("ES7921000813610123456789", sufijo="000")
    with pytest.raises(NoSe, match="posterior a hoy"):
        h.remesar("2026-02-10", date(2026, 2, 10))
    r = h.remesar("2026-02-15", date(2026, 2, 10))
    assert (r["n"], r["importe"]) == (2, 363) and h.por_remesar(date(2026, 2, 10)) == []
    xml = open(r["fichero"], "rb").read()
    v = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(ESQUEMA_SEPA), r["fichero"]], capture_output=True, text=True)
    assert v.returncode == 0, v.stderr
    ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.008.001.02"}
    raiz = ET.fromstring(xml)
    assert raiz.findtext(".//p:GrpHdr/p:CtrlSum", namespaces=ns) == "363.00" and raiz.findtext(".//p:SeqTp", namespaces=ns) == "FRST"
    assert [x.text for x in raiz.findall(".//p:EndToEndId", ns)] == ["F2026-00002", "F2026-00003"]
    assert raiz.findtext(".//p:MndtId", namespaces=ns) == "BAR-2026-01" and raiz.findtext(".//p:ReqdColltnDt", namespaces=ns) == "2026-02-15"
    h.devolver("F2026-00003")
    h.abonar(r["id"], "2026-02-16")
    cobradas = {x["numserie"]: x["cobrada"] for x in h.emitidas(date(2026, 2, 20))}
    assert cobradas["F2026-00002"] == "2026-02-16" and cobradas["F2026-00003"] == ""
    r2 = h.remesar("2026-03-05", date(2026, 3, 1))  # el devuelto y la factura de marzo, ya como RCUR (el mandato se usó)
    raiz = ET.fromstring(open(r2["fichero"], "rb").read())
    assert raiz.findtext(".//p:SeqTp", namespaces=ns) == "RCUR" and r2["n"] == 1  # marzo aún sin facturar: solo el devuelto
    with pytest.raises(NoSe, match="mandato"):
        h.poner("bar", {"importe": "150", "desde": "2026-01", "iban": "ES9121000418450200051332"})


def test_el_mandato_va_en_la_remesa_como_se_firmo(h):
    """La referencia del mandato se guardaba con cualquier cosa y salía en la remesa cambiada (sin «_» ni eñes) o cortada a 35: otra que
    la del mandato firmado. Y se admitía un mandato firmado en el futuro. Ahora se dice al guardarlo, y la remesa no cambia nada."""
    from facturas import sepa

    base = {"importe": "150", "desde": "2026-01", "iban": "ES91 2100 0418 4502 0005 1332", "mandato_fecha": "2026-01-10"}
    for mala in ("MAND_2026/001 ñ", "X" * 36):
        with pytest.raises(NoSe, match="La referencia del mandato SEPA"):
            h.poner("bar", base | {"mandato": mala}, hoy=HOY)
    with pytest.raises(NoSe, match="no puede ser posterior a hoy"):
        h.poner("bar", base | {"mandato": "BAR-2026/01", "mandato_fecha": "2026-03-11"}, hoy=HOY)
    h.poner("bar", base | {"mandato": "Bar 2026/01 (a+b): 'x', ?."}, hoy=HOY)  # lo que SEPA admite, tal cual
    h.poner("abogada", {"importe": "300", "desde": "2026-01", "mandato": "sin domiciliar, da igual: ñ"}, hoy=HOY)
    h.emitir([("bar", "2026-01")], date(2026, 2, 10))
    h.poner_acreedor("ES7921000813610123456789")
    r = h.remesar("2026-02-15", date(2026, 2, 10))
    assert "<MndtId>Bar 2026/01 (a+b): 'x', ?.</MndtId>" in open(r["fichero"], encoding="utf-8").read()
    # lo guardado antes de que se comprobase: la remesa se niega diciendo de quién, en vez de cambiarlo
    h.devolver("F2026-00001")
    todo = h._todo()
    todo["clientes"]["bar"]["mandato"] = "MAND_2026/001 ñ"
    h._guardar(todo)
    with pytest.raises(NoSe, match="Bar Inventado SL: la referencia del mandato SEPA"):
        h.remesar("2026-02-20", date(2026, 2, 16))
    todo["clientes"]["bar"] |= {"mandato": "BAR-1", "mandato_fecha": "2026-03-01"}
    h._guardar(todo)
    with pytest.raises(NoSe, match="Bar Inventado SL: la fecha del mandato"):
        h.remesar("2026-02-20", date(2026, 2, 16))
    with pytest.raises(ValueError, match="tal cual"):
        sepa.remesa({"nombre": "Gestor", "nif": "00000004G", "iban": "ES7921000813610123456789"}, "2026-02-20",
                    [{"id": "F1", "importe": 1, "nombre": "Bar", "iban": "ES9121000418450200051332", "mandato": "X" * 36, "fecha_mandato": "2026-01-10",
                      "secuencia": "FRST", "concepto": "x"}], "REM-1", "2026-02-16T10:00:00")


def test_el_fichero_de_la_remesa_es_privado_y_corregir_el_abono_respeta_lo_cambiado(h):
    """El fichero de la remesa lleva las cuentas de los clientes: se creaba legible para los demás usuarios del ordenador. Y dar otra vez
    la remesa por abonada (para corregir el día) pisaba el cobro de cada factura, también el que se había cambiado después a mano."""

    h.poner("bar", {"importe": "150", "desde": "2026-01", "iban": "ES91 2100 0418 4502 0005 1332", "mandato": "BAR-2026-01", "mandato_fecha": "2026-01-10"})
    h.emitir([("bar", "2026-01"), ("bar", "2026-02"), ("bar", "2026-03")], HOY)
    h.poner_acreedor("ES7921000813610123456789")
    r = h.remesar("2026-03-15", HOY)
    assert Path(r["fichero"]).stat().st_mode & 0o777 == 0o600 and Path(r["fichero"]).parent.stat().st_mode & 0o777 == 0o700
    h.abonar(r["id"], "2026-03-16")
    h.cobrar("F2026-00002", "2026-03-20")  # este se cobró otro día
    h.cobrar("F2026-00003", "")  # y este, al final, no
    h.abonar(r["id"], "2026-03-17")  # se corrige el día del abono
    assert {x["numserie"]: x["cobrada"] for x in h.emitidas(HOY)} == {"F2026-00001": "2026-03-17", "F2026-00002": "2026-03-20", "F2026-00003": ""}
    assert h._todo()["remesas"][0]["abonada"] == "2026-03-17"


def test_en_produccion_la_orden_de_honorarios_no_emite_sin_certificado(h, monkeypatch):
    """Desde un terminal, «despacho honorarios emitir» emitía en producción sin certificado, y los registros quedaban sin enviar (allí
    salen a la AEAT en el momento, como exige la pantalla). Sin el certificado del despacho no se emite nada, y se dice."""
    import sys

    from facturas import declaracion
    from facturas.__main__ import main

    monkeypatch.setattr(declaracion, "suscrita", lambda p=None: {"fecha": "19/12/2026", "lugar": "Ninguna"})
    Emision(h.propia()).ajustes = {"entorno": "produccion"}
    h.poner("bar", {"importe": "150", "desde": "2026-01"})
    monkeypatch.setattr(sys, "argv", ["facturas", "despacho", "honorarios", "emitir"])
    with pytest.raises(SystemExit) as fin:
        main()
    assert "No se ha emitido nada" in str(fin.value) and Emision(h.propia()).todas() == []


def test_anular_la_remesa_que_no_se_ha_mandado(h):
    """Con el día del cargo mal puesto no había manera de rehacer la remesa: sus facturas ya iban en una. Se anula si no ha pasado por el banco."""
    h.poner("bar", {"importe": "150", "desde": "2026-01", "iban": "ES9121000418450200051332", "mandato": "BAR-1", "mandato_fecha": "2026-01-10"})
    h.poner_acreedor("ES7921000813610123456789")
    hoy = date(2026, 2, 10)
    h.emitir([("bar", "2026-01"), ("bar", "2026-02")], hoy)
    mal = h.remesar("2026-12-15", hoy)
    assert h.por_remesar(hoy) == []
    h.anular(mal["id"], quien="ana")
    fichero = Path(mal["fichero"])
    assert not fichero.exists() and fichero.with_name(f"{mal['id']} anulada.xml").exists()  # no se sube sin querer
    assert len(h.por_remesar(hoy)) == 2 and h.ver(hoy)["remesas"] == [] and '"honorarios-remesa-anulada"' in h.d.registro.read_text()
    with pytest.raises(NoSe, match="No hay ninguna"):
        h.anular(mal["id"])
    bien = h.remesar("2026-02-15", hoy)
    assert bien["id"] != mal["id"] and "<SeqTp>FRST<" in Path(bien["fichero"]).read_text()  # otro número, y el mandato sigue sin usar
    h.abonar(bien["id"], "2026-02-16", hoy=date(2026, 2, 16))
    with pytest.raises(NoSe, match="ya ha pasado por el banco"):
        h.anular(bien["id"])
    h.abonar(bien["id"], "")
    h.devolver("F2026-00001")
    with pytest.raises(NoSe, match="ya ha pasado por el banco"):
        h.anular(bien["id"])


def test_lo_que_deben_los_honorarios_en_la_primera_pagina(h, tmp_path):
    """Lo que pasa de 30 días sin cobrar solo salía en la orden `despacho tablero`, y lo de quien ya no es cliente, en ningún sitio. Solo lo ve un titular:
    quien lleva las cuentas de un cliente veía en el tablero lo que el despacho le cobra."""
    from facturas.lanzador import Lanzador

    for c in ("bar", "abogada"):
        h.poner(c, {"importe": "150", "desde": "2026-01", "direccion": "Calle Inventada 3, 17002 Girona"})
        h.emitir([(c, "2026-01")], date(2026, 2, 1))
    deben = {"n": 1, "importe": 181.5, "vencidas": 1, "vencido": 181.5}
    r = Lanzador(h.d.fichero).revision()  # hoy: hace meses
    assert {c["clave"]: c["honorarios"] for c in r["clientes"]} == {"bar": deben, "abogada": deben} and r["antiguos"] == {}
    h.d.baja("abogada")
    r = Lanzador(h.d.fichero).revision()
    assert [c["clave"] for c in r["clientes"]] == ["bar"] and r["antiguos"] == {"n": 1, "importe": 181.5}
    h.cobrar("F2026-00001", "2026-02-05")
    assert "honorarios" not in Lanzador(h.d.fichero).revision()["clientes"][0]
    h.cobrar("F2026-00001", "")
    h.d.alta_usuario("jefa", "Jefa", "titular")
    h.d.alta_usuario("ana", "Ana", "contable", ["bar"])
    assert Lanzador(h.d.fichero).revision("jefa")["clientes"][0]["honorarios"] == deben and Lanzador(h.d.fichero).revision("jefa")["antiguos"]
    r = Lanzador(h.d.fichero).revision("ana")
    assert "honorarios" not in r["clientes"][0] and r["antiguos"] == {} and "honorarios" not in h.d.tablero(usuario="ana")[0]


# --- la cuota por tramos ---
DIR = "Calle Inventada 3, 17002 Girona"
DOMICILIADO = {"iban": "ES91 2100 0418 4502 0005 1332", "mandato": "BAR-1", "mandato_fecha": "2025-12-01"}
ENERO = date(2027, 1, 12)


def _por(h, hoy=ENERO):
    return [(x["clave"], x["periodo"], x["base"]) for x in h.por_facturar(hoy)]


def test_subir_la_cuota_no_cambia_los_meses_atrasados(h):
    """De 150 a 165 € con noviembre, diciembre y enero sin facturar: los tres pasaban a 165, y con «Desde» en enero, noviembre y diciembre desaparecían."""
    h.poner("bar", {"importe": "150", "desde": "11/2026"}, ENERO)
    nueva = {"importe": "165", "desde": "11/2026"}
    p = h.pregunta("bar", nueva, ENERO)
    assert p["texto"] == "¿Desde cuándo se cobran 165,00 € al mes? Lo de antes sigue a 150,00 € al mes."
    assert p["defecto"] == "2027-02" and [o["valor"] for o in p["opciones"]][:4] == ["2026-11", "2026-12", "2027-01", "2027-02"]  # el primero sin facturar que no ha empezado
    assert h.pregunta("bar", nueva | {"desde": "01/2027"}, ENERO)["defecto"] == "2027-01"  # lo ha dicho en «Desde»
    assert h.pregunta("bar", nueva, ENERO, importe_desde="01/2027") is None
    h.poner("bar", nueva | {"desde": "01/2027"}, ENERO, importe_desde="01/2027")
    assert _por(h) == [("bar", "2026-11", 150), ("bar", "2026-12", 150), ("bar", "2027-01", 165)] and h.escrito("bar")["desde"] == "2026-11"
    # lo demás (el concepto, el domicilio) se cambia sin preguntar, y lo de antes sigue a su precio
    otra = nueva | {"concepto": "Asesoría", "direccion": DIR}
    assert h.pregunta("bar", otra, ENERO) is None
    h.poner("bar", otra, ENERO)
    assert _por(h) == [("bar", "2026-11", 150), ("bar", "2026-12", 150), ("bar", "2027-01", 165)]
    # facturado hasta enero, otra subida: de lo facturado no se puede cambiar el precio
    h.emitir([("bar", k) for _, k, _ in _por(h)], ENERO)
    otra |= {"importe": "180"}
    assert [o["valor"] for o in h.pregunta("bar", otra, ENERO)["opciones"]][0] == "2027-02"
    with pytest.raises(NoSe, match="no puede empezar ese mes"):
        h.poner("bar", otra, ENERO, importe_desde="12/2026")
    h.poner("bar", otra, ENERO, importe_desde="03/2027")
    assert _por(h, date(2027, 4, 1)) == [("bar", "2027-02", 165), ("bar", "2027-03", 180), ("bar", "2027-04", 180)]


def test_cambiar_cada_cuanto_se_cobra_empieza_con_un_periodo_nuevo(h):
    """De mensual a trimestral: el importe nuevo solo puede empezar con un trimestre del que no haya nada facturado."""
    h.poner("bar", {"importe": "150", "desde": "10/2026"}, ENERO)
    h.emitir([("bar", "2026-10")], ENERO)
    nueva = {"importe": "450", "periodo": "trimestral", "desde": "10/2026"}
    p = h.pregunta("bar", nueva, ENERO)
    assert p["texto"].startswith("¿Desde cuándo se cobran 450,00 € al trimestre?") and [o["texto"] for o in p["opciones"]][:2] == ["1.er trimestre de 2027", "2.º trimestre de 2027"]
    h.poner("bar", nueva, ENERO, importe_desde="2027-01")
    assert _por(h) == [("bar", "2026-11", 150), ("bar", "2026-12", 150), ("bar", "2027-1T", 450)]
    # sin nada facturado, también desde el principio
    h.poner("abogada", {"importe": "1200", "periodo": "anual", "desde": "05/2026"}, ENERO)
    p = h.pregunta("abogada", {"importe": "300", "periodo": "trimestral", "desde": "05/2026"}, ENERO)
    assert p["opciones"][0]["valor"] == "2026-04"
    h.poner("abogada", {"importe": "300", "periodo": "trimestral", "desde": "05/2026"}, ENERO, importe_desde="2026-04")
    assert [x[1:] for x in _por(h) if x[0] == "abogada"] == [("2026-2T", 300), ("2026-3T", 300), ("2026-4T", 300), ("2027-1T", 300)]


def test_la_cuota_que_aun_no_ha_empezado_se_corrige_sin_preguntar(h):
    h.poner("bar", {"importe": "150", "desde": "03/2027"}, ENERO)
    assert h.pregunta("bar", {"importe": "165", "desde": "03/2027"}, ENERO) is None and h.pregunta("abogada", {"importe": "90", "desde": "11/2026"}, ENERO) is None
    h.poner("bar", {"importe": "165", "desde": "03/2027"}, ENERO)
    assert "antes" not in h.escrito("bar") and _por(h, date(2027, 3, 2)) == [("bar", "2027-03", 165)]


def test_lo_que_deja_de_salir_por_facturar_se_pregunta(h):
    """Poner «Desde» más tarde, o «Hasta» antes, quitaba meses sin facturar sin decirlo; y con el importe vacío se borraban el IBAN y el mandato."""
    cuota = {"importe": "150", "desde": "11/2026", "direccion": DIR} | DOMICILIADO
    h.poner("bar", cuota, ENERO)
    p = h.pregunta("bar", cuota | {"desde": "01/2027"}, ENERO)
    assert p["texto"] == "Con este cambio deja de salir por facturar: noviembre de 2026 y diciembre de 2026 (363,00 €). Si hay que cobrarlo, factúralo antes." and "opciones" not in p
    assert h.pregunta("bar", cuota | {"desde": "01/2027"}, ENERO, seguro=True) is None and "enero de 2027 (181,50 €)" in h.pregunta("bar", cuota | {"baja": "12/2026"}, ENERO)["texto"]
    # el importe nuevo desde enero y, además, «Desde» en enero: lo de antes no se pierde. Pero diciendo que vale desde noviembre y con «Desde» en enero, sí
    assert h.pregunta("bar", cuota | {"importe": "165", "desde": "01/2027"}, ENERO, importe_desde="2027-01") is None
    assert "noviembre de 2026" in h.pregunta("bar", cuota | {"importe": "165", "desde": "01/2027"}, ENERO, importe_desde="2026-11")["texto"]
    p = h.pregunta("bar", cuota | {"importe": ""}, ENERO)
    assert p["texto"].startswith("Sin importe no se le cobra nada más. Estaba por facturar, y dejará de salir: ") and p["texto"].endswith("Su cuenta y su mandato se guardan.")
    h.emitir([("bar", "2026-11")], ENERO)
    h.poner("bar", cuota | {"importe": ""}, ENERO)
    assert _por(h) == [] and h.escrito("bar").keys() == {"direccion", "iban", "mandato", "mandato_fecha"}
    assert [x["numserie"] for x in h.por_remesar(ENERO)] == ["F2027-00001"]  # lo ya facturado se sigue cobrando por su cuenta
    h.poner("bar", {}, ENERO)  # la fila entera vacía tampoco la borra
    assert h.escrito("bar")["mandato"] == "BAR-1" and h.ver(ENERO)["clientes"][1]["honorarios"]["iban"]
    h.poner("bar", {"direccion": DIR}, ENERO)  # quitarla es vaciar su casilla
    assert h.escrito("bar") == {"direccion": DIR}
    with pytest.raises(NoSe, match="Falta el importe"):
        h.poner("bar", {"concepto": "Asesoría", "direccion": DIR}, ENERO)


def test_desde_y_hasta_como_se_escriben(h):
    """«10/2026» contestaba que faltaba el mes, y solo se admitía «2026-10»."""
    for escrito in ("10/2026", "2026-10", "1/10/2026", "2026-10-01", "10-2026"):
        h.poner("bar", {"importe": "150", "desde": escrito, "baja": "11/2026"}, ENERO)
        assert (h.escrito("bar")["desde"], h.escrito("bar")["baja"]) == ("2026-10", "2026-11") and [x[1] for x in _por(h)] == ["2026-10", "2026-11"], escrito
    for mal in ({"desde": "13/2026"}, {"desde": "octubre"}, {"desde": "10/2026", "baja": "2026"}):
        with pytest.raises(NoSe, match="no se entiende: escribe el mes y el año, como 10/2026"):
            h.poner("bar", {"importe": "150"} | mal, ENERO)


def test_lo_guardado_antes_de_los_tramos_se_lee_igual(h):
    """Las cuotas, los cobros y las remesas de antes no llevan «antes», ni las remesas más viejas de quién es cada recibo ni con qué mandato."""
    todo = h._todo()
    todo["clientes"] = {"bar": {"importe": "150", "desde": "2026-11", "direccion": DIR, "iban": "ES9121000418450200051332", "mandato": "BAR-1", "mandato_fecha": "2026-01-10"}}
    h._guardar(todo)
    assert _por(h) == [("bar", "2026-11", 150), ("bar", "2026-12", 150), ("bar", "2027-01", 150)]
    h.emitir([("bar", "2026-11"), ("bar", "2026-12")], ENERO)
    todo = h._todo()
    todo["remesas"] = [{"id": "REM-20270112-001", "cargo": "2027-01-15", "creada": "2027-01-12", "fichero": "/ya/no/esta.xml", "adeudos": {"F2027-00001": 181.5}, "abonada": "", "devueltas": []}]
    todo["cobros"] = {"F2027-00002": "2027-01-10"}
    h._guardar(todo)
    v = h.ver(date(2027, 1, 20))
    (r,) = v["remesas"]
    assert (r["importe"], r["pasada"], r["esta"], r["anuladas"], r["ya_cobradas"], r["en_banco"]) == (181.5, True, False, [], {}, {})
    assert {x["numserie"]: (x["cobrada"], x["queda"]) for x in v["emitidas"]} == {"F2027-00001": ("", 181.5), "F2027-00002": ("2027-01-10", 0)}


# --- quitar a un cliente ---
def test_al_quitar_a_un_cliente_se_dice_que_queda(h, tmp_path):
    """Con la baja, los meses sin facturar se iban sin decirlo: ni la orden ni la puerta los nombraban."""
    import subprocess
    import sys

    from facturas.lanzador import Lanzador

    h.poner("bar", {"importe": "150", "desde": "2026-01", "baja": "2026-03", "direccion": DIR}, HOY)
    h.emitir([("bar", "2026-01")], HOY)
    queda = h.lo_que_queda(HOY)
    assert queda == {"bar": "Queda por facturar: febrero de 2026 y marzo de 2026 (363,00 €). Fuera de la lista ya no saldrá: si hay que cobrarlo, factúralo antes. "
                            "Queda por cobrar: F2026-00001 (181,50 €). Eso se sigue viendo en «Honorarios»."}
    clientes = {c["clave"]: c["queda"] for c in Lanzador(h.d.fichero).ver_despacho()["clientes"]}
    assert clientes == {"bar": queda["bar"], "abogada": ""}

    def orden(*a):
        return subprocess.run([sys.executable, "-m", "facturas", "despacho", *a, "--despacho", str(h.d.fichero)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    h.d.alta_usuario("eva", "Eva", "titular")
    h.d.alta_usuario("luis", "Luis", "contable", ["bar"])
    r = orden("baja", "bar")
    assert r.returncode == 1 and "Queda por facturar: febrero de 2026 y marzo de 2026" in r.stdout and "--seguro" in r.stderr and "bar" in h.d._leer()["clientes"]
    assert orden("baja", "bar", "--seguro").returncode == 0 and "bar" not in h.d._leer()["clientes"]
    assert orden("baja", "abogada").returncode == 0  # de quien no deja nada no se pregunta
    # quien solo llevaba a ese cliente salía como que los llevaba todos
    assert [x.split()[-1] for x in orden("usuarios").stdout.splitlines()] == ["todos", "ninguno"]


@pytest.fixture
def orden(monkeypatch, capsys):
    """`despacho honorarios …` en un terminal: lo que dice. `contesta`: lo que se escribe cuando pregunta (sin él, no hay nadie delante)."""
    import sys

    from facturas.__main__ import main

    def lanzar(*a, contesta=None):
        monkeypatch.setattr(sys, "argv", ["facturas", "despacho", "honorarios", *a])
        monkeypatch.setattr(sys.stdin, "isatty", lambda: contesta is not None, raising=False)
        monkeypatch.setattr("builtins.input", lambda p: contesta.pop(0))
        try:
            main()
        except SystemExit as e:
            return str(e)
        return capsys.readouterr().out
    return lanzar


def test_la_orden_de_la_cuota(h, orden):
    """La orden borraba lo que no se le decía (la cuenta, el domicilio), y al subir el importe cambiaba también el de los meses atrasados."""
    h.poner("bar", {"importe": "150", "desde": "2026-01", "baja": "2026-03", "direccion": DIR, **DOMICILIADO}, HOY)
    dice = orden("poner", "--cliente", "bar", "--importe", "165")
    assert "¿Desde cuándo se cobran 165,00 € al mes?" in dice and "--importe-desde" in dice and h.escrito("bar")["importe"] == "150"
    assert "guardados" in orden("poner", "--cliente", "bar", "--importe", "165", "--importe-desde", "03/2026")
    assert h.escrito("bar")["mandato"] == "BAR-1" and _por(h, HOY) == [("bar", "2026-01", 150), ("bar", "2026-02", 150), ("bar", "2026-03", 165)]
    assert "guardados" in orden("poner", "--cliente", "bar", "--importe", "170", contesta=["02/2026"]) and _por(h, HOY) == [("bar", "2026-01", 150), ("bar", "2026-02", 170), ("bar", "2026-03", 170)]
    assert "No se ha cambiado nada." in orden("poner", "--cliente", "bar", "--importe", "", contesta=["no"]) and h.escrito("bar")["importe"] == "170"
    assert "quitados" in orden("poner", "--cliente", "bar", "--importe", "", contesta=["sí"]) and h.escrito("bar")["mandato"] == "BAR-1" and _por(h, HOY) == []


# --- recibos devueltos y remesas ---
def _remesa(h, hoy=date(2026, 2, 2), cargo="2026-02-10"):
    h.poner("bar", {"importe": "150", "desde": "2026-01", "direccion": DIR, **DOMICILIADO}, hoy)
    h.poner_acreedor("ES7921000813610123456789")
    h.emitir([("bar", "2026-01"), ("bar", "2026-02")], hoy)
    return h.remesar(cargo, hoy)


def test_un_recibo_no_se_devuelve_antes_de_su_dia_y_se_puede_deshacer(h):
    """«Devuelto» se marcaba con un clic, sin vuelta atrás y antes del día del cargo: la factura volvía a salir por remesar y se le cobraba dos veces."""
    r = _remesa(h)
    with pytest.raises(NoSe, match="se cobra el 10/02/2026: hasta ese día el banco no lo puede haber devuelto"):
        h.devolver("F2026-00001", hoy=date(2026, 2, 9))
    assert h.por_remesar(date(2026, 2, 9)) == [] and h.ver(date(2026, 2, 9))["remesas"][0]["pasada"] is False
    h.abonar(r["id"], "2026-02-10", hoy=date(2026, 2, 12))
    h.cobrar("F2026-00002", "2026-02-11", hoy=date(2026, 2, 12))  # este, a mano y otro día
    hoy = date(2026, 2, 12)
    for n, dia in (("F2026-00001", "2026-02-10"), ("F2026-00002", "2026-02-11")):
        h.devolver(n, hoy=hoy)
        assert [x["numserie"] for x in h.por_remesar(hoy)] == [n] and h._todo()["cobros"].get(n) is None
        h.no_devuelto(n)
        assert h.por_remesar(hoy) == [] and h._todo()["cobros"][n] == dia and h.ver(hoy)["remesas"][0]["devueltas"] == []
    with pytest.raises(NoSe, match="no está marcado como devuelto"):
        h.no_devuelto("F2026-00001")
    # devuelto y puesto en otra remesa: deshacerlo dejaría los dos recibos
    h.devolver("F2026-00001", hoy=hoy)
    otra = h.remesar("2026-02-20", hoy)
    with pytest.raises(NoSe, match=f"ya va otra vez en la remesa {otra['id']}"):
        h.no_devuelto("F2026-00001")
    h.anular(otra["id"])
    h.no_devuelto("F2026-00001")
    assert h.por_remesar(hoy) == [] and '"honorarios-recibo-no-devuelto"' in h.d.registro.read_text()


def test_anulada_una_factura_que_va_en_una_remesa(h):
    """La remesa la sigue llevando y su mes vuelve a salir por facturar: la nueva iba en la remesa siguiente, y el cliente pagaba dos recibos del mismo mes."""
    r, hoy = _remesa(h), date(2026, 2, 3)
    assert h.en_remesas() == {n: {"remesa": r["id"], "cargo": "2026-02-10", "cobrado": ""} for n in ("F2026-00001", "F2026-00002")}
    Emision(h.propia()).anular("F2026-00001")
    v = h.ver(hoy)
    suyo = {"factura": "F2026-00001", "remesa": r["id"], "cargo": "2026-02-10", "cobrado": ""}
    assert v["remesas"][0]["anuladas"] == ["F2026-00001"] and [(x["periodo"], x["recibo"]) for x in v["por_facturar"]] == [("2026-01", suyo)]
    h.emitir([("bar", "2026-01")], hoy)
    assert h.por_remesar(hoy) == [] and next(x for x in h.emitidas(hoy) if x["numserie"] == "F2026-00003")["recibo"] == suyo
    h.abonar(r["id"], "2026-02-10", hoy=date(2026, 2, 11))  # sí que se mandó: el mes ya está cobrado con el recibo de la anulada
    assert {x["numserie"]: x["recibo"]["cobrado"] for x in h.emitidas(date(2026, 2, 11)) if "recibo" in x} == {"F2026-00003": "2026-02-10"} and h.en_remesas()["F2026-00001"]["cobrado"] == "2026-02-10"
    h.abonar(r["id"], "")
    h.anular(r["id"])  # no se había mandado: ya se puede poner en otra
    assert [x["numserie"] for x in h.por_remesar(hoy)] == ["F2026-00002", "F2026-00003"]
    # si el banco devuelve el recibo de la anulada, el periodo se cobra con la nueva
    r = h.remesar("2026-02-12", hoy)
    Emision(h.propia()).anular("F2026-00002")
    h.emitir([("bar", "2026-02")], hoy)
    h.devolver("F2026-00002", hoy=date(2026, 2, 13))
    assert [x["numserie"] for x in h.por_remesar(date(2026, 2, 13))] == ["F2026-00004"] and h.ver(date(2026, 2, 13))["remesas"][0]["anuladas"] == []


def test_el_fichero_de_cada_remesa_se_baja_y_solo_el_suyo(h, tmp_path):
    """Al volver a entrar no se decía dónde estaba el fichero de cada remesa."""
    r = _remesa(h)
    f = Path(r["fichero"])
    assert h.fichero_de(r["id"]) == f and h.fichero_de("REM-20260202-009") is None and h.fichero_de("../../facturas") is None
    codigo, crudo = _pedir_a(h.propia(), f"/api/honorarios/remesa/{r['id']}.xml")
    assert codigo == 200 and crudo == f.read_bytes()
    for mala in ("REM-20260202-009.xml", "../negocio.json", f"{r['id']}.xml/../x"):
        assert _pedir_a(h.propia(), f"/api/honorarios/remesa/{mala}")[0] == 404
    assert _pedir_a(Bandeja(tmp_path / "bar"), f"/api/honorarios/remesa/{r['id']}.xml")[0] == 404  # desde la carpeta de un cliente, nada
    h.anular(r["id"])
    assert h.fichero_de(r["id"]) is None


@contextmanager
def _abierta(b):
    """La dirección de la pantalla de esa carpeta, abierta mientras dura."""
    import threading

    from facturas.pantalla import servidor

    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.server_address[1]}"
    finally:
        s.shutdown()
        s.server_close()


def _pedir_a(b, ruta):
    import urllib.request

    with _abierta(b) as url:
        try:
            with urllib.request.urlopen(url + ruta) as x:
                return x.status, x.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()


# --- lo que entra y sale en el banco del despacho ---
def _banco(h, *filas, nombre="enero.csv"):
    """Mete esos movimientos en el banco del despacho y devuelve {concepto: movimiento}."""
    from facturas.banco import Banco

    b = h.propia()
    Banco(b).meter(nombre, "\n".join(["Fecha;Concepto;Importe", *filas]).encode())
    return {m["texto"]: m for m in Banco(b).ver()["movimientos"]}


def _cobradas(h, hoy=ENERO):
    return {x["numserie"]: (x["cobrada"], x["queda"]) for x in h.emitidas(hoy)}


def _dos_clientes(h):
    for c, importe in (("bar", "150"), ("abogada", "300")):
        h.poner(c, {"importe": importe, "desde": "11/2026", "direccion": DIR}, ENERO)
    h.emitir([(x["clave"], x["periodo"]) for x in h.por_facturar(ENERO) if x["periodo"] != "2027-01"], ENERO)  # de la abogada, la 1 y la 2; del bar, la 3 y la 4


def test_la_transferencia_que_nombra_la_factura_la_cobra(h):
    """Había que decirlo en «Banco» y otra vez en «Honorarios»; y la puerta la seguía dando por debida."""
    from facturas.banco import Banco

    _dos_clientes(h)
    m = _banco(h, "12/01/2027;TRANSFERENCIA DE BAR INVENTADO F2027-00003;181,50", "12/01/2027;TRANSFERENCIA DE ABOGADA INVENTADA;363,00", "12/01/2027;ABONO TPV;181,50")
    # con el número y el importe, sola; solo con el nombre, se propone (la misma cuota cada mes no dice cuál es), la más antigua antes; sin nombrar a nadie, nada
    assert m["TRANSFERENCIA DE BAR INVENTADO F2027-00003"]["cobra"] == {"F2027-00003": 181.5}
    assert m["TRANSFERENCIA DE ABOGADA INVENTADA"]["estado"] == "cobro" and m["TRANSFERENCIA DE ABOGADA INVENTADA"]["opciones"] == [["F2027-00001"], ["F2027-00002"]]
    assert "opciones" not in m["ABONO TPV"]
    assert _cobradas(h) == {"F2027-00001": ("", 363), "F2027-00002": ("", 363), "F2027-00003": ("2027-01-12", 0), "F2027-00004": ("", 181.5)}
    assert h.sin_cobrar(ENERO) == {"abogada": {"n": 2, "importe": 726, "vencidas": 0, "vencido": 0}, "bar": {"n": 1, "importe": 181.5, "vencidas": 0, "vencido": 0}}
    por = {x["numserie"]: x for x in h.emitidas(ENERO)}
    assert por["F2027-00003"]["de_banco"] and por["F2027-00001"]["propuesta"] == {"movimiento": m["TRANSFERENCIA DE ABOGADA INVENTADA"]["id"], "fecha": "2027-01-12", "facturas": ["F2027-00001"], "visto": ""}
    with pytest.raises(NoSe, match="sale del extracto del banco: si no es suyo, deshazlo en «Banco»"):
        h.cobrar("F2027-00003", "", hoy=ENERO)
    # lo confirma una persona, en un sitio o en el otro; y se deshace en «Banco»
    Banco(h.propia()).cobrar(m["TRANSFERENCIA DE ABOGADA INVENTADA"]["id"], ["F2027-00001"])
    assert _cobradas(h)["F2027-00001"] == ("2027-01-12", 0)
    Banco(h.propia()).deshacer(m["TRANSFERENCIA DE BAR INVENTADO F2027-00003"]["id"])
    assert _cobradas(h)["F2027-00003"] == ("", 181.5)


def test_lo_que_entra_no_se_cobra_otra_vez_con_la_remesa(h):
    """Lo cobrado por transferencia no va en la remesa, ni entero lo que se ha pagado en parte; y si ya iba en una, se dice."""
    from facturas.banco import Banco

    h.poner("bar", {"importe": "150", "desde": "11/2026", "direccion": DIR, **DOMICILIADO}, ENERO)
    h.poner_acreedor("ES7921000813610123456789")
    h.emitir([(x["clave"], x["periodo"]) for x in h.por_facturar(ENERO)], ENERO)
    m = _banco(h, "12/01/2027;TRANSFERENCIA BAR INVENTADO F2027-00001;181,50", "12/01/2027;TRANSFERENCIA BAR INVENTADO A CUENTA;100,00")
    Banco(h.propia()).cobrar(m["TRANSFERENCIA BAR INVENTADO A CUENTA"]["id"], ["F2027-00002"], con_diferencia=True)
    assert _cobradas(h) == {"F2027-00001": ("2027-01-12", 0), "F2027-00002": ("", 81.5), "F2027-00003": ("", 181.5)}
    assert [(x["numserie"], x["importe"]) for x in h.por_remesar(ENERO)] == [("F2027-00002", 81.5), ("F2027-00003", 181.5)]
    r = h.remesar("2027-01-20", ENERO)
    assert r["importe"] == 263
    _banco(h, "14/01/2027;TRANSFERENCIA BAR INVENTADO F2027-00003;181,50", nombre="otro.csv")  # paga la que ya iba en la remesa
    assert h.ver(date(2027, 1, 15))["remesas"][0]["ya_cobradas"] == {"F2027-00003": "2027-01-14"}
    h.abonar(r["id"], "2027-01-20", hoy=date(2027, 1, 21))
    assert h.ver(date(2027, 1, 21))["remesas"][0]["ya_cobradas"] == {"F2027-00003": "2027-01-14"}  # se le ha cobrado dos veces: se sigue diciendo
    h.devolver("F2027-00003", hoy=date(2027, 1, 22))
    assert h.ver(date(2027, 1, 22))["remesas"][0]["ya_cobradas"] == {} and _cobradas(h, date(2027, 1, 22))["F2027-00003"] == ("2027-01-14", 0)


def test_lo_marcado_a_mano_y_luego_en_el_extracto_es_un_solo_cobro(h):
    """La que se marcó cobrada y después llega en el extracto: la entrada queda explicada, y no se propone para otra. La cobrada con una remesa no se casa con nada."""
    _dos_clientes(h)
    h.cobrar("F2027-00001", "2027-01-11", hoy=ENERO)
    m = _banco(h, "12/01/2027;TRANSFERENCIA DE ABOGADA INVENTADA;363,00", "12/01/2027;TRANSFERENCIA DE BAR INVENTADO;181,50")
    assert m["TRANSFERENCIA DE ABOGADA INVENTADA"]["cobra"] == {"F2027-00001": 363} and _cobradas(h)["F2027-00001"] == ("2027-01-11", 0)
    todo = h._todo()
    todo["remesas"] = [{"id": "REM-20270105-001", "cargo": "2027-01-10", "creada": "2027-01-05", "fichero": "x", "adeudos": {"F2027-00003": 181.5}, "abonada": "2027-01-10", "devueltas": []}]
    todo["cobros"]["F2027-00003"] = "2027-01-10"
    h._guardar(todo)
    from facturas.banco import Banco

    assert next(x for x in Banco(h.propia()).ver()["movimientos"] if x["texto"] == "TRANSFERENCIA DE BAR INVENTADO")["opciones"] == [["F2027-00004"]]


def test_un_pago_de_varias_cuotas_se_propone_junto(h):
    _dos_clientes(h)
    m = _banco(h, "12/01/2027;TRANSFERENCIA DE BAR INVENTADO;363,00")["TRANSFERENCIA DE BAR INVENTADO"]
    assert m["opciones"] == [["F2027-00003", "F2027-00004"]]
    por = {x["numserie"]: x for x in h.emitidas(ENERO)}
    assert por["F2027-00004"]["propuesta"]["facturas"] == ["F2027-00003", "F2027-00004"] and "propuesta" not in por["F2027-00001"]


def test_en_la_carpeta_de_un_cliente_no_cambia_nada(h, tmp_path):
    """Los cobros de unos honorarios solo se siguen en la carpeta del despacho que los factura."""
    from facturas import cobros
    from facturas.banco import RECIBO_CLIENTE, Banco

    _dos_clientes(h)
    assert len(Banco(h.propia()).emitidas()) == 4 and cobros.ver(h.propia()) == [] and cobros.vencidas(h.propia()) == []  # en «Emitir» siguen sin salir
    b = Bandeja(tmp_path / "bar")
    v = Banco(b).ver()
    assert v["emitidas"] == {} and RECIBO_CLIENTE in v["fuera"] and v["recibidos"] == [] and RECIBO_CLIENTE in Banco(h.propia()).ver()["fuera"]  # aún no hay remesas
    otra = Bandeja(tmp_path / "otra")  # con otra carpeta de despacho, no se sabe qué está cobrado de lo de esta: como antes, fuera
    otra.negocio = {"nombre": "Gestor Inventado", "nif": "00000004G"}
    vieja = h.propia()
    h.poner_propia(tmp_path / "otra")
    assert Banco(vieja).emitidas() == []


def test_el_recibo_devuelto_se_dice_en_el_banco(h):
    """En «Banco» solo se podía decir «No es un gasto…»: se quedaba en la 555 con un aviso que no se quitaba, y la factura seguía cobrada en «Honorarios»."""
    from facturas.banco import Banco
    from facturas.partidas import llevar

    r, hoy = _remesa(h), date(2026, 2, 16)
    h.abonar(r["id"], "2026-02-10", hoy=hoy)
    m = _banco(h, "10/02/2026;ABONO REMESA;363,00", "12/02/2026;DEVOLUCION RECIBO BAR INVENTADO F2026-00002;-181,50", "09/02/2026;ADEUDO RARO;-181,50", "13/02/2026;OTRO ADEUDO;-181,50")
    suyo, b = m["DEVOLUCION RECIBO BAR INVENTADO F2026-00002"], Banco(h.propia())
    assert [(x["factura"], x["nombre"], x["nombra"]) for x in suyo["recibos"]] == [("F2026-00002", "Bar Inventado SL", True)]
    assert "recibos" not in m["ADEUDO RARO"]  # de antes del día del cargo
    assert [(x["factura"], x["nombra"]) for x in m["OTRO ADEUDO"]["recibos"]] == [("F2026-00001", False), ("F2026-00002", False)]  # no lo dice: solo si se pide
    b.recibo(suyo["id"], "F2026-00002", r["id"])
    assert h._todo()["remesas"][0]["devueltas"] == ["F2026-00002"] and h.ver(hoy)["remesas"][0]["en_banco"] == {"F2026-00002": "2026-02-12"}
    assert _cobradas(h, hoy) == {"F2026-00001": ("2026-02-10", 0), "F2026-00002": ("", 181.5)}
    x = next(x for x in b.ver()["movimientos"] if x["id"] == suyo["id"])
    assert (x["estado"], x["gasto"], x["recibo"]) == ("no_lleva", "recibo_cliente", "F2026-00002")
    asiento = next(a for a in llevar(h.propia(), 2026)["asientos"] if "DEVOLUCION" in a["concepto"])
    assert [(p["cuenta"], p["debe"], p["haber"], p["tercero"]) for p in asiento["apuntes"]] == [("430", 181.5, 0, "B00000018 Bar Inventado SL"), ("572", 0, 181.5, "")]
    assert [x["factura"] for x in next(x for x in b.ver()["movimientos"] if x["texto"] == "OTRO ADEUDO")["recibos"]] == ["F2026-00001"]  # un recibo no lo devuelven dos cargos
    with pytest.raises(KeyError):
        b.recibo(m["OTRO ADEUDO"]["id"], "F2026-00002", r["id"])
    # se deshace en los dos sitios; y si ya se ha puesto en otra remesa, en ninguno
    b.deshacer(suyo["id"])
    assert h._todo()["remesas"][0]["devueltas"] == [] and _cobradas(h, hoy)["F2026-00002"] == ("2026-02-10", 0)
    b.recibo(suyo["id"], "F2026-00002", r["id"])
    h.remesar("2026-02-20", hoy)
    with pytest.raises(NoSe, match="ya va otra vez"):
        b.deshacer(suyo["id"])
    assert next(x for x in b.ver()["movimientos"] if x["id"] == suyo["id"])["recibo"] == "F2026-00002"


def test_el_devuelto_que_ya_se_habia_marcado_a_mano(h):
    """Marcado antes en «Honorarios», su cargo del banco también tiene salida; y al deshacerlo allí, lo dicho a mano se queda."""
    from facturas.banco import Banco

    r, hoy = _remesa(h), date(2026, 2, 16)
    h.devolver("F2026-00001", hoy=hoy)
    suyo, b = _banco(h, "12/02/2026;DEV RECIBO BAR INVENTADO;-181,50")["DEV RECIBO BAR INVENTADO"], Banco(h.propia())
    assert [(x["factura"], x["devuelto"]) for x in suyo["recibos"]] == [("F2026-00001", True), ("F2026-00002", False)]  # antes, el que ya se marcó
    b.recibo(suyo["id"], "F2026-00001", r["id"])
    assert h._todo()["remesas"][0]["devueltas"] == ["F2026-00001"]
    b.deshacer(suyo["id"])
    assert h._todo()["remesas"][0]["devueltas"] == ["F2026-00001"]


def test_lo_que_devuelve_el_banco_no_cuenta_como_cobrado(h):
    """El abono dicho en el banco como el cobro de la factura, y después su recibo devuelto: la factura se debe otra vez, y la transferencia que la paga la cobra."""
    from facturas.banco import Banco
    from facturas.cuentas import _entradas

    h.poner("bar", {"importe": "150", "desde": "2026-01", "direccion": DIR, **DOMICILIADO}, date(2026, 1, 2))
    h.poner_acreedor("ES7921000813610123456789")
    h.emitir([("bar", "2026-01")], date(2026, 1, 2))
    r, b = h.remesar("2026-01-07", date(2026, 1, 2)), Banco(h.propia())
    m = _banco(h, "07/01/2026;ABONO ADEUDOS;181,50", "09/01/2026;DEVOLUCION RECIBO BAR INVENTADO;-181,50", "20/03/2026;COMISION;-1,00")
    b.cobrar(m["ABONO ADEUDOS"]["id"], ["F2026-00001"])
    assert _cobradas(h, date(2026, 1, 8))["F2026-00001"] == ("2026-01-07", 0)
    b.recibo(m["DEVOLUCION RECIBO BAR INVENTADO"]["id"], "F2026-00001", r["id"])
    assert _cobradas(h, date(2026, 1, 10))["F2026-00001"] == ("", 181.5) and b.ver()["emitidas"]["F2026-00001"]["falta"] == 181.5
    m = _banco(h, "30/03/2026;TRANSFERENCIA BAR INVENTADO F2026-00001;181,50", nombre="marzo.csv")
    assert m["TRANSFERENCIA BAR INVENTADO F2026-00001"]["cobra"] == {"F2026-00001": 181.5} and _cobradas(h, date(2026, 3, 31))["F2026-00001"] == ("2026-03-30", 0)
    # han entrado 363 € y se han facturado 181,50: lo devuelto no es un ingreso que falte por apuntar
    ingresos = [x | {"t": 1} for x in Emision(h.propia()).ingresos(2026)]
    assert not [x for g, x in _entradas(b.entradas(2026), 2026, 1, ingresos, b.cargos(2026)) if x.startswith("Al banco han entrado")]
    assert [x for g, x in _entradas(b.entradas(2026), 2026, 1, ingresos, [c | {"gasto": ""} for c in b.cargos(2026)]) if x.startswith("Al banco han entrado")]


def test_el_abono_de_la_remesa_se_dice_una_vez(h):
    """Había que decir en «Banco» que la entrada es de un cliente y escribir otra vez el día en «Honorarios». Se dice en «Banco», que sabe qué remesa es por su importe y sus fechas."""
    from facturas.banco import Banco

    r, hoy = _remesa(h), date(2026, 2, 16)
    m = _banco(h, "09/02/2026;ABONO REMESA;363,00", "10/02/2026;ABONO REMESA ADEUDOS;363,00", "11/02/2026;OTRA COSA;363,00")
    assert [k for k, x in m.items() if x.get("abono")] == ["ABONO REMESA ADEUDOS"]  # ni la de antes del cargo ni otra por lo mismo
    suya, b = m["ABONO REMESA ADEUDOS"], Banco(h.propia())
    assert suya["abono"] == {"remesa": r["id"], "recibos": 2, "ya": False} and "opciones" not in suya
    with pytest.raises(KeyError):
        b.abono(m["OTRA COSA"]["id"], r["id"])
    b.abono(suya["id"], r["id"])
    assert _cobradas(h, hoy) == {"F2026-00001": ("2026-02-10", 0), "F2026-00002": ("2026-02-10", 0)} and h.ver(hoy)["remesas"][0]["abonada"] == "2026-02-10"
    v = {x["texto"]: x for x in b.ver()["movimientos"]}
    assert (v["ABONO REMESA ADEUDOS"]["estado"], v["ABONO REMESA ADEUDOS"]["remesa"], v["OTRA COSA"].get("abono")) == ("entrada", r["id"], None)
    assert v["ABONO REMESA"]["estado"] == "cobro"  # no se aprende: de qué remesa es se dice cada vez
    h.devolver("F2026-00001", hoy=hoy)  # y un recibo devuelto se marca igual que si el abono se hubiera escrito allí
    assert _cobradas(h, hoy)["F2026-00001"] == ("", 181.5)
    b.deshacer(suya["id"])
    assert h.ver(hoy)["remesas"][0]["abonada"] == "" and _cobradas(h, hoy)["F2026-00002"] == ("", 181.5)
    # el abono que ya se había escrito en «Honorarios» se explica en «Banco» sin tocar nada allí
    h.abonar(r["id"], "2026-02-10", hoy=hoy)
    assert {x["texto"]: x for x in b.ver()["movimientos"]}["ABONO REMESA ADEUDOS"]["abono"]["ya"] is True
    b.abono(suya["id"], r["id"])
    b.deshacer(suya["id"])
    assert h.ver(hoy)["remesas"][0]["abonada"] == "2026-02-10"


def test_el_abono_de_un_solo_recibo_no_es_una_transferencia(h):
    """El banco pone de quién es el adeudo: casado como el cobro de la factura, el recibo que devolviera después no se podía marcar."""
    from facturas.banco import Banco

    h.poner("bar", {"importe": "150", "desde": "2026-01", "direccion": DIR, **DOMICILIADO}, date(2026, 2, 2))
    h.poner_acreedor("ES7921000813610123456789")
    h.emitir([("bar", "2026-01")], date(2026, 2, 2))
    r, b, hoy = h.remesar("2026-02-10", date(2026, 2, 2)), Banco(h.propia()), date(2026, 2, 16)
    from facturas.banco import DE_REMESA

    for texto, es in (("ABONO REM RECIBOS", True), ("ABONO NORMA 19", True), ("ABONO SEPA CORE", True), ("TRANSFERENCIA SEPA FACTURA N 19", False), ("INGRESO C MAYOR 19", False)):
        assert bool(DE_REMESA.search(texto)) is es, texto
    m = _banco(h, "10/02/2026;ABONO ADEUDO BAR INVENTADO F2026-00001;181,50")["ABONO ADEUDO BAR INVENTADO F2026-00001"]
    assert m["estado"] == "cobro" and m["abono"]["remesa"] == r["id"] and "opciones" not in m or m.get("opciones") == []
    b.cobrar(m["id"], ["F2026-00001"])  # buscada a mano, también es el abono
    assert h.ver(hoy)["remesas"][0]["abonada"] == "2026-02-10" and b.ver()["movimientos"][0]["remesa"] == r["id"]
    b.deshacer(m["id"])
    m = _banco(h, "11/02/2026;TRANSFERENCIA BAR INVENTADO F2026-00001;181,50", nombre="otro.csv")["TRANSFERENCIA BAR INVENTADO F2026-00001"]
    assert m["cobra"] == {"F2026-00001": 181.5}  # y una transferencia sí es su cobro, aunque vaya en una remesa


def test_el_abono_del_recibo_que_se_devuelve_no_paga_la_factura(h):
    """Con el abono marcado en «Honorarios» y su entrada sin decir en «Banco», al devolverse el recibo esa entrada, que nombra la factura, la daba por cobrada otra vez."""
    from facturas.banco import Banco

    h.poner("bar", {"importe": "150", "desde": "2026-01", "direccion": DIR, **DOMICILIADO}, date(2026, 2, 2))
    h.poner_acreedor("ES7921000813610123456789")
    h.emitir([("bar", "2026-01")], date(2026, 2, 2))
    r, hoy = h.remesar("2026-02-10", date(2026, 2, 2)), date(2026, 2, 20)
    h.abonar(r["id"], "2026-02-10", hoy=hoy)
    _banco(h, "10/02/2026;ABONO ADEUDO BAR INVENTADO F2026-00001;181,50", "11/02/2026;ABONO ADEUDO BAR INVENTADO;181,50")
    h.devolver("F2026-00001", hoy=hoy)
    v = {m["texto"]: m for m in Banco(h.propia()).ver()["movimientos"]}
    assert _cobradas(h, hoy) == {"F2026-00001": ("", 181.5)} and not any("propuesta" in x for x in h.emitidas(hoy)) and not any(m.get("cobra") or m.get("opciones") for m in v.values())
    assert _banco(h, "19/02/2026;TRANSFERENCIA BAR INVENTADO F2026-00001;181,50", nombre="otro.csv")["TRANSFERENCIA BAR INVENTADO F2026-00001"]["cobra"] == {"F2026-00001": 181.5}


def _tres_recibos(h, hoy=date(2026, 1, 2), cargo="2026-01-07"):
    """Una remesa con dos recibos del bar (la 2 y la 3) y uno de la abogada (la 1)."""
    h.poner("bar", {"importe": "150", "desde": "2025-12", "direccion": DIR, **DOMICILIADO}, hoy)
    h.poner("abogada", {"importe": "300", "desde": "2026-01", "direccion": DIR, "iban": "ES7921000813610123456789", "mandato": "AB-1", "mandato_fecha": "2025-12-01"}, hoy)
    h.poner_acreedor("ES7921000813610123456789")
    h.emitir([(x["clave"], x["periodo"]) for x in h.por_facturar(hoy)], hoy)
    return h.remesar(cargo, hoy)


def test_el_abono_de_la_remesa_se_reparte_entre_sus_clientes(h):
    """En la contabilidad, cada cliente con lo suyo; y lo que abona de facturas de otro trimestre, ya apuntadas en el suyo, no es un ingreso que falte por apuntar en este."""
    from facturas.banco import Banco
    from facturas.cuentas import _entradas
    from facturas.partidas import llevar

    r, b, hoy = _tres_recibos(h), Banco(h.propia()), date(2026, 3, 31)
    m = _banco(h, "07/01/2026;ABONO REMESA;726,00", "09/01/2026;DEVOLUCION RECIBO BAR INVENTADO F2026-00002;-181,50", "15/01/2026;DEVOLUCION RECIBO BAR INVENTADO F2026-00003;-181,50", "30/03/2026;COMISION;-1,00")
    ingresos = [x | {"t": 1} for x in Emision(h.propia()).ingresos(2026)]
    assert round(sum(x["base"] + x["cuota"] for x in ingresos), 2) == 544.5  # la 2 es de diciembre: entra, y vuelve, sin ser de este trimestre

    def falta(*mas):
        return [x for g, x in _entradas([*b.entradas(2026), *mas], 2026, 1, ingresos, b.cargos(2026)) if x.startswith("Al banco han entrado")]
    b.abono(m["ABONO REMESA"]["id"], r["id"])
    assert not falta()
    b.recibo(m["DEVOLUCION RECIBO BAR INVENTADO F2026-00002"]["id"], "F2026-00002", r["id"])
    suyos = lambda: {(p["cuenta"], p["tercero"]): round(p["debe"] - p["haber"], 2) for a in llevar(h.propia(), 2026)["asientos"] if "ABONO REMESA" in a["concepto"] for p in a["apuntes"]}  # noqa: E731
    reparto = {("572", ""): 726, ("430", "00000003A Abogada Inventada"): -363, ("430", "B00000018 Bar Inventado SL"): -363}
    assert suyos() == reparto
    b.recibo(m["DEVOLUCION RECIBO BAR INVENTADO F2026-00003"]["id"], "F2026-00003", r["id"])  # lo que se devuelve después no cambia de quién era lo que entró
    assert suyos() == reparto and _cobradas(h, hoy) == {"F2026-00001": ("2026-01-07", 0), "F2026-00002": ("", 181.5), "F2026-00003": ("", 181.5)}
    # quedan cobrados 363 € de este trimestre, y con 200 € sin apuntar pasan de los 544,50 facturados. Lo devuelto de la de diciembre no se resta otra vez
    otra = {"fecha": "2026-02-10", "texto": "VENTA SIN APUNTAR", "importe": 200, "clase": "cliente", "cobra": {}}
    assert not falta() and "Al banco han entrado 563,00 €" in falta(otra)[0]


def test_el_banco_abona_cada_recibo_por_separado(h):
    """Hay bancos que abonan los recibos uno a uno (o los primeros de cada mandato aparte): se proponen, los dice una persona y, si devuelven alguno, su factura vuelve a deberse."""
    from facturas.banco import Banco

    r, b, hoy = _tres_recibos(h), Banco(h.propia()), date(2026, 1, 20)
    m = _banco(h, "07/01/2026;ABONO ADEUDO BAR INVENTADO F2026-00002;181,50", "07/01/2026;ABONO ADEUDO BAR INVENTADO;181,50", "07/01/2026;ABONO ADEUDO DOMICILIADO;363,00", "12/01/2026;DEVOLUCION RECIBO BAR INVENTADO F2026-00002;-181,50")
    uno, otro, sin_nombre, vuelve = (m[k] for k in ("ABONO ADEUDO BAR INVENTADO F2026-00002", "ABONO ADEUDO BAR INVENTADO", "ABONO ADEUDO DOMICILIADO", "DEVOLUCION RECIBO BAR INVENTADO F2026-00002"))
    assert (uno["estado"], uno["opciones"], otro["opciones"], sin_nombre.get("opciones")) == ("cobro", [["F2026-00002"]], [["F2026-00002"], ["F2026-00003"]], None)
    b.cobrar(uno["id"], ["F2026-00002"])
    b.cobrar(sin_nombre["id"], ["F2026-00001"])
    assert _cobradas(h, hoy) == {"F2026-00001": ("2026-01-07", 0), "F2026-00002": ("2026-01-07", 0), "F2026-00003": ("", 181.5)}
    dicho = next(x for x in b.ver()["movimientos"] if x["id"] == uno["id"])
    assert (dicho["remesa"], dicho["parte"], dicho["reparto"]) == (r["id"], True, {"F2026-00002": 181.5}) and "cobra" not in dicho
    assert next(x for x in b.ver()["movimientos"] if x["id"] == otro["id"])["opciones"] == [["F2026-00003"]]
    with pytest.raises(NoSe, match="ya ha pasado por el banco"):
        h.anular(r["id"])
    # devuelto, se debe otra vez; deshecho, vuelve a estar cobrado; y al quitar lo que se dijo del abono, tampoco
    b.recibo(vuelve["id"], "F2026-00002", r["id"])
    assert _cobradas(h, hoy)["F2026-00002"] == ("", 181.5) and b.ver()["emitidas"]["F2026-00002"]["falta"] == 181.5 and [x["numserie"] for x in h.por_remesar(hoy)] == ["F2026-00002"]
    b.deshacer(vuelve["id"])
    assert _cobradas(h, hoy)["F2026-00002"] == ("2026-01-07", 0)
    for x in (uno, sin_nombre):
        b.deshacer(x["id"])
    assert {q for _, q in _cobradas(h, hoy).values()} == {181.5, 363} and h._todo()["remesas"][0]["por_partes"] == []
    h.anular(r["id"])


def test_lo_que_parece_ya_pagado_se_dice_antes_de_remesarlo(h):
    """Con su transferencia en el extracto y nadie que lo haya dicho, el recibo iba en la remesa como si nada: se le cobraba dos veces."""
    h.poner("bar", {"importe": "150", "desde": "2026-01", "direccion": DIR, **DOMICILIADO}, date(2026, 2, 2))
    h.emitir([("bar", "2026-01"), ("bar", "2026-02")], date(2026, 2, 2))
    m = _banco(h, "04/02/2026;TRANSFERENCIA DE BAR INVENTADO;181,50")["TRANSFERENCIA DE BAR INVENTADO"]
    assert [(x["numserie"], x["propuesta"]["movimiento"]) for x in h.por_remesar(date(2026, 2, 5))] == [("F2026-00001", m["id"]), ("F2026-00002", m["id"])]


def test_la_orden_de_la_remesa_pregunta_por_lo_que_parece_ya_pagado(h, orden):
    hoy = date.today()
    h.poner("bar", {"importe": "150", "desde": f"{hoy:%Y-%m}", "direccion": DIR, **DOMICILIADO})
    h.poner_acreedor("ES7921000813610123456789")
    h.emitir([("bar", f"{hoy:%Y-%m}")])
    _banco(h, f"{hoy:%d/%m/%Y};TRANSFERENCIA DE BAR INVENTADO;181,50")
    remesa = ("remesa", "--fecha", (hoy + timedelta(days=5)).isoformat())
    assert orden(*remesa).startswith("No se ha cambiado nada.") and orden(*remesa, contesta=["no"]) == "No se ha cambiado nada." and not h._todo()["remesas"]
    dice = orden(*remesa, contesta=["sí"])
    assert "parece el cobro de la F" in dice and ": 1 recibo, 181,50 €." in dice and len(h._todo()["remesas"]) == 1


def test_el_recibo_de_una_factura_anulada_tambien_lo_devuelve_el_banco(h):
    r, hoy = _remesa(h), date(2026, 2, 16)
    Emision(h.propia()).anular("F2026-00002")
    m = _banco(h, "12/02/2026;DEVOLUCION RECIBO BAR INVENTADO;-181,50")["DEVOLUCION RECIBO BAR INVENTADO"]
    assert [(x["factura"], x["nombre"]) for x in m["recibos"]] == [("F2026-00001", "Bar Inventado SL"), ("F2026-00002", "Bar Inventado SL")]
    from facturas.banco import Banco

    Banco(h.propia()).recibo(m["id"], "F2026-00002", r["id"])
    assert h.ver(hoy)["remesas"][0]["devueltas"] == ["F2026-00002"]


def test_lo_de_las_remesas_en_para_decidir(h):
    """La devolución de un recibo decía «No casa con ninguna factura», y el abono, que no se sabía qué era."""
    from facturas.para_decidir import ver

    ident = _remesa(h)["id"]
    _banco(h, "10/02/2026;ABONO REMESA;363,00", "12/02/2026;DEVOLUCION RECIBO BAR INVENTADO;-181,50")
    dice = {c["titulo"].split("«")[1][:6]: c["motivos"] for c in ver(h.propia(), date(2026, 2, 16))["cosas"] if c["tipo"] == "banco"}
    assert dice == {"ABONO ": [f"Parece el abono de la remesa {ident}: dilo en «Banco»."], "DEVOLU": ["Parece un recibo de una de tus remesas que ha devuelto el banco: di cuál en «Banco»."]}


def test_el_cobro_propuesto_que_ya_ha_dicho_otra_persona(h):
    """«Es su cobro» en una página abierta de antes no pisa lo que otra persona ha dicho entretanto de esa entrada en «Banco»."""
    import json
    import urllib.request

    from facturas.banco import Banco

    _dos_clientes(h)
    m = _banco(h, "12/01/2027;TRANSFERENCIA DE ABOGADA INVENTADA;363,00")["TRANSFERENCIA DE ABOGADA INVENTADA"]
    p = next(x for x in h.emitidas(ENERO) if x["numserie"] == "F2027-00001")["propuesta"]
    Banco(h.propia()).entrada(m["id"], "propio")
    with _abierta(h.propia()) as url:
        pide = urllib.request.Request(url + "/api/honorarios/del-banco", json.dumps(p).encode(), {"Content-Type": "application/json", "X-Facturas": "1"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(pide)
    assert e.value.code == 409 and "Esto ha cambiado desde que abriste la página" in json.loads(e.value.read())["error"]
    assert Banco(h.propia()).ver()["movimientos"][0]["clase"] == "propio" and _cobradas(h)["F2027-00001"] == ("", 363)


# --- las páginas ---
def test_en_la_pagina_la_cuota_nueva_pregunta_desde_cuando(h, tmp_path):
    """Lo escrito en la fila se guardaba para todos los meses sin preguntar nada; y sin importe se borraba la cuenta del cliente."""
    h.poner("bar", {"importe": "150", "desde": "2026-01", "baja": "2026-03", "direccion": DIR, **DOMICILIADO})
    with _abierta(h.propia()) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/honorarios'), sale = {};
          const fila = () => v.todos('#cuotas tbody tr').filter(x => !x.matches('.pregunta'))[1], casilla = k => fila().querySelector(`[data-k=${k}]`);
          const pregunta = () => v.todos('#cuotas tr.pregunta')[1], guardar = () => v.pulsa(v.boton('Guardar', fila()));
          const sin = () => v.todos('#pendientes tbody tr').map(x => v.dice(x.cells[2]));
          sale.desde = [casilla('desde').value, casilla('baja').value, casilla('mandato_fecha').value];
          await v.pon(casilla('importe'), '165');
          await guardar();
          sale.pregunta = [v.dice(pregunta().querySelector('p')), pregunta().querySelector('select').value, sin()];
          await v.pulsa(v.boton('Todavía no', pregunta()));
          sale.no = [pregunta().hidden, casilla('importe').value, sin()];
          await guardar();
          pregunta().querySelector('select').value = '2026-03';
          await v.pulsa(v.boton('Guardar', pregunta()));
          sale.si = [v.avisos.at(-1), sin(), v.dice(fila().antes), pregunta().hidden];
          await v.pon(casilla('desde'), '2/2026');
          await guardar();
          sale.pierde = [v.dice(pregunta().querySelector('p')), pregunta().querySelector('select')];
          await v.pulsa(v.boton('Todavía no', pregunta()));
          await v.pon(casilla('importe'), '');
          await guardar();
          await v.pulsa(v.boton('Quitar la cuota', pregunta()));
          sale.fuera = [casilla('importe').value, casilla('desde').value, casilla('mandato').value, v.dice('pendientes')];
          return sale;""", url=url)
    siguiente = (date.today().replace(day=1) + timedelta(days=32)).strftime("%Y-%m")
    assert r["desde"] == ["01/2026", "03/2026", "01/12/2025"]
    assert r["pregunta"] == ["¿Desde cuándo se cobran 165,00 € al mes? Lo de antes sigue a 150,00 € al mes.", siguiente, ["150,00"] * 3]
    assert r["no"] == [True, "165", ["150,00"] * 3] and r["si"] == ["Guardado: Bar Inventado SL.", ["150,00", "150,00", "165,00"], "150 € al mes hasta 02/2026", True]
    assert r["pierde"] == ["Con este cambio deja de salir por facturar: enero de 2026 (181,50 €). Si hay que cobrarlo, factúralo antes.", None]
    assert r["fuera"] == ["", "", "BAR-1", "No hay nada por facturar."]


def test_dos_ventanas_con_los_honorarios(h, tmp_path):
    """Cada línea se guarda entera: quien cambiaba el importe con la página de ayer le volvía a poner al cliente la cuenta de antes, y la remesa se cargaba en ella."""
    h.poner("bar", {"importe": "150", "desde": "2026-01", "baja": "2026-02", "direccion": DIR, **DOMICILIADO})
    h.poner_acreedor("ES7921000813610123456789", "CAIXESBBXXX")
    otra = "ES6621000418401234567891"
    with _abierta(h.propia()) as url:
        r = ventanas(tmp_path, """
          const [eva, luis] = [await ventana(url + '/honorarios'), await ventana(url + '/honorarios')], sale = {};
          const fila = v => v.todos('#cuotas tbody tr').filter(x => !x.matches('.pregunta'))[1], casilla = (v, k) => fila(v).querySelector(`[data-k=${k}]`), guardar = v => v.pulsa(v.boton('Guardar', fila(v)));
          await eva.pon(casilla(eva, 'iban'), otra); await guardar(eva);
          sale.eva = eva.avisos.at(-1);
          await luis.pon(casilla(luis, 'concepto'), 'Asesoría fiscal'); await guardar(luis);
          sale.luis = [luis.avisos.at(-1), casilla(luis, 'iban').value, casilla(luis, 'concepto').value];
          const guarda = luis.pulsa(luis.boton('Guardar', fila(luis)), { quieta: false });
          await luis.pon(casilla(luis, 'direccion'), 'Calle Nueva 1, 17002 Girona', { quieta: false });  // lo que se escribe mientras se guarda, tampoco se pierde
          await guarda; await luis.quieta();
          sale.bien = luis.avisos.at(-1);
          sale.mientras = [casilla(luis, 'direccion').value, casilla(luis, 'concepto').value];
          // la cuenta del despacho
          const suya = (v, k) => v.$('acreedor').querySelector(`[name=${k}]`), manda = v => v.document.suceso(v.$('acreedor'), 'submit').then(() => v.quieta());
          await eva.pon(suya(eva, 'iban'), otra); await manda(eva);
          await luis.pon(suya(luis, 'sufijo'), '001'); await manda(luis);
          sale.cuenta = [luis.avisos.at(-1), suya(luis, 'iban').value, suya(luis, 'sufijo').value];
          await manda(luis);
          sale.cuenta_bien = luis.avisos.at(-1);
          // y emitir: lo que se pide es el importe que se ve
          await eva.pon(casilla(eva, 'iva'), '10'); await guardar(eva); await guardar(eva);
          const emitir = async v => { await v.pulsa(v.boton('Emitir', v.$('pendientes'))); await new Promise(x => setTimeout(x, 80)); await v.pulsa(v.boton('Pulsa otra vez', v.$('pendientes')) || v.boton('Emitir', v.$('pendientes'))); };
          await emitir(luis);
          sale.emitir = [luis.avisos.at(-1), luis.todos('#pendientes tbody tr').map(x => luis.dice(x.cells[3]))];
          return sale;""", url=url, otra=otra)
    dice = "se ha cambiado en otra ventana después de abrir esta página, y no se ha hecho nada."
    assert r["eva"] == "Guardado: Bar Inventado SL." == r["bien"] and r["luis"][0].startswith(f"Lo de «Bar Inventado SL» {dice}") and r["luis"][1:] == [otra, "Asesoría fiscal"]
    assert r["mientras"] == ["Calle Nueva 1, 17002 Girona", "Asesoría fiscal"] and h.escrito("bar")["direccion"] == DIR
    assert r["cuenta"][0].startswith(f"La cuenta del despacho {dice}") and r["cuenta"][1:] == [otra, "001"] and r["cuenta_bien"] == "Guardada la cuenta del despacho."
    assert dice in r["emitir"][0] and r["emitir"][1] == ["165,00", "165,00"] and h.emitidas() == []
    assert (h.escrito("bar")["iban"], h.escrito("bar")["concepto"]) == (otra, "Asesoría fiscal") and h._todo()["acreedor"] == {"iban": otra, "bic": "CAIXESBBXXX", "sufijo": "001"}


def test_en_la_pagina_lo_emitido_se_dice_con_sus_nombres(h, tmp_path):
    """Decía «bar 2026-01: F2026-00001 · bar 2026-02: F2026-00002», con la clave del cliente y el periodo como se guardan."""
    h.poner("bar", {"importe": "150", "desde": "2026-01", "baja": "2026-03", "direccion": DIR})
    with _abierta(h.propia()) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/honorarios'), sale = [];
          for (const texto of ['Emitir', 'Emitir las']) {
            const b = v.boton(texto, v.$('pendientes'));
            await v.pulsa(b);
            await new Promise(x => setTimeout(x, 80));
            if (b.isConnected) await v.pulsa(b);
            sale.push(v.avisos.at(-1));
          }
          return [...sale, v.eval(`resultado({ hecho: [{ clave: 'bar', periodo: '2026-04', resultado: 'falta el domicilio del cliente' }], emitidas: [] }, [{ clave: 'bar', periodo: '2026-04', nombre: 'Bar Inventado SL', texto: 'abril de 2026' }])`)];""", url=url)
    año = date.today().year
    assert r == [f"Emitida la F{año}-00001: Bar Inventado SL, enero de 2026.", f"Emitidas 2 facturas, de la F{año}-00002 a la F{año}-00003.",
                 "Sin emitir, Bar Inventado SL, abril de 2026: falta el domicilio del cliente."]


def test_en_la_pagina_devuelto_pide_dos_pulsaciones_y_se_deshace(h, tmp_path):
    r = _remesa(h)
    todo = h._todo()
    todo["remesas"].append({**todo["remesas"][0], "id": "REM-20260202-002", "cargo": (date.today() + timedelta(days=5)).isoformat(), "adeudos": {"F2026-00009": 10}, "clientes": {}})
    h._guardar(todo)
    with _abierta(h.propia()) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/honorarios'), sale = {};
          const linea = n => v.todos('#remesas td > div').find(x => x.textContent.startsWith(n));
          sale.sin_llegar = v.dice(linea('F2026-00009'));
          sale.fichero = v.todos('#remesas a').map(x => x.href);
          const b = v.boton('Devuelto', linea('F2026-00001'));
          await v.seguido(async () => { await v.pulsa(b, { quieta: false }); await v.pulsa(b, { quieta: false }); });  // un doble clic
          sale.uno = [v.dice(linea('F2026-00001')), v.pedido.length];
          await new Promise(x => setTimeout(x, 80));
          await v.pulsa(b);
          sale.dos = [v.dice(linea('F2026-00001')), v.avisos.at(-1), v.dice('remesar').includes('F2026-00001')];
          await v.pulsa(v.boton('Deshacer', linea('F2026-00001')));
          sale.tres = [v.dice(linea('F2026-00001')), v.dice('remesar').includes('F2026-00001')];
          return sale;""", url=url)
    assert r["sin_llegar"] == "F2026-00009" and r["fichero"] == [f"/api/honorarios/remesa/{todo['remesas'][0]['id']}.xml"]  # hasta su día no hay nada que devolver
    assert r["uno"] == ["F2026-00001, Bar Inventado SL Pulsa otra vez: el banco lo ha devuelto", 0]
    assert r["dos"][0] == "F2026-00001, Bar Inventado SL (devuelto) Deshacer" and "vuelve a estar sin cobrar" in r["dos"][1] and r["dos"][2]
    assert r["tres"] == ["F2026-00001, Bar Inventado SL Devuelto", False] and h._todo()["remesas"][0]["devueltas"] == []


def test_en_la_pagina_lo_que_hay_en_el_extracto(h, tmp_path):
    """Lo cobrado según el banco no se escribe en «Honorarios», y lo que parece un cobro se confirma con un botón, aquí o en «Banco»."""
    r_ = _remesa(h)
    h.poner("abogada", {"importe": "300", "desde": "2026-01", "baja": "2026-02", "direccion": DIR}, HOY)
    h.emitir([("abogada", "2026-01"), ("abogada", "2026-02")], HOY)
    _banco(h, "10/02/2026;ABONO REMESA;363,00", "10/03/2026;TRANSFERENCIA DE ABOGADA INVENTADA F2026-00003;363,00", "10/03/2026;TRANSFERENCIA DE ABOGADA INVENTADA;363,00",
           "12/02/2026;DEVOLUCION RECIBO BAR INVENTADO;-181,50")
    with _abierta(h.propia()) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/honorarios'), sale = {}, fila = n => v.todos('#emitidas tbody tr').find(x => x.cells[0].textContent.startsWith(n));
          sale.banco = v.dice(fila('F2026-00003').cells[4]);
          sale.propone = v.dice(fila('F2026-00004').cells[4]);
          await v.pulsa(v.boton('Es su cobro', fila('F2026-00004')));
          sale.luego = [v.avisos.at(-1), v.dice(fila('F2026-00004').cells[4])];
          const w = await ventana(url + '/banco#cobro'), li = t => w.todos('#renglones > li').find(x => x.textContent.includes(t));
          sale.abono = w.dice(li('ABONO REMESA').querySelector('.opcion'));
          await w.pulsa(w.boton('Sí', li('ABONO REMESA')));
          sale.aviso = w.avisos.at(-1);
          await w.pulsa(w.boton('Por mirar'));
          sale.recibos = li('DEVOLUCION').querySelectorAll('.opcion').map(w.dice);
          await w.pulsa(w.boton('Sí, es ese', li('DEVOLUCION')));
          await w.pulsa(w.boton('No llevan factura'));
          sale.devuelto = w.dice(li('DEVOLUCION').querySelector('.opcion'));
          const x = await ventana(url + '/honorarios');
          sale.remesa = x.dice('remesas');
          return sale;""", url=url)
    assert r["banco"] == "10/03/2026, en el banco" and r["propone"].startswith("en el extracto, el 10/03/2026 Es su cobro")
    assert r["luego"] == ["Apuntado: cobrada. Si no era, se deshace en «Banco».", "10/03/2026, en el banco"]
    assert r["abono"] == f"¿Es el abono de la remesa {r_['id']}, de 2 recibos?Sí" and r["aviso"].startswith("Apuntado: sus facturas quedan cobradas en «Honorarios».")
    assert r["recibos"] == [f"¿El banco ha devuelto el recibo de la F2026-0000{n}, Bar Inventado SL (remesa del 10/02/2026)?Sí, es ese" for n in (1, 2)]
    assert r["devuelto"].startswith("Recibo que cobraste a un cliente con una remesa, y lo ha devuelto: F2026-00001, Bar Inventado SL.") and "Verlo en «Honorarios»" in r["devuelto"]
    assert "(devuelto el 12/02/2026, según el banco)" in r["remesa"]


def test_en_la_pagina_los_recibos_de_una_remesa(h, tmp_path):
    """Con la misma cuota para todos, el importe no dice de quién es el recibo que vuelve: se elige en una lista. Lo que el banco abona suelto se ve como parte de la remesa, y del
    recibo de una factura anulada se dice si ya se ha cobrado."""
    h.poner("bar", {"importe": "150", "desde": "2025-11", "baja": "2026-02", "direccion": DIR, **DOMICILIADO}, date(2026, 2, 2))
    h.poner_acreedor("ES7921000813610123456789")
    h.emitir([(x["clave"], x["periodo"]) for x in h.por_facturar(date(2026, 2, 2))], date(2026, 2, 2))
    ident = h.remesar("2026-02-10", date(2026, 2, 2))["id"]
    _banco(h, "10/02/2026;ABONO ADEUDO F2026-00001;181,50", "12/02/2026;DEVOLUCION RECIBO;-181,50", "20/02/2026;TRANSFERENCIA DE BAR INVENTADO;181,50")
    with _abierta(h.propia()) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/banco'), sale = {}, li = t => v.todos('#renglones > li').find(x => x.textContent.includes(t));
          const lista = li('DEVOLUCION').querySelector('.opcion select');
          sale.lista = lista.options.map(o => o.textContent);
          await v.pon(lista, '?');  // volver a «Es el de…» no dice nada
          sale.nada = v.pedido.length;
          await v.pon(lista, '1');
          sale.vuelve = v.avisos.at(-1);
          await v.pulsa(v.boton('Entradas por mirar'));
          await v.pulsa(v.boton('Es esta', li('ABONO ADEUDO')));
          await v.pulsa(v.boton('Entradas ('));
          sale.parte = v.dice(li('ABONO ADEUDO').querySelector('.que'));
          const w = await ventana(url + '/honorarios');
          sale.remesa = w.dice('remesas');
          return sale;""", url=url)
    assert r["lista"] == ["Es el de…", *(f"Bar Inventado SL, F2026-0000{n} (remesa del 10/02/2026)" for n in (1, 2, 3, 4))] and r["nada"] == 0
    assert r["vuelve"].startswith("Apuntado: la F2026-00002 vuelve a estar sin cobrar en «Honorarios».") and h._todo()["remesas"][0]["devueltas"] == ["F2026-00002"]
    assert r["parte"].startswith(f"Abono de parte de la remesa {ident}. Verla en «Honorarios»") and "F2026-00001, Bar Inventado SL" in r["parte"]
    assert "El banco la abona por partes: 1 de 4 recibos" in r["remesa"] and "No la he mandado" not in r["remesa"]


def test_en_la_pagina_la_factura_anulada_que_iba_en_una_remesa(h, tmp_path):
    """Mientras no conste el abono, el recibo puede haberse cobrado o no; después, ya se ha cobrado, y no «si la has mandado al banco»."""
    r_, hoy = _remesa(h), date(2026, 2, 2)
    h.poner("abogada", {"importe": "300", "desde": "2026-02", "baja": "2026-02", "direccion": DIR, **DOMICILIADO, "mandato": "AB-1"}, hoy)
    h.emitir([("abogada", "2026-02")], hoy)
    _banco(h, "03/02/2026;TRANSFERENCIA DE ABOGADA INVENTADA;363,00")
    caso = """
          const e = await ventana(url + '/emitir'), sale = {}, suya = e.boton('Anular', e.uno('#emitidas tr[data-cual="F2026-00002"]'));
          await e.pulsa(suya);
          sale.emitir = [suya.textContent, e.avisos.at(-1)];
          const v = await ventana(url + '/honorarios');
          sale.pendientes = v.dice('pendientes');
          sale.remesas = v.dice('remesas');
          sale.remesar = v.dice(v.todos('#remesar tbody tr')[0]);
          sale.emitidas = v.dice('emitidas');
          return sale;"""
    Emision(h.propia()).anular("F2026-00001")
    with _abierta(h.propia()) as url:
        antes = ventanas(tmp_path, caso, url=url)
        h.abonar(r_["id"], "2026-02-10", hoy=date(2026, 2, 11))
        luego = ventanas(tmp_path, caso, url=url)
        h.emitir([("bar", "2026-01")], hoy)
        nueva = ventanas(tmp_path, caso, url=url)
    ident = r_["id"]
    assert antes["emitir"] == ["Va en una remesa: pulsa otra vez para anularla", f"La F2026-00002 va en la remesa {ident}, con cargo el 10/02/2026. Si ya la has mandado al banco, su recibo se cobra "
                               "aunque anules la factura; si no, anula antes la remesa en «Honorarios» y hazla otra vez."]
    assert luego["emitir"] == ["Su recibo ya se ha cobrado: pulsa otra vez para anularla", f"El recibo de la F2026-00002 se cobró el 10/02/2026 con la remesa {ident}: anular la factura no le devuelve el dinero al cliente."]
    assert f"sigue en la remesa {ident} (cargo el 10/02/2026): si la has mandado al banco" in antes["pendientes"] and "si has mandado esta remesa al banco, su recibo se cobra igual" in antes["remesas"]
    assert f"La F2026-00001, que se anuló, se cobró el 10/02/2026 con la remesa {ident}: este periodo ya está cobrado" in luego["pendientes"] and "está anulada, y su recibo se ha cobrado." in luego["remesas"]
    assert "si no se lo has devuelto, esta ya está pagada, y basta con poner ese día." in nueva["emitidas"] and "si no se lo has devuelto" not in luego["emitidas"]
    assert "Puede que ya la haya pagado: en el extracto hay una entrada de su importe, del 03/02/2026." in antes["remesar"]
