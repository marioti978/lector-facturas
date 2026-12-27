'use strict';
const ESTADOS = { revisar: 'Por revisar', sola: 'Pasan solas', aprobada: 'Aprobadas', apartada: 'Apartadas' };
const VACIO = {
  revisar: 'No queda ninguna factura por revisar.',
  sola: 'Aquí salen las que el programa da por buenas sin ayuda.',
  aprobada: 'Aquí salen las que vas aprobando.',
  apartada: 'Aquí salen los ficheros que no eran facturas.',
};
const CAMPOS = ['emisor', 'nif_emisor', 'numero_factura', 'fecha', 'arancel', 'recargo', 'retencion', 'total'];
const IMPORTES = ['arancel', 'recargo', 'retencion', 'total'];
const f = $('ficha').elements;
let facturas = [], estado = 'revisar', actual = null, tocada = false, turno = 0, espera = 0, ancho = 100, enfocar = '';
let dua = false;  // si es el documento de una importación (lo dice el servidor): otras casillas
let PASO = false, LLANO = false;  // el nivel de quien lo abre (`niveles`): otras palabras y, en «paso a paso», una guía y menos casillas
let carpeta = '', soloVer = false, yo = '', PERSONAS = {};  // PERSONAS: {clave: nombre} de las del despacho, si las tiene
let choque = null;  // otra persona ha decidido la que está delante mientras se miraba: { como, seguir, boton } (`otraPersona`)
let comoVa = null;  // lo último que se sabe de lo que hay sin leer (`pintarFaltan`)

async function cargar(seguir) {
  const d = await pedir('facturas');
  facturas = d.facturas;
  if (comoVa) pintarFaltan(comoVa);  // cuántas faltan por mirar cambia con cada una que se decide: seguía diciendo «las 4 que faltan» sin quedar ninguna
  carpeta = d.carpeta;
  $('negocio').textContent = d.negocio || 'Facturas';
  const pedida = facturas.find(x => x.id === location.hash.slice(1));  // se llega desde una casilla del trimestre
  if (pedida) {
    history.replaceState(null, '', '/');
    estado = pedida.estado;
    seguir = pedida.id;
  }
  const visibles = facturas.filter(x => x.estado === estado);
  await abrir(visibles.find(x => x.id === seguir) || visibles[0] || null);
}

// Añadir facturas desde aquí, con el botón o arrastrándolas: quedan en la carpeta como si se hubieran copiado a mano. Lo que no vale se dice y se queda a la vista
$('anadir').onclick = () => $('archivo').click();
$('archivo').onchange = () => {
  const ficheros = [...$('archivo').files];
  $('archivo').value = '';
  if (ficheros.length) anadir(ficheros);
};
alSoltar(anadir, () => !soloVer && !$('anadir').disabled);
async function anadir(ficheros) {
  const caja = $('anadido'), n = ficheros.length, mal = [], una = x => x === 1;
  let nuevas = 0, estaban = 0, electronicas = 0;
  $('anadir').disabled = true;
  caja.hidden = false;
  try {
    for (const [i, x] of ficheros.entries()) {
      caja.textContent = n > 1 ? `Añadiendo ${i + 1} de ${n}: ${x.name}` : `Añadiendo ${x.name}…`;
      const r = await pedir('ficheros', x);
      if (!r.ok) mal.push(`«${x.name}» ${r.error}`);
      else if (r.estaba) estaban++;
      else nuevas++;
    }
  } catch (e) {
    mal.push(e.message);
  }
  if (nuevas) electronicas = (await pedir('ficheros/meter', { ficheros: nuevas }).catch(() => ({}))).electronicas || 0;
  const ul = nodo('ul'), ya = nodo('button', 'Vale', 'usar');
  ul.append(...mal.map(x => nodo('li', x)));
  ya.type = 'button';
  ya.onclick = () => { caja.hidden = true; };
  caja.replaceChildren(nodo('span', [nuevas ? (una(nuevas) ? 'Añadida una factura.' : `Añadidas ${nuevas} facturas.`) : '',
    electronicas ? (una(electronicas) ? 'Una factura electrónica, ya leída.' : `${electronicas} facturas electrónicas, ya leídas.`) : '',
    estaban ? (una(n) ? 'Esa ya estaba en la carpeta.' : una(estaban) ? 'Una ya estaba.' : `${estaban} ya estaban.`) : '',
    mal.length ? (una(mal.length) ? 'Una no se ha añadido:' : `${mal.length} no se han añadido:`) : ''].filter(Boolean).join(' ')), ...(mal.length ? [ul] : []), ya);
  $('anadir').disabled = false;
  if (nuevas) {
    await refrescar().catch(e => avisar(e.message));
    const v = await pedir('leer').catch(() => null);
    // sin otra cosa con que leerlas, se leen ya: es al momento y nada sale de aquí. Si hay un modelo, lo elige quien está delante
    if (v?.sin_leer && !v.leyendo && !v.local.esta && !v.api && !v.descarga.bajando) await leer({ como: 'reglas' });
    else if (v) pintarFaltan(v);
  }
}
async function abrirCarpeta() {
  const r = await pedir('carpeta/abrir', {}).catch(e => ({ error: e.message }));
  if (r.error) avisar(r.error);
}

// Lo que hay en la carpeta sin leer (lo que llega del móvil, lo que se deja a mano): se lee cuando alguien lo pide aquí
let leyendo = 0;
async function faltan() {
  const v = await pedir('leer').catch(() => null);
  if (v) pintarFaltan(v);
}

// Lo recién leído entra en la lista sin tocar la factura que se está mirando ni lo que se ha escrito en ella
async function refrescar() {
  if (!actual) return cargar();
  const d = await pedir('facturas');
  facturas = d.facturas.map(x => x.id === actual.id ? actual : x);
  pintarLista();
}

