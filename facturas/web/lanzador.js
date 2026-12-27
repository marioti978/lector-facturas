'use strict';
const $ = id => document.getElementById(id);
function nodo(tipo, texto, clase) {
  const n = document.createElement(tipo);
  if (texto !== undefined) n.textContent = texto;
  if (clase) n.className = clase;
  return n;
}
function avisar(texto) {
  $('aviso').textContent = texto;
  clearTimeout(avisar.reloj);
  avisar.reloj = setTimeout(() => { $('aviso').textContent = ''; }, 8000);
}

// Dos pulsaciones seguidas en el mismo sitio (un doble clic, un doble toque) no son una decisión y su confirmación, como en `comun.js`, que aquí no se carga. Lo que pide
// otra pulsación lleva `data-seguro`; `reciente(b)`: acaba de salir donde se estaba pulsando otra cosa
const PRISA = 700, pulsado = new WeakMap();
const reciente = b => { b.dataset.seguro = 'si'; pulsado.set(b, performance.now()); return b; };
document.addEventListener('click', e => {
  const b = e.isTrusted && e.target.closest?.('button');
  if (!b) return;
  const ahora = performance.now(), antes = pulsado.get(b) ?? -Infinity;
  pulsado.set(b, ahora);
  if (!b.dataset.seguro || ahora - antes >= PRISA) return;
  e.preventDefault();
  e.stopImmediatePropagation();
}, true);
document.addEventListener('keydown', e => {
  if (e.repeat && e.key === 'Enter' && e.target.closest?.('button')) e.preventDefault();
}, true);

// Quién es quien está delante: al volver a la puerta sigue siendo la misma persona, y no la primera de la lista (`d.persona`: la que admite el programa). Lo primero, en esta
// pestaña, que dos personas pueden tener la puerta abierta a la vez; en una nueva, la última que entró en este navegador. En la puerta de los negocios inventados, solo en la pestaña: la
// galleta es la misma para las dos, y quien había hecho de «Eva» en el ejemplo se encontraba siendo la Eva de verdad
function quienEra() {
  try { return sessionStorage.getItem('quien') || recordado('quien'); } catch { return recordado('quien'); }
}
function esAhora(quien, inventada = puerta?.de_ejemplo) {
  try { sessionStorage.setItem('quien', quien); } catch { /* sin almacén: queda la del navegador */ }
  if (!inventada) recordar('quien', quien);
}
const EN_DESPACHO = location.pathname === '/despacho';  // la otra página de la puerta (`despacho.js`)

// `donde`: la pantalla de ese cliente a la que se va, si no es la de inicio
async function abrir(datos, donde = '') {
  const mas = datos.nueva ? { lleva: marcadas($('lleva')) } : {};
  $('mismo-nif').hidden = true;
  try {
    const r = await fetch('/api/abrir', { method: 'POST', headers: { 'X-Facturas': '1' }, body: JSON.stringify({ ...mas, ...datos, usuario: $('usuario').value }) });
    const d = await r.json();
    if (d.estropeada) return estropeada(d.estropeada);
    if (d.mismo_nif) return mismoNif(d.error, datos);
    if (!r.ok) return avisar(d.error || 'No se ha podido abrir.');
    location.href = donde ? new URL(donde, d.url).href : d.url;
  } catch {
    avisar('El programa no responde. Comprueba que sigue abierto.');
  }
}

// Lo que se cambia del despacho desde aquí. Devuelve lo que contesta el programa, o nada si no se ha podido, y entonces ya está dicho por qué. `cuerpo`: un objeto o un fichero
async function cambiarDespacho(que, cuerpo) {
  const suelto = cuerpo instanceof Blob, usuario = $('usuario').value;
  try {
    const r = await fetch('/api/despacho/' + que, { method: 'POST', headers: { 'X-Facturas': '1', ...(suelto ? { 'X-Usuario': encodeURIComponent(usuario) } : {}) },
      body: suelto ? cuerpo : JSON.stringify({ ...cuerpo, usuario }) }), d = await r.json();
    if (r.ok || d.mismo_nif || d.otra) return d;
    avisar(d.error || 'No se ha podido hacer.');
  } catch {
    avisar('El programa no responde. Comprueba que sigue abierto.');
  }
}

