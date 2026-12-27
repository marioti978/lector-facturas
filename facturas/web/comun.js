'use strict';
const $ = id => document.getElementById(id);
const euros = n => n.toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: 'always' });
const fecha = s => s ? s.split('-').reverse().join('/') : '';
// El día de un momento, AAAA-MM-DD, con la hora de aquí: `toISOString` da la de Greenwich, y de madrugada allí aún es ayer
const elDia = (f = new Date()) => [f.getFullYear(), f.getMonth() + 1, f.getDate()].map(n => String(n).padStart(2, '0')).join('-');
// «22/12/2026 14:29» de un momento guardado: lleva su desfase, menos el que pone la base («2026-12-22 13:29:11»), que es el de Greenwich
function momento(s) {
  const f = new Date(/^\S+ \S+$/.test(s) ? `${s.replace(' ', 'T')}Z` : s);
  return isNaN(f) ? s : `${fecha(elDia(f))} ${f.toTimeString().slice(0, 5)}`;
}
const cuantos = (n, que, varios = `${que}s`) => `${n} ${n === 1 ? que : varios}`;
const minuscula = s => s.charAt(0).toUpperCase() + s.slice(1);
const seguidos = xs => xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} y ${xs.at(-1)}`;

// En los niveles llanos unas cuantas secciones y partes se llaman de otra manera («Año» es «Impuestos del año»; «Datos del año», «Datos de tu
// negocio»): un texto que las nombra entre comillas dice el nombre que se ve. `NOMBRES_LLANOS` se rellena al saber el nivel (`perfil`)
let NOMBRES_LLANOS = {};
// Las partes de «Trimestre» y los apartados de «Año», también en los enlaces de los avisos (`donde.SITIOS`): una prueba mira que sea el nombre que se ve en cada sitio
const PARTES_LLANAS = { 'Datos del año': 'Datos de tu negocio', 'Ingresos': 'Lo que has cobrado', 'Quién declara': 'Tu nombre para Hacienda', 'Bienes de inversión': 'Compras que duran años',
  'Modelo 347': 'Clientes y proveedores (347)', 'Modelos 190 y 180': 'Lo retenido (190 y 180)', 'Renta': 'Tu renta' };
const conSuNombre = t => typeof t === 'string' && t.includes('«') ? t.replace(/«([^«»]+)»/g, (todo, x) => Object.hasOwn(NOMBRES_LLANOS, x) ? `«${NOMBRES_LLANOS[x]}»` : todo) : t;

function nodo(tipo, texto, clase) {
  const n = document.createElement(tipo);
  if (texto !== undefined) n.textContent = conSuNombre(texto);
  if (clase) n.className = clase;
  return n;
}

const frase = s => s.charAt(0).toUpperCase() + s.slice(1) + (/[.!?…]$/.test(s) ? '' : '.');

// Hasta que llegan los datos, la página no se deja tocar (`<main inert>`): lo que se escribía antes se perdía al pintarlos encima, y los
// botones fallaban sin decir nada. El primer `pedir` de cada página, salga bien o mal, la abre
const yaEsta = () => document.querySelector('main[inert]')?.removeAttribute('inert');

async function pedir(ruta, cuerpo) {
  let r;
  try {
    r = await fetch('/api/' + ruta, cuerpo && { method: 'POST', headers: { 'X-Facturas': '1', 'X-Nombre': encodeURIComponent(cuerpo.name || '') }, body: cuerpo instanceof File ? cuerpo : JSON.stringify(cuerpo) });
  } catch {
    yaEsta();
    throw new Error('El programa no responde. Comprueba que sigue abierto y recarga la página.');
  }
  const d = await r.json().finally(yaEsta);
  if (r.status === 403 && d.volver !== undefined) yaNoPuede(d.error, d.volver);
  if (r.status === 403 && d.solo_ver) soloMirar(true);  // le acaban de cambiar el papel
  if ((r.status === 403 || r.status === 500) && d.error) throw Object.assign(new Error(d.error), { codigo: r.status });
  // al pedir algo (sin cuerpo) el servidor dice por qué no sale; decir «no se ha podido guardar» de algo que solo se abría confundía
  if (!r.ok && r.status !== 409 && !cuerpo) throw new Error(d.error ? frase(d.error) : 'No se ha podido abrir. Recarga la página y vuelve a intentarlo.');
  if (!r.ok && r.status !== 409) throw new Error('No se ha podido guardar. Recarga la página y vuelve a intentarlo.');
  return { ok: r.ok, ...d };
}

// A quien se le ha quitado el cliente, o ya no está en el despacho, no le vale nada de la página que tenía abierta: se dice, y a la puerta
function yaNoPuede(texto, volver) {
  if ($('ya-no')) return;
  const d = nodo('dialog'), a = nodo('a', 'Ir a la primera página del programa');
  d.id = 'ya-no';
  a.href = volver;
  d.append(nodo('p', texto), ...(volver ? [a] : []));
  document.body.append(d);
  d.showModal();
}

// Lo que se propone, entero, para que quien lo acepte sepa qué acepta: en «Propuestas» y en «Para decidir»
function detallePropuesta(p) {
  const CAMPOS = { emisor: 'Proveedor', nif_emisor: 'NIF', numero_factura: 'Número', fecha: 'Fecha', total: 'Total', retencion: 'Retención', recargo: 'Recargo', arancel: 'Aranceles' };
  const iva = l => (l || []).map(x => `${euros(x.base)} al ${x.tipo} % (cuota ${euros(x.cuota || 0)})`).join(' + ') || 'sin IVA';
  const valor = (k, v) => k === 'fecha' ? fecha(v) : ['total', 'retencion', 'recargo', 'arancel'].includes(k) ? euros(Number(v) || 0) : String(v ?? '');
  const d = p.datos, div = nodo('div', undefined, 'detalle');
  if (p.tipo === 'factura_aprobar') {
    const ul = nodo('ul');
    for (const [k, nombre] of Object.entries(CAMPOS)) {
      if (k === 'arancel' && !d.antes[k] && !d.datos[k]) continue;  // solo el documento de una importación
      const antes = valor(k, d.antes[k]), ahora = valor(k, d.datos[k]);
      const li = nodo('li', `${nombre}: `);
      if (antes !== ahora) li.append(nodo('del', antes || '(vacío)'), ' → ', nodo('mark', ahora || '(vacío)'));
      else li.append(ahora);
      ul.append(li);
    }
    const a = iva(d.antes.iva), b = iva(d.datos.iva), li = nodo('li', 'IVA: ');
    if (a !== b) li.append(nodo('del', a), ' → ', nodo('mark', b)); else li.append(b);
    ul.append(li);
    if (Boolean(d.antes.tique) !== Boolean(d.datos.tique)) ul.append(nodo('li', d.datos.tique ? 'Es un tique sin tu NIF: su IVA no se resta' : 'No es un tique sin tu NIF: se resta su IVA'));
    div.append(ul);
  }
  if (p.tipo.startsWith('factura_')) {
    const a = nodo('a', 'Ver la factura');
    a.href = '/#' + p.objetivo;
    div.append(a);
    return div;
  }
  if (p.tipo === 'ajuste') {
    div.append(nodo('p', `${fecha(d.fila.fecha)} · ${d.fila.concepto}`));
    const ul = nodo('ul');
    for (const x of d.lineas) ul.append(nodo('li', `${x.cuenta} ${x.nombre}: ${['debe', 'haber'].filter(k => x[k]).map(k => `${k} ${euros(x[k])} €`).join(' y ')}`));
    div.append(ul);
    return div;
  }
  if (p.tipo === 'dato_anio') {
    const q = nodo('p', `${d.texto_campo} de ${d.año}: `);
    q.append(nodo('del', d.antes || '(vacío)'), ' → ', nodo('mark', d.valor));
    div.append(q);
    return div;
  }
  if (p.tipo === 'memoria') {
    div.append(nodo('p', `Memoria de ${d.año}, «${d.apartado}»:`));
    const q = nodo('p');
    q.append(nodo('del', d.texto_antes), nodo('br'), nodo('mark', d.texto));
    div.append(q);
    return div;
  }
  if (p.tipo === 'peticion_cliente') {
    div.append(nodo('p', `«${d.texto}»`));
    return div;
  }
  if (p.tipo === 'gasto_sin_factura') {
    const f = d.fila;
    div.append(nodo('p', `${d.t}.º trimestre de ${d.año}: ${fecha(f.fecha)} · ${f.nombre || d.texto_concepto} · ${d.texto_concepto} · ${f.importe} €`));
    if (f.nif || f.retencion) div.append(nodo('p', [f.nif && `NIF ${f.nif}`, f.retencion && `retención ${f.retencion} €`].filter(Boolean).join(' · '), 'tenue'));
    return div;
  }
  if (p.tipo === 'tipo_proveedor') {
    const q = nodo('p', `${d.nombre} (${d.nif}), ${d.facturas} facturas de ${d.año}: `);
    if (d.antes) q.append(nodo('del', d.texto_antes), ' → ');
    q.append(nodo('mark', d.texto_concepto));
    div.append(q);
    return div;
  }
  if (p.tipo === 'bien_alta') {
    const f = d.fila, ul = nodo('ul');
    ul.append(nodo('li', `${f.nombre}: ${d.texto_clase}`), nodo('li', `Valor: ${f.valor} € · se usa desde el ${fecha(f.fecha)}`));
    if (f.porcentaje || f.afecto) ul.append(nodo('li', [f.porcentaje && `amortización al ${f.porcentaje} %`, f.afecto && `${f.afecto} % para el negocio`].filter(Boolean).join(' · ')));
    if (f.escaso === '1') ul.append(nodo('li', 'Se gasta de una vez (300 € o menos)'));
    if (f.identificador) ul.append(nodo('li', `${f.clase === 'vehiculo' ? 'Matrícula' : 'Referencia catastral'}: ${f.identificador}`));
    div.append(ul);
    if (f.factura) {
      const a = nodo('a', 'Ver la factura');
      a.href = '/#' + f.factura;
      div.append(a);
    }
    return div;
  }
  const m = d.movimiento;
  div.append(nodo('p', `${fecha(m.fecha)} · ${m.texto} · ${euros(m.importe)} €`));
  if (p.tipo === 'banco_unir') {
    const ul = nodo('ul');
    for (const f of d.facturas) {
      const li = nodo('li'), a = nodo('a', `${f.nombre}, ${f.numero}, ${fecha(f.fecha)}: ${euros(f.total)} €`);
      a.href = '/#' + f.id;
      li.append(a);
      ul.append(li);
    }
    div.append(ul);
  } else div.append(nodo('p', `→ ${d.texto_clase || d.texto_gasto}`));
  if (d.cobra?.length) {
    const ul = nodo('ul');
    for (const f of d.cobra) ul.append(nodo('li', `Cobra la ${f.id}, de ${f.nombre}, del ${fecha(f.fecha)}: ${euros(f.falta)} €${f.falta === f.total ? '' : ` que faltan de ${euros(f.total)} €`}`));
    div.append(ul);
  }
  return div;
}

// Un formulario con algo que ya estaba guardado y que se guarda entero (un artículo, los honorarios de un cliente). Si otra persona lo cambia entretanto, el programa no guarda lo de aquí
// (`a_la_vez.Otra`) y manda lo de ahora: se pone en lo que aquí no se había tocado, y lo escrito se queda para mirarlo y guardarlo otra vez. `pintar()`: lo guardado, en sus casillas
const tieneAhora = i => i.type === 'checkbox' ? i.checked : i.value;
const recienPintado = casillas => { for (const i of casillas) i.tenia = tieneAhora(i); };
function conLoDeAhora(casillas, pintar) {
  const escrito = [...casillas].filter(i => tieneAhora(i) !== i.tenia).map(i => [i, tieneAhora(i)]);
  pintar();
  recienPintado(casillas);
  for (const [i, v] of escrito) i[i.type === 'checkbox' ? 'checked' : 'value'] = v;
}

function avisar(texto) {
  $('aviso').textContent = conSuNombre(texto);
  clearTimeout(avisar.reloj);
  avisar.reloj = setTimeout(quitarAviso, Math.max(6000, String(texto ?? '').length * 70));  // lo largo, más rato: da tiempo a leerlo
}
// Dos pulsaciones seguidas en el mismo sitio (un doble clic, un doble toque, Intro mantenida) no son una decisión y su confirmación, ni dos decisiones. «Pulsa otra vez
// para…» cambia el texto del botón sin moverlo (`data-seguro`): un doble clic anulaba una factura ya emitida. Y al decidir algo sale lo siguiente en el mismo sitio:
// el segundo toque lo decidía sin que nadie lo hubiera visto (`sinPrisa(donde)`, después de pintarlo)
const PRISA = 700, pulsado = new WeakMap();
let lento = { donde: null, hasta: 0 };
function sinPrisa(donde, ms = PRISA) { lento = { donde, hasta: performance.now() + ms }; }
function deSobra(b) {
  const ahora = performance.now(), antes = pulsado.get(b) ?? -Infinity;
  pulsado.set(b, ahora);
  return !!b.dataset.seguro && ahora - antes < PRISA || !!lento.donde?.contains(b) && ahora < lento.hasta;
}
document.addEventListener('click', e => {
  const b = e.isTrusted && e.target.closest?.('button');
  if (!b) return;
  if (!deSobra(b)) return b.closest('main') && quitarAviso();  // lo que se dijo de lo anterior no puede parecer la respuesta a esto
  e.preventDefault();
  e.stopImmediatePropagation();
}, true);
document.addEventListener('keydown', e => {
  if (e.repeat && e.key === 'Enter' && e.target.closest?.('button')) e.preventDefault();
}, true);

// Lo mismo que `avisar`, solo para quien lo oye con un lector de pantalla: lo que en la pantalla sale al lado de donde se está. El sitio está puesto desde el principio, que en uno
// recién puesto no todos lo leen
let oido;
document.addEventListener('DOMContentLoaded', () => {
  oido = nodo('p', undefined, 'oido');
  oido.setAttribute('role', 'status');
  document.body.append(oido);
});
function decir(texto) { if (oido) oido.textContent = conSuNombre(texto); }

// Una casilla con algo mal escrito: marcada, con lo que le pasa debajo y unido a ella. Lo que es nuevo se dice también en alto
let dichas = new Set();
function malEscritas(casillas) {
  const ahora = new Set(casillas.map(([, texto]) => texto)), nuevas = [...ahora].filter(t => !dichas.has(t));
  casillas.forEach(([i, texto], n) => {
    const p = nodo('p', undefined, 'nota');
    p.id = `mal-${n}`;
    p.append(nodo('mark', minuscula(texto)));
    i.setAttribute('aria-invalid', 'true');
    i.setAttribute('aria-describedby', p.id);
    i.parentElement.append(p);
  });
  if (nuevas.length || dichas.size && !ahora.size) decir(nuevas.map(minuscula).join('. '));
  dichas = ahora;
}
function quitarMalEscritas(donde) {
  donde.querySelectorAll('.nota').forEach(n => n.remove());
  donde.querySelectorAll('[aria-invalid]').forEach(i => { i.removeAttribute('aria-invalid'); i.removeAttribute('aria-describedby'); });
}

// El de algo que se acaba de decidir: qué ha sido y, más rato a la vista, el botón para deshacerlo
function avisarDecidido(texto, deshacer) {
  const b = nodo('button', 'Deshacer');
  avisar(texto);
  b.type = 'button';
  b.onclick = () => { quitarAviso(); deshacer(); };
  $('aviso').append(' ', b);
  clearTimeout(avisar.reloj);
  avisar.reloj = setTimeout(quitarAviso, 15000);
}
function quitarAviso() {
  clearTimeout(avisar.reloj);
  if ($('aviso')) $('aviso').textContent = '';
}

// Al decimal más próximo; la mitad justa, hacia arriba en valor absoluto, como `importes.redondo` (una prueba los cruza con node):
// 1,025 → 1,03 y 1.250 × 0,0825 = 103,125 → 103,13. `Math.round(n * 100) / 100` y `toFixed` se dejan llevar por el binario.
function redondo(n, decimales = 2) {
  const r = Math.sign(n) * Math.round(Number(`${Math.abs(n).toFixed(decimales + 6)}e${decimales}`)) / 10 ** decimales;
  return r === 0 ? 0 : r;  // sin «-0»; lo que no es un número sigue sin serlo
}
const centimos = n => redondo(n, 2);
// Una cantidad o un precio con los decimales que lleve (hasta 8; un precio, dos como mínimo): «1.250», «0,0825», «1,459»
const exacto = (n, minimo = 2) => n.toLocaleString('es-ES', { minimumFractionDigits: minimo, maximumFractionDigits: 8, useGrouping: 'always' });

// Lo que se ha escrito en una casilla, como lo entiende el programa al guardarlo (`importes.cantidad`, que tiene que hacer lo mismo:
// una prueba los cruza con node): «1.100» son mil cien, lleve o no «€» detrás; «12.50» y «12,50», doce y medio; «0.500», medio. NaN si
// no se entiende; vacío es 0.
function cantidad(v, decimales = 2) {
  let s = String(v ?? '').trim();
  if (!s) return 0;
  if (!/^-?[\d., ]*\d[\d., ]*(€|EUR)?$/.test(s)) return NaN;
  s = s.replace(/\s*(€|EUR)$/, '');
  if (/^-?(?!0\.)\d{1,3}(\.\d{3})+$/.test(s)) s = s.replaceAll('.', '');
  s = s.replace(/\s/g, '');
  s = s.includes(',') && s.lastIndexOf(',') > s.lastIndexOf('.') ? s.replaceAll('.', '').replaceAll(',', '.') : s.replaceAll(',', '');
  const n = Number(s);
  return Number.isFinite(n) ? redondo(n, decimales) : NaN;
}

// «1100» → «1.100,00» al salir de la casilla: así se ve cómo se ha entendido. Si lleva más decimales de los que se guardan, no se
// toca (redondearlo aquí sería cambiar lo escrito). `decimales`: 2 en un importe; en un precio por unidad, hasta 8.
function escribirImporte(i, decimales = 2) {
  const n = cantidad(i.value, 8);
  if (i.value.trim() && Number.isFinite(n) && n === cantidad(i.value, decimales)) i.value = exacto(n);
}

// Las secciones del programa, agrupadas como los separadores de un archivador. Sale en todas las pantallas (en lugar de la fila de
// enlaces de cada una); la del momento queda abierta hacia la hoja.
const SECCIONES = [
  ['', [['Inicio', '/resumen'], ['Para decidir', '/decidir']]],
  ['Día a día', [['Facturas', '/'], ['Banco', '/banco'], ['Emitir', '/emitir'], ['Almacén', '/almacen'], ['Recibidas por la SPFE', '/spfe']]],
  ['Impuestos', [['Trimestre', '/trimestre'], ['Año', '/anual'], ['SII', '/sii']]],
  ['Cuentas', [['Tesorería', '/tesoreria'], ['Contabilidad', '/contabilidad']]],
  ['Despacho', [['Propuestas del agente', '/propuestas'], ['Portal del cliente', '/portal'], ['Honorarios', '/honorarios']]],
];
const DENTRO_DE = { '/declaracion': '/emitir', '/venir': '/resumen' };  // pantallas que cuelgan de otra

function secciones() {
  const vieja = document.querySelector('header .ir');
  if (!vieja) return;
  const aqui = DENTRO_DE[location.pathname] || location.pathname;
  const nav = nodo('nav'), boton = nodo('button', 'Secciones', 'abrir');
  nav.id = 'secciones';
  nav.setAttribute('aria-label', 'Secciones del programa');
  boton.type = 'button';
  boton.setAttribute('aria-expanded', 'false');
  boton.addEventListener('click', () => boton.setAttribute('aria-expanded', String(boton.getAttribute('aria-expanded') !== 'true')));
  nav.append(boton);
  for (const [grupo, enlaces] of SECCIONES) {
    const ul = nodo('ul');
    if (grupo) ul.setAttribute('aria-label', grupo);
    for (const [texto, ruta] of enlaces) {
      const li = nodo('li'), a = nodo('a', texto);
      a.href = ruta;
      if (ruta === aqui) a.setAttribute('aria-current', 'page');
      li.append(a);
      ul.append(li);
    }
    const g = nodo('div', undefined, 'grupo');
    if (grupo) g.append(nodo('p', grupo));
    g.append(ul);
    nav.append(g);
  }
  nav.append(selectorTema(), ...(hayTamano ? [selectorTamano()] : []));
  vieja.remove();
  const saltar = nodo('a', 'Ir al contenido', 'saltar'), hoja = document.querySelector('main');  // con el teclado, sin pasar cada vez por todo el menú
  saltar.href = '#';
  saltar.onclick = e => { e.preventDefault(); hoja.tabIndex = -1; hoja.focus(); };
  document.body.prepend(...(hoja ? [saltar] : []), nav);
  ajustarSecciones(nav);
}

// En el móvil, cada línea de una tabla que se escribe va en su ficha (`table.fichas` en la hoja de estilos), con el título de cada columna
// encima de su casilla: aquí se apuntan los títulos, también en las líneas que se añaden después. También las que solo se leen y no caben (`leida`): lo que quedaba fuera, a la
// derecha, era justo a lo que se va (el PDF de una factura, lo que se va a pagar), y nada decía que la tabla se desliza. Las de la contabilidad, no: son para mirarlas en columnas.
function titularCeldas() {
  for (const t of document.querySelectorAll('main .tabla table')) {
    const titulos = t.tHead?.rows[0]?.cells, primera = t.tBodies[0]?.rows[0];
    if (!titulos) continue;
    const escrita = Boolean(primera?.querySelector('td:not([colspan]) :is(input:not([type="checkbox"]), select)'));
    if (escrita || !t.classList.contains('leida')) {
      const leida = !escrita && innerWidth / tamano <= 760 && !t.closest('#contabilidad') && t.scrollWidth > t.parentElement.clientWidth + 4;
      t.classList.toggle('leida', leida);
      t.classList.toggle('fichas', escrita || leida);
    }
    if (!t.classList.contains('fichas')) continue;
    for (const tr of t.tBodies[0].rows) for (const td of tr.cells) {
      const titulo = td.colSpan > 1 ? '' : titulos[td.cellIndex]?.textContent || '';
      if (td.dataset.titulo !== titulo) td.dataset.titulo = titulo;
      const suya = titulo && td.querySelector('input:not([type="hidden"]), select');  // y con ese nombre se oye en un lector de pantalla, si no tiene otro
      if (suya && !suya.labels.length && !suya.hasAttribute('aria-label')) suya.setAttribute('aria-label', titulo);
    }
  }
}
// Lo que mide la barra de botones de abajo, que no se mueve: al ir con el teclado por lo de encima, lo elegido quedaba tapado por ella (`scroll-padding-bottom`)
for (const barra of document.querySelectorAll('#resultado #acciones, #ficha #botones')) {
  new ResizeObserver(() => barra.parentElement.style.setProperty('--barra', `${barra.offsetHeight + 8}px`)).observe(barra);
}
// Las pestañas que en el móvil no caben se deslizan: la de ahora, a la vista
function pestañaALaVista() {
  for (const n of document.querySelectorAll('header nav, #partes')) {
    const b = n.querySelector('[aria-current="true"]');
    if (!b || n.scrollWidth <= n.clientWidth || n.dataset.vista === b.textContent) continue;
    n.dataset.vista = b.textContent;
    n.scrollLeft += (b.getBoundingClientRect().left - n.getBoundingClientRect().left) / tamano - 24;
  }
}
// A quien solo consulta, las casillas donde se escribe le salen de solo lectura en todas las pantallas: lo que escribía no se guardaba, y se quedaba a la vista como si sí. Las que
// eligen qué se ve, no (un filtro, el año)
const PARA_MIRAR = '[type="search"], [type="file"], [type="hidden"], #año, #periodo, #dia, #diario-desde, #diario-hasta, #digitos, #sustituir, [data-mirar]';
let soloMira = false;
function soloMirar(si) {
  soloMira ||= si;
  if (!soloMira) return;
  document.documentElement.dataset.soloMira = '';
  for (const i of document.querySelectorAll('main :is(input, select, textarea)')) {
    if (i.matches(PARA_MIRAR)) continue;
    if (i.tagName === 'SELECT' || ['checkbox', 'radio', 'color'].includes(i.type)) i.disabled = true;
    else i.readOnly = true;
  }
}
if (document.querySelector('main')) {
  new MutationObserver(() => { titularCeldas(); pestañaALaVista(); soloMirar(); }).observe(document.body, { childList: true, subtree: true });
  titularCeldas();
}

// «Cómo lo quieres ver»: paso a paso, sencillo, completo o profesional. Va con la persona (se guarda en el programa, no en el navegador).
function selectorNivel(p) {
  const l = nodo('label', 'Cómo lo quieres ver', 'tema nivel'), s = nodo('select');
  for (const [v, t] of p.niveles) s.append(Object.assign(nodo('option', t), { value: v }));
  s.value = p.nivel;
  const poner = async () => {
    try {
      await pedir('nivel', { nivel: s.value });
      location.reload();
    } catch (e) {
      s.value = p.nivel;
      if ($('aviso')) avisar(e.message);
    }
  };
  // Al ponerlo se vuelve a cargar la página. Con el teclado y la lista cerrada, cada flecha ya elige otro: se espera a Intro, y si se sale sin pulsarlo se queda como estaba
  const falta = nodo('small', undefined, 'pulsa-intro');
  let conFlechas = false;
  falta.setAttribute('role', 'status');
  s.onkeydown = e => {
    if (e.key === 'Enter' && s.value !== p.nivel) { e.preventDefault(); return poner(); }
    if (e.key === ' ' || e.altKey) conFlechas = false;  // abre la lista: lo que se elija en ella ya está elegido
    else if (/^(Arrow|Home|End|Page)|^\S$/.test(e.key)) conFlechas = true;
  };
  s.onpointerdown = () => { conFlechas = false; };
  s.onchange = () => { if (conFlechas) falta.textContent = s.value === p.nivel ? '' : 'Pulsa Intro para verlo así.'; else poner(); };
  s.onblur = () => { if (conFlechas) { s.value = p.nivel; falta.textContent = ''; } };
  l.append(s, falta);
  return l;
}

// Qué le toca a este cliente y cómo lo quiere ver quien lo abre: se pide una vez por pantalla. El nivel de la última vez se pone ya,
// antes de que conteste, para que la pantalla no cambie a la vista.
let suPerfil = null;
let GLOSARIO = {};  // las palabras que se explican al tocarlas, en los niveles llanos (`niveles.GLOSARIO`)
const perfil = () => suPerfil ??= fetch('/api/perfil').then(r => r.json()).then(p => {
  document.documentElement.dataset.nivel = p.nivel || '';
  GLOSARIO = p.glosario || {};
  if (LLANOS.includes(p.nivel)) {  // en «Emitir», «Emitir» es también el botón, y ese no cambia
    const suyas = SECCIONES.flatMap(([, enlaces]) => enlaces).filter(([, ruta]) => p.llano?.[ruta] && !(ruta === '/emitir' && location.pathname === ruta));
    NOMBRES_LLANOS = { ...PARTES_LLANAS, ...Object.fromEntries(suyas.map(([nombre, ruta]) => [nombre, p.llano[ruta]])) };
    nombrar(document.querySelector('main'));
  }
  recordar('nivel', p.nivel || '');
  return p;
}).catch(() => null);
document.documentElement.dataset.nivel = recordado('nivel');
const LLANOS = ['paso', 'sencillo'];  // los niveles que dicen las cosas sin jerga
// En ellos «la sede» es «la web de Hacienda»: lo que el programa manda ya escrito para todos (qué se hace allí al corregir algo)
const suWeb = t => LLANOS.includes(document.documentElement.dataset.nivel) ? String(t).replace(/\bla sede\b/g, 'la web de Hacienda') : t;
// Lo que en la página lleva `data-llano` se dice así en esos niveles (el texto de la etiqueta, no lo que lleve dentro)
function decirLlano(raiz = document) {
  for (const e of raiz.querySelectorAll('[data-llano]')) (e.firstElementChild ? e.firstChild : e).textContent = e.dataset.llano;
}
// Lo que ya estaba puesto en la página cuando se supo el nivel
function nombrar(raiz) {
  const t = document.createTreeWalker(raiz ?? document.body, NodeFilter.SHOW_TEXT);
  while (t.nextNode()) if (t.currentNode.data.includes('«')) t.currentNode.data = conSuNombre(t.currentNode.data);
  for (const a of (raiz ?? document.body).querySelectorAll('a[href^="/"]')) if (Object.hasOwn(NOMBRES_LLANOS, a.textContent.trim())) a.textContent = NOMBRES_LLANOS[a.textContent.trim()];
}
// Lo que no cabe en su casilla de una tabla se lee entero al pararse encima
document.addEventListener('mouseover', e => {
  const i = e.target.closest('td input:not([type]), td input[type="text"], td select, #datos select');
  if (!i || (i.title && i.title !== i.dataset.entero)) return;
  const entero = i.tagName === 'SELECT' ? (i.selectedOptions[0] || {}).text || '' : i.scrollWidth > i.clientWidth + 1 ? i.value : '';
  i.title = i.dataset.entero = entero;
});
// En «paso a paso», lo marcado `de-mas` no sale hasta que se pide con un botón `data-ver-todo` (o tiene una duda dentro); `solo-paso`
// es lo que solo sale ahí: la guía de cada pantalla. Todo en la hoja de estilo; aquí, solo el botón.
document.addEventListener('click', e => {
  if (e.target.closest('[data-ver-todo]')) {
    document.querySelector('main').classList.add('todo');
    pideMas();
  }
});
document.addEventListener('toggle', e => { if (e.target.open && e.target.matches?.('details.cuentas')) pideMas(); }, true);

// Quien en «paso a paso» abre una y otra vez lo que ese nivel guarda, quizá ya quiere «Sencillo»: se le propone, y decide él. Se cuenta
// en este navegador; si dice que no, no se vuelve a proponer.
const VECES_PARA_PROPONER = 6;
function pideMas() {
  if (document.documentElement.dataset.nivel !== 'paso' || $('subir')) return;
  if (recordado('no-subir')) return;
  const n = Number(recordado('pide-mas')) + 1;
  recordar('pide-mas', n);
  if (n < VECES_PARA_PROPONER) return;
  const caja = nodo('div'), si = nodo('button', 'Pasar a «Sencillo»', 'usar'), no = nodo('button', 'No, seguir así', 'usar');
  caja.id = 'subir';
  caja.setAttribute('role', 'status');
  si.type = no.type = 'button';
  si.onclick = async () => {
    try {
      await pedir('nivel', { nivel: 'sencillo' });
      recordar('pide-mas', '');
      location.reload();
    } catch (e) {
      if ($('aviso')) avisar(e.message);
    }
  };
  no.onclick = () => {
    recordar('pide-mas', '');
    recordar('no-subir', 1);
    caja.remove();
  };
  caja.append(nodo('span', 'Abres a menudo lo que «Paso a paso» deja guardado. En «Sencillo» está siempre a la vista, con las mismas palabras. Se cambia cuando quieras, al pie del menú.'), si, no);
  document.body.append(caja);
}

// La primera vez que alguien abre una pantalla sin haber dicho cómo la quiere ver (quien no pasó por la puerta, o un usuario de un
// despacho): las dos preguntas de la puerta. «Dejarlo como está» (o Esc) guarda el nivel que ya tiene, y no se pregunta más.
function preguntarNivel(p) {
  if (p.nivel_elegido !== false || $('pregunta-nivel')) return;
  const d = nodo('dialog'), f = nodo('form'), seguir = nodo('button', 'Seguir', 'principal'), dejar = nodo('button', 'Dejarlo como está, con todo a la vista', 'usar');
  d.id = 'pregunta-nivel';
  d.setAttribute('aria-labelledby', 'pregunta-nivel-titulo');
  const titulo = nodo('h2', '¿Cómo quieres ver el programa?');
  titulo.id = 'pregunta-nivel-titulo';
  const grupo = (leyenda, nombre, opciones, puesta = 0) => {
    const fs = nodo('fieldset');
    fs.append(nodo('legend', leyenda), ...opciones.map(([valor, texto], i) => {
      const l = nodo('label', undefined, 'marca'), r = nodo('input');
      Object.assign(r, { type: 'radio', name: nombre, value: valor, checked: i === puesta });
      l.append(r, ` ${texto}`);
      return l;
    }));
    return fs;
  };
  seguir.type = 'submit';
  dejar.type = 'button';
  f.append(titulo,
    grupo('¿Llevas las cuentas de otras personas o negocios?', 'otros', [['', 'No, solo las mías'], ['si', 'Sí']], p.persona ? 1 : 0),  // quien es de un despacho, sí
    grupo('¿Has presentado tú alguna vez los impuestos de un trimestre?', 'experiencia',
      [['nunca', 'Nunca'], ['alguna', 'Sí, alguna vez'], ['casillas', 'Sí, y me manejo con los modelos y sus casillas']]),
    seguir, dejar,
    nodo('p', 'Con esto el programa enseña más o menos cosas y las dice con más o menos jerga. Las cuentas son las mismas, y se cambia cuando quieras al pie del menú, en «Cómo lo quieres ver».', 'tenue'));
  const guardar = async cuerpo => {
    try {
      await pedir('nivel', cuerpo);
      location.reload();
    } catch (e) {
      d.close();
      if ($('aviso')) avisar(e.message);
    }
  };
  f.onsubmit = e => { e.preventDefault(); guardar({ otros: f.otros.value === 'si', experiencia: f.experiencia.value }); };
  dejar.onclick = () => guardar({ nivel: p.nivel });
  d.addEventListener('cancel', e => { e.preventDefault(); guardar({ nivel: p.nivel }); });
  d.append(f);
  document.body.append(d);
  d.showModal();
}

// Mandar facturas desde el móvil (`movil`): el programa abre un acceso en la red de casa y enseña su dirección como QR. Lo abre y lo
// cierra quien está delante; mientras el cuadro está a la vista se va diciendo lo que llega.
async function abrirMovil() {
  let d = $('movil');
  if (!d) {
    d = nodo('dialog');
    d.id = 'movil';
    d.setAttribute('aria-labelledby', 'movil-titulo');
    document.body.append(d);
    d.addEventListener('click', e => { if (e.target === d) d.close(); });
    d.addEventListener('close', () => clearInterval(d.reloj));
  }
  const cambiar = async abrir => {
    try {
      const v = await pedir('movil', { abrir });
      if (v.error) return decir(v.error);
      pintar(v);
    } catch (e) {
      decir(e.message);
    }
  };
  const decir = texto => { d.querySelector('.error')?.remove(); d.append(nodo('p', texto, 'error')); };
  const pintar = v => {
    if (d.open && d.visto === JSON.stringify(v)) return;  // se mira cada cinco segundos: sin nada nuevo no se toca, que se perdía el sitio de quien va con el teclado
    d.visto = JSON.stringify(v);
    const titulo = nodo('h2', 'Mandar facturas desde el móvil'), cerrar = nodo('button', 'Cerrar', 'usar'), aqui = d.contains(document.activeElement) && document.activeElement.textContent;
    titulo.id = 'movil-titulo';
    titulo.tabIndex = -1;
    cerrar.type = 'button';
    cerrar.onclick = () => d.close();
    const partes = [titulo];
    if (v.abierto) {
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), n = v.qr.length, borde = 4;
      svg.setAttribute('viewBox', `0 0 ${n + borde * 2} ${n + borde * 2}`);
      svg.setAttribute('role', 'img');
      svg.setAttribute('aria-label', 'Código QR con la dirección para el móvil');
      const camino = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      camino.setAttribute('d', v.qr.flatMap((fila, y) => fila.map((negro, x) => negro ? `M${x + borde} ${y + borde}h1v1h-1z` : '')).join(''));
      svg.append(camino);
      const quitar = nodo('button', 'Cerrar el acceso', 'usar');
      quitar.type = 'button';
      quitar.onclick = () => cambiar(false);
      partes.push(nodo('p', 'Con el móvil en la misma wifi que este ordenador, abre la cámara y apunta a este código. Se abre una página para hacer la foto de cada factura (o de varias hojas juntas) y mandarla.'),
        svg, nodo('p', v.url, 'direccion'),
        nodo('p', `El acceso se cierra solo a los ${v.minutos} minutos sin usarse, o al cerrar el programa. No va por Internet: solo funciona dentro de tu red, y lo que se manda va cifrado con una clave que solo lleva este código.`, 'tenue'),
        quitar);
    } else {
      const abrir = nodo('button', 'Abrir el acceso desde el móvil', 'principal');
      abrir.type = 'button';
      abrir.onclick = () => cambiar(true);
      partes.push(nodo('p', 'Haz una foto a cada factura con el móvil y llegará a esta carpeta. El programa abre un acceso en tu red (la wifi de casa o del local) y te enseña un código para abrirlo con la cámara.'), abrir);
    }
    if (v.llegadas.length) {
      const ul = nodo('ul');
      ul.append(...v.llegadas.slice(0, 5).map(f => nodo('li', f.replace(/^portal-\d{8}-\d{6}-(\d+-)?/, ''))));
      partes.push(nodo('h3', 'Lo último que ha llegado'), ul);
    }
    if (v.sin_leer) {
      const ir = nodo('a', v.sin_leer === 1 ? 'Leerlo' : 'Leerlos');
      ir.href = '/';
      const falta = nodo('p', v.sin_leer === 1 ? 'Hay un fichero en la carpeta que todavía no se ha leído. '
        : `Hay ${v.sin_leer} ficheros en la carpeta que todavía no se han leído. `, 'tenue');
      falta.append(ir, ' en «Facturas».');
      partes.push(falta);
    }
    if (v.extractos) {
      const ir = Object.assign(nodo('a', v.extractos === 1 ? 'Añadirlo' : 'Añadirlos'), { href: '/banco' }), falta = nodo('p', v.extractos === 1 ? 'Hay un extracto del banco sin añadir. ' : `Hay ${v.extractos} extractos del banco sin añadir. `, 'tenue');
      falta.append(ir, ' en «Banco».');
      partes.push(falta);
    }
    partes.push(cerrar);
    const bajado = d.scrollTop;
    d.replaceChildren(...partes);
    if (!d.open) return;
    ([...d.querySelectorAll('button, a')].find(x => x.textContent === aqui) || titulo).focus();
    d.scrollTop = bajado;
  };
  try {
    pintar(await pedir('movil'));
  } catch (e) {
    return $('aviso') && avisar(e.message);
  }
  if (!d.open) d.showModal();
  $('movil-titulo').focus();  // el navegador se iba al primer botón, que está abajo, y el código salía cortado
  d.scrollTop = 0;
  clearInterval(d.reloj);
  d.reloj = setInterval(async () => { try { pintar(await pedir('movil')); } catch { /* ya se verá */ } }, 5000);
}
document.addEventListener('click', e => { if (e.target.closest('[data-movil]')) abrirMovil(); });

// Lo que se arrastra hasta la página: `hacer(ficheros)`, también los de una carpeta entera. Sin esto, el navegador abre el fichero y se va de la página
function alSoltar(hacer, puede = () => true) {
  const trae = e => e.dataTransfer?.types.includes('Files'), marcar = si => document.body.classList.toggle('soltando', si);
  document.addEventListener('dragover', e => {
    if (!trae(e)) return;
    e.preventDefault();
    marcar(puede());
  });
  document.addEventListener('dragleave', e => { if (!e.relatedTarget) marcar(false); });
  document.addEventListener('drop', async e => {
    if (!trae(e)) return;
    e.preventDefault();
    marcar(false);
    if (!puede()) return;
    const entradas = [...e.dataTransfer.items].map(x => x.webkitGetAsEntry?.()).filter(Boolean), sueltos = [...e.dataTransfer.files];
    const ficheros = entradas.some(x => x.isDirectory) ? (await Promise.all(entradas.map(deDentro))).flat() : sueltos;
    if (ficheros.length) hacer(ficheros);
  });
}
async function deDentro(entrada) {  // los ficheros de una carpeta y de las que lleve dentro, sin los ocultos
  if (entrada.name.startsWith('.')) return [];
  if (!entrada.isDirectory) return [await new Promise((bien, mal) => entrada.file(bien, mal))].filter(Boolean);
  const lector = entrada.createReader(), dentro = [];
  for (let trozo; (trozo = await new Promise((bien, mal) => lector.readEntries(bien, mal))).length;) dentro.push(...trozo);  // van de cien en cien
  return (await Promise.all(dentro.map(deDentro))).flat();
}

// Subraya en `e` (un elemento con solo texto) la primera palabra del glosario que lleve; al tocarla, sale lo que quiere decir.
function glosar(e) {
  const texto = e.textContent, bajo = texto.toLowerCase();
  const [termino, donde] = Object.keys(GLOSARIO).sort((a, b) => b.length - a.length).map(t => [t, bajo.indexOf(t.toLowerCase())]).find(([, i]) => i >= 0) || [];
  if (!termino) return e;
  const s = nodo('span', texto.slice(donde, donde + termino.length), 'termino');
  s.tabIndex = 0;
  s.setAttribute('role', 'button');
  s.dataset.glosa = GLOSARIO[termino];
  e.replaceChildren(texto.slice(0, donde), s, texto.slice(donde + termino.length));
  return e;
}
function verGlosa(s) {
  const vieja = $('glosa'), de = vieja?.dataset.de;
  vieja?.remove();
  document.querySelector('.termino[aria-describedby]')?.removeAttribute('aria-describedby');
  if (!s || de === s.textContent + s.dataset.glosa) return;  // tocar otra vez la misma la cierra
  const g = nodo('div', s.dataset.glosa), r = s.getBoundingClientRect();
  g.id = 'glosa';
  g.setAttribute('role', 'tooltip');
  g.dataset.de = s.textContent + s.dataset.glosa;
  document.body.append(g);
  s.setAttribute('aria-describedby', 'glosa');
  decir(s.dataset.glosa);  // sale al final de la página: con un lector de pantalla parecía que no pasaba nada
  // el sitio de la palabra viene en puntos de la ventana; el de la explicación se pone en los de la página, que llevan el tamaño elegido
  g.style.top = `${(r.bottom + scrollY) / tamano + 6}px`;
  g.style.left = `${Math.max(8, Math.min(r.left + scrollX, scrollX + innerWidth - g.getBoundingClientRect().width - 8) / tamano)}px`;
}
document.addEventListener('click', e => {
  const s = e.target.closest?.('.termino');
  if (s) e.preventDefault();  // dentro de un renglón que se abre, tocar la palabra no lo abre
  verGlosa(s);
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') return verGlosa(null);
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches?.('.termino')) {
    e.preventDefault();
    verGlosa(e.target);
  }
});

// Quién lo tiene abierto y con qué papel, junto al nombre del cliente: solo salía al pie del menú, y no se veía que se había entrado como otra persona
const PAPEL = { titular: 'titular', contable: 'contable', consulta: 'solo consulta' };
function quienSoy(p) {
  if (!p.persona && !p.solo_ver) return '';
  return [p.persona && (p.personas?.[p.persona] || p.persona), p.solo_ver ? 'solo consulta' : PAPEL[p.papel]].filter(Boolean).join(', ').replace(/^./, x => x.toUpperCase());
}

async function ajustarSecciones(nav) {
  const p = await perfil();
  if (!p) return;
  const cliente = document.querySelector('body > header h1');
  if (quienSoy(p) && cliente) {  // debajo del nombre: al lado, en un portátil, la cabecera ya no cabía en un renglón
    const caja = nodo('div', undefined, 'de-quien');
    cliente.before(caja);
    caja.append(cliente, nodo('p', quienSoy(p), 'quien-soy'));
  }
  soloMirar(p.solo_ver);
  preguntarNivel(p);
  const fuera = new Set([...(p.contabilidad ? [] : ['/contabilidad']), ...(p.despacho ? [] : ['/propuestas', '/portal']),
    ...(p.honorarios ? [] : ['/honorarios'])]);
  for (const a of nav.querySelectorAll('a')) {
    if (fuera.has(a.getAttribute('href')) && a.getAttribute('aria-current') !== 'page') a.closest('li').hidden = true;
  }
  // El nivel de quien lo usa recorta sobre lo anterior y dice las secciones en llano. Lo que quita sigue en Ctrl + K.
  for (const a of nav.querySelectorAll('.grupo a')) {
    const ruta = a.getAttribute('href'), li = a.closest('li');
    if (p.llano?.[ruta]) a.textContent = p.llano[ruta];
    if ((p.fuera_de_nivel || []).includes(ruta) && a.getAttribute('aria-current') !== 'page' && !li.hidden) {
      li.hidden = true;
      li.dataset.nivel = 'fuera';
    }
  }
  for (const g of nav.querySelectorAll('.grupo')) g.hidden = ![...g.querySelectorAll('li')].some(li => !li.hidden);
  if (p.niveles) [...nav.querySelectorAll('.tema')].at(-1).after(selectorNivel(p));
  if (p.volver) {  // abierta desde la puerta del programa: volver a elegir cliente
    const a = nodo('a', p.nivel === 'profesional' ? '← Otros clientes' : '← Otro negocio', 'volver');
    a.href = p.volver;
    nav.insertBefore(a, nav.querySelector('.grupo'));
  }
  if (p.ejemplo) {  // un negocio inventado (`demo`): que no se tome por uno de verdad
    const a = nodo('a', 'Datos inventados: qué probar', 'inventado');
    a.href = '/ayuda#ejemplo';
    nav.prepend(a);
  }
  const ayuda = nodo('a', 'Ayuda', 'version');
  ayuda.href = '/ayuda';
  nav.append(ayuda);
  if (p.version) {  // qué versión es y qué cambió en cada una (con la declaración responsable de esa versión)
    const v = nodo('a', `Versión ${p.version}`, 'version');
    v.href = '/declaracion#cambios';
    nav.append(v);
  }
  if (p.aviso) nav.append(nodo('p', p.aviso, 'borrador'));  // en todas las pantallas: no es asesoría y aquí no se presenta nada
  if (quienSoy(p)) nav.append(nodo('p', quienSoy(p), 'quien'));
}
secciones();

// Un aviso con su gravedad, dicha con palabras y no solo con el color: «antes» impide presentar (boli rojo), «revisa» hay que mirarlo
// (rotulador), «ojo» es para saberlo (lápiz).
const GRAVEDAD = { antes: 'Antes de presentar', revisa: 'Revisa', ojo: 'Para saber' };
// `donde`: el sitio en que se arregla (`donde.py`), si se sabe
function avisoLi(texto, gravedad = 'revisa', rotulo = GRAVEDAD[gravedad], donde = null) {
  const li = nodo('li', undefined, `aviso-${gravedad}`);
  li.append(nodo('span', rotulo, 'gravedad'), ' ', nodo('mark', texto), ...irAhi(donde));
  if (texto.includes('«Venir de otro programa»') && location.pathname !== '/venir') {  // esa página no está en el menú
    const a = nodo('a', 'Ir allí');
    a.href = '/venir';
    li.append(' ', a);
  }
  return li;
}

function irAhi(donde) {
  if (!donde) return [];
  const a = nodo('a', donde.texto, 'ir-ahi');
  a.href = donde.enlace;
  return [' ', a];
}

// Lo que se preparó para presentar (`preparado.py`), fijo debajo del botón: qué día, cada modelo con lo que sale en él y su fichero, lo que falta, la carpeta y qué
// hacer después. `x`: null si no hay nada; `pasos`: lo que hay que hacer con los ficheros; `nombre(m)`: cómo se llama un modelo aquí
function pintarPreparado(caja, x, llano, pasos) {
  caja.hidden = !x;
  if (!x) return;
  const sede = x.ficheros.filter(f => f.modelo), excel = x.ficheros.filter(f => !f.modelo && f.esta), partes = [nodo(caja.matches('section') ? 'h2' : 'h3', 'Lo preparado'), nodo('p', `El ${momento(x.cuando).replace(' ', ' a las ')}.`, 'tenue')];
  const avisos = nodo('ul', undefined, 'avisos-preparado');
  if (x.viejo && x.presentado) avisos.append(avisoLi('Algo ha cambiado desde entonces, pero esto ya consta como presentado: lo que haya que corregir sale arriba, en «Corregir lo presentado».', 'ojo'));
  else if (x.viejo) avisos.append(avisoLi('Las cuentas o los datos han cambiado desde entonces, y estos ficheros llevan lo de antes: vuelve a prepararlos.', 'antes', 'Ya no coincide'));
  else if (x.libros_de) avisos.append(avisoLi(`Los libros de la carpeta son los del ${x.libros_de}.º trimestre, que se preparó después. Para tener los de este, vuelve a prepararlo.`));
  avisos.append(...x.faltan.map(f => avisoLi((llano && f.llano) || f.texto, 'revisa', 'Para los ficheros de Hacienda', f.donde)));
  if (avisos.children.length) partes.push(avisos);
  if (sede.length) {
    const ul = nodo('ul', undefined, 'preparados');
    ul.append(...sede.map(f => {
      const li = nodo('li'), de = f.de ? ` de ${f.de}` : '';
      li.append(nodo('b', llano && f.llano ? `${f.llano} (${f.modelo})${de}` : `Modelo ${f.modelo}${de}`), nodo('span', f.sale), nodo('small', f.esta ? f.fichero : `${f.fichero}: ya no está en la carpeta`));
      return li;
    }));
    partes.push(ul);
  }
  if (excel.length) partes.push(nodo('p', `${sede.length ? 'Y para ti' : 'Para ti'}, en Excel: ${excel.map(f => f.que ? `${f.que} (${f.fichero})` : f.fichero).join('; ')}.`, 'excel'));
  const abrir = nodo('button', 'Abrir la carpeta', 'usar');
  abrir.type = 'button';
  abrir.title = x.carpeta;
  abrir.onclick = async () => {
    const r = await pedir('carpeta/abrir', { de: 'trimestres' }).catch(e => ({ error: e.message }));
    if (r.error) avisar(r.error);
  };
  partes.push(abrir);
  if (sede.length && !x.viejo && !x.presentado) {
    const ol = nodo('ol'), p = nodo('p'), como = nodo('a', 'Cómo se hace, paso a paso');
    ol.append(...pasos.map(t => nodo('li', t)));
    como.href = '/ayuda#presentar-en-hacienda';
    p.append(como);
    partes.push(nodo('h3', 'Qué hacer ahora'), ol, p);
  }
  caja.replaceChildren(...partes);
}

// Poner o quitar una marca de presentado puede llevarse algo más por delante (`cuentas.antes_de_marcar`, `antes_de_quitar`): se dice, y lo decide quien lo pide. `poner(caja)` la deja en su
// sitio de la página y `hacer(botón, suyo, dicho)` repite lo pedido, ya contestado
function preguntarAntes(b, q, poner, hacer, corregir = () => { location.href = q.corregir; }) {
  const caja = nodo('div'), botones = nodo('p', undefined, 'botones');
  const boton = (texto, alPulsar) => { const x = nodo('button', texto, 'usar'); x.type = 'button'; x.onclick = alPulsar; botones.append(x); };
  caja.id = 'pregunta';
  caja.setAttribute('role', 'group');
  caja.setAttribute('aria-label', q.textos.join(' '));
  caja.tabIndex = -1;
  if (q.corregir) boton('Ir a corregirlo', () => { caja.remove(); corregir(); });
  for (const { texto, dicho, ...suyo } of q.opciones) boton(texto, e => hacer(e.target, { ...suyo, seguro: true }, dicho));
  boton('Dejarlo como está', () => { caja.remove(); b.focus(); });
  caja.append(...q.textos.map(t => nodo('p', t)), botones);
  $('pregunta')?.remove();
  poner(caja);
  caja.focus();  // no el primer botón: con Intro dos veces seguidas se contestaba sin leer
}

// Ctrl + K (o ⌘ + K): un solo sitio para ir a una pantalla, buscar una factura o llegar a lo que espera en «Para decidir». Se busca sin
// tildes ni mayúsculas, con todas las palabras escritas; los importes valen como se escriban («1100», «1.100» o «1.100,00»).
const sinTildes = s => String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const ORDENES = { lista: null, cargando: null }, MODELOS_Y_APARTADOS = 'Modelos y apartados', OTROS_CLIENTES = 'Otros clientes';

async function cosasDeOrdenes() {
  const fijas = [];
  for (const a of document.querySelectorAll('#secciones a[href]')) {
    if (!a.closest('li[hidden]:not([data-nivel])') && !a.classList.contains('version')) fijas.push({ grupo: 'Ir a', texto: a.textContent.trim(), enlace: a.getAttribute('href') });
  }
  if (!fijas.length) for (const [, enlaces] of SECCIONES) for (const [texto, ruta] of enlaces) fijas.push({ grupo: 'Ir a', texto, enlace: ruta });
  fijas.push({ grupo: 'Ir a', texto: 'Venir de otro programa', enlace: '/venir', extra: 'importar traer excel csv libro libros gestoría justificantes' });  // no está en el menú
  fijas.push({ grupo: 'Ir a', texto: 'Ayuda', enlace: '/ayuda' });
  const pedidas = ['sitios', 'facturas', 'decidir', 'emitidas', 'clientes'].map(r => fetch('/api/' + r).then(x => x.ok ? x.json() : {}).catch(() => ({})));
  const llano = LLANOS.includes(document.documentElement.dataset.nivel);  // los modelos de este negocio y los apartados de «Trimestre» y «Año»: «renta», «347», «bienes»
  for (const x of (await pedidas[0]).sitios || []) if (x.llano || !llano) fijas.push({ grupo: MODELOS_Y_APARTADOS, texto: llano ? x.llano : x.texto, enlace: x.enlace, extra: `${x.texto} ${x.busca}` });
  for (const [v, t] of Object.entries(TEMAS)) fijas.push({ grupo: 'Aspecto', texto: `Aspecto: ${t.toLowerCase()}`, hacer: () => {
    guardarTema(v);
    const s = document.querySelector('#secciones .tema:not(.nivel, .tamano) select');
    if (s) s.value = v;
  } });
  if (hayTamano) for (const [v, t] of Object.entries(TAMANOS)) fijas.push({ grupo: 'Aspecto', texto: `Tamaño: ${t.toLowerCase()}`, hacer: () => {
    guardarTamano(v);
    const s = document.querySelector('#secciones .tamano select');
    if (s) s.value = v;
  } });
  const [facturas, decidir, emitidas, { clientes = [] }] = await Promise.all(pedidas.slice(1));
  for (const c of clientes) fijas.push({ grupo: OTROS_CLIENTES, texto: c.nombre, enlace: c.enlace, extra: c.nif });  // los demás del despacho, si se abrió desde la puerta
  for (const c of decidir.cosas || []) {
    fijas.push({ grupo: 'Para decidir', texto: (llano && c.llano) || c.titulo, detalle: c.rotulo || GRAVEDAD[c.gravedad] || '', enlace: '/decidir#' + encodeURIComponent(c.id), importe: c.importe });
  }
  for (const f of facturas.facturas || []) {
    const d = f.datos || {};
    fijas.push({ grupo: 'Facturas', texto: [d.emisor || f.fichero.split('/').pop(), d.numero_factura].filter(Boolean).join(' · '),
      detalle: [fecha(d.fecha), (llano ? { revisar: 'por mirar', sola: 'leída sin dudas', aprobada: 'dada por buena', apartada: 'no era una factura' }
        : { revisar: 'por revisar', sola: 'pasó sola', aprobada: 'aprobada', apartada: 'apartada' })[f.estado]].filter(Boolean).join(' · '),
      enlace: '/#' + f.id, importe: d.total, extra: `${d.nif_emisor || ''} ${f.fichero}` });
  }
  for (const f of emitidas.emitidas || []) {  // y los presupuestos
    fijas.push({ grupo: 'Emitidas', texto: [f.cliente, f.numero].filter(Boolean).join(' · '), detalle: [fecha(f.fecha), f.que].filter(Boolean).join(' · '), enlace: '/emitir#' + f.numero, importe: f.total, extra: f.nif });
  }
  for (const x of fijas) {
    const n = typeof x.importe === 'number' && x.importe ? x.importe : null;
    x.busca = sinTildes([x.grupo, x.texto, x.detalle, x.extra, n === null ? '' : `${euros(n)} ${n.toFixed(2)} ${Math.round(n)} ${euros(n).replace(/,\d\d$/, '').replaceAll('.', '')}`].join(' '));
  }
  return fijas;
}

function abrirOrdenes() {
  let d = $('ordenes');
  if (!d) {
    d = nodo('dialog');
    d.id = 'ordenes';
    d.setAttribute('aria-label', 'Buscar o ir a');
    const i = nodo('input'), ul = nodo('ul'), pie = nodo('p', '↑ ↓ para elegir · Intro para ir · Esc para cerrar', 'pie');
    i.type = 'search';
    i.placeholder = 'Buscar una factura, un proveedor, un importe, un modelo o ir a una pantalla…';
    i.setAttribute('aria-label', 'Buscar');
    i.setAttribute('role', 'combobox');
    i.setAttribute('aria-controls', 'ordenes-lista');
    ul.id = 'ordenes-lista';
    ul.setAttribute('role', 'listbox');
    d.append(i, ul, pie);
    document.body.append(d);
    d.addEventListener('click', e => { if (e.target === d) d.close(); });  // pulsar fuera cierra
    i.addEventListener('input', () => pintarOrdenes(0));
    i.addEventListener('keydown', e => {
      const ops = ul.querySelectorAll('[role="option"]'), n = ops.length, k = Number(ul.dataset.elegida || 0);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (n) pintarOrdenes((k + (e.key === 'ArrowDown' ? 1 : n - 1)) % n);
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (ops[k]) ops[k].click();
      } else if (e.key === 'Escape') {  // con algo escrito, el navegador solo borraba la casilla, y abajo dice «Esc para cerrar»
        e.preventDefault();
        d.close();
      }
    });
  }
  d.querySelector('input').value = '';
  if (!d.open) d.showModal();
  d.querySelector('input').focus();
  if (!ORDENES.cargando) ORDENES.cargando = cosasDeOrdenes().then(l => { ORDENES.lista = l; pintarOrdenes(0); });
  pintarOrdenes(0);
}

function pintarOrdenes(elegida) {
  const d = $('ordenes'), ul = d.querySelector('ul'), q = sinTildes(d.querySelector('input').value.trim());
  const palabras = q.split(/\s+/).filter(Boolean);
  const todas = ORDENES.lista || [];
  const salen = (palabras.length ? todas.filter(x => palabras.every(p => x.busca.includes(p))) : todas.filter(x => !['Facturas', 'Emitidas', MODELOS_Y_APARTADOS, OTROS_CLIENTES].includes(x.grupo))).slice(0, 40);
  ul.replaceChildren();
  ul.dataset.elegida = String(Math.min(elegida, Math.max(salen.length - 1, 0)));
  let grupo = '';
  salen.forEach((x, n) => {
    const li = nodo('li');
    li.setAttribute('role', 'option');
    li.id = `orden-${n}`;
    if (n === Number(ul.dataset.elegida)) {
      li.setAttribute('aria-selected', 'true');
      d.querySelector('input').setAttribute('aria-activedescendant', li.id);
      requestAnimationFrame(() => li.scrollIntoView({ block: 'nearest' }));
    }
    if (x.grupo !== grupo) {  // el nombre del grupo, en su propia línea (no se elige)
      grupo = x.grupo;
      ul.append(nodo('li', grupo, 'grupo'));
    }
    const t = nodo('span', x.texto, 't');
    li.append(t);
    if (x.detalle || x.importe) li.append(nodo('span', [x.detalle, typeof x.importe === 'number' && x.importe ? `${euros(x.importe)} €` : ''].filter(Boolean).join(' · '), 'd'));
    li.onclick = () => {
      d.close();
      if (x.hacer) return x.hacer();
      const [ruta, hash] = x.enlace.split('#');
      if (ruta === location.pathname && hash !== undefined) {  // misma pantalla: solo cambia lo elegido
        location.hash = hash;
        location.reload();
      } else location.href = x.enlace;
    };
    li.onmousemove = () => { if (ul.dataset.elegida !== String(n)) pintarOrdenes(n); };
    ul.append(li);
  });
  if (!salen.length) ul.append(nodo('li', ORDENES.lista ? 'Nada con eso.' : 'Cargando…', 'nada'));
}

function botonOrdenes() {
  const h = document.querySelector('body > header');
  if (!h || $('abrir-ordenes')) return;
  const b = nodo('button');
  b.type = 'button';
  b.id = 'abrir-ordenes';
  b.append(nodo('span', 'Buscar o ir a…'), nodo('kbd', /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'));
  b.onclick = abrirOrdenes;
  h.append(b);
}
botonOrdenes();
document.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    const d = $('ordenes');
    if (d && d.open) d.close(); else abrirOrdenes();
  }
});

// Desde otra pantalla se puede pedir una casilla («#2026/4/303-71»): cuando salga, se abre para ver de dónde sale y se señala un momento
function irACasilla(cual) {
  if (!cual) return;
  const buscar = () => {
    const r = document.querySelector(`[data-cual="${CSS.escape(cual)}"]`);
    if (!r) return false;
    if (r.tagName === 'DETAILS') r.open = true;
    for (let d = r.parentElement?.closest('details'); d; d = d.parentElement?.closest('details')) d.open = true;  // «Ver las cuentas», en paso a paso
    if (r.closest('.de-mas')) document.querySelector('main').classList.add('todo');  // «Ver también…», en paso a paso
    r.classList.add('señalada');
    r.scrollIntoView({ block: r.matches('h2, section') ? 'start' : 'center' });  // de un apartado, su principio
    setTimeout(() => r.classList.remove('señalada'), 2500);
    return true;
  };
  if (buscar()) return;
  const o = new MutationObserver(() => { if (buscar()) o.disconnect(); });
  o.observe(document.body, { childList: true, subtree: true });
  setTimeout(() => o.disconnect(), 8000);
}
