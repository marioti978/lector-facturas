'use strict';
// Maqueta: el nivel se elige arriba (o al pie del menú, donde iría en el programa) y se recuerda al pasar de una pantalla a otra.
const NIVELES = { 1: 'Paso a paso', 2: 'Sencillo', 3: 'Completo', 4: 'Profesional' };
const QUIEN = { 1: 'acaba de empezar', 2: 'se lo lleva él mismo', 3: 'sabe qué es cada modelo', 4: 'despacho' };
// [texto técnico, texto llano (niveles 1 y 2), enlace, niveles en los que sale]
const MENU = [
  ['', [['Inicio', '', 'inicio.html', '1 2 3 4'], ['Para decidir', '', '#', '2 3 4']]],
  ['Día a día', [['Facturas', 'Gastos y facturas', '#', '1 2 3 4'], ['Banco', '', '#', '2 3 4'], ['Emitir', 'Hacer una factura', '#', '1 2 3 4'],
    ['Almacén', '', '#', '3 4'], ['Recibidas por la SPFE', '', '#', '4']]],
  ['Impuestos', [['Trimestre', 'Impuestos del trimestre', 'trimestre.html', '1 2 3 4'], ['Año', 'Impuestos del año', '#', '2 3 4'], ['SII', '', '#', '4']]],
  ['Cuentas', [['Tesorería', 'Dinero que entra y sale', '#', '2 3 4'], ['Contabilidad', '', '#', '3 4']]],
  ['Despacho', [['Propuestas del agente', '', '#', '4'], ['Portal del cliente', '', '#', '4'], ['Honorarios', '', '#', '4']]],
];
const el = (t, texto, attrs) => Object.assign(document.createElement(t), texto === undefined ? {} : { textContent: texto }, attrs);

function poner(n) {
  document.documentElement.dataset.nivel = n;
  try { localStorage.setItem('maqueta-nivel', n); } catch { /* nada */ }
  for (const b of document.querySelectorAll('.maqueta button')) b.setAttribute('aria-pressed', String(b.value === String(n)));
  for (const s of document.querySelectorAll('.nivel-pie select')) s.value = n;
  for (const e of document.querySelectorAll('[data-llano]')) {  // dos formas de decir lo mismo
    e.dataset.tecnico ??= e.textContent;
    e.textContent = n <= 2 ? e.dataset.llano : e.dataset.tecnico;
  }
}

function montar() {
  const aqui = document.body.dataset.pantalla, barra = document.querySelector('.maqueta');
  barra.append(el('b', 'Maqueta, datos inventados'), el('a', 'El diseño', { href: 'index.html' }), el('span', '|'));
  for (const [n, nombre] of Object.entries(NIVELES)) {
    const b = el('button', nombre, { type: 'button', value: n, title: QUIEN[n] });
    b.onclick = () => poner(Number(n));
    barra.append(b);
  }
  barra.append(el('span', '|'));
  for (const [t, h] of [['Inicio', 'inicio.html'], ['Trimestre', 'trimestre.html']]) {
    const a = el('a', t, { href: h });
    if (h === aqui) a.setAttribute('aria-current', 'page');
    barra.append(a);
  }
  const nav = document.getElementById('secciones');
  const marca = el('p', 'Bar La Esquina', { className: 'marca' });
  marca.append(el('small', '4T 2026'));
  const volver = el('a', '← Otros clientes', { href: '#' });
  volver.dataset.n = '4';
  nav.append(marca, volver);
  for (const [grupo, enlaces] of MENU) {
    const g = el('div', undefined, { className: 'grupo' }), ul = el('ul');
    g.dataset.n = [...new Set(enlaces.flatMap(e => e[3].split(' ')))].join(' ');
    if (grupo) { const p = el('p', grupo); p.dataset.n = '2 3 4'; g.append(p); }
    for (const [texto, llano, ruta, niveles] of enlaces) {
      const li = el('li'), a = el('a', texto, { href: ruta });
      li.dataset.n = niveles;
      if (llano) a.dataset.llano = llano;
      if (ruta === aqui) a.setAttribute('aria-current', 'page');
      if (texto === 'Para decidir') a.append(el('span', '12', { className: 'cuenta' }));
      li.append(a);
      ul.append(li);
    }
    g.append(ul);
    nav.append(g);
  }
  const pie = el('label', 'Cómo lo quieres ver', { className: 'nivel-pie' }), s = el('select');
  for (const [n, nombre] of Object.entries(NIVELES)) s.append(el('option', nombre, { value: n }));
  s.onchange = () => poner(Number(s.value));
  pie.append(s);
  nav.append(pie);
  let n = 3;
  try { n = Number(localStorage.getItem('maqueta-nivel')) || 3; } catch { /* nada */ }
  poner(Number(new URLSearchParams(location.search).get('nivel')) || n);
}
montar();
