"""Lo que se escribe a mano en «Ingresos» de quien factura con otro programa y no es una venta corriente: la rectificativa que solo recupera el IVA de lo
que no se ha cobrado, las ventas por la ventanilla única y el recargo de equivalencia a un cliente comerciante. Todo inventado."""
import threading
from datetime import date

import openpyxl
import pytest

from facturas import donde, niveles, resumen
from facturas.apuntes import INGRESO, OTRO
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, ficheros, guardar, guardar_terceros, preparar, presentar, ver
from facturas.libros import EXPEDIDAS
from facturas.pantalla import servidor
from facturas.partidas import llevar, sumas_y_saldos
from tests.ventanas import ventanas

CLIENTE, TIENDA, ALEMANA = "B00000018", "00000023T", "DE100000008"


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path / "Reformas")
    b.negocio = {"nombre": "Reformas Inventadas", "nif": "00000001R"}
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "INVENTADA REFORMA, ANA", "telefono": "600000000", "contacto": "ANA", "cnae": "4321"})
    return b


@pytest.fixture
def abierta(b):
    """La dirección de esa carpeta abierta en la pantalla."""
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


def fila(fecha, numero, base, tipo="21", **k):
    return dict.fromkeys(INGRESO, "") | {"fecha": fecha, "numero": numero, "base": str(base), "tipo": tipo} | k


def escribe(b, *filas, año=2026, t=2, otros=(), **datos):
    guardar(b, año, t, b.hoja(año).get("version", 0), {"ingresos": list(filas), "otros": list(otros), "tratos": {}, "datos": {"epigrafe": "6732", "beneficio_anterior": "20000"} | datos})
    return preparar(b, año, t)


def modelos(p, t=2):
    return ({k: n for k, n in m.items() if n} for m in p["modelos"][t - 1])


def avisos(p, trozo):
    sale = [(g, x) for g, x in p["avisos"] if trozo in x]
    assert all(niveles.aviso(x) != x for _, x in sale), sale  # en los niveles llanos, sin jerga
    return sale


def hoja(ruta, cual):
    campos = [c for _, _, c in EXPEDIDAS]
    return {x[campos.index("numero")]: dict(zip(campos, x)) for x in openpyxl.load_workbook(ruta)[cual].iter_rows(min_row=3, values_only=True)}


# --- lo que no se ha cobrado ---
@pytest.mark.parametrize("causa", ["R3", "R2"])
def test_la_que_solo_recupera_el_iva(b, causa):
    """La hizo el otro programa. Escrita como un abono corriente quitaba también la venta, que sigue contando."""
    p = escribe(b, fila("2026-04-10", "F-1", 1000, nif=CLIENTE, nombre="Moroso SL"), fila("2026-05-10", "R-1", -400, nif=CLIENTE, nombre="Moroso SL", causa=causa, retencion="60"))
    assert not p["errores"]
    m303, m130 = modelos(p)
    assert {k: m303.get(k) for k in ("07", "09", "14", "15", "27")} == {"07": 1000, "09": 210, "14": -400, "15": -84, "27": 126}
    assert m130["01"] == 1000 and "06" not in m130  # ni la venta ni lo que retuvo el cliente cambian
    (g, x), = avisos(p, "no te han pagado")
    assert g == "ojo" and x.startswith("Este trimestre recuperas 84,00 € de IVA de facturas que no te han pagado (R-1): la venta sigue contando.") and "modelo 952" in x
    a = anual(b, 2026)
    assert (a["390"]["31"], a["390"]["32"], a["390"]["99"], a["390"]["108"]) == (-400, -84, 1000, 1000)
    assert {(x["clave"], x["total"]) for x in a["347"]} == set()  # 1.210 menos nada: no llega a 3.005,06
    _, rutas = ficheros(b, 2026, 2)
    del_iva = next(r for r in rutas if r.name.startswith("202600000001RC"))
    suya = hoja(del_iva, "EXPEDIDAS")["R-1"]
    assert (suya["factura"], suya["base"], suya["cuota"]) == (causa, -400, -84)
    assert set(hoja(next(r for r in rutas if r.name.startswith("202600000001RD")), "INGRESOS")) == {"F-1"}  # en el del IRPF no va
    saldos = {s["cuenta"]: round(s["haber"] - s["debe"], 2) for s in sumas_y_saldos(llevar(b, 2026)["asientos"])}
    assert saldos.get("700", 0) + saldos.get("705", 0) == 1000 and saldos["4750"] == 126


