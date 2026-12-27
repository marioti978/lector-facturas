"""Presupuestos (con su PDF y su paso a factura) y facturas que se repiten (lo que toca emitir en cada periodo)."""

from datetime import date

import pytest

from facturas.bandeja import Bandeja
from facturas.emitir import Emision, NoSePuede
from facturas.presupuestos import Presupuestos

HOY = date(2026, 12, 17)
CLIENTE = {"nombre": "Empresa Inventada SL", "nif": "B00000018", "direccion": "Calle Ficticia 2, 28001 Madrid"}
DATOS = {"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Reforma del local", "cantidad": "1", "precio": "1000", "tipo": 21},
                                                     {"concepto": "Material", "cantidad": 2, "precio": "50", "tipo": 10}]}


@pytest.fixture
def p(tmp_path):
    b = Bandeja(tmp_path / "carpeta")
    b.negocio = {"nombre": "Bar de Ejemplo", "nif": "00000001R"}
    Emision(b).ajustes = {"direccion": "Calle Inventada 1, 17190 Salt"}
    return Presupuestos(b)


def test_presupuesto_y_su_factura(p):
    n = p.crear(DATOS, hoy=HOY)
    assert n == "P2026-00001" and p.crear(DATOS, hoy=HOY) == "P2026-00002"
    x = p.todos(HOY)[-1]
    assert x["numero"] == n and x["estado"] == "pendiente" and x["validez"] == "2027-01-16" and x["total"] == 1320.0 and x["cliente"] == CLIENTE["nombre"]
    assert not p.todos(date(2027, 2, 1))[-1]["caducado"] is False  # pasado el plazo, caducado
    pdf = p.pdf(n, HOY)
    assert pdf.startswith(b"%PDF") and b"PRESUPUESTO" in pdf and b"P2026-00001" in pdf and b"VERI*FACTU" not in pdf
    # se cambia mientras no esté facturado; lo malo no se guarda
    p.cambiar(n, {**DATOS, "lineas": DATOS["lineas"][:1]}, hoy=HOY)
    assert p.todos(HOY)[-1]["total"] == 1210.0
    with pytest.raises(NoSePuede):
        p.cambiar(n, {**DATOS, "lineas": []}, hoy=HOY)
    p.marcar(n, "rechazado")
    with pytest.raises(NoSePuede):
        p.facturar(n, hoy=HOY)  # rechazado: antes hay que aceptarlo
    p.marcar(n, "aceptado")
    f = p.facturar(n, hoy=HOY)
    assert f["numserie"] == "F2026-00001" and f["total"] == 1210.0 and f["destinatario"]["nif"] == CLIENTE["nif"]
    x = next(y for y in p.todos(HOY) if y["numero"] == n)
    assert x["estado"] == "facturado" and x["factura"] == "F2026-00001"
    for hacer in (lambda: p.facturar(n, hoy=HOY), lambda: p.borrar(n), lambda: p.marcar(n, "pendiente"), lambda: p.cambiar(n, DATOS, hoy=HOY)):
        with pytest.raises(NoSePuede):
            hacer()
    p.borrar("P2026-00002")
    assert [y["numero"] for y in p.todos(HOY)] == [n]
    with pytest.raises(NoSePuede):
        p.crear({**DATOS, "tipo": "F1", "cliente": {}}, hoy=HOY)  # una completa necesita el cliente


