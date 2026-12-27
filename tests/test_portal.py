import http.client
import json
import shutil
import threading
from contextlib import contextmanager
from datetime import date
from urllib.parse import quote

import pytest

from facturas.banco import Banco
from facturas.despacho import Despacho
from facturas.ejemplo import crear as ejemplo
from facturas.portal import NoVale, Portal, buscar, huella_enlace, sugerencias
from facturas.propuestas import Propuestas
from ventanas import ventanas

PDF = b"%PDF-1.4\n%prueba\n"


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def d(tmp_path, molde):
    d = Despacho(tmp_path / "conf" / "despacho.json")
    for k in ("uno", "dos"):
        shutil.copytree(molde, tmp_path / k)
        d.alta(f"bar-{k}", tmp_path / k)
    return d


def _token(url):
    return url.rsplit("/", 1)[1]


def test_enlace(d):
    p = Portal(d.bandeja("bar-uno"))
    with pytest.raises(ValueError):
        p.enlace_nuevo("ftp://x")
    url = p.enlace_nuevo("https://portal.ejemplo.es/")
    t = _token(url)
    assert url.startswith("https://portal.ejemplo.es/p/") and len(t) == 43
    assert (
        t not in p.f.read_text() and huella_enlace(t) in p.f.read_text()
    )  # solo se guarda la huella
    assert (
        buscar(d, t)[1] == "bar-uno"
        and buscar(d, "x" * 43) is None
        and buscar(d, "../../etc") is None
    )
    otro = _token(p.enlace_nuevo("https://portal.ejemplo.es"))
    assert buscar(d, t) is None and buscar(d, otro)  # el nuevo anula el anterior
    p.anular()
    assert buscar(d, otro) is None


def test_peticiones_y_subidas(d):
    b = d.bandeja("bar-uno")
    p = Portal(b)
    i = p.pedir("La factura de la luz de marzo", "persona")
    with pytest.raises(ValueError):
        p.pedir("La factura de la luz de marzo", "persona")  # ya está abierta
    for nombre, contenido, texto in (
        ("virus.exe", b"MZ", "Solo se aceptan"),
        ("a.pdf", b"", "vacío"),
        ("a.pdf", b"<html>", "no parece"),
        ("a.pdf", PDF + b"x" * 20_000_001, "20 MB"),
    ):
        with pytest.raises(NoVale, match=texto):
            p.subir(nombre, contenido)
    antes = {f for f, _ in ((x[1].name, 0) for x in b.nuevas())}
    f = p.subir("../../luz marzo.pdf", PDF, i)
    assert (
        f.startswith("portal-")
        and f.endswith("luz marzo.pdf")
        and (b.carpeta / f).exists()
        and "/" not in f
    )
    assert {x[1].name for x in b.nuevas()} - antes == {
        f
    }  # sale como factura nueva para leer
    e = p.subir("extracto.csv", b"Fecha;Concepto;Importe\n")
    assert (b.carpeta / "Del cliente" / e).exists()
    pet = p.leer()["peticiones"][0]
    assert pet["estado"] == "respondida" and pet["respuestas"][0]["fichero"] == f
    p.responder(i, "Es la única que tengo")
    p.cerrar(i)
    with pytest.raises(NoVale):
        p.responder(i, "otra")
    with pytest.raises(NoVale):
        p.subir("b.pdf", PDF, i)  # cerrada
    assert p.para_el_cliente(hoy=date(2026, 4, 2))["peticiones"] == []


def test_un_extracto_en_xml_no_es_una_factura(d):
    """El camt.053 del banco se quedaba con las facturas, y salía por revisar como una factura electrónica que no se entiende."""
    p = Portal(d.bandeja("bar-uno"))
    p.subir("extracto.xml", b'<?xml version="1.0"?><Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt/></Document>')
    p.subir("factura.xml", b'<?xml version="1.0"?><Invoice/>')
    p.subir("movimientos.csv", "Fecha\tConcepto\tImporte\n".encode("utf-16"))
    assert [s["carpeta"] for s in p.leer()["subidas"]] == ["Del cliente", "", "Del cliente"]
    with pytest.raises(NoVale, match="descárgalo en CSV"):
        p.subir("extracto.xls", b"<html><table></table></html>")


def test_un_extracto_que_es_una_pagina_web_vale(d):
    """Muchos bancos llaman «.xls» a una página con la tabla dentro: el programa la lee en «Banco», pero al cliente no se le dejaba mandarla."""
    p = Portal(d.bandeja("bar-uno"))
    tabla = "<html><table><tr><th>Fecha</th><th>Concepto</th><th>Importe</th></tr><tr><td>05/02/2026</td><td>LUZ</td><td>-50,00</td></tr></table>{}</html>"
    f = p.subir("movimientos.xls", tabla.format("").encode())
    assert p.leer()["subidas"][-1]["carpeta"] == "Del cliente"
    b = d.bandeja("bar-uno")
    Banco(b).meter(f, (b.carpeta / "Del cliente" / f).read_bytes())
    assert [(m["texto"], m["importe"]) for m in Banco(b).ver()["movimientos"]] == [("LUZ", -50.0)]
    for mal in ("<script>alert(1)</script>", "<IFRAME src=x>", "<object data=x>"):
        with pytest.raises(NoVale, match="descárgalo en CSV"):
            p.subir("movimientos.xls", tabla.format(mal).encode())
    with pytest.raises(NoVale, match="descárgalo en CSV"):  # una página cualquiera
        p.subir("otra.xls", b"<html><table><tr><td>Hola</td></tr></table></html>")
    # con filas quitadas también es un extracto: el despacho verá al añadirlo que no casa, y decirle al cliente que lo baje en CSV no arregla nada
    filas = "".join(f"<tr><td>0{n}/02/2026</td><td>PAGO</td><td>-5,00</td><td>{900 - n * n},00</td></tr>" for n in range(1, 8))
    p.subir("filtrado.xls", f"<html><table><tr><th>Fecha</th><th>Concepto</th><th>Importe</th><th>Saldo</th></tr>{filas}</table></html>".encode())
    assert p.leer()["subidas"][-1]["carpeta"] == "Del cliente"


