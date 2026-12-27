"""Mide la lectura contra lo registrado en Tugesto. Solo lee `contabilidad`; los resultados (datos reales) van a
~/.local/share/facturas/medicion, fuera del repositorio. Por pantalla, solo recuentos.

  python3 -m medicion.medir <nombre> --modelo qwen3.5:4b [--lote ajuste|examen] [--origen texto|escaneo] [--ver|--como-leer] [--repasar]
  python3 -m medicion.medir reglas --modelo reglas [--lote ajuste|examen]     sin ningún modelo (`reconocer`): se vuelve a leer cada vez, en segundos

«ajuste» es el lote con el que se prueban cambios; «examen», otras facturas que solo se usan para confirmar.
"""
import argparse
import collections
import functools
import hashlib
import json
import os
import random
import re
import time
from pathlib import Path

from facturas import reconocer
from facturas.comprobar import es_tique, motivos
from facturas.bandeja import UNA_LECTURA
from facturas.cuadrar import arreglar
from facturas.fichas import Fichas
from facturas.importes import importe, importes, nif_valido, solo_codigo, solo_codigo_nif
from facturas.leer import leer, leer_factura, preparar
from facturas.texto import leer_texto

ORIGEN = Path.home() / "proyectos/contabilidad/facturas/tugesto_export"
SALIDA = Path.home() / ".local/share/facturas/medicion"
FUERA = re.compile(r"seguridad social|tgss|agencia|n[oó]mina|hacienda", re.I)


def lote(nombre, por=3):
    asientos = {d["id_tugesto"]: d for a in (2024, 2025, 2026)
                for d in json.loads((ORIGEN / f"listados/{a}_gastos.json").read_text())}
    grupos = collections.defaultdict(list)
    for f in sorted(ORIGEN.glob("20*/gastos/**/*.pdf")):
        d = asientos.get(re.sub(r"\D", "", f.stem.rsplit("_", 1)[-1]))
        if d and f.stat().st_size and "obsolet" not in str(f) and d["tipo"] == "Factura Recibida" and not FUERA.search(d["proveedor"]):
            grupos[d["proveedor"]].append((f, d))
    azar = random.Random(7)
    for _, g in sorted(grupos.items()):
        azar.shuffle(g)
        yield from g[:por] if nombre == "ajuste" else g[por:2 * por]


def texto_guardado(f):
    c = SALIDA / "texto" / (hashlib.sha256(f.read_bytes()).hexdigest()[:24] + ".json")
    if not c.exists():
        c.parent.mkdir(parents=True, exist_ok=True)
        c.write_text(json.dumps(leer_texto(f)))
    return json.loads(c.read_text())


@functools.cache
def nif_propio():
    """El NIF que sale en facturas de más proveedores distintos es el del cliente. Así no se escribe en el código."""
    de = collections.defaultdict(set)
    for f, d in lote("ajuste"):
        for n in re.findall(r"\b(?:\d{8}-?[A-Z]|[A-HJNP-SUVW]-?\d{7}[0-9A-J])\b", texto_guardado(f)[0].upper()):
            de[solo_codigo(n)].add(d["proveedor"])
    return max(de, key=lambda n: len(de[n]))


def cliente():
    """Nombre y NIF de quien recibe las facturas; el nombre, en un fichero fuera del repositorio."""
    f = SALIDA / "cliente.txt"
    return f"{f.read_text().strip() if f.exists() else ''} (NIF {nif_propio()})".strip()


def verificadas():
    """{id: [total, número]} leídos a mano en la factura cuando el asiento dice otra cosa (gasto deducido en parte,
    adjunto de otro mes…)."""
    f = SALIDA / "verificadas.json"
    return json.loads(f.read_text()) if f.exists() else {}


def juzgar(r, fichas=None):
    """Vuelve a comprobar una lectura guardada: cambiar las reglas no obliga a releer."""
    t, _ = texto_guardado(Path(r["f"]))
    real, numero = verificadas().get(r["asiento"]["id_tugesto"]) or (r["asiento"]["total"], r["asiento"]["num"])
    real, reglas = abs(real), r.get("por") == "reglas"
    if reglas:
        r["leido"] = reconocer.leer(t, nif_propio(), cliente(), fichas)
    d = r["leido"] = arreglar(r["leido"], t, nif_propio()) if r["leido"] else None
    c = arreglar(r["contraste"], t, nif_propio()) if r.get("contraste") else None
    if fichas and d:
        d = r["leido"] = fichas.completar(d)
        c = c and fichas.completar(c)
    if d and es_tique(d, t, nif_propio(), r["origen"] == "escaneo"):  # como en la bandeja: sin el NIF del cliente, su IVA no se deduce
        d = r["leido"] = {**d, "tique": True}
    r["bien_total"] = d is not None and abs(abs(importe(d["total"]) or 0) - real) < 0.015
    r["bien_numero"] = d is not None and solo_codigo(d["numero_factura"]) == solo_codigo(numero)
    r["asiento_en_pdf"] = any(abs(abs(v) - real) < 0.015 for v in importes(t))
    r["motivos"] = motivos(d, t, nif_propio(), r.get("visto", False), c, fichas, cliente(), reglas) if d else ["no se pudo leer"]
    if reglas and r["origen"] == "escaneo":
        r["motivos"].append(UNA_LECTURA)
    return r


