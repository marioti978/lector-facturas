'use strict';
// La contabilidad de un año (`contable.py`). Lo que escribe una persona (la apertura, los ajustes, el reparto del resultado y los datos del depósito) se guarda apartado por
// apartado, cada uno con su versión: lo escrito en uno y sin guardar no se vuelve a pintar al guardar otro, y se avisa antes de irse.
let d = null, dep = null, libros = null, plan = {}, soloVer = false, editando = null;  // editando: el asiento de ajuste que se está cambiando, como estaba
const sucio = new Set(), version = {}, SIN_GUARDAR = { apertura: 'la apertura', ajuste: 'un asiento de ajuste', reparto: 'el reparto del resultado', deposito: 'los datos del depósito' };

function boton(texto, hacer, clase = 'usar') {
  const b = nodo('button', texto, clase);
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

// Lo que no tiene vuelta atrás pide otra pulsación
const conSeguro = (texto, seguro, hacer) => boton(texto, e => {
  if (e.target.dataset.seguro) return hacer();
  e.target.dataset.seguro = '1';
  e.target.textContent = seguro;
});

function tabla(cabeza, filas, numeros = []) {
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...cabeza.map((x, i) => nodo('th', x, numeros.includes(i) ? 'num' : undefined)));
  b.append(...filas.map(f => {
    if (f instanceof Node) return f;
    const tr = nodo('tr');
    tr.append(...f.map((v, i) => {
      const td = nodo('td', v instanceof Node ? undefined : typeof v === 'number' ? euros(v) : v ?? '', numeros.includes(i) ? 'num' : undefined);
      if (v instanceof Node) td.append(v);
      return td;
    }));
    return tr;
  }));
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  return t;
}
const marcado = texto => { const li = nodo('li'); li.append(nodo('mark', texto)); return li; };
const deLaCuenta = c => { const b = boton(c, () => verMayor(c)); b.title = 'Ver su mayor'; return b; };

// --- lo que se enseña ---

function lado(titulo, masas, total) {
  const div = nodo('div', undefined, 'lado');
  div.append(nodo('h3', titulo));
  for (const [masa, cuentas, suma] of masas.filter(m => m[1].length)) {
    div.append(tabla([masa, ''], [...cuentas.map(([c, n, i]) => { const x = nodo('span'); x.append(deLaCuenta(c), ` ${n}`); return [x, i]; }), [nodo('b', 'Total'), suma]], [1]));
  }
  div.append(nodo('p', `Total: ${euros(total)} €`, 'total'));
  return div;
}

const elUltimo = () => d.hasta || `${d.año}-12-31`;
function pintarAlDia() {  // el balance, los resultados y las sumas, a 31 de diciembre o al final de un trimestre
  const s = $('dia');
  s.replaceChildren(...[`${d.año}-12-31`, ...d.dias].map(x => { const o = nodo('option', `a ${fecha(x)}`); o.value = x; return o; }));
  s.value = elUltimo();
  $('dia-nota').hidden = !d.hasta;
  $('balance-titulo').textContent = `Balance a ${fecha(elUltimo())}`;
  $('balance').replaceChildren(lado('Activo', d.balance.activo, d.balance.total_activo), lado('Patrimonio neto y pasivo', d.balance.pasivo, d.balance.total_pasivo));
  $('pyg').replaceChildren(tabla(['Partida', 'Importe'], [...d.pyg.filas, [nodo('b', d.hasta ? 'Resultado hasta ese día' : 'Resultado del ejercicio'), d.pyg.resultado]], [1]));
  const suma = k => centimos(d.sumas.reduce((n, x) => n + x[k], 0));
  $('sumas').replaceChildren(tabla(['Cuenta', 'Nombre', 'Debe', 'Haber', 'Saldo deudor', 'Saldo acreedor'],
    [...d.sumas.map(x => [deLaCuenta(x.cuenta), x.nombre, x.debe, x.haber, x.deudor || '', x.acreedor || '']), [nodo('b', 'Total'), '', ...['debe', 'haber', 'deudor', 'acreedor'].map(suma)]], [2, 3, 4, 5]));
}

function pintarFalta() {
  const ya = d.marcas?.['200'];
  $('falta-caja').hidden = !d.pendiente.length;
  $('falta').replaceChildren(...d.pendiente.map(x => avisoLi(x.texto, 'revisa', undefined, { enlace: x.donde, texto: 'Ir allí' })));
  $('comprobaciones').replaceChildren(...d.comprobaciones.map(c => {
    const li = nodo('li', `${c.cuadra ? '✓' : '✗'} ${c.que}: ${euros(c.contabilidad)} € y ${euros(c.modelos)} €`);
    if (!c.cuadra) li.className = 'marca';
    return li;
  }));
  $('avisos-contables').replaceChildren(
    ...(ya ? [avisoLi(`El 200 de ${d.año} consta como presentado el ${fecha(ya)}: si cambias algo de este año, ya no va en él. Se compara con lo que se presentó y, si sale distinto, se dice.`, 'ojo')] : []),
    ...d.avisos.map((a, i) => avisoLi(a, 'revisa', undefined, d.avisos_donde[i])));
}

const punto = x => {
  const li = nodo('li', undefined, `punto-${x.estado}`);
  li.append(nodo('b', `${{ falta: '✗', bien: '✓' }[x.estado] || '·'} ${x.que}`), x.detalle ? nodo('span', `: ${x.detalle}`) : '', ...(x.estado === 'bien' || !x.donde ? [] : irAhi({ enlace: x.donde, texto: x.donde.startsWith('/ayuda') ? 'Más en la ayuda' : 'Ir allí' })));
  return li;
};
function pintarCierre(puntos) {  // la lista del cierre (`cierre.py`): lo que falta, a la vista; lo que está bien, plegado; y lo que no se puede comprobar aquí
  const de = estado => puntos.filter(x => x.estado === estado), falta = de('falta'), bien = de('bien'), saber = de('saber');
  $('cierre-cuantos').textContent = falta.length ? `Para cerrar ${d.año} ${falta.length === 1 ? 'falta una cosa' : `faltan ${falta.length} cosas`}:` : `De lo que se puede comprobar aquí, para cerrar ${d.año} no falta nada.`;
  $('cierre-falta').replaceChildren(...falta.map(punto));
  $('cierre-hecho').hidden = !bien.length;
  $('cierre-hecho').querySelector('summary').textContent = bien.length === 1 ? 'Una cosa está bien' : `${bien.length} cosas están bien`;
  $('cierre-hecho').querySelector('ul').replaceChildren(...bien.map(punto));
  $('cierre-saber').hidden = !saber.length;
  $('cierre-saber').querySelector('ul').replaceChildren(...saber.map(punto));
}