// Ya hay un cliente con ese NIF: casi siempre es el mismo, así que se dice antes de empezar otro
function mismoNif(texto, datos) {
  const p = $('mismo-nif'), b = nodo('button', 'Empezarlo de todos modos', 'usar');
  b.type = 'button';
  b.onclick = () => abrir({ ...datos, igual: true });
  p.replaceChildren(texto + ' ', b);
  p.hidden = false;
}

// Las personas que pueden llevar un cliente (los titulares los llevan todos): una casilla por cada una, y la de quien está delante, puesta
function personas(caja, lista, yo) {
  const suyas = lista.filter(u => u.rol !== 'titular');
  caja.hidden = !suyas.length;
  caja.replaceChildren(caja.querySelector('legend'), ...suyas.map(u => {
    const l = nodo('label', undefined, 'marca'), i = nodo('input');
    Object.assign(i, { type: 'checkbox', value: u.clave, checked: u.clave === yo, disabled: u.clave === yo });
    l.append(i, ` ${u.nombre || u.clave}${u.rol === 'consulta' ? ' (solo consulta)' : ''}`);
    return l;
  }));
}
const marcadas = caja => [...caja.querySelectorAll('input:checked')].map(i => i.value);

// Los datos de esa carpeta están estropeados: qué es, y volver a ponerlo como en su última copia buena
function estropeada(d) {
  $('estropeada')?.remove();
  const s = fijo('Los datos de esta carpeta están estropeados', d.carpeta), lista = nodo('ul'), pie = nodo('p');
  s.id = 'estropeada';
  lista.append(...d.mal.map(x => nodo('li', x)));
  s.append(nodo('p', 'Pasa cuando se va la luz mientras se guarda, cuando falla el disco o cuando la carpeta está en la nube y se ha bajado a medias (si es eso, espera a que acabe y vuelve a abrirla).'), lista, pie);
  if (d.puede) {
    const b = nodo('button', 'Recuperar los datos', 'principal');
    b.type = 'button';
    b.onclick = async () => {
      b.disabled = true;
      try {
        const r = await fetch('/api/recuperar', { method: 'POST', headers: { 'X-Facturas': '1' }, body: JSON.stringify({ carpeta: d.carpeta, usuario: $('usuario').value }) });
        const x = await r.json();
        if (!r.ok) return avisar(x.error || 'No se ha podido recuperar.');
        const hecho = fijo('Datos recuperados', d.carpeta), ul = nodo('ul'), a = nodo('button', 'Abrir la carpeta', 'principal');
        ul.append(...x.hecho.map(t => nodo('li', t)));
        a.type = 'button';
        a.onclick = () => abrir({ carpeta: d.carpeta });
        hecho.append(ul, a);
        s.remove();
        a.focus();
        revisar();  // en su fila seguía diciendo que no se puede abrir
      } catch {
        avisar('El programa no responde. Comprueba que sigue abierto.');
      } finally {
        b.disabled = false;
      }
    };
    pie.textContent = (d.se_pierde ? 'Si tienes una copia de fuera del ordenador, pon antes en su sitio su carpeta «.facturas»: con eso no se pierde. ' : '')
      + 'Lo que está mal no se borra: queda aparte, por si alguien puede sacar algo más de ahí.';
    s.append(b);
    b.focus();
  } else {
    pie.textContent = d.por_que;
  }
  s.scrollIntoView({ block: 'start' });
}