def test_sugerencias(d):
    from test_pantalla import BUENA, meter

    b = d.bandeja("bar-uno")
    Banco(b).meter("e.csv", "Fecha;Concepto;Importe\n09/02/2026;IMPUESTOS AEAT MODELO 303;-60,00\n10/02/2026;CARGO RARO;-50,00\n".encode())
    s = sugerencias(b, hoy=date(2026, 4, 15))
    textos = [x["texto"] for x in s]
    assert not any("60,00" in x for x in textos)  # de un impuesto no hay ninguna factura que pedir
    assert any("cargo de 50,00 € del 10/02/2026" in x for x in textos) and any(
        "extracto del banco desde el 11/02/2026" in x for x in textos
    )
    assert {x["clave"].split(":")[0] for x in s} >= {"cargo", "extracto"}
    Portal(b).pedir(s[0]["texto"], "persona", s[0]["clave"])
    assert Portal(b).leer()["peticiones"][0]["clave"] == s[0]["clave"]
    assert s[0] not in sugerencias(b, hoy=date(2026, 4, 15))  # lo ya pedido no se repite
    for i, f in enumerate(("2025-11-30", "2025-12-31")):  # la panadería llega cada mes desde noviembre
        pan = {**BUENA, "emisor": "Panadería Inventada SL", "nif_emisor": "B00000018", "numero_factura": f"PI-{i}", "fecha": f}
        b.decidir(meter(b, f"pan{i}", pan), "aprobada", pan)
    s = sugerencias(b, hoy=date(2026, 5, 10))
    pan = next(
        x
        for x in s
        if x["texto"].startswith("Nos falta la factura de Panadería Inventada SL de")
    )
    assert pan["clave"] == "mes:B00000018:2026:3" and pan["texto"].endswith("de marzo.")
    with pytest.raises(ValueError):
        Portal(b).pedir("Algo", "persona", clave="cualquier:cosa")


def test_se_cierran_solas(d):
    """Lo pedido con clave se cierra solo cuando llega: la factura de esos meses, el cargo explicado, un extracto más nuevo. Lo escrito
    a mano, nunca."""
    from test_pantalla import BUENA, meter

    b = d.bandeja("bar-uno")
    banco = Banco(b)
    banco.meter(
        "e.csv", "Fecha;Concepto;Importe\n10/02/2026;CARGO RARO;-50,00\n".encode()
    )
    p = Portal(b)
    hoy = date(2026, 4, 15)
    for x in sugerencias(b, hoy=hoy):
        p.pedir(x["texto"], "persona", x["clave"])
    p.pedir("La escritura del local", "persona")
    pan = {**BUENA, "emisor": "Panadería Inventada SL", "nif_emisor": "B00000018"}
    p.pedir(
        "Nos falta la factura de Panadería Inventada SL de marzo.",
        "persona",
        "mes:B00000018:2026:3",
    )
    assert p.repasar() == 0 and "- La escritura del local" in p.mensaje(
        "Despacho Inventado"
    )
    assert p.mensaje("Despacho Inventado").endswith("Gracias.\nDespacho Inventado")
    # llega la factura de marzo de la panadería
    b.decidir(
        meter(b, "pan3", {**pan, "numero_factura": "PI-3", "fecha": "2026-03-31"}),
        "aprobada",
        {**pan, "numero_factura": "PI-3", "fecha": "2026-03-31"},
    )
    assert p.repasar() == 1
    # el cargo raro: el cliente dice qué es y la persona lo da por explicado
    cargo = next(m for m in banco.ver()["movimientos"] if m["texto"] == "CARGO RARO")
    banco.no_lleva(cargo["id"], "G24")
    # y un extracto más nuevo
    banco.meter("f.csv", "Fecha;Concepto;Importe\n02/04/2026;OTRO;-10,00\n".encode())
    assert p.repasar() == 2
    v = {x["texto"][:20]: x for x in p.leer()["peticiones"]}
    assert all(
        x["estado"] == "cerrada" and x["resuelta"]
        for k, x in v.items()
        if k != "La escritura del loc"
    )
    assert v["La escritura del loc"]["estado"] == "abierta"
    assert [x["texto"] for x in p.para_el_cliente(hoy=hoy)["peticiones"]] == [
        "La escritura del local"
    ]
    assert p.mensaje() == "Hola, " + b.negocio["nombre"] + ":\n\nPara tener tus cuentas al día te pedimos:\n- La escritura del local\n\n" \
        "Puedes subirlo en tu portal, con el enlace que te dimos, o contestar allí si algo no aplica.\n\nGracias."


def _pedir(s):
    def pedir(metodo, ruta, cuerpo=None, **cab):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(metodo, ruta, cuerpo, cab)
        r = c.getresponse()
        crudo = r.read()
        return r.status, (
            json.loads(crudo) if "json" in r.headers["Content-Type"] else crudo
        )

    return pedir


