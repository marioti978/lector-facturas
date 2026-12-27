"""Lo que salió en el repaso del despacho y del agente del 22-dic-2026: honorarios y remesas, la lista de clientes y sus usuarios, el portal,
el tablero, el cierre del año y las propuestas del agente. Cada prueba dice qué pasaba antes."""

import argparse
import json
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

import pytest

from facturas import cuentas, privado, resumen, sepa
from facturas import despacho as modulo_despacho
from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.cierre import lista
from facturas.despacho import Despacho
from facturas.emitir import Emision
from facturas.honorarios import NoSe
from facturas.mcp import Servidor
from facturas.portal import Portal, sugerencias
from facturas.propuestas import NoSePuede, Propuestas
from facturas.revision import alertas, vencidos
from test_honorarios import h  # noqa: F401 (un despacho con el bar, la abogada y su carpeta propia)
from test_pantalla import BUENA, b, meter, pedir  # noqa: F401 (una carpeta vacía)

IBAN, IBAN_DESPACHO = "ES91 2100 0418 4502 0005 1332", "ES7921000813610123456789"
BAR = {"importe": "150", "desde": "2026-01", "iban": IBAN, "mandato": "BAR-1", "mandato_fecha": "2026-01-10"}
NS = {"p": sepa.NS}


@pytest.fixture(scope="module")
def moldes(tmp_path_factory):
    """Los perfiles de `tests/casos/`: cada uno se monta una vez, cuando hace falta."""
    from medicion.casos import _modulo

    hechos = {}

    def molde(perfil):
        if perfil not in hechos:
            hechos[perfil] = tmp_path_factory.mktemp("molde") / perfil
            _modulo(perfil).crear(hechos[perfil])
        return hechos[perfil]

    return molde


@pytest.fixture
def copia(tmp_path, moldes):
    """Una copia de un perfil, para cambiarla."""

    def hacer(perfil):
        shutil.copytree(moldes(perfil), tmp_path / perfil)
        return Bandeja(tmp_path / perfil)

    return hacer


def _domiciliar(h, meses, hoy, **mas):  # noqa: F811
    """El bar domiciliado, con esos meses facturados ese día."""
    h.poner("bar", BAR | mas, hoy=hoy)
    h.poner_acreedor(IBAN_DESPACHO)
    h.emitir([("bar", m) for m in meses], hoy)


PAGINA = r"""
const fs = require('fs'), vm = require('vm');
class Nodo {  // lo justo de un elemento de la página
  constructor(tipo, texto) { Object.assign(this, { tipo, hijos: texto === undefined ? [] : [texto], dataset: {}, nombre: '', value: '', validity: { badInput: false } }); }
  append(...x) { this.hijos.push(...x); }
  replaceChildren(...x) { this.hijos = x; }
  setAttribute(k, v) { if (k === 'aria-label') this.nombre = v; }
  addEventListener() {}
  focus() { this.blur.call(mundo.document.activeElement || {}); mundo.document.activeElement = this; }
  blur() { if (mundo.document.activeElement === this) { mundo.document.activeElement = undefined; this.onblur?.(); avisa('focusout'); } }
  get tHead() { return this.hijos.find(x => x.tipo === 'thead'); }
  get dentro() { return this.hijos.filter(x => x instanceof Nodo).flatMap(x => [x, ...x.dentro]); }
  querySelectorAll(que) { return this.dentro.filter(x => que === '[data-k]' ? x.dataset.k : x.tipo === que); }
}
const [, , guion, datos] = process.argv, ids = {}, pedido = [], avisos = [], oyentes = {};
const avisa = que => oyentes[que]?.();
const mundo = { $: id => ids[id] ??= new Nodo('div'), nodo: (tipo, texto) => new Nodo(tipo, texto), avisar: t => { avisos.push(t); }, euros: n => n.toFixed(2), fecha: String, momento: String,
  setTimeout, document: { addEventListener: (que, hacer) => { oyentes[que] = hacer; } }, pedir: async (que, cuerpo) => { if (cuerpo) pedido.push([que, cuerpo]); return JSON.parse(datos); } };
const casilla = nombre => Object.values(ids).flatMap(x => x.dentro).find(x => x.nombre === nombre);
const espera = () => new Promise(r => setTimeout(r, 10));
vm.createContext(mundo);
const comun = fs.readFileSync(require('path').join(require('path').dirname(guion), 'comun.js'), 'utf8');  // de ahí, lo que se propone, entero
vm.runInContext(comun.slice(comun.indexOf('function detallePropuesta('), comun.indexOf('function avisar(')), mundo);
vm.runInContext(fs.readFileSync(guion, 'utf8'), mundo);
(async () => { await espera(); console.log(JSON.stringify(await caso())); })().catch(e => { console.error(e); process.exit(1); });
"""


def _pagina(tmp_path, guion, datos, caso):
    """Lo que devuelve `caso` (JavaScript) en una página de mentira con ese guion de facturas/web, a la que el servidor le da `datos`."""
    if not shutil.which("node"):
        pytest.skip("hace falta node para ejecutar el guion de la página")
    f = tmp_path / "caso.js"
    f.write_text(f"async function caso() {{\n{caso}\n}}\n{PAGINA}")
    r = subprocess.run(["node", str(f), str(Path(privado.__file__).parent / "web" / guion), json.dumps(datos)], capture_output=True, text=True, timeout=60, check=False)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def _adeudos(remesa):
    """[(factura, mandato, FRST o RCUR, deudor)] del fichero de una remesa."""
    raiz = ET.fromstring(Path(remesa["fichero"]).read_bytes())
    return [(x.findtext("p:PmtId/p:EndToEndId", namespaces=NS), x.findtext("p:DrctDbtTx/p:MndtRltdInf/p:MndtId", namespaces=NS),
             p.findtext("p:PmtTpInf/p:SeqTp", namespaces=NS), x.findtext("p:Dbtr/p:Nm", namespaces=NS))
            for p in raiz.findall(".//p:PmtInf", NS) for x in p.findall("p:DrctDbtTxInf", NS)]


def _extracto(b, *lineas):  # noqa: F811
    """Mete en el banco esos movimientos («05/02/2026;CONCEPTO;-10,00») y devuelve {concepto: id}."""
    Banco(b).meter("e.csv", "\n".join(["Fecha;Concepto;Importe", *lineas]).encode())
    return {m["texto"]: m["id"] for m in Banco(b).ver()["movimientos"]}


def _en_la_hoja(b, año, **listas):  # noqa: F811
    """Cambia la hoja del año como la guarda la pantalla: `datos={…}` se suma a lo que hay."""
    hoja = b.hoja(año)
    b.guardar_hoja(año, hoja | {k: {**hoja[k], **v} for k, v in listas.items()} | {"version": hoja["version"] + 1})


def _a_la_vez(*hacer):
    """Cada una en su hilo, empezando a la vez; lo que da cada una, o el texto de su error."""
    salida, sale = threading.Barrier(len(hacer)), [None] * len(hacer)

    def una(i, f):
        salida.wait()
        try:
            sale[i] = f()
        except NoSe as e:
            sale[i] = str(e)

    hilos = [threading.Thread(target=una, args=x) for x in enumerate(hacer)]
    for x in hilos:
        x.start()
    for x in hilos:
        x.join(20)
    return sale


# --- honorarios y remesas ---


def test_frst_es_solo_el_primer_adeudo_de_cada_mandato(h):  # noqa: F811
    """Con dos facturas en la primera remesa salían las dos como FRST; y el primer adeudo de un mandato nuevo (el cliente cambió de banco)
    salía como RCUR, porque se miraba si el cliente había tenido alguno, no si lo había tenido ese mandato."""
    _domiciliar(h, ["2026-01", "2026-02"], date(2026, 2, 2))
    r = h.remesar("2026-02-10", date(2026, 2, 2))
    assert [x[:3] for x in _adeudos(r)] == [("F2026-00001", "BAR-1", "FRST"), ("F2026-00002", "BAR-1", "RCUR")]
    _domiciliar(h, ["2026-03"], date(2026, 3, 2), iban=IBAN_DESPACHO, mandato="BAR-2", mandato_fecha="2026-03-01")
    assert [x[:3] for x in _adeudos(h.remesar("2026-03-10", date(2026, 3, 2)))] == [("F2026-00003", "BAR-2", "FRST")]


def test_el_abono_de_una_remesa_de_fin_de_año_se_busca_tambien_en_enero(h):  # noqa: F811
    _domiciliar(h, ["2026-12"], date(2026, 12, 20), desde="2026-12")
    r = h.remesar("2026-12-30", date(2026, 12, 20))
    _extracto(h.propia(), "02/01/2027;ABONO REMESA;181,50")
    assert h.abonos_del_banco(date(2027, 1, 4)) == {r["id"]: "2027-01-02"}


def test_una_entrada_del_banco_es_el_abono_de_una_sola_remesa(h):  # noqa: F811
    """Con cuotas fijas, todas las remesas suman igual: la misma entrada se proponía para las dos, y después de dar una por abonada con
    ella se seguía proponiendo para la otra."""
    _domiciliar(h, ["2026-01"], date(2026, 2, 1))
    r1 = h.remesar("2026-02-05", date(2026, 2, 1))
    h.emitir([("bar", "2026-02")], date(2026, 2, 2))
    r2 = h.remesar("2026-02-09", date(2026, 2, 2))
    _extracto(h.propia(), "09/02/2026;ABONO REMESA;181,50")
    assert h.abonos_del_banco() == {r1["id"]: "2026-02-09"}
    h.abonar(r1["id"], "2026-02-09")
    assert h.abonos_del_banco() == {}
    _extracto(h.propia(), "10/02/2026;ABONO REMESA;181,50")
    assert h.abonos_del_banco() == {r2["id"]: "2026-02-10"}


def test_el_abono_entero_vale_aunque_ya_se_haya_marcado_un_recibo_devuelto(h):  # noqa: F811
    """El banco abona la remesa entera y días después cobra lo devuelto: marcando antes el devuelto, el abono ya no se proponía."""
    _domiciliar(h, ["2026-01", "2026-02"], date(2026, 2, 2))
    r = h.remesar("2026-02-05", date(2026, 2, 2))
    _extracto(h.propia(), "05/02/2026;ABONO REMESA;363,00", "10/02/2026;DEVOLUCION RECIBO;-181,50")
    h.devolver("F2026-00002")
    assert h.abonos_del_banco() == {r["id"]: "2026-02-05"}


def test_la_remesa_devuelta_entera_no_se_queda_el_abono_de_la_que_la_sustituye(h):  # noqa: F811
    _domiciliar(h, ["2026-01"], date(2026, 2, 1))
    h.remesar("2026-02-05", date(2026, 2, 1))
    h.devolver("F2026-00001")  # no se llegó a mandar al banco: se rehace
    r = h.remesar("2026-02-09", date(2026, 2, 2))
    _extracto(h.propia(), "09/02/2026;ABONO REMESA;181,50")
    assert h.abonos_del_banco() == {r["id"]: "2026-02-09"}


