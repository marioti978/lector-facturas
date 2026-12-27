"""Dos personas con el mismo año delante (`a_la_vez`): cada una cambia solo lo que toca, en trimestres distintos no se estorban y, si tocan lo mismo, se dice y no se pierde nada.
Lo de las facturas y el banco está en `test_pantalla` y `test_banco`."""

import json
import random
from datetime import datetime, timedelta, timezone

import pytest

from facturas import a_la_vez as A
from facturas.cuentas import guardar, ver
from tests.test_pantalla import b, dos, meter  # noqa: F401 (moldes)
from tests.ventanas import ventanas

GASTO = {"fecha": "2026-01-31", "concepto": "G04", "nombre": "Nómina", "importe": "1.200,00", "nif": "", "retencion": ""}
VENTA = {"fecha": "2026-01-31", "numero": "1", "hasta": "", "nif": "", "nombre": "Caja", "base": "1.000,00", "tipo": "10", "cuota": "", "retencion": ""}
DATOS = {"epigrafe": "673.2", "beneficio_anterior": "20.000"}


@pytest.fixture
def año(b):  # noqa: F811
    """El bar con su año empezado: una venta y una nómina en cada trimestre."""
    for t in (1, 2, 3, 4):
        dia = {"fecha": f"2026-{3 * t - 2:02d}-28"}
        guardar(b, 2026, t, b.hoja(2026)["version"], {"ingresos": [VENTA | dia | {"numero": str(t)}], "otros": [GASTO | dia], "tratos": {}, "datos": DATOS})
    return b


def _lee(v):
    """Lo que tiene delante quien acaba de abrir ese trimestre."""
    return {k: json.loads(json.dumps(v[k])) for k in ("año", "t", "ingresos", "otros", "tratos", "datos", "marcas")} | {"modulos": v["modulos"], "participes": [], "caja": {}, "tardias": {}}


def test_en_trimestres_distintos_no_se_estorban_y_no_se_pierde_nada(año, dos):  # noqa: F811
    """Con una sola versión para todo el año, al segundo no se le guardaba nada aunque estuviera en otro trimestre, y al recargar perdía lo que había escrito."""
    pide, _, registro = dos
    eva, luis = _lee(pide["eva"]("GET", "/api/trimestre/2026/1")[1]), _lee(pide["luis"]("GET", "/api/trimestre/2026/4")[1])
    guarda = lambda quien, x: pide[quien]("POST", "/api/trimestre/guardar", x)  # noqa: E731
    luis["otros"].append(GASTO | {"fecha": "2026-12-05", "nombre": "Extra de Luis"})
    assert guarda("luis", luis | {"visto": {"otros": luis["marcas"]["otros"]}})[0] == 200
    año.cierres = {2026: {1: {"303": {"71": 1}, "130": {}, "facturas": []}}}  # y mientras tanto alguien marca el 1T como presentado
    eva["otros"].append(GASTO | {"nombre": "Extra de Eva"})
    eva["datos"]["epigrafe"], eva["tratos"]["B00000018"] = "673.1", {"concepto": "G02", "iva": "50", "gasto": "", "base": ""}
    codigo, r = guarda("eva", eva | {"visto": {"otros": eva["marcas"]["otros"], "datos": {"epigrafe": "673.2"}, "tratos": {"B00000018": ""}}})
    assert codigo == 200 and r["marcas"]["otros"] != eva["marcas"]["otros"] and r["marcas"]["ingresos"] == eva["marcas"]["ingresos"]
    # Luis, que sigue con su página de antes, cambia otro dato y otro proveedor
    luis["datos"]["beneficio_anterior"], luis["tratos"]["B00000026"] = "18.000", {"concepto": "G16", "iva": "", "gasto": "", "base": ""}
    assert guarda("luis", luis | {"visto": {"datos": {"beneficio_anterior": "20.000"}, "tratos": {"B00000026": ""}}})[0] == 200
    h = año.hoja(2026)
    assert [[x["nombre"] for x in h["otros"][t]] for t in "1234"] == [["Nómina", "Extra de Eva"], ["Nómina"], ["Nómina"], ["Nómina", "Extra de Luis"]]
    assert [[x["numero"] for x in h["ingresos"][t]] for t in "1234"] == [["1"], ["2"], ["3"], ["4"]]
    assert (h["datos"]["epigrafe"], h["datos"]["beneficio_anterior"]) == ("673.1", "18.000") and {k: x["concepto"] for k, x in h["tratos"].items()} == {"B00000018": "G02", "B00000026": "G16"}
    assert año.cierres[2026][1]["303"] == {"71": 1}
    assert [(x["quien"], x["accion"], x["detalle"]) for x in registro()] == [("persona:luis", "escribir", {"año": 2026, "t": 4}), ("persona:eva", "escribir", {"año": 2026, "t": 1})]  # una por sesión


def test_si_tocan_lo_mismo_se_dice_y_no_se_guarda_nada(año, dos):  # noqa: F811
    pide, _, _ = dos
    una, otra = (_lee(pide[q]("GET", "/api/trimestre/2026/1")[1]) for q in ("eva", "luis"))
    guarda = lambda quien, x: pide[quien]("POST", "/api/trimestre/guardar", x)  # noqa: E731
    otra["otros"][0]["importe"], otra["datos"]["epigrafe"] = "1.300,00", "673.1"
    assert guarda("luis", otra | {"visto": {"otros": otra["marcas"]["otros"], "datos": {"epigrafe": "673.2"}}})[0] == 200
    quedo = año.hoja(2026)
    una["otros"].append(GASTO | {"nombre": "Extra de Eva"})
    una["datos"]["epigrafe"], una["ingresos"][0]["base"] = "674", "2.000,00"
    visto = {"otros": una["marcas"]["otros"], "datos": {"epigrafe": "673.2"}, "ingresos": una["marcas"]["ingresos"]}
    codigo, r = guarda("eva", una | {"visto": visto})
    assert codigo == 409 and r["choca"] == [["otros", ""], ["datos", "epigrafe"]] and r["otra"] and año.hoja(2026) == quedo
    assert r["error"].startswith("Luis cambió hoy a la") and "«Gastos sin factura» de este trimestre y «Datos del año»" in r["error"] and r["error"].endswith("Lo tuyo no se ha guardado.")
    assert r["ahora"]["otros"][0]["importe"] == "1.300,00" and r["ahora"]["marcas"]["otros"] != una["marcas"]["otros"]
    # lo que no choca, sí; que las dos pongan lo mismo no estorba; y con lo de ahora delante, también
    assert guarda("eva", una | {"visto": {"ingresos": visto["ingresos"]}})[0] == 200 and año.hoja(2026)["otros"] == quedo["otros"]
    una["datos"]["epigrafe"] = "673.1"
    assert guarda("eva", una | {"visto": {"datos": {"epigrafe": "673.2"}}})[0] == 200
    una["datos"]["epigrafe"] = "674"
    assert guarda("eva", una | {"visto": {"datos": {"epigrafe": "673.1"}}})[0] == 200 and año.hoja(2026)["datos"]["epigrafe"] == "674"
    # la misma persona en dos ventanas; y sin despacho, que no se sabe quién
    otra["datos"]["epigrafe"] = "675"
    assert guarda("eva", otra | {"visto": {"datos": {"epigrafe": "673.2"}}})[1]["error"].startswith("Cambiaste tú, en otra ventana, hoy a la")
    año.guardar_hoja(2026, {k: v for k, v in año.hoja(2026).items() if k != "tocado"})
    codigo, r = guarda("eva", otra | {"visto": {"datos": {"epigrafe": "673.2"}}})
    assert r["error"].startswith("Se cambió en otra ventana lo mismo que estabas escribiendo: «Datos del año».") and not r["otra"]
    # y quien no dice lo que ha tocado (una orden, otra versión de la página), como siempre
    assert guarda("eva", {k: v for k, v in una.items() if k != "marcas"} | {"version": 0})[1] == {"error": "viejo"}
    for malo in ([], "x", {"datos": ["epigrafe"]}, {"tratos": "x"}):
        assert guarda("eva", una | {"visto": malo})[0] in (200, 400) and guarda("eva", una | {"visto": malo})[0] != 500