def test_servidor_del_portal(d):
    from facturas.portal_servidor import servidor

    uno, dos = Portal(d.bandeja("bar-uno")), Portal(d.bandeja("bar-dos"))
    t1, t2 = (
        _token(uno.enlace_nuevo("http://127.0.0.1:8350")),
        _token(dos.enlace_nuevo("http://127.0.0.1:8350")),
    )
    i = uno.pedir("El extracto de marzo", "persona")
    s = servidor(d, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = _pedir(s)
        assert (
            pedir("GET", f"/p/{t1}")[0] == 200 and pedir("GET", "/portal.js")[0] == 200
        )
        v = pedir("GET", f"/p/{t1}/datos")[1]
        assert (
            v["negocio"] == "Bar de Ejemplo"
            and v["peticiones"][0]["id"] == i
            and "plazos" in v
        )
        for mala in (
            "/p/" + "x" * 43,
            f"/p/{t1}/../../.facturas",
            "/",
            "/api/facturas",
            f"/p/{t1}/nada",
        ):
            assert pedir("GET", mala)[0] == 404
        assert (
            pedir("POST", f"/p/{t1}/subir", PDF, **{"X-Nombre": "a.pdf"})[0] == 404
        )  # sin la cabecera propia del portal
        st, r = pedir(
            "POST",
            f"/p/{t1}/subir",
            PDF,
            **{
                "X-Portal": "1",
                "X-Nombre": quote("factura ñ.pdf"),
                "X-Peticion": str(i),
            },
        )
        assert (
            st == 200
            and r["peticiones"][0]["estado"] == "respondida"
            and "factura" in r["subidas"][0]["fichero"]
        )
        assert (
            pedir(
                "POST",
                f"/p/{t1}/subir",
                b"MZ",
                **{"X-Portal": "1", "X-Nombre": "x.exe"},
            )[0]
            == 409
        )
        st, r = pedir(
            "POST",
            f"/p/{t1}/responder",
            json.dumps({"id": i, "texto": "Mandado"}),
            **{"X-Portal": "1"},
        )
        assert st == 200 and r["peticiones"][0]["respuestas"][-1]["texto"] == "Mandado"
        assert (
            pedir("GET", f"/p/{t2}/datos")[1]["peticiones"] == []
        )  # cada cliente ve solo lo suyo
        assert '"cliente:bar-uno"' in d.registro.read_text()
    finally:
        s.shutdown()
        s.server_close()


def test_pantalla_y_agente(d):
    from facturas.mcp import Servidor
    from facturas.pantalla import servidor
    from test_usuarios import _pedir as pedir_json

    b = d.bandeja("bar-uno")
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = pedir_json(s)
        v = pedir("GET", "/api/portal")[1]
        assert v["activo"] is False and "sugerencias" in v
        r = pedir("POST", "/api/portal/enlace", {"base": "https://portal.ejemplo.es"})[
            1
        ]
        assert r["activo"] and r["enlace"].startswith("https://portal.ejemplo.es/p/")
        assert (
            pedir("GET", "/api/portal")[1]["enlace"] is None
        )  # el enlace solo se ve al crearlo
        r = pedir("POST", "/api/portal/pedir", {"texto": "La factura del gestor"})[1]
        assert r["peticiones"][0]["texto"] == "La factura del gestor"
        assert (
            pedir("POST", "/api/portal/pedir", {"texto": "La factura del gestor"})[0]
            == 409
        )
        assert (
            pedir("POST", "/api/portal/cerrar", {"id": r["peticiones"][0]["id"]})[1][
                "peticiones"
            ][0]["estado"]
            == "cerrada"
        )
        # lo sugerido, de una vez y con su clave; el mensaje para el cliente lo lleva
        Banco(b).meter("e.csv", f"Fecha;Concepto;Importe\n{date.today():%d/%m/%Y};CARGO RARO;-50,00\n".encode())
        sugeridas = pedir("GET", "/api/portal")[1]["sugerencias"]
        assert any(x["clave"].startswith("cargo:") for x in sugeridas)
        r = pedir("POST", "/api/portal/pedir_todo", {})[1]
        assert r["sugerencias"] == [] and {x["clave"] for x in sugeridas} <= {p.get("clave") for p in r["peticiones"]}
        assert "CARGO RARO" in r["mensaje"] and r["resueltas"] == 0
        cargo = next(m for m in Banco(b).ver()["movimientos"] if m["texto"] == "CARGO RARO")
        Banco(b).no_lleva(cargo["id"], "G24")
        r = pedir("GET", "/api/portal")[1]
        assert r["resueltas"] == 1 and "CARGO RARO" not in r["mensaje"]
    finally:
        s.shutdown()
        s.server_close()

    m = Servidor(d)
    llamar = lambda n, **a: json.loads(
        m.atender(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": n, "arguments": {"cliente": "bar-uno", **a}},
            }
        )["result"]["content"][0]["text"]
    )  # noqa: E731
    assert llamar("portal_cliente")["enlace_activo"]
    r = llamar(
        "proponer_peticion",
        texto="¿Tienes la factura del seguro de enero?",
        motivo="Llega cada mes y falta",
    )
    assert r["estado"] == "pendiente" and not any(
        "seguro" in p["texto"] for p in Portal(b).leer()["peticiones"]
    )
    assert Propuestas(b).aceptar(r["id"]) == {"hecho": True}
    assert (
        Portal(b).leer()["peticiones"][-1]["texto"]
        == "¿Tienes la factura del seguro de enero?"
    )


def test_marca_del_despacho(d, tmp_path):
    """El portal se presenta con el nombre, el logo y el color del despacho; un color que no se lee se oscurece lo justo."""
    from facturas.despacho import contraste
    from facturas.portal_servidor import servidor

    assert d.marca() == {"nombre": "", "color": "", "logo": False}
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 100)
    avisos = d.poner_marca("Gestoría Inventada", "#ffcc00", logo)
    m = d.marca()
    assert m["nombre"] == "Gestoría Inventada" and m["logo"] and m["color"] != "#ffcc00" and contraste(m["color"]) >= 4.5 and avisos
    assert d.poner_marca(color="#1d3fae") == [] and d.marca()["color"] == "#1d3fae"
    for malo, texto in ((dict(color="azul"), "#RRGGBB"), (dict(logo=tmp_path / "x.svg"), "PNG")):
        (tmp_path / "x.svg").write_text("<svg/>")
        with pytest.raises(ValueError, match=texto):
            d.poner_marca(**malo)
    t = _token(Portal(d.bandeja("bar-uno")).enlace_nuevo("http://127.0.0.1:8350"))
    s = servidor(d, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = _pedir(s)
        assert pedir("GET", f"/p/{t}/datos")[1]["marca"]["nombre"] == "Gestoría Inventada"
        assert pedir("GET", f"/p/{t}/logo")[1].startswith(b"\x89PNG")
        assert pedir("GET", "/p/" + "x" * 43 + "/logo")[0] == 404  # sin un enlace bueno, nada
    finally:
        s.shutdown()
        s.server_close()
    d.poner_marca(quitar=True)
    assert d.marca() == {"nombre": "", "color": "", "logo": False}


@contextmanager
def _sirve(s):
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.server_port}"
    finally:
        s.shutdown()
        s.server_close()


