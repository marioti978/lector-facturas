"""La ayuda se ve desde la puerta y desde la pantalla de cada cliente, con todas sus capturas."""
import ast
import html
import http.client
import re
import threading
from pathlib import Path

from facturas.bandeja import Bandeja
from facturas.lanzador import Lanzador
from facturas.lanzador import servidor as puerta
from facturas.pantalla import servidor

WEB = Path(__file__).resolve().parent.parent / "facturas" / "web"


def _pedir(s, ruta):
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("GET", ruta)
        r = c.getresponse()
        return r.status, r.getheader("Content-Type"), r.read()
    finally:
        s.shutdown()
        s.server_close()


def test_capturas_de_la_ayuda():
    html = (WEB / "ayuda.html").read_text()
    usadas = set(re.findall(r'src="/ayuda/([^"]+)"', html))
    hay = {f.name for f in (WEB / "ayuda").glob("*.jpg")}
    assert usadas and usadas == hay  # ni capturas que falten ni capturas sobrantes
    for seccion in re.findall(r'href="#([^"]+)"', html):
        assert f'id="{seccion}"' in html, seccion
    # también se abre desde la puerta, que no tiene las pantallas de un negocio: un enlace a «Emitir» daba ahí «no existe»
    assert {x for x in re.findall(r'href="(/[^"]*)"', html)} == {"/", "/icono.svg", "/estilo.css"}
    for otra in [*WEB.glob("*.js"), *WEB.glob("*.html"), *WEB.parent.glob("*.py")]:  # y los enlaces a un apartado desde las pantallas
        for seccion in re.findall(r"/ayuda#([\w-]+)", otra.read_text(encoding="utf-8")):
            assert f'id="{seccion}"' in html, (otra.name, seccion)


def _medidas(f):
    """(ancho, alto) de un JPEG, de su propia cabecera."""
    b, i = f.read_bytes(), 2
    while b[i + 1] not in (0xC0, 0xC1, 0xC2):
        i += 2 + int.from_bytes(b[i + 2 : i + 4], "big")
    return int.from_bytes(b[i + 7 : i + 9], "big"), int.from_bytes(b[i + 5 : i + 7], "big")


def test_las_capturas_tienen_su_sitio_antes_de_cargarse():
    """Se cargan al acercarse a ellas: sin saber cuánto ocupan, al cargarse bajaba lo demás, y «Cómo» (actualizar el programa) y los datos estropeados dejaban el apartado fuera de la vista."""
    fotos = re.findall(r'<img src="/ayuda/([^"]+)"[^>]*? width="(\d+)" height="(\d+)"', (WEB / "ayuda.html").read_text(encoding="utf-8"))
    assert {f for f, _, _ in fotos} == {f.name for f in (WEB / "ayuda").glob("*.jpg")}
    for f, ancho, alto in fotos:
        w, h = _medidas(WEB / "ayuda" / f)
        assert abs(w / h - int(ancho) / int(alto)) < 0.01, (f, w, h)
    guion = (WEB.parent.parent / "scripts" / "capturas_ayuda.py").read_text(encoding="utf-8")
    w, h = map(int, re.search(r'viewport=\{"width": (\d+), "height": (\d+)\}', guion).groups())
    assert abs(w / h - int(fotos[0][1]) / int(fotos[0][2])) < 0.01


def test_el_guion_de_las_capturas_pulsa_lo_que_hay():
    """Pulsaba «el botón» de un cliente; desde que cada uno tiene también «Verlo» no acababa, y como lo primero que hacía era borrar las capturas, la ayuda se quedaba sin la mitad."""
    guion = (WEB.parent.parent / "scripts" / "capturas_ayuda.py").read_text(encoding="utf-8")
    paginas = "".join(f.read_text(encoding="utf-8") for f in [*WEB.glob("*.html"), *WEB.glob("*.js")])
    sitios = re.findall(r'(?:locator|select_option)\("([^"]+)"', guion)
    assert "#clientes li[data-clave='bar'] button.abrir" in sitios
    for nombre in {n for s in sitios for n in re.findall(r"[#.]([a-z][\w-]*)", s)}:
        assert re.search(rf"""["' ]{nombre}["' ]""", paginas), nombre
    assert guion.index("unlink()") > guion.index("nav.close()")  # las que ya no se usan, al final


# lo que la ayuda pone entre comillas y no es de este programa: de la web de Hacienda, de Contasimple, de Firefox y de Windows, y los ejemplos
DE_FUERA = {
    "Consulta de declaraciones presentadas", "Continuar con la presentación del modelo 303", "Presentador Empresa", "Presentación (con fichero)", "Leer declaración", "Todas las gestiones",
    "Presentación del modelo 369 por fichero", "Importar DR", "Validar declaración", "Realizar pago (NRC)", "Tramitar deuda", "Firmar y enviar", "Conforme",
    "Exportación de libros de registro", "Incluir el detalle de las facturas", "Incluir el detalle de los pagos/cobros",
    "formato antiguo", "Ver certificados", "Sus certificados", "Hacer copia", "Administrar certificados de usuario", "Todas las tareas", "Copiar como ruta de acceso",
    "Cuota de autónomos", "Nº factura", "Base 10 %", "Base 21 %", "IVA 21 %", "1.100", "1.100,00", "Parece que lleva 3 facturas y solo se ha leído una: sepáralas", "escáner (1 de 8).pdf", "¿Es el cobro de…?", "Volver a leer las que no se pudieron leer"}


