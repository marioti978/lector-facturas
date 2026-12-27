"""Almacén: artículos, entradas y salidas, precio medio ponderado y existencias al cierre, que van a la contabilidad y a la renta."""

from datetime import date

import pytest

from facturas.almacen import Almacen, NoSe, resumen_json
from facturas.bandeja import Bandeja
from facturas.emitir import Emision

HOY = date(2026, 12, 17)
CLIENTE = {"nombre": "Empresa Inventada SL", "nif": "B00000018", "direccion": "Calle Ficticia 2, 28001 Madrid"}


@pytest.fixture
def a(tmp_path):
    b = Bandeja(tmp_path / "carpeta")
    b.negocio = {"nombre": "Tienda de Ejemplo", "nif": "00000001R"}
    Emision(b).ajustes = {"direccion": "Calle Inventada 1, 17190 Salt"}
    from facturas.banco import Banco

    Banco(b).ver()  # con las tablas del banco ya creadas (una se llamaba igual que la de las entradas del almacén)
    return Almacen(b)


def test_articulos(a):
    a.poner({"codigo": "tor-6", "nombre": "Tornillo de 6 mm", "precio": "0,20", "iva": "21", "minimo": "100"})
    assert a.articulos()[0]["codigo"] == "TOR-6" and a.articulos()[0]["precio"] == 0.2
    assert a.para_emitir() == [{"codigo": "TOR-6", "nombre": "Tornillo de 6 mm", "precio": 0.2, "tipo": "21"}]
    for mal in ({"codigo": "", "nombre": "X"}, {"codigo": "A B", "nombre": "X"}, {"codigo": "A", "nombre": ""}, {"codigo": "A", "nombre": "X", "iva": "7"}):
        with pytest.raises(NoSe):
            a.poner(mal)
    # cambiar el código mientras no tenga historia; quitarlo con historia lo desactiva
    a.poner({"codigo": "TOR-6B", "nombre": "Tornillo de 6 mm"}, viejo="TOR-6")
    a.entrada({"fecha": "2026-01-10", "codigo": "TOR-6B", "cantidad": 10, "coste": "0,05"})
    with pytest.raises(NoSe):
        a.poner({"codigo": "TOR-7", "nombre": "Tornillo"}, viejo="TOR-6B")
    assert a.quitar("TOR-6B") == "desactivado" and a.articulos() == [] and a.articulos(todos=True)[0]["activo"] is False


def test_un_codigo_que_ya_existe_no_pisa_el_articulo(a):
    """«Añadir el artículo» con el código de otro lo sustituía sin avisar, y sus unidades y su coste pasaban al nuevo, con otro precio y otro IVA."""
    a.poner({"codigo": "VINO", "nombre": "Vino tinto crianza", "precio": "12,50", "iva": "21", "minimo": "10"})
    with pytest.raises(NoSe, match="Ya hay un artículo con el código VINO: «Vino tinto crianza». Para cambiarlo, pulsa «Cambiar»"):
        a.poner({"codigo": "vino", "nombre": "Vino blanco de la casa", "precio": "3", "iva": "10"})
    assert (a.articulos()[0]["nombre"], a.articulos()[0]["precio"], a.articulos()[0]["iva"]) == ("Vino tinto crianza", 12.5, "21")
    a.poner({"codigo": "VINO", "nombre": "Vino tinto reserva", "precio": "14"}, viejo="vino")  # desde «Cambiar», sí
    assert a.articulos()[0]["nombre"] == "Vino tinto reserva" and len(a.articulos()) == 1
    a.entrada({"fecha": "2026-01-10", "codigo": "VINO", "cantidad": 1, "coste": 4})
    a.quitar("VINO")
    with pytest.raises(NoSe, match="que ya no se usa"):
        a.poner({"codigo": "VINO", "nombre": "Otro"})


