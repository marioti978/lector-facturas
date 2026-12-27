"""Rehace lo que el instalador de Windows lleva dibujado, del icono del programa (`facturas/web/icono.svg`):

    python3 scripts/icono_windows.py

`scripts/windows/asiento.ico` (accesos, instalador y desinstalador) y `scripts/windows/lado.bmp` (el lateral de su primera y su última ventana). Se
guardan hechos: para hacer el instalador no hace falta nada de esto. Pide Playwright (el del sistema) e ImageMagick."""

import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parent.parent
SVG, DESTINO = (RAIZ / "facturas/web/icono.svg").read_text(), RAIZ / "scripts/windows"
TAMAÑOS = (16, 20, 24, 32, 40, 48, 64, 128, 256)  # los que pide Windows, también con la pantalla ampliada
LADO = f"""<body style="margin:0;background:#1f2a33;color:#fff;font:600 24px 'Segoe UI','DejaVu Sans',sans-serif;text-align:center">
<div style="width:84px;margin:86px auto 14px">{SVG.replace('fill="#1f2a33"', 'fill="#2c3b47"')}</div>Asiento</body>"""


def main():
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        navegador, d = p.chromium.launch(), Path(d)
        for n in TAMAÑOS:
            hoja = navegador.new_page(viewport={"width": n, "height": n})
            hoja.set_content(f'<style>body{{margin:0}}svg{{display:block;width:{n}px;height:{n}px}}</style>{SVG}')
            hoja.screenshot(path=d / f"{n}.png", omit_background=True)
        hoja = navegador.new_page(viewport={"width": 164, "height": 314})
        hoja.set_content(LADO)
        hoja.screenshot(path=d / "lado.png")
        subprocess.run(["convert", *(str(d / f"{n}.png") for n in TAMAÑOS), str(DESTINO / "asiento.ico")], check=True)
        subprocess.run(["convert", str(d / "lado.png"), "-type", "TrueColor", f"BMP3:{DESTINO / 'lado.bmp'}"], check=True)


if __name__ == "__main__":
    main()
