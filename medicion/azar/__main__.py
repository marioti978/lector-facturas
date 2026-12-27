import argparse
import multiprocessing
import sys
from pathlib import Path

from . import banco, cierres, copias, corregir, emitir, entradas, estropear, lecturas, negocios, teclado
from .comun import correr
from .mundo import AÑO, libros, montar

QUE = {"negocios": negocios.revisar, "dos": negocios.dos, "cierres": cierres.revisar, "corregir": corregir.revisar, "lecturas": lecturas.revisar, "banco": banco.revisar, "emitir": emitir.revisar, "copias": copias.revisar, "teclado": teclado.revisar,
       "entradas": entradas.revisar, "estropear": estropear.revisar}
a = argparse.ArgumentParser(prog="python -m medicion.azar")
ordenes = a.add_subparsers(dest="que", required=True)
for x in QUE:
    o = ordenes.add_parser(x)
    o.add_argument("desde", type=int), o.add_argument("hasta", type=int), o.add_argument("--procesos", type=int, default=5)
    o.add_argument("--solo", nargs="*", default=()), o.add_argument("--clase"), o.add_argument("--ver", action="store_true")
    if x in ("negocios", "cierres"):
        o.add_argument("--año", type=int, default=AÑO)
o = ordenes.add_parser("montar", help="deja hecha la carpeta del negocio de una semilla, para abrirla")
o.add_argument("semilla", type=int), o.add_argument("carpeta", type=Path)
o = ordenes.add_parser("libros", help="los libros del año de muchos, para scripts/validar_libros_aeat.py")
o.add_argument("desde", type=int), o.add_argument("hasta", type=int), o.add_argument("carpeta", type=Path)


def main():
    x = a.parse_args()
    if x.que == "montar":
        m = montar(x.semilla, x.carpeta)
        print(m.clase, m.datos)
        return 0
    if x.que == "libros":
        with multiprocessing.Pool(5) as p:
            print(*p.imap(libros, [(s, x.carpeta) for s in range(x.desde, x.hasta)]), sep="\n")
        return 0
    n, notas = correr(QUE[x.que], x.desde, x.hasta, x.procesos, x.ver, solo=x.solo, clase=x.clase, **({"año": x.año} if x.que in ("negocios", "cierres") else {}))
    for k, v in notas.most_common(30):
        print(f"  {v:5d} {k}")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
