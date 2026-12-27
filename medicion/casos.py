"""Los perfiles de prueba de `tests/casos/`: monta cada uno en una carpeta temporal, prepara su año y compara casilla a casilla con su
`esperado.json`, calculado a mano. Una diferencia en algo marcado como duda sale aparte: hay que mirar la norma, no el programa.

    .venv/bin/python -m medicion.casos [perfil…] [--ver]
"""

import argparse
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

CASOS = Path(__file__).resolve().parent.parent / "tests" / "casos"


def perfiles():
    return sorted(p.name for p in CASOS.iterdir() if (p / "perfil.py").exists())


def _modulo(nombre):
    sys.path.insert(0, str(CASOS))
    spec = importlib.util.spec_from_file_location(
        f"caso_{nombre}", CASOS / nombre / "perfil.py"
    )
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _duda(clave, dudas):
    partes = clave.split(".")
    return next(
        (
            v
            for k, v in dudas.items()
            if all(a in ("*", b) for a, b in zip(k.split("."), partes))
            and len(k.split(".")) <= len(partes)
        ),
        None,
    )


def medir(nombre, carpeta):
    """[(clave, esperado, sale, duda)] de todo lo que se compara, y los motivos con que se leyó cada factura."""
    from facturas.bandeja import Bandeja

    esperado = json.loads((CASOS / nombre / "esperado.json").read_text())
    motivos = _modulo(nombre).crear(carpeta)
    if "despacho" in esperado:  # un despacho: el perfil mismo hace lo que haría el despacho y dice qué sale
        hecho = _modulo(nombre).comprobar(carpeta)
        sale = [(f"despacho.{k}", v, json.loads(json.dumps(hecho.get(k))), None) for k, v in esperado["despacho"].items()]
        return sale, motivos
    b = Bandeja(carpeta)
    sale = _comparar(b, esperado["año"], esperado, esperado.get("dudas", {}), carpeta)
    for otro, sub in esperado.get("anteriores", {}).items():  # perfiles de varios años: lo de los años de antes, con su año delante
        sale += [(f"{otro}.{k}", e, x, d) for k, e, x, d in _comparar(b, int(otro), sub, sub.get("dudas", {}), carpeta)]
    return sale, motivos


def _sociedad(b, año, quiere, carpeta):
    """El 200 y los 202 (de la contabilidad), las cuentas anuales de pymes, su aplicación del resultado y que el depósito se pueda hacer."""
    from facturas import cuentas_anuales, deposito, partidas

    sale, r = [], partidas.llevar(b, año)
    imp = r["impuesto"] or {"200": {}, "pagos_202": [], "no_deducible": 0}
    for k, v in quiere.get("200", {}).items():
        sale.append((f"200.{k}", v, imp["no_deducible"] if k == "no_deducible" else imp["200"].get(k, 0), None))
    if "202" in quiere:
        sale.append(("202", quiere["202"], [[x["periodo"], x["base"], x["pago"]] for x in imp["pagos_202"]], None))
    if "cuentas_anuales" in quiere or "aplicacion" in quiere:
        ca = cuentas_anuales.preparar(b, año)
        sale += [(f"cuentas_anuales.{k}", v, ca["actual"].get(k, 0), None) for k, v in quiere.get("cuentas_anuales", {}).items()]
        sale.append(("cuentas_anuales.errores", "ninguno", "; ".join(ca["errores"]) or "ninguno", None))
        if "aplicacion" in quiere:
            sale.append(("aplicacion", quiere["aplicacion"], [[c, i] for _, c, i in ca["aplicacion"]], None))
    if quiere.get("deposito"):
        try:
            hecho = deposito.preparar(b, año, carpeta, con_pendientes=True)  # en los casos no hay extracto del banco
            sale.append(("deposito", "hecho", "hecho" if hecho["zip"].exists() else "sin ZIP", None))
        except Exception as e:  # lo que impide hacerlo, como texto
            sale.append(("deposito", "hecho", f"{type(e).__name__}: {e}", None))
    return sale