def test_a_los_datos_del_año_no_se_les_quita_lo_que_la_pantalla_no_enseña(año):
    """La pantalla mandaba la hoja entera, y con ella se borraba lo que no conoce; y la renta no se podía guardar si alguien escribía en un trimestre."""
    from facturas.cuentas import Viejo, guardar_renta, ver_anual

    h = año.hoja(2026)
    año.guardar_hoja(2026, h | {"datos": h["datos"] | {"de_otra_version": "x"}, "memoria_final": {"Notas": "algo"}, "renta": {"comunidad": "galicia"}})
    v = _lee(ver(año, 2026, 2))
    renta = ver_anual(año, 2026)["renta_version"]
    v["datos"]["epigrafe"] = "674"
    guardar(año, 2026, 2, None, v | {"visto": {"datos": {"epigrafe": "673.2"}}})
    h = año.hoja(2026)
    assert (h["datos"]["epigrafe"], h["datos"]["de_otra_version"], h["memoria_final"], h["renta"]) == ("674", "x", {"Notas": "algo"}, {"comunidad": "galicia"})
    guardar_renta(año, 2026, renta, {"comunidad": "madrid"})
    with pytest.raises(Viejo):
        guardar_renta(año, 2026, renta, {"comunidad": "aragon"})
    assert año.hoja(2026)["renta"] == {"comunidad": "madrid"} and año.hoja(2026)["datos"]["epigrafe"] == "674"


def test_queda_guardado_lo_mismo_se_diga_o_no_lo_que_se_ha_tocado(b, tmp_path):  # noqa: F811
    """En la hoja de un negocio recién empezado solo quedaban los datos que se habían tocado, sin los demás en blanco, y quien venía detrás fallaba al buscarlos."""
    from facturas.bandeja import Bandeja

    otra, nuevo = Bandeja(tmp_path / "otra"), {"ingresos": [VENTA], "otros": [], "tratos": {"B00000018": {"concepto": "G01"}}, "datos": {"epigrafe": "673.2"}}
    guardar(b, 2026, 1, 0, nuevo)
    guardar(otra, 2026, 1, None, nuevo | {"visto": {"ingresos": "", "tratos": {"B00000018": ""}, "datos": {"epigrafe": ""}}})
    assert otra.hoja(2026) == b.hoja(2026) and otra.hoja(2026)["datos"]["inicio"] == ""


def test_lo_que_esta_dicho_en_la_hoja_de_otro_año_no_choca():
    """De una factura que llegó tarde, lo dicho puede estar en la hoja de su año, y la pantalla del siguiente también lo enseña: cambiarlo ahí avisaba de alguien que no había."""
    nuevo = {"ingresos": [], "otros": [], "participes": [], "tratos": {}, "datos": {}, "modulos": {}, "caja": {}, "tardias": {"f1": "no", "f2": ""}}
    hoja = {"ingresos": {}, "otros": {}, "tratos": {}, "datos": {}}
    assert A.juntar(hoja, 1, nuevo, {"tardias": {"f1": "si"}})["tardias"] == {"f1": "no"}
    with pytest.raises(A.Choca) as e:  # en esta hoja sí hay algo, y no es lo que se veía
        A.juntar(hoja | {"tardias": {"f1": "nada"}, "tocado": {"tardias": ["eva", "2027-01-12T10:00:00+01:00"]}}, 1, nuevo, {"tardias": {"f1": "si"}})
    assert e.value.partes == [("tardias", "f1")] and e.value.quien == "eva"


def test_al_azar_ninguna_pierde_lo_suyo(año):
    """Tres personas que guardan sin mirar lo de las demás, cada una con la página como estaba cuando la abrió: lo que solo toca una queda, y lo que tocan dos se avisa."""
    azar = random.Random(20270112)
    campos, nifs = ["epigrafe", "pendiente", "beneficio_anterior", "vivienda", "capital"], [f"B0000{n:04d}" for n in range(6)]
    for _ in range(20):
        abiertas = [_lee(ver(año, 2026, azar.randint(1, 4))) for _ in range(3)]
        tocado = {}  # lo que ha quedado guardado de cada cosa desde que se abrieron
        for n, x in enumerate(abiertas):
            visto, mio = {}, {}
            for k in azar.sample(["ingresos", "otros", "datos", "tratos"], azar.randint(1, 3)):
                if k in ("ingresos", "otros"):
                    visto[k] = x["marcas"][k]
                    x[k] = [*x[k][-3:], (VENTA if k == "ingresos" else GASTO) | {"fecha": f"2026-{3 * x['t'] - 1:02d}-15", "nombre": f"{n} {azar.random()}"}]
                    mio[k, x["t"]] = x[k]
                else:
                    c = azar.choice(campos if k == "datos" else nifs)
                    visto[k] = {c: x[k].get(c, "")}
                    x[k][c] = str(azar.randint(1, 99)) if k == "datos" else {"concepto": "G02", "iva": str(azar.randint(1, 99)), "gasto": "", "base": ""}
                    mio[k, c] = x[k][c]
            pisa = {c for c in mio if c in tocado and A.limpio(tocado[c]) != A.limpio(mio[c])}
            try:
                guardar(año, 2026, x["t"], None, x | {"visto": visto})
                assert not pisa, pisa
                tocado |= mio
            except A.Choca as e:
                assert {(k, c or x["t"]) for k, c in e.partes} == pisa
        h = año.hoja(2026)
        for (k, c), v in tocado.items():
            assert A.limpio(h[k].get(str(c)) or []) == A.limpio(v), (k, c)


def test_cuando_se_dice(monkeypatch):
    ahora = datetime(2027, 1, 12, 13, 0).astimezone()
    dice = lambda m: A.cuando(m.isoformat(timespec="seconds"), ahora.replace(tzinfo=None))  # noqa: E731
    assert dice(ahora - timedelta(hours=2)) == "hoy a las 11:00" and dice(ahora.replace(hour=1, minute=5)) == "hoy a la 1:05"
    assert dice(ahora - timedelta(days=1)) == "ayer a las 13:00" and dice(ahora - timedelta(days=7)) == "el 05/01/2027 a las 13:00"
    de_la_base = (ahora - timedelta(hours=1)).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")  # la base guarda la hora de Greenwich
    assert A.cuando(de_la_base, ahora.replace(tzinfo=None)) == "hoy a las 12:00" and A.cuando("") == A.cuando(None) == A.cuando("ayer") == ""