def _portal(d):
    from facturas.portal_servidor import servidor

    return _sirve(servidor(d, 0))


# --- lo que ve de sus impuestos ---
def test_los_resumenes_no_salen_a_pagar(d, tmp_path, monkeypatch):
    """El 390 lleva el IVA de todo el año, y el cliente leía «modelo 390, 3.276,00 € a pagar» al lado del 303. Con los demás resúmenes tampoco se paga nada: ni una cifra."""
    from facturas import pasos, resumen

    b = d.bandeja("bar-uno")
    p = {tuple(x["modelos"]): x for x in Portal(b).para_el_cliente(hoy=date(2027, 1, 12))["plazos"]}
    assert "390" in [m for k in p for m in k] and all(m in pasos.SE_PAGAN for x in p.values() for m, _ in x["importes"])  # con un negocio de verdad
    todos = ["303", "309", "130", "131", "111", "115", "390", "190", "180", "184", "347", "349", "369", "202", "200", "100", "102"]
    plazos = [{"fecha": "2027-02-01", "modelos": [m], "importes": [(m, 817.0)]} for m in todos] + [
        {"fecha": "2027-02-01", "modelos": ["303", "130"], "importes": [("303", -24.0), ("130", -5.0)], "hechos": ["303"]}, {"fecha": "2027-02-01", "modelos": ["130"], "importes": [("130", 90.0)], "entre": 2},
        {"fecha": "2027-02-01", "modelos": ["303", "390"], "importes": [("303", 500.0), ("390", 900.0)], "presentado": True}]
    monkeypatch.setattr(resumen, "ver", lambda b, hoy=None: {"plazos": plazos})
    t = _token(Portal(b).enlace_nuevo("http://127.0.0.1:8350"))
    with _portal(d) as url:
        dicho = ventanas(tmp_path, "const v = await ventana(url); return v.todos('#plazos li').map(x => x.textContent.replace('Hasta el 01/02/2027: modelo ', ''));", url=f"{url}/p/{t}")
    por = dict(zip(todos, dicho))
    assert {m for m, x in por.items() if "€ a pagar" in x} == {"303", "309", "130", "131", "111", "115", "369", "202", "200"}
    assert {m for m, x in por.items() if x.endswith("resumen: no se paga nada.")} == {"390", "190", "180", "184", "347", "349"}
    assert por["390"] == "390 (IVA de todo el año), resumen: no se paga nada." and "€" not in por["100"] + por["102"]  # la renta es una estimación: sin cifra
    assert not any("((" in x or "))" in x or x.count("(") > 1 for x in por.values()), por  # «130 (IRPF (pago fraccionado))»
    assert dicho[len(todos):] == ["303 (IVA), 24,00 € a favor, ya presentado; modelo 130 (IRPF, pago a cuenta), nada que pagar.", "130 (IRPF, pago a cuenta), 90,00 € a pagar entre los 2.",
                                   "303 (IVA), salió a pagar 500,00 €; modelo 390 (IVA de todo el año), resumen: no se paga nada. Ya presentado."]


# --- lo que manda: que el despacho se entere ---
CSV = "Fecha;Concepto;Importe\n11/01/2026;PAGO RARO;-50,00\n12/01/2026;OTRO RARO;-20,00\n".encode()


def _cuenta(b, hoy=date(2026, 4, 2)):
    """Dónde se dice lo que ha llegado: {texto: n} de «Inicio»; lo del tablero, los avisos del trimestre, «Para decidir» y los pasos, en singular o en plural."""
    from facturas import cuentas, para_decidir, pasos, resumen, revision

    de_lo_que_llega = lambda t: "sin leer" in t or "xtracto" in t or "han llegado" in t.lower() or "ha llegado" in t  # noqa: E731
    return {
        "inicio": {c["texto"]: c["n"] for c in resumen.ver(b, hoy)["pendiente"] if de_lo_que_llega(c["texto"])},
        "tablero": [a["texto"] for a in revision.alertas(b, hoy) if de_lo_que_llega(a["texto"]) and a["gravedad"] == "revisa"],
        "trimestre": [x for g, x in cuentas.preparar(b, 2026, 1)["avisos"] if de_lo_que_llega(x) and g == "antes"],
        "decidir": [(c["titulo"], c["enlace"], c["gravedad"]) for c in para_decidir.ver(b, hoy)["cosas"] if de_lo_que_llega(c["titulo"])],
        "pasos": [s["titulo"] for s in pasos.ver(b, hoy)["pasos"] if de_lo_que_llega(s["titulo"])],
    }


def _vacia(d):
    """La carpeta de un cliente sin nada por leer."""
    for f in (b := d.bandeja("bar-uno")).carpeta.iterdir():
        if f.is_file():
            f.unlink()
    return b