def _contabilidad(b, año, quiere):
    """El saldo de cada cuenta al acabar el año, antes de pasar gastos e ingresos a resultados (deudor, en positivo), y que cuadre todo lo que la
    contabilidad comprueba sola (con el 130 y el 303)."""
    from facturas import partidas

    r, saldos = partidas.llevar(b, año), {}
    for a in r["asientos"]:
        for x in a["apuntes"] if a["orden"] < 9 else ():
            saldos[x["cuenta"]] = round(saldos.get(x["cuenta"], 0) + x["debe"] - x["haber"], 2)
    return [(f"contabilidad.{c}", v, saldos.get(c, 0), None) for c, v in quiere.items()] + \
           [(f"contabilidad.{x['que'][:50]}", x["modelos"], x["contabilidad"], None) for x in r["comprobaciones"]]


def _verifactu(b, quiere):
    """Los registros de las emitidas: cuántos de cada clase, que encadenan y que el lote cumple el esquema de la AEAT (con xmllint)."""
    import shutil
    import subprocess
    import xml.etree.ElementTree as ET

    from facturas import verifactu as vf
    from facturas.emitir import Emision

    e, sale = Emision(b), []
    with b._db() as db:
        clases = {r["clase"]: r["n"] for r in db.execute("SELECT clase, COUNT(*) AS n FROM registros GROUP BY clase")}
    for k, v in quiere.get("registros", {}).items():
        sale.append((f"verifactu.registros.{k}", v, clases.get(k, 0), None))
    sale.append(("verifactu.cadena", "bien", "; ".join(e.comprobar_cadena()) or "bien", None))
    if quiere.get("esquema") and shutil.which("xmllint"):
        esquema = Path(__file__).resolve().parent.parent / "docs" / "verifactu" / "SuministroLR.xsd"
        with tempfile.NamedTemporaryFile("w", suffix=".xml") as f:
            f.write(ET.tostring(vf.lote(e.emisor(), [x["xml"] for x in e.pendientes()]), encoding="unicode"))
            f.flush()
            r = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(esquema), f.name], capture_output=True, text=True)
        sale.append(("verifactu.esquema", "bien", "bien" if r.returncode == 0 else r.stderr[-300:], None))
    return sale


