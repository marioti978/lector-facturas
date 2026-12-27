import json
import shutil

import pytest

from facturas.bandeja import Bandeja
from facturas.cuentas import preparar, presentar
from facturas.despacho import Despacho
from facturas.ejemplo import crear as ejemplo
from facturas.mcp import Servidor
from facturas.propuestas import NoSePuede, Propuestas

PAN, ACEITE = "B00000018", "B00000059"


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "bar")
    return Bandeja(tmp_path / "bar")


def _130(b, t):
    return preparar(b, 2026, t)["modelos"][t - 1][1]


def test_gasto_sin_factura(b):
    p = Propuestas(b)
    antes = _130(b, 1)
    gasto = {
        "fecha": "2026-02-10",
        "concepto": "G45",
        "nombre": "Cuota de autónomo de febrero",
        "importe": 294,
    }
    r = p.proponer(
        "gasto_sin_factura", None, gasto, "Cargo de la TGSS del 10-feb", "agente:x"
    )
    assert (
        r["avisos"] == [] and _130(b, 1) == antes and b.hoja(2026)["otros"] == {}
    )  # nada cambia aún
    assert p.aceptar(r["id"]) == {"hecho": True}
    assert b.hoja(2026)["otros"]["1"] == [
        {
            "fecha": "2026-02-10",
            "concepto": "G45",
            "nombre": "Cuota de autónomo de febrero",
            "importe": "294,00",
            "nif": "",
            "retencion": "",
        }
    ]
    assert b.hoja(2026)["version"] == 1 and _130(b, 1) != antes
    with pytest.raises(NoSePuede, match="ya está apuntado"):
        p.proponer("gasto_sin_factura", None, gasto, "otra vez", "agente:x")
    for malo, texto in (
        ({**gasto, "concepto": "INV"}, "Tipo de gasto"),
        ({**gasto, "importe": -3}, "mayor que cero"),
        ({**gasto, "fecha": "2031-01-01"}, "El año va"),
        ({**gasto, "fecha": "2026-02-31"}, "fecha"),
    ):
        with pytest.raises(NoSePuede, match=texto):
            p.proponer("gasto_sin_factura", None, malo, "x", "agente:x")
    sueldo = p.proponer(
        "gasto_sin_factura",
        None,
        {
            "fecha": "2026-03-31",
            "concepto": "G04",
            "nombre": "Nómina de marzo",
            "importe": "1.200,50",
        },
        "x",
        "agente:x",
    )
    assert "111" in sueldo["avisos"][0]
    assert "avisos" in p.aceptar(sueldo["id"]) and p.aceptar(
        sueldo["id"], con_avisos=True
    ) == {"hecho": True}


def test_gasto_de_trimestre_presentado(b):
    p = Propuestas(b)
    r = p.proponer(
        "gasto_sin_factura",
        None,
        {"fecha": "2026-01-15", "concepto": "G24", "importe": 5},
        "Comisión",
        "agente:x",
    )
    presentar(b, 2026, 1)
    assert not p.ver("pendiente")[0]["sigue_igual"]
    with pytest.raises(NoSePuede):
        p.aceptar(r["id"])
    assert b.hoja(2026)["otros"] == {} and p.ver("caducada")
    with pytest.raises(NoSePuede, match="presentado"):
        p.proponer(
            "gasto_sin_factura",
            None,
            {"fecha": "2026-01-16", "concepto": "G24", "importe": 5},
            "Comisión",
            "agente:x",
        )


def test_tipo_de_proveedor(b):
    p = Propuestas(b)
    r = p.proponer(
        "tipo_proveedor",
        None,
        {"año": 2026, "nif": PAN, "concepto": "G01"},
        "Pan para vender: mercancía",
        "agente:x",
    )
    assert (
        r["avisos"] == []
        and p.ver("pendiente")[0]["datos"]["nombre"] == "Panadería Inventada SL"
    )
    assert p.aceptar(r["id"]) == {"hecho": True}
    assert b.hoja(2026)["tratos"][PAN]["concepto"] == "G01"
    assert {
        x["concepto"] for x in preparar(b, 2026, 1)["gastos"] if x["nif"] == PAN
    } == {"G01"}
    with pytest.raises(NoSePuede, match="ya tiene"):
        p.proponer(
            "tipo_proveedor",
            None,
            {"año": 2026, "nif": PAN, "concepto": "G01"},
            "x",
            "agente:x",
        )
    with pytest.raises(NoSePuede, match="No hay facturas"):
        p.proponer(
            "tipo_proveedor",
            None,
            {"año": 2026, "nif": "B99999999", "concepto": "G01"},
            "x",
            "agente:x",
        )
    # si una persona lo cambia antes de decidir, la propuesta caduca
    otra = p.proponer(
        "tipo_proveedor",
        None,
        {"año": 2026, "nif": PAN, "concepto": "G03"},
        "x",
        "agente:x",
    )
    assert "se cambia" in otra["avisos"][0]
    hoja = b.hoja(2026)
    hoja["tratos"][PAN]["concepto"] = "G22"
    b.guardar_hoja(2026, hoja)
    with pytest.raises(NoSePuede):
        p.aceptar(otra["id"])