def test_facturas_que_se_repiten(p):
    cuota = {"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cuota de mantenimiento", "precio": "100", "tipo": 21}], "retencion": "15"}
    i = p.poner_recurrente("Mantenimiento", cuota, "mensual", "2026-10-15", hoy=HOY)
    toca = p.por_emitir(HOY)
    assert [x["periodo"] for x in toca] == ["2026-10", "2026-11", "2026-12"]
    octubre = toca[0]["datos"]
    assert octubre["lineas"][0]["concepto"] == "Cuota de mantenimiento, octubre de 2026" and octubre["fecha_operacion"] == "2026-10-31"
    assert "fecha_operacion" not in toca[2]["datos"]  # el mes en curso: la operación es hoy
    hecho = p.emitir_recurrentes([(i, "2026-10"), (i, "2026-11"), (i, "2026-10")], HOY)
    assert [h[2] for h in hecho[:2]] == ["F2026-00001", "F2026-00002"] and "no está por emitir" in hecho[2][2]
    assert [x["periodo"] for x in p.por_emitir(HOY)] == ["2026-12"]
    f = Emision(p.b).factura("F2026-00001")
    assert f["retencion"]["importe"] == 15.0 and f["fecha_operacion"] == "2026-10-31"
    with pytest.raises(NoSePuede):  # con algo emitido, cada cuánto no cambia
        p.poner_recurrente("Mantenimiento", cuota, "trimestral", "2026-10-15", ident=i, hoy=HOY)
    # hasta una fecha; trimestral; sin el periodo en el concepto
    p.poner_recurrente("Mantenimiento", cuota, "mensual", "2026-10-15", "2026-11-30", ident=i, hoy=HOY)
    assert p.por_emitir(HOY) == []
    j = p.poner_recurrente("Iguala", cuota, "trimestral", "2026-01-01", con_periodo=False, hoy=HOY)
    toca = [x for x in p.por_emitir(HOY) if x["id"] == j]
    assert [x["periodo"] for x in toca] == ["2026-1T", "2026-2T", "2026-3T", "2026-4T"] and toca[0]["datos"]["lineas"][0]["concepto"] == "Cuota de mantenimiento"
    # quitar: con algo emitido se desactiva; sin nada, se borra
    assert p.quitar_recurrente(i) == "desactivada" and p.quitar_recurrente(j) == "borrada"
    assert [r["activa"] for r in p.recurrentes()] == [False] and p.por_emitir(HOY) == []
    for mal in (("", cuota, "mensual", "2026-01-01"), ("X", cuota, "semanal", "2026-01-01"), ("X", cuota, "mensual", "ayer"),
                ("X", {**cuota, "lineas": []}, "mensual", "2026-01-01")):
        with pytest.raises(NoSePuede):
            p.poner_recurrente(*mal, hoy=HOY)


CUOTA = {"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Cuota de mantenimiento", "precio": "100", "tipo": 21}]}


def test_volver_a_una_copia_no_deja_facturar_otra_vez(p):
    """Las tablas de presupuestos y de periodos emitidos vuelven atrás con una copia; las facturas, no. Antes, el presupuesto volvía a
    estar pendiente y el periodo «por emitir», y se facturaban los dos otra vez. Ahora lo dice la propia factura."""
    from facturas import copias

    n = p.crear(DATOS, hoy=HOY)
    i = p.poner_recurrente("Mantenimiento", CUOTA, "mensual", "2026-11-01", hoy=HOY)
    copia = copias.hacer(p.b, "antes de facturar")
    assert p.facturar(n, hoy=HOY)["origen"] == {"presupuesto": n}
    assert [h[2] for h in p.emitir_recurrentes([(i, "2026-11")], HOY)] == ["F2026-00002"]
    copias.volver(p.b, copia)
    x = p.todos(HOY)[0]
    assert (x["estado"], x["factura"]) == ("facturado", "F2026-00001") and [y["periodo"] for y in p.por_emitir(HOY)] == ["2026-12"]
    with pytest.raises(NoSePuede, match="ya está facturado en la F2026-00001"):
        p.facturar(n, hoy=HOY)
    assert "no está por emitir" in p.emitir_recurrentes([(i, "2026-11")], HOY)[0][2]
    for hacer in (lambda: p.borrar(n), lambda: p.cambiar(n, DATOS, hoy=HOY), lambda: p.poner_recurrente("Mantenimiento", CUOTA, "trimestral", "2026-11-01", ident=i, hoy=HOY)):
        with pytest.raises(NoSePuede):
            hacer()
    assert p.quitar_recurrente(i) == "desactivada" and len(Emision(p.b).todas()) == 2
    # y aunque alguien llegue a pedirlo (dos pantallas a la vez, otra orden), al numerarla se mira que no haya otra con ese origen
    with pytest.raises(NoSePuede, match="ya está facturado en la F2026-00002"):
        Emision(p.b).emitir(CUOTA, HOY, origen={"recurrente": i, "periodo": "2026-11"})