def _comparar(b, año, esperado, dudas, carpeta):
    """Las filas de un año."""
    from facturas.cuentas import anual, preparar

    sale = []
    modelos = preparar(b, año, 4)["modelos"]
    for n, i in (("303", 0), ("130", 1), ("131", 1)):
        for t, casillas in esperado.get(n, {}).items():
            m = modelos[int(t) - 1][i]
            sale += [
                (f"{n}.{t}.{c}", v, m.get(c, 0), _duda(f"{n}.{t}.{c}", dudas))
                for c, v in casillas.items()
            ]
    # los 130 que no hay que presentar, y por qué (`pagos_130`): vacío, si toca
    sale += [(f"sin 130.{t}", v, modelos[int(t) - 1][1].no_toca, None) for t, v in esperado.get("sin 130", {}).items()]
    p = preparar(b, año, 4)
    for quien, trimestres in esperado.get("130 de cada uno", {}).items():  # comunidad de bienes: el de cada uno de los que la forman, por su NIF
        hay = p["130s"].get(quien, {})
        sale.append((f"130.{quien}.trimestres", sorted(int(t) for t in trimestres), sorted(hay), None))
        sale += [(f"130.{quien}.{t}.{c}", v, hay.get(int(t), {}).get(c, 0), _duda(f"130.{quien}.{t}.{c}", dudas)) for t, casillas in trimestres.items() for c, v in casillas.items()]
    from facturas.retenciones import modelo_111, modelo_115

    for n, hacer in (("111", modelo_111), ("115", modelo_115)):
        for t, casillas in esperado.get(n, {}).items():
            m = hacer(int(t), p["gastos"])
            sale += [(f"{n}.{t}.{c}", v, m.get(c, 0), _duda(f"{n}.{t}.{c}", dudas)) for c, v in casillas.items()]
    from facturas import no_periodica

    for t in "1234":  # quien no presenta el 303: una declaración por cada clase de compra cuyo IVA declara él, y ninguna que no se espere
        hay, quiere = {m.hecho: m for m in no_periodica.modelos(int(t), p["gastos"], p["datos"])}, esperado.get("309", {}).get(t, {})
        sale.append((f"309.{t}", " ".join(sorted(quiere)), " ".join(sorted(hay)), None))
        sale += [(f"309.{t}.{h}.{c}", v, hay.get(h, {}).get(c, 0), None) for h, casillas in quiere.items() for c, v in casillas.items()]
    for t in sorted(set(esperado.get("349", {})) | set(esperado.get("avisos", {}))):
        pt = preparar(b, año, int(t))
        for k, v in esperado.get("349", {}).get(t, {}).items():
            sale.append((f"349.{t}.{k}", v, pt["m349"].get(k, 0), _duda(f"349.{t}.{k}", dudas)))
        sobran = [k for k in pt["m349"].operadores if k not in esperado.get("349", {}).get(t, {})]
        sale += [(f"349.{t}.{k}", 0, pt["m349"][k], None) for k in sobran]
        textos = " | ".join(x for _, x in pt["avisos"])
        for aviso in esperado.get("avisos", {}).get(t, []):
            sale.append((f"avisos.{t}.{aviso[:40]}", "sale", "sale" if aviso in textos else "no sale", None))
    if any(k in esperado for k in ("200", "202", "cuentas_anuales", "aplicacion", "deposito")):
        sale += _sociedad(b, año, esperado, carpeta)
    if "contabilidad" in esperado:
        sale += _contabilidad(b, año, esperado["contabilidad"])
    if "verifactu" in esperado:
        sale += _verifactu(b, esperado["verifactu"])
    if "libros" in esperado:
        from facturas.libros import actividad

        datos = p["datos"]
        sale.append(("libros.actividad", esperado["libros"]["actividad"], actividad(datos["epigrafe"], datos["actividad"])[0], None))
    if año == 2026:  # los libros registro, pasados a casillas con las reglas de Hacienda, dan el mismo 303 y el mismo 130
        from medicion.libros_casillas import comparar

        sale += comparar(b, año, p)
    a = anual(b, año)
    sale += [
        (f"390.{c}", v, a["390"].get(c, 0), _duda(f"390.{c}", dudas))
        for c, v in esperado.get("390", {}).items()
    ]
    if "347" in esperado:
        # lo que va en su propia línea: el alquiler del local (clave «AL»), el criterio de caja («C») y la inversión del sujeto pasivo («I»)
        clave = lambda d: (d["nif"] or d["nombre"], d["clave"] + "".join(l for l, c in (("L", "local"), ("C", "caja"), ("I", "isp")) if d.get(c)))  # noqa: E731
        hay, quiere = {clave(d): d for d in a["347"]}, {clave(d): d for d in esperado["347"]}
        for k in sorted(set(hay) | set(quiere)):
            e, s = quiere.get(k), hay.get(k)
            sale.append((f"347.{k[1]}.{k[0]}", *(d and [d["total"], d.get("trimestres") or [0] * 4, d.get("cobrado", 0), d.get("pais", "")] for d in (e, s)), _duda("347", dudas)))
    if "184" in esperado:  # comunidad de bienes: lo que ha ganado y lo que le toca a cada uno
        r = a["184"] or {"socios": []}
        socios = {x["nif"]: x for x in r["socios"]}
        for k, v in esperado["184"].items():
            sale += [(f"184.{k}.{c}", n, socios.get(k, {}).get(c), None) for c, n in v.items()] if isinstance(v, dict) else [(f"184.{k}", v, r.get(k), None)]
    if "renta" in esperado:  # la renta (modelo 100): la actividad y la estimación de la cuota
        from facturas import renta

        r = renta.calcular(b, año)
        for parte in ("d1", "d2", "cuota"):
            for c, v in esperado["renta"].get(parte, {}).items():
                sale.append((f"renta.{parte}.{c}", v, (r.get(parte) or {}).get(c, 0), _duda(f"renta.{parte}.{c}", dudas)))
    for aviso in esperado.get("avisos_año", []):
        sale.append((f"avisos_año.{aviso[:40]}", "sale", "sale" if aviso in " | ".join(a["avisos"]) else "no sale", None))
    for aviso in esperado.get("sin_avisos_año", []):
        sale.append((f"sin_avisos_año.{aviso[:40]}", "no sale", "sale" if aviso in " | ".join(a["avisos"]) else "no sale", None))
    for n in ("190", "180"):
        if n not in esperado:
            continue
        hay = {(f["nif"], f["clave"]): f for f in a["190"] if f["modelo"] == n}
        quiere = {(f["nif"], f.get("clave", "")): f for f in esperado[n]}
        for k in sorted(set(hay) | set(quiere)):
            e, s_ = quiere.get(k), hay.get(k)
            sale.append((f"{n}.{k[1] or '-'}.{k[0]}", e and [e["importe"], e["retencion"]], s_ and [s_["importe"], s_["retencion"]], _duda(n, dudas)))
    return sale


