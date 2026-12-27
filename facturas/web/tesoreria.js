'use strict';
let d = null, espera = 0, LLANO = false, MODELOS = {};  // el nivel de quien lo abre (`niveles`) y el nombre llano de cada modelo

// «Modelo 303 del 3T de 2026», en llano: «IVA del trimestre (303) del 3T de 2026»
function deModelo(texto) {
  return texto.replace(/^Modelo (\d+)/, (todo, n) => MODELOS[n] ? `${MODELOS[n]} (${n})` : todo);
}

function pintar() {
  const nombre = LLANO ? 'Dinero que entra y sale' : 'Tesorería';
  $('negocio').textContent = d.negocio ? `${d.negocio}: ${nombre.toLowerCase()}` : nombre;
  for (const i of $('escrito').querySelectorAll('input')) if (document.activeElement !== i && !tocadas.has(i.name)) i.value = d.escrito[i.name] || '';
  $('avisos').replaceChildren(...(LLANO ? d.avisos_llanos : d.avisos).map(a => avisoLi(a)));
  const deben = d.por_cobrar || { n: 0 };
  $('por_cobrar').replaceChildren();
  if (deben.n) {
    const a = nodo('a', deben.n === 1 ? 'una factura' : `${deben.n} facturas`);
    a.href = '/emitir#cobros';
    $('por_cobrar').append(`Te deben ${euros(deben.importe)} € de `, a, (deben.vencido ? `, y ${euros(deben.vencido)} € ya han vencido` : '')
      + '. No se suma aquí: lo que entra cada mes ya sale de la media.');
  }
  if (d.saldo === null || d.saldo === undefined) {
    $('saldo').textContent = '';
    $('base').textContent = '';
    return $('meses').replaceChildren();
  }
  $('saldo').replaceChildren(`${euros(d.saldo)} € `, nodo('span', `el ${fecha(d.fecha)}, ${d.de === 'extracto' ? (LLANO ? 'según los movimientos del banco' : 'según el extracto') : 'escrito a mano'}`));
  $('base').textContent = d.base.meses.length
    ? LLANO ? `Cada mes suelen entrar ${euros(d.base.entradas)} €, salir ${euros(d.base.salidas)} € en gastos del negocio y otros ${euros(d.base.personal)} € que sacas para ti (media de ${d.base.meses.join(', ')}; sin contar impuestos).`
    : `Cada mes suelen entrar ${euros(d.base.entradas)} € y salir ${euros(d.base.salidas)} € del negocio y ${euros(d.base.personal)} € en traspasos y gastos personales (media de ${d.base.meses.join(', ')}; sin impuestos).`
    : '';
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...(LLANO ? ['Mes', 'Lo que entra', 'Gastos del negocio', 'Lo que sacas para ti', 'Impuestos', 'Lo que queda al acabar']
    : ['Mes', 'Entradas', 'Salidas del negocio', 'Traspasos y personal', 'Impuestos', 'Saldo al acabar']).map(x => nodo('th', x)));
  for (const m of d.meses) {
    const tr = nodo('tr'), imp = nodo('td', undefined, 'num');
    const suma = m.impuestos.reduce((s, x) => s + x.importe, 0);
    imp.append(euros(suma));
    if (m.impuestos.length) {
      const ul = nodo('ul', undefined, 'detalle');
      ul.append(...m.impuestos.map(x => nodo('li', `${deModelo(x.texto)}, ${fecha(x.fecha).slice(0, 5)}: ${euros(x.importe)} €${x.estimado ? ` (estimado${x.como ? `, ${x.como}` : ''})` : ''}`)));
      imp.append(ul);
    }
    tr.append(nodo('td', m.mes + (m.parte < 1 ? ' (lo que queda)' : '')), nodo('td', euros(m.entradas), 'num'), nodo('td', euros(m.salidas), 'num'),
      nodo('td', euros(m.personal), 'num'), imp, nodo('td', euros(m.saldo), 'num' + (m.saldo < 0 ? ' rojo' : '')));
    b.append(tr);
  }
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  $('meses').replaceChildren(t);
}

async function cargar(cuerpo) {
  try {
    const r = await pedir(cuerpo ? 'tesoreria/guardar' : 'tesoreria', cuerpo);
    if (r.error) throw new Error(r.error);  // no se ha guardado (una fecha que no existe): lo de antes sigue a la vista
    d = r;
    pintar();
  } catch (e) {
    for (const k in cuerpo) tocadas.add(k);
    avisar(e.message);
  }
}

let conSuFecha = false;  // quien pone la fecha a mano sabe de qué día es su saldo
const tocadas = new Set();  // solo se manda lo que se ha tocado (el saldo va con su día): lo demás puede haberlo cambiado otra persona
$('escrito').addEventListener('input', e => {
  for (const k of e.target.name === 'colchon' ? ['colchon'] : ['saldo', 'fecha']) tocadas.add(k);
  // el saldo es el de hoy: sin la fecha no se usaba, y nada decía que faltaba
  if (e.target.name === 'fecha') conSuFecha = true;
  else if (e.target.name === 'saldo' && !conSuFecha) $('escrito').fecha.value = elDia();
  clearTimeout(espera);
  espera = setTimeout(() => {
    const van = Object.fromEntries([...tocadas].map(k => [k, $('escrito')[k].value.trim()]));
    tocadas.clear();
    cargar(van);
  }, 600);
});
$('escrito').addEventListener('focusout', e => { if (e.target.inputMode === 'decimal') escribirImporte(e.target); });
$('escrito').addEventListener('submit', e => e.preventDefault());
perfil().then(p => {
  LLANO = LLANOS.includes(p?.nivel);
  MODELOS = p?.modelos_llanos || {};
  if (LLANO) decirLlano(document.querySelector('main'));
  cargar();
});