@pytest.mark.parametrize("mal,datos,dice", [
    ({"base": "400"}, {}, "van en negativo"), ({"tipo": "0"}, {}, "van en negativo"), ({}, {"regimen_iva": "recargo"}, "no recupera el de lo que no le pagan"),
    ({}, {"regimen_iva": "exento"}, "no recupera el de lo que no le pagan"), ({}, {"regimen_iva": "simplificado"}, "no recupera el de lo que no le pagan")])
def test_lo_no_cobrado_que_no_puede_ser(b, mal, datos, dice):
    p = escribe(b, fila("2026-05-10", "R-1", -400, causa="R3") | mal, **datos)
    assert [e for e in p["errores"] if e["campo"] == "causa" and e["grave"] and dice in e["texto"]]


def test_en_el_criterio_de_caja_no_se_cobra_ni_se_devuelve(b):
    """La rectificativa resta el día en que se hace: no es una venta que haya que cobrar."""
    p = escribe(b, fila("2026-04-10", "F-1", 1000, nif=CLIENTE, cobro="2026-04-20"), fila("2026-05-10", "R-1", -400, nif=CLIENTE, causa="R3"), criterio_caja="si")
    m303, _ = modelos(p)
    assert (m303["07"], m303["15"]) == (1000, -84) and not [e for e in p["errores"] if e["grave"]]


# --- lo cobrado con el IVA dentro, de «paso a paso» ---
def test_lo_que_la_pantalla_no_ha_podido_separar_se_guarda_y_se_dice(b):
    """Sin el IVA %, o mal escrito, no se guardaba: al volver, los 530 € ya no estaban, y ningún aviso lo decía."""
    p = escribe(b, fila("2026-04-10", "", "", tipo="", total="530"), fila("2026-04-11", "", "", total="880,,25"), fila("2026-04-12", "", ""), fila("2026-04-13", "", "100", total="121"))
    assert [(e["fila"], e["campo"], e["texto"]) for e in p["errores"]] == [(0, "tipo", "falta el tipo de IVA"), (1, "total", "«880,,25» no es un número"), (2, "base", "falta el importe")]
    _, m130 = modelos(p)
    assert m130["01"] == 100 and avisos(p, "con algo mal escrito")  # solo cuenta la que está bien
    assert [x.get("total", "") for x in ver(b, 2026, 2)["ingresos"]] == ["530", "880,,25", "", "121"]


def test_lo_cobrado_sin_iva_que_separar_cuenta_entero(b, abierta, tmp_path):
    """Se escribe el total sin decir el IVA y luego, en «Datos del año», que todo lo que se hace está exento: la línea contaba cero euros, sin ningún aviso."""
    p = escribe(b, fila("2026-04-10", "", "", tipo="", total="530"), fila("2026-04-11", "", "", tipo="0", total="70"), regimen_iva="exento")
    assert not p["errores"] and [*modelos(p)][1]["01"] == 600
    assert [e["texto"] for e in escribe(b, fila("2026-04-10", "", "", tipo="", total="53o"), regimen_iva="exento")["errores"]] == ["«53o» no es un número"]
    # y en la pantalla, al decirlo, pasa a su columna: la de lo cobrado con IVA ya no sale
    escribe(b, fila("2026-04-10", "", "", tipo="", total="530"), regimen_iva="")
    niveles.guardar("paso")
    r = ventanas(tmp_path, """
      const v = await ventana(url + '/trimestre#2026/2'), de = k => v.uno('#ingresos tbody tr').querySelector(k), antes = [de('.total').value, de('[data-k="base"]').value];
      await v.pon(v.$('datos').querySelector('[name="regimen_iva"]'), 'exento');
      return [antes, de('[data-k="base"]').value, de('.total').offsetParent === null, v.pedido.at(-1)[1].ingresos.map(x => [x.base, x.total || ''])];""", url=abierta)
    assert r == [["530", ""], "530,00", True, [["530,00", ""]]]


