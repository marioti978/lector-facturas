import http.client
import json
import threading

import pytest

from facturas.bandeja import Bandeja, corregir
from facturas.comprobar import campo
from facturas.ejemplo import pdf
from facturas.importes import importe
from facturas.pantalla import servidor
from tests.ventanas import ventanas

TEXTO = "Factura F-0012 F-0013 fecha 03/02/2026 NIF B12345674\nBase 1.000,00 IVA 10% 100,00\nTOTAL 1.100,00 €"
BUENA = {"emisor": "Ejemplo SL", "nif_emisor": "B12345674", "numero_factura": "F-0012", "fecha": "2026-02-03",
         "iva": [{"tipo": 10, "base": 1000, "cuota": 100}], "recargo": 0, "retencion": 0, "total": 1100}


def meter(b, i, datos=BUENA, contraste=None, escaneo=False):
    (b.carpeta / f"{i}.pdf").write_bytes(pdf([(50, 700, 12, f"Factura {i}")]))
    (clave, f), = b.nuevas()
    b.guardar(clave, f, TEXTO, {"leido": datos, "contraste": contraste, "visto": escaneo, "escaneo": escaneo, "coste": 0})
    return clave


def estado(b):
    return {x["id"]: x["estado"] for x in b.todas()}


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    return b


def test_aprobar_ensena_y_apartar_lo_deshace(b):
    uno = meter(b, "uno", contraste=BUENA, escaneo=True)
    otra = {**BUENA, "numero_factura": "F-0013"}
    dos = meter(b, "dos", otra, contraste=otra, escaneo=True)
    assert estado(b) == {uno: "revisar", dos: "revisar"}
    assert b.decidir(uno, "aprobada", BUENA) == [dos]
    assert estado(b) == {uno: "aprobada", dos: "sola"}
    b.decidir(uno, "apartada")
    assert estado(b) == {uno: "apartada", dos: "revisar"}
    b.decidir(uno, "revisar")
    assert estado(b)[uno] == "revisar"


def test_repetidas(b, pedir):
    uno = meter(b, "uno")
    dos = meter(b, "IVA total", {**BUENA, "nif_emisor": "A11111119", "emisor": "X"})  # mismo número e importe, NIF mal leído
    assert set(estado(b).values()) == {"revisar"}
    assert "repetida" in str(b.todas()) and campo("puede estar repetida: «IVA total.pdf» lleva el mismo número") == "numero_factura"
    assert pedir("POST", "/api/aprobar", {"id": uno, "datos": BUENA})[0] == 409
    b.decidir(dos, "apartada")
    assert estado(b) == {uno: "sola", dos: "apartada"}
    assert pedir("POST", "/api/aprobar", {"id": uno, "datos": BUENA})[0] == 200


def test_un_nif_malo_aprobado_no_ensena(b):
    uno = meter(b, "uno", contraste=BUENA, escaneo=True)
    otra = {**BUENA, "numero_factura": "F-0013"}
    dos = meter(b, "dos", otra, contraste=otra, escaneo=True)
    b.decidir(uno, "aprobada", {**BUENA, "nif_emisor": "B12345670"})
    assert estado(b)[dos] == "revisar"


def test_escaneo_con_una_sola_lectura_no_pasa(b):
    uno = meter(b, "uno", contraste=BUENA, escaneo=True)
    b.decidir(uno, "aprobada", BUENA)
    dos = meter(b, "dos", {**BUENA, "numero_factura": "F-0013"}, escaneo=True)
    assert estado(b)[dos] == "revisar"


def test_lo_decidido_no_cambia_y_lo_repetido_no_entra(b):
    uno = meter(b, "uno")
    assert estado(b)[uno] == "sola"
    b.decidir(uno, "aprobada", {**BUENA, "total": 5})
    b.repasar()
    assert b.todas()[0]["datos"]["total"] == 5
    (b.carpeta / "copia.pdf").write_bytes((b.carpeta / "uno.pdf").read_bytes())
    assert list(b.nuevas()) == []


def test_el_fichero_se_encuentra_aunque_se_ordenen_los_papeles(b):
    """Quien ordena sus papeles les cambia el nombre o los mete en carpetas: la factura se quedaba sin su imagen («No se encuentra…»)."""
    from facturas.ejemplo import LUZ

    uno = meter(b, "uno")
    una = LUZ[LUZ.index("<Invoice>"):LUZ.index("</Invoices>")]
    (b.carpeta / "luz.xml").write_text(LUZ.replace(una, una + una.replace(">77<", ">78<")))
    assert b.meter_electronicas() == 2
    luces = [x["id"] for x in b.todas() if x["fichero"] == "luz.xml"]
    (b.carpeta / "uno.pdf").rename(b.carpeta / "Panadería febrero.pdf")
    (b.carpeta / "luz.xml").rename(b.carpeta / "Luz enero.xml")
    assert b.fichero(uno).name == "Panadería febrero.pdf" and {b.fichero(i).name for i in luces} == {"Luz enero.xml"} and list(b.nuevas()) == []
    # en una carpeta de dentro, con su nombre: hay que mirar lo que lleva, que puede haber otro que se llame igual
    for d, crudo in (("2025", b"%PDF otro"), ("2026/enero", (b.carpeta / "Panadería febrero.pdf").read_bytes()), ("trimestres", b"%PDF otro")):
        (b.carpeta / d).mkdir(parents=True)
        (b.carpeta / d / "uno.pdf").write_bytes(crudo)
    (b.carpeta / "Panadería febrero.pdf").unlink()
    assert b.fichero(uno) == b.carpeta / "2026/enero/uno.pdf"
    (b.carpeta / "2026/enero/uno.pdf").unlink()
    assert b.fichero(uno) == b.carpeta / "uno.pdf" and not b.fichero(uno).exists()  # si no está, donde estaba
    with pytest.raises(KeyError):
        b.fichero("0" * 24)


