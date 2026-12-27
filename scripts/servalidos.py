"""Los ficheros de los modelos de los perfiles de prueba, listos para el servicio de validación de la AEAT (ServaliDos), y su envío.

    .venv/bin/python scripts/servalidos.py preparar CARPETA [--declarante-de CARPETA_REAL] [--al-azar 300] [--orden 2026]
    .venv/bin/python scripts/servalidos.py validar CARPETA

`preparar` monta los perfiles (inventados) y deja en CARPETA los ficheros de cada caso, comprobados aquí: cada uno se vuelve a leer con
su diseño (`ficheros_aeat.leer`) y sus casillas tienen que ser las del programa. `validar` los manda a ServaliDos (entorno de pruebas,
sin certificado; no presenta nada; abre los días laborables de 8 a 15 h) y deja el borrador en PDF de los que pasan y un resumen.

Con NIF inventados, la AEAT contesta «Declarante no identificado»: el resumen lo separa del resto (es lo único que debe salir). Con
`--declarante-de` se usan el NIF y el nombre ante Hacienda del negocio de esa carpeta (solo se leen), para que la AEAT lo identifique.

`--al-azar N`: además, de N negocios inventados (`medicion.azar`), los ficheros que hagan falta para que entre todos salgan todas las casillas
y marcas que el programa rellena: lo que no sale en ningún perfil (compras a agricultores, facturas que no pagan…) también se comprueba. Y los de
corregir lo ya presentado: rectificativas del 303 y complementarias de los demás.

`--orden AÑO`: además, el 131 y el 303 de cada actividad de la Orden de módulos de ese año, abierta todo el año, de temporada y a medias: el formulario
de Hacienda lleva sus propias tablas y rehace las cuentas, y tiene que salir lo mismo que aquí.

Casos: prorrata (4T: regularizaciones 43 y 44), criterio de caja (1T y 4T: marcas e informativas), módulos del bar (2T y 4T), del
transporte (1T, 3T del cese y 4T) y del bar como actividad de temporada (1T sin abrir, 2T y 4T): 131 con su página de actividad y 303
del régimen simplificado; el del 4T, con la página 04 del exonerado del 390), SII desde
enero (303 de enero, mayo y diciembre, este con la página 04), quien solo alquila un local (303 del 4T con la página 04), el 390 del
año (periodo 0A) del bar, del criterio de caja, de la prorrata y de una sociedad con su representante, y la devolución del IVA al
acabar el año (303 del 4T «a devolver» con su cuenta y su 390), el 309 de quien está en recargo y compra en la UE y las importaciones
(32 a 35 del 303 y su 390)."""