function pintarFaltan(v) {
  const caja = $('sin-leer'), n = v.sin_leer, porMirar = facturas.some(x => x.estado === 'revisar'), dicho = porMirar || !/ mirar/.test(v.dicho) ? v.dicho : '';  // «hay que mirarlas todas», ya vistas, sobra
  comoVa = v;
  // las que el lector no pudo leer y nadie ha decidido: se puede volver a intentar (falló con todas, o ahora hay otro modelo, o Tesseract)
  const malas = facturas.filter(x => x.estado === 'revisar' && (!x.reglas || x.sin_ocr && v.ocr) && x.motivos.some(m => m.texto === 'no se pudo leer') && !/\.(xml|xsig)$/i.test(x.fichero)).length;
  // y las que se leyeron sin modelo y están por mirar: con uno se leen mejor, también las fotos
  const sinModelos = facturas.filter(x => x.estado === 'revisar' && x.reglas), aMedias = v.local?.tiene || v.api ? sinModelos.length : 0;
  const sinOcr = v.ocr ? 0 : sinModelos.filter(x => x.sin_ocr).length;
  clearTimeout(leyendo);
  if (n && $('ninguna')) $('ninguna').textContent = 'Todavía no hay ninguna factura leída.';
  const dentro = v.dentro?.cuantas || 0;
  caja.hidden = !(n || v.leyendo || dicho || v.error || malas || aMedias || sinOcr || dentro);
  if (v.leyendo) {
    let barra = caja.querySelector('progress[data-leyendo]');
    if (!barra) {
      barra = nodo('progress');
      barra.dataset.leyendo = '1';
      caja.replaceChildren(nodo('span'), barra);
    }
    barra.max = v.total;
    barra.value = v.hechas;
    const dice = `Leyendo la ${Math.min(v.hechas + 1, v.total)} de ${v.total}… Puedes seguir con las demás mientras tanto.`;
    if (barra.previousSibling.textContent !== dice) barra.previousSibling.textContent = dice;  // solo si cambia: con un lector de pantalla se oía otra vez cada dos segundos
    leyendo = setTimeout(async () => {
      const w = await pedir('leer').catch(() => v);
      if (w.hechas !== v.hechas || !w.leyendo) await refrescar().catch(() => {});
      pintarFaltan(w);
    }, 2000);
    return;
  }
  const partes = [];
  if (v.error) partes.push(nodo('span', v.error, 'mal'));
  if (dicho) partes.push(nodo('span', dicho));
  if (n) {
    partes.push(nodo('span', n === 1 ? (LLANO ? 'Hay una foto o un fichero que el programa aún no ha leído.' : 'Hay un fichero sin leer en la carpeta.')
      : (LLANO ? `Hay ${n} fotos o ficheros que el programa aún no ha leído.` : `Hay ${n} ficheros sin leer en la carpeta.`)));
    const l = v.local, baja = v.descarga;
    if (baja.bajando) {
      // lo baja Ollama: aquí solo se mira cómo va
      const barra = nodo('progress'), gb = x => (x / 1e9).toFixed(1).replace('.', ',');
      if (baja.total) { barra.max = baja.total; barra.value = baja.hecho; }
      const dice = nodo('span', baja.total ? `Descargando lo que hace falta para leerlas: ${gb(baja.hecho)} de ${gb(baja.total)} GB…` : 'Empezando la descarga…');
      dice.setAttribute('aria-live', 'off');  // cambia cada dos segundos: no se va cantando
      partes.push(dice, barra);
      leyendo = setTimeout(faltan, 2000);
    } else if (!l.esta) {
      partes.push(sinModelo(n, 'principal'), nodo('span', LLANO ? 'Se lee lo que pone cada una, al momento. Lo que no esté claro, y las fotos borrosas, lo escribes tú.'
        : 'Se lee lo que dice su texto, al momento y sin instalar nada. Lo que no esté claro queda en blanco, para escribirlo.', 'tenue'));
    } else if (!l.tiene) {
      if (baja.error) partes.push(nodo('span', baja.error, 'mal'));
      partes.push(sinModelo(n, 'principal'));
      const bajar = nodo('button', 'Descargarlo', 'usar');
      bajar.type = 'button';
      bajar.title = `El modelo ${l.modelo}, con Ollama.`;
      bajar.onclick = () => leer({ descargar: true });
      partes.push(nodo('span', `${LLANO ? 'O con Ollama, que lee también las fotos: le falta una descarga' : 'O con el modelo de Ollama, que lee también las fotos: falta descargarlo'}. Se hace una sola vez, ocupa varios gigas y tarda según tu conexión.`, 'tenue'), bajar);
    } else {
      const aqui = nodo('button', n === 1 ? 'Leerlo en este ordenador' : 'Leerlos en este ordenador', 'principal');
      aqui.type = 'button';
      aqui.title = `Con el modelo ${l.modelo} de Ollama: no cuesta nada y nada sale de este ordenador.`;
      aqui.onclick = () => leer({ como: 'local' });
      partes.push(aqui, sinModelo(n, 'usar', 'Sin esperar: solo lo que dice su texto'));
    }
    if (l.esta && !LLANO && l.modelos.length > (l.tiene ? 1 : 0) && !baja.bajando) {  // quien sabe lo que es elige con cuál de los que tiene
      const cual = nodo('select');
      cual.setAttribute('aria-label', 'Modelo de Ollama con que se lee');
      if (!l.tiene) cual.append(new Option(`${l.modelo} (sin descargar)`, ''));
      cual.append(...l.modelos.map(m => new Option(m, m, false, m === l.modelo || m === l.modelo + ':latest')));
      cual.onchange = () => cual.value && leer({ modelo: cual.value });
      partes.push(cual);
    }
    if (v.api) {
      const con = nodo('button', 'Con Claude…', 'usar'), pago = nodo('span', undefined, 'pago'), tope = nodo('input'), ya = nodo('button', 'Leer con ese tope', 'usar');
      con.type = ya.type = 'button';
      tope.type = 'number';
      tope.min = '0.01';
      tope.max = '100';
      tope.step = '0.01';
      tope.value = Math.max(0.1, Math.ceil((v.coste_medio || 0.01) * n * 20) / 10).toFixed(2);
      tope.setAttribute('aria-label', 'Tope en dólares');
      pago.hidden = true;
      pago.append('Las facturas salen de este ordenador hacia la API de Claude y cuesta dinero'
        + (v.coste_medio ? ` (hasta ahora, unos ${String(v.coste_medio).replace('.', ',')} $ por factura)` : '') + '. Como mucho, ', tope, ' $ ', ya);
      con.onclick = () => { pago.hidden = false; con.hidden = true; tope.focus(); };
      ya.onclick = () => leer({ como: 'api', tope: Number(tope.value) });
      partes.push(con, pago);
    }
  }
  if (dentro) {
    const las = nodo('button', dentro === 1 ? 'Leerla también' : 'Leerlas también', 'usar'), donde = v.dentro.donde;
    las.type = 'button';
    las.title = 'Se leen donde están: no se mueven ni se copian. Desde entonces, también las que añadas a esas carpetas.';
    las.onclick = async () => { await leer({ dentro: true }); await faltan(); };
    partes.push(nodo('span', `${dentro === 1 ? 'Hay un documento' : `Hay ${dentro} documentos`} en carpetas de dentro (${donde.slice(0, 2).join(', ')}${donde.length > 2 ? ` y ${donde.length - 2} más` : ''}).`), las);
  }
  if (sinOcr) partes.push(nodo('span', sinOcr === 1 ? 'Una foto o escaneo no se ha podido leer: en este ordenador falta Tesseract, un programa gratuito.'
    : `${sinOcr} fotos o escaneos no se han podido leer: en este ordenador falta Tesseract, un programa gratuito.`), enlaceA('Cómo se instala', '/ayuda#leer-fotos'));
  else if (!n && !v.local?.esta && sinModelos.length) partes.push(enlaceA('Leer mejor las fotos y los escaneos', '/ayuda#leer-fotos'));
  if (aMedias && !n) {
    const como = LLANO ? 'Leer mejor' : 'Leer con un modelo', con = LLANO ? `, con ${v.local?.tiene ? 'Ollama' : 'Claude'}` : '';  // «un modelo», para quien empieza, es el 303
    const mejor = nodo('button', `${como} ${aMedias === 1 ? 'la que falta' : `las ${aMedias} que faltan`} por mirar${con}`, 'usar');
    mejor.type = 'button';
    mejor.title = LLANO ? 'Se leyeron solo con lo que dice su texto, y así se entienden más. Las que ya has dado por buenas no se tocan.'
      : 'Se leyeron sin modelo, solo con lo que dice su texto. Las que ya has aprobado o apartado no se tocan.';
    mejor.onclick = async () => { await leer({ releer: true, reglas: true }); await cargar().catch(e => avisar(e.message)); await faltan(); };
    partes.push(mejor);
  }
  if (malas) {
    const otra = nodo('button', malas === 1 ? 'Volver a leer la que no se pudo leer' : `Volver a leer las ${malas} que no se pudieron leer`, 'usar');
    otra.type = 'button';
    otra.title = 'Las quita de la lista y las deja sin leer, para intentarlo otra vez. Las que ya has aprobado o apartado no se tocan.';
    otra.onclick = async () => { await leer({ releer: true }); await cargar().catch(e => avisar(e.message)); await faltan(); };
    partes.push(otra);
  }
  caja.replaceChildren(...partes);
}

