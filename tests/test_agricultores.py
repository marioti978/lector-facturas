"""Lo comprado a quien está en el régimen especial de la agricultura, la ganadería y la pesca: en vez de IVA se le paga una compensación del
12 % (o del 10,5 %, ganado y pesca), que se deduce igual (arts. 130 y 134 de la Ley del IVA) pero en su casilla: la 42 del 303, la 61 del 390, la
clave 02 de los libros y del SII. Antes era «un tipo raro»: no pasaba y salía en las casillas del IVA."""

import sys

import pytest

from facturas import comprobar, niveles
from facturas import sii as S
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, guardar_terceros, preparar, presentar
from medicion.casos import CASOS
from medicion.libros_casillas import comparar

if str(CASOS) not in sys.path:
    sys.path.insert(0, str(CASOS))
from comun import Caso  # noqa: E402

HUERTA, GRANJA = ("Huerta Imaginaria", "00000210A"), ("Granja de Fábula", "00000211G")
COOPERATIVA, ALMACEN = ("Cooperativa Inventada SCoop", "F00210021"), ("Almacén de Cuento SL", "B00210005")


def año(carpeta, datos=None, compras=(), exentas=0, modulos=None, tratos=None):
    """Un año de un restaurante inventado: vende 20.000 € al 10 % (y `exentas` sin IVA) en marzo. `compras`: [(quién, número, día, líneas,
    retención)]."""
    c = Caso(carpeta, "Restaurante Inventado", "00000013J", 2026)
    c.datos = {"epigrafe": "6715"} | (datos or {})
    c.modulos = modulos or {}
    c.ingreso("2026-03-20", "V-1", *reversed(ALMACEN), 20000, 10)
    if exentas:
        c.ingreso("2026-03-20", "V-2", *reversed(ALMACEN), exentas, 0)
    for quien, numero, dia, lineas, retencion in compras:
        c.recibida(*quien, numero, dia, lineas, retencion=retencion)
        c.trato(quien[1], "G01", **(tratos or {}))
    c.terminar()
    return Bandeja(carpeta)


# mil euros de verdura (12 %), quinientos de cordero (10,5 %) y cien de aceite con su IVA; la retención, el 2 % de 1.120 y de 552,50
COMPRAS = [(HUERTA, "RA-1", "2026-02-10", [("Tomates", 1000, 12)], 22.4), (GRANJA, "RA-2", "2026-02-12", [("Cordero", 500, 10.5)], 11.05),
           (ALMACEN, "A-1", "2026-02-20", [("Aceite", 100, 21)], 0)]


def test_se_deduce_en_su_casilla(tmp_path):
    """1.000 × 12 % = 120 y 500 × 10,5 % = 52,50: 172,50 en la 42; en la 28 y la 29, solo el aceite. A cada agricultor se le retiene el 2 % del
    precio y de la compensación (consulta V1293-21 de la DGT), y eso es lo que se le ha pagado en el 111 y en el 190."""
    b = año(tmp_path, compras=COMPRAS)
    p = preparar(b, 2026, 4)
    iva, irpf = p["modelos"][0]
    assert iva["42"] == 172.5 and (iva["28"], iva["29"]) == (100, 21) and iva["45"] == 193.5 and iva["46"] == 2000 - 193.5
    assert irpf["02"] - irpf["dificil"] == 1600  # la compensación no es gasto: se deduce
    assert not [x for _, x in p["avisos"] if "tipo de IVA que no es" in x or "sin retención" in x]
    a = anual(b, 2026)
    m = a["390"]
    assert (m["60"], m["61"], m["605"], m["606"], m["49"], m["64"]) == (1500, 172.5, 100, 21, 21, 193.5) and not m.sin_casilla
    assert [(x["clave"] + x["subclave"], x["nif"], x["importe"], x["retencion"]) for x in a["190"]] == [
        ("H01", GRANJA[1], 552.5, 11.05), ("H01", HUERTA[1], 1120, 22.4)]
    m111 = next(m for n, m, _ in preparar(b, 2026, 1)["retenciones"] if n.startswith("111"))
    assert (m111["07"], m111["08"], m111["09"]) == (2, 1672.5, 33.45)
    assert not [x for x in comparar(b, 2026, p) if x[1] != x[2]]  # de los libros sale lo mismo, con las reglas de Hacienda