def test_lo_que_manda_el_cliente_se_cuenta_hasta_que_se_resuelve(d):
    """Con una factura sin leer y un extracto sin añadir, «Inicio» decía «Nada: todo está al día», y se podía presentar el trimestre sin ellos."""
    b = _vacia(d)
    nada = {"inicio": {}, "tablero": [], "trimestre": [], "decidir": [], "pasos": []}
    assert _cuenta(b) == nada
    p = Portal(b)
    luz, extracto = p.subir("luz.pdf", PDF), p.subir("extracto enero.csv", CSV)
    una, otro = "1 factura sin leer en la carpeta", "1 extracto recibido sin añadir en «Banco»"
    assert _cuenta(b) == {
        "inicio": {"facturas sin leer en la carpeta": 1, "extractos recibidos sin añadir en «Banco»": 1},
        "tablero": [una + ".", otro + "."],
        "trimestre": ["Facturas sin leer en la carpeta (1): luz.pdf. Hasta que se lean, en «Facturas», no están en las cuentas.",
                      "Extractos recibidos sin añadir en «Banco» (1): extracto enero.csv. Hasta que se añadan no se ve si falta alguna factura."],
        "decidir": [(una, "/", "antes"), (otro, "/banco", "antes")],  # una vez cada cosa, y lleva a donde se hace
        "pasos": ["Lee una factura que ha llegado", "Han llegado movimientos del banco: añádelos en «Banco»"]}
    assert [(x["fichero"], x["nombre"], x["movil"]) for x in Banco(b).ver()["recibidos"]] == [(extracto, "extracto enero.csv", False)]
    p.subir("agua.pdf", PDF + b"2")
    p.subir("febrero.csv", CSV.replace(b"/01/", b"/02/"))
    assert _cuenta(b)["inicio"] == {"facturas sin leer en la carpeta": 2, "extractos recibidos sin añadir en «Banco»": 2} and _cuenta(b)["decidir"][0][0] == "2 facturas sin leer en la carpeta"
    # leerlas y añadirlos (o decir que no hace falta) lo deja a cero
    for i, f in list(b.nuevas()):
        b.guardar(i, f, "", {"leido": None, "contraste": None, "visto": False, "coste": 0})
    Banco(b).meter(extracto, (b.carpeta / "Del cliente" / extracto).read_bytes())
    p.visto(next(x["fichero"] for x in Banco(b).ver()["recibidos"]))
    assert _cuenta(b) == nada
    # el que se quita de «Banco» vuelve a esperar, y el que se borra de la carpeta, no
    Banco(b).quitar(Banco(b).ver()["extractos"][0]["id"])
    assert _cuenta(b)["inicio"] == {"extractos recibidos sin añadir en «Banco»": 1}
    (b.carpeta / "Del cliente" / extracto).unlink()
    assert _cuenta(b) == nada and luz


def test_en_el_trimestre_presentado_lo_que_llega_no_avisa(d):
    from facturas import cuentas

    b = _vacia(d)
    cuentas.presentar(b, 2026, 1)
    Portal(b).subir("luz.pdf", PDF)
    assert not [x for _, x in cuentas.preparar(b, 2026, 1)["avisos"] if "sin leer" in x] and [x for _, x in cuentas.preparar(b, 2026, 2)["avisos"] if "sin leer" in x]


def test_para_saber_lo_que_esta_sin_leer_no_se_abren_todas(d, monkeypatch):
    """El tablero del despacho lo pregunta de cada cliente: leer del disco todas sus facturas, cada vez, son segundos. Solo se abren las que no se sabe."""
    from facturas import bandeja

    b = _vacia(d)
    for n in range(4):
        (b.carpeta / f"{n}.pdf").write_bytes(PDF + bytes([n]))
    for i, f in list(b.nuevas()):
        b.guardar(i, f, "", {"leido": None, "contraste": None, "visto": False, "coste": 0})
    with b._db() as db:  # leídas dentro de un rato: después de su última fecha
        db.execute("UPDATE facturas SET leida = datetime('now', '+1 minute')")
    abiertas, de_verdad = [], bandeja._resumen
    monkeypatch.setattr(bandeja, "_resumen", lambda f, antes: abiertas.append(f.name) or de_verdad(f, antes))
    bandeja._RESUMENES.clear()
    assert b.por_leer() == [] and abiertas == []
    (b.carpeta / "nueva.pdf").write_bytes(PDF + b"nueva")
    assert [f.name for f in b.por_leer()] == ["nueva.pdf"] and abiertas == ["nueva.pdf"]
    with b._db() as db:  # la que ha cambiado desde que se leyó se mira
        db.execute("UPDATE facturas SET leida = '2020-01-01 00:00:00' WHERE fichero = '1.pdf'")
    (b.carpeta / "1.pdf").write_bytes(PDF + b"otra")
    assert sorted(f.name for f in b.por_leer()) == ["1.pdf", "nueva.pdf"] == sorted(f.name for _, f in b.nuevas())