// --- los libros: el mayor de una cuenta y el diario, que se piden la primera vez que hacen falta ---

async function losLibros() {
  if (libros) return libros;
  const r = await pedir(`contabilidad/${d.año}/diario`);
  if (r.error) throw new Error(r.error);
  return libros = r;
}

async function verMayor(c, quien = '') {
  let m;
  try { m = (await losLibros()).mayor[c]; } catch (e) { return avisar(e.message); }
  if (!m) return avisar(`La ${c} no tiene ningún apunte en ${d.año}.`);
  const hasta = m.apuntes.filter(x => x.fecha <= elUltimo()), quienes = [...new Set(hasta.map(x => x.tercero).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'es')), de = $('mayor-de');
  let saldo = 0;
  $('mayor-caja').hidden = false;
  $('mayor-titulo').textContent = `Mayor de la ${c} ${m.nombre}${d.hasta ? `, hasta el ${fecha(d.hasta)}` : ''}`;
  de.hidden = quienes.length < 2;  // de quién: en las de clientes y proveedores, el saldo de cada uno
  de.querySelector('select').replaceChildren(...['', ...quienes].map(x => { const o = nodo('option', x || 'De todos'); o.value = x; return o; }));
  de.querySelector('select').value = quien;
  de.querySelector('select').onchange = e => verMayor(c, e.target.value);
  $('mayor').replaceChildren(tabla(['Asiento', 'Fecha', 'Concepto', 'De quién', 'Debe', 'Haber', 'Saldo'], hasta.filter(x => !quien || x.tercero === quien).map(x => {
    const b = boton(String(x.n), () => verAsiento(x.n));
    b.title = 'Ver el asiento en el diario';
    saldo = centimos(saldo + x.debe - x.haber);
    return [b, fecha(x.fecha), x.concepto, x.tercero, x.debe || '', x.haber || '', saldo];
  }), [4, 5, 6]));
  $('mayor-titulo').scrollIntoView({ block: 'start' });
}