def test_un_recibo_de_centimos_va_en_el_190_con_los_de_su_porcentaje(tmp_path):
    """Lo retenido de un recibo de céntimos se redondea y ya no da el 2 % (0,01 € de 0,74 € es el 1,4 %): en el 190 va con los demás de ese agricultor,
    y no como un profesional al que le falta la subclave, que es donde acababa. Lo que no es ningún porcentaje, en el campo y sin subclave."""
    compras = [COMPRAS[0], (HUERTA, "RA-3", "2026-03-10", [("Tomates", -0.66, 12)], -0.01), (GRANJA, "RA-4", "2026-03-12", [("Cordero", 500, 10.5)], 55.25)]
    assert [(x["clave"] + x["subclave"], x["importe"], x["retencion"]) for x in anual(año(tmp_path, compras=compras), 2026)["190"]] == [
        ("H", 552.5, 55.25), ("H01", 1119.26, 22.39)]


def test_con_prorrata_lo_que_toca(tmp_path):
    """La mitad de lo que vende va sin IVA: se deduce la mitad de la compensación, y la otra mitad es gasto (casilla 42, «después de aplicar, en
    su caso, la regla de prorrata»)."""
    p = preparar(año(tmp_path, {"prorrata": "general", "prorrata_provisional": "50"}, COMPRAS[:1], exentas=20000), 2026, 4)
    iva, irpf = p["modelos"][0]
    assert iva["42"] == 60 and "28" not in iva and irpf["02"] - irpf["dificil"] == 1060


def test_la_prorrata_definitiva_la_ajusta_y_va_a_los_libros(tmp_path):
    """Al 60 % durante el año y al 50 % al acabarlo: 193,50 × −10 % = −19,35, con las compensaciones. En cada libro, una línea sin factura con
    lo que se deduce de menos: la casilla 44 en el del IVA y lo que pasa a ser gasto en el del IRPF."""
    from openpyxl import load_workbook

    from facturas.cuentas import ficheros
    from facturas.libros import RECIBIDAS

    b = año(tmp_path, {"prorrata": "general", "prorrata_provisional": "60"}, COMPRAS, exentas=20000)
    p, rutas = ficheros(b, 2026, 4)
    iva, (ultimo, del_año) = p["modelos"][0][0], p["modelos"][3]
    assert (iva["42"], iva["29"], ultimo["44"], ultimo["45"]) == (103.5, 12.6, -19.35, -19.35)
    assert round(del_año["02"] - del_año["dificil"], 2) == 1696.75 == round(1600 + 193.5 / 2, 2)
    m, campos = anual(b, 2026)["390"], [c for _, _, c in RECIBIDAS]
    assert (m["61"], m["49"], m["522"], m["64"]) == (103.5, 12.6, -19.35, 96.75)
    for ruta, hoja, espera in ((rutas[1], "RECIBIDAS", (None, None, -19.35)), (rutas[2], "GASTOS", ("G25", 19.35, -19.35))):
        ultima = dict(zip(campos, list(load_workbook(ruta)[hoja].iter_rows(min_row=3, values_only=True))[-1]))
        assert (ultima["nombre"], ultima["factura"], ultima["periodo"]) == ("AJUSTE PRORRATA DEFINITIVA", "SF", "4T")
        assert (ultima["concepto"], ultima["gasto"], ultima["deducible"]) == espera
    assert not [x for x in comparar(b, 2026, p) if x[1] != x[2]]


