'use strict';
const VISTAS = { mirar: 'Por mirar', factura: 'Con su factura', no_lleva: 'No llevan factura', sin_pago: 'Facturas sin pago', cobro: 'Entradas por mirar', entrada: 'Entradas' };
const AYUDA = {
  mirar: ['Cargos del banco sin una factura clara. Lo que decidas aquí sirve para los cargos parecidos.', 'Todos los cargos están explicados.'],
  factura: ['Cargos con su factura. Si alguno no es, deshazlo.', 'Todavía no hay ningún cargo con su factura.'],
  no_lleva: ['La cuota de autónomo, las comisiones, los intereses, los seguros y las tasas pasan solos a los gastos del trimestre. Los impuestos, los traspasos y lo que sacas para ti no son un gasto.', 'Aún no has marcado ningún cargo como que no lleva factura.'],
  sin_pago: ['Facturas de las fechas del extracto que no aparecen pagadas. Pueden estar sin pagar, o pagadas en efectivo o desde otra cuenta.', 'Todas las facturas de esas fechas están pagadas.'],
  cobro: ['Dinero que ha entrado y no se sabe qué es. Lo que decidas sirve para las entradas parecidas. Las ventas y los cobros a clientes se comparan con los ingresos apuntados en cada trimestre.', 'Todas las entradas están explicadas.'],
  entrada: ['Entradas de dinero ya explicadas. Los abonos del datáfono, las devoluciones de Hacienda y los traspasos propios se reconocen solos.', 'Todavía no hay ninguna entrada explicada.'],
};
const MAXIMO = 200;
let d = null, vista = 'mirar', abierto = null, PASO = false, LLANO = false, MODELOS = {};  // MODELOS: el nombre llano de cada modelo (`niveles`)
let eligiendo = null;  // el movimiento del que se ha dicho que es un recibo devuelto de un cliente, y falta decir cuál
let yo = '', PERSONAS = {}, cambiado = null;  // PERSONAS: {clave: nombre} de las del despacho; `cambiado`: {id, dice} del movimiento que ha decidido otra persona mientras se miraba
const DE_CLIENTES = ['suplido', 'provision'];  // dinero de los clientes, que se apunta en «Emitir» (`fondos`)
// lo que casi nadie usa no se ofrece en los niveles llanos, salvo a quien ya lo lleva; y a una sociedad, lo de un autónomo, ni al revés (`fuera`)
const ofrecidos = lista => lista.filter(([k]) => !d.fuera.includes(k) && (!LLANO || d.con_fondos || !DE_CLIENTES.includes(k)));
// el renglón de una provisión o un suplido: de quién es, o que falta decirlo
function deFondo(m, que, tipo) {
  if (!DE_CLIENTES.includes(tipo)) return;
  const p = nodo('p', m.de ? `${m.de}. ` : 'Falta decir de qué cliente es. ', 'opcion');
  p.append(Object.assign(nodo('a', m.de ? 'Verlo en «Emitir»' : 'Apúntalo en «Emitir»'), { href: '/emitir#fondos' }));
  que.append(p);
}

const nombrada = f => [f.nombre, f.numero, fecha(f.fecha)].filter(Boolean).join(', ');
const emitida = f => [f.id, f.nombre, fecha(f.fecha)].filter(Boolean).join(', ');  // una factura del negocio, por su número
// para buscar: sin tildes ni el punto de los miles, que «1320» y «1.320,00» son lo mismo
const llano = s => s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/(\d)\.(?=\d{3}(?!\d))/g, '$1');
const lleva = (texto, busca, t = llano(texto)) => busca.split(/\s+/).every(x => t.includes(x));  // «panadería 1320»: cada cosa, donde esté
// «303 del 3T de 2026», en llano: «IVA del trimestre (303) del 3T de 2026»
const deModelo = que => que.replace(/^\d+/, n => MODELOS[n] ? `${MODELOS[n].replace(/^[A-Z](?=[a-z])/, x => x.toLowerCase())} (${n})` : `el ${n}`);
const trimestre = s => `${Math.ceil(Number(s.slice(5, 7)) / 3)}T ${s.slice(0, 4)}`;