def test_otro_fichero_con_el_nombre_de_aquel(b):
    """Se guarda la de enero en una carpeta y llega otra que se llama igual: se veía la imagen de la nueva con los datos de la vieja."""
    uno = meter(b, "uno")
    (b.carpeta / "enero").mkdir()
    (b.carpeta / "uno.pdf").rename(b.carpeta / "enero" / "uno.pdf")
    (b.carpeta / "uno.pdf").write_bytes(b"%PDF la de febrero")
    assert b.fichero(uno) == b.carpeta / "enero" / "uno.pdf" and [f.name for _, f in b.nuevas()] == ["uno.pdf"]
    (b.carpeta / "enero" / "uno.pdf").unlink()
    assert b.fichero(uno) == b.carpeta / "uno.pdf"  # el mismo, con algo escrito encima y guardado: es el que hay


def test_el_de_otra_factura_no_es_el_suyo(b):
    """Se archiva con otro nombre la primera «factura.pdf» y llega otra que se llama igual: la de marzo enseñaba el papel de la de junio."""
    marzo = meter(b, "factura")
    (b.carpeta / "Archivadas").mkdir()
    (b.carpeta / "factura.pdf").rename(b.carpeta / "Archivadas" / "teléfono marzo.pdf")
    (b.carpeta / "factura.pdf").write_bytes(b"%PDF la de junio")
    (junio, f), = b.nuevas()
    b.guardar(junio, f, "", {"leido": {**BUENA, "numero_factura": "J-6"}, "visto": True, "coste": 0})
    assert b.fichero(marzo) == b.carpeta / "Archivadas" / "teléfono marzo.pdf" and b.fichero(junio) == b.carpeta / "factura.pdf"
    (b.carpeta / "Archivadas" / "teléfono marzo.pdf").unlink()
    assert not b.fichero(marzo).exists() and b.fichero(marzo).name == "factura.pdf" and b.fichero(junio).exists()


def test_corregir():
    d, avisos, suma = corregir({**BUENA, "total": "1.100", "iva": [{"tipo": "10", "base": "1000", "cuota": "100,00"}]})
    assert (d["total"], avisos, suma) == (1100, [], 1100)
    for cambio in ({"total": "11oo"}, {"total": "1200"}, {"emisor": " "}, {"nif_emisor": "B12345670"}, {"nif_emisor": ""}, {"iva": []},
                   {"numero_factura": ""}, {"fecha": "31/02/2026"}, {"fecha": "2999-01-01"}, {"retencion": "x"}):
        assert corregir({**BUENA, **cambio})[1], cambio
    assert corregir(BUENA, "B-12345674")[1]
    assert importe("1.234,56") == 1234.56


def test_cada_motivo_senala_su_casilla():
    for m, c in (("la cuota del 10 % no sale", "iva"), ("bases, IVA y retención no suman el total", "iva"), ("sin total", "total"),
                 ("el total no aparece tal cual en la factura", "total"), ("ha tomado tu NIF como emisor", "nif_emisor"),
                 ("el número no tiene la forma habitual de ese proveedor", "numero_factura"), ("sin fecha", "fecha"),
                 ("las dos lecturas dan fechas distintas", "fecha"), ("proveedor nuevo: compara los datos con el papel", ""), ("no se pudo leer", "")):
        assert campo(m) == c, m


@pytest.fixture
def pedir(b):
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(metodo, ruta, cuerpo=None, **cabeceras):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1", **cabeceras})
        r = c.getresponse()
        crudo = r.read()
        return r.status, json.loads(crudo) if "json" in r.headers["Content-Type"] else crudo
    yield pedir
    s.shutdown()
    s.server_close()


def test_servidor(b, pedir):
    uno = meter(b, "uno", {**BUENA, "numero_factura": ""})
    assert pedir("GET", "/")[0] == 200 and pedir("GET", "/api/facturas")[1]["facturas"][0]["id"] == uno
    assert pedir("GET", f"/api/paginas/{uno}")[1] == {"paginas": 1, "esta": True, "electronica": None, "mal": "", "separable": False}
    assert pedir("GET", f"/api/paginas/{uno}/0")[1].startswith(b"\x89PNG")
    for mala in (f"/api/paginas/{uno}/7", "/api/paginas/" + "0" * 24, "/../bandeja.py", "/.facturas/facturas.db"):
        assert pedir("GET", mala)[0] == 404
    mal = {"id": uno, "datos": {**BUENA, "total": 7}}
    assert pedir("POST", "/api/aprobar", mal)[0] == 409 and estado(b)[uno] == "revisar"
    assert pedir("POST", "/api/aprobar", {"id": uno, "datos": BUENA})[0] == 200 and estado(b)[uno] == "aprobada"
    assert pedir("POST", "/api/aprobar", {**mal, "con_avisos": True})[0] == 200
    for roto in ([], {}, {"id": uno, "datos": 3}, {"id": "x", "datos": BUENA}):
        assert pedir("POST", "/api/aprobar", roto)[0] == 400


def test_otra_web_no_puede_entrar(b, pedir):
    uno = meter(b, "uno")
    assert pedir("GET", "/api/facturas", Host="otra.example")[0] == 403
    assert pedir("POST", "/api/apartar", {"id": uno}, **{"X-Facturas": ""})[0] == 403
    assert estado(b)[uno] == "sola"


