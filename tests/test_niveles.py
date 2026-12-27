"""Niveles de uso: qué secciones salen en el menú, cómo se llaman y dónde se guarda lo que elige cada persona."""
import re
from pathlib import Path

import pytest

from facturas import niveles
from facturas.version import NOMBRE
from tests.test_pantalla import BUENA, b, dos, meter, pedir  # noqa: F401 (moldes)

WEB = Path(niveles.__file__).parent / "web"


def test_el_menu_es_el_de_la_pantalla():
    """La tabla de niveles nombra las mismas secciones que el menú: una nueva en `comun.js` tiene que decir desde qué nivel sale."""
    js = (WEB / "comun.js").read_text()
    lista = js[js.index("const SECCIONES"):js.index("const DENTRO_DE")]
    assert set(re.findall(r"\['[^']+', '(/[a-z]*)'\]", lista)) == set(niveles.MENU)


def test_cada_nivel_ve_lo_del_anterior_y_algo_mas():
    fuera = [set(niveles.menu(n)["fuera"]) for n in niveles.CLAVES]
    assert fuera[0] > fuera[1] > fuera[2] > fuera[3] == set()
    assert set(niveles.MENU) - fuera[0] == {"/resumen", "/", "/emitir", "/trimestre"}
    assert niveles.menu("paso")["llano"]["/"] == "Gastos y facturas" and niveles.menu("sencillo")["llano"]
    assert niveles.menu("completo")["llano"] == niveles.menu("profesional")["llano"] == {}


def test_lo_que_espera_a_una_persona_no_se_quita():
    assert "/banco" in niveles.menu("paso")["fuera"] and "/banco" not in niveles.menu("paso", {"/banco"})["fuera"]


def test_sin_elegir_todo_a_la_vista_y_lo_elegido_va_en_el_ordenador(programa):
    assert niveles.elegido() is None and niveles.leer() == "profesional"
    niveles.guardar("sencillo")
    assert niveles.leer() == "sencillo" and (programa / "nivel.json").stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError):
        niveles.guardar("experto")
    (programa / "nivel.json").write_text("roto")
    assert niveles.leer() == "profesional"


def test_en_un_despacho_va_con_cada_usuario(tmp_path, monkeypatch):
    from facturas.despacho import Despacho

    monkeypatch.setenv("FACTURAS_DESPACHO", str(tmp_path / "despacho.json"))
    d = Despacho()
    d.alta_usuario("ana", "Ana", "titular")
    niveles.guardar("completo", "ana")
    assert niveles.leer("ana") == "completo" and d.usuarios()["ana"]["nivel"] == "completo"
    assert niveles.leer() == "profesional" and niveles.elegido("nadie") is None  # lo de Ana no es lo del ordenador
    otro = tmp_path / "otro" / "despacho.json"  # abierto con «--despacho»: el nivel va al usuario de ese, no al ordenador
    otro.parent.mkdir()
    Despacho(otro).alta_usuario("eva", "Eva", "titular")
    niveles.guardar("sencillo", "eva", otro)
    assert niveles.leer("eva", otro) == "sencillo" and Despacho(otro).usuarios()["eva"]["nivel"] == "sencillo"
    assert niveles.elegido("eva") is None and niveles.leer() == "profesional"


def test_la_pantalla_dice_el_nivel_y_lo_guarda(b, pedir):  # noqa: F811
    p = pedir("GET", "/api/perfil")[1]
    assert p["nivel"] == "profesional" and p["fuera_de_nivel"] == [] and p["llano"] == {} and len(p["niveles"]) == 4
    assert pedir("POST", "/api/nivel", {"nivel": "paso"}) == (200, {"nivel": "paso"})
    p = pedir("GET", "/api/perfil")[1]
    assert p["nivel"] == "paso" and "/contabilidad" in p["fuera_de_nivel"] and p["llano"]["/emitir"] == "Hacer una factura"
    for malo in ({"nivel": "todo"}, {}, [], "x"):
        assert pedir("POST", "/api/nivel", malo)[0] == 400
    assert pedir("POST", "/api/nivel", {"nivel": "paso"}, **{"X-Facturas": ""})[0] == 403


def test_con_un_cargo_sin_explicar_el_banco_sigue_en_el_menu(b, pedir, monkeypatch):  # noqa: F811
    niveles.guardar("paso")
    assert "/banco" in pedir("GET", "/api/perfil")[1]["fuera_de_nivel"]
    monkeypatch.setattr(niveles, "con_algo", lambda bandeja: {"/banco"})
    assert "/banco" not in pedir("GET", "/api/perfil")[1]["fuera_de_nivel"]
    monkeypatch.setattr(niveles, "con_algo", lambda bandeja: 1 / 0)  # si no se puede saber, el menú entero
    assert pedir("GET", "/api/perfil")[1]["fuera_de_nivel"] == []


def test_quien_solo_consulta_tambien_elige(b):  # noqa: F811
    import http.client
    import json
    import threading

    from facturas.pantalla import servidor

    s = servidor(b, 0, solo_ver=True)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("POST", "/api/nivel", json.dumps({"nivel": "sencillo"}), {"X-Facturas": "1"})
        assert c.getresponse().status == 200 and niveles.leer() == "sencillo"
    finally:
        s.shutdown()
        s.server_close()


# --- «Paso a paso»: el inicio por pasos y cada modelo contado con una frase ---

