'use strict';
// Para decidir: todo lo que espera a una persona en una sola cola (de `para_decidir.py`). A la izquierda la cola, a la derecha la cosa
// elegida con lo que se propone y por qué. Aceptar va por las mismas rutas que en cada pantalla; nada se decide solo.
let datos = null, filtro = '', elegida = decodeURIComponent(location.hash.slice(1)), soloVer = false;  // #cosa: se llega desde Ctrl + K
let LLANO = false, MODELOS = {};  // el nivel de quien lo abre (`niveles`): cada cosa, con las palabras de su pantalla, y cada modelo, con su nombre de todos los días
let ocupado = false;  // mientras se hace una cosa no se empieza otra: una tecla que se queda pulsada decidía también las siguientes
const DESPACIO = ['apartar', 'presentado'];  // no se hacen con la «A»: apartar tiene su tecla, y marcar algo como presentado se piensa
const GRAVE = { antes: 'Antes de presentar', revisa: 'Revisa', ojo: 'Para saber' };
const valor = v => typeof v === 'number' ? euros(v) : v === null || v === undefined || v === '' ? '(vacío)' : /^\d{4}-\d\d-\d\d$/.test(v) ? fecha(v) : String(v);

const dicho = c => (LLANO && c.llano) || c.titulo;
const rotulo = c => c.rotulo || GRAVE[c.gravedad];  // de un plazo, lo que queda
// En los niveles llanos, lo que se hace con una factura se llama como en su pantalla: allí no hay ningún «Apartar»
const HACER_LLANO = { apartar: 'No es una factura', aprobar: 'Darla por buena con la otra lectura' }, HECHO_LLANO = { apartar: 'Apartada, no era una factura', aprobar: 'Dada por buena' };

function visibles() {
  return datos.cosas.filter(c => !filtro || c.tipo === filtro);
}

