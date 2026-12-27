"""Lee la Orden de módulos del BOE (el PDF, con `pdftotext`) y escribe las tablas del anexo II en `facturas/modulos/<año>.json`.

Uso: python scripts/modulos_orden.py orden.pdf 2026 "Orden HAC/1425/2025 (BOE-A-2025-25272)"

Sale, por epígrafe del IAE: la actividad, los módulos del IRPF (rendimiento anual por unidad antes de amortización), los del IVA
(cuota devengada anual por unidad), la cuota mínima del IVA, el porcentaje del ingreso a cuenta, la cuantía del índice de exceso y
la «magnitud específica» (art. 3.1.d: con más personas o vehículos que esos, al año siguiente ya no se puede estar en módulos).
Lo que no se entiende se dice al final: esas actividades no se usan hasta mirarlas a mano.
"""

import json
import re
import sys
import unicodedata
from pathlib import Path

RUIDO = re.compile(r"BOLETÍN OFICIAL DEL ESTADO|cve: BOE|Verificable en|^Núm\. \d+ ")
FILA = re.compile(r"^\s{4,20}(\d{1,2})\s{2,}(.*?)\s{2,}([\d.]+[,.]\d{2})\s*$")
EPIGRAFE = re.compile(r"Epígrafes? I\.A\.E\.:?\s*(.+?)\s*$")


def numero(s):
    if "," not in s and re.fullmatch(r"\d{1,3}(\.\d{3})*\.\d{2}", s):  # errata del BOE: «11.998.85»
        s = s[:-3].replace(".", "") + "," + s[-2:]
    return float(s.replace(".", "").replace(",", "."))


def llano(s):
    s = unicodedata.normalize("NFD", s.lower())
    return re.sub(
        r"[^a-z0-9]+", " ", "".join(c for c in s if not unicodedata.combining(c))
    ).strip()


