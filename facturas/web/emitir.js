'use strict';
let d = null, rectifica = null, ajena = null, editando = null;  // editando: {clase: 'presupuesto', numero} o {clase: 'recurrente', id}
let soloDeben = location.hash === '#cobros';  // en «Emitidas», solo las que quedan por cobrar
let verTodas = false;  // y si no, las últimas: con cientos, lo de debajo quedaba a muchas pantallas
const ULTIMAS = 20;
const ancho = () => $('emitidas').querySelectorAll('thead th').length;  // para las filas que se abren debajo de una factura
// al 0 %, la factura y el registro tienen que decir por qué: con las palabras de «Trimestre» (`apuntes.SIN_IVA`) y, fuera de los niveles llanos, su artículo
const NORMA = { E1: 'art. 20', N2: 'no sujeto por localización', E5: 'art. 25', E2: 'art. 21' };  // los demás ya lo llevan
const tipos = () => [['10', '10'], ['21', '21'], ['4', '4'], ...['E1', 'N2', 'E5', 'E2', 'S2', 'N1', 'E3', 'E4', 'E6'].map(c => [`0:${c}`,
  `0 · ${d.sin_iva[c] || d.sin_iva['']}${NORMA[c] && !LLANOS.includes(document.documentElement.dataset.nivel) ? ` (${NORMA[c]})` : ''}`])];

// En la ventanilla única, los tipos de IVA son los del país del comprador; al rectificar, los de la factura
function tiposDeLinea() {
  const f = $('nueva'), pais = rectifica ? (rectifica.oss || {}).pais : f.oss && f.oss.value ? f.oss_pais.value : '';
  if (!pais || !d || !d.oss[pais]) return tipos();
  return d.oss[pais].tipos.map(t => [String(t), `${String(t).replace('.', ',')} (${pais})`]);
}

function ponerTipos() {
  const opciones = tiposDeLinea();
  for (const s of $('lineas').querySelectorAll('select[data-k="tipo"]')) {
    const antes = s.value;
    s.replaceChildren(...opciones.map(([v, texto]) => { const o = nodo('option', texto); o.value = v; return o; }));
    s.value = [antes, ivaDeSiempre(), opciones[0][0]].find(x => opciones.some(([v]) => v === x));
  }
}

// El IVA de una línea nueva: el que lleva siempre el cliente elegido o, si es nuevo o es un tique, el de siempre del negocio. El que se elige a mano se queda
const suCliente = () => $('nueva').tipo.value === 'F1' && puestos.nueva.nif ? d.clientes.find(c => c.nif === puestos.nueva.nif) : undefined;
const ivaDeSiempre = () => (suCliente() || {}).iva || d.tipo_de_siempre || '21';
function ponerIva() {
  for (const s of $('lineas').querySelectorAll('select[data-k="tipo"]:not([data-mano])')) if ([...s.options].some(o => o.value === ivaDeSiempre())) s.value = ivaDeSiempre();
}

function linea(l = {}) {
  const tr = nodo('tr');
  const campo = (k, tipo, valor) => {
    const td = nodo('td');
    let i;
    if (k === 'tipo') {
      i = nodo('select');
      i.append(...tiposDeLinea().map(([v, texto]) => { const o = nodo('option', texto); o.value = v; return o; }));
    } else {
      i = nodo('input');
      if (tipo) i.inputMode = tipo;
    }
    i.dataset.k = k;
    i.value = valor ?? '';
    if (k === 'tipo' && l.tipo !== undefined && !l.puesto) i.dataset.mano = '1';
    td.append(i);
    return td;
  };
  const b = nodo('button', '×');
  b.type = 'button';
  b.setAttribute('aria-label', 'Quitar línea');
  b.onclick = () => { tr.remove(); preguntar(); };
  const q = nodo('td');
  q.append(b);
  const tipo = l.tipo === undefined ? ivaDeSiempre() : String(l.tipo) === '0' ? `0:${l.causa || 'E1'}` : String(l.tipo);
  const concepto = campo('concepto', '', l.concepto);
  // el artículo del almacén: se elige por su nombre o su código y pone el precio, el IVA y el código (la venta sale de sus existencias)
  const cod = nodo('input');
  cod.type = 'hidden';
  cod.dataset.k = 'codigo';
  cod.value = l.codigo || '';
  concepto.append(cod);
  const ci = concepto.querySelector('[data-k="concepto"]');
  ci.setAttribute('list', 'articulos-lista');
  ci.addEventListener('change', () => {
    const v = ci.value.trim().toUpperCase(), a = (d && d.articulos || []).find(x => x.nombre.toUpperCase() === v || x.codigo === v);
    cod.value = a ? a.codigo : '';
    if (!a) return;
    ci.value = a.nombre;
    const mas = !$('cliente').hidden && $('nueva').recargo.checked ? RECARGOS[a.tipo] || 0 : 0;
    tr.querySelector('[data-k="precio"]').value = exacto($('nueva').con_iva.checked ? centimos(a.precio * (1 + (a.tipo + mas) / 100)) : a.precio);
    const s = tr.querySelector('[data-k="tipo"]'), t = a.causa ? `0:${a.causa}` : String(a.tipo);
    if ([...s.options].some(o => o.value === t)) {
      s.value = t;
      s.dataset.mano = '1';
    }
    sumar();
    guardarBorrador();
  });
  tr.append(concepto, campo('cantidad', 'decimal', l.cantidad ?? '1'), campo('precio', 'decimal', l.precio), campo('tipo', '', tipo),
    nodo('td', '', 'num'), q);
  return tr;
}

// `todo`: también si el IVA de la línea es el que ha salido puesto (`ponerIva`), para que al volver al borrador siga cambiando con el cliente
const leerLineas = todo => [...$('lineas').children].map(tr => ({ ...Object.fromEntries([...tr.querySelectorAll('[data-k]')].map(i => [i.dataset.k, i.value.trim()])),
  ...(todo && !tr.querySelector('[data-k="tipo"]').dataset.mano ? { puesto: true } : {}) }))
  .filter(l => l.concepto || l.precio).map(l => { const [tipo, causa] = l.tipo.split(':'); return causa ? { ...l, tipo, causa } : l; });

const RECARGOS = { 21: 5.2, 10: 1.4, 4: 0.5 };
// La suma que se ve antes de emitir, hecha como la hace el programa al emitir (`Emision._cuentas`): cada línea, cantidad por precio
// (con todos sus decimales) redondeado al céntimo; la base de cada tipo, la suma de sus líneas; y su cuota, sobre esa base. Con el IVA dentro
// de los precios, la base es lo escrito entre 1 más su IVA, y la cuota lo que falta; al rectificar lo que queda de un tipo, la que quedaba.
function sumar() {
  const conRecargo = rectifica ? Boolean(rectifica.cliente && rectifica.cliente.recargo) : !$('cliente').hidden && $('nueva').recargo.checked;
  const bases = new Map(), conIva = $('nueva').con_iva.checked, de = rectifica || ajena;
  for (const tr of $('lineas').children) {
    const l = Object.fromEntries([...tr.querySelectorAll('[data-k]')].map(i => [i.dataset.k, i.value]));
    const n = centimos((cantidad(l.cantidad || '1', 8) || 0) * (cantidad(l.precio, 8) || 0)), tipo = parseFloat(l.tipo);
    tr.querySelector('.num').textContent = l.precio ? euros(n) : '';
    bases.set(tipo, centimos((bases.get(tipo) || 0) + n));
  }
  let base = 0, cuota = 0, recargo = 0;
  for (const [tipo, suma] of bases) {
    const mas = conRecargo ? RECARGOS[tipo] || 0 : 0, b = conIva ? centimos(suma / (1 + (tipo + mas) / 100)) : suma, r = centimos(b * mas / 100);
    const queda = de && b && de.queda.find(x => x.tipo === tipo && centimos(x.base + b) === 0);
    base += b;
    cuota += queda ? -queda.cuota : conIva ? centimos(suma - b - r) : centimos(b * tipo / 100);
    recargo += queda ? -(queda.cuota_recargo || 0) : r;
  }
  // la retención: en una rectificativa, la de la factura que rectifica (no se elige)
  const pct = rectifica ? rectifica.retencion : !$('cliente').hidden ? cantidad($('nueva').retencion.value || '0') || 0 : 0, retenido = centimos(base * pct / 100);
  const total = centimos(base + cuota + recargo), { suplidos, provision, pagar } = conFondos(centimos(total - retenido));
  const cambia = [retenido && `con la retención de ${euros(retenido)} €`, suplidos && `más ${euros(suplidos)} € de suplidos`, provision && `menos ${euros(provision)} € de su provisión`].filter(Boolean);
  $('total').replaceChildren(`${euros(total)} € `, nodo('span', `total con IVA (${euros(cuota)} € de IVA${recargo ? ` y ${euros(recargo)} € de recargo` : ''})` +
    (cambia.length ? `; ${cambia.join(', ')}, a pagar ${euros(pagar)} €` : '')));
  decirBoton(total);
}

// El botón dice a quién y cuánto. Si hay algo raro, el programa lo pregunta (`Emision.raro`) y hace falta otra pulsación; si se cambia algo, se vuelve a mirar
let preguntado = false;
function decirBoton(total) {
  const f = $('nueva'), quien = rectifica ? rectifica.cliente && rectifica.cliente.nombre : f.tipo.value === 'F1' ? f.nombre.value.trim() : '';
  pintarOjo();
  $('limites').hidden = Boolean(editando && !editando.facturar);  // un presupuesto ni se expide ni se manda a nadie
  if (editando) return;
  const por = [...$('lineas').querySelectorAll('[data-k="precio"]')].some(i => i.value.trim()) ? ` por ${euros(total)} €` : '';
  $('emitirla').textContent = (preguntado ? 'Emitir así' : rectifica || ajena ? 'Emitir la rectificativa' : 'Emitir') + (quien ? ` a ${quien.length > 28 ? `${quien.slice(0, 27).trim()}…` : quien}` : '') + por;
}
function preguntar(motivos) {
  preguntado = Boolean(motivos);
  $('raro').hidden = !motivos;
  if (motivos) $('raro').textContent = conSuNombre(`${motivos.join(' ')} Si está bien, pulsa otra vez.`);
  sumar();
}

// Lo que cambia lo que se paga y no el total de la factura: los suplidos marcados, enteros, y las provisiones, hasta donde llega lo que hay
// que pagar (como `fondos.para_factura`)
function conFondos(debe) {
  const van = rectifica || $('con_fondos').hidden ? [] : marcados(), suma = clase => centimos(van.filter(x => x.clase === clase).reduce((s, x) => s + x.queda, 0));
  const suplidos = suma('suplido'), provision = Math.max(0, Math.min(suma('provision'), centimos(debe + suplidos)));
  return { suplidos, provision, pagar: centimos(debe + suplidos - provision) };
}
const marcados = () => [...$('con_fondos').querySelectorAll('input:checked')].map(i => d.fondos.filas.find(x => x.id === i.value)).filter(Boolean);

const nifLimpio = v => String(v || '').toUpperCase().replace(/[^A-Z0-9]/g, '').replace(/^ES(?=.{9}$)/, '');
const pendienteDe = nif => nif ? d.fondos.filas.filter(x => x.queda > 0 && x.nif === nif).reverse() : [];  // de lo más viejo a lo más nuevo
const dichoFondo = x => `${x.clase === 'suplido' ? `Suplido del ${fecha(x.fecha)}: ${x.dicho}` : x.dicho}, ${x.queda === x.importe ? '' : 'quedan '}${euros(x.queda)} €`;

// Los suplidos y las provisiones que tiene pendientes el cliente de la factura: se marcan los que van en ella. Lo marcado se queda mientras se
// escribe lo demás
function pintarPendiente() {
  const f = $('nueva'), caja = $('con_fondos'), puestos = new Set([...caja.querySelectorAll('input:checked')].map(i => i.value));
  const suyo = rectifica || ajena || editando || f.tipo.value !== 'F1' || f.oss.value ? [] : pendienteDe(nifLimpio(f.nif.value));
  caja.hidden = !suyo.length;
  const son = suyo.map(x => x.id + dichoFondo(x)).join();
  if (son === caja.dataset.son) return;
  caja.dataset.son = son;
  const todo = nodo('button', 'Marcar todo', 'usar');
  todo.type = 'button';
  todo.onclick = () => { for (const i of caja.querySelectorAll('input')) i.checked = true; preguntar(); };
  caja.replaceChildren(nodo('legend', 'Este cliente tiene pendiente (marca lo que va en esta factura)'), ...suyo.map(x => {
    const l = nodo('label', undefined, 'marca'), i = nodo('input');
    i.type = 'checkbox';
    i.value = x.id;
    i.checked = puestos.has(x.id);
    l.append(i, dichoFondo(x));
    return l;
  }), ...(suyo.length > 1 ? [todo] : []));
}