function enlaceA(texto, donde) {
  const a = nodo('a', texto);
  a.href = donde;
  return a;
}

// Leerlas sin ningún modelo (`reconocer`): lo que dice su texto, al momento
function sinModelo(n, clase, texto) {
  const b = nodo('button', texto || (n === 1 ? 'Leerlo' : 'Leerlos'), clase);
  b.type = 'button';
  b.onclick = () => leer({ como: 'reglas' });
  return b;
}

async function leer(como) {
  try {
    const v = await pedir('leer', como);
    if (v.error) return avisar(v.error);
    pintarFaltan(v);
  } catch (e) {
    avisar(e.message);
  }
}

// En una pantalla estrecha va todo seguido: la lista, el papel y, debajo, sus datos
const seguido = () => innerWidth / tamano <= 1000;

function pintarLista() {
  const enEstados = $('estados').contains(document.activeElement);
  $('estados').replaceChildren(...Object.entries(ESTADOS).map(([k, nombre]) => {
    const b = nodo('button', `${nombre} (${facturas.filter(x => x.estado === k).length})`);
    b.type = 'button';
    b.setAttribute('aria-current', k === estado);
    b.onclick = () => { if (dejar()) { estado = k; abrir(facturas.find(x => x.estado === k) || null); } };
    return b;
  }));
  if (enEstados) $('estados').querySelector('[aria-current="true"]')?.focus();  // se ha pintado de nuevo: con el teclado se perdía el sitio
  $('lista').replaceChildren(...facturas.filter(x => x.estado === estado).map(x => {
    const li = nodo('li'), b = nodo('button');
    b.type = 'button';
    b.append(nodo('b', x.datos.emisor || x.fichero));
    if (x.datos.total) b.append(nodo('span', euros(x.datos.total) + ' €'));
    const n = x.motivos.length;
    b.append(nodo('small', estado === 'revisar' ? (n === 1 ? minuscula(x.motivos[0].texto) : `${n} cosas que mirar`) : fecha(x.datos.fecha)));
    b.onclick = () => { if (x !== actual && dejar()) abrir(x); };
    li.setAttribute('aria-current', x === actual);
    li.append(b);
    return li;
  }));
}

// Lo escrito y sin aprobar no se pierde sin avisar: hay que pulsar dos veces
function dejar() {
  if (!tocada) return true;
  tocada = false;
  avisar('Has cambiado datos y no has aprobado la factura. Pulsa otra vez si quieres dejarla sin guardar.');
  return false;
}

