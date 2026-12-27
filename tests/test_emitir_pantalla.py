"""La pantalla de «Emitir» con su página y su guion de verdad, hablando con el programa: en node y sin navegador, con lo justo de una página (elementos,
selectores y sucesos). Lo que hace quien la usa se escribe en JavaScript: `pulsa`, `pon` y `espera`."""
import json
import shutil
import subprocess
import threading
from datetime import date, timedelta

import pytest

from facturas.emitir import Emision
from facturas.pantalla import WEB, servidor
from facturas.presupuestos import Presupuestos
from tests.test_pantalla import b  # noqa: F401 (molde)

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar la página")

PAGINA = r"""
const fs = require('fs'), path = require('path'), vm = require('vm');
const [, , web, base, caso] = process.argv;
const de = (n, k) => k.startsWith('data-') ? n.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] : ['id', 'name'].includes(k) ? n[k] || undefined : n.attrs[k];
const TROZOS = /#[\w-]+|\.[\w-]+|\[[^\]]+\]|:checked|:not\([^)]*\)/g;
function es(n, s) {  // un selector sin espacios
  const tag = (s.match(/^[a-z]\w*/i) || [''])[0];
  return (!tag || tag === n.tag) && (s.slice(tag.length).match(TROZOS) || []).every(p => {
    if (p[0] === '#') return n.id === p.slice(1);
    if (p[0] === '.') return n.clases.has(p.slice(1));
    if (p === ':checked') return n.checked;
    if (p.startsWith(':not(')) return !es(n, p.slice(5, -1));
    const [, k, , v] = p.match(/^\[([\w-]+)(="?([^"\]]*)"?)?\]$/);
    return v === undefined ? de(n, k) !== undefined : String(de(n, k)) === v;
  });
}
const casa = (n, selector) => selector.split(',').some(s => {
  const partes = s.trim().split(/\s+/);
  if (!es(n, partes.pop())) return false;
  let p = n.parentNode;
  for (const x of partes.reverse()) {
    while (p && !es(p, x)) p = p.parentNode;
    if (!p) return false;
    p = p.parentNode;
  }
  return true;
});
class Nodo {
  constructor(tag) { Object.assign(this, { tag, nodos: [], parentNode: null, attrs: {}, dataset: {}, clases: new Set(), oyentes: {}, id: '', name: '', type: tag === 'button' ? 'submit' : '', hidden: false, disabled: false, checked: false, suyo: undefined }); }
  get classList() { return { add: c => this.clases.add(c), remove: c => this.clases.delete(c), contains: c => this.clases.has(c) }; }
  set className(v) { this.clases = new Set(v.split(' ')); }
  get children() { return this.nodos.filter(x => x instanceof Nodo); }
  get lastElementChild() { return this.children.at(-1) || null; }
  get lastChild() { return this.nodos.at(-1) || null; }
  get nextElementSibling() { const h = this.parentNode.children; return h[h.indexOf(this) + 1] || null; }
  get tHead() { return this.children.find(x => x.tag === 'thead'); }
  get options() { return this.querySelectorAll('option'); }
  get dentro() { return this.children.flatMap(x => [x, ...x.dentro]); }
  get textContent() { return this.nodos.map(x => x instanceof Nodo ? x.textContent : x).join(''); }
  set textContent(v) { this.nodos = [String(v)]; }
  get offsetParent() { let n = this; while (n && !n.hidden) n = n.parentNode; return n ? null : this.parentNode; }
  // un desplegable vale lo elegido; sin elegir, lo primero; y si se le pone algo que no tiene, nada
  get value() { return this.tag === 'select' ? this.suyo === undefined ? (this.options[0] || { value: '' }).value : this.suyo : this.suyo ?? (this.tag === 'option' ? this.textContent : ''); }
  set value(v) { this.suyo = this.tag === 'select' && !this.options.some(o => o.value === String(v)) ? '' : String(v); }
  quitar() { if (this.parentNode) this.parentNode.nodos = this.parentNode.nodos.filter(x => x !== this); this.parentNode = null; }
  meter(donde, xs) { for (const x of xs) if (x instanceof Nodo) { x.quitar(); x.parentNode = this; } this.nodos.splice(donde ?? this.nodos.length, 0, ...xs.map(x => x instanceof Nodo ? x : String(x))); }
  append(...xs) { this.meter(null, xs); }
  after(...xs) { this.parentNode.meter(this.parentNode.nodos.indexOf(this) + 1, xs); }
  remove() { this.quitar(); }
  replaceWith(...xs) { this.after(...xs); this.quitar(); }
  replaceChildren(...xs) { for (const x of this.children) x.parentNode = null; this.nodos = []; if (this.tag === 'select') this.suyo = undefined; this.meter(null, xs); }
  querySelectorAll(s) { return this.dentro.filter(x => casa(x, s)); }
  querySelector(s) { return this.querySelectorAll(s)[0] || null; }
  matches(s) { return casa(this, s); }
  closest(s) { let n = this; while (n && !casa(n, s)) n = n.parentNode; return n; }
  contains(x) { while (x && x !== this) x = x.parentNode; return Boolean(x); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(que, f) { (this.oyentes[que] ??= []).push(f); }
  focus() { document.activeElement = this; }
  blur() { document.activeElement = document.body; }
  select() {}
  scrollIntoView() {}
  reset() { for (const x of this.querySelectorAll('input, select, textarea')) { x.suyo = x.attrs.value; x.checked = 'checked' in x.attrs; } }
  click() { return pulsa(this); }
}
// `formulario.nombre` es la casilla que se llama así; si algo más tiene ese nombre o ese `id`, una lista, que no vale nada
const formulario = f => new Proxy(f, { set: (t, k, v) => { t[k] = v; return true; }, get: (t, k) => {
  if (k in t || typeof k === 'symbol') return typeof t[k] === 'function' ? t[k].bind(t) : t[k];
  const hay = t.querySelectorAll('input, select, textarea, button, fieldset').filter(x => x.name === k || x.id === k);
  return hay.length > 1 ? { lista: hay } : hay[0];
} });
const ver = n => n && n.tag === 'form' ? formulario(n) : n || null;
const raiz = new Nodo('html');
let en = raiz;
for (const [, cierra, tag, atributos, texto] of fs.readFileSync(path.join(web, 'emitir.html'), 'utf8').replace(/<!--.*?-->|<!doctype html>/gs, '').matchAll(/<(\/?)([a-z][\w-]*)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*>|([^<]+)/gi)) {
  if (texto !== undefined) { if (texto.trim()) en.append(texto); continue; }
  if (cierra) { while (en.tag !== tag) en = en.parentNode; en = en.parentNode; continue; }
  const n = new Nodo(tag);
  for (const [, k, , v = ''] of atributos.matchAll(/([\w-]+)(="([^"]*)")?/g)) {
    n.attrs[k] = v;
    if (k.startsWith('data-')) n.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = v;
    else if (k === 'class') n.className = v;
    else if (['hidden', 'checked', 'disabled'].includes(k)) n[k] = true;
    else if (['id', 'name', 'type'].includes(k)) n[k] = v;
    else if (k === 'value') n.suyo = v;
  }
  en.append(n);
  if (!['input', 'br', 'meta', 'link', 'img'].includes(tag)) en = n;
}
const document = { activeElement: null, body: raiz.querySelector('body'), documentElement: raiz, hidden: false, createElement: t => new Nodo(t), addEventListener() {}, getElementById: id => ver(raiz.dentro.find(x => x.id === id)),
  querySelector: s => raiz.querySelector(s) };
document.activeElement = document.body;
raiz.dataset.nivel = 'profesional';
// un suceso sube desde donde pasa; se espera a lo que hagan todos los que lo oyen
function suceso(n, type, mas = {}) {
  const e = { type, target: n, defaultPrevented: false, isComposing: false, preventDefault() { this.defaultPrevented = true; }, ...mas }, hacen = [];
  for (let x = n; x; x = x.parentNode) for (const f of [x['on' + type], ...(x.oyentes[type] || [])]) if (f) hacen.push(f(e));
  return Promise.all(hacen);
}
// lo que hace una persona: pulsar (lo apagado o lo que no se ve, no hace nada) y escribir en una casilla y salir de ella
async function pulsa(n) {
  if (!n) throw new Error('eso no está en la página');
  if (n.disabled || !n.offsetParent) return false;
  n.focus();
  if (n.type === 'checkbox') { n.checked = !n.checked; await suceso(n, 'input'); await suceso(n, 'change'); return true; }
  const f = n.type === 'submit' && n.closest('form');
  await (f ? suceso(f, 'submit') : suceso(n, 'click'));
  return true;
}
async function pon(n, v) {
  if (!n || !n.offsetParent) throw new Error(`esa casilla no se ve: ${n && (n.name || n.dataset.k)}`);
  n.focus();
  n.value = v;
  await suceso(n, 'input');
  await suceso(n, 'change');
  await suceso(n, 'focusout');
}
const guardado = new Map(), avisos = [], pedido = [];  // `avisos`: lo que dice abajo; `pedido`: lo que se le manda al programa
const PRISA = 20;  // las esperas de la página, más cortas
const espera = (ms = 0) => new Promise(r => setTimeout(r, ms / PRISA));
const mundo = { document, location: { hash: '' }, navigator: {}, addEventListener() {}, clearTimeout, setInterval() {}, URL, File, Blob, console, raiz, pulsa, pon, suceso, espera, avisos, pedido,
  setTimeout: (f, ms) => setTimeout(f, (ms || 0) / PRISA), avisar: t => { avisos.push(t); }, perfil: async () => ({}), irACasilla() {},
  sessionStorage: { getItem: k => guardado.get(k) ?? null, setItem: (k, v) => { guardado.set(k, v); }, removeItem: k => { guardado.delete(k); } },
  fetch: (ruta, o) => { if (o) pedido.push(ruta.replace('/api/emitir/', '')); return fetch(base + ruta, o); } };
vm.createContext(mundo);
const comun = fs.readFileSync(path.join(web, 'comun.js'), 'utf8');
for (const n of ['$', 'euros', 'fecha', 'elDia', 'momento', 'cuantos', 'NOMBRES_LLANOS', 'conSuNombre', 'nodo', 'frase', 'yaEsta', 'pedir', 'redondo', 'centimos', 'exacto', 'cantidad', 'escribirImporte', 'LLANOS', 'GRAVEDAD', 'avisoLi', 'irAhi', 'sinTildes']) {
  const x = n.replace('$', '\\$');
  vm.runInContext((comun.match(new RegExp(`^(?:async )?function ${x}\\(.*?^}\\n`, 'ms')) || comun.match(new RegExp(`^(?:const|let) ${x} = .*$`, 'm')))[0], mundo);
}
vm.runInContext(fs.readFileSync(path.join(web, 'emitir.js'), 'utf8'), mundo);
vm.runInContext(`
const casilla = (k, n = 0) => $('lineas').children[n].querySelector('[data-k="' + k + '"]');
const boton = (caja, texto) => $(caja).querySelectorAll('button').find(b => b.textContent.startsWith(texto) && b.offsetParent);
async function linea_(concepto, precio, tipo, n = 0) { await pon(casilla('concepto', n), concepto); await pon(casilla('precio', n), precio); if (tipo) await pon(casilla('tipo', n), tipo); }
`, mundo);
(async () => {
  for (let i = 0; i < 2000 && !raiz.querySelector('#lineas').children.length; i++) await new Promise(r => setTimeout(r, 10));  // hasta que llegan los datos
  if (avisos.length) throw new Error(`la página no se ha abierto: ${avisos}`);
  const sale = await vm.runInContext(`(async () => {${caso}\n})()`, mundo);
  console.log(JSON.stringify(sale ?? null));
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


@pytest.fixture
def pagina(b, tmp_path):  # noqa: F811
    """`pagina(caso)`: abre la página de «Emitir» de la carpeta `b`, hace lo que diga `caso` y devuelve lo que devuelva."""
    Emision(b).ajustes = {"direccion": "Calle Inventada, 1, 28001 Madrid"}
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    guion = tmp_path / "pagina-emitir.js"
    guion.write_text(PAGINA, encoding="utf-8")

    def hacer(caso):
        r = subprocess.run(["node", str(guion), str(WEB), f"http://127.0.0.1:{s.server_port}", caso], capture_output=True, text=True, timeout=60, check=False)
        assert r.returncode == 0, r.stderr[-3000:]
        return json.loads(r.stdout)
    yield hacer
    s.shutdown()
    s.server_close()


def test_un_doble_clic_no_guarda_dos_presupuestos(pagina, b):  # noqa: F811
    """El botón solo se apagaba al emitir: con un doble clic en «Guardar el presupuesto» salían dos, y dos facturas que se repiten."""
    r = pagina("""
  await pon($('nueva').tipo, 'F1');
  await pon($('nueva').nombre, 'Ana Inventada');
  await linea_('Diseño', '100');
  await pulsa($('presupuestar'));
  await pon($('nueva').validez, '2031-06-30');
  await Promise.all([pulsa($('emitirla')), pulsa($('emitirla'))]);
  return [d.presupuestos.map(x => [x.cliente, x.total, x.validez]), $('titulo').textContent, avisos];""")
    assert r == [[["Ana Inventada", 121, "2031-06-30"]], "Nueva factura", ["Guardado el presupuesto P%d-00001." % date.today().year]]
    assert [x["validez"] for x in Presupuestos(b).todos()] == ["2031-06-30"]


HOY = date.today()  # la página emite con la fecha de hoy
ZUMOS = {"nombre": "Zumos Imaginarios SL", "nif": "B00000018", "direccion": "Calle Falsa 1, 28001 Madrid"}
TIENDA = {"nombre": "Tienda Inventada", "nif": "00000023T", "direccion": "Calle Falsa 2, 28002 Madrid", "recargo": True}
UNA = [{"concepto": "Diseño", "precio": 100, "tipo": 21}]


def _ventas(b, *filas):  # noqa: F811
    """Escribe en «Ingresos» esas ventas, como si vinieran del libro de otro programa."""
    vacia, por = dict.fromkeys(("fecha", "numero", "hasta", "nif", "nombre", "base", "tipo", "cuota", "retencion"), ""), {}
    for x in filas:
        por.setdefault(int(x["fecha"][:4]), {}).setdefault(str((int(x["fecha"][5:7]) + 2) // 3), []).append(vacia | x)
    for año, trimestres in por.items():
        hoja = b.hoja(año)
        b.guardar_hoja(año, hoja | {"version": hoja["version"] + 1, "ingresos": trimestres})


def test_al_guardar_un_presupuesto_no_se_dice_que_sale_a_la_aeat(pagina, b):  # noqa: F811
    """Debajo de «Guardar el presupuesto» seguía «sale a la AEAT y ya no se puede cambiar». Al facturarlo, sí."""
    Presupuestos(b).crear({"tipo": "F1", "cliente": {"nombre": "Ana Inventada"}, "lineas": UNA})
    r = pagina("""
  const nota = () => !$('limites').hidden, sale = [nota()];
  await pon($('nueva').tipo, 'F1');
  await pon($('nueva').nombre, 'Bea Inventada');
  await linea_('Diseño', '100');
  for (const b of ['presupuestar', 'repetir']) {
    await pulsa($(b));
    sale.push(nota());
    await pulsa($('cancelar'));
    sale.push(nota());
  }
  await pulsa(boton('presupuestos', 'Cambiar'));
  sale.push(nota());
  await pulsa(boton('presupuestos', 'Facturar'));  // le falta el NIF: se abre para guardarlo y facturarlo
  sale.push($('emitirla').textContent, nota());
  return sale;""")
    assert r == [True, False, True, False, True, False, "Guardar y facturar", True]


def test_un_tique_no_lleva_la_retencion_que_no_se_ve(pagina, b):  # noqa: F811
    """Al elegir a un cliente con retención y cambiar a un tique, su casilla deja de verse pero se mandaba: «La retención de IRPF solo va en una factura completa…»,
    y no había dónde quitarla. Lo mismo con el recargo de equivalencia. Si se vuelve a la completa, siguen ahí."""
    e = Emision(b)
    e.emitir({"tipo": "F1", "cliente": ZUMOS, "retencion": 15, "lineas": UNA})
    e.emitir({"tipo": "F1", "cliente": TIENDA, "lineas": UNA})
    r = pagina("""
  const f = $('nueva'), sale = [];
  for (const quien of ['Zumos Imaginarios SL', 'Tienda Inventada']) {
    await pon(f.tipo, 'F1');
    await pon(f.nombre, quien);
    sale.push([f.nif.value, f.retencion.value, f.recargo.checked]);
    await pon(f.tipo, 'F2');
    await linea_('Café', '1,50', '10');
    await pulsa($('emitirla'));
    sale.push(avisos.at(-1));
    await espera();
  }
  await pon(f.tipo, 'F1');
  await pon(f.nombre, 'Zumos Imaginarios SL');
  await pon(f.tipo, 'F2');
  await linea_('Café', '1,50');
  volverAlBorrador();  // como al recargar la página
  await pon(f.tipo, 'F1');
  return [...sale, f.retencion.value];""")
    año = HOY.year
    assert r == [["B00000018", "15", False], f"Emitida la T{año}-00001.", ["00000023T", "", True], f"Emitida la T{año}-00002.", "15"]


def test_un_cliente_nuevo_no_se_queda_con_los_datos_del_de_antes(pagina, b):  # noqa: F811
    """Si en lugar del cliente elegido se escribe otro, lo que puso el de antes se quita, también si se escriben en otro alfabeto; y el IVA de la línea sigue al cliente
    aunque por medio se haya recargado la página."""
    e = Emision(b)
    e.emitir({"tipo": "F1", "cliente": {"nombre": "Νίκος Φανταστικός", "nif": "EL094259216", "pais": "GR", "direccion": "Οδός 1, Αθήνα"}, "lineas": [{"concepto": "Mesa", "precio": 100, "tipo": 0, "causa": "E5"}]})
    e.emitir({"tipo": "F1", "cliente": ZUMOS, "retencion": 15, "lineas": UNA})
    r = pagina("""
  const f = $('nueva'), sale = [], hay = () => [f.nif.value, f.pais.value, f.direccion.value, f.retencion.value, casilla('tipo').value];
  await pon(f.nombre, 'Νίκος Φανταστικός');
  sale.push(hay());
  await pon(f.nombre, 'Μαρία Επινοημένη');
  sale.push(hay());
  await pon(f.nombre, 'Zumos Imaginarios SL');
  await pon(casilla('concepto'), 'Diseño');
  volverAlBorrador();
  sale.push([$('borrador').hidden, ...hay()]);
  await pon(f.nombre, 'Νίκος Φανταστικός');
  sale.push(hay());
  return sale;""")
    assert r == [["EL094259216", "GR", "Οδός 1, Αθήνα", "", "0:E5"], ["", "ES", "", "", "21"], [False, "B00000018", "ES", ZUMOS["direccion"], "15", "21"],
                 ["EL094259216", "GR", "Οδός 1, Αθήνα", "", "0:E5"]]


def test_lo_que_se_pregunta_no_se_contesta_con_un_doble_clic(pagina, b):  # noqa: F811
    """Lo raro se pregunta, y el segundo clic de un doble clic lo daba por bueno sin haberlo leído. Lo mismo al anular, al facturar un presupuesto y al emitir varias."""
    r = pagina("""
  const f = $('nueva'), sale = [], cuantas = () => d.facturas.filter(x => !x.anulada).length;
  await pon(f.tipo, 'F2');
  await linea_('Café', '1,50', '10');
  await pulsa($('emitirla'));
  await espera(200);
  await pulsa($('emitirla'));  // el segundo de un doble clic
  sale.push([cuantas(), $('raro').hidden, $('raro').textContent.split(':')[0], $('emitirla').textContent]);
  await espera(900);
  await pulsa($('emitirla'));
  sale.push([cuantas(), $('raro').hidden, $('hecha').textContent]);
  const anular = () => boton('emitidas', 'Anular') || boton('emitidas', 'Pulsa otra vez');
  await pulsa(anular());
  await espera(200);
  await pulsa(anular());
  sale.push(cuantas());
  await espera(900);
  await pulsa(anular());
  sale.push(cuantas());
  return sale;""")
    assert r[0] == [0, False, "Es de prueba", "Emitir así por 1,50 €".replace("1,50", "1,65")] and r[1][:2] == [1, True]
    assert r[1][2].startswith(f"T{HOY.year}-00001 emitida por 1,65 €: Descargar el PDF") and r[2:] == [1, 0]
    sin_iva = {"tipo": "F1", "cliente": ZUMOS, "lineas": [{"concepto": "Diseño", "precio": 100, "tipo": 0, "causa": "N2"}]}
    pr = Presupuestos(b)
    pr.crear(sin_iva)
    pr.poner_recurrente("Iguala", {"tipo": "F1", "cliente": ZUMOS, "lineas": UNA}, "mensual", (HOY.replace(day=1) - timedelta(days=1)).isoformat())
    r = pagina("""
  const sale = [], cuantas = () => d.facturas.filter(x => !x.anulada).length, suyo = () => boton('presupuestos', 'Facturar') || boton('presupuestos', 'Pulsa otra vez');
  await pulsa(suyo());
  await espera(200);
  await pulsa(suyo());
  sale.push([cuantas(), $('presupuestos').querySelector('small').textContent]);
  await espera(900);
  await pulsa(suyo());
  sale.push(cuantas());
  await pulsa($('emitir_todas'));
  await espera(200);
  await pulsa($('emitir_todas'));
  sale.push([cuantas(), $('emitir_todas').textContent]);
  await espera(900);
  await pulsa($('emitir_todas'));
  sale.push([cuantas(), $('toca').hidden]);
  return sale;""")
    assert r == [[0, "Va sin IVA como si el cliente fuera de otro país, y Zumos Imaginarios SL es de España."], 1, [1, "Pulsa otra vez para emitir 2 facturas por 242,00 €"], [3, True]]


def test_otra_igual_no_borra_lo_que_se_estaba_escribiendo(pagina, b):  # noqa: F811
    Emision(b).emitir({"tipo": "F1", "cliente": ZUMOS, "lineas": UNA})
    r = pagina("""
  const f = $('nueva'), sale = [], otra = () => boton('emitidas', 'Otra igual') || boton('emitidas', 'Pulsa otra vez');
  await pon(f.tipo, 'F1');
  await pon(f.nombre, 'A medio escribir');
  await pulsa(otra());
  sale.push([f.nombre.value, otra().textContent]);
  await espera(900);
  await pulsa(otra());
  sale.push([f.nombre.value, casilla('precio').value, otra().textContent]);
  await pulsa($('de_cero'));
  await pulsa(otra());  // sin nada escrito, a la primera
  sale.push(f.nombre.value);
  return sale;""")
    assert r == [["A medio escribir", "Pulsa otra vez: se borra lo que estabas escribiendo"], ["Zumos Imaginarios SL", "100,00", "Otra igual"], "Zumos Imaginarios SL"]


def test_un_ajuste_rechazado_vuelve_a_lo_guardado_y_los_demas_se_guardan(pagina, b):  # noqa: F811
    """Rechazada «Producción», la lista se quedaba en ella y nada de «Datos para emitir» se guardaba hasta recargar."""
    r = pagina("""
  const a = $('ajustes'), sale = [], dicho = async n => { for (let i = 0; i < 1000 && avisos.length < n; i++) await espera(200); return avisos.at(-1); };
  await pon(a.entorno, 'produccion');
  sale.push([(await dicho(1)).slice(0, 29), a.entorno.value]);
  await pon(a.plazo, '60');
  sale.push([await dicho(2), d.ajustes.plazo]);
  await pon(a.iban, 'ES00');
  sale.push([(await dicho(3)).slice(0, 48), a.iban.value]);  // lo escrito se deja, para corregirlo
  const van = pedido.length;
  await pon(a.direccion, 'Calle Mudada, 2, 28002 Madrid');
  sale.push(pedido.length - van);  // al salir de la casilla ya se ha mandado
  await pulsa(a.hosteleria);
  await pon(a.plazo, '45');
  casilla('concepto').focus();  // y enseguida, a otra cosa: cada una se guarda, y lo que se ve es lo guardado
  sale.push([await dicho(6), a.direccion.value, a.hosteleria.checked]);
  return [...sale, [d.ajustes.direccion, d.ajustes.hosteleria, d.ajustes.plazo, d.ajustes.iban, d.ajustes.entorno]];""")
    assert r == [["Para emitir facturas reales, ", "pruebas"], ["Guardado.", 60], ["La cuenta en la que te pagan no es un IBAN bueno", "ES00"], 1, ["Guardado.", "Calle Mudada, 2, 28002 Madrid", True], ["Calle Mudada, 2, 28002 Madrid", True, 45, "", "pruebas"]]


def test_facturar_un_presupuesto_pide_lo_que_le_falta(pagina, b):  # noqa: F811
    """Un presupuesto pide solo el nombre; al facturarlo se abre en lo que falta y, al guardarlo, se factura."""
    Presupuestos(b).crear({"tipo": "F1", "cliente": {"nombre": "Cafetería Nueva (Ana)"}, "lineas": [{"concepto": "Diseño de la carta", "precio": "450", "tipo": "21"}]})
    r = pagina("""
  const f = $('nueva'), sale = [], facturar = () => boton('presupuestos', 'Facturar');
  await pulsa(facturar());
  sale.push([$('titulo').textContent, $('emitirla').textContent, document.activeElement.name, avisos.at(-1).slice(0, 35)]);
  await pon(f.nif, '00000023T');
  await pulsa($('emitirla'));
  await espera();
  sale.push([d.facturas.length, document.activeElement.name, avisos.at(-1).slice(0, 54)]);
  await pon(f.direccion, 'Calle Nueva 3, 28003 Madrid');
  await espera();
  await pulsa($('emitirla'));
  for (let i = 0; i < 1000 && !boton('presupuestos', 'Pulsa otra vez'); i++) await espera(200);  // es la primera de prueba
  await espera(900);
  await pulsa(boton('presupuestos', 'Pulsa otra vez'));
  sale.push([d.facturas[0].total, d.facturas[0].destinatario.nif, d.presupuestos[0].estado, $('titulo').textContent, $('hecha').textContent.split(':')[0]]);
  return sale;""")
    n = f"{HOY.year}-00001"
    assert r == [[f"Cambiar el presupuesto P{n}", "Guardar y facturar", "nif", "Una factura completa necesita el no"], [0, "direccion", "Una factura completa necesita el domicilio del cliente"],
                 [544.5, "00000023T", "facturado", "Nueva factura", f"F{n} emitida a Cafetería Nueva (Ana) por 544,50 €"]]


def test_la_ventanilla_unica_empieza_con_el_pais_del_cliente(pagina, b):  # noqa: F811
    """Con el cliente ya escrito, al elegirla salía el primer país de la lista y no se podía emitir; y su rectificativa lleva los tipos de IVA de aquel país."""
    r = pagina("""
  const f = $('nueva'), sale = [];
  await pon(f.tipo, 'F1');
  for (const [k, v] of [['nombre', 'Claire Imaginaire'], ['pais', 'FR'], ['nif', 'X4RTBPFW4'], ['direccion', '3 Rue Vide, 33000 Bordeaux']]) await pon(f[k], v);
  await pon(f.oss, 'bienes');
  await linea_('Taburete', '50', '20');
  const pais = f.oss_pais.value;
  await pulsa($('emitirla'));
  await espera(900);
  await pulsa($('emitirla'));
  sale.push([pais, d.facturas[0].total, $('emitidas').querySelector('td.num').textContent, f.oss_pais.offsetParent === null]);
  await pulsa(boton('emitidas', 'Rectificar'));
  sale.push([casilla('tipo').value, casilla('tipo').options.map(o => o.value), $('total').textContent]);
  await espera();
  await pulsa($('emitirla'));
  sale.push([avisos.at(-1), d.facturas[0].iva_oss, $('emitidas').querySelector('tr td').textContent]);
  await pulsa(boton('emitidas', 'Rectificar'));  // y la rectificativa, que se pasó
  await linea_('Lo que no era', '5', '20');
  await espera();
  await pulsa($('emitirla'));
  sale.push($('emitidas').querySelectorAll('tbody tr').map(tr => tr.querySelector('td').textContent));
  return sale;""")
    n = f"{HOY.year}-00001"
    assert r == [["FR", 50, "60,00", True], ["20", ["20", "10", "5.5", "2.1"], "-60,00 € total con IVA (-10,00 € de IVA)"], [f"Emitida la rectificativa R{n}.", -10, f"R{n}rectifica la F{n}"],
                 [f"R{HOY.year}-00002rectifica la R{n}", f"R{n}rectifica la F{n}rectificada por la R{HOY.year}-00002", f"F{n}rectificada por la R{n} y la R{HOY.year}-00002"]]


def test_si_falta_algo_se_va_a_su_casilla(pagina):
    r = pagina("""
  const f = $('nueva'), sale = [], donde = () => document.activeElement.name || document.activeElement.dataset.k || document.activeElement.id;
  await pon(f.tipo, 'F1');
  await pon(casilla('precio'), '100');
  await pulsa($('emitirla'));
  sale.push([donde(), avisos.at(-1)]);
  await linea_('Diseño', '');
  await espera();
  await pulsa($('emitirla'));
  sale.push([donde(), avisos.at(-1)]);
  await linea_('Diseño', '100');
  await pon(f.nombre, 'Ana Inventada');
  await espera();
  await pulsa($('emitirla'));
  sale.push(donde());
  await pon(f.nif, '00000023T');
  await espera();
  await pulsa($('emitirla'));
  sale.push([donde(), avisos.at(-1).slice(0, 54)]);
  return sale;""")
    assert r == [["concepto", "Escribe el concepto de la línea 1: la factura tiene que decir qué se vende."], ["precio", "Falta el precio de «Diseño»."], "nif",
                 ["direccion", "Una factura completa necesita el domicilio del cliente"]]


def test_rectificar_en_la_pantalla_una_de_otro_programa(pagina, b):  # noqa: F811
    """«Rectificar» solo salía en lo emitido aquí. Se elige de las ventas de «Ingresos», con lo que le queda, o se escribe; y lo que se estaba haciendo no se pierde."""
    ayer = (HOY - timedelta(days=1)).isoformat()
    _ventas(b, {"fecha": ayer, "numero": "F26-007", "nif": "B00000018", "nombre": "Zumos Imaginarios SL", "base": "800", "tipo": "21", "cuota": "168", "retencion": "120"},
            {"fecha": ayer, "numero": "F26-008", "nif": "B00000026", "nombre": "Otra Inventada SL", "base": "10", "tipo": "10", "cuota": "1"})
    Emision(b).emitir({"tipo": "F1", "cliente": ZUMOS, "lineas": UNA})  # de aquí sale su domicilio
    r = pagina("""
  const f = $('nueva'), sale = [];
  await pon(f.nombre, 'A medio escribir');
  await pulsa($('rectificar_otra'));
  sale.push([$('titulo').textContent, f.nombre.value, f.oss.offsetParent === null, $('presupuestar').hidden, raiz.querySelectorAll('#de-otro-lista option').map(o => o.value).sort()]);
  await pon(f.de_numero, 'f26-007');
  sale.push([f.de_numero.value, f.de_fecha.value, f.nombre.value, f.nif.value, f.direccion.value, f.retencion.value, casilla('concepto').value, casilla('precio').value, $('total').textContent]);
  await linea_('Rebaja', '-200');
  await pulsa($('emitirla'));
  sale.push([avisos.at(-1), $('titulo').textContent, f.nombre.value, $('borrador').hidden, $('de_otro').hidden]);
  await pulsa($('rectificar_otra'));
  await pon(f.de_numero, 'F26-007');
  sale.push([casilla('concepto').value, casilla('precio').value, avisos.at(-1)]);
  await pon(f.tipo, 'F2');  // un tique, que no está en la lista
  await pon(f.de_numero, 'T-9');
  await pon(f.de_fecha, '');
  await linea_('Camiseta', '-10');
  await espera();
  await pulsa($('emitirla'));
  sale.push([avisos.at(-1), document.activeElement.name]);
  await pon(f.de_fecha, sale[1][1]);
  await pulsa(f.con_iva);
  await espera();
  await pulsa($('emitirla'));
  sale.push(avisos.at(-1), d.ajustes.con_iva);  // cómo se escriben los precios de una rectificativa no dice nada de las siguientes
  return sale;""")
    assert r[0] == ["Rectificar una factura hecha con otro programa", "", True, True, ["F26-007", "F26-008"]]
    assert r[1] == ["F26-007", ayer, "Zumos Imaginarios SL", "B00000018", ZUMOS["direccion"], "15", "Abono de la F26-007", "-800,00",
                    "-968,00 € total con IVA (-168,00 € de IVA); con la retención de -120,00 €, a pagar -848,00 €"]
    assert r[2] == [f"Emitida la rectificativa R{HOY.year}-00001.", "Nueva factura", "A medio escribir", False, True]
    assert r[3] == ["Lo que queda de la F26-007", "-600,00", f"Ya está rectificada por la R{HOY.year}-00001: sale puesto lo que queda."]
    f = Emision(b).factura(f"R{HOY.year}-00001")
    assert (f["tipo"], f["total"], f["retencion"]["importe"], f["rectificadas"], f["descripcion"]) == ("R1", -242, -30, [{"numserie": "F26-007", "fecha": ayer}], "Rectifica la F26-007")
    assert r[4:] == [["Escribe el día en que se hizo la T-9.", "de_fecha"], f"Emitida la rectificativa RT{HOY.year}-00001.", []] and Emision(b).todas()[0]["total"] == -10


def test_lo_que_conviene_mirar_mientras_se_escribe(pagina, b):  # noqa: F811
    """Lo del registro de operadores, hasta que se ha hecho una sin IVA a otro país de la UE; el IVA de aquí a uno de fuera de ella; y el domicilio sin su población."""
    escribe = """
  const f = $('nueva');
  await pon(f.tipo, 'F1');
  await pon(f.pais, 'FR');
  await pon(f.nif, 'FR05987654321');
  await linea_('Mesa', '100', '0:E5');
  const dice = $('ojo').textContent;
  await pon(f.pais, 'US');
  const sin = $('ojo').textContent;
  await pon(casilla('tipo'), '21');
  const con = $('ojo').textContent.slice(0, 53);
  await pon(f.pais, 'ES');
  await pon(f.nif, 'B00000018');
  await pon(f.direccion, ' Calle Falsa 1, 28001 ');
  return [dice, $('ojo').textContent.slice(0, 40), sin, con];"""
    antes = pagina(escribe)
    assert "registro de operadores intracomunitarios (ROI)" in antes[0] and antes[1:] == ["Al domicilio le falta el código postal o", "", "Lleva IVA de aquí, y el cliente es de fuera de la UE."]
    Emision(b).emitir({"tipo": "F1", "cliente": {"nombre": "Meubles Imaginaires SARL", "nif": "FR05987654321", "pais": "FR", "direccion": "1 rue Inventée, Paris"},
                       "lineas": [{"concepto": "Mesa", "precio": 100, "tipo": 0, "causa": "E5"}]})
    assert pagina(escribe)[0] == ""
