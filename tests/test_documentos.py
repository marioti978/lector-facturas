"""Lo que se dice del programa (la ayuda, `docs/`, `CLAUDE.md` y sus propios mensajes) contra lo que hay: órdenes, herramientas del agente, con quién se conecta y módulos."""
import argparse
import html
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _ordenes(monkeypatch):
    """{orden: su analizador}, como los monta `main`, sin ejecutar nada."""
    from facturas import __main__ as programa

    class Ya(Exception):
        pass

    visto = []

    def coge(self, args=None, namespace=None):
        visto.append(self)
        raise Ya

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", coge)
    try:
        programa.main()
    except Ya:
        pass
    return next(a for a in visto[0]._actions if isinstance(a, argparse._SubParsersAction)).choices


def _textos():
    """[(fichero, su texto)] de todo lo que dice cómo se llama a una orden: en un documento, sin partir las que siguen en el renglón de abajo; en la ayuda, sin etiquetas."""
    rutas = [*(RAIZ / "docs").rglob("*.md")]
    if (RAIZ / "CLAUDE.md").exists():
        rutas.append(RAIZ / "CLAUDE.md")
    for f in rutas:
        yield f, re.sub(r"(`[^`\n]*)\n\s*([^`\n]*`)", r"\1 \2", f.read_text(encoding="utf-8"))
    for f in (RAIZ / "facturas" / "web").glob("*.html"):
        yield f, html.unescape(re.sub(r"</?[a-z][^>]*>", "`", f.read_text(encoding="utf-8")))
    for f in [*(RAIZ / "facturas").glob("*.py"), *(RAIZ / "facturas" / "web").glob("*.js")]:
        yield f, f.read_text(encoding="utf-8")


def test_las_ordenes_que_se_escriben_existen(monkeypatch):
    """Quien copia una orden de la ayuda, de un documento o de un aviso no se encuentra con que ya no se llama así, o que no tiene esa opción."""
    ordenes, vistas = _ordenes(monkeypatch), 0
    for f, texto in _textos():
        for cual, resto in re.findall(r"(?:python3? -m facturas|\{(?:version\.)?ORDEN\}|\{orden\}) ([a-zñ_][\w|-]*)([^`\n\"'«»;]*)", texto):
            for orden in cual.split("|"):
                assert orden in ordenes, (f.name, orden)
                opciones = ordenes[orden]._actions
                tiene = {o for a in opciones for o in a.option_strings}
                assert set(re.findall(r"(?<![\w-])--[a-zñ][\w-]*", resto)) <= tiene, (f.name, orden, resto)
                de_que = [c for a in opciones if a.choices and not a.option_strings for c in a.choices]  # `despacho alta`, `emitidas … cobros`
                assert not de_que or not resto.strip() or set(re.split(r"[ |\[\]]+", resto)) & set(de_que), (f.name, orden, resto)
                vistas += 1
    assert vistas > 40


def test_el_documento_del_agente_nombra_todas_sus_herramientas():
    """Faltaban las del portal del cliente: quien conecta su agente lee ahí lo que puede hacer."""
    from facturas.mcp import HERRAMIENTAS

    dice = (RAIZ / "docs" / "agente-mcp.md").read_text(encoding="utf-8")
    assert not [h["name"] for h in HERRAMIENTAS if f"`{h['name']}`" not in dice]


def test_el_documento_de_privacidad_dice_con_quien_se_conecta_el_programa():
    """«Qué sale del ordenador» no nombraba el SII, que manda a la AEAT todas las facturas. Cada módulo que se conecta con alguien de fuera tiene su fila; uno nuevo, también."""
    dice = (RAIZ / "docs" / "datos-y-privacidad.md").read_text(encoding="utf-8").split("## Qué sale del ordenador")[1].split("\n## ")[0]
    filas = {"verifactu": "VERI*FACTU", "sii": "SII", "spfe": "SPFE", "ficheros_aeat": "`validar`", "leer_claude": "Anthropic", "lectora": "Anthropic"}
    assert all(f in dice for f in filas.values())
    codigo = {f.stem: f.read_text(encoding="utf-8") for f in (RAIZ / "facturas").glob("*.py")}
    conectan = {n for n, t in codigo.items() if re.search(r"urlopen|HTTPConnection\(|anthropic\.Anthropic\(", t)}
    assert conectan == {*filas, "leer", "abierto", "ticketbai"}  # Ollama y el propio programa, en este ordenador; lo de TicketBAI aún no lo manda nadie
    assert not any("ticketbai.enviar" in t or "tb.enviar" in t for t in codigo.values())


def test_los_documentos_que_nombra_la_ayuda_van_en_el_instalador():
    """La ayuda manda a `docs/…`, y el instalador de Windows solo llevaba el programa: quien lo instala no los tenía. Al desinstalar se van con él, o su carpeta se quedaba."""
    import sys

    sys.path.insert(0, str(RAIZ / "scripts"))
    import instalador_windows as instalador

    dice = {n for f in (RAIZ / "facturas" / "web").glob("*.html") for n in re.findall(r"docs/([\w/-]+\.md)", f.read_text(encoding="utf-8"))}
    assert dice == set(instalador.DOCUMENTOS) and all((RAIZ / "docs" / n).is_file() for n in dice)
    guion = (RAIZ / "scripts" / "windows" / "asiento.nsi").read_text(encoding="utf-8")
    assert all('RMDir /r "$INSTDIR\\docs"' in parte.split("SectionEnd")[0] for parte in guion.split('\nSection "')[1:])


def test_cada_modulo_tiene_su_sitio_en_la_guia():
    if not (RAIZ / "CLAUDE.md").exists():
        return  # la guía interna (CLAUDE.md) no se publica en el repositorio público
    guia = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
    codigo = {f.stem: f.read_text(encoding="utf-8") for f in (RAIZ / "facturas").glob("*.py") if not f.stem.startswith("__")}
    assert not [m for m in codigo if not re.search(rf"(?<![\w-]){m}(?![\w-])", guia)]
    nombra = {x for x in re.findall(r"`([a-z_0-9]+\.\w+)(?:\([^`]*\))?`", guia) if x.split(".")[0] in codigo and not re.search(r"\.(py|json|js|html|css|md|xsd|lock)$", x)}
    assert len(nombra) > 100 and not [x for x in nombra if not re.search(rf"(?<!\w){x.split('.')[1]}(?!\w)", codigo[x.split(".")[0]])]  # y lo que dice de cada uno está en él