def test_lo_que_se_creo_despues_de_la_copia_no_presta_su_numero(p):
    """Al volver a una copia desaparecen el presupuesto y la factura que se repite creados después, pero no las facturas que salieron
    de ellos: su número no se da a otros, que heredarían esas facturas."""
    from facturas import copias

    copia = copias.hacer(p.b, "vacía")
    n = p.crear(DATOS, hoy=HOY)
    i = p.poner_recurrente("Mantenimiento", CUOTA, "mensual", "2026-11-01", hoy=HOY)
    p.facturar(n, hoy=HOY)
    p.emitir_recurrentes([(i, "2026-11")], HOY)
    copias.volver(p.b, copia)
    assert p.todos(HOY) == [] and p.recurrentes() == []
    otro = p.crear(DATOS, hoy=HOY)
    j = p.poner_recurrente("Otra cuota", CUOTA, "mensual", "2026-11-01", hoy=HOY)
    assert (otro, j) == ("P2026-00002", i + 1)
    assert p.todos(HOY)[0]["estado"] == "pendiente" and [x["periodo"] for x in p.por_emitir(HOY)] == ["2026-11", "2026-12"]


def test_anulada_la_factura_se_puede_facturar_otra_vez(p):
    """Una factura anulada es que no debió emitirse: el presupuesto y el periodo de los que salió vuelven a poder facturarse (antes
    quedaban «facturados» para siempre con una factura que no cuenta)."""
    n = p.crear(DATOS, hoy=HOY)
    i = p.poner_recurrente("Mantenimiento", CUOTA, "mensual", "2026-12-01", hoy=HOY)
    e = Emision(p.b)
    e.anular(p.facturar(n, hoy=HOY)["numserie"])
    e.anular(p.emitir_recurrentes([(i, "2026-12")], HOY)[0][2])
    x = p.todos(HOY)[0]
    assert (x["estado"], x["factura"]) == ("aceptado", "") and [y["periodo"] for y in p.por_emitir(HOY)] == ["2026-12"]
    assert p.facturar(n, hoy=HOY)["numserie"] == "F2026-00003" and p.emitir_recurrentes([(i, "2026-12")], HOY)[0][2] == "F2026-00004"
    assert p.todos(HOY)[0]["factura"] == "F2026-00003" and p.por_emitir(HOY) == [] and p.recurrentes()[0]["emitidas"] == {"2026-12": "F2026-00004"}


def test_lo_facturado_antes_de_llevar_el_origen_sigue_por_las_tablas(p):
    """Las facturas emitidas con versiones anteriores no dicen de dónde salieron: vale lo apuntado en las tablas, como hasta ahora."""
    n = p.crear(DATOS, hoy=HOY)
    i = p.poner_recurrente("Mantenimiento", CUOTA, "mensual", "2026-12-01", hoy=HOY)
    e = Emision(p.b)
    f, g = e.emitir(DATOS, HOY), e.emitir(CUOTA, HOY)  # como las emitía antes: sin origen
    with p.b._db() as db:
        db.execute("UPDATE presupuestos SET estado = 'facturado', factura = ? WHERE numero = ?", (f["numserie"], n))
        db.execute("INSERT INTO recurrentes_emitidas (id, periodo, numserie) VALUES (?,?,?)", (i, "2026-12", g["numserie"]))
    assert p.todos(HOY)[0]["factura"] == f["numserie"] and p.por_emitir(HOY) == []
    with pytest.raises(NoSePuede, match="ya está facturado"):
        p.facturar(n, hoy=HOY)
    e.anular(f["numserie"]), e.anular(g["numserie"])
    assert p.todos(HOY)[0]["estado"] == "aceptado" and [y["periodo"] for y in p.por_emitir(HOY)] == ["2026-12"]