def test_una_entrada_de_un_dia_que_no_ha_llegado(a):
    """Con el año mal escrito se guardaba, no salía en ningún sitio (ni para borrarla) y sumaba sola al llegar ese día."""
    a.poner({"codigo": "CAF", "nombre": "Café"})
    compra = {"codigo": "CAF", "cantidad": 50, "coste": 4}
    with pytest.raises(NoSe, match="El 05/01/2028 todavía no ha llegado: mira si el año está bien"):
        a.entrada(compra | {"fecha": "05/01/2028"}, HOY)
    a.entrada(compra | {"fecha": HOY.isoformat()}, HOY)
    a.entrada(compra | {"fecha": "2027-01-01", "clase": "inicial"}, date(2026, 12, 31))  # lo contado al cerrar el año
    with pytest.raises(NoSe):
        a.entrada(compra | {"fecha": "2027-01-01"}, date(2026, 12, 31))
    n = a.entrada(compra | {"fecha": "2028-01-05"})  # guardada antes de que se mirara: se ve, no cuenta y se puede borrar
    r = resumen_json(a, date(2027, 1, 12))
    assert [(m["n"], m.get("aun_no", False)) for m in r["movimientos"]] == [(n, True), (2, False), (1, False)] and r["existencias"]["CAF"]["unidades"] == 50
    a.borrar_entrada(n)
    assert len(resumen_json(a, date(2027, 1, 12))["movimientos"]) == 2


def test_precio_medio_y_ventas(a):
    a.poner({"codigo": "CAF", "nombre": "Café en grano 1 kg", "precio": 20, "iva": "10", "minimo": 5})
    a.entrada({"fecha": "2026-01-01", "codigo": "CAF", "cantidad": 10, "coste": 8, "clase": "inicial"})
    a.entrada({"fecha": "2026-03-01", "codigo": "CAF", "cantidad": 10, "coste": 10})
    # 20 kg a (10 × 8 + 10 × 10) / 20 = 9 €
    st = a.existencias("2026-03-31")["CAF"]
    assert (st["unidades"], st["coste_medio"], st["valor"]) == (20, 9, 180)
    # una venta emitida con el código del artículo saca las unidades al coste medio
    Emision(a.b).emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Café en grano", "cantidad": 16, "precio": 20, "tipo": 10, "codigo": "CAF"}]}, HOY)
    st = a.existencias("2026-12-31")["CAF"]
    assert (st["unidades"], st["valor"], st["bajo"]) == (4, 36, True)
    assert any("en el mínimo" in x for x in a.avisos(HOY))
    # una merma (ajuste en negativo) y el cierre del año
    a.entrada({"fecha": "2026-12-30", "codigo": "CAF", "cantidad": -1, "clase": "ajuste", "nota": "roto"})
    assert a.cierre(2026) == (27.0, "del almacén, a precio medio")
    # el inventario inicial del 1 de enero es lo que había el 31 de diciembre anterior: 10 × 8 = 80
    assert a.variacion(2026) == {"inicial": 80.0, "final": 27.0, "variacion": -53.0, "de": "del almacén, a precio medio",
                                 "de_inicial": "del almacén, a precio medio"}
    # lo contado y escrito en «Datos del año» manda
    h = a.b.hoja(2026)
    h["datos"]["existencias_finales"] = "30,50"
    a.b.guardar_hoja(2026, h)
    assert a.cierre(2026) == (30.5, "escritas en «Datos del año»")


def test_vender_de_mas_avisa(a):
    a.poner({"codigo": "X1", "nombre": "Artículo"})
    Emision(a.b).emitir({"tipo": "F2", "lineas": [{"concepto": "Artículo", "cantidad": 2, "precio": 5, "tipo": 21, "codigo": "X1"}]}, HOY)
    assert a.existencias("2026-12-31")["X1"]["negativo"] and any("más de lo que entró" in x for x in a.avisos(HOY))
    with pytest.raises(NoSe):
        a.entrada({"fecha": "2026-01-01", "codigo": "NOEXISTE", "cantidad": 1, "coste": 1})
    with pytest.raises(NoSe):
        a.entrada({"fecha": "2026-01-01", "codigo": "X1", "cantidad": -1, "coste": 1})  # una compra no es negativa


