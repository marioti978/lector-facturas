"""Cuánto tarda el programa con un despacho grande: monta un perfil de prueba (el bar: un año entero con 65 facturas), lo copia N veces
como clientes de un despacho y mide lo que más se usa.

    .venv/bin/python -m medicion.rendimiento [N] [perfil]

Todo inventado y en una carpeta temporal."""

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path


def _medir(nombre, hacer, veces=1):
    t = time.perf_counter()
    for _ in range(veces):
        r = hacer()
    s = (time.perf_counter() - t) / veces
    print(f"{nombre:<58} {s * 1000:9.0f} ms")
    return r, s


def main(n=200, perfil="bar"):
    sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "tests" / "casos")]
    from facturas.cuentas import ver
    from facturas.despacho import Despacho
    from facturas.mcp import Servidor
    from facturas.resumen import ver as resumen
    from medicion.casos import _modulo

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "productor.json").write_text(
            json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"})
        )
        os.environ.update(
            FACTURAS_MAQUINA=str(d), FACTURAS_PRODUCTOR=str(d / "productor.json")
        )
        molde = d / "molde"
        _, s = _medir(
            f"montar el perfil «{perfil}» (una vez)",
            lambda: _modulo(perfil).crear(molde),
        )
        despacho = Despacho(d / "conf" / "despacho.json")
        for i in range(n):
            shutil.copytree(molde, d / f"c{i:03d}")
            despacho.alta(f"cliente-{i:03d}", d / f"c{i:03d}")
        print(f"{n} clientes dados de alta")
        b = despacho.bandeja("cliente-000")
        _medir(
            "abrir un cliente (Bandeja: formato y tablas)",
            lambda: despacho.bandeja("cliente-001"),
            20,
        )
        _medir(
            "trimestre de un cliente (lo que pide la pantalla)",
            lambda: ver(b, 2026, 4),
            5,
        )
        _medir("inicio de un cliente (plazos y pendientes)", lambda: resumen(b), 5)
        _, total = _medir(
            f"tablero del despacho ({n} clientes), la primera vez",
            lambda: despacho.tablero(),
        )
        _medir(
            f"tablero del despacho ({n} clientes), sin cambios",
            lambda: despacho.tablero(),
            3,
        )
        b.guardar_hoja(2026, b.hoja(2026) | {"version": b.hoja(2026)["version"] + 1})
        _medir(
            f"tablero del despacho ({n} clientes), con un cliente cambiado",
            lambda: despacho.tablero(),
        )
        s = Servidor(despacho)

        def llamar(nombre, **args):
            return s.atender(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": nombre, "arguments": args},
                }
            )

        _medir(f"agente: listar_clientes ({n})", lambda: llamar("listar_clientes"))
        _medir(f"agente: tablero ({n})", lambda: llamar("tablero"))
        _medir(
            "agente: borrador_trimestre de un cliente",
            lambda: llamar(
                "borrador_trimestre", cliente="cliente-000", año=2026, trimestre=4
            ),
            5,
        )
        tam = sum(f.stat().st_size for f in (d / "c000").rglob("*") if f.is_file())
        print(
            f"datos de un cliente: {tam / 1024:.0f} KB; por cliente en el tablero: {total / n * 1000:.0f} ms"
        )


if __name__ == "__main__":
    main(
        int(sys.argv[1]) if len(sys.argv) > 1 else 200,
        sys.argv[2] if len(sys.argv) > 2 else "bar",
    )