// Quien ya tiene una factura se elige por su nombre (o se escribe su NIF) y lo demás sale puesto, con el IVA que lleva siempre. Se cambia lo que puso el
// cliente elegido antes; lo escrito a mano, no. Si en su lugar se escribe uno nuevo, lo que puso el de antes se quita: salía en la factura del nuevo
const nombreEnLista = c => d.clientes.filter(x => x.nombre.toLowerCase() === c.nombre.toLowerCase()).length > 1 ? `${c.nombre} (${c.nif})` : c.nombre;
const puestos = { nueva: {}, fondo: {} };  // lo que puso el último elegido, en cada formulario
function ponerCliente(f, campo) {
  const v = f[campo].value.trim(), c = v && d.clientes.find(x => campo === 'nif' ? x.nif === nifLimpio(v) : nombreEnLista(x).toLowerCase() === v.toLowerCase());
  const puesto = puestos[f.id];
  if (!c) {
    const letras = s => sinTildes(s).replace(/[^\p{L}\p{N}]/gu, ''), [ahora, era] = [letras(v), letras(puesto.nombre || '')];
    if (campo === 'nif' || !puesto.nif || ahora.includes(era) || era.includes(ahora)) return;  // el mismo, con el NIF corregido o el nombre mejor escrito
    for (const k of ['nif', 'direccion', 'pais', 'retencion']) if (f[k] && f[k].value.trim() === puesto[k]) f[k].value = k === 'pais' ? 'ES' : '';
    for (const k of ['recargo', 'particular']) if (f[k] && puesto[k]) f[k].checked = false;
    puestos[f.id] = {};
    if (f.particular) deOtroPais();
    return ponerIva();
  }
  const suyos = { nombre: c.nombre, nif: c.nif, direccion: c.direccion, pais: c.pais, retencion: String(c.retencion).replace('.', ',') };
  if (campo === 'nombre') f.nombre.value = c.nombre;  // en la lista, dos que se llaman igual llevan su NIF
  for (const [k, n] of Object.entries(suyos)) {
    if (!f[k] || k === campo) continue;
    const hay = f[k].value.trim();
    if (!hay || hay === puesto[k] || k === 'pais' && hay === 'ES') f[k].value = n;
  }
  if (f.recargo && f.recargo.checked === Boolean(puesto.recargo)) f.recargo.checked = c.recargo && !d.en_recargo;
  if (f.particular) f.particular.checked = Boolean(c.particular);
  puestos[f.id] = { ...suyos, recargo: f.recargo && f.recargo.checked, particular: Boolean(c.particular) };
  if (f.recargo && (c.retencion || f.recargo.checked)) $('emitir').classList.add('todo');  // en paso a paso, lo que se ha puesto tiene que verse
  if (f.particular) {
    deOtroPais();
    ponerIva();
  }
}

// Un particular de otro país de la UE va con su documento; una empresa, con su número de IVA (por la ventanilla única, siempre es un particular)
const suPais = () => $('nueva').pais.value.trim().toUpperCase().replace(/^GR$/, 'EL');  // Grecia: GR como país del cliente; en la tabla de la ventanilla única, EL
function deOtroPais() {
  const f = $('nueva');
  f.particular.closest('label').hidden = !d.oss[suPais()] || Boolean(f.oss.value);
}

// Lo que conviene mirar mientras se escribe: no impide nada, pero después ya no se puede cambiar
function pintarOjo() {
  const f = $('nueva'), nif = nifLimpio(f.nif.value), sale = [], completa = !rectifica && !ajena && (editando || {}).clase !== 'presupuesto' && f.tipo.value === 'F1' && !f.oss.value;
  const deAqui = ['', 'ES'].includes(suPais()), direccion = f.direccion.value.trim();
  if (completa && deAqui && direccion && !/\b(0[1-9]|[1-4]\d|5[0-2])\d{3}\b[\s,-]*[^\s,-]/.test(direccion)) {  // como `facturae.en_espana`
    sale.push(['Al domicilio le falta el código postal o la población («Calle Mayor 1, 28001 Madrid»): sin ellos, esta factura no se puede sacar en Facturae ni en UBL.']);
  }
  if (completa && d.profesional && deAqui && /^[A-HJNP-SUVW]\d{7}/.test(nif) && !cantidad(f.retencion.value)) {
    const b = nodo('button', 'Poner el 15 %', 'usar');
    b.type = 'button';
    b.onclick = () => {
      f.retencion.value = '15';
      $('emitir').classList.add('todo');
      preguntar();
      guardarBorrador();
    };
    sale.push(['Facturas como profesional a una empresa, y lo normal es que te retenga IRPF: el 15 %, o el 7 % el año en que empiezas y los dos siguientes. ', b]);
  }
  if (completa && !f.particular.checked && d.oss[suPais()] && leerLineas().some(l => ['E5', 'N2'].includes(l.causa)) && !d.facturas.some(aLaUe)) {  // con una hecha, ya se sabe
    sale.push(['Para facturar sin IVA a una empresa de otro país de la UE, las dos tenéis que tener número de IVA de la Unión: el tuyo te lo da Hacienda al entrar en el registro de operadores intracomunitarios (ROI). ',
      Object.assign(nodo('a', 'Cómo se pide'), { href: '/ayuda#roi' })]);
  }
  if (completa && !deAqui && !d.oss[suPais()] && leerLineas().some(l => l.tipo !== '0')) {  // un cliente nuevo empieza con el IVA de aquí
    sale.push(['Lleva IVA de aquí, y el cliente es de fuera de la UE. Un servicio a una empresa de otro país y la mercancía que sale de la UE suelen ir sin él: si es así, dilo en la línea, en «IVA %».']);
  }
  $('ojo').hidden = !sale.length;
  if ($('ojo').dataset.son === String(sale.map(x => x[0]))) return;
  $('ojo').dataset.son = String(sale.map(x => x[0]));
  $('ojo').replaceChildren(...sale.map(x => { const li = nodo('li', x[0]); li.append(...x.slice(1)); return li; }));
}

const aLaUe = f => !f.anulada && f.destinatario && !f.destinatario.particular && d.oss[(f.destinatario.pais || 'ES').replace('GR', 'EL')] && f.desglose.some(x => ['E5', 'N2'].includes(x.causa));

function tipoCambia() {
  const completa = $('nueva').tipo.value === 'F1' || (rectifica && rectifica.cliente);
  $('cliente').hidden = !completa;
  if (!rectifica && !ajena) $('nueva').con_iva.checked = d.ajustes.con_iva.includes($('nueva').tipo.value);  // como se dejó la última vez en las de esa clase
  if (!rectifica) ponerIva();
  conIvaCambia();
  pintarPendiente();
  sumar();
}

const conIvaCambia = () => { $('precio').textContent = $('nueva').con_iva.checked ? 'Precio con IVA' : 'Precio sin IVA'; };

function pintar() {
  const paises = $('nueva').oss_pais;
  if (!paises.options.length) paises.append(...Object.entries(d.oss).map(([k, x]) => { const o = nodo('option', `${k} · ${x.nombre}`); o.value = k; return o; }));
  $('nueva').recargo.closest('label').hidden = d.en_recargo;  // quien está en recargo cobra solo el IVA, también a otra tienda
  $('negocio').textContent = d.negocio ? `${d.negocio}: emitir facturas` : 'Emitir facturas';
  pintarPresupuestos();
  pintarFondos();
  pintarRecibos();
  let clientes = $('clientes-lista');
  if (!clientes) { clientes = nodo('datalist'); clientes.id = 'clientes-lista'; document.body.append(clientes); }
  clientes.replaceChildren(...d.clientes.map(c => { const o = nodo('option'); o.value = nombreEnLista(c); o.label = c.nif; return o; }));
  let lista = $('articulos-lista');
  if (!lista) { lista = nodo('datalist'); lista.id = 'articulos-lista'; document.body.append(lista); }
  lista.replaceChildren(...(d.articulos || []).map(x => { const o = nodo('option'); o.value = x.nombre; o.label = `${x.codigo} · ${exacto(x.precio)} €`; return o; }));
  const avisos = [...d.cadena];
  if (d.falta.length) avisos.push('Antes de emitir falta ' + d.falta.join(', ') + '.');
  if (d.pendientes && !d.envio.desbloqueado) avisos.push(`Hay ${cuantos(d.pendientes, 'registro')} sin enviar a la AEAT: desbloquea el certificado y ${d.pendientes > 1 ? 'se envían solos' : 'se envía solo'}.`);
  if (d.envio.ultimo && d.envio.ultimo.error) avisos.push(d.envio.ultimo.error);
  if (d.envio.ultimo) avisos.push(...d.envio.ultimo.mal.map(m => 'La AEAT no ha aceptado ' + m));
  if (d.envio.hora) avisos.push(d.envio.hora);
  if (d.ajustes.entorno !== 'produccion') avisos.push('Estás en el entorno de pruebas de la AEAT: lo que emitas aquí no vale como factura.' + (!d.de_prueba ? ''
    : d.facturas.length ? ' Cuenta en tus impuestos mientras no lo anules.'
      : ' Contará en tus impuestos, y en una carpeta que ha emitido en pruebas ya no se hacen las de verdad. Para probar, copia la carpeta y abre la copia; para facturar de verdad, elige antes «Producción» en «Datos para emitir».'));
  else if (!d.envio.desbloqueado) avisos.push('Para emitir, desbloquea antes el certificado: en producción cada factura sale a la AEAT en el momento.');
  $('avisos').replaceChildren(...avisos.map(a => avisoLi(a)));
  const a = $('ajustes');
  if (!a.contains(document.activeElement)) {
    a.direccion.value = d.ajustes.direccion || '';
    a.hosteleria.checked = !!d.ajustes.hosteleria;
    a.plazo.value = d.ajustes.plazo ?? '';
    a.iban.value = (d.ajustes.iban || '').replace(/(.{4})(?=.)/g, '$1 ');
    a.entorno.value = d.ajustes.entorno;
    a.certificado.value = d.ajustes.certificado || '';
    a.clave.value = d.ajustes.clave || '';
  }
  conSuClave();
  const e = d.envio;
  $('estado_envio').textContent = e.desbloqueado
    ? `Certificado desbloqueado hasta que cierres el programa: lo pendiente se envía solo${e.espera ? ` (siguiente envío en ${e.espera} s)` : ''}. ${d.pendientes ? `Pendientes: ${d.pendientes}.` : 'No queda nada por enviar.'}`
    : 'Certificado bloqueado: no se envía nada.';
  $('desbloqueo').hidden = e.desbloqueado;
  $('enviar_ya').hidden = !e.desbloqueado || !d.pendientes;
  $('bloquear').hidden = !e.desbloqueado;
  $('envio').textContent = `Número de esta instalación: ${d.ajustes.instalacion}.`;
  $('rastro').hidden = !d.envios.length;
  $('rastro').querySelector('ul').replaceChildren(...d.envios.map(x => nodo('li',
    `${momento(x.cuando)}: ${cuantos(JSON.parse(x.registros).length, 'registro')}${x.incidencia ? ' (con incidencia: salieron tarde)' : ''}. ${x.resultado}`)));
  pintarPorCobrar();
  pintarPendiente();
  sumar();
  pintarEmitidas();
}

// Lo que se busca en una emitida: su número, el cliente, el día, los conceptos y el importe, como se escriba («1210», «1.210» o «1.210,00»)
function buscaEnella(f) {
  const total = euros(f.total + (f.iva_oss || 0));
  return sinTildes([f.numserie, (f.destinatario || {}).nombre, (f.destinatario || {}).nif, fecha(f.fecha), total, total.replaceAll('.', ''), ...f.lineas.map(l => l.concepto)].join(' '));
}