def test_sin_almacen_ni_existencias(a):
    assert a.cierre(2026) == (None, "") and a.variacion(2026) is None


def test_contabilidad_y_renta(tmp_path):
    """Las existencias contadas al cierre: asiento 300/610 en la contabilidad (sin romper el cuadre con el 130) y la variación en la renta."""
    import sys

    from facturas import partidas
    from facturas.renta import calcular
    from medicion.casos import CASOS, _modulo

    sys.path.insert(0, str(CASOS))
    m = tmp_path / "normal"
    _modulo("normal").crear(m)
    b = Bandeja(m)
    antes = calcular(b, 2026)["d1"]
    h = b.hoja(2026)
    h["datos"]["existencias_finales"] = "1.000"
    b.guardar_hoja(2026, h)
    r = partidas.llevar(b, 2026)
    ex = [a for a in r["asientos"] if a["origen"] == "Almacén"]
    assert len(ex) == 1 and {(x["cuenta"], x["debe"], x["haber"]) for x in ex[0]["apuntes"]} == {("300", 1000, 0), ("610", 0, 1000)}
    assert all(c["cuadra"] for c in r["comprobaciones"]), r["comprobaciones"]
    d1 = calcular(b, 2026)["d1"]
    assert d1["0177"] == 1000 and d1["0180"] == round(antes["0180"] + 1000, 2)


def test_recuento_inicial_y_rectificativas(a):
    a.poner({"codigo": "ART", "nombre": "Artículo", "precio": 10})
    # empieza en 2027 con un recuento del 1 de enero: es lo que había al cerrar 2026, pero 2026 no se llevaba (sin variación)
    a.entrada({"fecha": "2027-01-01", "codigo": "ART", "cantidad": 100, "coste": 5, "clase": "inicial"})
    assert a.cierre(2026)[0] == 500 and a.variacion(2026) is None
    # un recuento sustituye a lo que había, no se suma
    a.entrada({"fecha": "2027-06-01", "codigo": "ART", "cantidad": 80, "coste": 5, "clase": "inicial"})
    assert a.existencias("2027-06-01")["ART"]["unidades"] == 80
    # vender de más y luego comprar: lo que queda vale lo que costó la compra
    a.poner({"codigo": "B", "nombre": "Otro"})
    Emision(a.b).emitir({"tipo": "F2", "lineas": [{"concepto": "Otro", "cantidad": 5, "precio": 3, "tipo": 21, "codigo": "B"}]}, HOY)
    a.entrada({"fecha": "2026-12-18", "codigo": "B", "cantidad": 10, "coste": 2})
    x = a.existencias("2026-12-31")["B"]
    assert (x["unidades"], x["coste_medio"], x["valor"]) == (5, 2, 10)
    # una rectificativa que solo corrige el precio no mueve existencias; la que devuelve (cantidad negativa), sí
    e = Emision(a.b)
    venta = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Otro", "cantidad": 1, "precio": 3, "tipo": 21, "codigo": "B"}]}, HOY)
    e.rectificar(venta["numserie"], [{"concepto": "Rebaja", "cantidad": 1, "precio": -1, "tipo": 21, "codigo": "B"}], hoy=HOY)
    assert a.existencias("2026-12-31")["B"]["unidades"] == 4
    e.rectificar(venta["numserie"], [{"concepto": "Devuelto", "cantidad": -1, "precio": 3, "tipo": 21, "codigo": "B"}], hoy=HOY)
    assert a.existencias("2026-12-31")["B"]["unidades"] == 5