def test_frases_de_los_modelos():
    assert niveles.frase("303", {"27": 2596.55, "45": 1312.03}, 1284.52) == (
        "Has cobrado 2.596,55 € de IVA a tus clientes y has pagado 1.312,03 € de IVA en tus compras y gastos. La diferencia es lo que le pagas a Hacienda.")
    assert niveles.frase("303", {"27": 100, "45": 300}, -200).endswith("la diferencia queda a tu favor.")
    assert niveles.frase("303", {"27": 851.09, "45": 0}, 788.85).endswith("queda en 788,85 € a pagar.")  # con lo que venía de antes
    # lo comprado a la UE no se le ha cobrado a nadie: se dice aparte, y las cuentas siguen cuadrando
    assert niveles.frase("303", {"11": 210, "27": 1210, "45": 510}, 700) == (
        "Has cobrado 1.000,00 € de IVA a tus clientes. Lo que compras sin IVA a otros países de la UE lo declaras tú: 210,00 € que se suman y, en "
        "lo que se puede, también se restan. En total se restan 510,00 € por tus compras y gastos. La diferencia es lo que le pagas a Hacienda.")
    assert "módulos" in niveles.frase("303", {}, 0, simplificado=True)
    assert "llevas perdido 748,50 €" in niveles.frase("130", {"01": 0, "02": 748.5, "03": -748.5}, 0)
    # lo que Hacienda deja restar sin facturas no se ha gastado; y lo cobrado va sin IVA, salvo en quien no lo declara
    m = {"01": 6246.3, "02": 624.63, "dificil": 624.63, "03": 5621.67}
    assert niveles.frase("130", m, 0).startswith("Desde enero has cobrado 6.246,30 € sin IVA, has gastado 0,00 € y Hacienda te descuenta otros 624,63 € sin tener que justificarlos: llevas ganado 5.621,67 €.")
    assert niveles.frase("130", m | {"02": 724.63}, 0, sin_303=True).startswith("Desde enero has cobrado 6.246,30 €, has gastado 100,00 € y Hacienda te descuenta otros 624,63 €")
    assert niveles.frase("130", {"01": 100, "02": 40, "03": 60}, 0).startswith("Desde enero has cobrado 100,00 € sin IVA y has gastado 40,00 €: llevas ganado")
    assert "a Ana le tocan 6.246,30 € de lo cobrado sin IVA y 0,00 € de lo gastado, y Hacienda le descuenta otros 624,63 € sin tener que justificarlos: lleva ganados" in niveles.frase("130", m, 0, de="Ana")
    assert niveles.frase("347", {}, 0) == ""
    assert set(niveles.MODELOS) >= {"303", "130", "131", "111", "115", "390", "190", "180", "347"}


def test_pasos_del_inicio(b):  # noqa: F811
    from datetime import date

    from facturas import pasos
    from facturas.para_decidir import ver as para_decidir

    hoy = date(2026, 12, 21)
    p = pasos.ver(b, hoy)
    x = p["proximo"]
    assert (x["fecha"], x["dia"], x["dias"], x["periodo"]) == ("2027-02-01", "1 de febrero", 42, "de octubre a diciembre de 2026")
    assert x["que"][0] == "IVA del trimestre (303)" and x["enlace"] == "/trimestre#2026/4"
    assert p["pasos"][-1]["tipo"] == "preparar" and [s["ahora"] for s in p["pasos"]].count(True) == 1 and p["pasos"][0]["ahora"]
    # sin retenciones en el año ni en el anterior, el 111 y el 115 no tocan: no se nombran
    assert any("347" in t for t in p["luego"]) and x["que"] == ["IVA del trimestre (303)", "IRPF a cuenta (130)"] and any("resumen del IVA del año (390)" in t for t in p["luego"])
    assert pasos._periodo({"año": 2026, "t": 0}) == "del año 2026" and pasos.seguidos(["a", "b", "c"]) == "a, b y c"
    meter(b, "uno", {**__import__("tests.test_pantalla", fromlist=["BUENA"]).BUENA, "numero_factura": ""})
    p = pasos.ver(b, hoy)
    (f,) = [s for s in p["pasos"] if s["tipo"] == "factura"]
    assert (f["titulo"], f["boton"], f["enlace"]) == ("Mira una factura de gastos", "Mirarla", "/")
    # nada de lo que impide presentar se queda fuera de los pasos, y lo de «para saber» va aparte
    cosas = para_decidir(b, hoy)["cosas"]
    graves = [c["titulo"] for c in cosas if c["tipo"] == "aviso" and c["gravedad"] == "antes"]
    assert graves and all(any(s.get("titulo") == niveles.aviso(t) and s["grave"] for s in p["pasos"]) for t in graves)
    assert "Todavía no has apuntado nada de lo que has cobrado este trimestre." in [s["titulo"] for s in p["pasos"]]  # dicho en llano
    assert p["para_saber"] == [niveles.aviso(c["titulo"]) for c in cosas if c["tipo"] == "aviso" and c["gravedad"] == "ojo"]
    # también a donde se arregla: lo del beneficio del año anterior son 100 € menos en cada pago
    saber = dict(zip(p["para_saber"], p["para_saber_donde"], strict=True))
    assert next(x for t, x in saber.items() if "el año pasado ganaste" in t) == {"enlace": "/trimestre#2026/4/datos-beneficio_anterior", "texto": "Ir a «Datos del año»"}


def test_un_pago_a_cuenta_en_negativo_no_es_dinero_a_favor():
    """«75,00 € a tu favor», en grande, era el 130 en negativo (la rebaja de quien gana poco): Hacienda no lo devuelve, se resta en los
    pagos siguientes del año. En el trimestre ya se decía «nada que pagar»."""
    from datetime import date

    from facturas import pasos

    def proximo(*importes):
        x = {"fecha": "2027-04-20", "año": 2027, "t": 1, "enlace": "/trimestre#2027/1", "modelos": [m for m, _ in importes], "importes": importes}
        return pasos._proximo(x, date(2027, 3, 5))

    assert (proximo(("303", 0), ("130", -75))["a_pagar"], proximo(("303", 0), ("130", -75))["a_favor"]) == (0, 0)
    assert proximo(("303", -200), ("130", -75))["a_favor"] == 200 and proximo(("303", -200), ("131", 40))["a_pagar"] == 40


