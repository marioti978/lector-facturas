"""Monta los perfiles de prueba (tests/casos/) y deja en una carpeta los ficheros que se pueden validar en la sede de la AEAT sin presentar
nada: libros registro del 4T (IVA e IRPF), ficheros del 347, el 190 y el 180 y los del 349 de cada trimestre que los tenga.

    .venv/bin/python scripts/casos_para_sede.py CARPETA [perfil…]

Todo inventado. Dónde se validan: libros, en el «Servicio de validación de ficheros de LLR» (www2.agenciatributaria.gob.es/wlpl/PACM-SERV/
validarLLRs.html); 347, 190, 180 y 349, en la presentación mediante fichero de cada modelo, con «Validar» y sin «Firmar y enviar»."""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests" / "casos")]
PERFILES = ("profesional", "bar", "recargo", "ue_verifactu", "sociedad", "local_sin_retencion", "exento", "campo", "comunidad", "prorrata", "caja", "normal", "obra",
            "taller", "modulos_transporte", "importa")
# para el 190 y el 180: lo que se escribe a mano de cada uno (vale para un empleado, un profesional y quien alquila el local)
PERCEPTOR = {"nombre": "Inventado Ejemplo, Persona", "nace": "1985", "situacion": "3", "contrato": "1", "hijos_medias": "2015, 2025", "gastos": "850,00",
             "inmueble": "1", "catastral": "9872023VH5797S0001WX", "via_tipo": "Calle", "via": "Inventada", "numero": "3", "local_provincia": "28",
             "municipio": "Madrid", "cp": "28001"}


def main(salida, perfiles):
    from facturas.bandeja import Bandeja
    from facturas.cuentas import fichero_informativa, ficheros, guardar_terceros
    from facturas.terceros import propuestas
    from medicion.casos import _modulo

    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "productor.json").write_text(
            json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"})
        )
        os.environ.update(
            FACTURAS_MAQUINA=d, FACTURAS_PRODUCTOR=str(Path(d) / "productor.json")
        )
        for nombre in perfiles:
            carpeta = Path(d) / nombre
            _modulo(nombre).crear(carpeta)
            b = Bandeja(carpeta)
            año = json.loads(
                (RAIZ / "tests" / "casos" / nombre / "esperado.json").read_text()
            )["año"]
            # para el 347: un declarante de contacto y la provincia de cada tercero (la propuesta del programa, o Madrid si no hay)
            from facturas.cuentas import anual

            del_año = anual(b, año)
            terceros = del_año["347"]
            sugeridas = propuestas(b.para_provincias())
            guardar_terceros(
                b,
                b.terceros["version"],
                {t["nif"]: sugeridas.get(t["nif"]) or "28" for t in terceros},
                {
                    # una persona, «Apellidos, Nombre» (sin eso no se hacen los ficheros de los modelos); una entidad, su nombre
                    "nombre": b.negocio["nombre"] if b.negocio["nif"][0].isalpha() else "Inventado Ejemplo, Persona",
                    "telefono": "600000000",
                    "contacto": "Persona Inventada",
                    **({"representante": "Persona Inventada", "nif_representante": "00000001R"} if del_año["184"] else {}),
                },
                perceptores={f["nif"]: PERCEPTOR | {"provincia": sugeridas.get(f["nif"]) or "28"} for f in del_año["190"] if f["nif"]},
                año=año,
            )
            hechos = []
            for t in (1, 2, 3, 4):
                _, f = ficheros(b, año, t)
                hechos += [
                    x
                    for x in f
                    if x.suffix == ".349" or x.suffix == ".txt"  # los de los modelos (303, 130, 111, 115), para importarlos en la sede
                    or (t == 4 and x.name.startswith(str(año)) and x.suffix == ".xlsx")
                ]
            faltan = []
            for modelo in ("347", "190", "180", "184"):
                f, mal = fichero_informativa(b, año, modelo)
                hechos += [f] if f else []
                faltan += [f"{modelo}: {' '.join(mal)}"] if mal else []
            destino = salida / nombre
            destino.mkdir(exist_ok=True)
            for f in hechos:
                shutil.copy2(f, destino / f.name)
            print(
                f"{nombre}: {', '.join(sorted(f.name for f in hechos))}"
                + (f" ({'; '.join(faltan)})" if faltan else "")
            )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:] or PERFILES)