def tablas(lineas, desde, hasta):
    """{epígrafe: {"actividad", "clase": irpf|iva, "modulos": [[n, definición, unidad, importe]], "minima"}} entre esas líneas."""
    sale, actual, texto, actividad = {}, None, [], []
    i = desde
    while i < hasta:
        l = lineas[i]
        if RUIDO.search(l) or not l.strip():
            i += 1
            continue
        if l.strip().startswith("Actividad:"):
            actividad, i = [l.strip()[len("Actividad:") :].strip()], i + 1
            while i < hasta and lineas[i].strip() and not EPIGRAFE.search(lineas[i]):
                actividad.append(lineas[i].strip())
                i += 1
            continue
        if m := EPIGRAFE.search(l):
            clase = None
            for j in range(i + 1, min(i + 8, hasta)):
                if "Rendimiento anual" in lineas[j]:
                    clase = "irpf"
                elif "Cuota devengada anual" in lineas[j]:
                    clase = "iva"
            actual = {
                "epigrafe": re.sub(r",\s*", ", ", m[1]),
                "actividad": " ".join(actividad),
                "clase": clase,
                "modulos": [],
                "numeros": [],  # todas las cifras que hay en el bloque, para cotejar
            }
            sale.setdefault((actual["epigrafe"], clase), []).append(actual)  # un epígrafe puede tener varias actividades
            texto = []
            i += 1
            continue
        if actual is not None:
            s = l.strip()
            if "Módulo" in l and "Definición" in l and "Unidad" in l:  # la cabecera dice dónde están las columnas (cambia cada año)
                m_, d_, u_ = l.index("Módulo"), l.index("Definición"), l.index("Unidad")
                actual["columnas"] = (m_ + 4, (d_ + u_) // 2)
                i += 1
                continue
            if not s.startswith(("Nota", "nota", "Cuota mínima")) and (c := re.search(r"\s([\d.]+[,.]\d{2})\s*$", l)):
                actual["numeros"].append(numero(c[1]))
            if (
                s.startswith(("Nota", "Cuota mínima"))
                or s.startswith("(")
                and actual["modulos"]
            ):
                if mm := re.search(
                    r"Cuota mínima por operaciones corrientes:\s*(\d+(?:,\d+)?)\s*%", s
                ):
                    actual["minima"] = numero(mm[1])
                i += 1  # una nota no acaba la tabla: a veces sigue en la página siguiente
                continue
            if f := FILA.match(l):
                partes = re.split(r"\s{2,}", f[2].strip())
                definicion, unidad = (
                    (" ".join(partes[:-1]), partes[-1])
                    if len(partes) > 1
                    else (partes[0], "")
                )
                if len(partes) == 1 and texto:  # la definición va en las líneas de alrededor: lo de la fila es la unidad
                    definicion, unidad = "", partes[0]
                if not unidad and (u := re.search(r"\s(Euros?\.?)(\s|$)", definicion)):
                    # la unidad se pega a la definición
                    definicion, unidad = (definicion[: u.start()] + " " + definicion[u.end():]).strip(), u[1]
                actual["modulos"].append(
                    [
                        int(f[1]),
                        " ".join(texto + [definicion]).strip(),
                        unidad,
                        numero(f[3]),
                    ]
                )
                texto = []
            elif (actual.get("columnas", (15, 50))[0] <= len(l) - len(l.lstrip()) < actual.get("columnas", (15, 50))[1]) and not re.search(
                # una línea de la definición partida (más a la izquierda, las notas; más a la derecha, la unidad partida)
                r"Módulo|Definición|Unidad|Euros|^\s*–\s*$|antes de amortización|por unidad|Cuota devengada anual|Rendimiento anual",
                l,
            ):
                if s.endswith(".") and actual["modulos"] and not texto:
                    actual["modulos"][-1][1] = (
                        actual["modulos"][-1][1] + " " + s
                    ).strip()
                else:
                    texto.append(s)
        i += 1
    return sale


def porcentajes(lineas, cabecera):
    """{epígrafe: [(actividad, porcentaje)]} de la tabla de ingresos a cuenta (la que sigue a `cabecera`)."""
    sale, i = {}, next(i for i, l in enumerate(lineas) if cabecera in l)
    for l in lineas[i:]:
        if "ANEXO III" in l:
            break
        if m := re.match(
            r"^\s{2,16}(\d{3}(?:\.\d)?(?:(?:,| y) ?\d{1,3}(?:\.\d)?)*)\s+(\D.*?)\s(\d+)\s*$", l
        ):
            sale.setdefault(re.sub(r",\s*", ", ", m[1].strip()), []).append((m[2].strip(), int(m[3])))
    return sale


def excesos(crudo):
    """[(actividad llana, cuantía)] de la tabla del índice corrector de exceso, del texto sin maquetar (`pdftotext -raw`), donde cada
    actividad acaba en su cuantía."""
    i = crudo.index("Índice corrector de exceso")
    tabla = crudo[i:crudo.index("Índice corrector por inicio", i)]
    sale, nombre = [], []
    for l in tabla.splitlines()[1:]:
        if RUIDO.search(l) or re.search(r"Verificable|^Actividad económica|^Cuantía|^–$|^Euros$|^Cuando|^índices|^las cuantías|^el índice", l):
            continue
        if m := re.match(r"^(.*?)\s*([\d.]+,\d{2})$", l.strip()):
            nombre.append(m[1])
            sale.append((llano(" ".join(nombre)), numero(m[2])))
            nombre = []
        else:
            nombre.append(l.strip())
    return sale


def magnitudes(crudo):
    """[(actividad llana, («personas» o «vehículos», cuántas))] de la tabla de magnitudes específicas (art. 3.1.d), del texto sin maquetar."""
    i = crudo.index("d) Magnitudes específicas")
    tabla, sale, nombre = crudo[i:crudo.index("A los efectos del método de estimación objetiva", i)], [], []
    for l in tabla.splitlines()[1:]:
        l = re.sub(r"^Verificable en https?://www\.boe\.es", "", l.strip())
        if RUIDO.search(l) or re.match(r"Actividad económica|Núm\. |día del año", l):  # «4 vehículos cualquier / día del año»
            continue
        if m := re.match(r"^(.*?)\s*(\d+) (personas empleadas|vehículos|bateas)\b", l):
            sale.append((llano(" ".join([*nombre, m[1]])), (m[3].split()[0], int(m[2]))))
            nombre = []
        else:
            nombre.append(l)
    return sale


def exceso_de(nombre, tabla):
    """La cuantía de la actividad de la tabla que más se parece por su nombre (en la tabla se escriben algo distinto)."""
    from difflib import SequenceMatcher

    nombre = llano(nombre)
    parecido, cuantia = max(((SequenceMatcher(None, nombre, k).ratio(), x) for k, x in tabla), default=(0, None))
    return cuantia if parecido >= 0.7 else None


def parecida(nombre, opciones):
    """De [(nombre, x)], la x del nombre que comparte más palabras (Jaccard: «mercancías» se parece más a «mercancías, excepto
    residuos» que a «residuos»)."""
    def jaccard(a, b):
        a, b = set(llano(a).split()), set(llano(b).split())
        return len(a & b) / len(a | b) if a | b else 0

    return max(opciones, key=lambda o: jaccard(nombre, o[0]))[1] if opciones else None


def main(pdf, año, norma):
    import subprocess

    def texto(*modo):
        return subprocess.run(["pdftotext", *modo, pdf, "-"], capture_output=True, text=True, check=True).stdout

    lineas = texto("-layout").splitlines()
    anexo2 = next(i for i, l in enumerate(lineas) if l.strip() == "ANEXO II")
    instrucciones = next(
        i
        for i, l in enumerate(lineas)
        if "instrucciones para la aplicación de los signos, índices o módulos" in l.lower()
        and i > anexo2
    )
    leido = tablas(lineas, anexo2, instrucciones)
    ingreso = porcentajes(
        lineas,
        "realizará, durante los veinte primeros días naturales de los meses de abril",
    )
    exceso, magnitud = excesos(texto("-raw")), magnitudes(texto("-raw"))
    actividades, malas = {}, []
    for epigrafe in dict.fromkeys(e for e, _ in leido):
        irpf, iva = leido.get((epigrafe, "irpf"), []), leido.get((epigrafe, "iva"), [])
        # «Comerciantes minoristas matriculados en el epígrafe X por …»: el IVA de un servicio accesorio (asar pollos, revelar fotos),
        # no el de la actividad, que va en recargo de equivalencia: es una actividad aparte
        accesorias = [x for x in iva if x["actividad"].startswith("Comerciantes minoristas matriculados")]
        iva = [x for x in iva if x not in accesorias]
        varias = len(irpf) > 1 or len(iva) > 1 or bool(accesorias and irpf)
        sueltas = [x for x in iva if not irpf] + accesorias
        for t in irpf + sueltas:
            clave = f"{epigrafe} ({t['actividad']})" if varias and (len(irpf) > 1 or t in sueltas) else epigrafe  # la misma actividad, por su nombre, en las dos tablas
            a = actividades.setdefault(clave, {"epigrafe": epigrafe, "actividad": t["actividad"]})
            pares = [("irpf", t if t in irpf else None), ("iva", t if t in sueltas else parecida(t["actividad"], [(x["actividad"], x) for x in iva]))]
            for clase, x in pares:
                if not x:
                    continue
                if not x["modulos"] or [m[0] for m in x["modulos"]] != list(range(1, len(x["modulos"]) + 1)):
                    malas.append(f"{clave} ({clase}): módulos {[m[0] for m in x['modulos']]}")
                    a["dudosa"] = True
                # la «Superficie del horno» va por cada 100 dm² (anexo II); la Orden de 2026 lo imprime de un modo que aquí se pierde
                a[clase] = [{"n": n, "definicion": d, "unidad": u or ("100 decímetros cuadrados." if d.rstrip(".").lower() == "superficie del horno" else ""),
                             "importe": v} for n, d, u, v in x["modulos"]]
                if [v for *_, v in x["modulos"]] != x["numeros"]:  # cotejo: lo leído, cifra a cifra, con todo lo que pone el bloque
                    malas.append(f"{clave} ({clase}): leído {[v for *_, v in x['modulos']]}, en el BOE {x['numeros']}")
                    a["dudosa"] = True
                if clase == "iva":
                    a["minima"] = x.get("minima")
                    a["ingreso_a_cuenta"] = parecida(x["actividad"], ingreso.get(epigrafe, []))
                    if a["minima"] is None or a["ingreso_a_cuenta"] is None:
                        malas.append(f"{clave}: falta la cuota mínima o el porcentaje del ingreso a cuenta")
                        a["dudosa"] = True
                else:
                    a["exceso"] = exceso_de(x["actividad"], exceso)
            if t in irpf:
                if m := exceso_de(t["actividad"], magnitud):
                    a[f"tope_{llano(m[0])}"] = m[1]
                else:
                    malas.append(f"{clave}: falta su magnitud específica")
    salida = Path(__file__).parent.parent / "facturas" / "modulos" / f"{año}.json"
    salida.write_text(
        json.dumps(
            {
                "año": int(año),
                "norma": norma,
                "reduccion": 5,
                "actividades": actividades,
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    print(f"{len(actividades)} actividades en {salida}")
    for m in malas:
        print("  ¿?", m)


if __name__ == "__main__":
    main(*sys.argv[1:4])
