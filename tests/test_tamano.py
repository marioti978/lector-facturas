"""El tamaño de la pantalla (`web/tamano.js`) y el del instalador de Windows."""
import re
import struct
import sys
import threading
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
WEB = RAIZ / "facturas" / "web"
sys.path.insert(0, str(RAIZ / "scripts"))
import instalador_windows as instalador  # noqa: E402


def test_todas_las_paginas_llevan_el_tamano_elegido():
    """En la cabecera y detrás de la hoja de estilos: antes no habría reglas que cambiar, y después se vería primero de otro tamaño."""
    for f in WEB.glob("*.html"):
        if f.name == "portal-cliente.html":  # la del cliente de un despacho, en su móvil: tiene su propio estilo
            continue
        cabeza = f.read_text(encoding="utf-8").split("</head>")[0]
        assert '<link rel="stylesheet" href="/estilo.css">\n<script src="/tamano.js"></script>' in cabeza, f.name


def test_la_puerta_y_la_pantalla_sirven_el_tamano():
    from facturas import lanzador, pantalla

    for m in (lanzador, pantalla):
        assert '"/tamano.js": ("tamano.js", "text/javascript")' in Path(m.__file__).read_text(encoding="utf-8")


def test_el_aspecto_elegido_vale_en_todas_las_paginas_y_al_volver_a_abrir(tmp_path):
    """Se guardaba en el almacén del navegador, que es de cada puerto, y cada carpeta se abre en el suyo: en la puerta y en la ayuda no valía, y al volver a abrir se había perdido."""
    from facturas.bandeja import Bandeja
    from facturas.lanzador import Lanzador, servidor
    from facturas.pantalla import servidor as de_pantalla
    from tests.ventanas import ventanas

    b = Bandeja(tmp_path / "negocio")
    b.negocio = {"nombre": "Negocio Inventado", "nif": "00000001R"}
    abiertos = [de_pantalla(b, 0), de_pantalla(b, 0), servidor(Lanzador(tmp_path / "despacho.json"), 0)]
    for s in abiertos:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = ventanas(tmp_path, """
          const elige = v => v.uno('.tema:not(.nivel, .tamano) select'), ve = v => [v.document.documentElement.dataset.tema || '', elige(v).value], sale = {};
          const v = await ventana(una + '/trimestre');
          sale.antes = ve(v);
          await v.pon(elige(v), 'oscuro');
          sale.elegido = ve(v);
          sale.demas = [ve(await ventana(una + '/ayuda')), ve(await ventana(otra_vez + '/resumen')), ve(await ventana(puerta + '/'))];
          await v.pon(elige(v), '');
          sale.quitado = ve(await ventana(otra_vez + '/resumen'));
          return sale;""", **{k: f"http://127.0.0.1:{s.server_port}" for k, s in zip(("una", "otra_vez", "puerta"), abiertos)})
    finally:
        for s in abiertos:
            s.shutdown()
            s.server_close()
    assert r == {"antes": ["", ""], "elegido": ["oscuro"] * 2, "demas": [["oscuro"] * 2] * 3, "quitado": ["", ""]}


def test_lo_que_mide_la_ventana_se_divide_por_el_tamano():
    """`vh` y `vw` crecen con el tamaño elegido y la ventana no: sin dividir, con la letra grande la página se salía por abajo."""
    css = re.sub(r"/\*.*?\*/", "", (WEB / "estilo.css").read_text(encoding="utf-8"), flags=re.S)
    assert re.search(r"\d(vh|vw)\b", css)
    assert not re.findall(r"\d(?:vh|vw)\b(?! / var\(--tamano, 1\)\))", css)


def test_el_aviso_no_tapa_lo_que_queda_debajo_y_con_contraste_alto_se_lee():
    """El aviso flotante se tragaba el toque del botón de debajo, y se seguía leyendo lo de antes como si se hubiera guardado. Y con los colores forzados de Windows los avisos salían en negro
    sobre negro: lo demás de ese modo lo mide `scripts/capturas_perfiles.py`."""
    css = re.sub(r"/\*.*?\*/", "", (WEB / "estilo.css").read_text(encoding="utf-8"), flags=re.S)
    assert "pointer-events: none" in re.search(r"\n#aviso \{([^}]*)\}", css)[1] and "pointer-events: auto" in re.search(r"\n#aviso :is\(a, button\) \{([^}]*)\}", css)[1]
    assert "display: none" not in re.search(r"#aviso:empty \{([^}]*)\}", css)[1]
    assert re.search(r"\bmark \{ background: Canvas; color: CanvasText; \}", css.split("@media (forced-colors: active) {")[1])