def test_las_fechas_de_un_cobro_y_de_un_abono(h):  # noqa: F811
    """«05/02/2026» daba «Invalid isoformat string», en inglés, y se guardaban «20260205», «2026-W06-4» o un día de 2062. Y un abono apuntado
    por error no se podía quitar. Ni el mandato ni el cargo se podían escribir con el día primero."""
    _domiciliar(h, ["2026-01"], date(2026, 2, 1), mandato_fecha="10/01/2026")
    r = h.remesar("05/02/2026", date(2026, 2, 1))
    assert h._todo()["remesas"][0]["cargo"] == "2026-02-05" and "<DtOfSgntr>2026-01-10<" in Path(r["fichero"]).read_text()
    h.cobrar("F2026-00001", "05/02/2026")
    assert h._todo()["cobros"] == {"F2026-00001": "2026-02-05"}
    hoy = date(2026, 2, 10)
    for mala, texto in (("20260205", "no se entiende"), ("0002-02-05", "no se entiende"), ("2026-W06-4", "no se entiende"), ("31/02/2026", "no se entiende"), ("2026-02-11", "posterior a hoy")):
        with pytest.raises(NoSe, match=f"La fecha del cobro.*{texto}"):
            h.cobrar("F2026-00001", mala, hoy=hoy)
        with pytest.raises(NoSe, match=f"La fecha del abono.*{texto}"):
            h.abonar(r["id"], mala, hoy=hoy)
    h.cobrar("F2026-00001", "")
    h.abonar(r["id"], "06/02/2026", hoy=hoy)
    assert h._todo()["cobros"] == {"F2026-00001": "2026-02-06"}
    h.abonar(r["id"], "")
    assert h._todo()["cobros"] == {} and h._todo()["remesas"][0]["abonada"] == "" and h.sin_cobrar(hoy)["bar"]["n"] == 1


TECLEAR = """
  const una = () => casilla('Día en que se cobró la F2026-00001'), otra = () => casilla('Día en que se cobró la F2026-00002');
  // como un navegador: una tecla, el valor que queda y, si cambia, su aviso
  const teclear = (i, valores) => { i.focus(); for (const v of valores) { i.onkeydown?.({ key: '1' }); if (v !== i.value) { i.value = v; i.onchange?.(); } } };
"""


def test_la_fecha_de_un_cobro_se_manda_al_acabar_de_escribirla(h, tmp_path):  # noqa: F811
    """El navegador avisa a cada tecla: al teclear «05/12/2026» la factura quedaba cobrada el 5 de diciembre del año 2, y lo que faltaba por
    escribir se perdía al repintarse la página."""
    h.poner("bar", BAR, hoy=date(2026, 2, 2))
    h.emitir([("bar", "2026-01"), ("bar", "2026-02")], date(2026, 2, 2))
    r = _pagina(tmp_path, "honorarios.js", {"ok": True, **h.ver(date(2026, 12, 20))}, TECLEAR + """
  teclear(una(), ['', '', '', '', '0002-12-05', '0020-12-05', '0202-12-05', '2026-12-05']);
  await espera();
  const escribiendo = [...pedido];
  una().blur();
  await espera();
  teclear(otra(), ['', '']);
  otra().validity.badInput = true;  // se deja a medias
  otra().blur();
  await espera();
  una().focus();
  una().value = '2026-12-04';  // la elegida en el calendario: al momento, sin salir de la casilla
  una().onchange();
  await espera();
  return { escribiendo, avisos, pedido: pedido.map(([que, x]) => [que, x.numserie, x.fecha]) };""")
    assert r == {"escribiendo": [], "avisos": ["Esa fecha está a medias: no se ha guardado."],
                 "pedido": [["honorarios/cobrar", "F2026-00001", "2026-12-05"], ["honorarios/cobrar", "F2026-00001", "2026-12-04"]]}


def test_la_pagina_no_se_repinta_debajo_de_quien_escribe_o_pulsa(h, tmp_path):  # noqa: F811
    """Al contestar el servidor se repintaba la página entera: con dos cobros seguidos se perdía lo tecleado en el segundo (o la casilla), y
    si se estaba pulsando «Emitir», el clic. Se repinta en cuanto acaba."""
    h.poner("bar", BAR, hoy=date(2026, 2, 2))
    h.emitir([("bar", "2026-01"), ("bar", "2026-02")], date(2026, 2, 2))
    r = _pagina(tmp_path, "honorarios.js", {"ok": True, **h.ver(date(2026, 12, 20))}, TECLEAR + """
  teclear(una(), ['2026-12-05']);
  const b = otra();
  b.focus();  // a la casilla siguiente, sin esperar la respuesta
  await espera();
  teclear(b, ['2026-12-06']);
  const casilla_igual = otra() === b, emitir = () => ids.pendientes.querySelectorAll('button')[0], boton = emitir();
  avisa('pointerdown');  // se pulsa «Emitir»: sale de la casilla, y contesta el servidor antes de soltar
  b.blur();
  await espera();
  const boton_igual = emitir() === boton;
  avisa('pointerup');
  boton.onclick({ target: boton });
  await espera();
  return { casilla_igual, boton_igual, repintada: otra() !== b && emitir() !== boton, pedido: pedido.map(([que, x]) => [que, x.fecha]).slice(0, 3) };""")
    assert r == {"casilla_igual": True, "boton_igual": True, "repintada": True,
                 "pedido": [["honorarios/cobrar", "2026-12-05"], ["honorarios/cobrar", "2026-12-06"], ["honorarios/emitir", None]]}


def test_emitir_varios_honorarios_de_golpe_pide_otra_pulsacion(h, tmp_path):  # noqa: F811
    """Las facturas emitidas no tienen vuelta atrás, y salían todas las de los clientes con un solo clic."""
    h.poner("bar", BAR, hoy=date(2026, 2, 2))
    r = _pagina(tmp_path, "honorarios.js", {"ok": True, **h.ver(date(2026, 3, 2))}, """
  const b = ids.pendientes.querySelectorAll('button').at(-1), sale = [b.hijos[0]];
  b.onclick({ target: b });
  await espera();
  sale.push(b.textContent, pedido.length);
  b.onclick({ target: b });
  await espera();
  return [...sale, pedido.map(([que, x]) => [que, x.cuales.length])];""")
    assert r[0] == "Emitir las 3" and r[1].startswith("Pulsa otra vez para emitir 3 facturas por ") and r[2:] == [0, [["honorarios/emitir", 3]]]


def test_la_primera_de_prueba_de_los_honorarios_tambien_se_pregunta(h, tmp_path):  # noqa: F811
    """La carpeta que emite en pruebas ya no puede emitir de verdad: en «Honorarios» salía con un clic, sin haberlo dicho en ningún sitio."""
    h.poner("bar", BAR, hoy=date(2026, 2, 2))
    caso = """
  const b = ids.pendientes.querySelectorAll('button')[0], sale = [];
  b.onclick({ target: b });
  await espera();
  sale.push(b.textContent, b.disabled, pedido.length);  // el segundo clic de un doble clic no cuenta
  b.onclick({ target: b });
  await espera();
  return [...sale, pedido.length, avisos];"""
    r = _pagina(tmp_path, "honorarios.js", {"ok": True, **h.ver(date(2026, 3, 2))}, caso)
    assert r[:4] == ["Pulsa otra vez para emitirla así", True, 0, 1] and "ya no podrás hacer las de verdad" in r[4][0]
    h.emitir([("bar", "2026-01")], date(2026, 2, 2))
    r = _pagina(tmp_path, "honorarios.js", {"ok": True, "hecho": [], **h.ver(date(2026, 3, 2))}, caso)
    assert r[0] is None and r[2:4] == [1, 2]  # con una ya hecha, no se pregunta nada


def test_guardar_la_cuota_de_un_cliente_no_borra_lo_escrito_en_las_demas_filas(h, tmp_path):  # noqa: F811
    """Al escribir de una vez las cuotas de varios clientes y guardar la primera, la página se repintaba entera y las demás salían vacías; y
    también la cuenta del despacho a medio escribir y la fecha de cargo de la remesa."""
    _domiciliar(h, ["2026-01"], date(2026, 2, 2))
    datos = {"ok": True, **h.ver(date(2026, 2, 2))}
    una, otra = (c["nombre"] for c in datos["clientes"])
    r = _pagina(tmp_path, "honorarios.js", datos, f"""
  const iban = Object.assign(new Nodo('input'), {{ name: 'iban', value: 'ES79' }}), importe = de => casilla(`Importe sin IVA de ${{de}}`), [una, otra] = {json.dumps([una, otra])};
  ids.acreedor.append(iban);
  importe(una).value = ' 90 ';
  importe(otra).value = '175';
  casilla('Fecha de cargo').value = '2026-02-10';
  const contesta = mundo.pedir;
  mundo.pedir = async (que, cuerpo) => {{ const r = await contesta(que, cuerpo); r.clientes[0].honorarios = {{ importe: '90' }}; return r; }};  // lo que ha quedado guardado
  ids.cuotas.querySelectorAll('button')[0].onclick();
  await espera();
  return [pedido.map(([que, x]) => [que, x.honorarios.importe]), importe(una).value, importe(otra).value, iban.value, casilla('Fecha de cargo').value, avisos];""")
    assert r == [[["honorarios/poner", "90"]], "90", "175", "ES79", "2026-02-10", [f"Guardado: {una}."]]


def test_despues_de_un_error_se_puede_volver_a_pulsar_el_boton(h, tmp_path):  # noqa: F811
    """Al pedir la remesa sin la fecha de cargo salía el error y el botón se quedaba apagado: puesta la fecha, había que recargar la página.
    Y lo mismo al emitir."""
    _domiciliar(h, ["2026-01"], date(2026, 2, 2))
    r = _pagina(tmp_path, "honorarios.js", {"ok": True, **h.ver(date(2026, 2, 2))}, """
  const sale = [];
  for (const contesta of [async () => ({ ok: false, error: 'La fecha de cargo va como 2026-02-05.' }), async () => { throw new Error('El programa no responde.'); }])
    for (const donde of ['remesar', 'pendientes']) {
      mundo.pedir = contesta;
      const b = ids[donde].querySelectorAll('button')[0];
      b.onclick({ target: b });
      sale.push([b.hijos[0], b.disabled]);
      await espera();
      sale.at(-1).push(b.disabled);
    }
  return [sale, avisos.length];""")
    assert r == [[["Preparar la remesa (181.50 €)", True, False], ["Emitir", True, False]] * 2, 4]


def test_el_abono_no_cambia_lo_que_ya_se_marco_cobrado_a_mano(h):  # noqa: F811
    _domiciliar(h, ["2026-01", "2026-02"], date(2026, 2, 2))
    r = h.remesar("2026-02-10", date(2026, 2, 2))
    h.cobrar("F2026-00001", "2026-02-04")  # pagó en mano antes del cargo
    h.abonar(r["id"], "2026-02-11")
    assert h._todo()["cobros"] == {"F2026-00001": "2026-02-04", "F2026-00002": "2026-02-11"}


def test_la_clave_de_un_cliente_de_baja_no_pasa_sus_honorarios_a_otro(h, tmp_path):  # noqa: F811
    """Al dar de alta otro negocio con la clave de uno dado de baja, heredaba su cuota, sus facturas sin cobrar, su IBAN y su mandato: la
    siguiente remesa cobraba en la cuenta del anterior a nombre del nuevo."""
    _domiciliar(h, ["2026-01"], date(2026, 1, 15))
    h.d.baja("bar")
    otro = Bandeja(tmp_path / "otro-bar")
    otro.negocio = {"nombre": "Otro Bar Inventado SL", "nif": "B00000059"}
    with pytest.raises(ValueError, match="«bar» tiene los honorarios de Bar Inventado SL, que se dio de baja"):
        h.d.alta("bar", otro.carpeta)
    h.d.alta("otro-bar", otro.carpeta)
    assert not h.ver(date(2026, 2, 2))["clientes"][-1]["honorarios"]
    h.d.alta("bar", tmp_path / "bar")  # el mismo cliente vuelve: con su clave y sus honorarios
    assert [x["periodo"] for x in h.por_facturar(date(2026, 2, 2)) if x["clave"] == "bar"] == ["2026-02"]
    h.d.baja("bar")
    shutil.copytree(tmp_path / "bar", tmp_path / "bar-movido")  # y desde otra carpeta, si su NIF es el de sus facturas
    h.d.alta("bar", tmp_path / "bar-movido")
    assert [x["nombre"] for x in h.emitidas(date(2026, 2, 2))] == ["Bar Inventado SL"]