def test_servidor_del_trimestre(b, pedir):
    meter(b, "uno")
    assert pedir("GET", "/trimestre")[0] == 200 and pedir("GET", "/api/trimestre")[0] == 200
    assert pedir("GET", "/api/trimestre/2026/1")[1]["modelos"][0]["casillas"] and pedir("GET", "/api/trimestre/2031/1")[0] == 404
    bien = {"año": 2026, "t": 1, "version": 0, "ingresos": [{"fecha": "2026-01-31", "base": "50", "tipo": "10"}], "otros": [], "tratos": {}, "datos": {}}
    codigo, r = pedir("POST", "/api/trimestre/guardar", bien)
    assert codigo == 200 and r["version"] == 1
    assert pedir("POST", "/api/trimestre/guardar", bien)[0] == 409
    for roto in ({}, {**bien, "t": 7}, {**bien, "año": 2031}, {**bien, "ingresos": [3]}, {**bien, "ingresos": [{"base": {}}]}, {**bien, "tratos": []}):
        assert pedir("POST", "/api/trimestre/guardar", roto)[0] == 400
    assert pedir("POST", "/api/trimestre/guardar", {**bien, "version": 1}, **{"X-Facturas": ""})[0] == 403
    assert len(pedir("POST", "/api/trimestre/ficheros", {"año": 2026, "t": 1})[1]["ficheros"]) == 3
    assert pedir("POST", "/api/trimestre/presentado", {"año": 2026, "t": 1})[1]["presentados"] == [1]
    assert pedir("POST", "/api/trimestre/deshacer", {"año": 2026, "t": 1})[1]["presentados"] == []


def test_perfil_dice_que_le_toca(b, pedir):
    """Lo que enseñan las secciones: sin contabilidad en recargo o en módulos, y sin lo del despacho fuera de un despacho."""
    from facturas.cuentas import por_defecto

    p = pedir("GET", "/api/perfil")[1]
    assert (p["contabilidad"], p["despacho"], p["sociedad"]) == (True, False, False)
    from facturas.version import VERSION

    assert p["version"] == VERSION
    año = por_defecto()[0]
    b.guardar_hoja(año, b.hoja(año) | {"datos": {"regimen_iva": "recargo"}})
    assert pedir("GET", "/api/perfil")[1]["contabilidad"] is False


# --- dos personas (o dos ventanas) con la misma factura delante (`a_la_vez`) ---


@pytest.fixture
def dos(b, tmp_path_factory):
    """La misma carpeta abierta por Eva y por Luis, cada uno en su pantalla: ({persona: pedir}, {persona: dirección}, lo que queda en el registro)."""
    from facturas.despacho import Despacho

    d = Despacho(tmp_path_factory.mktemp("despacho") / "despacho.json")
    d.alta("bar", b.carpeta)
    d.alta_usuario("eva", "Eva", "titular")
    d.alta_usuario("luis", "Luis", "contable", ["bar"])
    abiertos, pide, donde = [], {}, {}
    for quien in ("eva", "luis"):
        suya = Bandeja(b.carpeta)
        s = servidor(suya, 0, persona=quien, apuntar=d.quien_abre(b.carpeta, quien)[2], despacho=d.fichero, sigue=d.vigilar(b.carpeta, quien))
        threading.Thread(target=s.serve_forever, daemon=True).start()
        abiertos.append(s)

        def pedir(metodo, ruta, cuerpo=None, puerto=s.server_port):
            c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=20)
            c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1"})
            r = c.getresponse()
            return r.status, json.loads(r.read())
        pide[quien], donde[quien] = pedir, f"http://127.0.0.1:{s.server_port}"

    def registro():
        return [json.loads(x) for x in d.registro.read_text().splitlines()] if d.registro.exists() else []
    registro.despacho = d
    yield pide, donde, registro
    for s in abiertos:
        s.shutdown()
        s.server_close()


def test_a_quien_es_de_un_despacho_no_se_le_supone_que_lleva_solo_lo_suyo(b, dos, tmp_path_factory):
    """La primera vez se le preguntaba si lleva las cuentas de otros con «No, solo las mías» puesto, y con «Seguir» la titular pasaba a verlo «Paso a paso»."""
    suya = servidor(b, 0)
    threading.Thread(target=suya.serve_forever, daemon=True).start()
    try:
        r = ventanas(tmp_path_factory.mktemp("v"), """
          const puesto = async url => (await ventana(url + '/resumen')).todos('#pregunta-nivel input').filter(x => x.checked).map(x => x.value);
          return [await puesto(eva), await puesto(solo)];""", eva=dos[1]["eva"], solo=f"http://127.0.0.1:{suya.server_port}")
    finally:
        suya.shutdown()
        suya.server_close()
    assert r == [["si", "nunca"], ["", "nunca"]]


def _la(pedir, i):
    return next(x for x in pedir("GET", "/api/facturas")[1]["facturas"] if x["id"] == i)


def test_quien_decide_despues_no_borra_lo_que_puso_otro(b, dos):
    """Eva corregía la fecha y el número y aprobaba; Luis, con la pantalla de antes, pulsaba «Aprobar», y se perdía lo de Eva sin que nadie lo supiera."""
    pide, _, registro = dos
    uno = meter(b, "uno", {**BUENA, "numero_factura": ""})
    era = _la(pide["luis"], uno)
    assert "marca" not in era and "decidida" not in era
    suyo = {**BUENA, "fecha": "2026-04-11", "numero_factura": "F-9999"}
    codigo, r = pide["eva"]("POST", "/api/aprobar", {"id": uno, "datos": suyo, "con_avisos": True, "visto": ""})
    assert codigo == 200 and r["marca"] == _la(pide["eva"], uno)["marca"]
    quedo = b.todas()
    for ruta, cuerpo in (("aprobar", {"datos": BUENA, "con_avisos": True}), ("aprobar", {"datos": BUENA}), ("apartar", {}), ("recuperar", {}), ("separar", {"empiezan": [1, 2]})):
        codigo, x = pide["luis"]("POST", "/api/" + ruta, {"id": uno, "visto": "", **cuerpo})
        if ruta != "separar":  # es de una página: no hay nada que separar
            assert codigo == 409 and x["error"].startswith("Eva la aprobó hoy a la"), ruta
            assert x["cambiada"]["datos"] == {**suyo, "iva": x["cambiada"]["datos"]["iva"]} and x["cambiada"]["marca"] == r["marca"], ruta
        assert b.todas() == quedo, ruta
    assert "con otro número y otra fecha" in pide["luis"]("POST", "/api/aprobar", {"id": uno, "datos": BUENA, "con_avisos": True, "visto": ""})[1]["error"]
    # ahora que lo sabe, sí; y a Eva, en otra ventana suya, le pasa lo mismo
    codigo, x = pide["luis"]("POST", "/api/apartar", {"id": uno, "visto": r["marca"]})
    assert codigo == 200 and _la(pide["eva"], uno)["decidio"] == "luis"
    assert pide["eva"]("POST", "/api/recuperar", {"id": uno, "visto": r["marca"]})[1]["error"].startswith("Luis la apartó hoy a la")
    assert pide["luis"]("POST", "/api/recuperar", {"id": uno, "visto": r["marca"]})[1]["error"].startswith("La apartaste tú, en otra ventana, hoy a la")
    # quien no manda lo que tenía delante (otra versión de la página, una orden) sigue como siempre
    assert pide["eva"]("POST", "/api/aprobar", {"id": uno, "datos": BUENA, "con_avisos": True})[0] == 200
    hecho = [(x["quien"], x["accion"], x["detalle"]) for x in registro()]
    assert hecho == [("persona:eva", "aprobar_factura", {"id": uno, "cambia": ["numero_factura", "fecha"]}), ("persona:luis", "apartar_factura", {"id": uno}),
                     ("persona:eva", "aprobar_factura", {"id": uno, "cambia": ["numero_factura", "fecha"]})]  # sin importes, y nada de lo que no se guardó


