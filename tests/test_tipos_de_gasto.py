"""Los tipos de gasto que faltaban, con el código de los libros registro, su casilla de la renta («Traslado_Libros_a_Casillas_IRPF.xlsx», de la
sede) y su cuenta: la mutualidad, la regularización de autónomos, las indemnizaciones y dietas, las comidas del titular, la comunidad de
propietarios y lo que un cliente no ha pagado."""

import openpyxl
import pytest

from facturas import apuntes, bienes, partidas, pgc, renta
from facturas.cuentas import preparar
from facturas.importar import leer_gastos, leer_tipos
from test_agricultores import ALMACEN, año
from test_libro_bienes import filas

# de la tabla de la AEAT: concepto de gasto del libro → casilla del modelo 100 de 2025
DE_LA_TABLA = {"G01": "0181", "G03": "0183", "G04": "0184", "G05": "0185", "G45": "0186", "G46": "0195", "G47": "0196", "G48": "0197", "G07": "0187",
               "G08": "0188", "G10": "0190", "G11": "0191", "G12": "0192", "G13": "0193", "G14": "0194", "G15": "0194", "G16": "0194", "G17": "0194",
               "G18": "0198", "G19": "0199", "G20": "0200", "G22": "0202", "G44": "0202", "G23": "0203", "G24": "0203", "G26": "0206", "G27": "0208",
               "G28": "0208", "G29": "0208", "G30": "0208", "G31": "0208", "G32": "0208", "G34": "0214", "G37": "0217"}


def con_otros(carpeta, otros, datos=None):
    b = año(carpeta, datos)
    h = b.hoja(2026)
    for t, *resto in otros:
        concepto, nombre, importe = resto[:3]
        h["otros"][str(t)].append({"fecha": f"2026-{3 * t:02d}-10", "concepto": concepto, "nombre": nombre, "importe": importe, "nif": "",
                                   "retencion": resto[3] if len(resto) > 3 else ""})
    b.guardar_hoja(2026, h)
    return b


def test_cada_tipo_con_su_casilla_y_su_cuenta():
    assert renta.CASILLA_GASTO == DE_LA_TABLA
    assert set(apuntes.GASTOS) - {"INV"} == set(DE_LA_TABLA) == set(pgc.DE_GASTO) - {""}
    assert {v[3] for v in bienes.CLASES.values()} == {"G27", "G28", "G29", "G30", "G31", "G32"}
    assert set(DE_LA_TABLA.values()) <= {k for k, _ in renta.TITULOS_D1}
    assert not set(pgc.DE_GASTO.values()) - set(pgc.CUENTAS)


def test_la_regularizacion_que_devuelven_resta(tmp_path):
    """El titular pagó 1.200 € de cuotas, 100 € de una regularización y 60 € de comunidad; la Seguridad Social le devuelve 250 € de la del año
    pasado, que escribe sin signo: 1.200 + 100 − 250 + 60 = 1.110 € de gasto."""
    b = con_otros(tmp_path, [(1, "G45", "Cuotas", "1.200,00"), (2, "G47", "Regularización", "100,00"), (3, "G48", "Regularización", "250,00"),
                             (3, "G44", "Comunidad del local", "60,00"), (4, "G46", "Mutualidad", "300,00")])
    p = preparar(b, 2026, 4)
    irpf = p["modelos"][3][1]
    assert irpf["02"] - irpf["dificil"] == 1410
    c = renta.actividad_directa(p, 2026)[0]
    assert (c["0186"], c["0196"], c["0197"], c["0202"], c["0195"], c["0218"]) == (1200, 100, -250, 60, 300, 1410)
    r = partidas.llevar(b, 2026)
    saldos = {x["cuenta"]: x for x in partidas.sumas_y_saldos(r["asientos"])}
    assert saldos["642"] and not r["avisos"]


def test_lo_que_no_paga_un_cliente_se_le_quita_a_su_cuenta(tmp_path):
    b = con_otros(tmp_path, [(4, "G34", "Cliente Moroso", "500,00")])
    (a,) = [a for a in partidas.llevar(b, 2026)["asientos"] if a["concepto"] == "Cliente Moroso"]
    assert [(x["cuenta"], x["debe"], x["haber"]) for x in a["apuntes"]] == [("650", 500, 0), ("430", 0, 500)]


def test_una_indemnizacion_solo_va_al_111_si_lleva_retencion(tmp_path):
    b = con_otros(tmp_path, [(1, "G07", "Indemnización exenta", "3.000,00"), (2, "G07", "Indemnización", "1.000,00", "20,00")])
    suyos = [next((m for n, m, _ in preparar(b, 2026, t)["retenciones"] if n.startswith("111")), {}) for t in (1, 2)]
    assert [(m.get("01", 0), m.get("02", 0), m.get("03", 0)) for m in suyos] == [(0, 0, 0), (1, 1000, 20)]


@pytest.mark.parametrize("importe, avisa", [("26,67", False), ("60,00", True)])
def test_las_comidas_tienen_limite(tmp_path, importe, avisa):
    """Art. 30.2.5.ª.c de la Ley del IRPF y 9.A.3.a de su Reglamento: 26,67 € al día en España sin dormir fuera."""
    dicho = [x for g, x in preparar(con_otros(tmp_path, [(1, "G11", "Menú", importe)]), 2026, 1)["avisos"] if x.startswith("Comidas tuyas")]
    assert bool(dicho) == avisa and (not avisa or "10/03/2026, 60,00 €" in dicho[0])