function pintarEmitidas() {
  const años = [...new Set(d.facturas.map(f => f.fecha.slice(0, 4)))], año = $('año').value;
  $('de_emitidas').hidden = !d.facturas.length;
  $('de_año').hidden = años.length < 2;
  if ($('año').options.length !== años.length + 1) {
    $('año').replaceChildren(...['', ...años].map(v => { const o = nodo('option', v || 'Todos'); o.value = v; return o; }));
    $('año').value = años.includes(año) ? año : '';
  }
  $('ver_todas').hidden = true;
  if (!d.facturas.length) return $('emitidas').replaceChildren(nodo('p', 'Todavía no hay ninguna factura emitida.'));
  const palabras = sinTildes($('busca').value).split(/\s+/).filter(Boolean);
  const buscadas = d.facturas.filter(f => (!$('año').value || f.fecha.startsWith($('año').value)) && palabras.every(p => buscaEnella(f).includes(p)));
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody'), siguen = Object.keys(d.cobros).length > 0;
  cab.append(...['Número', 'Fecha', 'Cliente', 'Total', ...(siguen ? ['Cobro'] : []), 'AEAT', ''].map(x => nodo('th', x)));
  const salen = buscadas.filter(f => !(soloDeben && siguen) || (d.cobros[f.numserie] || {}).falta > 0), corta = !verTodas && salen.length > ULTIMAS + 5;
  for (const f of corta ? salen.slice(0, ULTIMAS) : salen) {
    const c = d.cobros[f.numserie], queda = d.rectificadas[f.numserie];
    const tr = nodo('tr'), acc = nodo('td'), igual = nodo('button', 'Otra igual', 'usar');
    tr.dataset.cual = f.numserie;
    igual.type = 'button';
    igual.title = 'Una factura nueva con los datos de esta';
    igual.onclick = () => otraIgual(f, igual);
    igual.hidden = f.tipo !== 'F1' && f.tipo !== 'F2';
    acc.append(enlacePdf(f.numserie));
    if (f.anulada) acc.append(' ', igual);
    else {
      const r = nodo('button', 'Rectificar', 'usar');
      r.type = 'button';
      r.onclick = () => empezarRectificar(f);
      r.hidden = f.tipo === 'R2' || f.tipo === 'R3';  // la que solo recupera el IVA de lo que no se ha cobrado: si está mal, se anula
      const n = nodo('button', 'Anular', 'usar');
      n.type = 'button';
      const remesa = d.en_remesa?.[f.numserie];  // unos honorarios cuyo recibo va en una remesa: anular la factura no lo quita de allí
      n.onclick = async () => {
        if (!segura(n, !remesa ? 'Pulsa otra vez para anular' : remesa.cobrado ? 'Su recibo ya se ha cobrado: pulsa otra vez para anularla' : 'Va en una remesa: pulsa otra vez para anularla')) {
          return remesa && avisar(remesa.cobrado ? `El recibo de la ${f.numserie} se cobró el ${fecha(remesa.cobrado)} con la remesa ${remesa.remesa}: anular la factura no le devuelve el dinero al cliente.`
            : `La ${f.numserie} va en la remesa ${remesa.remesa}, con cargo el ${fecha(remesa.cargo)}. Si ya la has mandado al banco, su recibo se cobra aunque anules la factura; si no, anula antes la remesa en «Honorarios» y hazla otra vez.`);
        }
        await hacer('anular', { numserie: f.numserie }, `Anulada la ${f.numserie}.` + (remesa && !remesa.cobrado ? ` Su recibo sigue en la remesa ${remesa.remesa}.` : ''));
      };
      acc.append(' ', r, ' ', n, ' ', igual);
      if (f.tipo === 'F1' || f.tipo === 'R1') {  // con los datos del cliente: para FACe u otra empresa
        const x = nodo('button', 'Facturae', 'usar');
        x.type = 'button';
        x.onclick = () => sacarFacturae(tr, f);
        acc.append(' ', x);
        const u = nodo('button', 'UBL', 'usar');
        u.type = 'button';
        u.onclick = () => bajar(`/api/emitir/ubl/${f.numserie}`, {}, `${f.numserie}.xml`);
        const sp = nodo('button', 'SPFE', 'usar');
        sp.type = 'button';
        sp.onclick = () => hablarSpfe(tr, f);
        acc.append(' ', u, ' ', sp);
      }
      if ((f.envio === 'Incorrecto' || f.envio === 'AceptadoConErrores') && f.destinatario) {  // se corrige o se subsana
        const c = nodo('button', 'Corregir el cliente', 'usar');
        c.type = 'button';
        c.onclick = () => corregirCliente(tr, f);
        acc.append(' ', c);
      }
    }
    const sp = (d.spfe || {})[f.numserie];
    const aeat = (f.envio === 'pendiente' ? 'Sin enviar' : f.envio === 'Incorrecto' ? 'Rechazado: corrígelo' : f.envio)
      + (sp && sp.dentro ? ` · SPFE${sp.estado ? ': ' + sp.estado : ''}` : '');
    const cobro = nodo('td', undefined, 'de-cobro');
    if (c) {
      const recuperado = c.falta > 0 && ((d.impagos || {})[f.numserie] || {}).hecha;  // lo que ya se ha dado por incobrable (`impagos`)
      const x = nodo('button', recuperado ? 'Sin cobrar, con el IVA recuperado' : deCobro(c), 'usar' + (c.dias && !recuperado ? ' vencida' : ''));
      x.type = 'button';
      x.title = 'Ver sus cobros o apuntar uno';
      x.onclick = () => verCobro(tr, f);
      cobro.append(x);
    }
    const numero = nodo('td', f.numserie);
    if (f.anulada) numero.append(nodo('small', 'anulada', 'vencida'));
    const dice = (que, numeros) => { const s = nodo('small', que); s.append(...numeros.flatMap((n, i) => [i ? ' y la ' : ' ', nodo('span', n)])); numero.append(s); };
    if ((f.rectificadas || []).length) dice('rectifica la', f.rectificadas.map(r => r.numserie));
    if (queda && queda.por.length) dice('rectificada por la', queda.por);
    tr.append(numero, nodo('td', fecha(f.fecha)), nodo('td', f.destinatario ? f.destinatario.nombre : '—'),
      totalDe(f), ...(siguen ? [cobro] : []), nodo('td', aeat), acc);
    b.append(tr);
  }
  if (corta) {
    $('ver_todas').hidden = false;
    $('ver_todas').textContent = `Ver también las otras ${salen.length - ULTIMAS}`;
  }
  if (!b.children.length) return $('emitidas').replaceChildren(nodo('p', palabras.length || $('año').value ? 'Ninguna con eso.' : 'No queda ninguna por cobrar.'));
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  $('emitidas').replaceChildren(t);
}

const filaDe = f => [...$('emitidas').querySelectorAll('tbody tr')].find(tr => tr.dataset.cual === f.numserie);

function enlacePdf(n, texto = 'PDF') {
  return Object.assign(nodo('a', texto), { href: `/api/emitir/pdf/${n}`, download: `${n}.pdf` });
}

// Un fichero que hace el programa; si no puede, dice por qué. Un enlace normal, si no podía, no decía nada
async function bajar(ruta, opciones, nombre) {
  try {
    const r = await fetch(ruta, opciones);
    if (!r.ok) return avisar((await r.json()).error || 'No se ha podido sacar la factura.') || false;
    const a = nodo('a');
    a.href = URL.createObjectURL(await r.blob());
    a.download = nombre;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    return true;
  } catch (e) {
    avisar(e.message);
    return false;
  }
}

// El total (con el IVA del otro país, por la ventanilla única) y, si lleva suplidos o se descuenta una provisión, lo que se paga
function totalDe(f) {
  const td = nodo('td', euros(f.total + (f.iva_oss || 0)), 'num');
  if (f.fondos) td.append(nodo('small', `a pagar ${euros(f.a_pagar)}`));
  return td;
}

// El cobro de una factura completa (`cobros.ver`), en pocas palabras. Sin plazo dicho, no se sabe si se cobró en el momento
function deCobro(c) {
  if (c.estado === 'cobrada') return c.cobros.length ? `Cobrada el ${fecha(c.cobros[c.cobros.length - 1].fecha)}` : 'Nada que cobrar';
  if (c.estado === 'devolver') return `A devolver ${euros(-c.falta)} €`;
  const que = c.estado === 'parte' ? `Faltan ${euros(c.falta)} €` : c.vence ? 'Sin cobrar' : 'No consta el cobro';
  return que + (c.dias ? `: venció hace ${c.dias === 1 ? 'un día' : `${c.dias} días`}` : c.vence ? `: vence el ${fecha(c.vence)}` : '');
}

function pintarPorCobrar() {
  const todas = Object.values(d.cobros), deben = todas.filter(c => c.falta > 0), vencidas = deben.filter(c => c.dias);
  const sinCaja = deben.filter(c => !c.caja), caja = $('por_cobrar'), suma = l => euros(l.reduce((s, c) => s + c.falta, 0)), cuantas = l => l.length === 1 ? 'una factura' : `${l.length} facturas`;
  caja.hidden = !todas.length;
  if (caja.contains(document.activeElement) && document.activeElement.type === 'date') return;
  const conPlazo = d.ajustes.plazo !== '' && d.ajustes.plazo !== undefined;
  const p = nodo('p', !deben.length ? 'No queda ninguna por cobrar.'
    : conPlazo ? `Por cobrar: ${suma(deben)} € de ${cuantas(deben)}` + (vencidas.length ? `; de ellos, ${suma(vencidas)} € ya han vencido.` : '.')
      : `No consta el cobro de ${cuantas(deben)} (${suma(deben)} €). Si te pagan más tarde, di a cuántos días en «Datos para emitir», y se avisará de las que vencen.`);
  caja.replaceChildren(p);
  if (!deben.length) return;
  const l = nodo('label', undefined, 'marca'), ver = nodo('input'), viejas = nodo('button', 'Dar por cobradas las viejas…', 'usar');
  ver.type = 'checkbox';
  ver.dataset.mirar = '';
  ver.checked = soloDeben;
  ver.onchange = () => { soloDeben = ver.checked; pintar(); };
  l.append(ver, 'Ver solo las que quedan por cobrar');
  viejas.type = 'button';
  viejas.onclick = () => {
    const linea = nodo('p'), dia = nodo('input'), si = nodo('button', '', 'usar'), queda = () => sinCaja.filter(c => c.fecha <= dia.value);
    dia.type = 'date';
    dia.value = sinCaja[sinCaja.length - 1].fecha;
    dia.setAttribute('aria-label', 'Hasta qué día');
    si.type = 'button';
    const contar = () => { si.textContent = `Dar por cobradas ${cuantas(queda())} (${suma(queda())} €)`; si.disabled = !queda().length; };
    dia.oninput = contar;
    contar();
    si.onclick = async () => {
      if (await hacer('cobradas-hasta', { fecha: dia.value }, 'Dadas por cobradas, cada una el día de su factura.')) pintarPorCobrar();
    };
    linea.append('Las de este día o de antes: ', dia, ' ', si, '. Cada una queda cobrada el día de su factura; antes se guarda una copia.'
      + (sinCaja.length < deben.length ? ' Las del criterio de caja no: el día del cobro decide en qué trimestre va su IVA.' : ''));
    viejas.replaceWith(linea);
    dia.focus();
  };
  caja.append(l);
  if (sinCaja.length) caja.append(viejas);
}

// Los cobros de una factura: los del banco, los apuntados aquí y, si queda algo, apuntar otro o pedirlo
function verCobro(tr, f) {
  const abierta = tr.nextElementSibling;
  if (abierta && abierta.classList.contains('cobros')) return abierta.remove();
  const c = d.cobros[f.numserie], fila = nodo('tr', undefined, 'cobros'), celda = nodo('td'), td = nodo('div', undefined, 'abierto'), ul = nodo('ul');
  celda.colSpan = ancho();
  const boton = (texto, accion) => { const b = nodo('button', texto, 'usar'); b.type = 'button'; b.onclick = accion; return b; };
  const otraVez = async (que, cuerpo, hecho) => {  // después de guardar la tabla es otra: se vuelve a abrir la misma factura
    if (await hacer(que, cuerpo, hecho) && filaDe(f)) verCobro(filaDe(f), f);
  };
  const DE = { banco: 'según el banco', trimestre: 'escrito en «Cobros y pagos» del trimestre' };
  for (const x of c.cobros) {
    const li = nodo('li', `${fecha(x.fecha)}: ${euros(x.importe)} €, ${DE[x.de] || (d.medios.find(([k]) => k === x.medio) || ['', ''])[1].toLowerCase()} `);
    if (x.de === 'mano') li.append(boton('Quitar', () => otraVez('cobro-quitar', { n: x.n }, 'Quitado.')));
    if (x.de === 'banco') li.append(Object.assign(nodo('a', 'Verlo en el banco'), { href: '/banco' }));
    ul.append(li);
  }
  if (c.cobros.length) td.append(ul);
  const escrito = c.escrito;  // también «sin cobrar», que no deja ningún cobro
  if (escrito) td.append(nodo('p', 'En el criterio de caja, su IVA va por lo escrito en el trimestre: si no está bien, cámbialo allí.', 'tenue'));
  if (c.falta && !escrito) {
    const dia = nodo('input'), importe = nodo('input'), medio = nodo('select'), linea = nodo('div', undefined, 'apuntar');
    dia.type = 'date';
    dia.value = elDia();
    dia.setAttribute('aria-label', 'Día del cobro');
    importe.inputMode = 'decimal';
    importe.value = euros(c.falta);
    importe.size = 9;
    importe.setAttribute('aria-label', 'Importe cobrado');
    importe.onblur = () => escribirImporte(importe);
    medio.append(...d.medios.map(([v, texto]) => { const o = nodo('option', texto); o.value = v; return o; }));
    medio.setAttribute('aria-label', 'Cómo se cobró');
    linea.append(dia, importe, medio, boton(c.falta > 0 ? 'Apuntar el cobro' : 'Apuntar la devolución',
      () => otraVez('cobrada', { numserie: f.numserie, fecha: dia.value, importe: importe.value, medio: medio.value }, 'Apuntado.')));
    td.append(linea, nodo('p', 'Lo que entra en el banco se apunta solo al añadir el extracto, o lo dices en «Banco». Aquí, lo que no sale en él.', 'tenue'));
  }
  if (c.falta > 0) {
    const pedirlo = boton('Escribir un recordatorio', async () => {
      try {
        const r = await pedir('emitir/recordatorio', { numserie: f.numserie });
        if (!r.ok) return avisar(r.error);
        const texto = nodo('textarea');
        texto.value = r.texto;
        texto.rows = 11;
        texto.setAttribute('aria-label', 'Recordatorio para el cliente');
        pedirlo.replaceWith(texto, boton('Copiar', async () => {
          try {
            await navigator.clipboard.writeText(texto.value);
            avisar('Copiado: pégalo en un correo o en un mensaje. El programa no lo envía.');
          } catch {
            texto.select();
            avisar('Selecciónalo y cópialo con Ctrl + C.');
          }
        }));
      } catch (e) {
        avisar(e.message);
      }
    });
    td.append(pedirlo);
  }
  const impago = (d.impagos || {})[f.numserie];
  if (impago) td.append(recuperarIva(f, impago));
  celda.append(td);
  fila.append(celda);
  tr.after(fila);
}