def test_no_se_avisa_de_un_cambio_que_no_ha_hecho_nadie(b, dos, monkeypatch):
    """La misma persona guardando seguido, lo que cambia al repasar las reglas y lo que se vuelve a leer no son una decisión de otro."""
    from facturas.lectora import SIN_LEER

    pide, _, registro = dos
    otra = {**BUENA, "numero_factura": "F-0013"}
    uno, dos_ = meter(b, "uno", contraste=BUENA, escaneo=True), meter(b, "dos", otra, contraste=otra, escaneo=True)
    luis = pide["luis"]
    visto = _la(luis, dos_).get("marca", "")
    marca = luis("POST", "/api/aprobar", {"id": uno, "datos": BUENA, "visto": ""})[1]["marca"]
    assert estado(b)[dos_] == "sola"  # con lo aprendido pasa sola: nadie la ha decidido
    for total in ("1.101,00", "1.102,00", "1.100,00"):  # la misma persona, varias veces seguidas con lo que le va contestando
        codigo, r = luis("POST", "/api/aprobar", {"id": uno, "datos": {**BUENA, "total": total}, "con_avisos": True, "visto": marca})
        assert codigo == 200 and (marca := r["marca"])
    assert luis("POST", "/api/aprobar", {"id": dos_, "datos": otra, "visto": visto})[0] == 200
    # dos que dicen lo mismo no se estorban
    assert pide["eva"]("POST", "/api/aprobar", {"id": dos_, "datos": otra, "visto": visto})[0] == 200 and _la(luis, dos_)["decidio"] == "luis"
    assert [x["quien"] for x in registro()] == ["persona:luis"] * 5  # y la segunda no ha hecho nada
    # la que no se pudo leer y se vuelve a leer mientras alguien la tiene delante
    (b.carpeta / "tres.pdf").write_bytes(pdf([(50, 700, 12, "Factura tres")]))
    (i, f), = b.nuevas()
    b.guardar(i, f, TEXTO, {**SIN_LEER, "escaneo": False})
    tenia = _la(luis, i).get("marca", "")
    assert b.releer() == 1
    b.guardar(i, f, TEXTO, {"leido": {**BUENA, "numero_factura": "F-0014"}, "contraste": None, "visto": False, "escaneo": False, "coste": 0})
    assert luis("POST", "/api/aprobar", {"id": i, "datos": {**BUENA, "numero_factura": "F-0014"}, "con_avisos": True, "visto": tenia})[0] == 200


SUPER = "Supermercado de Prueba SA NIF B12345674\nFACTURA SIMPLIFICADA T-{0} del 05/02/2026\nBase 20,00 IVA 21 % 4,20\nTOTAL 24,20 €"
TIQUE = {"emisor": "Supermercado de Prueba SA", "nif_emisor": "B12345674", "numero_factura": "T-1001", "fecha": "2026-02-05", "iva": [{"tipo": 21, "base": 20, "cuota": 4.2}],
         "recargo": 0, "retencion": 0, "total": 24.2}


def mete_tique(b, n, texto=SUPER, datos=TIQUE, **lectura):
    (b.carpeta / f"tique {n}.pdf").write_bytes(pdf([(50, 700, 12, f"Tique {n}")]))
    (i, f), = b.nuevas()
    b.guardar(i, f, texto.format(n), {"leido": datos | {"numero_factura": f"T-{n}"} if datos else None, "contraste": None, "visto": False, "coste": 0} | lectura)
    return i


