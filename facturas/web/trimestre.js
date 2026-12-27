'use strict';
const COLUMNAS = {
  ingresos: [['fecha', 'Fecha', 'date'], ['numero', 'Número'], ['hasta', 'Hasta el número'], ['nif', 'NIF'], ['nombre', 'Cliente'], ['base', 'Base', 'decimal'],
    ['tipo', 'IVA %', 'iva'], ['causa', 'Por qué no lleva IVA, o resta', 'causa'], ['cuota', 'Cuota', 'decimal'], ['recargo', 'Recargo', 'decimal'], ['retencion', 'Retención', 'decimal']],
  otros: [['fecha', 'Fecha', 'date'], ['concepto', 'Tipo de gasto', 'gasto'], ['nombre', 'Descripción'], ['importe', 'Importe', 'decimal'],
    ['nif', 'NIF de quien cobra'], ['retencion', 'Retención IRPF', 'decimal'], ['ss', 'Seg. Social del trabajador', 'decimal'], ['no_deduce', 'No se deduce', 'check']],
  participes: [['nombre', 'Apellidos, nombre'], ['nif', 'NIF'], ['parte', 'Su parte (%)'], ['desde', 'Desde', 'date'], ['hasta', 'Hasta', 'date'],
    ['beneficio_anterior', 'Ganó el año pasado', 'decimal'], ['domicilio', 'Domicilio'], ['provincia', 'Provincia', 'provincia']],
};
let d = null, espera = 0, guardando = Promise.resolve(), sucio = false;
// El nivel de quien lo abre (`niveles`): en los llanos cambian las palabras; en «paso a paso», además, las partes van como pasos, lo
// cobrado se puede apuntar con el IVA incluido, sobran las columnas y los datos que casi nadie usa (mientras estén vacíos) y cada
// modelo se cuenta con una frase, con sus casillas detrás de «Ver las cuentas». Las cuentas son las mismas.
let PASO = false, LLANO = false, todasColumnas = false, todosDatos = false;
// Columnas de «Ingresos» que solo salen si tienen algo (o se han usado en otro trimestre: `usadas`): en paso a paso, las que casi nadie
// usa; en los demás niveles, las dos con las que la tabla no cabe en un portátil al lado de los modelos
const DE_MAS = { paso: ['numero', 'hasta', 'nif', 'causa', 'cuota', 'recargo', 'retencion'], otros: ['hasta', 'causa', 'recargo', 'retencion'] };
const deMas = () => [...(PASO ? DE_MAS.paso : DE_MAS.otros), ...(sinIva() ? ['tipo', 'total', ...(PASO ? [] : ['cuota'])] : [])];
const DICHO_DE_MAS = { numero: 'número de factura', nif: 'NIF del cliente', hasta: 'hasta qué número (varios tiques en una línea)', recargo: 'recargo de equivalencia', retencion: 'retención', tipo: 'IVA', causa: 'por qué no lleva IVA o va en negativo' };
// El régimen de IVA cambia la tabla: en agricultura, ganadería y pesca se cobra la compensación en lugar del IVA; a quien todo lo tiene
// exento lo suyo es el 0, y las columnas del IVA no salen mientras nadie escriba otro
const regimenIva = () => $('datos').querySelector('[name="regimen_iva"]').value;
const sinIva = () => regimenIva() === 'exento', delCampo = () => regimenIva() === 'agricola';
// a qué se dedica: por su epígrafe o por el tipo de actividad (quien cultiva la tierra no tiene epígrafe del IAE)
const dichoQueHace = () => ['epigrafe', 'actividad'].some(n => !!$('datos').querySelector(`[name="${n}"]`).value);
const tiposIva = () => delCampo() ? ['0', '10.5', '12'] : ['0', '4', '10', '21'];
const BASICOS = ['forma', 'inicio', 'epigrafe', 'regimen_iva', 'metodo_irpf', 'beneficio_anterior', 'pendiente'];
const DEL_ANTERIOR = { pendiente: 'de los 303 presentados', beneficio_anterior: 'de lo que se ganó el año anterior', incn_anterior: 'de lo apuntado el año anterior',
  cuota_referencia: 'de los 303 presentados el año anterior' };
const escrito2 = s => cantidad(s);  // un importe como lo entiende el programa al guardarlo (`cantidad`, en comun.js)

// Criterio de caja: en «Ingresos», la fecha de cobro de cada línea (y se queda mientras alguna la tenga escrita)
function conCaja() {
  const s = $('datos').querySelector('[name="criterio_caja"]');
  return Boolean(s && s.value) || (d && d.ingresos.some(r => r.cobro));
}
const columnas = lista => lista === 'ingresos' && conCaja() ? [...COLUMNAS.ingresos, ['cobro', 'Cobro (fecha, o «fecha: importe; …»)']] : COLUMNAS[lista];

const filas = lista => [...$(lista).querySelectorAll('tbody tr')];
const leerFila = tr => Object.fromEntries([...tr.querySelectorAll('[data-k]')].map(i => [i.dataset.k, i.type === 'checkbox' ? (i.checked ? 'si' : '') : i.value.trim()]));
const vacia = r => !Object.entries(r).some(([k, v]) => v && k !== 'tipo' && k !== 'concepto');  // igual que en `limpiar`

function elegir(opciones, valor, nombre) {
  const s = nodo('select');
  s.append(...opciones.map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
  s.value = valor;
  s.setAttribute('aria-label', nombre);
  return s;
}

function casilla(k, nombre, tipo, valor) {
  let i;
  if (tipo === 'gasto') i = elegir([['', 'Elige…'], ...Object.entries(d.tipos).filter(([c]) => c !== 'INV')], valor || '', nombre);
  else if (tipo === 'iva') i = elegir([['', ''], ...tiposIva().map(t => [t, t.replace('.', ',')])], String(valor || (sinIva() ? '0' : '')).replace(',', '.'), nombre);
  else if (tipo === 'causa') {
    const de = d.no_pagada.some(([c]) => c && c === valor) ? 'no_pagada' : 'sin_iva';
    i = elegir(d[de], valor || '', nombre);
    i.dataset.de = de;
  }
  else if (tipo === 'provincia') i = elegir([['', ''], ...Object.entries(d.provincias).sort((a, b) => a[1].localeCompare(b[1], 'es'))], valor || '', nombre);
  else {
    i = nodo('input');
    i.setAttribute('aria-label', nombre);
    if (tipo === 'date') i.type = 'date';
    if (tipo === 'decimal') i.inputMode = 'decimal';
    i.value = valor || '';
    if (tipo === 'check') [i.type, i.checked] = ['checkbox', valor === 'si'];
  }
  i.dataset.k = k;
  return i;
}

function quitar(tr) {
  const td = nodo('td'), b = nodo('button', '×');
  b.type = 'button';
  b.setAttribute('aria-label', 'Quitar línea');
  b.onclick = () => { tr.remove(); cambio(); };
  td.append(b);
  return td;
}

// La columna de lo cobrado con el IVA dentro. En «paso a paso», siempre; en los demás niveles, si hay una línea sin separar: no se veía, y se perdía al tocar otra
let conTotal = false;

function fila(lista, r) {
  const tr = nodo('tr');
  for (const [k, nombre, tipo] of columnas(lista)) {
    const td = nodo('td', undefined, tipo || 'texto');
    td.dataset.col = k;
    td.append(casilla(k, nombre, tipo, r[k]));
    tr.append(td);
    if (conTotal && lista === 'ingresos' && k === 'tipo') {  // lo cobrado, con el IVA dentro: no se guarda, de él sale la base
      const t = nodo('td', undefined, 'decimal'), i = nodo('input', undefined, 'total');
      i.inputMode = 'decimal';
      i.setAttribute('aria-label', 'Cobrado, con IVA');
      t.dataset.col = 'total';
      if (r.total && !r.base) [i.value, i.dataset.k, tr.dataset.porTotal] = [r.total, 'total', '1'];  // la que se quedó sin separar (`deTotal`)
      t.append(i);
      tr.append(t);
    }
  }
  tr.append(quitar(tr));
  if (lista === 'ingresos') calculada(tr);
  return tr;
}

// «121» cobrados al 21 % son 100 de base y 21 de IVA (en paso a paso, o si se pega de Excel solo el total). Si al redondear no cuadra al
// céntimo, la cuota se escribe. Lo que no se puede separar (falta el IVA %, o no es un número) se guarda como se ha escrito, para que no se pierda y se
// señale, y la base queda vacía: seguía contando la de antes.
function deTotal(tr, cobrado = tr.querySelector('.total').value) {
  const r = leerFila(tr), base = tr.querySelector('[data-k="base"]'), cuota = tr.querySelector('[data-k="cuota"]'), casilla = tr.querySelector('.total');
  tr.dataset.porTotal = '1';
  const total = escrito2(cobrado) - (r.recargo ? escrito2(r.recargo) : 0), sale = cobrado.trim() && r.tipo !== '' && Number.isFinite(total);
  if (casilla) delete casilla.dataset.k;
  if (!sale) {
    base.value = cuota.value = cuota.placeholder = '';
    if (casilla && cobrado.trim()) casilla.dataset.k = 'total';
    return recortar();
  }
  const b = centimos(total / (1 + Number(r.tipo) / 100)), c = centimos(b * Number(r.tipo) / 100);
  base.value = euros(b);
  cuota.value = centimos(b + c) === centimos(total) ? '' : euros(centimos(total - b));
  cuota.placeholder = euros(c);
  recortar();
}

// Las columnas de «Ingresos» que casi nadie usa no salen mientras estén vacías en todas las filas
function recortar() {
  const t = $('ingresos').querySelector('table');
  if (!t) return;
  const una = t.querySelector('tbody tr'), sin = sinIva();
  const nada = (tr, k) => {  // con todo exento, un cero en el IVA es como no haberlo escrito; lo cobrado con IVA va con su tipo
    const v = tr.querySelector(`[data-k="${k === 'total' ? 'tipo' : k}"]`).value.trim();
    // la pregunta de por qué no lleva IVA sale con el primer 0 (si no es lo normal: con todo exento o en el campo)
    if (k === 'causa' && !v) return !resta(tr) && (sin || delCampo() || tr.querySelector('[data-k="tipo"]').value !== '0');
    return !v || (sin && ['tipo', 'cuota', 'total'].includes(k) && !cantidad(v));
  };
  for (const k of deMas()) {
    const fuera = !todasColumnas && !d.usadas.includes(k) && filas('ingresos').every(tr => nada(tr, k));
    const n = una ? [...una.children].findIndex(td => td.dataset.col === k) : -1;
    for (const tr of t.rows) if (tr.children[n]) tr.children[n].hidden = fuera;
  }
  const mas = $('ingresos').querySelector('.mas-columnas');
  if (!mas) return;
  const faltan = deMas().filter(k => una && una.querySelector(`[data-col="${k}"]`)?.hidden);
  mas.hidden = todasColumnas || !faltan.length;
  mas.textContent = `Más columnas: ${faltan.map(k => (k === 'hasta' && PASO) ? '' : DICHO_DE_MAS[k]).filter(Boolean).join(', ') || 'IVA en euros'}`;
}

// En «Gastos sin factura», las dos columnas que solo quiere la contabilidad: lo que se le descuenta al trabajador para la Seguridad Social y, en una sociedad, el gasto que no
// baja su impuesto. Salen si se usan o se piden; escondidas, siguen en la fila: lo que ya tienen no se pierde al guardar
const DE_CONTABILIDAD = { ss: 'lo que paga el trabajador a la Seguridad Social', no_deduce: 'lo que no se deduce' };
let masDeGastos = false;
function recortarGastos() {
  const t = $('otros').querySelector('table'), mas = $('otros').querySelector('.mas-columnas'), suyas = filas('otros').map(leerFila), faltan = [];
  if (!t) return;
  const toca = { ss: !LLANO && suyas.some(r => ['G04', 'G07'].includes(r.concepto)), no_deduce: $('datos').querySelector('[name="forma"]').value === 'sociedad' };
  for (const k of Object.keys(DE_CONTABILIDAD)) {
    const n = COLUMNAS.otros.findIndex(c => c[0] === k), fuera = !(d.usadas.includes(k) && toca[k]) && !suyas.some(r => r[k]) && !(masDeGastos && toca[k]);
    for (const tr of t.rows) if (tr.children[n]) tr.children[n].hidden = fuera;
    if (fuera && toca[k]) faltan.push(DE_CONTABILIDAD[k]);
  }
  mas.hidden = !faltan.length;
  mas.textContent = `Más columnas: ${faltan.join(', ')}`;
}

// Lo que va con IVA y en negativo: una devolución, o la factura que recupera el IVA de lo que no se ha cobrado (de quien declara el IVA de cada venta)
function resta(tr) {
  const r = leerFila(tr);
  return !['0', ''].includes(r.tipo) && (cantidad(r.base) < 0 || cantidad(r.cuota) < 0) && !['recargo', 'simplificado', 'exento', 'agricola'].includes(regimenIva());
}

// La cuota se calcula sola; se ve en gris hasta que alguien escribe otra
function calculada(tr) {
  const q = tr.querySelector('[data-k="causa"]'), menos = resta(tr), de = menos ? 'no_pagada' : 'sin_iva';  // solo de lo que no lleva IVA o resta
  if (q.dataset.de !== de) {
    q.replaceChildren(...elegir(d[de], '', '').children);
    q.dataset.de = de;
    q.value = '';
  }
  q.disabled = !menos && !['0', ''].includes(tr.querySelector('[data-k="tipo"]').value);
  if (q.disabled) q.selectedIndex = -1;  // en blanco: con IVA y sin restar no hay nada que decir
  else if (q.selectedIndex < 0) q.value = '';
  const r = leerFila(tr), c = tr.querySelector('[data-k="cuota"]'), n = cantidad(r.base) * Number(r.tipo) / 100;
  c.placeholder = r.base && r.tipo && Number.isFinite(n) ? euros(n) : '';
  const total = tr.querySelector('.total');
  if (!total || document.activeElement === total) return;
  if (tr.dataset.porTotal && total.value.trim()) return deTotal(tr);  // cambió el IVA %: la base se rehace con lo cobrado
  delete total.dataset.k;
  const b = escrito2(r.base), iva = (r.cuota ? escrito2(r.cuota) : centimos(b * Number(r.tipo) / 100)) + (r.recargo ? escrito2(r.recargo) : 0);
  total.value = r.base && r.tipo !== '' && Number.isFinite(b + iva) ? euros(centimos(b + iva)) : '';
}

function tabla(lista, cuerpo, titulos, ...botones) {
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...titulos.map(x => nodo('th', x)), nodo('td'));
  b.append(...cuerpo);
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  const caja = nodo('div', undefined, 'tabla');
  caja.append(t);
  $(lista).replaceChildren(caja, ...botones);
}