def test_pantalla(p):
    import http.client
    import json
    import threading

    from facturas.pantalla import servidor

    s = servidor(p.b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(metodo, ruta, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1"})
        r = c.getresponse()
        crudo = r.read()
        return r.status, json.loads(crudo) if "json" in r.headers["Content-Type"] else crudo

    try:
        factura = {**DATOS, "lineas": [{"concepto": "Reforma", "cantidad": "1", "precio": "1.000,00", "tipo": "21"}]}
        codigo, r = pedir("POST", "/api/emitir/presupuesto", {"factura": factura})
        assert codigo == 200 and r["hecha"].startswith("P20") and r["presupuestos"][0]["total"] == 1210.0
        n = r["hecha"]
        assert pedir("GET", f"/api/emitir/presupuesto/{n}")[1].startswith(b"%PDF")
        assert pedir("GET", "/api/emitir/presupuesto/P2026-99999")[0] == 404
        assert pedir("POST", "/api/emitir/presupuesto", {"factura": {**factura, "lineas": []}})[0] == 409
        assert pedir("POST", "/api/emitir/presupuesto-estado", {"numero": n, "estado": "aceptado"})[1]["presupuestos"][0]["estado"] == "aceptado"
        codigo, r = pedir("POST", "/api/emitir/presupuesto-facturar", {"numero": n})
        assert codigo == 200 and r["hecha"].endswith("-00001") and r["presupuestos"][0]["estado"] == "facturado"
        codigo, r = pedir("POST", "/api/emitir/recurrente", {"nombre": "Cuota", "factura": factura, "periodo": "mensual", "desde": "2026-01-01"})
        assert codigo == 200 and r["recurrentes"][0]["nombre"] == "Cuota" and r["por_emitir"] and "datos" not in r["por_emitir"][0]
        primero = r["por_emitir"][0]
        codigo, r = pedir("POST", "/api/emitir/recurrentes-emitir", {"cuales": [[primero["id"], primero["periodo"]]]})
        assert codigo == 200 and r["hecho"][0][2].startswith("F20") and primero["periodo"] not in [x["periodo"] for x in r["por_emitir"]]
        assert pedir("POST", "/api/emitir/recurrente-quitar", {"id": primero["id"]})[1]["recurrentes"][0]["activa"] is False
    finally:
        s.shutdown()
        s.server_close()


def test_en_produccion_la_orden_de_repetir_abre_antes_el_certificado_y_envia(p, monkeypatch):
    """Desde un terminal, «repetir --todas» emitía en producción sin certificado y dejaba los registros «para enviar», cuando allí cada
    registro sale a la AEAT en el momento (lo que ya exigía la pantalla). Ahora, sin certificado no emite nada; con él, lo abre antes de
    emitir y envía al acabar."""
    import sys
    import urllib.request

    from facturas import declaracion
    from facturas import verifactu as vf
    from facturas.__main__ import main

    monkeypatch.setattr(declaracion, "suscrita", lambda p=None: {"fecha": "19/12/2026", "lugar": "Ninguna"})
    Emision(p.b).ajustes = {"entorno": "produccion"}
    p.poner_recurrente("Mantenimiento", CUOTA, "mensual", "2026-10-01", "2026-10-31", hoy=HOY)
    orden = ["facturas", "emitidas", str(p.b.carpeta), "repetir", "--todas"]
    monkeypatch.setattr(sys, "argv", orden)
    with pytest.raises(SystemExit) as fin:
        main()
    assert "No se ha emitido nada" in str(fin.value) and Emision(p.b).todas() == []
    pasos = []

    def contexto(certificado, clave, contraseña=None):
        pasos.append(("certificado", len(Emision(p.b).todas())))
        return object()

    class Contesta:
        def __init__(self, numero):
            self.numero = numero

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return ("<Envelope><Body><RespuestaRegFactuSistemaFacturacion><TiempoEsperaEnvio>60</TiempoEsperaEnvio><EstadoEnvio>Correcto"
                    f"</EstadoEnvio><RespuestaLinea><IDFactura><NumSerieFactura>{self.numero}</NumSerieFactura></IDFactura><Operacion>"
                    "<TipoOperacion>Alta</TipoOperacion></Operacion><EstadoRegistro>Correcto</EstadoRegistro></RespuestaLinea>"
                    "</RespuestaRegFactuSistemaFacturacion></Body></Envelope>").encode()

    def urlopen(peticion, **k):
        pasos.append(("envío", len(Emision(p.b).todas())))
        return Contesta(peticion.data.split(b"NumSerieFactura>")[1].split(b"<")[0].decode())

    monkeypatch.setattr(vf, "contexto", contexto)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(sys, "argv", [*orden, "--certificado", "cert.pem", "--clave", "clave.pem"])
    main()
    assert pasos == [("certificado", 0), ("envío", 1)]  # el certificado, antes de emitir; el envío, con la factura ya emitida
    assert [f["envio"] for f in Emision(p.b).todas()] == ["Correcto"] and p.por_emitir(HOY) == []


def test_un_presupuesto_pide_solo_el_nombre(p):
    """No es una factura: a quien aún no es cliente se le hace con su nombre, y lo que la factura sí pide se escribe al facturarlo."""
    ana = {"tipo": "F1", "cliente": {"nombre": "Cafetería Nueva (Ana)", "nif": "", "direccion": ""}, "lineas": [{"concepto": "Diseño de la carta", "precio": "450", "tipo": "21"}]}
    n = p.crear(ana, hoy=HOY)
    x, = p.todos(HOY)
    assert (x["cliente"], x["total"], x["estado"]) == ("Cafetería Nueva (Ana)", 544.5, "pendiente") and "NIF español válido" in x["falta"]
    pdf = p.pdf(n, HOY)
    assert b"Cliente: Cafeter\xeda Nueva \\(Ana\\)" in pdf and b"(NIF )" not in pdf
    with pytest.raises(NoSePuede, match="NIF"):
        p.facturar(n, hoy=HOY)
    p.cambiar(n, ana | {"cliente": CLIENTE | {"nombre": "Ana Inventada", "direccion": ""}}, hoy=HOY)
    assert "domicilio" in p.todos(HOY)[0]["falta"]
    p.cambiar(n, ana | {"cliente": CLIENTE | {"nombre": "Ana Inventada"}}, hoy=HOY)
    assert p.todos(HOY)[0]["falta"] == "" and p.facturar(n, hoy=HOY)["total"] == 544.5
    # de otro país también, con su nombre; lo que se escribe tiene que ser bueno, y sin nombre o sin concepto no hay presupuesto
    p.crear(ana | {"cliente": {"nombre": "Meubles Imaginaires SARL", "pais": "FR"}, "lineas": [{"concepto": "Mesa", "precio": 100, "tipo": 0, "causa": "E5"}]}, hoy=HOY)
    for cambia, dice in (({"cliente": {"nombre": " "}}, "basta su nombre"), ({"cliente": {"nombre": "Ana", "nif": "B00000019"}}, "NIF español válido"),
                         ({"cliente": {"nombre": "Meubles", "pais": "FR", "nif": "FR11123456789"}}, "no es válido en FR"), ({"lineas": [{"concepto": "", "precio": 5, "tipo": 21}]}, "qué se ofrece")):
        with pytest.raises(NoSePuede, match=dice):
            p.crear(ana | cambia, hoy=HOY)
    with pytest.raises(NoSePuede, match="NIF"):  # una factura que se repite sí lo pide todo
        p.poner_recurrente("Cuota", ana, "mensual", "2026-12-01", hoy=HOY)


def test_un_presupuesto_con_el_iva_dentro_se_factura_por_lo_mismo(p):
    n = p.crear(DATOS | {"con_iva": True, "lineas": [{"concepto": "Clase", "precio": "100", "tipo": 21}]}, hoy=HOY)
    assert p.todos(HOY)[0]["total"] == 100 and p.facturar(n, hoy=HOY)["total"] == 100
    # y el de una venta por la ventanilla única, con el IVA del otro país
    marie = {"nombre": "Marie Inventée", "nif": "FR-ID-1", "pais": "FR", "direccion": "1 rue Fausse, 75001 Paris"}
    p.crear({"tipo": "F1", "cliente": marie, "oss": {"clase": "bienes", "pais": "FR"}, "lineas": [{"concepto": "Aceite", "precio": 100, "tipo": 20}]}, hoy=HOY)
    assert p.todos(HOY)[0]["total"] == 120


def test_lo_raro_de_un_presupuesto_o_de_una_que_se_repite_se_pregunta(p, monkeypatch):
    import http.client
    import json
    import threading

    from facturas.pantalla import servidor

    sin_iva = DATOS | {"lineas": [{"concepto": "Diseño", "precio": "100", "tipo": "0", "causa": "N2"}]}
    n, i = p.crear(sin_iva), p.poner_recurrente("Iguala", sin_iva, "mensual", date.today().replace(day=1).isoformat())
    periodo = p.por_emitir()[-1]["periodo"]
    assert "es de España" in p.por_emitir()[-1]["raro"][0]
    s = servidor(p.b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(que, cuerpo):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("POST", "/api/emitir/" + que, json.dumps(cuerpo), {"X-Facturas": "1"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    try:
        for que, cuerpo in (("presupuesto-facturar", {"numero": n}), ("recurrentes-emitir", {"cuales": [[i, periodo]]})):
            codigo, r = pedir(que, cuerpo)
            assert codigo == 409 and "es de España" in r["raro"][0], que
        assert Emision(p.b).todas() == []
        assert pedir("presupuesto-facturar", {"numero": n, "seguro": True})[0] == 200 and pedir("recurrentes-emitir", {"cuales": [[i, periodo]], "seguro": True})[0] == 200
        assert len(Emision(p.b).todas()) == 2
    finally:
        s.shutdown()
        s.server_close()
