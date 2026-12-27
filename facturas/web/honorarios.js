'use strict';
let d = null;
const CAMPOS = [['concepto', 'Concepto', 'Honorarios de asesoría'], ['importe', 'Importe sin IVA', ''], ['periodo', 'Cada', ''], ['desde', 'Desde (mes y año)', '10/2026'],
  ['baja', 'Hasta (mes y año)', ''], ['iva', 'IVA %', '21'], ['retencion', 'Retención %', ''], ['direccion', 'Domicilio del cliente', ''],
  ['iban', 'IBAN para domiciliar', ''], ['mandato', 'Referencia del mandato', ''], ['mandato_fecha', 'Firmado el', '15/01/2026']];
const DE_FECHA = ['desde', 'baja', 'mandato_fecha'];  // se guardan con el año delante
const vistas = {};  // la «marca» de lo que hay a la vista en la línea de cada cliente, y en la cuenta del despacho («»): se manda al guardarlas (`a_la_vez.sigue_igual`)
const lasVistas = clave => { vistas[clave] = clave ? d.clientes.find(c => c.clave === clave)?.marca : d.acreedor_marca; };
// Otra persona ha cambiado lo de ese cliente: lo que aquí no se había tocado pasa a ser lo de ahora, y lo escrito se queda para mirarlo y guardarlo otra vez
const enSuCasilla = (h, k) => (DE_FECHA.includes(k) ? fecha(h[k]) : h[k]) || (k === 'periodo' ? 'mensual' : '');
const conLoNuevo = (tr, clave) => rellenar(tr, d.clientes.find(c => c.clave === clave)?.honorarios || {}, Object.fromEntries(CAMPOS.map(([k]) => [k, enSuCasilla(tr.guardado, k)])));
const cliente = (clave, nombre) => (d.clientes.find(c => c.clave === clave) || {}).nombre || nombre || clave;
// La factura de ese periodo que se anuló iba en una remesa: el banco cobra su recibo igual
function suPeriodo(x) {
  const td = nodo('td', x.texto), r = x.recibo;
  if (r && !x.cobrada) {
    td.append(' ', nodo('mark', r.cobrado ? `La ${r.factura}, que se anuló, se cobró el ${fecha(r.cobrado)} con la remesa ${r.remesa}: ` + (x.numserie ? 'si no se lo has devuelto, esta ya está pagada, y basta con poner ese día.' : 'este periodo ya está cobrado, y no hay que cobrarlo otra vez.')
      : `La ${r.factura}, que se anuló, sigue en la remesa ${r.remesa} (cargo el ${fecha(r.cargo)}): si la has mandado al banco, este periodo ya se cobra con ella.`));
  }
  return td;
}

function tablaDe(titulos, cuerpo) {
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...titulos.map(x => nodo('th', x)));
  b.append(...cuerpo);
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  const caja = nodo('div', undefined, 'tabla');
  caja.append(t);
  return caja;
}

