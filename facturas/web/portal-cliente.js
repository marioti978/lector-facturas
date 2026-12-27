'use strict';
const $ = id => document.getElementById(id);
const base = location.pathname.replace(/\/$/, '');
const euros = n => n.toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: 'always' });
const fecha = s => s ? s.slice(0, 10).split('-').reverse().join('/') : '';
const elDia = s => new Date(s).toLocaleDateString('es-ES', { day: '2-digit', month: '2-digit', year: 'numeric' });  // de un momento, aquí
const NOMBRES = { 303: 'IVA', 309: 'IVA de compras que llegan sin él', 130: 'IRPF, pago a cuenta', 131: 'IRPF, por módulos', 111: 'retenciones', 115: 'alquiler', 390: 'IVA de todo el año',
  190: 'retenciones de todo el año', 180: 'alquileres de todo el año', 347: 'operaciones con terceros', 349: 'operaciones con la UE', 369: 'IVA de otros países de la UE',
  100: 'renta', 102: 'segundo pago de la renta', 202: 'pago fraccionado de Sociedades', 200: 'Impuesto sobre Sociedades', 184: 'lo que habéis ganado y lo de cada uno' };

function nodo(tipo, texto, clase) {
  const n = document.createElement(tipo);
  if (texto !== undefined) n.textContent = texto;
  if (clase) n.className = clase;
  return n;
}

function avisar(texto) {
  $('aviso').textContent = texto;
  clearTimeout(avisar.reloj);
  avisar.reloj = setTimeout(() => { $('aviso').textContent = ''; }, 6000);
}

// Desde el móvil de quien lleva sus cuentas (`movil`), la dirección trae detrás de «#» la clave del acceso: se guarda para esta pestaña,
// se quita de la dirección y con ella va cifrado todo lo que se manda y se recibe (`portal-cifrado.js`). Si el navegador no deja
// guardar nada (hay lectores de QR y modos privados que no), la clave vale igual mientras la página esté abierta y se queda en la
// dirección, para que siga ahí si el móvil recarga la página al volver de la cámara.
const CLAVE = (() => {
  const m = location.hash.match(/^#k=([A-Za-z0-9_-]{43})$/);
  let k = m && m[1];
  try {
    if (k) {
      sessionStorage.setItem('clave:' + base, k);
      history.replaceState(null, '', location.pathname);
    } else k = sessionStorage.getItem('clave:' + base);
  } catch { /* sin sitio donde guardarla: la de la dirección, si la trae */ }
  try {
    return k ? Uint8Array.from(atob(k.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0)) : null;
  } catch {
    return null;
  }
})();
// Que el acceso va cifrado lo dice la página que da el programa (`portal_servidor`), no solo el tener la clave: sin ella, o si este
// navegador no supiera cifrar, no se manda nada; nunca en claro.
const CIFRADO = 'cifrado' in document.documentElement.dataset || Boolean(CLAVE), CON_CLAVE = Boolean(CLAVE) && CIFRADO_BIEN;
const SIN_CLAVE = 'Este acceso va cifrado y aquí falta su clave: vuelve a apuntar con la cámara al código del ordenador.';

async function llamar(ruta, cuerpo, cabeceras = {}) {
  let r;
  try {
    r = await fetch(base + ruta, cuerpo === undefined ? {} : { method: 'POST', headers: { 'X-Portal': '1', ...cabeceras }, body: cuerpo });
  } catch {
    throw new Error(CIFRADO ? 'No hay conexión con el ordenador: comprueba que el acceso sigue abierto y que el móvil está en la misma wifi.'
      : 'No hay conexión con la gestoría. Inténtalo en un rato.');
  }
  if (r.ok && /octet-stream/.test(r.headers.get('Content-Type') || '')) {  // contestación cifrada
    if (!CON_CLAVE) throw new Error(SIN_CLAVE);
    try {
      return JSON.parse(new TextDecoder().decode(abrirSobre(CLAVE, 'datos', new Uint8Array(await r.arrayBuffer()))));
    } catch {
      throw new Error(SIN_CLAVE);
    }
  }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || (CIFRADO ? 'No se ha podido: puede que el acceso se haya cerrado. Ábrelo otra vez en el ordenador.' : 'No se ha podido. Recarga la página.'));
  return d;
}