def test_un_tique_se_pregunta_una_vez_y_no_deduce_su_iva(b, pedir):
    """El de un supermercado, sin el nombre ni el NIF de quien compra: se daba por bueno, el siguiente pasaba solo y los dos bajaban el 303."""
    de_antes = mete_tique(b, 1000, SUPER.replace("SIMPLIFICADA", "n.º") + "\nCliente 00000001R")  # una factura completa del mismo sitio, con su NIF
    b.decidir(de_antes, "aprobada", TIQUE | {"numero_factura": "T-1000"})
    uno = mete_tique(b, 1001)
    x = b.una(uno)
    assert x["estado"] == "revisar" and x["datos"]["tique"] is True and [m["campo"] for m in x["motivos"] if "es un tique" in m["texto"]] == ["iva"]
    # dado por bueno como sale, no hay nada más que decir; si se quita la marca, se dice por qué no se puede (y quien lo sabe, sigue)
    comprobar = lambda d: pedir("POST", "/api/comprobar", {"id": uno, "datos": d})[1]  # noqa: E731
    assert not (r := comprobar(x["datos"]))["avisos"] and r["puede_ser_tique"] and r["datos"]["tique"] is True
    assert "su IVA no se puede restar" in comprobar({k: v for k, v in x["datos"].items() if k != "tique"})["avisos"][0]["texto"]
    assert pedir("POST", "/api/aprobar", {"id": uno, "datos": x["datos"]})[0] == 200
    dos = mete_tique(b, 1002)
    assert (b.una(dos)["estado"], b.una(dos)["datos"]["tique"]) == ("sola", True)  # como el anterior: pasa, y tampoco deduce
    completa = mete_tique(b, 1003, SUPER.replace("SIMPLIFICADA", "n.º") + "\nCliente 00000001R")
    assert b.una(completa)["estado"] == "sola" and "tique" not in b.una(completa)["datos"]
    b.guardar_hoja(2026, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {"B12345674": {"concepto": "G03", "iva": "", "gasto": "", "base": ""}}, "datos": {"epigrafe": "972.1"}})
    v = pedir("GET", "/api/trimestre/2026/1")[1]
    assert next(c["importe"] for c in v["modelos"][0]["casillas"] if c["casilla"] == "29") == 8.4  # solo lo de las dos completas
    dicho, = [a for a in v["avisos"] if a["texto"].startswith("Tiques sin tu NIF o sin el IVA aparte (2)")]
    assert dicho["gravedad"] == "ojo" and "(8,40 €)" in dicho["texto"] and dicho["llano"] != dicho["texto"] and dicho["donde"] is None


def test_un_tique_sin_el_iva_aparte_no_impide_presentar(b, pedir):
    """«IVA incluido», y nada más. Salía «sin desglose», que impide presentar, y solo se quitaba separando el IVA: entonces se deducía."""
    i = mete_tique(b, 7, "FERRETERÍA DE PRUEBA NIF B12345674\nTique T-{0} del 05/02/2026\n2 bombillas 18,45\nTOTAL 18,45\nIVA INCLUIDO", TIQUE | {"iva": [], "total": 18.45})
    x = b.una(i)
    assert [m["texto"][:10] for m in x["motivos"]] == ["es un tiqu"] and pedir("POST", "/api/aprobar", {"id": i, "datos": x["datos"]})[0] == 200
    sin_nif = mete_tique(b, 8, "BAR DE PRUEBA\nTicket T-{0} del 05/02/2026\nDos cafés TOTAL 3,00", TIQUE | {"nif_emisor": "", "emisor": "Bar de Prueba", "iva": [], "total": 3})
    assert "recibo" not in str(b.una(sin_nif)["motivos"])  # tampoco es un recibo sin IVA
    assert pedir("POST", "/api/aprobar", {"id": sin_nif, "datos": b.una(sin_nif)["datos"], "con_avisos": True})[0] == 200
    v = pedir("GET", "/api/trimestre/2026/1")[1]
    assert not [a["texto"] for a in v["avisos"] if a["antes"] and any(p in a["texto"] for p in ("desglose", "sin IVA", "El IVA no sale"))]
    assert {p["nif"]: (p["sin_iva"], p["fuera"], p["mirar"]) for p in v["proveedores"]} == {"B12345674": (False, False, False), "@BARDEPRUEBA": (False, False, False)}
    assert next(c["importe"] for c in v["modelos"][1]["casillas"] if c["casilla"] == "02") == 21.45


def test_de_lo_presentado_no_se_cambia_solo_ninguna_cuenta(b):
    """Uno que pasó solo antes de mirar esto, en un trimestre ya presentado: al abrir la carpeta con esta versión salía por corregir."""
    from facturas.cuentas import preparar, presentar

    i = mete_tique(b, 1001, SUPER + "\nCliente 00000001R")
    b.guardar_hoja(2026, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {"epigrafe": "972.1"}})
    presentar(b, 2026, 1)
    with b._db() as db:  # el papel de verdad no llevaba el NIF, y la versión de antes no lo miraba
        db.execute("UPDATE facturas SET texto = ? WHERE id = ?", (SUPER.format(1001), i))
    b.repasar()
    assert b.una(i)["estado"] == "sola" and not preparar(b, 2026, 1)["por_corregir"]
    b.cierres = {}
    b.repasar()
    assert b.una(i)["estado"] == "revisar" and b.una(i)["datos"]["tique"] is True


def test_la_casilla_del_tique_en_la_pantalla(b, tmp_path_factory):
    """Sale si en el papel no está el NIF del negocio, también en la foto que no se ha podido leer; y lo que se conteste es lo que se guarda."""
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    ids = [mete_tique(b, 1001), mete_tique(b, 1002, "", TIQUE, escaneo=True), mete_tique(b, 1003, SUPER.replace("SIMPLIFICADA", "n.º") + "\nCliente 00000001R"),
           mete_tique(b, 1004, SUPER.replace("Base 20,00 IVA 21 % 4,20", "") + "\nCliente 00000001R", TIQUE | {"iva": []})]  # con su NIF y sin el IVA aparte: tampoco se puede restar
    try:
        r = ventanas(tmp_path_factory.mktemp("v"), """
          const sale = [];
          for (const i of ids) {
            const v = await ventana(url + '/#' + i), n = v.$('ficha').elements, casilla = () => [Boolean(v.dice('es-tique')), n.tique.checked, v.dice('aprobar'), v.dice('ficha').includes('es un tique') || v.dice('ficha').includes('Es un tique (')];
            sale.push(casilla());
            if (i !== ids[2]) { await v.pulsa(n.tique); sale.push(casilla()); await v.pulsa(v.$('aprobar')); sale.push(v.avisos.at(-1)); }
          }
          return sale;""", url=f"http://127.0.0.1:{s.server_port}", ids=ids)
    finally:
        s.shutdown()
        s.server_close()
    hecho = "Aprobada: Supermercado de Prueba SA, 24,20 €."
    assert r == [[True, True, "Aprobar", True], [True, False, "Aprobar de todos modos", True], hecho, [True, False, "Aprobar", False], [True, True, "Aprobar", False], hecho,
                 [False, False, "Aprobar", False], [True, False, "Aprobar de todos modos", False], [True, True, "Aprobar", False], hecho]
    assert ["tique" in b.una(i)["datos"] for i in ids] == [False, True, False, True]


