"""Monta los perfiles de prueba (tests/casos/) y saca capturas de cada pantalla en ordenador (1366 px, también de noche y con el contraste alto de Windows) y móvil (390 px),
con cuatro comprobaciones que no dependen de mirar: errores de JavaScript en la consola, páginas que en el móvil se salen de lado, letra
que no contrasta con su fondo y textos que no son para una persona (una fecha AAAA-MM-DD, «NaN», «undefined»…). Varios perfiles a la vez.

    python3 scripts/capturas_perfiles.py CARPETA [--nivel paso|sencillo|completo|profesional] [perfil…]

Con `--nivel`, todo con ese nivel de uso (`facturas/niveles.py`) y su nombre en cada captura; sin él, como sale sin elegir ninguno.

Usa Playwright (`python3` del sistema, sin -I: está instalado para el usuario). Todo inventado; nada sale del ordenador."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# todos menos el despacho, que son otros tres con sus clientes dentro: su carpeta no es la de un negocio
PERFILES = tuple(sorted({f.parent.name for f in (RAIZ / "tests" / "casos").glob("*/perfil.py")} - {"despacho"}))
A_LA_VEZ = 5
PANTALLAS = (
    "resumen",
    "decidir",
    "",
    "banco",
    "emitir",
    "trimestre",
    "anual",
    "tesoreria",
    "contabilidad",
    "almacen",
    "propuestas",
    "sii",
    "spfe",
    "portal",
    "venir",
)
MOVIL = ("resumen", "decidir", "", "banco", "emitir", "trimestre", "anual", "tesoreria", "venir")
# Textos visibles cuya letra no llega a 4,5:1 contra su fondo (WCAG AA; 3:1 si es grande). El fondo es el primero no transparente hacia
# arriba; las imágenes de las facturas no cuentan.
CONTRASTE = """() => {
  const rgb = c => (c.match(/[\\d.]+/g) || []).map(Number);
  const luz = ([r, g, b]) => [r, g, b].map(v => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const fondo = e => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length > 3 ? c[3] > 0.5 : c.length) return c; } return [255, 255, 255]; };
  const malos = [];
  for (const e of document.querySelectorAll('body *')) {
    if (!e.offsetParent && getComputedStyle(e).position !== 'fixed') continue;
    const propio = [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!propio || ['SCRIPT', 'STYLE', 'OPTION'].includes(e.tagName)) continue;
    const st = getComputedStyle(e), a = luz(rgb(st.color)), b = luz(fondo(e));
    const r = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), grande = parseFloat(st.fontSize) >= 24 || (parseFloat(st.fontSize) >= 18.6 && st.fontWeight >= 700);
    if (r < (grande ? 3 : 4.5)) malos.push(e.textContent.trim().slice(0, 40) + ' ' + r.toFixed(1));
  }
  return [...new Set(malos)];
}"""


# Lo que se lee en la pantalla (también en las casillas) y no debería: una fecha como la guarda el programa, un valor sin escribir o un
# importe a la inglesa («1,234.50», «12.50 €») o con la cola de decimales del ordenador. La fecha que lleva el nombre de un fichero («… entrega 2026-12-23.zip») sí vale
RAROS = r"""() => {
  const raro = /\b20\d\d-[01]\d-[0-3]\d\b(?!( \(\d+\))?\.\w)|\bNaN\b|\bundefined\b|\[object |\bnull\b|\bNone\b|\d\.\d\d? €|\d,\d{3}\.\d|\d\.\d{5,}/, hay = [];
  for (const e of document.querySelectorAll('body *')) {
    if ((!e.offsetParent && getComputedStyle(e).position !== 'fixed') || ['SCRIPT', 'STYLE'].includes(e.tagName)) continue;
    const suyo = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent);
    if (['INPUT', 'TEXTAREA'].includes(e.tagName) && e.type !== 'date') suyo.push(e.value, e.placeholder);
    suyo.push(e.title, e.getAttribute('aria-label') || '');
    for (const t of suyo) if (raro.test(t)) hay.push(t.trim().slice(0, 80));
  }
  return [...new Set(hay)];
}"""


def libre():
    """Un puerto que nadie usa: con uno fijo, dos a la vez miraban la pantalla del mismo programa sin enterarse."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def montar(nombre, carpeta, maquina):
    codigo = (
        f"import sys; sys.path[:0] = [{str(RAIZ)!r}, {str(RAIZ / 'tests' / 'casos')!r}]\n"
        f"from medicion.casos import _modulo\n_modulo({nombre!r}).crear({str(carpeta)!r})"
    )
    subprocess.run(
        [str(RAIZ / ".venv" / "bin" / "python"), "-c", codigo],
        check=True,
        env=os.environ | maquina,
        cwd=RAIZ,
    )