function boton(texto, hacer) {
  const b = nodo('button', texto, 'usar');
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

function pintarLista(lista) {
  const mas = boton('Añadir línea', () => {
    const ultima = filas(lista).at(-1), tr = fila(lista, { tipo: ultima ? leerFila(ultima).tipo : d.tipo_de_siempre });
    $(lista).querySelector('tbody').append(tr);
    if (lista === 'otros') recortarGastos();
    else recortar();
    tr.querySelector('input').focus();
  });
  const botones = [mas];
  if (lista === 'ingresos') {
    conTotal = PASO || d.ingresos.some(r => r.total && !r.base);
    if (PASO) mas.textContent = 'Apuntar otro cobro';
    const todas = boton('Más columnas', () => { todasColumnas = true; recortar(); });
    todas.classList.add('mas-columnas');
    botones.push(todas);
  }
  if (lista === 'otros') {
    const suyas = boton('Más columnas', () => { masDeGastos = true; recortarGastos(); });
    suyas.classList.add('mas-columnas');
    suyas.title = 'Para la contabilidad: lo que se le descuenta en la nómina para la Seguridad Social y, en una sociedad, el gasto que no baja su impuesto (una multa, un recargo)';
    botones.push(suyas);
  }
  if (lista === 'otros' && d.otros_antes.length) {
    botones.push(boton('Copiar los del trimestre anterior', e => {
      filas('otros').filter(tr => vacia(leerFila(tr))).forEach(tr => tr.remove());
      $('otros').querySelector('tbody').append(...d.otros_antes.map(r => fila('otros', { ...r, fecha: tresMeses(r.fecha) })));
      recortarGastos();
      e.target.remove();
      cambio();
    }));
  }
  const SUYOS = delCampo() ? { tipo: 'Compensación %', cuota: 'Compensación' } : sinIva() ? { base: PASO ? 'Cobrado' : 'Importe' } : {};
  const LLANAS = { nombre: 'Qué es o de quién', base: delCampo() ? 'Sin la compensación' : 'Sin IVA', cuota: 'IVA en euros (si no es el normal)', ...SUYOS };
  const titulos = columnas(lista).flatMap(([k, t]) => lista !== 'ingresos' ? [t]
    : [(PASO ? LLANAS : SUYOS)[k] || t, ...(k === 'tipo' && conTotal ? [delCampo() ? 'Cobrado, con la compensación' : 'Cobrado, con IVA'] : [])]);
  tabla(lista, (d[lista].length ? d[lista] : [{ tipo: d.tipo_de_siempre }]).map(r => fila(lista, r)), titulos, ...botones);
  if (lista === 'otros') recortarGastos();
  if (lista !== 'ingresos') return;
  recortar();
  if (PASO) {
    document.querySelector('#apuntes section[data-parte="ingresos"] > p').textContent = delCampo()
      ? 'Apunta lo que has cobrado: una línea por cada recibo que te da quien te compra. Puedes escribirlo con la compensación incluida, en «Cobrado, con la compensación», y el programa la separa.'
      : `Apunta lo que has cobrado: una línea por factura o, de la caja, una por cada día con el total de ese día. ${sinIva() ? 'No llevan IVA: escribe el total, sin quitar lo que te retengan.'
        : 'Puedes escribirlo con el IVA incluido en «Cobrado, con IVA» y el programa lo separa.'} Si llevas los días en una hoja de Excel, copia sus filas y pégalas en la primera casilla. Las facturas que hagas en «Hacer una factura» entran solas: no las apuntes aquí.`;
  }
}

// El mismo día tres meses después (o el último del mes, si no lo hay); lo de octubre a diciembre pasa al año siguiente
function tresMeses(s) {
  const [a, m, dia] = s.split('-').map(Number);
  if (!dia) return '';
  const ultimo = new Date(a, m + 3, 0), dos = n => String(n).padStart(2, '0');
  return `${ultimo.getFullYear()}-${dos(ultimo.getMonth() + 1)}-${dos(Math.min(dia, ultimo.getDate()))}`;
}

// Con prorrata, cada proveedor dice además para qué se usa lo que se le compra (en la especial cuenta; en la general, solo para avisar)
function conProrrata() {
  const s = $('datos').querySelector('[name="prorrata"]');
  return Boolean(s && s.value);
}

// Lo que llega sin IVA y lo declara quien compra (de otro país, o con «inversión del sujeto pasivo»): sus dos columnas salen si hay a quién
// preguntárselo, si ya hay algo dicho o si se piden
let verPropio = false;
const PAIS = new Intl.DisplayNames(['es'], { type: 'region', fallback: 'code' });

function pintarTratos() {
  const tipos = [['', 'Elige…'], ...Object.entries(d.tipos)], usos = Object.entries(d.usos), prorrata = conProrrata();
  const propio = verPropio || d.proveedores.some(p => p.propio || p.mirar) || Object.values(d.tratos).some(r => r.isp || r.pais);
  const una = (clave, quien, r, p) => {
    const tr = nodo('tr'), td = nodo('td', undefined, 'quien');
    tr.dataset.clave = clave;
    td.append(quien);
    tr.append(td);
    const celda = (i, k) => { const x = nodo('td'); i.dataset.k = k; x.append(i); tr.append(x); };
    const tipo = elegir(tipos, r.concepto || (p && p.concepto) || '', 'Tipo de gasto');
    celda(tipo, 'concepto');
    if (p?.parece && !tipo.value) {  // lo que parece, por su nombre o por lo que se le retiene: lo pone una persona
      const b = boton(`¿${d.tipos[p.parece]}? Ponerlo`, () => { tipo.value = p.parece; tipo.dispatchEvent(new Event('input', { bubbles: true })); });
      b.classList.add('propuesto');
      tipo.after(b);
      tipo.addEventListener('input', () => b.remove());
    }
    for (const [k, nombre] of [['iva', '% de IVA que se deduce'], ['gasto', '% de gasto que se deduce'], ['base', 'Solo cuenta esta parte: su base en euros o su nombre tal cual sale en la factura']]) {
      const i = nodo('input');
      i.inputMode = k === 'base' ? 'text' : 'decimal';
      i.placeholder = k === 'base' ? 'toda' : '100';
      i.value = r[k] || '';
      i.setAttribute('aria-label', nombre);
      celda(i, k);
    }
    if (prorrata) celda(elegir(usos, r.uso || '', 'Para qué se usa (prorrata)'), 'uso');
    if (propio) {
      const suyo = !p || p.sin_iva || r.isp, siempre = p && (p.propio || r.pais && !['G01', 'G03', 'INV'].includes(r.concepto)), x = nodo('td');
      const pon = (i, k) => { i.dataset.k = k; x.append(i); };
      if (suyo) pon(elegir(d.isp.map(([v, t]) => [v, v || !p ? t : siempre ? 'Lo normal: sí, al 21 %' : 'Lo normal: no']), r.isp || '', 'El IVA lo declaras tú'), 'isp');
      if (p && (p.fuera || r.pais)) pon(elegir([['', '¿De qué país es?'], ...d.paises.map(c => [c, PAIS.of(c)])], r.pais || '', 'País, si es de fuera de la Unión Europea'), 'pais');
      tr.append(x);
    }
    tr.append(clave.includes('|') || !clave ? quitar(tr) : nodo('td'));
    return tr;
  };
  const suelta = (clave, r) => {
    const s = elegir([['', 'Elige la factura…'], ...d.sueltas.map(x => [x.clave, x.texto])], clave, 'Factura');
    if (clave && !s.value) return null;
    const tr = una(clave, s, r);
    s.onchange = () => { tr.dataset.clave = s.value; };
    return tr;
  };
  const cuerpo = d.proveedores.map(p => una(p.nif, p.nombre || p.nif, d.tratos[p.nif] || {}, p));
  cuerpo.push(...Object.entries(d.tratos).filter(([k]) => k.includes('|')).map(([k, r]) => suelta(k, r)).filter(Boolean));
  if (!cuerpo.length) return $('tratos').replaceChildren(nodo('p', 'Aquí salen los proveedores cuando haya facturas dadas por buenas.'));
  const propuestos = cuerpo.filter(tr => tr.querySelector('.propuesto')).length;
  tabla('tratos', cuerpo, ['Proveedor', 'Tipo de gasto', 'IVA %', 'Gasto %', 'Solo esta parte (€ o nombre)', ...(prorrata ? ['Para qué se usa (prorrata)'] : []),
    ...(propio ? ['El IVA lo declaras tú'] : [])],
    ...(propuestos > 1 ? [boton(`Poner los ${propuestos} propuestos`, e => { $('tratos').querySelectorAll('.propuesto').forEach(b => b.click()); e.target.remove(); })] : []),
    boton('Una factura es distinta de las demás', () => $('tratos').querySelector('tbody').append(suelta('', {}))),
    ...(propio || !d.proveedores.some(p => p.sin_iva) ? [] : [boton('El IVA de una compra lo declaro yo', () => { d.tratos = escrito().tratos; verPropio = true; pintarTratos(); })]),
    ...(propio ? [nodo('p', '«El IVA lo declaras tú»: lo que llega sin IVA de otro país, o con la mención «inversión del sujeto pasivo» (obras, chatarra, móviles…). El programa lo '
      + 'suma y lo resta en el IVA del trimestre. No lo es lo que no lleva IVA de por sí: seguros, intereses, tasas, enseñanza, sanidad… Ni la mercancía de fuera de la '
      + 'Unión Europea: de quien la vende se dice el país, y su IVA sale del documento de la aduana (el DUA).')] : []));
}

// Cobros y pagos de las facturas en criterio de caja (emitidas y recibidas; las escritas a mano lo llevan en su fila)
function pintarCaja() {
  $('seccion_caja').hidden = !d.caja.length;
  if (!d.caja.length) return $('caja').replaceChildren();
  const cuerpo = d.caja.map(x => {
    const tr = nodo('tr'), i = nodo('input');
    i.dataset.clave = x.clave;
    i.value = x.valor || '';
    i.placeholder = x.banco ? `del banco: ${x.banco}` : (x.venta ? 'cobrada el día de la factura' : 'sin pagar');
    i.setAttribute('aria-label', `${x.venta ? 'Cobro' : 'Pago'} de ${x.texto}`);
    tr.append(nodo('td', x.venta ? 'Emitida' : 'Recibida'), nodo('td', x.texto, 'quien'), nodo('td', fecha(x.fecha)), nodo('td', euros(x.total), 'num'));
    const td = nodo('td', undefined, 'cobro');
    td.append(i);
    if (x.cobrado) {  // lo que dicen el banco y los cobros de «Emitir», para no volver a escribirlo
      const b = boton(`Poner lo que se sabe: ${x.cobrado}`, () => {
        i.value = x.cobrado;
        b.remove();
        i.dispatchEvent(new Event('input', { bubbles: true }));
      });
      td.append(' ', b);
    }
    tr.append(td);
    return tr;
  });
  tabla('caja', cuerpo, ['', 'Factura', 'Fecha', 'Total', 'Cobro o pago']);
}

// De las de un trimestre que presentó otro programa puede haber muchas (todas las del año): por trimestres, se dicen de una vez
function pintarTardiasPor() {
  $('tardias_por').replaceChildren(...d.tardias_por.map(x => {
    const p = nodo('p', x.texto + ' ');
    const todas = (valor, texto) => boton(texto, () => {
      const suyas = new Set(d.tardias.filter(f => f.trimestre === x.trimestre && f.que === 'falta').map(f => f.id));
      for (const s of $('tardias').querySelectorAll('select[data-id]')) if (suyas.has(s.dataset.id) && !s.value) s.value = valor;
      $('tardias').dispatchEvent(new Event('input', { bubbles: true }));
    });
    p.append(todas('no', x.n > 1 ? 'Ya iban todas' : 'Ya iba'), ' ', todas('si', x.n > 1 ? 'No iba ninguna' : 'No iba'));
    return p;
  }));
}

// Facturas que llegaron con su trimestre o su año ya presentado (`tardias`): aquí se dice si alguna ya estaba declarada
function pintarTardias() {
  $('seccion_tardias').hidden = !d.tardias.length;
  pintarTardiasPor();
  if (!d.tardias.length) return $('tardias').replaceChildren();
  const cuerpo = d.tardias.map(x => {
    const tr = nodo('tr'), quien = nodo('td', undefined, 'quien'), a = nodo('a', x.quien || x.de), td = nodo('td', undefined, 'gasto');
    const s = elegir(x.opciones, x.dicho, `Qué se hace con ${x.quien || x.de}`);
    a.href = '/#' + x.id;
    quien.append(a);
    s.dataset.id = x.id;
    if (x.que === 'falta') s.dataset.falta = '';  // hay que decirlo antes de presentar
    td.append(s);
    tr.append(quien, nodo('td', fecha(x.fecha)), nodo('td', euros(x.iva), 'num'), td);
    return tr;
  });
  tabla('tardias', cuerpo, ['Factura', 'Fecha', 'IVA', 'Qué se hace']);
}

// Comunidad de bienes o sociedad civil: quiénes la forman y qué parte tiene cada uno. «Desde» y «Hasta» solo salen si se piden o se usan.
// Las ocho columnas no caben en un portátil: la provincia va debajo del domicilio, y «Hasta», debajo de «Desde»
const DEBAJO = { hasta: 'desde', provincia: 'domicilio' }, JUNTAS = { desde: 'Desde y hasta', domicilio: 'Domicilio y provincia' };
function filaParticipe(r) {
  const tr = fila('participes', r), celda = k => tr.querySelector(`[data-col="${k}"]`);
  for (const [k, arriba] of Object.entries(DEBAJO)) {
    celda(arriba).append(...celda(k).childNodes);
    celda(k).remove();
  }
  celda('desde').classList.add('de-fechas');
  return tr;
}
function pintarParticipes() {
  const cuerpo = (d.participes.length ? d.participes : [{}, {}]).map(filaParticipe);
  const mas = boton('Añadir a alguien', () => {
    const tr = filaParticipe({});
    $('participes').querySelector('tbody').append(tr);
    tr.querySelector('input').focus();
  });
  const fechas = boton('Alguien ha entrado, ha salido o ha cambiado de parte este año', () => {
    $('participes').querySelector('.tabla').classList.add('con-fechas');
    fechas.remove();
    avisar('Escribe desde o hasta qué día. Si alguien cambia de parte, ponlo en dos filas: una hasta el día de antes y otra desde ese día.');
  });
  const usadas = d.participes.some(r => r.desde || r.hasta);
  tabla('participes', cuerpo, COLUMNAS.participes.filter(([k]) => !(k in DEBAJO)).map(([k, t]) => JUNTAS[k] || t), mas, ...(usadas ? [] : [fechas]));
  $('participes').querySelector('.tabla').classList.toggle('con-fechas', usadas);
  $('participes').querySelectorAll('th')[3].classList.add('de-fechas');
  for (const tr of filas('participes')) {  // lo que se sabe por lo que se presentó el año anterior, en gris
    const n = d.solos.participes?.[leerFila(tr).nif.toUpperCase().replace(/[^0-9A-Z]/g, '')];
    if (n !== undefined) tr.querySelector('[data-k="beneficio_anterior"]').placeholder = `${euros(n)} (${DEL_ANTERIOR.beneficio_anterior})`;
  }
}

function escrito() {
  const tratos = { ...tenia.tratos };
  for (const k of Object.keys(tratos)) if (k.includes('|') && d.sueltas.some(x => x.clave === k)) delete tratos[k];  // puede haberse quitado
  // sin prorrata no se enseña para qué se usa cada compra, pero no se pierde
  for (const tr of filas('tratos')) if (tr.dataset.clave) tratos[tr.dataset.clave] = { ...(d.tratos[tr.dataset.clave]?.uso ? { uso: d.tratos[tr.dataset.clave].uso } : {}), ...leerFila(tr) };
  const modulos = Object.fromEntries([...$('modulos').querySelectorAll('[name]')].map(i => [i.name, i.type === 'checkbox' ? (i.checked ? 'si' : '') : i.value.trim()]));
  for (const cuando of ['enero', 'media']) {
    modulos[cuando] = Object.fromEntries([...$('signos').querySelectorAll(`[data-cuando="${cuando}"]`)].filter(i => i.value.trim()).map(i => [i.dataset.signo, i.value.trim()]));
  }
  // «Cobros y pagos»: lo de cada factura que se ve (vacío, nada escrito); el programa lo guarda en la hoja del año de esa factura
  const caja = Object.fromEntries([...$('caja').querySelectorAll('input[data-clave]')].map(i => [i.dataset.clave, i.value.trim()]));
  const tardias = Object.fromEntries([...$('tardias').querySelectorAll('select[data-id]')].map(i => [i.dataset.id, i.value]));
  return { tratos, modulos, caja, tardias, datos: Object.fromEntries([...$('datos').querySelectorAll('input, select')].map(i => [i.name, i.value.trim()])) };
}

// --- Dos personas con el mismo año delante (`a_la_vez`): cada una cambia solo lo que ha tocado, y lo que han tocado las dos se enseña y se elige ---

// `era`: lo que se leía en cada parte de la página la última vez que se pintó o se guardó. `tenia`: lo que había guardado entonces, que es lo que se manda de lo que se ha tocado
let era = {}, tenia = { tratos: {} }, choque = null;
const LISTAS = ['ingresos', 'otros', 'participes'], POR_CLAVE = ['datos', 'tratos', 'modulos', 'caja', 'tardias'];
const guardado = r => ({ ...r.marcas, datos: r.datos, tratos: r.tratos, modulos: r.modulos, caja: Object.fromEntries(r.caja.map(x => [x.clave, x.valor])), tardias: Object.fromEntries(r.tardias.map(x => [x.id, x.dicho])) });
const leido = () => ({ ...escrito(), ...Object.fromEntries(LISTAS.map(l => [l, conDatos()[l].map(leerFila)])) });
// En blanco y sin escribir son lo mismo: una columna que sale o que se esconde no es un cambio. Ni «100» y «100,00», que es como queda al salir de la casilla
const NADA = ['""', '{}', '[]'], EN_EUROS = ['base', 'cuota', 'importe', 'recargo', 'retencion', 'ss', 'total'];
const enEuros = (k, v) => typeof v === 'string' && v.trim() && EN_EUROS.includes(k) && Number.isFinite(cantidad(v)) ? cantidad(v) || '0' : limpio(v);
const limpio = x => Array.isArray(x) ? x.map(limpio) : x && typeof x === 'object' ? Object.fromEntries(Object.entries(x).map(([k, v]) => [k, enEuros(k, v)]).filter(([, v]) => !NADA.includes(JSON.stringify(v))).sort(([a], [b]) => a < b ? -1 : 1)) : x || '';
const huella = x => { const h = JSON.stringify(limpio(x)); return NADA.includes(h) ? '' : h; };
const igual = (a, b) => huella(a) === huella(b);
const claves = (...xs) => [...new Set(xs.flatMap(x => Object.keys(x || {})))];
const chocan = (k, c = '') => Boolean(choque?.partes.some(([p, x]) => p === k && x === c));

// Lo que ha tocado quien está delante, con lo que había: de una lista, su huella; de lo demás, cada casilla. Menos lo que ha cambiado también otra persona y aún no se ha elegido
function tocado(x) {
  const visto = {};
  for (const l of LISTAS) if (!igual(x[l], era[l]) && !chocan(l)) visto[l] = tenia[l];
  for (const k of POR_CLAVE) for (const c of claves(x[k], era[k])) if (!igual(x[k][c], era[k][c]) && !chocan(k, c)) (visto[k] ??= {})[c] = tenia[k][c] ?? '';
  return visto;
}

const PINTAR = { ingresos: () => pintarLista('ingresos'), otros: () => pintarLista('otros'), participes: () => pintarParticipes(), datos: () => { pintarDatos(); segunDatos(); }, tratos: () => pintarTratos(), modulos: () => pintarModulos(d.modulos),
  caja: () => pintarCaja(), tardias: () => pintarTardias() };
// Pinta una parte con esos valores
function ponerEn(k, v) {
  if (k === 'caja') for (const x of d.caja) x.valor = v[x.clave] || '';
  else if (k === 'tardias') for (const x of d.tardias) x.dicho = v[x.id] || '';
  else d[k] = v;
  PINTAR[k]();
}

// Lo que contesta el programa al guardar. `mandado`: lo que se leía en la página al mandarlo, y `visto`, lo que se había tocado. Lo que ha cambiado otra persona en una parte que aquí no se
// ha tocado, y en la que no se está escribiendo, se pinta ya; lo demás sigue como estaba, y si luego se toca, se avisa
function alDia(r, mandado = {}, visto = {}) {
  const ahora = guardado(r);
  for (const k of Object.keys(visto)) {
    if (LISTAS.includes(k)) [era[k], tenia[k]] = [mandado[k], ahora[k]];
    else for (const c of Object.keys(visto[k])) [era[k][c], tenia[k][c]] = [mandado[k][c], ahora[k][c]];
  }
  d = r;
  const x = leido();
  for (const k of [...LISTAS, ...POR_CLAVE]) {
    if (igual(ahora[k], tenia[k]) || choque?.partes.some(([p]) => p === k) || $(k).contains(document.activeElement)) continue;
    if (LISTAS.includes(k) ? !igual(x[k], era[k]) : claves(x[k], era[k]).some(c => !igual(x[k][c], era[k][c]))) continue;
    PINTAR[k]();
    [era[k], tenia[k]] = [leido()[k], ahora[k]];
  }
}

// Otra persona ha cambiado lo mismo que se estaba escribiendo aquí. Se queda a la vista, con lo de las dos, hasta que se elige; lo demás se sigue guardando
function chocar(r) {
  choque = { partes: [...(choque?.partes || []), ...r.choca.filter(([k, c]) => !chocan(k, c))], dichos: [...new Set([...(choque?.dichos || []), r.error])], ahora: r.ahora, otra: r.otra };
  pintarChoque();
  $('choque').scrollIntoView({ block: 'nearest' });
}
function pintarChoque() {
  $('choque').hidden = !choque;
  if (!choque) return;
  const suyo = guardado(choque.ahora), aqui = leido(), ul = nodo('ul'), botones = nodo('p');
  const NOMBRE = { ingresos: 'Ingresos', otros: 'Gastos sin factura', participes: 'Quiénes la forman' }, algo = v => (v && typeof v === 'object' ? Object.values(v).filter(Boolean).join(', ') : v) || '(vacío)';
  const deFila = x => [x.fecha && fecha(x.fecha), x.nombre || (d.tipos[x.concepto] || '').split(':')[0], x.numero, x.base || x.importe || x.total || x.parte].filter(Boolean).join(', ');
  for (const [k, c] of choque.partes) {
    if (!LISTAS.includes(k)) {
      const [era_, texto] = [suyo[k][c], comoSeLlama(k, c)], li = nodo('li', `${texto}: `);
      li.append(nodo('b', comoSeVe(k, c, era_, algo)), `; aquí, ${comoSeVe(k, c, aqui[k][c], algo)}`);
      ul.append(li);
      continue;
    }
    const nuevas = menos(choque.ahora[k], era[k]), quitadas = menos(era[k], choque.ahora[k]);
    ul.append(nodo('li', `«${NOMBRE[k]}»: ` + [nuevas.length ? `ha puesto ${seguidos(nuevas.slice(0, 4).map(x => `«${deFila(x)}»`))}${nuevas.length > 4 ? ` y ${nuevas.length - 4} más` : ''}` : '',
      quitadas.length ? `ha quitado ${seguidos(quitadas.slice(0, 4).map(x => `«${deFila(x)}»`))}${quitadas.length > 4 ? ` y ${quitadas.length - 4} más` : ''}` : ''].filter(Boolean).join('; ') + '.'));
  }
  const listas = choque.partes.some(([k]) => LISTAS.includes(k)), [lo_suyo, lo_mio] = choque.otra ? ['lo suyo', 'lo mío'] : ['lo de la otra ventana', 'lo de aquí'];
  botones.append(boton(listas ? `Traer ${lo_suyo} y añadir ${lo_mio}` : `Dejar ${lo_mio}`, () => elegirDelChoque(true)), boton(`Quedarme con ${lo_suyo}`, () => elegirDelChoque(false)));
  botones.firstChild.className = 'principal';
  $('choque').replaceChildren(...choque.dichos.map(t => nodo('p', t)), ul, botones);
}
// Cómo se llama y cómo se lee en la página una casilla: el dato con su etiqueta, el proveedor por su nombre y lo elegido en una lista con sus palabras
function comoSeLlama(k, c) {
  if (k === 'tratos') return d.proveedores.find(p => p.nif === c)?.nombre || d.sueltas.find(x => x.clave === c)?.texto || c;
  if (k === 'caja') return d.caja.find(x => x.clave === c)?.texto || c;
  if (k === 'tardias') return d.tardias.find(x => x.id === c)?.quien || c;
  if (c === 'enero' || c === 'media') return c === 'enero' ? 'Las unidades a 1 de enero' : 'Las unidades de media';
  return ($(k).querySelector(`[name="${c}"]`)?.closest('label')?.firstChild.textContent || c).trim().split(/ [(:]/)[0];
}
function comoSeVe(k, c, v, algo) {
  const deLista = s => [...(s?.options || [])].find(o => o.value === v)?.textContent;
  if (k === 'tratos') return algo({ ...v, concepto: d.tipos[v?.concepto] || '' });
  if (k === 'tardias') return d.tardias.find(x => x.id === c)?.opciones.find(([o]) => o === (v || ''))?.[1] || algo(v);
  return (v && deLista($(k).querySelector(`select[name="${c}"]`))) || (/^\d{4}-\d\d-\d\d$/.test(v) ? fecha(v) : algo(v));
}
// Las líneas de una lista que no están en otra, contando las repetidas
function menos(unas, otras) {
  const quedan = otras.map(x => JSON.stringify(limpio(x)));
  return unas.filter(x => { const i = quedan.indexOf(JSON.stringify(limpio(x))); if (i >= 0) quedan.splice(i, 1); return i < 0; });
}
// `mio`: lo de la otra persona con lo de aquí encima (en una lista, sus líneas menos las que se han quitado aquí y con las que se han puesto o cambiado); si no, lo suyo
function elegirDelChoque(mio) {
  const { partes, ahora } = choque, suyo = guardado(ahora), aqui = leido();
  choque = null;
  d = { ...ahora, ingresos: aqui.ingresos, otros: aqui.otros, participes: aqui.participes };  // las listas que no chocan, como están en la página
  for (const l of LISTAS.filter(k => partes.some(([p]) => p === k))) {
    ponerEn(l, ahora[l]);
    const base = era[l], suyas = leido()[l];
    [era[l], tenia[l]] = [suyas, suyo[l]];
    if (mio) ponerEn(l, [...menos(suyas, menos(base, aqui[l])), ...menos(aqui[l], base)]);
  }
  for (const k of POR_CLAVE.filter(x => partes.some(([p]) => p === x))) {
    const van = { ...aqui[k] };
    for (const [, c] of partes.filter(([p]) => p === k)) {
      [era[k][c], tenia[k][c]] = [suyo[k][c], suyo[k][c]];
      if (!mio) van[c] = suyo[k][c];
    }
    if (mio) continue;
    ponerEn(k, van);
    for (const [, c] of partes.filter(([p]) => p === k)) era[k][c] = leido()[k][c];
  }
  pintarChoque();
  cambio();
}

// Lo que se ha pedido no puede hacerse con algo sin guardar: se vuelve a enseñar por qué
function verChoque() {
  if (!choque) return;
  pintarChoque();
  $('choque').scrollIntoView({ block: 'center' });
  $('choque').focus();
  avisar('Antes, elige qué se hace con lo que también ha cambiado otra persona.');
}

// Lo que cambia en las demás partes con los datos del año: la columna de cobro o las del IVA en «Ingresos», para qué se usa cada compra y los módulos
function segunDatos() {
  $('seccion_modulos').hidden = $('datos').querySelector('[name="metodo_irpf"]').value !== 'modulos';
  if (!$('ingresos').contains(document.activeElement)) {
    d.ingresos = conDatos().ingresos.map(leerFila);
    pintarLista('ingresos');
  }
  if (!$('tratos').contains(document.activeElement)) { d.tratos = escrito().tratos; pintarTratos(); }
}

function pintarDatos() {
  pintarPagos(d.datos.pagos_130 || '');
  for (const i of $('datos').querySelectorAll('input, select')) i.value = d.datos[i.name] || '';
  enGris();
  verDatos();
}

function pintarEntrada() {
  document.title = `${d.t}T ${d.año}`;
  $('negocio').textContent = d.negocio || 'Trimestre';
  $('trimestres').replaceChildren(...[1, 2, 3, 4].map(t => {
    const b = nodo('button', `${t}.º trimestre`);
    b.type = 'button';
    b.setAttribute('aria-current', t === d.t);
    b.onclick = () => ir(d.año, t);
    return b;
  }));
  $('año').replaceChildren(...d.años.map(a => { const o = nodo('option', a); o.value = a; return o; }));
  $('año').value = d.año;
  tenia = guardado(d);
  choque = null;
  $('choque').hidden = true;
  pintarPagos(d.datos.pagos_130 || '');
  for (const i of $('datos').querySelectorAll('input, select')) i.value = d.datos[i.name] || '';
  enGris();
  for (const l of ['ingresos', 'otros']) pintarLista(l);  // la columna de cobro depende de los datos del año
  pintarTratos();
  pintarCaja();
  pintarTardias();
  pintarParticipes();
  pintarModulos(d.modulos);
  verDatos();
  era = leido();
}

// A qué se dedica, buscado en la tabla de Hacienda por su nombre o por su número (`epigrafes.py`): quien empieza sabe que tiene una peluquería, no que es la 972.1. Debajo de la casilla queda
// el nombre del que hay. Lo escrito con letras no se guarda hasta que se elige uno o se sale de la casilla, que ahí va un número
const iae = $('datos').querySelector('[name="epigrafe"]'), suClase = $('datos').querySelector('[name="actividad"]'), aQue = $('a-que'), hallados = $('hallados');
const conLetras = () => /\p{L}/u.test(iae.value), decirAQue = nombre => { aQue.textContent = aQue.title = nombre; };

function verHallados(salen) {
  hallados.replaceChildren(...salen.map((x, n) => {
    const li = nodo('li');
    li.id = `hallado-${n}`;
    li.setAttribute('role', 'option');
    li.append(nodo('b', x[0]), ` ${x[1]}`);
    li.onclick = e => { e.preventDefault(); ponerEpigrafe(x); };
    return li;
  }));
  hallados.hidden = !salen.length;
  iae.setAttribute('aria-expanded', String(!hallados.hidden));
  marcarHallado(0);
}

function marcarHallado(n) {
  const todos = hallados.querySelectorAll('li');
  todos.forEach((li, i) => li.setAttribute('aria-selected', String(i === n)));
  hallados.dataset.elegido = String(n);
  if (todos[n]) {
    iae.setAttribute('aria-activedescendant', todos[n].id);
    todos[n].scrollIntoView({ block: 'nearest' });
  } else iae.removeAttribute('aria-activedescendant');
}

function ponerEpigrafe([numero, nombre, clase]) {
  if (clase) iae.dataset.clase = suClase.value = clase;  // si el número es de varias actividades (el 722: transporte o gestor administrativo), también cuál
  iae.value = numero;
  decirAQue(nombre);
  verHallados([]);
  verDatos();
  cambio();
}

async function buscarEpigrafe() {
  const q = iae.value.trim(), salen = q.length > 1 ? await fetch('/api/epigrafes/' + encodeURIComponent(q)).then(r => r.json()).then(r => r.hay).catch(() => []) : [];
  if (iae.value.trim() !== q || document.activeElement !== iae) return;  // ya se ha escrito otra cosa, o se ha ido a otra casilla
  const es = salen.length === 1 && salen[0][0] === q;
  if (es) decirAQue(salen[0][1]);
  verHallados(es ? [] : salen);
}

iae.oninput = () => {
  if (iae.dataset.clase && suClase.value === iae.dataset.clase) suClase.value = '';  // la puso la lista, y era la del otro número
  delete iae.dataset.clase;
  decirAQue('');
  buscarEpigrafe();
};
iae.onfocus = () => { if (!iae.readOnly && d?.errores.some(e => e.campo === 'epigrafe')) buscarEpigrafe(); };
iae.onblur = () => { verHallados([]); if (conLetras()) cambio(); };
hallados.onmousedown = e => e.preventDefault();  // al pulsar en la lista no se sale de la casilla
iae.onkeydown = e => {
  const todos = hallados.querySelectorAll('li'), n = Number(hallados.dataset.elegido);
  if (hallados.hidden) return;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') marcarHallado((n + (e.key === 'ArrowDown' ? 1 : todos.length - 1)) % todos.length);
  else if (e.key === 'Enter') todos[n].click();
  else if (e.key === 'Escape') verHallados([]);
  else return;
  e.preventDefault();
};

// Lo que está en blanco y se sabe, por lo que se presentó el año anterior o porque el negocio empezó este: se cuenta con eso, y se ve en gris
function enGris() {
  const nuevo = (d.datos.inicio || '').startsWith(d.año);
  for (const [n, de] of Object.entries(DEL_ANTERIOR)) {
    $('datos').querySelector(`[name="${n}"]`).placeholder = n in d.solos ? `${euros(d.solos[n])} (${nuevo ? 'empezó este año' : de})` : '';
  }
  if (iae.value === (d.datos.epigrafe || '')) decirAQue(d.a_que);
}

// Si toca presentar el 130: las respuestas que valen dependen del año y de la actividad, y las dice el programa. Una que ya no vale
// (se eligió y luego cambió la actividad) se queda a la vista hasta que se elija otra
function pintarPagos(dicho) {
  const s = $('datos').querySelector('[name="pagos_130"]'), suyas = d.opciones_130;
  const vieja = dicho && !suyas.some(([c]) => c === dicho) ? [[dicho, 'La respuesta de antes, que ya no vale']] : [];
  s.replaceChildren(...[...(suyas.length ? suyas : [['', 'Sin decir: se presenta']]), ...vieja].map(([c, t]) => { const o = nodo('option', t); o.value = c; return o; }));
  s.value = dicho;
  s.closest('label').hidden = !suyas.length && !dicho;
}

// Lo que solo cuenta desde 2027 (RDL 43/2026) o solo en un régimen no se enseña fuera de él, salvo que ya tenga algo escrito
function verDatos() {
  const f = $('datos'), campo = n => f.querySelector(`[name="${n}"]`), regimen = campo('regimen_iva').value;
  const desde2027 = d.año >= 2027 && d.rdl_43_2026, con130 = campo('metodo_irpf').value !== 'modulos';
  const anual = campo('regimen_iva').querySelector('option[value="anual"]');
  anual.hidden = anual.disabled = !desde2027 && regimen !== 'anual';
  const prorrata = Boolean(campo('prorrata').value), con303 = !['recargo', 'exento', 'agricola'].includes(regimen);  // sin 303 no hay nada que compensar ni que pedir
  const ver = { cifra_negocios: desde2027 && con130, pagos_130: d.opciones_130.length && con130, vivienda: true, cuota_referencia: regimen === 'anual',
    prorrata: !regimen || regimen === 'anual', prorrata_provisional: prorrata, prorratas_anteriores: prorrata, prorrata_cambio: prorrata,
    criterio_caja: !regimen, sii: con303, sii_entregas: Boolean(campo('sii').value), sii_motivo: Boolean(campo('sii').value),
    pendiente: con303, devolucion: con303, cese: con130 };  // en módulos, el día de baja va con ellos
  const sociedad = campo('forma').value === 'sociedad', deVarios = campo('forma').value === 'atribucion';
  $('seccion_participes').hidden = !deVarios;
  Object.assign(ver, { beneficio_anterior: !sociedad && !deVarios, metodo_irpf: !sociedad });  // en una comunidad de bienes, lo de cada uno
  if (deVarios) ver.vivienda = false;
  if (sociedad) Object.assign(ver, { cifra_negocios: false, pagos_130: false, vivienda: false });
  for (const [n, si] of Object.entries(ver)) campo(n).closest('label').hidden = !si && !campo(n).value;
  for (const l of f.querySelectorAll('[data-sociedad]')) l.hidden = !sociedad;
  if (PASO && !todosDatos) {  // lo que casi nadie necesita al empezar no sale mientras esté vacío
    for (const l of f.querySelectorAll('label')) {
      const i = l.querySelector('[name]');
      // la cuenta de la devolución sale cuando hace falta: el último 303 del año queda a favor y aún no se ha dicho qué se hace con él
      const toca = i.name === 'devolucion' && ver.devolucion && !(d.presentados || []).includes(d.t) && (d.modelos || []).some(m => m.nombre === '303' && m.cierra && m.saldo > 0 && !m.presentado)
        || i.name === 'pagos_130' && ver.pagos_130  // quien puede librarse del 130, que lo vea: lo pagaría sin tocarle
        // un trimestre que acabó sin nada apuntado: el aviso de que venció pide aquí el día en que cerró, si es que cerró
        || i.name === 'cese' && ver.cese && !d.ingresos?.length && !d.presentados?.includes(d.t) && new Date(d.año, 3 * d.t, 1) <= new Date();
      if (!BASICOS.includes(i.name) && !i.value && !toca) l.hidden = true;
      else if (!(i.name in ver) && !('sociedad' in l.dataset)) l.hidden = false;  // al cambiar de año, lo que en este sí tiene algo escrito vuelve a salir
    }
  }
}

// En módulos, la actividad dice el epígrafe del IAE si es uno solo («642.1, 2, 3 y 4» no)
function epigrafeDeActividad(actividad) {
  const iae = $('datos').querySelector('[name="epigrafe"]'), m = /^(\d{3}\.\d)(?: \(.*\))?$/s.exec(actividad);
  if (m && !iae.value.trim()) iae.value = m[1];
}

// Módulos: la actividad, sus circunstancias y las unidades de cada signo (a 1 de enero y de media en el año)
function pintarModulos(m) {
  $('seccion_modulos').hidden = $('datos').querySelector('[name="metodo_irpf"]').value !== 'modulos';
  const s = $('modulos').querySelector('[name="epigrafe"]');
  s.replaceChildren(...[['', 'Elige la actividad…'], ...d.actividades_modulos.map(a => [a.epigrafe, a.epigrafe.includes('(') ? a.epigrafe : `${a.epigrafe} · ${a.actividad}`])].map(([v, t]) => {
    const o = nodo('option', t); o.value = v; return o;
  }));
  for (const i of $('modulos').querySelectorAll('[name]')) {
    if (i.type === 'checkbox') i.checked = m[i.name] === 'si';
    else i.value = m[i.name] || '';
  }
  pintarSignos(m);
}

function pintarSignos(m) {
  const a = d.actividades_modulos.find(x => x.epigrafe === $('modulos').querySelector('[name="epigrafe"]').value);
  const deComisiones = [...$('modulos').querySelectorAll('[data-comisiones]')];
  for (const l of deComisiones) l.hidden = !a?.comisiones;  // las de loterías y demás van por trimestres, no con las unidades
  if (a?.comisiones) {
    deComisiones[0].querySelector('span').textContent = a.comisiones.texto;
    const suyas = deComisiones.map(l => l.querySelector('input')), todas = cantidad((m.media || {})[a.comisiones.clave] || (m.enero || {})[a.comisiones.clave] || '');
    if (todas && suyas.every(i => !i.value.trim())) for (const i of suyas) i.value = euros(todas / 4);  // las que se escribieron para todo el año
  }
  if (!a) return $('signos').replaceChildren();
  const cuerpo = a.signos.map(g => {
    const tr = nodo('tr');
    tr.append(nodo('td', `${g.texto}${g.unidad ? ` (${g.unidad.toLowerCase()})` : ''}`));
    for (const cuando of ['enero', 'media']) {
      const i = nodo('input');
      i.inputMode = 'decimal';
      i.dataset.signo = g.clave;
      i.dataset.cuando = cuando;
      i.value = (m[cuando] || {})[g.clave] || '';
      i.setAttribute('aria-label', `${g.texto}: ${cuando === 'enero' ? 'a 1 de enero' : 'media del año'}`);
      const td = nodo('td'); td.append(i); tr.append(td);
    }
    return tr;
  });
  const t = nodo('table'), cab = nodo('tr');
  cab.append(...['Signo', 'A 1 de enero (o el día de alta)', 'Media del año'].map(x => nodo('th', x)));
  const thead = nodo('thead'), tbody = nodo('tbody');
  thead.append(cab); tbody.append(...cuerpo); t.append(thead, tbody);
  const caja = nodo('div', undefined, 'tabla'); caja.append(t);
  $('signos').replaceChildren(caja);
  const deEnero = [...$('signos').querySelectorAll('[data-cuando="enero"]')], antes = d.unidades_antes || {};
  if (deEnero.every(i => !i.value.trim()) && deEnero.some(i => antes[i.dataset.signo])) {  // un año que empieza: casi siempre son las mismas
    $('signos').append(boton('Poner las del año anterior', e => {
      for (const i of deEnero) i.value = antes[i.dataset.signo] || '';
      e.target.remove();
      cambio();
    }));
  }
}

function pintarResultado() {
  const suma = d.del_banco.reduce((s, x) => s + x.importe, 0);
  $('del_banco').replaceChildren();
  if (d.del_banco.length) {
    const det = nodo('details'), cab = nodo('summary'), ul = nodo('ul'), a = nodo('a', 'Cambiarlos en el banco');
    cab.append(nodo('span', `Además, del banco: ${d.del_banco.length === 1 ? 'un gasto' : d.del_banco.length + ' gastos'}, ${euros(suma)} €`));
    ul.append(...d.del_banco.map(x => {
      const li = nodo('li');
      li.append(nodo('small', fecha(x.fecha).slice(0, 5)), nodo('span', `${x.tipo}: ${x.texto || 'sin concepto'}`), nodo('b', euros(x.importe)));
      return li;
    }));
    a.href = '/banco';
    det.append(cab, ul, a);
    $('del_banco').append(det);
  }
  const hecho = d.presentados.includes(d.t), ultimo = d.t === Math.max(...d.presentados);
  pintarCorregir();
  $('cerrado').hidden = !hecho || d.corregir.por.length > 0;  // si ya no coincide, lo dice «Corregir lo presentado»
  const m390 = d.modelos.find(m => m.nombre === '390' && m.clave && !m.presentado);  // el resumen del año, que se marca aparte y queda por marcar
  $('cerrado').textContent = (conSuNombre(d.de_otro) || `El ${d.t}T está marcado como presentado${m390 ? ', menos el 390, que lleva su propia marca' : ''}. Si cambias algo, el resultado dejará de coincidir con lo que tiene Hacienda.`)
    + (ultimo ? '' : ` La marca se quita empezando por el último: antes, la del ${Math.max(...d.presentados)}T.`);
  $('pregunta')?.remove();
  // en el 4.º, el 111 y el 115 se presentan antes y llevan su propia marca: esta es la de todo el trimestre
  $('presentado').textContent = hecho ? 'Quitar la marca de presentado' : d.modelos.some(m => m.clave) ? 'Ya he presentado todo el trimestre' : 'Ya lo he presentado';
  $('presentado').hidden = d.sin_empezar || hecho && !ultimo;
  $('preparar').hidden = d.sin_empezar;  // de antes de que empezara el negocio no hay nada que preparar ni que presentar
  $('de-otro').hidden = !d.venir;
  const abiertas = new Set([...document.querySelectorAll('#resultado details[open]')].map(x => x.dataset.cual));
  // en paso a paso, lo que es solo para saber va plegado; lo que impide presentar y lo que hay que revisar, siempre a la vista
  const plegar = PASO && !d.sin_empezar, aLaVista = plegar ? d.avisos.filter(a => a.gravedad !== 'ojo') : d.avisos, plegados = plegar ? d.avisos.filter(a => a.gravedad === 'ojo') : [];
  const dicho = a => (LLANO && a.llano) || a.texto, rotulo = g => hecho && g === 'antes' ? 'Por resolver' : undefined;  // ya presentado, «Antes de presentar» no se entiende
  $('avisos').replaceChildren(...aLaVista.map(a => {
    const [, t, año] = /en el (\d)T(?: de (\d{4}))?, en «Corregir lo presentado»/.exec(a.texto) || [];  // también el de otro trimestre: se dice hasta que se corrige
    if (!t) {
      const li = avisoLi(dicho(a), a.gravedad, rotulo(a.gravedad), a.donde);
      if (a.si_no) {  // puede ser de antes de empezar (`inicio.AUN_NO`)
        const otra = nodo('div', a.si_no.texto);
        otra.append(...irAhi(a.si_no.donde));
        li.append(otra);
      }
      return li;
    }
    const li = avisoLi(dicho(a), a.gravedad, 'Por corregir');
    li.append(' ', boton('Ir a corregirlo', () => irACorregir(Number(t), Number(año) || d.año)));
    return li;
  }));
  $('mas-avisos')?.remove();
  if (plegados.length) {
    const det = nodo('details'), ul = nodo('ul');
    det.id = 'mas-avisos';
    det.open = abiertas.has('mas-avisos');
    det.dataset.cual = 'mas-avisos';
    det.append(nodo('summary', plegados.length === 1 ? 'Una cosa más, solo para que lo sepas' : `${plegados.length} cosas más, solo para que las sepas`));
    ul.append(...plegados.map(a => { const li = nodo('li', dicho(a)); li.append(...irAhi(a.donde)); return li; }));
    det.append(ul);
    $('avisos').after(det);
  }
  $('modelos').replaceChildren(...d.modelos.map(m => {
    const s = nodo('section'), final = m.resultado;  // no la última casilla: detrás del 71 del 303 van las informativas
    // `titulo`, `cobra` y `nota`: un pago a cuenta del IVA en declaración anual, que cobra Hacienda sin que se presente nada (`iva_anual`)
    const cab = nodo('h2', m.titulo || `${LLANO && m.llano ? `${m.llano} · modelo` : 'Modelo'} ${m.nombre}${m.periodo ? ` de ${m.periodo}` : ''}${m.de ? ` de ${m.de}` : ''}`);
    const marca = m.orden ? `${m.nombre}.${m.orden}` : m.nombre;  // en una comunidad de bienes hay un 130 por persona
    // lo negativo del 303 queda a compensar, salvo que se pida su devolución (`devuelve`): en el último del año, con la cuenta escrita
    // en los datos del año, o cada mes en el registro de devolución mensual (y así se calcula: es de todo el saldo y nada pasa al siguiente)
    const que = m.cobra ? m.cobra : m.nombre === '349' ? 'informativa: no se paga nada' : m.nombre === '390' ? `${final < 0 ? 'a tu favor ' : ''}en todo el año; con él no se paga nada` : final > 0 ? 'a pagar'
      : m.nombre === '303' && final < 0 ? (m.devuelve ? 'a devolver' : 'a compensar') : 'nada que pagar';
    const cuanto = [nodo('p', m.no_toca || `${euros(['303', '390'].includes(m.nombre) ? Math.abs(final) : Math.max(0, final))} € `, m.no_toca ? '' : 'cifra')];
    if (m.no_toca) cuanto.push(...(PASO ? [] : [nodo('p', 'Lo ganado en lo que va de año, para la renta:', 'tenue')]));  // el 130 que no hay que presentar (`pagos_130`)
    else cuanto[0].append(nodo('span', que));
    if (m.nota) cuanto.push(nodo('p', m.nota, 'tenue'));
    // el último 303 del año con saldo a favor (aunque salga a cero): se puede pedir su devolución, y se dice cómo
    if (m.nombre === '303' && m.cierra && m.saldo > 0 && !hecho && !m.presentado) {  // ya presentado, escribirla no cambia nada
      const cerro = d.datos.cese || d.datos.metodo_irpf === 'modulos' && d.modulos.baja;  // entonces no hay un año que viene en el que restarlos
      cuanto.push(nodo('p', `Quedan ${euros(m.saldo)} € a tu favor${cerro ? '. Para' : ' para el año que viene. Si prefieres'} que Hacienda te los devuelva, escribe la cuenta en «${LLANO ? 'Datos de tu negocio' : 'Datos del año'}».`, 'tenue'));
    }
    if (PASO) {  // contado con una frase; las casillas, detrás
      const det = nodo('details', undefined, 'cuentas'), cual = `cuentas-${marca}${m.codigo || ''}`;
      det.dataset.cual = cual;
      det.open = abiertas.has(cual);
      det.append(nodo('summary', 'Ver las cuentas'), ...m.casillas.map(c => renglon(marca, c, abiertas)));
      s.append(cab, ...cuanto, ...(m.frase ? [nodo('p', m.frase, 'frase')] : []), det);
    } else s.append(cab, ...cuanto, ...m.casillas.map(c => renglon(marca, c, abiertas)));
    s.dataset.cual = marca;
    if (m.entero) {  // del 390, aquí solo lo principal
      const p = nodo('p', undefined, 'tenue'), a = nodo('a', 'Todas sus casillas');
      a.href = m.entero;
      p.append(a);
      s.append(p);
    }
    if (m.codigo) {  // SII: el 303 de cada mes se marca como presentado por separado
      const b = nodo('button', m.presentado ? 'Quitar la marca de presentado' : `Ya he presentado el de ${m.periodo}`, 'usar');
      b.type = 'button';
      b.hidden = m.presentado && !m.ultimo;
      b.onclick = () => accion(b, () => marcar(b, m.presentado ? 'mes-deshacer' : 'mes-presentado', { periodo: m.codigo },
        m.presentado ? 'Marca quitada.' : `Marcado el 303 de ${m.periodo}. Lo que llegue tarde irá al mes siguiente.`));
      if (m.presentado) s.append(nodo('p', `El 303 de ${m.periodo} está marcado como presentado.`, 'tenue'));
      s.append(b);
    }
    if (m.con_el_trimestre) s.append(nodo('p', 'Se dio por presentado con el 4.º trimestre.', 'tenue'));  // el 390, en las carpetas de antes
    if (m.clave) {  // el 111 y el 115 del 4.º trimestre, que vencen antes que lo demás, y el 390: se marcan aparte
      const b = nodo('button', m.presentado ? 'Quitar la marca de presentado' : `Ya he presentado el ${m.nombre}`, 'usar');
      b.type = 'button';
      b.onclick = () => accion(b, () => marcarAparte(b, m));
      s.append(nodo('p', m.presentado ? `Marcado como presentado el ${fecha(m.presentado)}.`
        : `Hasta el ${fecha(m.hasta)}, ${m.antes ? 'antes que lo demás del trimestre' : 'como el IVA del trimestre. Se marca aparte'}.`, 'tenue'), b);
    }
    return s;
  }));
  pintarLoPreparado();
}

// Lo que ya se preparó y, antes de prepararlo, si falta el nombre: sin él no sale ningún fichero para la sede, y solo se decía al acabar
function pintarLoPreparado() {
  const p = $('falta-nombre'), a = nodo('a', LLANO ? 'Escribirlos' : 'Escribirlo');
  a.href = `/anual#${d.año}/quien`;
  // ya presentado y sin nada que corregir no hace falta ningún fichero; y si ya lo dice lo preparado, sobra
  p.hidden = !d.falta_nombre || d.sin_empezar || Boolean(d.preparado?.faltan.length) || d.presentados.includes(d.t) && !d.corregir.por.length;
  p.replaceChildren(LLANO ? 'Antes, escribe tus apellidos y tu nombre como los tiene Hacienda: sin ellos no salen los ficheros que se presentan. '
    : 'Para que salgan los ficheros de la sede falta el nombre ante Hacienda («Apellidos, Nombre»). ', a);
  const marcar = d.modelos.some(m => m.clave) ? 'Ya he presentado todo el trimestre' : 'Ya lo he presentado';
  pintarPreparado($('preparado'), d.preparado, LLANO, LLANO
    ? ['Entra en la web de Hacienda, abre cada modelo e importa su fichero.', 'Mira que salga lo mismo que aquí, preséntalo y guarda el justificante.', `Vuelve y pulsa «${marcar}».`]
    : ['Importa cada fichero en el formulario de su modelo, en la sede.', 'Comprueba que sale lo mismo que aquí y preséntalo.', `Márcalo aquí, en «${marcar}».`]);
}

// Poner o quitar la marca de presentado. Si con ella cambia algo más (los trimestres de antes, el 390) o se pierde lo que se presentó, el programa lo pregunta antes
async function marcar(b, que, mas, dicho) {
  const r = await pedir(`trimestre/${que}`, { año: d.año, t: d.t, ...mas });
  if (r.pregunta) return preguntar(b, r.pregunta, (suyo, dicho) => marcar(b, que, { ...mas, ...suyo }, dicho));
  d = bien(r);
  pintarResultado();
  avisar(dicho);
}

const preguntar = (b, q, hacer) => preguntarAntes(b, q, caja => $('acciones').prepend(caja), (otro, suyo, dicho) => accion(otro, () => hacer(suyo, dicho)),
  () => { if (q.corregir.startsWith('/trimestre')) irACasilla('corregir'); else location.href = q.corregir; });

// Lo que lleva su propia marca: el 390 y, en el 4.º, el 111 y el 115
async function marcarAparte(b, m, suyo = {}) {
  const r = await pedir('presentado', { año: d.año, claves: [m.clave], si: !m.presentado, ...suyo });
  if (r.pregunta) return preguntar(b, r.pregunta, mas => marcarAparte(b, m, mas));
  bien(r);
  d = await pedir(`trimestre/${d.año}/${d.t}`);
  pintarResultado();
  avisar(m.presentado ? 'Marca quitada.' : `Marcado el ${m.nombre}. ${m.antes ? 'Si después llega algo con retención, se avisará' : 'Si luego cambia algo, se avisará en «Año»'}.`);
}

// Lo que el servidor contesta que no se puede hacer, dicho: lo demás de la página sigue como estaba
function bien(r) {
  if (!r.ok) throw new Error(r.error || 'No se ha podido hacer. Recarga la página y vuelve a intentarlo.');
  return r;
}

// --- Corregir lo presentado (`rectificar`): lo de este trimestre que ahora sale distinto, una declaración detrás de otra, y lo ya corregido ---

const RESPUESTAS = {};  // lo que se contesta de cada una, mientras no se recarga la página
let corregirPintado = '';

function pintarCorregir() {
  const c = d.corregir, clave = JSON.stringify([d.año, d.t, c]);
  if (clave === corregirPintado) return;  // al guardarse otra cosa no se pierde lo que se está escribiendo aquí
  corregirPintado = clave;
  const caja = $('corregir'), como = nodo('a', 'Cómo se hace, paso a paso');
  caja.hidden = !c.por.length && !c.hechas.length;
  caja.classList.toggle('corregido', !c.por.length);
  caja.replaceChildren(nodo('h2', c.por.length ? 'Corregir lo presentado' : 'Declaraciones corregidas'));
  como.href = '/ayuda#corregir-lo-presentado';
  if (c.por.length) {
    const p = nodo('p', `Con lo que hay ahora, este trimestre no sale como se presentó. Si lo de ahora es lo bueno, corrígelo${c.por.length > 1 ? ', por este orden' : ''}; `
      + 'si no, deja el dato como estaba. ');
    p.append(como);
    const primera = c.por.find(x => !x.espera);  // se va por orden: se abre la primera que se puede corregir
    caja.append(p, ...c.por.map(x => porCorregir(x, x === primera)));
  }
  if (c.hechas.length) {
    const ul = nodo('ul');
    ul.append(...c.hechas.map(corregida));
    if (c.por.length) caja.append(nodo('h3', 'Ya corregido'));
    caja.append(ul);
  }
  if (c.otros.length) {
    const p = nodo('p', 'También hay algo por corregir en ');
    c.otros.forEach((t, i) => {
      const a = nodo('a', `el ${t}T`);
      a.href = `/trimestre#${d.año}/${t}/corregir`;
      a.onclick = e => { e.preventDefault(); irACorregir(t); };
      p.append(i ? (i === c.otros.length - 1 ? ' y ' : ', ') : '', a);
    });
    p.append('.');
    caja.append(p);
  }
}

async function irACorregir(t, año = d.año) {
  if (t !== d.t || año !== d.año) await ir(año, t);
  irACasilla('corregir');
}

const comoSale = (modelo, n) => `${euros(modelo === '303' ? Math.abs(n) : Math.max(0, n))} €${n > 0 ? ' a pagar' : modelo === '303' && n < 0 ? ' a tu favor' : ''}`;

function porCorregir(x, primera) {
  const a = nodo('article'), r = RESPUESTAS[`${d.año}/${d.t}/${x.que}`] ??= { justificante: x.numero || '', devuelta: null, iban: x.cuenta, domiciliada: false, ...x.preparada };
  const hacerlo = nodo('details', undefined, 'hacerlo'), sede = LLANO ? 'la web de Hacienda' : 'la sede';
  a.append(nodo('h3', LLANO && x.llano ? `${x.llano} · modelo ${x.dicho}` : `El ${x.dicho}`));
  a.append(nodo('p', x.dice || (x.clase === 'nueva' ? `No se presentó. Ahora: ${comoSale(x.modelo, x.es)}.`
    : `Se presentó: ${comoSale(x.modelo, x.era)}. Ahora: ${comoSale(x.modelo, x.es)}.`), 'importe'));
  const det = nodo('details'), t = nodo('table'), cab = nodo('tr'), cuerpo = nodo('tbody'), caja = nodo('div', undefined, 'tabla');
  cab.append(...['Casilla', '', x.clase === 'nueva' ? 'Antes' : 'Presentado', 'Ahora'].map(y => nodo('th', y)));
  cuerpo.append(...x.cambia.map(y => {
    const tr = nodo('tr');
    tr.append(nodo('td', y.casilla), nodo('td', y.texto), nodo('td', euros(y.era), 'num'), nodo('td', euros(y.es), 'num'));
    return tr;
  }));
  t.append(nodo('thead'), cuerpo);
  t.firstChild.append(cab);
  caja.append(t);
  det.append(nodo('summary', 'Qué cambia'), caja);
  if (x.cambia.length) a.append(det);
  a.append(nodo('p', suWeb(x.que_hacer)));
  if (x.espera) {
    a.append(nodo('p', `Antes corrige el ${x.espera}: cambia lo que llega a este.`, 'espera'));
    return a;
  }
  hacerlo.open = r.abierta ?? primera;
  hacerlo.addEventListener('toggle', () => { r.abierta = hacerlo.open; });
  hacerlo.append(nodo('summary', x.clase === 'sola' ? 'Si lo que se presentó ya era lo de ahora' : x.clase === 'nueva' ? 'Presentarlo' : 'Corregirlo'));
  a.append(hacerlo);
  const preguntas = nodo('div', undefined, 'preguntas'), sale = nodo('div', undefined, 'sale'), escrito = nodo('textarea');
  const poner = () => {
    pintarSale(x, r, sale, preguntas);
    escrito.value = x.escrito.replace('[13 cifras]', r.justificante || '[13 cifras]').replace('[IBAN]', r.iban || '[IBAN]');
  };
  const campo = (k, texto, tipo, valor) => {
    const l = nodo('label', undefined, tipo === 'text' ? '' : 'marca'), i = nodo('input');
    i.type = tipo;
    if (tipo === 'text') {
      i.value = r[k];
      i.spellcheck = false;
      i.autocomplete = 'off';
      l.append(texto, i);
    } else {
      i.name = `${k}-${x.que}`;
      i.checked = r[k] === valor;
      l.append(i, ` ${texto}`);
    }
    i.addEventListener('input', () => { r[k] = tipo === 'text' ? i.value.trim() : tipo === 'radio' ? valor : i.checked; poner(); });
    l.dataset.k = k;
    return l;
  };
  const presento = LLANO ? 'presentaste' : 'se presentó';
  if (x.justificante) {
    preguntas.append(campo('justificante', `Número de justificante de ${x.ultima ? `la última que ${presento}, la del ${fecha(x.ultima)}` : `lo que ${presento}`}, no el de la nueva `
      + `(13 cifras; empieza por ${x.modelo})`, 'text'));
  }
  if (x.pregunta) {
    const g = nodo('fieldset');
    g.append(nodo('legend', '¿Ha devuelto ya Hacienda lo que se pidió?'), campo('devuelta', 'Sí, ha llegado', 'radio', true), campo('devuelta', 'No, todavía no', 'radio', false));
    preguntas.append(g);
  }
  if (x.domiciliada) preguntas.append(campo('domiciliada', 'Está domiciliado y aún no se ha cobrado en la cuenta', 'checkbox', true));
  if (Object.values(x.casos).some(c => c.cuenta)) preguntas.append(campo('iban', 'Cuenta (IBAN) para la devolución', 'text'));
  if (x.fichero || x.clase === 'solicitud') hacerlo.append(preguntas, sale);
  if (x.clase === 'solicitud') {
    const e = nodo('details');
    escrito.rows = 18;
    escrito.setAttribute('aria-label', 'Escrito para pedir la rectificación');
    e.append(nodo('summary', 'El escrito, para completarlo y copiarlo'), escrito, boton('Copiar', async () => {
      try {
        await navigator.clipboard.writeText(escrito.value);
        avisar(`Copiado. El programa no lo envía: se presenta en ${sede}.`);
      } catch {
        escrito.select();
        avisar('Selecciónalo y cópialo con Ctrl + C.');
      }
    }));
    hacerlo.append(e);
  }
  if (x.sin_fichero) hacerlo.append(nodo('p', suWeb(x.sin_fichero), 'espera'));
  if (x.notas.length) {
    const ul = nodo('ul');
    ul.append(...x.notas.map(n => nodo('li', suWeb(n))));
    hacerlo.append(ul);
  }
  const mandar = hacer => pedir('trimestre/corregir', { año: d.año, t: d.t, que: x.que, hacer, ...r }).then(bien), botones = nodo('p', undefined, 'botones');
  if (x.fichero) {
    const b = boton('Preparar el fichero', e => accion(e.target, async () => {
      const h = await mandar('fichero');
      avisar(`Hecho: ${h.fichero}, en ${h.carpeta}. Impórtalo en ${sede}, en el modelo ${x.modelo}, comprueba que sale lo mismo y preséntalo. Después, vuelve y dilo aquí.`);
    }));
    b.className = 'principal';
    botones.append(b);
  }
  const apuntar = (hacer, texto, dicho) => boton(texto, e => accion(e.target, async () => {
    d = await mandar(hacer);
    delete RESPUESTAS[`${d.año}/${d.t}/${x.que}`];  // si hay que corregirla otra vez, el número ya es otro
    pintarResultado();
    avisar(dicho);
  }));
  if (x.clase !== 'sola') {
    botones.append(apuntar('presentada', { solicitud: 'Ya lo he pedido', nueva: 'Ya lo he presentado' }[x.clase] || 'Ya la he presentado',
      'Apuntado. Desde ahora, lo presentado es lo de ahora.'));
  }
  botones.append(apuntar('igual', 'Lo que se presentó ya llevaba este cambio', 'Apuntado: no había nada que corregir.'));
  hacerlo.append(botones);
  poner();
  return a;
}

// Lo que sale en la corrección, según lo que se va contestando
function pintarSale(x, r, sale, preguntas) {
  const delBanco = x.domiciliada && r.domiciliada, cuenta = preguntas.querySelector('[data-k="iban"]');
  const c = x.casos[delBanco ? 'domiciliada' : !x.pregunta ? '' : r.devuelta === null ? '?' : r.devuelta ? 'si' : 'no'];
  if (cuenta) cuenta.hidden = !c || !c.cuenta;
  if (!c) return sale.replaceChildren(nodo('p', 'Di si ha llegado la devolución: la rectificativa cambia.', 'tenue'));
  // hasta 2026 el cargo del banco cambia de importe; desde 2027 se da de baja entero y lo de ahora se paga al presentar la rectificativa
  const deBaja = delBanco && d.año >= 2027;
  const partes = delBanco && !deBaja ? [`${euros(Math.max(0, x.es))} € a pagar, en lugar de ${euros(x.era)} €`]
    : [[c.pagar, 'a pagar'], [c.devolver, 'a devolver'], [c.compensar, 'a compensar']].filter(([n]) => n > 0).map(([n, que]) => `${euros(n)} € ${que}`);
  sale.replaceChildren(...c.casillas.map(([casilla, texto, importe]) => renglon('corregir', { casilla, texto, importe, lineas: [] }, new Set())),
    nodo('p', partes.join(' y ') || 'Nada que pagar', 'cifra'));
  if (deBaja) {
    sale.append(nodo('p', `El cargo de ${euros(x.era)} € que se iba a hacer en la cuenta se da de baja.`
      + (c.pagar > 0 ? ' Lo de ahora se paga, o se vuelve a domiciliar, al presentar la rectificativa.' : ''), 'tenue'));
  }
  if (c.recargo) {
    sale.append(nodo('p', `Por presentarlo tarde, Hacienda pedirá después un recargo: el ${c.recargo.pct} %, ${euros(c.recargo.importe)} €`
      + `${c.recargo.intereses ? ' más intereses' : ''} (${euros(c.recargo.reducido)} € si se paga en su plazo). Es una estimación, con la fecha de hoy.`, 'tenue'));
  }
}

function corregida(y) {
  const li = nodo('li'), cuanto = [[y.pagar, 'pagados'], [y.devolver, 'a devolver'], [y.compensar, 'a compensar']].filter(([n]) => n > 0).map(([n, que]) => `${euros(n)} € ${que}`);
  li.append(`${fecha(y.dia)}: ${y.dicho}, ${y.como}${cuanto.length ? `; ${cuanto.join(' y ')}` : ''}. `);
  if (y.ultima) {
    li.append(boton('Deshacer', e => accion(e.target, async () => {
      d = bien(await pedir('trimestre/corregir', { año: d.año, t: d.t, que: y.que, hacer: 'deshacer' }));
      pintarResultado();
      avisar('Deshecho: vuelve a valer lo que se presentó antes.');
    })));
  }
  return li;
}
// lo que se escribe aquí no es del trimestre: ni se guarda con él ni lo cambia
for (const e of ['input', 'focusout', 'paste']) $('corregir').addEventListener(e, x => x.stopPropagation());

function renglon(modelo, c, abiertas) {
  // se abre para ver de dónde sale: las facturas y apuntes que la forman o, si sale de otras casillas, la cuenta
  const abre = c.lineas.length || c.como, cual = `${modelo}-${c.casilla}`, r = nodo(abre ? 'details' : 'div', undefined, 'renglon' + (c.importante ? ' importante' : ''));
  const cab = nodo(abre ? 'summary' : 'div');
  cab.append(nodo('i', /^\d/.test(c.casilla) ? c.casilla : ''), glosar(nodo('span', c.texto)), nodo('b', euros(c.importe)));
  r.append(cab);
  r.dataset.cual = cual;  // también las que no se abren: así se puede llegar a ellas desde otra pantalla
  if (!abre) return r;
  r.open = abiertas.has(cual);
  if (!c.lineas.length) {
    r.append(nodo('p', c.como, 'como'));
    return r;
  }
  const ul = nodo('ul');
  ul.append(...c.lineas.map(l => {
    const li = nodo('li'), texto = [l.nombre, l.numero].filter(Boolean).join(', ') || l.de;
    const q = nodo(l.id ? 'a' : 'span', texto);
    if (l.id) q.href = '/#' + l.id;
    li.append(nodo('small', fecha(l.fecha).slice(0, 5)), q, nodo('b', euros(l.importe)));
    return li;
  }));
  r.append(ul);
  return r;
}

// La casilla de un fallo de «Ingresos». Si lo que falta es el importe, donde se escribe: en paso a paso, en «Cobrado, con IVA»
function delImporte(tr, campo) {
  const suya = tr?.querySelector(`[data-k="${campo === 'total' ? 'base' : campo}"]`), total = tr?.querySelector('.total');
  return ['base', 'total'].includes(campo) && total && !total.parentElement.hidden && !suya.value.trim() ? total : suya;
}

function señalar(enviadas) {
  quitarMalEscritas($('apuntes'));
  document.querySelectorAll('#apuntes .duda').forEach(n => n.classList.remove('duda'));
  const mal = [];
  for (const e of d.errores) {
    if (LISTAS.includes(e.lista) && d.marcas[e.lista] !== tenia[e.lista]) continue;  // la ha cambiado otra persona: sus líneas no son las de esta página
    const tr = e.lista === 'tratos' ? filas('tratos').find(x => x.dataset.clave === e.fila) : ['datos', 'modulos'].includes(e.lista) ? null : enviadas[e.lista][e.fila];
    const [cuando, signo] = e.campo.split(':');
    const i = e.lista === 'datos' ? $('datos').querySelector(`[name="${e.campo}"]`)
      : e.lista === 'modulos' ? (signo ? $('signos').querySelector(`[data-cuando="${cuando}"][data-signo="${signo}"]`) : $('modulos').querySelector(`[name="${e.campo}"]`))
      : e.lista === 'ingresos' ? delImporte(tr, e.campo) : tr && tr.querySelector(`[data-k="${e.campo}"]`);
    if (!i) continue;
    i.parentElement.classList.add('duda');
    mal.push([i, e.texto]);
  }
  malEscritas(mal);
  contarPartes();
}

const conDatos = () => Object.fromEntries(['ingresos', 'otros', 'participes'].map(l => [l, filas(l).filter(tr => !vacia(leerFila(tr)))]));

function cambio() {
  if (soloMira) return;
  sucio = true;
  clearTimeout(espera);
  espera = setTimeout(guardar, 500);
}

// De una en una y en orden. Se guarda solo, y solo lo que se ha tocado; devuelve si ha quedado todo guardado. `todo`: también lo que se escriba mientras se guarda
function guardar(todo = false) {
  clearTimeout(espera);
  guardando = guardando.then(async () => {
    try {
      while (sucio) {
        sucio = false;
        const x = leido(), visto = tocado(x), enviadas = conDatos();
        if (!Object.keys(visto).length) break;
        const r = await pedir('trimestre/guardar', { año: d.año, t: d.t, visto, ...x });
        if (r.choca?.length) {  // eso no se ha guardado, ni nada con ello: lo que no choca se manda otra vez
          chocar(r);
          sucio = true;
          continue;
        }
        if (!r.ok) throw new Error(r.error ? frase(r.error) : 'No se ha podido guardar. Recarga la página y vuelve a intentarlo.');
        alDia(r, x, visto);
        pintarPagos($('datos').querySelector('[name="pagos_130"]').value);  // si ha cambiado la actividad, cambian las respuestas
        pintarTardiasPor();
        enGris();
        pintarResultado();
        señalar(enviadas);
        if (!todo) break;
      }
      return !choque;
    } catch (e) {
      sucio = e.codigo !== 403;  // a quien se le acaba de quitar el permiso no se le deja sin poder salir de este trimestre
      avisar(e.message);
      return !sucio;
    }
  });
  return guardando;
}

async function ir(año, t) {
  if (d && !await guardar(true)) {
    $('año').value = d.año;
    return verChoque();
  }
  try {
    d = await pedir('trimestre' + (año ? `/${año}/${t}` : ''));
  } catch (e) {
    return avisar(e.message);
  }
  history.replaceState(null, '', `/trimestre#${d.año}/${d.t}`);
  $('modelos').replaceChildren();
  pintarEntrada();
  pintarResultado();
  señalar(conDatos());
  // la primera vez (sin decir a qué se dedica) se empieza por los datos del año; si no, por donde se dejó
  verParte(dichoQueHace() ? sessionStorage.getItem('parte') || 'ingresos' : 'datos');
}

// --- Pegar filas copiadas de Excel ---

const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
// «05/01/2026», «5-1-26», «5.1.2026», «5-ene-26», «05-ene» (el año, el que se ve) o «2026-01-05»: AAAA-MM-DD. Vacío si no es una fecha
function fechaPegada(v) {
  const iso = /^(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)/.exec(v);
  const m = iso || /^(\d{1,2})[\s/.-]+(?:de )?(\d{1,2}|[a-z]{3,})\.?(?:[\s/.-]+(?:de )?(\d{4}|\d{2})(?!\d)|$)/i.exec(v);
  if (!m) return '';
  const año = Number((iso ? m[1] : m[3]) || d.año), dia = Number(iso ? m[3] : m[1]), mes = /\d/.test(m[2]) ? Number(m[2]) : MESES.indexOf(m[2].slice(0, 3).toLowerCase()) + 1;
  const f = new Date(año < 100 ? 2000 + año : año, mes - 1, dia);
  return mes && f.getMonth() === mes - 1 ? elDia(f) : '';
}
// «21», «21 %», «21,00%» o «0,21» (el porcentaje sin su formato): uno de los que se pueden elegir, o vacío
function tipoPegado(v) {
  if (/^exent/i.test(v)) return '0';
  const n = cantidad(v.replace('%', ''), 4), t = String(!v.includes('%') && n > 0 && n < 1 ? Math.round(n * 1000) / 10 : n);
  return tiposIva().includes(t) ? t : '';
}
// El tipo con que una base da esa cuota, o vacío
const deCuota = (base, cuota) => cuota === 0 ? '0' : tiposIva().slice(1).find(t => base && Math.abs(base * t / 100 - cuota) < 0.015) || '';
// El tipo que nombra un título («Base 10 %», «IVA 21%»…)
const tipoDelTitulo = v => (new RegExp(`(?:^|\\D)(${tiposIva().slice(1).join('|').replace('.', '[.,]')}) ?%`).exec(v) || [])[1]?.replace(',', '.');
const RETENIDO = /^(?!.*(% ?(de )?(reten|irpf)|(reten\w*|irpf) ?%)).*(reten|irpf)/;  // «Retención» o «IRPF 15 %», en euros; «% IRPF», no
// A qué columna va cada título de una hoja de Excel: la primera que lo reconoce
const TITULOS = {
  ingresos: [['fecha', /^(fecha|f (fra|factura|exp|emi))(?!.*(operac|cobro|pago|venc|registro))/], ['nif', /\b(nif|cif|dni|nie)\b/], ['hasta', /hasta|n(o|umero) final|ultimo n/],
    ['numero', /^(n|no|num|numero)( (?!client)|$)|^(factura|fra|serie|tique|ticket)/], ['nombre', /client|nombre|razon|destinatario/], ['retencion', RETENIDO],
    ['recargo', /^(?!.*%).*(recargo|\br eq|cuota rec|cuota re$)/], ['base', /base|sin iva|neto|subtotal/], ['cuota', /cuota|(importe|total) (de |del )?iva$/], ['total', /total|con iva|iva inc/], ['tipo', /^(?!.*(reten|irpf|recargo|\br eq)).*(%|tipo|^iva$)/]],
  otros: [['fecha', /^fecha/], ['nif', /\b(nif|cif|dni|nie)\b/], ['retencion', RETENIDO], ['concepto', /tipo|categoria/],
    ['nombre', /descrip|concepto|nombre|detalle/], ['importe', /importe|total|euros/]],
};
const llano = v => v.normalize('NFKD').replace(/[\u0300-\u036f.]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();

// Lo pegado, hecho filas: [{ fecha: '2026-01-05', base: '100,00', … }]. `cols`: las columnas que se ven desde la casilla donde se pega. Si
// entre las primeras filas están los títulos, cada columna va a la suya aunque vengan en otro orden, y la fila de los totales no entra
function leerPegado(lista, cols, texto) {
  let lineas = texto.replace(/\r/g, '').replace(/\n+$/, '').split('\n').map(l => l.split('\t').map(v => v.trim())), sobran = [], tipos = [];
  const suyas = l => l.map(v => (TITULOS[lista].find(([, r]) => r.test(llano(v))) || [''])[0]), mal = new Set();
  const n = lineas.slice(0, 5).findIndex(l => suyas(l).filter(Boolean).length > 1 && l.every(v => !fechaPegada(v) && !(v && Number.isFinite(cantidad(v)))));
  if (n >= 0) {
    const titulos = lineas[n], k = suyas(titulos);
    titulos.forEach((v, i) => {
      if (!k.includes('nombre') && /concepto|descrip|detalle/.test(llano(v))) k[i] = 'nombre';  // sin cliente, lo que diga de qué es
      const t = lista === 'ingresos' && tipoDelTitulo(v);  // «Base 10 %», «IVA 10 %», «Base 21 %»…: una línea por tipo
      if (t && ['base', 'cuota', 'tipo'].includes(k[i])) k[i] = `${k[i] === 'base' ? 'base' : 'cuota'} ${t}`;
    });
    tipos = [...new Set(k.map(x => x.split(' ')[1]).filter(Boolean))];
    cols = k.map((x, i) => k.indexOf(x) === i ? x : '');  // dos títulos para lo mismo: el primero
    const total = l => /^((sub)?total|suma)/.test(llano(l.find(Boolean))) && !fechaPegada(l[cols.indexOf('fecha')] || '');
    lineas = lineas.slice(n + 1).filter(l => l.some(Boolean) && !total(l));
    const iva = titulos.findIndex((v, i) => cols[i] === 'tipo' && llano(v) === 'iva'), base = cols.indexOf('base');
    if (iva >= 0) {  // «IVA» a secas es el tipo o la cuota: lo dicen sus cifras
      const dichos = lineas.filter(l => l[iva]).map(l => [l[iva], base < 0 ? NaN : cantidad(l[base])]);
      const esTipo = dichos.every(([v]) => /^\d+([.,]5)? ?%?$/.test(v) && tipoPegado(v)) || dichos.some(([v]) => v.includes('%'))
        || (base < 0 ? dichos.filter(([v]) => tipoPegado(v)).length * 2 > dichos.length : dichos.some(([v, b]) => !deCuota(b, cantidad(v))));
      if (!esTipo) cols[iva] = cols.includes('cuota') ? '' : 'cuota';
    }
    sobran = titulos.filter((v, i) => v && !cols[i]);
  } else sobran = [...new Set(lineas.flatMap(l => l.slice(cols.length)).filter(Boolean))];
  const valor = (k, v) => {
    const clase = k === 'total' ? 'decimal' : (columnas(lista).find(c => c[0] === k.split(' ')[0]) || [])[2];
    if (!v || clase === 'decimal') return /^-\s*€?$/.test(v) ? '' : v;  // «-   €»: el cero con el formato de contabilidad
    const dicho = clase === 'date' ? fechaPegada(v) : clase === 'iva' ? tipoPegado(v)
      : clase === 'gasto' ? (Object.entries(d.tipos).find(([c, t]) => c === v || t.toLowerCase() === v.toLowerCase()) || [''])[0] : v;
    if (!dicho) mal.add(v);
    return dicho;
  };
  const filas = lineas.map(l => Object.fromEntries(l.map((v, i) => [cols[i], v]).filter(([k]) => k).map(([k, v]) => [k, valor(k, v)])));
  return { filas: tipos.length ? filas.flatMap(f => porTipos(f, tipos)) : filas, conTitulos: n >= 0, sobran, mal: [...mal] };
}

// Una fila con la base (y la cuota) de cada tipo en su columna, hecha una línea por tipo; la retención, solo en la primera
function porTipos(f, tipos) {
  const comun = Object.fromEntries(Object.entries(f).filter(([k]) => !k.includes(' ') && k !== 'total' && k !== 'base'));
  const lineas = tipos.map(t => ({ ...comun, tipo: t, base: f[`base ${t}`] ?? f.base ?? '', ...(f[`cuota ${t}`] ? { cuota: f[`cuota ${t}`] } : {}) })).filter(x => cantidad(x.base));
  return lineas.map((x, i) => i && x.retencion ? { ...x, retencion: '' } : x);
}

// Lo que no viene y sale de lo demás: la base, del total menos la cuota; el tipo, de la base y la cuota (o, si no, el de la línea de antes,
// como «Añadir línea»). La cuota que sale sola de la base y el tipo no se escribe
function completar(r, antes) {
  const n = k => r[k] ? cantidad(r[k]) : NaN, x = { ...r };
  const menos = n('cuota') + (r.recargo ? n('recargo') : 0);
  if (!r.base && !r.retencion && Number.isFinite(n('total') - menos)) x.base = euros(centimos(n('total') - menos));
  if (!('tipo' in r)) x.tipo = deCuota(cantidad(x.base), n('cuota')) || antes;
  if (x.base && x.tipo && centimos(cantidad(x.base) * Number(x.tipo) / 100) === n('cuota')) x.cuota = '';
  return x;
}

function pegar(lista, td, texto) {
  const desde = l => l.slice(l.indexOf(td.dataset.col)).filter(k => k !== 'causa'), vistas = desde([...td.parentElement.children].filter(x => x.dataset.col && !x.hidden).map(x => x.dataset.col));
  const todas = desde(columnas(lista).map(c => c[0])).filter(k => !['recargo', ...Object.keys(DE_CONTABILIDAD)].includes(k) || vistas.includes(k)), ancho = Math.max(...texto.split('\n').map(l => l.split('\t').length));
  // sin títulos, por las columnas que se ven; si traen más, por todas, también las que no salen por estar vacías
  const p = leerPegado(lista, ancho > vistas.length && ancho <= todas.length ? todas : vistas, texto), sinBase = [];
  let n = 0;
  const libre = () => { const t = filas(lista); while (t[n] && !vacia(leerFila(t[n]))) n++; return t[n]; };
  let tr = p.conTitulos ? libre() : td.parentElement, tipo = '';
  for (const dicha of p.filas) {
    if (!tr) $(lista).querySelector('tbody').append(tr = fila(lista, {}));
    const suyo = tr.querySelector('[data-k="tipo"]'), r = lista === 'ingresos' ? completar(dicha, suyo.value || tipo) : dicha;
    for (const [k, v] of Object.entries(r)) {
      const i = tr.querySelector(k === 'total' ? '.total' : `[data-k="${k}"]`);
      if (!i) continue;
      i.value = v;
      if (i.inputMode === 'decimal') escribirImporte(i);
    }
    if (lista === 'ingresos') {
      tipo = suyo.value;
      if (r.total && !r.base && !r.retencion) deTotal(tr, r.total);  // con retención no se sabe si el total la lleva descontada
      if (r.total && !leerFila(tr).base) sinBase.push(r.total);
      calculada(tr);
    }
    tr = p.conTitulos ? libre() : tr.nextElementSibling;
  }
  if (lista === 'ingresos') recortar();
  else recortarGastos();
  cambio();
  const citas = x => x.slice(0, 4).map(v => `«${v}»`).join(', ') + (x.length > 4 ? '…' : '');
  avisar([p.filas.length === 1 ? 'Una línea pegada.' : `${p.filas.length} líneas pegadas.`, p.mal.length ? `No se entiende ${citas(p.mal)}: escríbelo a mano.` : '',
    sinBase.length ? `No se ha podido sacar la base de ${citas(sinBase)}: esas líneas están sin importe.` : '',
    p.sobran.length ? `No se usa lo de ${citas(p.sobran)}.` : ''].filter(Boolean).join(' '));
}

async function accion(b, hacer) {
  b.disabled = true;
  try {
    if (await guardar(true)) await hacer();
    else verChoque();
  } catch (e) {
    avisar(e.message);
  } finally {
    b.disabled = false;
  }
}

$('apuntes').addEventListener('input', e => {
  if (e.target.name === 'metodo_irpf') $('seccion_modulos').hidden = e.target.value !== 'modulos';
  if (e.target.name === 'epigrafe' && e.target.closest('#modulos')) { epigrafeDeActividad(e.target.value); pintarSignos(escrito().modulos); }
  if (['regimen_iva', 'metodo_irpf', 'forma', 'prorrata', 'sii'].includes(e.target.name)) verDatos();
  if (e.target.name === 'forma' || e.target.closest('#otros')) recortarGastos();
  if (e.target.name === 'prorrata') { d.tratos = escrito().tratos; pintarTratos(); }
  if (['criterio_caja', 'regimen_iva'].includes(e.target.name)) { d.ingresos = filas('ingresos').map(leerFila).filter(r => !vacia(r)); pintarLista('ingresos'); }
  if (e.target === iae && conLetras()) return;  // lo está buscando
  const tr = e.target.closest('#ingresos tr');
  if (tr && e.target.classList.contains('total')) deTotal(tr);
  else if (tr) {
    if (['base', 'cuota'].includes(e.target.dataset.k)) delete tr.dataset.porTotal;  // manda lo último que se escribe
    calculada(tr);
  }
  cambio();
});
$('apuntes').addEventListener('focusout', e => { if (e.target.inputMode === 'decimal' && !e.target.closest('#tratos')) escribirImporte(e.target); });
$('apuntes').addEventListener('submit', e => e.preventDefault());
$('apuntes').addEventListener('paste', e => {
  const lista = e.target.closest('#ingresos') ? 'ingresos' : e.target.closest('#otros') ? 'otros' : '', texto = e.clipboardData.getData('text/plain');
  if (soloMira || !lista || !/[\t\n]./.test(texto)) return;  // en una casilla de solo lectura también se puede pegar
  e.preventDefault();
  pegar(lista, e.target.closest('td'), texto);
});
$('año').onchange = () => ir(Number($('año').value), d.t);
$('preparar').onclick = e => accion(e.target, async () => {
  const r = await pedir('trimestre/ficheros', { año: d.año, t: d.t });
  if (!r.preparado) return avisar(r.problemas_aeat.join(' '));  // de antes de empezar o de después de cerrar, por si se dijo en otra ventana
  d.preparado = r.preparado;
  pintarLoPreparado();
  $('preparado').scrollIntoView({ block: 'nearest' });
  avisar(r.preparado.ficheros.some(f => f.modelo) ? 'Hecho. Debajo del botón tienes los ficheros y qué hacer con ellos.' : 'Hecho, menos los ficheros de Hacienda: debajo del botón pone por qué.');
});
$('presentado').onclick = e => accion(e.target, () => d.presentados.includes(d.t) ? marcar(e.target, 'deshacer', {}, 'Marca quitada.')
  : marcar(e.target, 'presentado', {}, `Marcado el ${d.t}T. Lo que llegue tarde irá al trimestre siguiente, y si algo cambia se avisará.`));
window.addEventListener('beforeunload', e => { if (sucio || choque) { guardar(); e.preventDefault(); } });

// El trimestre por partes: se ve una cada vez. Cada pestaña dice cuánto lleva y si hay algo mal escrito dentro.
const PARTES = [['ingresos', 'Ingresos'], ['gastos', 'Gastos sin factura'], ['tratos', 'Tipo de gasto'], ['datos', 'Datos del año']];
function verParte(parte) {
  sessionStorage.setItem('parte', parte);
  for (const s of document.querySelectorAll('#apuntes section[data-parte]')) s.classList.toggle('fuera', s.dataset.parte !== parte);
  for (const b of $('partes').querySelectorAll('button')) b.setAttribute('aria-current', String(b.dataset.parte === parte));
  $('empieza').hidden = parte !== 'datos' || dichoQueHace();
  const sigue = $('sigue');
  if (sigue) {
    // quien empieza entra por los datos, que son la última parte: de ahí, a la primera, si aún no tiene nada
    const n = PARTES.findIndex(p => p[0] === parte), otra = PARTES[n + 1] || (filas('ingresos').every(tr => vacia(leerFila(tr))) ? PARTES[0] : null);
    sigue.textContent = otra ? `Siguiente: ${otra[1][0].toLowerCase()}${otra[1].slice(1)} →` : 'Ver el resultado →';
    sigue.onclick = () => {
      if (otra) return verParte(otra[0]);
      const sale = $('resultado');  // en una pantalla ancha ya está al lado, y el botón parecía no hacer nada
      sale.scrollTop = 0;
      sale.scrollIntoView({ behavior: 'smooth' });
      sale.classList.add('señalada');
      setTimeout(() => sale.classList.remove('señalada'), 2500);
    };
  }
}
// Los que aún no dicen qué gasto son. Un proveedor con cada una de sus facturas dicha aparte (el portátil que vino de un libro, como bien de inversión) no: no falta nada
function sinSuTipo() {
  const dicho = tr => tr.querySelector('[data-k="concepto"]').value, todas = filas('tratos'), aparte = new Set(todas.filter(dicho).map(tr => tr.dataset.clave));
  const suyas = nif => d.sueltas.filter(x => x.clave.startsWith(`${nif}|`));
  return todas.filter(tr => !dicho(tr) && !(tr.dataset.clave && suyas(tr.dataset.clave).length && suyas(tr.dataset.clave).every(x => aparte.has(x.clave))));
}
function contarPartes() {
  const lineas = l => filas(l).filter(tr => !vacia(leerFila(tr))).length;
  const sinTipo = sinSuTipo().length;
  const sinDecir = [...$('tardias').querySelectorAll('select[data-falta]')].filter(i => !i.value).length;
  const cuenta = { ingresos: lineas('ingresos') || '', gastos: sinDecir ? `${sinDecir} que llegaron tarde` : lineas('otros') || '',
    tratos: sinTipo ? `${sinTipo} sin tipo` : '', datos: '' };
  for (const b of $('partes').querySelectorAll('button')) {
    const malas = document.querySelectorAll(`#apuntes section[data-parte="${b.dataset.parte}"] .duda`).length;
    b.querySelector('.cuenta').textContent = cuenta[b.dataset.parte] === '' ? '' : ` (${cuenta[b.dataset.parte]})`;
    b.querySelector('.mal').textContent = malas ? ` · ${malas} por corregir` : '';
  }
}
function montarPartes() {
  if (LLANO) PARTES.splice(0, PARTES.length, ['ingresos', 'Lo que has cobrado'], ['gastos', 'Gastos sin factura'], ['tratos', 'Tipo de gasto'], ['datos', 'Datos de tu negocio']);
  $('partes').replaceChildren(...PARTES.map(([parte, texto]) => {
    const b = nodo('button');
    b.type = 'button';
    b.dataset.parte = parte;
    b.append(texto, nodo('span', '', 'cuenta'), nodo('span', '', 'mal'));
    b.addEventListener('click', () => verParte(parte));
    return b;
  }));
  if (LLANO) {
    decirLlano($('datos'));  // lo mismo, sin jerga
    $('preparar').textContent = 'Preparar lo que hay que presentar';
    const a = nodo('a', 'Cómo se presenta en la web de Hacienda');
    a.href = '/ayuda#presentar-en-hacienda';
    $('acciones').append(a);
  }
  if (!PASO) return;
  $('partes').classList.add('camino');
  $('empieza').textContent = 'Antes de nada, los datos de tu negocio. Se escriben una vez.';
  const todos = boton('Ver todos los datos', () => {
    todosDatos = true;
    for (const l of $('datos').querySelectorAll('label')) l.hidden = false;
    verDatos();
    todos.remove();
  });
  $('datos').before(nodo('p', 'Con estos datos el programa sabe qué impuestos te tocan. Están en el alta de tu actividad (modelo 036 o 037); si no '
    + 'la tienes a mano, pregúntaselos a quien te la hizo.'));
  $('datos').after(todos);
  const sigue = nodo('button', '', 'sigue');
  sigue.type = 'button';
  sigue.id = 'sigue';
  $('apuntes').append(sigue);
}
$('apuntes').addEventListener('input', () => contarPartes());

// Donde se arregla lo que dice un aviso (`donde.py`): una parte («tratos»), un apartado de ella («caja») o uno de los datos del año («datos-epigrafe»).
// Se abre y se señala un momento; de los tipos de gasto, el primero que falta. Da `false` si es otra cosa: una casilla de un modelo
const DE_LA_PARTE = { caja: 'ingresos', tardias: 'gastos', participes: 'datos', modulos: 'datos' };
function verDonde(cual) {
  const [sitio, dato] = cual.split('-'), parte = DE_LA_PARTE[sitio] || sitio;
  if (!PARTES.some(([p]) => p === parte)) return false;
  verParte(parte);
  const casilla = dato ? $('datos').querySelector(`[name="${dato}"]`) : sitio === 'tratos' ? sinSuTipo()[0]?.querySelector('[data-k="concepto"]') : null;
  const caja = casilla?.closest('label, tr') || (sitio === parte ? document.querySelector(`#apuntes section[data-parte="${parte}"]`) : $(`seccion_${sitio}`));
  if (dato && casilla) caja.hidden = false;  // en «paso a paso», lo que casi nadie usa no sale mientras esté vacío
  caja.classList.add('señalada');
  caja.scrollIntoView({ block: casilla ? 'center' : 'nearest' });
  casilla?.focus({ preventScroll: true });
  setTimeout(() => caja.classList.remove('señalada'), 2500);
  return true;
}

const DIRECCION = /^#(20\d\d)\/([1-4])(?:\/([\w-]+))?$/;  // «#2026/4», «#2026/4/tratos» o, con una casilla, «#2026/4/303-71»
async function irA([, año, t, cual]) {
  if (d?.año !== Number(año) || d.t !== Number(t)) await ir(Number(año), Number(t));
  if (cual && !verDonde(cual)) irACasilla(cual);
}
// un aviso que se arregla en esta misma página no la vuelve a cargar
$('resultado').addEventListener('click', e => {
  const a = e.target.closest('a.ir-ahi'), m = a?.pathname === location.pathname && DIRECCION.exec(a.hash);
  if (!m || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  irA(m);
});
const pedido = DIRECCION.exec(location.hash);
perfil().then(p => {
  PASO = p?.nivel === 'paso';
  LLANO = LLANOS.includes(p?.nivel);
  montarPartes();
  if (pedido) irA(pedido);
  else ir();
});