function boton(texto, hacer, clase = 'usar') {
  const b = nodo('button', texto, clase);
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

function enlace(f, extra = '') {
  const a = nodo('a', nombrada(f) + extra);
  a.href = '/#' + f.id;
  return a;
}

// Dónde se está, en la dirección: al volver de una factura se vuelve a la misma pestaña, y desde otra pantalla se llega a la suya
function dondeEstoy() {
  history.replaceState(null, '', '#' + [vista, $('periodo').value, $('busca').value.trim()].map(encodeURIComponent).join('/').replace(/\/+$/, ''));
}

function donde() {
  let partes = [''];
  try { partes = location.hash.slice(1).split('/').map(decodeURIComponent); } catch { /* una dirección mal copiada: como sin nada */ }
  let [v, periodo = '', busca = ''] = partes;
  const m = v.startsWith('mov-') && d.movimientos.find(x => x.id === Number(v.slice(4)));
  vista = m ? m.estado : Object.hasOwn(VISTAS, v) ? v : vista;
  const noCabe = l => l.filter(x => x.estado === vista).indexOf(m) >= MAXIMO;  // con cientos no llegaría a salir: solo los de su trimestre y, si aún son muchos, los que dicen lo mismo
  if (m && noCabe(d.movimientos)) {
    periodo = trimestre(m.fecha);
    if (noCabe(d.movimientos.filter(x => trimestre(x.fecha) === periodo))) busca = m.texto;
  }
  $('periodo').append(nodo('option', periodo));  // las demás las pone `pintar`
  $('periodo').value = periodo;
  $('busca').value = busca;
  pintar();
  if (m) document.querySelector(`[data-id="${m.id}"]`)?.scrollIntoView({ block: 'center' });
}

// Lo que se hace al elegir una opción de una lista. Con ella cerrada, cada flecha (o cada letra) cambia la opción, y eso ya la apuntaba sin haberla elegido: se abre, y se apunta
// la que se elija con Intro o con el ratón. Al cerrarla con Escape, Chrome deja puesta la opción por la que se iba y avisa del cambio igual: lo dice la tecla que se suelta después
function alElegir(s, hecho) {
  s.onchange = () => {
    const fin = e => {
      clearTimeout(espera);
      removeEventListener('keyup', fin, true);
      s.removeEventListener('click', fin);
      if (e?.key === 'Escape') s.value = '?';
      else hecho();
    };
    addEventListener('keyup', fin, true);
    s.addEventListener('click', fin);  // Chrome lo da al elegir, con Intro o con el ratón: no hay que esperar
    const espera = setTimeout(fin, 300);
  };
  s.addEventListener('keydown', e => {
    const abierta = CSS.supports('selector(:open)') && s.matches(':open');
    if (abierta || e.ctrlKey || e.metaKey || e.altKey || !(e.key.length === 1 && e.key !== ' ' || /^(Arrow|Page|Home|End)/.test(e.key))) return;
    e.preventDefault();
    try { s.showPicker(); } catch { /* un navegador que no sabe: se abre con el espacio */ }
  });
}

// Lo hecho, con «Deshacer» al lado: había que saber en qué pestaña quedaba. Deshace esto, y no lo que alguien diga después (`visto`)
function avisarHecho(texto, id, a) {
  const visto = marcaDe(id);
  avisar(texto);
  $('aviso').append(...(a ? [' ', a] : []), ' ', boton('Deshacer', () => hacer('deshacer', { id, visto }, 'Vuelve a estar por mirar.'), ''));
  clearTimeout(avisar.reloj);
  avisar.reloj = setTimeout(() => { $('aviso').textContent = ''; }, 15000);
}

// Si el trimestre de un impuesto que se ha pagado no consta como presentado, a marcarlo
function sinMarcar(x) {
  if (!x || x.presentado || !x.t) return null;
  const a = nodo('a', `Marcar el ${x.t}T de ${x.año} como presentado`);
  a.href = `/trimestre#${x.año}/${x.t}`;
  return a;
}

// Lo que se decide de un movimiento va con cómo estaba en esta pantalla (`visto`): lo que otra persona haya dicho de él entretanto no se pisa, y se enseña
const marcaDe = id => d.movimientos.find(m => m.id === id)?.marca || '';
async function hacer(ruta, cuerpo, hecho) {
  cambiado = null;
  try {
    const r = await pedir('banco/' + ruta, 'id' in cuerpo && ruta !== 'quitar' ? { visto: marcaDe(cuerpo.id), ...cuerpo } : cuerpo);
    if (r.cambiado) {
      d = r;
      if (d.movimientos.some(m => m.id === r.cambiado)) {
        cambiado = { id: r.cambiado, dice: r.error };
        history.replaceState(null, '', `#mov-${r.cambiado}`);
        donde();
        document.querySelector('.choque')?.focus();
        sinPrisa($('renglones'));  // el segundo toque caería en un botón de lo que ahora hay ahí
      } else {
        pintar();
        avisar(r.error);
      }
      return r;
    }
    if (!r.ok) {
      avisar(r.error === 'no suman' ? 'Ya no suma lo mismo: búscala con «Buscar la factura».' : frase(r.error));
      return r;
    }
    const antes = d.movimientos.filter(m => m.estado === 'mirar').length;
    d = r;
    const otros = antes - d.movimientos.filter(m => m.estado === 'mirar').length - 1;
    const dicho = hecho + (['unir', 'no_lleva'].includes(ruta) && otros > 0 ? (otros === 1 ? ' Y otro cargo parecido.' : ` Y otros ${otros} cargos parecidos.`) : '');
    if (['unir', 'cobrar', 'no_lleva', 'recibo', 'abono', 'entrada'].includes(ruta)) avisarHecho(dicho, cuerpo.id, sinMarcar(r.movimientos.find(m => m.id === cuerpo.id)?.impuesto));
    else avisar(dicho);
    abierto = eligiendo = null;
    marcadas = { de: null, son: new Set() };
    pintar();
    return r;
  } catch (e) {
    avisar(e.message);
  }
}

// Lo que ha mandado el cliente por su portal (o ha llegado del móvil) y nadie ha añadido
function pintarRecibidos() {
  const ul = $('recibidos'), van = d.recibidos.map(x => ({ name: x.nombre, recibido: x.fichero }));
  ul.hidden = !van.length;
  ul.replaceChildren(...d.recibidos.map((x, i) => {
    const li = nodo('li', undefined, 'guia'), a = nodo('a', x.nombre), acc = nodo('span', undefined, 'acciones');
    a.href = '/api/portal/fichero/' + encodeURIComponent(x.fichero);
    a.download = x.nombre;
    acc.append(boton('Añadirlo', () => subir([van[i]]), 'si'), boton('No hace falta', () => hacer('recibido', { fichero: x.fichero, visto: true }, 'Quitado de aquí. El fichero sigue en la carpeta.')));
    li.append(`${x.movil ? 'Ha llegado un extracto desde el móvil' : 'El cliente ha mandado un extracto'} el ${fecha(elDia(new Date(x.cuando)))}: `, a, acc);
    return li;
  }), ...(van.length > 1 ? [nodo('li')] : []));
  if (van.length > 1) ul.lastChild.append(boton(`Añadir los ${van.length}`, () => subir(van)));
}

function pintar() {
  $('negocio').textContent = d.negocio || 'Banco';
  pintarRecibidos();
  const hay = d.extractos.length > 0;
  const periodo = $('periodo').value, texto = llano($('busca').value.trim());
  const todas = { sin_pago: d.sin_pago.map(i => d.facturas[i]) };
  for (const v of ['mirar', 'factura', 'no_lleva', 'cobro', 'entrada']) todas[v] = d.movimientos.filter(m => m.estado === v);
  const pasa = x => (!periodo || trimestre(x.fecha) === periodo) && (!texto || lleva(vista === 'sin_pago' ? nombrada(x) + ' ' + euros(x.total) : x.texto + ' ' + euros(-x.importe), texto));
  $('estados').replaceChildren(...(hay ? Object.entries(VISTAS) : []).map(([k, nombre]) => {
    const b = boton(`${nombre} (${todas[k].filter(x => !periodo || trimestre(x.fecha) === periodo).length})`, () => { vista = k; abierto = null; pintar(); }, '');
    b.setAttribute('aria-current', k === vista);
    return b;
  }));
  for (const l of $('barra').querySelectorAll('label')) l.hidden = !hay;
  const fechas = [...new Set([...d.movimientos, ...todas.sin_pago].map(x => trimestre(x.fecha)))].sort((a, b) => (b.slice(3) + b).localeCompare(a.slice(3) + a));
  $('periodo').replaceChildren(...[['', 'Todas'], ...fechas.map(x => [x, x])].map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
  $('periodo').value = fechas.includes(periodo) ? periodo : '';
  const ver = todas[vista].filter(pasa);
  $('ayuda').textContent = !hay ? 'Descarga los movimientos de la web de tu banco (en Excel, CSV, Norma 43 o XML) y añádelos aquí. Se emparejan con tus facturas en este ordenador; no se envían a ningún sitio.'
    : ver.length ? AYUDA[vista][0] : texto || periodo ? 'No hay nada con ese filtro.' : AYUDA[vista][1];
  if (hay && d.por_revisar && ['mirar', 'sin_pago'].includes(vista)) {
    $('ayuda').append(` ${d.por_revisar === 1 ? 'Hay una factura por revisar que todavía no cuenta' : `Hay ${d.por_revisar} facturas por revisar que todavía no cuentan`} aquí.`);
  }
  if (PASO && hay && !todas.mirar.length && !todas.cobro.length) {  // nada espera: de vuelta a los pasos
    const a = nodo('a', 'Volver a Inicio, al paso siguiente');
    a.href = '/resumen';
    $('ayuda').append(' Aquí no queda nada por mirar. ', a);
  }
  $('renglones').replaceChildren(...ver.slice(0, MAXIMO).map(vista === 'sin_pago' ? sinPago : ['cobro', 'entrada'].includes(vista) ? entrada : cargo));
  $('resto').textContent = ver.length > MAXIMO ? `Se ven ${MAXIMO} de ${ver.length}. Elige unas fechas o busca para ver los demás.` : '';
  pintarExtractos();
  dondeEstoy();
}

const laCuenta = c => `cuenta ${d.cuentas[c].replace(/^la /, '')}`;  // «cuenta acabada en 4444», «cuenta de «ahorro.csv»»

// Lo que pone el banco y, si hay más de una cuenta, de cuál es
function concepto(m) {
  const s = nodo('span', m.texto || 'Sin concepto', 'texto');
  if (Object.keys(d.cuentas).length > 1) s.append(nodo('small', laCuenta(m.cuenta).replace('c', 'C')));
  return s;
}

// El otro movimiento de un recibo devuelto o de un traspaso entre dos cuentas
function conElOtro(m, que) {
  const x = m.con && d.movimientos.find(y => y.id === m.con);
  const otra = x && x.cuenta !== m.cuenta;
  if (x) que.append(nodo('p', `${m.importe > 0 ? 'Salió' : otra ? 'Entró' : 'Volvió a entrar'} el ${fecha(x.fecha)}${otra ? `, ${m.importe > 0 ? 'de' : 'en'} la ${laCuenta(x.cuenta)}` : ''}: se anulan entre sí.`, 'opcion'));
}

// Lo que otra persona ha dicho de ese movimiento mientras se miraba: se queda en su renglón hasta la siguiente cosa que se haga
function loCambiado(m) {
  if (cambiado?.id !== m.id) return [];
  const p = nodo('p', cambiado.dice, 'choque');
  p.setAttribute('role', 'alert');
  p.tabIndex = -1;
  return [p];
}
// De lo de antes no se sabe quién fue: con personas en el despacho, pudo ser otra
const quienLoDijo = m => !m.persona ? '' : (m.decidio || '') === yo ? 'Lo has decidido tú' : `Lo ha decidido ${m.decidio ? PERSONAS[m.decidio] || m.decidio : 'una persona'}`;

function cargo(m) {
  const li = nodo('li'), que = nodo('div', undefined, 'que'), nombre = k => (d.tipos.find(([c]) => c === k) || ['', k])[1];
  li.dataset.id = m.id;
  li.append(nodo('time', fecha(m.fecha)), concepto(m), nodo('span', euros(-m.importe) + ' €', 'euros'), que);
  que.append(...loCambiado(m));
  if (m.estado === 'mirar') {
    if ('propuesta' in m) {
      const p = nodo('div', undefined, 'opcion');
      p.append(nodo('span', m.impuesto ? `Es un impuesto: ${deModelo(m.impuesto.que)}. No es un gasto.` : `¿${nombre(m.propuesta).split(':')[0]}?` + (!m.como_otro ? '' : m.quien
        ? ` Lo dijiste de otro igual, pero ${m.quien} tiene facturas aquí: puede que falte la de este.` : ' Lo dijiste de otro igual.')),
        boton('Sí', () => apuntarSinFactura(m, m.propuesta), 'si'));
      que.append(p);
    }
    for (const ids of m.opciones) {
      const p = nodo('div', undefined, 'opcion'), s = nodo('span');
      ids.forEach((i, n) => s.append(n ? ' + ' : '', enlace(d.facturas[i], ids.length > 1 ? ` (${euros(d.facturas[i].falta)} €)` : '')));
      p.append(s, boton(ids.length > 1 ? 'Son estas' : 'Es esta', () => hacer('unir', { id: m.id, facturas: ids }, 'Emparejado.'), 'si'));
      que.append(p);
    }
    const recibos = (m.recibos || []).filter(x => x.nombra || eligiendo === m.id);  // de los que se cobran con una remesa: los que dice el texto o, si se pide, los de ese importe
    const deLaRemesa = x => `(remesa del ${fecha(x.cargo)}${x.devuelto ? '; ya marcado como devuelto' : ''})`;
    const devuelto = x => hacer('recibo', { id: m.id, recibo: x.factura, remesa: x.remesa }, `Apuntado: la ${x.factura} vuelve a estar sin cobrar en «Honorarios».`);
    if (recibos.length > 3) {  // con la misma cuota para todos, el importe no dice de quién es
      const p = nodo('div', undefined, 'opcion'), s = nodo('select');
      s.setAttribute('aria-label', 'Qué recibo ha devuelto el banco');
      s.append(...[['?', 'Es el de…'], ...recibos.map((x, i) => [i, `${[x.nombre, x.factura].filter(Boolean).join(', ')} ${deLaRemesa(x)}`])].map(([v, t]) => Object.assign(nodo('option', t), { value: v })));
      alElegir(s, () => recibos[s.value] && devuelto(recibos[s.value]));
      p.append(nodo('span', '¿Qué recibo ha devuelto el banco? '), s);
      que.append(p);
    } else for (const x of recibos) {
      const p = nodo('div', undefined, 'opcion');
      p.append(nodo('span', `¿El banco ha devuelto el recibo de la ${[x.factura, x.nombre].filter(Boolean).join(', ')} ${deLaRemesa(x)}?`),
        boton('Sí, es ese', () => devuelto(x), 'si'));
      que.append(p);
    }
    if (m.nombra) {
      const p = nodo('p', 'Nombra ', 'opcion'), s = nodo('span');
      m.nombra.forEach((i, n) => s.append(n ? ' y ' : '', enlace(d.facturas[i])));
      s.append({ descartada: ', que has descartado.', aparte: ', que está marcada como pagada de otra forma.', pagada: ', que ya está pagada: o se ha cobrado dos veces, o el otro recibo se devolvió.' }[m.porque]
        || `, de la${m.nombra.length > 1 ? 's' : ''} que quedan por pagar ${euros(m.nombra.reduce((t, i) => t + d.facturas[i].falta, 0))} €.`);
      p.append(s);
      que.append(p);
    } else if (!m.opciones.length && !('propuesta' in m) && !recibos.length) {
      que.append(nodo('p', m.quien ? `Parece de ${m.quien}, pero no hay ninguna factura suya por pagar de ese importe cerca de esa fecha.` : 'No hay ninguna factura de ese importe cerca de esa fecha.', 'opcion'));
    }
    const a = nodo('div', undefined, 'acciones');
    a.append(boton('Buscar la factura', () => { abierto = abierto === m.id ? null : m.id; pintar(); }), sinFactura(m));
    if (m.opciones.length === 1) a.append(boton(m.opciones[0].length > 1 ? 'No son esas' : 'No es esa', () => hacer('rechazar', { id: m.id, facturas: m.opciones[0] }, 'No se vuelve a proponer.')));
    que.append(a);
    if (abierto === m.id) li.append(buscador(m));
    return li;
  }
  if (m.estado === 'factura') {
    for (const [i, n] of Object.entries(m.facturas)) {
      const f = d.facturas[i], p = nodo('div', undefined, 'opcion'), s = nodo('span');
      s.append(enlace(f));
      if (Math.abs(n - f.total) > 0.005) s.append(` (${euros(n)} € de ${euros(f.total)} €)`);
      p.append(s);
      que.append(p);
    }
  }
  if (m.estado === 'no_lleva') {
    const p = nodo('p', nombre(m.gasto) + (m.impuesto ? `. ${frase(deModelo(m.impuesto.que))} ` : ''), 'opcion'), a = sinMarcar(m.impuesto);
    if (a) p.append(a);
    if (m.recibo) p.append(`: ${[m.recibo, d.emitidas[m.recibo]?.nombre].filter(Boolean).join(', ')}. `, Object.assign(nodo('a', 'Verlo en «Honorarios»'), { href: '/honorarios' }));
    que.append(p);
    deFondo(m, que, m.gasto);
    conElOtro(m, que);
  }
  const a = nodo('div', undefined, 'acciones');
  a.append(nodo('span', quienLoDijo(m) || 'Lo ha emparejado el programa'), boton('Deshacer', () => hacer('deshacer', { id: m.id }, 'Vuelve a estar por mirar.')));
  if (m.estado === 'no_lleva' && !m.persona) a.firstChild.textContent = m.fondo || m.con ? 'Lo ha reconocido el programa' : 'Como otro igual que marcaste';
  que.append(a);
  return li;
}

// Dinero que entra: qué es decide si debe estar en los ingresos del trimestre
function entrada(m) {
  const li = nodo('li'), que = nodo('div', undefined, 'que'), a = nodo('div', undefined, 'acciones');
  li.dataset.id = m.id;
  li.append(nodo('time', fecha(m.fecha)), concepto(m), nodo('span', '+' + euros(m.importe) + ' €', 'euros'), que);
  que.append(...loCambiado(m));
  const nombre = k => (d.clases.find(([c]) => c === k) || ['', ''])[1];
  if (m.estado === 'entrada') {
    const p = nodo('p', m.remesa ? `Abono de ${m.parte ? 'parte de ' : ''}la remesa ${m.remesa}. ` : nombre(m.clase), 'opcion');
    if (m.remesa) p.append(Object.assign(nodo('a', 'Verla en «Honorarios»'), { href: '/honorarios' }));
    que.append(p);
    deFondo(m, que, m.clase);
    conElOtro(m, que);
    for (const [i, n] of Object.entries(m.cobra || m.parte && m.reparto || {})) {  // las facturas del negocio que cobra
      const f = d.emitidas[i];
      if (!f) continue;  // de una remesa: la que se anuló después
      const p = nodo('p', undefined, 'opcion'), x = nodo('a', emitida(f));
      x.href = f.honorarios ? '/honorarios' : '/emitir#cobros';
      p.append(x, Math.abs(n - f.total) > 0.005 ? ` (${euros(n)} € de ${euros(f.total)} €)` : '');
      que.append(p);
    }
    a.append(nodo('span', quienLoDijo(m) || 'Lo ha reconocido el programa'), boton('Deshacer', () => hacer('deshacer', { id: m.id }, 'Vuelve a estar por mirar.')));
  } else {
    if (m.abono) {  // de los honorarios de un despacho: en «Honorarios» queda abonada y sus facturas, cobradas
      const p = nodo('div', undefined, 'opcion');
      p.append(nodo('span', `¿Es el abono de la remesa ${m.abono.remesa}, de ${cuantos(m.abono.recibos, 'recibo')}?`),
        boton('Sí', () => hacer('abono', { id: m.id, remesa: m.abono.remesa }, m.abono.ya ? 'Apuntado.' : 'Apuntado: sus facturas quedan cobradas en «Honorarios».'), 'si'));
      que.append(p);
    }
    for (const ids of m.opciones || []) {
      const p = nodo('div', undefined, 'opcion'), s = nodo('span', ids.length > 1 ? '¿Cobra ' : '¿Es el cobro de '), suman = ids.reduce((t, i) => t + d.emitidas[i].falta, 0);
      ids.forEach((i, n) => s.append(n ? ' + ' : '', emitida(d.emitidas[i]) + (ids.length > 1 ? ` (${euros(d.emitidas[i].falta)} €)` : '')));
      const parte = Math.abs(suman - m.importe) > 0.005;
      s.append(parte ? `? Faltan ${euros(suman)} €: sería una parte.` : '?');
      p.append(s, boton(ids.length > 1 ? 'Son estas' : 'Es esta', () => hacer('cobrar', { id: m.id, facturas: ids, con_diferencia: parte }, 'Apuntado: cobrada.'), 'si'));
      que.append(p);
    }
    if (m.propuesta && !m.opciones && !m.abono) {
      const p = nodo('div', undefined, 'opcion');
      p.append(nodo('span', `¿${nombre(m.propuesta)}?` + (m.quien ? ` Parece de ${m.quien}.` : '')),
        boton('Sí', () => hacer('entrada', { id: m.id, clase: m.propuesta }, 'Apuntado.'), 'si'));
      que.append(p);
    }
    const s = nodo('select');
    s.setAttribute('aria-label', 'Di qué es esta entrada');
    s.append(...[['?', 'Es…'], ...ofrecidos(d.clases)].map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
    alElegir(s, () => hacer('entrada', { id: m.id, clase: s.value }, 'Apuntado.'));
    if (Object.values(d.emitidas).some(f => f.falta > 0)) a.append(boton('Buscar la factura que cobra', () => { abierto = abierto === m.id ? null : m.id; pintar(); }));
    a.append(s);
    if ((m.opciones || []).length === 1) a.append(boton(m.opciones[0].length > 1 ? 'No son esas' : 'No es esa', () => hacer('rechazar', { id: m.id, facturas: m.opciones[0] }, 'No se vuelve a proponer.')));
  }
  que.append(a);
  if (m.estado === 'cobro' && abierto === m.id) li.append(buscador(m));
  return li;
}

// De qué es decide si entra en los gastos del trimestre
const HECHO = {
  nomina: 'Apuntado. El bruto hay que escribirlo en el trimestre.', prestamo: 'Apuntado. Los intereses hay que escribirlos en el trimestre.',
  seguros: 'Apuntado. Lo que paga la empresa hay que escribirlo en el trimestre; lo del trabajador, en su nómina.',
  compra: 'Apuntado: no cuenta como gasto. Si consigues la factura, deshazlo y únelo a ella.', impuestos: 'Apuntado: es un impuesto, y no cuenta como gasto.',
  recibo_cliente: 'Apuntado. Ningún recibo de tus remesas es de ese importe y de antes de ese día: en «Honorarios» no ha cambiado nada.',
};
for (const k of DE_CLIENTES) HECHO[k] = 'Apuntado: no cuenta como gasto. Di en «Emitir» de qué cliente es, para cobrárselo.';
const apuntarSinFactura = (m, gasto) => hacer('no_lleva', { id: m.id, gasto }, /^G/.test(gasto) ? 'Apuntado: entra en los gastos del trimestre.' : HECHO[gasto] || 'Apuntado: no cuenta como gasto.');

function sinFactura(m) {
  const s = nodo('select'), grupos = {};
  s.setAttribute('aria-label', 'No lleva factura: di qué es');
  s.append(Object.assign(nodo('option', 'No lleva factura, es…'), { value: '?' }));
  for (const [v, t, g] of ofrecidos(d.tipos)) {
    if (!grupos[g]) s.append(grupos[g] = Object.assign(nodo('optgroup'), { label: conSuNombre(g) }));
    grupos[g].append(Object.assign(nodo('option', t), { value: v }));
  }
  alElegir(s, () => {
    if (s.value !== 'recibo_cliente' || !m.recibos) return apuntarSinFactura(m, s.value);
    eligiendo = m.id;  // hay que decir cuál
    pintar();
    document.querySelector(`[data-id="${m.id}"] .opcion :is(select, .si)`)?.focus();
  });
  return s;
}

// Elegir a mano una o varias facturas (las recibidas que paga un cargo o las del negocio que cobra una entrada); si no suman lo mismo hay
// que decirlo a propósito
let marcadas = { de: null, son: new Set() };  // las facturas marcadas en el buscador de un movimiento: al pintarlo otra vez siguen marcadas
function buscador(m) {
  if (marcadas.de !== m.id) marcadas = { de: m.id, son: new Set() };
  const caja = nodo('div', undefined, 'buscar'), q = nodo('input'), ul = nodo('ul'), suma = nodo('p'), elegidas = marcadas.son, cobra = m.importe > 0;
  const debe = Math.abs(m.importe), dia = Date.parse(m.fecha), son = cobra ? d.emitidas : d.facturas, dicha = cobra ? emitida : nombrada, mov = cobra ? 'la entrada' : 'el cargo';
  q.type = 'search';
  q.placeholder = cobra ? 'Cliente, número o importe' : 'Proveedor, número o importe';
  q.setAttribute('aria-label', 'Buscar factura');
  const libres = Object.values(son).filter(f => cobra ? f.falta > 0 : f.falta && !f.aparte);
  const lejos = f => Math.abs(f.falta - debe) / Math.max(1, Math.abs(debe)) + Math.abs(Date.parse(f.fecha) - dia) / 86400000 / 60;
  libres.sort((a, b) => lejos(a) - lejos(b));
  for (const i of elegidas) if (!libres.some(f => f.id === i)) elegidas.delete(i);  // entretanto se ha pagado con otro
  const si = boton('', () => {
    const bien = Math.abs(total() - debe) < 0.005;
    hacer(cobra ? 'cobrar' : 'unir', { id: m.id, facturas: [...elegidas], con_diferencia: !bien }, cobra ? 'Apuntado: cobrada.' : 'Emparejado.');
  }, 'si');
  const enteras = boton('', () => hacer('unir', { id: m.id, facturas: [...elegidas], con_diferencia: true, enteras: true }, 'Emparejado.'));
  const total = () => [...elegidas].reduce((s, i) => s + son[i].falta, 0);
  // Si no llega para todas, se reparte de la más antigua a la más nueva, como al guardarlo (`Banco.unir` y `cobrar`): lo que quedará de cada una
  const quedan = () => {
    const suyas = [...elegidas].map(i => son[i]).sort((a, b) => a.fecha.localeCompare(b.fecha) || a.id.localeCompare(b.id));
    let hay = suyas.reduce((s, f) => s - Math.min(0, f.falta), debe);
    return suyas.filter(f => f.falta > 0).map(f => { const n = Math.min(f.falta, hay); hay -= n; return `${euros(f.falta - n)} € de la ${(cobra ? f.id : f.numero) || nombrada(f)}`; }).filter(t => !t.startsWith('0,00'));
  };
  const contar = () => {
    const bien = Math.abs(total() - debe) < 0.005, falta = total() - debe >= 0.005;
    si.hidden = !elegidas.size;
    si.textContent = bien ? 'Emparejar' : falta ? 'Emparejar y dejar pendiente lo que falta' : 'Emparejar aunque no sume lo mismo';
    enteras.hidden = cobra || !falta;
    enteras.textContent = `${elegidas.size === 1 ? 'Darla por pagada entera' : 'Darlas por pagadas enteras'} (un descuento, unos céntimos)`;
    suma.textContent = !elegidas.size ? `${frase(mov).slice(0, -1)} es de ${euros(debe)} €.` : bien ? `Suman ${euros(total())} €, igual que ${mov}.`
      : `Suman ${euros(total())} € y ${mov} es de ${euros(debe)} €.` + (falta ? ` Quedarán por ${cobra ? 'cobrar' : 'pagar'} ${quedan().join(' y ')}.` : '');
  };
  const listar = () => {
    const t = llano(q.value.trim());
    ul.replaceChildren(...libres.filter(f => elegidas.has(f.id) || !t || lleva(dicha(f) + ' ' + euros(f.total), t)).slice(0, 40).map(f => {
      const li = nodo('li'), l = nodo('label'), c = nodo('input');
      c.type = 'checkbox';
      c.checked = elegidas.has(f.id);
      c.onchange = () => { if (c.checked) elegidas.add(f.id); else elegidas.delete(f.id); contar(); };
      l.append(c, nodo('small', fecha(f.fecha)), nodo('span', [f.nombre, cobra ? f.id : f.numero].filter(Boolean).join(', ')), nodo('b', euros(f.falta) + ' €'));
      li.append(l);
      return li;
    }));
    if (!ul.children.length) ul.append(nodo('li', 'No hay ninguna factura pendiente con eso.'));
  };
  q.oninput = listar;
  listar();
  contar();
  caja.append(q, ul, suma, si, ' ', enteras);
  setTimeout(() => q.focus());
  return caja;
}

function sinPago(f) {
  const li = nodo('li'), que = nodo('div', undefined, 'que'), a = nodo('div', undefined, 'acciones'), t = nodo('span', undefined, 'texto');
  t.append(enlace(f));
  if (Math.abs(f.falta - f.total) > 0.005) que.append(nodo('p', `Pagada en parte: la factura es de ${euros(f.total)} €.`, 'opcion'));
  a.append(boton('Pagada de otra forma', () => hacer('aparte', { que: f.id, si: true }, 'Apuntado: no se espera en el banco.')),
    boton('Este proveedor nunca sale en el banco', () => hacer('aparte', { que: 'proveedor:' + (f.nif || f.nombre), si: true }, 'Apuntado para todas sus facturas.')));
  que.append(a);
  li.append(nodo('time', fecha(f.fecha)), t, nodo('span', euros(f.falta) + ' €', 'euros'), que);
  return li;
}

function pintarExtractos() {
  const s = $('extractos');
  s.replaceChildren();
  const aparte = [...d.proveedores_aparte.map(p => [p.que, p.nombre]), ...Object.values(d.facturas).filter(f => f.aparte).map(f => [f.id, nombrada(f)])];
  if (vista === 'sin_pago' && aparte.length) {
    const ul = nodo('ul');
    ul.append(...aparte.map(([que, nombre]) => {
      const li = nodo('li', nombre);
      li.append(boton('Volver a esperar su pago', () => hacer('aparte', { que, si: false }, 'Vuelve a contar.')));
      return li;
    }));
    s.append(nodo('h2', 'Se pagan de otra forma'), ul);
  }
  if (!d.extractos.length) return;
  if (d.huecos.length) {
    const p = nodo('p');
    p.append(nodo('mark', `Al extracto le faltan movimientos: ${d.huecos.slice(0, 3).join('; ')}${d.huecos.length > 3 ? `; y ${d.huecos.length - 3} más` : ''}. Descarga esos días del banco y añádelos: lo que ya está no se repite.`));
    s.append(p);
  }
  const ul = nodo('ul');
  ul.append(...d.extractos.map(e => {
    const cuenta = !e.cuenta ? '' : /^\d+$/.test(e.cuenta) ? `, cuenta acabada en ${e.cuenta.slice(-4)}` : `, ${e.cuenta}`;
    const li = nodo('li', `${e.fichero}, del ${fecha(e.desde)} al ${fecha(e.hasta)}${cuenta}, ${e.movimientos} ${e.movimientos === 1 ? 'movimiento' : 'movimientos'}`
      + (e.saldo === null ? '' : `. Acaba con ${euros(e.saldo)} €`));
    if (e.mal) li.append(nodo('mark', e.mal === 'signo' ? 'Se leyó mal: según sus saldos, hay pagos que entraron como cobros, o al revés. Quítalo y vuelve a añadirlo.'
      : 'Sus importes no casan con sus saldos: o le faltan movimientos (si lo filtraste o le quitaste filas), o se leyó mal. Compáralo con el banco.'));
    const b = boton('Quitar', () => {
      if (b.dataset.seguro) return hacer('quitar', { id: e.id }, 'Extracto quitado.');
      b.dataset.seguro = '1';
      b.textContent = 'Quitar también lo que decidiste sobre estos movimientos';
    });
    li.append(b);
    return li;
  }));
  s.append(nodo('h2', 'Extractos añadidos'), ul);
}

// El extracto no dice de qué cuenta es (o no lo decía lo que ya estaba): no se ha añadido nada, y lo dice quien lo sabe. `resto`: los que esperan
function preguntarCuenta(a, texto, cuentas = [], resto = []) {
  $('duda-cuenta')?.remove();
  const p = nodo('p', texto + ' ', 'guia');
  p.id = 'duda-cuenta';
  p.setAttribute('role', 'alert');
  p.append(...(cuentas.length > 1 ? cuentas.map(([c, dicha]) => [`Es ${dicha}`, c]) : [['Es la misma cuenta', 'si']]).flatMap(([t, c]) => [boton(t, () => subir([a, ...resto], c)), ' ']),
    boton('Es otra cuenta', () => subir([a, ...resto], 'no')), ' ', boton('No añadirlo', () => resto.length ? subir(resto) : p.remove()));
  $('barra').after(p);
  p.querySelector('button').focus();
}

$('elegir').onclick = () => $('archivo').click();
$('archivo').onchange = () => {
  const ficheros = [...$('archivo').files];
  $('archivo').value = '';
  if (ficheros.length) subir(ficheros);
};
alSoltar(ficheros => subir(ficheros), () => !$('elegir').disabled);

// Uno o varios (los doce meses de un año; los que se eligen o los `recibidos`). El que no se sabe de qué cuenta es espera a los demás: el mes que falta en medio a veces lo dice. Lo que
// contesta la persona (`misma`) vale para el primero
async function subir(ficheros, misma) {
  $('duda-cuenta')?.remove();
  $('elegir').disabled = true;
  const h = { nuevos: 0, repetidos: 0, saltadas: 0, sin_hacer: 0 }, otras = {}, mal = [], notas = [], estaban = new Set(d.movimientos.map(m => m.id));
  let dudan = ficheros.map(a => ({ a })), antes, hechos = 0;
  try {
    do {
      antes = dudan;
      dudan = [];
      for (const { a } of antes) {
        const r = await (a.recibido ? pedir('banco/recibido', { fichero: a.recibido, misma })
          : pedir('banco/extracto' + (misma === undefined ? '' : '?misma=' + encodeURIComponent(misma)), a));
        misma = undefined;
        if (r.duda) dudan.push({ a, r });
        else if (!r.ok) mal.push(ficheros.length > 1 ? `«${a.name}»: ${r.error}` : r.error);
        else {
          d = r;
          hechos++;
          for (const k of Object.keys(h)) h[k] += r.hecho[k] || 0;
          for (const [m, n] of Object.entries(r.hecho.otras || {})) otras[m] = (otras[m] || 0) + n;
          notas.push(...r.hecho.notas || []);
        }
      }
    } while (dudan.length && dudan.length < antes.length);
  } catch (e) {
    mal.push(e.message);
    dudan = [];
  }
  $('elegir').disabled = false;
  if (hechos) {
    vista = 'mirar';
    pintar();
  }
  const una = n => n === 1, solos = d.movimientos.filter(m => !estaban.has(m.id) && !['mirar', 'cobro'].includes(m.estado)).length;
  avisar([...mal, ...(!hechos ? [] : [
    h.nuevos ? `${h.nuevos} ${una(h.nuevos) ? 'movimiento nuevo' : 'movimientos nuevos'}` + (!solos ? '.' : una(h.nuevos) ? ', que ya se sabe qué es.'
      : solos === h.nuevos ? ', que ya se sabe qué son.' : `: de ${solos} ya se sabe qué ${una(solos) ? 'es' : 'son'} y ${una(h.nuevos - solos) ? 'queda 1' : `quedan ${h.nuevos - solos}`} por mirar.`) : 'No había ningún movimiento nuevo.',
    h.repetidos ? `${h.repetidos} ya ${una(h.repetidos) ? 'estaba' : 'estaban'}.` : '',
    h.saltadas ? `${h.saltadas} ${una(h.saltadas) ? 'fila no se ha entendido y no cuenta' : 'filas no se han entendido y no cuentan'}: compáralo con el banco.` : '',
    h.sin_hacer ? `${h.sin_hacer} ${una(h.sin_hacer) ? 'está pendiente o se deshizo' : 'están pendientes o se deshicieron'}: no cuentan.` : '',
    ...Object.entries(otras).map(([m, n]) => `${n} en ${m} no se ${una(n) ? 'ha' : 'han'} añadido: aquí las cuentas van en euros.`), ...notas])].filter(Boolean).join(' '));
  if (dudan.length) preguntarCuenta(dudan[0].a, dudan[0].r.error, dudan[0].r.cuentas, dudan.slice(1).map(x => x.a));
}
$('periodo').onchange = () => { abierto = null; pintar(); };
$('busca').oninput = () => { abierto = null; pintar(); };

perfil().then(p => {
  PASO = p?.nivel === 'paso';
  LLANO = LLANOS.includes(p?.nivel);
  MODELOS = p?.modelos_llanos || {};
  yo = p?.persona || '';
  PERSONAS = p?.personas || {};
  if (LLANO) {  // lo que espera, delante, y dicho como pagos y entradas
    const llanas = { mirar: 'Pagos por mirar', cobro: 'Entradas por mirar', factura: 'Pagos con su factura', no_lleva: 'Pagos sin factura', sin_pago: 'Facturas sin pagar', entrada: 'Entradas ya vistas' };
    for (const k of Object.keys(VISTAS)) delete VISTAS[k];
    Object.assign(VISTAS, llanas);
    Object.assign(AYUDA, {
      mirar: ['Pagos del banco que no se sabe de qué factura son. Lo que decidas aquí sirve para los pagos parecidos.', 'Todos los pagos están explicados.'],
      factura: ['Pagos que ya tienen su factura. Si alguno no es, deshazlo.', 'Todavía no hay ningún pago con su factura.'],
      no_lleva: [AYUDA.no_lleva[0], 'Aún no has marcado ningún pago como que no lleva factura.'],
      sin_pago: ['Facturas de esas fechas que no aparecen pagadas en el banco. Pueden estar sin pagar, o pagadas en efectivo o desde otra cuenta.', AYUDA.sin_pago[1]],
      entrada: ['Entradas de dinero ya explicadas. Lo que te ingresa el datáfono, las devoluciones de Hacienda y lo que pasas tú de otra cuenta se reconocen solos.', AYUDA.entrada[1]],
    });
  }
  return pedir('banco');
}).then(r => {
  d = r;
  donde();
  addEventListener('hashchange', donde);
}).catch(e => avisar(e.message));
