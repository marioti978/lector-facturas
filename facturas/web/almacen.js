'use strict';
let d = null;
const CLASES = { compra: 'Compra', inicial: 'Inventario inicial', ajuste: 'Ajuste', venta: 'Venta' };
const num = n => exacto(n, 0);  // unidades, con los decimales que lleven (0,125 kg)

function tabla(cols, filas) {
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...cols.map(x => nodo('th', x)));
  b.append(...filas);
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  return t;
}

function boton(texto, accion) {
  const b = nodo('button', texto, 'usar');
  b.type = 'button';
  b.onclick = accion;
  return b;
}

function pintar() {
  $('avisos-almacen').replaceChildren(...d.avisos.map(a => avisoLi(a, 'ojo')));
  $('valor').replaceChildren(`${euros(d.valor)} € `, nodo('span', 'de existencias hoy, a precio medio'));
  const ex = Object.entries(d.existencias);
  $('existencias').replaceChildren(ex.length ? tabla(['Artículo', 'Unidades', 'Coste medio', 'Valor', ''], ex.map(([c, x]) => {
    const tr = nodo('tr', undefined, x.negativo || x.bajo ? 'importante' : '');
    tr.append(nodo('td', `${x.nombre} (${c})`), nodo('td', num(x.unidades), 'num'), nodo('td', euros(x.coste_medio), 'num'), nodo('td', euros(x.valor), 'num'),
      nodo('td', x.negativo ? 'vendido de más' : x.bajo ? 'en el mínimo' : ''));
    return tr;
  })) : nodo('p', 'Ningún artículo lleva stock todavía.'));
  const sel = $('entrada').codigo;
  const antes = sel.value;
  sel.replaceChildren(...d.articulos.filter(a => a.activo && a.stock).map(a => { const o = nodo('option', `${a.nombre} (${a.codigo})`); o.value = a.codigo; return o; }));
  if (antes) sel.value = antes;
  $('articulos').replaceChildren(d.articulos.length ? tabla(['Código', 'Nombre', 'Precio', 'IVA', 'Stock', ''], d.articulos.map(a => {
    const tr = nodo('tr'), acc = nodo('td');
    acc.append(boton('Cambiar', () => editar(a)), ' ', boton(a.activo ? 'Quitar' : 'Quitado', async () => {
      if (!a.activo) return;
      await hacer('quitar', { codigo: a.codigo }, `Quitado ${a.codigo}.`);
    }));
    tr.append(nodo('td', a.codigo), nodo('td', a.nombre + (a.activo ? '' : ' (ya no se usa)')), nodo('td', exacto(a.precio), 'num'),
      nodo('td', a.iva.replace('0:', '0 % ').replace(/^(\d+)$/, '$1 %')), nodo('td', a.stock ? `sí, mínimo ${num(a.minimo)}` : 'no'), acc);
    return tr;
  })) : nodo('p', 'Ninguno todavía: añádelos con el formulario de arriba.'));
  $('movimientos').replaceChildren(d.movimientos.length ? tabla(['Fecha', 'Qué', 'Artículo', 'Unidades', 'Coste', 'De', ''], d.movimientos.map(m => {
    const tr = nodo('tr'), acc = nodo('td');
    if (m.n) acc.append(boton('Borrar', () => hacer('borrar', { n: m.n }, 'Borrada la entrada.')));
    tr.append(nodo('td', fecha(m.fecha) + (m.aun_no ? ' (todavía no cuenta)' : '')), nodo('td', CLASES[m.clase]), nodo('td', m.codigo), nodo('td', num(m.cantidad), 'num'),
      nodo('td', m.coste === null ? '' : exacto(m.coste), 'num'), nodo('td', m.origen || m.nota || ''), acc);
    return tr;
  })) : nodo('p', 'Sin movimientos.'));
}

function editar(a) {
  const f = $('articulo');
  for (const k of ['codigo', 'nombre', 'iva']) f[k].value = a[k];
  f.precio.value = exacto(a.precio);
  f.minimo.value = a.minimo ? num(a.minimo) : '';
  f.stock.checked = a.stock;
  f.viejo.value = a.codigo;
  f.dataset.visto = a.marca;
  recienPintado(delArticulo());
  $('guardar-articulo').textContent = 'Guardar el artículo';
  $('no-cambiar').hidden = false;
  f.scrollIntoView();
}
const delArticulo = () => $('articulo').querySelectorAll('input, select');

// Sin esto, lo que se escribía después para otro artículo cambiaba el que se había dejado a medias
function dejarDeEditar() {
  $('articulo').reset();
  $('articulo').viejo.value = '';
  $('guardar-articulo').textContent = 'Añadir el artículo';
  $('no-cambiar').hidden = true;
}
$('no-cambiar').onclick = dejarDeEditar;

async function hacer(que, cuerpo, hecho) {
  try {
    const r = await pedir('almacen/' + que, cuerpo);
    if (r.ok || r.otra) {
      d = r;
      pintar();
    }
    avisar(r.ok ? hecho : r.error);
    return r.ok || r;
  } catch (e) {
    avisar(e.message);
    return false;
  }
}

// Una vez cada vez: con un doble clic se apuntaba dos veces
function alEnviar(id, enviar) {
  $(id).addEventListener('submit', async e => {
    e.preventDefault();
    const b = $(id).querySelector('[type=submit]');
    if (b.disabled) return;
    b.disabled = true;
    await enviar($(id)).finally(() => { b.disabled = false; });
  });
}

alEnviar('articulo', async f => {
  const articulo = { codigo: f.codigo.value, nombre: f.nombre.value, precio: f.precio.value, iva: f.iva.value, minimo: f.minimo.value, stock: f.stock.checked };
  const r = await hacer('articulo', { articulo, viejo: f.viejo.value, ...(f.viejo.value ? { visto: f.dataset.visto } : {}) }, `Guardado ${f.codigo.value.toUpperCase()}.`);
  if (r === true) dejarDeEditar();
  else if (r.otra) conLoDeAhora(delArticulo(), () => editar(d.articulos.find(a => a.codigo === f.viejo.value)));
});
alEnviar('entrada', async f => {
  const entrada = Object.fromEntries(['fecha', 'codigo', 'clase', 'cantidad', 'coste', 'nota'].map(k => [k, f[k].value]));
  if (await hacer('entrada', { entrada }, 'Apuntada la entrada.') === true) {
    for (const k of ['cantidad', 'coste', 'nota']) f[k].value = '';
  }
});

(async () => {
  $('entrada').fecha.value = elDia();
  try {
    d = await pedir('almacen');
    $('negocio').textContent = d.negocio ? `${d.negocio}: almacén` : 'Almacén';
    pintar();
  } catch (e) {
    avisar(e.message);
  }
})();