def test_la_electronica_que_manda_entra_al_momento(d):
    """La factura electrónica se guardaba, y hasta que alguien volvía a abrir la carpeta no estaba en ningún sitio: ni leída ni por leer."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent / "casos"))
    from comun import ubl

    b = _vacia(d)
    Portal(b).subir("papeleria.xml", ubl("Papelería Ficticia SL", "B00011841", "Bar de Ejemplo", b.negocio["nif"], "PF-1", "2026-02-10", [("Material", 100, 21)]).encode())
    assert [f["datos"]["numero_factura"] for f in b.todas() if f["fichero"].endswith("papeleria.xml")] == ["PF-1"]


def test_cada_fichero_se_abre_y_solo_los_suyos(d, tmp_path):
    """En «Lo que ha mandado» los ficheros eran texto: el extracto había que buscarlo en el disco. Se abren los de esa lista, donde se dejaron, y nada más."""
    from facturas.pantalla import servidor

    b = _vacia(d)
    p = Portal(b)
    luz, extracto = p.subir("luz ñ.pdf", PDF), p.subir("extracto.csv", CSV)
    otro = Portal(d.bandeja("bar-dos")).subir("ajena.pdf", PDF)
    (b.carpeta / "suelta.pdf").write_bytes(PDF)
    fuera = tmp_path / "secreto.pdf"
    fuera.write_bytes(b"%PDF secreto")
    d_ = p.leer()
    for mala in ("../secreto.pdf", "/etc/hostname", "enlace.pdf", ".facturas", ".."):  # aunque alguien los pusiera en la lista
        d_["subidas"].append({"cuando": "2026-01-01T00:00:00+00:00", "fichero": mala, "carpeta": "", "bytes": 1, "peticion": None})
    (b.carpeta / "enlace.pdf").symlink_to(fuera)
    b._escribir("portal.json", d_)
    assert p.donde(luz) == b.carpeta / luz and p.donde(extracto) == b.carpeta / "Del cliente" / extracto
    s = servidor(b, 0)
    with _sirve(s):
        pide = _pedir(s)
        assert pide("GET", "/api/portal/fichero/" + quote(luz))[:2] == (200, PDF) and pide("GET", "/api/portal/fichero/" + quote(extracto))[1] == CSV
        for mala in ("../secreto.pdf", "/etc/hostname", "enlace.pdf", ".facturas", "..", "suelta.pdf", otro, "..%2Fsecreto.pdf", "Del cliente/" + extracto):
            assert p.donde(mala) is None and pide("GET", "/api/portal/fichero/" + quote(mala, safe=""))[0] == 404, mala
        suyas = {x["nombre"]: x for x in pide("GET", "/api/portal")[1]["subidas"]}
    assert (suyas["luz ñ.pdf"]["esta"], suyas["luz ñ.pdf"]["sin_anadir"]) == (True, False) and suyas["extracto.csv"]["sin_anadir"] is True and suyas["enlace.pdf"]["esta"] is False


def test_el_extracto_recibido_se_anade_de_un_clic(d, tmp_path):
    from facturas.pantalla import servidor

    b = _vacia(d)
    p = Portal(b)
    p.subir("enero.csv", CSV)
    p.subir("notas.txt", b"hola, os mando luego lo que falta")
    with _sirve(servidor(b, 0)) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/banco'), sale = {}, lineas = () => v.todos('#recibidos li').map(v.dice), li = t => v.todos('#recibidos li').find(x => x.textContent.includes(t));
          sale.antes = lineas();
          await v.pulsa(v.boton('Añadirlo', li('enero.csv')));
          sale.anadido = [lineas(), v.avisos.at(-1), v.dice('extractos')];
          await v.pulsa(v.boton('Añadirlo', li('notas.txt')));
          sale.no_es = [lineas().length, v.avisos.at(-1)];
          await v.pulsa(v.boton('No hace falta', li('notas.txt')));
          sale.fin = [v.$('recibidos').hidden, v.avisos.at(-1)];
          return sale;""", url=url)
    hoy = f"{date.today():%d/%m/%Y}"
    assert r["antes"] == [f"El cliente ha mandado un extracto el {hoy}: enero.csvAñadirloNo hace falta", f"El cliente ha mandado un extracto el {hoy}: notas.txtAñadirloNo hace falta", "Añadir los 2"]
    assert len(r["anadido"][0]) == 1 and r["anadido"][1].startswith("2 movimientos nuevos") and "enero.csv, del 11/01/2026 al 12/01/2026" in r["anadido"][2] and "portal-" not in r["anadido"][2]
    assert r["no_es"][0] == 1 and "Si no es un extracto, pulsa «No hace falta»." in r["no_es"][1]
    assert r["fin"] == [True, "Quitado de aquí. El fichero sigue en la carpeta."] and len(list((b.carpeta / "Del cliente").iterdir())) == 2


def test_el_extracto_repetido_deja_de_esperar(d):
    """Si todo lo que trae ya estaba, el banco no lo apunta como añadido: seguía saliendo como recibido sin añadir."""
    from facturas.pantalla import servidor

    b = _vacia(d)
    Banco(b).meter("del banco.csv", CSV)
    f = Portal(b).subir("enero.csv", CSV)
    s = servidor(b, 0)
    with _sirve(s):
        r = _pedir(s)("POST", "/api/banco/recibido", json.dumps({"fichero": f}), **{"X-Facturas": "1"})
        assert r[0] == 200 and r[1]["hecho"]["nuevos"] == 0 and r[1]["recibidos"] == []
        assert _pedir(s)("POST", "/api/banco/recibido", json.dumps({"fichero": "no-esta.csv"}), **{"X-Facturas": "1"})[0] == 409