// Negocios inventados para verlo y tocarlo sin miedo (`demo`): se hacen en el momento, la primera vez
function ejemplos(lista) {
  $('sec-ejemplos').hidden = !lista.length;
  $('ejemplos').replaceChildren(...lista.map(x => {
    const li = nodo('li'), b = nodo('button', x.titulo, 'abrir');
    b.type = 'button';
    b.onclick = () => ejemplo(b, x.clave);
    li.append(b);
    if (x.hecho && x.clave !== 'despacho') {
      const n = nodo('button', 'Empezarlo de cero', 'usar');
      n.type = 'button';
      n.onclick = () => {  // a la segunda pulsación: borra lo que se haya hecho en él
        if (n.dataset.seguro) return ejemplo(n, x.clave, true);
        n.dataset.seguro = 'si';
        n.textContent = 'Sí, borrar lo que he tocado en él';
      };
      n.onblur = () => {
        if (n.disabled) return;
        delete n.dataset.seguro;
        n.textContent = 'Empezarlo de cero';
      };
      li.append(n);
    }
    li.append(nodo('span', x.que, 'tenue'));
    return li;
  }));
}
async function ejemplo(boton, cual, de_nuevo = false) {
  const antes = boton.textContent;
  boton.disabled = true;
  boton.textContent = 'Preparándolo, unos segundos…';
  try {
    const r = await fetch('/api/ejemplo', { method: 'POST', headers: { 'X-Facturas': '1' }, body: JSON.stringify({ cual, de_nuevo }) });
    const d = await r.json();
    if (r.ok) {
      location.href = d.url;
      return;
    }
    avisar(d.error || 'No se ha podido preparar.');
  } catch {
    avisar('El programa no responde. Comprueba que sigue abierto.');
  }
  boton.disabled = false;
  boton.textContent = antes;
}

function fila(nombre, carpeta, clave) {
  const li = nodo('li'), b = nodo('button', nombre || carpeta, 'abrir');
  b.type = 'button';
  b.onclick = () => abrir({ carpeta });
  li.append(b, nodo('span', carpeta, 'tenue'));
  if (clave) li.dataset.clave = clave;
  return li;
}

// Una carpeta que no está donde estaba: sigue en la lista, y se puede decir dónde está ahora. `hacer(carpeta)`: con la que se elija; sin él, lo tiene que decir otra persona
function noEsta(c, hacer) {
  const li = nodo('li', undefined, 'falta'), p = nodo('p'), nombre = c.nombre || c.clave || c.carpeta;
  p.append(nodo('b', `${nombre}: no se encuentra su carpeta. `), `Se esperaba en ${c.carpeta}. Si está en otro disco o en otro ordenador, conéctalo y recarga la página`
    + (hacer ? '; si ha cambiado de nombre o de sitio, di dónde está. ' : '. Si ha cambiado de nombre o de sitio, díselo a quien pueda cambiar sus datos.'));
  if (hacer) {
    const b = nodo('button', 'Buscarla…', 'usar');
    b.type = 'button';
    b.onclick = () => elegir(null, { titulo: `¿Dónde está la carpeta de «${nombre}»?`, desde: c.carpeta, hacer });
    p.append(b);
  }
  li.append(p);
  return li;
}
const moverla = (que, cuerpo) => async carpeta => {
  if (!await cambiarDespacho(que, { ...cuerpo, carpeta })) return;
  await cargar();
  avisar('Hecho: ya está otra vez.');
};
// La de un cliente del despacho
function perdido(c, cambia) {
  const li = noEsta(c, cambia && moverla('mover', { clave: c.clave }));
  li.dataset.clave = c.clave;
  return li;
}
// Una de las abiertas hace poco: al abrirla donde está ahora, la de antes deja de salir. Si ya no hace falta, se quita
function perdidaSuelta(c) {
  const li = noEsta(c, c.propia ? moverla('propia') : carpeta => abrir({ carpeta })), b = nodo('button', 'Quitarla de esta lista', 'usar');
  b.type = 'button';
  b.onclick = async () => { if (await cambiarDespacho('olvidar', { carpeta: c.carpeta })) cargar(); };
  if (!c.propia) li.firstElementChild.append(' ', b);
  return li;
}