def test_lo_que_nombra_la_ayuda_esta_en_el_programa():
    """Un botón que cambia de nombre deja a la ayuda mandando a uno que no está. Todo lo que pone entre comillas sale tal cual en una página, en su guion o en algo que dice el programa."""
    def limpio(x):
        return " ".join(html.unescape(re.sub(r"</?(?:b|kbd|i|em|strong|abbr|span|small|a|code)\b[^>]*>", "", x)).split())

    dichos = [limpio(f.read_text(encoding="utf-8")) for f in WEB.glob("*.html") if f.name != "ayuda.html"]
    dichos += [limpio(re.sub(r"(^|\s)//[^\n]*", " ", f.read_text(encoding="utf-8"))) for f in WEB.glob("*.js")]
    for f in WEB.parent.glob("*.py"):
        if f.name == "version.py":  # lo que cambió en cada versión se dice con los nombres de entonces
            continue
        arbol = ast.parse(f.read_text(encoding="utf-8"))
        sueltas = {id(n.value) for n in ast.walk(arbol) if isinstance(n, ast.Expr)}  # lo que se cuenta de cada función no lo ve nadie
        dichos += [" ".join(n.value.split()) for n in ast.walk(arbol) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in sueltas]
    todo = "\n".join(dichos)
    nombra = {re.sub(r"<[^>]+>", "", n).strip() for n in re.findall("«([^«»]+)»", " ".join(html.unescape((WEB / "ayuda.html").read_text(encoding="utf-8")).split()))}
    assert len(nombra) > 200
    assert not sorted(n for n in nombra - DE_FUERA if (x := n.strip(" .…")) not in todo and x[0].lower() + x[1:] not in todo)


def test_como_se_presenta_cada_modelo():
    """«Cómo se presenta en la web de Hacienda» llevaba a un apartado que no lo explicaba, y en toda la ayuda no se decía. Van todos los modelos que prepara el programa, con la casilla en la
    que tiene que salir lo mismo que aquí, y solo se sale a la web de Hacienda."""
    from facturas.libros import RESULTADO

    html = (WEB / "ayuda.html").read_text(encoding="utf-8")
    suyo = html.split('<h3 id="presentar-en-hacienda">')[1].split("<h3")[0]
    enlaces = dict(re.findall(r'<a href="(https:[^"]+)" target="_blank" rel="noopener">(\d{3})</a>', suyo))
    assert set(enlaces.values()) == set(RESULTADO) and all(x.startswith("https://sede.agenciatributaria.gob.es/Sede/") for x in re.findall(r'href="(http[^"]+)"', html))
    casillas = dict(re.findall(r"en el (\d{3})(?: es)? la(?: casilla)? (\d\d)", " ".join(suyo.split()).replace(",", "").replace("; en el", " en el")))
    assert casillas == {m: c for m, c in RESULTADO.items() if m not in ("349", "369", "390")}  # en esos no se compara una casilla
    for dice in ("Cl@ve", "certificado digital", "«Importar»", "Domiciliación", "NRC", "Firmar y enviar", "justificante", "«Ya lo he presentado»"):
        assert dice in suyo, dice
    for guion in ("trimestre.js", "comun.js"):  # el enlace de la pantalla y el de los pasos de lo ya preparado
        assert "'/ayuda#presentar-en-hacienda'" in (WEB / guion).read_text(encoding="utf-8")


def test_la_ayuda_no_se_pinta_como_una_pantalla():
    """El apartado de emitir se llamaba como la pantalla («emitir») y salía con sus dos columnas: el texto, en una tira estrecha a la derecha."""
    html, css = (WEB / "ayuda.html").read_text(encoding="utf-8"), (WEB / "estilo.css").read_text(encoding="utf-8")
    con_estilo = {i for i in re.findall(r'\bid="([^"]+)"', html) if re.search(rf"#{re.escape(i)}(?![\w-])", css)}
    assert con_estilo <= {"manual", "glosario"}  # los suyos


def test_se_sirve(tmp_path):
    b = Bandeja(tmp_path / "bar")
    codigo, tipo, cuerpo = _pedir(servidor(b, 0), "/ayuda")
    assert (codigo, tipo) == (200, "text/html; charset=utf-8") and b'<a href="/resumen">Volver al programa</a>' in cuerpo  # la portada de un cliente es «Inicio»; «/», «Facturas»
    codigo, _, cuerpo = _pedir(puerta(Lanzador(tmp_path / "d.json"), 0), "/ayuda")
    assert codigo == 200 and b'<a href="/">Volver al programa</a>' in cuerpo
    codigo, tipo, cuerpo = _pedir(servidor(b, 0), "/ayuda/emitir.jpg")
    assert (codigo, tipo) == (200, "image/jpeg") and cuerpo.startswith(b"\xff\xd8")
    assert _pedir(puerta(Lanzador(tmp_path / "d.json"), 0), "/ayuda/../pantalla.py")[0] == 404