def iguales(e, s):
    if isinstance(e, (str, bool)) or isinstance(s, (str, bool)) or e is None or s is None:
        return e == s
    if isinstance(e, list) and e and isinstance(e[0], list) and any(isinstance(z, str) for x in e for z in x):
        return len(e) == len(s or []) and all(len(x) == len(y) and all(iguales(a, b) for a, b in zip(x, y)) for x, y in zip(e, s))
    if isinstance(e, list) or isinstance(s, list):
        return json.dumps(e) == json.dumps(s, default=float) or (
            e
            and s
            and all(iguales(x, y) for x, y in zip(_plano(e), _plano(s)))
            and len(_plano(e)) == len(_plano(s))
        )
    return e is not None and s is not None and abs(e - s) < 0.005


def _plano(x):
    return (
        [z for y in x for z in (_plano(y) if isinstance(y, list) else [y])]
        if isinstance(x, list)
        else [x]
    )


def correr(nombre):
    """(mal, dudosas, bien, motivos) del perfil, en una carpeta y un programa aparte."""
    with tempfile.TemporaryDirectory() as d:
        # el programa y quien lo fabrica, inventados: nunca los del ordenador (para emitir hace falta un productor)
        (Path(d) / "productor.json").write_text(json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"}))
        antes = {k: os.environ.get(k) for k in ("FACTURAS_MAQUINA", "FACTURAS_PRODUCTOR")}
        os.environ.update(FACTURAS_MAQUINA=d, FACTURAS_PRODUCTOR=str(Path(d) / "productor.json"))
        try:
            filas, motivos = medir(nombre, Path(d) / "carpeta")
        finally:
            for k, v in antes.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    mal = [f for f in filas if not iguales(f[1], f[2]) and not f[3]]
    dudosas = [f for f in filas if not iguales(f[1], f[2]) and f[3]]
    return mal, dudosas, len(filas) - len(mal) - len(dudosas), motivos


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("perfil", nargs="*")
    p.add_argument(
        "--ver",
        action="store_true",
        help="enseña también los motivos con que se leyó cada factura",
    )
    a = p.parse_args()
    fallos = 0
    for nombre in a.perfil or perfiles():
        mal, dudosas, bien, motivos = correr(nombre)
        fallos += len(mal)
        print(
            f"{nombre}: {bien} iguales, {len(mal)} distintas, {len(dudosas)} distintas en algo dudoso"
        )
        for clave, e, s, _ in mal:
            print(f"  DISTINTA {clave}: se esperaba {e}, sale {s}")
        for clave, e, s, duda in dudosas:
            print(f"  DUDOSA   {clave}: se esperaba {e}, sale {s} — {duda}")
        if a.ver:
            for f, m in motivos.items():
                if m:
                    print(f"  leída con motivos: {f}: {'; '.join(m)}")
    sys.exit(1 if fallos else 0)


if __name__ == "__main__":
    main()