const TODOS = 12;  // los abiertos hace poco que salen sin pedirlos
function pintarRecientes(d, todos = false) {
  const mas = $('mas-recientes'), quedan = d.recientes.length - TODOS, sueltos = d.cambia ? d.recientes.filter(c => c.suelto && !c.falta) : [];
  $('recientes').replaceChildren(...(todos ? d.recientes : d.recientes.slice(0, TODOS)).map(c => {
    if (c.falta) return perdidaSuelta(c);
    const li = fila(c.nombre, c.carpeta);
    if (sueltos.includes(c)) li.append(alDespacho([c], d));
    return li;
  }));
  mas.hidden = (todos || quedan <= 0) && sueltos.length < 2;
  const ver = nodo('button', `Ver los ${d.recientes.length}`, 'usar');
  ver.type = 'button';
  ver.onclick = () => pintarRecientes(d, true);
  mas.replaceChildren(...(todos || quedan <= 0 ? [] : [ver, ' ']), ...(sueltos.length > 1 ? [alDespacho(sueltos, d)] : []));
}
// Los que se llevan con este programa y no están en el despacho: no salen con lo que hay que mirar, ni tienen portal ni honorarios, hasta que se añaden
function alDespacho(cuales, d) {
  const uno = cuales.length === 1, b = nodo('button', uno ? 'Añadir a los clientes del despacho' : `Añadir los ${cuales.length} a los clientes del despacho`, 'usar');
  b.type = 'button';
  const anadir = async (lleva, igual = false) => {
    const mal = [];
    let hechos = 0;
    for (const c of cuales) {
      const r = await cambiarDespacho('alta', { carpeta: c.carpeta, lleva, igual });
      if (!r) return hechos && cargar();
      if (r.mismo_nif && uno) return dudar(r.error, () => anadir(lleva, true));
      if (r.mismo_nif) mal.push(c.nombre || c.carpeta);
      else hechos++;
    }
    await cargar();
    avisar(uno ? `«${cuales[0].nombre || cuales[0].carpeta}» ya es un cliente del despacho.` : `${hechos === 1 ? 'Añadido un cliente' : `Añadidos ${hechos} clientes`} al despacho.`
      + (mal.length ? ` Sin añadir, porque ya hay otro con su NIF: ${mal.join(', ')}.` : ''));
  };
  const dudar = (texto, seguir) => {
    const p = nodo('p', texto + ' '), si = nodo('button', 'Añadirla de todos modos', 'usar');
    si.type = 'button';
    si.onclick = seguir;
    p.setAttribute('role', 'alert');
    p.append(reciente(si));
    (b.isConnected ? b : b.puesto).replaceWith(p);
  };
  b.onclick = () => {
    if (!d.usuarios.some(u => u.rol !== 'titular')) return anadir([]);
    const f = nodo('fieldset', undefined, 'personas'), si = nodo('button', uno ? 'Añadirlo' : 'Añadirlos', 'principal');
    f.append(nodo('legend', uno ? '¿Quién lo lleva?' : '¿Quién los lleva?'));
    personas(f, d.usuarios, d.persona);
    si.type = 'button';
    si.onclick = () => anadir(marcadas(f));
    f.append(si);
    b.replaceWith(b.puesto = f);
    f.querySelector('input:enabled, button').focus();
  };
  return b;
}