def test_el_recibo_de_un_cliente_de_baja_lleva_su_nombre(h):  # noqa: F811
    """Dado de baja con una factura por cobrar, el deudor iba al banco como «bar», la clave con que se le conoce en el despacho."""
    _domiciliar(h, ["2026-01"], date(2026, 1, 15))
    h.d.baja("bar")
    assert [x[3] for x in _adeudos(h.remesar("2026-02-10", date(2026, 2, 2)))] == ["Bar Inventado SL"]


def test_al_cambiar_la_carpeta_del_despacho_no_se_mezclan_las_facturas(h, tmp_path):  # noqa: F811
    """Al pasar de la carpeta de pruebas a la de verdad (la de pruebas no puede emitir de verdad), su F2026-00001 salía cobrada porque lo
    estaba la F2026-00001 de pruebas, y lo facturado en pruebas no se facturaba nunca de verdad."""
    _domiciliar(h, ["2026-01"], date(2026, 1, 15))
    h.poner("abogada", {"importe": "300", "desde": "2026-02", "direccion": "Calle Inventada 3, 17002 Girona"}, hoy=date(2026, 1, 15))
    r = h.remesar("2026-01-20", date(2026, 1, 15))
    h.abonar(r["id"], "2026-01-21")
    pruebas, hoy = h.propia().carpeta, date(2026, 2, 2)
    sl = Bandeja(tmp_path / "despacho-sl")
    sl.negocio = {"nombre": "Gestoría Inventada SL", "nif": "B00000042"}
    Emision(sl).ajustes = {"direccion": "Calle del Despacho 2, 17001 Girona"}
    h.poner_propia(sl.carpeta)
    assert [(x["clave"], x["periodo"]) for x in h.por_facturar(hoy)] == [("abogada", "2026-02"), ("bar", "2026-01"), ("bar", "2026-02")]
    assert h.emitir([("abogada", "2026-02")], hoy) == [("abogada", "2026-02", "F2026-00001")]
    assert [(x["clave"], x["cobrada"]) for x in h.emitidas(hoy)] == [("abogada", "")] and h.sin_cobrar(hoy) == {
        "abogada": {"n": 1, "importe": 363, "vencidas": 0, "vencido": 0}}
    h.poner_propia(pruebas)  # y al volver, lo suyo sigue donde estaba
    assert [(x["clave"], x["cobrada"]) for x in h.emitidas(hoy)] == [("bar", "2026-01-21")]
    shutil.copytree(pruebas, tmp_path / "despacho-movido")
    h.poner_propia(tmp_path / "despacho-movido")  # la misma, movida: las mismas facturas, con sus cobros
    assert [(x["clave"], x["cobrada"]) for x in h.emitidas(hoy)] == [("bar", "2026-01-21")]


def test_lo_facturado_de_verdad_en_otra_carpeta_no_se_factura_otra_vez(h, tmp_path, monkeypatch):  # noqa: F811
    from facturas import declaracion

    monkeypatch.setattr(declaracion, "suscrita", lambda p=None: {"fecha": "19/12/2026", "lugar": "Ninguna"})
    e = Emision(h.propia())
    e.ajustes = e.ajustes | {"entorno": "produccion"}
    h.poner("bar", {"importe": "150", "desde": "2026-01"}, hoy=date(2026, 1, 15))
    h.emitir([("bar", "2026-01")], date(2026, 1, 15))
    sl = Bandeja(tmp_path / "despacho-sl")
    sl.negocio = {"nombre": "Gestoría Inventada SL", "nif": "B00000042"}
    h.poner_propia(sl.carpeta)
    assert [x["periodo"] for x in h.por_facturar(date(2026, 2, 2))] == ["2026-02"]


def test_dos_que_guardan_a_la_vez_en_el_despacho_no_se_pisan(h, monkeypatch, tmp_path):  # noqa: F811
    """La pantalla atiende varias peticiones a la vez: dos cobros (o un cobro y un alta) leían lo mismo, y el segundo en guardar borraba lo
    del primero. Dos remesas a la vez salían con el mismo número, los mismos recibos y una encima de la otra."""
    _domiciliar(h, ["2026-01", "2026-02"], date(2026, 2, 2))
    tienda = Bandeja(tmp_path / "tienda")
    tienda.negocio = {"nombre": "Tienda Inventada SL", "nif": "B00000059"}
    escribir = Despacho._escribir
    monkeypatch.setattr(Despacho, "_escribir", lambda self, d: time.sleep(0.15) or escribir(self, d))
    _a_la_vez(lambda: h.cobrar("F2026-00001", "2026-02-03"), lambda: h.cobrar("F2026-00002", "2026-02-04"), lambda: h.d.alta("tienda", tienda.carpeta))
    assert h._todo()["cobros"] == {"F2026-00001": "2026-02-03", "F2026-00002": "2026-02-04"} and "tienda" in {c["clave"] for c in h.d.clientes()}
    h.cobrar("F2026-00001", "")
    h.cobrar("F2026-00002", "")
    hechas = _a_la_vez(*[lambda: h.remesar("2026-02-10", date(2026, 2, 2))] * 2)
    assert sorted(type(x).__name__ for x in hechas) == ["dict", "str"] and len(h._todo()["remesas"]) == 1  # la otra: «no hay nada por remesar»


def test_el_turno_del_despacho_vale_tambien_entre_programas(h):  # noqa: F811
    """La pantalla y una orden de terminal son dos programas: el turno es un cerrojo al lado de `despacho.json`."""
    _domiciliar(h, ["2026-01"], date(2026, 2, 2))
    f = h.d.fichero.with_suffix(".lock")
    privado.crear_vacio(f)
    with open(f, "r+") as otro:  # otro programa está guardando
        assert privado.tomar(otro, esperar=False)
        hilo = threading.Thread(target=h.cobrar, args=("F2026-00001", "2026-02-03"))
        hilo.start()
        hilo.join(0.3)
        assert hilo.is_alive() and h._todo()["cobros"] == {}  # espera
    hilo.join(10)
    assert h._todo()["cobros"] == {"F2026-00001": "2026-02-03"}


def test_el_bic_del_despacho_como_lo_pide_el_esquema(h):  # noqa: F811
    """Con una «O» donde no puede ir se guardaba, y el banco rechazaba el fichero entero: no cumple el esquema."""
    for malo in ("CAIXES0OXXX", "CAIXES", "CAIXE1BB", "CAIXESBBXX"):
        with pytest.raises(NoSe, match="BIC"):
            h.poner_acreedor(IBAN_DESPACHO, malo)
    for bueno in ("CAIXESBBXXX", "caixesbb", "BSABESBB", ""):
        h.poner_acreedor(IBAN_DESPACHO, bueno)


def test_el_identificador_del_acreedor_no_repite_el_pais():
    """Con el NIF escrito como NIF-IVA («ES…») salía «ES30000ES00000004G», que no es de nadie."""
    assert sepa.identificador_acreedor("ES00000004G") == sepa.identificador_acreedor("00000004G") == "ES0500000000004G"


def test_una_referencia_de_mandato_es_de_un_solo_cliente(h):  # noqa: F811
    """Con la misma en dos clientes, el primer adeudo del segundo salía como RCUR de un mandato que no era el suyo."""
    h.poner("bar", BAR, hoy=date(2026, 1, 15))
    with pytest.raises(NoSe, match="«BAR-1» ya es la de «bar»"):
        h.poner("abogada", BAR | {"importe": "300"}, hoy=date(2026, 1, 15))
    h.poner("bar", BAR | {"importe": "160"}, hoy=date(2026, 1, 15))  # la suya, sí


def test_una_remesa_no_pisa_el_fichero_de_otra(h):  # noqa: F811
    """Al volver a una copia de `despacho.json`, la siguiente remesa del mismo día repetía el número y escribía encima del fichero de la
    anterior, que ya podía estar en el banco."""
    _domiciliar(h, ["2026-01"], date(2026, 2, 2))
    vieja = h.d.fichero.read_text()
    r1 = h.remesar("2026-02-10", date(2026, 2, 2))
    antes = Path(r1["fichero"]).read_bytes()
    h.d.fichero.write_text(vieja)
    r2 = h.remesar("2026-02-12", date(2026, 2, 2))
    assert r1["id"] != r2["id"] and Path(r1["fichero"]).read_bytes() == antes


def test_desde_con_el_año_mal_escrito(h):  # noqa: F811
    """«0026-01» se guardaba y la pantalla de honorarios ya no se abría; con «1926-01» salían mil doscientos periodos por facturar. Y un
    mandato firmado el «0026-01-10» iba así al banco."""
    for malo in ({"desde": "0026-01"}, {"desde": "1926-01"}, {"mandato_fecha": "0026-01-10"}):
        with pytest.raises(NoSe, match="mira el año"):
            h.poner("bar", BAR | malo, hoy=date(2026, 2, 2))
    todo = h._todo()
    todo["clientes"]["bar"] = {"importe": "150", "desde": "0026-01"}  # guardado antes de que se mirase
    h._guardar(todo)
    assert h.ver(date(2026, 2, 2))["por_facturar"][-1]["periodo"] == "2026-02"  # se abre, y se puede corregir


# --- la lista de clientes, los usuarios y el tablero ---


def test_las_claves_no_llevan_un_salto_de_linea(h, tmp_path):  # noqa: F811
    """«raro» con un salto de línea detrás pasaba por bueno, y luego no había forma de escribir esa clave en ningún sitio."""
    Bandeja(tmp_path / "raro").negocio = {"nombre": "Raro Inventado SL", "nif": "B00000059"}
    with pytest.raises(ValueError, match="minúsculas"):
        h.d.alta("raro\n", tmp_path / "raro")
    with pytest.raises(ValueError, match="minúsculas"):
        h.d.alta_usuario("eva\n", "Eva", "titular")


def test_el_agente_de_un_usuario_quitado_no_ve_nada(h):  # noqa: F811
    """Con el agente de Ana en marcha se quitaron todos los usuarios: como «sin usuarios, todo como antes», pasaba a verlos todos."""
    h.d.alta_usuario("eva", "Eva", "titular")
    h.d.alta_usuario("ana", "Ana", "contable", ["bar"])
    s = Servidor(h.d, "ana")
    assert [c["clave"] for c in s.listar_clientes({})["clientes"]] == ["bar"] and s.puede_proponer
    h.d.baja_usuario("ana")
    h.d.baja_usuario("eva")
    assert h.d.usuarios() == {} and s.listar_clientes({}) == {"clientes": []} and s.tablero({})["clientes"] == [] and not s.puede_proponer
    assert not h.d.puede("ana", "bar", "ver") and h.d.puede(None, "bar", "cambiar")
    assert len(Servidor(h.d).listar_clientes({})["clientes"]) == 2  # sin usuario, como siempre