async function abrir(x) {
  const primera = !turno;
  actual = x;
  tocada = false;
  clearTimeout(espera);
  sinChoque();
  const este = ++turno;
  pintarLista();
  $('casillas').hidden = !x;
  $('vacio').hidden = !!x;
  $('lupa').hidden = true;
  $('vacio').textContent = VACIO[estado];
  // con la lista vacía, una sola columna que diga qué hacer, en lugar de tres huecos
  const nada = !facturas.some(f => f.estado === estado);
  document.querySelector('main').classList.toggle('vacia', nada);
  if (nada) {
    const seguir = nodo('p', undefined, 'seguir'), otro = Object.keys(ESTADOS).find(k => k !== estado && facturas.some(f => f.estado === k));
    if (otro) {
      const b = nodo('button', `Ver ${ESTADOS[otro].toLowerCase()} (${facturas.filter(f => f.estado === otro).length})`, 'usar');
      b.type = 'button';
      b.onclick = () => { estado = otro; abrir(facturas.find(f => f.estado === otro)); };
      seguir.append(b, ' ');
    }
    const a = nodo('a', PASO ? 'Volver a Inicio, al paso siguiente' : 'Ir al trimestre');
    a.href = PASO ? '/resumen' : '/trimestre';
    seguir.append(a);
    if (soloVer) $('vacio').append(seguir);
    else if (facturas.length) $('vacio').append(nodo('br'), nodo('span', 'Las nuevas se añaden con «Añadir facturas», arrastrándolas hasta aquí o copiándolas en su carpeta.', 'tenue'), seguir);
    else empezar(a);
  }
  $('hojas').replaceChildren();
  $('hojas').hidden = false;
  $('separar').hidden = $('varias').hidden = true;
  if (!x) return;
  $('fichero').textContent = x.fichero;
  $('decidio').textContent = quienLaDecidio(x);
  $('decidio').hidden = !$('decidio').textContent;
  if (x.separada.length) {
    const n = x.separada.map(y => `«${y}»`);
    $('varias').textContent = `Llevaba ${n.length} facturas. Están cada una en su fichero: ${n.length > 3 ? `de ${n[0]} a ${n[n.length - 1]}` : n.join(', ')}.`;
    $('varias').hidden = false;
  }
  for (const c of CAMPOS) f[c].value = IMPORTES.includes(c) ? (x.datos[c] ? euros(x.datos[c]) : '') : x.datos[c];
  $('lineas').replaceChildren(...(x.datos.iva.length ? x.datos.iva : [{}]).map(linea));
  f.tique.checked = Boolean(x.datos.tique);
  $('es-tique').hidden = !x.datos.tique;
  verDua(x.dua);
  // en paso a paso, el recargo y la retención solo salen si la factura los trae (o si se duda de ellos)
  document.querySelector('#casillas .par').classList.toggle('de-mas', !x.datos.recargo && !x.datos.retencion);
  $('apartar').hidden = x.estado === 'apartada';
  $('recuperar').hidden = x.estado !== 'apartada';
  $('ficha').scrollTop = 0;
  enfocar = primera ? 'dudosa' : 'ficha';  // al abrirla, el cursor va a la primera casilla dudosa
  // en el móvil, lo primero es su papel: salía por el final de la ficha, con «Está bien» a mano y el papel con el que hay que compararla fuera de la pantalla
  if (seguido() && !primera) $('papel').scrollIntoView({ block: 'start' });
  comprobar();
  const p = await pedir('paginas/' + x.id).catch(e => ({ error: e.message }));
  if (este !== turno) return;
  $('lupa').hidden = !p.paginas;
  if (p.separable && !x.separada.length) ofrecerSeparar(x);
  if (p.electronica) return $('hojas').append(hoja(p.electronica));
  if (p.libro) return $('hojas').append(hojaDelLibro(p.libro));
  if (!p.paginas) {
    $('hojas').append(nodo('p', p.error || (p.esta && /\.(xml|xsig)$/i.test(x.fichero) ? 'Este fichero no trae una factura que el programa entienda. Pide al proveedor el PDF o apártalo.' : p.esta ? p.mal
      : `No se encuentra «${x.fichero}» en la carpeta. Si lo has llevado a otro sitio, vuelve a ponerlo en la carpeta.`)));
    return;
  }
  for (let i = 0; i < p.paginas; i++) {
    const img = nodo('img');
    img.src = `/api/paginas/${x.id}/${i}`;
    img.alt = `Página ${i + 1} de ${x.fichero}`;
    $('hojas').append(img);
  }
}

// Sin ninguna factura todavía: por dónde se empieza
function empezar(seguir) {
  const p = nodo('p', undefined, 'seguir'), luego = nodo('p', undefined, 'seguir'), botones = [['Añadir facturas', () => $('anadir').click(), 'principal'], ['Desde el móvil', abrirMovil], ['Abrir la carpeta', abrirCarpeta]];
  p.append(...botones.map(([texto, hacer, clase]) => Object.assign(nodo('button', texto, clase || 'usar'), { type: 'button', onclick: hacer })));
  luego.append(seguir);
  const que = nodo('span', LLANO ? 'Aquí van las facturas de lo que compras para tu negocio.' : 'Todavía no hay ninguna factura.');
  if (!LLANO) que.id = 'ninguna';  // lo cambia `pintarFaltan` si las hay sin leer
  $('vacio').replaceChildren(que,
    nodo('span', (LLANO ? 'Casi siempre bajan lo que pagas a Hacienda. Elígelas con el botón, arrástralas hasta esta página o hazles una foto con el móvil.'
      : 'Elígelas con el botón, arrástralas hasta esta página, mándalas desde el móvil o cópialas en su carpeta. Las electrónicas (XML) entran ya leídas.'), 'tenue'),
    p, nodo('span', `Se guardan en ${carpeta}`, 'tenue'), luego);
}

// Un PDF con varias facturas (un montón de papeles por el escáner, las del mes juntas): se lee una sola. Aquí se separa en un fichero
// por factura, y cada uno se lee como los demás
function ofrecerSeparar(x) {
  const seNota = x.estado === 'revisar' && x.motivos.some(m => /sepáralas/.test(m.texto));
  const b = nodo('button', seNota ? 'Ver las páginas y separarlas' : LLANO ? 'Aquí hay más de una factura…' : 'Lleva más de una factura…', seNota ? 'principal' : 'usar');
  b.type = 'button';
  b.onclick = () => { if (dejar()) separar(x); };
  $('varias').replaceChildren(b);
  $('varias').hidden = false;
}