def test_en_la_pantalla_se_traen_las_dos_y_nada_se_pierde(año, dos, tmp_path_factory):  # noqa: F811
    _, donde, _ = dos
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const abre = (quien, t) => ventana(`${donde[quien]}/trimestre#2026/${t}`), sale = {};
      const parte = async (v, n) => { v.eval(`verParte('${n}')`); await v.quieta(); };
      const linea = async (v, nombre, importe, dia) => { await v.pulsa(v.boton('Añadir línea', v.$('otros'))); const tr = v.todos('#otros tbody tr').at(-1), pon = (k, x) => v.pon(tr.querySelector(`[data-k="${k}"]`), x, { quieta: false });
        await pon('fecha', dia); await pon('concepto', 'G04'); await pon('nombre', nombre); await pon('importe', importe); await v.quieta(); };
      const lineas = v => v.todos('#otros tbody tr').map(tr => tr.querySelector('[data-k="nombre"]').value + ' ' + tr.querySelector('[data-k="importe"]').value).filter(x => x.trim());
      const guardadas = v => v.pedido.filter(x => x[0].endsWith('guardar')).map(x => Object.keys(x[1].visto));
      const eva = await abre('eva', 1), luis = await abre('luis', 4);
      await linea(luis, 'Extra de Luis', '100', '2026-12-05');
      await linea(eva, 'Extra de Eva', '50', '2026-01-05');
      sale.distintos = [eva.dice('choque'), luis.dice('choque'), [...eva.avisos], [...luis.avisos], guardadas(eva)];
      await eva.pulsa(eva.boton('4.º trimestre'));
      sale.cuatro = lineas(eva);
      // las dos en el mismo trimestre. Eva quita una línea, cambia otra y pone una suya; Luis, entretanto, ha puesto la suya
      await linea(luis, 'Otra de Luis', '11', '2026-12-06');
      await eva.pulsa(eva.todos('#otros tbody tr')[0].querySelector('button'));
      await linea(eva, 'Otra de Eva', '22', '2026-12-07');
      await eva.pon(eva.$('datos').querySelector('[name="beneficio_anterior"]'), '18.000');
      sale.choque = eva.dice('choque');
      sale.lo_demas = eva.eval('tenia.datos.beneficio_anterior');  // lo que no choca se ha guardado
      await eva.pulsa(eva.boton('1.er') || eva.boton('1.º trimestre'));  // sin elegir no se va, que lo perdería
      sale.sigue = [eva.mundo.location.hash, eva.avisos.at(-1)];
      await eva.pulsa(eva.boton('Traer lo suyo y añadir lo mío'));
      sale.juntas = [lineas(eva), eva.dice('choque')];
      // Luis no ha tocado nada desde entonces: lo de Eva le llega al guardar otra cosa, sin preguntarle
      await luis.pon(luis.$('ingresos').querySelector('[data-k="base"]'), '1.500,00');
      sale.luis = [lineas(luis), luis.dice('choque')];
      // un dato del año, los dos
      const dato = v => v.$('datos').querySelector('[name="epigrafe"]');
      await luis.pon(dato(luis), '674');
      await eva.pon(dato(eva), '675');
      sale.dato = eva.dice('choque');
      await eva.pulsa(eva.boton('Quedarme con lo suyo'));
      sale.suyo = [dato(eva).value, eva.dice('choque')];
      await luis.pon(dato(luis), '676');
      await eva.pon(dato(eva), '677');
      await eva.pulsa(eva.boton('Dejar lo mío'));
      sale.mio = [dato(eva).value, eva.dice('choque')];
      sale.presentado = await eva.pulsa(eva.$('presentado'));
      return sale;""", donde=donde)
    assert r["distintos"] == ["", "", [], [], [["otros"]]] and r["cuatro"] == ["Nómina 1.200,00", "Extra de Luis 100,00"]
    assert r["choque"].startswith("Luis cambió hoy a la") and "ha puesto «06/12/2026, Otra de Luis, 11,00»." in r["choque"] and "ha quitado" not in r["choque"]
    assert r["lo_demas"] == "18.000" and r["sigue"] == ["#2026/4", "Antes, elige qué se hace con lo que también ha cambiado otra persona."]
    assert r["juntas"] == [["Extra de Luis 100,00", "Otra de Luis 11,00", "Otra de Eva 22,00"], ""] == r["luis"]
    assert "Epígrafe del IAE: 674; aquí, 675" in r["dato"] and r["suyo"] == ["674", ""] and r["mio"] == ["677", ""]
    h = año.hoja(2026)
    assert [x["nombre"] for x in h["otros"]["4"]] == ["Extra de Luis", "Otra de Luis", "Otra de Eva"] and [x["nombre"] for x in h["otros"]["1"]] == ["Nómina", "Extra de Eva"]
    assert h["datos"]["epigrafe"] == "677" and h["datos"]["beneficio_anterior"] == "18.000" and h["ingresos"]["4"][0]["base"] == "1.500,00"


@pytest.fixture
def sola(año):
    """La dirección de esa carpeta abierta por quien lleva solo lo suyo: sin despacho y sin personas."""
    import threading

    from facturas.pantalla import servidor

    s = servidor(año, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


def test_una_sola_persona_escribiendo_deprisa_no_choca_consigo_misma(año, sola, tmp_path_factory):
    """Se guarda solo mientras se escribe, y lo que se teclea mientras se guarda va en la siguiente."""
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const v = await ventana(direccion + '/trimestre#2026/2'), n = v.$('ingresos').querySelector('[data-k="base"]'), dato = v.$('datos').querySelector('[name="pendiente"]');
      for (let i = 1; i <= 12; i++) {
        await v.pon(n, String(1000 + i), { quieta: false });
        await v.pon(dato, String(100 + i), { quieta: false });
        await new Promise(x => setTimeout(x, i % 4 * 12));
      }
      await v.quieta();
      const veces = v.pedido.length;
      v.eval('cambio()');  // nada distinto: no se manda nada
      await v.quieta();
      return [v.dice('choque'), v.avisos, veces > 1, v.pedido.length - veces, v.document.querySelector('.quien-soy')];""", direccion=sola)
    assert r == ["", [], True, 0, None]
    assert año.hoja(2026)["ingresos"]["2"][0]["base"] in ("1012", "1.012,00") and año.hoja(2026)["datos"]["pendiente"] in ("112", "112,00")