def test_una_carpeta_a_la_que_no_se_puede_entrar_no_tapa_a_las_demas(h, monkeypatch):  # noqa: F811
    """Hasta Python 3.13, `Path.is_dir` falla si no hay permiso para entrar (un disco de red caído): se caía la lista entera."""
    es_carpeta = Path.is_dir

    def sin_permiso(self, **k):
        if "bar" in self.parts:
            raise PermissionError(13, "Permission denied")
        return es_carpeta(self, **k)

    monkeypatch.setattr(Path, "is_dir", sin_permiso)
    assert [c["clave"] for c in h.d.clientes()] == ["abogada", "bar"] and len(h.d.tablero(hoy=date(2026, 2, 1))) == 2


def test_el_tablero_no_guarda_una_fila_con_datos_de_antes(h, monkeypatch):  # noqa: F811
    """Si en otra ventana se decidía algo mientras se calculaba la fila de un cliente, la de antes se quedaba guardada como si fuera la de
    ahora: el tablero seguía diciendo «1 por revisar» hasta que cambiase otra cosa o el día."""
    b, hoy = h.d.bandeja("bar"), date(2026, 2, 20)  # noqa: F811
    i = meter(b, "una", {**BUENA, "total": 7})
    original, veces = resumen.ver, []

    def ver(bandeja, hoy=None):
        r = original(bandeja, hoy=hoy)
        if bandeja.carpeta == b.carpeta and not veces:
            veces.append(1)
            b.decidir(i, "apartada")
        return r

    monkeypatch.setattr(resumen, "ver", ver)
    h.d.tablero(hoy=hoy)
    fila = next(f for f in h.d.tablero(hoy=hoy) if f["clave"] == "bar")
    assert veces and not any("por revisar" in x["texto"] for x in fila["pendiente"])


def test_con_otra_version_del_programa_el_tablero_se_vuelve_a_calcular(h, monkeypatch):  # noqa: F811
    """Lo que dice una fila depende también del programa: el día que se actualizaba, se seguía viendo lo calculado con el de antes."""
    hoy, veces, original = date(2026, 2, 20), [], resumen.ver
    h.d.tablero(hoy=hoy)
    monkeypatch.setattr(resumen, "ver", lambda b, hoy=None: veces.append(b.carpeta.name) or original(b, hoy=hoy))
    h.d.tablero(hoy=hoy)
    assert veces == []
    monkeypatch.setattr(modulo_despacho, "VERSION", "999", raising=False)
    h.d.tablero(hoy=hoy)
    assert sorted(veces) == ["abogada", "bar"]


# --- el portal ---


def test_de_un_proveedor_solo_se_pide_el_mes_que_no_se_ha_pedido(b):  # noqa: F811
    """Con febrero ya pedido, al mes siguiente se le pedían «febrero, marzo»; al llegar febrero se cerraba la primera petición y la segunda
    seguía pidiéndolo."""
    for i, f in enumerate(("2025-10-31", "2025-11-30", "2025-12-31", "2026-01-31")):
        gas = {**BUENA, "emisor": "Gas Inventado SL", "nif_emisor": "B00000067", "numero_factura": f"GI-{i}", "fecha": f}
        b.decidir(meter(b, f"gas{i}", gas), "aprobada", gas)
    p = Portal(b)
    for hoy in (date(2026, 3, 5), date(2026, 4, 5), date(2026, 5, 5)):
        for x in sugerencias(b, hoy=hoy):
            p.pedir(x["texto"], "persona", x["clave"])
    pedido = {x["clave"]: x["texto"] for x in p.leer()["peticiones"]}
    assert pedido["mes:B00000067:2026:2"].endswith("de febrero.") and pedido["mes:B00000067:2026:3"].endswith("de marzo.")
    assert not any("," in clave for clave in pedido)
    febrero = {**BUENA, "emisor": "Gas Inventado SL", "nif_emisor": "B00000067", "numero_factura": "GI-9", "fecha": "2026-02-28"}
    b.decidir(meter(b, "gas9", febrero), "aprobada", febrero)
    assert p.repasar() == 1 and {x["clave"]: x["estado"] for x in p.leer()["peticiones"]}["mes:B00000067:2026:3"] == "abierta"


def test_lo_pedido_de_un_cargo_no_se_da_por_explicado_al_volver_a_meter_su_extracto(b):  # noqa: F811
    """La clave lleva el número del cargo en el banco: al quitar el extracto y volver a meterlo, el cargo es otro, y la petición se cerraba
    sola con «el cargo ya está explicado» cuando seguía sin factura."""
    cargo = "10/02/2026;CARGO RARO;-50,00"
    _extracto(b, cargo)
    x = next(x for x in sugerencias(b, hoy=date(2026, 3, 1)) if x["clave"].startswith("cargo:"))
    Portal(b).pedir(x["texto"], "persona", x["clave"])
    banco = Banco(b)
    banco.quitar(banco.ver()["extractos"][0]["id"])
    _extracto(b, cargo)
    assert Portal(b).repasar() == 0 and Portal(b).leer()["peticiones"][0]["estado"] == "abierta"


def test_lo_que_ya_ha_llegado_no_cuenta_como_sin_contestar(b, tmp_path):  # noqa: F811
    """La factura pedida llegó por otro lado y nadie abrió el portal: el tablero y las alertas seguían diciendo que el cliente no
    contestaba. Mirar el tablero no escribe nada en la carpeta del cliente."""
    p, dentro_de_un_mes = Portal(b), date.today() + timedelta(days=30)
    p.pedir("Nos falta la factura de Panadería Inventada SL de marzo.", "persona", "mes:B00000018:2026:3")
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("bar", b.carpeta)
    assert any("sin contestar" in a["texto"] for a in alertas(b, hoy=dentro_de_un_mes)) and d.tablero(hoy=dentro_de_un_mes)[0]["esperando"] == 1
    pan = {**BUENA, "emisor": "Panadería Inventada SL", "nif_emisor": "B00000018", "numero_factura": "PI-3", "fecha": "2026-03-31"}
    b.decidir(meter(b, "pan", pan), "aprobada", pan)
    guardado = p.f.read_bytes()
    assert not any("sin contestar" in a["texto"] for a in alertas(b, hoy=dentro_de_un_mes)) and d.tablero(hoy=dentro_de_un_mes)[0]["esperando"] == 0
    assert p.mensaje() == ""  # ni el texto para copiar se la vuelve a pedir
    assert p.f.read_bytes() == guardado


def test_pedir_un_cargo_con_un_concepto_muy_largo(b):  # noqa: F811
    """La sugerencia pasaba de los 500 caracteres de una petición, y «Pedírselo todo» se paraba ahí: lo de detrás no se pedía."""
    _extracto(b, f"10/02/2026;{'ADEUDO RECIBIDO CON UN CONCEPTO MUY LARGO ' * 14};-50,00", "11/02/2026;OTRO CARGO;-7,00")
    s = [x for x in sugerencias(b, hoy=date(2026, 3, 1)) if x["clave"].startswith("cargo:")]
    for x in s:
        Portal(b).pedir(x["texto"], "persona", x["clave"])
    assert len(s) == len(Portal(b).leer()["peticiones"]) == 2


def test_una_peticion_que_no_se_admite_no_se_pierde(tmp_path):
    """Lo escrito en «Otra petición» se borraba antes de saber si se había guardado: si ya estaba pedido, o el programa cerrado, se perdía."""
    datos = {"negocio": "", "activo": False, "base": "", "sugerencias": [], "peticiones": [], "subidas": [], "mensaje": ""}
    assert _pagina(tmp_path, "portal.js", datos, """
  const buena = mundo.pedir, texto = mundo.$('texto'), sale = [];
  for (const contesta of [async () => ({ error: 'Esa petición ya está abierta.' }), async () => { throw new Error('Failed to fetch'); }, buena]) {
    mundo.pedir = contesta;
    texto.value = 'La factura del gestor de marzo';
    ids.pedir.onclick();
    await espera();
    sale.push(texto.value);
  }
  return [sale, avisos, pedido];""") == [["La factura del gestor de marzo", "La factura del gestor de marzo", ""],
                                        ["Esa petición ya está abierta.", "Failed to fetch", "Pedido."], [["portal/pedir", {"texto": "La factura del gestor de marzo"}]]]


# --- lo que hay que mirar y el cierre del año ---


def _vencidos(b, hoy):  # noqa: F811
    return [(v["texto"], v["enlace"]) for v in vencidos(b, hoy)]


def test_un_trimestre_vencido_con_solo_ventas(b):  # noqa: F811
    """Quien solo tenía facturas emitidas (sin gastos ni nada escrito a mano) no veía el aviso de un trimestre vencido sin presentar."""
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada 1, 17001 Girona"}
    e.emitir({"cliente": {"nombre": "Cliente SL", "nif": "B00000018", "direccion": "Calle 2"}, "lineas": [{"concepto": "Obra", "cantidad": 1, "precio": 1000, "tipo": 21}]},
             date(2026, 2, 10))
    (x,) = _vencidos(b, date(2026, 5, 10))
    assert x[0].startswith("El 1T de 2026 venció el 20/04/2026") and x[1] == "/trimestre#2026/1"
    e.anular("F2026-00001")
    assert _vencidos(b, date(2026, 5, 10)) == []


def test_los_303_de_cada_mes_de_quien_lleva_el_sii(copia):
    """Con el SII el 303 es de cada mes: el de enero vencido no avisaba hasta que vencía el trimestre, y los tres del mismo trimestre se
    leían todos «303 del 1T»."""
    b = copia("bar")  # noqa: F811
    _en_la_hoja(b, 2026, datos={"sii": "1"})
    assert _vencidos(b, date(2026, 3, 1)) == []
    (x,) = _vencidos(b, date(2026, 3, 15))
    assert x[0].startswith("El 303 de enero de 2026 venció el 02/03/2026") and x[1] == "/trimestre#2026/1"
    (x,) = _vencidos(b, date(2026, 4, 5))
    assert x[0].startswith("Los 303 de enero y febrero de 2026 vencieron (el último, el 30/03/2026)")
    cuentas.presentar_mes(b, 2026, "01")
    assert _vencidos(b, date(2026, 4, 5))[0][0].startswith("El 303 de febrero de 2026")
    assert [x[0][:22] for x in _vencidos(b, date(2026, 4, 25))] == ["El 1T de 2026 venció e"]  # vencido el trimestre, un aviso solo
    assert any(a["texto"].startswith("303 de marzo vence") for a in alertas(b, hoy=date(2026, 4, 25)))


# --- lo que tiene su propio plazo (190, 180, 347, 349 de un mes, 369, 202, 200) se marca como presentado aparte ---


def ver(b, hoy):  # noqa: F811
    return resumen.ver(b, hoy=hoy)


def _suyos(b, hoy, *modelos):  # noqa: F811
    """[(plazo, claves para marcar, ya marcados, presentado)] de los plazos de «Inicio» de esos modelos."""
    return [(x["fecha"], x["aparte"], x["hechos"], x["presentado"]) for x in ver(b, hoy=hoy)["plazos"] if set(x["modelos"]) & set(modelos)]