async function separar(x) {
  const caja = $('separar'), este = turno;
  const volver = nodo('button', 'Es una sola: dejarlo como está', 'usar');
  volver.type = 'button';
  volver.onclick = () => { caja.hidden = true; $('hojas').hidden = false; };
  $('hojas').hidden = true;
  caja.hidden = false;
  caja.replaceChildren(nodo('p', 'Mirando las páginas…'));
  caja.scrollIntoView({ block: 'nearest' });  // en el móvil, las páginas están encima de la ficha donde se pulsa
  const v = await pedir('separar/' + x.id).catch(e => ({ error: e.message }));
  if (este !== turno) return;
  if (v.error) {
    volver.textContent = 'Volver a la factura';
    return caja.replaceChildren(nodo('p', v.error), volver);
  }
  let empiezan = new Set(v.empiezan);
  const hacer = nodo('button', '', 'principal'), lista = nodo('ol'), filas = [];
  hacer.type = 'button';
  const pintar = () => {
    let n = 0;
    filas.forEach(({ b, rotulo }, k) => {
      const empieza = empiezan.has(k + 1);
      n += empieza;
      b.setAttribute('aria-pressed', empieza);
      rotulo.textContent = empieza ? `Factura ${n}` : `sigue la ${n}`;
    });
    hacer.textContent = n > 1 ? `Separar en ${n} facturas` : 'Marca dónde empieza otra';
    hacer.disabled = n < 2;
  };
  for (let k = 1; k <= v.paginas; k++) {
    const li = nodo('li'), b = nodo('button'), rotulo = nodo('b'), img = nodo('img');
    b.type = 'button';
    b.title = k === 1 ? 'La primera página empieza siempre una factura' : 'Empieza aquí otra factura, o sigue la anterior';
    img.src = `/api/separar/${x.id}/${k}`;
    img.alt = `Página ${k}`;
    img.loading = 'lazy';
    b.append(rotulo, img, nodo('small', `Página ${k}`));
    if (k > 1) b.onclick = () => { if (!empiezan.delete(k)) empiezan.add(k); pintar(); };
    li.append(b);
    lista.append(li);
    filas.push({ b, rotulo });
  }
  const cada = (cuantas, texto) => {
    const b = nodo('button', texto, 'usar');
    b.type = 'button';
    b.onclick = () => { empiezan = new Set(filas.map((_, k) => k + 1).filter(k => (k - 1) % cuantas === 0)); pintar(); };
    return b;
  };
  hacer.onclick = async () => {
    hacer.disabled = true;
    try {
      const visibles = facturas.filter(y => y.estado === estado), siguiente = visibles[visibles.indexOf(x) + 1];
      const r = await pedir('separar', { id: x.id, empiezan: [...empiezan].sort((a, b) => a - b), visto: actual.marca || '' });
      if (r.cambiada) return otraPersona(r, 'Separarla de todos modos', () => { hacer.disabled = false; hacer.click(); });
      if (r.error) throw new Error(r.error);
      avisar(`Separada en ${r.ficheros.length} ficheros. Falta leerlos: arriba tienes el botón. El original queda en la carpeta, apartado.`);
      await cargar(siguiente && siguiente.id);
      await faltan();
    } catch (e) {
      avisar(e.message);
      hacer.disabled = false;
    }
  };
  const orden = nodo('p', undefined, 'orden');
  orden.append(hacer, cada(1, 'Cada página es una factura'), ...(v.paginas > 3 ? [cada(2, 'Cada dos páginas')] : []), volver);
  caja.replaceChildren(nodo('p', 'Mira en qué páginas empieza cada factura. Toca una página para cambiarlo.'), orden, lista);
  pintar();
}

// Una factura electrónica no tiene papel: se dibuja con lo que trae
function tablaDeHoja(titulos, filas) {
  const t = nodo('table'), cab = nodo('tr'), cuerpo = nodo('tbody');
  cab.append(...titulos.map(x => nodo('th', x)));
  cuerpo.append(...filas.map(f => { const tr = nodo('tr'); tr.append(...f.map(x => nodo('td', x))); return tr; }));
  t.append(nodo('thead'), cuerpo);
  t.tHead.append(cab);
  return t;
}

// Una que vino del libro de otro programa y no tiene su documento: lo que dice el libro
function hojaDelLibro({ leido, de, fila, registro }) {
  const h = nodo('article', undefined, 'hoja');
  h.append(nodo('p', `Traída del libro «${de}», fila ${fila}`, 'tipo'), nodo('h2', leido.emisor || 'Sin nombre'), nodo('p', leido.nif_emisor ? `NIF ${leido.nif_emisor}` : 'Sin NIF'),
    nodo('p', `Factura ${leido.numero_factura}, del ${fecha(leido.fecha)}${registro && registro !== leido.fecha ? `; registrada el ${fecha(registro)}` : ''}`),
    tablaDeHoja(['IVA', 'Base', 'Cuota'], leido.iva.map(l => [`${String(l.tipo).replace('.', ',')} %`, euros(l.base), euros(l.cuota)])));
  if (leido.recargo) h.append(nodo('p', `Recargo de equivalencia: ${euros(leido.recargo)} €`));
  if (leido.retencion) h.append(nodo('p', `Retención de IRPF: ${euros(leido.retencion)} €`));
  h.append(nodo('p', `Total: ${euros(leido.total)} €`, 'final'),
    nodo('p', 'Su documento no está en la carpeta, y hay que conservarlo. Si dejas en ella el PDF o la foto, el programa lo pone con esta factura y no la cuenta dos veces.', 'tenue'));
  return h;
}

function hoja({ leido, cliente, ficha }) {
  const h = nodo('article', undefined, 'hoja'), n = v => v.toLocaleString('es-ES', { maximumFractionDigits: 4 });
  const tabla = tablaDeHoja;
  h.append(nodo('p', `Factura electrónica ${ficha.formato}${ficha.firmada ? ', con firma que este programa no comprueba' : ', sin firma'}`, 'tipo'),
    nodo('h2', leido.emisor || 'Sin nombre'), nodo('p', `NIF ${leido.nif_emisor || 'no está'}`), nodo('p', `Factura ${leido.numero_factura}, del ${fecha(leido.fecha)}`),
    nodo('p', `Para ${cliente.nombre}, NIF ${cliente.nif || 'no está'}`));
  if (ficha.conceptos.length) h.append(tabla(['Concepto', 'Cantidad', 'Precio', 'Importe'], ficha.conceptos.map(c => [c.texto, n(c.cantidad), n(c.precio), euros(c.importe)])));
  h.append(tabla(['IVA', 'Base', 'Cuota'], leido.iva.map(l => [`${n(l.tipo)} %`, euros(l.base), euros(l.cuota)])));
  if (leido.recargo) h.append(nodo('p', `Recargo de equivalencia: ${euros(leido.recargo)} €`));
  if (leido.retencion) h.append(nodo('p', `Retención de IRPF: ${euros(leido.retencion)} €`));
  h.append(nodo('p', `Total: ${euros(leido.total)} €`, 'final'));
  if (Math.abs(ficha.a_pagar - leido.total) > 0.005) h.append(nodo('p', `A pagar: ${euros(ficha.a_pagar)} €. No coincide con el total: puede haber anticipos o suplidos.`));
  for (const p of ficha.pagos) h.append(nodo('p', [p.como || 'Pago', p.fecha && `vence el ${fecha(p.fecha)}`, `${euros(p.importe)} €`].filter(Boolean).join(', ')));
  return h;
}

