"""Desde cuándo hay negocio (`inicio`): de antes de empezar no hay nada que presentar ni que restar. Todo con datos inventados."""
import threading
from datetime import date

import pytest
from test_pantalla import meter

from facturas import cierre, inicio, niveles, para_decidir, pasos, resumen, revision
from facturas.bandeja import Bandeja
from facturas.cuentas import antes_de_marcar, anual, año_por_defecto, deshacer_presentado, ficheros, ficheros_anual, guardar, guardar_terceros, por_defecto, preparar, presentar, ver
from facturas.pantalla import servidor
from facturas.rectificar import NoSePuede
from tests.ventanas import ventanas

DATOS = {"epigrafe": "972.1"}
COBRO = {"fecha": "2026-11-10", "numero": "", "hasta": "", "nif": "", "nombre": "Caja", "base": "5000", "tipo": "21", "cuota": "", "retencion": ""}


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path / "peluqueria")
    b.negocio = {"nombre": "Peluquería Inventada", "nif": "00000001R"}
    return b


def lleva(b, año=2026, ingresos=None, **datos):
    """La hoja de ese año, con 5.000 € cobrados en noviembre si no se dice otra cosa."""
    b.guardar_hoja(año, {"version": 1, "ingresos": {"4": [COBRO]} if ingresos is None else ingresos, "otros": {}, "tratos": {}, "datos": DATOS | datos})


def compra(b, numero, fecha, base=300):
    cuota = round(base * .21, 2)
    d = {"emisor": "Muebles de Cuento SL", "nif_emisor": "B12345674", "numero_factura": numero, "fecha": fecha, "iva": [{"tipo": 21, "base": base, "cuota": cuota}],
         "recargo": 0, "retencion": 0, "total": round(base + cuota, 2)}
    b.decidir(meter(b, numero, d), "aprobada", d)


def el_130(b, t=4, año=2026):
    m = preparar(b, año, t)["modelos"][t - 1][1]
    return {c: m.get(c, 0) for c in ("13", "15", "19")}


def textos(b, t=4, año=2026):
    return [x for _, x in preparar(b, año, t)["avisos"]]


def test_quien_empieza_en_octubre_no_arrastra_la_rebaja_de_trimestres_sin_negocio(b):
    """La rebaja que no se gasta se resta «en los siguientes pagos fraccionados» del año (art. 110.3.c del Reglamento del IRPF): de los trimestres en
    que no había negocio no hubo ninguno. Salían 500 € en vez de 800, también en el fichero para la sede."""
    lleva(b, inicio="2026-10-05")
    p = preparar(b, 2026, 4)
    assert el_130(b) == {"13": 100, "15": 0, "19": 800} and p["datos"]["primero"] == 4 and p["solos"]["beneficio_anterior"] == 0
    assert [m.no_toca for _, m in p["modelos"]] == ["sin_empezar"] * 3 + [""]
    aviso, = [x for x in textos(b) if x.startswith("Como el negocio empezó el 05/10/2026")]
    assert "baja 100 €" in aviso and not [x for x in textos(b) if "No se ha escrito el beneficio" in x or "no hay nada apuntado" in x] and niveles.aviso(aviso) != aviso
    guardar_terceros(b, 0, {}, {"nombre": "INVENTADA NÚÑEZ, LOLA", "telefono": "600000000", "contacto": "LOLA"})
    f, = [f for f in ficheros(b, 2026, 4)[1] if f.name == "2026_4T_130.txt"]
    from facturas.ficheros_aeat import leer
    assert leer(f.read_text("iso-8859-15"), "130", 2026)[1].get("15", 0) == 0


# A mano (arts. 109 a 111 del Reglamento del IRPF): el 20 % de lo ganado desde enero, con un 5 % de gastos de difícil justificación (el 10 % en el 4.º trimestre de 2026), menos lo pagado en los
# trimestres de antes, menos 100 € y menos lo que quedó sin restar de esos 100 €
@pytest.mark.parametrize("dia,cobrado,gastado,salen", [
    # 3.000 - 150 = 2.850 al 20 %, 570, menos 100. Con 2.000 más: 5.000 - 500 = 4.500 al 20 %, 900, menos 570 y menos 100
    ("2026-07-06", {3: 3000, 4: 2000}, {}, {3: 470, 4: 230}),
    # 1.000 - 50 = 950, 190, menos 100. El segundo, sin vender nada: 190 - 190 - 100. El tercero: 2.850, 570 - 190 - 100, y los 100 que quedaron. El cuarto: 900 - 570 - 100
    ("2026-01-08", {1: 1000, 3: 2000, 4: 2000}, {}, {1: 90, 2: -100, 3: 180, 4: 230}),
    # pierde 2.000 en el tercero: nada al 20 %, y quedan los 100. El cuarto: 7.000 - 3.500 = 3.500, menos 350, 3.150 al 20 %, 630, menos 100 y menos los 100 que quedaron
    ("2026-07-06", {3: 1000, 4: 6000}, {3: 3000, 4: 500}, {3: -100, 4: 430})])
def test_lo_que_paga_quien_empieza_a_mitad_de_año(b, dia, cobrado, gastado, salen):
    b.guardar_hoja(2026, {"version": 1, "ingresos": {str(t): [COBRO | {"fecha": f"2026-{3 * t:02d}-10", "base": str(n)}] for t, n in cobrado.items()}, "tratos": {}, "datos": DATOS | {"inicio": dia},
                          "otros": {str(t): [{"fecha": f"2026-{3 * t:02d}-11", "concepto": "G22", "nombre": "Varios", "importe": str(n)}] for t, n in gastado.items()}})
    p = preparar(b, 2026, 4)
    assert not p["errores"] and {t: m["19"] for t, (_, m) in enumerate(p["modelos"], 1) if t in salen} == salen
    assert [m.no_toca for t, (_, m) in enumerate(p["modelos"], 1) if t not in salen] == ["sin_empezar"] * (4 - len(salen))