def test_marcar_el_190_el_180_y_el_347(copia, tmp_path):
    """Los del año no se podían marcar: «Inicio» y el tablero del despacho los daban por pendientes hasta su último día, hechos o no, y al
    día siguiente desaparecían aunque nadie los hubiera presentado."""
    from facturas.para_decidir import ver as para_decidir

    b = copia("bar")
    for t in (1, 2, 3, 4):
        cuentas.presentar(b, 2026, t)
    hoy, tarde = date(2027, 1, 25), date(2027, 3, 5)
    assert _suyos(b, hoy, "190", "347") == [("2027-02-01", {"190": "190", "180": "180"}, [], False), ("2027-03-01", {"347": "347"}, [], False)]
    assert [a["texto"] for a in alertas(b, hoy=hoy) if "190" in a["texto"]] == ["190/180 de 2026 vence en 7 días."]
    # vencidos: se dicen hasta que se marcan, con qué marcar
    cuentas.presentar_aparte(b, 2026, ["390"], hoy=date(2027, 1, 30))
    dicho = {v["texto"]: v["aparte"] for v in ver(b, hoy=tarde)["vencidos"]}
    assert dicho == {
        "El 190 y el 180 de 2026 vencieron el 01/02/2027 y no constan como presentados: si ya se presentaron, márcalos; si no, hay que presentarlos cuanto antes.": ["190", "180"],
        "El 347 de 2026 venció el 01/03/2027 y no consta como presentado: si ya se presentó, márcalo; si no, hay que presentarlo cuanto antes.": ["347"]}
    assert sum(a["gravedad"] == "urgente" and "venci" in a["texto"] for a in alertas(b, hoy=tarde)) == 2
    cosas = {c["id"]: c for c in para_decidir(b, tarde)["cosas"] if c.get("vencido")}
    assert set(cosas) == {"vencido:2026-0:190:180", "vencido:2026-0:347"}
    assert cosas["vencido:2026-0:347"]["acciones"] == [{"accion": "presentado", "texto": "Marcar como presentado", "datos": {"año": 2026, "claves": ["347"]}}]
    assert cosas["vencido:2026-0:347"]["enlace_texto"] == "Ver el año"
    # uno solo de los dos, y luego el otro; la marca guarda el día y no se mueve al repetirla
    cuentas.presentar_aparte(b, 2026, ["190"], hoy=date(2027, 1, 20))
    cuentas.presentar_aparte(b, 2026, ["190"], hoy=date(2027, 1, 22))
    assert _suyos(b, hoy, "190") == [("2027-02-01", {"190": "190", "180": "180"}, ["190"], False)]
    assert list(b.otros_presentados[2026]) == ["390", "190"] and b.otros_presentados[2026]["190"]["dia"] == "2027-01-20"
    assert ver(b, hoy=tarde)["marcados"][1:] == [{"año": 2026, "clave": "190", "texto": "190 de 2026", "cuando": "2027-01-20"}]  # para poder quitarla
    assert [v["texto"][:27] for v in ver(b, hoy=tarde)["vencidos"]] == ["El 180 de 2026 venció el 01", "El 347 de 2026 venció el 01"]
    cuentas.presentar_aparte(b, 2026, ["180", "347"])
    assert _suyos(b, hoy, "190", "347") == [("2027-02-01", {"190": "190", "180": "180"}, ["190", "180"], True), ("2027-03-01", {"347": "347"}, ["347"], True)]
    assert ver(b, hoy=tarde)["vencidos"] == [] and not [c for c in para_decidir(b, tarde)["cosas"] if c["tipo"] == "plazo" and c["año"] == 2026]
    assert _cierre(b)["390, 190, 180 y 347, presentados"]["estado"] == "bien"
    cuentas.presentar_aparte(b, 2026, ["180"], si=False)
    assert "180" in _cierre(b)["390, 190, 180 y 347, presentados"]["detalle"] and len(ver(b, hoy=tarde)["vencidos"]) == 1
    for mal in (["303"], ["349 13"], ["202"], ["../x"], [], [3]):
        with pytest.raises(ValueError):
            cuentas.presentar_aparte(b, 2026, mal)
    with pytest.raises(ValueError):
        cuentas.presentar_aparte(b, 1999, ["190"])
    # lo del año pasado se deja de recordar a los cuatro meses: quien nunca marca nada no lo ve para siempre (de julio, solo queda la renta)
    assert [v["aparte"] for v in ver(b, hoy=date(2027, 7, 5))["vencidos"] if v["aparte"]] == [["100"]]


def test_lo_que_no_se_presenta_no_se_marca(copia):
    """Sin retenciones en el año ni en el anterior no hay 190 ni 180 (salían en «Inicio» con «nadie apuntado» a quien no paga a nadie); sin
    nadie que declarar en el 347 no hay nada que marcar mientras dura el año y, cuando acaba, ya no se pide; con el SII no hay 347 (salía «N declarados»); y quien solo alquila inmuebles
    urbanos no presenta el 390 (salía entre los del 4.º trimestre)."""
    b = copia("bar")
    vacio = Bandeja(b.carpeta.parent / "nadie")
    vacio.negocio = {"nombre": "Nadie", "nif": "00000001R"}
    assert _suyos(vacio, date(2026, 12, 25), "190", "180", "347") == [("2027-03-01", {}, [], False)] and _suyos(vacio, date(2027, 1, 25), "190", "180", "347") == []
    assert ver(vacio, hoy=date(2027, 3, 5))["vencidos"] == [] and not [a for a in alertas(vacio, hoy=date(2027, 1, 29)) if "190" in a["texto"]]
    # el 390, entre los plazos que vienen, como el 303 de ese trimestre: de quien no ha apuntado nada, tampoco se dice luego que venció
    assert _suyos(b, date(2027, 1, 25), "390") == _suyos(vacio, date(2027, 1, 25), "390") == [("2027-02-01", {"390": "390"}, [], False)]
    _en_la_hoja(b, 2026, datos={"epigrafe": "8612"})
    assert not _suyos(b, date(2027, 1, 25), "390")
    _en_la_hoja(b, 2026, datos={"epigrafe": "6732", "sii": "1"})
    assert _suyos(b, date(2027, 1, 25), "347") == [] and _suyos(b, date(2027, 1, 25), "190")


def test_marcar_los_de_una_sociedad(copia):
    """El 202 y el 200 de una sociedad tampoco se seguían después de vencer."""
    b = copia("sociedad")
    año = max(int(f.stem.removeprefix("apuntes-")) for f in b.datos.glob("apuntes-*.json"))
    suyos = [x for x in ver(b, hoy=date(año + 1, 7, 1))["plazos"] if x["modelos"] == ["200"]]
    assert [(x["año"], x["aparte"], x["presentado"]) for x in suyos] == [(año, {"200": "200"}, False)]
    (v,) = [v for v in ver(b, hoy=date(año + 1, 9, 1))["vencidos"] if v["aparte"] == ["200"]]
    assert v["texto"].startswith(f"El 200 de {año} venció el ") and v["enlace"] == f"/contabilidad#{año}/impuesto"
    cuentas.presentar_aparte(b, año, ["200"])
    assert not [v for v in ver(b, hoy=date(año + 1, 9, 1))["vencidos"] if v["aparte"] == ["200"]]


def test_marcar_desde_la_pantalla(b, pedir):  # noqa: F811
    codigo, r = pedir("POST", "/api/presentado", {"año": 2026, "claves": ["347"], "si": True})
    assert codigo == 200 and "plazos" in r and list(b.otros_presentados[2026]) == ["347"]
    assert pedir("POST", "/api/presentado", {"año": 2026, "claves": ["347"], "si": False})[0] == 200 and b.otros_presentados == {}
    for mal in ({"año": 2026, "claves": ["303"]}, {"año": 2026}, {"claves": ["347"]}, {"año": 2026, "claves": 3}):
        assert pedir("POST", "/api/presentado", mal)[0] == 400
    assert b.otros_presentados == {}


def test_el_proximo_plazo_del_tablero_es_lo_que_falta(copia, tmp_path):
    """Ya presentado el trimestre, el tablero seguía enseñándolo como lo próximo hasta su último día, y no lo del año, que faltaba."""
    b = copia("bar")
    for t in (1, 2, 3, 4):
        cuentas.presentar(b, 2026, t, con_390=True)
    d = Despacho(tmp_path / "despacho.json")
    d.alta("bar", b.carpeta)
    hoy = date(2027, 1, 25)
    assert d.tablero(hoy=hoy)[0]["proximo"]["modelos"] == ["190", "180"]
    cuentas.presentar_aparte(b, 2026, ["190", "180"])
    assert d.tablero(hoy=hoy)[0]["proximo"]["modelos"] == ["347"]


def test_un_aviso_y_una_factura_en_singular(b):  # noqa: F811
    r = {"plazos": [{"fecha": "2026-04-20", "modelos": ["303"], "importes": [], "t": 1, "antes": 1}], "pendiente": [], "vencidos": []}
    assert any("con 1 aviso de «Antes de presentar» sin resolver" in a["texto"] for a in alertas(b, hoy=date(2026, 4, 10), resumen=r))
    r = {"plazos": [{"fecha": "2026-04-20", "modelos": ["303"], "importes": [], "t": 1}], "vencidos": [],
         "pendiente": [{"n": 1, "texto": "facturas recibidas por revisar", "dicho": "1 factura recibida por revisar"}]}
    assert any("y hay 1 factura por revisar." in a["texto"] for a in alertas(b, hoy=date(2026, 4, 10), resumen=r))
    _pagada(b, emisor="Hornos Inventados SL", nif_emisor="B00000067")
    _en_la_hoja(b, 2026, tratos={"B00000067": {"iva": "", "gasto": "", "base": "", "concepto": "INV"}})
    assert _cierre(b)["Bienes de inversión dados de alta"]["detalle"] == "1 factura de un bien sin dar de alta (sin alta no se amortiza)"


def _cierre(b, año=2026):  # noqa: F811
    return {x["que"]: x for x in lista(b, año)}


def test_el_cierre_cuenta_lo_que_no_se_pudo_leer_y_lo_que_esta_sin_leer(b):  # noqa: F811
    """«Facturas del año revisadas: bien» con una que no se pudo leer (no tiene fecha: no se sabe de qué año es) y otra sin leer en la
    carpeta."""
    pan = {**BUENA, "fecha": "2026-02-10"}
    b.decidir(meter(b, "pan", pan), "aprobada", pan)
    assert _cierre(b)["Facturas del año revisadas"]["estado"] == "bien"
    meter(b, "ilegible", None)
    (b.carpeta / "nueva.pdf").write_bytes((b.carpeta / "pan.pdf").read_bytes() + b"\n%otra\n")
    x = _cierre(b)["Facturas del año revisadas"]
    assert (x["estado"], x["detalle"]) == ("falta", "1 por revisar; 1 sin leer en la carpeta")


def test_el_cierre_no_da_por_explicado_un_banco_sin_extracto(b):  # noqa: F811
    """«Movimientos del banco explicados: bien» sin haber metido ninguno."""
    que = "Movimientos del banco del año explicados"
    assert (_cierre(b)[que]["estado"], _cierre(b)[que]["detalle"]) == ("no_aplica", "no hay ningún extracto con movimientos de 2026")
    _extracto(b, "10/02/2026;CARGO RARO;-50,00")
    assert (_cierre(b)[que]["estado"], _cierre(b)[que]["detalle"]) == ("falta", "1 sin explicar")


def test_el_cierre_dice_si_no_se_puede_hacer_el_fichero_del_390(copia):
    """«390 preparado» salía siempre «bien», aunque al preparar el año no se pudiera hacer su fichero."""
    b = copia("bar")  # noqa: F811
    x = _cierre(b)["390 preparado"]
    assert x["estado"] == "falta" and "no se puede hacer su fichero: Falta el nombre ante Hacienda" in x["detalle"]
    cuentas.guardar_terceros(b, b.terceros["version"], b.terceros["provincias"], {"nombre": "Ficticio Gómez, Pedro"})
    assert _cierre(b)["390 preparado"]["estado"] == "bien"