@pytest.mark.parametrize("nivel", niveles.CLAVES)
def test_lo_cobrado_sin_separar_no_se_pierde_en_ningun_nivel(b, abierta, tmp_path, nivel):
    """Lo escrito en «Paso a paso» sin el IVA %, abierto después en «Sencillo» o en «Completo»: no salía por ninguna parte y, al tocar otra línea, se borraba."""
    escribe(b, fila("2026-04-10", "", "", tipo="", total="530"), fila("2026-04-11", "", 100))
    niveles.guardar(nivel)
    r = ventanas(tmp_path, """
      const v = await ventana(url + '/trimestre#2026/2'), tr = i => v.todos('#ingresos tbody tr')[i], de = (i, k) => tr(i).querySelector(k === 'total' ? '.total' : `[data-k="${k}"]`), sale = {};
      const titulos = v.todos('#ingresos thead th').filter(x => !x.hidden).map(x => x.textContent);
      sale.titulo = titulos.includes('Cobrado, con IVA') && titulos.length === tr(0).children.filter(x => !x.hidden).length - 1;
      sale.se_ve = [de(0, 'total').offsetParent !== null, de(0, 'total').value, de(1, 'total').value];
      await v.pon(de(1, 'nombre'), 'Otra');
      sale.sigue = v.pedido.at(-1)[1].ingresos.map(x => [x.base, x.total || '']);
      await v.pon(de(0, 'tipo'), '10');
      sale.separada = v.pedido.at(-1)[1].ingresos.map(x => [x.base, x.tipo, x.total || '']);
      return sale;""", url=abierta)
    assert r == {"titulo": True, "se_ve": [True, "530", "121,00"], "sigue": [["", "530"], ["100", ""]], "separada": [["481,82", "10", ""], ["100", "21", ""]]}
    p = preparar(b, 2026, 2)
    assert not p["errores"] and [*modelos(p)][1]["01"] == 581.82


def test_el_iva_con_que_empieza_una_linea(b):
    """La primera línea empezaba en blanco; en «Emitir» ya se proponía."""
    escribe(b, epigrafe="972.1")
    assert ver(b, 2026, 2)["tipo_de_siempre"] == "21"
    escribe(b, epigrafe="673.2")
    assert ver(b, 2026, 2)["tipo_de_siempre"] == "10"
    escribe(b, fila("2026-04-10", "", 100, tipo="4"), epigrafe="673.2")
    assert ver(b, 2026, 3)["tipo_de_siempre"] == "4" and ver(b, 2026, 1)["tipo_de_siempre"] == "10"
    escribe(b, regimen_iva="exento")
    assert ver(b, 2026, 1)["tipo_de_siempre"] == "0"


@pytest.mark.parametrize("textos,dias,avisa", [
    (["Caja semana del 5 al 10 de octubre"], [10], True), (["Ventas de mayo"], [31], True), (["Tiques del mes"], [31], True), (["Caja del 5 al 9"], [9], True), (["Caja del 5 de mayo", "Ventas 6 de mayo"], [5, 6], False),
    (["Clases de mayo, Ana", "Mantenimiento mensual"], [5, 6], False), ([""] * 4, [2, 9, 16, 23], True), ([""] * 4, [2, 3, 9, 16], False), (["Ana", "Luis", "Eva", "Ana"], [2, 9, 16, 23], False)])
def test_la_caja_por_semanas_se_dice(b, textos, dias, avisa):
    """La pantalla invitaba a una línea «por cada cierre de caja», y con una por semana los libros salían con resúmenes que no valen (art. 63.4 del Reglamento del IVA)."""
    p = escribe(b, *(fila(f"2026-05-{d:02d}", "", 100, nombre=x) for x, d in zip(textos, dias)))
    assert [g for g, _ in avisos(p, "por semanas o por meses")] == ["ojo"] * avisa


def test_lo_que_dice_la_caja_por_meses_no_se_repite(b):
    p = escribe(b, *(fila(f"2026-0{m}-28", "", 100, nombre="Ventas del mes") for m in (4, 5, 6)))
    assert "por meses (Ventas del mes). Apunta" in avisos(p, "por semanas o por meses")[0][1]