def test_el_recibo_que_llega_con_el_año_presentado(tmp_path):
    """Su compensación se deduce en el primer trimestre sin presentar, en la misma casilla, y su gasto se queda en su año."""
    from test_tardias import entra

    b = año(tmp_path, compras=COMPRAS[2:])
    presentar(b, 2026, 4)
    entra(b, "RA-9", "2026-12-20", base=1000, tipo=12, emisor=HUERTA[0], nif_emisor=HUERTA[1], retencion=20)
    iva, irpf = preparar(b, 2027, 1)["modelos"][0]
    assert (iva["42"], iva.get("28", 0), iva["45"], irpf["02"]) == (120, 0, 120, 0)


def test_en_recargo_es_mas_coste(tmp_path):
    """Art. 134.Dos de la Ley del IVA: quien está en recargo de equivalencia no la deduce."""
    p = preparar(año(tmp_path, {"regimen_iva": "recargo", "epigrafe": "6412"}, COMPRAS[:1]), 2026, 1)
    irpf = p["modelos"][0][1]
    assert irpf["02"] - irpf["dificil"] == 1120


def test_en_modulos_con_las_cuotas_del_año(tmp_path):
    """Art. 123.Uno.A de la Ley del IVA: en el simplificado también se resta, al liquidar el año; en el fichero, en su propio campo."""
    from facturas import ficheros_aeat, modulos

    epigrafe = next(e for e, _ in modulos.actividades(2026) if e.startswith("671.5"))
    b = año(tmp_path, {"regimen_iva": "simplificado", "metodo_irpf": "modulos", "epigrafe": epigrafe}, COMPRAS,
            modulos={"epigrafe": epigrafe, "enero": {"personal no asalariado": "1"}, "media": {"personal no asalariado": "1"}})
    p = preparar(b, 2026, 4)
    v = p["modelos"][3][0]
    assert v["G"] == round(21 + 172.5 + v["C"] / 100, 2) and v.detalle["agrarias"] == 172.5
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    campos, _ = ficheros_aeat.leer(ficheros_aeat.hacer(b, 2026, 4)[0]["303"], "303", 2026)
    corrientes, compensaciones = (int(campos["DP30302", n]) / 100 for n in (95, 96))
    assert (corrientes, compensaciones) == (21, 172.5)


def test_la_de_un_abono_resta_en_la_misma(tmp_path):
    p = preparar(año(tmp_path, compras=[COMPRAS[0], (HUERTA, "RA-3", "2026-03-02", [("Tomates devueltos", -100, 12)], 0)]), 2026, 1)
    iva = p["modelos"][0][0]
    assert iva["42"] == 108 and not {"40", "41"} & set(iva)


def test_en_el_347_con_lo_que_se_le_paga_de_mas(tmp_path):
    """Art. 34.2 del Reglamento de aplicación de los tributos: el total lleva las compensaciones. Lo que ya va en el 190, no."""
    b = año(tmp_path, compras=[(COOPERATIVA, "C-1", "2026-02-10", [("Naranjas", 4000, 12)], 0), COMPRAS[0]])
    assert [(d["nif"], d["total"]) for d in anual(b, 2026)["347"] if d["clave"] == "A"] == [(COOPERATIVA[1], 4480)]


def test_en_el_libro_con_su_clave(tmp_path):
    from test_libro_bienes import filas

    from facturas.cuentas import ficheros
    from facturas.libros import RECIBIDAS

    b = año(tmp_path, compras=COMPRAS)
    f = next(f for f in ficheros(b, 2026, 1)[1] if f.name[13:14] == "C")
    x = next(x for x in filas(f, "RECIBIDAS", RECIBIDAS) if x["numero"] == "RA-1")
    assert (x["clave"], x["factura"], x["base"], x["tipo"], x["cuota"], x["deducible"], x["total"], x["inversion"]) == ("02", "F6", 1000, 12, 120, 120, 1120, "N")