def test_el_cierre_de_quien_lleva_el_sii_no_pide_el_390_ni_el_347(copia):
    """Con el SII no se presentan: el cierre daba el 390 por «preparado» y pedía datos para el fichero del 347."""
    b = copia("bar")  # noqa: F811
    _en_la_hoja(b, 2026, datos={"sii": "1"})
    x = _cierre(b)
    assert x["390 preparado"]["estado"] == x["347 listo para el fichero"]["estado"] == "no_aplica"
    assert "con el SII no se presenta" in x["390 preparado"]["detalle"]


def test_el_cierre_de_quien_solo_alquila_inmuebles_no_pide_el_390(copia):
    b = copia("bar")  # noqa: F811
    _en_la_hoja(b, 2026, datos={"epigrafe": "8612"})
    x = _cierre(b)["390 preparado"]
    assert x["estado"] == "no_aplica" and "solo alquila inmuebles urbanos" in x["detalle"]


def test_el_cierre_de_una_sociedad_nueva_no_pide_la_cifra_del_año_anterior(copia):
    """La de nueva creación tributa al 15 % sea cual sea su cifra de negocios (y la patrimonial, siempre al 25 %): salía un «falta» de un dato
    que no hace falta."""
    b = copia("sociedad_nueva")  # noqa: F811

    def pide():
        return [x["estado"] for x in lista(b, 2026) if "cifra de negocios del año anterior" in x["que"]]

    assert b.hoja(2026)["datos"]["nueva_creacion"] == "si" and pide() == []
    _en_la_hoja(b, 2026, datos={"nueva_creacion": ""})
    assert pide() == ["falta"]  # a las demás, sí


def test_el_cierre_mira_el_190_y_el_180(copia):
    """Sin el NIF de un trabajador, o sin los datos que Hacienda pide de cada uno, no se puede presentar el 190: la lista del cierre no lo
    nombraba siquiera."""
    from facturas.cuentas import anual, guardar_terceros
    from test_informativas import EMPLEADA, LOCAL

    b, que = copia("bar"), "190 y 180 listos para el fichero"  # noqa: F811
    x = _cierre(b)[que]  # solo de quién y cuántos datos: lo lee también el agente de IA
    assert x["estado"] == "falta" and "Nómina (6)" in x["detalle"] and "familiar" not in x["detalle"]
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Bar, Ana", "telefono": "600000000", "contacto": "Ana"},
                     perceptores={f["nif"]: EMPLEADA | LOCAL for f in anual(b, 2026)["190"]}, año=2026)
    assert (_cierre(b)[que]["estado"], _cierre(b)[que]["detalle"]) == ("bien", "")
    otros = b.hoja(2026)["otros"]
    _en_la_hoja(b, 2026, otros={t: [x | {"nif": ""} if x.get("retencion") else x for x in filas] for t, filas in otros.items()})
    assert (_cierre(b)[que]["estado"], _cierre(b)[que]["detalle"]) == ("falta", "Faltan datos de Nómina (1), Paga extra (1).")


def test_el_cierre_de_una_sociedad_dice_lo_mismo_que_el_deposito(copia):
    """Con el efectivo en negativo, o con la memoria escrita antes de que cambiaran las cuentas, el depósito no se deja hacer: el cierre decía
    «bien» en los dos puntos."""
    import re

    from facturas.deposito import borrador_memoria, con_su_borrador

    b = copia("sociedad_nueva")  # noqa: F811
    hoja, borrador = b.hoja(2026), borrador_memoria(b, 2026)
    completa = [[t, re.sub(r"\[[^]]*\]", "completado", x)] for t, x in borrador]
    b.guardar_hoja(2026, hoja | con_su_borrador(hoja, completa, borrador) | {"version": hoja["version"] + 1})
    x = _cierre(b)
    assert x["Memoria sin huecos"]["estado"] == x["Cuentas anuales que cuadran (anexo III)"]["estado"] == "bien"
    _extracto(b, "05/02/2026;TRASPASO RARO;-90000,00")  # la cuenta desde la que se pagó, sin su saldo de antes
    Propuestas(b).aceptar(_proponer(b, "ajuste", **SEGURO | {"apuntes": [{"cuenta": "629", "debe": 500}, {"cuenta": "410", "haber": 500}]})["id"], con_avisos=True)
    x = _cierre(b)
    assert x["Memoria sin huecos"]["estado"] == "falta" and "cifras que las cuentas ya no dicen" in x["Memoria sin huecos"]["detalle"]
    assert x["Cuentas anuales que cuadran (anexo III)"]["estado"] == "falta" and "negativas (12700)" in x["Cuentas anuales que cuadran (anexo III)"]["detalle"]


def test_la_apertura_solo_se_pide_a_quien_tiene_que_llevar_contabilidad(copia):
    """A un autónomo le bastan los libros registro, y la lista del cierre le decía que le faltaba «escribir la apertura o traer los saldos del otro programa»."""
    b = copia("taller")  # noqa: F811
    que = "Apertura del año"
    assert _cierre(b)[que]["estado"] == "no_aplica"
    _en_la_hoja(b, 2026, datos={"metodo_irpf": "normal"})  # art. 68.2 del Reglamento del IRPF: contabilidad del Código de Comercio
    assert _cierre(b)[que]["estado"] == "falta" and "trae los saldos del otro programa" in _cierre(b)[que]["detalle"]
    _en_la_hoja(b, 2026, datos={"actividad": "A05"})  # un profesional, no
    assert _cierre(b)[que]["estado"] == "no_aplica"
    b.guardar_hoja(2026, b.hoja(2026) | {"apertura": [{"cuenta": "572", "debe": "100", "haber": ""}, {"cuenta": "102", "debe": "", "haber": "100"}]})
    assert _cierre(b)[que]["estado"] == "bien"  # si la ha escrito, se mira


@pytest.mark.parametrize("perfil", ["bar", "sociedad", "comunidad", "recargo"])
def test_cada_punto_del_cierre_lleva_a_un_sitio_que_existe(copia, perfil):
    """Todos llevaban a la página, sin decir a qué parte. Y lo que hay que hacer fuera, que aquí no se puede comprobar, no es ni «bien» ni «falta»."""
    import re

    web = {x: (Path(cuentas.__file__).parent / "web" / f"{x}.html").read_text(encoding="utf-8") for x in ("anual", "contabilidad", "trimestre")}
    puntos = lista(copia(perfil), 2026)  # noqa: F811
    for x in puntos:
        if m := re.fullmatch(r"/(anual|contabilidad)#2026(?:/([\w-]+))?", x["donde"]):
            assert m[2] is None or f'data-cual="{m[2]}"' in web[m[1]] or m[2] == "86", x["donde"]  # 86: la casilla del 390, que pinta el guion
        elif m := re.fullmatch(r"/trimestre#2026/4(?:/(\w+)(?:-(\w+))?)?", x["donde"]):
            assert m[1] in (None, "tratos", "datos") and (m[2] is None or f'name="{m[2]}"' in web["trimestre"]), x["donde"]
        else:
            assert x["donde"] in ("/", "/banco", "/resumen") or x["donde"].startswith("/ayuda#"), x["donde"]
    saber = [x["que"] for x in puntos if x["estado"] == "saber"]
    assert saber == (["Con los socios y los administradores: lo que aquí no se hace", "Formular las cuentas", "Legalizar los libros", "Aprobar las cuentas", "Depositar las cuentas"]
                     if perfil == "sociedad" else [])


def test_el_cierre_no_pide_el_tipo_de_gasto_que_ya_tiene_una_factura_tardia(copia):
    """Una factura de diciembre que entra con los cuatro trimestres presentados va aparte (`tardios`): su proveedor, con el tipo puesto,
    salía en «Cada proveedor con su tipo de gasto» como si le faltara."""
    b = copia("bar")  # noqa: F811
    for t in (1, 2, 3, 4):
        cuentas.presentar(b, 2026, t)
    assert _cierre(b)["Cada proveedor con su tipo de gasto"]["estado"] == "bien"
    f = next(x for x in b.todas() if x["estado"] == "aprobada" and x["datos"]["iva"])
    tardia = f["datos"] | {"numero_factura": "TARDIA-1", "fecha": "2026-12-20"}
    b.decidir(meter(b, "tardia", {**BUENA, **tardia}), "aprobada", tardia)
    x = _cierre(b)["Cada proveedor con su tipo de gasto"]
    assert (x["estado"], x["detalle"]) == ("bien", "")


# --- las propuestas del agente ---


def _proponer(b, tipo, objetivo=None, **datos):  # noqa: F811
    return Propuestas(b).proponer(tipo, objetivo, datos, "por probar", "agente:x")


def _caducada(b, r):  # noqa: F811
    """Que la pantalla la enseñe como cambiada y que al aceptarla no haga nada."""
    p = Propuestas(b)
    assert next(x for x in p.ver("pendiente") if x["id"] == r["id"])["sigue_igual"] is False
    with pytest.raises(NoSePuede, match="caducada"):
        p.aceptar(r["id"], con_avisos=True)
    return True


SEGURO = {"año": 2026, "fecha": "2026-12-31", "concepto": "Periodificación del seguro",
          "apuntes": [{"cuenta": "480", "debe": 100, "haber": 0}, {"cuenta": "625", "debe": 0, "haber": 100}]}


def test_aceptar_una_peticion_al_cliente_no_caduca_las_demas(b):  # noqa: F811
    r1, r2 = (_proponer(b, "peticion_cliente", texto=x) for x in ("La factura de la luz de marzo", "El contrato del local"))
    p = Propuestas(b)
    assert p.aceptar(r1["id"]) == p.aceptar(r2["id"]) == {"hecho": True} and len(Portal(b).leer()["peticiones"]) == 2
    r3 = _proponer(b, "peticion_cliente", texto="Las nóminas de abril")
    Portal(b).pedir("Las nóminas de abril", "persona")  # la misma, pedida entretanto por una persona
    assert _caducada(b, r3)


def _pagada(b, numero="F-1", **mas):  # noqa: F811
    d = {**BUENA, "numero_factura": numero, **mas}
    i = meter(b, numero, d)
    b.decidir(i, "aprobada", d)
    return i


def test_unir_un_cargo_caduca_si_sus_facturas_ya_no_se_pueden_pagar(b):  # noqa: F811
    """Si antes de decidirla se apartaba la factura, aceptar daba un fallo del programa y la propuesta se quedaba pendiente para siempre; si
    la había pagado otro cargo, se aceptaba y el cargo quedaba explicado con 0,00 €."""
    i = _pagada(b)
    cargos = _extracto(b, "05/02/2026;ALGO RARO;-1100,00", "06/02/2026;OTRO PAGO;-1100,00")
    r = _proponer(b, "banco_unir", cargos["ALGO RARO"], facturas=[i])
    b.decidir(i, "apartada")
    assert _caducada(b, r)
    b.decidir(i, "aprobada", {**BUENA, "numero_factura": "F-1"})
    r = _proponer(b, "banco_unir", cargos["ALGO RARO"], facturas=[i])
    Banco(b).unir(cargos["OTRO PAGO"], [i])
    assert _caducada(b, r)


def test_dos_cargos_que_pagan_a_medias_la_misma_factura(b):  # noqa: F811
    """La primera mitad no hace caducar la propuesta de la segunda: a la factura aún le queda algo por pagar."""
    i = _pagada(b)
    cargos = _extracto(b, "05/02/2026;PAGO UNO;-550,00", "06/02/2026;PAGO DOS;-550,00")
    r1, r2 = (_proponer(b, "banco_unir", cargos[x], facturas=[i]) for x in ("PAGO UNO", "PAGO DOS"))
    p = Propuestas(b)
    assert p.aceptar(r1["id"], con_avisos=True) == p.aceptar(r2["id"], con_avisos=True) == {"hecho": True}
    assert Banco(b).ver()["facturas"][i]["falta"] == 0