import json
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests" / "casos")]
# (caso, perfil, trimestres, datos que se añaden a los del perfil, periodos que se mandan: None = todos los del trimestre)
CASOS = (
    ("prorrata", "prorrata", (4,), {}, None),
    ("caja", "caja", (1, 4), {}, None),
    ("modulos_bar", "modulos_bar", (2, 4), {}, None),  # alta el 1 de abril: el 2T, con sus bienes de inversión
    ("modulos_transporte", "modulos_transporte", (1, 3, 4), {}, None),  # cese el 30 de septiembre: el 3T a cuenta y el 4T liquida el año
    # el bar como actividad de temporada: 120 días (110 el año anterior), ninguno en el 1T y 20 en el 4T, con las mesas por días
    ("temporada", "modulos_bar", (1, 2, 4), {"modulos": {
        "alta": "", "temporada": "120", "dias_antes": "110", "dias1": "0", "dias2": "30", "dias3": "70", "dias4": "20", "mesas_capacidad": "6x4",
        "enero": {"personal no asalariado": "1", "personal asalariado": "1", "potencia electrica": "10", "mesas": "1,80", "longitud barra": "8"},
        "media": {"personal no asalariado": "1", "personal asalariado": "1", "potencia electrica": "10", "longitud barra": "8"}}}, None),
    ("sii", "normal", (1, 2, 4), {"sii": "1"}, {"01", "05", "12"}),
    ("alquiler", "profesional", (4,), {"epigrafe": "861.2", "actividad": "A01"}, {"4T"}),
    ("bar", "bar", (), {}, None),
    ("sociedad", "sociedad", (), {}, None),
    # con la cuenta de la devolución escrita: el 303 del 4T pide devolver todo el saldo (tipo «D», 78 = 110) y el 390 lo da en la 98
    ("devolucion", "normal", (4,), {"devolucion": "ES9121000418450200051332"}, {"4T"}),
    # una comunidad de bienes: su 303 y su 115, con su representante, y el 130 de cada uno de los que la forman, con su NIF
    ("comunidad", "comunidad", (1, 4), {}, None),
    # el 130 de lo agrario (apartado II), el de quien solo lo presenta a mitad de año, con la rebaja por la vivienda (16), y esa misma en el 131 (12)
    ("campo", "campo", (3, 4), {}, None),
    ("exento", "exento", (2, 4), {}, None),
    ("vivienda", "modulos_bar", (2,), {"vivienda": "si"}, None),
    # inversión del sujeto pasivo: la 122 de lo que factura, la 12 y la 13 de lo que subcontrata y de un programa de fuera, y su 390 (125 y 523)
    ("obra", "obra", (1, 2, 4), {}, None),
    # vende dos bienes usados: fuera del 130 y del volumen de operaciones del 390 (106)
    ("taller", "taller", (2, 4), {}, None),
    # lo que compra en la UE sin presentar el 303: el 309, con su recargo
    ("recargo", "recargo", (2,), {}, None),
    ("importa", "importa", (1, 2, 3, 4), {}, None),
)
ANUALES = ("bar", "caja", "prorrata", "sociedad", "devolucion", "comunidad", "obra", "taller", "importa")  # de estos casos, también el 390
NO_IDENTIFICADO = re.compile(
    r"(declarante|declarado|n\.?i\.?f\.?|titular).{0,40}(no (es )?identificad|no consta|no est[aá] (dado de alta|identificad))",
    re.I,
)


