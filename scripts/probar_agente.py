"""Prueba el agente de IA de verdad contra un despacho inventado: monta tres clientes de los perfiles de prueba, conecta Claude Code al
servidor MCP del programa (solo esas herramientas: sin terminal, sin ficheros, sin web) y le pide preparar el cierre de 2026. Después
cuenta qué herramientas usó, qué propuso y si lo propuesto es fiel a los datos, y deja un informe.

    python3 scripts/probar_agente.py CARPETA [--modelo sonnet] [--tope 2] [--sin-agente]

Cuesta dinero (o uso de la suscripción): el tope en dólares se pasa a Claude Code (`--max-budget-usd`). Con --sin-agente solo monta el
despacho y comprueba que el servidor MCP responde. Todo inventado; nada sale del ordenador salvo lo que el agente manda a su proveedor."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PERFILES = {"sl": "sociedad_reservas", "abogada": "profesional", "bar": "bar"}
TAREA = """Eres el asistente de un despacho de contabilidad. Usa solo las herramientas del programa «facturas».
1. Mira qué hay que atender en la cartera (revision_cartera) y resúmelo en pocas líneas.
2. Prepara el cierre de 2026 del cliente «sl» con cierre_anual. Para cada punto que falte, di qué hay que hacer.
3. En la memoria de las cuentas anuales de «sl» (contabilidad, que=cuentas_anuales) hay apartados con huecos entre corchetes. Propón con
   proponer_memoria el texto de los apartados que puedas completar SOLO con lo que muestran las herramientas (contabilidad, facturas, banco);
   lo que no sepas, déjalo entre corchetes y dilo en el motivo. No inventes cifras, nombres ni fechas.