function linea(l) {
  const tr = nodo('tr');
  for (const [k, nombre] of [['tipo', 'Tipo de IVA'], ['base', 'Base'], ['cuota', 'Cuota']]) {
    const td = nodo('td'), i = nodo('input');
    i.dataset.k = k;
    i.inputMode = 'decimal';
    i.setAttribute('aria-label', nombre);
    i.value = l[k] === undefined ? '' : k === 'tipo' ? String(l[k]).replace('.', ',') : euros(l[k]);
    td.append(i);
    tr.append(td);
  }
  const td = nodo('td'), b = nodo('button', '×');
  b.type = 'button';
  b.setAttribute('aria-label', 'Quitar línea');
  b.onclick = () => { tr.remove(); cambio(); };
  td.append(b);
  tr.append(td);
  return tr;
}

function verDua(si) {
  dua = !!si;
  $('casillas').classList.toggle('es-dua', dua);
}

function escrito() {
  const d = Object.fromEntries(CAMPOS.map(c => [c, f[c].value]));
  d.dua = dua;
  d.tique = f.tique.checked;
  d.iva = [...$('lineas').rows].map(tr => Object.fromEntries([...tr.querySelectorAll('input')].map(i => [i.dataset.k, i.value])));
  return d;
}

function cambio() {
  tocada = true;
  clearTimeout(espera);
  espera = setTimeout(comprobar, 250);
}

async function comprobar() {
  const este = turno, x = actual, datos = escrito();
  const r = await pedir('comprobar', { id: x.id, datos }).catch(e => { avisar(e.message); });
  if (r && este === turno && JSON.stringify(datos) === JSON.stringify(escrito())) señalar(x, r);
}

// Antes de tocar nada se enseña por qué se paró; después, solo lo que sigue sin cuadrar
function señalar(x, r) {
  verDua(r.dua);
  $('es-tique').hidden = !(f.tique.checked || r.puede_ser_tique);
  document.querySelectorAll('.nota').forEach(n => n.remove());
  document.querySelectorAll('.duda').forEach(n => n.classList.remove('duda'));
  const notas = new Map();
  const sinLeer = !tocada && x.motivos.some(m => m.texto === 'no se pudo leer');  // marcar todas las casillas no ayuda
  for (const m of [...(x.estado === 'revisar' && !tocada ? x.motivos : []), ...(sinLeer ? [] : r.avisos)]) notas.set(m.texto, m.campo);
  if (tocada) for (const m of x.motivos) if (x.estado === 'revisar' && m.campo && sinTocar(x, m.campo)) notas.set(m.texto, m.campo);
  if (notas.has('el NIF no es válido') || notas.has('falta el NIF')) notas.delete('NIF del emisor no válido o no está');
  if (notas.has('falta el número de factura')) notas.delete('sin número de factura');
  if (notas.has('falta la fecha')) notas.delete('sin fecha');
  for (const que of ['NIF', 'nombre']) if (notas.has(`ese ${que} es el tuyo, no el del proveedor`)) notas.delete(`ha tomado tu ${que} como ${que === 'NIF' ? 'emisor' : 'proveedor'}`);
  $('generales').replaceChildren();
  for (const [texto, campo] of notas) {
    const sitio = campo && document.querySelector(`[data-campo="${campo}"]`);
    if (sitio) {
      const suyo = texto.match(/^(?:con ese NIF has aprobado facturas de «(.+)», y aquí|de «.+» has aprobado facturas con otro NIF, el (\S+):)/);  // `comprobar.OTRO_NOMBRE` y `OTRO_NIF`: el de siempre, a un clic
      sitio.classList.add('duda');
      sitio.append(nota('p', texto), ...(suyo ? [conUsar('Es ', campo, suyo[1] || suyo[2])] : []));
    } else $('generales').append(nota('li', texto));
  }
  for (const [c, v] of Object.entries(x.estado === 'revisar' ? x.otra_lectura : {})) {
    const valor = c === 'total' ? euros(v) : v;
    if (f[c].value === valor) continue;
    f[c].parentElement.append(conUsar('La segunda lectura dice ', c, valor, c === 'fecha' ? fecha(v) : valor));
  }
  const total = r.datos.total, cuadra = total && Math.abs(r.suma - total) < 0.031;
  $('suma').textContent = dua ? `Se paga en la aduana: ${euros(r.suma)} €` : r.datos.iva.length ? (cuadra ? `Las cuentas cuadran: ${euros(r.suma)} €` : `El desglose suma ${euros(r.suma)} €`) : '';
  $('suma').className = cuadra && !dua ? 'bien' : '';
  $('aprobar').textContent = r.avisos.length ? (LLANO ? 'Darla por buena de todos modos' : 'Aprobar de todos modos') : x.estado === 'aprobada' ? 'Guardar cambios' : LLANO ? 'Está bien' : 'Aprobar';
  $('aprobar').dataset.avisos = r.avisos.map(a => a.texto).join('|');
  if (enfocar) {
    const donde = enfocar;
    enfocar = '';
    const dudosa = document.querySelector('#ficha .duda input, #ficha .duda select');
    if ($('estados').contains(document.activeElement)) return;  // va pasando de una pestaña a otra con el teclado
    // sin dudas, al principio de su ficha: perdido el sitio, el Tab siguiente caía en «No es una factura». Y en el móvil, siempre ahí: en una casilla saldría el teclado encima del papel
    if (dudosa && !tocada && !seguido()) dudosa.focus();
    else if (donde === 'ficha') $('fichero').focus({ preventScroll: true });
  }
}