def test_alta_de_bien(b):
    p = Propuestas(b)
    aceite = next(f["id"] for f in b.todas() if f["datos"]["nif_emisor"] == ACEITE)
    freidora = {"nombre": "Freidora", "clase": "maquinaria", "fecha": "2026-03-12"}
    with pytest.raises(NoSePuede, match="Clase"):
        p.proponer("bien_alta", None, {**freidora, "clase": "cocina", "valor": 150}, "x", "agente:x")
    with pytest.raises(NoSePuede, match="valor"):
        p.proponer("bien_alta", None, freidora, "x", "agente:x")  # sin factura, hace falta el valor
    mal = p.proponer("bien_alta", None, {**freidora, "valor": 192.3, "factura": aceite}, "x", "agente:x")
    assert "Según la factura, el bien vale" in mal["avisos"][0]  # 192,30 es el total con IVA
    r = p.proponer("bien_alta", None, {**freidora, "factura": aceite}, "Es una freidora", "agente:x")
    assert p.ver("retirada")[0]["id"] == mal["id"]  # la sustituye
    assert b.bienes["lista"] == [] and r["avisos"] == ["Su factura pasa a ser bien de inversión: deja de contar como gasto del trimestre y se amortiza"]
    gasto_antes = sum(x["gasto"] for x in preparar(b, 2026, 1)["gastos"] if x["nif"] == ACEITE)
    assert gasto_antes > 0 and "avisos" in p.aceptar(r["id"])
    assert p.aceptar(r["id"], con_avisos=True) == {"hecho": True}
    q = preparar(b, 2026, 1)
    assert sum(x["gasto"] for x in q["gastos"] if x["nif"] == ACEITE) == 0 and q["propuestas"] == []  # no cuenta dos veces
    (bien,) = b.bienes["lista"]
    assert (bien["nombre"], bien["clase"], bien["valor"], bien["factura"], bien["escaso"], b.bienes["version"]) == ("Freidora", "maquinaria", "180,00", aceite, "", 1)
    assert q["bienes"][0]["valor"] == 180 and bien["id"]
    with pytest.raises(NoSePuede, match="ya está dada de alta"):
        p.proponer("bien_alta", None, {**freidora, "factura": aceite}, "x", "agente:x")
    with pytest.raises(NoSePuede, match="aprobada"):
        dudosa = next(f["id"] for f in b.todas() if f["estado"] == "revisar")
        p.proponer("bien_alta", None, {**freidora, "factura": dudosa}, "x", "agente:x")
    cafetera = p.proponer("bien_alta", None, {"nombre": "Molinillo", "clase": "utiles", "fecha": "2026-02-01", "valor": "250", "escaso": True}, "x", "agente:x")
    assert p.aceptar(cafetera["id"]) == {"hecho": True} and b.bienes["lista"][1]["escaso"] == "1"
    # de un vehículo, el libro de bienes de inversión pide la matrícula
    furgoneta = {"nombre": "Furgoneta", "clase": "vehiculo", "fecha": "2026-02-01", "valor": "9000"}
    assert "Falta la matrícula" in p.proponer("bien_alta", None, furgoneta, "x", "agente:x")["avisos"][0]
    r = p.proponer("bien_alta", None, furgoneta | {"identificador": "1234 BCD"}, "x", "agente:x")
    assert not r["avisos"] and p.aceptar(r["id"]) == {"hecho": True} and b.bienes["lista"][2]["identificador"] == "1234 BCD"