def test_rectificar_como_propone_la_pantalla_devuelve_la_mercancia(a, tmp_path):
    """«Rectificar» rellena las líneas de la factura para devolverla entera. En las de un artículo del almacén ponía la misma cantidad
    con el precio en negativo, y la mercancía devuelta no volvía a las existencias (solo vuelve la cantidad negativa). Aquí se ejecuta
    `empezarRectificar` de la página, tal cual, con node, y se emite la rectificativa con lo que propone."""
    import json
    import re
    import shutil
    import subprocess
    from pathlib import Path

    from facturas import almacen

    if not shutil.which("node"):
        pytest.skip("hace falta node para ejecutar el guion de la página")
    web = Path(almacen.__file__).parent / "web"
    guion = tmp_path / "rectificar.js"
    guion.write_text(re.search(r"^const exacto = .*$", (web / "comun.js").read_text(encoding="utf-8"), re.M)[0] + "\n"
                     + re.search(r"^function empezarRectificar\(f\) \{.*?^}\n", (web / "emitir.js").read_text(encoding="utf-8"), re.M | re.S)[0] + """
let rectifica = null, ajena = null, editando = null;
const cosas = {}, d = { rectificadas: {} };
const $ = id => cosas[id] || (cosas[id] = { replaceChildren(...xs) { this.hijos = xs; }, scrollIntoView() {}, querySelector: () => ({ closest: () => ({}) }), con_iva: {} });
const linea = l => l, conIvaCambia = () => {}, preguntar = () => {};  // `linea` pone en las casillas lo que se le pasa
empezarRectificar(JSON.parse(require('fs').readFileSync(0, 'utf8')));
console.log(JSON.stringify({ dice: cosas.rectifica.textContent, lineas: cosas.lineas.hijos.map(l => ({ concepto: l.concepto, codigo: l.codigo || '',
  cantidad: l.cantidad, precio: l.precio, tipo: l.tipo })) }));
""", encoding="utf-8")
    a.poner({"codigo": "SILLA", "nombre": "Silla de roble", "precio": 100})
    a.entrada({"fecha": "2026-12-01", "codigo": "SILLA", "cantidad": 10, "coste": 60})
    e = Emision(a.b)
    f = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Silla de roble", "codigo": "SILLA", "cantidad": "2,5", "precio": "100", "tipo": 21},
                                                                {"concepto": "Montaje", "precio": "50", "tipo": 21}]}, HOY)
    assert a.existencias("2026-12-31")["SILLA"]["unidades"] == 7.5
    r = json.loads(subprocess.run(["node", str(guion)], input=json.dumps(f), capture_output=True, text=True, check=True).stdout)
    assert [(l["codigo"], l["cantidad"], l["precio"]) for l in r["lineas"]] == [("SILLA", "-2,5", "100,00"), ("", "1", "-50,00")]
    assert "cantidad en negativo" in r["dice"]
    rect = e.rectificar(f["numserie"], r["lineas"], hoy=HOY)
    assert rect["total"] == -f["total"] and a.existencias("2026-12-31")["SILLA"]["unidades"] == 10
    # sin artículos del almacén, como antes: el precio en negativo y ninguna explicación de más
    g = e.emitir({"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Montaje", "precio": "50", "tipo": 21}]}, HOY)
    r = json.loads(subprocess.run(["node", str(guion)], input=json.dumps(g), capture_output=True, text=True, check=True).stdout)
    assert r["lineas"] == [{"concepto": "Montaje", "codigo": "", "cantidad": "1", "precio": "-50,00", "tipo": "21"}] and "almacén" not in r["dice"]


def test_el_valor_no_pierde_euros_por_redondear_el_coste_medio(a):
    """El valor de las existencias (el del asiento 300/610, el balance y la renta) salía de multiplicar las unidades por el coste medio ya
    redondeado a cuatro decimales: con muchas unidades de poco precio se iban euros."""
    a.poner({"codigo": "TORN", "nombre": "Tornillo", "precio": "0,05", "iva": "21"})
    a.entrada({"fecha": "2026-03-01", "codigo": "TORN", "clase": "compra", "cantidad": "100000", "coste": "0,01"})  # 1.000,00 €
    a.entrada({"fecha": "2026-06-01", "codigo": "TORN", "clase": "compra", "cantidad": "62000", "coste": "0,02"})  # 1.240,00 €
    st = a.existencias("2026-12-31")["TORN"]
    assert (st["unidades"], st["coste_medio"], st["valor"]) == (162000, 0.0138, 2240)  # no 162.000 × 0,0138 = 2.235,60
    assert a.cierre(2026) == (2240.0, "del almacén, a precio medio")