def test_la_barra_de_lo_recien_leido_no_cuenta_lo_que_ya_se_ha_mirado(b, monkeypatch, tmp_path_factory):
    """Dadas por buenas las que se acababan de leer, arriba seguía poniendo «hay que mirarlas todas» y «Leer con un modelo las 2 que faltan por mirar»."""
    from facturas import lectora
    from facturas.ejemplo import factura

    monkeypatch.setattr(lectora, "en_este_ordenador", lambda: {"esta": True, "modelos": ["m"], "modelo": "m", "tiene": True})
    for n, nif in (("uno", "B12345674"), ("dos", "B00000018")):
        factura(b.carpeta / f"{n}.pdf", f"{n.title()} SL", nif, f"F-{n}", "03/02/2026", [("Género", "100,00")], [(10, "100,00", "10,00")], "110,00", cliente=b.negocio)
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = ventanas(tmp_path_factory.mktemp("v"), """
          const lee = async cuerpo => (await fetch(url + '/api/leer', { headers: { 'X-Facturas': '1' }, ...(cuerpo ? { method: 'POST', body: JSON.stringify(cuerpo) } : {}) })).json();
          await lee({ como: 'reglas' });
          while ((await lee()).leyendo) await new Promise(r => setTimeout(r, 50));
          const v = await ventana(url + '/'), sale = [v.dice('sin-leer')];
          for (let n = 1; n < 3; n++) {
            v.mundo.performance = { now: () => performance.now() * PRISA + n * 100000 };
            await v.pulsa(v.$('aprobar'));
            sale.push([v.dice('estados').split(')')[0], v.dice('sin-leer')]);
          }
          const otra = await ventana(url + '/');  // y al volver a entrar, tampoco
          return [...sale, otra.dice('sin-leer')];""", url=f"http://127.0.0.1:{s.server_port}")
    finally:
        s.shutdown()
        s.server_close()
    assert r == ["Leídas 2 facturas: hay que mirarlas todas.Leer con un modelo las 2 que faltan por mirar", ["Por revisar (1", "Leídas 2 facturas: hay que mirarlas todas.Leer con un modelo la que falta por mirar"],
                 ["Por revisar (0", ""], ""]


def test_en_la_pantalla_lo_escrito_no_se_pierde_y_se_elige(b, dos, tmp_path_factory):
    _, donde, _ = dos
    uno, _ = meter(b, "uno", {**BUENA, "numero_factura": ""}), meter(b, "dos", {**BUENA, "numero_factura": ""})
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const eva = await ventana(donde.eva + '/#' + uno), luis = await ventana(donde.luis + '/#' + uno), sale = {}, n = v => v.$('ficha').elements;
      await luis.pon(n(luis).numero_factura, 'F-0012');
      await luis.pon(n(luis).emisor, 'Lo que escribe Luis');
      await eva.pon(n(eva).numero_factura, 'F-9999');
      await eva.pon(n(eva).fecha, '2026-04-11');
      await eva.pulsa(eva.$('aprobar'));
      sale.eva = [eva.avisos.at(-1), eva.pedido.find(x => x[0] === '/api/aprobar')[1].visto];
      await luis.pulsa(luis.$('aprobar'));
      sale.choque = luis.dice('choque');
      sale.sigue = [n(luis).numero_factura.value, n(luis).emisor.value];
      sale.antes = await luis.pulsa(luis.$('aprobar'));  // hasta que se elija, los de siempre están apagados
      luis.mundo.performance = { now: () => performance.now() * PRISA + 100000 };
      await luis.pon(n(luis).fecha, '2026-04-11');  // y lo que se va escribiendo cambia lo que se compara
      sale.menos = luis.dice('choque');
      await luis.pulsa(luis.boton('Guardar lo de aquí en su lugar'));
      sale.luis = [luis.avisos.at(-1), luis.dice('choque')];
      // Eva la tiene abierta en «Aprobadas», y ahora dice otra cosa: se queda con la de Luis
      const otra = await ventana(donde.eva + '/#' + uno);
      sale.quien = otra.dice('decidio');
      const v3 = await ventana(donde.luis + '/#' + uno);
      await v3.pulsa(v3.$('apartar'));
      await otra.pulsa(otra.$('aprobar'));
      sale.apartada = otra.dice('choque');
      otra.mundo.performance = { now: () => performance.now() * PRISA + 100000 };
      await otra.pulsa(otra.boton('Dejarla como está ahora'));
      sale.queda = [otra.dice('choque'), otra.dice('decidio'), otra.uno('#estados [aria-current=true]').textContent];
      return sale;""", donde=donde, uno=uno)
    assert r["eva"] == ["Aprobada: Ejemplo SL, 1.100,00 €.", ""]
    assert r["choque"].startswith("Eva la aprobó hoy a la") and "Número: F-9999; aquí, F-0012" in r["choque"] and "Fecha: 11/04/2026; aquí, 03/02/2026" in r["choque"]
    assert r["sigue"] == ["F-0012", "Lo que escribe Luis"] and r["antes"] is False and "Fecha:" not in r["menos"] and "Número:" in r["menos"]
    assert r["luis"] == ["Cambios guardados.", ""] and b.una(uno)["datos"]["numero_factura"] == "F-0012"
    assert r["quien"].startswith("Aprobada por Luis el ") and r["apartada"].startswith("Luis la apartó hoy a la")
    assert r["queda"][0] == "" and r["queda"][1].startswith("Apartada por Luis el ") and r["queda"][2].startswith("Apartadas")


def test_deshacer_no_borra_lo_que_otro_ha_puesto_despues(b, dos, tmp_path_factory):
    """«Deshacer» está unos segundos a la vista: si entretanto la ha corregido otra persona, lo que se deshacía era lo suyo."""
    _, donde, _ = dos
    uno, otro = (meter(b, x, {**BUENA, "numero_factura": x}) for x in ("uno", "dos"))
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const eva = await ventana(donde.eva + '/#' + uno), sale = {}, deshacer = v => v.boton('Deshacer', v.$('aviso'));
      await eva.pulsa(eva.$('apartar'));
      const luis = await ventana(donde.luis + '/#' + uno);
      await luis.pulsa(luis.$('recuperar'));
      const suya = await ventana(donde.luis + '/#' + uno);
      await suya.pulsa(suya.$('aprobar'));
      if (suya.boton('Aprobar de todos modos')) await suya.pulsa(suya.boton('Aprobar de todos modos'));
      sale.luis = suya.avisos.at(-1);
      await eva.pulsa(deshacer(eva));
      sale.eva = [eva.avisos.at(-1), eva.dice('decidio')];
      await eva.pulsa([...eva.todos('#estados button')].find(x => x.textContent.startsWith('Por revisar')));
      eva.mundo.location.hash = '#' + otro;
      const mia = await ventana(donde.eva + '/#' + otro);
      await mia.pulsa(mia.$('apartar'));
      await mia.pulsa(deshacer(mia));  // la suya, que nadie ha tocado
      sale.mia = mia.avisos.at(-1);
      return sale;""", donde=donde, uno=uno, otro=otro)
    assert r["luis"].startswith("Aprobada") and r["eva"][0].startswith("Luis la aprobó hoy a la") and r["eva"][1].startswith("Aprobada por Luis el ")
    assert b.una(uno)["estado"] == "aprobada" and b.una(otro)["estado"] in ("revisar", "sola")