function boton(texto, hacer, clase = 'usar') {
  const b = nodo('button', texto, clase);
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

// El navegador avisa a cada tecla, y a medias una fecha está vacía o es del año 0002 («05/12/2026»): se manda al acabar de escribirla (con
// Intro o al salir de la casilla). La elegida en el calendario, al momento
function alAcabar(i, mandarla) {
  let puesta = i.value, tecleando = false;
  const acabar = () => {
    tecleando = false;
    if (i.validity.badInput) return avisar('Esa fecha está a medias: no se ha guardado.');
    if (i.value === puesta) return;
    puesta = i.value;
    mandarla();
  };
  const salir = () => { i.blur(); acabar(); };
  i.onblur = acabar;
  i.onchange = () => tecleando || salir();
  i.onkeydown = e => {
    tecleando = true;
    if (e.key === 'Enter') salir();
  };
}

// Mientras alguien está en una fecha o con el ratón apretado no se repinta: perdería lo que escribe, la casilla o el clic. Se hace en cuanto acaba
let apretado = false, pendiente = false;
function repintar() {
  pendiente = apretado || (document.activeElement || {}).type === 'date';
  if (!pendiente) pintar();
}
for (const [que, a] of [['pointerdown', true], ['pointerup', false], ['pointercancel', false], ['focusout']]) {
  document.addEventListener(que, () => {
    apretado = a ?? apretado;
    if (pendiente) setTimeout(() => pendiente && repintar());  // después del clic, que llega detrás de «pointerup»
  });
}

// `b`: el botón que lo pide, parado hasta que se conteste: con un error se puede volver a pulsar. `pregunta`: qué hacer si antes de guardarlo hay que preguntar algo, o si («otra») lo ha
// cambiado otra persona y no se ha guardado
async function mandar(que, cuerpo, hecho, b = {}, pregunta) {
  const entera = ['poner', 'acreedor'].includes(que);
  b.disabled = true;
  try {
    const r = await pedir(`honorarios/${que}`, entera ? { ...cuerpo, visto: vistas[cuerpo.clave || ''] } : cuerpo);
    if (!r.ok && !r.otra) return r.pregunta && pregunta ? pregunta(r.pregunta) : avisar(r.error);
    d = r;
    if (entera) lasVistas(cuerpo.clave || '');
    repintar();
    if (r.otra) return avisar(r.error), pregunta?.(r);
    const dicho = hecho && hecho(r);
    if (dicho) avisar(dicho);
  } catch (e) {
    avisar(e.message);
  } finally {
    b.disabled = false;
  }
}

// Emitir no tiene vuelta atrás: varias de golpe, o la primera de prueba, con otra pulsación, y no la de un doble clic, que no da tiempo a leerlo
function emitir(cuales, b, pregunta) {
  if ((pregunta || d.primera_de_prueba) && b.dataset.seguro !== '1') {
    b.dataset.seguro = '1';
    b.textContent = pregunta || 'Pulsa otra vez para emitirla así';
    b.disabled = true;
    setTimeout(() => { b.disabled = false; }, 800);
    return d.primera_de_prueba && avisar(d.primera_de_prueba);
  }
  const eran = d.por_facturar;
  return mandar('emitir', { cuales, visto: cuales.map(([c, p]) => eran.find(x => x.clave === c && x.periodo === p)?.marca) }, r => resultado(r, eran), b);
}

function pintarPendientes() {
  if (!d.por_facturar.length) return $('pendientes').replaceChildren(nodo('p', 'No hay nada por facturar.'));
  const filas = d.por_facturar.map(x => {
    const tr = nodo('tr'), td = nodo('td');
    if (x.falta.length) td.append(nodo('mark', `Falta ${x.falta.join(' y ')}`));
    else td.append(boton('Emitir', e => emitir([[x.clave, x.periodo]], e.target)));
    const pagar = nodo('td', euros(x.a_pagar), 'num');
    const lleva = [x.suplidos && `con ${euros(x.suplidos)} € de suplidos`, x.provision && `sin los ${euros(x.provision)} € de su provisión`].filter(Boolean);
    if (lleva.length) pagar.append(nodo('small', lleva.join(' y ')));
    tr.append(nodo('td', x.nombre || x.clave), suPeriodo(x), nodo('td', euros(x.base), 'num'), pagar, td);
    return tr;
  });
  const listas = d.por_facturar.filter(x => !x.falta.length);
  $('pendientes').replaceChildren(tablaDe(['Cliente', 'Periodo', 'Base', 'A pagar', ''], filas),
    ...(listas.length > 1 ? [boton(`Emitir las ${listas.length}`, e => emitir(listas.map(x => [x.clave, x.periodo]), e.target,
      `Pulsa otra vez para emitir ${listas.length} facturas por ${euros(listas.reduce((s, x) => s + x.a_pagar, 0))} €`), 'principal')] : []));
}

// Qué se ha emitido, y de lo que no ha salido, por qué. `eran`: lo que había por facturar, con el nombre de cada cliente y su periodo («bar-inventado 2027-01» no es para una persona)
function resultado(r, eran) {
  const de = x => eran.find(y => y.clave === x.clave && y.periodo === x.periodo) || {}, cual = x => `${de(x).nombre || x.clave}, ${de(x).texto || x.periodo}`;
  const si = r.hecho.filter(x => r.emitidas.some(e => e.numserie === x.resultado)), no = r.hecho.filter(x => !si.includes(x));
  return [si.length > 1 ? `Emitidas ${si.length} facturas, de la ${si[0].resultado} a la ${si.at(-1).resultado}.` : si.length ? `Emitida la ${si[0].resultado}: ${cual(si[0])}.` : '',
    ...no.map(x => `Sin emitir, ${cual(x)}: ${x.resultado}${/[.!?]$/.test(x.resultado) ? '' : '.'}`)].filter(Boolean).join(' ');
}

function pintarEmitidas() {
  $('vencida').textContent = d.vencida;
  if (!d.emitidas.length) return $('emitidas').replaceChildren(nodo('p', 'Aún no se ha facturado nada.'));
  $('emitidas').replaceChildren(tablaDe(['Factura', 'Cliente', 'Periodo', 'A pagar', 'Cobrada el'], d.emitidas.map(x => {
    const tr = nodo('tr'), td = nodo('td'), i = nodo('input');
    if (x.de_banco) {  // lo dice el extracto: se cambia allí
      td.append(nodo('span', `${fecha(x.cobrada)}, en el `), Object.assign(nodo('a', 'banco'), { href: '/banco#entrada' }));
    } else {
      i.type = 'date';
      i.value = x.cobrada || '';
      i.setAttribute('aria-label', `Día en que se cobró la ${x.numserie}`);
      alAcabar(i, () => mandar('cobrar', { numserie: x.numserie, fecha: i.value }));
      td.append(i);
    }
    if (x.queda > 0 && x.queda < x.a_pagar) td.append(nodo('mark', ` en el banco han entrado ${euros(x.a_pagar - x.queda)} €: quedan ${euros(x.queda)} €`));
    if (x.propuesta) {
      const otras = x.propuesta.facturas.filter(n => n !== x.numserie);
      td.append(nodo('mark', ` en el extracto, el ${fecha(x.propuesta.fecha)}${otras.length ? `, junto con la ${otras.join(' y la ')}` : ''}`), ' ',
        boton('Es su cobro', e => mandar('del-banco', { movimiento: x.propuesta.movimiento, facturas: x.propuesta.facturas, visto: x.propuesta.visto }, () => 'Apuntado: cobrada. Si no era, se deshace en «Banco».', e.target)));
    }
    if (x.queda > 0 && x.dias > d.vencida) td.append(nodo('mark', ` ${x.dias} días sin cobrar`));
    tr.append(nodo('td', x.numserie + (x.rectificativas.length ? ` (con la ${x.rectificativas.join(' y la ')})` : '')), nodo('td', cliente(x.clave, x.nombre)), suPeriodo(x),
      nodo('td', euros(x.a_pagar), 'num'), td);
    return tr;
  })));
}

// Una línea de «Cuota de cada cliente» con lo que hay guardado, y a cuánto estaba antes si ha cambiado. `mandado`: lo que se acaba de guardar (lo que se haya seguido escribiendo se queda)
function rellenar(tr, h, mandado) {
  for (const i of tr.querySelectorAll('[data-k]')) if (!mandado || i.value.trim() === mandado[i.dataset.k]) i.value = (DE_FECHA.includes(i.dataset.k) ? fecha(h[i.dataset.k]) : h[i.dataset.k]) || (i.dataset.k === 'periodo' ? 'mensual' : '');
  tr.antes.textContent = (h.antes || []).map(t => `${t.importe} € ${d.al[t.periodo]} hasta ${fecha(t.hasta)}`).join('; ');
  tr.guardado = h;
}

// Lo que hay que decir antes de guardar una cuota (`Honorarios.pregunta`): desde qué mes vale el importe nuevo, o que de verdad deje de salir algo que estaba por facturar.
// Sale en la línea de debajo (`tr.pregunta`), a la vista aunque la tabla esté corrida hacia un lado
function preguntar(tr, p, seguir) {
  const caja = nodo('div', undefined, 'guia'), desde = nodo('select');
  const dejarlo = () => { tr.pregunta.hidden = true; };
  caja.setAttribute('role', 'alert');
  caja.append(nodo('p', p.texto));
  if (p.opciones) {
    desde.append(...p.opciones.map(o => { const x = nodo('option', o.texto); x.value = o.valor; return x; }));
    desde.value = p.defecto;
    desde.setAttribute('aria-label', 'Desde cuándo vale el importe nuevo');
    caja.append(desde, ' ');
  }
  caja.append(boton(p.boton, () => { dejarlo(); seguir(p.opciones ? { importe_desde: desde.value } : { seguro: true }); }, 'principal'), ' ', boton('Todavía no', dejarlo));
  tr.pregunta.hidden = false;
  tr.pregunta.querySelectorAll('td')[0].replaceChildren(caja);
  caja.querySelectorAll(p.opciones ? 'select' : 'button')[0].focus();
}

function pintarCuotas() {
  $('cuotas').replaceChildren(tablaDe(['Cliente', ...CAMPOS.map(c => c[1]), ''], d.clientes.flatMap(c => {
    const tr = Object.assign(nodo('tr'), { antes: nodo('small'), pregunta: nodo('tr', undefined, 'pregunta') });  // `antes` y `pregunta`: los sitios de `rellenar` y de `preguntar`
    tr.pregunta.append(Object.assign(nodo('td'), { colSpan: CAMPOS.length + 2 }));
    tr.pregunta.hidden = true;
    tr.append(nodo('td', c.nombre || c.clave, 'quien'));
    for (const [k, nombre, pista] of CAMPOS) {
      let i;
      if (k === 'periodo') {
        i = nodo('select');
        i.append(...Object.entries(d.periodos).map(([v, t]) => { const o = nodo('option', t); o.value = v; return o; }));
      } else {
        i = nodo('input');
        if (['importe', 'iva', 'retencion'].includes(k)) i.inputMode = 'decimal';
        i.placeholder = pista;
      }
      i.dataset.k = k;
      i.setAttribute('aria-label', `${nombre} de ${c.nombre || c.clave}`);
      const td = nodo('td');
      td.append(i, ...(k === 'importe' ? [tr.antes] : []));
      tr.append(td);
    }
    const td = nodo('td'), guardar = boton('Guardar', () => mandarla({}));
    const mandarla = mas => {
      const honorarios = Object.fromEntries([...tr.querySelectorAll('[data-k]')].map(i => [i.dataset.k, i.value.trim()]));
      return mandar('poner', { clave: c.clave, honorarios, ...mas }, () => {
        rellenar(tr, d.clientes.find(x => x.clave === c.clave)?.honorarios || {}, honorarios);
        return `Guardado: ${c.nombre || c.clave}.`;
      }, guardar, p => p.otra ? conLoNuevo(tr, c.clave) : preguntar(tr, p, x => mandarla({ ...mas, ...x })));
    };
    td.append(guardar);
    tr.append(td);
    rellenar(tr, c.honorarios);
    return [tr, tr.pregunta];
  })));
}

const delAcreedor = () => $('acreedor').querySelectorAll('input');
function pintarAcreedor() {
  for (const i of delAcreedor()) i.value = d.acreedor[i.name] || '';
  recienPintado(delAcreedor());
}

function pintarRemesas() {
  const r = $('remesar');
  if (!d.por_remesar.length) r.replaceChildren(nodo('p', 'No hay nada por remesar: facturas de clientes domiciliados sin cobrar ni en otra remesa.'));
  else {
    const cargo = nodo('input'), etiqueta = nodo('label', 'Fecha de cargo'), caja = nodo('div', undefined, 'cargo');
    cargo.type = 'date';
    cargo.setAttribute('aria-label', 'Fecha de cargo');
    cargo.value = r.querySelectorAll('input')[0]?.value || '';  // la que ya se había puesto, al repintar
    const total = d.por_remesar.reduce((s, x) => s + x.importe, 0);
    r.replaceChildren(tablaDe(['Cliente', 'Factura', 'Periodo', 'Importe'], d.por_remesar.map(x => {
      const tr = nodo('tr');
      const periodo = nodo('td', x.texto);
      if (x.propuesta) periodo.append(' ', nodo('mark', `Puede que ya la haya pagado: en el extracto hay una entrada de su importe, del ${fecha(x.propuesta.fecha)}. Míralo antes, en «Facturado».`));
      tr.append(nodo('td', x.nombre), nodo('td', x.numserie), periodo, nodo('td', euros(x.importe), 'num'));
      return tr;
    })), caja);
    etiqueta.append(cargo);
    caja.append(etiqueta, boton(`Preparar la remesa (${euros(total)} €)`, e => mandar('remesa', { cargo: cargo.value },
      x => `Hecha la remesa ${x.remesa.id}: ${x.remesa.n} ${x.remesa.n === 1 ? 'recibo' : 'recibos'}, ${euros(x.remesa.importe)} €. Súbela al banco: ${x.remesa.fichero}`, e.target), 'principal'));
  }
  if (!d.remesas.length) return $('remesas').replaceChildren();
  $('remesas').replaceChildren(nodo('h3', 'Remesas hechas'), tablaDe(['Remesa', 'Cargo', 'Importe', 'Recibos', 'Abonada el'], d.remesas.map(x => {
    const tr = nodo('tr'), cual = nodo('td', x.id), recibos = nodo('td'), abono = nodo('td'), i = nodo('input');
    cual.append(nodo('br'), x.esta ? Object.assign(nodo('a', 'Bajar su fichero'), { href: `/api/honorarios/remesa/${x.id}.xml`, download: `${x.id}.xml` }) : nodo('small', 'Su fichero ya no está en la carpeta «remesas».'));
    const partes = x.por_partes || [];
    if (!x.abonada && !x.devueltas.length && !partes.length) {
      const anular = boton('No la he mandado: anularla', () => {
        if (anular.dataset.seguro !== '1') { anular.dataset.seguro = '1'; anular.textContent = 'Pulsa otra vez: no está en el banco'; return; }
        mandar('anular', { id: x.id }, () => `Anulada la ${x.id}: sus facturas vuelven a estar por remesar. No subas su fichero al banco.`, anular);
      });
      cual.append(nodo('br'), anular);
    }
    for (const n of Object.keys(x.adeudos)) {
      const devuelto = x.devueltas.includes(n), linea = nodo('div'), de = [n, cliente(x.clientes?.[n], (d.emitidas.find(e => e.numserie === n) || {}).nombre)].filter(Boolean).join(', ');
      linea.append(nodo('span', `${de}${x.en_banco[n] ? ` (devuelto el ${fecha(x.en_banco[n])}, según el banco)` : devuelto ? ' (devuelto)' : ''} `));
      if (x.anuladas.includes(n)) linea.append(nodo('mark', x.abonada || partes.includes(n) ? 'está anulada, y su recibo se ha cobrado. ' : 'está anulada: si has mandado esta remesa al banco, su recibo se cobra igual. '));
      if (x.ya_cobradas[n]) linea.append(nodo('mark', `ya se había cobrado el ${fecha(x.ya_cobradas[n])}: con este recibo se le cobra dos veces. `));
      if (devuelto && !x.en_banco[n]) linea.append(boton('Deshacer', e => mandar('no-devuelto', { numserie: n }, () => `La ${n} vuelve a contar en la ${x.id}.`, e.target)));
      if (!devuelto && x.pasada) {  // antes de su día no puede haber vuelto
        const b = boton('Devuelto', () => {
          if (b.dataset.seguro !== '1') { b.dataset.seguro = '1'; b.textContent = 'Pulsa otra vez: el banco lo ha devuelto'; return; }
          mandar('devolver', { numserie: n }, () => `La ${n} vuelve a estar sin cobrar, y se puede poner en otra remesa. Si no era, «Deshacer», a su lado.`, b);
        });
        linea.append(b);
      }
      recibos.append(linea);
    }
    i.type = 'date';
    i.value = x.abonada || '';
    i.setAttribute('aria-label', `Día en que se abonó la ${x.id}`);
    alAcabar(i, () => mandar('abonar', { id: x.id, fecha: i.value }));  // vaciarla quita el abono
    abono.append(i);
    if (!x.abonada && d.abonos[x.id]) abono.append(nodo('mark', ` en el extracto, el ${fecha(d.abonos[x.id])}`));
    if (!x.abonada && partes.length) abono.append(nodo('small', `El banco la abona por partes: ${partes.length} de ${Object.keys(x.adeudos).length} recibos, según lo dicho en «Banco».`));
    tr.append(cual, nodo('td', fecha(x.cargo)), nodo('td', euros(x.importe), 'num'), recibos, abono);
    return tr;
  })));
}

function pintar() {  // lo que se escribe (las cuotas y la cuenta del despacho), solo al abrir: al guardar una fila se perdía lo escrito en las demás
  pintarRemesas();
  pintarPendientes();
  pintarEmitidas();
}

$('acreedor').addEventListener('submit', e => {
  e.preventDefault();
  mandar('acreedor', Object.fromEntries([...delAcreedor()].map(i => [i.name, i.value.trim()])), () => {
    pintarAcreedor();
    return 'Guardada la cuenta del despacho.';
  }, undefined, () => conLoDeAhora(delAcreedor(), pintarAcreedor));
});

(async () => {
  try {
    d = await pedir('honorarios');
    if (!d.ok) return avisar(d.error);
    for (const c of ['', ...d.clientes.map(x => x.clave)]) lasVistas(c);
    pintar();
    pintarCuotas();
    pintarAcreedor();
  } catch (e) {
    avisar(e.message);
  }
})();
