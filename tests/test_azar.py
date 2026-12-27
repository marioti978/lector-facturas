"""Unos pocos negocios inventados al azar por cada comprobación de `medicion.azar`, para que siga funcionando y no se escape lo gordo. Las de verdad son
con cientos de semillas: `python -m medicion.azar negocios 1 300`."""

import shutil

import pytest

from medicion.azar import banco, cierres, copias, corregir, emitir, entradas, estropear, lecturas, negocios, teclado
from medicion.azar.comun import aparte, uno
from medicion.azar.mundo import montar

HACEN_FALTA = ("xmllint", "xmlsec1", "openssl", "pdftotext", "pdftoppm", "zbarimg")


@pytest.mark.parametrize("revisar, semillas, opciones", [(negocios.revisar, 6, {}), (negocios.dos, 4, {}), (cierres.revisar, 6, {}), (corregir.revisar, 6, {}), (lecturas.revisar, 40, {}), (banco.revisar, 8, {}),
                                                         (copias.revisar, 6, {}), (teclado.revisar, 3, {"pasos": 25}), (entradas.revisar, 1, {}), (estropear.revisar, 2, {})],
                         ids=["negocios", "dos", "cierres", "corregir", "lecturas", "banco", "copias", "teclado", "entradas", "estropear"])
def test_todo_cuadra(revisar, semillas, opciones):
    for semilla in range(1, semillas + 1):
        _, mal, _ = uno(revisar, semilla, **opciones)
        assert not mal, f"semilla {semilla}: {mal[:3]}"


@pytest.mark.skipif(not all(shutil.which(x) for x in HACEN_FALTA), reason=f"hacen falta {', '.join(HACEN_FALTA)}")
def test_lo_emitido_dice_lo_mismo_en_todas_partes():
    for semilla in range(1, 5):
        _, mal, notas = uno(emitir.revisar, semilla)
        assert not mal and notas["Facturae"], f"semilla {semilla}: {mal[:3]}"


def test_la_misma_semilla_da_el_mismo_negocio():
    from facturas import cuentas

    def lo_que_sale():
        with aparte() as d:
            m = montar(7, d / "carpeta")
            return m.clase, m.datos, [{k: v for k, v in i.items() if k != "id"} for i in cuentas.preparar(m.b, m.año, 4)["ingresos"]]

    assert lo_que_sale() == lo_que_sale()