const euros = n => `${n.toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: 'always' })} €`;
const GRAVEDAD = { urgente: 'Urgente', revisa: 'Revisa', para_saber: 'Para saber' };
const A_LA_VISTA = 3;  // los avisos de cada cliente que salen sin pedirlos
let turno = 0;
async function revisar() {  // lo que hay que mirar en cada cliente; la primera vez del día puede tardar unos segundos
  const lista = $('clientes'), yo = ++turno;
  if (!lista.children.length) return;
  $('revision-estado').textContent = 'Mirando qué hay que hacer en cada cliente…';
  try {
    const d = await (await fetch('/api/revision?usuario=' + encodeURIComponent($('usuario').value || ''))).json();
    if (yo !== turno) return;  // mientras tanto se ha elegido a otra persona: lo de esta no se le enseña
    const por = Object.fromEntries([...lista.children].map(li => [li.dataset.clave, li])), perdidos = lista.querySelectorAll('.falta').length;
    for (const c of d.clientes) {
      const li = por[c.clave];
      if (!li) continue;
      if (li.classList.contains('falta')) {
        lista.append(li);
        continue;
      }
      li.querySelectorAll('.alertas, .proximo').forEach(x => x.remove());
      const ul = nodo('ul', undefined, 'alertas'), carpeta = li.dataset.carpeta;
      const avisos = [...c.alertas].sort((a, b) => (a.gravedad === 'para_saber') - (b.gravedad === 'para_saber')).map(a => {
        const x = nodo('li', undefined, 'aviso-' + a.gravedad), b = nodo('button', 'Verlo', 'usar');
        b.type = 'button';
        b.onclick = () => abrir({ carpeta }, a.donde);
        x.append(nodo('b', GRAVEDAD[a.gravedad] + ': '), a.texto, ' ', b);
        return x;
      });
      // los tres primeros que hay que mirar; los demás, y lo que es solo para saberlo, al pedirlo
      const vistos = Math.min(A_LA_VISTA, c.alertas.filter(a => a.gravedad !== 'para_saber').length), quedan = avisos.length - vistos;
      ul.append(...avisos.slice(0, vistos));
      if (quedan) {
        const x = nodo('li'), b = nodo('button', `${vistos ? 'y ' : ''}${quedan} ${quedan === 1 ? 'cosa' : 'cosas'} ${vistos ? 'más' : 'para saber'}`, 'usar');
        b.type = 'button';
        b.onclick = () => x.replaceWith(...avisos.slice(vistos));
        x.append(b);
        ul.append(x);
      }
      if (c.proximo) li.append(nodo('p', `Próximo plazo: ${c.proximo}.`, 'proximo'));
      if (c.error) ul.append(nodo('li', 'No se puede abrir: ' + c.error, 'aviso-urgente'));
      if (c.honorarios) {
        const { vencidas: n, vencido } = c.honorarios;
        ul.append(nodo('li', `Honorarios de hace más de 30 días sin cobrar: ${n} ${n === 1 ? 'factura' : 'facturas'}, ${euros(vencido)}.`));
      }
      if (ul.children.length) li.append(ul);
      lista.append(li);  // en el orden de urgencia
    }
    const urgentes = d.clientes.filter(c => c.alertas.some(a => a.gravedad === 'urgente')).length;
    const { n, importe } = d.antiguos || {};
    $('revision-estado').textContent = (perdidos ? `De ${perdidos === 1 ? 'un cliente' : `${perdidos} clientes`} no se encuentra la carpeta. ` : '')
      + (urgentes ? `${urgentes === 1 ? 'Un cliente tiene algo urgente: va' : `${urgentes} clientes tienen algo urgente: van`} arriba.`
        : !perdidos ? 'Nada urgente en la cartera.' : perdidos < d.clientes.length ? 'Nada urgente en los demás.' : '') + (n ? ` Quienes ya no son clientes deben ${n} ${n === 1 ? 'factura' : 'facturas'} de honorarios (${euros(importe)}).` : '');
  } catch {
    if (yo === turno) $('revision-estado').textContent = '';
  }
}
const sinTildes = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
$('busca').oninput = () => {
  const partes = sinTildes($('busca').value).split(/\s+/).filter(Boolean), suyos = [...$('clientes').children];
  for (const li of suyos) li.hidden = !partes.every(p => li.dataset.busca.includes(p));
  $('busca-nada').hidden = !suyos.length || suyos.some(li => !li.hidden);
};

// La lista del despacho, estropeada o perdida: volver a la de su última copia buena
function despachoRoto(d) {
  const s = d.aviso ? fijo('No se pueden leer los clientes del despacho', d.aviso)
    : fijo('Falta la lista de clientes del despacho', 'El fichero con sus clientes no está donde estaba. Hay una copia de cómo quedó la última vez.');
  if (!d.copia_del_despacho) return;
  const b = nodo('button', `Poner la lista del ${d.copia_del_despacho.split('-').reverse().join('/')}`, 'principal');
  b.type = 'button';
  b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await fetch('/api/despacho/recuperar', { method: 'POST', headers: { 'X-Facturas': '1' }, body: '{}' });
      const x = await r.json();
      if (r.ok) return location.reload();
      avisar(x.error || 'No se ha podido recuperar.');
    } catch {
      avisar('El programa no responde. Comprueba que sigue abierto.');
    }
    b.disabled = false;
  };
  s.append(b);
}

function fijo(titulo, texto) {  // lo que no deja usar la puerta como siempre: se queda a la vista, arriba del todo
  const s = nodo('section');
  s.append(nodo('h2', titulo), nodo('p', texto));
  $('lanzador').prepend(s);
  return s;
}