def fichas_de(fichero):
    """Como si una persona hubiera revisado ese lote (un fichero de lecturas, o la lista): se aprende lo que coincide con la factura de verdad."""
    fichas = Fichas()
    rs = fichero if isinstance(fichero, list) else [json.loads(l) for l in fichero.read_text().splitlines()] if fichero.exists() else []
    for r in map(juzgar, rs):
        if r["bien_total"] and r["bien_numero"] and nif_valido(solo_codigo_nif(r["leido"]["nif_emisor"])):
            fichas.aprender(r["leido"], texto_guardado(Path(r["f"]))[0])
    return fichas


def por_reglas(nombre):
    """Las de ese lote sin ningún modelo, sin guardar nada: no cuesta leerlas otra vez."""
    rs = []
    for f, d in lote(nombre):
        t, origen = texto_guardado(f)
        if origen != "ilegible":
            t0 = time.time()
            reconocer.leer(t, nif_propio(), cliente())
            rs.append({"f": str(f), "asiento": d, "origen": origen, "leido": None, "por": "reglas", "s": time.time() - t0})
    return rs


def gastado():
    return sum(json.loads(l).get("coste", 0) for f in SALIDA.glob("*.jsonl") for l in f.read_text().splitlines())


def resumen(rs):
    if any("coste" in r for r in rs):
        print(f"coste {sum(r.get('coste', 0) for r in rs):.3f} $ · errores {sum('error' in r for r in rs)}")
    for o in ("texto", "escaneo"):
        x = [r for r in rs if r["origen"] == o]
        if not x:
            continue
        solas = [r for r in x if not r["motivos"]]
        print(f"{o:8} n={len(x)} total={sum(r['bien_total'] for r in x)} número={sum(r['bien_numero'] for r in x)}"
              f" | pasan solas={len(solas)}, con total distinto al asiento={sum(not r['bien_total'] for r in solas)}"
              f", con número distinto={sum(not r['bien_numero'] for r in solas)}"
              f" | mediana {sorted(r['s'] for r in x)[len(x) // 2]:.1f} s")
        for m, n in collections.Counter(re.sub(r"\d[\d.]* %", "N %", m) for r in x for m in r["motivos"]).most_common():
            print(f"         {n:3} {m}")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("nombre"), a.add_argument("--modelo", default="qwen3.5:4b"), a.add_argument("--lote", default="ajuste")
    a.add_argument("--origen"), a.add_argument("--ver", action="store_true"), a.add_argument("--repasar", action="store_true")
    a.add_argument("--como-leer", action="store_true", help="modelo local leyendo como la orden `leer --local`")
    a.add_argument("--tope", type=float, default=3.0, help="dólares, sumando todas las mediciones guardadas")
    a = a.parse_args()
    if a.modelo.startswith("claude-"):
        from facturas import leer_claude
    os.umask(0o077)
    SALIDA.mkdir(parents=True, exist_ok=True)
    if a.modelo == "reglas":
        rs = [r for r in por_reglas(a.lote) if a.origen in (None, r["origen"])]
        print(a.lote, "sin modelo")
        resumen([juzgar(dict(r)) for r in rs])
        print("— con las fichas aprendidas del otro lote:")
        fichas = fichas_de(por_reglas("examen" if a.lote == "ajuste" else "ajuste"))
        return resumen([juzgar(r, fichas) for r in rs])
    fichero = SALIDA / f"{a.lote}-{a.nombre}.jsonl"
    hechas = {r["f"]: r for r in map(json.loads, fichero.read_text().splitlines())} if fichero.exists() else {}
    if not a.repasar:
        with fichero.open("a") as salida:
            for f, d in lote(a.lote):
                t, origen = texto_guardado(f)
                if str(f) in hechas or origen == "ilegible" or (a.origen and a.origen != origen):
                    continue
                if gastado() >= a.tope:
                    raise SystemExit(f"Parado: gastados {gastado():.2f} $ de {a.tope} $")
                r, t0 = {"f": str(f), "asiento": d, "origen": origen, "leido": None}, time.time()
                try:
                    if a.modelo.startswith("claude-"):
                        r.update(leer_claude.leer_factura(f, t, origen, a.modelo, cliente(), nif_propio()))
                    elif a.como_leer:  # lo mismo que hace `leer --local`
                        r.update(leer_factura(f, t, origen, a.modelo, cliente(), nif_propio(), preparar(a.modelo)))
                    else:
                        r["leido"] = leer(t, a.modelo, f if a.ver else None, cliente())
                except (OSError, ValueError, KeyError) as e:
                    r["error"] = type(e).__name__
                r["s"] = time.time() - t0
                hechas[str(f)] = r
                print(json.dumps(r, ensure_ascii=False), file=salida, flush=True)
    print(a.lote, a.nombre)
    resumen([juzgar(r) for r in hechas.values()])
    vecino = SALIDA / f"{'examen' if a.lote == 'ajuste' else 'ajuste'}-{a.nombre}.jsonl"
    if vecino.exists():
        print("— con las fichas aprendidas del otro lote:")
        fichas = fichas_de(vecino)
        resumen([juzgar(json.loads(l), fichas) for l in fichero.read_text().splitlines()])


if __name__ == "__main__":
    main()