def test_cuanto_hay_que_pagar_tambien_detras_de_lo_primero(monkeypatch):
    """En enero la cifra grande era la del 111 y el 115, y los 1.510,62 € del IVA y la renta, diez días después, no salían en ningún sitio."""
    from datetime import date

    from facturas import para_decidir, pasos

    def plazo(fecha, t, *importes, modelos=(), **k):
        return {"id": fecha, "tipo": "plazo", "gravedad": "ojo", "titulo": "", "fecha": fecha, "año": 2026, "t": t, "enlace": "/x", "modelos": [m for m, _ in importes] or modelos, "importes": importes} | k
    uno, dos = plazo("2027-01-20", 4, ("111", 23), ("115", 100)), plazo("2027-02-01", 4, ("303", 1067.25), ("130", 443.37), ("390", 5000))
    tres, abril = plazo("2027-02-01", 0, modelos=["190"]), plazo("2027-04-20", 1, ("303", 70), año=2027)

    def ver(*cosas):
        monkeypatch.setattr(para_decidir, "ver", lambda b, hoy=None: {"negocio": "Bar", "hoy": "2027-01-12", "cosas": list(cosas), "cargos": []})
        return pasos.ver(type("B", (), {"cierres": {2026: {}}, "nuevas": lambda s: ()})(), date(2027, 1, 12))
    p = ver(uno, dos, tres, abril)
    assert p["proximo"]["a_pagar"] == 123 and p["proximo"]["despues"] == {"a_pagar": 1510.62, "dia": "1 de febrero", "mismo": False}  # lo de abril, ya se verá
    assert p["luego"] == ["Hasta el 1 de febrero, unos 1.510,62 €: IVA del trimestre (303), IRPF a cuenta (130) y resumen del IVA del año (390).",
                          "Hasta el 1 de febrero, no se paga nada: resumen de lo retenido en el año (190).", "Hasta el 20 de abril, unos 70,00 €: IVA del trimestre (303)."]
    assert ver(dos, plazo("2027-02-01", 0, ("369", 12.5)))["proximo"]["despues"] == {"a_pagar": 12.5, "dia": "1 de febrero", "mismo": True}
    assert ver(uno)["proximo"]["despues"] is None and ver(uno, plazo("2027-02-01", 4, ("303", -3), ("130", 0)))["luego"] == ["Hasta el 1 de febrero, 3,00 € a tu favor: IVA "
                                                                                                                            "del trimestre (303) e IRPF a cuenta (130)."]
    assert ver(uno, plazo("2027-02-01", 4, ("130", -75)))["luego"] == ["Hasta el 1 de febrero, no sale nada que pagar: IRPF a cuenta (130)."]


def test_si_no_sale_nada_que_pagar_se_dice(monkeypatch):
    """Con el 303 y el 130 a cero, la tarjeta de «Inicio» ponía «Hasta el 20 de abril» y nada más: no se sabía si había que pagar algo, ni si hacía falta presentarlo."""
    from datetime import date

    from facturas import pasos

    def proximo(*importes, **k):
        x = {"fecha": "2027-04-20", "año": 2027, "t": 1, "enlace": "/x", "modelos": [m for m, _ in importes] or k.pop("modelos"), "importes": importes} | k
        return pasos._proximo(x, date(2027, 4, 5))
    assert [proximo(("303", 0), ("130", -75))["a_cero"], proximo(("130", 0))["a_cero"], proximo(("111", 0), negativas=["111"])["a_cero"]] == ["igual"] * 3
    assert proximo(("202", 0))["a_cero"] == "nada"  # sin nada que ingresar no se presenta
    assert [proximo(("303", 5), ("130", 0))["a_cero"], proximo(("303", -5))["a_cero"], proximo(modelos=["347"])["a_cero"]] == ["", "", ""]
    assert proximo(("200", 9))["dicho"].endswith(": Impuesto sobre Sociedades (200).")  # decía «impuesto sobre Sociedades»
    assert proximo(("303", 5), mes="enero")["dicho"] == "Son los impuestos de enero de 2027: IVA del mes (303)."


def test_de_lo_que_se_corrige_sin_pagar_nada_no_se_dice_si_sale_a_pagar():
    """«No se paga nada con él. Cuanto antes: si sale a pagar, el recargo sube cada mes»: una cosa y la contraria, seguidas."""
    from facturas import pasos

    detalle = lambda texto: pasos._dicho({"tipo": "corregir", "n": 1, "enlace": "/trimestre#2026/2/corregir", "titulo": niveles.aviso(texto)})["detalle"]  # noqa: E731
    sin_pagar = [ejemplo for _, llano, ejemplo in niveles.AVISOS if "Corregir lo presentado" in ejemplo and re.search("No se paga nada con él|Lo que sale es lo mismo", llano)]
    a_pagar = next(ejemplo for *_, ejemplo in niveles.AVISOS if ejemplo.startswith("El 303 del 1.º trimestre ya se presentó y ahora sale distinto"))
    assert len(sin_pagar) == 3 and {detalle(x) for x in sin_pagar} == {"Es para que Hacienda tenga lo mismo que tú."} and "si sale a pagar" in detalle(a_pagar)


def test_una_sola_factura_se_dice_en_singular(b, monkeypatch):  # noqa: F811
    """«Mira una factura de gastos… Hasta entonces no cuentan», «Lee una factura que ha llegado… Se leen con un botón»."""
    from facturas import pasos

    meter(b, "una", {**BUENA, "numero_factura": ""})
    (b.carpeta / "luz.pdf").write_bytes(b"%PDF-1.4 luz")
    leer, mirar = (next(p["detalle"] for p in pasos.ver(b)["pasos"] if p["tipo"] == t) for t in ("leer", "factura"))
    assert leer == "Está en la carpeta, pero el programa aún no la ha leído. Se lee con un botón, en «Facturas»." and "Hasta entonces no cuenta" in mirar and "cuentan" not in mirar
    (b.carpeta / "luz.pdf").unlink()
    meter(b, "dos", {**BUENA, "numero_factura": "", "total": 7})
    assert "Hasta entonces no cuentan" in next(p["detalle"] for p in pasos.ver(b)["pasos"] if p["tipo"] == "factura")