def preparar(salida, declarante_de=None, al_azar=0, orden=0, solo_orden=False, vez=0):
    import comun
    from facturas import ficheros_aeat as F
    from facturas.bandeja import Bandeja
    from facturas.cuentas import anual, guardar_terceros
    from facturas.cuentas import preparar as preparar_trimestre
    from medicion.casos import _modulo

    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    real = None
    if declarante_de:
        r = Bandeja(Path(declarante_de))
        real = {
            "nif": r.negocio["nif"],
            "nombre": r.terceros["declarante"].get("nombre") or r.negocio["nombre"],
        }
    lista = []
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "productor.json").write_text(
            json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"})
        )
        os.environ.update(
            FACTURAS_MAQUINA=d, FACTURAS_PRODUCTOR=str(Path(d) / "productor.json")
        )
        for caso, perfil, trimestres, extra, periodos in [] if solo_orden else CASOS:
            carpeta = Path(d) / caso
            terminar = comun.Caso.terminar

            def con_extra(self, terminar=terminar, extra=extra):
                self.datos = self.datos | {k: v for k, v in extra.items() if k != "modulos"}
                if "modulos" in extra:  # los datos de «Módulos» que cambian
                    self.modulos = self.modulos | extra["modulos"]
                return terminar(self)

            comun.Caso.terminar = con_extra
            try:
                _modulo(perfil).crear(carpeta)
            finally:
                comun.Caso.terminar = terminar
            b = Bandeja(carpeta)
            año = json.loads(
                (RAIZ / "tests" / "casos" / perfil / "esperado.json").read_text()
            )["año"]
            if real:
                b.negocio = b.negocio | {"nif": real["nif"]}
            apellidos = b.negocio["nombre"].split()
            datos = preparar_trimestre(b, año, 1)["datos"]
            sociedad = bool(datos.get("sociedad") or datos.get("atribucion"))  # con su nombre y su representante
            nombre = (
                real["nombre"]
                if real
                else b.negocio["nombre"]
                if sociedad
                else f"{' '.join(apellidos[1:]) or 'Inventada'}, {apellidos[0]}"
            )  # «Apellidos, Nombre»; una sociedad, su razón social
            guardar_terceros(
                b,
                b.terceros["version"],
                {},
                {
                    "nombre": nombre,
                    "telefono": "600000000",
                    "contacto": "Persona Inventada",
                    "cnae": "8621",  # con prorrata, el 390 no sale sin él (de la CNAE-2025: con el 5610 de la de 2009, «CNAE incorrecto»)
                }
                | ({"representante": "Persona Inventada", "nif_representante": "00000001R"} if sociedad else {}),
            )
            if caso in ANUALES:  # el 390: lo leído con su diseño tiene que ser lo calculado
                f, problemas = F.escribir_anual(b, año)
                for x in problemas:
                    print(f"{caso} 390: ojo: {x}")
                if f is None:
                    sys.exit(f"{caso}: no sale el 390.")
                texto = f.read_bytes().decode("iso-8859-15")
                _, casillas = F.leer(texto, "390", año)
                for k, v in anual(b, año)["390"].items():
                    if k.isdigit() and k not in ("84", "115", "116") and abs(casillas.get(k, 0) - v) > 0.005:
                        sys.exit(f"{caso} 390: la casilla {k} del fichero ({casillas.get(k)}) no es la calculada ({v}).")
                destino = salida / caso / f.name
                destino.parent.mkdir(exist_ok=True)
                destino.write_bytes(f.read_bytes())
                lista.append({"caso": caso, "modelo": "390", "año": año, "periodo": "0A", "fichero": str(destino), "casillas": len(casillas)})
                print(f"{caso}: {destino.name} (390 0A, {len(texto)} caracteres, {len(casillas)} casillas leídas)")
            for t in trimestres:
                hechos, problemas = F.escribir(b, año, t)
                for x in problemas:
                    print(f"{caso} {t}T: ojo: {x}")
                for clave, f in hechos:
                    modelo, periodo, _ = F.partes_clave(clave, t)
                    if periodos and periodo not in periodos:
                        continue
                    texto = f.read_bytes().decode("iso-8859-15")
                    _, casillas = F.leer(
                        texto, modelo, año
                    )  # ida y vuelta con el diseño: que se lea lo que se ha escrito
                    # y que lo leído sea lo calculado a mano en el perfil (las casillas con número; las letras del simplificado, no)
                    esperado = json.loads(
                        (
                            RAIZ / "tests" / "casos" / perfil / "esperado.json"
                        ).read_text()
                    ).get("303", {})
                    if modelo == "303" and periodo.endswith("T") and not extra:
                        for k, v in esperado.get(periodo[0], {}).items():
                            if (
                                k.isdigit()
                                and abs(
                                    (casillas.get(k, casillas.get(k.lstrip("0"))) or 0)
                                    - v
                                )
                                > 0.005
                            ):
                                sys.exit(
                                    f"{caso} {periodo}: la casilla {k} del fichero no es la calculada a mano ({v})."
                                )
                    destino = salida / caso / f.name
                    destino.parent.mkdir(exist_ok=True)
                    destino.write_bytes(f.read_bytes())
                    lista.append(
                        {
                            "caso": caso,
                            "modelo": modelo,
                            "año": año,
                            "periodo": periodo,
                            "fichero": str(destino),
                            "casillas": len(casillas),
                        }
                    )
                    print(
                        f"{caso}: {destino.name} ({modelo} {periodo}, {len(texto)} caracteres, {len(casillas)} casillas leídas)"
                    )

    def guarda(suyos):
        for x in suyos:
            destino = salida / x["caso"] / x["nombre"]
            destino.parent.mkdir(exist_ok=True)
            destino.write_bytes(x["texto"].encode("iso-8859-15"))
            lista.append({k: x[k] for k in ("caso", "modelo", "año", "periodo")} | {"fichero": str(destino), "casillas": len(x["lleva"])})
    if al_azar:
        from medicion.azar.sede import los_justos

        suyos, faltan = los_justos(al_azar)
        guarda(suyos)
        print(f"al azar: {len(suyos)} ficheros de {al_azar} negocios, con {len(set().union(*(x['lleva'] for x in suyos)))} casillas y marcas distintas"
              + (f" ({faltan} se quedan fuera)" if faltan else ""))
    if orden:
        from medicion.azar.sede import todas_las_actividades

        suyos, problemas = todas_las_actividades(orden, vez)
        guarda(suyos)
        # el mismo aviso sale en muchas actividades: una vez, sin sus números, y en cuántas
        iguales = Counter(re.sub(r"\d[\d.,]*", "N", x.partition(": ")[2] or x) for x in problemas)
        print("\n".join(f"orden: ojo ({n} veces): {x}" for x, n in iguales.most_common()), f"\norden de {orden}: {len(suyos)} ficheros")
    (salida / "lista.json").write_text(json.dumps(lista, ensure_ascii=False, indent=1))
    print(f"{len(lista)} ficheros en {salida}. Un día laborable de 8 a 15 h: scripts/servalidos.py validar {salida}")