// Lo que un cliente no paga (`impagos.ver`): recuperar el IVA con una rectificativa que solo baja la cuota, o qué queda por hacer si ya se hizo
function recuperarIva(f, x) {
  const caja = nodo('div', undefined, 'impago');
  if (x.hecha) {
    caja.append(nodo('p', `Su IVA (${euros(x.iva)} €) se recuperó el ${fecha(x.fecha)} con la ${x.hecha}, que resta en el 303 de ese trimestre. El cliente te sigue debiendo la factura entera.`));
    const ul = nodo('ul'), li = nodo('li', `Hasta el ${fecha(x.avisar)}, comunícalo a Hacienda en `);
    li.append(Object.assign(nodo('a', 'el modelo 952'), { href: 'https://sede.agenciatributaria.gob.es/Sede/procedimientoini/G416.shtml', target: '_blank', rel: 'noopener' }),
      `, con la copia de la ${x.hecha}${x.concurso ? '' : ' y la prueba de que se lo has reclamado'}.`);
    ul.append(li, nodo('li', `Manda la ${x.hecha} al cliente${x.concurso ? ' y a la administración del concurso' : ''} y guarda la prueba.`));
    if (x.base > 0) ul.append(nodo('li', `Si das por perdido lo demás (${euros(x.base)} € sin IVA), es un gasto a los seis meses de vencer: apúntalo en el trimestre, en «Gastos sin factura», como «Clientes que no han pagado».`));
    caja.append(ul);
    return caja;
  }
  if (x.escribir) {  // criterio de caja sin nada escrito: para el 303 está cobrada
    const p = nodo('p', 'Va por el criterio de caja y no has dicho si la has cobrado: su IVA se declara como cobrado el día de la factura. Si no te la ha pagado, escribe «sin cobrar» (o lo que haya pagado) en ');
    p.append(Object.assign(nodo('a', '«Cobros y pagos»'), { href: `/trimestre#${f.fecha.slice(0, 4)}/${Math.ceil(+f.fecha.slice(5, 7) / 3)}` }), ' de su trimestre.');
    caja.append(p);
  }
  if (!x.puede && !x.devengada) {
    caja.append(nodo('p', x.hasta < elDia() ? `El plazo para recuperar el IVA porque no paga acabó el ${fecha(x.hasta)}.`
      : `${x.caja ? 'En el criterio de caja, el IVA de lo que no se cobra no se paga hasta el 31 de diciembre del año siguiente. ' : ''}Si no te paga, podrás recuperar el IVA (${euros(x.iva)} €) desde el ${fecha(x.desde)} hasta el ${fecha(x.hasta)}.`, 'tenue'));
  }
  if (x.escribir) return caja;
  const d1 = nodo('details'), motivo = nodo('select'), boe = nodo('input'), marca = texto => {
    const l = nodo('label', undefined, 'marca'), i = nodo('input');
    i.type = 'checkbox';
    l.append(i, texto);
    return [l, i];
  };
  const [reclamado, seReclamo] = marca('Se lo he reclamado por burofax, notario o juzgado, o de otra forma que lo prueba, y guardo el justificante');
  const [suelta, libre] = marca('La deuda no está asegurada ni avalada, y el cliente no es de mi familia ni del mismo grupo (si es un particular, la factura pasa de 50 € sin IVA)');
  motivo.append(...[...(x.puede ? [['impago', 'No me ha pagado']] : []), ['concurso', 'Está en concurso de acreedores']].map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
  motivo.setAttribute('aria-label', 'Por qué no se cobra');
  boe.type = 'date';
  const dia = nodo('label', 'El concurso salió en el BOE el ');
  dia.append(boe);
  const hacerla = nodo('button', 'Hacer la rectificativa', 'usar');
  hacerla.type = 'button';
  const cambia = () => { const c = motivo.value === 'concurso'; reclamado.hidden = c; dia.hidden = !c; };
  motivo.onchange = cambia;
  cambia();
  hacerla.onclick = async () => {
    if (!segura(hacerla, 'Pulsa otra vez para hacerla')) return;
    if (!await hacer('recuperar-iva', { numserie: f.numserie, motivo: motivo.value, reclamada: seReclamo.checked, libre: libre.checked, boe: boe.value }, `Recuperado el IVA de la ${f.numserie}.`)) return;
    if (filaDe(f)) verCobro(filaDe(f), f);
  };
  const linea = nodo('div', undefined, 'apuntar');
  linea.append(motivo, dia);
  d1.append(nodo('summary', x.puede ? `No me la paga: recuperar el IVA (${euros(x.iva)} €), hasta el ${fecha(x.hasta)}` : 'El cliente está en concurso de acreedores'),
    nodo('p', `Se hace una factura rectificativa que solo baja el IVA: ${euros(x.iva)} € menos en el próximo 303. No perdona nada: el cliente te sigue debiendo la factura entera.`),
    ...(x.caja && !x.devengada && !x.puede ? [nodo('p', 'En el criterio de caja, su IVA se debe desde el día del auto de concurso: escríbelo antes en «Cobros y pagos» de su trimestre, como «15/03/2026 concurso».')] : []),
    linea, reclamado, suelta, hacerla);
  caja.append(d1);
  return caja;
}

function empezarRectificar(f) {
  if (ajena) limpiar();
  const antes = d.rectificadas[f.numserie] || { por: [], desglose: f.desglose, lineas: f.lineas };  // si ya tiene alguna, solo lo que queda
  rectifica = { numserie: f.numserie, cliente: f.destinatario, retencion: f.retencion ? f.retencion.tipo : 0, oss: f.oss, queda: antes.desglose };
  editando = null;
  $('titulo').textContent = `Rectificar la ${f.numserie}`;
  $('rectifica').hidden = false;
  // lo de un artículo del almacén se propone con la cantidad en negativo: así, quien acepta lo propuesto devuelve la mercancía a sus
  // existencias (`almacen.movimientos` solo mueve la cantidad negativa de una rectificativa); lo demás, con el precio en negativo
  $('rectifica').textContent = (antes.por.length ? `Ya está rectificada por la ${antes.por.join(' y la ')}: ${antes.lineas.length ? 'aquí va lo que queda' : 'no queda nada por devolver'}. ` : '')
    + 'Escribe solo lo que cambia: en negativo lo que se devuelve o se cobró de más.'
    + (antes.lineas.some(l => l.codigo) ? ' Los artículos del almacén van con la cantidad en negativo para que vuelvan a sus existencias:'
      + ' si lo que cambia es solo el precio, pon la cantidad en positivo y el precio en negativo.' : '');
  $('cancelar').hidden = false;
  $('cancelar').textContent = 'No rectificar';
  $('repeticion').hidden = $('de_validez').hidden = $('presupuestar').hidden = $('repetir').hidden = $('borrador').hidden = true;
  $('lineas').replaceChildren(...(antes.lineas.length ? antes.lineas : [{ tipo: f.lineas[0].tipo, causa: f.lineas[0].causa }]).map(l => linea({ ...l, tipo: String(l.tipo),
    ...(l.precio === undefined ? {} : l.codigo ? { cantidad: exacto(-l.cantidad, 0), precio: exacto(l.precio) } : { cantidad: exacto(l.cantidad, 0), precio: exacto(-l.precio) }) })));
  $('nueva').querySelector('[name=tipo]').closest('fieldset').hidden = true;
  $('cliente').hidden = $('con_fondos').hidden = true;
  $('nueva').con_iva.checked = false;  // las líneas de una factura hecha llevan su precio sin IVA
  conIvaCambia();
  preguntar();
  $('nueva').scrollIntoView();
}

// Una factura hecha con otro programa: se elige de las ventas que hay en «Ingresos» o, si no está, se escriben su número, su día y el cliente
async function empezarDeOtro() {
  let facturas;
  try {
    ({ facturas } = await pedir('emitir/de-otro-programa'));
  } catch (e) {
    return avisar(e.message);
  }
  limpiar();
  ajena = { facturas, queda: [] };
  const f = $('nueva');
  let lista = $('de-otro-lista');
  if (!lista) { lista = nodo('datalist'); lista.id = 'de-otro-lista'; document.body.append(lista); }
  lista.replaceChildren(...facturas.map(x => { const o = nodo('option'); o.value = deOtroEnLista(x); o.label = `${fecha(x.fecha)} · ${x.destinatario.nombre} · ${euros(x.queda.facturado)} €`; return o; }));
  $('titulo').textContent = 'Rectificar una factura hecha con otro programa';
  $('de_otro').hidden = $('rectifica').hidden = $('cancelar').hidden = false;
  $('rectifica').textContent = `${facturas.length ? 'Elige su número, si está entre tus ventas, o escríbelo con su día y el cliente' : 'Escribe su número, su día y el cliente'}.`
    + ' Después, solo lo que cambia: en negativo lo que se devuelve o se cobró de más.';
  $('presupuestar').hidden = $('repetir').hidden = $('borrador').hidden = true;
  for (const k of ['fecha_operacion', 'oss']) f[k].closest('label').hidden = true;
  f.tipo.value = 'F1';
  f.con_iva.checked = false;
  tipoCambia();
  $('titulo').scrollIntoView();
  f.de_numero.focus();
}
const deOtroEnLista = x => ajena.facturas.filter(y => y.numserie === x.numserie).length > 1 ? `${x.numserie} (${fecha(x.fecha)}, ${x.destinatario.nombre})` : x.numserie;
function ponerDeOtro() {
  const f = $('nueva'), v = f.de_numero.value.trim().toLowerCase(), x = v && ajena.facturas.find(y => deOtroEnLista(y).toLowerCase() === v);
  ajena.queda = x ? x.queda.desglose : [];
  if (!x) return;
  const quedan = x.queda.lineas, { tipo, causa } = x.lineas[0], suyo = d.clientes.find(c => c.nif === x.destinatario.nif) || {};  // el domicilio, si ya se sabe
  cargar({ tipo: 'F1', cliente: { ...x.destinatario, direccion: suyo.direccion, pais: suyo.pais || x.destinatario.pais }, retencion: String((x.retencion || {}).tipo || '').replace('.', ','), lineas: quedan.length ? quedan.map(l => ({ ...l, precio: -l.precio })) : [{ tipo, causa }] });
  f.de_numero.value = x.numserie;
  f.de_fecha.value = x.fecha;
  if (x.queda.por.length) avisar(`Ya está rectificada por la ${x.queda.por.join(' y la ')}: ${quedan.length ? 'sale puesto lo que queda' : 'no queda nada por devolver'}.`);
}
$('rectificar_otra').onclick = empezarDeOtro;

function limpiar() {
  rectifica = ajena = editando = null;
  $('de_otro').hidden = true;
  for (const k of ['fecha_operacion', 'oss']) $('nueva')[k].closest('label').hidden = false;
  $('nueva').querySelector('[data-oss]').hidden = true;
  $('repeticion').hidden = $('de_validez').hidden = true;
  $('presupuestar').hidden = $('repetir').hidden = false;
  $('borrador').hidden = true;
  $('cancelar').textContent = 'No rectificar';
  $('titulo').textContent = 'Nueva factura';
  $('rectifica').hidden = true;
  $('cancelar').hidden = true;
  $('nueva').querySelector('[name=tipo]').closest('fieldset').hidden = false;
  $('nueva').reset();
  $('nueva').tipo.value = d.clase_de_siempre;
  puestos.nueva = {};
  $('con_fondos').replaceChildren();
  $('con_fondos').dataset.son = '';
  $('lineas').replaceChildren(linea());
  deOtroPais();
  tipoCambia();
  preguntar();
}

// Lo que se está escribiendo se guarda en esta pestaña: ir a otra pantalla, recargar o rectificar otra lo perdía sin decir nada
const BORRADOR = () => `emitir-${d.ajustes.instalacion}`;  // cada negocio, el suyo
function guardarBorrador() {
  if (rectifica || ajena || editando) return;
  const datos = datosFactura(true), algo = datos.lineas.length || [datos.cliente.nombre, datos.cliente.nif, datos.cliente.direccion].some(v => v.trim());
  try {
    if (algo) sessionStorage.setItem(BORRADOR(), JSON.stringify(datos));
    else sessionStorage.removeItem(BORRADOR());
  } catch { /* sin almacenamiento: no se guarda */ }
}
const hayBorrador = () => { try { return Boolean(sessionStorage.getItem(BORRADOR())); } catch { return false; } };
function volverAlBorrador() {
  limpiar();
  let datos = null;
  try { datos = JSON.parse(sessionStorage.getItem(BORRADOR())); } catch { /* nada */ }
  if (!datos) return;
  cargar(datos);
  $('borrador').hidden = false;
}
function sinBorrador() {
  try { sessionStorage.removeItem(BORRADOR()); } catch { /* nada */ }
  limpiar();
}
$('de_cero').onclick = sinBorrador;

// Lo que se acaba de emitir se queda arriba, con su PDF, hasta que se emite otra cosa
function enseñarHechas(numeros) {
  const hechas = numeros.map(n => d.facturas.find(f => f.numserie === n)).filter(Boolean), p = $('hecha');
  if (!hechas.length) return;
  p.replaceChildren(...hechas.flatMap(f => [nodo('b', `${f.numserie} emitida`), `${f.destinatario ? ` a ${f.destinatario.nombre}` : ''} por ${euros(f.total + (f.iva_oss || 0))} €: `,
    enlacePdf(f.numserie, 'Descargar el PDF'), nodo('br')]));
  if (hechas.length === 1 && ['F1', 'F2'].includes(hechas[0].tipo)) {
    const b = nodo('button', 'Hacer otra igual', 'usar');
    b.type = 'button';
    b.onclick = () => otraIgual(hechas[0], b);
    p.lastChild.replaceWith(' ', b);
  }
  p.hidden = false;
  $('avisos').scrollIntoView();
}

// Las líneas de una factura hecha con el IVA dentro del precio: entre todas suman lo mismo que ella
function conSuIva(f) {
  const suman = {}, van = {};
  return f.lineas.map(l => {
    const k = `${l.tipo} ${l.causa || ''}`, x = f.desglose.find(y => `${y.tipo} ${y.causa || ''}` === k);
    suman[k] = (suman[k] || 0) + (l.importe ?? centimos(l.cantidad * l.precio));
    const hasta = x.base ? centimos((x.base + x.cuota + (x.cuota_recargo || 0)) * suman[k] / x.base) : 0, n = centimos(hasta - (van[k] || 0));
    van[k] = hasta;
    return { ...l, precio: l.cantidad ? redondo(n / l.cantidad, 8) : 0 };
  });
}

// Una factura nueva con los datos de otra ya hecha, también de una anulada: para la de cada mes, o para volver a hacer bien la que se anuló. Si se escribió con
// el IVA dentro de los precios (su cuota no es la que sale de la base), otra vez así: sin él, saldría un céntimo distinta
function otraIgual(f, b) {
  if (hayBorrador() && !segura(b, 'Pulsa otra vez: se borra lo que estabas escribiendo')) return;
  const dentro = d.ajustes.con_iva.includes(f.tipo) || f.desglose.some(x => x.cuota !== centimos(x.base * x.tipo / 100));
  limpiar();
  cargar({ tipo: f.tipo, cliente: f.destinatario, retencion: String((f.retencion || {}).tipo || '').replace('.', ','), oss: f.oss, con_iva: dentro, lineas: dentro ? conSuIva(f) : f.lineas });
  guardarBorrador();
  $('titulo').scrollIntoView();
  avisar(`Con los datos de la ${f.numserie}: cambia lo que haga falta y emítela.`);
}

// La AEAT rechazó el registro por los datos del cliente: se guardan los buenos y sale un registro nuevo que lo corrige
function corregirCliente(tr, f) {
  if (tr.nextElementSibling && tr.nextElementSibling.classList.contains('corregir')) return;
  const fila = nodo('tr', undefined, 'corregir'), td = nodo('td');
  td.colSpan = ancho();
  const campos = [['nombre', 'Nombre'], ['nif', 'Número de identificación (con IVA de la UE, con su país delante: FR…)'], ['pais', 'País (dos letras)'], ['direccion', 'Domicilio']]
    .map(([k, nombre]) => { const i = nodo('input'); i.name = k; i.value = f.destinatario[k] || ''; i.setAttribute('aria-label', nombre); i.placeholder = nombre; return i; });
  const g = nodo('button', 'Guardar y enviar de nuevo', 'usar');
  g.type = 'button';
  g.onclick = () => hacer('corregir', { numserie: f.numserie, cliente: Object.fromEntries(campos.map(i => [i.name, i.value.trim()])) },
    `Corregida la ${f.numserie}: su registro nuevo se envía en cuanto se pueda.`);
  td.append(...campos.flatMap(i => [i, ' ']), g);
  fila.append(td);
  tr.after(fila);
  campos[1].focus();
}

// La solución pública de facturación electrónica de la AEAT (SPFE): validar (solo pruebas), dar de alta, cobro o impago, y anular
function hablarSpfe(tr, f, dicho = []) {
  if (tr.nextElementSibling && tr.nextElementSibling.classList.contains('spfe')) return;
  const fila = nodo('tr', undefined, 'spfe'), td = nodo('td');
  td.colSpan = ancho();
  const sp = (d.spfe || {})[f.numserie] || {};
  const ultimo = sp.ultimo ? `Lo último (${momento(sp.ultimo.cuando)}): ${sp.ultimo.accion}, ${sp.ultimo.bien ? 'bien' : 'con errores'}${sp.ultimo.texto ? ' — ' + sp.ultimo.texto : ''}.` : '';
  const estado = nodo('p', (sp.dentro ? `Está en la SPFE${sp.estado ? ' (' + sp.estado + ')' : ''}. ` : 'No está en la SPFE. ') + ultimo, 'tenue');
  if (!d.envio.desbloqueado) estado.textContent += ' Para hablar con la SPFE, desbloquea antes el certificado.';
  const resultado = nodo('ul');
  resultado.replaceChildren(...dicho.map(t => nodo('li', t)));
  const hacerSpfe = async cuerpo => {
    try {
      const r = await pedir('emitir/spfe', { numserie: f.numserie, ...cuerpo });
      if (!r.ok) return avisar(r.error);
      d = r;
      const x = r.spfe_respuesta;
      const dichos = x.facturas.length ? x.facturas.flatMap(y => y.bien ? [`${y.numserie}: bien.`]
        : y.codigos.map((c, i) => `${y.numserie}: ${c} ${y.textos[i] || ''}`)) : [x.texto || 'Sin respuesta.'];
      pintar();
      avisar(x.facturas.length && x.facturas.every(y => y.bien) ? 'La SPFE lo ha aceptado.' : 'La SPFE no lo ha aceptado: mira los motivos.');
      if (filaDe(f)) hablarSpfe(filaDe(f), f, dichos);
    } catch (e) {
      avisar(e.message);
    }
  };
  const boton = (texto, accion) => { const b = nodo('button', texto, 'usar'); b.type = 'button'; b.onclick = accion; return b; };
  const dia = nodo('input');
  dia.type = 'date';
  dia.value = elDia();
  dia.setAttribute('aria-label', 'Fecha del cobro o del impago');
  const motivo = nodo('input');
  motivo.placeholder = 'Por qué no debió emitirse';
  motivo.setAttribute('aria-label', 'Motivo de la anulación');
  const acciones = sp.dentro
    ? [boton('Cobrada', () => hacerSpfe({ accion: 'estado', como: 'cobrada', fecha: dia.value })), ' ',
       boton('Impagada', () => hacerSpfe({ accion: 'estado', como: 'impagada', fecha: dia.value })), ' ', dia, ' ',
       ...(sp.estado ? [boton(`Deshacer «${sp.estado}»`, () => hacerSpfe({ accion: 'estado', como: 'no ' + sp.estado, fecha: dia.value })), ' '] : []),
       motivo, ' ', boton('Anular en la SPFE', () => hacerSpfe({ accion: 'anular', motivo: motivo.value }))]
    : [...(d.ajustes.entorno === 'pruebas' ? [boton('Validar', () => hacerSpfe({ accion: 'validar' })), ' '] : []),
       boton('Enviar a la SPFE', () => hacerSpfe({ accion: 'enviar' }))];
  td.append(estado, ...acciones, resultado);
  fila.append(td);
  tr.after(fila);
}

// La factura en Facturae 3.2.2: firmada con el certificado del negocio o sin firmar (para firmarla con otro programa, como AutoFirma)
function sacarFacturae(tr, f) {
  if (tr.nextElementSibling && tr.nextElementSibling.classList.contains('facturae')) return;
  const fila = nodo('tr', undefined, 'facturae'), td = nodo('td');
  td.colSpan = ancho();
  const guardado = (d.ajustes.dir3 || {})[f.destinatario.nif] || {};
  const explica = nodo('p', 'Para una Administración (FACe), sus tres códigos DIR3; para una empresa, déjalos en blanco.', 'tenue');
  const campos = [['oficina', 'Oficina contable'], ['organo', 'Órgano gestor'], ['unidad', 'Unidad tramitadora']]
    .map(([k, nombre]) => { const i = nodo('input'); i.name = k; i.value = guardado[k] || ''; i.size = 11; i.setAttribute('aria-label', nombre); i.placeholder = nombre; return i; });
  const clave = nodo('input');
  clave.type = 'password';
  clave.autocomplete = 'off';
  clave.placeholder = 'Contraseña de la clave';
  clave.setAttribute('aria-label', 'Contraseña de la clave del certificado');
  const sacar = async firmar => {
    const cuerpo = { numserie: f.numserie, firmar, contraseña: firmar ? clave.value : '', dir3: Object.fromEntries(campos.map(i => [i.name, i.value.trim()])) };
    clave.value = '';
    if (!await bajar('/api/emitir/facturae', { method: 'POST', headers: { 'X-Facturas': '1' }, body: JSON.stringify(cuerpo) }, `${f.numserie}.${firmar ? 'xsig' : 'xml'}`)) return;
    try {
      avisar(`Descargada la ${f.numserie} en Facturae${firmar ? ', firmada' : ' sin firmar'}.`);
      fila.remove();
      d = await (await fetch('/api/emitir')).json();
    } catch (e) {
      avisar(e.message);
    }
  };
  const firmada = nodo('button', 'Firmar y descargar', 'usar'), sin = nodo('button', 'Sin firmar', 'usar');
  firmada.type = sin.type = 'button';
  firmada.onclick = () => sacar(true);
  sin.onclick = () => sacar(false);
  td.append(explica, ...campos.flatMap(i => [i, ' ']), clave, ' ', firmada, ' ', sin);
  fila.append(td);
  tr.after(fila);
  (campos[0].value ? clave : campos[0]).focus();
}

// Devuelve lo que contesta el programa, o false si no se ha hecho. `siRaro`: qué hacer si antes de emitir pregunta algo (`Emision.raro`)
async function hacer(que, cuerpo, hecho, siRaro) {
  try {
    const r = await pedir('emitir/' + que, cuerpo);
    if (r.raro && siRaro) return siRaro(r.raro) || false;
    if (r.otra) {  // lo ha cambiado otra persona: sale como está ahora, y lo que se estaba escribiendo sigue aquí, para guardarlo encima si es lo bueno
      d = r;
      pintar();
      if (editando && ['presupuesto', 'recurrente'].includes(que)) editando.visto = (editando.numero ? d.presupuestos.find(x => x.numero === editando.numero) : d.recurrentes.find(x => x.id === editando.id))?.marca;
      if (que === 'fondo') otroFondo();
    }
    if (!r.ok) return avisar(r.error) || false;
    d = r;
    pintar();
    avisar(hecho.replace('{n}', r.hecha || ''));
    return r;
  } catch (e) {
    avisar(e.message);
    return false;
  }
}

// Un botón apagado mientras se hacía lo suyo se vuelve a encender; si lo que ha salido es una pregunta, un poco después: el segundo clic de un doble clic no es haberla leído
function encender(b, pregunta) {
  setTimeout(() => {
    b.disabled = false;
    if (document.activeElement === document.body) b.focus({ preventScroll: true });
  }, pregunta ? 800 : 0);
}

// Lo que no tiene vuelta atrás pide otra pulsación: con la primera, el botón dice qué va a hacer; con la segunda, vuelve a como estaba
function segura(b, texto) {
  if (b.dataset.seguro === '1') {
    b.dataset.seguro = '';
    b.textContent = b.dataset.antes;
    return true;
  }
  b.dataset.antes = b.textContent;
  b.dataset.seguro = '1';
  b.textContent = texto;
  b.disabled = true;
  encender(b, true);
  return false;
}

// Un botón que emite algo ya escrito: si el programa ve algo raro, lo dice al lado y espera otra pulsación
function queEmite(texto, que, cuerpo, hecho) {
  const b = nodo('button', texto, 'usar');
  b.type = 'button';
  b.onclick = async () => {
    const segunda = b.dataset.seguro === '1';
    b.disabled = true;
    const r = await hacer(que, { ...cuerpo, seguro: segunda }, hecho, raro => {
      b.dataset.seguro = '1';
      b.textContent = 'Pulsa otra vez para emitirla así';
      b.after(nodo('small', raro.join(' ')));
      b.scrollIntoView({ block: 'nearest' });
    });
    encender(b, b.dataset.seguro === '1' && !segunda);
    if (r) enseñarHechas(r.hecha ? [r.hecha] : (r.hecho || []).map(x => x[2]));
  };
  return b;
}

$('nueva').addEventListener('input', e => {
  if (e.target.name === 'tipo') tipoCambia();
  if (e.target.dataset.k === 'tipo') e.target.dataset.mano = '1';
  if (e.target.name === 'oss' || e.target.name === 'oss_pais' || e.target.name === 'pais') {
    const f = $('nueva');
    $('nueva').querySelector('[data-oss]').hidden = !f.oss.value;
    if (e.target.name !== 'oss_pais' && f.oss.value && f.tipo.value === 'F1' && d.oss[suPais()]) f.oss_pais.value = suPais();  // también si el cliente ya estaba escrito
    deOtroPais();
    ponerTipos();
  }
  if (e.target.name === 'con_iva') {
    conIvaCambia();
    if (!rectifica && !ajena) recordarConIva();
  }
  if (['tipo', 'oss', 'nif'].includes(e.target.name)) pintarPendiente();
  preguntar();
  guardarBorrador();
});
// Los precios con el IVA dentro o sin él, para la siguiente de esa clase (los tiques suelen ir con él y las completas sin él)
async function recordarConIva() {
  const f = $('nueva'), con_iva = d.ajustes.con_iva.filter(t => t !== f.tipo.value).concat(f.con_iva.checked ? f.tipo.value : []);
  d.ajustes.con_iva = con_iva;
  try { await pedir('emitir/ajustes', { ajustes: { con_iva } }); } catch { /* la próxima vez se marca otra vez */ }
}
// Intro pasa a la casilla siguiente, y desde la última línea añade otra: no emite, que no tiene vuelta atrás
function introPasa(formulario, lineas, otra) {
  formulario.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.defaultPrevented || e.isComposing || !e.target.matches('input, select')) return;
    e.preventDefault();
    const casillas = [...formulario.querySelectorAll('input, select')].filter(x => !x.disabled && x.offsetParent), suya = e.target.closest('tbody tr');
    if (suya && suya === lineas.lastElementChild && !casillas.slice(casillas.indexOf(e.target) + 1).some(x => suya.contains(x))) {
      if ([...suya.querySelectorAll('[data-k="concepto"], [data-k="precio"]')].some(x => x.value.trim())) otra.click();
      return;
    }
    const siguiente = casillas[casillas.indexOf(e.target) + 1];
    if (siguiente) siguiente.focus();
    if (siguiente && siguiente.select && siguiente.type !== 'checkbox') siguiente.select();
  });
}
introPasa($('nueva'), $('lineas'), $('otra'));
introPasa($('recibo'), $('lineas_recibo'), $('otra_recibo'));
$('nueva').addEventListener('change', e => {
  if (e.target.name === 'de_numero') {
    ponerDeOtro();
    return preguntar();
  }
  if (e.target.name !== 'nombre' && e.target.name !== 'nif') return;
  ponerCliente($('nueva'), e.target.name);
  pintarPendiente();
  preguntar();
  guardarBorrador();
});
$('nueva').addEventListener('focusout', e => { if (e.target.dataset.k === 'precio') escribirImporte(e.target, 8); });
$('otra').onclick = () => {  // otra línea, con el IVA de la de antes
  const antes = [...$('lineas').querySelectorAll('select[data-k="tipo"]')].pop(), [tipo, causa] = antes && antes.value ? antes.value.split(':') : [];
  $('lineas').append(linea({ tipo, causa, puesto: Boolean(antes) && antes.dataset.mano !== '1' }));
  preguntar();
  $('lineas').lastElementChild.querySelector('[data-k="concepto"]').focus();
};
$('cancelar').onclick = volverAlBorrador;
// Lo escrito en el formulario. De un tique, sin la retención ni el recargo que puso su cliente: el programa no los admite, y no se ven para quitarlos. `todo`: también, para el borrador
function datosFactura(todo = false) {
  const f = $('nueva'), completa = todo || f.tipo.value === 'F1';
  return { tipo: f.tipo.value, fecha_operacion: f.fecha_operacion.value, cliente: { nombre: f.nombre.value, nif: f.nif.value, direccion: f.direccion.value, pais: f.pais.value, recargo: completa && f.recargo.checked,
    particular: f.particular.checked && !f.particular.closest('label').hidden }, retencion: completa ? f.retencion.value : '', con_iva: f.con_iva.checked, lineas: leerLineas(todo),
    ...(ajena ? { rectifica: { numserie: f.de_numero.value.trim(), fecha: f.de_fecha.value } } : f.oss.value ? { oss: { clase: f.oss.value, pais: f.oss_pais.value } } : {}),
    ...(!$('con_fondos').hidden && marcados().length ? { fondos: marcados().map(x => x.id) } : {}) };
}