const DE_UNA_VEZ = 200;  // asientos del diario que se pintan de una vez
async function pintarDiario(cuantosVer = DE_UNA_VEZ) {
  let l;
  try { l = await losLibros(); } catch (e) { return avisar(e.message); }
  const desde = $('diario-desde').value, hasta = $('diario-hasta').value, palabras = sinTildes($('diario-buscar').value).split(/\s+/).filter(Boolean);
  const dice = a => a.busca ??= sinTildes(` ${a.concepto} ${a.origen} ${a.apuntes.map(x => [x.cuenta, x.nombre, x.tercero, ...[x.debe, x.haber].filter(Boolean).map(n => `${euros(n)} ${n.toFixed(2)} ${n.toFixed(2).replace('.', ',')}`)].join(' ')).join(' ')}`.replace(/[«»(),;:]\s|\s[«(]/g, ' '));
  const salen = l.asientos.filter(a => (!desde || a.fecha >= desde) && (!hasta || a.fecha <= hasta) && palabras.every(p => dice(a).includes(` ${p}`)));
  const suma = centimos(salen.reduce((n, a) => n + a.apuntes.reduce((m, x) => m + x.debe, 0), 0)), caja = $('diario-cuantos'), filas = [];
  caja.replaceChildren(`${salen.length === l.asientos.length ? `${cuantos(salen.length, 'asiento')}` : `${salen.length} de ${cuantos(l.asientos.length, 'asiento')}`}, ${euros(suma)} € al debe y al haber. `);
  if (desde || hasta || palabras.length) caja.append(boton('Ver todos', () => { for (const k of ['desde', 'hasta', 'buscar']) $(`diario-${k}`).value = ''; pintarDiario(); }));
  for (const a of salen.slice(0, cuantosVer)) {
    const tr = nodo('tr', undefined, 'asiento'), concepto = nodo('td');
    tr.dataset.cual = `asiento-${a.n}`;
    concepto.colSpan = 5;
    concepto.append(nodo('b', a.concepto), a.origen && a.origen !== a.concepto ? nodo('small', ` ${a.origen}`) : '');
    tr.append(nodo('td', String(a.n)), nodo('td', fecha(a.fecha)), concepto);
    filas.push(tr, ...a.apuntes.map(x => ['', '', deLaCuenta(x.cuenta), x.nombre, x.tercero, x.debe || '', x.haber || '']));
  }
  $('diario').replaceChildren(salen.length ? tabla(['Asiento', 'Fecha', 'Cuenta', 'Nombre', 'De quién', 'Debe', 'Haber'], filas, [5, 6]) : nodo('p', 'Ningún asiento con eso.'),
    ...(salen.length > cuantosVer ? [boton(`Ver los otros ${salen.length - cuantosVer}`, () => pintarDiario(Infinity))] : []));
}

async function verAsiento(n) {
  let a;
  try { a = (await losLibros()).asientos.find(x => x.n === n); } catch (e) { return avisar(e.message); }
  $('diario-desde').value = $('diario-hasta').value = a.fecha;
  $('diario-buscar').value = '';
  $('diario-caja').open = true;
  await pintarDiario(Infinity);
  irACasilla(`asiento-${n}`);
}

// --- guardar un apartado ---

// Lo que no vale se dice debajo de su botón y se queda ahí: el aviso de abajo se va solo. Si se ha guardado en otra ventana, se elige con qué quedarse: lo escrito no se pierde, ni lo que
// se escriba mientras se guarda (vuelve a marcar su apartado, y entonces no se pinta encima). `leer()`: lo que se manda
async function guardar(parte, ruta, leer, alGuardar) {
  const caja = $(`${parte}-mal`), decir = (texto, ...mas) => { const p = nodo('p'); p.append(nodo('mark', texto), ...mas); caja.replaceChildren(p); }, estaba = sucio.has(parte);
  caja.replaceChildren();
  sucio.delete(parte);
  try {
    const r = await pedir(ruta, { version: version[parte], ...leer() });
    if (r.ok) {
      version[parte] = { apertura: r.apertura, reparto: r.cuentas_anuales?.reparto, deposito: r }[parte]?.version;
      await alGuardar(r);
      return true;
    }
    if (!r.version) decir(r.error);
    else {
      decir(r.error, ' ', boton('Guardar lo de aquí, en vez de aquello', () => { version[parte] = r.version; return guardar(parte, ruta, leer, alGuardar); }), ' ',
        boton('Quedarme con aquello', async () => {
          sucio.delete(parte);
          caja.replaceChildren();
          await pedir(`contabilidad/${d.año}`).then(repintar).catch(e => avisar(e.message));
        }));
    }
  } catch (e) { decir(e.message); }
  if (estaba) sucio.add(parte);
  return false;
}

// Con lo que contesta el servidor al guardar: la página entera, menos lo que está a medio escribir
async function repintar(r, dicho) {
  if (r.año !== d.año) return;
  d = r;
  libros = null;
  pintar();
  if (dicho) avisar(dicho);
  await loDemas();
}

// --- la apertura y los ajustes: líneas de cuenta, debe y haber ---

const nombreCuenta = c => { for (let n = c.length; n > 2; n--) if (Object.hasOwn(plan, c.slice(0, n))) return plan[c.slice(0, n)]; return ''; };
function decirCuenta(tr) {
  const c = tr.querySelector('[data-k="cuenta"]').value.trim(), td = tr.querySelector('.dicho'), n = nombreCuenta(c), mal = c.length > 2 && !n && Boolean(Object.keys(plan).length);
  td.textContent = n || (mal ? 'no está en el plan' : '');
  td.classList.toggle('mal', mal);
}
function linea(f = {}) {
  const tr = nodo('tr'), x = nodo('td');
  tr.append(...['cuenta', '', 'debe', 'haber'].map(k => {
    const td = nodo('td', undefined, k ? undefined : 'dicho'), i = nodo('input');
    if (!k) return td;
    i.dataset.k = k;
    i.value = f[k] || '';
    i.autocomplete = 'off';
    i.setAttribute('aria-label', minuscula(k));
    i.inputMode = k === 'cuenta' ? 'numeric' : 'decimal';
    if (k === 'cuenta') i.setAttribute('list', 'plan');
    td.append(i);
    return td;
  }));
  const quitar = boton('×', () => {
    const suyo = tr.parentElement;
    tr.remove();
    suyo.dispatchEvent(new Event('input', { bubbles: true }));
  }, '');
  quitar.setAttribute('aria-label', 'Quitar la línea');
  x.append(quitar);
  tr.append(x);
  decirCuenta(tr);
  return tr;
}
const leerLineas = caja => [...$(caja).querySelectorAll('tbody tr')].map(tr => Object.fromEntries([...tr.querySelectorAll('input')].map(i => [i.dataset.k, i.value.trim()]))).filter(f => f.cuenta || f.debe || f.haber);
const pintarLineas = (caja, filas, enBlanco = 1) => $(caja).replaceChildren(tabla(['Cuenta', 'Nombre', 'Debe', 'Haber', ''], [...filas, ...Array(enBlanco).fill({})].map(linea), [2, 3]));
function sumaLineas(caja) {
  const s = { debe: 0, haber: 0, mal: false };
  for (const f of leerLineas(caja)) for (const k of ['debe', 'haber']) Number.isFinite(cantidad(f[k])) ? s[k] = centimos(s[k] + cantidad(f[k])) : s.mal = true;
  return s;
}
function comoCuadra({ debe, haber, mal }) {
  const dif = centimos(debe - haber);
  return !debe && !haber && !mal ? '' : `Debe ${euros(debe)} € · Haber ${euros(haber)} € · ${mal ? 'hay un importe que no se entiende' : dif ? `faltan ${euros(Math.abs(dif))} € al ${dif > 0 ? 'haber' : 'debe'}` : 'cuadra'}`;
}
// Al escribir en una: el nombre de la cuenta, lo que falta para que cuadre y siempre otra línea en blanco debajo
function alEscribirLineas(caja, sumar) {
  $(caja).addEventListener('input', e => {
    const tr = e.target.closest('tr'), cuerpo = $(caja).querySelector('tbody');
    if (tr && e.target.dataset?.k === 'cuenta') decirCuenta(tr);
    if (!cuerpo.lastElementChild || [...cuerpo.lastElementChild.querySelectorAll('input')].some(i => i.value.trim())) cuerpo.append(linea());
    sumar();
  });
  $(caja).addEventListener('focusout', e => { if (e.target.inputMode === 'decimal') { escribirImporte(e.target); sumar(); } });
}

function sumarApertura() {
  $('apertura-suma').textContent = comoCuadra(sumaLineas('apertura'));
  const r = sumaLineas('anterior'), en129 = leerLineas('apertura').filter(f => f.cuenta.startsWith('129')).reduce((n, f) => n + (cantidad(f.haber) || 0) - (cantidad(f.debe) || 0), 0);
  $('anterior-suma').textContent = r.debe || r.haber ? `Resultado de ${d.año - 1}: ${euros(centimos(r.haber - r.debe))} €. En la apertura, la 129 lleva ${euros(centimos(en129))} €.` : '';
}
function pintarApertura() {
  const a = d.apertura, o = a.origen;
  $('apertura-origen').textContent = o === 'Escrita a mano' ? 'La apertura es la escrita a mano.' : o.startsWith('Cierre') ? `La apertura sale del ${o.toLowerCase()}, llevado con el programa.`
    : o.startsWith('Constitución') ? `La sociedad se constituyó este año: no hay nada que abrir. El primer asiento es el de su constitución, con el capital.`
      : 'La apertura sale de los bienes de inversión de años anteriores y del saldo del banco del extracto (no se lleva aquí el año anterior).';
  $('cotejo').replaceChildren(...a.cotejo.map(x => {
    const li = avisoLi(x.texto, 'revisa', 'No coincide');
    if (x.que === 'bienes') li.append(...irAhi({ enlace: `/anual#${d.año}/bienes`, texto: 'Ir a «Bienes de inversión»' }));
    if (!soloVer) for (const [texto, campo, valor] of x.poner) li.append(' ', boton(texto, e => poner(e.target, campo, valor)));
    return li;
  }));
  if (sucio.has('apertura')) return;
  version.apertura = a.version;
  pintarLineas('apertura', a.filas);
  pintarLineas('anterior', a.anterior);
  $('anterior-titulo').textContent = `Gastos e ingresos de ${d.año - 1}`;
  $('apertura-quitar').hidden = !a.filas.length;
  $('apertura-caja').open = Boolean(a.filas.length);
  $('saldos-avisos').replaceChildren();
  $('apertura-mal').replaceChildren();
  sumarApertura();
}
async function poner(b, campo, valor) {  // lo de la apertura que en «Datos del año» falta o es otra cosa
  b.disabled = true;
  try {
    const r = await pedir(`contabilidad/${d.año}/dato`, { campo, valor });
    if (!r.ok) throw new Error(r.error);
    await repintar(r, 'Puesto en «Datos del año».');
  } catch (e) {
    b.disabled = false;
    avisar(e.message);
  }
}
const guardarApertura = (leer, dicho) => guardar('apertura', `contabilidad/${d.año}/apertura`, leer, r => repintar(r, dicho));

function nuevoAjuste(x = null) {  // el formulario, en blanco o con uno de los que hay, para cambiarlo
  editando = x;
  pintarLineas('ajuste-lineas', x?.apuntes || [], x ? 1 : 2);
  $('ajuste-fecha').value = x?.fecha || `${d.año}-12-31`;
  $('ajuste-concepto').value = x?.concepto || '';
  $('ajuste-no-deduce').checked = x?.no_deduce === 'si';
  $('ajuste-guardar').textContent = x ? 'Guardar el cambio' : 'Guardar el asiento';
  $('ajuste-dejar').hidden = !x;
  $('ajuste-mal').replaceChildren();
  sucio.delete('ajuste');
  sumarAjuste();
}
const sumarAjuste = () => { $('ajuste-suma').textContent = comoCuadra(sumaLineas('ajuste-lineas')); };
function pintarAjustes() {
  $('ajustes').replaceChildren(...(d.ajustes.filas.length ? d.ajustes.filas.map(x => {
    const li = nodo('li'), ul = nodo('ul');
    li.append(nodo('b', `${fecha(x.fecha)} · ${x.concepto || 'Ajuste'}`), x.no_deduce && d.impuesto ? ' · no cuenta en el Impuesto sobre Sociedades' : '');
    ul.append(...x.apuntes.map(l => nodo('li', `${l.cuenta} ${nombreCuenta(l.cuenta)}: ${[['debe', l.debe], ['haber', l.haber]].filter(([, n]) => n).map(([k, n]) => `${k} ${Number.isFinite(cantidad(n)) ? euros(cantidad(n)) : n} €`).join(' y ')}`)));
    if (!soloVer) {
      const p = nodo('p');
      p.append(boton('Cambiar', () => {
        nuevoAjuste(x);
        $('ajuste-caja').open = true;
        $('ajuste-caja').scrollIntoView({ block: 'nearest' });
        $('ajuste-concepto').focus();
      }), ' ', conSeguro('Quitar', 'Pulsa otra vez para quitarlo', () => cambiarAjustes(l => queSiga(l, x).filter(y => y.id !== x.id), 'Asiento quitado.')));
      li.append(ul, p);
    } else li.append(ul);
    return li;
  }) : [nodo('li', 'Ninguno.', 'tenue')]));
}
// El que se cambia o se quita tiene que seguir en la lista de ahora como se veía aquí: si no, lo que otra persona hubiera cambiado en él se perdía sin decirlo
function queSiga(lista, x) {
  if (!x || JSON.stringify(lista.find(y => y.id === x.id)) === JSON.stringify(x)) return lista;
  if (editando?.id === x.id) editando = lista.find(y => y.id === x.id) || null;
  throw new Error('Ese asiento se ha cambiado en otra ventana después de abrir esta página, y no se ha hecho nada. Ya sale aquí como está ahora: míralo y, si hace falta, vuelve a hacerlo.');
}
// `cambio(lista)`: cómo queda. Si entretanto se ha guardado otro asiento en otra ventana, se hace sobre la lista de ahora: no se pisan
async function cambiarAjustes(cambio, dicho, otraVez = true) {
  const caja = $('ajuste-mal');
  caja.replaceChildren();
  try {
    const r = await pedir(`contabilidad/${d.año}/ajustes`, { version: d.ajustes.version, ajustes: cambio(d.ajustes.filas) });
    if (r.version && otraVez) {
      d.ajustes = (await pedir(`contabilidad/${d.año}`)).ajustes;
      return cambiarAjustes(cambio, dicho, false);
    }
    if (!r.ok) throw new Error(r.error);
    await repintar(r, dicho);
    return true;
  } catch (e) {
    pintarAjustes();
    caja.replaceChildren(nodo('mark', e.message));
    $('ajuste-caja').open = true;
    return false;
  }
}

// --- el impuesto y las cuentas anuales de una sociedad ---

function pintarImpuesto() {
  $('impuesto-caja').hidden = !d.impuesto;
  if (!d.impuesto) return;
  const m = d.impuesto['200'], de = t => t.startsWith('Aumentos') ? m.aumentos : t.startsWith('Disminuciones') ? m.disminuciones : [], [deLaBase, delPago] = d.impuesto.casillas_202;
  $('m200').replaceChildren(tabla([`Modelo 200 de ${d.año}`, 'Importe'], m.filas.map(([t, i], n) => {
    const caja = nodo('span');
    caja.append(nodo(n === m.filas.length - 1 ? 'b' : 'span', t), m.casillas[n] ? nodo('span', ` [${m.casillas[n]}]`, 'tenue') : '',
      ...de(t).map(([que, cuanto]) => nodo('small', `${que}: ${euros(cuanto)} €`)));  // de qué sale, uno a uno
    return [caja, i];
  }), [1]));
  const sin = d.impuesto.pagos_202.some(x => x.falta), p = nodo('p', undefined, 'tenue'), a = nodo('a', '«Datos del año»');
  a.href = `/trimestre#${d.año}/4/datos-base_202`;
  p.append('La base que falta se escribe en ', a, ': la cuota íntegra de aquel 200 menos las deducciones y lo retenido, o un 0 si no hubo cuota.');
  $('m202').replaceChildren(tabla(['Pago fraccionado (202)', 'Hasta el', `Base [${deLaBase}]`, `Pago [${delPago}]`], d.impuesto.pagos_202.map(x => [x.periodo + (d.marcas[`202 ${x.periodo}`] ? ', presentado' : ''), fecha(x.fecha),
    x.falta ? 'falta' : x.base, x.falta ? '?' : x.pago]), [2, 3]), ...(sin ? [p] : []));
  // lo que consta como presentado y ahora saldría distinto (`sociedades.cambiados`)
  $('impuesto-corregir').replaceChildren(...d.impuesto.cambiados.map(x => {
    const art = nodo('article');
    art.append(nodo('h3', `El ${x.dicho} no sale como se presentó`), tabla(['', `Presentado el ${fecha(x.dia)}`, 'Ahora'], x.filas, [1, 2]), nodo('p', x.hacer));
    if (x.corrige && !soloVer) art.append(boton(x.clave === '200' ? 'Ya he presentado la rectificativa' : 'Ya he presentado el complementario', async e => {
      e.target.disabled = true;
      try {
        await pedir('presentado', { año: d.año, claves: [x.clave], de_nuevo: true });
        await repintar(await pedir(`contabilidad/${d.año}`), 'Apuntado. Desde ahora, lo presentado es lo de ahora.');
      } catch (y) {
        e.target.disabled = false;
        avisar(y.message);
      }
    }));
    return art;
  }));
}

function pintarCuentasAnuales() {
  $('ca-caja').hidden = !d.cuentas_anuales;
  if (!d.cuentas_anuales) return;
  const ca = d.cuentas_anuales, ver = l => l.filter(([c, , n, a, b]) => a || b || n === 0 && ['10000', '30000', '49500'].includes(c));
  const cab = ['Código', 'Partida', `${d.año}`, ...(ca.hay_anterior ? [`${d.año - 1}`] : [])];
  const fila = ([c, t, n, a, b]) => [c, n === 0 ? nodo('b', t) : t, a, ...(ca.hay_anterior ? [b ?? ''] : [])];
  $('ca-balance').replaceChildren(tabla(cab, ver(ca.balance).map(fila), [2, 3]));
  $('ca-pyg').replaceChildren(tabla(cab, ver(ca.pyg).map(fila), [2, 3]));
  $('ca-errores').replaceChildren(...(ca.errores.length ? ca.errores.map(marcado)
    : [nodo('li', '✓ Cuadra: activo = patrimonio neto y pasivo, el resultado del balance es el de la cuenta de resultados y cada total es la suma de sus partes.')]), ...ca.avisos.map(marcado));
  pintarReparto();
}

const casillasReparto = () => Object.fromEntries([...$('reparto').querySelectorAll('input[data-k]')].map(i => [i.dataset.k, i.value.trim()]));
function sumarReparto() {
  const r = d.cuentas_anuales.reparto, x = casillasReparto(), va = centimos(Object.entries(x).reduce((n, [k, v]) => k === 'retencion' ? n : n + (cantidad(v) || 0), 0)), dif = centimos(r.resultado - va);
  const dado = cantidad(x['526']) || 0, caja = $('reparto-suma'), reservas = centimos((cantidad(x['113']) || 0) + dif);
  $('reparto').querySelector('.retencion').hidden = !dado;
  $('reparto').querySelector('[data-k="retencion"]').placeholder = euros(centimos(dado * r.tipo_retencion / 100));
  caja.replaceChildren(`Repartido: ${euros(va)} € de ${euros(r.resultado)} €. ${dif ? `${dif > 0 ? 'Faltan' : 'Sobran'} ${euros(Math.abs(dif))} €. ` : 'Suma lo mismo.'}`);
  if (dif && reservas >= 0) caja.append(boton(dif > 0 ? 'Ponerlo en reservas voluntarias' : 'Quitarlo de reservas voluntarias', () => {
    const i = $('reparto').querySelector('[data-k="113"]');
    i.value = reservas ? euros(reservas) : '';
    i.dispatchEvent(new Event('input', { bubbles: true }));
  }));
}
function pintarReparto() {
  const r = d.cuentas_anuales.reparto, hay = r.resultado > 0, texto = { true: 'Es lo que se ha escrito. Va a la memoria, a la certificación, al depósito y a la apertura del año siguiente.',
    false: 'Es lo que se propone según la ley: compensar pérdidas, reserva legal y lo demás a reservas. Si la junta acuerda otra cosa (un dividendo, un remanente), escríbelo: va a la memoria, a la certificación, al depósito y a la apertura del año siguiente.' };
  $('reparto-dicho').textContent = hay ? texto[r.escrito] : r.resultado ? 'No hay beneficio que repartir: la pérdida pasa a resultados negativos de ejercicios anteriores.' : 'El resultado es cero: no hay nada que aplicar.';
  $('reparto-avisos').replaceChildren(...[r.error, ...r.avisos].filter(Boolean).map(marcado));
  $('reparto-botones').hidden = $('reparto-suma').hidden = !hay || soloVer;
  $('reparto-quitar').hidden = !r.escrito;
  if (!hay || soloVer) return $('reparto').replaceChildren(...(r.resultado ? [tabla(['Destino', 'Importe'], r.filas.map(([t, , i]) => [t, i]), [1])] : []));
  if (sucio.has('reparto')) return;
  version.reparto = r.version;
  const va = Object.fromEntries(r.filas.map(([, c, i]) => [c, i])), casilla = (k, valor, nombre) => {
    const i = nodo('input');
    Object.assign(i, { inputMode: 'decimal', value: valor, autocomplete: 'off' });
    i.dataset.k = k;
    i.setAttribute('aria-label', nombre);
    return i;
  };
  const retencion = nodo('tr', undefined, 'retencion'), dicho = nodo('td', `Del dividendo, lo que se retiene a los socios (en blanco, el ${r.tipo_retencion} %; nada, un 0, si el socio es una sociedad con el 5 % o más)`), td = nodo('td', undefined, 'num');
  td.append(casilla('retencion', r.retencion_escrita, 'Lo que se retiene del dividendo'));
  retencion.append(dicho, td);
  $('reparto').replaceChildren(tabla(['Destino', 'Importe'], [...r.destinos.map(([c, t]) => [`${t} (${c.slice(0, 4)})`, casilla(c, va[c] ? euros(va[c]) : '', t)]), retencion], [1]));
  $('reparto-mal').replaceChildren();
  sumarReparto();
}
const guardarReparto = (leer, dicho) => guardar('reparto', `contabilidad/${d.año}/reparto`, leer, r => repintar(r, dicho));

// --- el depósito ---

const TITULAR = [['nombre', 'Apellidos, nombre'], ['tipo_doc', 'Documento'], ['doc', 'Número'], ['pais_doc', 'País del documento'], ['nacimiento', 'Nacimiento'],
  ['nacionalidad', 'Nacionalidad'], ['residencia', 'Residencia'], ['directa', '% directo'], ['indirecta', '% indirecto']];
const elegir = (opciones, valor) => {
  const s = nodo('select');
  s.append(...opciones.map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
  s.value = valor;
  return s;
};
// Una casilla del depósito, marcada si es de lo que falta: así no hay que buscarla entre las cuarenta
function campo(k, texto, i) {
  const l = nodo('label', texto);
  i.name = k;
  l.append(i);
  l.classList.toggle('duda', dep.falta.some(f => f === texto || f.startsWith(`${texto}:`)));
  return l;
}
const deTexto = (valor, tipo = 'text') => Object.assign(nodo('input'), { type: tipo, value: valor || '' });

function pintarDeposito() {
  version.deposito = dep.version;
  $('dep-datos').replaceChildren(...dep.campos.map(([k, texto]) => campo(k, texto, k === 'registro'
    ? elegir([['', 'Elige…'], ...Object.entries(dep.registros).map(([c, n]) => [c, `${n} (${c})`]).sort((a, b) => a[1].localeCompare(b[1], 'es'))], dep.datos[k] || '') : deTexto(dep.datos[k]))));
  $('dep-junta').replaceChildren(...dep.junta.map(([k, texto, que]) => campo(k, texto, typeof que === 'object' ? elegir([['', 'Elige…'], ...Object.entries(que)], dep.datos[k] || '')
    : que === 'texto' ? Object.assign(nodo('textarea'), { rows: 3, value: dep.datos[k] || '' }) : deTexto(dep.datos[k], que === 'fecha' ? 'date' : 'text'))));
  verJunta();
  $('dep-admin').value = (dep.datos.administradores || []).join('\n');
  $('dep-actualizacion').value = dep.datos.actualizacion || '1';
  $('dep-titulares').replaceChildren(tabla(TITULAR.map(([, n]) => n), [0, 1, 2].map(n => {
    const x = (dep.datos.titulares || [])[n] || {};
    return TITULAR.map(([k, nombre]) => {
      const i = k === 'tipo_doc' ? elegir(Object.entries(dep.tipos_doc), x[k] || '1') : deTexto(x[k] || (['pais_doc', 'nacionalidad', 'residencia'].includes(k) && x.nombre ? 'ES' : ''), k === 'nacimiento' ? 'date' : 'text');
      i.dataset.k = k;
      i.setAttribute('aria-label', nombre);
      return i;
    });
  })));
  $('dep-memoria').replaceChildren(...dep.memoria.map(([titulo, texto]) => {
    const l = nodo('label', titulo), a = nodo('textarea');
    a.rows = Math.min(8, 2 + Math.ceil(texto.length / 110));
    a.value = texto;
    a.dataset.titulo = titulo;
    l.classList.toggle('duda', /\[(completar|revisar)/.test(texto));
    l.append(a);
    if (dep.suyos.includes(titulo) && !soloVer) l.append(boton('Volver a lo que propone el programa', e => {
      e.preventDefault();
      a.value = Object.fromEntries(dep.borrador)[titulo];
      a.dispatchEvent(new Event('input', { bubbles: true }));
      e.target.remove();
    }));
    return l;
  }));
  // lo que falta en una casilla ya va marcado en ella: aquí, cuántas, y lo que no es de ninguna
  const suyas = new Set([...dep.campos, ...dep.junta].map(([, t]) => t)), enBlanco = dep.falta.filter(f => suyas.has(f)).length;
  $('dep-falta').replaceChildren(...(enBlanco ? [marcado(enBlanco === 1 ? 'Falta un dato: va marcado abajo.' : `Faltan ${enBlanco} datos: van marcados abajo.`)] : []),
    ...dep.falta.filter(f => !suyas.has(f)).map(marcado), ...(dep.falta.length ? [] : [nodo('li', '✓ Los datos y la memoria están completos.')]));
}

// Lo que solo se pide según lo elegido (cómo se convocó, quién preside…)
function verJunta() {
  const f = $('dep-junta'), valor = k => f.querySelector(`[name="${k}"]`).value;
  for (const [k, , , cuando] of dep.junta) {
    const l = f.querySelector(`[name="${k}"]`).closest('label');
    l.hidden = Boolean(cuando) && (!cuando[1].includes(valor(cuando[0])) || f.querySelector(`[name="${cuando[0]}"]`).closest('label').hidden);
  }
}

function leerDeposito() {
  const datos = Object.fromEntries([...$('dep-caja').querySelectorAll(':is(#dep-datos, #dep-junta) :is(input, select, textarea)')].map(i => [i.name, i.value.trim()]));
  datos.administradores = $('dep-admin').value.split('\n').map(x => x.trim()).filter(Boolean);
  datos.actualizacion = $('dep-actualizacion').value;
  datos.titulares = [...$('dep-titulares').querySelectorAll('tbody tr')].map(tr => Object.fromEntries([...tr.querySelectorAll('input, select')].map(i => [i.dataset.k, i.value.trim()])))
    .filter(x => x.nombre);
  // de la memoria, solo los apartados que se han tocado: los demás siguen a las cuentas
  return { datos, memoria: [...$('dep-memoria').querySelectorAll('textarea[data-tocado]')].map(a => [a.dataset.titulo, a.value]) };
}

async function cargarDeposito() {
  if (sucio.has('deposito')) return;  // está a medio escribir
  const año = d.año, r = await pedir(`deposito/${año}`);
  if (año !== d.año) return;
  $('dep-caja').hidden = Boolean(r.error);
  if (r.error) return;
  dep = r;
  pintarDeposito();
}
const guardarDeposito = dicho => guardar('deposito', `deposito/${d.año}/guardar`, leerDeposito, async r => {
  dep = r;
  if (!sucio.has('deposito')) pintarDeposito();
  avisar(dicho || (dep.falta.length ? 'Guardado. Lo que falta va marcado.' : 'Guardado: no falta nada.'));
  await cargarCierre();
});

async function prepararDeposito(con_pendientes = false) {
  const caja = $('dep-resultado');
  caja.replaceChildren();
  if (sucio.has('deposito') && !await guardarDeposito('Guardado.')) return;
  try {
    const r = await pedir(`deposito/${d.año}/preparar`, { con_pendientes });
    if (r.pendiente) {  // se puede hacer, pero falta algo por mirar: lo decide la persona
      const ul = nodo('ul');
      ul.append(...r.pendiente.map(x => avisoLi(x.texto, 'revisa', undefined, { enlace: x.donde, texto: 'Ir allí' })));
      caja.append(nodo('p', `${r.error} No se ha preparado nada.`), ul, boton('Lo he mirado: prepararlo así', () => prepararDeposito(true)));
    } else if (r.error) {
      const p = nodo('p');
      p.append(nodo('mark', r.error));
      caja.append(p);
    } else {
      const p = nodo('p', `Hecho en ${r.carpeta}: ${r.zip} y ${r.certificacion}. Huella digital (SHA-256): `);
      p.append(nodo('b', r.huella), '. La certificación lleva esta huella: fírmala y preséntala con el ZIP.');
      caja.append(p, boton('Abrir la carpeta', async () => {
        const x = await pedir('carpeta/abrir', { de: 'trimestres' }).catch(e => ({ error: e.message }));
        if (x.error) avisar(x.error);
      }));
    }
    caja.scrollIntoView({ block: 'nearest' });
  } catch (e) { avisar(e.message); }
}

// --- la página ---

const APARTADOS = [['falta', 'Por mirar'], ['cuadres', '¿Cuadra?'], ['cierre', 'Cerrar el año'], ['balance', 'Balance'], ['resultados', 'Resultados'], ['sumas', 'Sumas y saldos'], ['diario', 'Diario'], ['apertura', 'Apertura'],
  ['ajustes', 'Ajustes'], ['impuesto', '200 y 202'], ['cuentas-anuales', 'Cuentas anuales'], ['reparto', 'Reparto'], ['deposito', 'Depósito'], ['otro-programa', 'Otro programa']];
function pintarIndice() {
  const hay = cual => !document.querySelector(`[data-cual="${cual}"]`).closest('[hidden]');
  $('indice').replaceChildren(...APARTADOS.filter(([cual]) => hay(cual)).map(([cual, texto]) => {
    const a = nodo('a', texto);
    a.href = `/contabilidad#${d.año}/${cual}`;
    return a;
  }));
  $('contabilidad').style.setProperty('--indice', `${$('indice').offsetHeight}px`);  // para que al ir a un apartado no le tape el título
}
new ResizeObserver(() => $('contabilidad').style.setProperty('--indice', `${$('indice').offsetHeight}px`)).observe($('indice'));

function pintar() {
  $('negocio').textContent = d.negocio ? `${d.negocio}: contabilidad de ${d.año}` : `Contabilidad de ${d.año}`;
  document.title = `Contabilidad ${d.año}`;
  $('contabilidad').classList.toggle('sin-llevar', Boolean(d.error));  // en módulos o en recargo no hay nada que enseñar ni que pulsar, más que lo que falta para cerrar el año
  if (d.error) {
    $('comprobaciones').replaceChildren(nodo('li', d.error));
    $('falta-caja').hidden = true;
    for (const k of ['balance', 'pyg', 'sumas', 'avisos-contables']) $(k).replaceChildren();
    $('indice').hidden = true;
    return;
  }
  $('indice').hidden = false;
  for (const x of document.querySelectorAll('#contabilidad [data-sociedad]')) x.hidden = !d.impuesto;
  pintarFalta();
  pintarAlDia();
  pintarApertura();
  pintarAjustes();
  if (!sucio.has('ajuste')) nuevoAjuste();
  pintarImpuesto();
  pintarCuentasAnuales();
  $('mayor-caja').hidden = true;
  if ($('diario-caja').open) pintarDiario();
  pintarIndice();
}

async function cargarCierre() {
  const año = d.año, r = await pedir(`contabilidad/${año}/cierre`);
  if (año === d.año && !r.error) pintarCierre(r.puntos);
}
// Lo que se calcula aparte: la lista del cierre y, en una sociedad, el depósito
async function loDemas() {
  if (!d.cuentas_anuales) $('dep-caja').hidden = true;
  await Promise.all([cargarCierre(), d.cuentas_anuales ? cargarDeposito() : null]).catch(e => avisar(e.message));
  if (!d.error) pintarIndice();
}

async function cargar(año) {
  const r = await pedir('contabilidad' + (año ? '/' + año : ''));
  sucio.clear();
  $('pregunta')?.remove();
  d = r;
  dep = libros = null;
  for (const k of ['desde', 'hasta', 'buscar']) $(`diario-${k}`).value = '';
  for (const k of ['desde', 'hasta']) Object.assign($(`diario-${k}`), { min: `${d.año}-01-01`, max: `${d.año}-12-31` });
  Object.assign($('ajuste-fecha'), { min: `${d.año}-01-01`, max: `${d.año}-12-31` });
  $('dep-resultado').replaceChildren();
  $('deposito-mal').replaceChildren();
  $('año').replaceChildren(...d.años.map(a => { const o = nodo('option', a); o.value = a; o.selected = a === d.año; return o; }));
  history.replaceState(null, '', `/contabilidad#${d.año}`);
  pintar();
  await loDemas();
}

// Cambiar de año, y a qué apartado de él. Con algo a medio escribir se pregunta, que no se guarda solo
function otroAño(año, cual) {
  const sin = Object.keys(SIN_GUARDAR).filter(k => sucio.has(k)), ir = () => cargar(año).then(() => cual && verApartado(cual)).catch(e => avisar(e.message));
  $('pregunta')?.remove();
  if (!sin.length) return ir();
  $('año').value = d.año;
  const caja = nodo('div'), botones = nodo('p', undefined, 'botones');
  caja.id = 'pregunta';
  caja.setAttribute('role', 'group');
  caja.setAttribute('aria-label', 'Antes de seguir');
  botones.append(boton('Quedarme y guardarlo', () => { caja.remove(); verApartado({ ajuste: 'ajustes' }[sin[0]] || sin[0]); }), boton(`Ir a ${año} y perderlo`, ir));
  caja.append(nodo('p', `Has escrito ${seguidos(sin.map(k => SIN_GUARDAR[k]))} de ${d.año}, y no se ha guardado.`), botones);
  $('indice').after(caja);
  caja.scrollIntoView({ block: 'center' });
  botones.querySelector('button').focus();
}

async function verApartado(cual) {
  if (/^mayor-\d+$/.test(cual)) return verMayor(cual.slice(6));
  if ($(`${cual}-caja`)?.tagName === 'DETAILS') $(`${cual}-caja`).open = true;
  if (cual === 'diario') await pintarDiario();
  irACasilla(cual);
}
const DIRECCION = /^#(20\d\d)(?:\/([\w-]+))?$/;  // «#2026», «#2026/impuesto» o, con una cuenta, «#2026/mayor-430»
document.querySelector('main').addEventListener('click', e => {  // lo que lleva a esta misma página no la vuelve a cargar
  const a = e.target.closest('a'), m = a?.pathname === location.pathname && DIRECCION.exec(a.hash);
  if (!m?.[2] || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  if (Number(m[1]) === d?.año) verApartado(m[2]);
  else otroAño(Number(m[1]), m[2]);  // el navegador, con cambiar lo de detrás de «#», no carga nada
});

for (const [caja, parte] of [['apertura-caja', 'apertura'], ['ajuste-caja', 'ajuste'], ['reparto', 'reparto'], ['dep-caja', 'deposito']]) $(caja).addEventListener('input', () => { if (!soloVer) sucio.add(parte); });
alEscribirLineas('apertura', sumarApertura);
alEscribirLineas('anterior', sumarApertura);
alEscribirLineas('ajuste-lineas', sumarAjuste);
$('reparto').addEventListener('input', sumarReparto);
$('reparto').addEventListener('focusout', e => { if (e.target.inputMode === 'decimal') { escribirImporte(e.target); sumarReparto(); } });
$('dep-junta').addEventListener('input', verJunta);
$('dep-memoria').addEventListener('input', e => { e.target.dataset.tocado = '1'; });
for (const f of ['dep-datos', 'dep-junta']) $(f).addEventListener('submit', e => e.preventDefault());
for (const k of ['desde', 'hasta', 'buscar']) $(`diario-${k}`).addEventListener('input', () => { clearTimeout(pintarDiario.reloj); pintarDiario.reloj = setTimeout(() => pintarDiario(), k === 'buscar' ? 200 : 0); });
$('diario-caja').addEventListener('toggle', () => { if ($('diario-caja').open && !$('diario').children.length) pintarDiario(); });
$('mayor-cerrar').onclick = () => { $('mayor-caja').hidden = true; };
$('dia').onchange = async () => {
  try {
    const dia = $('dia').value, r = await pedir(`contabilidad/${d.año}${dia.endsWith('12-31') ? '' : `?hasta=${dia}`}`);
    Object.assign(d, { hasta: r.hasta, balance: r.balance, pyg: r.pyg, sumas: r.sumas });
    pintarAlDia();
    $('mayor-caja').hidden = true;
  } catch (e) { avisar(e.message); }
};
$('apertura-guardar').onclick = () => guardarApertura(() => ({ filas: leerLineas('apertura'), anterior: d.impuesto ? leerLineas('anterior') : [] }), 'Apertura guardada.');
$('apertura-quitar').replaceWith(Object.assign(conSeguro($('apertura-quitar').textContent, 'Pulsa otra vez para quitarla', () => guardarApertura(() => ({ filas: [], anterior: [] }), 'Quitada: la apertura vuelve a salir sola.')), { id: 'apertura-quitar', hidden: true }));
$('ajuste-guardar').onclick = async () => {
  const era = editando, x = { id: era?.id || '', fecha: $('ajuste-fecha').value, concepto: $('ajuste-concepto').value.trim(), apuntes: leerLineas('ajuste-lineas'), ...($('ajuste-no-deduce').checked && d.impuesto ? { no_deduce: 'si' } : {}) };
  const estaba = sucio.has('ajuste');
  sucio.delete('ajuste');  // al volver, el formulario queda en blanco; si no se admite, sigue como estaba
  if (!await cambiarAjustes(l => queSiga(l, era).some(y => y.id === x.id) ? l.map(y => y.id === x.id ? x : y) : [...l, x], x.id ? 'Asiento cambiado.' : 'Asiento guardado.') && estaba) sucio.add('ajuste');
};
$('ajuste-dejar').onclick = () => nuevoAjuste();
$('reparto-guardar').onclick = () => guardarReparto(() => { const { retencion, ...filas } = casillasReparto(); return { filas, retencion }; }, 'Reparto guardado.');
$('reparto-quitar').onclick = () => guardarReparto(() => ({ filas: null, retencion: '' }), 'De vuelta a la propuesta.');
$('dep-guardar').onclick = () => guardarDeposito();
$('dep-preparar').onclick = () => prepararDeposito();

$('saldos-elegir').onclick = () => $('saldos-archivo').click();
$('saldos-archivo').onchange = async () => {
  const a = $('saldos-archivo').files[0];
  $('saldos-archivo').value = '';
  if (!a) return;
  try {
    const r = await pedir(`contabilidad/${d.año}/saldos`, a);
    if (r.error) throw new Error(r.error);
    pintarLineas('apertura', r.filas);
    pintarLineas('anterior', r.anterior);
    sucio.add('apertura');
    sumarApertura();
    $('apertura-mal').replaceChildren();
    $('saldos-avisos').replaceChildren(nodo('li', `${r.filas.length} cuentas traídas de ${a.name}${r.anterior.length && d.impuesto ? `, y ${r.anterior.length} de gastos e ingresos de ${d.año - 1}` : ''}. Revísalas y pulsa «Guardar la apertura».`), ...r.avisos.map(marcado));
  } catch (e) { $('saldos-avisos').replaceChildren(marcado(e.message)); }
};

for (const [b, ruta, cuerpo] of [['excel', 'excel', () => ({})], ['ca-excel', 'cuentas_anuales', () => ({})], ['sage50', 'exportar', () => ({ formato: 'sage50', digitos: Number($('digitos').value) || 8 })],
  ['diario-excel', 'exportar', () => ({ formato: 'excel', digitos: Number($('digitos').value) || 8 })]]) {
  $(b).onclick = async () => {
    $(b).disabled = true;
    try {
      const r = await pedir(`contabilidad/${d.año}/${ruta}`, cuerpo());
      avisar(r.error || `Hecho: ${r.fichero} en ${r.carpeta}${r.asientos ? ` (${r.asientos} asientos, ${r.apuntes} apuntes)` : ''}.`);
    } catch (e) { avisar(e.message); } finally { $(b).disabled = false; }
  };
}
$('año').onchange = () => otroAño(Number($('año').value));
window.addEventListener('beforeunload', e => { if (sucio.size) e.preventDefault(); });

const pedido = DIRECCION.exec(location.hash);
perfil().then(async p => {
  soloVer = Boolean(p?.solo_ver);
  $('contabilidad').classList.toggle('solo-ver', soloVer);
  await cargar(pedido?.[1] || '');
  // los nombres de las cuentas, para decir la de cada línea al escribirla y buscarla por su nombre
  const { ok, ...cuentas } = await pedir('contabilidad/plan');
  plan = cuentas;
  $('plan').replaceChildren(...Object.entries(plan).map(([c, n]) => { const o = nodo('option', n); o.value = c; return o; }));
  document.querySelectorAll('#contabilidad tr:has(> .dicho)').forEach(decirCuenta);
  if (!d.error) pintarAjustes();
  if (pedido?.[2]) await verApartado(pedido[2]);
}).catch(e => avisar(e.message));