// Una subida cifrada: 2 bytes con el largo de los datos del fichero · esos datos (nombre y petición) · el fichero, todo en un sobre
async function sobreDe(fichero, peticion) {
  const datos = new TextEncoder().encode(JSON.stringify({ nombre: fichero.name, peticion: peticion || null }));
  return cerrarSobre(CLAVE, 'subir', junta(Uint8Array.of(datos.length >> 8, datos.length & 255), datos, new Uint8Array(await fichero.arrayBuffer())));
}

// Una foto del móvil pesa varios megas y no hace falta tanto para leerla: se reduce a LADO píxeles de lado mayor antes de mandarla, ya
// derecha (la cámara guarda el giro aparte). Devuelve el lienzo, o null si el navegador no sabe abrirla (un HEIC, por ejemplo): entonces
// va tal cual.
const LADO = 2400, CALIDAD = 0.85;
async function lienzo(fichero) {
  try {
    const foto = await createImageBitmap(fichero, { imageOrientation: 'from-image' });
    const escala = Math.min(1, LADO / Math.max(foto.width, foto.height)), c = nodo('canvas');
    c.width = Math.round(foto.width * escala);
    c.height = Math.round(foto.height * escala);
    const papel = c.getContext('2d');
    papel.fillStyle = '#fff';  // el JPEG no tiene transparencia: sin un fondo blanco, un PNG con el fondo transparente llegaba negro
    papel.fillRect(0, 0, c.width, c.height);
    papel.drawImage(foto, 0, 0, c.width, c.height);
    foto.close();
    return c;
  } catch {
    return null;
  }
}
const jpeg = c => c.enJpeg ??= new Promise(hecho => c.toBlob(hecho, 'image/jpeg', CALIDAD));  // una vez: lo que se guarda es lo que se manda

async function subirFoto(fichero, peticion) {
  const c = /^image\//.test(fichero.type) ? await lienzo(fichero) : null, b = c && await jpeg(c);
  // con su nombre (el que eligió quien la manda dice de qué es), ya como JPEG
  return subir(b ? new File([b], (fichero.name.replace(/\.[^.]*$/, '') || 'foto') + '.jpg', { type: 'image/jpeg' }) : fichero, peticion);
}

// De una en una y por orden: varias fotos grandes a la vez se le atragantan al móvil y al programa. Si una falla sin más, las
// siguientes salen igual
let cola = Promise.resolve();
function mandar(ficheros, peticion) {
  for (const f of [...ficheros]) cola = cola.then(() => subirFoto(f, peticion)).catch(e => avisar(e.message));
  return cola;
}