// Si falta algo por escribir, a su casilla: qué se rectifica, lo de las líneas y lo del cliente, que es el orden en que lo dice el programa
function aLoQueFalta() {
  const f = $('nueva'), vacia = i => !i.value.trim();
  const mitades = [...$('lineas').children].map(tr => ['concepto', 'precio'].map(k => tr.querySelector(`[data-k="${k}"]`))).filter(([c, p]) => vacia(c) !== vacia(p));
  const falta = [...(ajena ? [f.de_numero, f.de_fecha] : []), ...mitades.flat(), f.nombre, ...(editando && editando.clase === 'presupuesto' && !editando.facturar ? [] : [f.nif, f.direccion])].find(i => i.offsetParent && vacia(i));
  if (falta) falta.focus();
}

$('nueva').addEventListener('submit', async e => {
  e.preventDefault();
  const b = $('emitirla'), de = rectifica, otra = ajena, guardar = editando;
  b.disabled = true;  // también al guardar: con un doble clic salían dos presupuestos
  const r = guardar ? await guardarEditando() : de
    ? await hacer('rectificar', { numserie: de.numserie, lineas: leerLineas(), con_iva: $('nueva').con_iva.checked, seguro: preguntado }, 'Emitida la rectificativa {n}.', preguntar)
    : await hacer('nueva', { factura: datosFactura(), seguro: preguntado }, otra ? 'Emitida la rectificativa {n}.' : 'Emitida la {n}.', preguntar);
  if (!r && !preguntado) aLoQueFalta();
  encender(b, !r && preguntado);
  if (!r || guardar) return;
  if (de || otra) volverAlBorrador();
  else sinBorrador();
  enseñarHechas([r.hecha]);
});

