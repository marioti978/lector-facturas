'use strict';
// «El despacho» (`/despacho`): las personas que trabajan en él, sus clientes, la marca que ven en su portal y la carpeta del propio despacho. Lo cambia un titular o, mientras no
// haya personas, cualquiera. Es otra página de la puerta: quién está delante, elegir una carpeta y mandar los cambios son de `lanzador.js`, que se carga después.

const boton = (texto, hacer, clase = 'usar') => Object.assign(nodo('button', texto, clase), { type: 'button', onclick: hacer });
const seguidos = xs => xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} y ${xs.at(-1)}`;
const llamado = c => c.nombre || c.clave;

// `p`: lo que sabe la puerta. Sin haber dicho quién es, solo está la pregunta
async function verDespacho(p) {
  const caja = $('sec-despacho');
  document.title = 'El despacho';
  caja.hidden = p.usuarios.length > 0 && !p.persona;
  if (caja.hidden) return;
  try {
    const r = await fetch('/api/despacho?usuario=' + encodeURIComponent($('usuario').value)), d = await r.json();
    if (!r.ok) throw new Error(d.error);
    $('sec-crear').hidden = d.hay;
    $('sec-crear').querySelector('details').open = !d.hay;
    pintarDespacho(d.hay ? d : null);
  } catch (e) {
    caja.replaceChildren(alaPuerta(), nodo('p', e instanceof TypeError ? 'El programa no responde. Comprueba que sigue abierto.' : e.message));
  }
}
function alaPuerta() {
  const p = nodo('p'), a = nodo('a', '← Los clientes');
  a.href = '/';
  p.append(a);
  return p;
}

// Lo que se guarda aquí, y la página como queda. `dicho`: lo que se dice si ha ido bien, o cómo sacarlo de lo que contesta el programa
async function guardarDespacho(que, cuerpo, dicho) {
  const r = await cambiarDespacho(que, cuerpo);
  if (!r) return null;
  await cargar();
  avisar(typeof dicho === 'function' ? dicho(r) : dicho);
  return r;
}

function pintarDespacho(d) {
  const titulo = nodo('h1', d?.marca.nombre || 'El despacho');
  $('sec-despacho').replaceChildren(alaPuerta(), ...(d ? [titulo, ...lasPersonas(d), ...losClientes(d), ...laMarca(d), ...laPropia(d)] : []));
}

// Antes de quitar algo, lo que pasa con ello. La respuesta sale donde se ha pulsado: un doble clic no la da
function preguntar(li, textos, si, hacer) {
  li.querySelector('.confirmar')?.remove();
  const caja = nodo('div', undefined, 'confirmar'), botones = nodo('p');
  const cerrar = () => { caja.remove(); li.querySelector('button')?.focus(); };
  botones.append(reciente(boton(si, hacer, 'principal')), ' ', boton('Dejarlo como está', cerrar));
  caja.setAttribute('role', 'group');
  caja.setAttribute('aria-label', textos[0]);
  caja.tabIndex = -1;
  caja.append(...textos.map(t => nodo('p', t)), botones);
  li.append(caja);
  caja.focus();
}

// --- Las personas ---

function lasPersonas(d) {
  const ul = nodo('ul', undefined, 'abrir-lista'), nuevas = nodo('div'), papel = u => (d.papeles.find(p => p.clave === u.rol)?.texto || u.rol).split(':')[0], de = u => u.clientes.map(c => llamado(d.clientes.find(x => x.clave === c) || { clave: c }));
  ul.append(...d.personas.map(u => {
    const li = nodo('li'), botones = nodo('span', undefined, 'botones');
    const lleva = u.rol === 'titular' ? 'todos los clientes, y el despacho' : !u.clientes.length ? 'todavía no lleva ningún cliente' : de(u).length > 6 ? `lleva ${u.clientes.length} clientes` : `lleva ${seguidos(de(u))}`;
    botones.append(boton('Cambiar', () => { li.querySelector('form')?.remove(); li.append(fichaDePersona(d, u)); li.querySelector('form input').focus(); }), ' ', boton('Quitar', () => preguntar(li, alQuitarPersona(d, u), `Quitar a ${llamado(u)}`,
      () => guardarDespacho('persona-baja', { clave: u.clave }, `${llamado(u)} ya no está en el despacho.`))));
    li.append(nodo('b', llamado(u) + (u.clave === d.persona ? ' (tú)' : '')), nodo('span', `${papel(u)}: ${lleva}`, 'tenue'), botones);
    return li;
  }));
  nuevas.append(boton(d.personas.length ? 'Añadir a otra persona' : 'Añadir a la primera persona', () => { nuevas.replaceChildren(fichaDePersona(d)); nuevas.querySelector('input').focus(); }));
  return [nodo('h2', 'Las personas'), nodo('p', d.personas.length ? 'Cada una entra diciendo quién es, ve sus clientes y lo que hace queda a su nombre. Si le cambias el papel o los clientes, le vale al momento, también en lo que tenga abierto.'
    : 'Si trabajáis varios, pon aquí a cada uno: entra diciendo quién es, ve sus clientes y lo que hace queda a su nombre. Si lo llevas todo tú, no hace falta.', 'tenue'), ul, nuevas];
}

function alQuitarPersona(d, u) {
  const sola = d.personas.length === 1;
  return [`${llamado(u)} no podrá volver a entrar y, en lo que tenga abierto, deja de ver y de guardar desde ahora mismo. Lo que ha hecho sigue a su nombre.`,
    ...(u.rol !== 'titular' && u.clientes.length ? ['Sus clientes siguen en el despacho: los ven los titulares y quien más los lleve.'] : []),
    ...(sola ? ['Es la única persona: sin ninguna, el programa deja de preguntar quién eres, y quien use este ordenador lo ve y lo cambia todo.'] : u.clave === d.persona ? ['Eres tú: después tendrás que entrar como otra persona.'] : [])];
}

function fichaDePersona(d, u) {
  const f = nodo('form', undefined, 'fila-abrir ficha-persona'), nombre = nodo('input'), papel = nodo('select'), suyos = nodo('fieldset', undefined, 'personas'), primera = !d.personas.length;
  const nota = nodo('p', undefined, 'tenue entera');
  Object.assign(nombre, { name: 'nombre', required: true, maxLength: 100, value: u?.nombre || '', autocomplete: 'off' });
  papel.name = 'rol';
  papel.append(...d.papeles.filter(p => !primera || p.clave === 'titular').map(p => Object.assign(nodo('option', p.texto.split(':')[0]), { value: p.clave })));
  papel.value = u?.rol || (primera ? 'titular' : 'contable');
  suyos.append(nodo('legend', '¿Qué clientes lleva?'), ...d.clientes.map(c => {
    const l = nodo('label', undefined, 'marca'), i = nodo('input');
    Object.assign(i, { type: 'checkbox', value: c.clave, checked: Boolean(u?.clientes.includes(c.clave)) });
    l.append(i, ` ${llamado(c)}`);
    return l;
  }), ...(d.clientes.length ? [] : [nodo('p', 'Aún no hay ninguno: al empezarlos o añadirlos se dice quién los lleva.', 'tenue')]));
  const ver = () => {
    const que = d.papeles.find(p => p.clave === papel.value).texto.split(': ')[1];
    suyos.hidden = papel.value === 'titular';
    nota.textContent = primera ? 'La primera es titular: ve y cambia todo, también esta página. Desde que la guardes, el programa pregunta quién eres.' : `${que[0].toUpperCase()}${que.slice(1)}.`;
  };
  papel.onchange = ver;
  ver();
  const etiqueta = (texto, casilla) => { const l = nodo('label', texto); l.append(casilla); return l; }, si = nodo('button', 'Guardar', 'principal');
  si.type = 'submit';
  f.append(etiqueta('Nombre', nombre), etiqueta('Papel', papel), nota, suyos, si, boton('Dejarlo', () => cargar()));
  f.onsubmit = async e => {
    e.preventDefault();
    si.disabled = true;
    const r = await cambiarDespacho('persona', { clave: u?.clave || '', visto: u?.marca, nombre: nombre.value, rol: papel.value, clientes: marcadas(suyos) });
    si.disabled = false;
    if (!r) return;
    if (r.otra) return await cargar(), avisar(r.error);
    if (primera) esAhora(r.clave);  // quien la pone es ella: si no, lo siguiente sería preguntarle quién es
    await cargar(primera ? r.clave : undefined);
    avisar(u ? 'Guardado.' : `${nombre.value.trim()} ya está en el despacho${primera ? ': eres tú. Ahora puedes añadir a las demás' : ''}.`);
  };
  return f;
}

// --- Los clientes ---

function losClientes(d) {
  const ul = nodo('ul', undefined, 'abrir-lista');
  ul.append(...d.clientes.map(c => {
    const li = nodo('li'), quienes = d.personas.filter(u => u.clientes.includes(c.clave)).map(llamado);
    li.append(nodo('b', llamado(c)), nodo('span', c.existe ? c.carpeta : `No se encuentra su carpeta (${c.carpeta}): en la primera página se dice dónde está ahora.`, c.existe ? 'tenue' : 'mal'),
      ...(d.personas.some(u => u.rol !== 'titular') ? [nodo('span', quienes.length ? `Lo ${quienes.length > 1 ? 'llevan' : 'lleva'} ${seguidos(quienes)}.` : 'Solo lo ven los titulares.', 'tenue')] : []),
      boton('Quitar', () => preguntar(li, [`«${llamado(c)}» deja de estar entre los clientes del despacho: ya no sale en la primera página con lo que hay que mirar, quien lo lleva deja de verlo y el enlace de su portal ya no vale.`,
        ...(c.queda ? [c.queda] : []),
        ...(c.honorarios ? ['No se le facturan más honorarios. Lo que deba de antes se sigue viendo, y si vuelve, vuelve con su cuota.'] : []),
        `Su carpeta no se toca: todo lo suyo sigue en ${c.carpeta}, y se puede volver a añadir.`], `Quitar «${llamado(c)}»`, () => guardarDespacho('baja', { clave: c.clave }, `«${llamado(c)}» ya no está en la lista. Su carpeta sigue donde estaba.`))));
    return li;
  }));
  const p = nodo('p', d.clientes.length ? 'Se añaden en ' : 'Todavía no hay ninguno. Se añaden en ', 'tenue'), a = nodo('a', 'la primera página');
  a.href = '/';
  p.append(a, ': al empezar uno nuevo o, si ya lo llevas con este programa, en «Abiertos hace poco».');
  return [nodo('h2', 'Los clientes'), p, ul];
}

// --- Lo que ven los clientes en su portal ---

function laMarca(d) {
  const m = d.marca, f = nodo('form', undefined, 'fila-abrir'), nombre = nodo('input'), color = nodo('input'), suyo = nodo('input'), si = nodo('button', 'Guardar', 'principal'), logo = nodo('p', undefined, 'logo');
  const etiqueta = (texto, casilla, clase) => { const l = nodo('label', undefined, clase); l.append(...(clase ? [casilla, ` ${texto}`] : [texto, casilla])); return l; };
  Object.assign(nombre, { name: 'nombre', maxLength: 80, value: m.nombre });
  Object.assign(color, { type: 'color', name: 'color', value: m.color || '#0b62b8', disabled: !m.color });
  Object.assign(suyo, { type: 'checkbox', checked: Boolean(m.color), onchange: () => { color.disabled = !suyo.checked; } });
  si.type = 'submit';
  f.append(etiqueta('Nombre del despacho', nombre), etiqueta('Con vuestro color', suyo, 'marca'), etiqueta('Color', color), si);
  f.onsubmit = e => {
    e.preventDefault();
    const pone = { nombre: nombre.value, color: suyo.checked ? color.value : '' };
    guardarDespacho('marca', Object.fromEntries(Object.entries(pone).filter(([k, v]) => v !== (m[k] || ''))), r => ['Guardado.', ...r.avisos].join(' '));
  };
  const fichero = nodo('input'), elegirlo = boton(m.logo ? 'Cambiar el logo…' : 'Poner el logo…', () => fichero.click());
  Object.assign(fichero, { type: 'file', accept: 'image/png,image/jpeg', hidden: true });
  fichero.onchange = () => {
    const x = fichero.files[0];
    fichero.value = '';
    if (!x) return;
    if (x.size > 300000) return avisar('El logo pasa de 300 KB: guárdalo más pequeño.');
    guardarDespacho('logo', x, 'Puesto el logo.');
  };
  if (m.logo) logo.append(Object.assign(nodo('img'), { src: `/api/despacho/logo?usuario=${encodeURIComponent(d.persona)}&de=${Date.now()}`, alt: 'El logo del despacho' }), ' ');  // `de`: el nuevo, no el que tenía guardado el navegador
  logo.append(elegirlo, ...(m.logo ? [' ', boton('Quitarlo', () => guardarDespacho('logo', new Blob([]), 'Quitado el logo.'))] : []), fichero);
  return [nodo('h2', 'Cómo os ven los clientes'), nodo('p', 'El nombre, el color y el logo salen en el portal de cada cliente.', 'tenue'), f, logo];
}

// --- La carpeta del propio despacho ---

function laPropia(d) {
  const partes = [nodo('h2', 'La carpeta del propio despacho'), nodo('p', `Las cuentas del despacho van en su carpeta, como las de un cliente más. Desde ella se facturan los honorarios${d.personas.length ? ', y solo la abre un titular' : ''}.`, 'tenue')];
  const buscar = () => elegir(null, { titulo: '¿Cuál es la carpeta del despacho?', desde: d.propia || raiz, hacer: carpeta => guardarDespacho('propia', { carpeta }, 'Hecho: los honorarios se facturan desde ella.') });
  const elegirla = boton(d.propia ? 'Es otra…' : 'Ya se lleva con este programa: elegirla…', buscar);
  if (d.propia) {
    const p = nodo('p');
    p.append(boton(d.propia_nombre || d.propia, () => abrir({ carpeta: d.propia }), 'abrir'), ' ', nodo('span', d.propia_nombre ? d.propia : 'No se encuentra: búscala en «Es otra…».', 'tenue'), ' ', elegirla);
    return [...partes, p];
  }
  const f = nodo('form', undefined, 'fila-abrir'), nombre = nodo('input'), nif = nodo('input'), si = nodo('button', 'Empezarla', 'principal'), donde = nodo('p', undefined, 'tenue entera');
  const etiqueta = (texto, casilla) => { const l = nodo('label', texto); l.append(casilla); return l; }, decir = () => { donde.textContent = nombre.value.trim() && `Se guarda en ${dentroDe(raiz, nombre.value)}`; };
  Object.assign(nombre, { name: 'nombre', required: true, value: d.marca.nombre, oninput: decir });
  Object.assign(nif, { name: 'nif', required: true, spellcheck: false });
  si.type = 'submit';
  decir();
  f.append(etiqueta('Nombre del despacho, como sale en sus facturas', nombre), etiqueta('Su NIF', nif), si, donde);
  f.onsubmit = e => {
    e.preventDefault();
    guardarDespacho('propia', { nueva: true, carpeta: dentroDe(raiz, nombre.value), nombre: nombre.value, nif: nif.value }, 'Hecho. Ábrela para poner tus datos y, en «Honorarios», la cuota de cada cliente.');
  };
  const p = nodo('p');
  p.append(elegirla);
  return [...partes, f, p];
}
