"""Las pantallas de negocios inventados al azar (`medicion/azar/mundo.py`), en un navegador:

    python3 scripts/azar_pantallas.py mirar DESDE HASTA     todas, en ordenador y móvil, en «profesional» y «paso a paso»
    python3 scripts/azar_pantallas.py tocar DESDE HASTA     clics y teclas al azar en todas, también antes de que lleguen los datos

Dice los errores de JavaScript, lo que el programa no sabe contestar, los textos que no son para una persona, lo que se sale de lado y, después de tocar,
la pantalla que ya no se abre. La misma semilla toca siempre lo mismo. `--procesos N`, `--nivel paso`, y con `tocar`, `--pasos 40` en cada pantalla.

Usa Playwright (`python3` del sistema, como `capturas_perfiles.py`). Todo inventado; no sale nada del ordenador ni se lee ninguna factura con un modelo."""

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from capturas_perfiles import PANTALLAS, RAIZ, RAROS, _esperar, libre

PYTHON = str(RAIZ / ".venv" / "bin" / "python")
TEXTOS = ["12", "1.234,56", "0", "-5", "abc", "10/05/2026", "2026-05-10", "B00000018", "00000012N", "Bar de Fábula", "21", "10", "", "=1+1", "<b>x</b>", "50%", "9" * 30, "€", "2026-02-30",
          "10/05/2026: 500; 01/07/2026", "si", "ES9121000418450200051332", "  ", "1e5", "'", '"', "ñandú 😀"]
SUYOS = ("2026-05-10", "2026-02-30")  # lo que ha escrito el propio azar no es un texto raro del programa
DE_FECHA = {"date": ("2026-05-10", "2027-01-02", "0026-01-01"), "month": ("2026-05",), "number": ("7",), "color": ("#aa0000",)}
NO_SE_TOCA = ("Descargar", "Leer", "Desde el móvil", "Cerrar el acceso", "Enseñar el código")
# lo que se ve y se puede tocar, con un número para volver a encontrarlo
TOCABLE = """() => {
  const sale = [];
  for (const e of document.querySelectorAll('[data-azar]')) e.removeAttribute('data-azar');
  for (const e of document.querySelectorAll('button, summary, a[href^="#"], input, select, textarea, [onclick], th, .tocable')) {
    if (!e.offsetParent || e.disabled || e.type === 'file' || getComputedStyle(e).visibility === 'hidden') continue;
    e.setAttribute('data-azar', sale.length);
    sale.push([e.tagName, e.type || '', (e.textContent || e.title || e.getAttribute('aria-label') || e.id || '').trim().slice(0, 50),
      e.id || e.dataset.campo || e.placeholder || e.getAttribute('aria-label') || '']);
  }
  return sale;
}"""