def _libro(f, lineas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Fecha", "Número", "Nombre", "NIF", "Base imponible", "Cuenta", "Concepto de Gasto"])
    for x in lineas:
        ws.append(x)
    wb.save(f)
    return f


def test_al_importar_un_libro(tmp_path):
    """Los códigos de Hacienda que aquí van en otro (el G06 de antes de 2024, los suministros sin decir cuál) y las cuentas del plan."""
    f = _libro(tmp_path / "gastos.xlsx", [
        ["2026-01-10", "", "TGSS", "", 300, "", "G06"], ["2026-01-11", "", "Endesa", "", 80, "", "GY4"], ["2026-01-12", "", "Edificio", "", 90, "", "G27"],
        ["2026-01-13", "", "Regularización autónomos", "", -50, "642000", ""], ["2026-01-14", "", "Mutualidad General", "", 70, "642000", ""],
        ["2026-01-15", "", "Finiquito", "", 900, "641000", ""], ["2026-01-16", "", "Cliente que no paga", "", 40, "650000", ""],
        ["2026-01-17", "", "Utillaje", "", 30, "", "GY8"]])
    por, malas, sin_tipo, amortizacion = leer_gastos(f)
    assert [x["concepto"] for x in por[2026, 1]] == ["G45", "G14", "G48", "G46", "G07", "G34"] and not malas and not sin_tipo and amortizacion == 2
    f = _libro(tmp_path / "compras.xlsx", [["2026-01-10", "F-1", ALMACEN[0], ALMACEN[1], 300, "", "G41"]])
    assert leer_tipos(f)[ALMACEN[1]][1] == "G19"


def test_en_el_libro_van_con_su_codigo(tmp_path):
    from facturas.cuentas import ficheros
    from facturas.libros import RECIBIDAS

    b = con_otros(tmp_path, [(1, "G44", "Comunidad del local", "60,00"), (1, "G48", "Regularización", "250,00")])
    f = next(f for f in ficheros(b, 2026, 1)[1] if f.name[13:14] == "D")
    assert sorted((x["concepto"], x["gasto"]) for x in filas(f, "GASTOS", RECIBIDAS)) == [("G44", 60), ("G48", -250)]


def test_el_que_parece_se_propone_mientras_nadie_lo_diga(tmp_path):
    """Por cada proveedor había que buscar entre treinta y tantos, también el del alquiler, el de la luz o el de la gestoría; mientras, lo retenido del alquiler salía en el 111."""
    from facturas.bandeja import Bandeja
    from facturas.cuentas import guardar, ver
    from facturas.importar import tipo_que_parece
    from test_pantalla import BUENA, meter

    def parece(emisor, base=0, retencion=0):
        return tipo_que_parece({"emisor": emisor, "retencion": retencion, "iva": [{"tipo": 21, "base": base, "cuota": 0}] if base else []})
    assert [parece(x) for x in ("Endesa Energía SA", "Telefónica de España", "Seguros Inventados SA", "Mapfre España", "Asesoría de Fábula", "Comunidad de Propietarios Mayor 3")] == [
        "G14", "G17", "G20", "G20", "G19", "G44"]
    assert parece("Rosa Ficticia", 600, -114) == "G12" and parece("Ana Inventada", 200, -30) == parece("Ana Inventada", 200, -14) == "G19"  # por lo que se le retiene
    # lo que no está claro, o no llega con factura, no se propone
    assert not any(parece(x) for x in ("Bebidas de Fábula SL", "Digital Print SL", "Luzón Muebles SL", "TGSS", "Agencia Tributaria", "Ayuntamiento de Fábula", "")) and not parece("Rosa Ficticia", 600, -12)
    b = Bandeja(tmp_path)
    for i, (nif, nombre, mas) in enumerate((("A00000018", "Luz de Mentira SA", {}), ("00000005M", "Rosa Ficticia", {"iva": [{"tipo": 21, "base": 600, "cuota": 126}], "retencion": -114, "total": 612}))):
        d = BUENA | {"emisor": nombre, "nif_emisor": nif, "numero_factura": f"F-{i}", "fecha": "2026-02-03"} | mas
        b.decidir(meter(b, f"f{i}", d), "aprobada", d)
    v = ver(b, 2026, 1)
    assert {p["nombre"]: p["parece"] for p in v["proveedores"]} == {"Luz de Mentira SA": "G14", "Rosa Ficticia": "G12"} and any(a["texto"].startswith("Falta decir qué tipo de gasto") for a in v["avisos"])
    guardar(b, 2026, 1, v["version"], {k: v[k] for k in ("ingresos", "otros", "datos", "modulos")} | {"tratos": {"00000005M": {"concepto": "G12"}}})
    v = ver(b, 2026, 1)
    assert {p["nombre"]: p.get("parece") for p in v["proveedores"]} == {"Luz de Mentira SA": "G14", "Rosa Ficticia": None}  # ya dicho, no se propone otro
    assert next(m for m in v["modelos"] if m["nombre"] == "115")["resultado"] == 114