def test_en_el_sii(tmp_path):
    """Preguntas frecuentes del SII, 4.8: tipo F6, clave 02, y el porcentaje y la compensación en vez del tipo y la cuota."""
    b = año(tmp_path, compras=COMPRAS)
    p = preparar(b, 2026, 4)
    (r,), _ = S.recibidas([x for x in p["gastos"] if x["numero"] == "RA-1"])
    cuerpo = dict(r["contenido"])["FacturaRecibida"]
    d = dict(cuerpo)
    assert d["TipoFactura"] == "F6" and d["ClaveRegimenEspecialOTrascendencia"] == "02" and d["ImporteTotal"] == "1120.00" and d["CuotaDeducible"] == "120.00"
    assert d["DesgloseFactura"] == [("DesgloseIVA", [("DetalleIVA", [("BaseImponible", "1000.00"), ("PorcentCompensacionREAGYP", "12.00"),
                                                                    ("ImporteCompensacionREAGYP", "120.00")])])]


TEXTO = "RECIBO DE COMPRA RA-1\nFecha: 10/02/2026\nTitular de la explotación: Huerta Imaginaria NIF 00000210A\n{}Base 1.000,00\n12 % 120,00\nTotal 1.120,00"


@pytest.mark.parametrize("dice", ["Compensación REAGP\n", "Acogido al régimen especial de la agricultura, ganadería y pesca\n", ""])
def test_al_leerla_pasa_si_dice_lo_que_es(dice):
    """Un 12 % en un recibo que dice que es la compensación pasa solo; si no lo dice, lo ve una persona."""
    d = {"emisor": HUERTA[0], "nif_emisor": HUERTA[1], "numero_factura": "RA-1", "fecha": "2026-02-10", "iva": [{"tipo": 12, "base": 1000, "cuota": 120}],
         "recargo": 0, "retencion": 0, "total": 1120}
    m = comprobar.motivos(d, TEXTO.format(dice), "00000013J")
    assert m == ([] if dice else ["el 12 % no es un tipo de IVA: es lo que se paga a un agricultor o a un ganadero en su régimen, y no lo dice"])
    assert not m or comprobar.campo(m[0]) == "iva"
    assert comprobar.tipos_raros(d | {"iva": [{"tipo": 7, "base": 1000, "cuota": 70}]}) == [7]


def test_sin_la_retencion_se_avisa(tmp_path):
    """A una persona que vende su cosecha se le retiene (art. 95.4 del Reglamento del IRPF), y a una comunidad de bienes también (art. 89.2 de la Ley);
    a una cooperativa, no."""
    b = año(tmp_path, compras=[(HUERTA, "RA-1", "2026-02-10", [("Tomates", 1000, 12)], 0), (COOPERATIVA, "C-1", "2026-02-10", [("Naranjas", 400, 12)], 0),
                               (("Olivar de Cuento CB", "E00210013"), "O-1", "2026-02-10", [("Aceituna", 300, 12)], 0)])
    (texto,) = [x for g, x in preparar(b, 2026, 1)["avisos"] if "sin retención" in x and g == "revisa"]
    assert "Huerta Imaginaria, Olivar de Cuento CB" in texto and "Cooperativa" not in texto
    assert "Huerta Imaginaria" in niveles.aviso(texto) != texto


@pytest.mark.parametrize("retencion, avisa", [(20, True), (10, True), (22.4, False), (11.2, False), (15, False)])
def test_la_retencion_hecha_solo_sobre_el_precio_se_avisa(tmp_path, retencion, avisa):
    """Va también sobre la compensación, que es más precio (consulta V1293-21 de la DGT): de 1.000 € y 120 € se retienen 22,40 € (u 11,20 €), no 20 (ni 10)."""
    b = año(tmp_path, compras=[(HUERTA, "RA-1", "2026-02-10", [("Tomates", 1000, 12)], retencion)])
    textos = [x for g, x in preparar(b, 2026, 1)["avisos"] if "solo sobre el precio" in x and g == "revisa"]
    assert bool(textos) == avisa and all("Huerta Imaginaria" in niveles.aviso(x) != x for x in textos)