def test_lo_que_falta_en_quien_declara_se_dice_como_es(monkeypatch):
    """Todo lo que llevaba a «Quién declara» se llamaba «Escribe tus apellidos y tu nombre…»: también que faltaba el teléfono del 349, que impide presentarlo."""
    from datetime import date

    from facturas import para_decidir, pasos

    falta = "349: Falta un teléfono de contacto de 9 cifras (en «Año», en «Quién declara»)."
    cosas = [{"id": "aviso:2026-2:1", "tipo": "aviso", "gravedad": "antes", "titulo": falta, "enlace": "/anual#2026/quien"},
             {"id": para_decidir.FALTA_NOMBRE, "tipo": "otro", "gravedad": "revisa", "titulo": para_decidir.SIN_NOMBRE, "enlace": "/anual#2026/quien"}]
    monkeypatch.setattr(para_decidir, "ver", lambda b, hoy=None: {"negocio": "Bar", "hoy": "2026-07-12", "cosas": cosas, "cargos": []})
    telefono, nombre = pasos.ver(type("B", (), {"cierres": {2026: {}}, "nuevas": lambda s: ()})(), date(2026, 7, 12))["pasos"]
    assert telefono["titulo"] == niveles.aviso(falta) and "teléfono" in telefono["titulo"] and telefono["detalle"] == "Impide presentar el trimestre."
    assert nombre["titulo"].startswith("Escribe tus apellidos y tu nombre")


def test_muchos_avisos_lo_grave_sale_siempre(b, monkeypatch):  # noqa: F811
    from facturas import para_decidir, pasos

    def cosa(i, g):
        return {"id": f"aviso:{i}", "tipo": "aviso", "gravedad": g, "titulo": f"Aviso {i}", "enlace": "/trimestre#2026/4", "fecha": ""}
    cosas = [cosa(i, "revisa") for i in range(9)] + [cosa(9, "antes")]
    monkeypatch.setattr(para_decidir, "ver", lambda b, hoy=None: {"negocio": "Bar", "hoy": "2026-12-21", "cosas": cosas, "cargos": []})
    p = pasos.ver(b)
    assert [s["titulo"] for s in p["pasos"]] == [f"Aviso {i}" for i in range(6)] + ["Aviso 9", "Añade las facturas de lo que compras para el negocio", "Mira 3 avisos más del trimestre"]
    assert p["proximo"] is None and p["luego"] == []


def test_la_pantalla_da_los_pasos_y_lo_llano_del_trimestre(b, pedir):  # noqa: F811
    codigo, p = pedir("GET", "/api/pasos")
    assert codigo == 200 and p["pasos"]
    t = pedir("GET", "/api/trimestre/2026/4")[1]
    assert [(m["nombre"], m["llano"]) for m in t["modelos"]][:2] == [("303", "IVA del trimestre"), ("130", "IRPF a cuenta")]
    assert all(m["frase"] for m in t["modelos"][:2]) and {a["gravedad"] for a in t["avisos"]} <= {"antes", "revisa", "ojo"}
    assert all(a["antes"] == (a["gravedad"] == "antes") for a in t["avisos"])


def test_avisos_dichos_sin_jerga():
    """Cada aviso llano reconoce el de siempre, y el de siempre sigue escrito así en el programa (si cambia, hay que cambiar el llano)."""
    from facturas.version import NOMBRE

    fuente = "".join(f.read_text() for f in Path(niveles.__file__).parent.glob("*.py") if f.name != "niveles.py").replace("{NOMBRE}", NOMBRE)
    for patron, _, ejemplo in niveles.AVISOS:
        dicho = niveles.aviso(ejemplo)
        assert dicho != ejemplo and "\\" not in dicho, ejemplo
        assert re.split(r"[({:]|\d", ejemplo)[0].rstrip() in fuente.replace("{NOMBRE}", NOMBRE), ejemplo
    assert niveles.aviso("Facturas sin revisar, que no están en las cuentas (2): luz.pdf, agua.pdf").endswith("Son: luz.pdf, agua.pdf")
    assert niveles.aviso("Un aviso que nadie ha traducido.") == "Un aviso que nadie ha traducido."


def test_el_trimestre_trae_cada_aviso_tambien_en_llano(b, pedir):  # noqa: F811
    avisos = pedir("GET", "/api/trimestre/2026/4")[1]["avisos"]
    assert {"Todavía no has apuntado nada de lo que has cobrado este trimestre."} <= {a["llano"] for a in avisos}
    assert all(a["llano"] for a in avisos)
    assert pedir("GET", "/api/perfil")[1]["modelos_llanos"] == {}
    niveles.guardar("sencillo")
    assert pedir("GET", "/api/perfil")[1]["modelos_llanos"]["303"] == "IVA del trimestre"