const PAPEL = { titular: 'titular', contable: 'contable', consulta: 'solo consulta' };
let puerta = null;  // lo último que ha dicho el programa: de quién es la puerta y qué puede
// Quién está delante y lo que esa persona puede ver y hacer. Con varias y sin haber dicho cuál, solo la pregunta: no se abre nada sin saber de quién es
function pintarPuerta(d) {
  const sinElegir = d.usuarios.length > 0 && !d.persona;
  puerta = d;
  $('quien').hidden = !d.usuarios.length;
  $('sin-elegir').hidden = !sinElegir;
  $('usuario').replaceChildren(...(sinElegir ? [Object.assign(nodo('option', 'Elige quién eres…'), { value: '' })] : []),
    ...d.usuarios.map(u => Object.assign(nodo('option', `${u.nombre || u.clave} (${PAPEL[u.rol] || u.rol})`), { value: u.clave })));
  $('usuario').value = d.persona || '';
  $('sec-clientes').hidden = sinElegir || !d.clientes.length && !d.despacho;
  $('clientes').replaceChildren(...d.clientes.map(c => {
    const li = c.falta ? perdido(c, d.cambia) : fila(c.nombre || c.clave, c.carpeta, c.clave);
    li.dataset.carpeta = c.carpeta;
    li.dataset.busca = sinTildes(`${c.nombre} ${c.clave} ${c.carpeta}`);
    return li;
  }));
  $('revision-estado').textContent = d.clientes.length ? '' : d.cambia ? 'Todavía no hay ninguno. Empieza uno aquí abajo, o añade los que ya llevas.' : 'Todavía no llevas ninguno: te los pone un titular.';
  $('buscar-cliente').hidden = d.clientes.length <= 8;
  $('busca').value = '';
  $('busca-nada').hidden = true;
  $('ir-despacho').hidden = !d.despacho || !d.manda;
  pintarRecientes(d);
  $('sec-recientes').hidden = sinElegir || !d.recientes.length;
  $('sec-crear').hidden = !d.de_otros;
  $('sec-otra').hidden = sinElegir;
  $('sec-nueva').hidden = sinElegir || Boolean(d.despacho) && !d.cambia;  // quien solo consulta no empieza clientes
  personas($('lleva'), d.despacho ? d.usuarios : [], d.persona);
}
async function cargar(quien = $('usuario').value || quienEra()) {
  try {
    const r = await fetch('/api/lanzador?usuario=' + encodeURIComponent(quien)), d = await r.json();
    if (!r.ok) throw new Error(d.error);
    pintarPuerta(d);
    if (EN_DESPACHO) verDespacho(d);
    else revisar();
  } catch (e) {
    avisar(e.message || 'El programa no responde. Comprueba que sigue abierto.');
  }
}