def validar(salida, a_la_vez=3):
    """Unos pocos a la vez, que cada uno espera su respuesta. En el resumen, en el orden de la lista."""
    from concurrent.futures import ThreadPoolExecutor

    from facturas import ficheros_aeat as F

    def uno(x):
        f, nombre = Path(x["fichero"]), f"{x['caso']} {x['modelo']} {x['periodo']}"
        try:
            ok, pdf, mensajes = F.validar(f.read_bytes().decode("iso-8859-15"), x["modelo"], x["año"], x["periodo"])
        except OSError as e:
            return "mal", f"{nombre}: la AEAT no responde ({e}). Abre los días laborables de 8 a 15 h."
        if ok:
            f.with_name(f"{f.stem} borrador AEAT.pdf").write_bytes(pdf)
            return "bien", f"{nombre}: bien" + (f" (avisos: {'; '.join(map(str, mensajes))})" if mensajes else "")
        if otros := [m for m in mensajes if not NO_IDENTIFICADO.search(str(m))]:
            return "mal", f"{nombre}: ERRORES: {' | '.join(map(str, otros))}"
        return "nif", f"{nombre}: formato bien; solo «declarante no identificado» (NIF inventado)"

    salida = Path(salida)
    lista = json.loads((salida / "lista.json").read_text())
    with ThreadPoolExecutor(a_la_vez) as p:
        dicho = list(p.map(uno, lista))
    cuantos = {k: sum(1 for x, _ in dicho if x == k) for k in ("bien", "nif", "mal")}
    total = f"{cuantos['bien']} bien, {cuantos['nif']} solo con el NIF inventado, {cuantos['mal']} con errores, de {len(lista)}"
    resumen = [x for _, x in dicho]
    (salida / "resumen.txt").write_text("\n".join(resumen + ["", total]) + "\n")
    print("\n".join(resumen), "", total, sep="\n")


if __name__ == "__main__":
    import argparse

    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    s = a.add_subparsers(dest="orden", required=True)
    p = s.add_parser("preparar")
    p.add_argument("carpeta")
    p.add_argument("--declarante-de")
    p.add_argument("--al-azar", type=int, default=0, metavar="N", help="también los de N negocios inventados")
    p.add_argument("--orden", type=int, default=0, metavar="AÑO", dest="de_modulos", help="también los de todas las actividades de la Orden de módulos de ese año")
    p.add_argument("--solo-orden", action="store_true", help="solo los de la Orden, sin los perfiles")
    p.add_argument("--vez", type=int, default=0, metavar="N", help="los de la Orden, con otros números")
    v = s.add_parser("validar")
    v.add_argument("carpeta")
    a = a.parse_args()
    preparar(a.carpeta, a.declarante_de, a.al_azar, a.de_modulos, a.solo_orden, a.vez) if a.orden == "preparar" else validar(a.carpeta)