// Presupuestos y facturas que se repiten: el mismo formulario, con lo suyo debajo
function cargar(datos) {
  const f = $('nueva'), c = datos.cliente || {};
  $('emitir').classList.add('todo');  // en paso a paso: lo que se carga puede traer retención, recargo o ventanilla única, y tiene que verse
  f.tipo.value = datos.tipo || 'F1';
  for (const k of ['nombre', 'nif', 'direccion']) f[k].value = c[k] || '';
  f.pais.value = c.pais || 'ES';
  f.recargo.checked = Boolean(c.recargo) && !d.en_recargo;
  f.particular.checked = Boolean(c.particular);
  f.fecha_operacion.value = datos.fecha_operacion || '';
  f.retencion.value = datos.retencion || '';
  // como si se hubiera elegido: si se cambia por otro, lo suyo se va con él
  puestos.nueva = c.nif ? { nombre: f.nombre.value, nif: nifLimpio(c.nif), direccion: f.direccion.value, pais: f.pais.value, retencion: f.retencion.value, recargo: f.recargo.checked, particular: f.particular.checked } : {};
  f.oss.value = datos.oss ? datos.oss.clase : '';
  if (datos.oss) f.oss_pais.value = datos.oss.pais;
  f.querySelector('[data-oss]').hidden = !f.oss.value;
  // lo escrito se guarda tal cual (texto, «1.000,00»); un número suelto, a la española y con sus decimales
  const como = (v, minimo) => typeof v === 'number' ? exacto(v, minimo) : String(v ?? '');
  $('lineas').replaceChildren(...((datos.lineas || []).length ? datos.lineas : [{}]).map(l => linea({ ...l, precio: como(l.precio, 2), cantidad: como(l.cantidad ?? 1, 0) })));
  ponerTipos();
  deOtroPais();
  tipoCambia();
  f.con_iva.checked = Boolean(datos.con_iva);
  conIvaCambia();
  sumar();
}

function editar(como, datos) {
  limpiar();
  editando = como;
  cargar(datos);
  $('cancelar').hidden = false;
  $('cancelar').textContent = 'No cambiarlo';
  if (como.clase === 'presupuesto') {
    $('titulo').textContent = `Cambiar el presupuesto ${como.numero}`;
    $('de_validez').hidden = false;
    $('nueva').validez.value = como.validez || '';
    $('emitirla').textContent = como.facturar ? 'Guardar y facturar' : 'Guardar el presupuesto';
  } else {
    const r = como.r, f = $('nueva');
    $('titulo').textContent = `Cambiar «${r.nombre}»`;
    $('repeticion').hidden = false;
    f.rep_nombre.value = r.nombre;
    f.rep_periodo.value = r.periodo;
    f.rep_desde.value = r.desde;
    f.rep_hasta.value = r.hasta || '';
    f.rep_con_periodo.checked = r.con_periodo;
    conLoPendiente(r.datos.fondos === 'todos');
    $('emitirla').textContent = 'Guardar la que se repite';
  }
  $('presupuestar').hidden = $('repetir').hidden = true;
  $('nueva').scrollIntoView();
}

// Solo a quien lleva provisiones o suplidos se le pregunta si las que se repiten los llevan
function conLoPendiente(si) {
  const i = $('nueva').rep_con_fondos;
  i.checked = si;
  i.closest('label').hidden = !si && !d.fondos.filas.length;
}

async function guardarEditando() {
  const f = $('nueva'), de = editando;
  let bien;
  if (editando.clase === 'presupuesto') {
    bien = await hacer('presupuesto', { numero: editando.numero || '', visto: editando.visto, factura: datosFactura(), validez: f.validez.value },
      editando.numero ? `Guardado el presupuesto ${editando.numero}.` : 'Guardado el presupuesto {n}.');
  } else {
    bien = await hacer('recurrente', { id: editando.id ?? null, visto: editando.visto, nombre: f.rep_nombre.value,
      factura: { ...datosFactura(), ...(f.rep_con_fondos.checked ? { fondos: 'todos' } : {}) }, periodo: f.rep_periodo.value,
      desde: f.rep_desde.value, hasta: f.rep_hasta.value, con_periodo: f.rep_con_periodo.checked, activa: true }, 'Guardada: sale en «Por emitir» cuando toca.');
  }
  if (!bien) return false;
  if (de.numero || de.r) volverAlBorrador();
  else sinBorrador();
  if (de.facturar) $('presupuestos').querySelector(`[data-cual="${de.numero}"] [data-facturar="${de.facturar}"]`)?.click();  // ya tiene lo que le faltaba
  return true;
}

$('presupuestar').onclick = () => {  // nuevo presupuesto con lo escrito
  const datos = datosFactura();
  editando = { clase: 'presupuesto', numero: '' };
  $('de_validez').hidden = false;
  $('titulo').textContent = 'Nuevo presupuesto';
  $('emitirla').textContent = 'Guardar el presupuesto';
  $('cancelar').hidden = false;
  $('cancelar').textContent = 'No guardarlo';
  $('presupuestar').hidden = $('repetir').hidden = true;
  cargar(datos);
};
$('repetir').onclick = () => {
  const datos = datosFactura(), f = $('nueva');
  editando = { clase: 'recurrente', id: null };
  $('repeticion').hidden = false;
  conLoPendiente(false);
  f.rep_desde.value = elDia();
  f.rep_nombre.value = f.nombre.value ? `${(datos.lineas[0] || {}).concepto || 'Factura'} de ${f.nombre.value}` : ((datos.lineas[0] || {}).concepto || '');
  $('titulo').textContent = 'Nueva factura que se repite';
  $('emitirla').textContent = 'Guardar la que se repite';
  $('cancelar').hidden = false;
  $('cancelar').textContent = 'No guardarla';
  $('presupuestar').hidden = $('repetir').hidden = true;
  cargar(datos);
};