(async () => {
  let d;
  // se vuelve de un cliente (`volver`): «#eva», la persona que lo tenía abierto, o «#eva/bar», si desde él ha elegido otro con Ctrl + K
  const [quien, otro] = location.hash.slice(1).split('/'), vuelve = /^[a-z0-9-]{1,40}$/.test(quien) && quien;  // una clave: un enlace de otra página puede traer cualquier cosa
  if (location.hash) history.replaceState(null, '', location.pathname);
  try {
    const r = await fetch('/api/lanzador?usuario=' + encodeURIComponent(vuelve || quienEra()));
    d = await r.json();
    if (!r.ok) throw new Error(d.error || '');
  } catch {  // antes la página se quedaba en blanco, sin decir nada
    return fijo('No se ha podido abrir', 'El programa no responde o ha fallado. Comprueba que sigue abierto y recarga la página.');
  }
  if (vuelve) esAhora(vuelve, d.de_ejemplo);
  if (d.aviso || d.copia_del_despacho) despachoRoto(d);
  pintarPuerta(d);
  // la primera vez, lo primero es empezar. Sin haber dicho quién es no se sabe si lo es: la lista llega vacía
  if (!d.recientes.length && !d.clientes.length && (d.persona || !d.usuarios.length)) $('sec-otra').before($('sec-nueva'), $('sec-ejemplos'));
  ejemplos(d.ejemplos || []);
  for (const x of d.de_ejemplo ? ['sec-recientes', 'sec-nueva', 'sec-otra'] : []) $(x).hidden = true;
  raiz = d.raiz;
  sep = d.sep;
  proponer();
  comoSuyo(d.propio || (d.preguntar_nivel && $('preguntas').otros.value !== 'si'));
  // lo nuevo desde la última versión abierta en este ordenador: sale una vez, al estrenar la versión
  $('novedades').hidden = !d.novedades.length;
  $('novedades-titulo').textContent = `Novedades de la versión ${d.version}`;
  $('novedades-lista').replaceChildren(...d.novedades.flatMap(v => {
    const ul = nodo('ul');
    ul.append(...v.cambios.map(c => nodo('li', c)));
    return d.novedades.length > 1 ? [nodo('h3', `Versión ${v.version}`), ul] : [ul];
  }));
  $('nivel').hidden = !d.preguntar_nivel;
  $('version').textContent = `Asiento, versión ${d.version}`;
  // la versión caduca a los seis meses: un mes antes, aviso; pasada, sin ficheros para la sede ni envíos a la AEAT
  $('caducidad').hidden = !d.caducidad;
  $('caducidad-texto').textContent = d.caducidad || '';
  if (EN_DESPACHO) return verDespacho(d);
  const ir = otro && d.clientes.find(c => c.clave === otro && !c.falta);
  if (ir) abrir({ carpeta: ir.carpeta });
  else revisar();
})();
$('usuario').onchange = () => { esAhora($('usuario').value); cargar(); };
$('crear-despacho').onsubmit = async e => {
  e.preventDefault();
  if (await cambiarDespacho('crear', { nombre: e.target.nombre.value })) location.href = '/despacho';
};
// Quien solo lleva lo suyo no tiene «clientes»
const DICHO = Object.fromEntries(['nueva-titulo', 'nueva-dicho', 'nueva-inicio', 'otra-dicho'].map(x => [x, $(x).textContent]));
const SUYO = {
  'nueva-titulo': 'Empezar con tu negocio',
  'nueva-dicho': 'Escribe su nombre y su NIF. Tus facturas y tus cuentas se guardan en una carpeta de este ordenador: puedes dejar la que se propone.',
  'nueva-inicio': '¿Qué día empezaste? (el de tu alta en Hacienda; si no lo sabes, en blanco)',
  'otra-dicho': 'La de un negocio que ya se lleva con este programa: de otro ordenador, de una copia…',
};
function comoSuyo(si) {
  for (const [x, texto] of Object.entries(si ? SUYO : DICHO)) ($(x).firstElementChild ? $(x).firstChild : $(x)).textContent = texto;  // la etiqueta lleva dentro su casilla
}
document.querySelectorAll('input[name=otros]').forEach(i => { i.onchange = () => comoSuyo($('preguntas').otros.value !== 'si'); });

