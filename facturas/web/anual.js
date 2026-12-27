'use strict';
const COLUMNAS = [['nombre', 'Qué es'], ['clase', 'Tipo', 'clase'], ['fecha', 'Empieza a usarse', 'date'], ['valor', 'Valor sin IVA', 'decimal'],
  ['porcentaje', '% al año', 'pct'], ['afecto', '% de uso en el negocio', 'pct'], ['escaso', 'De una vez', 'check'], ['baja', 'Baja', 'date'],
  ['amortizado', 'Ya amortizado', 'decimal'], ['amortizado_el', '…el día', 'date']];
// Lo que va debajo de otra casilla, y solo cuando toca (`segunTipo`): la matrícula de un vehículo o la referencia catastral de un local, y, al dar
// de baja un bien, por qué se va y el número de la factura con que se vendió
const DEBAJO = { clase: [['identificador', 'Matrícula o referencia catastral']], baja: [['motivo', 'Por qué se da de baja', 'motivo'], ['venta', 'Número de la factura de venta', 'venta']] };
// Las que solo salen si se piden o hay algo escrito (todas juntas no caben en un portátil): el día en que se deja de usar y lo que ya venía
// amortizado de antes (de otro programa, con otro porcentaje)
const APARTE = {
  baja: [['baja', 'motivo', 'venta'], 'Dar de baja un bien', 'Cuando se vende, se tira o deja de usarse en el negocio: el día, por qué y, si se vende, con qué factura. Desde el día siguiente no se amortiza'],
  antes: [['amortizado', 'amortizado_el'], 'Ya venía amortizado en parte',
    'Para un bien que ya se amortizaba con otro programa o con otro porcentaje: lo que llevaba amortizado un día; desde el siguiente se sigue con el de ahora'],
};
const aparte = k => { const g = Object.keys(APARTE).find(x => APARTE[x][0].includes(k)); return g ? 'de-' + g : ''; };
let d = null, espera = 0, guardando = Promise.resolve(), sucio = false;

// Los guardados de la página van de uno en uno: cada uno lleva la versión que dejó el anterior. Dos a la vez (se sigue escribiendo mientras
// llega la respuesta) se daban por «cambiado desde otra ventana» sin otra ventana
const enCola = hacer => (guardando = guardando.then(hacer));

// Lo guardado en las casillas sueltas (quién declara, las provincias y los locales del 347, las fichas del 190 y la renta), según lo último que ha contestado el programa
const GUARDADO = {
  declarante: k => d.declarante[k] || '',
  provincias: n => { const x = d.terceros.find(y => y.nif === n); return x && !x.propuesta ? x.provincia || '' : ''; },
  locales: n => d.locales[n] ?? null,
  perceptores: c => { const [n, dato] = c.split('|'); return filasDe(n)[0]?.escrito[dato] || ''; },
  renta: k => d.renta.escrito[k] || '',
};
const SUELTAS = ['declarante', 'provincias', 'locales', 'perceptores'], PARTES = [...SUELTAS, 'renta'];
// `tocado`: las que se han tocado, con lo que se veía en cada una: solo se guardan esas, que en las demás puede estar escribiendo otra persona (`a_la_vez.solo_lo_tocado`). `delante`: lo que
// había guardado en cada una cuando se pintó (`vista`), que no es lo último que ha llegado si se está en ella: lo que otra persona ponía entretanto se pisaba sin haberlo visto
const tocado = Object.fromEntries(PARTES.map(p => [p, new Map()])), delante = Object.fromEntries(PARTES.map(p => [p, {}]));
const vista = (parte, cual) => { delante[parte][cual] = GUARDADO[parte](cual); };
const tocar = (parte, cual) => { if (!tocado[parte].has(cual)) tocado[parte].set(cual, cual in delante[parte] ? delante[parte][cual] : GUARDADO[parte](cual)); };
const quieta = (parte, cual, i) => document.activeElement !== i && !tocado[parte].has(cual);  // ni se está en ella ni tiene nada sin guardar: se puede pintar
// Lo que va en una petición: {parte: {casilla: lo que había}}. Si no se guarda, `devolver`: sigue tocado; si sí (`alDia`), lo que se haya tocado en ellas mientras parte de lo que hay ahora
function sacar(...partes) {
  const visto = Object.fromEntries(partes.map(p => [p, Object.fromEntries(tocado[p])]));
  for (const p of partes) tocado[p].clear();
  return visto;
}
const devolver = visto => { for (const [p, suyo] of Object.entries(visto)) for (const [c, habia] of Object.entries(suyo)) tocado[p].set(c, habia); };

// La lista de bienes se guarda entera, con la versión de la que hay a la vista (`laVista`), que no es siempre la última que ha llegado: al guardar otra cosa llega también la que haya puesto
// otra persona, y con su número lo de aquí se guardaba encima de lo suyo. Si no se está en ella ni tiene nada a medias, se pinta la nueva; si no, al guardarla se pregunta
let laVista = null;
const bienesDeOtro = () => laVista !== d.version;
const bienesAMedias = () => sucio || $('bienes').contains(document.activeElement) || filas().some(tr => !tr.dataset.id && Object.values(leerFila(tr)).some(Boolean));

// Lo que contesta el programa. `visto`: lo que se acaba de guardar (`sacar`). Lo que ha puesto otra persona en lo demás se ve ya
function alDia(r, visto = {}) {
  d = r;
  for (const [p, suyo] of Object.entries(visto)) for (const c of Object.keys(suyo)) {
    vista(p, c);
    if (tocado[p].has(c)) tocado[p].set(c, delante[p][c]);
  }
  if (bienesDeOtro() && !bienesAMedias()) {
    laVista = d.version;
    pintarBienes();
  }
  casillasRenta();
  pintarResultado();
}

// Lo que no se ha guardado porque eso mismo se ha cambiado en otra ventana: se queda dicho en su apartado hasta que se elige con qué quedarse, como en «Contabilidad». `sin()`: dar por no
// tocado lo de aquí; `con(respuesta)`: lo que hay ahora, para guardarlo encima
function chocar(donde, r, guardarlo, con, sin) {
  const caja = $(`choque-${donde}`) || nodo('div', undefined, 'choque'), botones = nodo('p');
  const boton_ = (texto, hacer, clase) => Object.assign(nodo('button', texto, clase), { type: 'button', onclick: () => { caja.remove(); hacer(); } });
  caja.id = `choque-${donde}`;
  caja.setAttribute('role', 'alert');
  botones.append(boton_('Guardar lo de aquí, en vez de aquello', () => { con(r); guardarlo(); }, 'principal'), boton_('Quedarme con aquello', () => { sin(); ir(d.año); }, 'usar'));
  // lo que ha puesto la otra persona, como se lee en su casilla, y en cuál
  const pone = (r.ahora || []).filter(([, , v]) => typeof v !== 'boolean').map(([p, c, v]) => {
    const f = p === 'perceptores' && fichas().find(x => c.startsWith(`${x.dataset.nif}|`));
    const i = f ? f.querySelector(`[data-k="${c.split('|')[1]}"]`) : p === 'provincias' ? $('terceros').querySelector(`select[data-nif="${c}"]`) : $(p === 'renta' ? 'renta_datos' : 'declarante').querySelector(`[name="${c}"]`);
    const rotulo = (i?.getAttribute('aria-label') || i?.closest('label')?.firstChild.textContent || '').split(' (')[0];
    return (v ? `«${[...(i?.options || [])].find(o => o.value === v)?.textContent || v}»` : 'nada') + (rotulo && ` en «${rotulo}»`) + (f ? `, de ${f.querySelector('summary b').textContent}` : '');
  });
  caja.replaceChildren(nodo('p', r.error), ...(pone.length ? [nodo('p', `Ahora pone ${seguidos(pone)}.`)] : []), botones);
  if (!caja.isConnected) $(donde).before(caja);
  caja.scrollIntoView({ block: 'nearest' });
}

const filas = () => [...$('bienes').querySelectorAll('tbody tr')];
function leerFila(tr) {
  const r = { id: tr.dataset.id || '', factura: tr.dataset.factura || '' };
  for (const i of tr.querySelectorAll('[data-k]')) r[i.dataset.k] = i.type === 'checkbox' ? (i.checked ? '1' : '') : i.value.trim();
  return r;
}