def test_un_cargo_que_el_programa_ya_ha_explicado_de_otra_manera(b):  # noqa: F811
    """«No lleva factura», y antes de decidirla llega su factura y el programa los une solo: al aceptar, el cargo se quedaba sin ella."""
    i = _pagada(b, emisor="Lampisteria Inventada SL")
    b.decidir(i, "apartada")
    cargos = _extracto(b, "05/02/2026;RECIBO LAMPISTERIA INVENTADA;-1100,00")
    r = _proponer(b, "banco_sin_factura", cargos["RECIBO LAMPISTERIA INVENTADA"], gasto="")
    b.decidir(i, "aprobada", {**BUENA, "numero_factura": "F-1", "emisor": "Lampisteria Inventada SL"})
    assert Banco(b).ver()["movimientos"][0]["estado"] == "factura" and _caducada(b, r)


def test_las_propuestas_de_movimientos_iguales_siguen_valiendo_al_aceptar_una(b):  # noqa: F811
    """Al aceptar una, el programa aprende y explica solo los movimientos iguales. Lo propuesto para ellos sigue valiendo si dice lo mismo;
    si dice otra cosa, ha cambiado."""
    ids = [m["id"] for m in (_extracto(b, *(f"05/0{n}/2026;CUOTA RARA;-20,00" for n in range(2, 6))) and Banco(b).ver()["movimientos"])]
    iguales = [_proponer(b, "banco_sin_factura", i, gasto="G45") for i in ids[:3]]
    otra = _proponer(b, "banco_sin_factura", ids[3], gasto="prestamo")
    assert [Propuestas(b).aceptar(r["id"]) for r in iguales] == [{"hecho": True}] * 3 and _caducada(b, otra)


def _bien(b, factura):  # noqa: F811
    return _proponer(b, "bien_alta", nombre="Horno", clase="maquinaria", fecha="2026-02-15", factura=factura)


def test_el_alta_de_un_bien_caduca_si_cambia_su_factura(b):  # noqa: F811
    """La factura se apartaba antes de decidir y el bien se daba de alta igual: se amortizaba algo que no se había comprado."""
    i = _pagada(b, emisor="Hornos Inventados SL", nif_emisor="B00000067")
    r = _bien(b, i)
    b.decidir(i, "apartada")
    assert _caducada(b, r) and b.bienes["lista"] == []


def test_un_bien_no_cuenta_dos_veces_si_su_factura_deja_de_ser_de_inversion(b):  # noqa: F811
    """Propuesta con el proveedor ya marcado «bien de inversión»: si alguien le cambiaba el tipo antes de aceptarla, su factura contaba
    entera como gasto y además se amortizaba. En cambio, que se marque así entretanto (es lo mismo que haría al aceptarla) no la caduca."""
    i = _pagada(b, emisor="Hornos Inventados SL", nif_emisor="B00000067")
    trato = {"iva": "", "gasto": "", "base": ""}
    _en_la_hoja(b, 2026, tratos={"B00000067": trato | {"concepto": "INV"}})
    r = _bien(b, i)
    _en_la_hoja(b, 2026, tratos={"B00000067": trato | {"concepto": "G23"}})
    assert _caducada(b, r)
    r = _bien(b, i)
    _en_la_hoja(b, 2026, tratos={"B00000067": trato | {"concepto": "INV"}})
    assert Propuestas(b).aceptar(r["id"], con_avisos=True) == {"hecho": True} and len(b.bienes["lista"]) == 1


def test_los_avisos_de_una_propuesta_para_los_libros_son_los_de_ahora(b):  # noqa: F811
    """Se guardaban al proponer: con el trimestre presentado entretanto, se aceptaba sin decir que cambiaba algo ya presentado."""
    _pagada(b, emisor="Hornos Inventados SL", nif_emisor="B00000067")
    r = _proponer(b, "tipo_proveedor", año=2026, nif="B00000067", concepto="G01")
    p = Propuestas(b)
    assert r["avisos"] == p.ver("pendiente")[0]["avisos"] == []
    cuentas.presentar(b, 2026, 1)
    assert "Hay trimestres presentados (1T)" in p.ver("pendiente")[0]["avisos"][0]
    assert "avisos" in p.aceptar(r["id"]) and p.aceptar(r["id"], con_avisos=True) == {"hecho": True}


def test_el_mismo_ajuste_no_se_apunta_dos_veces(copia):
    b = copia("sociedad_reservas")  # noqa: F811
    antes = len(b.hoja(2026).get("ajustes") or [])
    assert Propuestas(b).aceptar(_proponer(b, "ajuste", **SEGURO)["id"], con_avisos=True) == {"hecho": True}
    for fecha in ("2026-12-31", "31/12/2026"):
        with pytest.raises(NoSePuede, match="ya está apuntado en la contabilidad"):
            _proponer(b, "ajuste", **SEGURO | {"fecha": fecha})
    assert len(b.hoja(2026)["ajustes"]) == antes + 1


def test_una_propuesta_que_ya_no_se_puede_mirar_no_tapa_a_las_demas(copia):
    """Con una de la memoria pendiente y el cliente dejando de ser sociedad, «Propuestas» y «Para decidir» no se abrían, y no había forma
    de quitarla: al aceptarla fallaba igual."""
    from facturas.para_decidir import ver as para_decidir

    b = copia("sociedad_reservas")  # noqa: F811
    r = _proponer(b, "memoria", año=2026, apartado="13. Otra información", texto="Texto inventado para probar el apartado.")
    _proponer(b, "peticion_cliente", texto="El contrato del local")
    _en_la_hoja(b, 2026, datos={"forma": ""})
    assert [x["sigue_igual"] for x in Propuestas(b).ver("pendiente")] == [True, False]
    assert para_decidir(b, hoy=date(2026, 4, 1))["cosas"] and _caducada(b, r)


def test_proponer_espera_a_que_acabe_la_que_se_esta_aceptando(b):  # noqa: F811
    """El agente proponía otra cosa sobre la misma factura justo mientras una persona aceptaba la primera: quedaba apartada y su propuesta,
    como «retirada (sustituida por otra)»; y la segunda, pendiente sobre una factura ya decidida."""
    i, sale = meter(b, "dudosa", {**BUENA, "total": 7}), []
    r = _proponer(b, "factura_apartar", i)

    def otra():
        try:
            sale.append(_proponer(b, "factura_apartar", i))
        except NoSePuede as e:
            sale.append(str(e))

    hilo = threading.Thread(target=otra)

    def mientras():  # justo antes de aplicarla
        hilo.start()
        hilo.join(0.3)

    assert Propuestas(b).aceptar(r["id"], antes=mientras) == {"hecho": True}
    hilo.join(10)
    assert [(x["id"], x["estado"]) for x in Propuestas(b).ver()] == [(r["id"], "aceptada")] and "solo se proponen las que están por revisar" in sale[0]


def test_un_ajuste_con_un_dia_que_no_existe(copia):
    """Se aceptaba el 31 de febrero, y desde entonces la contabilidad no se podía exportar."""
    b = copia("sociedad_reservas")  # noqa: F811
    for dia in ("2026-02-31", "2026-13-45", "2025-12-31", ""):
        with pytest.raises(NoSePuede, match="un día del año"):
            _proponer(b, "ajuste", **SEGURO | {"fecha": dia})


def test_un_texto_con_un_caracter_de_control_no_estropea_los_libros(copia):
    """Los textos copiados de un PDF traen caracteres que no se ven y que un Excel no admite: con uno en un gasto aceptado, ya no se podían
    preparar los libros del trimestre; con uno en un ajuste, ni exportar la contabilidad."""
    from facturas import enlace

    b = copia("sociedad_reservas")  # noqa: F811
    p = Propuestas(b)
    p.aceptar(_proponer(b, "ajuste", **SEGURO | {"concepto": "Periodi\x0bficación"})["id"], con_avisos=True)
    p.aceptar(_proponer(b, "gasto_sin_factura", fecha="2026-02-10", concepto="G45", nombre="Seguro\x0b del local", importe=294)["id"], con_avisos=True)
    assert enlace.exportar(b, 2026, "excel", 8) and cuentas.ficheros(b, 2026, 1)[1]
    assert b.hoja(2026)["ajustes"][-1]["concepto"] == "Periodi ficación" and b.hoja(2026)["otros"]["1"][-1]["nombre"] == "Seguro  del local"


def test_un_dato_del_año_que_llega_como_numero(copia):
    """Una plantilla media de 2.125 personas (el número 2,125) se guardaba «2.125», que escrito son dos mil ciento veinticinco."""
    from facturas.apuntes import leer

    b = copia("sociedad_reservas")  # noqa: F811
    p = Propuestas(b)
    for campo, valor, escrito, leido in (("plantilla", 2.125, "2,125", 2.13), ("capital", 3006, "3006", 3006), ("donativos", 1234.5, "1234,5", 1234.5)):
        p.aceptar(_proponer(b, "dato_anio", año=2026, campo=campo, valor=valor)["id"], con_avisos=True)
        assert (b.hoja(2026)["datos"][campo], leer(b.hoja(2026), 2026)[3][campo]) == (escrito, leido)
    p.aceptar(_proponer(b, "dato_anio", año=2026, campo="constitucion", valor="15/01/2020")["id"], con_avisos=True)
    assert b.hoja(2026)["datos"]["constitucion"] == "2020-01-15"


def test_la_pantalla_de_propuestas_enseña_la_cuota_y_las_dos_columnas_del_asiento(tmp_path):
    """Si el agente cambiaba solo la cuota del IVA, la línea salía sin marcar (se veían base y tipo): se aceptaba sin haberlo visto. Y de una
    línea de un asiento con debe y haber solo se veía el debe."""
    linea = {"tipo": 10, "base": 155.5, "cuota": 15.55}
    antes = {"emisor": "Bar", "iva": [linea, {"tipo": 21, "base": 1}]}  # la segunda, de una lectura vieja, sin cuota
    propuestas = [{"tipo": "factura_aprobar", "objetivo": "x", "datos": {"antes": antes, "datos": {**antes, "iva": [linea | {"cuota": 55.55}, antes["iva"][1]]}}},
                  {"tipo": "ajuste", "datos": {"fila": {"fecha": "2026-12-31", "concepto": "Ajuste"},
                                               "lineas": [{"cuenta": "480", "nombre": "Gastos anticipados", "debe": 100, "haber": 40}]}}]
    factura, ajuste = _pagina(tmp_path, "propuestas.js", {"propuestas": []}, f"""
  const plano = x => typeof x !== 'object' ? String(x) : ['del', 'mark'].includes(x.tipo) ? `[${{x.tipo}} ${{x.hijos.map(plano).join('')}}]` : x.hijos.map(plano).join('');
  return {json.dumps(propuestas)}.map(p => {{ mundo.una = p; return plano(vm.runInContext('detallePropuesta(una)', mundo)); }});""")
    assert "[del 155.50 al 10 % (cuota 15.55) + 1.00 al 21 % (cuota 0.00)] → [mark 155.50 al 10 % (cuota 55.55) + 1.00 al 21 % (cuota 0.00)]" in factura
    assert "480 Gastos anticipados: debe 100.00 € y haber 40.00 €" in ajuste