def test_del_extracto_recibido_tambien_se_pregunta_de_que_cuenta_es(d, tmp_path):
    """Con otro extracto ya añadido, puede no saberse si es de la misma cuenta: se pregunta, y lo que se contesta vale para el que mandó el cliente, con su nombre."""
    from facturas.pantalla import servidor

    b = _vacia(d)
    Banco(b).meter("del banco.csv", CSV)
    f = Portal(b).subir("febrero.csv", "Fecha;Concepto;Importe\n12/01/2026;COMPRA EN OTRO SITIO;-20,00\n03/02/2026;PAGO DE FEBRERO;-7,00\n".encode())
    with _sirve(servidor(b, 0)) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/banco'), sale = {};
          await v.pulsa(v.boton('Añadirlo'));
          sale.duda = v.dice('duda-cuenta');
          await v.pulsa(v.boton('Es otra cuenta'));
          sale.fin = [v.$('recibidos').hidden, v.avisos.at(-1), Boolean(v.$('duda-cuenta'))];
          return sale;""", url=url)
    assert "«febrero.csv» no dice de qué cuenta es" in r["duda"] and "(de «del banco.csv»)" in r["duda"] and "portal-" not in r["duda"]
    assert r["fin"][0] is True and r["fin"][1].startswith("2 movimientos nuevos") and r["fin"][2] is False and len({m["cuenta"] for m in Banco(b).ver()["movimientos"]}) == 2
    assert [e["fichero"] for e in Banco(b).ver()["extractos"]] == ["febrero.csv", "del banco.csv"] and f not in {x["fichero"] for x in Banco(b).recibidos()}


def test_el_nombre_de_lo_que_manda_se_ensena_con_sus_tildes(d):
    """«Recibido: móvil de enero.pdf» y, debajo, «m_vil de enero.pdf»: en la carpeta va sin tildes, pero se enseña como lo mandó."""
    p = Portal(d.bandeja("bar-uno"))
    ficheros = [p.subir(n, b"%PDF-1.4\n") for n in ("mo\u0301vil de ñandú 3/4.pdf", "fac\u202etura\x07<b>.pdf")]
    assert [f.split("-", 3)[3] for f in ficheros] == ["mo_vil de _and_ 3_4.pdf", "fac_tura__b_.pdf"]
    assert [s["nombre"] for s in p.para_el_cliente(date(2026, 4, 2))["subidas"]] == ["fac_tura__b_.pdf", "móvil de ñandú 3_4.pdf"] and all(p.donde(f) for f in ficheros)


# --- la página del cliente ---
def test_en_el_movil_del_cliente_no_se_pierde_lo_escrito(d, tmp_path):
    """Al mandar un fichero en una petición se borraba lo que se escribía en otra; el resultado salía en otra parte de la página, y dos toques seguidos mandaban dos veces la respuesta."""
    b = d.bandeja("bar-uno")
    p = Portal(b)
    una, otra = p.pedir("La factura del gestor", "persona"), p.pedir("El cargo de noviembre", "persona")
    t = _token(p.enlace_nuevo("http://127.0.0.1:8350"))
    with _portal(d) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url), sale = {}, [una, otra] = v.todos('.peticion'), escrito = una.querySelector('textarea');
          const manda = async (li, nombre, cuerpo) => { const i = li.querySelector('input'); i.files = [new File([cuerpo], nombre)]; await v.document.suceso(i, 'change'); await v.quieta(); };
          escrito.value = 'Es la de mi madre';
          await manda(otra, 'luz.pdf', '%PDF-1.4 x');
          sale.sigue = [escrito.value, v.todos('.peticion')[0] === una, v.dice(otra.querySelector('.enviando')), v.dice(otra.querySelector('.hecho')), v.dice('enviando')];
          await manda(una, 'carta.docx', 'PK');
          sale.mal = [v.dice(una.querySelector('.enviando')), escrito.value];
          const b = una.querySelector('button');
          const primero = v.pulsa(b, { quieta: false }), parado = [b.disabled, una.querySelector('input').disabled, otra.querySelector('button').disabled];
          await v.pulsa(b);
          await primero;
          await v.quieta();
          sale.contesta = [parado, b.disabled, escrito.value, v.dice(una.querySelector('.enviando'))];
          return sale;""", url=f"{url}/p/{t}")
    assert r["sigue"] == ["Es la de mi madre", True, "luz.pdf: recibido ✓", "Ya nos has contestado (1). Si falta algo, te lo diremos.", ""]
    assert r["mal"][0].startswith("carta.docx: no se ha mandado. Solo se aceptan PDF") and r["mal"][1] == "Es la de mi madre"
    assert r["contesta"][:3] == [[True, True, False], False, ""] and r["contesta"][3].startswith("Respuesta recibida ✓ Gracias.")
    guardadas = {x["id"]: [y.get("texto") or y["fichero"][-7:] for y in x["respuestas"]] for x in p.leer()["peticiones"]}
    assert guardadas == {una: ["Es la de mi madre"], otra: ["luz.pdf"]}


def test_la_peticion_que_se_cierra_mientras_se_contesta(d, tmp_path):
    b = d.bandeja("bar-uno")
    p = Portal(b)
    i = p.pedir("La factura del gestor", "persona")
    p.pedir("Otra cosa", "persona")
    t = _token(p.enlace_nuevo("http://127.0.0.1:8350"))
    original = Portal.subir
    with _portal(d) as url, pytest.MonkeyPatch.context() as mp:
        mp.setattr(Portal, "subir", lambda yo, *a, **k: (p.cerrar(i), original(yo, *a, **k))[1])  # la gestoría la cierra mientras el cliente escribe
        r = ventanas(tmp_path, """
          const v = await ventana(url), una = v.todos('.peticion')[0], t = una.querySelector('textarea');
          t.value = 'La estoy buscando';
          const i = v.$('ficheros');
          i.files = [new File(['%PDF-1.4 x'], 'luz.pdf')];
          await v.document.suceso(i, 'change');
          await v.quieta();
          return [v.todos('.peticion').length, t.value, v.dice(una.querySelector('.hecho')), una.querySelector('button').hidden];""", url=f"{url}/p/{t}")
    assert r == [2, "La estoy buscando", "Ya no hace falta que contestes a esto: tu gestoría lo ha dado por cerrado.", True]


def test_la_misma_respuesta_dos_veces_se_guarda_una(d):
    p = Portal(d.bandeja("bar-uno"))
    i = p.pedir("La factura del gestor", "persona")
    for texto in ("No la tengo", "No la tengo", "La he encontrado", "No la tengo"):
        p.responder(i, texto)
    assert [r["texto"] for r in p.leer()["peticiones"][0]["respuestas"]] == ["No la tengo", "La he encontrado", "No la tengo"]