def test_sin_saber_cuando_empezo_no_se_arrastra_y_se_pregunta(b):
    lleva(b, beneficio_anterior="0")
    assert el_130(b) == {"13": 100, "15": 0, "19": 800}
    aviso, = [x for x in textos(b) if "no hay nada apuntado" in x]
    assert "de enero a septiembre no hay nada apuntado" in aviso and "qué día empezó" in aviso and niveles.aviso(aviso) != aviso
    # al marcar el 4.º se marcan los de antes, vacíos: ni entonces ni al quitar la marca vuelve la rebaja, y no hay nada que corregir
    presentar(b, 2026, 4)
    assert [bool(c.get("sin_nada")) for _, c in sorted(b.cierres[2026].items())] == [True, True, True, False]
    assert el_130(b)["19"] == 800 and not preparar(b, 2026, 4)["por_corregir"]
    deshacer_presentado(b, 2026, 4)
    assert el_130(b)["19"] == 800
    # de un negocio de otro año, lo normal es que falte lo de esos meses: tampoco se arrastra, y se dice qué hacer
    lleva(b, beneficio_anterior="0", inicio="2019-03-01")
    aviso, = [x for x in textos(b) if "no hay nada apuntado" in x]
    assert el_130(b)["15"] == 0 and "«Venir de otro programa»" in aviso and niveles.aviso(aviso) != aviso


def test_la_rebaja_de_un_trimestre_que_si_se_presento_se_resta(b):
    """El 130 sin nada dentro de un negocio que ya existía se presenta (con -100 en la 19), y esos 100 € se restan después."""
    lleva(b, beneficio_anterior="0")
    presentar(b, 2026, 3)  # la persona ha presentado el tercero: del primero y el segundo no se sabe
    assert el_130(b) == {"13": 100, "15": 100, "19": 700}
    # y del que empezó este año, los trimestres en que ya había negocio, aunque no vendiera nada
    b.cierres = {}
    lleva(b, inicio="2026-05-02")
    assert el_130(b) == {"13": 100, "15": 200, "19": 600}


def test_de_antes_de_empezar_ni_plazos_ni_marcas(b):
    lleva(b, inicio="2026-10-09")
    compra(b, "M-1", "2026-09-20")
    assert [(p["t"], p["fecha"]) for p in resumen.proximos(b, date(2026, 10, 10), date(2027, 2, 1)) if p["t"] and "303" in p["modelos"]] == [(4, "2027-02-01")]
    assert revision.vencidos(b, date(2026, 12, 24)) == []
    v = ver(b, 2026, 3)
    assert v["sin_empezar"] and v["modelos"] == [] and not v["venir"] and [a["texto"] for a in v["avisos"]] == [
        "En «Datos del año» pone que el negocio empezó el 09/10/2026: el 3T de 2026 es de antes, y no hay nada que presentar."]
    assert v["avisos"][0]["llano"] != v["avisos"][0]["texto"]
    p, hechos = ficheros(b, 2026, 3)
    assert hechos == [] and "es de antes" in p["problemas_aeat"][0]
    with pytest.raises(NoSePuede, match="es de antes"):
        presentar(b, 2026, 3)
    presentar(b, 2026, 4)
    assert list(b.cierres[2026]) == [4]
    assert not [x for x in anual(b, 2026)["avisos"] if "sin marcar como presentado" in x]


def test_al_marcar_se_dice_que_hacer_si_aun_no_habia_empezado(b):
    """A quien empezó en octubre y no ha dicho el día le proponía marcar también de enero a septiembre, y la única otra salida era no marcar nada."""
    lleva(b)
    pregunta = antes_de_marcar(b, 2026, 4)
    dice = [x for x in pregunta["textos"] if x.startswith("Si el negocio empezó después del 3T, escribe antes en «Datos del año» qué día")]
    assert len(dice) == 1 and pregunta["textos"].index(dice[0]) == 1
    # con ventas en mayo solo puede ser de antes el primero; con el día escrito, o con el año anterior aquí, no hay nada que preguntar de eso
    lleva(b, ingresos={"2": [COBRO | {"fecha": "2026-05-10"}], "4": [COBRO]})
    assert [x[:41] for x in antes_de_marcar(b, 2026, 4)["textos"][1:2]] == ["Si el negocio empezó después del 1T, escr"]
    lleva(b, inicio="2026-10-05")
    assert not [x for x in antes_de_marcar(b, 2026, 4)["textos"] if "empezó" in x]
    lleva(b)
    lleva(b, 2025)
    assert not [x for x in antes_de_marcar(b, 2026, 4)["textos"] if "empezó" in x]