function boton(texto, hacer, clase) {
  const b = nodo('button', texto, clase);
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

function filtros() {
  const div = $('filtros'), dentro = div.contains(document.activeElement);
  div.replaceChildren();
  const opciones = [['', 'Todo', datos.cosas.length], ...Object.entries(datos.tipos).map(([k, t]) => [k, t, datos.cuenta[k]]).filter(x => x[2])];
  for (const [k, t, n] of opciones) {
    const b = boton(`${t} ${n}`, () => { filtro = k; pintar(); });
    b.setAttribute('aria-pressed', String(filtro === k));
    div.append(b);
    if (dentro && filtro === k) b.focus();  // se ha pintado de nuevo: con el teclado se perdía el sitio
  }
}

function cola() {
  const ul = $('cola'), dentro = ul.contains(document.activeElement);
  ul.replaceChildren();
  for (const c of visibles()) {
    const li = nodo('li'), b = nodo('button');
    b.type = 'button';
    b.onclick = () => {
      elegida = c.id;
      pintar();
      if (matchMedia(`(max-width: ${760 * tamano}px)`).matches) $('detalle').scrollIntoView({ behavior: 'smooth', block: 'start' });  // en el móvil va debajo
    };
    if (c.id === elegida) li.setAttribute('aria-current', 'true');
    const s = nodo('span', undefined, 's');
    s.append(nodo('span', rotulo(c) + (c.propone && c.propone.propuesta ? ' · agente' : ''), `gravedad g-${c.gravedad}`),
      nodo('span', c.importe ? euros(c.importe) + ' €' : ''));
    b.append(nodo('span', dicho(c), 't'), s);
    li.append(b);
    ul.append(li);
    if (dentro && c.id === elegida) b.focus({ preventScroll: true });
  }
}

function propone(p) {
  const div = nodo('div', undefined, 'propone');
  div.append(nodo('p', p.quien === 'segunda lectura' || p.quien.startsWith('emparejamiento') || p.quien === 'banco' ? `Propone: ${p.quien}` : `Propone el agente (${p.quien.replace(/^agente:/, '')})`, 'quien'),
    nodo('p', p.texto));
  if (p.tipo && !p.tipo.startsWith('factura_')) div.append(detallePropuesta(p));  // de una factura, lo que cambia va debajo
  if (p.cambios.length) {
    const dl = nodo('dl', undefined, 'cambio');
    for (const x of p.cambios) {
      dl.append(nodo('dt', x.campo));
      const a = nodo('dd'), d = nodo('dd');
      a.append(nodo('del', valor(x.antes)));
      d.append(nodo('ins', valor(x.despues)));
      dl.append(a, d);
    }
    div.append(dl);
  }
  if (p.porque.length) {
    const ul = nodo('ul', undefined, 'porque');
    for (const t of p.porque) ul.append(nodo('li', t));
    div.append(ul);
  }
  if (p.avisos && p.avisos.length) {
    const ul = nodo('ul', undefined, 'avisos-propuesta');
    for (const t of p.avisos) ul.append(avisoLi(t.texto || t, 'revisa'));
    div.append(ul);
  }
  return div;
}

let porConfirmar = null;  // la propuesta que se ha querido aceptar y tiene algo que mirar: {id, avisos}

async function hacer(c, a) {
  if (ocupado) return;
  ocupado = true;
  try {
    await hacerla(c, a);
  } finally {
    ocupado = false;
  }
}

async function hacerla(c, a) {
  const rutas = {
    aprobar: ['aprobar', { id: c.objetivo, datos: a.datos }],
    apartar: ['apartar', { id: c.objetivo }],
    casar: ['banco/unir', { id: c.objetivo, facturas: a.datos && a.datos.facturas }],
    cobrar: ['banco/cobrar', { id: c.objetivo, facturas: a.datos && a.datos.facturas, con_diferencia: true }],
    entrada: ['banco/entrada', { id: c.objetivo, clase: a.datos && a.datos.clase }],
    no_lleva: ['banco/no_lleva', { id: c.objetivo, gasto: a.datos && a.datos.gasto }],
    aceptar_propuesta: ['propuestas/aceptar', { id: c.propone && c.propone.propuesta, con_avisos: Boolean(a.con_avisos) }],
    presentado: ['presentado', { ...a.datos, si: true }],
    rechazar_propuesta: ['propuestas/rechazar', { id: c.propone && c.propone.propuesta, nota: $('nota') ? $('nota').value : '' }],
  };
  const [ruta, cuerpo] = rutas[a.accion];
  let r;
  try {
    r = await pedir(ruta, VUELVE[a.accion] ? { ...cuerpo, visto: c.marca || '' } : cuerpo);
  } catch (e) {
    avisar(e.message);
    return;
  }
  if (a.accion === 'aceptar_propuesta' && r.ok && !r.error && !r.hecho) {  // hay algo que mirar: no se ha hecho nada, y se pide confirmarlo como en «Propuestas»
    porConfirmar = { id: c.id, avisos: r.avisos || [] };
    detalle();
    return;
  }
  porConfirmar = null;
  if (r.cambiada || r.cambiado) {  // lo ha decidido otra persona mientras se miraba: se dice, y la cola como está ahora
    await cargar();
    return avisar(r.error);
  }
  if (!r.ok || r.error) {
    const avisos = (r.avisos || []).map(x => x.texto || x).join(' · ');
    avisar(r.error || (avisos ? `No se ha hecho: ${avisos}. Corrígela en «Facturas».` : 'No se ha podido hacer.'));
    return;
  }
  const hecho = `${LLANO && HECHO_LLANO[a.accion] || HECHO[a.accion] || 'Hecho'}: ${dicho(c)}`.replace(/[^.!?…]$/, '$&.');
  if (a.accion === 'presentado') avisar(`${hecho} Si ha sido sin querer, la marca se quita en «Inicio», debajo de los plazos.`);
  else if (VUELVE[a.accion]) avisarDecidido(hecho, () => volver(c, VUELVE[a.accion], r.marca ?? r.movimientos?.find(m => m.id === c.objetivo)?.marca ?? ''));
  else avisar(hecho);
  const lista = visibles(), i = lista.findIndex(x => x.id === c.id);
  elegida = (lista[i + 1] || lista[i - 1] || {}).id || '';
  await cargar();
  alDetalle();
  sinPrisa($('detalle'));  // un doble toque decidía también la siguiente, sin que nadie la hubiera visto
}

// Cómo se dice lo que se acaba de hacer, y con qué se deshace: las propuestas del agente, no se deshacen desde aquí
const HECHO = { aprobar: 'Aprobada', apartar: 'Apartada', aceptar_propuesta: 'Aceptada', rechazar_propuesta: 'Rechazada', presentado: 'Marcado como presentado' };
const VUELVE = { aprobar: 'recuperar', apartar: 'recuperar', casar: 'banco/deshacer', cobrar: 'banco/deshacer', entrada: 'banco/deshacer', no_lleva: 'banco/deshacer' };
async function volver(c, ruta, visto) {  // `visto`: cómo quedó; si después lo ha decidido otra persona, eso no se deshace
  try {
    const r = await pedir(ruta, { id: c.objetivo, visto });
    if (!r.ok || r.error) return avisar(r.error || 'No se ha podido deshacer.');
    elegida = c.id;
    await cargar();
    alDetalle();
    avisar('Deshecho.');
  } catch (e) {
    avisar(e.message);
  }
}
// Con el teclado se sigue desde lo que se enseña ahora: al pintarlo de nuevo se perdía el sitio. También hace que valgan la «A» y la «X»
function alDetalle() { $('detalle').querySelector('h2')?.focus({ preventScroll: true }); }

function detalle() {
  const sec = $('detalle'), c = visibles().find(x => x.id === elegida);
  sec.replaceChildren();
  if (!c) return;
  const cab = nodo('p', undefined, 'cabeza');
  cab.append(nodo('span', datos.tipos[c.tipo], 'tipo'), ' · ', nodo('span', rotulo(c), `gravedad g-${c.gravedad}`));
  const titulo = nodo('h2', dicho(c));
  titulo.tabIndex = -1;
  sec.append(cab, titulo);
  if (LLANO && c.explica) sec.append(nodo('p', c.explica));
  if (c.importe) sec.append(nodo('p', `${euros(c.importe)} €`, 'importe'));
  if (c.importes && c.importes.length) {
    const ul = nodo('ul', undefined, 'importes');
    const entre = m => c.entre > 1 && (m === '130' || m === '131') ? ` (entre los ${c.entre})` : '';  // comunidad de bienes: cada uno paga el suyo
    // lo que se paga y lo que no: el 390 es un resumen, y un pago a cuenta en negativo no lo devuelve nadie
    const sale = (m, i) => m === '390' ? 'informativo, no se paga nada' : i > 0 ? `${euros(i)} € a pagar` : i < 0 && !['130', '131'].includes(m) ? `${euros(-i)} € ${m === '100' ? 'a devolver' : 'a favor'}` : 'nada que pagar';
    for (const [m, i] of c.importes) ul.append(nodo('li', `${MODELOS[m] ? `${MODELOS[m]} (${m})` : m}: ${sale(m, i)}${entre(m)}`));
    sec.append(nodo('p', 'Con lo que hay hoy saldría:', 'tenue'), ul);
  }
  if (c.domiciliar) sec.append(nodo('p', `Si se domicilia el pago, hasta el ${fecha(c.domiciliar)}.`, 'tenue'));
  if (c.motivos.length) {
    const ul = nodo('ul', undefined, `motivos m-${c.gravedad}`);  // la gravedad ya va arriba: aquí solo la raya de su color
    for (const t of c.motivos) ul.append(nodo('li', t));
    sec.append(ul);
  }
  if (c.propone) sec.append(propone(c.propone));
  if (porConfirmar?.id === c.id) {
    const caja = nodo('div', undefined, 'por-confirmar'), ul = nodo('ul', undefined, 'avisos-propuesta');
    caja.setAttribute('role', 'alert');
    for (const t of porConfirmar.avisos) ul.append(avisoLi(t.texto || t, 'revisa'));
    caja.append(nodo('p', 'No se ha hecho todavía. Antes, mira:'), ul,
      boton('Aceptarla igualmente', () => hacer(c, { accion: 'aceptar_propuesta', con_avisos: true })));
    sec.append(caja);
  }
  const acc = nodo('div', undefined, 'acciones');
  if (!soloVer) {
    c.acciones.forEach((a, n) => {
      const primera = n === 0 && !DESPACIO.includes(a.accion);
      const b = boton(LLANO && HACER_LLANO[a.accion] || a.texto, () => hacer(c, a), primera ? 'si' : '');
      if (primera) b.append(' ', nodo('kbd', 'A'));
      if (a.accion === 'apartar') b.append(' ', nodo('kbd', 'X'));
      acc.append(b);
    });
    if (c.acciones.some(a => a.accion === 'rechazar_propuesta')) {
      const l = nodo('label', 'Si lo rechazas, por qué (lo lee el agente): ', 'nota');
      const i = nodo('input');
      i.id = 'nota';
      l.append(i);
      sec.append(l);
    }
  }
  if (c.otro) {
    const a = nodo('a', `${c.otro.texto} →`, 'ir-a');
    a.href = c.otro.enlace;
    acc.append(a);
  }
  const ir = nodo('a', `${c.enlace_texto} →`, 'ir-a');
  ir.href = c.enlace;
  acc.append(ir);
  sec.append(acc, nodo('p', 'Alt + ↓ / ↑ pasa a la siguiente o a la anterior.', 'tenue atajos'));
}

function pintar() {
  const lista = visibles();
  if (!lista.some(x => x.id === elegida)) elegida = (lista[0] || {}).id || '';
  $('vacio').hidden = datos.cosas.length > 0;
  filtros();
  cola();
  detalle();
}

async function cargar() {
  let d;
  try {
    d = await pedir('decidir');
  } catch (e) {  // sin esto la página se quedaba en blanco y sin decir nada
    avisar(e.message);
    return;
  }
  datos = d;
  $('negocio').textContent = `Para decidir · ${datos.negocio}`;
  pintar();
}

document.addEventListener('keydown', e => {
  if (!datos || e.target.closest('input, textarea, select') || document.querySelector('dialog[open]')) return;
  if (e.repeat && !e.altKey) return;  // una tecla mantenida decide una sola cosa (Alt + flecha sí sigue pasando)
  const lista = visibles(), i = lista.findIndex(x => x.id === elegida), c = lista[i];
  if (e.altKey && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
    const otra = lista[i + (e.key === 'ArrowDown' ? 1 : -1)];
    if (otra) { elegida = otra.id; pintar(); alDetalle(); }
    e.preventDefault();
  } else if (c && !soloVer && !e.ctrlKey && !e.altKey && !e.metaKey && e.target.closest('#cola, #detalle')) {  // en otro sitio, quien escribe «panadería» no está decidiendo nada
    const a = e.key.toLowerCase() === 'a' ? c.acciones.find(x => !DESPACIO.includes(x.accion)) : e.key.toLowerCase() === 'x' ? c.acciones.find(x => x.accion === 'apartar') : null;
    if (a) { e.preventDefault(); hacer(c, a); }
  }
});

perfil().then(p => {
  soloVer = Boolean(p?.solo_ver);
  LLANO = LLANOS.includes(p?.nivel);
  MODELOS = p?.modelos_llanos || {};
  if (datos) pintar();
});
cargar();