def test_mcp(b, tmp_path):
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("bar", b.carpeta)
    s = Servidor(d)
    s.atender(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "prueba"}},
        }
    )

    def llamar(nombre, **a):
        r = s.atender(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": nombre, "arguments": {"cliente": "bar", **a}},
            }
        )["result"]
        return r["isError"], (
            r["content"][0]["text"]
            if r["isError"]
            else json.loads(r["content"][0]["text"])
        )

    ok, v = llamar("pendiente_libros", año=2026)
    assert (
        not ok
        and {x["nif"] for x in v["proveedores_sin_tipo"]} == {PAN, ACEITE, "B00000042"}
        and "G45" in v["tipos_de_gasto"]
        and "maquinaria" in v["clases_de_bien"]
    )
    assert (
        v["presentados"] == [] and v["gastos_sin_factura"]["1"]["a_mano"] == []
    )
    assert llamar(
        "proponer_libros", accion="tipo_proveedor", año=2026, nif=PAN, concepto="G01"
    )[0]  # sin motivo
    ok, r = llamar(
        "proponer_libros",
        accion="tipo_proveedor",
        año=2026,
        nif=PAN,
        concepto="G01",
        motivo="Pan para vender",
    )
    assert not ok and r["estado"] == "pendiente"
    ok, r = llamar(
        "proponer_libros",
        accion="gasto_sin_factura",
        fecha="2026-02-10",
        concepto="G45",
        importe=294,
        motivo="Cuota",
        conversacion="c-9",
    )
    assert not ok
    assert (
        len(llamar("propuestas", estado="pendiente")[1]["propuestas"]) == 2
        and b.hoja(2026)["tratos"] == {}
    )
    assert "c-9" in d.registro.read_text() and "294" not in d.registro.read_text()


def test_en_para_decidir_se_ve_lo_que_se_acepta(b):
    """Solo salía «Apuntar un gasto sin factura en el trimestre», con «Aceptar» al lado: no se veía ni de cuánto era. Y las que ya no valen se contaban como por decidir."""
    from facturas.para_decidir import ver

    p = Propuestas(b)
    p.proponer("gasto_sin_factura", None, {"fecha": "2026-02-10", "concepto": "G45", "nombre": "Cuota de febrero", "importe": 294}, "Cargo de la TGSS", "agente:x")
    p.proponer("dato_anio", None, {"año": 2026, "campo": "epigrafe", "valor": "673.2"}, "Lo dice el alta", "agente:x")
    p.proponer("tipo_proveedor", None, {"año": 2026, "nif": PAN, "concepto": "G01"}, "Es la panadería", "agente:x")
    suyas = {c["propone"]["tipo"]: c for c in ver(b)["cosas"] if c["tipo"] == "agente"}
    assert suyas["gasto_sin_factura"]["titulo"] == "Gasto sin factura: Cuota de febrero, 294,00 €" and suyas["gasto_sin_factura"]["propone"]["datos"]["fila"]["fecha"] == "2026-02-10"
    assert suyas["dato_anio"]["titulo"].endswith("de 2026: 673.2") and suyas["tipo_proveedor"]["titulo"].startswith("Tipo de gasto de ")
    assert p.pendientes() == 3
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"epigrafe": "671.5"}, "version": h["version"] + 1})  # una persona lo escribe antes
    assert p.pendientes() == 2 and {c["propone"]["tipo"] for c in ver(b)["cosas"] if c["tipo"] == "agente"} == {"gasto_sin_factura", "tipo_proveedor"}


def test_el_dia_en_que_empezo_propuesto_vale_en_todos_los_años(b):
    """Al aceptarlo se guardaba solo en la hoja de ese año, y manda el más antiguo que diga alguna (`inicio.escrito`): corregido a uno posterior, seguía contando el de antes."""
    from facturas.inicio import escrito

    for año in (2026, 2027):
        h = b.hoja(año)
        b.guardar_hoja(año, h | {"datos": h["datos"] | {"inicio": "2026-01-05"}, "version": h["version"] + 1})
    p = Propuestas(b)
    p.proponer("dato_anio", None, {"año": 2027, "campo": "inicio", "valor": "2026-10-05"}, "Lo dice el alta", "agente:x")
    x, = p.ver("pendiente")
    p.aceptar(x["id"])
    assert b.hoja(2026)["datos"]["inicio"] == b.hoja(2027)["datos"]["inicio"] == "2026-10-05" == escrito(b).isoformat()