def test_un_enlace_que_ya_no_vale_lo_explica(d, tmp_path):
    """Al cliente con el enlace de antes le salía {"error": "no existe"}. La página lo dice, sin decir de qué gestoría era; y la que ya estaba abierta, también."""
    p = Portal(d.bandeja("bar-uno"))
    d.poner_marca("Gestoría Inventada")
    t = _token(p.enlace_nuevo("http://127.0.0.1:8350"))
    i = p.pedir("La factura del gestor", "persona")
    with _portal(d) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url), li = v.uno('.peticion');
          li.querySelector('textarea').value = 'Aquí va';
          await fetch(cambia);
          await v.pulsa(li.querySelector('button'));
          return [v.dice(li.querySelector('.enviando')), li.querySelector('textarea').value];""", url=f"{url}/p/{t}", cambia=_cambia_el_enlace(p))
        assert r == ["No se ha enviado. Este enlace ya no vale: pide otro a tu gestoría.", "Aquí va"] and i
        c = http.client.HTTPConnection("127.0.0.1", int(url.rsplit(":", 1)[1]))
        for ruta in (f"/p/{t}", "/p/medio-copiado", "/p/"):
            c.request("GET", ruta)
            x = c.getresponse()
            dice = x.read().decode()
            assert x.status == 404 and "text/html" in x.headers["Content-Type"] and "<h1>Este enlace ya no vale</h1>" in dice and "Pídele otro" in dice and "Inventada" not in dice, ruta
        c.request("GET", "/otra")
        assert c.getresponse().status == 404


def _cambia_el_enlace(p):
    """Una dirección que, al pedirla, cambia el enlace del cliente, como lo haría el despacho mientras tiene la página abierta."""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Cambia(BaseHTTPRequestHandler):
        def do_GET(self):
            p.enlace_nuevo("http://127.0.0.1:8350")
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), Cambia)
    threading.Thread(target=s.handle_request, daemon=True).start()
    return f"http://127.0.0.1:{s.server_port}/"


# --- el enlace, en el despacho ---
def test_cambiar_un_enlace_activo_se_pregunta_y_queda_a_la_vista(d, tmp_path):
    """«Crear un enlace nuevo» anulaba con un clic el que tenía el cliente, y el nuevo desaparecía de la pantalla en cuanto se pedía algo."""
    from facturas.pantalla import servidor

    b = d.bandeja("bar-uno")
    p = Portal(b)
    with _sirve(servidor(b, 0)) as url:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/portal'), sale = {}, crear = v.$('crear'), enlace = () => v.uno('#nuevo-enlace code')?.textContent || '';
          await v.pulsa(crear);  // no había ninguno: no hay nada que preguntar
          sale.uno = [enlace(), crear.textContent];
          await v.pon(v.$('texto'), 'La factura del gestor');
          await v.pulsa(v.$('pedir'));
          sale.sigue = enlace();
          const copiado = [];
          v.mundo.navigator.clipboard = { writeText: async x => { copiado.push(x); } };
          await v.pulsa(v.boton('Copiar', v.$('nuevo-enlace')));
          sale.copiado = copiado;
          await v.seguido(async () => { await v.pulsa(crear, { quieta: false }); await v.pulsa(crear, { quieta: false }); });  // un doble clic no es una confirmación
          sale.pregunta = [crear.textContent, enlace(), v.pedido.filter(x => x[0].endsWith('portal/enlace')).length];
          await new Promise(x => setTimeout(x, 80));
          await v.pulsa(crear);
          sale.dos = [enlace(), crear.textContent, v.pedido.filter(x => x[0].endsWith('portal/enlace')).length];
          await v.pulsa(v.$('anular'));
          await new Promise(x => setTimeout(x, 80));
          await v.pulsa(v.$('anular'));
          sale.fin = [enlace(), v.$('anular').hidden, v.avisos.at(-1)];
          return sale;""", url=url)
    uno, dos = r["uno"][0], r["dos"][0]
    assert uno.startswith("http://127.0.0.1:8350/p/") and r["uno"][1] == "Crear un enlace nuevo" and r["sigue"] == uno and r["copiado"] == [uno]
    assert r["pregunta"] == ["Pulsa otra vez: el que tiene el cliente deja de valer", uno, 1]
    assert dos != uno and r["dos"][1:] == ["Crear un enlace nuevo", 2] and r["fin"] == ["", True, "Enlace anulado: el cliente ya no puede entrar."] and p.leer()["enlace"] is None


def test_un_extracto_hecho_para_colgar_el_portal(d):
    """El que se llama «.xls» y es una página web se lee al llegar, para saber si lo es: con cien mil cifras seguidas en una casilla, millones de columnas o de renglones vacíos, el portal
    se quedaba parado para todos los clientes."""
    import time

    p = Portal(d.bandeja("bar-uno"))
    cabeza = "<table><tr><td>Fecha</td><td>Concepto</td><td>Importe</td></tr>"
    antes = time.perf_counter()
    for n, dentro in enumerate(("<tr><td>01/03/2026</td><td>Pago</td><td>" + "1" * 200_000 + "x</td></tr>", "<tr><td>01/03/2026</td><td>Pago</td><td>+" + " " * 200_000 + "x</td></tr>",
                                "<tr>" + "<td colspan=99>1</td>" * 40_000, "<tr>" * 130_000)):
        with pytest.raises(NoVale, match="no parece"):
            p.subir(f"extracto {n}.xls", (cabeza + dentro).encode())
    assert time.perf_counter() - antes < 60  # tarda segundos; con el ordenador muy cargado, alguno más


def test_el_registro_no_lleva_el_nombre_de_las_facturas(d):
    """En cómo llama un cliente a su factura van su nombre, su NIF o lo que cuesta, y el registro del despacho no lleva nada de eso."""
    from facturas.portal_servidor import servidor

    p = Portal(d.bandeja("bar-uno"))
    t = _token(p.enlace_nuevo("http://127.0.0.1:8350"))
    s = servidor(d, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        assert _pedir(s)("POST", f"/p/{t}/subir", PDF, **{"X-Portal": "1", "X-Nombre": quote("Nómina Eva Inventada 00000001R 1.250 EUR.pdf")})[0] == 200
    finally:
        s.shutdown()
        s.server_close()
    apuntado = json.loads(d.registro.read_text().splitlines()[-1])
    suyo = p.leer()["subidas"][-1]["fichero"]
    assert apuntado["accion"] == "portal_subir" and "Eva" not in d.registro.read_text() and "00000001R" not in d.registro.read_text()
    assert suyo.startswith(apuntado["detalle"]["fichero"].removesuffix("….pdf")) and "Eva" in suyo  # se sabe cuál es


def test_el_enlace_con_lo_que_le_añaden_otros_programas(d):
    """Hay programas que le ponen algo detrás al enlace que se manda por ellos («?fbclid=…»), o una barra: salía que ya no valía."""
    from facturas.portal_servidor import servidor

    t = _token(Portal(d.bandeja("bar-uno")).enlace_nuevo("http://127.0.0.1:8350"))
    s = servidor(d, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = _pedir(s)
        assert [pedir("GET", f"/p/{t}{x}")[0] for x in ("?fbclid=1&x=/datos", "/", "/datos", "/datos?x=1")] == [200] * 4
        assert [pedir("GET", f"/p/{x}")[0] for x in (t + "x", t[:-1], f"{t}//", f"{t}/nada?x", f"{t}/datos/x", "?" + t)] == [404] * 6
    finally:
        s.shutdown()
        s.server_close()
