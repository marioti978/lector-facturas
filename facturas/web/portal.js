'use strict';
let d = null;
let enlace = null;  // el recién creado, a la vista hasta salir de la página: el programa solo guarda su huella
const ESTADOS = { abierta: 'Pendiente del cliente', respondida: 'El cliente ha contestado: míralo', cerrada: 'Cerrada' };

function boton(texto, hacer, clase = 'usar') {
  const b = nodo('button', texto, clase);
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

async function hacer(ruta, cuerpo, hecho) {
  try {
    const r = await pedir('portal/' + ruta, cuerpo);
    if (r.error) return avisar(r.error);
    d = r;
    pintar();
    if (hecho) avisar(hecho);
    return true;
  } catch (e) { avisar(e.message); }
}

// Un fichero de los que ha mandado, para abrirlo (se descarga); si ya no está donde se dejó, la factura que salió de él
function suFichero(s) {
  if (!s.esta && !s.factura) return nodo('span', `${s.nombre} (ya no está en la carpeta con ese nombre)`);
  const a = nodo('a', s.nombre);
  a.href = s.esta ? '/api/portal/fichero/' + encodeURIComponent(s.fichero) : '/#' + s.factura;
  if (s.esta) a.download = s.nombre;
  return a;
}

// Cambiar el enlace o quitarlo deja sin valer el que tiene el cliente: se pregunta antes
function conCuidado(b, texto, seguro, hacerlo) {
  const deja = () => { b.dataset.seguro = ''; b.textContent = texto; };
  b.onclick = async () => {
    if (d.activo && b.dataset.seguro !== '1') { b.dataset.seguro = '1'; b.textContent = seguro; return; }
    await hacerlo();
    deja();
  };
  b.onblur = deja;
}

async function copiar(texto, elegir) {
  try {
    await navigator.clipboard.writeText(texto);
    avisar('Copiado.');
  } catch {
    elegir();
    avisar('Selecciónalo y cópialo con Ctrl + C.');
  }
}

function pintar() {
  if (d.enlace) enlace = { url: d.enlace, creado: d.creado };
  else if (enlace?.creado !== d.creado) enlace = null;  // anulado, o cambiado desde otra ventana
  $('negocio').textContent = d.negocio ? `Portal del cliente · ${d.negocio}` : 'Portal del cliente';
  $('estado').textContent = d.activo ? `Hay un enlace activo desde el ${fecha(elDia(new Date(d.creado)))} (${d.base}/p/…). Si se ha perdido, crea otro: el anterior deja de valer.`
    : 'No hay enlace: el cliente no puede entrar.';
  if (!$('base').value) $('base').value = d.base || 'http://127.0.0.1:8350';
  $('anular').hidden = !d.activo;
  if (enlace) {
    const url = nodo('code', enlace.url);
    $('nuevo-enlace').replaceChildren(nodo('b', 'Enlace nuevo. Cópialo y mándaselo al cliente: al salir de esta página ya no se vuelve a enseñar. '), url, ' ',
      boton('Copiar', () => copiar(enlace.url, () => getSelection().selectAllChildren(url))));
  } else $('nuevo-enlace').replaceChildren();
  $('sugerencias').replaceChildren(...(d.sugerencias.length ? d.sugerencias.map(s => {
    const li = nodo('li', s.texto + ' ');
    li.append(boton('Pedírselo', () => hacer('pedir', { texto: s.texto, clave: s.clave }, 'Pedido.')));
    return li;
  }) : [nodo('li', 'El programa no ve nada que falte.', 'tenue')]));
  $('pedir-todo').hidden = d.sugerencias.length < 2;
  $('mensaje-caja').hidden = !d.mensaje;
  $('mensaje').value = d.mensaje || '';
  if (d.resueltas) avisar(d.resueltas === 1 ? 'Una petición se ha cerrado sola: ya ha llegado lo pedido.' : `${d.resueltas} peticiones se han cerrado solas: ya ha llegado lo pedido.`);
  $('peticiones').replaceChildren(...(d.peticiones.length ? d.peticiones.map(p => {
    const li = nodo('li');
    li.append(nodo('p', `${p.texto} · ${ESTADOS[p.estado]} (${fecha(elDia(new Date(p.creada)))})`, p.estado === 'respondida' ? 'marca' : undefined));
    for (const r of p.respuestas) {
      const x = nodo('p', `${fecha(elDia(new Date(r.cuando)))}: ${r.texto ? '«' + r.texto + '»' : 'ha mandado '}`, 'tenue'), s = r.fichero && d.subidas.find(s => s.fichero === r.fichero);
      if (!r.texto) x.append(s ? suFichero(s) : r.fichero);
      li.append(x);
    }
    if (p.resuelta) li.append(nodo('p', `Cerrada sola el ${fecha(elDia(new Date(p.cerrada)))}: ${p.resuelta}.`, 'tenue'));
    if (p.estado !== 'cerrada') li.append(boton('Cerrar', () => hacer('cerrar', { id: p.id }, 'Cerrada.')));
    return li;
  }) : [nodo('li', 'Nada pedido todavía.', 'tenue')]));
  // lo que ha llegado y está sin leer se lee en «Facturas», con su barra: no hace falta un terminal
  $('sin-leer').hidden = !d.sin_leer;
  $('sin-leer').replaceChildren(...(d.sin_leer ? [`${d.sin_leer === 1 ? 'Hay una factura' : `Hay ${d.sin_leer} facturas`} en la carpeta sin leer. `,
    Object.assign(nodo('a', d.sin_leer === 1 ? 'Leerla en «Facturas»' : 'Leerlas en «Facturas»'), { href: '/' })] : []));
  $('subidas').replaceChildren(...(d.subidas.length ? d.subidas.slice(0, 50).map(s => {
    const li = nodo('li', `${fecha(elDia(new Date(s.cuando)))}: `);
    li.append(suFichero(s), s.movil ? ', desde vuestro móvil' : '', s.carpeta ? ', en la carpeta «Del cliente»' : '');
    if (s.sin_anadir) li.append('. ', Object.assign(nodo('a', 'Añadirlo en «Banco»'), { href: '/banco' }));
    return li;
  }) : [nodo('li', 'Nada todavía.', 'tenue')]));
}

conCuidado($('crear'), 'Crear un enlace nuevo', 'Pulsa otra vez: el que tiene el cliente deja de valer', () => hacer('enlace', { base: $('base').value.trim() }, 'Enlace creado.'));
conCuidado($('anular'), 'Anular el enlace', 'Pulsa otra vez: el cliente ya no podrá entrar', () => hacer('anular', {}, 'Enlace anulado: el cliente ya no puede entrar.'));
$('pedir-todo').onclick = () => hacer('pedir_todo', {}, 'Pedido todo lo que faltaba.');
$('copiar').onclick = () => copiar($('mensaje').value, () => $('mensaje').select());
$('pedir').onclick = async () => { if (await hacer('pedir', { texto: $('texto').value.trim() }, 'Pedido.')) $('texto').value = ''; };  // si no se admite, no se pierde
pedir('portal').then(r => { d = r; pintar(); }).catch(e => avisar(e.message));