function pintarPresupuestos() {
  const boton = (texto, accion) => { const b = nodo('button', texto, 'usar'); b.type = 'button'; b.onclick = accion; return b; };
  const hoy = elDia();
  const tabla = (cols, filas) => {
    const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
    cab.append(...cols.map(x => nodo('th', x)));
    b.append(...filas);
    t.append(nodo('thead'), b);
    t.tHead.append(cab);
    return t;
  };
  // por emitir
  const toca = d.por_emitir || [];
  $('toca').hidden = !toca.length;
  $('por_emitir').replaceChildren(tabla(['Factura', 'Periodo', 'Total', ''], toca.map(x => {
    const tr = nodo('tr'), acc = nodo('td');
    if (x.falta) acc.append(nodo('span', x.falta, 'tenue'));
    else acc.append(queEmite('Emitir', 'recurrentes-emitir', { cuales: [[x.id, x.periodo]], visto: { [x.id]: x.marca } }, `Emitida la de ${x.texto}.`));
    tr.append(nodo('td', x.nombre), nodo('td', x.texto), x.total === null ? nodo('td', '') : totalDe({ ...x, fondos: x.a_pagar !== undefined }), acc);
    return tr;
  })));
  const buenas = toca.filter(x => !x.falta), todas = $('emitir_todas');
  todas.hidden = buenas.length < 2;
  todas.dataset.seguro = '';
  todas.textContent = `Emitir las ${buenas.length}: ${euros(buenas.reduce((s, x) => s + x.total, 0))} €`;
  // presupuestos
  const ps = d.presupuestos || [];
  if (ps.length || (d.recurrentes || []).length) $('emitir').classList.add('todo');  // en paso a paso no se esconde lo que ya tiene algo
  $('presupuestos').replaceChildren(ps.length ? tabla(['Número', 'Fecha', 'Cliente', 'Total', 'Estado', ''], ps.map(x => {
    const tr = nodo('tr'), acc = nodo('td'), pdf = nodo('a', 'PDF');
    tr.dataset.cual = x.numero;
    pdf.href = `/api/emitir/presupuesto/${x.numero}`;
    pdf.download = `${x.numero}.pdf`;
    acc.append(pdf);
    if (x.estado !== 'facturado') {
      acc.append(' ', boton('Cambiar', () => editar({ clase: 'presupuesto', numero: x.numero, visto: x.marca, validez: x.validez }, x.datos)));
      if (x.estado !== 'aceptado') acc.append(' ', boton('Aceptado', () => hacer('presupuesto-estado', { numero: x.numero, visto: x.marca, estado: 'aceptado' }, `${x.numero}: aceptado.`)));
      if (x.estado !== 'rechazado') acc.append(' ', boton('Rechazado', () => hacer('presupuesto-estado', { numero: x.numero, visto: x.marca, estado: 'rechazado' }, `${x.numero}: rechazado.`)));
      if (x.estado !== 'rechazado') {
        // a un presupuesto le puede faltar algo que la factura sí pide (el NIF, el domicilio): se abre para escribirlo, y se factura al guardarlo
        const facturar = (texto, con, hecho) => {
          const b = x.falta ? boton(texto, () => {
            editar({ clase: 'presupuesto', numero: x.numero, visto: x.marca, validez: x.validez, facturar: con ? 'fondos' : 'solo' }, x.datos);
            aLoQueFalta();
            avisar(x.falta);
          }) : queEmite(texto, 'presupuesto-facturar', { numero: x.numero, visto: x.marca, ...(con ? { con_fondos: true } : {}) }, hecho);
          b.dataset.facturar = con ? 'fondos' : 'solo';
          return b;
        };
        acc.append(' ', facturar(x.total === null ? 'Facturar' : `Facturar ${euros(x.total)} €`, false, 'Facturado: emitida la {n}.'));
        const suyo = pendienteDe(nifLimpio((x.datos.cliente || {}).nif));
        if (suyo.length && x.datos.tipo !== 'F2') {
          const b = facturar('Facturar con lo pendiente', true, 'Facturado, con lo que tenía pendiente: emitida la {n}.');
          b.title = suyo.map(dichoFondo).join('\n');
          acc.append(' ', b);
        }
      }
      const borrar = boton('Borrar', async () => {
        if (borrar.dataset.seguro !== '1') { borrar.dataset.seguro = '1'; borrar.textContent = 'Pulsa otra vez para borrar'; return; }
        await hacer('presupuesto-borrar', { numero: x.numero, visto: x.marca }, `Borrado el ${x.numero}.`);
      });
      acc.append(' ', borrar);
    }
    const estado = x.estado === 'facturado' ? `Facturado (${x.factura})` : { pendiente: 'Pendiente', aceptado: 'Aceptado', rechazado: 'Rechazado' }[x.estado]
      + (x.caducado ? ` (pasó el ${fecha(x.validez)})` : x.estado !== 'rechazado' ? ` (vale hasta el ${fecha(x.validez)})` : '');
    tr.append(nodo('td', x.numero), nodo('td', fecha(x.fecha)), nodo('td', x.cliente || '—'), nodo('td', x.total === null ? '' : euros(x.total), 'num'), nodo('td', estado), acc);
    return tr;
  })) : nodo('p', 'Ninguno: escribe la factura arriba y «Guardar como presupuesto».'));
  // las que se repiten
  const rs = d.recurrentes || [];
  const CADA = { mensual: 'cada mes', trimestral: 'cada trimestre', anual: 'cada año' };
  $('recurrentes').replaceChildren(rs.length ? tabla(['Nombre', 'Cada cuánto', 'Desde', 'Emitidas', ''], rs.map(r => {
    const tr = nodo('tr'), acc = nodo('td');
    if (r.activa) {
      acc.append(boton('Cambiar', () => editar({ clase: 'recurrente', id: r.id, visto: r.marca, r }, r.datos)), ' ');
      const quitar = boton('Quitar', async () => {
        if (quitar.dataset.seguro !== '1') { quitar.dataset.seguro = '1'; quitar.textContent = 'Pulsa otra vez para quitarla'; return; }
        await hacer('recurrente-quitar', { id: r.id, visto: r.marca }, `Quitada «${r.nombre}».`);
      });
      acc.append(quitar);
    }
    tr.append(nodo('td', r.nombre + (r.activa ? '' : ' (ya no se emite)')), nodo('td', CADA[r.periodo]), nodo('td', fecha(r.desde) + (r.hasta ? ` a ${fecha(r.hasta)}` : '')),
      nodo('td', String(Object.keys(r.emitidas).length)), acc);
    return tr;
  })) : nodo('p', 'Ninguna: escribe la factura arriba y «Que se repita cada mes…».'));
}