// Un PDF con una página por foto (cada una, su JPEG tal cual): lo justo del formato, sin bibliotecas.
async function pdfDe(lienzos) {
  const trozos = [], sitios = [], texto = new TextEncoder();
  let largo = 0;
  const pon = x => { const b = typeof x === 'string' ? texto.encode(x) : x; trozos.push(b); largo += b.length; };
  const objeto = (n, cuerpo, datos) => {
    sitios[n] = largo;
    pon(`${n} 0 obj\n${cuerpo}\n`);
    if (datos) { pon('stream\n'); pon(datos); pon('\nendstream\n'); }
    pon('endobj\n');
  };
  pon('%PDF-1.4\n%\u00e2\u00e3\u00cf\u00d3\n');
  const n = lienzos.length;
  objeto(1, '<< /Type /Catalog /Pages 2 0 R >>');
  objeto(2, `<< /Type /Pages /Count ${n} /Kids [${lienzos.map((_, i) => `${3 + i * 3} 0 R`).join(' ')}] >>`);
  for (const [i, c] of lienzos.entries()) {
    const foto = new Uint8Array(await (await jpeg(c)).arrayBuffer()), ancho = 595, alto = Math.round(595 * c.height / c.width);
    const dibujo = texto.encode(`q ${ancho} 0 0 ${alto} 0 0 cm /F Do Q`);
    objeto(3 + i * 3, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${ancho} ${alto}] /Resources << /XObject << /F ${5 + i * 3} 0 R >> >> /Contents ${4 + i * 3} 0 R >>`);
    objeto(4 + i * 3, `<< /Length ${dibujo.length} >>`, dibujo);
    objeto(5 + i * 3, `<< /Type /XObject /Subtype /Image /Width ${c.width} /Height ${c.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${foto.length} >>`, foto);
  }
  const tabla = largo, total = 3 + n * 3;
  pon(`xref\n0 ${total}\n0000000000 65535 f \n` + sitios.slice(1).map(s => `${String(s).padStart(10, '0')} 00000 n \n`).join(''));
  pon(`trailer\n<< /Size ${total} /Root 1 0 R >>\nstartxref\n${tabla}\n%%EOF\n`);
  return new File(trozos, `factura de ${n} hojas.pdf`, { type: 'application/pdf' });
}

// La factura de varias hojas: se van haciendo las fotos y se mandan juntas
const hojas = [];
function pintarHojas() {
  $('hojas').replaceChildren(...hojas.map((c, i) => {
    const li = nodo('li'), quitar = nodo('button', 'Quitar');
    quitar.type = 'button';
    quitar.onclick = () => { hojas.splice(i, 1); pintarHojas(); guardarHojas(); };
    li.append(c, quitar);
    return li;
  }));
  $('enviar-hojas').disabled = !hojas.length;
  $('enviar-hojas').textContent = hojas.length > 1 ? `Mandar las ${hojas.length} hojas juntas` : hojas.length ? 'Mandar esta hoja' : 'Mandar';
}
function escaner(abierto) {
  hojas.length = 0;
  guardarHojas();
  verEscaner(abierto);
}
function verEscaner(abierto) {
  pintarHojas();
  $('escaner').hidden = !abierto;
  $('escanear').hidden = abierto;
  dejarlas('Cancelar', '');
}
function dejarlas(texto, cuando) { $('dejar-hojas').textContent = texto; $('dejar-hojas').dataset.cuando = cuando; }

// Las hojas ya fotografiadas se guardan en el móvil hasta que se mandan: al volver de la cámara, muchos recargan la página, y había que hacerlas otra vez. Se quitan al
// mandarlas, al cancelar y, si se dejan a medias, al día siguiente (también las de un enlace de antes). Desde el móvil de quien lleva sus cuentas la dirección es otra cada vez, y
// las de la de antes no las podría quitar nadie: van cifradas con la clave del acceso, que se pierde al cerrar la pestaña
const UN_DIA = 86_400_000;
const guardada = async c => CON_CLAVE ? cerrarSobre(CLAVE, 'hojas', new Uint8Array(await (await jpeg(c)).arrayBuffer())) : jpeg(c);
function enElMovil(modo, hacer) {
  return new Promise((bien, mal) => {
    const abre = indexedDB.open('asiento', 1);
    abre.onupgradeneeded = () => abre.result.createObjectStore('hojas');
    abre.onerror = () => mal(abre.error);
    abre.onsuccess = () => {
      const db = abre.result, t = db.transaction('hojas', modo), r = hacer(t.objectStore('hojas'));
      t.oncomplete = () => { db.close(); bien(r.result); };
      t.onerror = t.onabort = () => { db.close(); mal(t.error); };
    };
  });
}
async function guardarHojas() {
  try {
    const van = await Promise.all(hojas.map(c => c.guardada ??= guardada(c)));
    await enElMovil('readwrite', s => van.length ? s.put({ cuando: Date.now(), van }, base) : s.delete(base));
  } catch { /* sin sitio donde guardarlas (hay modos privados que no dejan): valen mientras la página siga abierta */ }
}
async function recuperarHojas() {
  let x = null;
  try {
    await enElMovil('readwrite', s => {
      const todas = s.openCursor();
      todas.onsuccess = () => {
        const una = todas.result;
        if (!una) return;
        if (Date.now() - una.value.cuando > UN_DIA) una.delete();
        una.continue();
      };
      return todas;
    });
    x = await enElMovil('readonly', s => s.get(base));
    if (x && CON_CLAVE) x.van = x.van.map(b => new Blob([abrirSobre(CLAVE, 'hojas', b)], { type: 'image/jpeg' }));
  } catch { return; /* nada guardado, o no es de este acceso */ }
  if (!x || hojas.length) return;
  for (const b of x.van) {
    const c = await lienzo(b);
    if (c) { c.enJpeg = Promise.resolve(b); hojas.push(c); }
  }
  if (hojas.length) verEscaner(true);
}

async function subir(fichero, peticion) {
  const li = nodo('li', `${fichero.name}: enviando…`);
  (PETICIONES.get(peticion)?.enviando || $('enviando')).prepend(li);  // al lado de lo que se ha pulsado: más abajo no lo veía nadie
  try {
    if (CIFRADO && !CON_CLAVE) throw new Error(SIN_CLAVE);  // sin la clave no sale nada del móvil
    const d = CIFRADO ? await llamar('/subir', await sobreDe(fichero, peticion))
      : await llamar('/subir', fichero, { 'X-Nombre': encodeURIComponent(fichero.name), ...(peticion ? { 'X-Peticion': String(peticion) } : {}) });
    li.textContent = `${fichero.name}: recibido ✓`;
    pintar(d);
    return true;
  } catch (e) {
    li.textContent = `${fichero.name}: no se ha mandado. ${e.message}`;
    li.className = 'mal';
    return false;
  }
}

// Cada petición se pinta una vez y luego solo cambia lo que dice: al llegar datos nuevos (tras mandar un fichero en otra) se perdía lo que se
// estaba escribiendo. En `enviando`, cómo va lo que se manda en ella
const PETICIONES = new Map();
function peticion(p) {
  let x = PETICIONES.get(p.id);
  if (!x) {
    const l = nodo('label', 'Mandar el fichero', 'boton'), acciones = nodo('div', undefined, 'acciones');
    x = { li: nodo('li', undefined, 'peticion'), hecho: nodo('p', undefined, 'hecho'), fichero: nodo('input'), texto: nodo('textarea'), boton: nodo('button', 'Enviar respuesta'), enviando: nodo('ul', undefined, 'enviando') };
    PETICIONES.set(p.id, x);
    x.fichero.type = 'file';
    x.fichero.multiple = true;
    x.fichero.accept = $('ficheros').accept;
    x.fichero.onchange = () => {
      const van = [...x.fichero.files];
      x.fichero.value = '';
      mientras(x, () => mandar(van, p.id));
    };
    x.texto.placeholder = 'O escríbenos (por ejemplo: «ese cargo es personal», «no tengo esa factura»)';
    x.texto.maxLength = 1000;
    x.boton.type = 'button';
    x.boton.onclick = () => mientras(x, () => responder(p.id, x));
    x.enviando.setAttribute('aria-live', 'polite');
    l.append(x.fichero);
    acciones.append(l, x.boton);
    x.li.append(nodo('p', p.texto), x.hecho, acciones, x.texto, x.enviando);
  }
  x.hecho.hidden = p.estado === 'abierta';
  if (p.estado === 'respondida') x.hecho.textContent = `Ya nos has contestado (${p.respuestas.length}). Si falta algo, te lo diremos.`;
  return x.li;
}

// Los botones de una petición, parados mientras se manda algo en ella: con dos toques seguidos la respuesta llegaba dos veces
async function mientras(x, hacer) {
  x.fichero.disabled = x.boton.disabled = true;
  try { await hacer(); } finally { x.fichero.disabled = x.boton.disabled = false; }
}

async function responder(id, x) {
  const texto = x.texto.value, li = nodo('li', 'Enviando tu respuesta…');
  x.enviando.prepend(li);
  try {
    pintar(await llamar('/responder', JSON.stringify({ id, texto }), { 'Content-Type': 'application/json' }));
    li.textContent = 'Respuesta recibida ✓ Gracias.';
    if (x.texto.value === texto) x.texto.value = '';  // si ha seguido escribiendo, eso se queda
  } catch (e) {
    li.textContent = `No se ha enviado. ${e.message}`;
    li.className = 'mal';
  }
}

function pintarPeticiones(peticiones) {
  const lista = peticiones.map(peticion), suyas = new Set(peticiones.map(p => p.id));
  for (const [id, x] of PETICIONES) {
    if (suyas.has(id)) continue;
    if (!x.texto.value.trim()) {
      PETICIONES.delete(id);
      continue;
    }
    x.hecho.hidden = false;  // la han cerrado mientras se contestaba: lo escrito no desaparece sin decir por qué
    x.hecho.textContent = 'Ya no hace falta que contestes a esto: tu gestoría lo ha dado por cerrado.';
    x.boton.hidden = true;
    x.fichero.disabled = true;
    lista.push(x.li);
  }
  const ya = [...$('peticiones').children];
  if (!lista.length) $('peticiones').replaceChildren(nodo('li', 'Nada: no te falta nada por mandarnos. ✓'));
  else if (ya.length !== lista.length || ya.some((li, i) => li !== lista[i])) $('peticiones').replaceChildren(...lista);  // si son las mismas no se tocan: quien escribe no pierde el sitio
}

// La marca del despacho: su nombre, su logo y su color (ya comprobado para que se lea)
function marca(m) {
  if (!m) return;
  const quien = m.nombre;
  if (quien) document.title = quien;
  if (m.color) document.documentElement.style.setProperty('--marca', m.color);
  if (m.logo && $('logo').hidden) { $('logo').src = base + '/logo'; $('logo').alt = m.nombre || 'Logo de la gestoría'; $('logo').hidden = false; }
  return quien;
}

function pintar(d) {
  if (d.propio) {  // quien lleva sus cuentas, desde su móvil: solo mandar
    document.title = d.negocio || 'Mandar facturas';
    $('negocio').textContent = d.negocio || 'Mandar facturas';
    $('lema').textContent = 'Manda desde aquí tus facturas al programa: llegan a la carpeta que tienes abierta en el ordenador.';
    $('pedido').hidden = $('impuestos').hidden = true;
    $('ultimo').textContent = 'Lo último que has mandado';
    $('subidas').replaceChildren(...(d.subidas.length ? d.subidas.map(s => nodo('li', `${elDia(s.cuando)}: ${s.nombre || s.fichero.replace(/^portal-\d{8}-\d{6}-(\d+-)?/, '')}`))
      : [nodo('li', 'Todavía nada.')]));
    return;
  }
  const quien = marca(d.marca);
  // con marca, manda el nombre del despacho y debajo de quién es el portal; sin ella, como siempre
  $('negocio').textContent = quien ? quien : d.negocio ? `${d.negocio}: tu gestoría` : 'Tu gestoría';
  $('para').textContent = quien && d.negocio ? `Portal de ${d.negocio}. ` : '';
  pintarPeticiones(d.peticiones);
  const cargo = (p, c) => nodo('li', `El ${fecha(p.fecha)}, Hacienda cobra en tu cuenta ${c.importe === null ? 'el ' : `${euros(c.importe)} € del `}${c.texto[0].toLowerCase()}${c.texto.slice(1)}. No hay que presentar nada.`);
  $('plazos').replaceChildren(...(d.plazos.length ? d.plazos.flatMap(p => [...(p.modelos.length ? [nodo('li', `Hasta el ${fecha(p.fecha)}: ` + p.modelos.map(m => {
    const i = (p.importes.find(([n]) => n === m) || [])[1], ya = p.presentado || p.hechos.includes(m);  // lo ya presentado no está «a pagar»: se pagó entonces, o lo cobra Hacienda en la cuenta
    const que = p.informativos.includes(m) ? ', resumen: no se paga nada' : i === undefined ? '' : i > 0 ? ya ? `, salió a pagar ${euros(i)} €` : `, ${euros(i)} € a pagar`
      : i < 0 && (m === '130' || m === '131') ? ', nada que pagar' : i < 0 ? `, ${euros(-i)} € a favor` : ', a cero';
    const entre = p.entre > 1 && (m === '130' || m === '131') ? ` entre los ${p.entre}` : '';  // comunidad de bienes: cada uno presenta el suyo
    return `modelo ${m} (${NOMBRES[m] || ''})${que}${i > 0 ? entre : ''}${p.hechos.includes(m) && !p.presentado ? ', ya presentado' : ''}`;
  }).join('; ') + (p.presentado ? '. Ya presentado.' : '.'))] : []), ...(p.cargos || []).map(c => cargo(p, c))]) : [nodo('li', 'Nada en los próximos dos meses y medio.')]));
  $('subidas').replaceChildren(...(d.subidas.length ? d.subidas.map(s => nodo('li', `${elDia(s.cuando)}: ${s.nombre || s.fichero.replace(/^portal-\d{8}-\d{6}-(\d+-)?/, '')}`))
    : [nodo('li', 'Todavía nada.')]));
}

$('ficheros').onchange = () => { mandar($('ficheros').files); $('ficheros').value = ''; };
$('foto').onchange = () => { mandar($('foto').files); $('foto').value = ''; };
$('escanear').onclick = () => escaner(true);
$('dejar-hojas').onclick = () => {  // con hojas hechas, se pide otra vez, y no vale la segunda pulsación de un doble toque
  const antes = Number($('dejar-hojas').dataset.cuando);
  if (!hojas.length || antes && Date.now() - antes > 700) return escaner(false);
  if (!antes) dejarlas(hojas.length > 1 ? `Pulsa otra vez: se borran las ${hojas.length} hojas` : 'Pulsa otra vez: se borra la hoja', String(Date.now()));
};
$('hoja').onchange = async () => {
  for (const f of $('hoja').files) {
    const c = await lienzo(f);
    if (c) hojas.push(c);
    else avisar('Esa foto no se puede abrir aquí: mándala con «Elegir ficheros».');
  }
  $('hoja').value = '';
  verEscaner(true);
  guardarHojas();
};
$('enviar-hojas').onclick = async () => {
  $('enviar-hojas').disabled = true;
  if (await subir(hojas.length > 1 ? await pdfDe(hojas) : new File([await jpeg(hojas[0])], 'foto.jpg', { type: 'image/jpeg' }))) escaner(false);
  else $('enviar-hojas').disabled = false;
};
if (CIFRADO && !CON_CLAVE) {
  // Sin la clave no se puede mandar ni ver nada: se dice arriba, donde se queda a la vista, y se apagan los botones
  document.title = 'Mandar facturas';
  $('negocio').textContent = 'Mandar facturas';
  $('lema').textContent = SIN_CLAVE;
  $('pedido').hidden = $('impuestos').hidden = true;
  for (const x of document.querySelectorAll('input, button')) x.disabled = true;
} else {
  llamar('/datos').then(pintar).catch(e => avisar(e.message));
  recuperarHojas();
}
