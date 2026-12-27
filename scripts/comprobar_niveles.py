"""Lo que se ve de verdad en cada nivel de uso (`facturas/niveles.py`), en un navegador y con un perfil inventado: qué sale en el menú,
qué queda guardado en «paso a paso», qué se dice en llano, la pregunta de la primera vez, la propuesta de pasar a «Sencillo» y el glosario.
Las pruebas miran el servidor y las marcas de las páginas; esto, la pantalla. También la de venir de otro programa, con los libros del perfil: se dejan en
una carpeta vacía y se traen.

    python3 scripts/comprobar_niveles.py [perfil…]

Sale con 1 y dice qué falla si algo no está como debe. Cada parte (la primera vez, cada nivel, lo de «paso a paso») va con su propio programa
abierto, varias a la vez. Necesita Playwright (como `capturas_perfiles.py`).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
from capturas_perfiles import RAROS, _esperar, libre, montar  # noqa: E402

NIVELES = ("paso", "sencillo", "completo", "profesional")
LLANOS = ("paso", "sencillo")
# en cada pantalla, lo que tiene que verse (o no) según el nivel: (ruta, selector, niveles donde se ve, qué es)
VISIBLE = (
    ("", "#casillas .guia", ("paso",), "la guía de facturas"),
    ("", "#atajos", ("sencillo", "completo", "profesional"), "los atajos de teclado de facturas"),
    ("banco", "#banco .guia", ("paso",), "la guía del banco"),
    ("emitir", "main [data-ver-todo]", ("paso",), "el botón «Más opciones» de emitir"),
    ("emitir", "#recurrentes", ("sencillo", "completo", "profesional"), "las facturas que se repiten"),
    ("trimestre", "#partes.camino", ("paso",), "las partes numeradas del trimestre"),
    ("trimestre", "#resultado .frase", ("paso",), "la frase de cada modelo"),
    ("anual", "#seccion_renta", ("sencillo", "completo", "profesional"), "la estimación de la renta"),
    ("tesoreria", "#tesoreria .guia", ("paso",), "la guía de tesorería"),
    ("contabilidad", "main .guia", LLANOS, "la nota de contabilidad"),
    ("almacen", "main .guia", LLANOS, "la nota del almacén"),
)
# las secciones y las partes que en los llanos se llaman de otra manera: ahí no se las nombra con el otro nombre («Emitir», en su pantalla, es el botón)
OTRO_NOMBRE = re.compile(r"«(?:Datos del año|Ingresos|Año|Trimestre|Facturas|Emitir|Tesorería|Quién declara|Bienes de inversión|Modelo 347|Modelos 190 y 180|Renta)»")
PANTALLAS = ("resumen", "decidir", "", "banco", "emitir", "trimestre", "anual", "tesoreria", "contabilidad", "almacen", "venir")
# a donde llevan los avisos (`facturas/donde.py`): además de lo que tiene este negocio para buscar (`/api/sitios`: partes, apartados y modelos), uno de los datos del año, también el que
# «paso a paso» no enseña vacío
SITIOS = ("trimestre#2026/4/datos-epigrafe", "trimestre#2026/4/datos-prorrata")
A_LA_VISTA = """() => {  // lo señalado se ve, y no lo tapa el índice de «Año», que se queda arriba
  const e = document.querySelector('.señalada'), r = e?.getBoundingClientRect(), tapa = e?.closest('#apuntes') && document.querySelector('#indice')?.getBoundingClientRect().bottom;
  return Boolean(r && r.height && r.top >= (tapa || 0) - 1 && r.top < innerHeight);
}"""

# las casillas y los botones que se ven y no tienen nombre: en un lector de pantalla suenan solo «edición» o «botón»
SIN_NOMBRE = """() => [...new Set([...document.querySelectorAll('main :is(input:not([type="hidden"], [type="file"]), select, textarea, button)')]
  .filter(i => i.offsetParent && !(i.labels?.length || i.getAttribute('aria-label') || i.getAttribute('aria-labelledby') || i.title || i.textContent.trim()))
  .map(i => i.name || i.id || i.dataset.k || i.className || i.tagName))]"""


class Visto:
    """El programa abierto con un perfil y un navegador. `mal`: lo que no está como debe. `libros`: los del perfil, para traerlos."""

    def __init__(self, direccion, nav, libros=()):
        self.u, self.nav, self.mal, self.errores, self.libros = direccion, nav, [], [], list(libros)

    def mira(self, bien, que):
        if not bien:
            self.mal.append(que)

    def pedir(self, ruta, cuerpo=None):
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        with urllib.request.urlopen(urllib.request.Request(self.u + ruta, datos, {"X-Facturas": "1"})) as r:
            return json.loads(r.read())

    def pagina(self, ancho=1366):
        pg = self.nav.new_page(viewport={"width": ancho, "height": 900})
        pg.on("pageerror", lambda e: self.errores.append(str(e)))
        return pg

    def abre(self, pg, ruta=None):
        """Va a esa pantalla (o la vuelve a cargar) y espera a que lleguen sus datos."""
        if ruta is None:
            pg.reload(wait_until="networkidle")
        else:
            pg.goto(f"{self.u}/{ruta}", wait_until="networkidle")
        pg.wait_for_selector("main:not([inert])", state="attached", timeout=20000)


def visible(pg, selector):
    return any(e.is_visible() for e in pg.query_selector_all(selector))


def primera_vez(v):
    """Sin nivel elegido, la pantalla pregunta, propone y no vuelve a preguntar."""
    pg = v.pagina()
    v.abre(pg, "resumen")
    pg.wait_for_selector("#pregunta-nivel[open]", timeout=5000)
    pg.check("#pregunta-nivel [name=experiencia][value=alguna]")
    with pg.expect_navigation(wait_until="networkidle"):
        pg.click("#pregunta-nivel button[type=submit]")
    v.mira(v.pedir("/api/perfil")["nivel"] == "sencillo", "la pregunta de la primera vez no guarda «Sencillo» con «Sí, alguna vez»")
    v.mira(not pg.query_selector("#pregunta-nivel"), "la pregunta de la primera vez vuelve a salir después de contestar")


def un_nivel(v, nivel):
    """El menú, lo que se ve y lo que no, las palabras, y sin errores ni desbordes en el móvil."""
    v.pedir("/api/nivel", {"nivel": nivel})
    fuera, pg = set(v.pedir("/api/perfil")["fuera_de_nivel"]), v.pagina()
    v.abre(pg, "resumen")
    menu = {a.get_attribute("href") for a in pg.query_selector_all("#secciones a") if a.is_visible()}
    v.mira(menu, f"{nivel}: el menú está vacío")
    v.mira(not menu & fuera, f"{nivel}: salen en el menú secciones que el nivel quita: {sorted(menu & fuera)}")
    v.mira(pg.input_value("#secciones .nivel select") == nivel, f"{nivel}: el selector del pie del menú no dice el nivel")
    v.mira(visible(pg, "#paso") == (nivel == "paso"), f"{nivel}: los pasos del inicio {'no salen' if nivel == 'paso' else 'salen'}")
    nombre = pg.inner_text("#secciones a[href='/trimestre']")
    v.mira((nombre == "Impuestos del trimestre") == (nivel in LLANOS), f"{nivel}: el trimestre se llama «{nombre}» en el menú")
    for ruta, selector, donde, que in VISIBLE:
        v.abre(pg, ruta)
        if ruta == "" and not pg.query_selector("#lista li"):
            continue  # el perfil no tiene facturas por mirar: la ficha de una factura no sale en ningún nivel
        if selector == "#seccion_renta" and pg.evaluate("[...document.querySelectorAll('#renta_datos input, #renta_datos select')].some(i => i.value)"):
            continue  # con algo escrito no se guarda en ningún nivel
        v.mira(visible(pg, selector) == (nivel in donde), f"{nivel}: {que} {'no sale y debería' if nivel in donde else 'sale y no debería'}")
    v.abre(pg, "trimestre")
    v.mira(bool(pg.query_selector("#resultado .termino")) == (nivel in LLANOS), f"{nivel}: las palabras del glosario {'no van' if nivel in LLANOS else 'van'} subrayadas")
    for x in PANTALLAS if nivel in LLANOS else ():
        v.abre(pg, x)
        pg.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true; })")
        mal = {m[0] for m in OTRO_NOMBRE.finditer(pg.inner_text("body"))} - ({"«Emitir»"} if x == "emitir" else set())
        v.mira(not mal, f"{nivel}: «{x or 'facturas'}» nombra {', '.join(sorted(mal))}, que en este nivel se llama de otra manera")
    for x in (*SITIOS, *(x["enlace"][1:] for x in v.pedir("/api/sitios")["sitios"] if x["enlace"].startswith(("/trimestre", "/anual")))):
        pg.goto("about:blank")
        v.abre(pg, x)
        try:
            pg.wait_for_function(A_LA_VISTA, timeout=2000)
        except Exception:  # noqa: BLE001 (Playwright dice que se ha acabado el tiempo)
            v.mira(False, f"{nivel}: el enlace a «{x}» no enseña su sitio")
    pg.close()
    movil = v.pagina(390)
    for x in PANTALLAS:
        v.abre(movil, x)
        v.mira(not movil.evaluate("document.documentElement.scrollWidth > innerWidth + 1"), f"{nivel}: «{x or 'facturas'}» se sale de lado en el móvil")
        sin = movil.evaluate(SIN_NOMBRE)
        v.mira(not sin, f"{nivel}: en «{x or 'facturas'}» hay casillas o botones que un lector de pantalla no sabe decir: {', '.join(sin)}")


def paso_a_paso(v):
    """El glosario se abre al tocar, «Más opciones» lo enseña todo y, a la sexta, se propone «Sencillo»."""
    v.pedir("/api/nivel", {"nivel": "paso"})
    pg = v.pagina()
    v.abre(pg, "trimestre")
    pg.evaluate("document.querySelector('#resultado details.cuentas').open = true")
    pg.wait_for_timeout(200)
    abiertos = "[...document.querySelectorAll('#resultado details.renglon')].filter(d => d.open).length"
    antes = pg.evaluate(abiertos)
    pg.click("#resultado .termino")
    v.mira(visible(pg, "#glosa"), "paso: tocar una palabra del glosario no la explica")
    v.mira(pg.evaluate(abiertos) == antes, "paso: tocar una palabra del glosario abre el renglón")
    pg.keyboard.press("Escape")
    v.mira(not pg.query_selector("#glosa"), "paso: Esc no cierra la explicación")
    v.abre(pg, "emitir")
    pg.evaluate("recordar('pide-mas', ''); recordar('no-subir', '')")
    pg.click("main [data-ver-todo]")
    v.mira(visible(pg, "#recurrentes"), "paso: «Más opciones» de emitir no enseña lo guardado")
    v.mira(not pg.query_selector("#subir"), "paso: se propone «Sencillo» a la primera")
    for _ in range(5):
        v.abre(pg)
        pg.click("main [data-ver-todo]")
    v.mira(visible(pg, "#subir"), "paso: a la sexta vez no se propone «Sencillo»")
    pg.click("#subir button:last-child")
    v.abre(pg)
    pg.click("main [data-ver-todo]")
    v.mira(not pg.query_selector("#subir"), "paso: se vuelve a proponer «Sencillo» después de decir que no")
    pg.evaluate("recordar('no-subir', ''); recordar('pide-mas', 9)")
    v.abre(pg)
    pg.click("main [data-ver-todo]")
    with pg.expect_navigation(wait_until="networkidle"):
        pg.click("#subir button:first-of-type")
    v.mira(v.pedir("/api/perfil")["nivel"] == "sencillo", "paso: aceptar la propuesta no pasa a «Sencillo»")


def venir_de_otro(v):
    """Los libros del perfil, en una carpeta vacía: la página dice qué traen y los trae, en el ordenador y, en llano, en el móvil."""
    for nivel, ancho in (("profesional", 1366), ("paso", 390)):
        v.pedir("/api/nivel", {"nivel": nivel})
        pg, aqui = v.pagina(ancho), f"venir de otro programa ({nivel})"
        v.abre(pg, "venir")
        pg.set_input_files("#archivo", v.libros)
        pg.wait_for_selector("#por-trimestres table", timeout=60000)
        pg.wait_for_selector("#elegir:enabled", timeout=60000)
        v.mira(len(pg.query_selector_all("#dejados li")) == len(v.libros), f"{aqui}: no salen los {len(v.libros)} libros que se han dejado")
        v.mira(pg.is_enabled("#traer"), f"{aqui}: no deja traer sus propios libros: {pg.inner_text('#avisos-venir')}")
        if nivel == "paso":
            pg.click("#traer")
            pg.wait_for_selector("#traido:not([hidden])", timeout=60000)
            v.mira(pg.query_selector("#contado li"), f"{aqui}: no dice qué ha traído")
            v.mira(not (mal := {m[0] for m in OTRO_NOMBRE.finditer(pg.inner_text("body"))}), f"{aqui}: nombra {', '.join(sorted(mal))}, que en este nivel se llama de otra manera")
        v.mira(not (raros := pg.evaluate(RAROS)), f"{aqui}: no es para una persona {raros[:3]}")
        v.mira(not pg.evaluate("document.documentElement.scrollWidth > innerWidth + 1"), f"{aqui}: se sale de lado")
        pg.close()


def libros_de(carpeta, maquina):
    """Los libros registro del año de ese negocio, como los daría su programa."""
    codigo = ("import sys; from facturas.bandeja import Bandeja; from facturas.cuentas import ficheros\n"
              "print(*[f for f in ficheros(Bandeja(sys.argv[1]), 2026, 4)[1] if f.suffix == '.xlsx' and f.name.startswith('2026')], sep='\\n')")
    r = subprocess.run([str(RAIZ / ".venv/bin/python"), "-c", codigo, str(carpeta)], cwd=RAIZ, env=os.environ | maquina, check=True, capture_output=True, text=True)
    return r.stdout.splitlines()


PARTES = {"primera vez": primera_vez, "paso a paso": paso_a_paso, "venir": venir_de_otro} | {n: lambda v, n=n: un_nivel(v, n) for n in NIVELES}


def una(perfil, parte):
    """Lo que está mal en esa parte, con el programa recién abierto."""
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        # quien fabrica el programa, inventado, como en los demás guiones: sin él no se monta un negocio que emite, y nunca va el de este ordenador
        (Path(d) / "productor.json").write_text(json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"}))
        maquina = {"FACTURAS_MAQUINA": str(Path(d) / "maquina"), "FACTURAS_DESPACHO": str(Path(d) / "despacho.json"), "FACTURAS_PRODUCTOR": str(Path(d) / "productor.json")}
        carpeta, puerto = Path(d) / perfil, libre()
        montar(perfil, carpeta, maquina)
        libros = libros_de(carpeta, maquina) if parte == "venir" else ()
        if libros:
            carpeta = Path(d) / "vacia"
            carpeta.mkdir()
        servidor = subprocess.Popen([str(RAIZ / ".venv/bin/python"), "-m", "facturas", "revisar", str(carpeta), "--no-abrir", "--puerto", str(puerto)], cwd=RAIZ,
                                    env=os.environ | maquina, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            _esperar(puerto)
            v = Visto(f"http://127.0.0.1:{puerto}", p.chromium.launch(), libros)
            PARTES[parte](v)
            v.nav.close()
        finally:
            servidor.terminate()
            servidor.wait()
    return v.mal + [f"{parte}: error de JavaScript: {e}" for e in dict.fromkeys(v.errores)]


def main(*perfiles):
    todo = [(perfil, parte) for perfil in perfiles or ("bar",) for parte in PARTES]
    with ProcessPoolExecutor(6) as p:
        hechas = list(p.map(una, *zip(*todo)))
    for perfil in dict.fromkeys(x for x, _ in todo):
        mal = [x for (suyo, _), xs in zip(todo, hechas) if suyo == perfil for x in xs]
        print(f"Niveles ({perfil}): " + ("\n  ".join(["", *mal]) if mal else "todo como debe en los cuatro, en ordenador y móvil."))
    return 1 if any(hechas) else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