@contextmanager
def abierto(d, maquina, nivel):
    """El programa abierto con el negocio de `d`; da su dirección y al acabar lo cierra."""
    (d / "nivel.json").write_text(json.dumps({"nivel": nivel}))
    puerto = libre()
    programa = subprocess.Popen([PYTHON, "-m", "facturas", "revisar", str(d / "carpeta"), "--no-abrir", "--puerto", str(puerto)], cwd=RAIZ, env=os.environ | maquina, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _esperar(puerto)
        yield f"http://127.0.0.1:{puerto}/"
    finally:
        programa.terminate()
        programa.wait()


def mirar(navegador, d, maquina, x):
    for nivel in (x.nivel,) if x.nivel else ("profesional", "paso"):
        with abierto(d, maquina, nivel) as aqui:
            for ancho in (1366, 390):
                pagina, errores = navegador.new_page(viewport={"width": ancho, "height": 900}), []
                pagina.on("pageerror", lambda e, errores=errores: errores.append(f"JavaScript: {e}"))
                pagina.on("response", lambda r, errores=errores: errores.append(f"{r.status} {r.url.split('/', 3)[3]}") if r.status >= 400 and "favicon" not in r.url else None)
                for p in PANTALLAS + (("trimestre#2026/1", "trimestre#2026/3", "anual#2026/86") if ancho == 1366 else ()):
                    errores.clear()
                    pagina.goto("about:blank")
                    pagina.goto(aqui + p, wait_until="networkidle")
                    pagina.wait_for_timeout(120)
                    malos = [*dict.fromkeys(errores), *(f"texto raro «{t}»" for t in pagina.evaluate(RAROS)[:5])]
                    if pagina.evaluate("document.documentElement.scrollWidth > innerWidth + 1"):
                        malos.append("se sale de lado")
                    yield from (f"{p or 'facturas'} [{nivel}, {ancho} px] {m}" for m in malos)
                pagina.close()


def un_toque(pagina, r, ultimos):
    """Toca, elige o escribe una cosa cualquiera de la página y la apunta en `ultimos`. False si no hay nada que tocar."""
    hay = [(n, *e) for n, e in enumerate(pagina.evaluate(TOCABLE)) if not e[2].startswith(NO_SE_TOCA)]
    if not hay:
        return False
    n, que, tipo, texto, nombre = r.choice(hay)
    e = pagina.locator(f'[data-azar="{n}"]')
    if que == "SELECT":
        if valores := e.evaluate("e => [...e.options].map(o => o.value)"):
            ultimos.append(f"elige «{(v := r.choice(valores))}» en {nombre or texto[:15]}")
            e.select_option(v)
    elif que in ("INPUT", "TEXTAREA") and tipo not in ("checkbox", "radio", "button", "submit"):
        ultimos.append(f"escribe «{(t := r.choice(DE_FECHA.get(tipo, TEXTOS)))[:20]}» en {nombre}")
        e.fill(t)
        e.press(r.choice(("Tab", "Enter", "Tab")))
    else:
        ultimos.append(f"pulsa «{texto[:40]}»")
        e.click()
    return True


def tocar(navegador, d, maquina, x):
    from playwright.sync_api import Error

    r = random.Random(x.semilla)
    nivel = x.nivel or r.choice(("profesional", "paso", "sencillo", "completo"))
    with abierto(d, maquina, nivel) as aqui:
        pagina, errores = navegador.new_page(viewport={"width": 1366, "height": 900}), []
        pagina.set_default_timeout(1500)
        pagina.set_default_navigation_timeout(15000)
        for ruta in ("**/api/leer", "**/api/movil", "**/api/entregar"):  # ni leer con un modelo, ni abrirse a la red, ni escribir fuera de la carpeta
            pagina.route(ruta, lambda ida: ida.abort() if ida.request.method == "POST" else ida.continue_())
        pagina.on("pageerror", lambda e: errores.append(f"JavaScript: {e}"))
        pagina.on("response", lambda z: errores.append(f"{z.status} {z.request.method} {z.url.split('/', 3)[3]}") if z.status >= 500 or z.status in (400, 403, 404) and "/api/" in z.url and "/api/paginas" not in z.url else None)
        pagina.on("dialog", lambda z: z.accept() if z.type == "beforeunload" else z.accept(r.choice(TEXTOS)) if r.random() < .8 else z.dismiss())

        def ir(adonde, hasta="networkidle"):
            for vez in range(5):  # si se estaba yendo a otra página, se espera y se repite
                try:
                    return pagina.goto(adonde, wait_until=hasta)
                except Error:
                    if vez == 4:
                        raise
                    pagina.wait_for_timeout(500)

        for p in PANTALLAS:
            ultimos, sin_esperar = [], r.random() < .6
            if sin_esperar:  # los datos tardan, y se empieza a tocar antes
                ultimos.append("sin esperar a los datos")
                pagina.route("**/api/**", lambda ida: (time.sleep(.4 if ida.request.method == "GET" else 0), ida.continue_()))
            ir(aqui + p, "domcontentloaded" if sin_esperar else "networkidle")
            for _ in range(x.pasos):
                try:
                    if not un_toque(pagina, r, ultimos):
                        break
                    x.tocado += 1
                    pagina.wait_for_timeout(r.choice((10, 60, 200)))
                except Error:  # lo que se iba a tocar ya no está, o lo tapa otra cosa
                    pass
                yield from (f"{p or 'facturas'} [{nivel}] {e} · tras {'; '.join(ultimos[-3:])}" for e in dict.fromkeys(errores))
                errores.clear()
                if not pagina.url.startswith(aqui):
                    break
                if pagina.url.partition("#")[0] != aqui + p:
                    ir(aqui + p)
            if sin_esperar:
                pagina.unroute("**/api/**")
            try:
                pagina.wait_for_load_state("networkidle", timeout=8000)
                raros = pagina.evaluate(RAROS)
            except Error:
                raros = []
            yield from (f"{p or 'facturas'} [{nivel}] texto raro «{t}» · tras {'; '.join(ultimos[-3:])}" for t in raros[:3] if not any(s in t for s in SUYOS))
        for p in PANTALLAS:
            ir("about:blank", "load")
            errores.clear()
            ir(aqui + p)
            yield from (f"{p or 'facturas'} [{nivel}] al volver: {e}" for e in dict.fromkeys(errores))
    if (f := d / "fallos.jsonl").exists():
        yield from (f"fallo apuntado: {x[:600]}" for x in f.read_text().splitlines()[:5])


def uno(x):
    """(semilla, qué negocio es, lo que se ha visto mal, cuántas cosas ha tocado) de una semilla."""
    from playwright.sync_api import sync_playwright

    x.tocado = 0
    with tempfile.TemporaryDirectory(prefix="azar-") as d, sync_playwright() as p:
        d = Path(d)
        (d / "productor.json").write_text(json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"}))
        maquina = {"FACTURAS_MAQUINA": str(d), "FACTURAS_PRODUCTOR": str(d / "productor.json"), "FACTURAS_DESPACHO": str(d / "despacho.json")}
        hecho = subprocess.run([PYTHON, "-m", "medicion.azar", "montar", str(x.semilla), str(d / "carpeta")], env=os.environ | maquina, cwd=RAIZ, capture_output=True, text=True)
        if hecho.returncode:
            return x.semilla, "?", [f"no se monta: {hecho.stderr[-600:]}"], 0
        navegador = p.chromium.launch()
        try:
            malos = list({"mirar": mirar, "tocar": tocar}[x.que](navegador, d, maquina, x))
        finally:
            navegador.close()
    return x.semilla, hecho.stdout.split()[0], malos, x.tocado


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("que", choices=("mirar", "tocar")), a.add_argument("desde", type=int), a.add_argument("hasta", type=int)
    a.add_argument("--procesos", type=int, default=4), a.add_argument("--nivel"), a.add_argument("--pasos", type=int, default=40)
    x, t, por, tocado = a.parse_args(), time.time(), defaultdict(list), 0
    with ProcessPoolExecutor(x.procesos) as pool:
        for semilla, clase, malos, cosas in pool.map(uno, [argparse.Namespace(**vars(x), semilla=s) for s in range(x.desde, x.hasta)]):
            tocado += cosas
            for m in malos:
                por[m].append(f"{semilla} {clase}")
    for m, quien in sorted(por.items(), key=lambda y: -len(y[1])):
        print(f"{len(quien):3d} × {m}   [{', '.join(quien[:3])}]")
    print(f"{x.hasta - x.desde} negocios en {time.time() - t:.0f} s{f', {tocado} cosas tocadas' if x.que == 'tocar' else ''}: {'nada raro' if not por else f'{len(por)} cosas que mirar'}")
    return 1 if por else 0


if __name__ == "__main__":
    sys.exit(main())