def test_queda_quien_marca_lo_presentado_y_quien_escribe(b, dos, monkeypatch):
    """Marcar un trimestre desde «Trimestre» no dejaba ninguna línea en el registro del despacho (desde «Inicio», sí), y lo escrito en él, tampoco."""
    from facturas import pantalla
    from facturas.apuntes import INGRESO, OTRO

    pide, _, registro = dos
    venta = dict.fromkeys(INGRESO, "") | {"fecha": "2026-01-31", "numero": "1", "base": "1.000,00", "tipo": "21"}
    hoja = {"version": 1, "ingresos": {"1": [venta]}, "otros": {}, "tratos": {}, "datos": {"epigrafe": "673.2"}}
    b.guardar_hoja(2026, hoja)
    lineas = lambda: [(x["quien"], x["accion"], x["detalle"]) for x in registro()]  # noqa: E731
    marca = lambda quien, que, **mas: pide[quien]("POST", "/api/trimestre/" + que, {"año": 2026, "seguro": True} | mas)[0]  # noqa: E731
    assert pide["luis"]("POST", "/api/trimestre/presentado", {"año": 2026, "t": 2})[1]["pregunta"] and lineas() == []  # se pregunta: aún no se ha marcado nada
    assert marca("luis", "presentado", t=2) == 200 and marca("luis", "deshacer", t=2) == 200 and marca("eva", "presentado", t=4, con_390=True) == 200
    assert pide["eva"]("POST", "/api/presentado", {"año": 2026, "claves": ["347"], "si": True})[0] == 200
    assert lineas() == [("persona:luis", "presentado", {"año": 2026, "que": ["1T", "2T"]}), ("persona:luis", "sin_presentar", {"año": 2026, "que": ["2T"]}),
                        ("persona:eva", "presentado", {"año": 2026, "que": ["2T", "3T", "4T", "390"]}), ("persona:eva", "presentado", {"año": 2026, "que": ["347"]})]
    # con el SII, el 303 de cada mes
    b.cierres = {}
    b.guardar_hoja(2026, hoja | {"datos": {"epigrafe": "673.2", "sii": "1"}})
    assert marca("eva", "mes-presentado", t=1, periodo="01") == 200 and marca("eva", "mes-deshacer", t=1, periodo="01") == 200
    assert lineas()[4:] == [("persona:eva", "presentado", {"año": 2026, "que": ["303 01"]}), ("persona:eva", "sin_presentar", {"año": 2026, "que": ["303 01"]})]
    # lo que se escribe se guarda solo a cada momento: una línea por cada rato, sin lo que dice
    def escribe(importe, t=3):
        v = pide["luis"]("GET", f"/api/trimestre/2026/{t}")[1]
        fila = dict.fromkeys(OTRO, "") | {"fecha": f"2026-0{3 * t - 2}-10", "concepto": "G04", "nombre": "Nómina de Ana", "importe": importe}
        assert pide["luis"]("POST", "/api/trimestre/guardar", {"año": 2026, "t": t, "visto": {"otros": v["marcas"]["otros"]}, "ingresos": [], "otros": [fila], "tratos": {}, "datos": {}})[0] == 200
    for importe in ("100", "1000", "1000,50"):
        escribe(importe)
    escribe("5", t=2)
    assert lineas()[6:] == [("persona:luis", "escribir", {"año": 2026, "t": 3}), ("persona:luis", "escribir", {"año": 2026, "t": 2})]
    monkeypatch.setattr(pantalla, "PAUSA", -1)  # vuelve al cabo de un rato
    escribe("7")
    assert lineas()[8:] == [("persona:luis", "escribir", {"año": 2026, "t": 3})]
    assert "Nómina" not in registro.despacho.registro.read_text() and "1000" not in registro.despacho.registro.read_text()