def _esperar(puerto):
    for _ in range(200):
        with socket.socket() as c:
            if c.connect_ex(("127.0.0.1", puerto)) == 0:
                return
        time.sleep(0.1)
    raise RuntimeError(f"el programa no ha abierto en el puerto {puerto}")


def uno(nombre, salida, nivel):
    """Un perfil: sus capturas y lo que se ve mal."""
    from playwright.sync_api import sync_playwright

    problemas = []
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / "productor.json").write_text(json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"}))
        # el nivel es de la persona: va en lo del ordenador (sin él, la pantalla lo preguntaría)
        (Path(d) / "nivel.json").write_text(json.dumps({"nivel": nivel or "profesional"}))
        maquina = {"FACTURAS_MAQUINA": d, "FACTURAS_PRODUCTOR": str(Path(d) / "productor.json")}
        carpeta, puerto = Path(d) / nombre, libre()
        montar(nombre, carpeta, maquina)
        navegador = p.chromium.launch()
        servidor = subprocess.Popen([str(RAIZ / ".venv" / "bin" / "python"), "-m", "facturas", "revisar", str(carpeta), "--no-abrir", "--puerto", str(puerto)],
                                    cwd=RAIZ, env=os.environ | maquina, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            _esperar(puerto)
            for ancho, tipo, pantallas in ((1366, "pc", PANTALLAS), (390, "movil", MOVIL), (1366, "oscuro", PANTALLAS), (1366, "contraste", PANTALLAS)):
                pagina = navegador.new_page(viewport={"width": ancho, "height": 900}, color_scheme="dark" if tipo in ("oscuro", "contraste") else "light",
                                            forced_colors="active" if tipo == "contraste" else "none")  # el contraste alto de Windows
                errores = []
                pagina.on("pageerror", lambda e, errores=errores: errores.append(str(e)))
                for x in pantallas:
                    pagina.goto(f"http://127.0.0.1:{puerto}/{x}", wait_until="networkidle")
                    pagina.wait_for_timeout(300)
                    pagina.screenshot(path=salida / f"{nombre}{'-' + nivel if nivel else ''}-{tipo}-{x or 'facturas'}.png")
                    donde = f"{nombre} {x or 'facturas'}"
                    problemas += [f"{donde} ({tipo}): se lee mal «{t}»" for t in pagina.evaluate(CONTRASTE)[:3]]
                    if tipo == "pc":
                        problemas += [f"{donde}: no es para una persona «{t}»" for t in pagina.evaluate(RAROS)[:5]]
                    if tipo == "movil" and pagina.evaluate("document.documentElement.scrollWidth > innerWidth + 1"):
                        problemas.append(f"{donde}: en el móvil se sale de lado")
                problemas += [f"{nombre} ({tipo}): error de JavaScript: {e}" for e in dict.fromkeys(errores)]
                pagina.close()
        finally:
            servidor.terminate()
            servidor.wait()
        navegador.close()
    return problemas


def main(salida, perfiles=PERFILES, nivel=""):
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(min(A_LA_VEZ, len(perfiles))) as a_la_vez:
        hechos = [(n, a_la_vez.submit(uno, n, salida, nivel)) for n in perfiles]
        problemas = [x for _, f in hechos for x in f.result()]
    print(f"{len(perfiles)} perfiles en {salida}")
    print("\n".join(problemas) or "Ni errores de JavaScript, ni páginas que se salgan en el móvil, ni letra que no se lea, ni textos raros.")
    return 1 if problemas else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    resto, nivel = sys.argv[2:], ""
    if "--nivel" in resto:
        i = resto.index("--nivel")
        nivel = resto[i + 1]
        if nivel not in ("paso", "sencillo", "completo", "profesional"):
            sys.exit(__doc__)
        del resto[i:i + 2]
    sys.exit(main(sys.argv[1], resto or PERFILES, nivel))
