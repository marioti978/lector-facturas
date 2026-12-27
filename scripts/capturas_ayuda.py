"""Las capturas de la ayuda del programa (`facturas/web/ayuda.html`), con datos inventados: el despacho de los casos de prueba (perfil 8,
tres clientes) y la carpeta de ejemplo. Se rehacen con cada versión que cambie las pantallas.

    python3 scripts/capturas_ayuda.py

Usa Playwright (`python3` del sistema, como `capturas_perfiles.py`). Escribe en `facturas/web/ayuda/`. Nada sale del ordenador."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "facturas" / "web" / "ayuda"
PY = str(RAIZ / ".venv" / "bin" / "python")


def _servir(args, entorno):
    return subprocess.Popen(
        [PY, "-m", "facturas", *args, "--no-abrir"],
        cwd=RAIZ,
        env=entorno,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _esperar(puerto, segundos=60):
    """Hasta que ese programa contesta: con el ordenador ocupado tarda más de tres segundos en abrir."""
    for _ in range(segundos * 10):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", puerto)) == 0:
                return
        time.sleep(0.1)
    sys.exit(f"No contesta nada en el puerto {puerto}.")


def main():
    from playwright.sync_api import sync_playwright

    SALIDA.mkdir(exist_ok=True)
    viejas = {f.name for f in SALIDA.glob("*.jpg")}
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        d = Path(d)
        (d / "productor.json").write_text(
            json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"})
        )
        (d / "casa").mkdir()
        entorno = os.environ | {
            "HOME": str(d / "casa"),  # la puerta propone una carpeta dentro de ella: la de quien hace las capturas no sale en la ayuda
            "FACTURAS_MAQUINA": str(d / "maquina"),
            "FACTURAS_PRODUCTOR": str(d / "productor.json"),
        }
        codigo = (
            f"import sys; sys.path[:0] = [{str(RAIZ)!r}, {str(RAIZ / 'tests' / 'casos')!r}]\n"
            f"from medicion.casos import _modulo\n_modulo('despacho').crear({str(d / 'clientes')!r})"
        )
        subprocess.run([PY, "-c", codigo], check=True, cwd=RAIZ, env=entorno)
        subprocess.run(
            [PY, "-m", "facturas", "ejemplo", str(d / "ejemplo")],
            check=True,
            cwd=RAIZ,
            env=entorno,
            capture_output=True,
        )
        despacho = str(d / "clientes" / "despacho" / "despacho.json")
        # con el nivel ya elegido (en el ordenador y en cada usuario del despacho): si no, la pantalla lo pregunta la primera vez
        subprocess.run(
            [PY, "-c", "import sys\nfrom facturas import niveles\nfrom facturas.despacho import Despacho\nniveles.guardar('profesional')\n"
             "for u in Despacho(sys.argv[1]).usuarios(): niveles.guardar('profesional', u, sys.argv[1])", despacho],
            check=True, cwd=RAIZ, env=entorno,
        )
        servidores = [
            _servir(["abrir", "--puerto", "8790", "--despacho", despacho], entorno),
            _servir(["revisar", str(d / "ejemplo"), "--puerto", "8791"], entorno),
        ]
        try:
            _esperar(8790)
            _esperar(8791)
            nav = p.chromium.launch()
            # como en un portátil corriente: por debajo de 1281 el resultado del trimestre y del año sale debajo, y la ayuda dice «a la derecha». La forma es
            # la que la ayuda les guarda (`width` y `height` de cada una): con otra, al cargarse se mueve lo de debajo y los enlaces a un apartado no llegan
            pg = nav.new_page(
                viewport={"width": 1366, "height": 865}, color_scheme="light"
            )
            errores = []
            pg.on("pageerror", lambda e: errores.append(str(e)))

            hechas = set()

            def foto(nombre, completa=False):
                pg.wait_for_timeout(1200)
                hechas.add(f"{nombre}.jpg")
                pg.screenshot(
                    path=SALIDA / f"{nombre}.jpg",
                    type="jpeg",
                    quality=80,
                    full_page=completa,
                )

            # la puerta del programa, como la titular del despacho
            pg.goto("http://127.0.0.1:8790/")
            pg.wait_for_timeout(800)
            pg.select_option("#usuario", "eva")
            pg.locator("#clientes .alertas").first.wait_for(timeout=60000)  # lo que hay que mirar en cada uno llega después que la lista
            # las rutas, como las de un ordenador cualquiera: la de la carpeta temporal no dice nada y cambia cada vez
            pg.evaluate("""([clientes, casa]) => {
                for (const n of document.querySelectorAll('#clientes *')) for (const t of n.childNodes)
                    if (t.nodeType === 3) t.data = t.data.replace(clientes, '/home/eva/clientes');
                for (const i of document.querySelectorAll('input')) i.value = i.value.replace(casa, '/home/eva');
            }""", [str(d / "clientes"), str(d / "casa")])
            foto("puerta")
            # la carpeta de ejemplo: facturas por revisar, el banco con su extracto y el inicio
            pg.goto("http://127.0.0.1:8791/")
            foto("facturas")
            pg.goto("http://127.0.0.1:8791/banco")
            pg.wait_for_timeout(800)
            with pg.expect_file_chooser() as elegir:
                pg.get_by_text("Añadir extracto del banco").click()
            elegir.value.set_files(str(d / "ejemplo" / "extracto del banco.csv"))
            foto("banco")
            pg.goto("http://127.0.0.1:8791/resumen")
            foto("inicio")
            # un cliente del despacho (el bar), abierto desde la puerta como la titular
            pg.goto("http://127.0.0.1:8790/")
            pg.wait_for_timeout(800)
            pg.select_option("#usuario", "eva")
            pg.wait_for_timeout(1500)
            pg.locator("#clientes li[data-clave='bar'] button.abrir").click()  # hay otro, «Verlo», que va a lo que hay que mirar
            pg.wait_for_url("**/resumen")
            bar = pg.url.rsplit("/", 1)[0]
            for pantalla, nombre in (
                ("trimestre", "trimestre"),
                ("anual", "anual"),
                ("emitir", "emitir"),
                ("portal", "portal"),
                ("contabilidad", "contabilidad"),
            ):
                pg.goto(f"{bar}/{pantalla}")
                foto(nombre)
            nav.close()
            for sobra in viejas - hechas:  # al final: si algo falla a medias, la ayuda no se queda sin ninguna
                (SALIDA / sobra).unlink()
            if errores:
                sys.exit("Errores de JavaScript: " + "; ".join(errores[:5]))
        finally:
            for s in servidores:
                s.terminate()
    print(f"{len(list(SALIDA.glob('*.jpg')))} capturas en {SALIDA}")


if __name__ == "__main__":
    main()