# --- la ventanilla única ---
def test_las_ventas_por_la_ventanilla_unica(b):
    """Sin decirlo iban a la 120, como los servicios a empresas de fuera, y Hacienda no sabía que hay un 369."""
    p = escribe(b, fila("2026-04-10", "F-1", 1000), fila("2026-05-10", "V-1", 300, "0", causa="OSS", nombre="Klaus Erfunden"), fila("2026-05-12", "V-2", -50, "0", causa="OSS"))
    assert not p["errores"]
    m303, m130 = modelos(p)
    assert m303["123"] == 250 and "120" not in m303 and m130["01"] == 1250
    (g, x), = avisos(p, "369: ")
    assert g == "antes" and x == ("369: hay ventas por la ventanilla única escritas a mano (250,00 €): no dicen de qué país son ni su IVA. Hay que presentarlo a mano en el formulario de "
                                  "Hacienda, con lo de cada país, hasta el 31/07/2026.")
    a = anual(b, 2026)
    assert a["390"]["126"] == 250 and "110" not in {k for k, n in a["390"].items() if n} and a["390"]["108"] == 1250
    # no se enseña un 369 vacío ni se hace su fichero, y su plazo sale igual
    assert "369" not in [m["nombre"] for m in ver(b, 2026, 2)["modelos"]] and not [r for r in ficheros(b, 2026, 2)[1] if r.suffix == ".369"]
    (x,) = [x for x in resumen.ver(b, date(2026, 7, 10))["plazos"] if x["modelos"] == ["369"]]
    assert x["fecha"] == "2026-07-31" and x["importes"] == [] and x["antes"]
    del_iva = next(r for r in ficheros(b, 2026, 2)[1] if r.name.startswith("202600000001RC"))
    suya = hoja(del_iva, "EXPEDIDAS")["V-1"]
    assert (suya["clave"], suya["calificacion"], suya["base"]) == ("17", "N2", 300)


def test_el_349_mensual_de_lo_escrito_a_mano_tiene_su_plazo(b):
    """Más de 50.000 € a empresas de la UE en un trimestre: se presenta cada mes, y sus plazos no salían."""
    escribe(b, fila("2026-04-10", "F-1", 60000, "0", causa="E5", nif=ALEMANA, nombre="Erfunden GmbH"))
    fechas = [(x["fecha"], x["modelos"]) for x in resumen.ver(b, date(2026, 5, 4))["plazos"] if "349" in x["modelos"]]
    assert ("2026-05-20", ["349"]) in fechas


# --- el recargo a un cliente que está en él ---
def test_el_recargo_que_se_cobra_a_un_comerciante(b):
    p = escribe(b, fila("2026-04-10", "F-1", 1000, nif=TIENDA, nombre="Tienda Ficticia", recargo="52"), fila("2026-04-11", "F-2", 1000, "10", nif=TIENDA, nombre="Tienda Ficticia", recargo="14"),
                fila("2026-04-12", "F-3", 500, nif=CLIENTE))
    assert not p["errores"]
    m303, m130 = modelos(p)
    assert (m303["07"], m303["09"], m303["22"], m303["24"], m303["19"], m303["21"], m303["27"]) == (1500, 315, 1000, 52, 1000, 14, 481) and m130["01"] == 2500
    a = anual(b, 2026)
    assert round(sum(a["390"].get(c) or 0 for c in ("36", "600", "602")), 2) == 66 and a["390"]["86"] == 481
    saldos = {s["cuenta"]: round(s["haber"] - s["debe"], 2) for s in sumas_y_saldos(llevar(b, 2026)["asientos"])}
    assert saldos["4750"] == 481
    del_iva = next(r for r in ficheros(b, 2026, 2)[1] if r.name.startswith("202600000001RC"))
    assert {n: (x["rec_tipo"], x["recargo"]) for n, x in hoja(del_iva, "EXPEDIDAS").items() if x.get("recargo")} == {"F-1": (5.2, 52), "F-2": (1.4, 14)}


@pytest.mark.parametrize("recargo,tipo,datos,grave,dice", [
    ("52", "0", {}, True, "el recargo va con el IVA"), ("40", "21", {}, False, "no es el 5,2 % de la base (52,00 €)"), ("-52", "21", {}, True, "el mismo signo"),
    ("52", "21", {"regimen_iva": "recargo"}, True, "no cobra recargo de equivalencia"), ("52", "21", {"regimen_iva": "exento"}, True, "no cobra recargo de equivalencia")])
def test_el_recargo_que_no_puede_ser(b, recargo, tipo, datos, grave, dice):
    p = escribe(b, fila("2026-04-10", "F-1", 1000, tipo, nif=TIENDA, recargo=recargo), **datos)
    assert [e["grave"] for e in p["errores"] if e["campo"] == "recargo" and dice in e["texto"]] == [grave]