def test_quien_solo_consulta_puede_moverse_y_no_escribir(año, dos, tmp_path_factory):  # noqa: F811
    """Lo que escribía quien solo consulta no se guardaba, se quedaba a la vista como si sí y ya no podía cambiar de trimestre."""
    _, donde, registro = dos
    registro.despacho.cambiar_usuario("luis", rol="consulta")
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const v = await ventana(donde.luis + '/trimestre#2026/1'), sale = {};
      v.eval('soloMirar()');  // lo hace la página cada vez que se pinta algo (`MutationObserver`, que aquí no hay)
      const n = v.$('ingresos').querySelector('[data-k="base"]'), s = v.$('datos').querySelector('[name="forma"]');
      sale.arriba = v.dice(v.uno('.quien-soy'));
      sale.lectura = [n.readOnly, s.disabled, v.$('año').disabled, await v.pon(n, '9.999,00')];
      await v.pulsa(v.boton('3.º trimestre'));
      const pega = async x => { await x.document.suceso(x.$('otros').querySelector('[data-k="nombre"]'), 'paste', { clipboardData: { getData: () => '31/03/2026\\tAlquiler\\t900\\n30/04/2026\\tAlquiler\\t900' } }); await x.quieta(); };
      const antes = v.todos('#otros tbody tr').length;
      await pega(v);  // ni pegando de Excel, que en una casilla de solo lectura también se puede
      sale.va = [v.mundo.location.hash, v.avisos, v.pedido.length, v.todos('#otros tbody tr').length - antes];
      const e = await ventana(donde.eva + '/trimestre#2026/1');
      sale.eva = [e.dice(e.uno('.quien-soy')), await e.pon(e.$('ingresos').querySelector('[data-k="base"]'), '1.100,00')];
      await pega(e);
      sale.pega = e.avisos.at(-1);
      return sale;""", donde=donde)
    assert r["arriba"] == "Luis, solo consulta" and r["lectura"] == [True, True, False, False] and r["va"] == ["#2026/3", [], 0, 0]
    assert r["pega"].startswith("2 líneas pegadas.")
    assert r["eva"] == ["Eva, titular", True] and año.hoja(2026)["ingresos"]["1"][0]["base"] == "1.100,00"


def test_a_quien_se_le_quita_el_permiso_con_la_pagina_abierta(año, dos, tmp_path_factory):  # noqa: F811
    """Con el papel cambiado a mitad: se dice, puede irse a otro trimestre y las casillas dejan de escribirse; y si ya no lleva el cliente, la página lo lleva a la puerta."""
    _, donde, registro = dos
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const v = await ventana(donde.luis + '/trimestre#2026/1'), base = () => v.$('ingresos').querySelector('[data-k="base"]'), sale = {}, fs = require('fs'), espera = async f => { while (!fs.existsSync(f)) await new Promise(x => setTimeout(x, 10)); };
      fs.writeFileSync(listo + '1', ''); await espera(listo + '2');  // le ponen «solo consulta»
      await v.pon(base(), '9.999,00');
      sale.dice = v.avisos.at(-1);
      sale.lectura = base().readOnly;
      await v.pulsa(v.boton('2.º trimestre'));
      sale.va = v.mundo.location.hash;
      fs.writeFileSync(listo + '3', ''); await espera(listo + '4');  // le quitan el cliente
      await v.pulsa(v.boton('3.º trimestre'));
      return { ...sale, fuera: v.dice('ya-no'), enlace: v.uno('#ya-no a')?.href };""", donde=donde, listo=str(_mientras(tmp_path_factory, registro.despacho)))
    assert r["dice"] == "Tu usuario solo puede consultar: no se guarda nada." and r["lectura"] and r["va"] == "#2026/2"
    assert "«Luis» ya no puede abrir esta carpeta" in r["fuera"] and año.hoja(2026)["ingresos"]["1"][0]["base"] == "1.000,00"


def _mientras(tmp_path_factory, d):
    """Le cambia el papel a Luis, y luego le quita el cliente, cuando la página lo pide (con un fichero)."""
    import threading
    import time

    señal = tmp_path_factory.mktemp("s") / "listo"

    def hacer():
        for n, cambia in ((1, {"rol": "consulta"}), (3, {"clientes": []})):
            for _ in range(3000):
                if señal.with_name(f"listo{n}").exists():
                    break
                time.sleep(0.01)
            d.cambiar_usuario("luis", **cambia)
            señal.with_name(f"listo{n + 1}").touch()
    threading.Thread(target=hacer, daemon=True).start()
    return señal


def test_en_el_año_se_elige_con_que_quedarse(año, dos, tmp_path_factory):  # noqa: F811
    """La renta no se podía guardar si alguien escribía en un trimestre de ese año, y de lo que chocaba solo quedaba un aviso de unos segundos: lo escrito se perdía al recargar."""
    _, donde, registro = dos
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const eva = await ventana(donde.eva + '/anual#2026'), luis = await ventana(donde.luis + '/anual#2026'), t = await ventana(donde.luis + '/trimestre#2026/2'), sale = {};
      const casilla = (v, donde, n) => v.$(donde).querySelector(`[name="${n}"]`), hay = v => v.dice(v.uno('.choque') || 'nada');
      await t.pon(t.$('ingresos').querySelector('[data-k="base"]'), '3.000,00');
      await eva.pon(casilla(eva, 'renta_datos', 'trabajo'), '1.000,00');  // alguien ha escrito en un trimestre: no estorba
      sale.sin = hay(eva);
      await luis.pon(casilla(luis, 'renta_datos', 'trabajo'), '2.000,00');
      sale.renta = hay(luis);
      await luis.pulsa(luis.boton('Guardar lo de aquí, en vez de aquello'));
      sale.guardada = [hay(luis), casilla(luis, 'renta_datos', 'trabajo').value];
      await eva.pon(casilla(eva, 'declarante', 'telefono'), '600000001');
      await luis.pon(casilla(luis, 'declarante', 'telefono'), '600000002');
      sale.tel = hay(luis);
      await luis.pon(casilla(luis, 'declarante', 'contacto'), 'Luis');  // lo que se escribe mientras se elige no se pierde
      await luis.pulsa(luis.boton('Quedarme con aquello'));
      sale.suyo = [hay(luis), casilla(luis, 'declarante', 'telefono').value, casilla(luis, 'declarante', 'contacto').value];
      return sale;""", donde=donde)
    assert r["sin"] == "" and r["renta"].startswith("Eva cambió hoy a la") and "lo mismo que estabas escribiendo: los datos de la renta. Lo tuyo no se ha guardado." in r["renta"]
    assert "Ahora pone «1.000,00» en «Rendimiento neto del trabajo, ya reducido»." in r["renta"] and r["guardada"] == ["", "2.000,00"]
    assert r["tel"].startswith("Eva cambió hoy a la") and "lo mismo que estabas escribiendo: «Quién declara»." in r["tel"] and "Ahora pone «600000001» en «Teléfono»." in r["tel"] and r["suyo"] == ["", "600000001", "Luis"]
    assert año.hoja(2026)["renta"]["trabajo"] == "2.000,00" and [año.terceros["declarante"][k] for k in ("telefono", "contacto")] == ["600000001", "Luis"] and año.hoja(2026)["ingresos"]["2"][0]["base"] == "3.000,00"
    assert {json.dumps(x["detalle"], ensure_ascii=False) for x in registro() if x["accion"] == "escribir"} == {'{"año": 2026, "t": 2}', '{"año": 2026, "que": "renta"}', '{"año": 2026, "que": "terceros"}'}


def test_en_el_año_cada_una_guarda_lo_que_toca(año, dos, tmp_path_factory):  # noqa: F811
    """Luis ponía el teléfono y Eva, en la misma página, la persona de contacto: a Eva no se le guardaba, y con «Guardar lo de aquí» se borraba el teléfono de Luis sin decirlo. Lo mismo
    con las provincias del 347, los datos de cada empleado y los de la renta."""
    from facturas.cuentas import guardar_terceros
    from test_limites import apunta

    _, donde, _ = dos
    for mes, nif in ((2, "00000023T"), (5, "00000001R")):
        apunta(año, 2026, "otros", mes, concepto="G04", nombre="Nómina", nif=nif, importe="900,00", retencion="50,00")
    for nif in ("B00000018", "B00000026"):
        apunta(año, 2026, "ingresos", 3, nif=nif, nombre=f"Cliente {nif}", base="4.000,00", tipo="21")
    guardar_terceros(año, 0, {"B00000018": "28"}, {"nombre": "Inventada Ruiz, Ana"})
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const eva = await ventana(donde.eva + '/anual#2026'), luis = await ventana(donde.luis + '/anual#2026'), sale = {};
      const casilla = (v, donde, n) => v.$(donde).querySelector(`[name="${n}"]`), hay = v => v.dice(v.uno('.choque') || 'nada'), provincia = (v, nif) => v.$('terceros').querySelector(`[data-nif="${nif}"]`);
      const ficha = (v, nif, k) => v.$('datos190').querySelector(`[data-nif="${nif}"]`).querySelector(`[data-k="${k}"]`), elige = async (v, s, valor) => { s.value = valor; s.onchange(); await v.quieta(); };
      await luis.pon(casilla(luis, 'declarante', 'telefono'), '600000001');
      await elige(luis, provincia(luis, 'B00000018'), '08');
      await luis.pon(ficha(luis, '00000023T', 'nace'), '1990');
      await luis.pon(casilla(luis, 'renta_datos', 'trabajo'), '1.000,00');
      await eva.pon(casilla(eva, 'declarante', 'contacto'), 'Ana');
      await elige(eva, provincia(eva, 'B00000026'), '46');
      await eva.pon(ficha(eva, '00000023T', 'provincia'), '30');  // otro dato del mismo empleado
      await eva.pon(ficha(eva, '00000001R', 'nace'), '1985');
      await eva.pon(casilla(eva, 'renta_datos', 'comunidad'), 'galicia');
      sale.sin = [hay(eva), hay(luis)];
      // y ve lo que ha puesto Luis en lo que ella no ha tocado
      sale.ve = [casilla(eva, 'declarante', 'telefono').value, provincia(eva, 'B00000018').value, ficha(eva, '00000023T', 'nace').value, casilla(eva, 'renta_datos', 'trabajo').value];
      // en la misma casilla, sí: se dice qué pone ahora, y al guardar lo de aquí no se lleva nada más
      await luis.pon(ficha(luis, '00000001R', 'nace'), '1977');
      sale.choca = hay(luis);
      await luis.pulsa(luis.boton('Guardar lo de aquí, en vez de aquello'));
      sale.despues = [hay(luis), casilla(luis, 'declarante', 'contacto').value];
      return sale;""", donde=donde)
    assert r["sin"] == ["", ""] and r["ve"] == ["600000001", "08", "1990", "1.000,00"]
    assert "lo mismo que estabas escribiendo: las fichas del 190 y el 180." in r["choca"] and "Ahora pone «1985» en «Año de nacimiento», de Nómina." in r["choca"] and r["despues"] == ["", "Ana"]
    t = año.terceros
    assert {k: x[0] for k, x in t["tocado"].items()} == {"declarante": "eva", "provincias": "eva", "perceptores": "luis"}  # el último que ha cambiado cada parte
    assert t["declarante"] == {"nombre": "Inventada Ruiz, Ana", "telefono": "600000001", "contacto": "Ana", **dict.fromkeys(("correo", "representante", "nif_representante", "cnae"), "")}
    assert t["provincias"] == {"B00000018": "08", "B00000026": "46"} and {n: x["2026"] for n, x in t["perceptores"].items()} == {
        "00000023T": {"nace": "1990", "provincia": "30"}, "00000001R": {"nace": "1977"}}
    assert año.hoja(2026)["renta"] == {"trabajo": "1.000,00", "comunidad": "galicia"}