def test_queda_quien_emite_y_quien_anula(b, dos, monkeypatch):
    """Quedaba quién aprobaba una factura recibida, y no quién emitía, rectificaba o anulaba una en nombre del cliente."""
    from facturas import fallos
    from facturas.despacho import Despacho

    pide, _, registro = dos
    emite = lambda quien, que, **cuerpo: pide[quien]("POST", "/api/emitir/" + que, cuerpo)  # noqa: E731
    una = {"factura": {"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": "12,10", "tipo": "21"}]}}
    assert emite("luis", "ajustes", ajustes={"direccion": "Calle Inventada, 1", "entorno": "pruebas"})[0] == 200
    codigo, r = emite("luis", "nueva", **una)
    assert codigo == 200 and emite("luis", "nueva", factura={"tipo": "F2", "lineas": []})[0] == 409  # la que no sale no se apunta
    suya = r["hecha"]
    contra = emite("eva", "rectificar", numserie=suya, lineas=[{"concepto": "Cosa", "precio": "-1", "tipo": "21"}])[1]["hecha"]
    assert emite("eva", "anular", numserie=contra)[0] == 200
    lineas = [(x["quien"], x["accion"], x["detalle"]) for x in registro()]
    assert lineas == [("persona:luis", "emitir_factura", {"numero": suya}), ("persona:eva", "rectificar_factura", {"numero": contra}), ("persona:eva", "anular_factura", {"numero": contra})]
    assert "12" not in str([x[2] for x in lineas]).replace(suya, "").replace(contra, "")  # sin importes
    # ya está emitida: que no se pueda escribir en el registro no puede parecer que no, o se emitiría otra vez
    def sin_disco(*a, **k):
        raise OSError("la carpeta del despacho no está")
    apuntados = []
    monkeypatch.setattr(Despacho, "apuntar", sin_disco)
    monkeypatch.setattr(fallos, "apuntar", lambda e, donde: apuntados.append(donde))
    codigo, r = emite("luis", "nueva", **una)
    assert codigo == 200 and r["hecha"] not in (suya, contra) and apuntados == ["pantalla registro"]


def test_lo_que_le_falta_a_una_factura_para_salir_en_ubl_no_es_que_no_exista(b, pedir):
    """Sin el domicilio del cliente no se puede hacer, y se dice qué falta: contestaba «404», como una dirección que no existe."""
    assert pedir("POST", "/api/emitir/ajustes", {"ajustes": {"direccion": "Calle Inventada, 1", "entorno": "pruebas"}})[0] == 200
    n = pedir("POST", "/api/emitir/nueva", {"factura": {"tipo": "F2", "lineas": [{"concepto": "Cosa", "precio": "12,10", "tipo": "21"}]}, "seguro": True})[1]["hecha"]
    codigo, r = pedir("GET", f"/api/emitir/ubl/{n}")
    assert codigo == 409 and r["error"] and pedir("GET", "/api/emitir/ubl/nada")[0] == 404


def test_lo_que_se_corta_a_la_mitad_no_entra(b):
    """Al cerrar la página mientras se manda un fichero llega lo que dio tiempo, y entraba así: media factura en la carpeta, o un extracto con el último importe sin sus últimas cifras
    (de -1.234,56 €, -1,23 €)."""
    import socket

    from facturas.banco import Banco

    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def corta(ruta, nombre, cuerpo, dice):
        with socket.create_connection(("127.0.0.1", s.server_port), timeout=20) as c:
            c.sendall(f"POST {ruta} HTTP/1.1\r\nHost: 127.0.0.1:{s.server_port}\r\nX-Facturas: 1\r\nX-Nombre: {nombre}\r\nContent-Length: {dice}\r\n\r\n".encode() + cuerpo)
            c.shutdown(socket.SHUT_WR)
            return int(c.makefile("rb").readline().split()[1])
    csv = b"Fecha;Concepto;Importe\n01/12/2026;Uno;-10,00\n02/12/2026;Dos;-1.234,56\n"
    try:
        for ruta, nombre, crudo in (("/api/banco/extracto", "mov.csv", csv), ("/api/ficheros", "luz.pdf", pdf([(50, 700, 12, "Factura")])), ("/api/venir/fichero", "libro.csv", csv),
                                    ("/api/contabilidad/2026/saldos", "balance.csv", b"Cuenta;Saldo\n100;5\n")):
            assert corta(ruta, nombre, crudo[:-4], len(crudo)) in (400, 409), ruta
        assert Banco(b).ver()["movimientos"] == [] and not list(b.carpeta.glob("*.pdf"))
        assert corta("/api/banco/extracto", "mov.csv", csv, len(csv)) == 200 and corta("/api/ficheros", "luz.pdf", pdf([(50, 700, 12, "Factura")]), len(pdf([(50, 700, 12, "Factura")]))) == 200
        assert [m["importe"] for m in Banco(b).ver()["movimientos"]] == [-1234.56, -10]
    finally:
        s.shutdown()
        s.server_close()


def test_un_trimestre_con_miles_de_ventas_se_puede_guardar(b, pedir):
    """La página manda el trimestre entero cada vez que se guarda: a partir de unas cuatro mil ventas (las de una tienda en Internet, traídas de su programa) no se guardaba nada en él, ni
    un dato del año, y solo decía que se recargara la página."""
    ventas = [{"fecha": f"2026-02-{n % 28 + 1:02d}", "numero": f"F-2026/{n:06d}", "nif": "B12345674", "nombre": f"Cliente Inventado Número {n} SL", "base": "1.234,56", "tipo": "21", "cuota": "259,26",
               "causa": "", "cobro": "", "retencion": "", "recargo": ""} for n in range(5000)]
    codigo, r = pedir("POST", "/api/trimestre/guardar", {"año": 2026, "t": 1, "version": 0, "ingresos": ventas, "otros": [], "tratos": {}, "datos": {}})
    assert codigo == 200 and len(b.hoja(2026)["ingresos"]["1"]) == 5000