def test_al_presentar_se_queda_como_se_escribio(b):
    """Las tres cosas en un trimestre presentado: nada que corregir después, y el siguiente no las arrastra."""
    escribe(b, fila("2026-04-10", "F-1", 1000, nif=TIENDA, recargo="52"), fila("2026-05-10", "R-1", -400, causa="R3", nif=CLIENTE), fila("2026-05-11", "V-1", 300, "0", causa="OSS"),
            otros=[dict.fromkeys(OTRO, "") | {"fecha": "2026-05-01", "concepto": "G22", "nombre": "Cuota", "importe": "10"}])
    presentar(b, 2026, 2)
    p = preparar(b, 2026, 3)
    assert not p["por_corregir"] and not {k for k in ("123", "15", "24") if p["modelos"][2][0].get(k)}


# --- lo de un libro mal entendido ---
def test_lo_retenido_que_no_es_ningun_porcentaje_se_dice(b):
    """«15» en «Retención», de una base de 1.000 €, es el 15 % escrito donde van los euros: el 130 salía a más del doble sin avisar."""
    buenas = [fila("2026-04-10", "F-1", 1000, retencion="150"), fila("2026-04-11", "F-2", 1234.56, retencion="185,18"), fila("2026-04-12", "F-3", 100, retencion="7"), fila("2026-04-13", "F-4", -200, retencion="30"),
              # una factura con los suplidos sin retención, en dos líneas; otra con la retención repartida, y la de quien cobra en Ceuta
              fila("2026-04-14", "F-5", 800, retencion="135"), fila("2026-04-14", "F-5", 100, "10"), fila("2026-04-14", "F-5", 200, "0"), fila("2026-04-15", "F-6", 33.33, retencion="5"), fila("2026-04-15", "F-6", 33.33, "10", retencion="5"),
              fila("2026-04-16", "F-7", 1000, "0", retencion="60"), fila("2026-04-17", "F-8", 500)]
    assert not avisos(escribe(b, *buenas), "Lo retenido en")
    p = escribe(b, *buenas, fila("2026-05-10", "F-9", 1000, nombre="Uno SL", retencion="15"), fila("2026-05-11", "F-10", 2350.75, nombre="Dos SL", retencion="0,15"))
    (g, x), = avisos(p, "Lo retenido en")
    assert g == "revisa" and x.startswith("Lo retenido en 2 ventas no es ninguno de los porcentajes que se retienen (15, 7, 19, 24, 2 o 1 %): Dos SL F-10, Uno SL F-9. Mira en «Ingresos»")
    assert donde.de(x, 2026, 2, p)["enlace"] == "/trimestre#2026/2/ingresos"


def test_el_agricultor_retiene_sobre_la_compensacion_tambien(b):
    p = escribe(b, fila("2026-04-10", "F-1", 1000, "12", cuota="120", retencion="22,40"), fila("2026-04-11", "F-2", 1000, "12", cuota="120", retencion="20"), regimen_iva="agricola", actividad="B01", epigrafe="")
    assert not [x for _, x in p["avisos"] if "Lo retenido en" in x]


def test_el_iva_que_no_sale_en_muchas_lineas_es_un_solo_aviso(b):
    """De un libro de mil ventas mal entendido salían 337 avisos iguales en el trimestre."""
    malas = [fila(f"2026-04-{d:02d}", f"F-{d}", 100 + d, nombre="Uno SL", cuota="0,00") for d in range(1, 13)]
    (g, x), = avisos(escribe(b, *malas), "El IVA no sale")
    assert g == "antes" and x.startswith("El IVA no sale en 12 ventas: Uno SL F-1, Uno SL F-10, Uno SL F-11, Uno SL F-12, Uno SL F-2 y 7 más. Llevan su tipo de IVA y la cuota a cero")
    assert donde.de(x, 2026, 2, preparar(b, 2026, 2))["enlace"] == "/trimestre#2026/2/ingresos"
    # unas pocas, cada una el suyo, con sus importes; y lo que es por otra cosa, aparte
    p = escribe(b, *malas[:2], fila("2026-05-02", "G-1", 100, cuota="25"))
    assert [x for _, x in p["avisos"] if x.startswith("El IVA no sale")] == ["El IVA no sale: Uno SL F-1, base 101,00 € al 21 % y cuota 0,00 €.", "El IVA no sale: Uno SL F-2, base 102,00 € al 21 % y cuota 0,00 €.",
                                                                             "El IVA no sale: sin nombre G-1, base 100,00 € al 21 % y cuota 25,00 €."]