EN_EL_AÑO = """
      const casilla = (v, donde, n) => v.$(donde).querySelector(`[name="${n}"]`), hay = v => v.dice(v.uno('.choque') || 'nada');
      const nombre = tr => tr.querySelector('[data-k="nombre"]'), bienes = v => v.todos('#bienes tbody tr').map(tr => nombre(tr).value).filter(Boolean);
      const bien = async (v, como, pon = {}) => { if (nombre(v.todos('#bienes tbody tr').at(-1)).value) await v.pulsa(v.boton('Añadir un bien')); await v.pon(nombre(v.todos('#bienes tbody tr').at(-1)), como, pon); };
      const ficha = (v, k) => v.uno('#datos190 .perceptor').querySelector(`[data-k="${k}"]`);
"""


@pytest.fixture
def con_nomina(año):
    """El mismo año, con el NIF de quien cobra la nómina: sale su ficha del 190."""
    h = año.hoja(2026)
    guardar(año, 2026, 1, h["version"], {"ingresos": h["ingresos"]["1"], "otros": [GASTO | {"nif": "00000001R", "nombre": "Empleada Inventada", "retencion": "100,00"}], "tratos": {}, "datos": DATOS})
    return año


def test_en_el_año_lo_que_otro_cambia_en_otra_parte_se_ve_y_no_se_pisa(con_nomina, dos, tmp_path_factory):  # noqa: F811
    """Al guardar una parte llegan las demás como están ahora, y se daban por vistas: lo de la otra persona no salía en la página y lo viejo de aquí se guardaba después encima de lo suyo.
    Con el cursor en una casilla no se cambia lo que hay delante, así que se pregunta al guardarla."""
    _, donde, _ = dos
    r = ventanas(tmp_path_factory.mktemp("v"), EN_EL_AÑO + """
      const eva = await ventana(donde.eva + '/anual#2026'), luis = await ventana(donde.luis + '/anual#2026'), sale = {};
      await luis.pon(casilla(luis, 'renta_datos', 'trabajo'), '2.000,00');
      await bien(luis, 'Horno');
      await eva.pon(casilla(eva, 'declarante', 'telefono'), '600000001');  // guarda otra cosa, y con ella le llega lo de Luis
      sale.llega = [casilla(eva, 'renta_datos', 'trabajo').value, bienes(eva)];
      await eva.pon(casilla(eva, 'renta_datos', 'hijos'), '2015');
      await bien(eva, 'Nevera');
      await luis.pon(casilla(luis, 'renta_datos', 'nacimiento'), '1980');
      sale.los_dos = [hay(luis), casilla(luis, 'renta_datos', 'hijos').value, bienes(luis)];
      // Eva está en una casilla que Luis cambia, y mientras se le guarda otra
      const con_el_cursor = async (c, valor, otra, x) => {
        await eva.pon(otra, x, { quieta: false });
        c.focus();
        await eva.quieta();
        const veia = c.value;
        await eva.pon(c, valor);
        return [veia, hay(eva)];
      };
      const tel = v => casilla(v, 'declarante', 'telefono'), trabajo = v => casilla(v, 'renta_datos', 'trabajo');
      await luis.pon(tel(luis), '600000002');
      sale.tel = await con_el_cursor(tel(eva), '600000003', casilla(eva, 'renta_datos', 'donativos'), '10');
      await eva.pulsa(eva.boton('Quedarme con aquello'));
      sale.tel.push(tel(eva).value, hay(eva));
      await luis.pon(trabajo(luis), '2.200,00');
      sale.trabajo = await con_el_cursor(trabajo(eva), '3.000,00', casilla(eva, 'declarante', 'contacto'), 'Eva');
      await eva.pulsa(eva.boton('Guardar lo de aquí, en vez de aquello'));
      sale.trabajo.push(trabajo(eva).value, hay(eva));
      await luis.pon(ficha(luis, 'provincia'), '08');
      sale.ficha = await con_el_cursor(ficha(eva, 'provincia'), '28', casilla(eva, 'renta_datos', 'donativos'), '20');
      await eva.pulsa(eva.boton('Quedarme con aquello'));
      sale.ficha.push(ficha(eva, 'provincia').value);
      await bien(luis, 'Cafetera');
      sale.bien = await con_el_cursor(nombre(eva.todos('#bienes tbody tr')[0]), 'Horno de leña', casilla(eva, 'renta_datos', 'donativos'), '30');
      await eva.pulsa(eva.boton('Quedarme con aquello'));
      sale.bien.push(bienes(eva));
      return sale;""", donde=donde)
    assert r["llega"] == ["2.000,00", ["Horno"]] and r["los_dos"] == ["", "2015", ["Horno", "Nevera"]]
    assert r["tel"][0] == "600000001" and "«Quién declara»" in r["tel"][1] and "Ahora pone «600000002» en «Teléfono»." in r["tel"][1] and r["tel"][2:] == ["600000002", ""]
    assert r["trabajo"][0] == "2.000,00" and "Ahora pone «2.200,00» en «" in r["trabajo"][1] and r["trabajo"][2:] == ["3.000,00", ""]
    assert "las fichas del 190 y el 180" in r["ficha"][1] and r["ficha"][2] == "08"
    assert r["bien"][0] == "Horno" and r["bien"][1].startswith("Esto se ha cambiado en otra ventana") and r["bien"][2] == ["Horno", "Nevera", "Cafetera"]
    renta, t = con_nomina.hoja(2026)["renta"], con_nomina.terceros
    assert renta == {"trabajo": "3.000,00", "hijos": "2015", "nacimiento": "1980", "donativos": "30"} and [x["nombre"] for x in con_nomina.bienes["lista"]] == ["Horno", "Nevera", "Cafetera"]
    assert (t["declarante"]["telefono"], t["declarante"]["contacto"]) == ("600000002", "Eva") and t["perceptores"]["00000001R"]["2026"] == {"provincia": "08"}