function casilla(k, nombre, tipo, r) {
  let i;
  if (tipo === 'clase' || tipo === 'motivo') {
    const suyas = tipo === 'clase' ? Object.entries(d.clases).map(([c, x]) => [c, x.nombre]) : Object.entries(d.motivos).sort();
    i = nodo('select');
    i.append(...[['', tipo === 'clase' ? 'Elige…' : '¿Por qué?'], ...suyas].map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
    i.value = r[k] || '';
  } else {
    i = nodo('input');
    if (tipo === 'date') i.type = 'date';
    if (tipo === 'check') { i.type = 'checkbox'; i.checked = !!r[k]; }
    if (tipo === 'decimal' || tipo === 'pct') i.inputMode = 'decimal';
    if (tipo === 'venta') {
      i.placeholder = 'N.º de su factura';
      i.setAttribute('list', 'ventas-del-año');
    }
    if (tipo !== 'check') i.value = r[k] || '';
  }
  i.setAttribute('aria-label', nombre);
  i.dataset.k = k;
  return i;
}

// Lo que depende de lo escrito en la fila: con qué se identifica ese tipo de bien, y la razón y la factura de una baja
function segunTipo(tr) {
  const de = k => tr.querySelector(`[data-k="${k}"]`), c = d.clases[de('clase').value], ident = de('identificador'), motivo = de('motivo'), venta = de('venta');
  ident.placeholder = c && c.identificador ? c.identificador.replace(/^la /, '').replace(/^./, x => x.toUpperCase()) : '';
  ident.hidden = !ident.placeholder && !ident.value;
  motivo.hidden = !de('baja').value && !motivo.value && !venta.value;
  venta.hidden = !['02', '99'].includes(motivo.value) && !venta.value;
}

// El porcentaje que se usará si no se escribe otro: el máximo de la tabla
function pista(tr) {
  const c = d.clases[tr.querySelector('[data-k="clase"]').value], p = tr.querySelector('[data-k="porcentaje"]');
  p.placeholder = c ? String(c.maximo).replace('.', ',') : '';
  p.title = c ? `De ${String(c.minimo).replace('.', ',')} a ${c.maximo} %` : '';
  tr.querySelector('[data-k="afecto"]').placeholder = '100';
}

function fila(r) {
  const tr = nodo('tr');
  tr.dataset.id = r.id || '';
  tr.dataset.factura = r.factura || '';
  for (const [k, nombre, tipo] of COLUMNAS) {
    const td = nodo('td', undefined, `${tipo || 'texto'} ${aparte(k)}`.trim());
    td.append(casilla(k, nombre === '…el día' ? 'Ya amortizado: hasta qué día' : nombre, tipo, r), ...(DEBAJO[k] || []).map(([k2, nombre2, tipo2]) => casilla(k2, nombre2, tipo2, r)));
    tr.append(td);
  }
  const td = nodo('td'), b = nodo('button', '×');
  b.type = 'button';
  b.setAttribute('aria-label', 'Quitar el bien');
  b.onclick = () => { tr.remove(); cambio(); };
  td.append(b);
  tr.append(td);
  pista(tr);
  segunTipo(tr);
  return tr;
}

function boton(texto, hacer) {
  const b = nodo('button', texto, 'usar');
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

function tablaDe(titulos, cuerpo) {
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...titulos.map(x => nodo('th', x)));
  b.append(...cuerpo);
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  const caja = nodo('div', undefined, 'tabla');
  caja.append(t);
  return caja;
}

function pintarBienes() {
  const t = tablaDe([...COLUMNAS.map(c => c[1]), ''], (d.bienes.length ? d.bienes : [{}]).map(fila));
  COLUMNAS.forEach(([k], i) => { if (aparte(k)) t.querySelectorAll('th')[i].className = aparte(k); });
  const antes = $('bienes').querySelector('.tabla');
  const botones = Object.entries(APARTE).map(([g, [suyas, texto, porque]]) => {
    const con = 'con-' + g, b = boton(texto, () => { verAparte(g); t.querySelector(`[data-k="${suyas[0]}"]`)?.focus(); });
    t.classList.toggle(con, d.bienes.some(x => suyas.some(k => x[k])) || !!(antes && antes.classList.contains(con)));
    b.id = 'ver-' + g;
    b.title = porque;
    b.hidden = t.classList.contains(con);
    return b;
  });
  const ventas = nodo('datalist');  // las facturas de venta del año, para elegir con cuál se vendió
  ventas.id = 'ventas-del-año';
  ventas.append(...d.ventas.map(v => { const o = nodo('option', v.quien); o.value = v.numero; return o; }));
  $('bienes').replaceChildren(t, ventas, boton('Añadir un bien', () => {
    const tr = fila({});
    $('bienes').querySelector('tbody').append(tr);
    tr.querySelector('input').focus();
  }), ...botones);
}

function verAparte(g) {
  $('bienes').querySelector('.tabla').classList.add('con-' + g);
  $('ver-' + g).hidden = true;
}

function pintarPropuestas() {
  $('propuestas').replaceChildren();
  if (!d.propuestas.length) return;
  const ul = nodo('ul');
  ul.append(...d.propuestas.map(p => {
    const li = nodo('li');
    li.append(nodo('span', `${p.nombre}, ${fecha(p.fecha)}: ${euros(p.valor)} € `), boton('Añadir', e => {
      $('bienes').querySelector('tbody').append(fila({ nombre: p.nombre, fecha: p.fecha, valor: euros(p.valor), factura: p.factura }));
      e.target.closest('li').remove();
      cambio();
    }));
    return li;
  }));
  const p = nodo('p');
  p.append(nodo('mark', 'Facturas marcadas como bien de inversión que aún no están en la lista:'));
  $('propuestas').append(p, ul);
}

function pintarCalculo() {
  const cuerpo = d.amortizacion.map(x => {
    const tr = nodo('tr');
    tr.append(nodo('td', x.nombre), nodo('td', `${String(x.porcentaje).replace('.', ',')} %`), ...x.trimestres.map(n => nodo('td', euros(n), 'num')),
      nodo('td', euros(x.gasto), 'num'), nodo('td', euros(x.pendiente), 'num'));
    return tr;
  });
  $('amortizacion').replaceChildren();
  if (!cuerpo.length) return;
  $('amortizacion').append(nodo('h3', `Amortización de ${d.año}`), tablaDe(['Bien', '% al año', '1T', '2T', '3T', '4T', 'Gasto del año', 'Queda por amortizar'], cuerpo));
}

function pintarTerceros() {
  if (sucioTerceros) return;  // se ha escrito algo más mientras se guardaba: se pinta con la respuesta de lo siguiente (si no, se perdía)
  // quién declara: siempre a la vista (lo llevan todos los ficheros, no solo el 347); el representante, solo en una sociedad
  const persona = !d.sociedad && !d.atribucion, [apellidos, nombre] = partido(d.declarante.nombre);
  const enElNombre = persona && Boolean(document.activeElement?.dataset?.parte);  // el de una persona se escribe en dos casillas
  for (const i of $('declarante').querySelectorAll('input[name]')) if (document.activeElement !== i && !(i.name === 'nombre' && enElNombre)) {
    i.value = d.declarante[i.name] || '';
    vista('declarante', i.name);
  }
  // de una persona, los apellidos aparte: escrito de una vez no se sabía cuáles son, y sin la coma no salía ningún fichero
  for (const l of $('declarante').querySelectorAll('[data-persona]')) {
    const i = l.querySelector('input');
    l.hidden = !persona;
    if (document.activeElement !== i) i.value = i.dataset.parte === 'nombre' ? nombre : apellidos;
    l.classList.toggle('duda', persona && d.falta_nombre && !i.value.trim());
  }
  $('declarante').querySelector('[data-entidad]').hidden = persona;
  for (const l of $('declarante').querySelectorAll('[data-sociedad]')) l.hidden = !d.sociedad && !d.atribucion;
  $('que_representante').textContent = d.atribucion ? 'Quién representa a la comunidad (para el 390 y el 184)' : 'Representante legal (para el 390)';
  for (const l of $('declarante').querySelectorAll('[data-prorrata]')) l.hidden = !d.con_prorrata && !d.declarante.cnae;
  for (const l of $('declarante').querySelectorAll('[data-retiene]')) l.hidden = !d.perceptores.length && !d.declarante.correo;
  $('presentar347').hidden = !d.terceros.length;
  if (!d.terceros.length) return $('terceros').replaceChildren(nodo('p', 'Nadie pasa de 3.005,06 € en el año: no hace falta presentarlo.'));
  const vistos = new Set();  // un mismo NIF puede salir dos veces (el alquiler del local va aparte): la provincia, solo en la primera
  const deCaja = d.terceros.some(x => x.caja), nombrePais = new Intl.DisplayNames(['es'], { type: 'region', fallback: 'code' });
  const cabeza = ['NIF', 'Nombre', 'Clave', 'Provincia', '1T', '2T', '3T', '4T', 'Total', ...(deCaja ? [`Cobrado o pagado en ${d.año}`] : [])];
  $('terceros').replaceChildren(tablaDe(cabeza, d.terceros.map(x => {
    const tr = nodo('tr'), td = nodo('td'), s = nodo('select'), nombre = nodo('td', x.nombre);
    // por qué va en línea aparte (art. 34.1 del Reglamento de gestión)
    for (const [si, texto] of [[x.caja, 'criterio de caja: se da por años'], [x.isp, 'el IVA lo declaras tú: va sin él'],
      [x.metalico, `cobrado en efectivo: ${euros(x.metalico)}`]]) if (si) nombre.append(nodo('br'), nodo('small', texto));
    // por su código: sin ordenarlas, de la 01 a la 09 salían las últimas
    s.append(...[['', 'Elige…'], ...Object.entries(d.provincias).sort()].map(([v, t]) => { const o = nodo('option', v ? `${v} ${t}` : t); o.value = v; return o; }));
    s.value = x.provincia || '';
    s.dataset.nif = x.nif;
    if (x.nif) vista('provincias', x.nif);
    s.setAttribute('aria-label', `Provincia de ${x.nombre}`);
    s.onchange = () => { tocar('provincias', x.nif); cambioTerceros(); };
    if (!x.nif) td.append(x.pais ? nombrePais.of(x.pais) : nodo('mark', 'falta el país'));
    else if (vistos.has(x.nif)) td.append(nodo('small', 'la de arriba'));
    else {
      td.append(s);
      if (x.propuesta) td.append(nodo('small', ' propuesta'));
    }
    vistos.add(x.nif);
    if (x.alquiler) {  // un alquiler sin retención: si es el del local del negocio, va en línea aparte (arrendamiento de local de negocio)
      const l = nodo('label', ''), c = nodo('input'), q = nodo('small');
      c.type = 'checkbox';
      c.checked = x.local;
      c.dataset.nif = x.nif;
      vista('locales', x.nif);
      c.className = 'local';
      c.onchange = () => { tocar('locales', x.nif); cambioTerceros(); };
      l.append(c, ' local del negocio');
      q.append(l);
      nombre.append(nodo('br'), q);
    }
    tr.append(nodo('td', x.nif || x.operador), nombre, nodo('td', x.clave === 'A' ? 'A, compras' : 'B, ventas'), td,
      ...x.trimestres.map(n => nodo('td', x.anual ? '' : euros(n), 'num')), nodo('td', euros(x.total), 'num'),
      ...(deCaja ? [nodo('td', x.caja ? euros(x.cobrado) : '', 'num')] : []));
    return tr;
  })));
  pintarFaltas('347');
}

// Lo que falta para el fichero de uno de los resúmenes, si hace falta hacerlo: ya presentado y sin nada que cambiar, no. Sin el nombre para Hacienda se puede hacer, pero iría con
// el del negocio
function pintarFaltas(m) {
  const nombre = `Faltan ${LLANO ? 'tus apellidos y tu nombre' : 'los apellidos y el nombre de quien declara'}, arriba, en «Quién declara»: el fichero iría con «${d.declarante.nombre}».`;
  const mal = d.sustituir.some(x => x.modelo === m && !x.filas.length) ? [] : [...(d.falta_nombre ? [nombre] : []), ...d['errores_' + m]];
  $('falta' + m).replaceChildren(...mal.map(e => { const li = nodo('li'); li.append(nodo('mark', e)); return li; }));
}

// El nombre de una persona se guarda como «Apellidos, Nombre», que es como lo piden los ficheros. El que no lleva la coma (el del negocio, o uno escrito de una vez) no
// se sabe partir: las casillas salen en blanco, y mientras sigan así no se toca
const partido = n => String(n || '').includes(',') ? [n.slice(0, n.indexOf(',')).trim(), n.slice(n.indexOf(',') + 1).trim()] : ['', ''];
function elNombre() {
  const [apellidos, nombre] = ['apellidos', 'nombre'].map(p => $('declarante').querySelector(`[data-parte="${p}"]`).value.replaceAll(',', ' ').trim()), antes = d.declarante.nombre;
  return apellidos || nombre ? `${apellidos}, ${nombre}` : antes.includes(',') ? '' : antes;
}

const encima = r => { for (const [p, c, v] of r.ahora || []) tocado[p].set(c, v); };  // ya se ha visto lo que hay ahora: lo de aquí se guarda en su lugar
// Quedarse con lo de la otra persona en lo que choca: lo demás que se haya escrito se guarda igual. Si no se sabe qué es lo que choca, en todo
const sinLoQueChoca = (r, ...partes) => { if (!r.ahora) sacar(...partes); for (const [p, c] of r.ahora || []) tocado[p].delete(c); };
let esperaTerceros = 0, sucioTerceros = false;
function cambioTerceros() {
  sucioTerceros = true;
  clearTimeout(esperaTerceros);
  esperaTerceros = setTimeout(guardarTerceros, 500);
}

function guardarTerceros() {
  clearTimeout(esperaTerceros);
  return enCola(async () => {
    if (!sucioTerceros) return true;
    sucioTerceros = false;
    // las de este año, también la que se deja en «Elige…» (así se quita); las de otros años no se mandan y el servidor las conserva
    const provincias = Object.fromEntries([...$('terceros').querySelectorAll('select')].map(s => [s.dataset.nif, s.value]));
    const declarante = Object.fromEntries([...$('declarante').querySelectorAll('input[name]')].map(i => [i.name, i.value.trim()]));
    if (!d.sociedad && !d.atribucion) declarante.nombre = elNombre();
    const locales = { ...d.locales, ...Object.fromEntries([...$('terceros').querySelectorAll('input.local')].map(c => [c.dataset.nif, c.checked])) };
    const perceptores = Object.fromEntries(fichas().filter(tocada).map(f => [f.dataset.nif, leerFicha(f)])), visto = sacar(...SUELTAS);
    try {
      const r = await pedir('anual/terceros', { año: d.año, version: d.terceros_version, visto, provincias, declarante, locales, perceptores });
      if (!r.ok) {
        sucioTerceros = true;
        devolver(visto);
        chocar('declarante', r, guardarTerceros, encima, () => { sinLoQueChoca(r, ...SUELTAS); sucioTerceros = SUELTAS.some(p => tocado[p].size > 0); });
        return false;
      }
      alDia(r, visto);
      return true;
    } catch (e) {
      sucioTerceros = true;
      devolver(visto);
      avisar(e.message);
      return false;
    }
  });
}

// Comunidad de bienes o sociedad civil: lo que ha ganado y lo que le toca a cada uno (modelo 184)
function pintarDeVarios() {
  $('seccion_184').hidden = !d.atribucion;
  if (!d.atribucion) return;
  const r = d.de_varios, tanto = n => `${String(n).replace('.', ',')} %`;
  $('presentar184').hidden = !r;
  if (!r) return $('de_varios').replaceChildren(nodo('p', d.sin_184));
  const cifra = nodo('p', `${euros(Math.abs(r.neto))} € `, 'cifra'), propios = r.socios.some(x => x.propios), trabajo = r.socios.some(x => x.trabajo), retenido = r.socios.some(x => x.retencion);
  cifra.append(nodo('span', `${r.neto < 0 ? 'perdidos' : 'ganados'} en ${d.año} (${r.regimen.charAt(0).toLowerCase()}${r.regimen.slice(1)})`));
  const titulos = ['Nombre', 'Su parte', ...(trabajo ? ['Por trabajar en ella'] : []), 'Le toca', 'Difícil justificación', 'Va en su renta', ...(propios ? ['Pagado por su cuenta', 'Le queda'] : []), ...(retenido ? ['Retenciones'] : [])];
  $('de_varios').replaceChildren(cifra, tablaDe(titulos, r.socios.map(x => {
    const tr = nodo('tr');
    tr.append(nodo('td', x.nombre || x.nif || 'sin nombre'), nodo('td', tanto(x.parte) + (x.sigue ? '' : ` (hasta que salió, ${x.dias} días)`)),
      ...[...(trabajo ? [x.trabajo] : []), x.atribuido, x.dificil, x.importe, ...(propios ? [x.propios, x.suyo] : []), ...(retenido ? [x.retencion] : [])].map(n => nodo('td', euros(n), 'num')));
    return tr;
  })));
  if (LLANO) $('de_varios').prepend(nodo('p', d.frase_184));
  pintarFaltas('184');
}

function pintarPerceptores() {
  $('presentar190').hidden = !d.perceptores.length;
  if (!d.perceptores.length) $('perceptores').replaceChildren(nodo('p', 'No hay sueldos, profesionales ni alquileres con retención este año.'));
  else $('perceptores').replaceChildren(tablaDe(['Modelo', 'Clave', 'NIF', 'Nombre', 'Pagado', 'Retenciones'], d.perceptores.map(x => {
    const tr = nodo('tr'), clave = x.modelo === '180' ? '' : `${x.clave} ${x.subclave === '00' ? '' : x.subclave || '?'}`;
    tr.append(nodo('td', x.modelo), nodo('td', clave), nodo('td', x.nif || '¿NIF?'), nodo('td', (x.escrito.nombre || x.nombre) + (x.local ? ` (local ${x.local})` : '')), nodo('td', euros(x.importe), 'num'),
      nodo('td', euros(x.retencion), 'num'));
    return tr;
  })));
  pintarFichas();
  for (const m of ['190', '180']) {
    $('fichero' + m).hidden = !d.perceptores.some(x => x.modelo === m);
    if ($('fichero' + m).hidden) $('falta' + m).replaceChildren();
    else pintarFaltas(m);
  }
}

// La ficha de cada perceptor, con lo que Hacienda pide y no sale de las facturas ni de los sueldos. Solo se manda la de quien se toca, y no
// se rehacen mientras sean de los mismos: se está escribiendo en ellas
let fichasDe = '';
const fichas = () => [...$('datos190').querySelectorAll('.perceptor')];
const filasDe = nif => d.perceptores.filter(x => x.nif === nif);
const tocada = f => [...tocado.perceptores.keys()].some(c => c.startsWith(`${f.dataset.nif}|`));

function leerFicha(f) {
  const r = { ...filasDe(f.dataset.nif)[0]?.escrito };
  for (const i of f.querySelectorAll('[data-k]')) r[i.dataset.k] = i.value.trim();
  return r;
}

// `cual`: «2.», «3.»…, si es de otro de los locales del mismo dueño
function casillaFicha(c, filas, escrito, cual = '') {
  const l = nodo('label', c.texto), i = nodo(c.que === 'opciones' ? 'select' : 'input');
  let opciones = c.opciones;
  if (c.dato === 'provincia' || c.dato === 'local_provincia') opciones = opciones.map(([v, t]) => [v, `${v} ${t}`]);
  if (c.dato === 'clave') {  // las que pueden ser de un sueldo o de una factura; sin elegir, la que sale de lo que se le retiene
    const letras = filas.map(x => x.clase === 'trabajo' ? 'AEF' : 'FGHI').join(''), suya = filas.find(x => x.modelo === '190').de_oficio;
    const texto = (c.opciones.find(([v]) => v === suya) || [])[1];
    opciones = [['', texto ? `${texto}` : 'Elige…'], ...opciones.filter(([v]) => letras.includes(v[0]) && v !== suya).map(([v, t]) => [v, `${v[0]} ${v.slice(1)}: ${t}`])];
  } else if (c.que === 'opciones' && opciones[0][0]) opciones = [['', 'Elige…'], ...opciones];
  if (c.que === 'opciones') i.append(...opciones.map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
  if (c.que === 'importe') i.inputMode = 'decimal';
  if (c.que === 'año' || c.que === 'cifras') i.inputMode = 'numeric';
  if (c.que === 'municipio' || c.que === 'via') i.setAttribute('list', c.que === 'via' ? 'vias' : `municipios-${cual}${filas[0].nif}`);
  i.dataset.k = cual + c.dato;
  i.value = escrito[cual + c.dato] || '';
  l.append(i);
  return l;
}

function ficha(nif, escrito) {
  const filas = filasDe(nif), f = nodo('details', undefined, 'perceptor'), cab = nodo('summary'), corrientes = nodo('fieldset');
  const suyos = d.campos.filter(c => c.para.some(p => filas.some(x => x.cual.startsWith(p))));
  f.dataset.nif = nif;
  cab.append(nodo('b', ''), ' ', nodo('small', ''));
  corrientes.append(...suyos.filter(c => !c.raro).map(c => casillaFicha(c, filas, escrito)));
  f.append(cab, corrientes);
  for (const [local, titulo] of [[false, 'Baja, discapacidad, padres a su cargo y otros casos'], [true, 'Planta, puerta, bloque y otros datos de la dirección']]) {
    const raros = suyos.filter(c => c.raro && c.para.includes('180') === local);
    if (!raros.length) continue;
    const det = nodo('details'), grupo = nodo('fieldset');
    grupo.append(...raros.map(c => casillaFicha(c, filas, escrito)));
    det.open = raros.some(c => escrito[c.dato]);
    det.append(nodo('summary', filas.some(x => x.clase === 'trabajo') || local ? titulo : 'Otros casos'), grupo);
    f.append(det);
  }
  for (const { local } of filas.filter(x => x.local > 1)) {
    const cual = `${local}.`, det = nodo('details'), grupo = nodo('fieldset');
    const suyos = d.campos.filter(c => c.dato !== 'locales' && (c.para.includes('180') || c.para.includes('otro local')));
    grupo.append(...suyos.map(c => casillaFicha(c, filas, escrito, cual)));
    det.open = true;
    det.append(nodo('summary', `Local ${local}`), grupo);
    f.append(det);
  }
  for (const { local } of filas.filter(x => x.modelo === '180')) {
    const pueblos = nodo('datalist');
    pueblos.dataset.cual = local > 1 ? `${local}.` : '';
    pueblos.id = `municipios-${pueblos.dataset.cual}${nif}`;
    f.append(pueblos);
  }
  return f;
}

function pintarFichas() {
  const nifs = [...new Set(d.perceptores.map(x => x.nif).filter(Boolean))], clave = JSON.stringify([d.año, d.perceptores.map(x => [x.nif, x.cual, x.clase])]);
  if (clave !== fichasDe) {
    // al rehacerlas (se ha cambiado la clave de alguien), lo que se haya escrito mientras se guardaba, la casilla y las abiertas siguen igual
    const activa = document.activeElement, en = activa?.closest?.('.perceptor')?.dataset.nif, k = activa?.dataset?.k, letra = activa?.selectionStart;
    const abiertas = new Set(fichas().filter(f => f.open).map(f => f.dataset.nif)), escritas = new Map(fichas().filter(tocada).map(f => [f.dataset.nif, leerFicha(f)]));
    $('datos190').replaceChildren(...nifs.map(nif => ficha(nif, escritas.get(nif) || filasDe(nif)[0].escrito)));
    for (const f of fichas()) f.open = abiertas.has(f.dataset.nif);
    const otra = en && fichas().find(f => f.dataset.nif === en)?.querySelector(`[data-k="${k}"]`);
    if (otra) otra.focus();
    if (otra && letra != null) otra.setSelectionRange(letra, letra);  // se sigue escribiendo donde se estaba
    fichasDe = clave;
    let vias = $('vias');
    if (!vias) {
      vias = nodo('datalist');
      vias.id = 'vias';
      $('presentar190').append(vias);
    }
    vias.replaceChildren(...d.vias.map(v => { const o = nodo('option'); o.value = v; return o; }));
  }
  for (const f of fichas()) {
    const filas = filasDe(f.dataset.nif), mal = new Map(filas.flatMap(x => x.faltan)), { escrito } = filas[0];
    for (const i of f.querySelectorAll('[data-k]')) {
      const k = i.dataset.k, falta = mal.get(k), cual = `${f.dataset.nif}|${k}`;
      if (quieta('perceptores', cual, i)) {
        if (cual in delante.perceptores && delante.perceptores[cual] !== (escrito[k] || '')) i.value = escrito[k] || '';  // lo que ha escrito otra persona
        vista('perceptores', cual);
      }
      i.parentElement.classList.toggle('duda', !!falta);
      i.title = falta ? minuscula(falta) : '';
      if (falta) i.setAttribute('aria-invalid', 'true');
      else i.removeAttribute('aria-invalid');
    }
    for (const det of f.querySelectorAll('details')) if (det.querySelector('.duda')) det.open = true;
    const quien = [...new Set(filas.map(x => x.modelo === '180' ? 'alquila el local' : x.clase === 'trabajo' ? 'empleado o administrador' : 'profesional'))];
    // con el NIF y lo pagado: dos sueldos apuntados como «Nómina» daban dos fichas iguales, y era fácil cruzar los datos de dos personas
    f.querySelector('summary b').textContent = filas[0].escrito.nombre || filas[0].nombre || f.dataset.nif;
    const escritos = [...mal.keys()].filter(k => f.querySelector(`[data-k="${k}"]`)?.value.trim()).length, faltan = mal.size - escritos;  // lo escrito que no vale no «falta»
    f.querySelector('summary small').textContent = [quien.join(' y '), f.dataset.nif, `${euros(filas.reduce((s, x) => s + x.importe, 0))} € en el año`,
      faltan && `falta${faltan > 1 ? 'n' : ''} ${cuantos(faltan, 'dato')}`, escritos && `${cuantos(escritos, 'dato')} por corregir`, !mal.size && 'completo'].filter(Boolean).join(' · ');
    for (const pueblos of f.querySelectorAll('datalist')) {
      const prov = f.querySelector(`[data-k="${pueblos.dataset.cual}local_provincia"]`).value;
      pueblos.replaceChildren(...(d.municipios[prov] || []).map(m => { const o = nodo('option'); o.value = m; return o; }));
    }
    verConyuge(f);
  }
}

// El NIF del cónyuge, solo en la situación familiar que lo pide
function verConyuge(f) {
  const c = f.querySelector('[data-k="conyuge"]');
  if (c) c.parentElement.hidden = f.querySelector('[data-k="situacion"]').value !== '2';
}

// --- Corregir lo presentado (`sustitutivas`): lo que se presenta una vez al año y ahora sale distinto, y cómo se cambia en la sede ---

const RESPUESTAS = {};  // lo que se contesta de cada uno, mientras no se recarga la página
let corregirPintado = '';

function pintarCorregir() {
  // junto al botón de cada fichero, si ya se presentó: otro igual no lo admite Hacienda. Y si se marcó sin querer, se quita aquí
  const titulo = d.sustituir.some(x => x.filas.length) ? 'Corregir lo presentado' : 'Lo del año, presentado';
  for (const m of ['190', '180', '184', '347']) {
    const x = d.sustituir.find(y => y.modelo === m), p = $('hecho' + m), a = nodo('a', `«${titulo}»`);
    a.href = `/anual#${d.año}/corregir`;
    a.onclick = e => { e.preventDefault(); verCambiar(m); };
    p.hidden = !x;
    if (x) {
      $('fichero' + m).hidden = true;
      p.replaceChildren(`Consta como presentado${x.dia ? ` el ${fecha(x.dia)}` : ''}. Si fue sin querer, `, boton('quita la marca', e => quitarMarca(e.target, m)), '. Para cambiar algo, arriba, en ', a, '.');
    } else if (m === '184' || m === '347') $('fichero' + m).hidden = false;
  }
  const caja = $('corregir'), clave = JSON.stringify([d.año, d.sustituir]);
  if (clave === corregirPintado) return;  // al guardarse otra cosa no se pierde lo que se está escribiendo aquí
  corregirPintado = clave;
  const mal = d.sustituir.filter(x => x.filas.length), resto = d.sustituir.filter(x => !x.filas.length), como = nodo('a', 'Cómo se hace, paso a paso');
  como.href = '/ayuda#corregir-lo-anual';
  caja.hidden = !d.sustituir.length;
  caja.classList.toggle('corregido', !mal.length);
  caja.replaceChildren(nodo('h2', titulo));
  if (mal.length) {
    const p = nodo('p', `Con lo que hay ahora, ${mal.length > 1 ? 'esto no sale' : 'no sale'} como se presentó. Si lo de ahora es lo bueno, cámbialo también en Hacienda; `
      + 'si no, deja el dato como estaba. ');
    p.append(como);
    caja.append(p, ...mal.map((x, i) => porCambiar(x, i === mal.findIndex(y => !y.espera))));
  }
  if (resto.length) {
    const det = nodo('details', undefined, 'resto');
    det.append(nodo('summary', `Cambiar otra cosa de lo ya presentado: ${seguidos(resto.map(x => x.dicho))}`),
      nodo('p', 'Un domicilio, un dato de un trabajador o cualquier otra cosa que no sea un importe, o algo que se presentó sin que constara aquí.', 'tenue'),
      ...resto.map(x => porCambiar(x, false)));
    caja.append(det);
  }
}

const quitarMarca = (b, modelo, suyo = {}) => accionCorregir(b, async () => {
  if (!await guardarTodo()) return;
  const r = await pedir('presentado', { año: d.año, claves: [modelo], si: false, ...suyo });
  if (r.error) throw new Error(r.error);
  if (r.pregunta) return preguntarAntes(b, r.pregunta, caja => b.closest('p').after(caja), (otro, mas) => quitarMarca(otro, modelo, mas), () => verCambiar(modelo));
  d = await pedir(`anual/${d.año}`);
  pintarResultado();
  avisar('Marca quitada.');
});

function verCambiar(modelo) {
  const a = $('corregir').querySelector(`[data-modelo="${modelo}"]`);
  for (let x = a; x && x !== $('corregir'); x = x.parentElement) if (x.tagName === 'DETAILS') x.open = true;
  if (a.querySelector('.hacerlo')) a.querySelector('.hacerlo').open = true;
  a.scrollIntoView({ block: 'center' });
}

// Lo que cambia, en una tabla: cada casilla del 390 y de la renta o, en los demás, cada uno de los que salen
function tablaCambios(x) {
  const t = nodo('table'), cab = nodo('tr'), cuerpo = nodo('tbody'), caja = nodo('div', undefined, 'tabla'), de390 = DE_UNA_VIA.includes(x.modelo);
  cab.append(...(de390 ? ['Casilla', '', 'Presentado', 'Ahora'] : ['Quién', 'Qué', '', 'Presentado', 'Ahora']).map(y => nodo('th', y)));
  for (const f of x.filas) {
    f.cambios.forEach((c, i) => {
      const tr = nodo('tr'), quien = nodo('td', i ? '' : f.quien);
      if (!i && f.hacer !== 'cambiar') quien.append(nodo('br'), nodo('small', f.hacer === 'añadir' ? 'falta: hay que añadirlo' : 'sobra: hay que quitarlo'));
      tr.append(...(de390 ? [nodo('td', f.que.replace('casilla ', '')), nodo('td', f.quien)] : [quien, nodo('td', i ? '' : f.que), nodo('td', c.que)]),
        nodo('td', euros(c.era), 'num'), nodo('td', euros(c.es), 'num'));
      cuerpo.append(tr);
    });
  }
  t.append(nodo('thead'), cuerpo);
  t.firstChild.append(cab);
  caja.append(t);
  return caja;
}

const DE_UNA_VIA = ['390', '100'];  // los que se cambian siempre igual, se presentaran como se presentaran
function porCambiar(x, primero) {
  const a = nodo('article'), r = RESPUESTAS[`${d.año}/${x.modelo}`] ??= { via: '', justificante: x.numero, ...x.preparado };
  a.dataset.modelo = x.modelo;
  a.append(nodo('h3', LLANO && x.llano ? `${x.llano} · modelo ${x.modelo}` : `${minuscula(x.dicho)}${x.modelo === '100' ? ' (modelo 100)' : ''}`));
  const cuando = x.dia ? `Presentad${x.modelo === '100' ? 'a' : 'o'} el ${fecha(x.dia)}. ` : 'Se presentó con el 4.º trimestre. ';
  a.append(nodo('p', cuando + (x.sin_foto ? 'Entonces el programa no guardó lo que decía, y no se puede comparar con lo de ahora.' : x.filas.length ? `Ahora ${x.cambian}.` : 'Ahora diría lo mismo.')));
  if (x.filas.length) {
    const det = nodo('details');
    det.open = x.filas.length < 6;
    det.append(nodo('summary', 'Qué cambia'), tablaCambios(x));
    a.append(det);
  }
  if (x.hechos.length) {
    const ul = nodo('ul');
    ul.append(...x.hechos.map((y, i) => {
      const li = nodo('li', `Cambiado el ${fecha(y.dia)}: ${suWeb(y.como)}. `);
      if (!i) li.append(boton('Deshacer', e => cambiar(e.target, x, 'deshacer', 'Deshecho: vuelve a valer lo que se presentó antes.')));
      return li;
    }));
    a.append(ul);
  }
  if (x.espera) {
    a.append(nodo('p', `Antes corrige el ${x.espera}: tiene que sumar lo mismo.`, 'espera'));
    return a;
  }
  const hacerlo = nodo('details', undefined, 'hacerlo'), preguntas = nodo('div', undefined, 'preguntas'), pasos = nodo('div');
  hacerlo.open = r.abierta ?? primero;
  hacerlo.addEventListener('toggle', () => { r.abierta = hacerlo.open; });
  hacerlo.append(nodo('summary', 'Cambiarlo en Hacienda'), preguntas, pasos);
  a.append(hacerlo);
  if (x.pasos.formulario) {
    const g = nodo('fieldset');
    g.append(nodo('legend', `¿Cómo ${LLANO ? 'lo presentaste' : 'se presentó'}? Se cambia por el mismo sitio`), ...[['formulario', 'En el formulario de la web de Hacienda (también si se importó allí el fichero)'],
      ['fichero', 'Con «Presentación mediante fichero»']].map(([v, texto]) => {
      const l = nodo('label', undefined, 'marca'), i = nodo('input');
      i.type = 'radio';
      i.name = `via-${x.modelo}`;
      i.checked = r.via === v;
      i.onchange = () => { r.via = v; pintarPasos(x, r, pasos); };
      l.append(i, ` ${texto}`);
      return l;
    }));
    preguntas.append(g);
  }
  pintarPasos(x, r, pasos);
  return a;
}

// Lo que hay que hacer, según por dónde se presentó
function pintarPasos(x, r, caja) {
  const via = x.nadie ? 'nadie' : DE_UNA_VIA.includes(x.modelo) ? x.modelo : r.via, botones = nodo('p', undefined, 'botones'), partes = [];
  if (x.nadie) partes.push(nodo('p', 'Con lo que hay ahora no habría que presentarlo: no hay nadie a quien declarar.'));
  if (via === '390' || via === 'fichero') {
    const presento = LLANO ? 'presentaste' : 'se presentó';
    const l = nodo('label', `Número de justificante ${x.ultimo ? `del último que ${presento}, el del ${fecha(x.ultimo)}` : `de lo que ${presento}`}, no el del nuevo (13 cifras; empieza por ${x.modelo}). `
      + (x.numero ? 'El que lleva el fichero que hace este programa ya está puesto: compruébalo en el justificante' : 'Está en el PDF que da Hacienda al presentarlo')), i = nodo('input'), g = nodo('div', undefined, 'preguntas');
    i.value = r.justificante;
    i.inputMode = 'numeric';
    i.autocomplete = 'off';
    i.spellcheck = false;
    i.oninput = () => { r.justificante = i.value.trim(); };
    l.append(i);
    g.append(l);
    const b = boton('Preparar el fichero', e => accionCorregir(e.target, async () => {
      if (!await guardarTodo()) return;
      const h = await mandarCambio(x, 'fichero');
      avisar(`Hecho: ${h.fichero}, en ${h.carpeta}. ${h.problemas.length ? `Ojo: ${h.problemas.join(' ')} ` : ''}Sigue con los pasos de debajo.`);
    }));
    b.className = 'principal';
    const p = nodo('p', undefined, 'botones');
    p.append(b);
    partes.push(g, p);
  }
  if (via) {
    const ol = nodo('ol');
    ol.append(...x.pasos[via].map(y => nodo('li', suWeb(y))));
    partes.push(ol);
    botones.append(boton({ nadie: 'Ya lo he dado de baja', formulario: 'Ya lo he cambiado', 100: 'Ya la he rectificado' }[via] || 'Ya lo he presentado',
      e => cambiar(e.target, x, 'presentada', 'Apuntado. Desde ahora, lo presentado es lo de ahora.')));
  }
  if (x.filas.length || x.sin_foto) botones.append(boton('Lo que se presentó ya llevaba este cambio', e => cambiar(e.target, x, 'igual', 'Apuntado: no había nada que cambiar.')));
  caja.replaceChildren(...partes, botones);
}

const mandarCambio = async (x, hacer) => {
  const r = await pedir('anual/corregir', { año: d.año, modelo: x.modelo, hacer, ...RESPUESTAS[`${d.año}/${x.modelo}`] });
  if (r.error) throw new Error(r.error);
  return r;
};

async function accionCorregir(b, hacer) {
  b.disabled = true;
  try {
    await hacer();
  } catch (e) {
    avisar(e.message);
  } finally {
    b.disabled = false;
  }
}

const cambiar = (b, x, hacer, dicho) => accionCorregir(b, async () => {
  if (!await guardarTodo()) return;
  const r = await mandarCambio(x, hacer);
  delete RESPUESTAS[`${r.año}/${x.modelo}`];
  alDia(r);
  avisar(dicho);
});

function renglon(c, abiertas) {
  const r = nodo(c.lineas.length ? 'details' : 'div', undefined, 'renglon' + (c.importante ? ' importante' : ''));
  const cab = nodo(c.lineas.length ? 'summary' : 'div');
  cab.append(nodo('i', c.casilla), glosar(nodo('span', c.texto)), nodo('b', euros(c.importe)));
  r.append(cab);
  r.dataset.cual = c.casilla;
  if (!c.lineas.length) return r;
  r.open = abiertas.has(c.casilla);
  const ul = nodo('ul');
  ul.append(...c.lineas.map(l => {
    const li = nodo('li'), q = nodo(l.id ? 'a' : 'span', [l.nombre, l.numero].filter(Boolean).join(', ') || l.de);
    if (l.id) q.href = '/#' + l.id;
    li.append(nodo('small', fecha(l.fecha).slice(0, 5)), q, nodo('b', euros(l.importe)));
    return li;
  }));
  r.append(ul);
  return r;
}

function pintarResultado() {
  // en los niveles llanos, los avisos corrientes sin jerga; en «paso a paso», lo que es solo para saber va plegado
  const abiertas = new Set([...document.querySelectorAll('#resultado details[open]')].map(x => x.dataset.cual));
  const avisos = d.graves.map(([g, a], i) => [g, (LLANO && d.graves_llanos[i]) || a, d.graves_donde[i]]), plegados = PASO ? avisos.filter(([g]) => g === 'ojo') : [];
  $('avisos').replaceChildren(...avisos.filter(a => !plegados.includes(a)).map(([g, a, donde]) => avisoLi(a, g, undefined, donde)));
  $('mas-avisos')?.remove();
  if (plegados.length) {
    const det = nodo('details'), ul = nodo('ul');
    det.id = det.dataset.cual = 'mas-avisos';
    det.open = abiertas.has('mas-avisos');
    det.append(nodo('summary', plegados.length === 1 ? 'Una cosa más, solo para que lo sepas' : `${plegados.length} cosas más, solo para que las sepas`));
    ul.append(...plegados.map(([, a, donde]) => { const li = nodo('li', a); li.append(...irAhi(donde)); return li; }));
    det.append(ul);
    $('avisos').after(det);
  }
  const final = d.casillas.find(c => c.casilla === '86').importe, cifra = nodo('p', `${euros(Math.abs(final))} € `, 'cifra');
  cifra.append(nodo('span', `${final < 0 ? 'a favor en el año' : 'suma el año'}: es un resumen, con él no se paga nada`));  // «a ingresar» parecía otro pago
  const renglones = () => {
    const lista = d.casillas.map(c => renglon(c, abiertas));
    if (!PASO) return lista;
    const det = nodo('details', undefined, 'cuentas');  // contado con una frase; las casillas, detrás
    det.dataset.cual = 'cuentas-390';
    det.open = abiertas.has('cuentas-390');
    det.append(nodo('summary', 'Ver las cuentas'), ...lista);
    return [nodo('p', d.frase, 'frase'), det];
  };
  if (!LLANO) $('preparar').textContent = d.fichero_390 ? 'Preparar el Excel del año y el fichero del 390' : 'Preparar el Excel del año';
  // en paso a paso, la renta queda detrás de un botón mientras no tenga nada escrito
  $('seccion_renta').classList.toggle('de-mas', !(d.renta && Object.values(d.renta.escrito).some(Boolean)));
  document.querySelector('#apuntes [data-ver-todo]').hidden = Boolean(d.sociedad || d.atribucion);  // no hacen la renta: ofrecía una estimación que no hay
  $('modelo').replaceChildren(nodo('h2', LLANO && d.llano ? `${d.llano} · modelo 390` : 'Modelo 390'), ...(d.sin390 ? [nodo('p', LLANO ? d.sin390_llano : d.sin390)]
    : [cifra, ...renglones()]));
  pintarPropuestas();
  pintarCalculo();
  pintarTerceros();
  pintarDeVarios();
  pintarPerceptores();
  pintarCorregir();
  pintarRenta();
  pintarConviene();
  pintarLoPreparado();
  pintarIndice();
  señalar();
}

// El índice de apartados: la página es larga, y la renta quedaba cuatro pantallas más abajo sin nada que lo dijera. Solo los que este negocio tiene
const APARTADOS = [['corregir', 'Por corregir'], ['bienes', 'Bienes de inversión', 'Compras que duran años'], ['quien', 'Quién declara', 'Tu nombre para Hacienda'], ['m184', '184', 'Lo ganado (184)'],
  ['m347', '347', 'Clientes y proveedores (347)'], ['m190', '190 y 180', 'Lo retenido (190 y 180)'], ['renta', 'Renta', 'Tu renta'], ['conviene', 'Módulos o directa', '¿Seguir en módulos?'],
  ['86', '390', 'Resumen del IVA (390)']];
function pintarIndice() {
  const hay = cual => { const x = document.querySelector(`[data-cual="${cual}"]`); return x && !x.closest('[hidden], .corregido'); };
  const cierre = nodo('a', `Qué falta para cerrar ${d.año}`);  // la lista del cierre está en «Contabilidad», también para quien no la lleva por partida doble
  cierre.href = `/contabilidad#${d.año}/cierre`;
  const conRenta = !d.sociedad && !d.atribucion;  // en las demás, el apartado solo dice dónde va lo suyo
  $('indice').replaceChildren(...APARTADOS.filter(([cual]) => hay(cual) && (cual !== 'renta' || conRenta)).map(([cual, texto, llano]) => {
    const a = nodo('a', (LLANO && llano) || texto);
    a.href = `/anual#${d.año}/${cual}`;
    return a;
  }), ...(LLANO ? [] : [cierre]));
  medirIndice();
}
// lo que ocupa (uno o dos renglones), para que al ir a un apartado no le tape el título
const medirIndice = () => $('apuntes').style.setProperty('--indice', `${$('indice').offsetHeight}px`);
new ResizeObserver(medirIndice).observe($('indice'));

// Lo que ya se preparó: el Excel del año y el 390, debajo de su botón, y cada resumen, debajo del suyo
function pintarLoPreparado() {
  const p = $('falta-nombre'), a = nodo('a', LLANO ? 'Escribirlos' : 'Escribirlo'), excel = d.preparado[''];
  a.href = `/anual#${d.año}/quien`;
  p.hidden = !d.falta_nombre || !d.fichero_390 || Boolean(excel?.faltan.length);  // ya lo dice lo preparado
  p.replaceChildren(LLANO ? 'Antes, escribe tus apellidos y tu nombre como los tiene Hacienda: sin ellos no sale el fichero que se presenta. '
    : 'Para que salga el fichero del 390 falta el nombre ante Hacienda («Apellidos, Nombre»). ', a);
  pintarPreparado($('preparado'), excel, LLANO, [`Entra en ${LLANO ? 'la web de Hacienda' : 'la sede'}, abre el modelo 390 e importa su fichero.`, 'Mira que salga lo mismo que aquí y preséntalo.']);
  for (const caja of document.querySelectorAll('.hecho-fichero')) {
    const m = caja.dataset.de;
    pintarPreparado(caja, d.preparado[m], LLANO, [`En ${LLANO ? 'la web de Hacienda' : 'la sede'}, busca el modelo ${m} y elige «Presentación mediante fichero».`,
      `Cuando esté presentado, márcalo en «Inicio»${d.sustituir.some(x => x.modelo === m) ? '' : ', donde sale con su plazo'}.`]);
  }
}

function señalar() {
  if (bienesDeOtro()) return;  // las ha cambiado otra persona: sus filas no son las de aquí
  quitarMalEscritas($('bienes'));
  const mal = [], trs = filas().filter(tr => { const r = leerFila(tr); return r.nombre || r.valor || r.fecha; });
  for (const e of d.errores) {
    const i = trs[e.fila] && trs[e.fila].querySelector(`[data-k="${e.campo}"]`);
    if (i) mal.push([i, e.texto]);
  }
  malEscritas(mal);
}

// Renta: los datos se pintan al entrar en el año; el resultado, cada vez que cambia algo
function datosRenta() {
  const f = $('renta_datos');
  if (!d.renta) {
    f.hidden = true;
    return;
  }
  f.hidden = false;
  const s = f.querySelector('[name="comunidad"]');
  s.replaceChildren(...[['', 'Elige…'], ...Object.entries(d.renta.comunidades)].map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
  for (const i of f.querySelectorAll('input, select')) {
    i.value = d.renta.escrito[i.name] || '';
    vista('renta', i.name);
  }
  verRenta();
}
// Las que ha cambiado otra persona, como están ahora
function casillasRenta() {
  if (!d.renta) return;
  for (const i of $('renta_datos').querySelectorAll('input, select')) if (quieta('renta', i.name, i) && delante.renta[i.name] !== GUARDADO.renta(i.name)) {
    i.value = d.renta.escrito[i.name] || '';
    vista('renta', i.name);
  }
  verRenta();
}

// Lo del cónyuge, solo en la conjunta con él; el reparto de los hijos, solo en la individual; y lo que cobra Hacienda, si los pagos a
// cuenta los calcula ella
function verRenta() {
  const f = $('renta_datos'), conjunta = f.querySelector('[name="conjunta"]').value;
  for (const l of f.querySelectorAll('[data-conyuge]')) l.hidden = conjunta !== 'matrimonio';
  for (const l of f.querySelectorAll('[data-individual]')) l.hidden = !!conjunta;
  const pagado = f.querySelector('[name="pagos_hacienda"]');
  pagado.closest('label').hidden = !d.renta.de_hacienda && !pagado.value;
}

function pintarRenta() {
  const r = d.renta, caja = $('renta'), arriba = $('renta_sale');  // lo que sale, antes de las preguntas: quedaba dos pantallas más abajo
  arriba.replaceChildren();
  $('que_renta').hidden = !r;
  if (!r) return caja.replaceChildren(nodo('p', d.sin_renta || ''));
  const partes = [];
  const lista = (titulo, filas) => {
    if (!filas.length) return;
    partes.push(nodo('h3', titulo), tablaDe(['Casilla', '', 'Importe'], filas.map(c => {
      const tr = nodo('tr', undefined, c.importante ? 'importante' : '');
      tr.append(nodo('td', /^\d+$/.test(c.casilla) ? c.casilla : ''), nodo('td', c.texto), nodo('td', euros(c.importe), 'num'));
      return tr;
    })));
  };
  lista(r.modulos ? 'Actividad en módulos (apartado D2)' : 'Actividad en estimación directa simplificada (apartado D1)', r.actividad);
  if (r.dificil) partes.push(nodo('p', r.dificil));
  if (r.faltan.length) arriba.append(nodo('p', `${LLANO ? 'Para saber lo que te saldría' : 'Para estimar la cuota'} falta ${r.faltan.join(', ')}.`));
  else {
    const final = r.cuota.find(c => c.casilla === '0670').importe, cifra = nodo('p', `${euros(Math.abs(final))} € `, 'cifra');
    cifra.append(nodo('span', final > 0 ? 'a pagar en la renta (estimación)' : final < 0 ? 'a devolver en la renta (estimación)' : 'renta a cero'));
    arriba.append(cifra);
    lista('Cuota (estimación)', r.cuota);
  }
  // deducciones autonómicas: las calculadas, con su norma y su página del manual, y las demás de la comunidad para mirarlas
  const quitar = $('renta_datos').querySelector('[name="autonomicas_quitar"]');
  const quitadas = new Set(quitar.value.split(',').map(x => x.trim()).filter(Boolean));
  const cambiarQuitadas = (id, fuera) => { fuera ? quitadas.add(id) : quitadas.delete(id); quitar.value = [...quitadas].join(','); cambioRenta(quitar.name); };
  if (r.autonomicas.length || quitadas.size) {
    partes.push(nodo('h3', 'Deducciones autonómicas calculadas'));
    const lista = nodo('ul', undefined, 'autonomicas');
    for (const x of r.autonomicas) {
      const li = nodo('li'), a = nodo('a', x.nombre), b = nodo('button', 'Quitar', 'usar');
      a.href = x.fuente;
      a.target = '_blank';
      a.rel = 'noopener';
      b.type = 'button';
      b.onclick = () => cambiarQuitadas(x.id, true);
      li.append(a, ` — ${euros(x.importe)} €${x.como ? ` (${x.como})` : ''} `, b);
      if (x.duda) li.append(nodo('p', `Ojo: ${x.duda}`, 'tenue'));
      lista.append(li);
    }
    for (const id of quitadas) {
      const li = nodo('li', `Quitada: ${id} `), b = nodo('button', 'Volver a ponerla', 'usar');
      b.type = 'button';
      b.onclick = () => cambiarQuitadas(id, false);
      li.append(b);
      lista.append(li);
    }
    partes.push(lista);
  }
  if (r.no_calculadas.length) {
    const det = nodo('details');
    det.append(nodo('summary', `Otras deducciones de la comunidad (${r.no_calculadas.length}): piden datos que aquí no están`));
    const ul2 = nodo('ul');
    for (const x of r.no_calculadas) {
      const li = nodo('li'), a = nodo('a', x.nombre);
      a.href = x.fuente;
      a.target = '_blank';
      a.rel = 'noopener';
      li.append(a, x.por_que ? ` — ${x.por_que}` : '');
      ul2.append(li);
    }
    det.append(ul2);
    partes.push(det);
  }
  const ul = nodo('ul');
  ul.append(...[...r.errores.map(e => avisoLi(`${e.texto}`, 'antes')), ...r.avisos.map(a => avisoLi(a, 'ojo'))]);
  partes.push(ul, nodo('p', 'Las casillas son las del modelo de 2025 (el último aprobado); el de este año puede cambiarlas.'));
  caja.replaceChildren(...partes);
}

// solo a quien está en módulos: qué habría salido en estimación directa, y lo que falta por apuntar para saberlo
function pintarConviene() {
  const c = d.conviene;
  $('seccion_conviene').hidden = !c;
  if (!c) return;
  const partes = [];
  if (c.filas.length) partes.push(tablaDe(['', 'Módulos', 'Estimación directa'], c.filas.map(([que, ...importes]) => {
    const tr = nodo('tr');
    tr.append(nodo('td', que), ...importes.map(n => nodo('td', euros(n), 'num')));
    return tr;
  })));
  for (const dicho of [c.dice, c.sin_renta]) if (dicho) partes.push(nodo('p', dicho));
  if (c.falta.length) {
    const ul = nodo('ul');
    ul.append(...c.falta.map(x => avisoLi(x, 'ojo')));
    partes.push(ul);
  }
  $('conviene').replaceChildren(...partes);
}

let esperaRenta = 0, sucioRenta = false;
function cambioRenta(casilla) {
  tocar('renta', casilla);
  sucioRenta = true;
  clearTimeout(esperaRenta);
  esperaRenta = setTimeout(guardarRenta, 500);
}

function guardarRenta() {
  clearTimeout(esperaRenta);
  return enCola(async () => {
    if (!sucioRenta) return true;
    sucioRenta = false;
    const renta = Object.fromEntries([...$('renta_datos').querySelectorAll('input, select')].map(i => [i.name, i.value.trim()])), visto = sacar('renta');
    try {
      const r = await pedir('anual/renta', { año: d.año, version: d.renta_version, visto: visto.renta, renta });
      if (!r.ok) {
        sucioRenta = true;
        devolver(visto);
        chocar('renta_datos', r, guardarRenta, encima, () => { sinLoQueChoca(r, 'renta'); sucioRenta = tocado.renta.size > 0; });
        return false;
      }
      alDia(r, visto);
      return true;
    } catch (e) {
      sucioRenta = true;
      devolver(visto);
      avisar(e.message);
      return false;
    }
  });
}

function cambio() {
  sucio = true;
  clearTimeout(espera);
  espera = setTimeout(guardar, 500);
}

function guardar() {
  clearTimeout(espera);
  return enCola(async () => {
    if (!sucio) return true;
    sucio = false;
    const van = filas().filter(tr => { const x = leerFila(tr); return x.nombre || x.valor || x.fecha; });  // las que se guardan
    try {
      const r = await pedir('anual/bienes', { año: d.año, version: laVista, bienes: van.map(leerFila) });
      if (!r.ok) {
        sucio = true;
        chocar('bienes', r, guardar, x => { laVista = x.version; }, () => { sucio = false; });
        return false;
      }
      laVista = r.guardada;
      if (r.version === laVista) van.forEach((tr, n) => { tr.dataset.id = r.bienes[n].id; });  // si no, la lista ya es la de otra persona
      alDia(r);
      return true;
    } catch (e) {
      sucio = true;
      avisar(e.message);
      return false;
    }
  });
}

// Todo lo que se acaba de escribir, antes de cambiar de año o de hacer un fichero con ello
const guardarTodo = async () => await guardar() && await guardarTerceros() && await guardarRenta();

async function ir(año) {
  if (d && !await guardarTodo()) {
    $('año').value = d.año;
    return document.querySelector('.choque')?.scrollIntoView({ block: 'center' });  // antes, con qué se queda uno
  }
  try {
    d = await pedir('anual' + (año ? `/${año}` : ''));
  } catch (e) {
    return avisar(e.message);
  }
  history.replaceState(null, '', `/anual#${d.año}`);
  document.title = `Año ${d.año}`;
  $('negocio').textContent = d.negocio || 'Año';
  $('año').replaceChildren(...d.años.map(a => { const o = nodo('option', a); o.value = a; return o; }));
  $('año').value = d.año;
  $('escaso').textContent = d.escaso;
  $('modelo').replaceChildren();
  for (const p of PARTES) delante[p] = {};
  fichasDe = '';
  laVista = d.version;
  pintarBienes();
  datosRenta();
  pintarResultado();
}

$('apuntes').addEventListener('input', e => {
  const tr = e.target.closest('#bienes tr');
  if (tr && e.target.dataset.k === 'clase') pista(tr);
  if (tr) segunTipo(tr);
  if (tr) cambio();
});
$('apuntes').addEventListener('focusout', e => { if (['valor', 'amortizado'].includes(e.target.dataset.k)) escribirImporte(e.target); });
// Cambiar el «% al año» de un bien de años anteriores recalcula también lo ya declarado: se enseña dónde decir lo que llevaba
$('apuntes').addEventListener('change', e => {
  const tr = e.target.closest('#bienes tr');
  if (!tr || e.target.dataset.k !== 'porcentaje' || !tr.dataset.id) return;
  const desde = tr.querySelector('[data-k="fecha"]').value;
  if (!desde || Number(desde.slice(0, 4)) >= d.año || tr.querySelector('[data-k="amortizado"]').value) return;
  verAparte('antes');
  avisar(`Este bien se usa desde ${desde.slice(0, 4)}: con otro porcentaje se recalcula también lo de los años ya declarados. Para que siga desde donde iba, escribe en «Ya amortizado» lo que llevaba y hasta qué día.`);
});
$('apuntes').addEventListener('submit', e => e.preventDefault());
$('año').onchange = () => ir(Number($('año').value));
$('declarante').addEventListener('input', e => { tocar('declarante', e.target.name || 'nombre'); cambioTerceros(); });  // los apellidos y el nombre, sin `name`, son uno
$('renta_datos').addEventListener('input', e => { if (e.target.name === 'conjunta') verRenta(); cambioRenta(e.target.name); });
$('datos190').addEventListener('input', e => {
  const f = e.target.closest('.perceptor');
  tocar('perceptores', `${f.dataset.nif}|${e.target.dataset.k}`);
  verConyuge(f);
  cambioTerceros();
});
$('datos190').addEventListener('focusout', e => { if (e.target.inputMode === 'decimal') escribirImporte(e.target); });
for (const b of document.querySelectorAll('[data-fichero]')) b.onclick = async () => {
  b.disabled = true;
  try {
    if (!await guardarTodo()) return;
    const r = await pedir('anual/fichero' + b.dataset.fichero, { año: d.año });
    alDia(await pedir(`anual/${d.año}`));
    avisar(r.ok ? `Hecho el fichero del ${b.dataset.fichero}. Debajo del botón tienes lo que hay que hacer ahora.` : r.error);
  } catch (x) {
    avisar(x.message);
  } finally {
    b.disabled = false;
  }
};
$('preparar').onclick = async e => {
  e.target.disabled = true;
  try {
    if (await guardarTodo()) {
      const r = await pedir('anual/ficheros', { año: d.año });
      d.preparado = r.preparado;
      pintarLoPreparado();
      $('preparado').scrollIntoView({ block: 'nearest' });
      // el Excel siempre; el fichero del 390 para la sede, si hay 390 que presentar y no falta nada (si no, se dice por qué)
      avisar(`Hecho el Excel del año, con ${d.sin390 ? '' : 'el 390, '}el 347 y las amortizaciones${r.preparado[''].ficheros.some(f => f.modelo) ? ', y el fichero del 390' : ''}. Está debajo del botón.`);
    }
  } catch (x) {
    avisar(x.message);
  } finally {
    e.target.disabled = false;
  }
};
window.addEventListener('beforeunload', e => { if (sucio || sucioTerceros || sucioRenta) { guardarTodo(); e.preventDefault(); } });

// Un apartado («quien») o una casilla del 390 («86»): se enseña y se señala. En el nombre, la casilla que falta; en el 190 y el 180, la ficha a la que le falta algo
function verApartado(cual) {
  const sin = cual === 'm190' && fichas().find(f => f.querySelector('.duda'));
  if (sin) sin.open = true;
  irACasilla(cual);
  if (cual === 'quien') [...$('declarante').querySelectorAll('label:not([hidden]) input')].find(i => !i.value)?.focus({ preventScroll: true });
}
const DIRECCION = /^#(20\d\d)(?:\/(\w+))?$/;  // «#2026», «#2026/renta» o, con una casilla del 390, «#2026/86»
document.querySelector('main').addEventListener('click', e => {  // lo que lleva a esta misma página no la vuelve a cargar
  const a = e.target.closest('#indice a, a.ir-ahi, #falta-nombre a'), m = a?.pathname === location.pathname && DIRECCION.exec(a.hash);
  if (!m || Number(m[1]) !== d?.año || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  verApartado(m[2]);
});
const pedido = DIRECCION.exec(location.hash);
let PASO = false, LLANO = false;  // el nivel de quien lo abre (`niveles`)
perfil().then(p => {
  PASO = p?.nivel === 'paso';
  LLANO = LLANOS.includes(p?.nivel);
  if (LLANO) decirLlano(document.querySelector('main'));
  // después de pintarla: el apartado de la renta ya está en la página, y hasta entonces no se sabe si va guardado ni dónde queda
  ir(pedido ? Number(pedido[1]) : undefined).then(() => pedido?.[2] && verApartado(pedido[2]));
});
