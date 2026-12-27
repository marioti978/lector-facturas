"""Las páginas del programa en ventanas de mentira, hablando con el programa de verdad: en node y sin navegador. Cada ventana pide su página y sus guiones al servidor, como un
navegador, y dentro hay lo justo de una página (elementos, selectores y sucesos). Se pueden abrir varias a la vez, que es de lo que se trata: dos personas con lo mismo delante.

En el caso (JavaScript): `const v = await ventana('http://…/trimestre')`; `v.$(id)`, `v.uno(selector)`, `v.todos(selector)`, `v.boton(texto, dentro)`; lo que hace una persona,
`await v.pulsa(nodo)` y `await v.pon(nodo, valor)`; `await v.quieta()`, hasta que no espera nada del programa; `await v.seguido(async () => …)`, un doble clic; `v.dice(id)`, lo que se lee; `v.eval(código)`, dentro de sus guiones."""

import json
import shutil
import subprocess

import pytest

MOTOR = r"""
const vm = require("vm");
const PRISA = 20;  // las esperas de las páginas, más cortas; menos lo que dura un aviso a la vista, que con el ordenador cargado se iba antes de pulsar su «Deshacer»
const guion = k => k.replace(/-(\w)/g, (_, c) => c.toUpperCase());
const TROZOS = /#[\w-]+|\.[\w-]+|\[[^\]]+\]|:(?:not|is|has)\([^()]*(?:\([^()]*\))?[^()]*\)|:[\w-]+/g;
const partir = (s, por) => {  // por las comas (o los espacios) que no van dentro de un paréntesis o un corchete
  const sale = [''];
  let dentro = 0;
  for (const c of s) {
    if ('(['.includes(c)) dentro++;
    if (')]'.includes(c)) dentro--;
    if (!dentro && por.test(c)) sale.push(''); else sale[sale.length - 1] += c;
  }
  return sale.map(x => x.trim()).filter(Boolean);
};
function es(n, s) {  // un selector sin espacios
  const tag = (s.match(/^[a-z]\w*/i) || [''])[0];
  return (!tag || tag === n.tag) && (s.slice(tag.length).match(TROZOS) || []).every(p => {
    if (p[0] === '#') return n.id === p.slice(1);
    if (p[0] === '.') return n.clases.has(p.slice(1));
    if (p === ':checked') return n.checked;
    if (p === ':enabled') return !n.disabled;
    if (p === ':first-child') return n.parentNode?.children[0] === n;
    if (p.startsWith(':not(')) return !casa(n, p.slice(5, -1));
    if (p.startsWith(':is(')) return casa(n, p.slice(4, -1));
    if (p[0] === ':') return false;
    const [, k, , v] = p.match(/^\[([\w-]+)([~^]?="?([^"\]]*)"?)?\]$/);
    const suyo = n.getAttribute(k);
    return suyo !== null && (v === undefined || (p.includes('^=') ? suyo.startsWith(v) : suyo === v));
  });
}
function casa(n, selector) {
  return partir(selector, /,/).some(s => {
    const partes = partir(s.replace(/\s*>\s*/g, ' > '), /\s/);
    if (!es(n, partes.pop())) return false;
    let p = n.parentNode, hijo = false;
    for (const x of partes.reverse()) {
      if (x === '>') { hijo = true; continue; }
      while (p && !es(p, x) && !hijo) p = p.parentNode;
      if (!p || !es(p, x)) return false;
      [p, hijo] = [p.parentNode, false];
    }
    return true;
  });
}
const COMO_PROPIEDAD = ['id', 'name', 'type', 'title', 'href', 'src', 'hidden', 'checked', 'disabled', 'open', 'readonly'];
class Nodo {
  constructor(tag, doc) {
    Object.assign(this, { tag, doc, nodos: [], parentNode: null, attrs: {}, dataset: {}, clases: new Set(), oyentes: {}, id: '', name: '', type: tag === 'button' ? 'submit' : '', title: '', hidden: false, disabled: false,
      checked: false, readOnly: false, suyo: undefined, style: { setProperty() {} }, scrollTop: 0, scrollWidth: 0, clientWidth: 0, offsetHeight: 0, files: [] });
  }
  get tagName() { return this.tag.toUpperCase(); }
  get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === this.doc.documentElement; }
  get classList() {
    const c = this.clases;
    return { add: (...x) => x.forEach(y => c.add(y)), remove: (...x) => x.forEach(y => c.delete(y)), contains: x => c.has(x), toggle: (x, si = !c.has(x)) => { if (si) c.add(x); else c.delete(x); return si; } };
  }
  get className() { return [...this.clases].join(' '); }
  set className(v) { this.clases = new Set(String(v).split(' ').filter(Boolean)); }
  get children() { return this.nodos.filter(x => x instanceof Nodo); }
  get childNodes() { return this.nodos.map((x, i) => x instanceof Nodo ? x : { get textContent() { return x; }, set textContent(v) { this.de.nodos[i] = v; }, de: this }); }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children.at(-1) || null; }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes.at(-1) || null; }
  get parentElement() { return this.parentNode; }
  get nextElementSibling() { const h = this.parentNode?.children || []; return h[h.indexOf(this) + 1] || null; }
  get tHead() { return this.children.find(x => x.tag === 'thead') || null; }
  get tBodies() { return this.children.filter(x => x.tag === 'tbody'); }
  get rows() { return this.querySelectorAll('tr'); }
  get cells() { return this.children; }
  get cellIndex() { return this.parentNode.children.indexOf(this); }
  get labels() { return []; }
  get options() { return this.querySelectorAll('option'); }
  get selectedIndex() { return this.options.findIndex(o => o.value === this.value); }
  set selectedIndex(n) { this.suyo = n < 0 ? '' : this.options[n].value; }
  get dentro() { return this.children.flatMap(x => [x, ...x.dentro]); }
  get textContent() { return this.nodos.map(x => x instanceof Nodo ? x.textContent : x).join(''); }
  set textContent(v) { for (const x of this.children) x.parentNode = null; this.nodos = v === '' ? [] : [String(v)]; }
  get offsetParent() { let n = this; while (n && !n.hidden) n = n.parentNode; return n || !this.isConnected ? null : this.parentNode; }
  // un desplegable vale lo elegido; sin elegir, lo primero; y si se le pone algo que no tiene, nada
  get value() { return this.tag === 'select' ? this.suyo === undefined ? (this.options[0] || { value: '' }).value : this.suyo : this.suyo ?? (this.tag === 'option' ? this.textContent : this.type === 'checkbox' ? 'on' : ''); }
  set value(v) { this.suyo = this.tag === 'select' && !this.options.some(o => o.value === String(v)) ? '' : String(v ?? ''); }
  get elements() { return new Proxy({}, { get: (_, k) => this.querySelectorAll('input, select, textarea, button').find(x => x.name === k || x.id === k) }); }
  get form() { return this.closest('form'); }
  quitar() { if (this.parentNode) this.parentNode.nodos = this.parentNode.nodos.filter(x => x !== this); this.parentNode = null; }
  meter(donde, xs) { for (const x of xs) if (x instanceof Nodo) { x.quitar(); x.parentNode = this; } this.nodos.splice(donde ?? this.nodos.length, 0, ...xs.map(x => x instanceof Nodo ? x : String(x))); }
  append(...xs) { this.meter(null, xs); }
  prepend(...xs) { this.meter(0, xs); }
  after(...xs) { this.parentNode.meter(this.parentNode.nodos.indexOf(this) + 1, xs); }
  before(...xs) { this.parentNode.meter(this.parentNode.nodos.indexOf(this), xs); }
  insertBefore(x, otro) { if (otro) otro.before(x); else this.append(x); }
  remove() { this.quitar(); }
  replaceWith(...xs) { this.after(...xs); this.quitar(); }
  replaceChildren(...xs) { for (const x of this.children) x.parentNode = null; this.nodos = []; if (this.tag === 'select') this.suyo = undefined; this.meter(null, xs); }
  querySelectorAll(s) { return this.dentro.filter(x => casa(x, s)); }
  querySelector(s) { return this.querySelectorAll(s)[0] || null; }
  matches(s) { return casa(this, s); }
  closest(s) { let n = this; while (n && !casa(n, s)) n = n.parentNode; return n; }
  contains(x) { while (x && x !== this) x = x.parentNode; return Boolean(x); }
  getAttribute(k) {
    if (k.startsWith('data-')) return this.dataset[guion(k.slice(5))] ?? null;
    if (k === 'class') return this.className || null;
    if (k === 'value' && (['checkbox', 'radio'].includes(this.type) || this.tag === 'option')) return this.suyo ?? null;
    if (['hidden', 'checked', 'disabled', 'open'].includes(k)) return this[k] ? '' : null;
    return COMO_PROPIEDAD.includes(k) && this[k] ? String(this[k]) : this.attrs[k] ?? null;
  }
  hasAttribute(k) { return this.getAttribute(k) !== null; }
  setAttribute(k, v) {
    if (k.startsWith('data-')) this.dataset[guion(k.slice(5))] = String(v);
    else if (k === 'class') this.className = v;
    else if (['hidden', 'checked', 'disabled', 'open'].includes(k)) this[k] = true;
    else if (COMO_PROPIEDAD.includes(k)) this[k] = String(v);
    else if (k === 'value') this.suyo = String(v);
    else this.attrs[k] = String(v);
  }
  removeAttribute(k) { if (['hidden', 'checked', 'disabled', 'open'].includes(k)) this[k] = false; else delete this.attrs[k]; }
  toggleAttribute(k, si) { if (si) this.setAttribute(k, ''); else this.removeAttribute(k); }
  addEventListener(que, f) { (this.oyentes[que] ??= []).push(f); }
  removeEventListener(que, f) { this.oyentes[que] = (this.oyentes[que] || []).filter(x => x !== f); }
  dispatchEvent(e) { return this.doc.suceso(this, e.type, e); }
  focus() { this.doc.activeElement = this; }
  blur() { this.doc.activeElement = this.doc.body; }
  select() {}
  showModal() { this.open = true; }
  close() { this.open = false; this.doc.suceso(this, 'close'); }
  scrollIntoView() {}
  getBoundingClientRect() { return { left: 0, top: 0, bottom: 0, right: 0, width: 0, height: 0 }; }
  requestSubmit() { return this.doc.suceso(this, 'submit'); }
  reset() { for (const x of this.querySelectorAll('input, select, textarea')) x.suyo = undefined; }
  click() { return this.doc.suceso(this, 'click', { isTrusted: false }); }
}
// `formulario.nombre` es la casilla que se llama así
const formulario = f => new Proxy(f, { set: (t, k, v) => { t[k] = v; return true; }, get: (t, k) => {
  if (typeof k === 'symbol') return t[k];
  const suya = t.querySelectorAll('input, select, textarea').filter(x => x.name === k);
  if (suya.length) return suya.length > 1 ? suya.find(x => x.checked) || { value: '' } : suya[0];
  return typeof t[k] === 'function' ? t[k].bind(t) : t[k];
} });
const ver = n => n && n.tag === 'form' ? formulario(n) : n || null;
const SIN_CIERRE = ['input', 'br', 'meta', 'link', 'img', 'hr'], ENTIDADES = { amp: '&', lt: '<', gt: '>', nbsp: ' ', quot: '"' };
function montar(html, doc) {
  const raiz = new Nodo('html', doc);
  let en = raiz;
  for (const [, cierra, tag, atributos, texto] of html.replace(/<!--.*?-->|<!doctype html>/gis, '').matchAll(/<(\/?)([a-z][\w-]*)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*>|([^<]+)/gi)) {
    if (texto !== undefined) { if (texto.trim()) en.append(texto.replace(/\s+/g, ' ').replace(/&(\w+);/g, (x, e) => ENTIDADES[e] || x)); continue; }
    if (tag === 'html') { if (!cierra) for (const [, k, , v = ''] of atributos.matchAll(/([\w-]+)(="([^"]*)")?/g)) raiz.setAttribute(k, v); continue; }
    if (cierra) { while (en.tag !== tag) en = en.parentNode; en = en.parentNode; continue; }
    const n = new Nodo(tag, doc);
    for (const [, k, , v = ''] of atributos.matchAll(/([\w-]+)(="([^"]*)")?/g)) n.setAttribute(k, v);
    en.append(n);
    if (!SIN_CIERRE.includes(tag)) en = n;
  }
  return raiz;
}
const galletas = {};  // las comparten todas las ventanas, como en un navegador: no miran el puerto
async function ventana(url, { pestaña = new Map(), galleta = galletas } = {}) {
  let faltan = 0;  // lo que se ha pedido al programa y no ha contestado
  const v = { avisos: [], pedido: [], fue: [], errores: [], pestaña }, captura = {}, oyentes = {}, donde = new URL(url), relojes = new Set();
  const pide = async (ruta, o) => { faltan++; try { return await fetch(new URL(ruta, donde.origin), o); } finally { faltan--; } };
  const trae = async ruta => { const r = await pide(ruta); if (!r.ok) throw new Error(`${ruta} no está: ${r.status}`); return r.text(); };
  const document = { activeElement: null, hidden: false, title: '', styleSheets: [], createElement: t => new Nodo(t, document), createElementNS: (_, t) => new Nodo(t, document), createTextNode: String,
    addEventListener: (que, f, antes) => { ((antes === true || antes?.capture ? captura : oyentes)[que] ??= []).push(f); }, getElementById: id => ver(document.documentElement.dentro.find(x => x.id === id)),
    querySelector: s => document.documentElement.querySelector(s), querySelectorAll: s => document.documentElement.querySelectorAll(s), createTreeWalker: () => ({ nextNode: () => null }),
    get cookie() { return Object.entries(galleta).map(x => x.join('=')).join('; '); }, set cookie(x) { const [k, valor] = x.split(';')[0].split('='); if (/max-age=0/.test(x)) delete galleta[k]; else galleta[k] = valor; } };
  // un suceso sube desde donde pasa, después de lo que lo mira antes que nadie (`capture`); se espera a lo que hagan todos los que lo oyen
  document.suceso = (n, type, mas = {}) => {
    const hacen = [], e = { type, target: ver(n), defaultPrevented: false, isTrusted: true, isComposing: false, repeat: false, key: '', preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.parado = true; },
      stopImmediatePropagation() { this.parado = this.ya = true; }, ...mas };
    const van = fs => { for (const f of fs) if (f && !e.ya) hacen.push(f(e)); };
    van(captura[type] || []);
    for (let x = n; x && !e.parado; x = x.parentNode) van([x['on' + type], ...(x.oyentes[type] || [])]);
    if (!e.parado) van([...(oyentes[type] || []), ...(oyentes['ventana ' + type] || [])]);
    return Promise.all(hacen).then(() => e);
  };
  document.documentElement = montar(await trae(donde.pathname), document);
  document.body = document.activeElement = document.querySelector('body');
  const location = { get hash() { return donde.hash; }, set hash(x) { donde.hash = x; }, get pathname() { return donde.pathname; }, get origin() { return donde.origin; }, reload() { v.fue.push('otra vez'); }, get href() { return donde.href; },
    set href(x) { v.fue.push(String(new URL(x, donde))); } };
  const reloj = (hacer, ms) => { const t = setTimeout(async () => { relojes.delete(t); await hacer(); }, ms > 5000 ? ms : (ms || 0) / PRISA); if ((ms || 0) <= 1000) relojes.add(t); else t.unref(); return t; };
  const nada = class { observe() {} disconnect() {} };
  const mundo = { document, location, navigator: { platform: 'Linux' }, screen: { width: 1366 }, innerWidth: 1366, innerHeight: 900, scrollX: 0, scrollY: 0, console, URL, URLSearchParams, File, Blob, Intl, TextEncoder, structuredClone,
    Event: class { constructor(type, x = {}) { Object.assign(this, x, { type }); } }, Option: function (texto, valor) { const o = new Nodo('option', document); o.append(texto); o.value = valor; return o; }, Node: Nodo, NodeFilter: { SHOW_TEXT: 4 },
    CSS: { supports: () => false, escape: String }, CSSMediaRule: class {}, MutationObserver: nada, ResizeObserver: nada, matchMedia: () => ({ matches: false }), requestAnimationFrame: f => f(), performance: { now: () => performance.now() * PRISA },
    history: { replaceState: (a, b, x) => { donde.href = new URL(x, donde); } }, sessionStorage: { getItem: k => pestaña.get(k) ?? null, setItem: (k, x) => { pestaña.set(k, String(x)); }, removeItem: k => { pestaña.delete(k); } },
    setTimeout: reloj, clearTimeout: t => { clearTimeout(t); relojes.delete(t); }, setInterval() {}, clearInterval() {}, addEventListener: (que, f) => { (oyentes['ventana ' + que] ??= []).push(f); }, removeEventListener() {}, scrollTo() {},
    fetch: async (ruta, o) => { if (o) v.pedido.push([ruta, o.body && !(o.body instanceof Blob) ? JSON.parse(o.body) : null]);
      faltan++;  // también mientras llega lo que contesta, no solo hasta que empieza: con el ordenador cargado se daba la página por acabada antes de tiempo
      try {
        const r = await pide(ruta, o), texto = r.headers.get('content-type')?.includes('json') ? await r.text() : null;
        return texto === null ? r : { ok: r.ok, status: r.status, headers: r.headers, json: async () => JSON.parse(texto), text: async () => texto };
      } finally { faltan--; }
    } };
  mundo.window = mundo;
  vm.createContext(mundo);
  v.eval = x => vm.runInContext(x, mundo);
  for (const s of document.documentElement.querySelectorAll('script')) vm.runInContext(await trae(s.src), mundo, { filename: s.src });
  // todo lo que se dice abajo, por orden
  const aviso = document.getElementById('aviso');
  if (aviso) { const como = Object.getOwnPropertyDescriptor(Nodo.prototype, 'textContent'); Object.defineProperty(aviso, 'textContent', { get() { return como.get.call(this); }, set(x) { if (x) v.avisos.push(String(x)); como.set.call(this, x); } }); }
  for (const f of oyentes.DOMContentLoaded || []) f({});
  Object.assign(v, { mundo, document, $: document.getElementById, uno: s => ver(document.querySelector(s)), todos: s => document.querySelectorAll(s),
    boton: (texto, dentro = document.documentElement) => dentro.querySelectorAll('button').find(b => b.textContent.startsWith(texto) && b.offsetParent) || null,
    dice: x => { const n = typeof x === 'string' ? document.getElementById(x) : x; const lee = y => y instanceof Nodo ? (y.hidden ? '' : y.nodos.map(lee).join('')) : y; return n && n.offsetParent ? lee(n).replace(/\s+/g, ' ').trim() : ''; },
    async quieta() {  // hasta que no espera nada: ni una respuesta, ni un reloj de los cortos
      for (let seguidas = 0, i = 0; seguidas < 3; i++) {
        if (i > 3000) throw new Error('la página no acaba');
        await new Promise(r => setTimeout(r, 5));
        seguidas = faltan || relojes.size ? 0 : seguidas + 1;
      }
    },
    // lo que hace una persona: pulsar (lo apagado o lo que no se ve, no hace nada) y escribir en una casilla y salir de ella
    async pulsa(n, { quieta = true } = {}) {
      if (!n) throw new Error('eso no está en la página');
      if (n.disabled || !n.offsetParent) return false;
      n.focus();
      if (n.type === 'checkbox' || n.type === 'radio') {
        if (n.type === 'radio') for (const x of (n.closest('form') || document.documentElement).querySelectorAll('input')) if (x.type === 'radio' && x.name === n.name) x.checked = false;
        n.checked = !n.checked;
        document.suceso(n, 'click');
        await document.suceso(n, 'input');
        await document.suceso(n, 'change');
      } else {
        const hace = document.suceso(n, 'click').then(e => { const f = !e.defaultPrevented && n.tag === 'button' && n.type === 'submit' && n.closest('form'); return f && document.suceso(f, 'submit'); });
        if (!quieta) return hace;
        await hace;
      }
      if (quieta) await v.quieta();
      return true;
    },
    async seguido(hace) {  // de una vez, como un doble clic: el reloj de la página no anda mientras. Con el de verdad, si el ordenador iba cargado contaba como dos pulsaciones distintas
      const suyo = mundo.performance, ya = suyo.now();
      mundo.performance = { now: () => ya };
      try { return await hace(); } finally { mundo.performance = suyo; }
    },
    async pon(n, x, { quieta = true } = {}) {
      if (!n || !n.offsetParent) throw new Error(`esa casilla no se ve: ${n && (n.name || n.dataset.k)}`);
      if (n.disabled || n.readOnly) return false;
      n.focus();
      n.value = x;
      await document.suceso(n, 'input');
      await document.suceso(n, 'change');
      await document.suceso(n, 'focusout');
      if (quieta) await v.quieta();
      return true;
    } });
  await v.quieta();
  return v;
}
"""


def ventanas(tmp_path, caso, **datos):
    """Lo que devuelve `caso` (JavaScript, con `datos` por su nombre) abriendo ventanas de mentira."""
    if not shutil.which("node"):
        pytest.skip("hace falta node para ejecutar las páginas")
    f = tmp_path / "ventanas.js"
    f.write_text(MOTOR + f"\nconst {{ {', '.join(datos) or 'nada'} }} = JSON.parse(process.argv[2]);\n(async () => {{\n{caso}\n}})()"
                 ".then(x => { console.log(JSON.stringify(x ?? null)); process.exit(0); }).catch(e => { console.error(e); process.exit(1); });\n", encoding="utf-8")
    r = subprocess.run(["node", str(f), json.dumps(datos)], capture_output=True, text=True, timeout=90, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout)