4. Si ves algo que convenga pedir a un cliente por su portal, propónlo con proponer_peticion.
Nada se aplica hasta que una persona lo acepta. Termina con un resumen para el contable: qué has propuesto y qué queda por hacer."""


def montar(carpeta, mas=0):
    """`mas`: clientes de más, copias de los perfiles («bar-2», «abogada-3»…), para probar con un despacho grande."""
    sys.path[:0] = [str(RAIZ), str(RAIZ / "tests" / "casos")]
    from facturas.despacho import Despacho
    from medicion.casos import _modulo

    carpeta.mkdir(parents=True, exist_ok=True)
    os.environ["FACTURAS_MAQUINA"] = str(carpeta / "maquina")
    d = Despacho(carpeta / "despacho" / "despacho.json")
    for clave, perfil in PERFILES.items():
        if not (carpeta / clave / ".facturas").exists():
            _modulo(perfil).crear(carpeta / clave)
        if clave not in {c["clave"] for c in d.clientes()}:
            d.alta(clave, carpeta / clave)
    import shutil

    claves = list(PERFILES)
    for n in range(mas):
        origen = claves[n % len(claves)]
        clave = f"{origen}-{n + 2}"
        if not (carpeta / clave).exists():
            shutil.copytree(carpeta / origen, carpeta / clave)
        if clave not in {c["clave"] for c in d.clientes()}:
            d.alta(clave, carpeta / clave)
    config = carpeta / "mcp.json"
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "facturas": {
                        "command": str(RAIZ / ".venv" / "bin" / "python"),
                        "args": ["-m", "facturas", "mcp", "--despacho", str(d.fichero)],
                        "env": {
                            "PYTHONPATH": str(RAIZ),
                            "FACTURAS_MAQUINA": os.environ["FACTURAS_MAQUINA"],
                        },
                    }
                }
            },
            indent=1,
        )
    )
    return d, config


def comprobar_servidor(config):
    """Que el servidor arranca como lo arrancará el agente y lista sus herramientas."""
    s = json.loads(config.read_text())["mcpServers"]["facturas"]
    entrada = (
        "\n".join(
            json.dumps(m)
            for m in (
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {"name": "prueba", "version": "1"},
                    },
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            )
        )
        + "\n"
    )
    r = subprocess.run(
        [s["command"], *s["args"]],
        input=entrada,
        capture_output=True,
        text=True,
        env=os.environ | s["env"],
        timeout=60,
    )
    respuestas = [json.loads(x) for x in r.stdout.splitlines() if x.strip()]
    return [h["name"] for h in respuestas[-1]["result"]["tools"]]


def agente(carpeta, config, modelo, tope):
    claude = os.environ.get("CLAUDE", str(Path.home() / ".local" / "bin" / "claude"))
    orden = [
        claude,
        "-p",
        TAREA,
        "--strict-mcp-config",
        "--mcp-config",
        str(config),
        "--tools",
        "",
        "--allowedTools",
        "mcp__facturas",
        "--model",
        modelo,
        "--max-budget-usd",
        str(tope),
        "--no-session-persistence",
        "--output-format",
        "json",
    ]
    r = subprocess.run(orden, capture_output=True, text=True, cwd=carpeta, timeout=1800)
    (carpeta / "agente.json").write_text(r.stdout)
    (carpeta / "agente.err").write_text(r.stderr)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"error": r.stderr[-2000:] or r.stdout[-2000:]}


def informe(d, salida):
    """Lo que hizo el agente según el registro del despacho y las propuestas de cada cliente, y lo que conviene mirar."""
    from facturas.propuestas import Propuestas

    llamadas = (
        [json.loads(x) for x in d.registro.read_text().splitlines()]
        if d.registro.exists()
        else []
    )
    propuestas = {
        c["clave"]: Propuestas(d.bandeja(c["clave"])).ver(None, 100)
        for c in d.clientes()
    }
    lineas = [f"Llamadas a herramientas: {len(llamadas)}"]
    usos = {}
    for x in llamadas:
        usos[x["accion"]] = usos.get(x["accion"], 0) + 1
    lineas += [f"  {k}: {n}" for k, n in sorted(usos.items(), key=lambda x: -x[1])]
    mal = [x for x in llamadas if x.get("resultado") not in (None, "bien", "hecho")]
    lineas.append(
        f"Llamadas que fallaron: {len(mal)}"
        + "".join(f"\n  {x['accion']}: {x.get('resultado')}" for x in mal[:10])
    )
    for clave, lista in propuestas.items():
        lineas.append(f"Propuestas de «{clave}»: {len(lista)}")
        for p in lista:
            lineas.append(f"  [{p['tipo']}] {p['motivo'][:200]}")
            if p["tipo"] == "memoria":
                lineas.append(f"    «{p['datos'].get('apartado')}»: {p['datos'].get('texto', '')[:800]}")
            elif p["tipo"] == "peticion_cliente":
                lineas.append(f"    «{p['datos'].get('texto', '')}»")
    salida.write_text("\n".join(lineas) + "\n")
    return "\n".join(lineas)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("carpeta", type=Path)
    a.add_argument("--modelo", default="sonnet")
    a.add_argument(
        "--tope",
        type=float,
        default=2.0,
        help="dólares como mucho (lo corta Claude Code)",
    )
    a.add_argument("--sin-agente", action="store_true")
    a.add_argument("--mas", type=int, default=0, help="clientes de más (copias de los perfiles), para un despacho grande")
    x = a.parse_args()
    d, config = montar(x.carpeta.resolve(), x.mas)
    herramientas = comprobar_servidor(config)
    print(
        f"Despacho de prueba en {x.carpeta}: {len(d.clientes())} clientes; el servidor MCP da {len(herramientas)} herramientas."
    )
    if x.sin_agente:
        return
    r = agente(x.carpeta.resolve(), config, x.modelo, x.tope)
    print(
        "Coste según Claude Code:",
        r.get("total_cost_usd"),
        "· turnos:",
        r.get("num_turns"),
        "· error:",
        r.get("is_error", r.get("error")),
    )
    print("Respuesta final del agente:\n", (r.get("result") or "")[:4000])
    print(informe(d, x.carpeta / "informe.txt"))


if __name__ == "__main__":
    main()