// Una nota con un dato que se pone en su casilla al pulsarlo
function conUsar(antes, campo, valor, dicho = valor) {
  const p = nodo('p', antes, 'nota'), b = nodo('button', dicho, 'usar');
  b.type = 'button';
  b.title = 'Usar este dato';
  b.onclick = e => { e.preventDefault(); f[campo].value = valor; cambio(); };
  p.append(b);
  return p;
}

function sinTocar(x, campo) {
  if (campo === 'iva') return JSON.stringify(escrito().iva) === JSON.stringify(x.datos.iva.map(l => ({ tipo: String(l.tipo).replace('.', ','), base: euros(l.base), cuota: euros(l.cuota) })));
  return f[campo].value === (IMPORTES.includes(campo) ? (x.datos[campo] ? euros(x.datos[campo]) : '') : x.datos[campo]);
}

function nota(tipo, texto) {
  const n = nodo(tipo, undefined, 'nota');
  n.append(nodo('mark', minuscula(texto)));
  return n;
}

// Quién dio por buena o apartó la que está delante, y cuándo. De la que pasó sola, o de la que nadie ha mirado, nada
function quienLaDecidio(x) {
  if (!x.decidida || x.del_libro) return '';
  const quien = !x.decidio ? '' : x.decidio === yo ? 'ti' : PERSONAS[x.decidio] || x.decidio, cuando = `el ${momento(x.decidida).replace(' ', ' a las ')}`;
  const que = { aprobada: LLANO ? 'Dada por buena' : 'Aprobada', apartada: 'Apartada' }[x.estado];
  return que ? `${que}${quien ? ` por ${quien}` : ''} ${cuando}.` : `Dejada otra vez por revisar${quien ? ` por ${quien}` : ''} ${cuando}.`;
}

// Mientras se miraba esta factura la ha decidido otra persona (o la misma, en otra ventana). No se ha guardado nada de aquí: se dice qué ha puesto, lo escrito sigue en sus casillas y
// quien está delante elige. `seguir`: hacer lo que iba a hacer, ahora que lo sabe; `boton`: cómo se dice
function otraPersona(r, boton, seguir) {
  const suya = r.cambiada;
  facturas = facturas.map(y => y.id === suya.id ? suya : y);
  actual = suya;
  choque = { dice: r.error, boton, seguir };
  $('separar').hidden = true;
  $('hojas').hidden = false;
  $('decidio').textContent = quienLaDecidio(suya);
  $('decidio').hidden = !$('decidio').textContent;
  pintarLista();
  pintarChoque();
  $('choque').focus();
  $('choque').scrollIntoView({ block: 'nearest' });
  sinPrisa($('choque'));  // el segundo toque de quien iba deprisa caería en uno de sus botones
}
function pintarChoque() {
  if (!choque) return;
  const NOMBRES = { emisor: 'Proveedor', nif_emisor: 'NIF', numero_factura: 'Número', fecha: 'Fecha', arancel: 'Aranceles', recargo: 'Recargo', retencion: 'Retención', total: 'Total' }, ul = nodo('ul'), botones = nodo('p');
  const iva = l => l.map(x => `${x.base} al ${x.tipo} %`).join(' + ') || 'sin IVA', suyas = actual.datos.iva.map(l => ({ tipo: String(l.tipo).replace('.', ','), base: euros(l.base) }));
  const dice = (nombre, suyo, mio) => { const li = nodo('li', `${nombre}: `); li.append(nodo('b', suyo || '(vacío)'), `; aquí, ${mio || '(vacío)'}`); ul.append(li); };
  for (const [c, nombre] of Object.entries(NOMBRES)) {
    if (sinTocar(actual, c)) continue;
    const suyo = IMPORTES.includes(c) ? (actual.datos[c] ? euros(actual.datos[c]) : '') : actual.datos[c];
    if (c === 'fecha') dice(nombre, fecha(suyo), fecha(f[c].value));
    else dice(nombre, suyo, f[c].value);
  }
  if (!sinTocar(actual, 'iva')) dice('IVA', iva(suyas), iva(escrito().iva));
  if (f.tique.checked !== Boolean(actual.datos.tique)) dice('Es un tique', ...(f.tique.checked ? ['no', 'sí'] : ['sí', 'no']));
  const quedarse = nodo('button', 'Dejarla como está ahora', 'principal'), seguir = nodo('button', choque.boton, 'usar');
  quedarse.type = seguir.type = 'button';
  quedarse.onclick = () => { estado = actual.estado; cargar(actual.id).catch(e => avisar(e.message)); };
  seguir.onclick = () => { const { seguir: hacer } = choque; sinChoque(); hacer(); };
  botones.append(quedarse, ' ', seguir);
  $('choque').replaceChildren(nodo('p', choque.dice), ...(ul.children.length ? [ul] : []), botones);
  $('choque').hidden = false;
  for (const b of ['aprobar', 'apartar', 'recuperar']) $(b).disabled = true;  // antes, qué se hace con lo del otro
}
function sinChoque() {
  if (!choque) return;
  choque = null;
  $('choque').hidden = true;
  for (const b of ['aprobar', 'apartar', 'recuperar']) $(b).disabled = false;
}

async function decidir(ruta, cuerpo, hecho) {
  const botones = [$('aprobar'), $('apartar'), $('recuperar')];
  botones.forEach(b => { b.disabled = true; });
  try {
    const x = actual, visibles = facturas.filter(y => y.estado === estado);
    const siguiente = ruta === 'aprobar' && x.estado === 'aprobada' ? x : visibles[visibles.indexOf(x) + 1];
    const r = await pedir(ruta, { id: x.id, visto: x.marca || '', ...cuerpo });
    if (r.cambiada) {
      if (ruta === 'aprobar') return otraPersona(r, 'Guardar lo de aquí en su lugar', () => $('ficha').requestSubmit());
      return otraPersona(r, ruta === 'apartar' ? 'Apartarla de todos modos' : 'Volver a revisarla de todos modos', () => decidir(ruta, cuerpo, hecho));
    }
    if (!r.ok) return señalar(x, r);
    const n = r.pasan.length, cual = [cuerpo.datos?.emisor || x.datos.emisor || x.fichero, cuerpo.datos?.total ? `${cuerpo.datos.total} €` : ''].filter(Boolean).join(', ');
    const dicho = hecho.replace('{cual}', cual) + (n ? (n === 1 ? ' Con eso, otra factura pasa ya sola.' : ` Con eso, otras ${n} facturas pasan ya solas.`) : '');
    if (ruta === 'recuperar' || x.estado === 'aprobada') avisar(dicho);
    else avisarDecidido(dicho, () => volverA(x, r.marca));
    await cargar(siguiente && siguiente.id);
    sinPrisa($('botones'));  // un doble toque decidía también la siguiente, sin que nadie la hubiera visto
  } catch (e) {
    avisar(e.message);
  } finally {
    botones.forEach(b => { b.disabled = Boolean(choque); });
  }
}