// La carpeta de uno nuevo se propone con su nombre, mientras nadie escriba otra
let raiz = '', sep = '/', escrita = false;
const enCarpeta = nombre => nombre.replace(/[<>:"/\\|?*\u0000-\u001f]+/g, ' ').replace(/\s+/g, ' ').replace(/^[ .]+|[ .]+$/g, '').slice(0, 80).trim();
const dentroDe = (c, nombre) => c + (c.endsWith(sep) ? '' : sep) + (enCarpeta(nombre) || 'Mi negocio');
function proponer() {
  const f = $('abrir-nueva');
  if (!escrita) f.carpeta.value = dentroDe(raiz, f.nombre.value);
}
$('abrir-nueva').nombre.oninput = proponer;
$('abrir-nueva').carpeta.oninput = e => {
  escrita = Boolean(e.target.value.trim());
};
$('abrir-nueva').carpeta.onblur = proponer;  // si la borra, vuelve la propuesta

// Elegir una carpeta en una lista, en lugar de escribirla entera
document.querySelectorAll('.elegir').forEach(b => { b.onclick = () => elegir(b.form); });
// `otra`, sin formulario: { titulo, desde, hacer(carpeta) }, para decir dónde está la de un cliente o cuál es la del despacho
async function elegir(form, otra) {
  const nueva = form?.id === 'abrir-nueva';
  let d = $('elegir-carpeta');
  if (!d) {
    d = nodo('dialog');
    d.id = 'elegir-carpeta';
    d.setAttribute('aria-labelledby', 'elegir-titulo');
    document.body.append(d);
    d.addEventListener('click', e => { if (e.target === d) d.close(); });
  }
  const boton = (texto, hacer, clase = 'usar') => Object.assign(nodo('button', texto, clase), { type: 'button', onclick: hacer });
  const ir = async en => {
    let v;
    try {
      const r = await fetch('/api/carpetas', { method: 'POST', headers: { 'X-Facturas': '1' }, body: JSON.stringify({ en }) });
      v = await r.json();
      if (!r.ok) return avisar(v.error || 'No se puede ver esa carpeta.');
    } catch {
      return avisar('El programa no responde. Comprueba que sigue abierto.');
    }
    const titulo = nodo('h2', otra ? otra.titulo : nueva ? '¿Dónde se guarda?' : 'Elige la carpeta del negocio'), sitios = nodo('p', undefined, 'sitios'), donde = nodo('p', v.en, 'ruta'), lista = nodo('ul'), pie = nodo('p', undefined, 'pie');
    titulo.id = 'elegir-titulo';
    sitios.append(...v.sitios.flatMap(s => [boton(s.nombre, () => ir(s.ruta)), ' ']));
    if (v.arriba) lista.append(Object.assign(nodo('li'), { className: 'arriba' }));
    if (v.arriba) lista.firstChild.append(boton('↑ Subir a la de encima', () => ir(v.arriba)));
    lista.append(...v.carpetas.map(c => {
      const li = nodo('li');
      li.append(boton(c.nombre, () => ir(c.ruta)));
      if (c.negocio) li.append(nodo('span', 'se lleva con este programa', 'tenue'));
      return li;
    }));
    if (!v.carpetas.length) lista.append(nodo('li', 'No hay más carpetas aquí dentro.', 'tenue'));
    if (v.de_mas) lista.append(nodo('li', `Y ${v.de_mas} más. Escribe la carpeta en su casilla si no está en la lista.`, 'tenue'));
    const usar = carpeta => { form.carpeta.value = carpeta; escrita = nueva; d.close(); form.querySelector('.principal').focus(); };
    if (nueva) {
      const c = dentroDe(v.en, form.nombre.value);
      pie.append(boton(`Crear aquí dentro «${c.slice(c.lastIndexOf(sep) + 1)}»`, () => { raiz = v.en; escrita = false; proponer(); d.close(); form.querySelector('.principal').focus(); }, 'principal'));
      if (!v.negocio) pie.append(boton('Usar esta misma', () => usar(v.en)));
    } else {
      const este = otra ? boton('Es esta', () => { d.close(); otra.hacer(v.en); }, 'principal') : boton('Abrir esta', () => { usar(v.en); form.requestSubmit(); }, 'principal');
      este.disabled = !v.negocio;
      pie.append(este, v.negocio ? '' : nodo('span', 'Entra en la que «se lleva con este programa».', 'tenue'));
    }
    pie.append(boton('Cancelar', () => d.close()));
    d.replaceChildren(titulo, sitios, donde, lista, pie);
    if (!d.open) d.showModal();
    lista.querySelector('li:not(.arriba) button, button')?.focus();
  };
  await ir(otra ? otra.desde : form.carpeta.value.trim() || raiz);
}
if (EN_DESPACHO) document.body.classList.add('en-despacho');
// La primera vez: dos preguntas, y el programa propone cómo verlo. Se cambia luego al pie del menú de cualquier pantalla.
$('preguntas').onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  try {
    const r = await fetch('/api/nivel', { method: 'POST', headers: { 'X-Facturas': '1' }, body: JSON.stringify({ otros: f.otros.value === 'si', experiencia: f.experiencia.value }) });
    const d = await r.json();
    if (!r.ok) return avisar(d.error || 'No se ha podido guardar.');
    f.hidden = true;
    $('sec-crear').hidden = f.otros.value !== 'si';  // quien lleva las cuentas de otros puede tener ya su despacho
    $('sec-crear').querySelector('details').open = true;
    $('nivel').after($('sec-crear'));
    $('nivel-dicho').textContent = `Lo verás como «${d.nombre}». Si se queda corto o sobra, se cambia al pie del menú de cualquier pantalla, en «Cómo lo quieres ver».`;
    $('nivel-dicho').className = '';
  } catch {
    avisar('El programa no responde. Comprueba que sigue abierto.');
  }
};
$('abrir-otra').onsubmit = e => { e.preventDefault(); abrir({ carpeta: e.target.carpeta.value.trim() }); };
$('abrir-nueva').onsubmit = e => {
  e.preventDefault();
  const f = e.target;
  abrir({ carpeta: f.carpeta.value.trim(), nombre: f.nombre.value, nif: f.nif.value, inicio: f.inicio.value, nueva: true });
};