// Provisiones de fondos y suplidos (`fondos.ver`): lo pendiente de cada cliente, lo que en el banco se ha dicho que es uno y falta por apuntar, y el
// libro del año
let todosLosFondos = false, corrige = null;  // corrige: el que se está corrigiendo
function pintarFondos() {
  const { filas, sin_apuntar, años } = d.fondos, caja = $('de_fondos'), quedan = filas.filter(x => x.queda > 0), cerrados = filas.length - quedan.length;
  const boton = (texto, accion) => { const b = nodo('button', texto, 'usar'); b.type = 'button'; b.onclick = accion; return b; };
  if (filas.length || sin_apuntar.length) $('emitir').classList.add('todo');
  if (!$('fondo').medio.options.length) $('fondo').medio.append(...d.fondos.medios.map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
  const suma = clase => quedan.filter(x => x.clase === clase).reduce((s, x) => s + x.queda, 0), suplidos = suma('suplido'), provision = suma('provision');
  const p = nodo('p', !filas.length ? '' : !quedan.length ? 'No queda nada pendiente.' : [suplidos && `Has pagado por tus clientes ${euros(suplidos)} € que aún no están en ninguna factura.`,
    provision && `De lo que te han adelantado quedan ${euros(provision)} €.`].filter(Boolean).join(' '));
  caja.replaceChildren(p);
  if (sin_apuntar.length) {
    const ul = nodo('ul');
    ul.append(...sin_apuntar.map(x => {
      const li = nodo('li', `${fecha(x.fecha)}: ${x.texto || 'sin concepto'}, ${euros(x.importe)} € `);
      li.append(boton('Decir de qué cliente es', () => abrirFondo({ clase: x.clase, fecha: x.fecha, importe: euros(x.importe), medio: 'banco' })));
      return li;
    }));
    caja.append(nodo('p', `En el banco ${sin_apuntar.length === 1 ? 'hay un movimiento de estos sin apuntar' : `hay ${sin_apuntar.length} movimientos de estos sin apuntar`}:`), ul);
  }
  const nuevo = nodo('p');
  nuevo.append(boton('Apuntar uno', () => abrirFondo({ clase: 'suplido', fecha: elDia(), medio: 'banco' })));
  for (const a of años) nuevo.append(' ', Object.assign(nodo('a', `Libro de ${a} (Excel)`), { href: `/api/emitir/fondos/${a}.xlsx`, download: `Provisiones y suplidos ${a}.xlsx` }));
  caja.append(nuevo);
  if (cerrados) {
    const l = nodo('label', undefined, 'marca'), i = nodo('input');
    i.type = 'checkbox';
    i.checked = todosLosFondos;
    i.onchange = () => { todosLosFondos = i.checked; pintarFondos(); };
    l.append(i, `Ver también ${cerrados === 1 ? 'el que ya está cerrado' : `los ${cerrados} que ya están cerrados`}`);
    caja.append(l);
  }
  const vistos = todosLosFondos ? filas : quedan;
  if (!vistos.length) return;
  const tabla = nodo('div', undefined, 'tabla'), t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  const conFactura = vistos.some(x => x.facturas.length || x.fin), columnas = ['Fecha', 'Qué', 'Cliente', 'Importe', 'Queda', ...(conFactura ? ['Dónde va'] : []), ''];
  cab.append(...columnas.map(x => nodo('th', x)));
  for (const x of vistos) {
    const tr = nodo('tr'), acc = nodo('td'), va = [...x.facturas, ...(x.fin ? [x.clase === 'suplido' ? `cobrado sin factura el ${fecha(x.fin)}` : `devuelto el ${fecha(x.fin)}`] : [])];
    if (x.queda > 0) acc.append(boton(x.clase === 'suplido' ? 'Cobrado sin factura…' : 'Devolver lo que queda…', () => cerrarFondo(tr, x)), ' ');
    if (!x.fin && (!x.facturas.length || x.clase === 'suplido')) acc.append(boton('Corregir', () => corregirFondo(x)), ' ');
    if (x.fin) acc.append(boton('Deshacer', () => hacer('fondo-reabrir', { id: x.id }, 'Vuelve a estar pendiente.')), ' ');
    if (!x.facturas.length) {
      const q = boton('Quitar', async () => {
        if (q.dataset.seguro !== '1') { q.dataset.seguro = '1'; q.textContent = 'Pulsa otra vez para quitarlo'; return; }
        await hacer('fondo-quitar', { id: x.id, visto: x.marca }, 'Quitado.');
      });
      acc.append(q);
    }
    tr.append(nodo('td', fecha(x.fecha)), nodo('td', x.clase === 'suplido' ? `Suplido: ${x.dicho}` : `Provisión de fondos${x.concepto ? `: ${x.concepto}` : ''}`), nodo('td', x.nombre),
      nodo('td', euros(x.importe), 'num'), nodo('td', x.queda ? euros(x.queda) : '', 'num'), ...(conFactura ? [nodo('td', va.join(', '))] : []), acc);
    b.append(tr);
  }
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  tabla.append(t);
  caja.append(tabla);
}

function abrirFondo(datos, x = null) {
  const f = $('fondo');
  corrige = x;
  f.reset();
  puestos.fondo = {};
  for (const k of ['clase', 'fecha', 'importe', 'medio', 'nombre', 'nif', 'concepto', 'tercero', 'nif_tercero']) if (datos[k]) f[k].value = datos[k];
  // lo que ya va en una factura no se cambia: solo a quién se pagó y cómo, que es lo del libro
  for (const k of ['clase', 'fecha', 'importe', 'nombre', 'nif', 'concepto']) f[k].disabled = Boolean(x && x.facturas.length);
  $('fondo_si').textContent = x ? 'Guardar' : 'Apuntar';
  f.hidden = false;
  recienPintado(f.querySelectorAll('input, select'));
  claseDeFondo();
  f.scrollIntoView({ block: 'center' });
  f[x ? 'concepto' : datos.importe ? 'nombre' : 'importe'].focus();
}
const corregirFondo = x => abrirFondo({ ...x, importe: euros(x.importe) }, x);
function otroFondo() {  // el que se está corrigiendo lo ha cambiado otra persona
  const x = corrige && d.fondos.filas.find(y => y.id === corrige.id);
  if (x) conLoDeAhora($('fondo').querySelectorAll('input, select'), () => corregirFondo(x));
}
const claseDeFondo = () => { for (const l of $('fondo').querySelectorAll('[data-suplido]')) l.hidden = $('fondo').clase.value !== 'suplido'; };

// Lo que queda se acaba sin factura: el día y cómo
function cerrarFondo(tr, x) {
  if (tr.nextElementSibling && tr.nextElementSibling.classList.contains('cerrar')) return tr.nextElementSibling.remove();
  const fila = nodo('tr', undefined, 'cerrar'), td = nodo('td'), dia = nodo('input'), medio = nodo('select'), si = nodo('button', 'Apuntarlo', 'usar');
  td.colSpan = tr.children.length;
  dia.type = 'date';
  dia.value = elDia();
  dia.setAttribute('aria-label', 'Qué día');
  medio.append(...d.fondos.medios.map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
  medio.setAttribute('aria-label', 'Cómo');
  si.type = 'button';
  si.onclick = () => hacer('fondo-cerrar', { id: x.id, visto: x.marca, fecha: dia.value, medio: medio.value }, x.clase === 'suplido' ? 'Apuntado: cobrado sin factura.' : 'Apuntado: devuelto al cliente.');
  const linea = nodo('div', undefined, 'apuntar');
  linea.append(nodo('span', x.clase === 'suplido' ? `${x.nombre} te ha pagado ${euros(x.queda)} € con un recibo, sin factura, el ` : `Le has devuelto ${euros(x.queda)} € a ${x.nombre} el `), dia, medio, si);
  td.append(linea);
  fila.append(td);
  tr.after(fila);
}

$('fondo').addEventListener('input', e => { if (e.target.name === 'clase') claseDeFondo(); });
$('fondo').addEventListener('change', e => { if (e.target.name === 'nombre' || e.target.name === 'nif') ponerCliente($('fondo'), e.target.name); });
$('fondo').addEventListener('focusout', e => { if (e.target.name === 'importe') escribirImporte(e.target); });
$('fondo').addEventListener('submit', async e => {
  e.preventDefault();
  const f = $('fondo'), datos = Object.fromEntries(['clase', 'fecha', 'importe', 'medio', 'nombre', 'nif', 'concepto', 'tercero', 'nif_tercero'].map(k => [k, f[k].value.trim()]));
  if (await hacer('fondo', { ...(corrige ? { id: corrige.id, visto: corrige.marca } : {}), fondo: datos }, corrige ? 'Guardado.' : 'Apuntado.')) f.hidden = true;
});
$('fondo_no').onclick = () => { $('fondo').hidden = true; };

// El recibo de una compra a un agricultor o a un ganadero en su régimen especial (`agrarios`): no hace factura quien vende, sino recibo quien compra
let reciboDe = null;  // el que se rectifica
const claseDe = clave => d.recibos.clases.find(c => c.clave === clave) || d.recibos.clases[0];

// Lo que se ve antes de hacerlo, con las cuentas de `agrarios.calcular`: la compensación sobre el precio, y la retención sobre los dos
function cuentasRecibo(lineas, tipo, pct) {
  const importes = lineas.map(l => centimos((cantidad(l.cantidad || '1', 8) || 0) * (cantidad(l.precio, 8) || 0)));
  const base = importes.reduce((s, n) => centimos(s + n), 0), compensacion = centimos(base * tipo / 100), total = centimos(base + compensacion);
  const retenido = centimos(total * pct / 100);
  return { importes, base, compensacion, total, retenido, pagar: centimos(total - retenido) };
}

function lineaRecibo(l = {}) {
  const tr = nodo('tr'), quitar = nodo('button', '×'), q = nodo('td');
  for (const [k, valor, modo] of [['concepto', l.concepto], ['cantidad', l.cantidad ?? '1', 'decimal'], ['precio', l.precio, 'decimal']]) {
    const td = nodo('td'), i = nodo('input');
    i.dataset.k = k;
    i.value = valor ?? '';
    if (modo) i.inputMode = modo;
    td.append(i);
    tr.append(td);
  }
  quitar.type = 'button';
  quitar.setAttribute('aria-label', 'Quitar línea');
  quitar.onclick = () => { tr.remove(); sumarRecibo(); };
  q.append(quitar);
  tr.append(nodo('td', '', 'num'), q);
  return tr;
}
const leerRecibo = () => [...$('lineas_recibo').children].map(tr => Object.fromEntries([...tr.querySelectorAll('[data-k]')].map(i => [i.dataset.k, i.value.trim()])));

function sumarRecibo() {
  const f = $('recibo'), lineas = leerRecibo(), r = cuentasRecibo(lineas, claseDe(f.clase.value).tipo, Number(f.retencion.value));
  [...$('lineas_recibo').children].forEach((tr, i) => { tr.querySelector('.num').textContent = lineas[i].precio ? euros(r.importes[i]) : ''; });
  $('total_recibo').replaceChildren(`${euros(r.pagar)} € `, nodo('span', `a pagar: ${euros(r.base)} € y ${euros(r.compensacion)} € de compensación${r.retenido ? `, menos ${euros(r.retenido)} € de retención` : ''}`));
}

// A una persona o a una comunidad de bienes se le retiene según lo que vende; a una sociedad, no. Lo que se elige a mano se queda
function ponerRetencion() {
  const f = $('recibo');
  if (!f.retencion.dataset.mano) f.retencion.value = /^[0-9XYZKLMEJ]/.test(nifLimpio(f.nif.value) || '0') ? claseDe(f.clase.value).retencion : 0;
}

function abrirRecibo(x = null) {
  const f = $('recibo');
  reciboDe = x;
  f.reset();
  delete f.retencion.dataset.mano;
  f.fecha.value = f.entrega.value = elDia();
  if (x) {
    for (const k of ['nombre', 'nif', 'direccion']) f[k].value = x.vendedor[k];
    f.clase.value = x.clase;
    f.lugar.value = x.lugar;
    f.retencion.value = x.retencion.tipo;
    f.retencion.dataset.mano = '1';
  } else ponerRetencion();
  for (const k of ['nombre', 'nif', 'clase']) f[k].disabled = Boolean(x);
  $('recibo_rectifica').hidden = !x;
  $('recibo_rectifica').textContent = x ? `Rectifica el ${x.numserie}. Escribe solo lo que cambia: en negativo lo que se devuelve o se pagó de más.` : '';
  $('lineas_recibo').replaceChildren(...(x ? x.lineas.map(l => lineaRecibo({ concepto: l.concepto, cantidad: exacto(l.cantidad, 0), precio: exacto(-l.precio) })) : [lineaRecibo()]));
  $('recibo_si').textContent = x ? 'Hacer el que lo rectifica' : 'Hacer el recibo';
  f.hidden = false;
  sumarRecibo();
  f.scrollIntoView({ block: 'center' });
  (x ? $('lineas_recibo').querySelector('[data-k="precio"]') : f.nombre).focus();
}

function pintarRecibos() {
  const { filas, vendedores, falta, no_toca, clases } = d.recibos, caja = $('de_recibos'), f = $('recibo'), titulo = $('recibos');
  const boton = (texto, accion) => { const b = nodo('button', texto, 'usar'); b.type = 'button'; b.onclick = accion; return b; };
  for (const e of [titulo, titulo.nextElementSibling, caja]) e.hidden = Boolean(no_toca) && !filas.length;
  if (filas.length) $('emitir').classList.add('todo');
  if (!f.clase.options.length) f.clase.append(...clases.map(c => { const o = nodo('option', `${c.texto} (${String(c.tipo).replace('.', ',')} %)`); o.value = c.clave; return o; }));
  let lista = $('vendedores-lista');
  if (!lista) { lista = nodo('datalist'); lista.id = 'vendedores-lista'; document.body.append(lista); }
  lista.replaceChildren(...vendedores.map(v => { const o = nodo('option'); o.value = v.nombre; o.label = v.nif; return o; }));
  const p = nodo('p', no_toca ? `${no_toca}.` : undefined), nuevo = boton('Hacer un recibo', () => abrirRecibo());
  nuevo.disabled = falta.length > 0;
  if (!no_toca) p.append(nuevo, falta.join(' '));
  caja.replaceChildren(p);
  if (!filas.length) return;
  const tabla = nodo('div', undefined, 'tabla'), t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...['Número', 'Fecha', 'Quien vende', 'Qué', 'Total', 'A pagar', ''].map(x => nodo('th', x)));
  for (const x of filas) {
    const tr = nodo('tr'), acc = nodo('td'), que = nodo('td', [...new Set(x.lineas.map(l => l.concepto))].join('; '));
    acc.append(Object.assign(nodo('a', 'PDF'), { href: `/api/emitir/recibo/${x.numserie}`, download: `Recibo ${x.numserie}.pdf` }));
    if (x.anulado) que.append(nodo('small', ` Anulado el ${fecha(x.anulado)}.`));
    else {
      const n = boton('Anular', async () => {
        if (!segura(n, 'Pulsa otra vez para anularlo')) return;
        await hacer('recibo-anular', { numserie: x.numserie }, `Anulado el ${x.numserie}: su compra queda apartada en «Facturas».`);
      });
      acc.append(' ', ...(no_toca ? [] : [boton('Rectificar', () => abrirRecibo(x)), ' ']), n);
    }
    if (x.rectifica) que.append(nodo('small', ` Rectifica el ${x.rectifica}.`));
    if (x.aviso) que.append(nodo('small', ` ${x.aviso}`));
    tr.append(nodo('td', x.numserie), nodo('td', fecha(x.fecha)), nodo('td', x.vendedor.nombre), que, nodo('td', euros(x.total), 'num'), nodo('td', euros(x.a_pagar), 'num'), acc);
    b.append(tr);
  }
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  tabla.append(t);
  caja.append(tabla);
}

$('recibo').addEventListener('input', e => {
  const f = $('recibo');
  if (e.target === f.retencion) f.retencion.dataset.mano = '1';
  if (e.target === f.nif || e.target === f.clase) ponerRetencion();
  sumarRecibo();
});
$('recibo').addEventListener('change', e => {  // quien ya tiene un recibo se elige por su nombre o su NIF, y lo demás sale como en el último
  const f = $('recibo'), v = e.target.value.trim();
  if (e.target !== f.nombre && e.target !== f.nif || !v) return;
  const c = d.recibos.vendedores.find(x => e.target === f.nif ? x.nif === nifLimpio(v) : x.nombre.toLowerCase() === v.toLowerCase());
  if (!c) return;
  f.nif.value = c.nif;
  for (const k of ['nombre', 'direccion', 'lugar']) if (!f[k].value.trim()) f[k].value = c[k];
  f.clase.value = c.clase;
  f.retencion.value = c.retencion;
  sumarRecibo();
});
$('recibo').addEventListener('focusout', e => { if (e.target.dataset.k === 'precio') escribirImporte(e.target, 8); });
$('recibo').addEventListener('submit', async e => {
  e.preventDefault();
  const f = $('recibo'), datos = { vendedor: { nombre: f.nombre.value, nif: f.nif.value, direccion: f.direccion.value }, lineas: leerRecibo(),
    ...Object.fromEntries(['clase', 'lugar', 'entrega', 'fecha', 'retencion'].map(k => [k, f[k].value])), ...(reciboDe ? { rectifica: reciboDe.numserie } : {}) };
  $('recibo_si').disabled = true;
  const bien = await hacer('recibo', { recibo: datos }, 'Hecho el {n}: imprímelo dos veces, que lo firme quien vende, y guarda tú el original.');
  $('recibo_si').disabled = false;
  if (bien) f.hidden = true;
});
$('recibo_no').onclick = () => { $('recibo').hidden = true; };
$('otra_recibo').onclick = () => { $('lineas_recibo').append(lineaRecibo()); sumarRecibo(); };
$('emitir_todas').onclick = async () => {  // varias de golpe: siempre pide otra pulsación, y dice lo raro de cada una
  const b = $('emitir_todas'), van = (d.por_emitir || []).filter(x => !x.falta), raro = van.flatMap(x => x.raro.map(r => `${x.nombre}: ${r}`));
  if (d.primera_de_prueba) raro.unshift(d.primera_de_prueba);
  if (!segura(b, `Pulsa otra vez para emitir ${van.length} facturas por ${euros(van.reduce((s, x) => s + x.total, 0))} €`)) {
    if (raro.length) avisar(raro.join(' '));
    return;
  }
  const r = await hacer('recurrentes-emitir', { cuales: van.map(x => [x.id, x.periodo]), visto: Object.fromEntries(van.map(x => [x.id, x.marca])), seguro: true }, 'Emitidas las que tocaban.');
  if (r) enseñarHechas(r.hecho.map(x => x[2]));
};
$('desbloquear').onclick = async () => {
  const c = $('ajustes').contrasena;
  await guardando;  // si se acaba de escribir dónde está el certificado
  await hacer('desbloquear', { contraseña: c.value }, 'Desbloqueado: lo pendiente se enviará solo.');
  c.value = '';
};
$('enviar_ya').onclick = () => hacer('enviar', {}, 'Enviado: mira el estado en la lista.');
$('bloquear').onclick = () => hacer('bloquear', {}, 'Bloqueado: no se envía nada.');
setInterval(async () => {  // para ver cómo van los envíos que hace solo (no con algo a medio escribir debajo de una factura)
  if (document.hidden || !d || !d.envio.desbloqueado || document.querySelector('#emitidas td[colspan], #de_fondos td[colspan]')) return;
  try { d = await pedir('emitir'); pintar(); } catch { /* ya avisará la siguiente acción */ }
}, 10000);
// Un .p12 o un .pfx lleva la clave dentro; solo un certificado en PEM la tiene en otro fichero
function conSuClave() {
  const a = $('ajustes'), cual = a.certificado.value.trim().replace(/["'”»]+$/, '');
  $('su_clave').hidden = !a.clave.value && (!cual || /\.(p12|pfx)$/i.test(cual));
}
$('ajustes').certificado.addEventListener('input', conSuClave);
const AL_ACABAR = ['certificado', 'clave', 'iban', 'plazo'];  // se comprueban al guardarlos: a medio escribir no estarían bien
// Solo lo que se ha cambiado: si algo no se admite, lo demás se guarda igual, y otra pestaña abierta no pisa lo que se cambió en esta. De una en una: con dos a la vez, la
// respuesta de la primera traía lo de antes de la segunda
let guardando = Promise.resolve();
function guardarAjuste(i) {
  const valor = i.type === 'checkbox' ? i.checked : i.value.trim();
  clearTimeout(i.espera);
  i.espera = 0;
  guardando = guardando.then(async () => {
    const bien = await hacer('ajustes', { ajustes: { [i.name]: valor } }, 'Guardado.');
    if (!bien && i.name === 'entorno') i.value = d.ajustes.entorno;  // una lista no puede quedarse en lo que no se ha guardado; lo escrito se deja, para corregirlo
  });
}
$('ajustes').addEventListener('input', e => {
  const i = e.target;
  if (i.name === 'contrasena' || AL_ACABAR.includes(i.name)) return;
  clearTimeout(i.espera);  // cada casilla, su espera
  i.espera = setTimeout(() => guardarAjuste(i), 600);
});
// al salir de la casilla, ya: si se iba a otra cosa antes de guardarse, al pintar la página volvía lo de antes
$('ajustes').addEventListener('change', e => { if (AL_ACABAR.includes(e.target.name) || e.target.espera) guardarAjuste(e.target); });
$('ajustes').addEventListener('submit', e => e.preventDefault());

const APARTE = ['#fondos', '#recibos'], irAparte = () => { $('emitir').classList.add('todo'); $(location.hash.slice(1)).scrollIntoView(); };
$('busca').addEventListener('input', pintarEmitidas);
$('año').addEventListener('change', pintarEmitidas);
$('ver_todas').onclick = () => { verTodas = true; pintarEmitidas(); };
// Una factura o un presupuesto, desde «Buscar» (`/emitir#F2026-00010`): a la vista, aunque no sea de los últimos
function irAEsa() {
  if (!/^#[A-Z]{1,2}20\d\d-\d{5}$/.test(location.hash)) return false;
  verTodas = true;
  soloDeben = false;
  $('busca').value = $('año').value = '';
  pintar();
  irACasilla(location.hash.slice(1));
  return true;
}
addEventListener('hashchange', () => {
  if (d && irAEsa()) return;
  if (APARTE.includes(location.hash) && d) return irAparte();
  if (location.hash !== '#cobros' || !d) return;
  soloDeben = true;
  pintar();
  $('cobros').scrollIntoView();
});

(async () => {
  try {
    [d] = await Promise.all([pedir('emitir'), perfil()]);  // el nivel dice con qué palabras van los motivos de no llevar IVA
    if (LLANOS.includes(document.documentElement.dataset.nivel)) decirLlano($('nueva'));
    pintar();
    volverAlBorrador();
    irAEsa();
    if (soloDeben) $('cobros').scrollIntoView();
    if (APARTE.includes(location.hash)) irAparte();
  } catch (e) {
    avisar(e.message);
  }
})();