def test_en_la_pantalla_de_un_trimestre_de_antes_no_se_pide_nada(b, tmp_path):
    """Ni preparar, ni marcar, ni los apellidos para unos ficheros que no hay. Y sin el día escrito, el aviso de que no hay ventas lleva también a escribirlo."""
    lleva(b, ingresos={})
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/trimestre#2026/3'), pide = () => ['preparar', 'presentado', 'falta-nombre'].map(x => v.dice(x) !== ''), sale = [v.dice('avisos'), pide()];
          await v.pulsa(v.todos('#avisos a').find(a => a.textContent === 'Ir a «Datos del año»' && a.href.endsWith('datos-inicio')));
          await v.pon(v.$('datos').querySelector('[name="inicio"]'), '2026-10-09');
          return [...sale, v.dice('avisos'), pide()];""", url=f"http://127.0.0.1:{s.server_port}")
    finally:
        s.shutdown()
        s.server_close()
    assert inicio.AUN_NO in r[0] and r[1] == [True] * 3
    assert "el 3T de 2026 es de antes, y no hay nada que presentar" in r[2] and r[3] == [False] * 3


def test_lo_que_se_compro_antes_de_empezar_cuenta_en_el_primer_trimestre(b):
    """Arts. 99.Tres y 111 de la Ley del IVA: si no, ese IVA se quedaba en un trimestre que no se presenta."""
    lleva(b, inicio="2026-10-09")
    compra(b, "M-1", "2026-09-20")
    (iva, irpf), = preparar(b, 2026, 4)["modelos"][3:]
    assert (iva["29"], iva["46"]) == (63, 987) and irpf["02"] - irpf["dificil"] == 300
    aviso, = [x for x in textos(b) if x.startswith("Compras de antes de empezar")]
    assert "M-1.pdf" in aviso and "art. 111" in aviso and not [x for x in textos(b) if "trimestre ya presentado" in x] and niveles.aviso(aviso) != aviso


def test_sin_ninguna_venta_se_dice_que_hacer_si_aun_no_habia_empezado(b):
    """Quien se da de alta en octubre y no dice el día leía que de julio a septiembre le faltaba apuntar lo cobrado, y nada le decía cómo contestar que no tenía el negocio."""
    sale = lambda t=3, año=2026: [a.get("si_no") for a in ver(b, año, t)["avisos"] if a["texto"].startswith("No hay ningún ingreso")]  # noqa: E731
    cosa = lambda hoy: next(c["motivos"] for c in para_decidir.ver(b, hoy)["cosas"] if c["titulo"].startswith("No hay ningún ingreso"))  # noqa: E731
    paso = lambda hoy: next(x["detalle"] for x in pasos.ver(b, hoy)["pasos"] if "no has apuntado nada de lo que has cobrado" in x["titulo"])  # noqa: E731
    otro = lambda **k: {"2": [COBRO | {"fecha": "2026-05-10"}]} | k  # noqa: E731
    lleva(b)  # cobra en noviembre: el tercero está vacío
    assert sale() == [{"texto": inicio.AUN_NO, "donde": {"enlace": "/trimestre#2026/3/datos-inicio", "texto": "Ir a «Datos del año»"}}]
    assert cosa(date(2026, 10, 10)) == [inicio.AUN_NO] and paso(date(2026, 10, 10)) == "Impide presentar el trimestre. " + inicio.AUN_NO
    lleva(b, ingresos={})
    assert cosa(date(2026, 12, 24)) == [] and paso(date(2026, 12, 24)) == ""  # el trimestre no ha acabado: aún puede cobrar
    # con el día escrito, ese trimestre ni se pide; y donde ya se ve que había negocio, no se pregunta: ventas de antes, el año pasado o algo presentado
    lleva(b, inicio="2026-10-05")
    assert sale() == []
    lleva(b, ingresos=otro())
    assert sale() == [None] and sale(1) != [None]
    lleva(b, 2025, ingresos={"4": [COBRO | {"fecha": "2025-11-10"}]})
    lleva(b)
    assert sale() == [None] and cosa(date(2026, 10, 10)) == [] and paso(date(2026, 10, 10)) == "Impide presentar el trimestre."
    b.guardar_hoja(2025, {"version": 9, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {}})
    b.cierres = {2026: {1: {"externo": True, "facturas": [], "303": {"46": 20, "71": 20, "27": 20}, "130": {}}}}
    assert sale() == [None]


def test_quien_empieza_en_enero_con_compras_de_diciembre(b):
    lleva(b, 2026, ingresos={}, inicio="2027-01-15")
    compra(b, "M-1", "2026-12-20")
    assert preparar(b, 2026, 4)["datos"]["primero"] == 5 and revision.vencidos(b, date(2027, 2, 10)) == []
    plazos = resumen.proximos(b, date(2027, 1, 20), date(2027, 4, 30))
    assert {(p["año"], p["t"]) for p in plazos if p["modelos"][0] == "303"} == {(2027, 1)} and not [p for p in plazos if "347" in p["modelos"]]
    p = preparar(b, 2027, 1)
    assert p["modelos"][0][0]["29"] == 63 and p["modelos"][0][1]["02"] == 0  # el gasto es de 2026
    aviso, = [x for x in textos(b, 1, 2027) if x.startswith("Compras de 2026, de antes de empezar")]
    assert "Su IVA (63,00 €) se deduce en este trimestre (art. 111" in aviso and niveles.aviso(aviso) != aviso
    assert not [x for x in textos(b, 1, 2027) if "empieza con los datos de" in x]  # no hubo un año anterior que comparar
    assert [x for x in anual(b, 2026)["avisos"] if x.startswith("Compras de 2026, de antes de empezar")]


def test_si_hay_algo_de_antes_de_ese_dia_se_dice_y_cuenta(b):
    lleva(b, ingresos={"2": [COBRO | {"fecha": "2026-05-10"}], "4": [COBRO]}, inicio="2026-10-09")
    p = preparar(b, 2026, 4)
    assert p["datos"]["primero"] == 2 and p["avisos"][0][0] == "antes" and "hay ventas o sueldos del 2T de 2026" in p["avisos"][0][1]
    assert niveles.aviso(p["avisos"][0][1]) != p["avisos"][0][1]
    # lo que se compró entonces sigue en su trimestre, y una sola vez
    compra(b, "M-1", "2026-06-20")
    assert [m["29"] if "29" in m else 0 for m, _ in preparar(b, 2026, 4)["modelos"]] == [0, 63, 0, 0]
    # y lo mismo si lo que hay es un trimestre presentado de verdad
    b.cierres = {2026: {1: {"externo": True, "facturas": [], "303": {"46": 20, "71": 20, "27": 20}, "130": {}}}}
    p = preparar(b, 2026, 4)
    assert p["datos"]["primero"] == 1 and [g for g, x in p["avisos"] if "hay algo presentado del 1T" in x] == ["antes"]


def test_el_dia_es_uno_para_todos_los_años(b):
    """Se escribe en la hoja de un año y vale para los demás. Con dos distintos, el primero: con él no se deja nada sin pedir."""
    assert [inicio.primero(2026, d) for d in (None, date(2025, 11, 1), date(2026, 3, 31), date(2026, 4, 1), date(2027, 1, 1))] == [1, 1, 1, 2, 5]
    lleva(b, 2027, ingresos={}, inicio="2026-11-20")
    assert preparar(b, 2026, 4)["datos"]["primero"] == 4 and preparar(b, 2025, 4)["datos"]["primero"] == 5 and preparar(b, 2027, 1)["datos"]["primero"] == 1
    lleva(b, 2026, inicio="2026-05-01")
    assert preparar(b, 2027, 1)["datos"]["inicio"] == date(2026, 5, 1)
    lleva(b, 2026, inicio="el otro día")
    (e,), x = [e for e in preparar(b, 2026, 1)["errores"] if e["campo"] == "inicio"], preparar(b, 2026, 1)["datos"]
    assert e["grave"] and x["inicio"] == date(2026, 11, 20)  # lo que no se entiende se dice, y no cuenta


def test_el_dia_se_corrige_desde_cualquier_año(b):
    """Se escribe en octubre y, en enero, el año nuevo se lo lleva en su hoja. Corregido ahí no valía: seguía contando el de la hoja de antes, y nada lo decía."""
    def pon(año, dia):
        h = b.hoja(año)
        guardar(b, año, 1, h.get("version", 0), {"ingresos": [], "otros": [], "tratos": {}, "datos": h["datos"] | {"inicio": dia}})
        return [b.hoja(a)["datos"].get("inicio", "") for a in (2025, 2026, 2027)], inicio.escrito(b)

    lleva(b, inicio="2026-10-05")
    b.guardar_hoja(2025, {"version": 3, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {"epigrafe": "972.1"}})  # sin él: así sigue
    assert pon(2027, "2026-10-05") == (["", "2026-10-05", "2026-10-05"], date(2026, 10, 5))
    version, _ = b.hoja(2026)["version"], pon(2027, "2026-11-02")
    assert _ == (["", "2026-11-02", "2026-11-02"], date(2026, 11, 2)) and b.hoja(2026)["version"] == version + 1  # quien tenga abierto ese año, que lo sepa
    assert b.hoja(2026)["ingresos"] == {"4": [COBRO]} and b.hoja(2025)["version"] == 3
    assert pon(2026, "ayer")[0] == ["", "ayer", "2026-11-02"]  # lo que no se entiende se queda en su hoja, señalado
    assert pon(2027, "") == (["", "", ""], None)  # y se quita de todas


def test_el_trimestre_y_el_año_que_se_abren(b):
    lleva(b, ingresos={}, inicio="2026-10-09")
    assert [por_defecto(d, b) for d in (date(2026, 10, 10), date(2026, 11, 5), date(2027, 1, 9))] == [(2026, 4), (2026, 4), (2026, 4)]
    lleva(b, ingresos={}, inicio="2027-01-04")
    assert por_defecto(date(2027, 1, 9), b) == (2027, 1) and año_por_defecto(b, date(2027, 1, 9)) == 2027
    assert por_defecto(date(2026, 12, 20), b) == (2026, 4)  # aún no ha empezado


def test_una_sociedad_abre_el_año_que_cierra_hasta_que_deposita_sus_cuentas(b):
    """El 10 de julio, con el 200 por presentar y las cuentas por depositar, «Año» y «Contabilidad» abrían el año en curso, que aún no tiene nada que cerrar."""
    lleva(b)
    assert [año_por_defecto(b, date(2027, *d)) for d in ((6, 30), (7, 10))] == [2026, 2027]  # el de una persona, hasta que acaba la renta
    lleva(b, forma="sociedad", capital="3000", constitucion="2020-01-15")
    assert [año_por_defecto(b, date(2027, *d)) for d in ((1, 2), (7, 10), (7, 30), (7, 31))] == [2026, 2026, 2026, 2027]


def test_en_modulos_y_en_una_sociedad_vale_el_dia_que_ya_se_escribe(b):
    modulos = {"epigrafe": "673.2", "poblacion": "30000", "enero": {"personal no asalariado": "1", "mesas": "6"}}
    b.guardar_hoja(2026, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "modulos": modulos, "datos": {"metodo_irpf": "modulos", "regimen_iva": "simplificado", "inicio": "2026-08-01"}})
    p = preparar(b, 2026, 4)
    assert p["datos"]["md"]["alta"] == date(2026, 8, 1) and p["datos"]["primero"] == 3 and p["modelos"][2][1]["parte"] == round(6100 / 92, 2)
    b.guardar_hoja(2026, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "modulos": modulos | {"alta": "2026-05-15"}, "datos": {"metodo_irpf": "modulos", "regimen_iva": "simplificado"}})
    assert preparar(b, 2026, 4)["datos"]["primero"] == 2
    lleva(b, forma="sociedad", capital="3000", constitucion="2026-07-20")
    assert preparar(b, 2026, 4)["datos"]["primero"] == 3


def test_en_una_comunidad_de_bienes_tampoco(b):
    b.negocio = {"nombre": "Inventadas CB", "nif": "E00000018"}
    quienes = [{"nombre": "Inventada Uno, Ana", "nif": "00000002W", "beneficio_anterior": "0"}, {"nombre": "Inventada Dos, Eva", "nif": "00000003A", "beneficio_anterior": "0"}]
    b.guardar_hoja(2026, {"version": 1, "ingresos": {"4": [COBRO]}, "otros": {}, "tratos": {}, "participes": quienes, "datos": DATOS | {"forma": "atribucion"}})
    assert [(m[4]["15"], m[4]["19"]) for m in preparar(b, 2026, 4)["130s"].values()] == [(0, 350), (0, 350)]
    assert [x for x in textos(b) if "no hay nada apuntado" in x]
    presentar(b, 2026, 4)
    assert not preparar(b, 2026, 4)["por_corregir"] and b.cierres[2026][1]["sin_nada"]


def test_al_cerrar_se_pregunta_por_el_genero_que_queda(b):
    """Quedarse lo que no se vendió, o regalarlo, es como venderlo (arts. 9.1.º y 79.Tres de la Ley del IVA y 28.4 de la del IRPF), y no sale de ninguna factura: no lo decía nadie. Se dice
    una vez, en el trimestre en que se cierra, y solo a quien compra para vender."""
    from facturas.niveles import aviso as en_llano

    def dice(t, **mas):
        lleva(b, ingresos={"3": [COBRO | {"fecha": "2026-08-10"}]}, inicio="2020-01-01", beneficio_anterior="20000", cese="2026-08-15", **mas)
        pon(b, 2026, tratos={"B12345674": {"concepto": trato, "iva": "", "gasto": "", "base": ""}})
        return [x for g, x in preparar(b, 2026, t)["avisos"] if "el género que no se vendió" in x and g == "ojo"]
    compra(b, "M-1", "2026-07-20", 1000)
    trato = "G01"
    (x,) = dice(3)
    assert x.startswith("El negocio cerró el 15/08/2026. Si te quedas el género") and "lleva IVA, si se dedujo al comprarlo" in x and "con su IVA" in en_llano(x) and not dice(2) and not dice(4)
    (x,) = dice(3, regimen_iva="recargo")  # no se dedujo nada al comprarlo
    assert "IVA" not in x and "IVA" not in en_llano(x)
    assert not dice(3, metodo_irpf="modulos", regimen_iva="simplificado") and not dice(3, forma="sociedad")
    trato = "G16"  # un gestor
    assert not dice(3)


def test_quien_cierra_con_iva_a_su_favor_lo_pide_en_el_ultimo_303_del_año(b):
    """El saldo se devuelve si se pide «en la autoliquidación correspondiente al último período de liquidación» del año (art. 115.Uno de la Ley del IVA). Con el negocio cerrado en agosto
    y 2.940 € a su favor, del 4.º trimestre decía «no hay nada que presentar», y se perdían."""
    lleva(b, ingresos={"1": [COBRO | {"fecha": "2026-02-10"}], "3": [COBRO | {"fecha": "2026-08-10", "base": "1000"}]}, inicio="2020-01-01", beneficio_anterior="20000", cese="2026-08-15")
    compra(b, "M-1", "2026-07-20", 15000)
    for t in (1, 2, 3):
        presentar(b, 2026, t)
    p = preparar(b, 2026, 4)
    assert p["modelos"][3][0]["110"] == 2940 and [g for g, x in p["avisos"] if x.startswith("El negocio cerró el 15/08/2026 y quedan 2.940,00 € de IVA a tu favor")] == ["antes"]
    assert not [x for _, x in p["avisos"] if x.startswith("No hay ningún ingreso")]  # ya no tiene por qué haberlo
    aviso, = [a for a in ver(b, 2026, 4)["avisos"] if a["texto"].startswith("El negocio cerró")]
    assert aviso["llano"] != aviso["texto"] and aviso["donde"]["enlace"].endswith("/datos-devolucion")
    # solo el 303: el pago a cuenta de la renta es de quien ejerce una actividad (art. 109.1 del Reglamento del IRPF), y se pedía también
    toca = [x for x in resumen.proximos(b, date(2027, 1, 5), date(2027, 2, 10)) if x["t"] == 4]
    assert [(x["modelos"], dict(x["importes"])) for x in toca] == [(["303"], {"303": 0})]
    m130, = [m for m in ver(b, 2026, 4)["modelos"] if m["nombre"] == "130"]
    assert "ya había cerrado" in m130["no_toca"] and "ya habías cerrado" in m130["frase"]
    # y al pasar el plazo no se pregunta si cerró, que ya está dicho, sino que se dice por qué hay que presentarlo
    v, = [v for v in revision.vencidos(b, date(2027, 2, 10)) if v.get("entero")]
    assert v["t"] == 4 and "di qué día" not in v["texto"] and v["texto"].endswith("en él se pide la devolución de los 2.940,00 € de IVA que quedan a tu favor.")
    paso, = [x for x in pasos.ver(b, date(2027, 2, 10))["pasos"] if x["titulo"] == "Presenta lo de octubre a diciembre de 2026"]
    assert "Ya habías cerrado el negocio, pero" in paso["detalle"] and "di qué día" not in paso["detalle"]
    # con la cuenta escrita, sale en el fichero
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"devolucion": "ES9121000418450200051332"}, "version": h["version"] + 1})
    guardar_terceros(b, 0, {}, {"nombre": "INVENTADA NÚÑEZ, LOLA", "telefono": "600000000", "contacto": "LOLA"})
    p, hechos = ficheros(b, 2026, 4)
    assert p["modelos"][3][0]["73"] == 2940 and "2026_4T_303.txt" in {f.name for f in hechos} and "2026_4T_130.txt" not in {f.name for f in hechos}
    dicho, = [x for g, x in p["avisos"] if x.startswith("El negocio cerró")]
    assert "en él se pide la devolución de los 2.940,00 €" in dicho and niveles.aviso(dicho) != dicho
    presentar(b, 2026, 4)
    assert not [x for x in textos(b) if x.startswith("El negocio cerró")] and "no hay nada que presentar" in textos(b, 1, 2027)[0]
    # si resulta que no había cerrado, el 130 de ese trimestre sí tocaba
    assert b.cierres[2026][4]["sin_130"] == "cerrado" and not [x for x in textos(b) if "sin el 130" in x]
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"cese": ""}, "version": h["version"] + 1})
    assert [x for x in textos(b) if x.startswith("El 4T se dio por presentado sin el 130")]


@pytest.mark.parametrize("provisional,sale,dicho", [("80", 63, "lleva lo que se regulariza al acabar el año (casilla 44)"), ("20", -63, "quedan 63,00 € de IVA a tu favor")])
def test_quien_cierra_con_prorrata_la_regulariza_en_el_ultimo_303_del_año(b, provisional, sale, dicho):
    """La definitiva se calcula «en la última declaración-liquidación» del año (art. 105.Cuatro de la Ley del IVA). Del 4.º decía que no había nada que presentar, y no se declaraba en ninguna:
    de los 210 € de una compra se habían deducido 168 (o 42) y la definitiva es del 50 %, 105 €."""
    lleva(b, ingresos={"1": [COBRO | {"fecha": "2026-02-10"}], "2": [COBRO | {"fecha": "2026-05-10", "tipo": "0"}]}, inicio="2020-01-01", beneficio_anterior="20000", cese="2026-05-15",
          prorrata="general", prorrata_provisional=provisional)
    compra(b, "M-1", "2026-02-20", 1000)
    presentar(b, 2026, 2)
    p = preparar(b, 2026, 4)
    aviso, = [x for x in textos(b) if x.startswith("El negocio cerró el 15/05/2026")]
    assert p["modelos"][3][0]["71"] == sale and dicho in aviso and niveles.aviso(aviso) != aviso
    x, = [x for x in resumen.proximos(b, date(2027, 1, 5), date(2027, 2, 10)) if x["t"] == 4]
    assert x["modelos"] == ["303"] and dict(x["importes"]) == {"303": sale}
    assert "no hay nada que presentar" in textos(b, 3)[0] and anual(b, 2026)["390"]["65"] == sum(m["46"] for m, _ in p["modelos"])
    # de los años de después ya no hay nada que regularizar
    luego = preparar(b, 2027, 4)["regularizacion"]
    assert not luego["43"] and not luego["44"] and "no hay nada que presentar" in textos(b, 4, 2027)[0]


def test_quien_cierra_y_solo_alquila_presenta_el_390(b):
    """No lo presenta porque da ese resumen en su último 303 del año; si cierra antes y no le toca, sí (art. 1.3 de la Orden EHA/3111/2009): no se decía."""
    alquiler = COBRO | {"base": "1000", "nif": "B12345674", "nombre": "Inquilino Inventado SL", "retencion": "190"}
    datos = {"epigrafe": "861.2", "inicio": "2020-01-01", "beneficio_anterior": "20000"}
    lleva(b, ingresos={"1": [alquiler | {"fecha": "2026-01-05"}], "2": [alquiler | {"fecha": "2026-04-05"}]}, **datos)
    guardar_terceros(b, 0, {}, {"nombre": "INVENTADA NÚÑEZ, LOLA", "telefono": "600000000", "contacto": "LOLA"})
    del_390 = lambda: [x for x in resumen.proximos(b, date(2027, 1, 5), date(2027, 2, 10)) if "390" in x["modelos"]]  # noqa: E731
    assert not del_390() and ficheros_anual(b, 2026)[0]["fichero_390"] is None
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"cese": "2026-04-30"}, "version": h["version"] + 1})
    x, = del_390()
    a = ficheros_anual(b, 2026)[0]
    assert dict(x["importes"]) == {"390": 420} and a["fichero_390"].name == "2026_0A_390.txt"
    dichos = [t for _, t in a["graves"] if "390" in t]
    assert len(dichos) == 1 and dichos[0].startswith("El 390 de 2026 hay que presentarlo") and niveles.aviso(dichos[0]) != dichos[0] and [p["estado"] for p in cierre.lista(b, 2026) if p["que"] == "390 preparado"] == ["bien"]


def test_despues_de_cerrar_no_se_piden_los_303_de_cada_mes(b):
    """Con un 303 cada mes, los plazos seguían pidiendo los de todos los meses, también al año siguiente. Queda el de diciembre, si hay algo a favor; en la devolución mensual ya se pidió."""
    guardar_terceros(b, 0, {}, {"nombre": "INVENTADA NÚÑEZ, LOLA", "telefono": "600000000", "contacto": "LOLA"})
    compra(b, "M-1", "2026-07-20", 15000)

    def quedan(motivo):
        lleva(b, ingresos={"3": [COBRO | {"fecha": "2026-08-10"}]}, inicio="2020-01-01", beneficio_anterior="20000", cese="2026-08-15", sii="1", sii_motivo=motivo, devolucion="ES9121000418450200051332")
        meses = [x["mes"] for x in resumen.proximos(b, date(2026, 9, 1), date(2027, 12, 31)) if "303" in x["modelos"]]
        assert [x["modelos"] for x in resumen.proximos(b, date(2027, 1, 5), date(2027, 2, 10)) if x["t"] == 4 and "130" in x["modelos"]] == []
        return meses, [v["texto"] for v in revision.vencidos(b, date(2027, 2, 10)) if "303 de" in v["texto"]], sorted(f.name for f in ficheros(b, 2026, 4)[1] if "_303" in f.name)
    meses, vencidos, hechos = quedan("")
    assert meses == ["agosto", "diciembre"] and hechos == ["2026_12_303.txt"] and vencidos == [x for x in vencidos if "diciembre de 2026 venció el 01/02/2027" in x] != []
    assert [m["periodo"] for m in ver(b, 2026, 4)["modelos"] if m["nombre"] == "303"] == ["diciembre"]
    meses, vencidos, hechos = quedan("redeme")
    assert meses == ["agosto"] and hechos == vencidos == [] and textos(b) == [
        "En «Datos del año» pone que el negocio cerró el 15/08/2026: el 4T de 2026 es de después, y no hay nada que presentar."]


def test_quien_cierra_sin_nada_a_su_favor_no_presenta_el_ultimo(b):
    lleva(b, ingresos={"3": [COBRO | {"fecha": "2026-08-10"}]}, inicio="2020-01-01", beneficio_anterior="20000", cese="2026-08-15")
    assert textos(b) == ["En «Datos del año» pone que el negocio cerró el 15/08/2026: el 4T de 2026 es de después, y no hay nada que presentar."]
    # si cierra en el mismo 4.º trimestre se presenta como siempre, y lo que quede a favor se dice igual
    lleva(b, inicio="2020-01-01", beneficio_anterior="20000", cese="2026-11-30")
    assert not [x for x in textos(b) if "cerró" in x]
    compra(b, "M-1", "2026-11-20", 15000)
    assert [x for x in textos(b) if x.startswith("El negocio cerró el 30/11/2026 y quedan 2.100,00 € de IVA a tu favor")]


@pytest.mark.parametrize("desde", ["1", "5"])
def test_quien_empieza_en_mayo_no_presenta_el_303_de_abril(b, desde):
    """Con un 303 cada mes (la devolución mensual, que es de quien empieza invirtiendo), se le pedía el de abril, de antes de empezar, y en él se deducía lo comprado antes: va en el primero de
    verdad (arts. 99.Tres y 111 de la Ley del IVA)."""
    from facturas.cuentas import presentar_mes
    from facturas.sii import Suministro

    compra(b, "M-1", "2026-03-20"), compra(b, "M-2", "2026-04-28", 200)
    lleva(b, ingresos={"2": [COBRO | {"fecha": "2026-05-20", "numero": "V-1"}]}, inicio="2026-05-10", sii=desde, sii_motivo="redeme")
    p = preparar(b, 2026, 2)
    assert {per: m["46"] for per, _, m in p["meses_303"] if m["46"]} == {"05": 1050 - 63 - 42}  # 5.000 € al 21 %, menos el IVA de 300 y de 200 €
    assert [x.get("mes") for x in resumen.proximos(b, date(2026, 5, 11), date(2026, 9, 1)) if "303" in x["modelos"]] == ["mayo", "junio", "julio"]
    assert [m.get("periodo") for m in ver(b, 2026, 2)["modelos"] if m["nombre"] == "303"] == ["mayo", "junio"]
    assert {r["periodo"] for r in Suministro(b).registros(2026)[0] if r["libro"] == "R"} == {(2026, 5)}  # y en el SII, en el mismo
    presentar_mes(b, 2026, "05")
    assert list(b.meses_303[2026]) == ["05"] and not preparar(b, 2026, 2)["por_corregir"]


def pon(b, año, t=4, **cambia):
    """Guardar esa hoja como la pantalla, con algo cambiado."""
    h = b.hoja(año)
    guardar(b, año, t, h["version"], {"ingresos": h["ingresos"].get(str(t), []), "otros": h["otros"].get(str(t), []), "tratos": h["tratos"], "datos": h["datos"], "modulos": h.get("modulos") or {}} | cambia)


def cerro(b, año, dia):
    pon(b, año, datos=b.hoja(año)["datos"] | {"cese": dia})
    return [b.hoja(a)["datos"].get("cese", "") for a in (2026, 2027)]


def test_el_dia_en_que_cerro_vale_en_todos_los_años(b):
    """Cada año guarda el suyo, y el que ya tenía hoja no se enteraba: escrito en 2026, se seguía preguntando por el 1T de 2027; escrito en 2027, se seguían pidiendo el 3T y el 4T de 2026."""
    def vence():
        return [v["texto"][:13] for v in revision.vencidos(b, date(2027, 5, 3)) if v.get("entero")]

    lleva(b, ingresos={"2": [COBRO | {"fecha": "2026-05-10"}]}, inicio="2020-01-01", beneficio_anterior="20000")
    presentar(b, 2026, 2)
    pon(b, 2027, 1, otros=[{"fecha": "2027-01-08", "concepto": "G24", "nombre": "Comisión", "importe": "5"}])
    assert vence() == ["El 3T de 2026", "El 4T de 2026", "El 1T de 2027"]
    assert cerro(b, 2027, "2026-05-31") == ["2026-05-31"] * 2 and vence() == []
    assert cerro(b, 2026, "0002-06-30") == ["0002-06-30", ""]  # a medio escribir no es ningún día
    assert cerro(b, 2026, "2026-06-30") == ["2026-06-30"] * 2 and vence() == []
    # se había escrito mal el año: el de antes vuelve a estar abierto
    assert cerro(b, 2027, "2027-03-31") == ["", "2027-03-31"] and vence() == ["El 3T de 2026", "El 4T de 2026", "El 1T de 2027"]
    cerro(b, 2027, "")
    # quien vuelve a abrir lo quita en el año en que abre: el año en que cerró sigue cerrado
    assert cerro(b, 2026, "2026-05-31") == ["2026-05-31"] * 2 and cerro(b, 2027, "") == ["2026-05-31", ""] and vence() == ["El 1T de 2027"]
    pon(b, 2027, 1, ingresos=[COBRO | {"fecha": "2027-02-10"}])
    assert cerro(b, 2026, "2026-06-15") == ["2026-06-15", ""]  # y ya con ventas, tampoco se le vuelve a poner


def test_un_dia_que_no_puede_ser_no_pasa_a_los_demas_años(b):
    """Con ventas de después, o el día está mal o ha vuelto a abrir: lo dice el aviso, y mientras no se deja de pedir nada de otros años. La venta de un bien del negocio, al cerrar, sí puede ser."""
    from facturas.emitir import Emision
    from tests.test_bienes import bien

    lleva(b, inicio="2020-01-01")
    pon(b, 2027, 1, otros=[{"fecha": "2027-01-08", "concepto": "G24", "nombre": "Comisión", "importe": "5"}])
    assert cerro(b, 2026, "2026-10-31") == ["2026-10-31", ""] and any("hay ventas de después" in x for x in textos(b))
    b.bienes = {"version": 1, "lista": [bien(valor="5000", baja="2026-11-10", motivo="02", venta="V-1")]}
    lleva(b, ingresos={"4": [COBRO | {"numero": "V-1"}]}, inicio="2020-01-01")
    assert cerro(b, 2026, "2026-10-31") == ["2026-10-31"] * 2
    # lo que se emite aquí no está en la hoja, y también son ventas
    cerro(b, 2026, "")
    Emision.ingresos, suyo = lambda self, año: [{"t": 1, "fecha": "2027-01-20", "numero": "F2027-00001"}] if año == 2027 else [], Emision.ingresos
    try:
        assert cerro(b, 2026, "2026-10-31") == ["2026-10-31", ""]
    finally:
        Emision.ingresos = suyo


def test_la_baja_en_modulos_tambien_vale_en_todos_los_años(b):
    """En módulos se escribe en «Módulos», que cambia lo que se paga ese año, y solo en el año en que cerró."""
    unidades = {"personal no asalariado": "1", "potencia electrica": "5", "mesas": "4"}
    md = {"epigrafe": "673.2", "poblacion": "20000", "enero": unidades, "media": unidades}
    b.guardar_hoja(2026, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "modulos": md, "datos": {"metodo_irpf": "modulos", "regimen_iva": "simplificado", "inicio": "2020-01-01"}})
    pon(b, 2027, 1, modulos=md)
    assert preparar(b, 2027, 1)["modelos"][0][1]["19"] > 0
    pon(b, 2026, modulos=md | {"baja": "2026-12-20"})
    p = preparar(b, 2027, 4)
    assert p["datos"]["cese"] == date(2026, 12, 20) and not any(m.get("19") for _, m in p["modelos"]) and not any(m.get("71") for m, _ in p["modelos"])  # ni la renta de las unidades que tenía
    # escrito en el siguiente, que ya no va por módulos
    pon(b, 2026, modulos=md)
    assert not b.hoja(2027)["datos"]["cese"]
    pon(b, 2027, 1, datos=b.hoja(2027)["datos"] | {"metodo_irpf": "", "regimen_iva": "", "cese": "2026-05-31"}, modulos={})
    h = b.hoja(2026)
    assert h["modulos"]["baja"] == "2026-05-31" and not h["datos"]["cese"] and [bool(m.get("19")) for _, m in preparar(b, 2026, 4)["modelos"]] == [True, True, False, False]


def test_un_cierre_de_antes_de_empezar_no_vale(b):
    """Con las dos fechas cambiadas, ningún trimestre tocaba: ni los de antes de empezar ni los de después de cerrar."""
    lleva(b, inicio="2026-10-05", cese="2026-02-15")
    p = preparar(b, 2026, 4)
    assert [(e["campo"], e["grave"]) for e in p["errores"]] == [("cese", True)] and p["datos"]["ultimo"] == 4 and "303" in resumen.que_toca(b, 2026, 4)["modelos"]


def test_quien_cierra_con_el_iva_en_declaracion_anual_presenta_la_del_año(b):
    """En ese régimen el periodo es el año entero (art. 163 duotricies.Uno de la Ley del IVA): decía que en enero no había nada que presentar, y no se había declarado ninguna venta."""
    lleva(b, 2027, ingresos={"2": [COBRO | {"fecha": "2027-05-10", "base": "10000"}]}, inicio="2020-01-01", beneficio_anterior="20000", regimen_iva="anual", cuota_referencia="400", cese="2027-05-15")
    x, = [x for x in resumen.proximos(b, date(2028, 1, 5), date(2028, 2, 10)) if x["t"] == 4]
    assert dict(x["importes"])["303"] == 2100 - 300 and x["iva_del_año"]
    dicho, = [x for x in textos(b, 4, 2027) if x.startswith("El negocio cerró")]
    assert dicho.endswith("lleva el IVA de todo el año.") and niveles.aviso(dicho) != dicho
    # los tres pagos a cuenta son del año (art. 163 duotricies.Dos), y en la de enero se restan los tres: el de octubre se dice, aunque ya no haya nada que presentar
    from facturas.tesoreria import impuestos

    octubre, = [x for x in resumen.proximos(b, date(2027, 10, 1), date(2027, 10, 31))]
    assert (octubre["modelos"], octubre["cargos"]) == ([], [{"texto": "Pago a cuenta del IVA", "importe": 100}])
    assert [(x["fecha"], x["importe"]) for x in impuestos(b, date(2027, 10, 1), date(2027, 10, 31))[0]] == [("2027-10-20", 100)]
    assert "no hay nada que presentar" in textos(b, 3, 2027)[0]


def test_en_2027_no_se_pregunta_lo_que_facturo_a_quien_aun_no_tenia_negocio(b):
    """El 19 % depende de lo facturado en el último año declarado, que en abril es el de hace dos; si entonces no había negocio, es el 19 % (art. 101.11.a de la Ley del IRPF)."""
    def pregunta(dia):
        lleva(b, 2027, ingresos={"1": [COBRO | {"fecha": "2027-02-10"}]}, inicio=dia)
        assert preparar(b, 2027, 1)["modelos"][0][1].pct == 19
        return bool([x for x in textos(b, 1, 2027) if "porque falta la cifra de negocios" in x])
    assert [pregunta(d) for d in ("2026-10-05", "2027-01-10", "2025-11-03", "")] == [False, False, True, True]
