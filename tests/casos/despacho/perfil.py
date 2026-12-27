"""Perfil 8: despacho con tres clientes (la abogada del perfil 1, el bar del 2 y la tienda del 4), tres personas (titular, contable y
consulta) y el agente de IA de cada una por MCP. El agente consulta y propone; lo que cambia algo lo acepta una persona.

`crear` monta los clientes y el despacho; `comprobar` hace lo que haría el despacho y devuelve {qué: lo que sale}, que se compara con
esperado.json. Las cifras esperadas son las de los perfiles 1, 2 y 4 (calculadas a mano), más lo que cambia al aceptar."""
import importlib.util
import json
from pathlib import Path

from comun import ubl

CASOS = Path(__file__).resolve().parent.parent
CLIENTES = {"abogada": "profesional", "bar": "bar", "tienda": "recargo"}
PAPELERIA = ("Papelería Ficticia SL", "B00011841")


def _perfil(nombre):
    spec = importlib.util.spec_from_file_location(f"perfil_{nombre}", CASOS / nombre / "perfil.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def crear(carpeta):
    from facturas.despacho import Despacho

    carpeta = Path(carpeta)
    motivos = {}
    for clave, perfil in CLIENTES.items():
        motivos |= {f"{clave}/{k}": v for k, v in _perfil(perfil).crear(carpeta / clave).items()}
    # a la abogada le llega una factura electrónica nueva con el NIF del proveedor mal escrito (un dígito): queda por revisar
    (carpeta / "abogada" / "papeleria.xml").write_text(
        ubl(PAPELERIA[0], "B00011842", "Abogada Inventada", "00000003A", "PF-26-1110", "2026-11-10", [("Material de oficina", 100, 21)]), encoding="utf-8")
    d = Despacho(carpeta / "despacho" / "despacho.json")
    for clave in CLIENTES:
        d.alta(clave, carpeta / clave)
    d.alta_usuario("eva", "Eva", "titular")
    d.alta_usuario("luis", "Luis", "contable", ["abogada", "bar"])
    d.alta_usuario("marta", "Marta", "consulta", ["tienda"])
    from facturas.bandeja import Bandeja

    Bandeja(carpeta / "abogada").meter_electronicas()
    return motivos


def _llamar(s, nombre, **args):
    r = s.atender({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": nombre, "arguments": args}})
    if "error" in r:
        return True, r["error"]["message"]
    r = r["result"]
    return r["isError"], json.loads(r["content"][0]["text"]) if not r["isError"] else r["content"][0]["text"]


def _agente(d, usuario):
    from facturas.mcp import Servidor

    s = Servidor(d, usuario)
    s.atender({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "claude"}}})
    return s


def _casilla(s, cliente, modelo, casilla, t=4):
    _, b = _llamar(s, "borrador_trimestre", cliente=cliente, año=2026, trimestre=t)
    m = next(x for x in b["modelos"] if x["modelo"] == modelo)
    return next((c["importe"] for c in m["casillas"] if c["casilla"] == casilla), 0)


def comprobar(carpeta):
    from facturas.despacho import Despacho
    from facturas.propuestas import Propuestas

    carpeta = Path(carpeta)
    d = Despacho(carpeta / "despacho" / "despacho.json")
    sale = {}
    eva, luis, marta = (_agente(d, u) for u in ("eva", "luis", "marta"))

    # quién ve qué
    for nombre, s in (("eva", eva), ("luis", luis), ("marta", marta)):
        sale[f"clientes.{nombre}"] = [c["clave"] for c in _llamar(s, "listar_clientes")[1]["clientes"]]
        sale[f"proponer.{nombre}"] = any(h["name"].startswith("proponer") for h in s._herramientas())
    sale["luis_ve_la_tienda"] = not _llamar(luis, "facturas", cliente="tienda")[0]
    sale["marta_propone"] = not _llamar(marta, "proponer_peticion", cliente="tienda", texto="x", motivo="y")[0]
    sale["tablero.eva"] = len(d.tablero(usuario="eva"))

    # lo que consulta el agente es lo mismo que calculan los perfiles
    sale["abogada.303.4T.71"] = _casilla(luis, "abogada", "303", "71")
    sale["abogada.130.4T.19"] = _casilla(luis, "abogada", "130", "19")
    sale["bar.111.2T.28"] = _casilla(luis, "bar", "111", "28", 2)
    sale["tienda.130.3T.19"] = _casilla(eva, "tienda", "130", "19", 3)
    e = _llamar(luis, "explicar_casilla", cliente="abogada", año=2026, trimestre=4, modelo="303", casilla="09")[1]
    sale["abogada.303.4T.09.explicada"] = [e["importe"], len(e["apuntes"])]
    por_revisar = _llamar(luis, "facturas", cliente="abogada", estado="revisar")[1]["facturas"]
    sale["abogada.por_revisar"] = [[f["emisor"], f["motivos"]] for f in por_revisar]

    # el agente de Luis propone aprobar la factura nueva y el tipo de gasto del proveedor; hasta que una persona acepta, nada cambia
    f = por_revisar[0]
    datos = {k: f[k] for k in ("emisor", "nif_emisor", "numero_factura", "fecha", "total", "iva", "retencion", "recargo")} | {"nif_emisor": PAPELERIA[1]}
    p1 = _llamar(luis, "proponer_factura", cliente="abogada", factura_id=f["id"], accion="aprobar", datos=datos,
                 motivo="El NIF del proveedor lleva un dígito cambiado: el bueno es el de sus otras facturas y el de su web.")[1]
    sale["propuesta.estado"] = p1.get("estado") if isinstance(p1, dict) else p1
    sale["antes_de_aceptar.303.4T.71"] = _casilla(luis, "abogada", "303", "71")
    pr = Propuestas(d.bandeja("abogada"))
    pr.aceptar(p1["id"], por="eva")
    # ya con la factura aceptada (y su NIF bueno), el agente propone el tipo de gasto del proveedor, y Luis lo acepta
    p2 = _llamar(luis, "proponer_libros", cliente="abogada", accion="tipo_proveedor", año=2026, nif=PAPELERIA[1], concepto="G22",
                 motivo="Proveedor nuevo de material de oficina.")[1]
    sale["propuesta2.estado"] = p2.get("estado") if isinstance(p2, dict) else p2
    if isinstance(p2, dict):
        pr.aceptar(p2["id"], por="luis")
    sale["aceptadas"] = sorted(x["estado"] for x in pr.ver())
    sale["despues.303.4T.71"] = _casilla(luis, "abogada", "303", "71")
    sale["despues.130.4T.19"] = _casilla(luis, "abogada", "130", "19")
    sale["despues.por_revisar"] = len(_llamar(luis, "facturas", cliente="abogada", estado="revisar")[1]["facturas"])

    # el registro: quién hizo qué, sin importes
    registro = [json.loads(x) for x in d.registro.read_text().splitlines()]
    sale["registro.rechazadas"] = sorted({(x["quien"], x["accion"]) for x in registro if x["resultado"] == "rechazado"})
    sale["registro.sin_importes"] = not any(k in d.registro.read_text() for k in ("importe", "1449", "1680"))
    return {k: (sorted(v) if isinstance(v, set) else v) for k, v in sale.items()}