def test_en_el_año_lo_que_guarda_otro_mientras_se_contesta(con_nomina, dos, tmp_path_factory, monkeypatch):  # noqa: F811
    """Entre guardar lo de una y leerlo todo para contestarle cabía lo de otra: la página se quedaba con el número de lo segundo delante de lo primero, y los bienes con el de otros."""
    from facturas import cuentas, pantalla

    _, donde, _ = dos
    de_verdad, mete = pantalla.ver_anual, []

    def con_otro_en_medio(b, año):
        if b.persona == "eva" and mete:
            mete.pop()()
        return de_verdad(b, año)
    monkeypatch.setattr(pantalla, "ver_anual", con_otro_en_medio)
    v = con_nomina.bienes["version"]
    mete.append(lambda: None)  # al abrirla no pasa nada
    suyo = lambda: cuentas.guardar_bienes(con_nomina, v + 1, [{"nombre": "De Luis"}, *con_nomina.bienes["lista"]])  # noqa: E731
    mete.insert(0, suyo)
    r = ventanas(tmp_path_factory.mktemp("v"), EN_EL_AÑO + """
      const eva = await ventana(donde.eva + '/anual#2026');
      await bien(eva, 'De Eva');
      const luego = [bienes(eva), eva.eval('bienesDeOtro()')];
      await bien(eva, 'Otra de Eva');
      return [luego, hay(eva).slice(0, 38), bienes(eva)];""", donde=donde)
    assert r == [[["De Eva"], True], "Esto se ha cambiado en otra ventana de", ["De Eva", "Otra de Eva"]]
    assert [x["nombre"] for x in con_nomina.bienes["lista"]] == ["De Luis", "De Eva"]


DICE = "se ha cambiado en otra ventana después de abrir esta página, y no se ha hecho nada. Ya sale aquí como está ahora"


def test_lo_que_se_guarda_entero_no_pisa_lo_que_se_ha_cambiado_en_otra_ventana(año, sola, tmp_path_factory):
    """La página que se quedó abierta en la tienda: al cambiarle el mínimo a un artículo le volvía a poner el precio de ayer, y un presupuesto cambiado en casa se facturaba sin haberlo visto."""
    from facturas import fondos
    from facturas.almacen import Almacen
    from facturas.emitir import Emision
    from facturas.presupuestos import Presupuestos

    p, a = Presupuestos(año), Almacen(año)
    datos = {"tipo": "F1", "cliente": {"nombre": "Empresa Inventada SL", "nif": "B00000018", "direccion": "Calle Ficticia 2, 28001 Madrid"}, "lineas": [{"concepto": "Reforma", "precio": "1000", "tipo": 21}]}
    n, r = p.crear(datos), p.poner_recurrente("Cuota de Empresa", datos, "anual", "2026-01-01")
    a.poner({"codigo": "PAN", "nombre": "Pan", "precio": "1,00", "iva": "4", "minimo": "5"})
    f = fondos.apuntar(año, {"clase": "suplido", "fecha": "2026-12-01", "importe": "50", "nombre": "Empresa Inventada SL", "nif": "B00000018", "concepto": "Tasa", "tercero": "Ayuntamiento"})
    s = ventanas(tmp_path_factory.mktemp("v"), """
      const sale = {}, dos = async ruta => [await ventana(url + ruta), await ventana(url + ruta)], fila = (v, id, texto) => v.todos(`#${id} tr`).find(x => x.textContent.includes(texto));
      // el almacén: lo que no se había tocado pasa a ser lo de ahora, y lo escrito se queda para guardarlo otra vez
      let [casa, tienda] = await dos('/almacen');
      const art = (v, k) => v.$('articulo')[k], cambiar = v => v.pulsa(v.boton('Cambiar', fila(v, 'articulos', 'PAN')));
      await cambiar(casa); await casa.pon(art(casa, 'precio'), '1,20'); await casa.pulsa(casa.$('guardar-articulo'));
      await cambiar(tienda); await tienda.pon(art(tienda, 'minimo'), '8'); await tienda.pulsa(tienda.$('guardar-articulo'));
      sale.pan = [tienda.avisos.at(-1), art(tienda, 'precio').value, art(tienda, 'minimo').value, tienda.dice(fila(tienda, 'articulos', 'PAN')).includes('1,20')];
      await tienda.pulsa(tienda.$('guardar-articulo'));
      sale.pan_bien = tienda.avisos.at(-1);
      // un presupuesto: ni se cambia, ni se acepta, ni se factura sin ver cómo está
      [casa, tienda] = await dos('/emitir');
      const precio = v => v.uno('#lineas [data-k="precio"]'), suyo = (v, texto) => v.pulsa(v.boton(texto, fila(v, 'presupuestos', 'P20')));
      const que = async (v, precio_) => { await suyo(v, 'Cambiar'); await v.pon(precio(v), precio_); await v.pulsa(v.$('emitirla')); };
      await que(casa, '1.500,00');
      await suyo(tienda, 'Facturar 1.210,00');
      sale.facturar = [tienda.avisos.at(-1), Boolean(tienda.boton('Facturar 1.815,00'))];
      await que(casa, '1.600,00');
      await suyo(tienda, 'Aceptado');
      sale.aceptar = tienda.avisos.at(-1);
      await suyo(tienda, 'Cambiar');
      await que(casa, '1.700,00');
      await tienda.pon(tienda.uno('#lineas [data-k="concepto"]'), 'Reforma y pintura');
      await tienda.pulsa(tienda.$('emitirla'));
      sale.cambiar = [tienda.avisos.at(-1), tienda.dice('titulo'), Boolean(tienda.boton('Facturar 2.057,00'))];  // lo escrito sigue ahí
      await tienda.pon(precio(tienda), '1.750,00');
      await tienda.pulsa(tienda.$('emitirla'));
      sale.encima = tienda.avisos.at(-1);
      // la que se repite, y un suplido
      await casa.pulsa(casa.boton('Cambiar', fila(casa, 'recurrentes', 'Cuota'))); await casa.pon(precio(casa), '2.000,00'); await casa.pulsa(casa.$('emitirla'));
      await tienda.pulsa(tienda.boton('Emitir', fila(tienda, 'por_emitir', 'Cuota')));  // la primera de prueba pide otra pulsación
      await new Promise(x => setTimeout(x, 80));
      await tienda.pulsa(tienda.boton('Pulsa otra vez', fila(tienda, 'por_emitir', 'Cuota')));
      sale.repite = [tienda.avisos.at(-1), tienda.dice(fila(tienda, 'por_emitir', 'Cuota')).includes('2.420,00')];
      const fondo = (v, k) => v.$('fondo')[k], corregir = v => v.pulsa(v.boton('Corregir', fila(v, 'de_fondos', 'Tasa')));
      await corregir(tienda);
      await corregir(casa); await casa.pon(fondo(casa, 'importe'), '65'); await casa.pulsa(casa.$('fondo_si'));
      await tienda.pon(fondo(tienda, 'nif_tercero'), '00000003A'); await tienda.pulsa(tienda.$('fondo_si'));
      sale.fondo = [tienda.avisos.at(-1), fondo(tienda, 'importe').value, fondo(tienda, 'nif_tercero').value];
      await tienda.pulsa(tienda.$('fondo_si'));
      sale.fondo_bien = tienda.avisos.at(-1);
      return sale;""", url=sola)
    assert DICE in s["pan"][0] and s["pan"][1:] == ["1,20", "8", True] and s["pan_bien"] == "Guardado PAN."
    assert [(x["precio"], x["minimo"]) for x in a.articulos()] == [(1.2, 8.0)]
    assert DICE in s["facturar"][0] and s["facturar"][1] and DICE in s["aceptar"] and Emision(año).todas() == []
    assert "con «Cambiar» se ve entero" in s["cambiar"][0] and s["cambiar"][1:] == [f"Cambiar el presupuesto {n}", True] and s["encima"] == f"Guardado el presupuesto {n}."
    assert [(l["concepto"], l["precio"]) for l in p.todos()[0]["datos"]["lineas"]] == [("Reforma y pintura", "1.750,00")] and p.todos()[0]["estado"] == "pendiente"
    assert DICE in s["repite"][0] and s["repite"][1] and p.recurrentes()[0]["id"] == r and p.recurrentes()[0]["emitidas"] == {}
    assert DICE in s["fondo"][0] and s["fondo"][1:] == ["65,00", "00000003A"] and s["fondo_bien"] == "Guardado."
    assert [(x["id"], x["importe"], x["nif_tercero"]) for x in fondos.todo(año)] == [(f, 65.0, "00000003A")]


