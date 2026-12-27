'use strict';
// Venir de otro programa (`venir`): se dejan los libros y los justificantes, se ve qué trae cada uno y, si está bien, se traen de una vez
let soloVer = false;
const CUANTAS = { ingresos: ['venta', 'ventas'], compras: ['compra', 'compras'], otros: ['gasto', 'gastos'] };
const YA_ESTAN = { ingresos: ['está escrita', 'están escritas'], compras: ['está en la carpeta', 'están en la carpeta'], otros: ['está escrito', 'están escritos'] };

function boton(texto, hacer, clase = 'usar') {
  const b = nodo('button', texto, clase);
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

function enlazado(x) {  // un aviso o algo por hacer, con el sitio donde se arregla
  const li = nodo('li', x.texto);
  if (x.enlace) {
    const a = nodo('a', 'Ir allí');
    a.href = x.enlace;
    li.append(' ', a);
  }
  return li;
}

function dejado(x) {
  const li = nodo('li'), que = nodo('span', undefined, x.mal ? 'mal' : '');
  li.append(nodo('b', x.nombre), ' ', que);
  que.textContent = conSuNombre(x.texto || x.mal);
  if (x.pregunta && !soloVer) {  // el libro que no dice de qué es
    const l = nodo('label', 'Es el de '), s = nodo('select');
    for (const [v, t] of [['', 'elige…'], ['ingresos', 'ventas e ingresos'], ['gastos', 'compras y gastos']]) {
      const o = nodo('option', t);
      o.value = v;
      s.append(o);
    }
    s.value = x.de;
    s.onchange = () => s.value && mandar('decir', { id: x.id, de: s.value });
    l.append(s);
    li.append(' ', l);
  }
  if (x.en_lugar) li.append(' ', nodo('small', 'En lugar del que habías dejado con ese nombre.'));
  if (!soloVer) li.append(' ', boton('Quitarlo', () => mandar('quitar', { id: x.id })));
  return li;
}

// Lo que se va a poner en «Datos del año», si no hay nada: lo que se ve en los ficheros, para que se corrija antes de traerlo
function pintarComo(c, opciones) {
  $('como-es').hidden = !c;
  if (!c) return;
  $('como-dicho').textContent = conSuNombre(`En «Datos del año» de ${c.años.join(' y ')} no hay nada escrito. Al traerlo se pondrá lo de aquí${
    c.actividad ? ` y la actividad del libro (${c.actividad})` : ''}. Compruébalo: de ello depende lo que se hace con el IVA de las compras.`);
  $('como-se-sabe').textContent = c.por;
  for (const s of $('como').querySelectorAll('select')) {
    if (!s.options.length) {
      for (const [v, t] of opciones[s.name]) s.add(new Option(t, v));
      s.onchange = () => mandar('como', { campo: s.name, valor: s.value });
    }
    s.value = c.datos[s.name];
    s.disabled = soloVer;
  }
  $('como').querySelector('[name="metodo_irpf"]').closest('label').hidden = c.datos.forma === 'sociedad';
}

function celda(x, que, titulo) {
  const td = nodo('td');
  if (!x) return td;
  td.dataset.titulo = titulo;  // en el móvil no hay fila de títulos
  td.append(nodo('span', `${cuantos(x.n, ...CUANTAS[que])}, ${euros(x.importe)} €`));
  // el IVA y lo retenido, al lado de la base: ahí se ve si una columna no se ha entendido
  const dinero = [...(que === 'otros' ? [] : [`IVA: ${euros(x.iva)} €`]), ...(x.retenido ? [`retenido: ${euros(x.retenido)} €`] : [])];
  if (dinero.length) td.append(nodo('small', frase(dinero.join('; '))));
  const [una, varias] = YA_ESTAN[que], notas = [];
  if (x.no) notas.push(`No se ${x.n === 1 ? 'trae' : 'traen'}: ${x.no}.`);
  if (x.estaban) notas.push(x.estaban < x.n ? `De ${que === 'otros' ? 'ellos' : 'ellas'}, ${x.estaban} ya ${x.estaban === 1 ? una : varias}.` : `Ya ${x.n === 1 ? una : varias}.`);
  if ($('sustituir').checked && x.cambiaria) notas.push('Se pone lo de estos libros en lugar de lo que hay.');
  if (notas.length) td.append(nodo('small', notas.join(' ')));
  for (const t of x.distintas.slice(0, 4)) td.append(nodo('small', `${t}.`, 'mal'));
  if (x.distintas.length > 4) td.append(nodo('small', `Y ${x.distintas.length - 4} más que dicen otra cosa.`, 'mal'));
  if (x.quitan.length) {  // lo escrito que el libro no trae: al poner lo del libro, se va
    const mas = x.quitan.length - 4;
    td.append(nodo('small', `Se ${x.quitan.length === 1 ? 'quita, que no está' : 'quitan, que no están'} en estos libros: ${x.quitan.slice(0, 4).join('; ')}${mas > 0 ? `; y ${mas} más` : ''}.`, 'mal'));
  }
  return td;
}

function presentado(x) {
  const td = nodo('td');
  td.dataset.titulo = 'Presentado';
  if (!x.modelos.length) td.append(nodo('span', x.con ? `Sin justificante: se da por presentado con el ${x.con}T` : x.ingresos || x.compras || x.otros ? 'Sin justificante' : '', 'tenue'));
  for (const m of x.modelos) {
    td.append(nodo('span', `${m.modelo}${m.de ? ` de ${m.de}` : ''}: ${euros(m.importe)} €${m.ya ? ' (ya estaba)' : ''}`, 'modelo'));
  }
  if (x.cuadre) td.append(nodo('small', x.cuadre, x.cuadre.startsWith('No') ? 'mal' : 'bien'));
  return td;
}

function pintarTrimestres(trimestres) {
  const hay = c => trimestres.some(x => x[c]), t = nodo('table'), cab = nodo('tr'), cuerpo = nodo('tbody');
  const columnas = [['ingresos', 'Ventas'], ['compras', 'Compras'], ['otros', 'Gastos sin factura']].filter(([c]) => hay(c));
  cab.append(nodo('th', 'Trimestre'), ...columnas.map(([, titulo]) => nodo('th', titulo)), nodo('th', 'Presentado'));
  for (const x of trimestres) {
    const tr = nodo('tr');
    tr.append(nodo('th', `${x.t}T de ${x.año}`), ...columnas.map(([c, titulo]) => celda(x[c], c, titulo)), presentado(x));
    cuerpo.append(tr);
  }
  t.append(nodo('thead'), cuerpo);
  t.tHead.append(cab);
  $('por-trimestres').replaceChildren(...(trimestres.length ? [t] : []));
}

function pintar(d) {
  const valen = d.ficheros.some(x => x.que), sin = d.trimestres.filter(x => !x.modelos.length && !x.con).length;
  $('negocio').textContent = `${d.negocio ? `${d.negocio}: ` : ''}venir de otro programa`;
  $('dejados').replaceChildren(...d.ficheros.map(dejado));
  pintarComo(d.como, d.opciones);
  $('lo-que-traen').hidden = !valen;
  pintarTrimestres(valen ? d.trimestres : []);
  $('avisos-venir').replaceChildren(...(d.error ? [avisoLi(d.error, 'antes', 'No se puede traer')] : []), ...d.avisos.map(x => {
    const li = avisoLi(x.texto, x.gravedad);
    if (x.enlace) {
      const a = nodo('a', 'Ir allí');
      a.href = x.enlace;
      li.append(' ', a);
    }
    return li;
  }));
  if (valen && sin && sin < d.trimestres.length) $('avisos-venir').append(avisoLi('Los trimestres sin justificante quedan por presentar en este programa. Si ya se presentaron, deja también los suyos.', 'ojo'));
  $('con-lo-escrito').hidden = !d.escritos;
  $('traer').hidden = $('vaciar').hidden = soloVer;
  $('traer').disabled = !d.puede;
  $('elegir').hidden = soloVer;
  const h = d.hecho;
  $('traido').hidden = !h;
  if (h) {
    $('contado').replaceChildren(...h.contado.map(x => nodo('li', x)));
    $('titulo-queda').textContent = h.queda.length ? 'Lo que queda por hacer' : 'No queda nada por hacer';
    $('queda').replaceChildren(...h.queda.map(enlazado));
    const a = nodo('a', 'Ir al inicio');
    a.href = '/resumen';
    $('seguir').replaceChildren(a);
    $('deshacer').hidden = soloVer;
    $('deshacer').textContent = 'Deshacerlo';
    delete $('deshacer').dataset.seguro;
  }
}

async function ver() {
  pintar(await pedir(`venir${$('sustituir').checked ? '?sustituir=1' : ''}`));
}

async function mandar(que, cuerpo = {}) {
  try {
    const d = await pedir(`venir/${que}`, { ...cuerpo, sustituir: $('sustituir').checked });
    if (!d.ok) throw new Error(d.error);
    pintar(d);
    return true;
  } catch (e) {
    avisar(e.message);
    if (que === 'como') ver().catch(() => {});  // que no se quede elegido lo que no se ha guardado
    return false;
  }
}

async function subir(ficheros) {
  const mal = [];
  $('elegir').disabled = $('arrastrar').hidden = true;
  try {
    for (const [i, f] of ficheros.entries()) {
      $('mirando').textContent = `Mirando ${i + 1} de ${ficheros.length}: ${f.name}`;
      const r = await pedir('venir/fichero', f);
      if (!r.ok) mal.push(`${f.name}: ${r.error}`);
    }
    await ver();
    if (mal.length) avisar(mal.join(' '));
  } catch (e) {
    avisar(e.message);
  }
  $('mirando').textContent = '';
  $('elegir').disabled = $('arrastrar').hidden = false;
}

$('elegir').onclick = () => $('archivo').click();
$('archivo').onchange = () => {
  const ficheros = [...$('archivo').files];
  $('archivo').value = '';
  if (ficheros.length) subir(ficheros);
};
alSoltar(subir, () => !soloVer && !$('elegir').disabled);
$('sustituir').onchange = () => ver().catch(e => avisar(e.message));
$('vaciar').onclick = () => mandar('quitar');
$('deshacer').onclick = async () => {  // como volver a una copia: la primera vez dice qué va a pasar
  const b = $('deshacer');
  if (!b.dataset.seguro) {
    b.dataset.seguro = '1';
    b.textContent = 'Pulsa otra vez: todo vuelve a como estaba antes de traerlo, también lo que hayas cambiado después';
    return;
  }
  b.disabled = true;
  if (await mandar('deshacer')) avisar('Deshecho: los datos están como antes de traerlo, y los ficheros siguen en la lista. Recarga las otras pantallas que tengas abiertas.');
  b.disabled = false;
};
$('traer').onclick = async () => {
  $('traer').disabled = true;
  if (await mandar('traer')) $('traido').scrollIntoView({ block: 'start' });
  else await ver().catch(() => {});
};

(async () => {
  try {
    const p = await perfil();
    soloVer = Boolean(p?.solo_ver);
    if (LLANOS.includes(p?.nivel)) decirLlano();
    $('de-contabilidad').hidden = !p?.contabilidad || (p?.fuera_de_nivel || []).includes('/contabilidad');
    await ver();
  } catch (e) {
    avisar(e.message);
  }
})();
