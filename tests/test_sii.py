"""Suministro Inmediato de Información (SII): registros de facturas expedidas y recibidas según los esquemas de la AEAT (versión 1.1), plazos,
lo pendiente (alta, modificación y baja) y lo apuntado de cada envío."""

import shutil
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

import pytest

from facturas import sii as S
from facturas.bandeja import Bandeja
from medicion.casos import CASOS, _modulo

sys.path.insert(0, str(CASOS))
ESQUEMAS = Path(__file__).parent.parent / "docs/sii"
hay_xmllint = pytest.mark.skipif(
    not shutil.which("xmllint"), reason="hace falta xmllint"
)


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("ue")
    _modulo("ue_verifactu").crear(m)
    b = Bandeja(m)
    h = b.hoja(2026)
    h["datos"]["sii"] = "1"
    b.guardar_hoja(2026, h)
    return m


@pytest.fixture
def b(tmp_path, molde):
    return Bandeja(shutil.copytree(molde, tmp_path / "ue"))


def valida(xml, tmp_path):
    f = tmp_path / "lote.xml"
    f.write_bytes(xml)
    r = subprocess.run(
        ["xmllint", "--nonet", "--noout", "--schema", ESQUEMAS / "SuministroLR.xsd", f],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr


def texto(e, ruta):
    return e.findtext(
        ruta.replace("sii:", f"{{{S.SII}}}").replace("lr:", f"{{{S.SIILR}}}")
    )


def test_plazos():
    assert S.festivos(2026) >= {
        date(2026, 4, 3),
        date(2026, 12, 25),
        date(2026, 12, 8),
    }  # Viernes Santo de 2026: 3 de abril
    assert S.habiles(date(2026, 12, 19), 4) == date(
        2026, 12, 24
    )  # del sábado: lunes a jueves
    assert S.habiles(date(2026, 12, 22), 4) == date(
        2026, 12, 29
    )  # salta el 25 y el fin de semana
    assert S.habiles(date(2026, 4, 1), 4) == date(2026, 4, 8)  # salta el Viernes Santo
    # nunca después del día 15 del mes siguiente al periodo
    assert S.plazo("R", "2026-03-31", (2026, 3)) == date(2026, 4, 7)
    assert S.plazo("R", "2026-04-14", (2026, 3)) == date(2026, 4, 15)


def test_identidad():
    assert S.identidad("00000001R") == ("NIF", "00000001R")
    assert S.identidad("ES00000001R") == ("NIF", "00000001R")
    assert S.identidad("FR05987654321") == (
        "IDOtro",
        [("CodigoPais", "FR"), ("IDType", "02"), ("ID", "FR05987654321")],
    )
    assert S.identidad("EL123456789")[1][0] == ("CodigoPais", "GR")
    assert S.identidad("XI123456789") == (
        "IDOtro",
        [("IDType", "02"), ("ID", "XI123456789")],
    )
    assert S.identidad("123-45-6789", "US") == (
        "IDOtro",
        [("CodigoPais", "US"), ("IDType", "04"), ("ID", "123456789")],
    )
    assert S.identidad("123456789") is None and S.identidad("") is None


@hay_xmllint
def test_lotes_cumplen_el_esquema(b, tmp_path):
    su = S.Suministro(b)
    p = su.pendiente(2026)
    assert not p["A1"] and not p["baja"] and not p["bloqueados"]
    titular = {"nombre": b.negocio["nombre"], "nif": b.negocio["nif"]}
    for libro in "ER":
        regs = [r for r in p["A0"] if r["libro"] == libro]
        assert regs
        valida(ET.tostring(S.lote(libro, titular, regs)), tmp_path)
        valida(ET.tostring(S.lote(libro, titular, regs, "A1")), tmp_path)
        valida(ET.tostring(S.baja(libro, titular, regs)), tmp_path)


def test_expedidas(b):
    regs = {
        r["numero"]: r
        for r in S.Suministro(b).pendiente(2026)["A0"]
        if r["libro"] == "E"
    }
    lote = S.lote("E", {"nombre": "X", "nif": b.negocio["nif"]}, list(regs.values()))
    por = {
        texto(x, "lr:IDFactura/sii:NumSerieFacturaEmisor"): x
        for x in lote.iter(f"{{{S.SIILR}}}RegistroLRFacturasEmitidas")
    }
    # entrega intracomunitaria: contraparte con su NIF-IVA y desglose por tipo de operación, como entrega exenta E5
    e5 = por["F2026-00006"]
    assert texto(e5, "lr:FacturaExpedida/sii:Contraparte/sii:IDOtro/sii:IDType") == "02"
    assert (
        texto(
            e5,
            "lr:FacturaExpedida/sii:TipoDesglose/sii:DesgloseTipoOperacion/sii:Entrega/sii:Sujeta/sii:Exenta/sii:DetalleExenta/sii:CausaExencion",
        )
        == "E5"
    )
    assert texto(e5, "sii:PeriodoLiquidacion/sii:Periodo") == "09"
    # servicio a una empresa de la UE: no sujeto por las reglas de localización, como prestación de servicios
    n2 = por["F2026-00004"]
    assert (
        texto(
            n2,
            "lr:FacturaExpedida/sii:TipoDesglose/sii:DesgloseTipoOperacion/sii:PrestacionServicios/sii:NoSujeta/sii:ImporteTAIReglasLocalizacion",
        )
        == "1500.00"
    )
    # rectificativa por diferencias, con la factura que rectifica
    r = por["R2026-00001"]
    assert (
        texto(r, "lr:FacturaExpedida/sii:TipoFactura") == "R1"
        and texto(r, "lr:FacturaExpedida/sii:TipoRectificativa") == "I"
    )
    assert texto(
        r,
        "lr:FacturaExpedida/sii:FacturasRectificadas/sii:IDFacturaRectificada/sii:NumSerieFacturaEmisor",
    )
    # cliente español: desglose a nivel de factura, con el NIF
    f = por["F2026-00007"]
    assert texto(f, "lr:FacturaExpedida/sii:Contraparte/sii:NIF") == "B00011833"
    assert (
        texto(
            f,
            "lr:FacturaExpedida/sii:TipoDesglose/sii:DesgloseFactura/sii:Sujeta/sii:NoExenta/sii:DesgloseIVA/sii:DetalleIVA/sii:CuotaRepercutida",
        )
        == "1890.00"
    )
    assert texto(f, "lr:FacturaExpedida/sii:ImporteTotal") == "10890.00"
    # simplificada: sin contraparte
    t = por["T2026-00001"]
    assert (
        texto(t, "lr:FacturaExpedida/sii:TipoFactura") == "F2"
        and texto(t, "lr:FacturaExpedida/sii:Contraparte/sii:NombreRazon") is None
    )


def test_recibidas(b):
    with b._db() as db:  # el día en que entró cada factura en el programa (su registro contable); la base guarda la hora en UTC
        db.execute("UPDATE facturas SET leida = '2026-02-03 12:00:00'")
    regs = {
        r["numero"]: r
        for r in S.Suministro(b).pendiente(2026)["A0"]
        if r["libro"] == "R"
    }
    lote = S.lote("R", {"nombre": "X", "nif": b.negocio["nif"]}, list(regs.values()))
    por = {
        texto(x, "lr:IDFactura/sii:NumSerieFacturaEmisor"): x
        for x in lote.iter(f"{{{S.SIILR}}}RegistroLRFacturasRecibidas")
    }
    # adquisición intracomunitaria: clave 09, el proveedor con su NIF-IVA y el IVA que se autorrepercute en el desglose
    aib = por["MF-0126"]
    assert (
        texto(aib, "lr:FacturaRecibida/sii:ClaveRegimenEspecialOTrascendencia") == "09"
    )
    assert (
        texto(aib, "lr:IDFactura/sii:IDEmisorFactura/sii:IDOtro/sii:ID")
        == "PT123456789"
    )
    assert (
        texto(
            aib,
            "lr:FacturaRecibida/sii:DesgloseFactura/sii:DesgloseIVA/sii:DetalleIVA/sii:CuotaSoportada",
        )
        == "420.00"
    )
    assert texto(aib, "lr:FacturaRecibida/sii:CuotaDeducible") == "420.00"
    # bien de inversión, marcado
    inv = por["MF-26-0201"]
    assert (
        texto(
            inv,
            "lr:FacturaRecibida/sii:DesgloseFactura/sii:DesgloseIVA/sii:DetalleIVA/sii:BienInversion",
        )
        == "S"
    )
    # la fecha de registro contable es el día en que la factura entró en el programa, no la de la factura (1 de febrero), y desde él
    # corren los cuatro días hábiles (el 7 y el 8 son sábado y domingo)
    assert texto(inv, "lr:FacturaRecibida/sii:FechaRegContable") == "03-02-2026"
    assert regs["MF-26-0201"]["plazo"] == "2026-02-09"
    assert regs["MF-26-0201"]["periodo"] == (2026, 2)


def test_un_caracter_de_control_no_estropea_el_envio():
    """El nombre de un proveedor sacado de un PDF puede traer uno, que no se ve y un XML no admite: con él no se leía el envío entero."""
    raiz = ET.Element("lote")
    S._poner(raiz, [("NombreRazon", "Bar\x0bInventado\x02 SL"), ("IDFactura", [("NIF", "B00000018")])])
    assert "Bar Inventado  SL" in ET.tostring(ET.fromstring(ET.tostring(raiz)), encoding="unicode")


def test_lo_que_no_se_puede_mandar():
    ingresos = [
        {
            "t": 1,
            "fecha": "2026-01-31",
            "numero": "Z-01",
            "hasta": "",
            "nif": "",
            "nombre": "",
            "base": 5000.0,
            "tipo": 10,
            "cuota": 500.0,
            "de": "Ingresos del 1T, línea 1",
        },
        {
            "t": 1,
            "fecha": "2026-01-31",
            "numero": "",
            "hasta": "",
            "nif": "",
            "nombre": "",
            "base": 50.0,
            "tipo": 10,
            "cuota": 5.0,
            "de": "Ingresos del 1T, línea 2",
        },
    ]
    regs, sin = S.emitidas(ingresos, {}, "00000001R")
    assert sin == ["Ingresos del 1T, línea 2"]
    assert (
        regs[0]["bloquea"] and "Hasta" in regs[0]["avisos"][0]
    )  # un asiento resumen necesita el último número
    p = S.pendientes(regs, [])
    assert p["bloqueados"] == regs and not p["A0"]
    # el motivo, una vez aunque sean varias (un bar con un cierre de caja al mes lo veía doce veces)
    assert S.sin_poder_mandar(regs) == [f"La factura {regs[0]['numero']} (facturas expedidas) no se puede mandar: {regs[0]['avisos'][0]}"]
    muchas = [regs[0] | {"numero": f"Z-{n}"} for n in range(1, 15)] + [regs[0] | {"numero": "R-1", "nombre": "Sur", "avisos": ["Le falta el NIF."]}]
    juntas, suelta = S.sin_poder_mandar(muchas)
    assert juntas == f"14 facturas no se pueden mandar: {regs[0]['avisos'][0]} Son: " + ", ".join(f"Z-{n}" for n in range(1, 13)) + " y 2 más."
    assert suelta == "La factura R-1 (Sur) no se puede mandar: Le falta el NIF."
    ingresos[0]["hasta"] = "Z-31"
    regs, _ = S.emitidas(ingresos[:1], {}, "00000001R")
    assert (
        not regs[0]["bloquea"]
        and dict(regs[0]["contenido"][0][1])["NumSerieFacturaEmisorResumenFin"]
        == "Z-31"
    )


def _fila(r, accion, estado, codigo="", periodo=None):
    periodo = periodo or r["periodo"]
    return {
        "libro": r["libro"],
        "accion": accion,
        "nif": r["nif"],
        "numero": r["numero"],
        "fecha": r["fecha"],
        "ejercicio": periodo[0],
        "periodo": periodo[1],
        "nombre": r["nombre"],
        "huella": r["huella"],
        "estado": estado,
        "codigo": codigo,
    }


def test_pendientes():
    ingresos = [
        {
            "t": 1,
            "fecha": "2026-02-10",
            "numero": n,
            "hasta": "",
            "nif": "B00000018",
            "nombre": "Cliente SL",
            "base": 100.0,
            "tipo": 21,
            "cuota": 21.0,
            "de": "",
        }
        for n in ("A-1", "A-2", "A-3")
    ]
    regs, _ = S.emitidas(ingresos, {}, "00000001R")
    assert len(S.pendientes(regs, [])["A0"]) == 3
    filas = [
        _fila(regs[0], "A0", "Correcto"),
        _fila(regs[1], "A0", "Incorrecto", "1104"),
        _fila(regs[2], "A0", "Incorrecto", "3000"),
    ]
    p = S.pendientes(regs, filas)
    assert (
        p["al_dia"] == 1
        and [r["numero"] for r in p["A0"]] == ["A-2"]
        and [r["numero"] for r in p["A1"]] == ["A-3"]
    )
    # cambia el importe de la primera: modificación; desaparece la segunda aceptada: baja con el periodo de su alta
    filas.append(_fila(regs[1], "A0", "AceptadoConErrores"))
    ingresos[0]["base"] = 200.0
    ingresos[0]["cuota"] = 42.0
    nuevos, _ = S.emitidas([ingresos[0], ingresos[2]], {}, "00000001R")
    p = S.pendientes(nuevos, filas)
    assert [r["numero"] for r in p["A1"]] == ["A-1", "A-3"] and [
        (r["numero"], r["periodo"]) for r in p["baja"]
    ] == [("A-2", (2026, 2))]
    # dada de baja, ya no está; si cambia de mes, baja en el viejo y alta en el nuevo
    filas.append(_fila(regs[1], "baja", "Correcto"))
    assert not S.pendientes(nuevos, filas)["baja"]
    # si vuelve la dada de baja, va como modificación: la AEAT la guarda anulada y un alta da 3000 (probado en su entorno de pruebas)
    vuelve = S.pendientes(nuevos + [regs[1]], filas)
    assert "A-2" in [r["numero"] for r in vuelve["A1"]] and "A-2" not in [r["numero"] for r in vuelve["A0"]]
    filas.append(_fila(nuevos[1], "A1", "Correcto"))
    marzo = nuevos[1] | {"periodo": (2026, 3), "huella": "otra"}  # misma factura, la operación pasa a marzo
    p = S.pendientes([nuevos[0], marzo], filas)
    assert "A-3" in [r["numero"] for r in p["A1"]] and not p["A0"] and [(r["numero"], r["periodo"]) for r in p["baja"]] == [("A-3", (2026, 2))]
    # lo de otro año no se da de baja al mandar este
    otro = _fila(regs[0] | {"numero": "B-1", "fecha": "2027-01-10"}, "A0", "Correcto", periodo=(2027, 1))
    assert "B-1" not in [r["numero"] for r in S.pendientes(nuevos, filas + [otro], (2026, 1))["baja"]]


RESPUESTA = """<?xml version="1.0" encoding="UTF-8"?>
<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Header/><env:Body>
<siiR:RespuestaLRFacturasEmitidas xmlns:siiR="https://www2.agenciatributaria.gob.es/static_files/common/internet/dep/aplicaciones/es/aeat/ssii/fact/ws/RespuestaSuministro.xsd"
 xmlns:sii="https://www2.agenciatributaria.gob.es/static_files/common/internet/dep/aplicaciones/es/aeat/ssii/fact/ws/SuministroInformacion.xsd">
<siiR:CSV>ABCDEF1234567890</siiR:CSV>
<sii:Cabecera><sii:IDVersionSii>1.1</sii:IDVersionSii><sii:Titular><sii:NombreRazon>X</sii:NombreRazon><sii:NIF>00000001R</sii:NIF></sii:Titular>
<sii:TipoComunicacion>A0</sii:TipoComunicacion></sii:Cabecera>
<siiR:EstadoEnvio>ParcialmenteCorrecto</siiR:EstadoEnvio>
<siiR:RespuestaLinea><siiR:IDFactura><sii:IDEmisorFactura><sii:NIF>00000001R</sii:NIF></sii:IDEmisorFactura>
<sii:NumSerieFacturaEmisor>A-1</sii:NumSerieFacturaEmisor><sii:FechaExpedicionFacturaEmisor>10-02-2026</sii:FechaExpedicionFacturaEmisor></siiR:IDFactura>
<siiR:EstadoRegistro>Correcto</siiR:EstadoRegistro></siiR:RespuestaLinea>
<siiR:RespuestaLinea><siiR:IDFactura><sii:IDEmisorFactura><sii:NIF>00000001R</sii:NIF></sii:IDEmisorFactura>
<sii:NumSerieFacturaEmisor>A-2</sii:NumSerieFacturaEmisor><sii:FechaExpedicionFacturaEmisor>10-02-2026</sii:FechaExpedicionFacturaEmisor></siiR:IDFactura>
<siiR:EstadoRegistro>Incorrecto</siiR:EstadoRegistro><siiR:CodigoErrorRegistro>1104</siiR:CodigoErrorRegistro>
<siiR:DescripcionErrorRegistro>Valor del campo NIF del bloque Contraparte no está identificado.</siiR:DescripcionErrorRegistro></siiR:RespuestaLinea>
</siiR:RespuestaLRFacturasEmitidas></env:Body></env:Envelope>"""


def test_respuesta():
    r = S.respuesta(RESPUESTA.encode())
    assert r["estado"] == "ParcialmenteCorrecto" and r["csv"] == "ABCDEF1234567890"
    assert r["lineas"][0] == {
        "nif": "00000001R",
        "numero": "A-1",
        "fecha": "2026-02-10",
        "estado": "Correcto",
        "codigo": "",
        "texto": "",
        "csv": "",
    }
    assert r["lineas"][1]["codigo"] == "1104"
    fallo = (
        b'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><s:Fault><faultcode>s:Client</faultcode>'
        b"<faultstring>Codigo[4102].El XML no cumple el esquema.</faultstring></s:Fault></s:Body></s:Envelope>"
    )
    assert S.respuesta(fallo) == {"error": "Codigo[4102].El XML no cumple el esquema."}


def test_enviar_y_apuntar(b):
    su = S.Suministro(b)
    mandados = []

    def mandar(libro, contenido, ctx, entorno):
        raiz = ET.fromstring(contenido)
        mandados.append((libro, raiz))
        ids = [
            (
                texto(x, "sii:IDEmisorFactura/sii:NIF")
                or texto(x, "sii:IDEmisorFactura/sii:IDOtro/sii:ID"),
                texto(x, "sii:NumSerieFacturaEmisor"),
                texto(x, "sii:FechaExpedicionFacturaEmisor"),
            )
            for x in raiz.iter(f"{{{S.SIILR}}}IDFactura")
        ]
        lineas = "".join(
            f"<RespuestaLinea><IDFactura><IDEmisorFactura><NIF>{n}</NIF></IDEmisorFactura><NumSerieFacturaEmisor>{s}</NumSerieFacturaEmisor>"
            f"<FechaExpedicionFacturaEmisor>{f}</FechaExpedicionFacturaEmisor></IDFactura><EstadoRegistro>Correcto</EstadoRegistro>"
            "</RespuestaLinea>"
            for n, s, f in ids
        )
        return f"<Envelope><Body><RespuestaLRFacturas><CSV>CSV-DEL-ENVIO</CSV><EstadoEnvio>Correcto</EstadoEnvio>{lineas}</RespuestaLRFacturas></Body></Envelope>".encode()

    def sin_red(*a):
        raise OSError("sin red")

    antes = su.pendiente(2026)
    assert all(x["error"] for x in su.enviar(2026, None, sin_red)) and not su.filas()  # sin red: no se apunta nada
    hecho = su.enviar(2026, None, mandar)
    assert [(h["libro"], h["accion"], h["estado"]) for h in hecho] == [
        ("E", "A0", "Correcto"),
        ("R", "A0", "Correcto"),
    ]
    assert sum(h["enviados"] for h in hecho) == len(antes["A0"])
    assert {(f["estado"], f["texto"], f["csv"]) for f in su.filas()} == {("Correcto", "", "CSV-DEL-ENVIO")}
    p = su.pendiente(2026)
    assert p["al_dia"] == len(antes["A0"]) and not p["A0"] and not p["A1"]
    assert su.enviar(2026, None, mandar) == []  # nada más que mandar
    # lo apuntado no se cambia ni se borra
    with sqlite3.connect(b.datos / "facturas.db") as db:
        for orden in ("UPDATE sii SET estado = 'x'", "DELETE FROM sii"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(orden)


def test_sin_sii(b):
    h = b.hoja(2026)
    h["datos"]["sii"] = ""
    b.guardar_hoja(2026, h)
    su = S.Suministro(b)
    assert su.desde(2026) is None and su.registros(2026) == ([], [])


def test_periodos_303():
    from facturas.trimestre import periodos_303

    assert periodos_303(1, 1) == [("01", [1]), ("02", [2]), ("03", [3])]
    assert periodos_303(3, 7) == [("1T", [1, 2, 3]), ("2T", [4, 5, 6]), ("07", [7]), ("08", [8]), ("09", [9])]
    assert periodos_303(2, 5) == [("1T", [1, 2, 3]), ("2T", [4]), ("05", [5]), ("06", [6])]


def test_303_mensual(b):
    from facturas.cuentas import preparar, ver
    from facturas.resumen import plazo_303_mensual

    p = preparar(b, 2026, 4)
    meses = p["meses_303"]
    assert [per for per, _, _ in meses] == [f"{m:02d}" for m in range(1, 13)]
    # lo devengado y lo deducido de los tres meses es lo del trimestre
    for q in range(1, 5):
        trimestral = p["modelos"][q - 1][0]
        del_trimestre = [m for per, de, m in meses if (de[0] - 1) // 3 + 1 == q]
        for c in ("27", "45", "46"):
            assert round(sum(m.get(c, 0) for m in del_trimestre), 2) == trimestral[c], (q, c)
    # lo que queda a compensar pasa al mes siguiente
    for (_, _, antes), (_, _, despues) in zip(meses, meses[1:]):
        assert despues["110"] == round(antes["87"] + max(0, -antes["46"]), 2)
    # la pantalla enseña el 303 de cada mes del trimestre
    v = ver(b, 2026, 2)
    assert [m.get("periodo") for m in v["modelos"] if m["nombre"] == "303"] == ["abril", "mayo", "junio"]
    assert plazo_303_mensual(2026, 1) == date(2026, 3, 2)  # el último día de febrero de 2026 es sábado: el lunes
    assert plazo_303_mensual(2026, 5) == date(2026, 6, 30)
    assert plazo_303_mensual(2026, 12) == date(2027, 2, 1)  # el 30 de enero de 2027 es sábado


def test_ficheros_303_mensuales(b):
    from facturas import ficheros_aeat as F
    from facturas.cuentas import guardar_terceros

    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Gómez, Luis", "telefono": "", "contacto": ""})
    hechos, problemas = F.hacer(b, 2026, 4)
    claves = [k for k in hechos if k.startswith("303")]
    assert claves == ["303:10", "303:11", "303:12"], problemas
    for k in claves:
        texto = hechos[k]
        assert texto.startswith("<T3030202610") or texto.startswith(f"<T30302026{k[-2:]}")
        p01 = texto[texto.index("<T30301000>"):]
        assert p01[106:108] == k[-2:]  # periodo (posición 107 de la página 01)
        assert p01[127] == ("1" if k == "303:12" else "0")  # exonerado del 390, solo en el último periodo
        assert p01[129] == "2"  # gasolinas: del 02 en adelante, «2»
    assert "<T30304000>" in hechos["303:12"] and "<T30304000>" not in hechos["303:11"]


def test_303_mensual_presentado(b):
    from facturas.cuentas import deshacer_mes, preparar, presentar, presentar_mes, ver

    antes = {per: m for per, _, m in preparar(b, 2026, 4)["meses_303"]}
    presentar_mes(b, 2026, "03")  # van también enero y febrero
    assert list(b.meses_303[2026]) == ["01", "02", "03"]
    assert b.meses_303[2026]["02"]["303"]["46"] == antes["02"]["46"]
    v = ver(b, 2026, 1)
    marcas = [(m["codigo"], m["presentado"], m["ultimo"]) for m in v["modelos"] if m["nombre"] == "303"]
    assert marcas == [("01", True, False), ("02", True, False), ("03", True, True)]
    with pytest.raises(ValueError):
        deshacer_mes(b, 2026, "02")  # solo el último
    # una factura de febrero que llega después de presentar febrero va al primer mes abierto (abril)
    gastos = preparar(b, 2026, 4)["gastos"]
    from facturas.trimestre import mensuales_303

    tarde = {"t": 1, "fecha": "2026-02-20", "recibida": "2026-02-20", "numero": "TARDE-1", "nif": "B00000018", "nombre": "Proveedor SL",
             "base": 100.0, "tipo": 21, "cuota": 21.0, "deducible": 21.0, "gasto": 100.0, "id": "tarde", "de": "tarde.pdf"}
    meses = {per: m for per, _, m in mensuales_303(4, 1, [], gastos + [tarde], 0, None, b.meses_303[2026])}
    sin = {per: m for per, _, m in mensuales_303(4, 1, [], gastos, 0, None, b.meses_303[2026])}
    assert meses["02"].get("29", 0) == sin["02"].get("29", 0) and round(meses["04"].get("29", 0) - sin["04"].get("29", 0), 2) == 21.0
    # presentar el trimestre marca también sus meses; quitar la marca, solo el último
    presentar(b, 2026, 2)
    assert "06" in b.meses_303[2026]
    deshacer_mes(b, 2026, "06")
    assert "06" not in b.meses_303[2026] and "05" in b.meses_303[2026]
    from facturas.cuentas import deshacer_presentado

    deshacer_presentado(b, 2026, 2)  # quitar la marca del trimestre quita la de sus meses
    assert not {"04", "05"} & set(b.meses_303[2026]) and "03" in b.meses_303[2026]


def _mensual(tmp_path, ventas, compras=()):
    """Un negocio inventado con el SII desde enero: ventas escritas a mano [(fecha, número, base)] y compras [(fecha, número, base)]."""
    from comun import Caso

    c = Caso(tmp_path / "mensual", "Negocio Inventado", "00000012N", 2026)
    c.datos = {"epigrafe": "504.2", "sii": "1"}
    for fecha, numero, base in ventas:
        c.ingreso(fecha, numero, "H00012013", "Comunidad Ficticia", base)
    for fecha, numero, base in compras:
        c.recibida("Almacén de Fábula SL", "B00011833", numero, fecha, [("Género", base, 21)])
    c.trato("B00011833", "G01")
    c.terminar()
    return c.b


def _llega(b, numero, fecha, base):
    """Una compra que llega después (y se aprueba)."""
    from comun import ubl

    (b.carpeta / f"900 {numero}.xml").write_text(
        ubl("Almacén de Fábula SL", "B00011833", "Negocio Inventado", "00000012N", numero, fecha, [("Género", base, 21)]), encoding="utf-8")
    b.meter_electronicas()
    f = next(x for x in b.todas() if x["datos"]["numero_factura"] == numero)
    b.decidir(f["id"], "aprobada", f["datos"])
    return f["id"]


def _por_mes(b, casilla="07"):
    from facturas.cuentas import preparar

    p = preparar(b, 2026, 1)
    return {per: sorted(x["numero"] for x, _ in m.lineas.get(casilla, ())) for per, _, m in p["meses_303"]}, p


def test_303_mensual_quitar_una_fila_de_un_mes_presentado(tmp_path):
    """Al quitar una fila de «Ingresos» de un mes ya presentado, las de debajo cambian de sitio: siguen siendo de ese mes (antes se iban
    enteras al mes siguiente, porque la clave de cada línea llevaba su fila). Lo presentado con la clave de antes se reconoce igual."""
    from facturas.cuentas import guardar, presentar_mes
    from facturas.trimestre import clave_linea, mensuales_303

    b = _mensual(tmp_path, [("2026-01-10", "A-1", 1000), ("2026-01-15", "A-2", 2000), ("2026-01-20", "A-3", 3000), ("2026-02-10", "A-4", 500)])
    presentar_mes(b, 2026, "01")
    assert not any("línea" in c for c in b.meses_303[2026]["01"]["lineas"])  # la clave ya no lleva la fila
    h = b.hoja(2026)
    guardar(b, 2026, 1, h["version"], {"ingresos": h["ingresos"]["1"][1:], "otros": [], "tratos": h["tratos"], "datos": h["datos"], "modulos": {}})
    meses, p = _por_mes(b)
    assert meses == {"01": ["A-2", "A-3"], "02": ["A-4"], "03": []}
    assert any(x.startswith("El 303 de enero ya se presentó y ahora sale distinto: 1.260,00 € presentado, 1.050,00 € ahora.") for _, x in p["avisos"])

    # presentado con la versión de antes (cada clave con su fila, y la venta de enero apuntada tarde, declarada en febrero): al abrirlo
    # con esta, y con una fila menos, cada línea sigue en el mes en que se presentó
    def linea(numero, fecha, fila):
        return {"t": 1, "fecha": fecha, "numero": numero, "nif": "", "nombre": "", "base": 1000.0, "tipo": 21.0, "cuota": 210.0,
                "ingreso": 1000.0, "retencion": 0, "de": f"Ingresos del 1T, línea {fila}"}

    presentados = {"01": {"lineas": ["A-1|2026-01-10|21.0|Ingresos del 1T, línea 1", "A-2|2026-01-15|21.0|Ingresos del 1T, línea 2"], "303": {}},
                   "02": {"lineas": ["A-3|2026-01-28|21.0|Ingresos del 1T, línea 3", "A-4|2026-02-10|21.0|Ingresos del 1T, línea 4"], "303": {}}}
    ahora = [linea("A-2", "2026-01-15", 1), linea("A-3", "2026-01-28", 2), linea("A-4", "2026-02-10", 3)]
    assert clave_linea(ahora[1]) == "A-3|2026-01-28|21.0|Ingresos del 1T"
    meses = mensuales_303(1, 1, ahora, [], presentados=presentados)
    assert [sorted(x["numero"] for x, _ in m.lineas.get("07", ())) for _, _, m in meses] == [["A-2"], ["A-3", "A-4"], []]


def test_303_mensual_lo_que_llega_tarde(tmp_path):
    """Con enero presentado: una compra de enero que llega después se deduce en febrero, y se queda en febrero cuando febrero se
    presenta con ella (antes saltaba a marzo); una venta de enero apuntada después es de enero, y se avisa de que enero ha cambiado
    (antes se declaraba en febrero sin decir nada)."""
    from facturas.cuentas import guardar, presentar_mes

    b = _mensual(tmp_path, [("2026-01-10", "A-1", 10000), ("2026-02-10", "A-2", 10000)], [("2026-01-12", "AF-1", 1000)])
    presentar_mes(b, 2026, "01")
    _llega(b, "AF-2", "2026-01-25", 2000)
    assert _por_mes(b, "29")[0] == {"01": ["AF-1"], "02": ["AF-2"], "03": []}
    presentar_mes(b, 2026, "02")
    meses, p = _por_mes(b, "29")
    assert meses == {"01": ["AF-1"], "02": ["AF-2"], "03": []}
    assert not any("ya se presentó" in x for _, x in p["avisos"])
    h = b.hoja(2026)
    tarde = {**h["ingresos"]["1"][0], "fecha": "2026-01-28", "numero": "A-3", "base": "5.000,00", "cuota": "1.050,00"}
    guardar(b, 2026, 1, h["version"], {"ingresos": h["ingresos"]["1"] + [tarde], "otros": [], "tratos": h["tratos"], "datos": h["datos"], "modulos": {}})
    meses, p = _por_mes(b)
    assert meses == {"01": ["A-1", "A-3"], "02": ["A-2"], "03": []}
    assert any(x.startswith("El 303 de enero ya se presentó y ahora sale distinto: 1.890,00 € presentado, 2.940,00 € ahora.") for _, x in p["avisos"])


def test_recibida_en_el_periodo_del_303_que_la_deduce(tmp_path):
    """Una compra de enero que llega con el 303 de enero presentado se deduce en febrero: su registro del SII va en el periodo de
    febrero (antes iba en el de enero, y el libro y el 303 decían cosas distintas). La fecha de registro contable, y de ella el plazo,
    es el día en que la factura entró en el programa (antes, la fecha de la factura: nacía fuera de plazo)."""
    from facturas.cuentas import preparar, presentar_mes

    b = _mensual(tmp_path, [("2026-01-10", "A-1", 10000), ("2026-02-10", "A-2", 10000)], [("2026-01-12", "AF-1", 1000)])
    presentar_mes(b, 2026, "01")
    tarde = _llega(b, "AF-2", "2026-01-25", 2000)
    with b._db() as db:  # cuándo entró cada una en el programa (la base guarda la hora en UTC)
        db.execute("UPDATE facturas SET leida = '2026-01-13 12:00:00'")
        db.execute("UPDATE facturas SET leida = '2026-02-10 12:00:00' WHERE id = ?", (tarde,))
    assert _por_mes(b, "29")[0] == {"01": ["AF-1"], "02": ["AF-2"], "03": []}
    su = S.Suministro(b)
    regs = {r["numero"]: r for r in su.registros(2026)[0] if r["libro"] == "R"}
    assert regs["AF-1"]["periodo"] == (2026, 1) and regs["AF-2"]["periodo"] == (2026, 2)
    lote = S.lote("R", {"nombre": "X", "nif": b.negocio["nif"]}, [regs["AF-2"]])
    fila = next(lote.iter(f"{{{S.SIILR}}}RegistroLRFacturasRecibidas"))
    assert (texto(fila, "sii:PeriodoLiquidacion/sii:Ejercicio"), texto(fila, "sii:PeriodoLiquidacion/sii:Periodo")) == ("2026", "02")
    assert texto(fila, "lr:FacturaRecibida/sii:FechaRegContable") == "10-02-2026"
    assert regs["AF-1"]["plazo"] == "2026-01-19" and regs["AF-2"]["plazo"] == "2026-02-16"  # cuatro días hábiles desde que entró
    fuera = lambda dia: [r["numero"] for r in su.fuera_de_plazo(2026, dia) if r["libro"] == "R"]
    assert (fuera(date(2026, 1, 19)), fuera(date(2026, 2, 16)), fuera(date(2026, 2, 17))) == ([], ["AF-1"], ["AF-1", "AF-2"])
    # sin saber cuándo entró (o si eso es anterior a la factura), la fecha de la factura, como antes
    sueltos = {r["numero"]: r for r in S.recibidas(preparar(b, 2026, 1)["gastos"], (2026, 1), 2026)[0]}
    assert sueltos["AF-1"]["plazo"] == "2026-01-16" and "antes" not in sueltos["AF-1"]


def test_recibida_de_diciembre_que_llega_con_su_año_presentado(tmp_path):
    """Una compra de diciembre que llega en febrero, con el año anterior y el 303 de enero ya presentados: se deduce en el 303 de febrero, y su
    registro del SII va en el libro y el periodo de febrero, con su fecha de diciembre (antes no salía en ningún libro ni en ningún 303)."""
    from facturas.cuentas import guardar, preparar, presentar, presentar_mes

    b = _mensual(tmp_path, [("2026-01-10", "A-1", 10000)], [("2026-01-12", "AF-1", 1000)])
    presentar(b, 2026, 4)
    h = b.hoja(2027)
    assert h["datos"]["sii"] == "1"  # el año nuevo empieza con lo del anterior
    guardar(b, 2027, 1, h["version"], {"ingresos": [b.hoja(2026)["ingresos"]["1"][0] | {"fecha": "2027-01-10", "numero": "B-1"}], "otros": [],
                                       "tratos": h["tratos"], "datos": h["datos"], "modulos": {}})
    presentar_mes(b, 2027, "01")
    tarde = _llega(b, "AF-9", "2026-12-20", 2000)
    with b._db() as db:
        db.execute("UPDATE facturas SET leida = '2027-02-10 12:00:00' WHERE id = ?", (tarde,))
    p = preparar(b, 2027, 1)
    assert {per: m.get("29", 0) for per, _, m in p["meses_303"]} == {"01": 0, "02": 420, "03": 0} and p["modelos"][0][0]["29"] == 420
    su = S.Suministro(b)
    reg, = [r for r in su.registros(2027)[0] if r["numero"] == "AF-9"]
    assert reg["periodo"] == (2027, 2) and "AF-9" not in {r["numero"] for r in su.registros(2026)[0]}
    lote = S.lote("R", {"nombre": "X", "nif": b.negocio["nif"]}, [reg])
    fila = next(lote.iter(f"{{{S.SIILR}}}RegistroLRFacturasRecibidas"))
    assert (texto(fila, "sii:PeriodoLiquidacion/sii:Ejercicio"), texto(fila, "sii:PeriodoLiquidacion/sii:Periodo")) == ("2027", "02")
    assert texto(fila, "lr:IDFactura/sii:FechaExpedicionFacturaEmisor") == "20-12-2026"
    assert (texto(fila, "lr:FacturaRecibida/sii:FechaRegContable"), texto(fila, "lr:FacturaRecibida/sii:CuotaDeducible")) == ("10-02-2027", "420.00")
    presentar_mes(b, 2027, "02")  # y al presentar febrero, se queda en febrero
    assert {per: m.get("29", 0) for per, _, m in preparar(b, 2027, 1)["meses_303"]} == {"01": 0, "02": 420, "03": 0}


def test_lo_aceptado_con_la_fecha_de_registro_de_antes_no_se_vuelve_a_mandar(tmp_path):
    """Las versiones anteriores mandaban como fecha de registro contable la de la factura. Lo que la AEAT aceptó así se queda como
    está al abrir con esta (no sale todo como modificación); si la factura cambia, o cambia de periodo, se manda con la fecha buena."""
    from facturas.cuentas import preparar, presentar_mes

    b = _mensual(tmp_path, [("2026-01-10", "A-1", 10000)], [("2026-01-12", "AF-1", 1000)])
    with b._db() as db:
        db.execute("UPDATE facturas SET leida = '2026-01-20 12:00:00'")
    gastos = preparar(b, 2026, 1)["gastos"]
    viejos, _ = S.recibidas(gastos, (2026, 1), 2026)  # como lo calculaban las versiones de antes
    nuevos = [r for r in S.Suministro(b).registros(2026)[0] if r["libro"] == "R"]
    assert viejos[0]["huella"] != nuevos[0]["huella"] and nuevos[0]["antes"] == viejos[0]["huella"]
    aceptado = [_fila(viejos[0], "A0", "Correcto")]
    p = S.pendientes(nuevos, aceptado)
    assert p["al_dia"] == 1 and not p["A1"] and not p["baja"]
    # cambia algo de la factura: modificación, ya con la fecha en que entró
    otra = [r | {"huella": "otra", "antes": "tampoco"} for r in nuevos]
    assert [r["numero"] for r in S.pendientes(otra, aceptado)["A1"]] == ["AF-1"]
    # aceptada en enero y deducida en febrero (enero se presentó sin ella): baja en enero y modificación en febrero
    presentar_mes(b, 2026, "01")
    h = b.meses_303[2026]["01"]
    b.meses_303 = {2026: {"01": h | {"lineas": [c for c in h["lineas"] if not c.endswith("|2026-01-12")]}}}
    nuevos = [r for r in S.Suministro(b).registros(2026)[0] if r["libro"] == "R"]
    p = S.pendientes(nuevos, aceptado)
    assert nuevos[0]["periodo"] == (2026, 2) and [(r["numero"], r["periodo"]) for r in p["baja"]] == [("AF-1", (2026, 1))]
    assert [r["numero"] for r in p["A1"]] == ["AF-1"]


def test_303_mensual_criterio_de_caja(tmp_path):
    """Con el criterio de caja, las informativas de cada mes son las de sus facturas, y suman las del trimestre."""
    from facturas.cuentas import preparar

    m = tmp_path / "caja"
    _modulo("caja").crear(m)
    b = Bandeja(m)
    h = b.hoja(2026)
    h["datos"]["sii"] = "1"
    b.guardar_hoja(2026, h)
    p = preparar(b, 2026, 4)
    for q in range(1, 5):
        trimestral = p["modelos"][q - 1][0]
        meses = [x for per, de, x in p["meses_303"] if (de[0] - 1) // 3 + 1 == q]
        for c in ("62", "63", "74", "75", "46"):
            assert round(sum(x.get(c, 0) for x in meses), 2) == round(trimestral.get(c, 0), 2), (q, c)


def test_pantalla_del_sii(b):
    import http.client
    import json
    import threading

    from facturas.pantalla import servidor

    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(metodo, ruta, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1"})
        r = c.getresponse()
        crudo = r.read()
        return r.status, json.loads(crudo) if "json" in r.headers["Content-Type"] else crudo

    try:
        assert pedir("GET", "/sii")[0] == 200 and pedir("GET", "/sii.js")[0] == 200
        codigo, d = pedir("GET", "/api/sii/2026")
        assert codigo == 200 and d["desde"] == "enero" and d["pendientes"] and not d["desbloqueado"]
        assert {x["accion"] for x in d["pendientes"]} == {"A0"} and all(x["plazo"] for x in d["pendientes"])
        hoy = date.today()  # sin decirlo, el año en curso (hasta el 15 de enero, el anterior): 2027 sigue llevando el SII
        assert pedir("GET", "/api/sii")[1]["año"] == max(2026, min(2027, (hoy - timedelta(days=15)).year))
        # sin el certificado desbloqueado no se manda nada
        codigo, r = pedir("POST", "/api/sii/enviar", {"año": 2026})
        assert codigo == 409 and "desbloquea" in r["error"] and not S.Suministro(b).filas()
        # 303 de un mes: se marca y se quita (solo el último)
        codigo, r = pedir("POST", "/api/trimestre/mes-presentado", {"año": 2026, "t": 1, "periodo": "02"})
        assert codigo == 200 and r["pregunta"]["textos"][0].startswith("El 303 de enero de 2026 no consta como presentado y se marcará también") and not b.meses_303
        assert r["pregunta"]["opciones"] == [{"texto": "Marcar los dos", "dicho": "Marcados los 303 de enero y de febrero de 2026. Lo que llegue tarde irá al mes siguiente, y si algo cambia se avisará."}]
        assert pedir("POST", "/api/trimestre/mes-presentado", {"año": 2026, "t": 1, "periodo": "02", "seguro": True})[0] == 200
        assert list(b.meses_303[2026]) == ["01", "02"]
        assert pedir("POST", "/api/trimestre/mes-deshacer", {"año": 2026, "t": 1, "periodo": "01"})[0] == 409
        assert pedir("POST", "/api/trimestre/mes-presentado", {"año": 2026, "t": 1, "periodo": "13"})[0] == 400
        codigo, v = pedir("POST", "/api/trimestre/mes-deshacer", {"año": 2026, "t": 1, "periodo": "02"})
        assert codigo == 200 and [m["presentado"] for m in v["modelos"] if m["nombre"] == "303"] == [True, False, False]
    finally:
        s.shutdown()
        s.server_close()


PAGINA = """// La página /sii con un documento de mentira: lo que pinta de cada libro y lo que dice al enviar.
const fs = require('fs');
const datos = JSON.parse(fs.readFileSync(0, 'utf8')), dicho = [], piezas = {};
const pieza = (que, texto) => ({ que, texto, hijos: [], options: [], dataset: {}, tHead: { append() {} },
  append(...x) { this.hijos.push(...x); }, replaceChildren(...x) { this.hijos = x; } });
globalThis.$ = id => piezas[id] ??= pieza(id);
globalThis.nodo = pieza;
globalThis.fecha = globalThis.momento = x => x;
globalThis.elDia = () => '2026-01-20';
globalThis.euros = x => String(x);
globalThis.avisoLi = x => pieza('li', x);
globalThis.avisar = x => dicho.push(x);
globalThis.pedir = async ruta => ruta === 'sii/enviar' ? { ...datos, ok: true } : datos;
const celdas = p => p.que === 'td' ? [p.texto] : p.hijos.flatMap(celdas);
(0, eval)(fs.readFileSync(process.argv[2], 'utf8'));
setTimeout(async () => {
  await piezas.enviar.onclick();
  console.log(JSON.stringify({ pendientes: celdas(piezas.pendientes), respuestas: celdas(piezas.respuestas), dicho }));
}, 0);
"""


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
def test_la_pantalla_nombra_todos_los_libros(tmp_path):
    """La página /sii decía «undefined» en los cobros, los pagos y los bienes de inversión (solo conocía emitidas y recibidas), y
    «undefineds» al enviarlos. Se ejecuta su guion de verdad con un registro de cada libro que manda el servidor."""
    import json

    registros = [{"accion": "A0", "libro": k, "fecha": "2026-01-10", "numero": f"N-{k}", "nombre": "X", "total": 1, "plazo": "2026-01-16"} for k in S.LIBROS]
    d = {"negocio": "Negocio Inventado", "año": 2026, "años": [2026], "desde": "enero", "al_dia": 0, "desbloqueado": True, "entorno": "pruebas",
         "avisos": [], "pendientes": registros,
         "respuestas": [{"cuando": "2026-01-12T10:00:00", "accion": "A0", "libro": k, "numero": f"N-{k}", "estado": "Correcto", "codigo": "", "texto": ""}
                        for k in S.LIBROS],
         "hecho": [{"libro": k, "accion": "A0", "enviados": 2, "estado": "Correcto", "error": ""} for k in S.LIBROS]}
    guion = tmp_path / "pagina.js"
    guion.write_text(PAGINA, encoding="utf-8")
    pagina = Path(S.__file__).parent / "web" / "sii.js"
    r = json.loads(subprocess.run(["node", str(guion), str(pagina)], input=json.dumps(d), capture_output=True, text=True, check=True).stdout)
    libros = ["Emitida", "Recibida", "Cobro", "Pago", "Bien de inversión"]
    assert r["pendientes"][1::7] == libros and r["respuestas"][2::5] == libros
    assert r["dicho"] == ["Emitidas, alta: 2, Correcto. Recibidas, alta: 2, Correcto. Cobros, alta: 2, Correcto. Pagos, alta: 2, Correcto. "
                          "Bienes de inversión, alta: 2, Correcto"]
    assert "undefined" not in json.dumps(r)


def _con_sii(tmp_path, perfil):
    m = tmp_path / perfil
    _modulo(perfil).crear(m)
    b = Bandeja(m)
    h = b.hoja(2026)
    h["datos"]["sii"] = "1"
    b.guardar_hoja(2026, h)
    return b


@hay_xmllint
def test_cobros_y_pagos_del_criterio_de_caja(tmp_path):
    b = _con_sii(tmp_path, "caja")
    su = S.Suministro(b)
    p = su.pendiente(2026)
    c = [r for r in p["A0"] if r["libro"] == "C"]
    pg = [r for r in p["A0"] if r["libro"] == "P"]
    assert c and pg
    # las facturas en criterio de caja van con la clave 07
    claves = {texto(x, "lr:FacturaExpedida/sii:ClaveRegimenEspecialOTrascendencia")
              for x in S.lote("E", {"nombre": "X", "nif": b.negocio["nif"]}, [r for r in p["A0"] if r["libro"] == "E"]).iter(f"{{{S.SIILR}}}RegistroLRFacturasEmitidas")}
    assert "07" in claves
    titular = {"nombre": b.negocio["nombre"], "nif": b.negocio["nif"]}
    for regs, libro in ((c, "C"), (pg, "P")):
        x = S.lote(libro, titular, regs)
        valida(ET.tostring(x), tmp_path)
        # los de la misma factura, juntos en un registro
        facturas = {(r["nif"], r["factura"], r["fecha"]) for r in regs}
        assert len(list(x.iter(f"{{{S.SIILR}}}{'RegistroLRCobros' if libro == 'C' else 'RegistroLRPagos'}"))) == len(facturas)
    # al mandarlo, primero las facturas y después sus cobros; lo aceptado ya no se vuelve a mandar
    orden = []

    def mandar(libro, contenido, ctx, entorno):
        orden.append(libro)
        raiz = ET.fromstring(contenido)
        ids = [(texto(i, "sii:IDEmisorFactura/sii:NIF"), texto(i, "sii:NumSerieFacturaEmisor"), texto(i, "sii:FechaExpedicionFacturaEmisor"))
               for i in raiz.iter(f"{{{S.SIILR}}}IDFactura")]
        lineas = "".join(f"<RespuestaLinea><IDFactura><IDEmisorFactura><NIF>{n}</NIF></IDEmisorFactura><NumSerieFacturaEmisor>{s}"
                         f"</NumSerieFacturaEmisor><FechaExpedicionFacturaEmisor>{f}</FechaExpedicionFacturaEmisor></IDFactura>"
                         "<EstadoRegistro>Correcto</EstadoRegistro></RespuestaLinea>" for n, s, f in ids)
        return f"<Envelope><Body><RespuestaLR><EstadoEnvio>Correcto</EstadoEnvio>{lineas}</RespuestaLR></Body></Envelope>".encode()

    su.enviar(2026, None, mandar)
    assert orden.index("C") > orden.index("E") and orden.index("P") > orden.index("R" if "R" in orden else "E")
    despues = su.pendiente(2026)
    assert not [r for r in despues["A0"] if r["libro"] in "CP"]


def test_los_cobros_se_leen_y_salen_en_los_xml(tmp_path, monkeypatch, capsys):
    """En la pantalla y en la terminal, un cobro salía con lo que lo distingue por dentro («2026-001|2026-01-20|1452.00|04»), y la orden que
    saca los XML se dejaba los cobros, los pagos y los bienes de inversión sin decirlo."""
    from facturas.__main__ import main

    b = _con_sii(tmp_path, "caja")
    assert S.dicho({"libro": "C", "numero": "A|7|2026-02-11|1210.00|04"}) == "A|7: 11/02/2026, 1.210,00 €, otros medios"
    assert (S.dicho({"libro": "B", "numero": "F-1|Horno"}), S.dicho({"libro": "E", "numero": "A|7"})) == ("F-1: Horno", "A|7")
    monkeypatch.setattr("sys.argv", ["facturas", "sii", str(b.carpeta), "2026", "ver"])
    main()
    visto = capsys.readouterr().out
    assert "|04" not in visto and ", otros medios" in visto
    monkeypatch.setattr("sys.argv", ["facturas", "sii", str(b.carpeta), "2026", "xml", "--salida", str(tmp_path / "xml")])
    main()
    assert {f.name for f in (tmp_path / "xml").glob("*.xml")} == {f"SII_2026_{x}_A0.xml" for x in "ERCP"}


def test_pago_de_antes_de_tener_la_factura(tmp_path):
    """Criterio de caja: el pago de una compra hecho el año anterior al de su factura se deduce y se manda cuando llega la factura
    (antes no se deducía ni se mandaba nunca: el pago era de un año y la factura de otro)."""
    from comun import Caso

    from facturas.cuentas import guardar, preparar, ver

    c = Caso(tmp_path / "caja", "Fontanero Inventado", "00000012N", 2026)
    c.datos = {"epigrafe": "504.2", "criterio_caja": "si", "sii": "1"}
    c.ingreso("2026-01-20", "2026-002", "H00012013", "Comunidad Ficticia", 4000, cobro="2026-01-20")
    c.recibida("Almacén de Fábula SL", "B00012021", "AF-26-001", "2026-01-02", [("Material", 1000, 21)])
    c.trato("B00012021", "G01")
    c.terminar()
    b = c.b
    v = ver(b, 2026, 1)
    guardar(b, 2026, 1, v["version"], {"ingresos": v["ingresos"], "otros": v["otros"], "tratos": v["tratos"], "datos": v["datos"],
                                       "modulos": v["modulos"], "caja": {x["clave"]: "2025-12-28" for x in v["caja"]}})
    assert [(per, m.get("29", 0)) for per, _, m in preparar(b, 2026, 1)["meses_303"]] == [("01", 210), ("02", 0), ("03", 0)]
    pagos = [r for r in S.Suministro(b).registros(2026)[0] if r["libro"] == "P"]
    assert [(r["factura"], r["periodo"], dict(r["cobro"])["Fecha"], r["plazo"]) for r in pagos] == [("AF-26-001", (2026, 1), "28-12-2025", "2026-01-09")]


@hay_xmllint
def test_libro_de_bienes_de_inversion(tmp_path):
    b = _con_sii(tmp_path, "prorrata")
    regs = [r for r in S.Suministro(b).pendiente(2026)["A0"] if r["libro"] == "B"]
    assert regs and regs[0]["periodo"] == (2026, 0) and regs[0]["plazo"] == "2027-02-01"  # el 30 de enero es sábado
    x = S.lote("B", {"nombre": b.negocio["nombre"], "nif": b.negocio["nif"]}, regs)
    valida(ET.tostring(x), tmp_path)
    bien = next(x.iter(f"{{{S.SIILR}}}BienesInversion"))
    assert texto(bien, "sii:ProrrataAnualDefinitiva") == "60.00" and texto(bien, "sii:RegularizacionAnualDeduccion")
    assert next(x.iter(f"{{{S.SII}}}Periodo")).text == "0A"


def test_clave_de_caja_primero():
    # una factura con una línea en criterio de caja y otra exenta: la 07 principal y la 01 adicional (con la 01 principal, la AEAT da 1250)
    lineas = [{"tipo": 0, "cuota": 0, "base": 50, "calificacion": "", "exenta": "E1"},
              {"tipo": 21, "cuota": 21, "base": 100, "calificacion": "S1", "exenta": "", "en_caja": True}]
    assert S._clave_emitida(lineas) == ["07", "01"]


# ---------------------------------------------------------------------------------- por opción, y entrar con el año empezado
def _por_opcion(tmp_path, desde="1", motivo="voluntario", ventas=(), compras=()):
    """Ventas y compras repartidas por el año, con el SII desde ese mes y por ese motivo."""
    from comun import Caso

    c = Caso(tmp_path / "opcion", "Negocio Inventado", "00000012N", 2026)
    c.datos = {"epigrafe": "504.2", "sii": desde, "sii_motivo": motivo}
    for i, (fecha, base) in enumerate(ventas or [("2026-01-20", 1000), ("2026-05-05", 2000), ("2026-08-12", 3000), ("2026-11-10", 4000)], 1):
        c.ingreso(fecha, f"V-{i}", "H00012013", "Comunidad Ficticia", base)
    for i, (fecha, base) in enumerate(compras or [("2026-02-10", 300), ("2026-07-08", 500)], 1):
        c.recibida("Almacén de Fábula SL", "B00011833", f"C-{i}", fecha, [("Género", base, 21)])
    c.trato("B00011833", "G01")
    c.terminar()
    with c.b._db() as db:  # cada factura entró en el programa el día de su fecha
        for f in c.b.todas():
            db.execute("UPDATE facturas SET leida = ? WHERE id = ?", (f"{f['datos']['fecha']} 12:00:00", f["id"]))
    return c.b


def test_plazo_con_el_dia_15_en_festivo_y_el_periodo_de_un_trimestre():
    """El tope del día 15 pasa al siguiente hábil si cae en fin de semana o festivo (pregunta 1.12 de la AEAT) y se cuenta desde que acaba el
    periodo del 303, que en quien lo lleva por opción es un trimestre. Lo de antes de entrar en el SII, hasta que acabe el año (art. 68 ter)."""
    assert S.plazo("R", "2026-02-14", (2026, 1)) == date(2026, 2, 16)  # el 15 de febrero de 2026 es domingo
    assert S.plazo("R", "2026-02-14", (2026, "1T")) == date(2026, 2, 19)  # dentro del trimestre, los cuatro días
    assert S.plazo("R", "2026-04-14", (2026, "1T")) == date(2026, 4, 15)
    assert S.plazo("E", "2026-12-30", (2026, "4T")) == date(2027, 1, 7)  # el 1 y el 6 de enero no cuentan
    assert S.plazo("E", "2026-02-02", (2026, "1T"), (2026, 4)) == S.plazo("E", "2026-02-02", (2026, "1T"), (2026, 7)) == date(2026, 12, 31)
    assert S.plazo("E", "2026-04-01", (2026, "2T"), (2026, 4)) == date(2026, 4, 8)
    assert S.plazo("B", "2026-03-01", (2026, 0), (2026, 7)) == date(2027, 2, 1)
    assert [S.periodo_del(f, None) for f in ("2026-01-31", "2026-04-01", "2026-12-31")] == [(2026, "1T"), (2026, "2T"), (2026, "4T")]
    assert [S.periodo_del(f, 5) for f in ("2026-03-31", "2026-04-30", "2026-05-01")] == [(2026, "1T"), (2026, "2T"), (2026, 5)]


@hay_xmllint
def test_por_opcion_el_303_sigue_siendo_de_cada_trimestre(tmp_path):
    """Quien lleva el SII porque quiere mantiene su periodo de liquidación (art. 71.3 del Reglamento del IVA; pregunta 1.6 de la AEAT). Antes le
    salían doce 303, con sus doce plazos, y los registros iban con el periodo de un mes."""
    from facturas import cierre, rectificar, resumen
    from facturas import ficheros_aeat as F
    from facturas.cuentas import guardar_terceros, preparar, ver

    b = _por_opcion(tmp_path)
    p = preparar(b, 2026, 4)
    assert p["meses_303"] is None and [m[0]["46"] for m in p["modelos"]] == [147, 420, 525, 840]
    assert [(m["nombre"], m.get("periodo")) for m in ver(b, 2026, 2)["modelos"] if m["nombre"] == "303"] == [("303", None)]
    # plazos: el del trimestre, sin 390 ni 347, y ninguno de un mes suelto
    vienen = resumen.ver(b, date(2027, 1, 5))["plazos"]
    assert not any(x.get("mes") for x in vienen) and not any({"390", "347"} & set(x["modelos"]) for x in vienen)
    assert [x["fecha"] for x in vienen if "303" in x["modelos"]] == ["2027-02-01"]
    assert [x["estado"] for x in cierre.lista(b, 2026) if "390" in x["que"] or "347" in x["que"]] and \
        any("va en el 303 del 4.º trimestre" in x["detalle"] for x in cierre.lista(b, 2026))
    assert rectificar.pendientes(b, 2026) == []
    # el fichero: la marca de acogido por opción en los cuatro y, en el último, el resumen del año
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Inventado, Negocio", "telefono": "600000000", "contacto": "Negocio"})
    for t in (1, 4):
        hechos, _ = F.hacer(b, 2026, t)
        assert [k for k in hechos if k.startswith("303")] == ["303"]
        campos, casillas = F.leer(hechos["303"], "303", 2026)
        assert (campos["DP30301", 10], campos["DP30301", 12], campos["DP30301", 22]) == (f"{t}T", "2", "1")
        assert campos["DP30301", 23] == ("1" if t == 4 else "0") and casillas.get("80", 0) == (10000 if t == 4 else 0)
    hechos, problemas = F.hacer_anual(b, 2026)
    assert not hechos and any("el resumen del año va en el 303 del 4.º trimestre" in x for x in problemas)
    # los registros, con el periodo del trimestre
    regs = S.Suministro(b).registros(2026)[0]
    assert {r["numero"]: (r["periodo"], r["plazo"], r["previo"]) for r in regs} == {
        "V-1": ((2026, "1T"), "2026-01-26", False), "V-2": ((2026, "2T"), "2026-05-11", False), "V-3": ((2026, "3T"), "2026-08-18", False),
        "V-4": ((2026, "4T"), "2026-11-16", False), "C-1": ((2026, "1T"), "2026-02-16", False), "C-2": ((2026, "3T"), "2026-07-14", False)}
    lote = S.lote("E", {"nombre": "X", "nif": b.negocio["nif"]}, [r for r in regs if r["libro"] == "E"])
    valida(ET.tostring(lote), tmp_path)
    assert [e.text for e in lote.iter(f"{{{S.SII}}}Periodo")] == ["1T", "2T", "3T", "4T"]
    avisos = [x for _, x in preparar(b, 2026, 1)["avisos"]]
    assert any("SII por opción: el 303 sigue siendo de cada trimestre" in x for x in avisos) and not any("el 303 es mensual" in x for x in avisos)


@hay_xmllint
def test_entrar_en_el_sii_con_el_año_empezado(tmp_path):
    """Quien entra a mitad de año manda también lo de antes, de ese año, hasta el 31 de diciembre (art. 68 ter del Reglamento del IVA). Antes ni se
    mandaba ni se decía."""
    from facturas import ficheros_aeat as F
    from facturas.cuentas import guardar_terceros, preparar

    b = _por_opcion(tmp_path, "7")
    regs = {r["numero"]: r for r in S.Suministro(b).registros(2026)[0]}
    assert {n: (r["periodo"][1], r["plazo"], r["previo"]) for n, r in regs.items()} == {
        "V-1": ("1T", "2026-12-31", True), "V-2": ("2T", "2026-12-31", True), "C-1": ("1T", "2026-12-31", True),
        "V-3": ("3T", "2026-08-18", False), "C-2": ("3T", "2026-07-14", False), "V-4": ("4T", "2026-11-16", False)}
    dicho = next(x for g, x in preparar(b, 2026, 3)["avisos"] if g == "antes" and "por mandar" in x)
    assert "3 son de antes de entrar en el SII, este mismo año, y también van: hay hasta el 31/12/2026" in dicho
    # la marca de acogido por opción, solo desde que se entró
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Inventado, Negocio", "telefono": "600000000", "contacto": "Negocio"})
    assert [F.leer(F.hacer(b, 2026, t)[0]["303"], "303", 2026)[0]["DP30301", 22] for t in (2, 3)] == ["2", "1"]
    # un mes que no abre trimestre no puede ser
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"sii": "5"}, "version": h["version"] + 1})
    assert any("SII: empieza siempre con un trimestre" in x and "desde mayo" in x for _, x in preparar(b, 2026, 3)["avisos"])


def test_la_devolucion_mensual_que_empieza_a_mitad_de_año(tmp_path):
    """Lo que quedó a compensar en los trimestres de antes de entrar en el registro se pide con el primer mes (antes se perdía), y los 303 de
    esos trimestres no llevan la marca de la devolución mensual ni la piden."""
    from facturas import ficheros_aeat as F
    from facturas.cuentas import guardar_terceros, preparar

    b = _por_opcion(tmp_path, "7", "redeme", [("2026-01-20", 1000), ("2026-08-12", 3000)], [("2026-02-10", 3000), ("2026-05-05", 1000), ("2026-07-08", 500)])
    meses = {per: m for per, _, m in preparar(b, 2026, 3)["meses_303"]}
    assert list(meses) == ["1T", "2T", "07", "08", "09"]
    assert [(meses[k]["46"], meses[k].get("110", 0), meses[k]["71"], meses[k].get("73", 0)) for k in meses] == [
        (-420, 0, -420, 0), (-210, 420, -210, 0), (-105, 630, -735, 735), (630, 0, 630, 0), (0, 0, 0, 0)]
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Inventado, Negocio", "telefono": "600000000", "contacto": "Negocio"})
    con = {"devolver": True, "iban": "ES9121000418450200051332"}
    hechos = F.hacer(b, 2026, 2)[0] | F.hacer(b, 2026, 3, con)[0]
    assert {k: (campos["DP30301", 6], campos["DP30301", 12]) for k in hechos if k.startswith("303") for campos in [F.leer(hechos[k], "303", 2026)[0]]} == {
        "303:2T": ("C", "2"), "303:07": ("D", "1"), "303:08": ("I", "1"), "303:09": ("N", "1")}
    regs = {r["numero"]: r["periodo"] for r in S.Suministro(b).registros(2026)[0]}
    assert regs == {"V-1": (2026, "1T"), "C-1": (2026, "1T"), "C-2": (2026, "2T"), "V-2": (2026, 8), "C-3": (2026, 7)}


def test_lo_mandado_por_meses_pasa_a_su_trimestre(tmp_path):
    """Lo que se mandó con el periodo de un mes (versiones de antes, o si cambia el motivo) se da de baja allí y va como modificación en el suyo."""
    b = _por_opcion(tmp_path, motivo="")
    antes = [r for r in S.Suministro(b).registros(2026)[0] if r["numero"] == "V-1"]
    assert antes[0]["periodo"] == (2026, 1)
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"sii_motivo": "voluntario"}, "version": h["version"] + 1})
    ahora = [r for r in S.Suministro(b).registros(2026)[0] if r["numero"] == "V-1"]
    p = S.pendientes(ahora, [_fila(antes[0], "A0", "Correcto")])
    assert [r["periodo"] for r in p["baja"]] == [(2026, 1)] and [r["periodo"] for r in p["A1"]] == [(2026, "1T")] and not p["A0"]
    baja = S.baja("E", {"nombre": "X", "nif": b.negocio["nif"]}, [p["A1"][0]])
    assert next(baja.iter(f"{{{S.SII}}}Periodo")).text == "1T"