def test_la_puerta_pregunta_la_primera_vez_y_propone(tmp_path):
    import http.client
    import json
    import threading

    from facturas.lanzador import Lanzador, servidor

    assert [niveles.proponer(False, e) for e in ("nunca", "alguna", "casillas")] == ["paso", "sencillo", "completo"]
    assert niveles.proponer(True, "nunca") == "profesional"
    l = Lanzador(tmp_path / "conf" / "despacho.json")
    assert l.ver()["preguntar_nivel"] is True
    s = servidor(l, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(cuerpo, **cabeceras):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("POST", "/api/nivel", json.dumps(cuerpo), cabeceras)
        r = c.getresponse()
        return r.status, json.loads(r.read())
    try:
        assert pedir({"experiencia": "alguna"})[0] == 403  # sin la cabecera propia
        assert pedir({"experiencia": "siempre"}, **{"X-Facturas": "1"})[0] == 409 and niveles.elegido() is None
        assert pedir({"otros": False, "experiencia": "alguna"}, **{"X-Facturas": "1"}) == (200, {"nivel": "sencillo", "nombre": "Sencillo"})
    finally:
        s.shutdown()
        s.server_close()
    assert niveles.leer() == "sencillo" and l.ver()["preguntar_nivel"] is False
    niveles._fichero().unlink()
    l.despacho.alta("bar", tmp_path)  # en un despacho no se pregunta: todo a la vista
    assert l.ver()["preguntar_nivel"] is False


def test_cada_pantalla_del_dia_a_dia_tiene_su_guia_de_paso_a_paso():
    """Facturas, banco y emitir: la nota que dice qué hacer (solo en «paso a paso») y, donde hay algo de más, el botón que lo enseña."""
    for pagina, con_boton in (("index.html", True), ("banco.html", False), ("emitir.html", True)):
        html = (WEB / pagina).read_text()
        assert 'class="guia solo-paso"' in html, pagina
        assert ("de-mas" in html) == con_boton == ("data-ver-todo" in html), pagina
    for pagina in ("contabilidad.html", "almacen.html"):  # no salen en el menú de los niveles llanos: quien llega, que sepa qué son
        assert 'class="guia solo-llano"' in (WEB / pagina).read_text(), pagina
    assert 'class="guia solo-paso"' in (WEB / "tesoreria.html").read_text()
    css = (WEB / "estilo.css").read_text()
    assert ".solo-llano" in css and ".solo-paso" in css and ".de-mas:not(:has(.duda))" in css  # lo dudoso no se esconde nunca


def test_el_glosario_esta_en_la_ayuda_y_solo_va_a_los_niveles_llanos(b, pedir):  # noqa: F811
    import html

    ayuda = (WEB / "ayuda.html").read_text()
    for termino, dicho in niveles.GLOSARIO.items():
        assert f"<dt>{html.escape(termino[0].upper() + termino[1:])}</dt><dd>{html.escape(dicho)}</dd>" in ayuda, termino
    assert pedir("GET", "/api/perfil")[1]["glosario"] == {}
    niveles.guardar("paso")
    assert pedir("GET", "/api/perfil")[1]["glosario"] == niveles.GLOSARIO


def test_la_ayuda_llama_a_cada_cosa_como_quien_la_abre(b, pedir):  # noqa: F811
    """En «Paso a paso» la ayuda decía «Trimestre», «Datos del año» y «Preparar los Excel», y en el menú y en los botones pone otra cosa."""
    llano = r"«(?:Trimestre|Datos del\s+año|Ingresos|Facturas|Emitir|Año|Tesorería|Preparar los Excel|Por\s+revisar|Quién declara|Aprobadas)»"
    entera = pedir("GET", "/ayuda")[1].decode()
    niveles.guardar("completo")
    assert pedir("GET", "/ayuda")[1].decode() == entera and len(re.findall(llano, entera)) > 60
    niveles.guardar("paso")
    suya = pedir("GET", "/ayuda")[1].decode()
    assert not re.findall(llano, suya) and "«Preparar lo que hay que presentar»" in suya and "«Impuestos del trimestre» &gt; «Datos de tu negocio»" in suya
    assert re.sub("«[^«»]*»", "", suya) == re.sub("«[^«»]*»", "", entera)  # solo cambian los nombres
    # y son los que ponen las pantallas
    comun, trimestre, facturas = ((WEB / f"{x}.js").read_text(encoding="utf-8") for x in ("comun", "trimestre", "pantalla"))
    assert dict(re.findall(r"'([^']+)': '([^']+)'", re.search(r"PARTES_LLANAS = \{(.*?)\};", comun, re.S)[1])) == niveles.PARTES
    menu = dict(re.findall(r"\['([^']+)', '(/[a-z]*)'\]", comun[comun.index("const SECCIONES"):comun.index("const DENTRO_DE")]))
    assert {n: r for n, r in menu.items() if niveles.MENU[r][1]} == niveles.SECCIONES
    assert f"$('preparar').textContent = '{niveles.BOTONES['Preparar los Excel']}'" in trimestre
    estados = [dict(re.findall(r"(\w+): '([^']+)'", x)) for x in re.findall(r"(?:const ESTADOS = |Object\.assign\(ESTADOS, )(\{.*?\})", facturas)]
    assert {de: estados[1][k] for k, de in estados[0].items()} == {k: v for k, v in niveles.BOTONES.items() if k != "Preparar los Excel"}


def test_la_ayuda_nombra_cada_dato_como_lo_dice_la_pantalla_en_llano():
    """Mandaba a «Régimen de IVA» a quien en su pantalla lee «Cómo pagas el IVA», y a «Facturas sin pago», que en el banco es «Facturas sin pagar»: solo cambiaba las secciones y los botones
    más usados. Todo lo que nombra la ayuda y una pantalla dice de dos maneras, con la de quien la abre."""
    import html

    nombra = {" ".join(n.split()) for n in re.findall("«([^«»<>]+)»", html.unescape((WEB / "ayuda.html").read_text(encoding="utf-8")))} - {"Base", "Total"}  # estos, de una hoja de cálculo
    dos_maneras = []
    for f in [*WEB.glob("*.html"), *WEB.glob("*.js")]:
        t = f.read_text(encoding="utf-8")
        dos_maneras += [(html.unescape(suyo), html.unescape(llano)) for llano, suyo in re.findall(r'data-llano="([^"]+)"[^>]*>([^<]+)', t)]
        dos_maneras += [(suyo, llano) for llano, suyo in re.findall(r"LLANO \? '([^']+)' : '([^']+)'", t)]
    banco = (WEB / "banco.js").read_text(encoding="utf-8")
    vistas, llanas = (dict(re.findall(r"(\w+): '([^']+)'", re.search(rf"const {n} = \{{(.*?)\}}", banco)[1])) for n in ("VISTAS", "llanas"))
    dos_maneras += [(vistas[k], llanas[k]) for k in vistas]
    vistos = set()
    for suyo, llano in dos_maneras:
        n = next((n for n in (" ".join(suyo.split()), re.split("[:(]", " ".join(suyo.split()))[0].strip()) if n in nombra), None)
        if n and suyo != llano:
            assert llano.startswith(niveles.con_sus_nombres(f"«{n}»", "paso")[1:-1]), (n, llano)
            vistos.add(n)
    assert set(niveles.DE_LA_AYUDA) <= vistos and len(vistos) > 10


def test_la_pantalla_pregunta_el_nivel_la_primera_vez(b, pedir):  # noqa: F811
    """Quien no pasó por la puerta: la pantalla sabe que no ha elegido, y las dos preguntas proponen y guardan un nivel."""
    assert pedir("GET", "/api/perfil")[1]["nivel_elegido"] is False
    assert pedir("POST", "/api/nivel", {"otros": False, "experiencia": "alguna"}) == (200, {"nivel": "sencillo"})
    p = pedir("GET", "/api/perfil")[1]
    assert p["nivel_elegido"] is True and p["nivel"] == "sencillo"
    assert pedir("POST", "/api/nivel", {"experiencia": "mucha"})[0] == 400 and niveles.leer() == "sencillo"
    assert pedir("POST", "/api/nivel", {"nivel": "profesional"}) == (200, {"nivel": "profesional"})  # «Dejarlo como está»
    assert pedir("GET", "/api/perfil")[1]["nivel_elegido"] is True


def test_el_año_tambien_en_llano(b, pedir):  # noqa: F811
    a = pedir("GET", "/api/anual/2026")[1]
    assert a["llano"] == "Resumen del IVA del año" and "no se paga nada" in a["frase"]
    assert len(a["graves_llanos"]) == len(a["graves"])
    assert "Todavía no has apuntado nada de lo que has cobrado el 4.º trimestre." in a["graves_llanos"]
    assert any(t.startswith("Hay 4 trimestres de este año sin marcar") for t in a["graves_llanos"])


def test_preguntar_a_la_gestoria_solo_en_los_niveles_llanos():
    """En los demás, quien lo lee puede ser la gestoría: a ella no se le manda a preguntar a la gestoría."""
    manda = re.compile(r"(?:preg[uú]nt|cons[uú]lt|com[eé]nt|h[aá]bl|rev[ií]s|compru[eé]b)\w* (?:[^.;:\n]{0,40} )?(?:a|en|con) (?:la|una|tu) gestoría", re.I)
    assert manda.search("Pregúntalo en una gestoría") and [e for _, _, e in niveles.AVISOS if manda.search(e)] == []
    # quien está empezando («pasos») o es el cliente de una gestoría («portal») sí
    sin = [f.name for f in Path(niveles.__file__).parent.glob("*.py") if f.stem not in ("niveles", "pasos", "portal_servidor", "portal") and manda.search(f.read_text(encoding="utf-8"))]
    assert sin == []


# --- las pantallas en su nivel, con sus guiones de verdad (`tests/ventanas.py`) ---

@pytest.fixture
def abre(b, tmp_path_factory):  # noqa: F811
    """`abre(nivel, caso)`: lo que devuelve `caso` con el programa abierto en ese nivel (`url`)."""
    import threading

    from facturas.pantalla import servidor
    from tests.ventanas import ventanas

    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def abre(nivel, caso, **datos):
        niveles.guardar(nivel)
        return ventanas(tmp_path_factory.mktemp("v"), caso, url=f"http://127.0.0.1:{s.server_port}", **datos)
    yield abre
    s.shutdown()
    s.server_close()


def _hoja(b, *tratos, **datos):  # noqa: F811
    b.guardar_hoja(2026, {"version": 1, "ingresos": {"4": [{"fecha": "2026-10-28", "numero": "", "hasta": "", "nif": "", "nombre": "Caja", "base": "100", "tipo": "10", "cuota": "", "retencion": ""}]},
                          "otros": {}, "tratos": {k: {"concepto": c, "iva": "", "gasto": "", "base": ""} for k, c in tratos}, "datos": {"epigrafe": "673.2"} | datos})


def test_quien_empieza_por_sus_datos_sigue_por_lo_cobrado(b, abre):  # noqa: F811
    """Los datos son lo primero que se enseña a quien empieza y la última de las cuatro partes: su botón decía «Ver el resultado», sin nada apuntado, y en una pantalla ancha no
    hacía nada, porque el resultado ya está al lado."""
    r = abre("paso", """
      const v = await ventana(url + '/trimestre#2026/4'), parte = () => v.uno('#partes [aria-current="true"]').dataset.parte, sale = [parte(), v.dice('sigue')];
      await v.pulsa(v.$('sigue'));
      sale.push(parte());
      await v.pon(v.uno('#ingresos .total'), '110');
      await v.pulsa(v.boton('Datos de tu negocio', v.$('partes')));
      sale.push(v.dice('sigue'));
      await v.pulsa(v.$('sigue'), { quieta: false });
      return [...sale, v.$('resultado').clases.has('señalada')];""")
    assert r == ["datos", "Siguiente: lo que has cobrado →", "ingresos", "Ver el resultado →", True]


def test_el_ultimo_303_ya_presentado_no_ofrece_pedir_la_devolucion(b, abre):  # noqa: F811
    """Decía «escribe la cuenta en «Datos de tu negocio»» también después de presentarlo, y escribirla entonces no cambia nada: manda lo que se presentó."""
    from facturas.cuentas import presentar
    from tests.test_pantalla import BUENA

    _hoja(b, ("B12345674", "G01"))
    b.decidir(meter(b, "uno", BUENA | {"fecha": "2026-11-03"}), "aprobada", BUENA | {"fecha": "2026-11-03"})
    caso = """const v = await ventana(url + '/trimestre#2026/4/datos');
      return [v.dice('modelos').includes('Si prefieres que Hacienda te los devuelva'), v.uno('#datos [name="devolucion"]').closest('label').hidden];"""
    assert abre("paso", caso) == [True, False]
    presentar(b, 2026, 4)
    assert abre("paso", caso) == [False, True]


def test_un_proveedor_con_sus_facturas_dichas_una_a_una_no_esta_sin_tipo(b, abre):  # noqa: F811
    """El portátil que venía en el libro de otro programa, como bien de inversión, dejaba para siempre «Tipo de gasto (1 sin tipo)», sin nada que lo pidiera."""
    from tests.test_pantalla import BUENA

    uno = BUENA | {"fecha": "2026-11-03"}
    b.decidir(meter(b, "uno", uno), "aprobada", uno)
    _hoja(b, ("B12345674|F0012", "INV"))
    caso = "const v = await ventana(url + '/trimestre#2026/4/tratos'); return [v.dice(v.uno('#partes [data-parte=\"tratos\"]')), v.document.activeElement?.dataset.k || ''];"
    assert abre("sencillo", caso) == ["Tipo de gasto", ""]
    dos = uno | {"numero_factura": "F-0013"}  # y con otra suya de la que no se ha dicho nada, sí
    b.decidir(meter(b, "dos", dos), "aprobada", dos)
    assert abre("sencillo", caso) == ["Tipo de gasto (1 sin tipo)", "concepto"]


def test_a_quien_no_hace_la_renta_no_se_le_ofrece_una_estimacion(b, abre):  # noqa: F811
    caso = "const v = await ventana(url + '/anual#2026'); return Boolean(v.boton('Ver también una estimación'));"
    _hoja(b)
    assert abre("paso", caso) is True
    for forma in ("sociedad", "atribucion"):
        _hoja(b, forma=forma)
        assert abre("paso", caso) is False


def test_las_provincias_del_347_van_en_su_orden(b, abre):  # noqa: F811
    """De la 01 (Álava) a la 09 salían las últimas, detrás de Melilla: el navegador pone delante las claves que son un número sin ceros."""
    from tests.test_pantalla import BUENA

    grande = BUENA | {"iva": [{"base": 4000.0, "tipo": 21, "cuota": 840.0}], "total": 4840.0}
    b.decidir(meter(b, "uno", grande), "aprobada", grande)
    codigos = abre("completo", "const v = await ventana(url + '/anual#2026'); return v.uno('#terceros select').querySelectorAll('option').map(o => o.value);")
    assert codigos[:3] == ["", "01", "02"] and codigos[1:] == sorted(codigos[1:]) and len(codigos) == 53


def test_en_llano_no_se_habla_de_la_sede(b, abre):  # noqa: F811
    """En «Corregir lo presentado», los pasos decían «En la sede» a quien en todo lo demás lee «la web de Hacienda»."""
    from facturas.cuentas import presentar

    _hoja(b)
    presentar(b, 2026, 4, con_390=True)
    caso = "const v = await ventana(url + '/anual#2026'); return v.dice('corregir');"
    assert "En la sede, importa el fichero" in abre("completo", caso)
    r = abre("sencillo", caso)
    assert "En la web de Hacienda, importa el fichero" in r and "la sede" not in r


def test_el_buscador_y_el_inicio_dicen_lo_mismo_que_las_pantallas(b, abre):  # noqa: F811
    """En «Sencillo», la factura de «Dadas por buenas» salía en Ctrl + K como «aprobada», y en «Inicio» «factura sin leer en la carpeta» lo que en «Para decidir» se dice con otras palabras."""
    from facturas.ejemplo import pdf
    from tests.test_pantalla import BUENA

    b.decidir(meter(b, "uno"), "aprobada", BUENA)
    (b.carpeta / "otra.pdf").write_bytes(pdf([(50, 700, 12, "Otra")]))
    caso = """const v = await ventana(url + '/resumen'), l = await v.eval('cosasDeOrdenes()');
      return [l.find(x => x.grupo === 'Facturas').detalle, v.dice('pendiente')];"""
    assert abre("completo", caso) == ["03/02/2026 · aprobada", "1 factura sin leer en la carpeta"]
    assert abre("sencillo", caso) == ["03/02/2026 · dada por buena", "Hay una factura que el programa aún no ha leído"]


def test_en_para_decidir_lo_de_una_factura_se_llama_como_en_su_pantalla(b, abre):  # noqa: F811
    """En «Sencillo», el botón decía «Apartar»; en «Gastos y facturas» es «No es una factura», y ahí no hay nada que se llame apartar."""
    from tests.test_pantalla import BUENA

    uno = meter(b, "uno", BUENA | {"numero_factura": ""})
    caso = """const v = await ventana(url + '/decidir#factura:' + uno), b = () => v.uno('#detalle .acciones button'), dice = b().textContent;
      await v.pulsa(b());
      const hecho = v.avisos.at(-1);
      await v.pulsa(v.boton('Deshacer', v.$('aviso')));
      return [dice, hecho.split(':')[0]];"""
    assert abre("completo", caso, uno=uno) == ["Apartar X", "Apartada"]
    assert abre("sencillo", caso, uno=uno) == ["No es una factura X", "Apartada, no era una factura"]


def test_a_quien_trabaja_en_un_despacho_se_le_supone_que_lleva_las_de_otros(dos, tmp_path_factory):  # noqa: F811
    """La pregunta de la primera vez venía contestada «No, solo las mías» y «Nunca»: con «Seguir», quien lleva una cartera acababa en «Paso a paso»."""
    from tests.ventanas import ventanas

    _, donde, _ = dos
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const v = await ventana(donde.luis + '/resumen');
      return v.todos('#pregunta-nivel input').filter(i => i.checked).map(i => [i.name, i.value]);""", donde=donde)
    assert r == [["otros", "si"], ["experiencia", "nunca"]] and niveles.proponer(True, "nunca") == "profesional"


def test_lo_que_quedo_a_favor_no_se_dice_con_un_menos():
    """«Entonces, -135,00 €; ahora, -134,00 €», y justo debajo, en «Corregir lo presentado», «135,00 € a tu favor»."""
    from facturas import rectificar

    def x(modelo, era, es, **mas):
        return {"que": modelo, "modelo": modelo, "t": 4, "periodo": "4T", "de": "", "era": era, "es": es, "pasa": None, "tarde": (), "clase": "rectificativa" if modelo == "303" else "complementaria", "espera": ""} | mas
    dice = lambda *xs: niveles.aviso(rectificar.dichos(list(xs), 2026)[0][1]).split(". Algo")[0]  # noqa: E731
    assert dice(x("303", -135, -134)).endswith("saldría distinto: entonces, 135,00 € a tu favor; ahora, 134,00 € a tu favor")
    assert dice(x("303", -135, 0)).endswith("entonces, 135,00 € a tu favor; ahora, nada que pagar") and dice(x("303", 20, 262.5)).endswith("entonces, 20,00 €; ahora, 262,50 €")
    assert dice(x("130", -75, 151.37)).endswith("entonces, nada que pagar; ahora, 151,37 € a pagar")  # un pago a cuenta en negativo no lo devuelve nadie
    assert dice(x("303", -262, 114), x("130", -10, 5, de="Ana Pérez")).endswith(
        "el 303 (entonces, 262,00 € a tu favor; ahora, 114,00 € a pagar) y el 130 de Ana Pérez (entonces, nada que pagar; ahora, 5,00 € a pagar)")


def test_los_sitios_que_nombra_lo_llano_estan_en_la_pantalla():
    """Cuatro avisos mandaban a «Apunta lo que has cobrado», y esa parte se llama «Lo que has cobrado»."""
    paginas = "".join(f.read_text(encoding="utf-8") for f in WEB.glob("*.*") if f.suffix in (".html", ".js") and f.name != "ayuda.html")
    suyos = {*niveles.PARTES.values(), *niveles.PARTES, *niveles.BOTONES.values(), *(x for _, x in niveles.MENU.values())}
    fuente = "".join(f.read_text(encoding="utf-8") for f in Path(niveles.__file__).parent.glob("*.py") if f.name != "niveles.py")
    for _, llano, _ in niveles.AVISOS:
        for sitio in re.findall(r"[Ee]n «([^»\\]+)»", llano):
            entero = re.search(rf"""['">`]{re.escape(sitio)}(?:[<'"`,]| [(\[]| del IVA \()""", paginas + fuente)  # el rótulo entero: no una frase que empieza así
            assert sitio in suyos or entero, (sitio, llano[:80])


def test_toda_casilla_de_las_paginas_tiene_su_nombre():
    """Los administradores que firman las cuentas y el mensaje para el cliente sonaban solo «edición» en un lector de pantalla. Las que ponen los guiones las mira `scripts/comprobar_niveles.py`."""
    from html.parser import HTMLParser

    class Pagina(HTMLParser):
        def __init__(self):
            super().__init__()
            self.dentro, self.sin, self.con = [], [], set()

        def handle_starttag(self, etiqueta, a):
            a = dict(a)
            if etiqueta == "label":
                self.con.add(a.get("for"))
            if etiqueta in ("input", "select", "textarea") and a.get("type") not in ("hidden", "file") and "label" not in self.dentro and not {"aria-label", "aria-labelledby", "title"} & a.keys():
                self.sin.append(a.get("id") or a.get("name"))
            if etiqueta not in ("input", "img", "br", "meta", "link", "hr", "col"):
                self.dentro.append(etiqueta)

        def handle_endtag(self, etiqueta):
            while etiqueta in self.dentro and self.dentro.pop() != etiqueta:
                pass

    for f in WEB.glob("*.html"):
        p = Pagina()
        p.feed(f.read_text(encoding="utf-8"))
        assert not [x for x in p.sin if x not in p.con], f.name


def test_al_ultimo_paso_se_llega_aunque_quede_algo_que_solo_hay_que_mirar(monkeypatch):
    """«Prepara lo de octubre a diciembre» se quedaba sin su botón mientras hubiera cualquier aviso, y los hay que no se quitan nunca: que el IVA de lo comprado a otro país vaya a su tipo."""
    from datetime import date

    from facturas import para_decidir, pasos

    def ver(gravedad):
        cosas = [{"id": "aviso:1", "tipo": "aviso", "gravedad": gravedad, "titulo": "Un aviso", "enlace": "/trimestre#2026/4", "fecha": ""},
                 {"id": "p", "tipo": "plazo", "gravedad": "ojo", "titulo": "", "fecha": "2027-02-01", "año": 2026, "t": 4, "enlace": "/trimestre#2026/4", "modelos": ["303"], "importes": [("303", 5)]}]
        monkeypatch.setattr(para_decidir, "ver", lambda b, hoy=None: {"negocio": "Bar", "hoy": "2027-01-12", "cosas": cosas, "cargos": []})
        return [(x["titulo"], x["boton"]) for x in pasos.ver(type("B", (), {"cierres": {2026: {}}, "nuevas": lambda s: ()})(), date(2027, 1, 12))["pasos"]]
    assert ver("revisa") == [("Un aviso", "Arreglarlo"), ("Prepara lo de octubre a diciembre de 2026", "Prepararlo")]
    assert ver("antes") == [("Un aviso", "Arreglarlo"), ("Prepara lo de octubre a diciembre de 2026", "")]


def test_lo_llano_no_manda_a_un_apartado_que_ahi_se_llama_de_otra_manera():
    """En los niveles llanos «Quién declara» se llama «Tu nombre para Hacienda»: el aviso y las notas seguían mandando a «Quién declara»."""
    paginas = {f.name: f.read_text(encoding="utf-8") for f in (Path(niveles.__file__).parent / "web").glob("*.html") if f.name != "ayuda.html"}
    apartados = {}
    for html in paginas.values():
        for suyo, dicho in re.findall(r'<(?:h2|h3|summary|button)[^>]*data-llano="([^"]+)"[^>]*>([^<]+)', html):
            apartados.setdefault(re.split(r"[:(]", dicho)[0].strip(), set()).add(suyo)
    assert apartados["Quién declara"] == {"Tu nombre para Hacienda"}
    llanos = [x[1] for x in niveles.AVISOS]
    for html in paginas.values():
        llanos += re.findall(r'data-llano="([^"]+)"', html)
        for atributos, dentro in re.findall(r"<p([^>]*)>(.*?)</p>", html, re.S):  # y lo que se lee igual en todos los niveles
            if "data-llano" not in atributos:
                llanos.append(re.sub(r"<span[^>]*data-llano=.*?</span>", "", dentro, flags=re.S))
    mal = {(c, t[:90]) for t in llanos for c in re.findall("«([^»]+)»", t) if c in apartados and not any(x.startswith(c) for x in apartados[c])}
    assert not mal