def test_en_lo_demas_solo_cambia_lo_que_se_toca(año, sola, tmp_path_factory):
    """El saldo de hoy, el nombre del negocio y un asiento de ajuste: se mandaba también lo que la página tenía de antes."""
    s = ventanas(tmp_path_factory.mktemp("v"), """
      const sale = {}, dos = async ruta => [await ventana(url + ruta), await ventana(url + ruta)];
      let [casa, tienda] = await dos('/tesoreria');
      await casa.pon(casa.$('escrito').saldo, '9.000');
      await tienda.pon(tienda.$('escrito').colchon, '1.500');
      sale.saldo = [tienda.$('escrito').saldo.value, tienda.$('escrito').colchon.value];
      [casa, tienda] = await dos('/resumen');
      const quien = v => v.$('quien-es'), guarda = v => v.document.suceso(quien(v), 'submit').then(() => v.quieta());
      await casa.pon(quien(casa).nif, '00000003A', { quieta: false }); await guarda(casa);
      await tienda.pon(quien(tienda).nombre, 'Bar Mejor', { quieta: false }); await guarda(tienda);
      sale.negocio = quien(tienda).nif.value;
      [casa, tienda] = await dos('/contabilidad#2026');
      const linea = (v, n, k) => v.todos('#ajuste-lineas tbody tr')[n].querySelector(`[data-k="${k}"]`), concepto = v => v.$('ajuste-concepto'), lista = v => v.todos('#ajustes li').map(v.dice).join(' | ');
      const asiento = async (v, como, importe) => {
        await v.pon(concepto(v), como, { quieta: false });
        for (const [n, k, x] of [[0, 'cuenta', '629'], [0, 'debe', importe], [1, 'cuenta', '410'], [1, 'haber', importe]]) await v.pon(linea(v, n, k), x, { quieta: false });
        await v.pulsa(v.$('ajuste-guardar'));
      };
      for (const v of [casa, tienda]) v.$('ajuste-caja').open = true;
      await asiento(casa, 'El de casa', '100');
      await asiento(tienda, 'El de la tienda', '40');  // uno más: no se estorban
      sale.dos = lista(tienda);
      casa.eval("cargar(2026)"); await casa.quieta();
      const cambiar = (v, n) => v.pulsa(v.todos('#ajustes > li')[n].querySelector('button'));
      casa.$('ajuste-caja').open = true;
      await cambiar(casa, 0); await cambiar(tienda, 0);
      await asiento(casa, 'El de casa, bueno', '120');
      await v_(tienda);
      return sale;
      async function v_(v) {
        await v.pon(concepto(v), 'Otro nombre', { quieta: false });
        await v.pulsa(v.$('ajuste-guardar'));
        sale.choca = [v.dice('ajuste-mal'), lista(v), concepto(v).value];
        await v.pulsa(v.$('ajuste-guardar'));  // ya se ha visto: se guarda encima
        sale.encima = lista(v);
      }""", url=sola)
    assert [x.removesuffix(",00") for x in s["saldo"]] == ["9.000", "1.500"] and (año.tesoreria["saldo"], año.tesoreria["colchon"]) == ("9.000", "1.500") and año.tesoreria["fecha"]
    assert s["negocio"] == "00000003A" and año.negocio == {"nombre": "Bar Mejor", "nif": "00000003A"}
    assert "El de casa" in s["dos"] and "El de la tienda" in s["dos"]
    assert s["choca"][0].startswith("Ese asiento se ha cambiado en otra ventana") and "El de casa, bueno" in s["choca"][1] and "120,00" in s["choca"][1] and s["choca"][2] == "Otro nombre"
    assert "Otro nombre" in s["encima"] and "El de la tienda" in s["encima"] and len(año.hoja(2026)["ajustes"]) == 2


def test_lo_que_se_escribe_mientras_se_guarda_un_apartado_no_se_pierde(año, sola, tmp_path_factory):
    """Al contestar el programa se pintaba el apartado como se había guardado, encima de lo que se había seguido escribiendo; y tras un choque se guardaba lo que había al empezar."""
    s = ventanas(tmp_path_factory.mktemp("v"), """
      const v = await ventana(url + '/contabilidad#2026'), otra = await ventana(url + '/contabilidad#2026'), sale = {};
      const linea = (w, n, k) => w.todos('#apertura tbody tr')[n].querySelector(`[data-k="${k}"]`), pon = (w, n, k, x) => w.pon(linea(w, n, k), x, { quieta: false }), debe = w => w.todos('#apertura [data-k="debe"]').map(i => i.value).filter(Boolean);
      const escribe = async (w, n) => { for (const [i, k, x] of [[0, 'cuenta', '572'], [0, 'debe', n], [1, 'cuenta', '102'], [1, 'haber', n]]) await pon(w, i, k, x); };
      for (const w of [v, otra]) w.$('apertura-caja').open = true;
      await escribe(v, '1.000,00');
      let guarda = v.pulsa(v.$('apertura-guardar'), { quieta: false });
      await pon(v, 0, 'debe', '1.500,00'); await pon(v, 1, 'haber', '1.500,00');  // sin esperar a que conteste
      await guarda; await v.quieta();
      sale.sigue = [debe(v), v.eval('sucio.has("apertura")')];
      await v.pulsa(v.$('apertura-guardar'));
      sale.bien = [v.dice('apertura-mal'), v.eval('sucio.has("apertura")'), v.avisos.at(-1)];
      await escribe(otra, '2.000,00');
      await otra.pulsa(otra.$('apertura-guardar'));
      sale.choca = otra.dice('apertura-mal');
      await pon(otra, 0, 'debe', '2.500,00'); await pon(otra, 1, 'haber', '2.500,00');
      await otra.pulsa(otra.boton('Guardar lo de aquí'));
      sale.encima = [debe(otra), otra.dice('apertura-mal')];
      return sale;""", url=sola)
    assert s["sigue"] == [["1.500,00"], True] and s["bien"] == ["", False, "Apertura guardada."]
    assert s["choca"].startswith("Esto se ha cambiado en otra ventana") and s["encima"] == [["2.500,00"], ""]
    assert [x["debe"] for x in año.hoja(2026)["apertura"]] == ["2.500,00", ""]