// Deshacer lo que se acaba de decidir: vuelve a estar por revisar, y se abre. `visto`: cómo quedó (si después la ha decidido otra persona, eso no se deshace)
async function volverA(x, visto) {
  if (!dejar()) return;
  try {
    const r = await pedir('recuperar', { id: x.id, visto });
    if (r.cambiada) {
      estado = r.cambiada.estado;
      await cargar(x.id);
      return avisar(r.error);
    }
    if (!r.ok) return avisar(r.error || 'No se ha podido deshacer.');
    estado = 'revisar';
    await cargar(x.id);
    avisar(LLANO ? 'Deshecho: vuelve a estar por mirar.' : 'Deshecho: vuelve a estar por revisar.');
  } catch (e) {
    avisar(e.message);
  }
}

$('ficha').addEventListener('input', () => { cambio(); pintarChoque(); });
// Intro en una casilla pasa a la siguiente, como en «Emitir»: daba la factura por buena con sus dudas. Aprueba el botón, o Ctrl + Intro
$('ficha').addEventListener('keydown', e => {
  if (e.key !== 'Enter' || e.ctrlKey || e.target.tagName !== 'INPUT') return;
  e.preventDefault();
  const casillas = [...$('ficha').querySelectorAll('input, #aprobar')].filter(i => i.offsetParent && !i.disabled);
  casillas[casillas.indexOf(e.target) + 1]?.focus();
});
$('ficha').addEventListener('focusout', e => {
  if (e.target.inputMode === 'decimal' && e.target.dataset.k !== 'tipo') escribirImporte(e.target);
});
let ocupado = false;  // mientras se aprueba una no se empieza con otra: Ctrl + Intro mantenido aprobaba también las siguientes
$('ficha').addEventListener('submit', async e => {
  e.preventDefault();
  if (!actual || ocupado || $('aprobar').disabled) return;
  ocupado = true;
  try {
    // solo se aprueba «de todos modos» si el aviso ya estaba a la vista
    const x = actual, datos = escrito(), vistos = $('aprobar').dataset.avisos;
    const r = await pedir('comprobar', { id: x.id, datos }).catch(y => { avisar(y.message); });
    if (!r || x !== actual) return;  // mientras se comprobaba se ha abierto otra: esa no se aprueba con lo escrito en esta
    const ahora = r.avisos.map(a => a.texto).join('|');
    if (ahora && ahora !== vistos) {
      señalar(x, r);
      return avisar('Todavía no se ha guardado: mira lo que ha quedado marcado. Si está bien así, vuelve a pulsar.');
    }
    await decidir('aprobar', { datos, con_avisos: !!ahora }, x.estado === 'aprobada' ? 'Cambios guardados.' : LLANO ? 'Dada por buena: {cual}.' : 'Aprobada: {cual}.');
  } finally {
    ocupado = false;
  }
});
$('otra').onclick = () => { $('lineas').append(linea({})); $('lineas').lastElementChild.querySelector('input').focus(); };
$('apartar').onclick = () => decidir('apartar', {}, LLANO ? 'Apartada, no era una factura: {cual}.' : 'Apartada: {cual}.');
$('recuperar').onclick = () => decidir('recuperar', {}, 'Vuelve a estar por revisar.');
for (const [id, paso] of [['mas', 25], ['menos', -25]]) $(id).onclick = () => {
  ancho = Math.min(300, Math.max(50, ancho + paso));
  $('hojas').style.setProperty('--ancho', ancho + '%');
  $('separar').style.setProperty('--ancho', ancho * 2 + 'px');
};
// Atajos: Ctrl + Intro aprueba; Alt + flecha abajo o arriba pasa a la siguiente o a la anterior de la lista
document.addEventListener('keydown', e => {
  if (document.querySelector('dialog[open]')) return;  // con un cuadro delante, lo de detrás no se toca
  if (e.key === 'Enter' && e.ctrlKey) {
    e.preventDefault();
    if (!e.repeat) $('ficha').requestSubmit();  // la tecla mantenida aprueba una, no las que vengan detrás
  } else if (e.altKey && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
    e.preventDefault();
    const visibles = facturas.filter(x => x.estado === estado), i = visibles.indexOf(actual);
    const otra = visibles[i + (e.key === 'ArrowDown' ? 1 : -1)];
    if (otra && dejar()) abrir(otra);
  }
});

window.addEventListener('beforeunload', e => { if (tocada) e.preventDefault(); });  // lo corregido y sin aprobar no se pierde por irse a otra pantalla sin que se diga

perfil().then(p => {
  soloVer = Boolean(p?.solo_ver);
  yo = p?.persona || '';
  PERSONAS = p?.personas || {};
  $('anadir').hidden = document.querySelector('header [data-movil]').hidden = soloVer;
  PASO = p?.nivel === 'paso';
  LLANO = LLANOS.includes(p?.nivel);
  if (LLANO) {
    Object.assign(ESTADOS, { revisar: 'Por mirar', sola: 'Leídas sin dudas', aprobada: 'Dadas por buenas', apartada: 'No eran facturas' });
    Object.assign(VACIO, { revisar: 'No queda ninguna factura por mirar.', aprobada: 'Aquí salen las que vas dando por buenas.' });
    decirLlano($('ficha'));
  }
  return cargar();
}).then(faltan).then(() => {
  if (location.hash !== '#anadir' || soloVer) return;  // desde «Inicio», en «paso a paso»
  history.replaceState(null, '', '/');
  $('anadir').focus();
}).catch(e => avisar(e.message));