def test_en_el_movil_lo_de_datos_inventados_deja_sitio_a_buscar():
    """El botón de buscar flota arriba a la derecha, y en los negocios inventados tapaba la mitad de «Datos inventados: qué probar»."""
    css = re.sub(r"/\*.*?\*/", "", (WEB / "estilo.css").read_text(encoding="utf-8"), flags=re.S)
    movil = re.search(r"#abrir-ordenes \{ position: absolute; top: 9px; right: 12px;.*?\n\}", css, flags=re.S)[0]
    assert int(re.search(r"#secciones a\.inventado \{ margin-right: (\d+)px", movil)[1]) > 130


def test_una_tabla_no_cambia_de_aspecto_al_abrir_algo_debajo_de_una_fila():
    """Al apuntar el cobro de una emitida, su tabla perdía el rayado, los márgenes y los títulos en negrita: con una casilla dentro, pasaba por una de las que se escriben."""
    css = re.sub(r"/\*.*?\*/", "", (WEB / "estilo.css").read_text(encoding="utf-8"), flags=re.S)
    de_datos = re.findall(r"main table:not\(:has\((.*?)\)\) (?:th|td|tbody)", css)
    assert len(de_datos) == 4 and all("td:not([colspan])" in x for x in de_datos)


def test_el_instalador_lleva_las_ordenes_de_poppler_que_usa_el_programa():
    usa = {o for f in (RAIZ / "facturas").glob("*.py") for o in re.findall(r'"(pdf[a-z]+)"', f.read_text(encoding="utf-8"))}
    conocidas = {"pdfattach", "pdfdetach", "pdffonts", "pdfimages", "pdfinfo", "pdfseparate", "pdftocairo", "pdftohtml", "pdftoppm", "pdftops", "pdftotext", "pdfunite"}
    assert usa & conocidas == set(instalador.POPPLER)


def _pe(carga=(), tarde=()):
    """Un ejecutable de 64 bits con solo sus tablas de importación."""
    b = bytearray(0x1000)
    b[:2] = b"MZ"
    struct.pack_into("<I", b, 0x3C, 0x80)
    b[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", b, 0x86, 1)
    struct.pack_into("<H", b, 0x94, 240)
    struct.pack_into("<H", b, 0x98, 0x20B)
    struct.pack_into("<IIII", b, 0x98 + 240 + 8, 0xC00, 0x5000, 0xC00, 0x400)
    nombres = 0x800
    for tabla, sitio, tam, campo, dlls in ((1, 0x400, 20, 12, carga), (13, 0x600, 32, 4, tarde)):
        if dlls:
            struct.pack_into("<I", b, 0x98 + 112 + 8 * tabla, sitio - 0x400 + 0x5000)
        for i, d in enumerate(dlls):
            struct.pack_into("<I", b, sitio + tam * i + campo, nombres - 0x400 + 0x5000)
            b[nombres : nombres + len(d)] = d.encode()
            nombres += len(d) + 1
    return bytes(b)


def test_de_poppler_queda_lo_que_se_carga(tmp_path):
    for n, b in {"pdfinfo.exe": _pe(["poppler.dll", "KERNEL32.dll"]), "poppler.dll": _pe(["Lerc.dll"], ["tarde.dll"]), "Lerc.dll": _pe(), "tarde.dll": _pe(),
                 "pdftops.exe": _pe(["cairo.dll"]), "cairo.dll": _pe()}.items():
        (tmp_path / n).write_bytes(b)
    instalador.solo_lo_que_usa(tmp_path, ["pdfinfo"])
    assert {f.name for f in tmp_path.iterdir()} == {"pdfinfo.exe", "poppler.dll", "Lerc.dll", "tarde.dll"}


def test_si_falta_una_biblioteca_no_hay_instalador(tmp_path):
    (tmp_path / "pdfinfo.exe").write_bytes(_pe(["nueva.dll"]))
    with pytest.raises(SystemExit, match="nueva.dll"):
        instalador.solo_lo_que_usa(tmp_path, ["pdfinfo"])