def test_en_el_año_lo_que_se_deja_en_blanco_se_borra(año):  # noqa: F811
    from facturas.cuentas import guardar_renta, guardar_terceros

    n = "00000023T"
    guarda = lambda visto, provincias=None, declarante=None, locales=None, ficha=None: guardar_terceros(año, 0, provincias or {}, declarante or {}, locales, {n: ficha or {}}, 2026, visto)  # noqa: E731
    guarda({"provincias": {n: ""}, "declarante": {"telefono": ""}, "locales": {n: None}, "perceptores": {f"{n}|nace": "", f"{n}|provincia": ""}}, {n: "28"}, {"telefono": "1"}, {n: True}, {"nace": "1990", "provincia": "30"})
    t = año.terceros
    assert (t["provincias"], t["declarante"]["telefono"], t["locales"], t["perceptores"]) == ({n: "28"}, "1", {n: True}, {n: {"2026": {"nace": "1990", "provincia": "30"}}})
    guarda({"provincias": {n: "28"}, "declarante": {"telefono": "1"}, "locales": {n: True}, "perceptores": {f"{n}|nace": "1990"}}, {n: ""}, {"telefono": ""}, {n: False}, {"provincia": "41"})
    t = año.terceros
    assert (t["provincias"], t["declarante"]["telefono"], t["locales"]) == ({}, "", {n: False}) and t["perceptores"] == {n: {"2026": {"provincia": "30"}}}  # y lo que no se ha tocado, como estaba
    guardar_renta(año, 2026, 0, {"trabajo": "1.000,00", "comunidad": "madrid"}, {"trabajo": "", "comunidad": ""})
    guardar_renta(año, 2026, 0, {"trabajo": "", "comunidad": "galicia"}, {"trabajo": "1.000,00"})
    assert año.hoja(2026)["renta"] == {"comunidad": "madrid"}
    with pytest.raises(A.Choca) as e:
        guardar_renta(año, 2026, 0, {"comunidad": "galicia"}, {"comunidad": ""})
    assert e.value.partes == [("renta", "comunidad")] and e.value.ahora == [("renta", "comunidad", "madrid")]


DE_OTRO = """
import sys
from facturas.bandeja import Bandeja
from facturas.cuentas import guardar, ver

b = Bandeja(sys.argv[1])
v = ver(b, 2026, 4)
for n in range(25):
    guardar(b, 2026, 4, None, {"ingresos": v["ingresos"], "otros": v["otros"], "tratos": {f"B{n:08d}": {"concepto": "G01"}}, "datos": v["datos"], "visto": {"tratos": {f"B{n:08d}": ""}}})
"""


def test_dos_ordenadores_con_la_misma_carpeta(año):
    """Cada uno con su programa y la carpeta en la red: guardan solos a cada momento, y entre leer la hoja y guardarla cabía lo del otro, que se perdía."""
    import subprocess
    import sys
    from pathlib import Path

    otro = subprocess.Popen([sys.executable, "-c", DE_OTRO, str(año.carpeta)], cwd=Path(__file__).parent.parent)
    v, n = _lee(ver(año, 2026, 1)), 0
    while otro.poll() is None or n < 25:
        clave = f"A{n:08d}"
        guardar(año, 2026, 1, None, v | {"tratos": {clave: {"concepto": "G02"}}, "visto": {"tratos": {clave: ""}}})
        n += 1
    h = año.hoja(2026)["tratos"]
    assert otro.returncode == 0 and {k for k in h if k[0] == "B"} == {f"B{x:08d}" for x in range(25)} and {k for k in h if k[0] == "A"} == {f"A{x:08d}" for x in range(n)}


def test_todo_lo_que_se_lee_se_cambia_y_se_guarda_espera_al_otro_ordenador(año):
    """También los cierres, los bienes y lo de quien declara: marcar un trimestre tarda, y lo que otro marcara entretanto se perdía."""
    import re
    import threading
    from pathlib import Path

    from facturas import copias, cuentas, enlace
    from facturas.bandeja import Bandeja

    copia = copias.hacer(año, "como estaba")
    for hacer in (lambda: copias.volver(año, copia), lambda: cuentas.presentar(año, 2026, 1), lambda: cuentas.deshacer_presentado(año, 2026, 1), lambda: cuentas.presentar_aparte(año, 2026, ["347"]),
                  lambda: cuentas.guardar_bienes(año, año.bienes["version"], []), lambda: cuentas.guardar_terceros(año, año.terceros["version"], {}, {"telefono": "600000000"})):
        hilo = threading.Thread(target=hacer)
        with año.turno():  # el otro ordenador, a medias
            hilo.start()
            hilo.join(0.2)
            assert hilo.is_alive()
        hilo.join(20)
        assert not hilo.is_alive()
    assert año.cierres.get(2026, {}) == {} and "347" in año.otros_presentados[2026] and año.terceros["declarante"]["telefono"] == "600000000"
    # y lo que el programa apunta al preparar: dos trimestres a la vez, y el número de cada proveedor en otro programa (se le daba el mismo a dos)
    otro = Bandeja(año.carpeta)
    meter(año, "una de un proveedor")
    for hacer, poner, queda in ((lambda: cuentas.ficheros(año, 2026, 1), lambda: otro._escribir("preparado.json", {"2026/4": {"cuando": "2027-01-12", "huella": "", "ficheros": [], "faltan": []}}),
                                 lambda: {*json.loads((año.datos / "preparado.json").read_text())} == {"2026/1", "2026/4"}),
                                (lambda: enlace.exportar(año, 2026, "excel"), lambda: setattr(otro, "subcuentas", {"terceros": {"B00000099": 1}}),
                                 lambda: año.subcuentas["terceros"]["B00000099"] == 1 and len({*año.subcuentas["terceros"].values()}) == len(año.subcuentas["terceros"]) > 1)):
        hilo = threading.Thread(target=hacer)
        with otro.turno():
            hilo.start()
            hilo.join(2)
            assert hilo.is_alive()
            poner()
        hilo.join(20)
        assert not hilo.is_alive() and queda()
    # y que no se quede ninguno sin él: el turno de este programa y el de la carpeta van siempre juntos
    for f in sorted((Path(__file__).parent.parent / "facturas").glob("*.py")):
        s = f.read_text(encoding="utf-8")
        if f.name == "cuentas.py" or re.search(r"cuentas(\._turno| import .*\b_turno)", s):
            assert not [x for x in s.splitlines() if re.search(r"with (cuentas\.)?_turno\b", x) and "b.turno()" not in x], f.name