def test_sin_ninguna_propuesta_se_dice_que_es_esa_pantalla(tmp_path):
    """Quien no tiene ningún agente veía «No hay nada por decidir», sin más."""
    dice = """const p = ids['ayuda']; return [p.textContent, p.hijos.filter(x => x.href).map(x => [x.href, x.hijos[0]])];"""
    texto, enlaces = _pagina(tmp_path, "propuestas.js", {"propuestas": []}, dice)
    assert "si hay uno conectado" in texto and enlaces == [["/ayuda#despacho", "Cómo se conecta uno"]]
    una = {"id": 1, "tipo": "peticion_cliente", "que": "Petición", "estado": "aceptada", "datos": {"texto": "x"}, "motivo": "x", "quien": "agente:x", "creada": "2026-02-02", "sigue_igual": True}
    assert _pagina(tmp_path, "propuestas.js", {"propuestas": [una]}, dice) == ["No hay nada por decidir.", []]


def test_al_decidir_una_propuesta_no_se_pierde_la_nota_de_otra(tmp_path):
    """La razón de un rechazo, a medio escribir, se borraba al aceptar otra: se repintaba la lista."""
    dos = [{"id": n, "tipo": "peticion_cliente", "que": "Petición", "estado": "pendiente", "datos": {"texto": "La escritura"}, "motivo": "Falta", "quien": "agente:x",
            "creada": "2026-02-02", "sigue_igual": True, "avisos": []} for n in (2, 1)]
    assert _pagina(tmp_path, "propuestas.js", {"propuestas": dos}, """
  const notas = () => ids['lista-propuestas'].querySelectorAll('input');
  notas()[0].value = 'Ya la mandó por correo';
  notas()[0].oninput?.();
  ids['lista-propuestas'].querySelectorAll('button').filter(b => b.hijos[0] === 'Aceptar')[1].onclick();
  await espera();
  return [pedido, notas().map(x => x.value)];""") == [[["propuestas/aceptar", {"id": 1}]], ["Ya la mandó por correo", ""]]


# --- el agente (MCP) ---


def _llamar(d, herramienta, **args):
    """(si es un error, el texto o el resultado) de una herramienta del agente."""
    r = Servidor(d).atender({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": herramienta, "arguments": args}})
    if "error" in r:
        return True, r["error"]["message"]
    texto = r["result"]["content"][0]["text"]
    return r["result"]["isError"], texto if r["result"]["isError"] else json.loads(texto)


def test_lo_que_manda_mal_el_agente_se_contesta_con_su_error(h):  # noqa: F811
    """Una fecha del año 9999, una que no lo es o un importe desorbitado acababan en «Fallo del programa», que el agente no puede corregir; y
    con un límite de -1 salían todas las facturas menos la última."""
    bien = {"cliente": "bar", "motivo": "por probar"}
    gasto = bien | {"accion": "gasto_sin_factura", "fecha": "2026-02-10", "concepto": "G45", "nombre": "Seguro", "importe": 10}
    for herramienta, args, texto in (
        ("resumen_cliente", {"cliente": "bar", "fecha": "9999-12-31"}, "La fecha va de"),
        ("para_decidir", {"cliente": "bar", "fecha": "0001-01-01"}, "La fecha va de"),
        ("tablero", {"fecha": "9999-12-31"}, "La fecha va de"),
        ("proponer_libros", gasto | {"fecha": "2026-ab-cd"}, "La fecha del gasto"),
        ("proponer_libros", gasto | {"fecha": "2026-02-31"}, "La fecha del gasto"),
        ("proponer_libros", gasto | {"importe": 1e308}, "no puede ser un importe"),
        ("proponer_ajuste", bien | SEGURO | {"apuntes": [{"cuenta": "480", "debe": 1e308}, {"cuenta": "625", "haber": 1e308}]}, "no puede ser un importe"),
        ("proponer_ajuste", bien | SEGURO | {"apuntes": [{"cuenta": "480", "debe": 10**400}, {"cuenta": "625", "haber": 10**400}]}, "no puede ser un importe"),
        ("facturas", {"cliente": "bar", "limite": -1}, "va de 1 a 500"),
        ("facturas", {"cliente": "bar", "limite": 0}, "va de 1 a 500"),
        ("borrador_trimestre", {"cliente": "bar", "año": 2026, "trimestre": 5}, "el trimestre de 1 a 4"),
    ):
        error, r = _llamar(h.d, herramienta, **args)
        assert error and texto in r, (herramienta, args, r)
    assert not _llamar(h.d, "resumen_cliente", cliente="bar", fecha="2026-04-01")[0]
    assert not _llamar(h.d, "facturas", cliente="bar", limite=500)[0] and not _llamar(h.d, "proponer_libros", **gasto)[0]


def test_el_registro_no_guarda_textos_enteros_del_agente(h):  # noqa: F811
    """Un identificador de conversación (o una clave de cliente) de cien mil letras se guardaba entero en cada línea del registro."""
    _llamar(h.d, "retirar_propuesta", cliente="bar", id=1)
    _llamar(h.d, "proponer_peticion", cliente="bar", texto="El contrato", motivo="falta", conversacion="x" * 100_000)
    _llamar(h.d, "facturas", cliente="y" * 100_000)
    lineas = h.d.registro.read_text().splitlines()
    assert len(lineas) >= 3 and max(map(len, lineas)) < 600 and json.loads(lineas[-1])["cliente"] == "y" * 60


# --- lo que estaba fuera de los ficheros del despacho ---


def test_la_carpeta_del_propio_despacho_solo_la_abre_un_titular(h):  # noqa: F811
    """Con usuarios, la carpeta del despacho (los honorarios, las cuentas y los mandatos de todos los clientes, y emitir) la abre cualquiera:
    no es de un cliente, y por eso no se pregunta quién es."""
    from facturas.__main__ import _quien_abre
    from facturas.lanzador import Lanzador

    h.d.alta_usuario("eva", "Eva", "titular")
    h.d.alta_usuario("luis", "Luis", "consulta", ["bar"])
    propia, puerta = h.propia().carpeta, Lanzador(h.d.fichero)
    for quien, dice in (("luis", "titular"), ("nadie", "Elige antes quién eres")):  # la puerta, antes que nada, pide que sea alguien de la lista
        with pytest.raises(SystemExit, match="titular"):
            _quien_abre(argparse.Namespace(despacho=h.d.fichero, carpeta=propia, usuario=quien))
        with pytest.raises(ValueError, match=dice):
            puerta.abrir(propia, usuario=quien)
    assert _quien_abre(argparse.Namespace(despacho=h.d.fichero, carpeta=propia, usuario="eva"))[:2] == ("eva", False)
    assert h.d.quien_abre(propia, "eva")[:2] == ("eva", False)


def test_la_orden_de_abonar_sin_fecha_quita_el_abono(h):  # noqa: F811
    import sys

    _domiciliar(h, ["2026-01"], date(2026, 2, 1))
    r = h.remesar("2026-02-05", date(2026, 2, 1))
    h.abonar(r["id"], "2026-02-05")
    subprocess.run([sys.executable, "-m", "facturas", "despacho", "honorarios", "abonar", "--remesa", r["id"], "--despacho", str(h.d.fichero)], check=True, timeout=60)
    assert h._todo()["remesas"][0]["abonada"] == ""


def test_un_ajuste_escrito_a_mano_con_un_dia_que_no_existe():
    from facturas.partidas import leer_ajustes

    fila = {"fecha": "2026-02-31", "concepto": "Ajuste", "apuntes": [{"cuenta": "480", "debe": "100", "haber": ""}, {"cuenta": "625", "debe": "", "haber": "100"}]}
    assert leer_ajustes([fila], 2026)[0] == [] and leer_ajustes([fila | {"fecha": "2026-02-28"}], 2026)[1] == []


@pytest.mark.parametrize("debe, haber", [("480", "625"), ("705", "485"), ("694", "490"), ("662", "527")])
def test_los_ajustes_corrientes_de_un_cierre_cuadran_en_las_cuentas_anuales(copia, debe, haber):
    """Un seguro pagado por adelantado, un ingreso anticipado, un cliente que no va a pagar o unos intereses devengados: el activo dejaba de
    ser igual al pasivo, y sin eso no hay depósito."""
    from facturas.cuentas_anuales import preparar

    b = copia("sociedad_reservas")  # noqa: F811
    p = Propuestas(b)
    p.aceptar(_proponer(b, "ajuste", **SEGURO | {"apuntes": [{"cuenta": debe, "debe": 100}, {"cuenta": haber, "haber": 100}]})["id"], con_avisos=True)
    ca = preparar(b, 2026)
    assert ca["errores"] == [] and not any("sin casilla" in x for x in ca["avisos"])


def test_los_excel_admiten_cualquier_nombre_de_proveedor(b):  # noqa: F811
    """Con un carácter de control en el nombre de un proveedor aprobado ya no se podía preparar ni el trimestre, ni el año, ni la
    contabilidad; y «=1+1» entraba en ellos como una fórmula."""
    import openpyxl

    from facturas import enlace
    from facturas.partidas import llevar
    from facturas.partidas_excel import excel

    for i, nombre in enumerate(("Bar\x0bInventado SL", "=1+1")):
        _pagada(b, f"F-{i}", emisor=nombre)
    diario = b.carpeta / "contabilidad.xlsx"
    excel(diario, llevar(b, 2026))
    trimestre = [f for f in cuentas.ficheros(b, 2026, 1)[1] if str(f).endswith(".xlsx") and "RECIBIDAS" in openpyxl.load_workbook(f).sheetnames]
    assert trimestre
    for f in (*trimestre, cuentas.ficheros_anual(b, 2026)[1], enlace.exportar(b, 2026, "excel", 8)[0], diario):
        celdas = [c for ws in openpyxl.load_workbook(f) for fila in ws.iter_rows() for c in fila]
        assert any("Bar Inventado SL" in str(c.value) for c in celdas) and any("=1+1" in str(c.value) for c in celdas), f
        assert not any(c.data_type == "f" for c in celdas), f


def _pantalla(b, **k):  # noqa: F811
    """(pedir(ruta) → JSON, cerrar) de la pantalla abierta en esa carpeta."""
    import http.client

    from facturas.pantalla import servidor

    s = servidor(b, 0, **k)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(ruta):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("GET", ruta, headers={"X-Facturas": "1"})
        return json.loads(c.getresponse().read())

    return pedir, lambda: (s.shutdown(), s.server_close())


def test_quien_solo_consulta_no_cambia_nada_al_mirar_el_portal(b):  # noqa: F811
    p = Portal(b)
    p.pedir("Nos falta la factura de Ejemplo SL de febrero.", "persona", "mes:B12345674:2026:2")
    _pagada(b)
    antes = p.f.read_bytes()
    pedir, cerrar = _pantalla(b, persona="luis", solo_ver=True)
    try:
        assert pedir("/api/portal")["peticiones"] and p.f.read_bytes() == antes
    finally:
        cerrar()


def test_los_honorarios_del_despacho_con_que_se_abrio_la_pantalla(h, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FACTURAS_DESPACHO", str(tmp_path / "otro" / "despacho.json"))
    pedir, cerrar = _pantalla(h.propia(), despacho=h.d.fichero)
    try:
        assert pedir("/api/perfil")["honorarios"] is True and pedir("/api/honorarios")["propia"]
    finally:
        cerrar()


def test_para_decidir_dice_303_de_marzo(copia):
    from facturas.para_decidir import ver as para_decidir

    b = copia("bar")  # noqa: F811
    _en_la_hoja(b, 2026, datos={"sii": "1"})
    titulos = [c["titulo"] for c in para_decidir(b, hoy=date(2026, 4, 5))["cosas"]]
    assert any(x.startswith("303 de marzo: hasta el 30/04/2026") for x in titulos) and any("del 1T de 2026" in x for x in titulos)
